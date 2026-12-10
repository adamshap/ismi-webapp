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
(async () => {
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
    console.log('Dashboard date display and mismatched-metadata checks passed');
})().catch(error => {console.error(error); process.exitCode = 1;});
