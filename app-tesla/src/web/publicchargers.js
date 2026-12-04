// Tesla dashboard - Chargers view: public chargers free or taken (NDW's open data), the ones you
// watch with a notification when that changes.

const PC_MIN_ZOOM = 14;        // below this the area is too big to ask NDW for
const PC_REFRESH_MS = 30000;   // the server polls NDW every minute; the page asks the server twice as often
const PC_NOTIFY = [['both', 'Free and taken'], ['free', 'When free'], ['taken', 'When taken'], ['off', 'Off']];
const PC_STATE = {free: 'Free', taken: 'Taken', unknown: 'Unknown'};

let pcSummary = null;          // {watched, notify_service, notify_error, last_poll, error, ...}
const pcNearby = new Map();    // id -> location on the map now
let pcSelected = null;
let pcTimer = null;
let pcMoveTimer = null;
let pcNearbyKey = '';
const pcWatchedLayer = L.layerGroup().addTo(mapLayers.chargers);
const pcNearbyLayer = L.layerGroup().addTo(mapLayers.chargers);

const pcWatched = id => (pcSummary ? pcSummary.watched.find(w => w.id === id) : null);
const pcConnectorName = type => ({
    IEC_62196_T2: 'Type 2', IEC_62196_T2_COMBO: 'CCS', CHADEMO: 'CHAdeMO', DOMESTIC_F: 'Schuko', TESLA_S: 'Tesla',
}[type] || prettyWord(String(type || '').toLowerCase()) || 'Connector');

function pcCount(item) {
    if (missing(item.available) || missing(item.total) || !item.total) return '–';
    return `${item.available}/${item.total}`;
}

async function loadPc(quiet) {
    try {
        pcSummary = await api('public-chargers');
    } catch (e) {
        if (!quiet) toast(e.message, 'error');
        return;
    }
    renderPcList();
    drawPcWatched();
    if (pcSelected) renderPcDetail();
}

// The notify actions Home Assistant has, read once per visit to the page
let pcServices = null;         // {services, error}

async function loadPcServices() {
    try {
        pcServices = await api('public-chargers/notify-services');
    } catch (e) {
        pcServices = {services: [], error: e.message};
    }
    if (!pcSummary) return;
    // Fill the list now even when it has focus (renderPcList leaves a focused list alone),
    // keeping what is picked in it
    fillPcNotify(document.getElementById('pc-notify').value);
    renderPcList();
}

function fillPcNotify(chosen) {
    const select = document.getElementById('pc-notify');
    const services = (pcServices && pcServices.services) || [];
    const options = [['', 'No notifications']];
    // A chosen action Home Assistant doesn't (or no longer) know stays visible, marked when the list could be read
    const known = pcServices && !pcServices.error;
    if (chosen && !services.includes(chosen)) options.push([chosen, known ? `${chosen} (not found)` : chosen]);
    for (const service of services) options.push([service, service]);
    select.innerHTML = options.map(([value, text]) =>
        `<option value="${escapeHtml(value)}">${escapeHtml(text)}</option>`).join('');
    select.value = chosen;
}

function renderPcList() {
    const s = pcSummary;
    const rows = document.getElementById('pc-rows');
    const input = document.getElementById('pc-notify');
    if (document.activeElement !== input) fillPcNotify(s.notify_service || '');
    const note = document.getElementById('pc-notify-note');
    note.className = 'pc-note' + (s.notify_error ? ' bad' : '');
    note.textContent = s.notify_error ? `Last notification failed: ${s.notify_error}`
        : pcServices && pcServices.error ? pcServices.error
        : s.notify_service ? 'A notification when a watched charger turns free or taken (per charger below), and the event tesla_public_charger for automations.'
            : 'Choose a notify action of Home Assistant to get notifications; the event tesla_public_charger is sent either way.';
    const status = s.error ? `⚠ ${s.error}` : s.last_poll ? `checked ${fmtAgo(s.last_poll)}` : '';
    const statusEl = document.getElementById('pc-status');
    statusEl.textContent = `${s.watched.length}/${s.max_watched}${status ? ' · ' + status : ''}`;
    statusEl.classList.toggle('bad', Boolean(s.error));
    if (!s.watched.length) {
        rows.innerHTML = `<div class="empty-state">No chargers watched yet.<br>Zoom in on the map, click a charger and press <b>Watch</b>.</div>`;
        return;
    }
    rows.innerHTML = s.watched.map(w => `
        <button type="button" class="pc-row${w.id === pcSelected ? ' selected' : ''}" onclick="selectPc('${escapeHtml(w.id)}', true)">
            <span class="pc-dot-inline ${w.state}" aria-hidden="true"></span>
            <span class="pc-main">
                <span class="pc-name">${escapeHtml(w.label)}</span>
                <span class="pc-sub">${escapeHtml([w.operator, w.power_kw ? `${num(w.power_kw, w.power_kw < 10 ? 1 : 0)} kW` : '', w.notify === 'off' ? '🔕' : ''].filter(Boolean).join(' · '))}</span>
            </span>
            <span class="pc-state ${w.state}">${escapeHtml(PC_STATE[w.state] || w.state)}<small>${pcCount(w)}</small></span>
            ${w.error ? `<span class="pc-err" title="${escapeHtml(w.error)}">⚠</span>` : ''}
        </button>`).join('');
}

