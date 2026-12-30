// GoodWe dashboard - Dashboard view: everything live. Tiles, the energy flow, the battery,
// the solar panels and strings, what the controller is doing, today's energy flow and charts.

let flowDiagram = null;
let flowScene = null;
const FLOW_VIEWS = [{key: 'simple', label: 'Simple'}, {key: 'scene', label: 'Scene'}];
let flowView = localStorage.getItem(LS + 'flow_view') === 'scene' ? 'scene' : 'simple';
let sankeyLoadedAt = 0;
let sankeyLoading = false;
let dashFlow = null;
let todayLoadedAt = 0;
let todayDay = null;
const lastHtml = {};

// Replace an element's HTML only when it changed (keeps hover and selection between polls)
function setHtml(id, html) {
    if (lastHtml[id] === html) return;
    document.getElementById(id).innerHTML = html;
    lastHtml[id] = html;
}

// What the battery control is doing, from the controller state: {kind, text, detail}
function holdInfo(c) {
    const floor = dod => `floor ${100 - dod}%`;
    if (c.full && c.full.running) return {kind: 'charging', text: 'Full charge', detail: `from the grid · until ${fmtTime(c.full.running.end)} at the latest`};
    if (c.auto_hold) {
        if (c.work_mode_general === false) return {kind: 'warn', text: 'Auto-hold paused', detail: `${c.work_mode_name || 'other'} mode`};
        if (c.held === true) return {kind: 'held', text: 'Held', detail: c.price_control ? 'auto-hold · dearer hours to come' : 'auto-hold · solar expected'};
        if (c.held === false) return {kind: 'discharging', text: 'Discharging allowed', detail: `auto-hold · ${floor(c.night_dod)}`};
        return {kind: 'idle', text: 'Auto-hold deciding', detail: 'first check within 5 minutes'};
    }
    const dod = c.dod_reported;
    if (dod === null || dod === undefined) return {kind: c.settings_error ? 'warn' : 'idle', text: 'Manual', detail: notReadText(c, 'DoD')};
    if (Number(dod) === 0) return {kind: 'held', text: 'Held', detail: 'manual · no discharge'};
    return {kind: 'discharging', text: 'Normal', detail: `manual · ${floor(Number(dod))}`};
}

// The settings (DoD, work mode, capacity) come from a settings read the controller does a minute
// after start: say whether it is still to come or failed
function notReadText(c, what) {
    return c.settings_error ? `${what} unknown: settings read failed, retrying` : `${what} not read yet`;
}

// The miners (surplus loads) together: null when none are configured
function minersInfo(c) {
    const m = (c && c.miners) || {};
    if (!m.enabled) return null;
    const name = escapeHtml(m.name || 'Miners');
    const count = (m.miners || []).length;
    if (m.on === null || m.on === undefined) {
        return {name, on: null, text: m.error ? '<span class="sb-warn">unknown</span>' : '<small>waiting for data</small>', detail: m.error ? escapeHtml(m.error) : ''};
    }
    const share = count > 1 ? `${m.running} of ${count} ` : '';
    return m.on
        ? {name, on: true, text: `${share}running <small>≈ ${fmtW(m.watts)}</small>`, detail: m.error ? escapeHtml(m.error) : ''}
        : {name, on: false, text: `${count > 1 ? 'all ' : ''}off`, detail: m.error ? escapeHtml(m.error) : ''};
}

