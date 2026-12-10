import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright';

const directory = path.dirname(fileURLToPath(import.meta.url));
const staged = process.argv[2] ? path.resolve(process.argv[2]) : null;
const origin = staged ? 'https://ismi-staged.test' : 'https://adamshap.github.io';
const base = origin + (staged ? '/' : '/ismi-webapp/');
const timeout = 25_000;
const browser = await chromium.launch({
  ...(process.env.PLAYWRIGHT_CHANNEL ? {channel: process.env.PLAYWRIGHT_CHANNEL} : {}),
});
try {
  for (const width of [1280, 390]) {
    const mobile = width < 600;
    const context = await browser.newContext({
      viewport: {width, height: 850}, isMobile: mobile, hasTouch: mobile, acceptDownloads: true,
    });
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.hostname === 'gc.zgo.at' || url.hostname.includes('goatcounter')) return route.abort();
      if (!staged) return route.continue();
      const deps = '/node_modules/';
      const dep = url.pathname.endsWith('/chart.umd.min.js') ? 'chart.js/dist/chart.umd.js' :
        url.pathname.endsWith('/chartjs-adapter-date-fns.bundle.min.js') ?
          'chartjs-adapter-date-fns/dist/chartjs-adapter-date-fns.bundle.min.js' : null;
      if (dep) return route.fulfill({path: directory + deps + dep, contentType: 'text/javascript'});
      if (url.origin !== origin) return route.abort();
      try {
        const file = path.join(staged, url.pathname);
        const body = await readFile(file);
        const contentType = {'.html': 'text/html', '.json': 'application/json', '.csv': 'text/csv'}[path.extname(file)];
        return route.fulfill({body, contentType});
      } catch {
        return route.fulfill({status: 404});
      }
    });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.addInitScript(() => {
      const fillText = CanvasRenderingContext2D.prototype.fillText;
      window.basketMarkerDraws = 0;
      CanvasRenderingContext2D.prototype.fillText = function (text, ...args) {
        if (text === 'May 2018 basket change') window.basketMarkerDraws++;
        return fillText.call(this, text, ...args);
      };
    });
    await page.goto(base + 'ism_webapp.html?smoke=' + Date.now());
    await page.waitForFunction(() => cpiSnapshot?.rows[0]?.date === '2010-01' &&
      cpiSnapshot?.basket_change?.services?.[1] === 18, null, {timeout});
    if (mobile) await page.locator('#mobileToggle').click();
    for (const [selector, label, group, counts] of [
      ['_cpi', 'Headline CPI', 'headline', '104 to 114'],
      ['_cpic', 'Core CPI', 'core', '52 to 54'],
      ['_cpig', 'CPI Goods', 'goods', '74 to 99'],
      ['_cpis', 'CPI Services', 'services', '13 to 18'],
    ]) {
      await page.locator('#inflation-series-select').selectOption(selector);
      const previousDraws = await page.evaluate(() => window.basketMarkerDraws);
      await page.getByRole('button', {name:'All', exact:true}).click();
      await page.waitForFunction(previous => window.basketMarkerDraws > previous, previousDraws, {timeout});
      assert.match(await page.locator('#chartTitle').textContent(), new RegExp(label));
      const validated = await page.evaluate(group => {
        const key = `ismi_fine_${group}_ar1_k3`;
        const latest = cpiSnapshot.rows.at(-1);
        const points = Chart.getChart('timeSeriesChart').data.datasets[0].data.filter(point => Number.isFinite(point.y));
        return {month: latest.date, value: latest[key], first: points.at(0), last: points.at(-1), count: points.length,
                card: document.querySelector('#current-ism').textContent, viewport: document.documentElement.scrollWidth};
      }, group);
      assert.equal(validated.last.x, validated.month);
      assert.equal(validated.last.y, validated.value);
      assert.equal(validated.card, validated.value.toFixed(3));
      assert.equal(validated.first.x, '2010-01');
      assert.ok(validated.count >= 196);
      assert.equal(validated.viewport, width);
      assert.match(await page.locator('#basketChangeNote').textContent(), /May 2018/);
      assert.ok((await page.locator('#basketChangeNote').textContent()).includes(counts));
      console.log(`${width}px ${label} ${validated.first.x} to ${validated.month}: ${validated.value.toFixed(6)} (${validated.count} plotted months; May 2018 marker rendered)`);
    }
    await page.getByRole('button', {name:'Line', exact:true}).click();
    assert.ok(await page.evaluate(() => {
      const previous = window.basketMarkerDraws;
      const exportChart = renderExportChart(Chart.getChart('timeSeriesChart'));
      exportChart.destroy();
      return window.basketMarkerDraws > previous;
    }), 'The May 2018 annotation draws on exported PNGs too');
    await page.locator('#advanced-toggle').click();
    await page.locator('#compare-series-toggle').check();
    await page.locator('#compare-series-select').selectOption('_cpig');
    assert.ok(await page.evaluate(() => Chart.getChart('timeSeriesChart').data.datasets
      .some(series => series.label.includes('CPI Goods') && series.data.some(point => point.x === '2010-01' && Number.isFinite(point.y)))));
    if (mobile) await page.locator('#mobileToggle').click();
    const exportPath = page.waitForEvent('download');
    await page.getByRole('button', {name: 'Chart data (CSV)'}).click();
    const content = await readFile(await (await exportPath).path(), 'utf8');
    assert.match(content.split('\n')[0], /ismi_fine_services_ar1_k3/);
    assert.match(content.split('\n')[0], /ismi_fine_goods_ar1_k3/);
    assert.match(content.split('\n')[1], /^2010-01,/);
    assert.deepEqual(errors, []);
    await context.close();
  }
} finally {
  await browser.close();
}
