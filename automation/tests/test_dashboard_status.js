const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const html = fs.readFileSync(path.join(__dirname, '../../ism_webapp.html'), 'utf8');
const match = html.match(/async function updateDataStatus\(\) \{[\s\S]*?(?=\n        function updateDateDisplays)/);
const group = html.match(/function cpiGroup\(series\) \{[^\n]*\n[^\n]*\n        \}/);
assert.ok(match, 'Dashboard release-date function exists');
async function render(metadata, ok = true, series = '', cpiSnapshot = null) {
    const elements = Object.fromEntries(['dataThrough', 'dataUpdate', 'lastUpdated', 'inflation-series-select'].map(id => [id, {hidden: true, textContent: ''}]));
    elements['inflation-series-select'].value = series;
    elements.lastUpdated.hidden = false; // Simulate a date from the previously loaded release.
    await vm.runInNewContext(`(async () => { ${group[0]}; ${match[0]}; await updateDataStatus(); })()`, {
        document: {getElementById: id => elements[id]},
        allData: [{date: '2026-10'}],
        pceThrough: '2026-10', cpiSnapshot,
        fetch: async () => ({ok, json: async () => metadata}),
        Date, console, dataFileUrl: name => name
    });
    return elements;
}
function checkReadingDates() {
    const cards = {};
    const rows = [
        {date: '2025-09', net: 0, positive: 0.1, negative: 0.1},
        {date: '2025-10', net: null, positive: 0.2, negative: ''},
        {date: '2025-11', net: 0.3, positive: '', negative: 0.4},
    ];
    const context = vm.createContext({
        document: {getElementById: id => cards[id] ??= {}},
        allData: rows, cpiSnapshot: {data_through: '2025-11'}, seriesLabels: {_cpic: 'Core CPI'},
        getCurrentColumns: () => ({ar: '12', k: '4', inflationSeries: '_cpic',
            diffCol: 'net', posCol: 'positive', negCol: 'negative'}),
    });
    const stats = html.match(/function updateStats\(\) \{[\s\S]*?\n        \}/)[0];
    vm.runInContext(`${group[0]}\n${match[0]}\n${stats}\nupdateStats()`, context);
    const values = () => ['current-ism', 'current-pos', 'current-neg'].map(id => cards[id].textContent);
    assert.deepEqual(values(), ['0.000', '0.100', '0.100'], 'Never mix months across cards');
    assert.equal(cards['ism-label'].textContent, 'Latest ISMI');
    assert.match(cards.statsCoverage.textContent, /September 2025/);
    rows.shift();
    vm.runInContext('updateStats()', context);
    assert.deepEqual(values(), ['—', '—', '—']);
    assert.match(cards.statsCoverage.textContent, /No complete readings/);
    rows[1] = {date: '2025-11', net: '0.2', positive: '0.2', negative: '0'};
    vm.runInContext('updateStats()', context);
    assert.deepEqual(values(), ['0.200', '0.200', '0.000']);
    assert.equal(cards['ism-label'].textContent, 'Current ISMI');
    assert.equal(cards.statsCoverage.hidden, true);
}

(async () => {
    checkReadingDates();
    let result = await render({data_through: '2026-10', bea_release_date: '2026-11-25'});
    assert.equal(result.lastUpdated.textContent, 'Last updated November 25, 2026');
    assert.equal(result.lastUpdated.dateTime, '2026-11-25');
    assert.equal(result.lastUpdated.hidden, false);
    assert.equal(result.dataThrough.textContent, 'Data through October 2026');
    result = await render({data_through: '2026-11', bea_release_date: '2026-12-23'});
    assert.equal(result.lastUpdated.hidden, true, 'Do not show a new release date with an old CSV');
    result = await render({}, false);
    assert.equal(result.lastUpdated.hidden, true);
    assert.equal(result.dataThrough.textContent, 'Data through October 2026');
    result = await render({}, true, '_cpic', {data_through: '2026-11', release_utc: '2026-12-10T13:30:00+00:00'});
    assert.equal(result.dataThrough.textContent, 'Data through November 2026');
    assert.equal(result.lastUpdated.dateTime, '2026-12-10');
    console.log('Dashboard release dates and current, stale and missing readings passed');
})().catch(error => {console.error(error); process.exitCode = 1;});
