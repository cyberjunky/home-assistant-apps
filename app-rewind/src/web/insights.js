// Rewind - Insights view: how often, when, what was seen, the storage and the batteries.
'use strict';

const INS_RANGES = [{key: 7, label: '7 days'}, {key: 30, label: '30 days'}, {key: 90, label: '90 days'}, {key: 365, label: 'Year'}];
let insDays = Number(lsGet('ins_days')) || 30;
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
// The stacked bars, in this order; whatever else a camera tells counts as motion
const DAY_SERIES = [
    {keys: ['ding'], name: 'Ding', color: 'var(--k-ding)'},
    {keys: ['human', 'loitering'], name: 'Person', color: 'var(--k-human)'},
    {keys: ['moving_vehicle'], name: 'Vehicle', color: 'var(--k-vehicle)'},
    {keys: ['package_delivery', 'package_pickup'], name: 'Package', color: 'var(--k-package)'},
    {keys: null, name: 'Motion', color: 'var(--k-motion)'},
];
const BATTERY_COLORS = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)', 'var(--series-5)'];

function tile(label, value, detail, cls) {
    return `<div class="tile${cls ? ' ' + cls : ''}"><div class="l">${label}</div><div class="v">${value}</div><div class="d">${detail || '&nbsp;'}</div></div>`;
}

function buildInsRange() {
    const el = document.getElementById('ins-range');
    el.innerHTML = INS_RANGES.map(r => `<button type="button" class="tab${r.key === insDays ? ' active' : ''}" data-days="${r.key}">${r.label}</button>`).join('');
    el.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => {
        insDays = Number(b.dataset.days);
        lsSet('ins_days', String(insDays));
        buildInsRange();
        loadInsights();
    }));
}

async function loadInsights() {
    let stats, battery;
    try {
        [stats, battery] = await Promise.all([api(`stats?days=${insDays}`), api(`battery?days=${insDays}`)]);
    } catch (e) {
        toast(e.message, 'error');
        return;
    }
    renderInsTiles(stats);
    renderDays(stats.days);
    renderHeat(stats.grid);
    renderBars('labels', stats.labels.map(l => ({name: kindName(l.label), value: l.n, text: `<b>${num(l.n)}</b>`})));
    renderBars('per-camera', stats.cameras.map(c => ({name: c.camera, value: c.n, text: `<b>${num(c.n)}</b> · ${num(c.dings)}`})));
    renderStorage(stats.totals);
    renderBattery(battery);
}

function renderInsTiles(stats) {
    const r = stats.recent, t = stats.totals;
    const busiest = stats.days.reduce((best, d) => {
        const n = Object.entries(d).filter(([k]) => k !== 'day').reduce((a, [, v]) => a + v, 0);
        return n > best.n ? {day: d.day, n} : best;
    }, {day: null, n: 0});
    const hours = new Array(24).fill(0);
    stats.grid.forEach(c => { hours[c.hour] += c.n; });
    const peak = hours.indexOf(Math.max(...hours));
    document.getElementById('ins-tiles').innerHTML = [
        tile('Today', num(r.today), 'events'),
        tile('Last 7 days', num(r.week), `${num(r.week / 7, 1)} a day`),
        tile('Last 30 days', num(r.month), `${num(r.month / 30, 1)} a day`),
        tile('Busiest day', busiest.day ? num(busiest.n) : '–', busiest.day ? escapeHtml(dayTitle(busiest.day)) : 'in this period'),
        tile('Busiest hour', hours.some(Boolean) ? `${pad(peak)}:00` : '–', hours.some(Boolean) ? `${num(hours[peak])} events in this period` : ''),
        tile('In the library', num(t.events), `${num(t.clips)} clips · ${num(t.starred)} starred`),
    ].join('');
}

function renderDays(days) {
    barChart(document.getElementById('chart-days'), {
        data: days.map(d => {
            const counts = DAY_SERIES.map(s => s.keys ? s.keys.reduce((a, k) => a + (d[k] || 0), 0) : 0);
            const total = Object.entries(d).filter(([k]) => k !== 'day').reduce((a, [, v]) => a + v, 0);
            counts[DAY_SERIES.length - 1] = total - counts.reduce((a, b) => a + b, 0);
            const date = new Date(d.day + 'T00:00:00');
            return {
                label: date.toLocaleDateString([], {day: 'numeric', month: 'short'}),
                tipTitle: dayTitle(d.day),
                values: counts,
                onClick: () => { rec.day = d.day; switchTab('recorder'); loadDay(); },
            };
        }),
        series: DAY_SERIES.map(s => ({name: s.name, color: s.color})),
        format: v => num(v), height: 210, labelWidth: 52,
        empty: 'No events in this period',
    });
    document.getElementById('days-legend').innerHTML = DAY_SERIES.map(s => `<span><i style="background:${s.color}"></i>${s.name}</span>`).join('')
        + '<span>· click a day to see it on the timeline</span>';
}

