// Toon dashboard - Program: the preset temperatures and the week program, changed as on the Toon itself.
// The Toon stores the week as switch times; each preset lasts until the next one, around the week.

const PROGRAM_PRESETS = [0, 1, 2, 3];
const PRESET_KEYS = {0: 'preset_comfort', 1: 'preset_home', 2: 'preset_sleep', 3: 'preset_away'};
const PRESET_ICONS = {
    0: '<path d="M5 11V8a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v3"/><path d="M3 13a2 2 0 0 1 4 0v2h10v-2a2 2 0 0 1 4 0v5H3z"/><path d="M6 18v2M18 18v2"/>',
    1: '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
    2: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
    3: '<path d="M9 4H5v16h4"/><path d="M14 8l4 4-4 4"/><path d="M18 12H9"/>',
};
// The limits of the Toon's own program screen; the server checks them too
const DAY_MIN = 1440;
const WEEK_MIN = 7 * DAY_MIN;
const MAX_PER_DAY = 6;
const MINUTE_STEP = 10;
const MIN_GAP = 30;

const prog = {
    loaded: false, loading: false, error: null, saving: null,
    presets: {}, presetsEdit: {},
    program: [], edit: [],
    day: (new Date().getDay() + 6) % 7,
    copyTo: new Set(),
    nextId: 1,
};

const presetColor = state => `var(--preset-${state})`;
const dayName = (day, style) => new Date(2024, 0, 1 + day).toLocaleDateString([], {weekday: style || 'long'});
const hhmm = minute => `${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`;
const weekMinute = p => p.day * DAY_MIN + p.minute;
const todayIndex = () => (new Date().getDay() + 6) % 7;
const nowWeekMinute = () => { const d = new Date(); return todayIndex() * DAY_MIN + d.getHours() * 60 + d.getMinutes(); };
const canEdit = () => app.status && app.status.connected && !app.status.config.read_only;

function withIds(points) { return points.map(p => ({...p, id: prog.nextId++})); }
function sortedEdit() { return [...prog.edit].sort((a, b) => weekMinute(a) - weekMinute(b)); }
const programKey = points => JSON.stringify([...points].sort((a, b) => weekMinute(a) - weekMinute(b)).map(p => [p.day, p.minute, p.state]));
const programDirty = () => programKey(prog.edit) !== programKey(prog.program);
const presetsDirty = () => PROGRAM_PRESETS.some(s => prog.presetsEdit[s] !== prog.presets[s]);

// The preset running at a minute of the week: the last switch time at or before it, around the week
function stateAt(points, minute) {
    if (!points.length) return null;
    let found = points[points.length - 1];
    for (const p of points) if (weekMinute(p) <= minute) found = p;
    return found;
}

// A day as blocks from 00:00 to 24:00, the first carried over from the day before
function dayBlocks(points, day) {
    const start = day * DAY_MIN;
    const carried = stateAt(points, start - 1 < 0 ? WEEK_MIN - 1 : start - 1);
    const own = points.filter(p => p.day === day && p.minute > 0);
    const atMidnight = points.find(p => p.day === day && p.minute === 0);
    const first = atMidnight || carried;
    if (!first) return [];
    const starts = [{minute: 0, state: first.state, point: atMidnight || null}, ...own.map(p => ({minute: p.minute, state: p.state, point: p}))];
    return starts.map((b, i) => ({...b, end: i + 1 < starts.length ? starts[i + 1].minute : DAY_MIN}));
}

// Hours per preset in a week
function weekShares(points) {
    const hours = {0: 0, 1: 0, 2: 0, 3: 0};
    points.forEach((p, i) => {
        const next = points[(i + 1) % points.length];
        let span = weekMinute(next) - weekMinute(p);
        if (span <= 0) span += WEEK_MIN;
        if (points.length === 1) span = WEEK_MIN;
        hours[p.state] += span / 60;
    });
    return hours;
}

// The same checks as the server, so a problem shows before saving
function programProblems(points) {
    const problems = [];
    if (new Set(points.map(p => p.state)).size < 2) problems.push('A week program needs at least two presets. Turn the program off on the Dashboard to keep one temperature.');
    const sorted = [...points].sort((a, b) => weekMinute(a) - weekMinute(b));
    const tooClose = new Set();
    sorted.forEach((p, i) => {
        const next = sorted[(i + 1) % sorted.length];
        if (sorted.length > 1 && (weekMinute(next) - weekMinute(p) + WEEK_MIN) % WEEK_MIN < MIN_GAP) { tooClose.add(p.id); tooClose.add(next.id); }
    });
    if (tooClose.size) problems.push(`Switch times must be at least ${MIN_GAP} minutes apart.`);
    for (let d = 0; d < 7; d++) {
        if (points.filter(p => p.day === d).length > MAX_PER_DAY) problems.push(`${dayName(d)} has more than ${MAX_PER_DAY} switch times.`);
    }
    return {problems, tooClose};
}

