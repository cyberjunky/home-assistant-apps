// GoodWe dashboard - Devices view, marking an appliance without a switch: the user drags across a few of
// its runs in the graph of the house's power, and sees what the app finds with that before adding it.

let markDate = todayIso();
let markData = null;        // the graph of the day on screen
let markView = null;        // {from, to} of the graph, zoomed in
let markRuns = [];          // [[from, to], ...] what the user marked, over several days
let markResult = null;      // what the app makes of them
let markDrag = null;

const MARK_ZOOM = [{key: '24', label: '24 h'}, {key: '6', label: '6 h'}, {key: '2', label: '2 h'}, {key: '0.5', label: '30 min'}];
const MARK_PAD = {left: 44, right: 8, top: 10, bottom: 22}, MARK_H = 240;

function markOpen() {
    markRuns = [];
    markResult = null;
    markDate = todayIso();
    document.getElementById('mark-panel').hidden = false;
    markLoad();
    document.getElementById('mark-panel').scrollIntoView({behavior: 'smooth', block: 'start'});
}

function markClose() {
    document.getElementById('mark-panel').hidden = true;
}

async function markLoad() {
    document.getElementById('mark-nav').innerHTML = dateNavHtml('markNav', markDate);
    const day = markDate, el = document.getElementById('mark-chart');
    markData = null;
    markRender();
    el.innerHTML = '<div class="empty-state">Loading…</div>';
    try {
        const data = await api(`devices/power?date=${day}`);
        if (day !== markDate) return;  // the user moved on
        markData = data;
        markView = {from: data.start, to: data.end};
        markRender();
    } catch (e) {
        el.innerHTML = `<div class="empty-state">${escapeHtml(e.message)}</div>`;
    }
}

function markNav(delta) {
    markDate = delta === 0 ? todayIso() : shiftDate(markDate, delta);
    if (markDate > todayIso()) markDate = todayIso();
    markLoad();
}

// Show this many hours around a moment, within the day
function markZoom(hours, around) {
    if (!markData) return;
    const day = markData.end - markData.start, span = Math.min(hours * 3600, day);
    const from = Math.max(markData.start, Math.min(markData.end - span, around - span / 2));
    markView = {from, to: from + span};
    markRender();
}

function markMove(way) {
    if (!markView) return;
    const span = markView.to - markView.from;
    markZoom(span / 3600, (markView.from + markView.to) / 2 + way * span * 0.75);
}

const markLength = s => s < 5400 ? `${num(s / 60)} min` : `${num(s / 3600, 1)} h`;

function markRender() {
    const span = markView ? (markView.to - markView.from) / 3600 : 24;
    buildChips('mark-zoom', MARK_ZOOM, (MARK_ZOOM.find(z => Math.abs(Number(z.key) - span) < 0.1) || MARK_ZOOM[0]).key,
        key => markView && markZoom(Number(key), (markView.from + markView.to) / 2));
    document.getElementById('mark-hint').textContent = span > 6 ? 'click to zoom in' : 'drag across a run to mark it';
    document.getElementById('mark-list').innerHTML = markRuns.map(([a, b], i) =>
        `<button type="button" class="btn btn-small" onclick="markDrop(${i})" title="Remove this mark">${fmtDateTime(a)} · ${markLength(b - a)} ✕</button>`).join('');
    const r = markResult;
    document.getElementById('mark-result').innerHTML = !r ? '' : `<div class="facts" style="margin:10px 0">${factsGrid([
        fact('Power while on', `${fmtW(r.watts)} <small>± ${num(r.margin)} W</small>`),
        fact('A run takes', r.shortest === r.longest ? markLength(r.shortest) : `${markLength(r.shortest)} to ${markLength(r.longest)}`),
        fact('Your marks recognised', `${r.marks_found} of ${r.marks}`, r.marks_found < r.marks ? 'warn' : ''),
        fact('Runs found', `${num(r.runs.length)} <small>in ${num(r.days)} days</small>`),
    ], 4)}</div><p class="panel-sub">Check in the graph, also on other days, whether the runs that were found are right. If not, mark more runs and look again.</p>`;
    document.getElementById('mark-actions').innerHTML = `
        ${r ? `<input class="input" id="mark-name" maxlength="60" placeholder="Name, such as Kettle" aria-label="Name"><input class="input" id="mark-area" maxlength="60" placeholder="Room (optional)" aria-label="Room" list="mark-areas"><datalist id="mark-areas">${markAreas()}</datalist>
            <button type="button" class="btn btn-primary" onclick="markSave(this)">Add it</button>` : ''}
        <button type="button" class="btn${r ? '' : ' btn-primary'}" onclick="markLook(this)"${markRuns.length < 2 ? ' disabled' : ''}>${r ? 'Look again' : 'Look for more runs'}</button>
        <button type="button" class="btn" onclick="markClose()">Close</button>`;
    markDraw();
}

