// GoodWe dashboard - the battery control, on the Settings page: Hold / Normal, the
// forecast-driven auto-hold, zero export and the solar-surplus signal for Home Assistant.

let controlRendered = false;

function numInput(key, value, unit, attrs) {
    return `<span class="num"><input class="input" type="number" ${attrs || ''} value="${value}" data-key="${key}" onchange="saveControlInput(this)"><small>${unit}</small></span>`;
}

function renderControl(force) {
    const c = app.control;
    if (!c || c.auto_hold === undefined) return;
    const el = document.getElementById('battery-control');
    if (controlRendered && !force) {
        // Only the status lines change while the page is open; the inputs keep what is being typed
        const update = (id, html) => { const node = el.querySelector(id); if (node) node.innerHTML = html; };
        update('#control-decision', controlDecisionHtml(c));
        update('#control-export-status', controlExportHtml(c));
        update('#control-surplus-status', controlSurplusHtml(c));
        update('#control-price-status', controlPriceHtml(c));
        update('#control-full-status', controlFullHtml(c));
        update('#control-full-button', fullChargeButton(c));
        el.querySelectorAll('[data-dod]').forEach(b => b.classList.toggle('active', Number(b.dataset.dod) === Number(c.dod_reported)));
        return;
    }
    controlRendered = true;
    const row = (label, sub, control, hint, id) => `<div class="control-row"><div class="cl">${label}<small>${sub}</small></div><div>${control}</div><div class="ch" ${id ? `id="${id}"` : ''}>${hint}</div></div>`;
    el.innerHTML = `
        ${c.work_mode_general === false && !(c.full || {}).running ? `<div class="note warn" style="margin-bottom:12px">The inverter is in <b>${escapeHtml(c.work_mode_name || '?')}</b> mode. Auto-hold only works in General mode: with auto-hold on, the app switches it back (at most once an hour), otherwise it is paused; switch back under <i>Inverter settings</i> below.</div>` : ''}
        <div class="control-group">
            <div class="section-title">Discharge</div>
            <div class="control-rows">
                ${row('Battery', 'writes the on-grid depth of discharge',
                    `<span class="detail-actions"><button type="button" class="btn${Number(c.dod_reported) === 0 ? ' active' : ''}" data-dod="0" onclick="setDod(0)">Hold</button><button type="button" class="btn${Number(c.dod_reported) === Number(c.night_dod) ? ' active' : ''}" data-dod="${c.night_dod}" onclick="setDod(${c.night_dod})">Normal</button></span>`,
                    `<b>Hold</b> keeps the battery for later: the grid covers the house. <b>Normal</b> lets it discharge to ${100 - c.night_dod}%. With auto-hold on, the next decision wins again.`)}
                ${row('Discharge floor', 'when not held · depth of discharge', numInput('night_dod', c.night_dod, '%', 'step="5" min="0" max="100"'), `DoD ${c.night_dod}% = the battery may discharge to ${100 - c.night_dod}%. 80 is the usual for LFP.`)}
            </div>
        </div>
        <div class="control-group">
            <div class="section-title">By price</div>
            <div class="control-rows">
                ${row('Follow the prices', 'for auto-hold and zero export', switchHtml('ctl-by-price', c.by_price, "saveControl({by_price: !app.control.by_price})"), controlPriceHtml(c), 'control-price-status')}
                ${row('Hold for at least', 'price difference per kWh', numInput('hold_min_gain', c.hold_min_gain, (c.prices || {}).currency || '', 'step="0.01" min="0" max="5"'), 'The battery is only held when a later hour is at least this much dearer than now, and the sun is not expected to fill it anyway.')}
            </div>
        </div>
        <div class="control-group">
            <div class="section-title">Auto-hold · by solar forecast</div>
            <div class="control-rows">
                ${row('Auto-hold', 'hold while solar is expected, release otherwise', switchHtml('ctl-auto-hold', c.auto_hold, "saveControl({auto_hold: !app.control.auto_hold})"), controlDecisionHtml(c), 'control-decision')}
                ${row('Threshold', 'forecast for the current hour, or the live production', numInput('threshold_kwh', c.threshold_kwh, 'kWh', 'step="0.05" min="0" max="100"'), 'Hold while at least this much is expected this hour. 0.1 kWh starts the hold at the first light.')}
                ${row('Forecast offset', 'correction before the threshold test', numInput('forecast_offset_pct', c.forecast_offset_pct, '%', 'step="5" min="-50" max="50"'), 'The forecast is multiplied by (100 + offset)%. Use the bias under Stats → Forecast vs actual: −20% when the forecast runs high, +20% when it runs low.')}
                ${row('Release at', 'state of charge', numInput('release_soc', c.release_soc, '%', 'step="1" min="0" max="100"'), 'Once the battery reaches this, the hold is released so it can serve the house as soon as the load exceeds the production. 100 holds all day.')}
            </div>
        </div>
        <div class="control-group">
            <div class="section-title">Zero export</div>
            <div class="control-rows">
                ${row('Zero export', 'export limit 0 W, limit enforced', switchHtml('ctl-zero-export', c.zero_export, "saveControl({zero_export: !app.control.zero_export})"), controlExportHtml(c), 'control-export-status')}
            </div>
        </div>
        ${(c.full || {}).available ? `<div class="control-group">
            <div class="section-title">Full charge</div>
            <div class="control-rows">
                ${row('Now', 'from the grid and the sun, once', `<span id="control-full-button">${fullChargeButton(c)}</span>`, controlFullHtml(c), 'control-full-status')}
                ${row('Now and then', 'when the battery has not been full for a while', switchHtml('ctl-full', c.full_charge, "toggleFullCharge()"), 'In the dark months the battery can stay near its floor for weeks, while its cells are levelled out only near 100%. The app waits for a day the sun does not fill it, and charges only when it is needed.')}
                ${row('Every', 'days since it was last full', numInput('full_every_days', c.full_every_days, 'days', 'step="1" min="3" max="90"'), 'Counted from the last time the battery reached 100%, by the sun or from the grid.')}
                ${row('Power', 'into the battery', numInput('full_power_w', c.full_power_w, 'W', 'step="100" min="300" max="5000"'), 'Slow is gentle on the cells and on your connection. The battery itself still decides what it accepts.')}
                ${row('Starts at', 'hour of the day', numInput('full_start_hour', c.full_start_hour, 'h', 'step="1" min="0" max="20"'), 'Around noon the sun pays for part of it. It has to be done before midnight.')}
                ${row('Most from the grid', 'house and battery together', numInput('full_max_import_w', c.full_max_import_w, 'W', 'step="100" min="1000" max="25000"'), 'It does not start when this would be exceeded, and stops when it is exceeded for three minutes. A 25 A phase is 5750 W.')}
            </div>
        </div>` : ''}
        <div class="control-group">
            <div class="section-title">Solar surplus · for Home Assistant</div>
            <div class="control-rows">
                ${row('Margin', 'surplus needed to switch on', numInput('surplus_margin_w', c.surplus_margin_w, 'W', 'step="50" min="0" max="50000"'), controlSurplusHtml(c), 'control-surplus-status')}
                ${row('Battery full from', 'state of charge', numInput('surplus_full_soc', c.surplus_full_soc, '%', 'step="1" min="50" max="100"'), 'The signal only switches on once the battery is this full: solar goes into the battery first.')}
                ${row('Off when importing', 'grid import that ends the surplus', numInput('surplus_off_import_w', c.surplus_off_import_w, 'W', 'step="50" min="0" max="50000"'), 'The signal goes off once the house draws more than this from the grid, or drains the battery. That is the hysteresis: a load you switch on (a miner) does not switch the signal off as long as the sun carries it.')}
                ${row('Debounce', 'before the signal flips', numInput('surplus_debounce_s', c.surplus_debounce_s, 's', 'step="10" min="0" max="3600"'), 'Published to MQTT as the binary sensor "Solar surplus" plus the estimated surplus in watts, and as surplus_started / surplus_ended events.')}
            </div>
        </div>`;
}