// Each miner: running or not, its power, today, and auto (the app switches it) or manual
function renderDashMiners() {
    const c = app.control || {}, m = c.miners || {};
    const panel = document.getElementById('dash-miners-panel');
    panel.hidden = !m.enabled;
    if (!m.enabled) return;
    const today = Object.fromEntries(((todayDay && todayDay.miners) || []).map(r => [r.name, r]));
    const rows = (m.miners || []).map((u, i) => {
        const t = today[u.name] || {};
        const since = u.since ? ` <small>since ${fmtTime(u.since)}</small>` : '';
        const state = u.on === null || u.on === undefined
            ? `<span class="${u.error ? 'sb-warn' : 'muted'}">${u.error ? 'unknown' : 'waiting'}</span>`
            : u.on ? `<span class="state miners">running</span>${since}`
            : u.idle ? `<span class="state" title="Switched off, still drawing power: on, not mining">idle</span>${since}`
            : `<span class="muted">off</span>${since}`;
        const draw = u.expected_w ? `<small>${u.power_w ? 'rated' : 'learned'} ${fmtW(u.expected_w)}</small>` : '';
        const mode = u.auto === null
            ? '<small class="muted" title="No switch configured: only read">read only</small>'
            : `<label class="miner-auto" title="Auto: the app starts and stops it with the surplus">${switchHtml(`miner-auto-${i}`, u.auto, `minerAuto(${i}, ${!u.auto})`)} <small>${u.auto ? 'auto' : 'manual'}</small></label>`
              // Both buttons while the position isn't known; an unavailable switch answers with why it can't
              + (u.auto ? '' : (missing(u.switch_on) ? [true, false] : [!u.switch_on])
                  .map(on => ` <button type="button" class="btn btn-small" onclick="minerSwitch(${i}, ${on})">${on ? 'Start' : 'Stop'}</button>`).join(''));
        return `<tr>
            <td title="${escapeHtml([u.switch, u.sensor].filter(Boolean).join(' · '))}"><b>${escapeHtml(u.name)}</b>${u.error ? `<br><small class="sb-warn">${escapeHtml(u.error)}</small>` : ''}</td>
            <td>${state}</td>
            <td class="mono">${u.on || u.idle ? fmtW(u.watts) : u.on === false ? '0 W' : '–'}<br>${draw}</td>
            <td class="mono">${num(t.hours || 0, 1)} h<br><small>${fmtKwh(t.kwh || 0, 2)}</small></td>
            <td class="miner-mode">${mode}</td>
        </tr>`;
    }).join('');
    setHtml('dash-miners', `
        <div class="block-title"><span>Miners</span><span>${m.on ? `${m.running} running · ${fmtW(m.watts)}` : ''}</span></div>
        <table class="miners-table"><thead><tr><th>Miner</th><th>State</th><th>Power</th><th>Today</th><th>Switching</th></tr></thead>
        <tbody>${rows}</tbody></table>
        ${m.action ? `<div class="live-note">${escapeHtml(m.action)}</div>` : ''}`);
}

async function minerAuto(i, auto) {
    const u = ((app.control.miners || {}).miners || [])[i];
    if (!u) return;
    try {
        Object.assign(u, await api('miners/auto', {method: 'POST', body: {name: u.name, auto}}));
        renderDashMiners();
        toast(`${u.name}: ${auto ? 'auto, switched with the solar surplus' : 'manual, the app leaves it alone'}`, 'success');
    } catch (e) {
        toast(e.message, 'error');
    }
}

async function minerSwitch(i, on) {
    const u = ((app.control.miners || {}).miners || [])[i];
    if (!u) return;
    try {
        Object.assign(u, await api('miners/switch', {method: 'POST', body: {name: u.name, on}}));
        renderDashMiners();
        toast(`${u.name} switched ${on ? 'on' : 'off'}`, 'success');
    } catch (e) {
        toast(e.message, 'error');
    }
}

// Equivalent full cycles since recording began, from the commissioned capacity
function batteryCycles(d, c) {
    const capacity = Number(c.battery_capacity_kwh || 0);
    return capacity > 0 && !missing(d.e_bat_discharge_total) ? Number(d.e_bat_discharge_total) / capacity : null;
}

