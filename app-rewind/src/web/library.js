// Rewind - Library view: search everything, grouped by day.
'use strict';

const lib = {kinds: new Set(), starred: false, clips: false, events: [], loadedFor: null};
const LIB_KINDS = [
    {key: 'ding', label: 'Ding'}, {key: 'human', label: 'Person'}, {key: 'moving_vehicle', label: 'Vehicle'},
    {key: 'package_delivery', label: 'Package'}, {key: 'motion', label: 'Motion'}, {key: 'recording', label: 'Other'},
    {key: 'upload', label: 'Uploaded'},
];
const PAGE = 60;
let libTimer = null;

function libQuery(before) {
    const params = new URLSearchParams();
    const text = document.getElementById('lib-q').value.trim();
    if (text) params.set('q', text);
    if (lib.kinds.size) params.set('kinds', [...lib.kinds].join(','));
    const camera = document.getElementById('lib-camera').value;
    if (camera) params.set('cameras', camera);
    const from = document.getElementById('lib-from').value;
    const to = document.getElementById('lib-to').value;
    if (from) params.set('from', String(Math.floor(new Date(from + 'T00:00:00').getTime() / 1000)));
    if (to) {
        const end = new Date(to + 'T00:00:00');
        end.setDate(end.getDate() + 1);
        params.set('to', String(Math.floor(end.getTime() / 1000)));
    }
    if (lib.starred) params.set('starred', '1');
    if (lib.clips) params.set('clips', '1');
    params.set('limit', String(PAGE));
    if (before) params.set('before', String(before));
    return params.toString();
}

async function loadLibrary(more) {
    const before = more && lib.events.length ? lib.events[lib.events.length - 1].id : null;
    let data;
    try {
        data = await api(`events?${libQuery(before)}`);
    } catch (e) {
        toast(e.message, 'error');
        return;
    }
    lib.events = more ? lib.events.concat(data.events) : data.events;
    document.getElementById('lib-more').hidden = data.events.length < PAGE;
    renderLibrary();
}

function renderLibrary() {
    const el = document.getElementById('library');
    document.getElementById('lib-count').textContent = lib.events.length
        ? `${num(lib.events.length)}${document.getElementById('lib-more').hidden ? '' : '+'} events` : '';
    if (!lib.events.length) {
        el.innerHTML = '<div class="empty-state">Nothing found. Try fewer filters.</div>';
        return;
    }
    const days = new Map();
    lib.events.forEach(e => {
        const day = isoDay(new Date(e.ts * 1000));
        if (!days.has(day)) days.set(day, []);
        days.get(day).push(e);
    });
    let html = '';
    days.forEach((events, day) => {
        const dings = events.filter(e => e.kind === 'ding').length;
        html += `<div class="day-head">${escapeHtml(dayTitle(day))}<small>${num(events.length)} event${events.length === 1 ? '' : 's'}${dings ? ` · ${num(dings)} ding${dings === 1 ? '' : 's'}` : ''}</small></div>
            <div class="cards">${events.map(e => cardHtml(e)).join('')}</div>`;
    });
    el.innerHTML = html;
    bindScrub(el);
}

document.getElementById('library').addEventListener('click', ev => {
    const card = ev.target.closest('.card');
    if (!card) return;
    switchTab('recorder');
    openEvent(Number(card.dataset.id), true);
});

function libSearchSoon() {
    clearTimeout(libTimer);
    libTimer = setTimeout(() => loadLibrary(), 300);
}

function toggleLibFlag(flag) {
    lib[flag] = !lib[flag];
    document.getElementById('lib-' + flag).classList.toggle('active', lib[flag]);
    loadLibrary();
}

function buildLibraryFilters() {
    const kinds = document.getElementById('lib-kinds');
    kinds.innerHTML = LIB_KINDS.map(k => `<button type="button" class="tab chip${lib.kinds.has(k.key) ? ' active' : ''}" data-kind="${k.key}">${k.label}</button>`).join('');
    kinds.querySelectorAll('.tab').forEach(button => button.addEventListener('click', () => {
        const key = button.dataset.kind;
        // Package means delivered or picked up; motion includes Ring's "other motion"
        const keys = {package_delivery: ['package_delivery', 'package_pickup'], motion: ['motion', 'other_motion'], human: ['human', 'loitering']}[key] || [key];
        const on = lib.kinds.has(key);
        keys.forEach(k => { if (on) lib.kinds.delete(k); else lib.kinds.add(k); });
        button.classList.toggle('active', lib.kinds.has(key));
        loadLibrary();
    }));
    const select = document.getElementById('lib-camera');
    const current = select.value;
    select.innerHTML = '<option value="">All cameras</option>' + app.cameras.map(c => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`).join('');
    select.value = current;
}

onTab('library', () => {
    if (!app.status) return;
    buildLibraryFilters();
    loadLibrary();
});
onLibraryChange(() => {
    if (app.tab !== 'library') return;
    buildLibraryFilters();
    // New events come on top; keep what was paged in
    if (lib.events.length <= PAGE) loadLibrary();
});