// The watched chargers are on the map at any zoom; the others only when zoomed in
function drawPcWatched() {
    pcWatchedLayer.clearLayers();
    for (const w of pcSummary.watched) {
        pcMarker(w, true).addTo(pcWatchedLayer);
    }
}

function pcMarker(item, watched) {
    const marker = L.circleMarker([item.lat, item.lon], {
        radius: watched ? 9 : 6, weight: watched ? 3 : 1.5,
        className: `pc-dot ${item.state || 'unknown'}${watched ? ' watched' : ''}${item.id === pcSelected ? ' selected' : ''}`,
    });
    marker.bindTooltip(`${escapeHtml(watched ? item.label : (item.address || item.id))} · ${escapeHtml(PC_STATE[item.state] || '')} ${pcCount(item)}`);
    marker.on('click', () => selectPc(item.id, false));
    return marker;
}

async function loadPcNearby() {
    if (activeTab !== 'chargers') return;
    const hint = document.getElementById('pc-status');
    if (map.getZoom() < PC_MIN_ZOOM) {
        pcNearbyLayer.clearLayers();
        pcNearby.clear();
        pcNearbyKey = '';
        if (pcSummary && !pcSummary.error) hint.textContent = `${pcSummary.watched.length}/${pcSummary.max_watched} · zoom in to see public chargers`;
        return;
    }
    const b = map.getBounds();
    const bbox = [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].map(v => v.toFixed(4)).join(',');
    if (bbox === pcNearbyKey) return;
    pcNearbyKey = bbox;
    let data;
    try {
        data = await api(`public-chargers/nearby?bbox=${bbox}`);
    } catch (e) {
        pcNearbyKey = '';
        toast(e.message, 'error');
        return;
    }
    if (bbox !== pcNearbyKey) return;  // the map moved on meanwhile
    pcNearby.clear();
    pcNearbyLayer.clearLayers();
    for (const c of data.chargers) {
        pcNearby.set(c.id, c);
        if (!c.watched) pcMarker(c, false).addTo(pcNearbyLayer);
    }
    if (data.truncated) toast('Not all chargers in this area are shown: zoom in further');
    if (pcSelected && !pcWatched(pcSelected)) renderPcDetail();
}

function selectPc(id, pan) {
    pcSelected = id;
    const item = pcWatched(id) || pcNearby.get(id);
    if (item && pan) map.setView([item.lat, item.lon], Math.max(map.getZoom(), 16));
    if (pcSummary) { renderPcList(); drawPcWatched(); }
    renderPcDetail();
    // Selection ring on the nearby dots too
    pcNearbyLayer.clearLayers();
    for (const c of pcNearby.values()) if (!pcWatched(c.id)) pcMarker(c, false).addTo(pcNearbyLayer);
}

