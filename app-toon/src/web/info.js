// Toon dashboard - Info: the Toon's health, connection history, configuration and about.

const OUTAGE_KINDS = {reboot: 'Restarted', network: 'Connection lost', app_stopped: 'App was stopped', unknown: 'Unknown'};
const HEALTH_RANGES = [{key: '24', label: '24 hours'}, {key: '168', label: '7 days'}, {key: '720', label: '30 days'}];
// One unit per chart. Data-driven so another source only needs an entry here.
const HEALTH_CHARTS = [
    {title: 'Toon memory', unit: 'MB', series: ['memory_free', 'memory_cached', 'memory_gui', 'memory_web'], format: v => `${num(v, 1)} MB`},
    {title: 'Bus threads and open files', unit: 'count', series: ['bus_threads', 'bus_fds'], format: v => num(v)},
    {title: 'WiFi RSSI', unit: 'dBm', series: ['wifi_rssi'], format: v => `${num(v)} dBm`, only: 'Toon 2'},
    {title: 'WiFi signal', unit: '%', series: ['wifi_signal'], format: v => `${num(v)}%`, only: 'Toon 1'},
    {title: 'WiFi packets dropped', unit: 'count since boot', series: ['wifi_rx_dropped'], format: v => num(v)},
    {title: 'Toon uptime', unit: 'hours', series: ['uptime'], format: v => `${num(v, 1)} h`},
    {title: 'Toon clock offset', unit: 'seconds', series: ['clock_offset'], format: v => `${num(v)} s`},
];
const SERIES_COLORS = ['series-1', 'series-2', 'series-3', 'series-4', 'series-5'];
let healthHours = '24';

function renderHealth() {
    const offset = value('clock_offset');
    document.getElementById('health-tiles').innerHTML = [
        tile('Uptime', unit(value('uptime'), 1, 'h')),
        tile('Clock offset', missing(offset) ? '–' : withUnit(num(offset), 's'), Math.abs(offset) > 120 ? `${fmtDuration(Math.abs(offset))} off` : 'on time', Math.abs(offset) > 120 ? 'warn' : ''),
        // A Toon 2 gives dBm, a Toon 1 a level in percent
        tile('WiFi signal', missing(value('wifi_rssi')) ? unit(value('wifi_signal'), 0, '%') : unit(value('wifi_rssi'), 0, 'dBm')),
        tile('WiFi dropped', num(value('wifi_rx_dropped')), 'packets since boot'),
        tile('Memory free', unit(value('memory_free'), 1, 'MB'), `cached ${num(value('memory_cached'), 1)} MB`),
        tile('Screen software', unit(value('memory_gui'), 1, 'MB')),
        tile('Web server', unit(value('memory_web'), 1, 'MB')),
        tile('Bus threads', num(value('bus_threads')), `${num(value('bus_fds'))} open files`),
        tile('Meter adapter', value('meter_adapter_connected') === 0 ? 'Offline' : 'Connected', `health ${num(value('meter_adapter_health'))}`),
        tile('Load', num(value('load'), 2)),
    ].join('');
}

// The contract that applies now, and how many there are
function pricesRows(prices) {
    if (!prices.length) return [infoRow('Prices', 'not set: no costs')];
    const today = todayIso();
    const now = prices.filter(p => p.start <= today).pop() || prices[0];
    const euro = v => escapeHtml(`€ ${num(v, 4)}`);
    return [
        infoRow('Prices', `${prices.length} ${prices.length === 1 ? 'contract' : 'contracts'}, this one from ${escapeHtml(fmtIsoDate(now.start, true))}`),
        infoRow('Electricity low / normal', `${euro(now.electricity_low)} / ${euro(now.electricity_normal)} per kWh`),
        infoRow('Returned low / normal', `${euro(now.return_low)} / ${euro(now.return_normal)} per kWh`),
        infoRow('Gas', `${euro(now.gas)} per m³`),
        infoRow('Fixed per day', `electricity ${euro(now.electricity_fixed_per_day)} · gas ${euro(now.gas_fixed_per_day)}`),
    ];
}

