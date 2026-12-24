// GoodWe dashboard - Devices view: what each device in the house draws, learned from the steps in the
// house's power, approved by the user, and the day's energy flow down to those devices.

let dev = null;
let devFlow = null;
let devDate = todayIso();
let devTimer = null;

const DEV_REASONS = {
    few: d => d.moments ? `${devMoves(d)} ${d.moments} time${d.moments === 1 ? '' : 's'} so far, needs ${dev.min_moments}` : isTracker(d) ? 'nothing usable yet' : 'not switched yet',
    small: () => 'too little to see',
    varies: () => 'the steps differ too much',
};
const devPower = d => d.manual_w || d.watts;
const isRun = d => d.key.startsWith('run:');
const isTracker = d => d.key.startsWith('device_tracker.');
const devMoves = d => isTracker(d) ? 'came or went' : 'switched';
const devFull = d => d.full ? '<br><small>at full brightness</small>' : '';

async function loadDevices() {
    try {
        dev = await api('devices');
        renderDevices();
    } catch (e) {
        toast(e.message, 'error');
    }
}

async function loadDevFlow() {
    document.getElementById('dev-nav').innerHTML = dateNavHtml('devNav', devDate);
    const day = devDate;
    try {
        const flow = await api(`devices/flow?date=${day}`);
        if (day !== devDate) return;  // the user moved on
        devFlow = flow;
        drawDevSankey();
        renderRooms();
    } catch (e) {
        document.getElementById('dev-sankey').innerHTML = `<div class="empty-state">${escapeHtml(e.message)}</div>`;
    }
}

function devNav(delta) {
    devDate = delta === 0 ? todayIso() : shiftDate(devDate, delta);
    if (devDate > todayIso()) devDate = todayIso();
    loadDevFlow();
}

async function devPost(body, done) {
    try {
        dev = await api('devices', {method: 'POST', body});
        renderDevices();
        if (done) toast(done, 'success');
        // The app works the energy out right after this
        setTimeout(() => { if (activeTab === 'devices') { loadDevices(); loadDevFlow(); } }, 4000);
    } catch (e) {
        toast(e.message, 'error');
    }
}

// ---------------------------------------------------------------------
// The lists
// ---------------------------------------------------------------------
const devIndex = {};  // the keys hold entity ids: kept out of the HTML
function devRef(d) {
    const id = `d${Object.keys(devIndex).length}`;
    devIndex[id] = d;
    return id;
}
function devNameHtml(d) {
    return `${escapeHtml(d.name)}${d.area ? `<br><small>${escapeHtml(d.area)}</small>` : ''}`;
}
const devTable = (head, rows) => `<table class="dev-table"><thead><tr>${head}</tr></thead><tbody>${rows.join('')}</tbody></table>`;