function controlDecisionHtml(c) {
    if (c.price_control && c.auto_hold && !(c.decision || {}).text) return 'Follows the prices; the three settings below wait.';
    if (!c.auto_hold) return 'Off: the Hold and Normal buttons decide.';
    const d = c.decision || {};
    const extra = c.last_tick ? ` <small>· checked ${fmtAgo(c.last_tick)}${c.dod_writes_today ? ` · ${c.dod_writes_today}/${c.dod_writes_per_day} writes today` : ''}</small>` : '';
    return `<b>${escapeHtml(d.text || 'Deciding at the next check (every 5 minutes)')}</b>${extra}`;
}
function controlExportHtml(c) {
    if (c.price_control && !c.zero_export_active) return `By price: off, because a kWh fed back brings in ${fmtMoney((c.prices || {}).sell, 3)}. This switch counts again when <i>Follow the prices</i> is off.`;
    if (!c.zero_export_active) return 'Off: the inverter exports what the house and battery cannot take.';
    const lim = c.export_limit_reported, sw = c.export_switch_reported;
    const reported = missing(lim) ? 'not read yet' : `inverter reports limit ${num(lim)} W, switch ${sw ? 'on' : 'off'}`;
    return `${c.export_verified ? '<b>Verified</b>' : 'Checking the inverter at the next tick'} · ${reported}${c.export_strikes ? ` · exporting for ${c.export_strikes * 5} min` : ''}. Solar that the house and battery cannot take is curtailed${c.curtailed_w > 30 ? ` (now ≈ ${fmtW(c.curtailed_w)})` : ''}.`;
}
function controlSurplusHtml(c) {
    return `${c.surplus ? '<b class="sb-ok">Surplus available</b>' : '<b>No surplus</b>'} · ${escapeHtml(c.surplus_reason || '')}${c.zero_export_active ? ' <small>(under zero export the curtailed part is estimated from the forecast)</small>' : ''}`;
}