function renderHeat(grid) {
    const el = document.getElementById('heat');
    if (!grid.length) {
        el.innerHTML = '<div class="empty-state" style="padding:20px">No events in this period</div>';
        return;
    }
    const cells = {};
    let max = 0;
    grid.forEach(c => { cells[`${c.weekday}:${c.hour}`] = c.n; max = Math.max(max, c.n); });
    let html = '<div class="heat"><span></span>';
    for (let h = 0; h < 24; h++) html += `<span class="hr">${h % 3 === 0 ? h : ''}</span>`;
    for (let d = 0; d < 7; d++) {
        html += `<span class="lbl">${WEEKDAYS[d]}</span>`;
        for (let h = 0; h < 24; h++) {
            const n = cells[`${d}:${h}`] || 0;
            const step = n ? Math.max(1, Math.ceil(n / max * 5)) : 0;
            html += `<span class="cell"${step ? ` style="background:var(--seq-${step})"` : ''} title="${WEEKDAYS[d]} ${pad(h)}:00 · ${n} event${n === 1 ? '' : 's'}"></span>`;
        }
    }
    el.innerHTML = html + '</div><div class="legend"><span>fewer</span>' + [1, 2, 3, 4, 5].map(i => `<i style="background:var(--seq-${i});margin-right:2px"></i>`).join('') + '<span>more</span></div>';
}

function renderBars(id, rows) {
    const el = document.getElementById(id);
    if (!rows.length) {
        el.innerHTML = '<div class="empty-state" style="padding:20px">No events in this period</div>';
        return;
    }
    const max = Math.max(...rows.map(r => r.value)) || 1;
    el.innerHTML = rows.map(r => `<div class="bar-row"><span class="name" title="${escapeHtml(r.name)}">${escapeHtml(r.name)}</span>
        <span class="track"><i style="width:${Math.max(2, r.value / max * 100)}%"></i></span><span class="count">${r.text}</span></div>`).join('');
}

function renderStorage(totals) {
    const el = document.getElementById('storage');
    const disk = app.status && app.status.disk;
    const settings = app.status ? app.status.settings : {};
    if (!disk || !disk.total) {
        el.innerHTML = `<div class="empty-state" style="padding:20px">${escapeHtml((disk && disk.error) || 'The storage folder is not there yet')}</div>`;
        return;
    }
    const others = Math.max(0, disk.used - totals.size);
    document.getElementById('disk-hint').textContent = settings.storage_path || '';
    el.innerHTML = `<div class="meter" title="The disk">
            <i style="width:${totals.size / disk.total * 100}%;background:var(--rec)"></i>
            <i style="width:${others / disk.total * 100}%;background:var(--muted-text-color)"></i></div>
        <div class="meter-legend"><span><i style="background:var(--rec)"></i>Rewind ${fmtBytes(totals.size)}</span>
            <span><i style="background:var(--muted-text-color)"></i>Other ${fmtBytes(others)}</span>
            <span><i style="background:var(--grid-color)"></i>Free ${fmtBytes(disk.free)}</span></div>
        <div style="margin-top:12px">
            <div class="info-row"><span class="info-label">Kept for</span><span class="info-value">${settings.keep_days ? `${num(settings.keep_days)} days` : 'forever'}</span></div>
            <div class="info-row"><span class="info-label">Size limit</span><span class="info-value">${settings.max_gb ? `${num(settings.max_gb, settings.max_gb % 1 ? 1 : 0)} GB (${num(totals.size / (settings.max_gb * 1024 ** 3) * 100)}% used)` : 'none'}</span></div>
            <div class="info-row"><span class="info-label">Oldest event</span><span class="info-value">${totals.oldest ? fmtDate(totals.oldest) : '–'}</span></div>
        </div>`;
}

// Each camera reports its battery at its own moments: one x axis for all, each line carrying its last level
function renderBattery(data) {
    const names = Object.fromEntries(app.cameras.map(c => [c.id, c.name]));
    const ids = Object.keys(data.cameras).filter(id => data.cameras[id].length);
    const now = Math.floor(Date.now() / 1000);
    const xs = [...new Set(ids.flatMap(id => data.cameras[id].map(p => p[0])).concat([now]))].sort((a, b) => a - b);
    const series = ids.map((id, n) => {
        const points = data.cameras[id];
        let i = 0, last = null;
        const values = xs.map(x => {
            while (i < points.length && points[i][0] <= x) { last = points[i][1]; i++; }
            return last;
        });
        return {name: names[id] || 'Camera', color: BATTERY_COLORS[n % BATTERY_COLORS.length], values};
    });
    document.getElementById('battery-legend').innerHTML = series.map(s => `<span><i class="line" style="background:${s.color}"></i>${escapeHtml(s.name)}</span>`).join('');
    lineChart(document.getElementById('chart-battery'), {
        x: xs,
        series: series.length ? series : [{name: '', color: 'var(--series-1)', values: []}],
        height: 200, zero: true,
        xTicks: xs.length > 1 ? timeTicks(xs, 5, t => new Date(t * 1000).toLocaleDateString([], {day: 'numeric', month: 'short'})) : [],
        formatX: t => `${fmtDate(t)} ${fmtShortTime(t)}`,
        formatY: v => `${num(v)}%`,
        empty: 'No camera with a battery level yet: the levels are logged from now on',
    });
}

onTab('insights', () => { buildInsRange(); if (app.status) loadInsights(); });
onLibraryChange(() => { if (app.tab === 'insights') loadInsights(); });
