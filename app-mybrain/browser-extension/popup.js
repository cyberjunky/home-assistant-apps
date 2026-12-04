import { MAX_FILE_MB, settings, share, upload } from './share.js';

const $ = (id) => document.getElementById(id);
const files = [];

async function start() {
    const { ha, token } = await settings();
    if (!ha || !token) {
        $('setup').hidden = false;
        $('open-options').addEventListener('click', () => {
            chrome.runtime.openOptionsPage();
            window.close();
        });
        return;
    }
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const web = /^https?:/i.test(tab?.url || '');
    $('form').hidden = false;
    $('title').textContent = web ? tab.title || tab.url : 'No web page here';
    $('url').textContent = web ? tab.url : 'Save a note or files';
    $('with-page').checked = web;
    $('with-page').disabled = !web;
    $('note').focus();
    draw();

    $('with-page').addEventListener('change', draw);
    $('pick').addEventListener('change', () => { add($('pick').files); $('pick').value = ''; });
    $('files').addEventListener('click', (event) => {
        const button = event.target.closest('[data-remove]');
        if (button) { files.splice(Number(button.dataset.remove), 1); draw(); }
    });
    // Dropped files, and a pasted screenshot or file
    document.body.addEventListener('dragover', (event) => { if ([...event.dataTransfer.types].includes('Files')) event.preventDefault(); });
    document.body.addEventListener('drop', (event) => {
        if (event.dataTransfer.files.length) { event.preventDefault(); add(event.dataTransfer.files); }
    });
    $('note').addEventListener('paste', (event) => {
        const pasted = [...(event.clipboardData?.files || [])];
        if (!pasted.length) return;
        event.preventDefault();
        const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-');
        add(pasted.map((f, i) => (f.name && f.name !== 'image.png' ? f
            : new File([f], `pasted-${stamp}${i ? `-${i}` : ''}.${(f.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`, { type: f.type }))));
    });
    $('note').addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) $('form').requestSubmit();
    });

    $('form').addEventListener('submit', async (event) => {
        event.preventDefault();
        const note = $('note').value;
        const withPage = $('with-page').checked;
        if (!withPage && !files.length && !note.trim()) {
            show('Nothing to save: type a note, pick files or tick the page.', false);
            return;
        }
        $('save').disabled = true;
        try {
            let saved = 0;
            if (files.length) {
                show('Uploading…');
                saved += (await upload(files, note, (part) => show(`Uploading ${Math.round(part * 100)}%… keep this open`))).length;
            }
            if (withPage) {
                show('Saving…');
                await share({ url: tab.url, title: tab.title || '', text: note });
                saved += 1;
            } else if (!files.length) {
                await share({ text: note }); // the note by itself
                saved += 1;
            }
            show(saved > 1 ? `Saved ${saved} items ✓` : 'Saved ✓', true);
            setTimeout(() => window.close(), 900);
        } catch (e) {
            show(e.message, false);
            $('save').disabled = false;
        }
    });
}

function add(list) {
    for (const file of list) {
        if (file.size > MAX_FILE_MB * 1024 * 1024) { show(`${file.name} is larger than ${MAX_FILE_MB} MB.`, false); continue; }
        files.push(file);
    }
    draw();
}

function draw() {
    $('files').hidden = !files.length;
    $('files').replaceChildren(...files.map((file, i) => {
        const row = document.createElement('div');
        row.className = 'file';
        const name = document.createElement('span');
        name.className = 'name';
        name.textContent = `📎 ${file.name}`;
        const size = document.createElement('span');
        size.className = 'size';
        size.textContent = bytes(file.size);
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.dataset.remove = i;
        remove.textContent = '✕';
        remove.setAttribute('aria-label', `Remove ${file.name}`);
        row.append(name, size, remove);
        return row;
    }));
    const page = $('with-page').checked;
    $('note-hint').textContent = page || files.length ? '(optional, goes with everything)' : '(saved as a note)';
}

function bytes(n) {
    if (n < 1024) return `${n} bytes`;
    const units = ['KB', 'MB', 'GB'];
    let i = -1;
    do { n /= 1024; i++; } while (n >= 1024 && i < units.length - 1);
    return `${n.toFixed(n < 10 ? 1 : 0)} ${units[i]}`;
}

function show(text, ok) {
    $('status').textContent = text;
    $('status').className = `status ${ok === true ? 'ok' : ok === false ? 'bad' : ''}`;
}

start();