function renderDashTiles() {
    const d = app.data, c = app.control;
    if (!d || d.ppv === undefined) return setHtml('dash-tiles', '');
    const bs = batteryState(d), gs = gridState(d);
    const miners = minersInfo(c);
    const pbat = Number(d.pbattery1 || 0), pgrid = Number(d.pgrid || 0);
    const imp = Number(d.e_day_imp || 0);
    const self = selfSufficiency(d);
    const f = app.forecast;
    const money = (c.prices || {}).today;
    setHtml('dash-tiles', [
        tile('Solar', wUnit(d.ppv), `${fmtKwh(d.e_day, 2)} today${missing(f.today_kwh) ? '' : ` of ${fmtKwh(f.today_kwh, 1)} forecast`}`, 'solar'),
        tile('Battery', withUnit(num(d.battery_soc), '%'), bs === 'charging' ? `charging · ${fmtW(pbat)}` : bs === 'discharging' ? `discharging · ${fmtW(pbat)}` : holdInfo(c).kind === 'held' ? 'idle · held' : 'idle', bs),
        tile('Grid', wUnit(Math.abs(pgrid)), gs === 'importing' ? `importing · ${fmtKwh(d.e_day_imp, 2)} in today` : gs === 'exporting' ? `exporting · ${fmtKwh(d.e_day_exp, 2)} out today` : `idle · ${fmtKwh(d.e_day_imp, 2)} in today`, gs),
        tile('Home', wUnit(d.load_ptotal), `${fmtKwh(d.e_load_day, 2)} today`, 'load'),
        tile('Self-sufficiency', self === null ? '–' : withUnit(num(self), '%'), self === null ? 'today, once the house has used something' : `today · ${fmtKwh(imp, 2)} from the grid`),
        ...(money ? [tile('Cost today', fmtMoney(money.paid), `saved ${fmtMoney(money.saved_solar + money.saved_battery)} · price ${fmtMoney(c.prices.buy, 3)}`)] : []),
        ...(miners ? [tile(miners.name, miners.on ? wUnit(c.miners.watts) : miners.on === false ? 'off' : '–',
            `${miners.on ? 'running · ' : ''}${num(d.miners_hours || 0, 1)} h · ${fmtKwh(d.e_miners_day || 0, 1)} today`, miners.on ? 'miners' : '')] : []),
    ].join(''));
}

function renderDashBattery() {
    const d = app.data, c = app.control;
    const soc = missing(d.battery_soc) ? null : Number(d.battery_soc);
    const bs = batteryState(d);
    const hold = holdInfo(c);
    const pbat = Number(d.pbattery1 || 0);
    const floor = c.dod_reported === null || c.dod_reported === undefined ? null : 100 - Number(c.dod_reported);
    const meterClass = bs === 'charging' ? 'charging' : bs === 'discharging' ? 'discharging' : hold.kind === 'held' ? 'held' : (soc !== null && soc < 20 ? 'low' : '');
    const cycles = batteryCycles(d, c);
    const capacity = Number(c.battery_capacity_kwh || 0);
    const charged = Number(d.e_bat_charge_total || 0);
    // Only once the difference in what is stored no longer matters
    const efficiency = capacity && charged > capacity * 5 ? Math.min(100, Number(d.e_bat_discharge_total || 0) / charged * 100) : null;
    const cells = [
        missing(d.battery_max_cell_voltage) ? '' : fact('Cell voltage', `${num(d.battery_min_cell_voltage, 3)} – ${num(d.battery_max_cell_voltage, 3)} V`),
        missing(d.battery_max_cell_temp) ? '' : fact('Cell temperature', `${num(d.battery_min_cell_temp, 1)} – ${num(d.battery_max_cell_temp, 1)} °C`),
        missing(d.bms_bat_soc) ? '' : fact('BMS SoC', fmtPct(d.bms_bat_soc)),
    ].filter(Boolean);
    setHtml('dash-battery', `
        <div class="block-title"><span>Battery</span><span>${escapeHtml(d.battery_mode_label || '')}</span></div>
        <div class="battery">
            <span class="pct">${soc === null ? '–' : num(soc)}<small>%</small></span>
            <span class="range">${stateLabel(bs, bs === 'charging' ? `charging ${fmtW(pbat)}` : bs === 'discharging' ? `discharging ${fmtW(pbat)}` : 'idle')}</span>
            <span class="est">${stateLabel(hold.kind, hold.text)}<br>${escapeHtml(hold.detail)}</span>
        </div>
        <div class="meter ${meterClass}" role="meter" aria-valuenow="${soc || 0}" aria-valuemin="0" aria-valuemax="100" aria-label="Battery">
            <i style="width:${soc || 0}%"></i>
            ${floor === null || floor <= 0 ? '' : `<span class="limit" style="left:calc(${floor}% - 1px)" title="Discharge floor ${floor}%"></span>`}
        </div>
        <div class="live-note">${floor === null ? `${escapeHtml(notReadText(c, 'Discharge floor'))}.${c.settings_error ? ` <span title="${escapeHtml(c.settings_error)}">(${escapeHtml(c.settings_error)})</span>` : ''}` : `Discharge floor ${floor}% (DoD ${c.dod_reported}%)`}</div>
        <div class="facts three" style="margin-top:12px">${factsGrid([
            fact('Power', wUnit(d.pbattery1, true), bs === 'charging' ? 'ok' : ''),
            fact('Voltage · current', missing(d.vbattery1) ? '–' : `${num(d.vbattery1, 1)} V <small>${num(d.ibattery1, 1)} A</small>`),
            fact('Temperature', fmtTemp(d.battery_temperature), Number(d.battery_temperature) > 45 ? 'warn' : ''),
            capacity && soc !== null ? fact('Stored', `${num(capacity * soc / 100, 2)} <small>of ${num(capacity, 1)} kWh</small>`) : '',
            efficiency === null ? '' : fact('Efficiency', `${num(efficiency)}% <small>came back out</small>`),
            fact('Charged today', energyUnit(d.e_bat_charge_day, 2), 'ok'),
            fact('Discharged today', energyUnit(d.e_bat_discharge_day, 2)),
            fact('Health', fmtPct(d.battery_soh), Number(d.battery_soh) < 80 ? 'warn' : ''),
            fact('BMS limits', missing(d.battery_charge_limit) ? '–' : `${num(d.battery_charge_limit)} A <small>in · ${num(d.battery_discharge_limit)} A out</small>`),
            fact('Cycles', cycles === null ? '–' : `${num(cycles, 1)} <small>since recording</small>`),
            fact('BMS status', `${missing(d.battery_status) ? '–' : escapeHtml(String(d.battery_status))} <small>err ${missing(d.battery_error) ? '–' : d.battery_error} · warn ${missing(d.battery_warning) ? '–' : d.battery_warning}</small>`, Number(d.battery_error) ? 'bad' : ''),
            ...cells,
        ], 3)}</div>`);
}

