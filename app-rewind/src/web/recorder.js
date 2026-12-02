// Rewind - Recorder view: the cameras, the player and the day's timeline, like a video recorder.
'use strict';

const rec = {camera: lsGet('camera') || null, day: isoDay(new Date()), events: [], current: null, neighbours: {}, speed: 1};
const SPEEDS = [1, 2, 4, 0.5];
const dayStart = day => Math.floor(new Date(day + 'T00:00:00').getTime() / 1000);
const nextDay = day => { const d = new Date(day + 'T00:00:00'); d.setDate(d.getDate() + 1); return isoDay(d); };

function camerasQuery() { return rec.camera ? `&cameras=${encodeURIComponent(rec.camera)}` : ''; }

// ---------- Camera rail ----------
function renderRail() {
    const el = document.getElementById('rail');
    const cameras = app.cameras;
    if (!cameras.length) {
        const connected = app.status && app.status.connected;
        el.innerHTML = `<div class="empty-state" style="padding:20px 8px">${connected
            ? 'No Ring or EZVIZ camera found in Home Assistant'
            : 'Waiting for Home Assistant…'}</div>`;
        return;
    }
    const total = cameras.reduce((n, c) => n + ((c.summary && c.summary.today) || 0), 0);
    let html = `<button type="button" class="cam${rec.camera ? '' : ' active'}" onclick="selectCamera(null)">
        <div class="pic" style="display:flex;align-items:center;justify-content:center;color:#9ba5b3;font-size:18px">▦</div>
        <div><div class="name">All cameras</div><div class="meta"><b>${num(total)}</b> today</div></div></button>`;
    html += cameras.map(c => {
        const last = c.summary && c.summary.last;
        const thumb = last && fileUrl(last, 'thumb');
        const battery = missing(c.battery_level) ? '' : ` · <span class="battery${c.battery_level <= ((app.status.settings || {}).battery_low || 20) ? ' low' : ''}">🔋${num(c.battery_level)}%</span>`;
        const waiting = last && last.status === 'waiting';
        return `<button type="button" class="cam${rec.camera === c.id ? ' active' : ''}${c.enabled ? '' : ' off'}" onclick="selectCamera('${escapeHtml(c.id)}')" title="${escapeHtml(c.model || c.platform)}">
            <div class="pic"${thumb ? ` style="background-image:url('${thumb}')"` : ''}>${waiting ? '<i class="live" title="Waiting for the recording"></i>' : ''}</div>
            <div><div class="name">${escapeHtml(c.name)}</div>
            <div class="meta"><b>${num((c.summary && c.summary.today) || 0)}</b> today${battery}</div>
            <div class="meta">${last ? `${escapeHtml(kindName(eventKind(last)))} · ${fmtAgo(last.ts)}` : (c.enabled ? 'nothing yet' : 'switched off')}</div></div>
        </button>`;
    }).join('');
    el.innerHTML = html;
}

function selectCamera(id) {
    rec.camera = id;
    lsSet('camera', id || '');
    renderRail();
    loadDay();
    loadStrip();
}

// ---------- Player ----------
async function openEvent(id, autoplay) {
    let data;
    try {
        data = await api(`events/${id}`);
    } catch (e) {
        toast(e.message, 'error');
        return;
    }
    rec.current = data.event;
    rec.neighbours = {previous: data.previous, next: data.next};
    renderPlayer(autoplay);
    const day = isoDay(new Date(rec.current.ts * 1000));
    if (day !== rec.day) { rec.day = day; loadDay(); } else renderTimeline();
    document.querySelectorAll('#strip .card').forEach(card => card.classList.toggle('sel', Number(card.dataset.id) === id));
    if (app.tab === 'recorder' && window.location.hash !== `#recorder/${id}`) history.replaceState(null, '', `#recorder/${id}`);
}

