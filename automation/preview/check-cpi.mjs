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
  for (const width of [1280, 390, 320]) {
    const mobile = width < 600;
    const context = await browser.newContext({
      viewport: {width, height: 850}, isMobile: mobile, hasTouch: mobile, acceptDownloads: true,
      timezoneId: mobile ? 'America/Los_Angeles' : 'Asia/Tokyo', serviceWorkers: 'block',
    });
    await context.addInitScript("try{localStorage.setItem('skipgc','t')}catch{}");
    let startManifest;
    const manifestGate = new Promise(resolve => { startManifest = resolve; });
    let resume;
    const gate = new Promise(resolve => { resume = resolve; });
    await context.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (/(^|\.)(gc\.zgo\.at|goatcounter\.com)\.?$/i.test(url.hostname)) {
        // Block analytics locally, including subdomains, without triggering a failed script load.
        return route.fulfill({status: 200, contentType: 'text/javascript', body: ''});
      }
      if (!staged) return route.continue();
      if (width === 320 && url.pathname === '/data-manifest.json') await manifestGate;
      if (/\/(ism_data\.csv|cpi-ismi\.json)$/.test(url.pathname)) await gate;
      const deps = '/node_modules/';
      const dep = url.pathname.endsWith('/chart.umd.min.js') ? 'chart.js/dist/chart.umd.js' :
        url.pathname.endsWith('/chartjs-adapter-date-fns.bundle.min.js') ?
          'chartjs-adapter-date-fns/dist/chartjs-adapter-date-fns.bundle.min.js' : null;
      if (dep) return route.fulfill({path: directory + deps + dep, contentType: 'text/javascript'});
      if (url.pathname.endsWith('/assets/dashboard-shell.css')) {
        // Standalone packages do not include the shared navigation stylesheet.
        return route.fulfill({contentType: 'text/css', body: ''});
      }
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
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
    page.on('requestfailed', request => errors.push(request.url()));
    await page.addInitScript(() => {
      const fillText = CanvasRenderingContext2D.prototype.fillText;
      window.basketMarkerDraws = 0;
      window.zeroDraws = {live: 0, png: 0};
      CanvasRenderingContext2D.prototype.fillText = function (text, ...args) {
        if (text === 'May 2018 basket change') window.basketMarkerDraws++;
        if (text === 'All readings are zero') window.zeroDraws[this.canvas.isConnected ? 'live' : 'png']++;
        return fillText.call(this, text, ...args);
      };
    });
    await page.goto(base + 'ism_webapp.html?smoke=' + Date.now(), {waitUntil: 'domcontentloaded'});
    if (staged) {
      // Neither full history should block viewing or changing the headline range.
      try {
        if (width === 320) {
          await page.locator('#mobileToggle').tap();
          await page.locator('#inflation-series-select').selectOption('_c');
          await page.locator('#inflation-series-select').selectOption('');
          await page.locator('#mobileToggle').tap();
          for (const name of ['1Y', '2Y']) await page.getByRole('button', {name, exact: true}).tap();
          startManifest();
          await page.waitForFunction(() => headlineOnly &&
            Chart.getChart('timeSeriesChart')?.data.datasets[0].data.length === 24, null, {timeout});
          await page.getByRole('button', {name:'5Y', exact:true}).tap();
        }
        await page.waitForFunction(() => headlineOnly &&
          Chart.getChart('timeSeriesChart')?.data.datasets[0].data.length === 60, null, {timeout});
        assert.ok(await page.locator('#inflation-series-select').isDisabled());
        await page.getByRole('button', {name:'1Y', exact:true}).click();
      } finally {
        startManifest();
        resume();
      }
    }
    await page.waitForFunction(() => cpiSnapshot?.rows[0]?.date === '2010-01' &&
      cpiSnapshot?.basket_change?.services?.[1] === 18, null, {timeout});
    if (staged) {
      assert.ok(await page.locator('#inflation-series-select').isEnabled());
      assert.equal(await page.evaluate(() => Chart.getChart('timeSeriesChart').data.datasets[0].data.length), 12);
      await page.getByRole('button', {name:'5Y', exact:true}).click();
    }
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
        // The shared shell reserves equal scrollbar gutters outside the scrollable content.
        const root = document.documentElement;
        const gutter = getComputedStyle(root).scrollbarGutter.includes('both-edges')
          ? document.body.getBoundingClientRect().left : 0;
        return {month: latest.date, value: latest[key], first: points.at(0), last: points.at(-1), count: points.length,
                card: document.querySelector('#current-ism').textContent, viewport: root.scrollWidth + 2 * gutter};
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
    // A PNG should use its own typography without changing the next live redraw.
    const geometry = () => page.evaluate(() => {
      const chart = Chart.getChart('timeSeriesChart');
      chart.update('none');
      return [chart.options.scales.x.ticks.font.size, chart.chartArea.width, chart.scales.x.ticks.map(t => t.label)];
    });
    const before = await geometry();
    const image = page.waitForEvent('download');
    await page.evaluate(() => shareChart('download'));
    const png = await readFile(await (await image).path());
    assert.equal(png.readUInt32BE(16), 2400);
    assert.deepEqual(await geometry(), before, 'PNG changed live axes');
    if (mobile) assert.ok(await page.locator('.chart-share-actions button:visible').evaluateAll(
      buttons => buttons.every(b => b.scrollWidth <= b.clientWidth + 1)), 'CPI download labels must fit');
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
    if (mobile) {
      const labels = await page.evaluate(() => {
        const chart = Chart.getChart('timeSeriesChart');
        const label = chart.options.plugins.tooltip.callbacks.label;
        return chart.data.datasets.map(dataset => label({chart, dataset, parsed: {y: -0.234}}));
      });
      assert.deepEqual(labels, ['CPI Services ISMI: -0.234', 'CPI Goods ISMI: -0.234']);
    }
    assert.ok(await page.evaluate(() => Chart.getChart('timeSeriesChart').data.datasets
      .some(series => series.label.includes('CPI Goods') && series.data.some(point => point.x === '2010-01' && Number.isFinite(point.y)))));
    async function downloadView() {
      const exportPath = page.waitForEvent('download');
      await page.getByRole('button', {name: 'Chart data (CSV)'}).click();
      return readFile(await (await exportPath).path(), 'utf8');
    }
    const content = await downloadView();
    assert.match(content.split('\n')[0], /ismi_fine_services_ar1_k3/);
    assert.match(content.split('\n')[0], /ismi_fine_goods_ar1_k3/);
    assert.match(content.split('\n')[1], /^2010-01,/);
    assert.equal(await page.evaluate(() => localStorage.getItem('skipgc')), 't');
    await page.locator('#reset-btn').click();
    const primary = page.locator('#inflation-series-select');
    const toggle = page.locator('#compare-series-toggle');
    const secondary = page.locator('#compare-series-select');
    const display = page.locator('#series-select');
    const preset = name => page.getByRole('button', {name, exact: true}).click();
    await preset('1Y');
    const point = await page.evaluate(() => {
      const chart = Chart.getChart('timeSeriesChart');
      const values = chart.data.datasets[0].data;
      const i = values.findLastIndex(p => Number.isFinite(p.y));
      const bar = chart.getDatasetMeta(0).data[i];
      return {month: values[i].x, position: {x: bar.x, y: (bar.y + bar.base) / 2}};
    });
    const canvas = page.locator('#timeSeriesChart');
    if (mobile) await canvas.tap({position: point.position});
    else await canvas.hover({position: point.position});
    await page.waitForFunction(() => Chart.getChart('timeSeriesChart').tooltip.opacity > 0);
    const expectedMonth = new Date(point.month + '-01T00:00Z').toLocaleDateString('en-US',
      {month: 'short', year: 'numeric', timeZone: 'UTC'});
    assert.equal(await page.evaluate(() => Chart.getChart('timeSeriesChart').tooltip.title[0]), expectedMonth);

    if (mobile) {
      await page.getByRole('button', {name: '5Y', exact: true}).press('Enter');
      await page.waitForFunction(() => {
        const chart = Chart.getChart('timeSeriesChart');
        return chart.data.datasets[0].data.length === 60 && chart.tooltip.opacity === 0 &&
          !chart.tooltip.getActiveElements().length;
      });
    }
    await toggle.check();
    assert.equal(await secondary.inputValue(), '_c');
    assert.ok(await secondary.locator('option[value=""]').isDisabled());
    await primary.selectOption('_c');
    assert.equal(await secondary.inputValue(), '', 'Headline PCE is a valid comparison for Core');
    assert.deepEqual(await page.evaluate(() => Chart.getChart('timeSeriesChart').data.datasets.map(d => d.label)),
      ['ISMI - Core', 'ISMI - Headline']);
    await primary.selectOption('');
    await secondary.selectOption('_cpis');
    await preset('10Y');
    assert.ok(await page.locator('#basketChangeNote').isVisible());
    if (width === 320) {
      const tapComparison = async () => {
        const position = await page.evaluate(() => {
          const {legend} = Chart.getChart('timeSeriesChart');
          const box = legend.legendHitBoxes[legend.legendItems.findIndex(item => item.datasetIndex === 1)];
          return {x: box.left + 5, y: box.top + 5};
        });
        await canvas.tap({position});
      };
      await tapComparison();
      await page.locator('#basketChangeNote').waitFor({state: 'hidden'});
      assert.equal(await canvas.getAttribute('aria-describedby'), null);
      assert.equal(await page.evaluate(() => {
        const previous = window.basketMarkerDraws;
        const chart = Chart.getChart('timeSeriesChart');
        chart.update('none');
        renderExportChart(chart).destroy();
        return window.basketMarkerDraws - previous;
      }), 0, 'PCE alone should not carry a CPI marker');
      await tapComparison();
      await page.locator('#basketChangeNote').waitFor({state: 'visible'});
    }
    await display.selectOption('components_only');
    assert.ok(await toggle.isDisabled() && !await toggle.isChecked() && await secondary.isDisabled());
    assert.ok(await page.locator('#basketChangeNote').isHidden());
    assert.equal(await canvas.getAttribute('aria-describedby'), null);
    assert.equal(await page.evaluate(() => Chart.getChart('timeSeriesChart').options.plugins.basketChangeMarker), false);
    assert.doesNotMatch((await downloadView()).split('\n')[0], /ismi_fine_/);
    await display.selectOption('diff');
    assert.ok(await toggle.isEnabled() && !await toggle.isChecked());

    await primary.selectOption('_cpic');
    await page.locator('#ar-select').selectOption('12');
    await preset('1Y');
    for (const k of ['3', '4']) {
      await page.locator('#k-select').selectOption(k);
      const actual = await page.evaluate(k => {
        const cols = ['', '_positive', '_negative'].map(s => `ismi_fine_core${s}_ar12_k${k}`);
        const latest = cpiSnapshot.rows.findLast(row => cols.every(c => Number.isFinite(row[c])));
        const values = Chart.getChart('timeSeriesChart').data.datasets[0].data;
        const source = cpiSnapshot.rows.slice(-12).map(row => [row.date, row[cols[0]] ?? null]);
        return {date: latest.date, through: cpiSnapshot.data_through,
          source, plotted: values.map(v => [v.x, Number.isFinite(v.y) ? v.y : null]),
          cards: cols.map(c => latest[c].toFixed(3)), empty: source.every(([, value]) => value === null),
          months: values.length, end: values.at(-1).x};
      }, k);
      assert.equal(actual.months, 12);
      assert.deepEqual(actual.plotted, actual.source, 'Missing observations must stay missing');
      assert.equal(actual.end, actual.through);
      assert.deepEqual(await page.locator('.stat-value').allTextContents(), actual.cards);
      const stale = actual.date !== actual.through;
      assert.equal(await page.locator('#ism-label').textContent(), stale ? 'Latest ISMI' : 'Current ISMI');
      assert.equal(await page.locator('#statsCoverage').isVisible(), stale);
      if (stale) {
        const asOf = new Date(actual.date + '-01T00:00Z').toLocaleDateString('en-US',
          {month: 'long', year: 'numeric', timeZone: 'UTC'});
        assert.ok((await page.locator('#statsCoverage').textContent()).includes(asOf));
      }
      assert.equal(await page.locator('#rangeNotice').isVisible(), actual.empty);
    }
    if (width === 320) {
      await toggle.check();
      await secondary.selectOption('');
      const tapPrimary = async () => {
        const position = await page.evaluate(() => {
          const {legend} = Chart.getChart('timeSeriesChart');
          const box = legend.legendHitBoxes[legend.legendItems.findIndex(item => item.datasetIndex === 0)];
          return {x: box.left + 5, y: box.top + 5};
        });
        await canvas.tap({position});
      };
      await tapPrimary();
      await page.waitForFunction(() => document.getElementById('chartTitle').textContent.startsWith('Headline PCE'));
      assert.ok(await page.locator('#rangeNotice').isHidden());
      const saved = page.waitForEvent('download');
      await page.evaluate(() => downloadCurrentView());
      const csv = await saved;
      assert.doesNotMatch(csv.suggestedFilename(), /primary/);
      assert.equal((await readFile(await csv.path(), 'utf8')).split('\n')[0], 'date,ismi_headline_ar12_k4');
      const image = page.waitForEvent('download');
      await page.evaluate(() => shareChart('download'));
      assert.doesNotMatch((await image).suggestedFilename(), /primary/);
      await tapPrimary();
      await page.waitForFunction(() => document.getElementById('chartTitle').textContent.startsWith('Core CPI'));
      await toggle.uncheck();
    }
    await page.locator('#k-select').selectOption('3');
    await page.locator('#ar-select').selectOption('1');
    assert.equal(await page.locator('#ism-label').textContent(), 'Current ISMI');
    assert.ok(await page.locator('#statsCoverage').isHidden() && await page.locator('#rangeNotice').isHidden());
    if (width === 320) {
      await primary.selectOption('_cpi');
      await display.selectOption('components');
      await toggle.check();
      await secondary.selectOption('_s');
      await page.locator('#show-pce').check();
      await preset('10Y');
      await preset('Line');
      assert.ok(await page.evaluate(() => {
        const chart = Chart.getChart('timeSeriesChart');
        const x = chart.scales.x;
        chart.ctx.font = '11px ' + Chart.defaults.font.family;
        const widths = x.ticks.map(t => chart.ctx.measureText(t.label).width);
        return widths.length >= 2 && widths.slice(1).every((w, i) =>
          x.getPixelForTick(i + 1) - x.getPixelForTick(i) > (w + widths[i]) / 2 + 3);
      }), 'Dates need space between them with both axes visible');
    }
    await page.locator('#reset-btn').click();
    await primary.selectOption('_h');
    await preset('1Y');
    // Use a real zero year even when the latest 12 housing readings have moved on.
    const housing = await page.evaluate(() => {
      const {diffCol} = getCurrentColumns();
      const end = allData.findLastIndex((_, i) => i >= 11 &&
        allData.slice(i - 11, i + 1).every(row => parseFloat(row[diffCol]) === 0));
      if (end < 0) throw new Error('No zero year in the housing series');
      window.zeroDraws = {live: 0, png: 0};
      timeseriesStartIdx = end - 11;
      timeseriesEndIdx = end;
      updateTimeSeriesChart('none');
      const chart = Chart.getChart('timeSeriesChart');
      return {type: chart.config.type, values: chart.data.datasets[0].data.map(p => p.y)};
    });
    assert.deepEqual(housing, {type: 'bar', values: Array(12).fill(0)});
    assert.equal(await canvas.getAttribute('aria-description'), 'All readings are zero');
    assert.ok(await page.locator('#rangeNotice').isHidden());
    const housingImage = page.waitForEvent('download');
    await page.evaluate(() => shareChart('download'));
    await housingImage;
    assert.ok(await page.evaluate(() => zeroDraws.live > 0 && zeroDraws.png > 0));

    // Exercise the same draw path for missing data, tiny values and legend toggles.
    const checks = await page.evaluate(() => {
      const chart = Chart.getChart('timeSeriesChart');
      const series = chart.data.datasets[0];
      const check = () => {
        const before = zeroDraws.live;
        chart.update('none');
        return zeroDraws.live > before || chart.canvas.hasAttribute('aria-description');
      };
      const cueFor = values => {
        series.data = values.map((y, i) => ({x: series.data[i].x, y}));
        return check();
      };
      const results = {
        missing: cueFor([NaN, NaN]), partial: cueFor([0, NaN]), blank: cueFor([0, null]),
        rounded: cueFor([0, 0.00001]), mixed: cueFor([0, -1]), zero: cueFor([0, 0]),
      };
      chart.data.datasets.push({...series, label: 'Overlay', data: series.data.map(p => ({...p, y: 1}))});
      results.overlay = check();
      chart.setDatasetVisibility(1, false);
      results.hiddenOverlay = check();
      chart.setDatasetVisibility(0, false);
      results.allHidden = check();
      return results;
    });
    assert.deepEqual(checks, {
      missing: false, partial: false, blank: false, rounded: false, mixed: false, zero: true,
      overlay: false, hiddenOverlay: true, allHidden: false,
    });
    console.log(`${width}px housing zeros, PNG cue, missing readings and visibility passed`);
    if (width === 320) {
      await page.locator('#reset-btn').click();
      // Start just before the first CPI observation. No synthetic readings or changed source data.
      await primary.selectOption('_cpis');
      await display.selectOption('components');
      await preset('Line');
      const gap = await page.evaluate(() => {
        timeseriesStartIdx = allData.findIndex(row => row.date === '2009-10');
        timeseriesEndIdx = timeseriesStartIdx + 6;
        updateTimeSeriesChart('none');
        const chart = Chart.getChart('timeSeriesChart');
        return {x: chart.getDatasetMeta(0).data[1].x, y: chart.chartArea.top + 40};
      });
      await canvas.tap({position: gap});
      await page.waitForFunction(() => Chart.getChart('timeSeriesChart').tooltip.opacity === 1);
      assert.deepEqual(await page.evaluate(() => {
        const tip = Chart.getChart('timeSeriesChart').tooltip;
        return [...tip.title, ...tip.body.flatMap(row => row.lines)];
      }), ['Nov 2009', 'No readings']);
      await page.setViewportSize({width: 844, height: 390});
      await page.waitForFunction(() => {
        const c = Chart.getChart('timeSeriesChart');
        return c.width > 600 && c.tooltip.opacity === 0 && !c.getActiveElements().length;
      });
      await page.setViewportSize({width, height: 850});
      await page.waitForFunction(() => Chart.getChart('timeSeriesChart').width < 320);
      await page.evaluate(() => {
        const c = Chart.getChart('timeSeriesChart');
        c.data.datasets.forEach((_, i) => c.setDatasetVisibility(i, false));
        c.update('none');
        window.exportText = [];
        const fill = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function(text, ...args) {
          if (!this.canvas.isConnected) window.exportText.push(text);
          return fill.call(this, text, ...args);
        };
      });
      const hiddenImage = page.waitForEvent('download');
      await page.evaluate(() => shareChart('download'));
      await hiddenImage;
      const texts = await page.evaluate(() => window.exportText);
      assert.ok(texts.includes('All series hidden'));
      assert.match(texts.at(-1), /2009-10 to 2010-04/);
      assert.doesNotMatch(texts.join(' '), /Data through|[A-Z][a-z]{2} [0-9]{4}/);
    }

    assert.deepEqual(errors, []);
    console.log(`${width}px tooltip month, distinct comparisons, components-only CSV and dated coverage passed`);
    await context.close();
  }
} finally {
  await browser.close();
}