function renderDashSolar() {
    const d = app.data, f = app.forecast, c = app.control, inv = app.inverter;
    const strings = [1, 2, 3, 4].map(n => ({n, v: d[`vpv${n}`], i: d[`ipv${n}`], p: d[`ppv${n}`]}))
        .filter(s => !missing(s.v) || !missing(s.p));
    const peak = todayDay && todayDay.summary ? todayDay.summary.ppv_max : null;
    const fault = String(d.error_codes || '0') !== '0' && String(d.error_codes || '') !== '';
    const share = !missing(f.today_kwh) && f.today_kwh > 0 ? Math.min(100, Number(d.e_day || 0) / f.today_kwh * 100) : null;
    setHtml('dash-solar', `
        <div class="block-title"><span>Solar</span><span>${Number(d.ppv) > 30 ? stateLabel('producing', 'producing') : 'no production'}</span></div>
        <div class="facts three">${factsGrid([
            fact('Now', wUnit(d.ppv)),
            fact('Today', `${energyUnit(d.e_day, 2)}${share === null ? '' : ` <small>${num(share)}% of forecast</small>`}`),
            fact('Peak today', missing(peak) ? '–' : wUnit(peak)),
            fact('Forecast this hour', missing(f.hour_kwh) ? '–' : withUnit(num(f.hour_kwh, 2), 'kWh')),
            fact('Forecast today · tomorrow', missing(f.today_kwh) ? '–' : `${num(f.today_kwh, 1)} <small>· ${num(f.tomorrow_kwh, 1)} kWh</small>`),
            fact('Curtailed now', c.zero_export_active ? (c.curtailed_w > 30 ? `≈ ${fmtW(c.curtailed_w)}` : 'none') : '<small>zero export off</small>', c.curtailed_w > 30 ? 'warn' : ''),
        ], 3)}</div>
        ${strings.length ? `<div class="section-title" style="margin-top:14px">PV strings</div>
        <div class="facts three">${factsGrid(strings.map(s => fact(`PV${s.n}`, `${wUnit(s.p)} <small>${missing(s.v) ? '' : `${num(s.v, 1)} V · ${num(s.i, 2)} A`}</small>`, (s.p || 0) > 5 ? 'ok' : '')), 3)}</div>` : ''}
        <div class="section-title" style="margin-top:14px">Inverter</div>
        <div class="facts three">${factsGrid([
            fact('Temperature', fmtTemp(d.temperature), Number(d.temperature) > 60 ? 'warn' : ''),
            fact('Grid', missing(d.vgrid) ? '–' : `${num(d.vgrid)} V <small>${num(d.fgrid, 2)} Hz</small>`),
            fact('Status', fault ? escapeHtml(d.diagnose_result_label || `fault ${d.error_codes}`) : escapeHtml(d.grid_mode_label || (inv.online ? 'OK' : 'offline')), fault ? 'bad' : ''),
        ], 3)}</div>`);
}