function renderPlayer(autoplay) {
    const e = rec.current;
    const screen = document.getElementById('screen');
    const video = fileUrl(e, 'video');
    const thumb = fileUrl(e, 'thumb');
    if (video) {
        screen.innerHTML = `<video src="${video}" ${thumb ? `poster="${thumb}"` : ''} controls playsinline preload="metadata"${autoplay ? ' autoplay' : ''}></video>`;
        const player = screen.querySelector('video');
        player.playbackRate = rec.speed;
        player.addEventListener('play', () => setPlayIcon(true));
        player.addEventListener('pause', () => setPlayIcon(false));
        player.addEventListener('ended', () => { if (lsGet('autonext') === '1' && rec.neighbours.next) step(1, true); });
    } else if (thumb) {
        screen.innerHTML = `<img src="${thumb}" alt="">`;
    } else {
        screen.innerHTML = `<div class="nosignal">${escapeHtml(STATUS_TEXT[e.status] || 'No picture')}${e.error ? '<br>' + escapeHtml(e.error) : ''}</div>`;
    }
    setPlayIcon(false);
    document.getElementById('osd-left').innerHTML = `<div class="big">${escapeHtml(e.camera)}</div><div>${fmtOsdDate(e.ts)}</div>`;
    document.getElementById('osd-right').innerHTML = `${kindBadge(e)}${e.status === 'waiting' ? '<div style="color:var(--rec);margin-top:4px">● REC</div>' : ''}`;
    const facts = [];
    if (e.kind === 'upload' && e.label) facts.push('uploaded');
    if (e.duration) facts.push(fmtDuration(e.duration));
    if (e.size) facts.push(fmtBytes(e.size));
    if (e.status !== 'saved') facts.push(`<span class="why">${escapeHtml(e.error || STATUS_TEXT[e.status] || e.status)}</span>`);
    document.getElementById('deck-info').innerHTML = `${kindBadge(e)}<span>${escapeHtml(dayTitle(isoDay(new Date(e.ts * 1000))))} ${fmtTime(e.ts)}</span><span>${facts.join(' · ')}</span>`;
    document.getElementById('btn-star').classList.toggle('on', Boolean(e.starred));
    const original = document.getElementById('btn-original');
    original.hidden = !e.original;
    if (e.original) original.href = `files/${e.id}/original?v=${e.updated}&download=1`;
    const download = document.getElementById('btn-download');
    const file = video || thumb;
    download.classList.toggle('disabled', !file);
    download.href = file ? `${file}&download=1` : '#';
    document.getElementById('btn-prev').disabled = !rec.neighbours.previous;
    document.getElementById('btn-next').disabled = !rec.neighbours.next;
    document.getElementById('btn-play').disabled = !video;
    document.getElementById('note-row').hidden = false;
    document.getElementById('note').value = e.note || '';
}

function clearPlayer() {
    rec.current = null;
    document.getElementById('screen').innerHTML = '<div class="nosignal">No events yet<br>A ding or motion shows up here</div>';
    document.getElementById('osd-left').innerHTML = '';
    document.getElementById('osd-right').innerHTML = '';
    document.getElementById('deck-info').innerHTML = '';
    document.getElementById('note-row').hidden = true;
}