// =====================================================================
// Loading and saving
// =====================================================================
async function loadProgram(force) {
    if (prog.loading || (!force && prog.loaded && (programDirty() || presetsDirty()))) return renderProgram();
    prog.loading = true;
    renderProgram();
    try {
        const data = await api('program');
        prog.presets = Object.fromEntries(PROGRAM_PRESETS.map(s => [s, data.presets[s]]));
        prog.presetsEdit = {...prog.presets};
        prog.program = withIds(data.program);
        prog.edit = prog.program.map(p => ({...p}));
        prog.loaded = true;
        prog.error = null;
    } catch (e) {
        prog.error = e.message;
    }
    prog.loading = false;
    renderProgram();
}

async function savePresets() {
    const changed = Object.fromEntries(PROGRAM_PRESETS.filter(s => prog.presetsEdit[s] !== prog.presets[s]).map(s => [s, prog.presetsEdit[s]]));
    if (!Object.keys(changed).length) return;
    prog.saving = 'presets';
    renderProgram();
    try {
        await apiPost('presets', changed);
        prog.presets = {...prog.presetsEdit};
        toastOk('Presets saved on the Toon');
        setTimeout(() => loadStatus().catch(() => {}), 1500);
    } catch (e) {
        toast(e.message);
    }
    prog.saving = null;
    renderProgram();
}

async function saveProgram() {
    const points = sortedEdit();
    if (programProblems(points).problems.length) return;
    const ok = await confirmDialog({
        title: 'Save the week program?',
        message: `The Toon follows the new program from now on, ${points.length} switch times a week. Its own screen shows it too.`,
        confirmLabel: 'Save program',
    });
    if (!ok) return;
    prog.saving = 'program';
    renderProgram();
    try {
        await apiPost('program', points.map(({day, minute, state}) => ({day, minute, state})));
        prog.saving = null;
        toastOk('Week program saved on the Toon');
        await loadProgram(true);
        setTimeout(() => loadStatus().catch(() => {}), 1500);
        return;
    } catch (e) {
        toast(e.message);
    }
    prog.saving = null;
    renderProgram();
}

function toastOk(message) {
    const el = document.createElement('div');
    el.className = 'toast success';
    el.textContent = message;
    document.getElementById('toast-root').appendChild(el);
    setTimeout(() => el.remove(), 3000);
}

// =====================================================================
// Editing
// =====================================================================
function stepPreset(state, direction) {
    const next = Math.round(((prog.presetsEdit[state] ?? 18) + direction * SETPOINT_STEP) / SETPOINT_STEP) * SETPOINT_STEP;
    prog.presetsEdit[state] = Math.min(SETPOINT_MAX, Math.max(SETPOINT_MIN, next));
    renderPresets();
}
function undoPresets() { prog.presetsEdit = {...prog.presets}; renderPresets(); }
function undoProgram() { prog.edit = prog.program.map(p => ({...p})); prog.copyTo.clear(); renderWeekAndDay(); }

function selectDay(day) {
    prog.day = day;
    prog.copyTo.clear();
    renderWeekAndDay();
}