function markAreas() {
    const areas = new Set([...(dev ? dev.devices : []), ...(dev ? dev.unsure : [])].map(d => d.area).filter(Boolean));
    return [...areas].sort().map(a => `<option value="${escapeHtml(a).replace(/"/g, '&quot;')}"></option>`).join('');
}

function markDrop(index) {
    markRuns.splice(index, 1);
    markResult = null;
    markRender();
}

// Name and room typed so far stay when the panel is drawn again
function markTyped() {
    return ['mark-name', 'mark-area'].map(id => (document.getElementById(id) || {}).value || '');
}

async function markLook(button) {
    const [name, area] = markTyped();
    button.disabled = true;
    button.textContent = 'Looking…';
    try {
        markResult = await api('devices/appliance', {method: 'POST', body: {marks: markRuns}});
    } catch (e) {
        markResult = null;
        toast(e.message, 'error');
    }
    markRender();
    if (markResult) {
        document.getElementById('mark-name').value = name;
        document.getElementById('mark-area').value = area;
    }
}

async function markSave(button) {
    const [name, area] = markTyped();
    if (!name.trim()) { toast('Give the appliance a name', 'error'); return; }
    button.disabled = true;
    try {
        await api('devices/appliance', {method: 'POST', body: {marks: markRuns, name, area, save: true}});
    } catch (e) {
        toast(e.message, 'error');
        button.disabled = false;
        return;
    }
    toast(`${name.trim()} added`, 'success');
    markClose();
    loadDevices();
    setTimeout(() => { if (activeTab === 'devices') { loadDevices(); loadDevFlow(); } }, 4000);
}