const player = () => document.querySelector('#screen video');
function setPlayIcon(playing) {
    document.getElementById('play-icon').innerHTML = playing
        ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14M16 5v14"/></svg>'
        : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 5l12 7-12 7z"/></svg>';
}
function togglePlay() {
    const p = player();
    if (!p) return;
    if (p.paused) p.play(); else p.pause();
}
function cycleSpeed() {
    rec.speed = SPEEDS[(SPEEDS.indexOf(rec.speed) + 1) % SPEEDS.length];
    document.getElementById('btn-speed').textContent = `${rec.speed}×`;
    if (player()) player().playbackRate = rec.speed;
}
function step(dir, autoplay) {
    const id = dir < 0 ? rec.neighbours.previous : rec.neighbours.next;
    if (id) openEvent(id, autoplay);
}
async function toggleStar() {
    if (!rec.current) return;
    try {
        const data = await api(`events/${rec.current.id}`, {body: {starred: !rec.current.starred}});
        rec.current = data.event;
        renderPlayer(false);
        toast(rec.current.starred ? 'Starred: kept until you delete it' : 'Star removed', 'success');
    } catch (e) { toast(e.message, 'error'); }
}
async function saveNote() {
    if (!rec.current) return;
    try {
        const data = await api(`events/${rec.current.id}`, {body: {note: document.getElementById('note').value}});
        rec.current = data.event;
        toast('Note saved', 'success');
    } catch (e) { toast(e.message, 'error'); }
}
async function deleteCurrent() {
    const e = rec.current;
    if (!e || !confirm(`Delete this ${kindName(eventKind(e)).toLowerCase()} of ${e.camera} at ${fmtTime(e.ts)}, with its clip?`)) return;
    try {
        await api(`events/${e.id}`, {method: 'DELETE'});
        const next = rec.neighbours.previous || rec.neighbours.next;
        toast('Deleted', 'success');
        if (next) openEvent(next); else clearPlayer();
        loadStatus();
    } catch (err) { toast(err.message, 'error'); }
}

// ---------- Timeline: one row per camera, 24 hours ----------
async function loadDay() {
    const start = dayStart(rec.day);
    const end = dayStart(nextDay(rec.day));
    try {
        const data = await api(`events?from=${start}&to=${end}&limit=500${camerasQuery()}`);
        rec.events = data.events;
    } catch (e) {
        rec.events = [];
    }
    renderTimeline();
}

function renderTimeline() {
    const label = document.getElementById('day-label');
    label.textContent = `${dayTitle(rec.day)} · ${rec.day}`;
    const el = document.getElementById('timeline');
    const start = dayStart(rec.day);
    const span = dayStart(nextDay(rec.day)) - start;
    const rows = new Map();
    app.cameras.filter(c => !rec.camera || c.id === rec.camera).filter(c => c.enabled || c.gone).forEach(c => rows.set(c.id, {name: c.name, events: []}));
    rec.events.forEach(e => {
        if (!rows.has(e.camera_id)) rows.set(e.camera_id, {name: e.camera, events: []});
        rows.get(e.camera_id).events.push(e);
    });
    if (!rows.size) {
        el.innerHTML = '<div class="empty-state tl-empty">No cameras yet</div>';
        return;
    }
    const now = Date.now() / 1000;
    const hours = Array.from({length: 23}, (_, i) => `<i class="hour" style="left:${(i + 1) / 24 * 100}%"></i>`).join('');
    const nowMark = now >= start && now < start + span ? `<i class="now" style="left:${(now - start) / span * 100}%"></i>` : '';
    let html = '';
    rows.forEach((row, id) => {
        const marks = row.events.map(e => `<button type="button" class="tl-mark ${escapeHtml(eventKind(e))}${e.video || e.thumb ? '' : ' nosave'}${rec.current && rec.current.id === e.id ? ' sel' : ''}"
            style="left:${(e.ts - start) / span * 100}%" data-id="${e.id}" title="${fmtTime(e.ts)} · ${escapeHtml(kindName(eventKind(e)))}"></button>`).join('');
        html += `<div class="tl-name" title="${escapeHtml(row.name)}">${escapeHtml(row.name)} <small>${row.events.length || ''}</small></div>
            <div class="tl-track" data-camera="${escapeHtml(id)}">${hours}${nowMark}${marks}</div>`;
    });
    html += `<div></div><div class="tl-ruler">${[0, 3, 6, 9, 12, 15, 18, 21, 24].map(h => `<span${h % 6 ? ' class="minor"' : ''} style="left:${h / 24 * 100}%">${pad(h % 24)}:00</span>`).join('')}</div>`;
    el.innerHTML = html;
    if (!rec.events.length) {
        el.insertAdjacentHTML('beforeend', '<div class="empty-state tl-empty" style="padding:6px">Nothing happened on this day</div>');
    }
}