function setSwitchTime(id, text) {
    const point = prog.edit.find(p => p.id === id);
    const match = /^(\d{1,2}):(\d{2})/.exec(text || '');
    if (!point || !match) return renderDay();
    const minute = Math.round((Number(match[1]) * 60 + Number(match[2])) / MINUTE_STEP) * MINUTE_STEP;
    point.minute = Math.min(DAY_MIN - MINUTE_STEP, Math.max(0, minute));
    renderWeekAndDay();
}
function setSwitchPreset(id, state) {
    const point = prog.edit.find(p => p.id === id);
    if (point) point.state = state;
    renderWeekAndDay();
}
function removeSwitch(id) {
    prog.edit = prog.edit.filter(p => p.id !== id);
    renderWeekAndDay();
}
function addSwitch() {
    const own = sortedEdit().filter(p => p.day === prog.day);
    const last = own[own.length - 1];
    const minute = last ? Math.min(DAY_MIN - MINUTE_STEP, last.minute + 60) : 7 * 60;
    const before = stateAt(sortedEdit(), prog.day * DAY_MIN + minute);
    const state = PROGRAM_PRESETS.find(s => !before || s !== before.state);
    prog.edit.push({day: prog.day, minute, state, id: prog.nextId++});
    renderWeekAndDay();
}
function toggleCopy(day) {
    if (prog.copyTo.has(day)) prog.copyTo.delete(day); else prog.copyTo.add(day);
    renderDay();
}
function copyDay() {
    const source = prog.edit.filter(p => p.day === prog.day);
    prog.edit = prog.edit.filter(p => !prog.copyTo.has(p.day));
    for (const day of prog.copyTo) source.forEach(p => prog.edit.push({day, minute: p.minute, state: p.state, id: prog.nextId++}));
    const count = prog.copyTo.size;
    prog.copyTo.clear();
    renderWeekAndDay();
    toastOk(`${dayName(prog.day)} copied to ${count} day${count === 1 ? '' : 's'}; save to send it to the Toon`);
}

