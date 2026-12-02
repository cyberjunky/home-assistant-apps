// Rewind - Settings view: where the clips go, notifications and the cameras.
'use strict';

const EVENT_NAMES = {
    ding: 'ding', motion: 'plain motion', human: 'person', moving_vehicle: 'vehicle',
    package_delivery: 'package delivered', package_pickup: 'package picked up', loitering: 'loitering',
};
let settingsFilled = false;

function fillSettings() {
    const s = app.status.settings;
    document.getElementById('set-path').value = s.storage_path;
    document.getElementById('set-days').value = s.keep_days;
    document.getElementById('set-gb').value = s.max_gb;
    document.getElementById('set-width').value = String(s.clip_width);
    document.getElementById('set-original').checked = Boolean(s.keep_original);
    document.getElementById('path-hint').textContent =
        `Under ${app.status.storage_roots.join(' or ')}. Existing clips are not moved: move the folder yourself and they keep working.`;
    const checks = {ding: 'notify_ding', person: 'notify_person', package: 'notify_package', motion: 'notify_motion', saved: 'notify_saved', problems: 'notify_problems'};
    Object.entries(checks).forEach(([id, key]) => { document.getElementById('n-' + id).checked = Boolean(s[key]); });
    document.getElementById('n-cooldown').value = s.notify_cooldown_min;
    document.getElementById('n-battery').value = s.battery_low;
    document.getElementById('n-disk').value = s.disk_warn_pct;
    settingsFilled = true;
}

function renderDisk() {
    const disk = app.status.disk;
    const el = document.getElementById('disk-info');
    if (!disk || disk.error) {
        el.innerHTML = `<div class="panel-sub" style="color:var(--danger-color)">${escapeHtml((disk && disk.error) || 'Not usable')}</div>`;
        return;
    }
    const used = disk.used / disk.total * 100;
    el.innerHTML = `<div class="meter"><i style="width:${used}%;background:${used >= app.status.settings.disk_warn_pct ? 'var(--danger-color)' : 'var(--primary-color)'}"></i></div>
        <div class="meter-legend"><span>${num(used)}% of ${fmtBytes(disk.total)} in use · ${fmtBytes(disk.free)} free${disk.writable === false ? ' · <b style="color:var(--danger-color)">not writable</b>' : ''}</span></div>`;
}

async function loadNotifyServices() {
    const select = document.getElementById('set-notify');
    const current = app.status.settings.notify_service;
    let services = [];
    try {
        services = (await api('notify-services')).services;
    } catch (e) { /* only the current one */ }
    if (current && !services.includes(current) && !services.includes('notify.' + current)) services.unshift(current);
    select.innerHTML = '<option value="">Don\'t send notifications</option>'
        + services.map(s => `<option value="${escapeHtml(s)}">${escapeHtml(s === 'telegram_bot' ? 'Telegram bot (clips as video)' : s.replace(/^notify\./, ''))}</option>`).join('');
    select.value = current && !current.includes('.') && services.includes('notify.' + current) ? 'notify.' + current : current;
}

function renderCameras() {
    const el = document.getElementById('cameras');
    const events = app.status.record_events;
    const ignored = app.status.ignore_cameras;
    document.getElementById('events-config').innerHTML = `Recording ${events.length ? events.map(e => `<b>${escapeHtml(EVENT_NAMES[e] || e)}</b>`).join(', ') : '<b>nothing</b>'}`
        + `${ignored.length ? `; ignoring ${ignored.map(n => `<b>${escapeHtml(n)}</b>`).join(', ')}` : ''}.`
        + ' Change this in the app configuration (Settings → Apps → Rewind → Configuration). A camera switched off here is skipped too.';
    const cameras = app.cameras.filter(c => !c.gone);
    if (!cameras.length) {
        el.innerHTML = `<div class="empty-state">${app.status.connected ? 'No Ring or EZVIZ camera found in Home Assistant.' : 'Waiting for Home Assistant…'}</div>`;
        return;
    }
    el.innerHTML = cameras.map(c => {
        const what = [];
        what.push(c.platform === 'ring' ? 'Ring' : 'EZVIZ');
        what.push(Object.values(c.triggers).filter((v, i, a) => a.indexOf(v) === i).join(' + '));
        if (c.clips) what.push('saves clips');
        else if (c.platform === 'ring' && c.recording_disabled) what.push('<span class="warn">no clips: the Last recording camera is disabled in Home Assistant</span>');
        else if (c.platform === 'ring') what.push('<span class="warn">no clips: Ring offers no recordings (Ring Protect)</span>');
        else if (c.clip_service) what.push(c.clips_choice === 'off' ? 'pictures; clips are off' : `pictures, and the clip ${c.clips_choice === 'person' ? 'when it sees a person' : 'of every motion'}`);
        else what.push('pictures only: clips need the <a href="https://github.com/cyberjunky/home-assistant-ezviz" target="_blank" rel="noopener">custom EZVIZ integration</a>');
        if (!missing(c.battery_level)) what.push(`battery ${num(c.battery_level)}%`);
        if (c.ignored) what.push('<span class="warn">ignored in the app configuration</span>');
        const actions = [];
        if (c.platform === 'ring' && c.recording_disabled) actions.push(`<button type="button" class="btn btn-small btn-primary" onclick="enableRecording('${escapeHtml(c.id)}', this)">Enable clips</button>`);
        if (c.clip_service) actions.push(`<select class="select" title="A battery camera stays awake for about a minute per clip" onchange="saveCamera('${escapeHtml(c.id)}', {clips: this.value})">
            ${[['off', 'Clips: off'], ['person', 'Clips: a person'], ['all', 'Clips: every motion']].map(([v, t]) => `<option value="${v}"${c.clips_choice === v ? ' selected' : ''}>${t}</option>`).join('')}</select>`);
        if (c.clips) actions.push(`<button type="button" class="btn btn-small" onclick="grabLast('${escapeHtml(c.id)}', this)" title="Save the camera's last recording in the library now">Save last recording</button>`);
        return `<div class="camrow">
            <label class="switch" title="Watch this camera"><input type="checkbox" ${c.switched_on !== false ? 'checked' : ''} onchange="saveCamera('${escapeHtml(c.id)}', {enabled: this.checked})"><span></span></label>
            <div><input class="input" value="${escapeHtml(c.name === c.ha_name ? '' : c.name)}" placeholder="${escapeHtml(c.ha_name)}" maxlength="60" onchange="saveCamera('${escapeHtml(c.id)}', {name: this.value})" aria-label="Name in Rewind">
                <div class="what">${what.filter(Boolean).join(' · ')}</div></div>
            <div class="detail-actions">${actions.join('')}</div>
        </div>`;
    }).join('');
}