function renderDashControl() {
    const d = app.data, c = app.control, inv = app.inverter;
    const hold = holdInfo(c);
    const miners = minersInfo(c);
    const decision = (c.decision && c.decision.text) || '';
    const full = c.full || {}, p = c.prices || {};
    const pill = (kind, text) => `<span class="pill ${kind}">${escapeHtml(text)}</span>`;
    const row = (label, pillHtml, detail) => `<div class="status-row"><span class="sl">${label}</span><span class="sd">${detail || ''}</span>${pillHtml}</div>`;
    const priced = !missing(p.buy);
    const rows = [
        row('Inverter', inv.online ? pill('ok', 'Online') : pill('bad', 'Offline'), escapeHtml(d.work_mode_label || '')),
        row('Work mode', c.work_mode_general === false ? (full.running ? pill('info', 'Eco') : pill('warn', c.work_mode_name || '?')) : c.work_mode_general ? pill('ok', 'General') : pill(c.settings_error ? 'warn' : 'idle', c.settings_error ? 'Read failed' : 'Not read yet'),
            full.running ? 'for the full charge' : ''),
        row('Battery', full.running ? pill('info', 'Charging') : hold.kind === 'held' ? pill('info', 'Held') : hold.kind === 'discharging' ? pill('ok', 'May discharge') : pill(hold.kind, hold.text), full.running ? 'full charge from the grid' : escapeHtml(hold.detail)),
        row('Auto-hold', c.auto_hold ? pill('ok', 'On') : pill('idle', 'Off'), c.auto_hold ? (c.price_control ? 'by price' : `from ${num(c.threshold_kwh, 2)} kWh solar per hour`) : ''),
        row('Zero export', c.zero_export_active ? pill(c.export_verified ? 'ok' : 'info', c.export_verified ? 'On' : 'Checking') : pill('idle', 'Off'),
            c.price_control ? 'by price' : c.zero_export_active && !missing(c.export_limit_reported) ? `limit ${num(c.export_limit_reported)} W` : ''),
        priced ? row('Price now', pill(p.sell < 0 ? 'warn' : 'idle', `${fmtMoney(p.buy, 3)} in`), `fed back ${p.sell < 0 ? 'costs' : 'brings'} ${fmtMoney(Math.abs(p.sell), 3)}`) : '',
        full.available ? row('Full charge', full.running ? pill('info', 'Running') : full.ending ? pill('warn', 'Ending') : missing(full.days_ago) ? pill('warn', 'Never seen full') : pill(full.days_ago > c.full_every_days ? 'warn' : 'ok', full.days_ago === 0 ? 'Full today' : `${full.days_ago} day${full.days_ago === 1 ? '' : 's'} ago`), escapeHtml(fullChargeNote(c))) : '',
        row('Solar surplus', c.surplus ? pill('ok', `≈ ${fmtW(c.surplus_w)}`) : pill('idle', 'No'), escapeHtml(c.surplus_reason || '')),
        miners ? row(miners.name, miners.on ? pill('ok', 'Running') : miners.on === false ? pill('idle', 'Off') : pill('warn', 'Unknown'), miners.on ? `≈ ${fmtW(c.miners.watts)}` : miners.detail) : '',
    ].join('');
    setHtml('dash-control', `
        <div class="block-title"><span>Control</span><span>${inv.online ? 'updated ' + fmtTime(inv.last_read) : 'inverter offline'}</span></div>
        ${c.work_mode_general === false && !full.running ? `<div class="note warn" style="margin-bottom:10px">The inverter is in <b>${escapeHtml(c.work_mode_name || '?')}</b> mode: auto-hold is paused. Switch back to General on the Settings page.</div>` : ''}
        <div class="status-list">${rows}</div>
        <div class="facts" style="margin-top:10px">${factsGrid([
            fact('Surplus today', missing(d.surplus_hours) ? '–' : `${num(d.surplus_hours, 1)} h <small>${fmtKwh(d.e_surplus_day, 1)} solar used</small>`),
            fact('Curtailed today', missing(d.e_curtailed_day) ? '–' : `≈ ${fmtKwh(d.e_curtailed_day, 1)}`, Number(d.e_curtailed_day) > 0.5 ? 'warn' : ''),
        ])}</div>
        ${decision ? `<div class="live-note">${escapeHtml(decision)}${c.last_tick ? ` <small>· checked ${fmtAgo(c.last_tick)}</small>` : ''}</div>` : ''}
        <div class="detail-actions" style="margin-top:10px">${fullChargeButton(c)}<button type="button" class="btn btn-small" onclick="switchTab('settings')">Battery control settings</button></div>`);
}

