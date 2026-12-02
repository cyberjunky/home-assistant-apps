// Rewind - shared state, formatting, theme, status and the thumbnail cards.
'use strict';

const LS = 'rewind_';
const app = {status: null, library: null, cameras: [], tab: null};

function lsGet(key) { try { return localStorage.getItem(LS + key); } catch (e) { return null; } }
function lsSet(key, value) { try { localStorage.setItem(LS + key, value); } catch (e) { /* only a convenience */ } }

async function api(path, options) {
    const opts = options || {};
    const init = {method: opts.method || (opts.body !== undefined ? 'POST' : 'GET')};
    if (opts.body !== undefined) {
        init.headers = {'Content-Type': 'application/json'};
        init.body = JSON.stringify(opts.body);
    }
    const res = await fetch('api/' + path, init);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
}

// ---------- Formatting ----------
const missing = v => v === null || v === undefined || Number.isNaN(v);
function escapeHtml(text) {
    return String(text ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
}
function num(value, digits) {
    if (missing(value)) return '–';
    return Number(value).toLocaleString(undefined, {minimumFractionDigits: digits || 0, maximumFractionDigits: digits || 0});
}
const pad = n => String(n).padStart(2, '0');
const fmtTime = ts => new Date(ts * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
const fmtShortTime = ts => new Date(ts * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
const fmtDate = ts => new Date(ts * 1000).toLocaleDateString([], {day: 'numeric', month: 'short', year: 'numeric'});
const isoDay = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
function fmtOsdDate(ts) {
    const d = new Date(ts * 1000);
    return `${isoDay(d)} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}
function fmtDuration(seconds) {
    if (missing(seconds)) return '';
    const s = Math.round(seconds);
    return s >= 3600 ? `${Math.floor(s / 3600)}:${pad(Math.floor(s % 3600 / 60))}:${pad(s % 60)}` : `${Math.floor(s / 60)}:${pad(s % 60)}`;
}
function fmtBytes(bytes) {
    if (missing(bytes)) return '–';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0, v = bytes;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return `${num(v, v < 10 && i > 1 ? 1 : 0)} ${units[i]}`;
}
function fmtAgo(ts) {
    const s = Date.now() / 1000 - ts;
    if (s < 60) return 'just now';
    if (s < 3600) return `${Math.floor(s / 60)} min ago`;
    if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
    return fmtDate(ts);
}
function dayTitle(day) {
    const d = new Date(day + 'T00:00:00');
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const diff = Math.round((today - d) / 86400000);
    if (diff === 0) return 'Today';
    if (diff === 1) return 'Yesterday';
    return d.toLocaleDateString([], {weekday: 'long', day: 'numeric', month: 'long', year: d.getFullYear() === today.getFullYear() ? undefined : 'numeric'});
}

// What a camera saw: its words, and the class that gives it its colour
const KIND_NAMES = {
    ding: 'Ding', motion: 'Motion', human: 'Person', loitering: 'Loitering', moving_vehicle: 'Vehicle',
    package_delivery: 'Package', package_pickup: 'Package picked up', other_motion: 'Motion', recording: 'Recording', upload: 'Uploaded',
};
const eventKind = e => e.kind === 'ding' ? 'ding' : (e.label === 'other_motion' ? 'motion' : (e.label || e.kind));
const kindName = k => KIND_NAMES[k] || (k ? k.replace(/_/g, ' ').replace(/^./, c => c.toUpperCase()) : '');
const kindBadge = e => `<span class="kind ${escapeHtml(eventKind(e))}">${escapeHtml(kindName(eventKind(e)))}</span>`;
const STATUS_TEXT = {waiting: 'Waiting for the recording…', snapshot: 'Picture only', missed: 'Missed', failed: 'Not saved'};

const fileUrl = (e, kind) => e && e[kind] ? `files/${e.id}/${kind}?v=${e.updated}` : null;

// ---------- Toasts ----------
function toast(message, type) {
    const el = document.createElement('div');
    el.className = 'toast' + (type ? ' ' + type : '');
    el.textContent = message;
    document.getElementById('toast-root').appendChild(el);
    setTimeout(() => el.remove(), 4000);
}

// ---------- Theme: follows Home Assistant (this page runs in its ingress iframe), or a choice ----------
const THEME_ICONS = {auto: '🌓', light: '☀️', dark: '🌙'};
let themeChoice = new URLSearchParams(window.location.search).get('theme') || lsGet('theme');
if (!THEME_ICONS[themeChoice]) themeChoice = 'auto';

function haDarkMode() {
    try {
        const ha = window.parent !== window && window.parent.document.querySelector('home-assistant');
        return ha && ha.hass && ha.hass.themes ? Boolean(ha.hass.themes.darkMode) : null;
    } catch (e) {
        return null;  // Not inside Home Assistant's frontend
    }
}

function applyTheme() {
    let dark = themeChoice === 'dark';
    if (themeChoice === 'auto') {
        const ha = haDarkMode();
        dark = ha === null ? window.matchMedia('(prefers-color-scheme: dark)').matches : ha;
    }
    const next = dark ? 'dark' : 'light';
    if (document.documentElement.dataset.theme !== next) {
        document.documentElement.dataset.theme = next;
        if (typeof redrawCharts === 'function') setTimeout(redrawCharts, 0);
    }
}

function initThemeToggle() {
    document.getElementById('theme-icon').textContent = THEME_ICONS[themeChoice];
    document.getElementById('theme-toggle').title = themeChoice === 'auto'
        ? 'Theme follows Home Assistant - click for light'
        : `Theme: ${themeChoice} - click to change`;
}

function cycleTheme() {
    themeChoice = {auto: 'light', light: 'dark', dark: 'auto'}[themeChoice];
    lsSet('theme', themeChoice);
    initThemeToggle();
    applyTheme();
}

applyTheme();
// Home Assistant doesn't tell the iframe when its theme changes
setInterval(applyTheme, 2000);
window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme);

// ---------- Views ----------
const TABS = ['recorder', 'library', 'insights', 'settings'];
const tabHooks = {};
const libraryListeners = [];
const statusListeners = [];
// Called after every status poll (every 5 seconds)
function onStatus(fn) { statusListeners.push(fn); }
function onTab(name, fn) { tabHooks[name] = fn; }
// Called when the library changed (a new event, a saved clip)
function onLibraryChange(fn) { libraryListeners.push(fn); }

function switchTab(name) {
    if (!TABS.includes(name)) name = 'recorder';
    app.tab = name;
    document.querySelectorAll('.tab[data-tab]').forEach(t => t.classList.toggle('active', t.dataset.tab === name));
    document.querySelectorAll('.tab-content').forEach(c => c.classList.toggle('active', c.id === 'tab-' + name));
    lsSet('tab', name);
    if (window.location.hash.slice(1).split('/')[0] !== name) history.replaceState(null, '', '#' + name);
    if (typeof hideTip === 'function') hideTip();
    if (tabHooks[name]) tabHooks[name]();
}

// ---------- Status ----------
async function loadStatus() {
    let status;
    try {
        status = await api('status');
    } catch (e) {
        renderStatusbar(null, e.message);
        return;
    }
    const changed = app.library !== null && status.library !== app.library;
    const first = app.status === null;
    app.status = status;
    app.cameras = status.cameras;
    app.library = status.library;
    renderStatusbar(status);
    renderProblems(status.problems);
    document.getElementById('rec').hidden = !status.cameras.some(c => c.summary && c.summary.last && c.summary.last.status === 'waiting');
    if (first || changed) libraryListeners.forEach(fn => fn(first));
    else statusListeners.forEach(fn => fn());
}

function renderProblems(problems) {
    const el = document.getElementById('problems');
    el.hidden = !problems.length;
    el.innerHTML = problems.map(p => `<div>${escapeHtml(p)}</div>`).join('');
}

function renderStatusbar(status, error) {
    const bar = document.getElementById('statusbar');
    if (!status) {
        bar.innerHTML = `<span class="sb-bad">● app not reachable: ${escapeHtml(error || '')}</span>`;
        return;
    }
    const ha = status.connected
        ? '<span class="sb-ok">● Home Assistant</span>'
        : `<span class="sb-bad">● Home Assistant not connected${status.ha_error ? ': ' + escapeHtml(status.ha_error) : ''}</span>`;
    const watching = status.cameras.filter(c => c.enabled && !c.gone).length;
    const disk = status.disk && status.disk.total
        ? `<span class="sb-extra">disk <b>${num(status.disk.used / status.disk.total * 100)}%</b> · ${fmtBytes(status.disk.free)} free</span>` : '';
    bar.innerHTML = `${ha}<span>watching <b>${watching}</b> camera${watching === 1 ? '' : 's'}</span>${disk}
        <span class="spacer"></span><span>Rewind ${escapeHtml(status.version)}</span>`;
}

function updateClock() {
    document.getElementById('clock').textContent = new Date().toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
}

// ---------- Thumbnail cards ----------
// A card shows the thumbnail; moving over it runs through the preview strip, like scrubbing a tape
function cardHtml(e, selected) {
    const thumb = fileUrl(e, 'thumb');
    const style = thumb ? ` style="background-image:url('${thumb}')"` : '';
    const state = !thumb ? `<span class="state">${escapeHtml(e.error || STATUS_TEXT[e.status] || 'No picture')}</span>` : '';
    return `<button type="button" class="card${selected ? ' sel' : ''}" data-id="${e.id}"${e.sprite ? ` data-sprite="${fileUrl(e, 'sprite')}"` : ''}>
        <div class="pic"${style}>${state}${kindBadge(e)}${e.starred ? '<span class="star">★</span>' : ''}${e.duration ? `<span class="dur">${fmtDuration(e.duration)}</span>` : ''}<i class="scrub"></i></div>
        <div class="cap"><span class="t">${fmtShortTime(e.ts)}</span><span class="c">${escapeHtml(e.camera)}</span></div>
    </button>`;
}

const SPRITE_FRAMES = 10;
function bindScrub(root) {
    root.querySelectorAll('.card[data-sprite]').forEach(card => {
        const pic = card.querySelector('.pic');
        const bar = card.querySelector('.scrub');
        const still = pic.style.backgroundImage;
        let loaded = false;
        card.addEventListener('pointermove', ev => {
            const box = pic.getBoundingClientRect();
            const share = Math.min(0.999, Math.max(0, (ev.clientX - box.left) / box.width));
            const frame = Math.floor(share * SPRITE_FRAMES);
            if (!loaded) {
                pic.style.backgroundImage = `url('${card.dataset.sprite}')`;
                pic.style.backgroundSize = `${SPRITE_FRAMES * 100}% 100%`;
                loaded = true;
            }
            pic.style.backgroundPosition = `${frame / (SPRITE_FRAMES - 1) * 100}% 0`;
            bar.style.width = `${share * 100}%`;
        });
        card.addEventListener('pointerleave', () => {
            pic.style.backgroundImage = still;
            pic.style.backgroundSize = '';
            pic.style.backgroundPosition = '';
            bar.style.width = '0';
            loaded = false;
        });
    });
}

window.addEventListener('hashchange', () => {
    const [name, id] = window.location.hash.slice(1).split('/');
    if (TABS.includes(name) && name !== app.tab) switchTab(name);
    if (name === 'recorder' && Number(id) && typeof openEvent === 'function' && (!rec.current || rec.current.id !== Number(id))) openEvent(Number(id), false);
});

// Inside Home Assistant's app panel: a link like /app/<slug>/recorder/12 (a notification) arrives
// as the route after the slug; follow it like a #recorder/12 link
let panelRoute = '';
window.addEventListener('message', e => {
    if (e.source !== window.parent || !e.data || e.data.type !== 'home-assistant/properties') return;
    const path = ((e.data.route && e.data.route.path) || '').replace(/^\/+/, '');
    if (path === panelRoute) return;
    panelRoute = path;
    if (path && TABS.includes(path.split('/')[0])) window.location.hash = path;
});
if (window.parent !== window) window.parent.postMessage({ type: 'home-assistant/subscribe-properties' }, '*');

// ---------- Start ----------
document.addEventListener('DOMContentLoaded', () => {
    initThemeToggle();
    updateClock();
    setInterval(updateClock, 10000);
    const hashTab = window.location.hash.slice(1).split('/')[0];
    switchTab(TABS.includes(hashTab) ? hashTab : (lsGet('tab') || 'recorder'));
    loadStatus();
    setInterval(loadStatus, 5000);
});
