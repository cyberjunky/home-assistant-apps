// Sending to MyBrain. Links and notes: the same mobile_app.share event the Home Assistant phone app
// sends; Home Assistant puts the token's user on the event, so the item lands in that person's MyBrain.
// Files: uploaded to MyBrain's own page through Home Assistant's ingress, as the page itself does;
// ingress tells MyBrain the token's user the same way.

export async function settings() {
    const { ha = '', token = '' } = await chrome.storage.local.get(['ha', 'token']);
    return { ha: ha.replace(/\/+$/, ''), token };
}

export function originPattern(ha) {
    return `${new URL(ha).origin}/*`;
}

// Turn Home Assistant's answer into a sentence a person can act on
function explain(status) {
    if (status === 401) return 'Home Assistant refused the token. Make a new one in the options.';
    if (status === 403) return 'This token may not send events: it must belong to an administrator.';
    if (status === 404) return 'No Home Assistant API at that address. Check it in the options.';
    return `Home Assistant answered ${status}.`;
}

async function ready() {
    const { ha, token } = await settings();
    if (!ha || !token) throw new Error('Not set up yet: fill in the options first.');
    if (!(await chrome.permissions.contains({ origins: [originPattern(ha)] }))) {
        throw new Error('The extension may not reach Home Assistant yet: press Save in the options.');
    }
    return { ha, token };
}

async function call(path, init = {}) {
    const { ha, token } = await ready();
    let response;
    try {
        response = await fetch(`${ha}${path}`, {
            ...init,
            headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        });
    } catch {
        throw new Error(`Home Assistant at ${ha} does not answer.`);
    }
    if (!response.ok) throw new Error(explain(response.status));
    return response.json();
}

// Is Home Assistant there, and does it take the token?
export async function check() {
    await call('/api/');
}

// url: the link (empty: the text alone becomes a note). title: the page's title. text: a note or the
// selected text, may be empty.
export async function share({ url = '', title = '', text = '' }) {
    if (url && !/^https?:/i.test(url)) throw new Error('Only web pages can be saved.');
    if (!url && !text.trim()) throw new Error('Nothing to save.');
    const data = { caller: 'browser' };
    if (url) Object.assign(data, { url, subject: title.trim() });
    if (text.trim()) data.text = text.trim();
    await call('/api/events/mobile_app.share', { method: 'POST', body: JSON.stringify(data) });
}

// Home Assistant's websocket: sign in with the token, then send commands and await their answers
function connect(ha, token) {
    const address = new URL(ha);
    address.protocol = address.protocol === 'https:' ? 'wss:' : 'ws:';
    address.pathname = `${address.pathname.replace(/\/+$/, '')}/api/websocket`;
    return new Promise((resolve, reject) => {
        const socket = new WebSocket(address.href);
        const waiting = new Map();
        let next = 0;
        const timer = setTimeout(() => { socket.close(); reject(new Error(`Home Assistant at ${ha} does not answer.`)); }, 10000);
        socket.onerror = () => { clearTimeout(timer); reject(new Error(`Home Assistant at ${ha} does not answer.`)); };
        socket.onclose = () => {
            for (const { fail } of waiting.values()) fail(new Error('Home Assistant closed the connection.'));
            waiting.clear();
        };
        socket.onmessage = (message) => {
            const msg = JSON.parse(message.data);
            if (msg.type === 'auth_required') {
                socket.send(JSON.stringify({ type: 'auth', access_token: token }));
            } else if (msg.type === 'auth_invalid') {
                clearTimeout(timer);
                socket.close();
                reject(new Error('Home Assistant refused the token. Make a new one in the options.'));
            } else if (msg.type === 'auth_ok') {
                clearTimeout(timer);
                resolve({
                    send(type, fields = {}) {
                        const id = ++next;
                        return new Promise((done, fail) => {
                            waiting.set(id, { done, fail });
                            socket.send(JSON.stringify({ id, type, ...fields }));
                        });
                    },
                    close: () => socket.close(),
                });
            } else if (msg.type === 'result' && waiting.has(msg.id)) {
                const { done, fail } = waiting.get(msg.id);
                waiting.delete(msg.id);
                if (msg.success) done(msg.result);
                else fail(new Error(msg.error?.message || msg.error?.code || 'Home Assistant said no.'));
            }
        };
    });
}

// MyBrain's ingress address and a session for the token's user, as the Home Assistant page gets them
async function openMyBrain() {
    const { ha, token } = await ready();
    const socket = await connect(ha, token);
    try {
        let apps;
        try {
            apps = await socket.send('supervisor/api', { endpoint: '/addons', method: 'get' });
        } catch (e) {
            throw new Error(`Home Assistant won't list its apps (${e.message}): the token must be an administrator's.`);
        }
        const app = (apps.addons || []).find((a) => a.slug === 'app-mybrain' || a.slug.endsWith('_app-mybrain'));
        if (!app) throw new Error('MyBrain is not installed in this Home Assistant.');
        const info = await socket.send('supervisor/ingress/info', { slug: app.slug });
        if (info.state !== 'started') throw new Error('MyBrain is not running: start it in Home Assistant.');
        const { session } = await socket.send('supervisor/ingress/session', { slug: app.slug });
        return { address: `${ha}${info.ingress_url.replace(/\/?$/, '/')}`, session };
    } finally {
        socket.close();
    }
}

// Can files be sent? (For the test in the options.)
export async function checkFiles() {
    await openMyBrain();
}

// The ingress session goes along as its cookie on this one request, from this extension only, so the
// cookie of a Home Assistant tab that is open in the browser is never touched
const SESSION_RULE = 1;
async function withSession(url, session, run) {
    await chrome.declarativeNetRequest.updateSessionRules({
        removeRuleIds: [SESSION_RULE],
        addRules: [{
            id: SESSION_RULE,
            priority: 1,
            action: {
                type: 'modifyHeaders',
                requestHeaders: [{ header: 'cookie', operation: 'set', value: `ingress_session=${session}` }],
            },
            condition: { urlFilter: `|${url}|`, initiatorDomains: [chrome.runtime.id], resourceTypes: ['xmlhttprequest'] },
        }],
    });
    try {
        return await run();
    } finally {
        await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [SESSION_RULE] });
    }
}

export const MAX_FILE_MB = 100;

// Files, each an item of its own with the note. onProgress(0..1) while they go up.
export async function upload(files, note = '', onProgress = () => {}) {
    const { address, session } = await openMyBrain();
    const url = `${address}api/upload`;
    const form = new FormData();
    form.append('note', note); // first: MyBrain reads the note before the files
    for (const file of files) form.append('file', file, file.name);
    return withSession(url, session, () => new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', url);
        xhr.setRequestHeader('X-MyBrain-Upload', '1');
        xhr.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
        xhr.onload = () => {
            let body = {};
            try { body = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
            if (xhr.status === 200) resolve(body.ids || []);
            else if (xhr.status === 413) reject(new Error(`A file is larger than ${MAX_FILE_MB} MB.`));
            else if (xhr.status === 401) reject(new Error('Home Assistant did not accept the session. Try again.'));
            else if (xhr.status === 404 || xhr.status === 415) reject(new Error('This MyBrain takes no files yet: update it to 0.1.10 or later.'));
            else reject(new Error(body.error || `MyBrain answered ${xhr.status}.`));
        };
        xhr.onerror = () => reject(new Error('The upload failed: no connection.'));
        xhr.send(form);
    }));
}