// Today's share of the house that didn't come from the grid, in %
function selfSufficiency(d) {
    // Like _self_sufficiency in database.py: what the battery took from the grid counts when it comes out
    const load = Number(d.e_load_day || 0), stored = Number(d.e_grid_bat_day || 0), charged = Number(d.e_bat_charge_day || 0);
    const grid = Number(d.e_day_imp || 0) - stored + (charged > 0 ? Number(d.e_bat_discharge_day || 0) * Math.min(stored / charged, 1) : 0);
    return load > 0 ? Math.max(0, Math.min(100, (1 - grid / load) * 100)) : null;
}

// Dark outside: no production, and none forecast for this hour (or by the clock, without a forecast)
function isNight(d, f) {
    if (Number(d.ppv || 0) > FLOW_ON_W) return false;
    if (!missing(f.hour_kwh)) return Number(f.hour_kwh) <= 0;
    const hour = new Date().getHours();
    return hour < 7 || hour >= 20;
}

// The energy flow, in the view that was chosen: the diagram or the scene
function renderFlow() {
    const d = app.data, c = app.control, f = app.forecast;
    const scene = flowView === 'scene';
    document.getElementById('flow').hidden = scene;
    document.getElementById('flow-scene').hidden = !scene;
    if (scene && !flowScene) flowScene = new EnergyScene(document.getElementById('flow-scene'));
    if (!scene && !flowDiagram) flowDiagram = new EnergyFlow(document.getElementById('flow'));
    if (!d || d.ppv === undefined) return;
    const live = {
        ppv: Number(d.ppv || 0), pbat: Number(d.pbattery1 || 0), pgrid: Number(d.pgrid || 0),
        pload: Number(d.load_ptotal || 0), soc: d.battery_soc, held: holdInfo(c).kind === 'held',
        solarToday: d.e_day, homeToday: d.e_load_day,
        curtailed: c.zero_export_active ? Number(c.curtailed_w || 0) : 0, surplus: Boolean(c.surplus), surplusW: c.surplus_w,
    };
    if (!scene) return flowDiagram.update(live);
    const miners = c.miners || {};
    flowScene.update({
        ...live, online: Boolean(app.inverter.online), night: isNight(d, f), temperature: d.temperature,
        strings: [1, 2, 3, 4].map(n => ({n, p: d[`ppv${n}`]})).filter(s => !missing(s.p)),
        importToday: d.e_day_imp, exportToday: d.e_day_exp,
        chargedToday: d.e_bat_charge_day, dischargedToday: d.e_bat_discharge_day,
        self: selfSufficiency(d), capacity: Number(c.battery_capacity_kwh || 0),
        floor: missing(c.dod_reported) ? null : 100 - Number(c.dod_reported),
        miners: miners.enabled ? {on: miners.on, watts: miners.watts, kwhToday: d.e_miners_day || 0} : null,
    });
}

buildChips('flow-view', FLOW_VIEWS, flowView, key => {
    flowView = key;
    localStorage.setItem(LS + 'flow_view', key);
    renderFlow();
});