function renderConfig() {
    const s = app.status;
    const c = s.config;
    const yes = v => v ? 'on' : 'off';
    const when = s.database.oldest ? fmtIsoDate(isoDate(new Date(s.database.oldest * 1000)), true) : '–';
    document.getElementById('set-connection').innerHTML = [
        infoRow('Status', s.connected ? stateLabel('ok', 'connected') : stateLabel('bad', 'not connected')),
        infoRow('Connected for', s.connected ? fmtDuration(Date.now() / 1000 - s.connected_since) : '–'),
        infoRow('Address', `${escapeHtml(c.ssh_host)}:${c.ssh_port}`),
        infoRow('User', escapeHtml(c.ssh_username)),
        infoRow('Trust a new SSH key', yes(c.trust_new_host_key)),
        s.error ? infoRow('Last error', escapeHtml(s.error)) : '',
    ].join('');
    document.getElementById('set-mqtt').innerHTML = [
        infoRow('Publishing', yes(c.mqtt_enabled)),
        infoRow('Status', s.mqtt.broker ? (s.mqtt.connected ? stateLabel('ok', 'connected') : stateLabel('bad', 'not connected')) : 'no broker'),
        infoRow('Broker', escapeHtml(s.mqtt.broker || '–')),
        infoRow('Base topic', escapeHtml(c.mqtt_base_topic)),
        infoRow('Discovery prefix', escapeHtml(c.mqtt_discovery_prefix)),
    ].join('');
    document.getElementById('set-data').innerHTML = [
        infoRow('History import', c.import_history ? (s.import.running ? 'running' : `${s.import.done} of ${s.import.total} done`) : 'off'),
        infoRow('Keep samples', `${c.raw_retention_days} days`),
        infoRow('Samples', num(s.database.samples)),
        infoRow('Hourly values', num(s.database.hourly)),
        infoRow('Oldest value', when),
        infoRow('Database size', `${num(s.database.size / 1048576, 1)} MB`),
        infoRow('Energy in gas', `${num(c.gas_kwh_per_m3, 2)} kWh per m³`),
        ...pricesRows(c.prices || []),
    ].join('');
    const adapter = s.adapters.boiler_adapter || {};
    document.getElementById('set-toon').innerHTML = [
        c.boiler_name ? infoRow('Boiler', escapeHtml(c.boiler_name)) : '',
        infoRow('Model', escapeHtml(s.model || '–')),
        infoRow('Firmware', escapeHtml(s.info.vers || '–')),
        infoRow('Serial number', escapeHtml(s.info.serialNumber || '–')),
        infoRow('Part number', escapeHtml(s.info.partNumber || '–')),
        adapter.ZWUuid || adapter.swVersion ? infoRow('Boiler module', escapeHtml(adapter.swVersion || '')) : '',
        infoRow('Boiler module connected', value('boiler_module_connected') === 0 ? stateLabel('bad', 'no') : stateLabel('ok', 'yes')),
    ].join('');
    document.getElementById('set-about').innerHTML = [
        infoRow('App version', escapeHtml(s.version)),
        infoRow('Mode', c.read_only ? 'read-only' : 'can change the thermostat'),
        infoRow('Log level', escapeHtml(c.log_level)),
        infoRow('Documentation', '<a href="https://github.com/cyberjunky/home-assistant-apps/tree/main/app-toon" target="_blank" rel="noopener">on GitHub</a>'),
    ].join('');
}

async function loadOutages() {
    const rows = await api('outages');
    const now = Date.now() / 1000;
    const month = rows.filter(r => now - r.start_ts < 30 * 86400);
    const restarts = month.filter(r => r.kind === 'reboot').length;
    const lost = month.filter(r => r.kind === 'network').length;
    document.getElementById('outage-summary').textContent = `last 30 days: ${restarts} restarted, ${lost} connection lost`;
    document.getElementById('outages').innerHTML = rows.length ? `<table class="data"><thead><tr>
            <th>Started</th><th>Duration</th><th>What happened</th><th class="n">Memory free before</th><th class="n">Screen software before</th><th>Reason</th>
        </tr></thead><tbody>${rows.map(r => `<tr>
            <td>${escapeHtml(fmtDateTime(r.start_ts))}</td>
            <td>${escapeHtml(r.end_ts ? fmtDuration(r.end_ts - r.start_ts) : fmtDuration(now - r.start_ts) + ', ongoing')}</td>
            <td>${escapeHtml(r.end_ts ? (OUTAGE_KINDS[r.kind] || r.kind) : 'Not connected')}</td>
            <td class="n">${missing(r.memory_free) ? '–' : num(r.memory_free, 1) + ' MB'}</td>
            <td class="n">${missing(r.memory_gui) ? '–' : num(r.memory_gui, 1) + ' MB'}</td>
            <td class="wrap">${escapeHtml(r.reason || '')}</td>
        </tr>`).join('')}</tbody></table>` : '<div class="empty-state">No outages recorded yet.</div>';
}

function renderExternalSettings() {
    const sensors = externals();
    document.getElementById('set-external-panel').style.display = sensors.length ? '' : 'none';
    document.getElementById('set-external').innerHTML = sensors.map(s => infoRow(
        escapeHtml(s.name),
        `${s.error ? stateLabel('bad', s.error) : (missing(s.value) ? '–' : `${num(s.value, 2)} ${escapeHtml(s.unit || '')}`)} <small>${escapeHtml(s.entity)}</small>`,
    )).join('');
}