// =====================================================================
// Drawing
// =====================================================================
function presetIcon(state) {
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PRESET_ICONS[state]}</svg>`;
}

function renderProgram() {
    const el = document.getElementById('program-body');
    if (!el) return;
    if (!prog.loaded) {
        el.innerHTML = `<div class="panel"><div class="panel-body"><p class="panel-sub">${prog.error
            ? `Cannot read the program from the Toon: ${escapeHtml(prog.error)} <button type="button" class="btn btn-small" onclick="loadProgram(true)">Try again</button>`
            : 'Reading the presets and the week program from the Toon…'}</p></div></div>`;
        return;
    }
    if (!el.querySelector('#pp-presets')) {
        el.innerHTML = `
            <div id="pp-note"></div>
            <div class="page-section"><span>Presets</span><small>the temperatures the week program and the preset buttons use</small></div>
            <div id="pp-presets"></div>
            <div class="page-section"><span>Week program</span><small id="pp-week-hint"></small></div>
            <div class="panel"><div class="panel-body" id="pp-week"></div></div>
            <div class="panel"><div class="panel-body" id="pp-day"></div></div>`;
    }
    renderNote();
    renderWeekAndDay();
}

function renderNote() {
    const el = document.getElementById('pp-note');
    if (!el) return;
    const note = !app.status || !app.status.connected
        ? '<div class="note warn" style="margin-bottom:10px">The Toon isn\'t connected. You can look, but changes can\'t be sent.</div>'
        : app.status.config.read_only ? '<div class="note" style="margin-bottom:10px">This app is set to read-only, so the program can\'t be changed here. Turn off <span class="mono">read_only</span> in the app\'s configuration to edit it.</div>' : '';
    if (el.innerHTML !== note) el.innerHTML = note;
}

function renderPresets() {
    const el = document.getElementById('pp-presets');
    if (!el) return;
    const editable = canEdit();
    const active = value('active_state');
    const shares = weekShares(sortedEdit());
    const total = Object.values(shares).reduce((a, b) => a + b, 0) || 1;
    const dirty = presetsDirty();
    el.innerHTML = `<div class="pp-grid">${PROGRAM_PRESETS.map(state => {
        const shown = prog.presetsEdit[state];
        const changed = shown !== prog.presets[state];
        const button = (dir, sign, limit) => `<button type="button" class="pp-step" aria-label="${dir < 0 ? 'Lower' : 'Raise'} ${PRESETS[state]}" ${!editable || shown === limit ? 'disabled' : ''} onclick="stepPreset(${state}, ${dir})">${sign}</button>`;
        return `<div class="pp-card${active === state ? ' running' : ''}${changed ? ' changed' : ''}" style="--pc:${presetColor(state)}">
            <div class="pp-head"><span class="pp-icon">${presetIcon(state)}</span><span class="pp-name">${PRESETS[state]}</span>${active === state ? '<span class="pp-live">now</span>' : ''}</div>
            <div class="pp-temp">${button(-1, '−', SETPOINT_MIN)}<b>${missing(shown) ? '–' : num(shown, 1)}<small>°C</small></b>${button(1, '+', SETPOINT_MAX)}</div>
            <div class="pp-foot">${changed ? `was ${fmtTemp(prog.presets[state])}` : `${num(shares[state], 0)} h a week`}</div>
            <div class="pp-share"><i style="width:${(shares[state] / total * 100).toFixed(1)}%"></i></div>
        </div>`;
    }).join('')}</div>
    <div class="pp-actions${dirty ? ' dirty' : ''}">
        <span class="panel-sub">${dirty ? 'Changed presets aren\'t on the Toon until you save them.' : 'The Toon\'s holiday temperature is set on the Toon itself.'}</span>
        <button type="button" class="btn" ${dirty && prog.saving !== 'presets' ? '' : 'disabled'} onclick="undoPresets()">Undo</button>
        <button type="button" class="btn btn-primary" ${dirty && editable && !prog.saving ? '' : 'disabled'} onclick="savePresets()">${prog.saving === 'presets' ? 'Saving…' : 'Save presets'}</button>
    </div>`;
}

function renderWeekAndDay() {
    renderWeek();
    renderDay();
    renderPresets();
}

function renderWeek() {
    const el = document.getElementById('pp-week');
    if (!el) return;
    const points = sortedEdit();
    const today = todayIndex();
    const now = nowWeekMinute();
    const temp = state => prog.presetsEdit[state];
    const axis = [0, 3, 6, 9, 12, 15, 18, 21, 24].map(h => `<span style="left:${h / 24 * 100}%">${String(h).padStart(2, '0')}</span>`).join('');
    const rows = [0, 1, 2, 3, 4, 5, 6].map(day => {
        const blocks = dayBlocks(points, day).map(b => {
            const width = (b.end - b.minute) / DAY_MIN * 100;
            // The label is fitted to the block once it's drawn, see fitLabels
            const label = `<span class="wk-label" data-short="${num(temp(b.state), 1)}°">${PRESETS[b.state]} <em>${num(temp(b.state), 1)}°</em></span>`;
            return `<div class="wk-block${b.point ? ' starts' : ''}" style="left:${b.minute / DAY_MIN * 100}%;width:${width}%;--pc:${presetColor(b.state)}"
                data-tip="${day}:${b.minute}:${b.end}:${b.state}">${label}</div>`;
        }).join('');
        const nowLine = day === today ? `<div class="wk-now" style="left:${(now - day * DAY_MIN) / DAY_MIN * 100}%"></div>` : '';
        const count = points.filter(p => p.day === day).length;
        return `<button type="button" class="wk-row${day === prog.day ? ' selected' : ''}${day === today ? ' today' : ''}" onclick="selectDay(${day})" aria-pressed="${day === prog.day}">
            <span class="wk-day"><b>${escapeHtml(dayName(day, 'short'))}</b><small>${count} switch${count === 1 ? '' : 'es'}</small></span>
            <span class="wk-track">${blocks}${nowLine}</span>
        </button>`;
    }).join('');
    const shares = weekShares(points);
    el.innerHTML = `
        <div class="chart-title"><span>The week</span><span class="hint">${programDirty() ? '<span class="pp-dot"></span>not saved yet' : 'as the Toon has it'}</span></div>
        <div class="wk">
            <div class="wk-axis"><span class="wk-day"></span><span class="wk-ticks">${axis}</span></div>
            ${rows}
        </div>
        <div class="legend pp-legend">${PROGRAM_PRESETS.map(s => `<span><i style="background:${presetColor(s)}"></i>${PRESETS[s]} ${fmtTemp(temp(s))} · ${num(shares[s], 0)} h</span>`).join('')}</div>`;
    document.getElementById('pp-week-hint').textContent = 'choose a day to change its switch times';
    fitLabels(el);
    el.querySelectorAll('.wk-block').forEach(block => {
        block.addEventListener('mousemove', e => {
            const [day, start, end, state] = block.dataset.tip.split(':').map(Number);
            showTip(e.clientX, e.clientY, `${dayName(day)} ${hhmm(start)}–${end === DAY_MIN ? '24:00' : hhmm(end)}`, [{color: presetColor(state), value: fmtTemp(temp(state)), name: PRESETS[state]}]);
        });
        block.addEventListener('mouseleave', hideTip);
    });
}

// A block shows its preset and temperature, or only the temperature, or nothing: whatever fits
function fitLabels(el) {
    el.querySelectorAll('.wk-block').forEach(block => {
        const label = block.querySelector('.wk-label');
        if (!label || block.scrollWidth <= block.clientWidth) return;
        label.textContent = label.dataset.short;
        if (block.scrollWidth > block.clientWidth) label.remove();
    });
}

function renderDay() {
    const el = document.getElementById('pp-day');
    if (!el) return;
    const editable = canEdit();
    const points = sortedEdit();
    const {problems, tooClose} = programProblems(points);
    const own = points.filter(p => p.day === prog.day);
    const startOfDay = own.length && own[0].minute === 0 ? null : stateAt(points, prog.day * DAY_MIN - 1 < 0 ? WEEK_MIN - 1 : prog.day * DAY_MIN - 1);
    const chips = point => PROGRAM_PRESETS.map(s => `<button type="button" class="pp-chip${point.state === s ? ' active' : ''}" style="--pc:${presetColor(s)}" ${editable ? '' : 'disabled'} aria-pressed="${point.state === s}" onclick="setSwitchPreset(${point.id}, ${s})">${PRESETS[s]}</button>`).join('');
    const rows = own.map(p => `<div class="pp-switch${tooClose.has(p.id) ? ' bad' : ''}" style="--pc:${presetColor(p.state)}">
        <input type="time" class="input pp-time" step="${MINUTE_STEP * 60}" value="${hhmm(p.minute)}" aria-label="Switch time" ${editable ? '' : 'disabled'} onchange="setSwitchTime(${p.id}, this.value)">
        <span class="pp-chips">${chips(p)}</span>
        <span class="pp-temp-small">${fmtTemp(prog.presetsEdit[p.state])}</span>
        <button type="button" class="pp-remove" aria-label="Remove this switch time" ${editable ? '' : 'disabled'} onclick="removeSwitch(${p.id})">✕</button>
    </div>`).join('');
    const days = [0, 1, 2, 3, 4, 5, 6].filter(d => d !== prog.day);
    const dirty = programDirty();
    el.innerHTML = `
        <div class="chart-title"><span>${escapeHtml(dayName(prog.day))}</span><span class="hint">at most ${MAX_PER_DAY} switch times, ${MINUTE_STEP}-minute steps, ${MIN_GAP} minutes apart</span></div>
        ${startOfDay ? `<div class="pp-carry" style="--pc:${presetColor(startOfDay.state)}"><span class="mono">00:00</span> starts in <b>${PRESETS[startOfDay.state]}</b> ${fmtTemp(prog.presetsEdit[startOfDay.state])}<small>from ${escapeHtml(dayName(startOfDay.day))} ${hhmm(startOfDay.minute)}</small></div>` : ''}
        <div class="pp-switches">${rows || '<p class="panel-sub">No switch times on this day: it keeps the preset it starts with.</p>'}</div>
        <div class="detail-actions" style="margin-top:10px">
            <button type="button" class="btn" ${editable && own.length < MAX_PER_DAY ? '' : 'disabled'} onclick="addSwitch()">+ Add a switch time</button>
        </div>
        <div class="pp-copy">
            <span class="filter-label">Copy to</span>
            <span class="tabs">${days.map(d => `<button type="button" class="tab chip${prog.copyTo.has(d) ? ' active' : ''}" ${editable ? '' : 'disabled'} onclick="toggleCopy(${d})">${escapeHtml(dayName(d, 'short'))}</button>`).join('')}</span>
            <button type="button" class="btn btn-small" ${editable && prog.copyTo.size ? '' : 'disabled'} onclick="copyDay()">Copy</button>
        </div>
        ${problems.length ? `<div class="note warn" style="margin-top:12px">${problems.map(escapeHtml).join('<br>')}</div>` : ''}
        <div class="pp-actions${dirty ? ' dirty' : ''}">
            <span class="panel-sub">${dirty ? 'The week program isn\'t on the Toon until you save it.' : 'Changes here go to the Toon only when you save.'}</span>
            <button type="button" class="btn" ${dirty && prog.saving !== 'program' ? '' : 'disabled'} onclick="undoProgram()">Undo</button>
            <button type="button" class="btn btn-primary" ${dirty && editable && !problems.length && !prog.saving ? '' : 'disabled'} onclick="saveProgram()">${prog.saving === 'program' ? 'Saving…' : 'Save program'}</button>
        </div>`;
}

onTab('program', () => loadProgram(false), () => {
    // The status refresh: the running preset and the now line move. The day editor is left alone, so a
    // time being typed keeps its focus.
    if (!prog.loaded) return;
    renderNote();
    renderPresets();
    renderWeek();
});

// Labels are fitted to the width, so draw the week again when that changes
let programResizeTimer = null;
window.addEventListener('resize', () => {
    clearTimeout(programResizeTimer);
    programResizeTimer = setTimeout(() => { if (activeTab === 'program' && prog.loaded) renderWeek(); }, 150);
});