function renderDashboard() {
    const inv = app.inverter, d = app.data;
    const hint = document.getElementById('dash-hint');
    if (!inv.connected) {
        hint.hidden = false;
        document.getElementById('dash-hint-text').textContent = `Connecting to the inverter at ${inv.host || '?'}…${inv.last_error ? ' ' + inv.last_error : ''}`;
    } else if (!inv.online) {
        hint.hidden = false;
        document.getElementById('dash-hint-text').textContent = `The inverter is not answering${inv.last_error ? ': ' + inv.last_error : ''}. Showing the last values.`;
    } else {
        hint.hidden = true;
    }
    renderDashTiles();
    renderFlow();
    if (d && d.ppv !== undefined) {
        document.getElementById('flow-hint').textContent = inv.online ? '' : 'last known values';
        renderDashBattery();
        renderDashSolar();
    }
    renderDashControl();
    renderDashMiners();
    if (activeTab !== 'dashboard') return;
    if (Date.now() - sankeyLoadedAt > 120000) loadDashSankey();
    if (Date.now() - todayLoadedAt > 300000) loadToday();
}

// Today's energy flow as a thin Sankey (integrated from the snapshots, so refreshed every two minutes)
async function loadDashSankey() {
    if (sankeyLoading) return;
    sankeyLoading = true;
    sankeyLoadedAt = Date.now();
    const el = document.getElementById('dash-sankey');
    try {
        const flow = await api('flow');
        const solar = flow.sources.solar, total = Object.values(flow.sources).reduce((a, b) => a + b, 0);
        document.getElementById('dash-sankey-hint').textContent = total > 0
            ? `${fmtKwh(total, 1)} in · ${num(solar / total * 100)}% solar · until ${fmtTime(Math.floor(Date.now() / 1000))}` : 'kWh';
        dashFlow = flow;
        drawDashSankey();
    } catch (e) {
        el.innerHTML = `<div class="empty-state">${escapeHtml(e.message)}</div>`;
    }
    sankeyLoading = false;
}

// Thin and drawn 1:1 (so the text keeps its size); on a phone only the names, the values are in the tooltips
function drawDashSankey() {
    const el = document.getElementById('dash-sankey');
    const width = Math.round(el.getBoundingClientRect().width);
    if (!dashFlow || width <= 0) return;  // hidden tab: drawn when it is shown or resized
    renderSankey(el, dashFlow, width >= 700
        ? {width, height: 150, gap: 10, compact: true, id: 'dash-sankey'}
        : {width, height: 170, gap: 10, compact: true, namesOnly: true, labelW: 70, id: 'dash-sankey'});
}
let dashSankeyResize = null;
window.addEventListener('resize', () => {
    clearTimeout(dashSankeyResize);
    dashSankeyResize = setTimeout(drawDashSankey, 150);
});

// Forecast watts at any time, linearly interpolated between the hourly points
function forecastAt(points, ts) {
    if (!points.length) return null;
    if (ts < points[0].ts - 3600 || ts > points[points.length - 1].ts + 3600) return 0;
    let prev = null;
    for (const p of points) {
        if (p.ts === ts) return p.watts;
        if (p.ts > ts) {
            if (!prev) return p.watts * (1 - (p.ts - ts) / 3600);
            return prev.watts + (p.watts - prev.watts) * (ts - prev.ts) / (p.ts - prev.ts);
        }
        prev = p;
    }
    return prev ? prev.watts * Math.max(0, 1 - (ts - prev.ts) / 3600) : null;
}

function renderSolarToday(day) {
    const start = new Date(day.date + 'T00:00:00').getTime() / 1000;
    const step = (day.bucket_min || 5) * 60;
    const xs = [];
    for (let t = start; t <= start + 86400; t += step) xs.push(t);
    const actual = new Map(day.series.map(r => [r.ts, r.solar]));
    const forecast = day.forecast || [];
    const colors = {solar: cssVar('--solar'), forecast: cssVar('--secondary-text-color')};
    const series = [{name: 'Production', color: colors.solar, values: xs.map(t => actual.has(t) ? actual.get(t) / 1000 : null), area: true}];
    if (forecast.length) series.push({name: 'Forecast', color: colors.forecast, values: xs.map(t => { const w = forecastAt(forecast, t); return w === null ? null : w / 1000; }), dash: '4 4', width: 1.5});
    lineChart(document.getElementById('chart-solar-today'), {
        x: xs, series, height: 220, zero: true,
        xTicks: hourTicks(start, start + 86400, 3), formatX: fmtTime, formatY: v => fmtKw(v * 1000),
        markers: [{at: Math.floor(Date.now() / 1000), label: 'now'}],
        empty: 'No production recorded yet today',
    });
    document.getElementById('legend-solar-today').innerHTML = legendHtml([{name: 'Production', color: colors.solar}, ...(forecast.length ? [{name: 'Forecast', color: colors.forecast, kind: 'line'}] : [])]);
}