function renderDevices() {
    Object.keys(devIndex).forEach(k => delete devIndex[k]);
    const by = status => dev.devices.filter(d => d.status === status);
    const suggested = by('suggested').sort((a, b) => (devPower(b) || 0) - (devPower(a) || 0)), approved = by('approved'), ignored = by('ignored');
    const show = (id, on) => { document.getElementById(id).hidden = !on; };

    let text, button = '';
    if (!dev.available) {
        text = 'This works only when the app runs in Home Assistant, which knows your lights and switches.';
    } else if (!dev.learning) {
        text = `<b>See what each device uses, without a power sensor on it.</b><br>Every time something is switched, the power of your house steps up or down. The app compares those steps with your lights, switches, fans, media players and trackers (home or away) in Home Assistant, and suggests what each of them draws. You approve what counts. Everything stays on your own system.`;
        button = `<button type="button" class="btn btn-primary" onclick="devPost({learning: true})">Start learning</button>`;
    } else {
        text = dev.busy ? `${escapeHtml(dev.busy)}…`
            : dev.error ? `<span class="sb-warn">${escapeHtml(dev.error)}</span> The app tries again within the hour.`
                : dev.looked_at ? `Learning is on. Looked ${fmtAgo(dev.looked_at)}, and again every day.` : 'Learning is on.';
        button = `<button type="button" class="btn" onclick="devPost({look: true})"${dev.busy ? ' disabled' : ''}>Look now</button>
            <button type="button" class="btn" onclick="devPost({learning: false})">Stop learning</button>`;
    }
    document.getElementById('dev-intro').innerHTML = `<div class="panel" style="margin-bottom:14px"><div class="panel-body dev-intro"><div class="text">${text}</div><div class="detail-actions">${button}</div></div></div>`;

    show('dev-flow-panel', approved.length > 0);
    show('dev-suggested-panel', suggested.length > 0 || (dev.learning && dev.looked_at && !approved.length));
    document.getElementById('dev-suggested').innerHTML = suggested.length ? devTable(
        '<th>Device</th><th class="n">Draws</th><th class="wide">Based on</th><th></th>',
        suggested.map(d => {
            const id = devRef(d);
            return `<tr><td>${devNameHtml(d)}</td>
                <td class="n">${d.sensor ? 'measured' : `${fmtW(d.watts)}<br><small>± ${num(d.margin)} W</small>${devFull(d)}`}</td>
                <td class="wide"><small>${d.sensor ? `its own sensor, ${escapeHtml(d.sensor)}` : `${devMoves(d)} ${d.moments} times${d.entities.length > 1 ? ', always together' : ''}`}</small></td>
                <td class="act"><button type="button" class="btn btn-small btn-primary" onclick="devApprove('${id}')">Approve</button><button type="button" class="btn btn-small" onclick="devEdit('${id}')">Change</button><button type="button" class="btn btn-small" onclick="devIgnore('${id}')">Ignore</button></td></tr>`;
        })) : '<div class="empty-state" style="padding:20px">Nothing stands out yet. A device needs to be switched a number of times first.</div>';

    show('dev-approved-panel', approved.length > 0 || (dev.available && dev.learning));
    document.getElementById('dev-add').innerHTML = dev.available ? '<button type="button" class="btn btn-small" onclick="devAdd()">Add a device with a power sensor</button><button type="button" class="btn btn-small" onclick="markOpen()">Mark an appliance without a switch</button>' : '';
    const total = approved.reduce((a, d) => a + (d.now || 0), 0);
    document.getElementById('dev-approved-hint').textContent = !approved.length ? '' : `${fmtW(total)} now, of ${fmtW(app.data.load_ptotal)} in the house`;
    renderRooms();
    document.getElementById('dev-approved').innerHTML = !approved.length ? '<div class="empty-state" style="padding:20px">Nothing approved yet</div>' : devTable(
        '<th>Device</th><th class="n">Now</th><th class="n">Today</th><th class="n wide">On today</th><th class="n wide">Draws</th><th></th>',
        approved.sort((a, b) => ((b.today || {}).kwh || 0) - ((a.today || {}).kwh || 0) || a.name.localeCompare(b.name)).map(d => {
            const id = devRef(d), t = d.today || {};
            return `<tr><td>${devNameHtml(d)}</td>
                <td class="n">${missing(d.now) ? '–' : d.now > 0 ? fmtW(d.now) : 'off'}</td>
                <td class="n">${fmtKwh(t.kwh)}</td><td class="n wide">${missing(t.hours) ? '–' : `${num(t.hours, 1)} h`}</td>
                <td class="n wide">${d.sensor ? 'measured' : `${fmtW(devPower(d))}<br><small>${d.manual_w ? 'given by you' : `± ${num(d.margin)} W`}</small>${devFull(d)}`}</td>
                <td class="act"><button type="button" class="btn btn-small" onclick="devEdit('${id}')">Change</button><button type="button" class="btn btn-small" onclick="devIgnore('${id}')">Ignore</button></td></tr>`;
        }));

    show('dev-unsure-panel', dev.unsure.length > 0);
    renderUnsure();
    show('dev-ignored-panel', ignored.length > 0);
    document.getElementById('dev-ignored-title').textContent = `Ignored (${ignored.length})`;
    document.getElementById('dev-ignored').innerHTML = devTable('<th>Device</th><th></th>', ignored.map(d =>
        `<tr><td>${devNameHtml(d)}</td><td class="act"><button type="button" class="btn btn-small" onclick="devRestore('${devRef(d)}')">Bring back</button></td></tr>`));
}

