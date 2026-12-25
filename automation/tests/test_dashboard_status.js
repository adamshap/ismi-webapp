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

function checkTooltipReadings() {
    const options = html.match(/tooltip: (\{[\s\S]*?\n                        \})/)[1];
    const tooltip = vm.runInNewContext('(' + options + ')', {formatMonth: x => x});
    const items = [null, NaN, Infinity, 0, -0.072, 2.59].map(y => ({
        raw: {x: '2026-06'}, parsed: {y}
    }));
    const visible = items.filter(tooltip.filter);
    assert.deepEqual(visible.map(item => item.parsed.y), [0, -0.072, 2.59]);
    assert.equal(tooltip.callbacks.title(visible), '2026-06');
    assert.equal(tooltip.callbacks.title([]), '', 'No title when all June readings are missing');
}

function buildDatasets(context) {
    const build = html.slice(html.indexOf('const datasets = [];'), html.indexOf('// Build config once'));
    return vm.runInNewContext(build + '\ndatasets', context);
}

function checkLineMarkers() {
    const dates = ['2026-05', '2026-06', '2026-07', '2026-08', '2026-09', '2026-10', '2026-11'];
    const [net, comparison] = buildDatasets({
        chartType: 'line', series: 'diff', showPCE: false, dates,
        inflationSeries: '_cpic', compareSeries: '_c', seriesLabels: {},
        diffCol: 'net', compareDiffCol: 'comparison',
        ismi: [0, NaN, 0.2, NaN, -0.1, 0.1, NaN],
        compareIsmi: [0.1, 0.2, NaN, NaN, NaN, NaN, 0.3],
    });
    const markers = dataset => Array.from(dataset.data, (_, i) => dataset.pointRadius[i] > 0);
    assert.deepEqual(markers(net), [true, false, true, false, false, false, false]);
    assert.deepEqual(markers(comparison), [false, false, false, false, false, false, true]);
}

function checkVisibleCsv() {
    const columns = {ar: '1', k: '3', diffCol: 'net', posCol: 'pos', negCol: 'neg',
        annualCol: 'yoy', compareDiffCol: 'comparison'};
    const rows = [{date: '2026-05', net: 0, pos: 1, neg: -1, yoy: 2.850914, comparison: -0.023}];
    const download = html.match(/function downloadCurrentView\(\) \{[\s\S]*?\n        \}/)[0];
    for (const [chartType, series, order] of [
        ['line', 'diff', ['net', 'comparison', 'yoy']],
        ['bar', 'components', ['net', 'pos', 'neg', 'comparison', 'yoy']],
        ['line', 'components', ['pos', 'neg', 'net', 'comparison', 'yoy']],
        ['line', 'components_only', ['pos', 'neg', 'yoy']],
    ]) {
        const context = vm.createContext({
            ...columns, chartType, series, showPCE: true, annualLabel: 'Core CPI',
            seriesLabels: {}, inflationSeries: '_cpic', compareSeries: '_c',
            dates: ['2026-05'], ismi: [0], ismiPos: [1], ismiNeg: [-1], pce: [2.850914],
            compareIsmi: [-0.023], allData: rows, getChartView: () => ({rows, columns}),
        });
        const datasets = buildDatasets(context);
        for (const dataset of datasets) {
            const radius = dataset.pointRadius;
            if (dataset.type === 'bar') assert.equal(radius, undefined);
            else assert.ok((Array.isArray(radius) ? radius[0] : radius) > 0, dataset.label);
        }
        let exported;
        context.downloadCsv = (data, keys) => { exported = Array.from(keys, key => data[0][key]); };
        context.alert = message => { exported = message; };
        const chart = context.timeSeriesChartInstance = {data: {datasets}};
        const save = vm.runInContext(download + '\ndownloadCurrentView', context);
        for (let hidden = 0; hidden <= order.length; hidden++) {
            chart.isDatasetVisible = i => i !== hidden;
            save();
            const keys = ['date', 'yoy', 'net', 'pos', 'neg', 'comparison']
                .filter(key => key === 'date' || (order.includes(key) && key !== order[hidden]));
            assert.deepEqual(exported, keys.map(key => rows[0][key]), chartType + ' ' + series);
        }
        chart.isDatasetVisible = () => false;
        save();
        assert.match(exported, /No visible data/);
    }
}

function checkExportCoverage() {
    const view = html.match(/function getChartView\(\) \{[\s\S]*?\n        \}/)[0];
    const display = {value: 'diff'};
    const context = vm.createContext({
        document: {getElementById: () => display},
        getCurrentColumns: () => ({diffCol: 'net', posCol: 'pos', negCol: 'neg'}),
        allData: [
            {date: '2025-09', net: '0'},
            {date: '2025-12', net: null, neg: 0},
            {date: '2026-11', net: '', compare: 1, yoy: 2},
        ],
        timeseriesStartIdx: 1, timeseriesEndIdx: 2,
    });
    const read = vm.runInContext(view + '\ngetChartView', context);
    assert.equal(read().through, undefined, 'Overlays cannot supply a primary reading');
    assert.equal(read().fileRange, '2025-12_to_2026-11_no-primary-readings');
    context.timeseriesStartIdx = 0;
    assert.equal(read().through, '2025-09', 'Zero is a valid reading');
    assert.equal(read().fileRange, '2025-09_to_2026-11_primary-through-2025-09');
    display.value = 'components_only';
    assert.equal(read().through, '2025-12');
    display.value = 'components';
    context.timeseriesEndIdx = 0;
    assert.equal(read().fileRange, '2025-09_to_2025-09');
}

(async () => {
    checkReadingDates();
    checkTooltipReadings();
    checkLineMarkers();
    checkVisibleCsv();
    checkExportCoverage();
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