const PLAN_STATES = {charge: 'charging', charge_grid: 'charging from the grid', discharge: 'discharging', hold: 'held', idle: 'idle'};

// What the battery did today and, dashed, what is expected of the rest of the day
function renderBatteryToday(plan) {
    const past = plan.past || [], step = 900;
    const next = (plan.expected || []).filter(r => !past.length || r.ts > past[past.length - 1].ts);
    const rows = [...past, ...next];
    const xs = rows.map(r => r.ts);
    const colors = {chg: cssVar('--bat-chg'), grid: cssVar('--grid-imp'), dis: cssVar('--bat-dis'), soc: cssVar('--soc')};
    const bands = stateBands(xs, rows.map(r => r.state), {charge: colors.chg, charge_grid: colors.grid, discharge: colors.dis, hold: colors.soc}, step);
    const ticks = xs.length > 1 ? hourTicks(xs[0], xs[xs.length - 1], 3) : [];
    const markers = next.length ? [{at: Math.floor(Date.now() / 1000), label: 'now'}] : [];
    // The dashed line starts at the last value that was measured
    const measured = f => rows.map((r, i) => i < past.length ? f(r) : null);
    const expected = f => rows.map((r, i) => next.length && i >= past.length - 1 ? f(r) : null);
    const lines = (name, color, f) => [
        {name, color, values: measured(f), area: true},
        ...(next.length ? [{name: 'Expected', color, values: expected(f), dash: '4 4', width: 1.5}] : []),
    ];
    lineChart(document.getElementById('chart-battery-day'), {
        x: xs, series: lines('State of charge', colors.soc, r => r.soc),
        height: 150, min: 0, max: 100, bands, markers, xTicks: ticks, formatX: fmtTime, formatY: v => fmtPct(v),
        extraRows: i => [{value: `${i >= past.length ? 'expected: ' : ''}${PLAN_STATES[rows[i].state] || rows[i].state}`, name: ''}],
        empty: 'No battery data recorded yet today',
    });
    lineChart(document.getElementById('chart-battery-day-power'), {
        x: xs, series: lines('Battery power', colors.chg, r => r.battery / 1000),
        height: 110, zero: true, bands, markers, xTicks: ticks, formatX: fmtTime,
        formatY: v => `${fmtKw(v * 1000)} ${v > 0 ? 'charging' : v < 0 ? 'discharging' : ''}`,
        empty: ' ',
    });
    document.getElementById('battery-day-hint').textContent = `state of charge · battery power${next.length ? ' · dashed: expected' : ''}`;
    const used = new Set(rows.map(r => r.state));
    document.getElementById('legend-battery-day').innerHTML = legendHtml([
        {name: 'State of charge', color: colors.soc, kind: 'line'},
        {name: 'Charging', color: colors.chg, kind: 'band'},
        ...(used.has('charge_grid') ? [{name: 'Charging from the grid', color: colors.grid, kind: 'band'}] : []),
        {name: 'Discharging', color: colors.dis, kind: 'band'},
        ...(used.has('hold') ? [{name: 'Held (grid covers the house)', color: colors.soc, kind: 'band'}] : []),
    ]);
}

async function loadToday() {
    todayLoadedAt = Date.now();
    try {
        const [day, plan] = await Promise.all([api('day'), api('plan')]);
        todayDay = day;
        renderSolarToday(todayDay);
        renderBatteryToday(plan);
        renderDashSolar();
        renderDashMiners();
    } catch (e) {
        emptyChart(document.getElementById('chart-solar-today'), e.message);
        emptyChart(document.getElementById('chart-battery-day'), e.message);
    }
}

onTab('dashboard', () => {
    Object.keys(lastHtml).forEach(k => delete lastHtml[k]);
    renderDashboard();
    loadDashSankey();
    loadToday();
    setTimeout(() => { redrawCharts(); drawDashSankey(); }, 0);
});
onLive(renderDashboard);