// The day on screen per room; for today also what the room draws now
function renderRooms() {
    const rooms = devFlow && devFlow.rooms || [];
    document.getElementById('dev-rooms-panel').hidden = !rooms.length;
    if (!rooms.length) return;
    const today = devDate === todayIso(), now = {};
    if (today && dev) dev.devices.filter(d => d.status === 'approved').forEach(d => { const room = d.area || 'No room'; now[room] = (now[room] || 0) + (d.now || 0); });
    const most = Math.max(...rooms.map(r => r.kwh));
    document.getElementById('dev-rooms-hint').textContent = 'your devices only, without always on and not known';
    document.getElementById('dev-rooms').innerHTML = devTable(
        `<th>Room</th>${today ? '<th class="n">Now</th>' : ''}<th class="n">Energy</th><th class="bar wide"></th>`,
        rooms.map(r => `<tr><td>${escapeHtml(r.name)}<br><small>${r.devices} device${r.devices === 1 ? '' : 's'}</small></td>
            ${today ? `<td class="n">${missing(now[r.name]) ? '–' : fmtW(now[r.name])}</td>` : ''}<td class="n">${fmtKwh(r.kwh, 2)}</td>
            <td class="bar wide"><i style="width:${most ? r.kwh / most * 100 : 0}%"></i></td></tr>`));
}

const DEV_PAGE = 25;
let devPage = 0;

function devTurn(way) {
    devPage += way;
    renderUnsure();
    document.getElementById('dev-unsure-panel').scrollIntoView({block: 'start'});
}

function renderUnsure() {
    const wanted = document.getElementById('dev-search').value.trim().toLowerCase();
    const rows = dev.unsure.filter(d => !wanted || `${d.name} ${d.area} ${d.key}`.toLowerCase().includes(wanted));
    // The list gets shorter when one is approved or ignored
    const pages = Math.max(1, Math.ceil(rows.length / DEV_PAGE));
    devPage = Math.max(0, Math.min(devPage, pages - 1));
    const first = devPage * DEV_PAGE;
    document.getElementById('dev-unsure').innerHTML = rows.length ? devTable(
        '<th>Device</th><th>Why not</th><th></th>',
        rows.slice(first, first + DEV_PAGE).map(d => {
            const id = devRef(d);
            return `<tr><td>${devNameHtml(d)}</td><td><small>${DEV_REASONS[d.reason](d)}</small></td>
                <td class="act"><button type="button" class="btn btn-small" onclick="devEdit('${id}')">Give its power</button><button type="button" class="btn btn-small" onclick="devIgnore('${id}')">Ignore</button></td></tr>`;
        }))
        + (pages > 1 ? `<div class="dev-pager"><button type="button" class="btn btn-small" onclick="devTurn(-1)"${devPage ? '' : ' disabled'}>‹ Previous</button>
            <span>${first + 1}–${Math.min(first + DEV_PAGE, rows.length)} of ${rows.length}</span>
            <button type="button" class="btn btn-small" onclick="devTurn(1)"${devPage < pages - 1 ? '' : ' disabled'}>Next ›</button></div>` : '')
        : '<div class="empty-state" style="padding:20px">No device with that name</div>';
}

const devApprove = id => devPost({key: devIndex[id].key, status: 'approved'}, `${devIndex[id].name} approved`);
const devIgnore = id => devPost({key: devIndex[id].key, status: 'ignored'});
const devRestore = id => devPost({key: devIndex[id].key, status: 'suggested'});