function renderAbout() {
    const s = app.status;
    document.getElementById('about').innerHTML = [
        ['Version', escapeHtml(s.version)],
        ['Home Assistant', s.connected ? 'connected' : 'not connected'],
        ['Clips in', escapeHtml(s.settings.storage_path)],
        ['Notifications', escapeHtml(s.settings.notify_service || 'off') + (s.notify_error ? ` <span style="color:var(--danger-color)">(last one failed)</span>` : '')],
    ].map(([l, v]) => `<div class="info-row"><span class="info-label">${l}</span><span class="info-value">${v}</span></div>`).join('');
}

async function saveSettings(body, button) {
    if (button) button.disabled = true;
    try {
        await api('settings', {body});
        toast('Saved', 'success');
        await loadStatus();
        return true;
    } catch (e) {
        toast(e.message, 'error');
        return false;
    } finally {
        if (button) button.disabled = false;
    }
}

function saveStorage(button) {
    saveSettings({
        storage_path: document.getElementById('set-path').value.trim(),
        keep_days: Number(document.getElementById('set-days').value),
        max_gb: Number(document.getElementById('set-gb').value),
        clip_width: Number(document.getElementById('set-width').value),
        keep_original: document.getElementById('set-original').checked,
    }, button).then(ok => { if (ok) renderDisk(); });
}

function saveNotify(button) {
    saveSettings({
        notify_service: document.getElementById('set-notify').value,
        notify_ding: document.getElementById('n-ding').checked,
        notify_person: document.getElementById('n-person').checked,
        notify_package: document.getElementById('n-package').checked,
        notify_motion: document.getElementById('n-motion').checked,
        notify_saved: document.getElementById('n-saved').checked,
        notify_problems: document.getElementById('n-problems').checked,
        notify_cooldown_min: Number(document.getElementById('n-cooldown').value),
        battery_low: Number(document.getElementById('n-battery').value),
        disk_warn_pct: Number(document.getElementById('n-disk').value),
    }, button);
}

async function testNotify(button) {
    button.disabled = true;
    try {
        const data = await api('notify-test', {body: {}});
        toast(data.sent ? 'Sent: check your phone' : `Not sent: ${data.error || 'unknown error'}`, data.sent ? 'success' : 'error');
    } catch (e) {
        toast(e.message, 'error');
    }
    button.disabled = false;
}

function saveCamera(id, change) {
    saveSettings({cameras: {[id]: change}}).then(() => renderCameras());
}

async function enableRecording(id, button) {
    button.disabled = true;
    try {
        toast((await api(`cameras/${encodeURIComponent(id)}/enable-recording`, {body: {}})).result, 'success');
    } catch (e) {
        toast(e.message, 'error');
        button.disabled = false;
    }
}

async function grabLast(id, button) {
    button.disabled = true;
    try {
        const result = (await api(`cameras/${encodeURIComponent(id)}/grab`, {body: {}})).result;
        toast(result, result === 'Saved' ? 'success' : undefined);
        loadStatus();
    } catch (e) {
        toast(e.message, 'error');
    }
    button.disabled = false;
}

function renderSettings() {
    if (!app.status) return;
    if (!settingsFilled) {
        fillSettings();
        loadNotifyServices();
    }
    renderDisk();
    renderCameras();
    renderAbout();
}

onTab('settings', () => { settingsFilled = false; renderSettings(); });
onLibraryChange(() => { if (app.tab === 'settings') renderSettings(); });
onStatus(() => {
    if (app.tab !== 'settings' || !app.status) return;
    renderDisk();
    renderAbout();
    // Not while a name is being typed
    if (!document.activeElement || !document.activeElement.closest('#cameras')) renderCameras();
});