function controlPriceHtml(c) {
    const p = c.prices || {};
    if (missing(p.buy)) return c.by_price ? '<b>No price for today:</b> auto-hold and zero export work as set below. Set <span class="mono">prices</span> in the app\'s configuration.' : 'Off. Needs <span class="mono">prices</span> in the app\'s configuration.';
    const now = `Now ${fmtMoney(p.buy, 3)} in, ${fmtMoney(p.sell, 3)} out`;
    return c.by_price ? `<b>On</b> · ${now}. The battery is held only when that pays, and nothing is fed back only while that would cost money.`
        : `Off · ${now}. Holding the battery only pays when a later hour is dearer, and zero export only when feeding back costs money.`;
}

// The full charge: what it is doing, or when the next one is
function fullChargeNote(c) {
    const f = c.full || {};
    if (f.running) return `about ${fmtW(f.running.watts)}, from ${num(f.running.soc)}%, until ${fmtTime(f.running.end)} at the latest`;
    if (f.ending) return 'going back to General mode';
    if (!c.full_charge) return 'only by hand';
    return f.waiting || (f.next ? `next from ${fmtIsoDate(f.next)}` : '');
}
function controlFullHtml(c) {
    const f = c.full || {};
    if (f.running) return `<b>Charging</b> ${fullChargeNote(c)}. The inverter is in Eco mode meanwhile, and goes back to General by itself.`;
    const last = f.last_full ? `Last full on ${fmtIsoDate(f.last_full, true)}` : 'Not seen full yet';
    return `<b>${last}</b>${f.result ? ` · last charge ${escapeHtml(f.result)}` : ''}${c.full_charge ? ` · ${escapeHtml(fullChargeNote(c))}` : ''}. ${missing(f.hours) ? '' : `To 100% takes about ${num(f.hours, 1)} hours and ${fmtKwh(f.kwh, 1)}.`}`;
}
function fullChargeButton(c) {
    const f = c.full || {};
    if (!f.available) return '';
    return f.running ? '<button type="button" class="btn btn-small" onclick="fullCharge(false)">Stop charging</button>'
        : `<button type="button" class="btn btn-small" onclick="fullCharge(true)"${f.ending ? ' disabled' : ''}>Charge to 100%</button>`;
}
async function fullCharge(start) {
    const c = app.control, f = c.full || {}, p = c.prices || {};
    if (start) {
        const cost = missing(p.buy) || missing(f.kwh) ? '' : ` From the grid alone that is about ${fmtMoney(f.kwh * p.buy)}.`;
        const ok = await confirmDialog({
            title: 'Charge the battery to 100%?',
            message: `The app puts the inverter in Eco mode with one charge schedule for today, and back to General when the battery is full. At ${fmtW(c.full_power_w)} it takes about ${num(f.hours, 1)} hours and ${fmtKwh(f.kwh, 1)}.${cost}<br><br>The schedule has an end time, so the inverter also stops by itself. You can stop it at any moment.`,
            confirmLabel: 'Start charging',
        });
        if (!ok) return;
        toast('Sending the schedule and reading it back; this takes up to a minute');
    }
    try {
        app.control = await api('control/full-charge', {method: 'POST', body: {start}});
        toast(start ? 'Full charge started' : app.control.full.ending ? 'Stopping: the inverter has not confirmed General mode yet' : 'Charging stopped', 'success');
    } catch (e) {
        toast(e.message, 'error');
        try { await loadStatus(); } catch (e2) { /* the live stream brings it */ }
    }
    if (activeTab === 'settings') renderControl(true);
    else renderDashControl();
}
async function toggleFullCharge() {
    const on = !app.control.full_charge;
    if (on && !await confirmDialog({
        title: 'Charge to 100% now and then?',
        message: `When the battery has not been full for ${num(app.control.full_every_days)} days, the app charges it from the grid, by itself, from ${num(app.control.full_start_hour)}:00. Try <b>Charge to 100%</b> once by hand first, to see that your inverter does it.`,
        confirmLabel: 'Switch on',
    })) return;
    saveControl({full_charge: on});
}

async function saveControl(changes) {
    try {
        app.control = await api('control', {method: 'POST', body: changes});
        renderControl(true);
        toast('Battery control saved', 'success');
    } catch (e) {
        toast(e.message, 'error');
        renderControl(true);
    }
}

function saveControlInput(input) {
    const value = Number(input.value);
    if (Number.isNaN(value)) return;
    saveControl({[input.dataset.key]: value});
}

async function setDod(dod) {
    const hold = dod === 0;
    const ok = await confirmDialog({
        title: hold ? 'Hold the battery?' : 'Allow discharging?',
        message: hold
            ? 'Sets the on-grid depth of discharge to 0%: the battery stops discharging and the grid covers the house until you release it' + (app.control.auto_hold ? ' or auto-hold decides otherwise.' : '.')
            : `Sets the on-grid depth of discharge to ${dod}%: the battery may discharge down to ${100 - dod}%.`,
        confirmLabel: hold ? 'Hold' : 'Normal',
    });
    if (!ok) return;
    try {
        const result = await api('control/dod', {method: 'POST', body: {dod}});
        app.control = result.control;
        toast(result.result, 'success');
        renderControl(true);
    } catch (e) {
        toast(e.message, 'error');
    }
}