// ---------------------------------------------------------------------
// The graph
// ---------------------------------------------------------------------
function markDraw() {
    const el = document.getElementById('mark-chart'), W = Math.floor(el.clientWidth);
    if (!markData || W < 50) return;
    const {from, to} = markView, plotW = W - MARK_PAD.left - MARK_PAD.right, plotH = MARK_H - MARK_PAD.top - MARK_PAD.bottom;
    const points = markData.points.filter(p => p[0] >= from - 60 && p[0] <= to + 60);
    if (points.length < 2) { el.innerHTML = '<div class="empty-state">No readings here</div>'; return; }
    const most = Math.max(100, ...points.map(p => p[1])), scale = axis(0, most, 4), top = scale.hi;
    const x = ts => MARK_PAD.left + (ts - from) / (to - from) * plotW, y = w => MARK_PAD.top + plotH - Math.max(0, w) / top * plotH;
    // More readings than pixels: the lowest and highest of each pixel, so no short run disappears
    const columns = new Map();
    points.forEach(p => {
        const key = Math.round(x(p[0]));
        const c = columns.get(key);
        if (!c) columns.set(key, {first: p, low: p, high: p, last: p}); else { if (p[1] < c.low[1]) c.low = p; if (p[1] > c.high[1]) c.high = p; c.last = p; }
    });
    const drawn = [];
    columns.forEach(c => [...new Set([c.first, c.low, c.high, c.last])].sort((a, b) => a[0] - b[0]).forEach(p => drawn.push(p)));
    let line = '', before = null;
    drawn.forEach(p => { line += `${!before || p[0] - before > 300 ? 'M' : 'L'}${x(p[0]).toFixed(1)},${y(p[1]).toFixed(1)}`; before = p[0]; });
    const band = (a, b, cls, title) => b < from || a > to ? '' : `<rect class="${cls}" x="${x(Math.max(a, from))}" y="${MARK_PAD.top}" width="${Math.max(2, x(Math.min(b, to)) - x(Math.max(a, from)))}" height="${plotH}"><title>${escapeHtml(title)}</title></rect>`;
    const hours = (to - from) / 3600, step = [300, 600, 1800, 3600, 7200, 10800, 14400].find(s => (to - from) / s <= (W < 640 ? 5 : 10)) || 14400;
    let ticks = '';
    for (let t = Math.ceil((from - markData.start) / step) * step + markData.start; t <= to; t += step) ticks += `<text x="${x(t)}" y="${MARK_H - 6}" text-anchor="middle">${fmtTime(t)}</text>`;
    let grid = '';
    scale.values.forEach(w => { grid += `<line class="grid" x1="${MARK_PAD.left}" x2="${W - MARK_PAD.right}" y1="${y(w)}" y2="${y(w)}"/><text x="${MARK_PAD.left - 6}" y="${y(w) + 4}" text-anchor="end">${w >= 1000 ? `${num(w / 1000, 1)}k` : num(w)}</text>`; });
    el.innerHTML = `<svg viewBox="0 0 ${W} ${MARK_H}" height="${MARK_H}" role="img" aria-label="Power of the house, to mark runs in">${grid}${ticks}
        ${markData.runs.map(r => band(r.on, r.off, 'known', r.name)).join('')}
        ${markResult ? markResult.runs.map(([a, b]) => band(a, b, 'found', 'Found')).join('') : ''}
        ${markRuns.map(([a, b]) => band(a, b, 'mark', 'Your mark')).join('')}
        <path class="line" style="${hours > 6 ? 'stroke-width:1' : ''}" d="${line}"/><rect class="mark" id="mark-now" y="${MARK_PAD.top}" height="${plotH}" width="0"/></svg>`;
    document.getElementById('mark-legend').innerHTML = legendHtml([
        {name: 'House, without miners and known devices', color: cssVar('--load')}, {name: 'Your marks', color: cssVar('--grid-imp')},
        ...(markResult ? [{name: 'Found', color: cssVar('--solar')}] : []), ...(markData.runs.length ? [{name: 'Recognised already', color: cssVar('--idle')}] : []),
    ]);
}

(() => {
    const el = document.getElementById('mark-chart');
    const time = e => {
        const box = el.getBoundingClientRect(), plotW = box.width - MARK_PAD.left - MARK_PAD.right;
        const part = Math.max(0, Math.min(1, (e.clientX - box.left - MARK_PAD.left) / plotW));
        return Math.round(markView.from + part * (markView.to - markView.from));
    };
    el.addEventListener('pointerdown', e => {
        if (!markData || e.button) return;
        markDrag = {x: e.clientX, from: time(e)};
        el.setPointerCapture(e.pointerId);
    });
    el.addEventListener('pointermove', e => {
        const now = document.getElementById('mark-now');
        if (!markDrag || !now) return;
        const left = el.getBoundingClientRect().left;
        now.setAttribute('x', Math.min(markDrag.x, e.clientX) - left);
        now.setAttribute('width', Math.abs(e.clientX - markDrag.x));
    });
    el.addEventListener('pointerup', e => {
        if (!markDrag) return;
        const from = markDrag.from, to = time(e), moved = Math.abs(e.clientX - markDrag.x);
        markDrag = null;
        if (moved < 5) {
            const hours = (markView.to - markView.from) / 3600;
            if (hours > 0.6) markZoom(hours > 6 ? 2 : 0.5, to);
            return;
        }
        const run = [Math.min(from, to), Math.max(from, to)];
        // A new mark over an old one replaces it
        markRuns = [...markRuns.filter(([a, b]) => b <= run[0] || a >= run[1]), run].sort((a, b) => a[0] - b[0]);
        markResult = null;
        markRender();
    });
    el.addEventListener('pointercancel', () => { markDrag = null; markDraw(); });
    let resize = null;
    window.addEventListener('resize', () => { clearTimeout(resize); resize = setTimeout(markDraw, 150); });
    new MutationObserver(markDraw).observe(document.documentElement, {attributeFilter: ['data-theme']});
})();