// A click on a track opens the event nearest to that moment in that row
document.addEventListener('click', ev => {
    const mark = ev.target.closest('.tl-mark');
    if (mark) { openEvent(Number(mark.dataset.id), true); return; }
    const track = ev.target.closest('.tl-track');
    if (track) {
        const box = track.getBoundingClientRect();
        const start = dayStart(rec.day);
        const at = start + (ev.clientX - box.left) / box.width * (dayStart(nextDay(rec.day)) - start);
        const row = rec.events.filter(e => e.camera_id === track.dataset.camera);
        if (!row.length) return;
        const nearest = row.reduce((a, b) => Math.abs(b.ts - at) < Math.abs(a.ts - at) ? b : a);
        openEvent(nearest.id, true);
        return;
    }
    const card = ev.target.closest('#strip .card');
    if (card) openEvent(Number(card.dataset.id), true);
});

function shiftDay(days) {
    const d = new Date(rec.day + 'T00:00:00');
    d.setDate(d.getDate() + days);
    if (d > new Date()) return;
    rec.day = isoDay(d);
    loadDay();
}
function goToday() { rec.day = isoDay(new Date()); loadDay(); }
function pickDay() {
    const input = document.createElement('input');
    input.type = 'date';
    input.value = rec.day;
    input.max = isoDay(new Date());
    input.style.position = 'fixed';
    input.style.opacity = '0';
    document.body.appendChild(input);
    input.addEventListener('change', () => { if (input.value) { rec.day = input.value; loadDay(); } input.remove(); });
    input.addEventListener('blur', () => setTimeout(() => input.remove(), 200));
    if (input.showPicker) input.showPicker(); else input.click();
}

// ---------- Latest ----------
async function loadStrip() {
    const el = document.getElementById('strip');
    try {
        const data = await api(`events?limit=24${camerasQuery()}`);
        el.innerHTML = data.events.length
            ? data.events.map(e => cardHtml(e, rec.current && rec.current.id === e.id)).join('')
            : '<div class="empty-state" style="padding:16px">Nothing recorded yet</div>';
        bindScrub(el);
        return data.events;
    } catch (e) {
        el.innerHTML = `<div class="empty-state">${escapeHtml(e.message)}</div>`;
        return [];
    }
}

function renderKindLegend() {
    document.getElementById('kind-legend').innerHTML = [
        ['ding', 'k-ding'], ['motion', 'k-motion'], ['human', 'k-human'], ['moving_vehicle', 'k-vehicle'], ['package_delivery', 'k-package'],
    ].map(([k, v]) => `<span><i style="background:var(--${v})"></i>${kindName(k)}</span>`).join('');
}

setPlayIcon(false);

// ---------- Keys ----------
document.addEventListener('keydown', ev => {
    if (app.tab !== 'recorder' || document.querySelector('dialog[open]') || ev.target.closest('input, textarea, select') || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const keys = {
        ArrowLeft: () => step(-1, true), ArrowRight: () => step(1, true), ' ': togglePlay,
        s: toggleStar, Delete: deleteCurrent, j: () => step(-1, true), l: () => step(1, true), k: togglePlay,
    };
    if (keys[ev.key]) { ev.preventDefault(); keys[ev.key](); }
});

onLibraryChange(async first => {
    renderRail();
    loadDay();
    const events = await loadStrip();
    if (first) {
        const wanted = Number(window.location.hash.split('/')[1]);
        if (wanted) openEvent(wanted, false);
        else if (events.length) openEvent(events[0].id, false);
        else clearPlayer();
    }
});
onStatus(() => { if (app.tab === 'recorder') renderRail(); });
onTab('recorder', () => { renderKindLegend(); if (app.status) { renderRail(); renderTimeline(); } });