// Name and power. A power given here is used as it is and no longer learned.
function devEdit(id) {
    const d = devIndex[id], isNew = !d.status, suggested = d.status === 'suggested';
    const learned = d.watts && d.reason === undefined, own = d.key.startsWith('sensor.'), run = isRun(d);
    const overlay = openModal({
        title: d.name,
        bodyHTML: `<div class="form-field"><label for="dev-name">Name</label><input class="input" id="dev-name" maxlength="60" value="${escapeHtml(d.name).replace(/"/g, '&quot;')}"></div>
            ${run ? `<div class="form-field"><label for="dev-area">Room</label><input class="input" id="dev-area" maxlength="60" value="${escapeHtml(d.area).replace(/"/g, '&quot;')}"></div><p class="panel-sub">It is recognised in the power of the house by the runs you marked. If it's wrong too often, ignore it and mark it again with more runs.</p>` : own ? `<p class="panel-sub">Its power is read from ${escapeHtml(d.sensor)}.</p>` : `
            ${devSensorField('Its own power sensor, if it has one', d.sensor || '')}
            <div id="dev-by-watts"><div class="form-field"><label for="dev-watts">${d.dimmable ? 'Power at full brightness, in watts' : isTracker(d) ? 'Power while home, in watts' : 'Power while on, in watts'}</label><input class="input" id="dev-watts" type="number" min="1" max="20000" step="any" inputmode="decimal" value="${d.manual_w || ''}" placeholder="${learned ? `learned: ${num(d.watts)}` : ''}"></div>
            <p class="panel-sub">Fill this in if you measured it or know it, for example from its label. The app then uses your number${learned ? '. Leave it empty to use what the app learned.' : '.'}</p></div>`}
            ${(d.entities || d.key.split(',')).length > 1 ? `<p class="panel-sub">These are always switched together, so this is their power together: ${(d.entities || d.key.split(',')).map(escapeHtml).join(', ')}</p>` : ''}`,
        footHTML: `<button type="button" class="btn" data-close>Cancel</button>
            <button type="button" class="btn btn-primary" data-save>${isNew || suggested ? 'Approve' : 'Save'}</button>`,
    });
    const watts = overlay.querySelector('#dev-watts'), sensor = overlay.querySelector('#dev-sensor');
    if (sensor) {
        const showWatts = () => { overlay.querySelector('#dev-by-watts').hidden = !!sensor.value.trim(); };
        sensor.addEventListener('input', showWatts);
        showWatts();
        devSensorList(overlay);
    }
    overlay.querySelector('[data-save]').addEventListener('click', () => {
        const chosen = sensor ? sensor.value.trim() : '';
        if (watts && !chosen && !watts.value && !learned) { toast('Fill in the power, or choose a sensor', 'error'); return; }
        const body = {key: d.key, status: 'approved', name: overlay.querySelector('#dev-name').value};
        if (sensor && chosen !== (d.sensor || '')) body.sensor = chosen;
        if (run) body.area = overlay.querySelector('#dev-area').value;
        if (watts && !chosen) body.watts = watts.value;
        devSave(body);
    });
}

// The dialog stays open when the app doesn't accept it, so nothing typed is lost
async function devSave(body) {
    try {
        dev = await api('devices', {method: 'POST', body});
    } catch (e) { toast(e.message, 'error'); return; }
    closeModal();
    renderDevices();
    toast('Saved', 'success');
    setTimeout(() => { if (activeTab === 'devices') { loadDevices(); loadDevFlow(); } }, 4000);
}

const devSensorField = (label, value) => `<div class="form-field"><label for="dev-sensor">${label}</label>
    <input class="input" id="dev-sensor" list="dev-sensors" autocomplete="off" spellcheck="false" placeholder="sensor.bitaxe_power" value="${escapeHtml(value)}"><datalist id="dev-sensors"></datalist></div>`;

async function devSensorList(overlay) {
    try {
        const data = await api('devices/power-sensors');
        overlay.querySelector('#dev-sensors').innerHTML = data.sensors.map(s =>
            `<option value="${s.id}">${escapeHtml(s.name)}${s.area ? `, ${escapeHtml(s.area)}` : ''}</option>`).join('');
    } catch (e) { /* typing its name works too */ }
}

// Something with a power sensor but no switch the app could find it by, such as a miner
function devAdd() {
    const overlay = openModal({
        title: 'Add a device with a power sensor',
        bodyHTML: `${devSensorField('Power sensor', '')}
            <div class="form-field"><label for="dev-name">Name</label><input class="input" id="dev-name" maxlength="60" placeholder="the name of the sensor"></div>
            <p class="panel-sub">The app reads this sensor, so a power that changes all the time is followed. A miner that is in the app's options is counted already.</p>`,
        footHTML: `<button type="button" class="btn" data-close>Cancel</button><button type="button" class="btn btn-primary" data-save>Add</button>`,
    });
    devSensorList(overlay);
    overlay.querySelector('[data-save]').addEventListener('click', () => {
        const sensor = overlay.querySelector('#dev-sensor').value.trim();
        if (!sensor) { toast('Choose a sensor', 'error'); return; }
        devSave({add_sensor: sensor, name: overlay.querySelector('#dev-name').value});
    });
}

// ---------------------------------------------------------------------
// The day's energy: where it came from, the home, and the devices in it
// ---------------------------------------------------------------------
const DEV_MOST = 16;