function renderPcDetail() {
    const el = document.getElementById('pc-detail');
    const watched = pcWatched(pcSelected);
    const item = watched || pcNearby.get(pcSelected);
    if (!item) {
        el.innerHTML = '<div class="empty-state">Zoom in on the map and click a charger</div>';
        return;
    }
    const title = watched ? watched.label : (item.address || item.id);
    const connectors = (item.connectors || []).map(c => `
        <div class="pc-conn"><span>${escapeHtml(pcConnectorName(c.type))}${c.format === 'CABLE' ? ' · cable' : ''}</span>
        <span class="num">${c.power_kw ? `${num(c.power_kw, c.power_kw < 10 ? 1 : 0)} kW ${escapeHtml(c.power_type || '')}` : ''}</span>
        <span class="num pc-state ${c.total ? (c.available ? 'free' : 'taken') : 'unknown'}">${c.available}/${c.total} free</span></div>`).join('');
    const facts = [
        fact('Status', `<span class="pc-state ${item.state}">${escapeHtml(PC_STATE[item.state] || item.state)}</span> ${pcCount(item)}`),
        fact('Operator', escapeHtml(item.operator || '–')),
        fact('Operator\'s last update', item.updated_ts ? `${fmtAgo(item.updated_ts)}` : '–', item.updated_ts && Date.now() / 1000 - item.updated_ts > 86400 * 2 ? 'warn' : ''),
        watched ? fact('Checked', watched.checked_ts ? fmtAgo(watched.checked_ts) : '–', watched.error ? 'warn' : '') : null,
    ];
    let actions;
    if (watched) {
        actions = `
            <div class="pc-edit">
                <label for="pc-name">Name</label>
                <input id="pc-name" class="input" maxlength="60" value="${escapeHtml(watched.name || '')}" placeholder="${escapeHtml(item.address || item.id)}" onchange="updatePc({name: this.value})">
                <label for="pc-when">Notify</label>
                <select id="pc-when" class="input" onchange="updatePc({notify: this.value})">${PC_NOTIFY.map(([k, l]) => `<option value="${k}"${k === watched.notify ? ' selected' : ''}>${l}</option>`).join('')}</select>
            </div>
            <div class="detail-actions"><span class="grow"></span><button type="button" class="btn btn-small btn-danger" onclick="unwatchPc()">Stop watching</button></div>`;
    } else {
        const full = pcSummary && pcSummary.watched.length >= pcSummary.max_watched;
        actions = `<div class="detail-actions"><button type="button" class="btn btn-primary btn-small" onclick="watchPc()"${full ? ' disabled title="Watching the most already"' : ''}>☆ Watch</button>
            <span class="muted">A notification when it turns free or taken</span></div>`;
    }
    el.innerHTML = `
        <div class="detail">
            <div class="detail-head"><h2>${escapeHtml(title)}</h2><span class="when">${escapeHtml(item.id)}</span></div>
            ${watched && watched.error ? `<div class="note pc-warn">⚠ ${escapeHtml(watched.error)}; showing the last known state.</div>` : ''}
            ${watched && item.address && item.address !== title ? `<div class="muted">${escapeHtml(item.address)}</div>` : ''}
            <div class="facts">${factsGrid(facts)}</div>
            ${connectors ? `<div class="pc-conns">${connectors}</div>` : ''}
            ${actions}
        </div>`;
}

async function watchPc() {
    const item = pcNearby.get(pcSelected);
    if (!item) return;
    try {
        await api('public-chargers/watch', {method: 'POST', body: {id: item.id, lat: item.lat, lon: item.lon}});
        toast('Watching ' + (item.address || item.id), 'success');
    } catch (e) {
        toast(e.message, 'error');
        return;
    }
    pcNearbyKey = '';
    await loadPc();
    loadPcNearby();
}

async function updatePc(changes) {
    try {
        await api('public-chargers/update', {method: 'POST', body: {id: pcSelected, ...changes}});
    } catch (e) {
        toast(e.message, 'error');
    }
    await loadPc();
}

async function unwatchPc() {
    const watched = pcWatched(pcSelected);
    if (!watched) return;
    try {
        await api('public-chargers/unwatch', {method: 'POST', body: {id: watched.id}});
    } catch (e) {
        toast(e.message, 'error');
        return;
    }
    // It stays on the map as an ordinary charger
    pcNearby.set(watched.id, {...watched, watched: false});
    pcNearbyKey = '';
    await loadPc();
    loadPcNearby();
}

async function savePcNotify(event) {
    event.preventDefault();
    try {
        await api('public-chargers/settings', {method: 'POST', body: {notify_service: document.getElementById('pc-notify').value}});
        toast('Saved', 'success');
    } catch (e) {
        toast(e.message, 'error');
    }
    loadPc(true);
}

async function testPcNotify() {
    try {
        await api('public-chargers/test-notify', {method: 'POST'});
        toast('Test notification sent', 'success');
    } catch (e) {
        toast(e.message, 'error');
    }
    loadPc(true);
}

map.on('moveend', () => {
    if (activeTab !== 'chargers') return;
    clearTimeout(pcMoveTimer);
    pcMoveTimer = setTimeout(loadPcNearby, 350);
});

onTab('chargers', () => {
    loadPcServices();
    loadPc().then(() => {
        // The first time: show the watched chargers, if there are any and nothing is in view
        const w = pcSummary && pcSummary.watched;
        if (w && w.length && !w.some(c => map.getBounds().contains([c.lat, c.lon]))) {
            map.fitBounds(L.latLngBounds(w.map(c => [c.lat, c.lon])).pad(0.3), {maxZoom: 16});
        } else {
            loadPcNearby();
        }
    });
    clearInterval(pcTimer);
    pcTimer = setInterval(() => {
        if (activeTab !== 'chargers') { clearInterval(pcTimer); return; }
        loadPc(true);
        pcNearbyKey = '';
        loadPcNearby();
    }, PC_REFRESH_MS);
});