async function loadDatabaseReport() {
    const d = await api('database');
    const total = d.metrics.reduce((sum, m) => sum + m.samples + m.hourly, 0);
    document.getElementById('set-database').innerHTML = [
        infoRow('On disk', `${num(d.size / 1048576, 1)} MB <small>+ ${num(d.wal_size / 1048576, 1)} MB not yet merged</small>`),
        infoRow('Values measured', num(d.metrics.length)),
        infoRow('Rows', num(total)),
        infoRow('Outages recorded', num(d.outages)),
        ...d.metrics.slice(0, 8).map(m => infoRow(
            escapeHtml(m.name),
            `${num(m.samples)} samples · ${num(m.hourly)} hourly <small>since ${fmtIsoDate(isoDate(new Date(m.first * 1000)), true)}</small>`,
        )),
    ].join('');
}

async function loadHealthCharts() {
    const end = Math.floor(Date.now() / 1000);
    const hours = Number(healthHours);
    const start = end - hours * 3600;
    // A chart for one model only is left out on the other; all of them while the model is unknown
    const charts = HEALTH_CHARTS.filter(c => !c.only || !app.status.model || c.only === app.status.model);
    const keys = charts.flatMap(c => c.series);
    const data = await api(`history?start=${start}&end=${end}&metrics=${keys.join(',')}`);
    const step = hours <= 24 ? 300 : hours <= 168 ? 1800 : 3600;
    const xs = gridTimes(start, end, step);
    const ticks = hours <= 24 ? hourTicks(start, end, 4) : timeTicks(xs, 4, fmtDay);
    const host = document.getElementById('health-charts');
    host.innerHTML = charts.map((c, i) => `<div class="panel"><div class="panel-body"><div class="chart-title"><span>${escapeHtml(c.title)}</span><span class="hint">${escapeHtml(c.unit)}</span></div><div id="health-${i}" class="chart"></div><div class="legend" id="health-legend-${i}"></div></div></div>`).join('');
    charts.forEach((c, i) => {
        const metrics = app.status.metrics;
        const series = c.series.map((key, s) => ({
            name: metrics[key].name, color: color(SERIES_COLORS[s]),
            values: grid(data[key], start, end, step, Math.max(1800, step * 2)),
        }));
        lineChart(document.getElementById(`health-${i}`), {x: xs, series, xTicks: ticks, formatX: fmtDateTime, formatY: c.format, height: 150, empty: 'No values in this period yet'});
        if (series.length > 1) document.getElementById(`health-legend-${i}`).innerHTML = legendHtml(series.map(s => ({name: s.name, color: s.color, kind: 'line'})));
    });
}

// Fetch what the app missed from the Toon's own history. It runs on the server; follow it via the status.
async function fillHistory() {
    const button = document.getElementById('fill-history');
    button.disabled = true;
    try {
        await apiPost('history/fill', {});
    } catch (e) {
        toast(e.message);
        button.disabled = false;
        return;
    }
    showFill({running: true});
    for (;;) {
        await new Promise(resolve => setTimeout(resolve, 3000));
        let fill;
        try { fill = (await api('status')).fill || {}; } catch (e) { continue; }
        showFill(fill);
        if (!fill.running) break;
    }
    button.disabled = false;
    // The charts and statistics load again with the filled values
    app.today = null;
    stats.report = null;
}

function showFill(fill) {
    const el = document.getElementById('fill-status');
    if (fill.running) el.textContent = 'Fetching from the Toon… this can take a few minutes.';
    else if (fill.error) el.textContent = `Didn't finish: ${fill.error}`;
    else if (fill.values !== undefined) el.textContent = fill.values ? `Done: ${num(fill.values)} values added.` : 'Done: nothing was missing that the Toon still has.';
}

// Danger zone: wipe everything recorded. The options stay.
async function deleteAllData() {
    const ok = await confirmDialog({
        title: 'Delete all recorded data?',
        message: 'Every recorded value, the hourly history and the connection outages are removed, including those of your external sensors. <b>This cannot be undone.</b><br><br>Your options are not touched. The app fetches the Toon\'s own history again, and records from now.',
        confirmLabel: 'Delete all recorded data', danger: true, typeToConfirm: 'DELETE',
    });
    if (!ok) return;
    try {
        await apiPost('data/delete', {confirm: 'DELETE'});
    } catch (e) {
        toast(e.message);
        return;
    }
    // The other pages still hold the old numbers; load them again when opened
    app.today = null;
    stats.report = null;
    try { await loadStatus(); } catch (e) { /* the next refresh brings the counts */ }
    showInfo();
}

async function showInfo() {
    renderHealth();
    renderConfig();
    renderExternalSettings();
    buildChips('health-range', HEALTH_RANGES, healthHours, key => { healthHours = key; loadHealthCharts(); });
    try {
        await Promise.all([loadOutages(), loadHealthCharts(), loadDatabaseReport()]);
    } catch (e) {
        toast('Cannot load this page: ' + e.message);
    }
}

onTab('info', showInfo, () => { renderHealth(); renderConfig(); renderExternalSettings(); });
