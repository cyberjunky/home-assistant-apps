// Rewind - Library view: search everything, grouped by day.
'use strict';

const lib = {kinds: new Set(), starred: false, clips: false, events: [], loadedFor: null, selecting: false, picked: new Set(), anchor: null};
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
        const pick = lib.selecting ? `<button type="button" class="day-pick" data-day="${day}">${events.every(e => lib.picked.has(e.id)) ? 'Unselect day' : 'Select day'}</button>` : '';
        html += `<div class="day-head">${escapeHtml(dayTitle(day))}<small>${num(events.length)} event${events.length === 1 ? '' : 's'}${dings ? ` · ${num(dings)} ding${dings === 1 ? '' : 's'}` : ''}</small>${pick}</div>
            <div class="cards">${events.map(e => cardHtml(e, lib.selecting && lib.picked.has(e.id))).join('')}</div>`;
    });
    el.innerHTML = html;
    el.classList.toggle('selecting', lib.selecting);
    if (!lib.selecting) bindScrub(el);
    renderSelection();
}

document.getElementById('library').addEventListener('click', ev => {
    const dayPick = ev.target.closest('.day-pick');
    if (dayPick) {
        const events = lib.events.filter(e => isoDay(new Date(e.ts * 1000)) === dayPick.dataset.day);
        const all = events.every(e => lib.picked.has(e.id));
        events.forEach(e => { if (all) lib.picked.delete(e.id); else lib.picked.add(e.id); });
        renderLibrary();
        return;
    }
    const card = ev.target.closest('.card');
    if (!card) return;
    const id = Number(card.dataset.id);
    if (lib.selecting) {
        pickCard(id, ev.shiftKey);
        return;
    }
    switchTab('recorder');
    openEvent(id, true);
});

// ---------- Selecting several to delete them together ----------
function setSelecting(on) {
    lib.selecting = on;
    if (!on) { lib.picked.clear(); lib.anchor = null; }
    document.getElementById('lib-select').classList.toggle('active', on);
    renderLibrary();
}

function pickCard(id, range) {
    const ids = lib.events.map(e => e.id);
    if (range && lib.anchor !== null && ids.includes(lib.anchor)) {
        // Shift: everything from the last card picked to this one, the same way as that one
        const [a, b] = [ids.indexOf(lib.anchor), ids.indexOf(id)].sort((x, y) => x - y);
        const on = lib.picked.has(lib.anchor);
        ids.slice(a, b + 1).forEach(i => { if (on) lib.picked.add(i); else lib.picked.delete(i); });
    } else {
        if (lib.picked.has(id)) lib.picked.delete(id); else lib.picked.add(id);
        lib.anchor = id;
    }
    renderLibrary();
}

function selectShown() {
    lib.events.forEach(e => lib.picked.add(e.id));
    renderLibrary();
}

function clearSelection() {
    lib.picked.clear();
    lib.anchor = null;
    renderLibrary();
}

function renderSelection() {
    // Only what is still shown counts (a filter change can hide picked ones)
    const shown = new Set(lib.events.map(e => e.id));
    [...lib.picked].forEach(id => { if (!shown.has(id)) lib.picked.delete(id); });
    document.getElementById('lib-selbar').hidden = !lib.selecting;
    const n = lib.picked.size;
    document.getElementById('lib-selcount').textContent = n ? `${num(n)} selected` : 'Nothing selected';
    document.getElementById('lib-delete').disabled = !n;
}

async function deleteSelected() {
    const picked = lib.events.filter(e => lib.picked.has(e.id));
    if (!picked.length) return;
    const starred = picked.filter(e => e.starred).length;
    const what = `${num(picked.length)} event${picked.length === 1 ? '' : 's'}`;
    const note = starred ? `\n\n${num(starred)} of them ${starred === 1 ? 'is' : 'are'} starred.` : '';
    if (!confirm(`Delete ${what}, with their clips and pictures?${note}`)) return;
    const button = document.getElementById('lib-delete');
    button.disabled = true;
    try {
        const data = await api('events/delete', {body: {ids: picked.map(e => e.id)}});
        toast(`Deleted ${num(data.deleted)} event${data.deleted === 1 ? '' : 's'}`, 'success');
        lib.picked.clear();
        lib.anchor = null;
        if (rec.current && picked.some(e => e.id === rec.current.id)) clearPlayer();
        await loadLibrary();
        loadStatus();
    } catch (e) {
        toast(e.message, 'error');
        renderSelection();
    }
}

document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape' && lib.selecting && app.tab === 'library' && !document.querySelector('dialog[open]')) setSelecting(false);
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