function drawDevSankey() {
    const el = document.getElementById('dev-sankey');
    const W = Math.floor(el.clientWidth);
    if (!devFlow || W < 50) return;
    const L = devFlow.links, small = W < 640;
    const kinds = {
        measured: {name: 'Measured', color: cssVar('--series-3')}, marked: {name: 'Recognised from your marks', color: cssVar('--solar')}, learned: {name: 'Learned or given by you', color: cssVar('--load')},
        miner: {name: 'Miners', color: cssVar('--miners')}, always: {name: 'Always on', color: cssVar('--soc')}, other: {name: 'Not known', color: cssVar('--idle')},
    };
    const colors = {solar: cssVar('--solar'), battery: cssVar('--bat-dis'), grid: cssVar('--grid-imp'), home: cssVar('--load'), batt: cssVar('--bat-chg'), export: cssVar('--grid-exp')};
    const flows = [
        ['solar', 'home', L.solar_load], ['battery', 'home', L.batt_load], ['grid', 'home', L.grid_load],
        ['solar', 'batt', L.solar_batt], ['grid', 'batt', L.grid_batt], ['solar', 'export', L.solar_grid],
    ].filter(f => f[2] > 0.005);
    if (!flows.length) { el.innerHTML = '<div class="empty-state">No energy recorded for this day</div>'; document.getElementById('dev-legend').innerHTML = ''; return; }

    // The smallest devices share one line, so the rest stays readable
    let parts = devFlow.devices.filter(p => p.kwh >= 0.0005);
    const named = parts.filter(p => p.kind !== 'always' && p.kind !== 'other');
    if (named.length > DEV_MOST) {
        const rest = named.slice(DEV_MOST - 1);
        parts = [...named.slice(0, DEV_MOST - 1), {kind: 'learned', name: `${rest.length} smaller ones`, kwh: rest.reduce((a, p) => a + p.kwh, 0)},
            ...parts.filter(p => p.kind === 'always' || p.kind === 'other')];
    }
    const sum = (i, key) => flows.reduce((a, f) => a + (f[i] === key ? f[2] : 0), 0);
    const node = (key, name, i) => ({key, name, v: sum(i, key), color: colors[key], out: 0, in: 0});
    const left = [node('solar', 'Solar', 0), node('battery', 'Battery', 0), node('grid', 'Grid', 0)].filter(n => n.v > 0);
    const mid = [node('home', 'Home', 1), node('batt', 'To battery', 1), node('export', 'Exported', 1)].filter(n => n.v > 0);
    const right = parts.map(p => ({...p, v: p.kwh, color: kinds[p.kind].color, in: 0}));
    const home = mid.find(n => n.key === 'home');

    const nodeW = small ? 10 : 14, gap = 12, line = small ? 32 : 24, top = 22;
    const H = Math.max(small ? 300 : 340, right.length * line + 2 * top);
    const total = left.reduce((a, n) => a + n.v, 0);
    let scale = Math.min((H - 2 * top - gap * (left.length - 1)) / total, (H - 2 * top - 28 * (mid.length - 1)) / total) * 0.92;
    // Every device gets at least the height of its label
    const slot = n => Math.max(n.v * scale + 6, line), slots = () => right.reduce((a, n) => a + slot(n), 0);
    while (slots() > H - top && scale > 0.01) scale *= 0.96;
    const labelL = small ? 58 : 130, labelR = small ? 118 : 270;
    const place = (nodes, x, space) => {
        const used = nodes.reduce((a, n) => a + n.v * scale, 0) + space * (nodes.length - 1);
        let y = (H - used) / 2;
        nodes.forEach(n => { n.x = x; n.y = y; n.h = Math.max(n.v * scale, 1.5); y += n.v * scale + space; });
    };
    place(left, labelL, gap);
    place(mid, labelL + (W - labelL - labelR) * (small ? 0.42 : 0.4), 28);
    let y = (H - slots()) / 2;
    right.forEach(n => {
        n.x = W - labelR - nodeW;
        n.ly = y + slot(n) / 2;
        n.h = Math.max(n.v * scale, 1.5);
        n.y = n.ly - n.h / 2;
        y += slot(n);
    });

    let defs = '', ribbons = '';
    const ribbon = (a, b, v, title) => {
        const h = v * scale, y0 = a.y + a.out, y1 = b.y + b.in, x0 = a.x + nodeW, x1 = b.x, mx = (x0 + x1) / 2, i = ribbons.length;
        a.out += h; b.in += h;
        defs += `<linearGradient id="dev-g${i}" x1="0" x2="1" y1="0" y2="0"><stop offset="0" stop-color="${a.color}"/><stop offset="1" stop-color="${b.color}"/></linearGradient>`;
        const t = Math.max(h, 1);
        ribbons += `<path class="ribbon" fill="url(#dev-g${i})" data-tip="${escapeHtml(title).replace(/"/g, '&quot;')}" data-value="${v}" d="M${x0},${y0} C${mx},${y0} ${mx},${y1} ${x1},${y1} L${x1},${y1 + t} C${mx},${y1 + t} ${mx},${y0 + t} ${x0},${y0 + t} Z"></path>`;
    };
    flows.forEach(([s, t, v]) => { const a = left.find(n => n.key === s), b = mid.find(n => n.key === t); ribbon(a, b, v, `${a.name} → ${b.name}`); });
    if (home) { home.out = 0; right.forEach(n => ribbon(home, n, n.v, n.name)); }

    const rect = n => `<rect x="${n.x}" y="${n.y}" width="${nodeW}" height="${n.h}" rx="2" fill="${n.color}"/>`;
    const label = (x, y, anchor, name, value) => small
        ? `<text class="node-label" x="${x}" y="${y - 2}" text-anchor="${anchor}">${name}</text><text class="node-value" x="${x}" y="${y + 12}" text-anchor="${anchor}">${value}</text>`
        : `<text class="node-label" x="${x}" y="${y + 4}" text-anchor="${anchor}">${name}  <tspan class="node-value">${value}</tspan></text>`;
    const short = name => { const most = small ? 15 : 24; return escapeHtml(name.length > most ? name.slice(0, most - 1).trimEnd() + '…' : name); };
    el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="The day's energy, down to the devices"><defs>${defs}</defs>${ribbons}
        ${left.map(n => rect(n) + label(n.x - 8, n.y + n.h / 2, 'end', n.name, `${num(n.v, small ? 1 : 2)}${small ? '' : ' kWh'}`)).join('')}
        ${mid.map(n => rect(n) + `<text class="node-label" x="${n.x + nodeW / 2}" y="${n.y - 6}" text-anchor="middle">${n.name} <tspan class="node-value">${num(n.v, small ? 1 : 2)}${small ? '' : ' kWh'}</tspan></text>`).join('')}
        ${right.map(n => rect(n) + label(n.x + nodeW + 10, n.ly, 'start', short(n.name), `${fmtKwh(n.v, 2)} · ${num(n.v / home.v * 100)}%`)).join('')}</svg>`;
    el.querySelectorAll('.ribbon').forEach(r => {
        r.addEventListener('pointermove', e => showTip(e.clientX, e.clientY, r.dataset.tip, [{value: fmtKwh(Number(r.dataset.value), 2), name: `${num(Number(r.dataset.value) / total * 100)}% of the day`}]));
        r.addEventListener('pointerleave', hideTip);
    });
    document.getElementById('dev-legend').innerHTML = legendHtml(Object.keys(kinds).filter(k => parts.some(p => p.kind === k)).map(k => kinds[k]));
}

let devResize = null;
window.addEventListener('resize', () => { clearTimeout(devResize); devResize = setTimeout(() => { if (activeTab === 'devices') drawDevSankey(); }, 150); });
new MutationObserver(() => { if (activeTab === 'devices') drawDevSankey(); }).observe(document.documentElement, {attributeFilter: ['data-theme']});

onTab('devices', () => {
    loadDevices().then(loadDevFlow);
    clearInterval(devTimer);
    let round = 0;
    devTimer = setInterval(() => {
        if (activeTab !== 'devices') { clearInterval(devTimer); return; }
        if (document.hidden) return;
        // Not under someone's fingers: a list that is redrawn while they type or decide
        if (!document.getElementById('modal-root').innerHTML && document.activeElement !== document.getElementById('dev-search')) loadDevices();
        if (++round % 8 === 0 && devDate === todayIso()) loadDevFlow();
    }, 15000);
});
