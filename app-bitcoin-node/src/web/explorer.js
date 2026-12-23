// Bitcoin Node dashboard - the Explorer: a block by its height or hash, or a transaction by its id,
// read from your own node, with the text people have written into the chain.

// seq: only the answer to the latest lookup is shown, when an earlier one comes back later
const explore = {query: '', data: null, tx: null, busy: false, error: '', seq: 0};

const KIND_NAMES = {
    coinbase: 'in the coinbase',
    op_return: 'in an OP_RETURN output',
    outputs: 'written into its outputs',
};
const OUTPUT_TYPES = {
    pubkeyhash: 'P2PKH', scripthash: 'P2SH', witness_v0_keyhash: 'P2WPKH', witness_v0_scripthash: 'P2WSH',
    witness_v1_taproot: 'P2TR', nulldata: 'OP_RETURN', pubkey: 'P2PK', multisig: 'bare multisig',
    anchor: 'anchor', nonstandard: 'non-standard', witness_unknown: 'future witness',
};

const txLink = (txid, block, label) =>
    `<a href="#" class="mono" data-tx="${escapeHtml(txid)}" data-block="${escapeHtml(block || '')}" title="${escapeHtml(txid)}">${escapeHtml(label || shorten(txid, 10, 8))}</a>`;
const blockLink = (query, label) =>
    `<a href="#" class="mono" data-block-query="${escapeHtml(query)}">${escapeHtml(label)}</a>`;
// Blocks go back to 2009: past a year, days say little
const longAgo = ts => { const years = (Date.now() / 1000 - ts) / 31557600; return years < 1 ? fmtAgo(ts) : `${num(years, 1)} years ago`; };
const chainText = text => `<pre class="chain-text">${escapeHtml(text)}</pre>`;

// From another page: a block card or a table row
function openExplorer(query) {
    switchTab('explorer');
    runSearch(String(query));
}

async function explorerGet(path) {
    const response = await fetch('api/' + path);
    const answer = await response.json().catch(() => ({error: `Request failed (${response.status})`}));
    if (!response.ok) throw new Error(answer.error || `Request failed (${response.status})`);
    return answer;
}

// A lookup. page: another page of the block on screen, asked for by its hash so a new block can't change it
async function runSearch(query, page) {
    const seq = ++explore.seq;
    if (page === undefined) {
        explore.query = query;
        const input = document.getElementById('ex-q');
        if (input) input.value = query;
    }
    explore.busy = true;
    explore.error = '';
    drawExplorer();
    try {
        const answer = await explorerGet(`explore?q=${encodeURIComponent(page === undefined ? query : explore.data.hash)}&page=${page || 0}`);
        if (seq !== explore.seq) return;
        explore.data = answer.kind === 'block' ? answer.block : null;
        explore.tx = answer.kind === 'tx' ? answer.tx : null;
        if (page === undefined) document.getElementById('pages').scrollTop = 0;
    } catch (e) {
        if (seq !== explore.seq) return;
        explore.error = e.message;
    }
    explore.busy = false;
    drawExplorer();
}

async function openTx(txid, block) {
    const seq = ++explore.seq;
    explore.busy = true;
    drawExplorer();
    try {
        const answer = await explorerGet(`tx?txid=${encodeURIComponent(txid)}${block ? `&block=${encodeURIComponent(block)}` : ''}`);
        if (seq !== explore.seq) return;
        explore.tx = answer.tx;
        explore.error = '';
    } catch (e) {
        if (seq !== explore.seq) return;
        explore.error = e.message;
    }
    explore.busy = false;
    drawExplorer();
    const panelEl = document.getElementById('ex-tx');
    if (panelEl && explore.tx) panelEl.scrollIntoView({block: 'start'});
}

function drawExplorer() {
    const b = explore.data;
    drawStories();
    fill('ex-error', explore.error ? `<div class="setup-hint bad"><span>${escapeHtml(explore.error)}</span></div>` : '');
    fill('ex-busy', explore.busy ? 'reading from your node…' : '');
    for (const [id, target] of [['ex-prev', b && b.height > 0 ? b.height - 1 : null], ['ex-next', b && b.next ? b.height + 1 : null]]) {
        const button = document.getElementById(id);
        if (button) { button.disabled = target === null; button.dataset.target = target === null ? '' : target; }
    }
    fill('ex-tx', explore.tx ? txHtml(explore.tx) : '');
    if (!b) {
        fill('ex-block', explore.tx || explore.busy || explore.error ? '' : '<div class="empty-state">Type a block height, a block hash or a transaction id.</div>');
        return;
    }
    // A transaction looked up on its own is shown without the block it came from
    if (explore.tx && !b.tx_page.some(t => t.txid === explore.tx.txid) && explore.tx.block !== b.hash) {
        fill('ex-block', '');
        return;
    }
    fill('ex-block', blockHtml(b));
}

const mainChain = () => app.status.node.chain === 'main';
function drawStories() {
    if (!mainChain()) return;
    const height = explore.data && explore.data.height;
    fill('ex-stories', `<div class="section-title">Blocks with a story</div><div class="stories">${STORIES.map(s =>
        `<button type="button" class="story" data-block-query="${s.height}" data-story="${s.height}"><span class="story-title">${escapeHtml(s.title)}</span><span class="story-block">${num(s.height)} · ${s.year}</span></button>`).join('')}</div>`);
    // Marked without drawing the row again, so it stays where it was scrolled to
    document.querySelectorAll('[data-story]').forEach(el => el.classList.toggle('active', Number(el.dataset.story) === height));
}
function storyHtml(b) {
    const story = mainChain() && STORIES.find(s => s.height === b.height);
    return story ? `<div class="setup-hint info"><span><b>${escapeHtml(story.title)}.</b> ${escapeHtml(story.text)}</span></div>` : '';
}

function blockHtml(b) {
    const full = Math.min(1, b.weight / 4e6);
    const tiles = [
        tile('Block', num(b.height), b.confirmations > 0 ? `${num(b.confirmations)} confirmation${b.confirmations === 1 ? '' : 's'}` : 'not in the main chain', b.confirmations > 0 ? '' : 'warn'),
        tile('Mined', escapeHtml(fmtDate(b.time)), `${escapeHtml(fmtTime(b.time))} · ${escapeHtml(longAgo(b.time))}`),
        tile('Transactions', num(b.tx_count), `${escapeHtml(fmtBytes(b.size, 2))} · ${escapeHtml(plainPct(full, 0))} full`),
        tile('Reward', missing(b.reward) ? '–' : `${num(b.reward, 4)}<small> BTC</small>`, missing(b.fees) ? 'statistics not available' : `${escapeHtml(btc(b.subsidy, 4))} new · ${escapeHtml(btc(b.fees, 4))} fees`),
        tile('Median fee', missing(b.fee_median) ? '–' : feeHtml(b.fee_median), 'paid in this block'),
        tile('Miner', b.miner ? escapeHtml(b.miner) : '–', b.miner ? 'from the coinbase' : 'no pool tag in the coinbase'),
    ];
    const details = [
        infoRow('Hash', `<span title="${escapeHtml(b.hash)}">${escapeHtml(b.hash)}</span>`),
        infoRow('Previous block', b.height > 0 ? blockLink(b.prev, shorten(b.prev, 16, 10)) : 'none: this is the first block'),
        infoRow('Next block', b.next ? blockLink(b.next, shorten(b.next, 16, 10)) : 'not mined yet'),
        infoRow('Mined at', escapeHtml(new Date(b.time * 1000).toLocaleString())),
        infoRow('Merkle root', `<span title="${escapeHtml(b.merkle)}">${escapeHtml(shorten(b.merkle, 16, 10))}</span>`),
        infoRow('Difficulty', escapeHtml(fmtBig(b.difficulty))),
        infoRow('Bits · nonce', `${escapeHtml(b.bits)} · ${num(b.nonce)}`),
        infoRow('Version', `0x${escapeHtml(b.version_hex)}`),
        infoRow('Size · weight', `${escapeHtml(fmtBytes(b.size, 2))} · ${num(b.weight)} WU`),
        infoRow('Coinbase text', b.coinbase_text ? escapeHtml(b.coinbase_text) : '–'),
    ];
    const texts = b.texts.map(t => `<div class="chain-text-item">
            <div class="chain-text-head">Transaction #${num(t.position)} · ${escapeHtml(KIND_NAMES[t.kind] || t.kind)} · ${txLink(t.txid, b.hash)}</div>
            ${chainText(t.text)}
        </div>`).join('');
    const notes = b.notes.length ? `<details class="chain-notes"><summary>${num(b.notes.length)} note${b.notes.length === 1 ? '' : 's'} for machines: swap orders, hashes, references</summary>
            ${b.notes.map(t => `<div class="chain-note">${txLink(t.txid, b.hash, `#${num(t.position)}`)}<span class="mono">${escapeHtml(t.text)}</span></div>`).join('')}
        </details>` : '';
    const coinbase = b.height === 0 && b.coinbase_text ? chainText(b.coinbase_text) : '';
    const textBody = coinbase + texts + notes || '<div class="empty-state">No text found in this block.</div>';
    const rows = b.tx_page.map(t => `<tr class="clickable" data-tx="${escapeHtml(t.txid)}" data-block="${escapeHtml(b.hash)}">
            ${td(num(t.position), 'n')}
            ${td(`<span class="mono" title="${escapeHtml(t.txid)}">${escapeHtml(shorten(t.txid, 14, 10))}</span>${t.coinbase ? ` ${badge('', 'coinbase')}` : ''}${t.text ? ` ${badge('ok', 'text')}` : ''}`)}
            ${td(num(t.inputs), 'n')}
            ${td(num(t.outputs), 'n')}
            ${td(escapeHtml(btc(t.value, 8)), 'n')}
            ${td(`${num(t.vsize)} vB`, 'n')}
        </tr>`).join('');
    const pager = b.pages > 1 ? `<div class="pager">
            <button type="button" class="btn" data-page="${b.page - 1}" ${b.page === 0 ? 'disabled' : ''}>‹ Earlier</button>
            <span>page ${num(b.page + 1)} of ${num(b.pages)}</span>
            <button type="button" class="btn" data-page="${b.page + 1}" ${b.page + 1 >= b.pages ? 'disabled' : ''}>Later ›</button>
        </div>` : '';
    const first = b.page * b.per_page + 1;
    return `${storyHtml(b)}<div class="tiles kpi-tiles">${tiles.join('')}</div>
        <div class="dash-grid wide-left">
            ${panel('Text in this block', b.texts.length ? `${num(b.texts.length)} found` : '', `<div class="chain-texts">${textBody}</div>`)}
            ${panel('Block', '', details.join(''))}
        </div>
        ${panel('Transactions', b.tx_count > b.per_page ? `${num(first)} to ${num(first + b.tx_page.length - 1)} of ${num(b.tx_count)}` : `${num(b.tx_count)}`,
            `<div class="table-wrap">${table([{label: '#', n: 1}, {label: 'Transaction'}, {label: 'Inputs', n: 1}, {label: 'Outputs', n: 1}, {label: 'Paid out', n: 1}, {label: 'Size', n: 1}], [rows], {})}</div>${pager}`)}`;
}

function txHtml(t) {
    const inputs = t.inputs.map(i => `<tr>
            ${td(i.coinbase ? 'new coins: the miner\'s reward' : `<span class="mono" title="${escapeHtml(i.address)}">${escapeHtml(i.address ? shorten(i.address, 14, 10) : '–')}</span>`)}
            ${td(i.coinbase ? '' : `<span class="mono sub" title="${escapeHtml(i.txid)}:${escapeHtml(i.vout)}">${escapeHtml(shorten(i.txid, 8, 6))}:${escapeHtml(i.vout)}</span>`)}
            ${td(missing(i.value) ? '–' : escapeHtml(btc(i.value, 8)), 'n')}
        </tr>`).join('');
    const outputs = t.outputs.map(o => `<tr>
            ${td(num(o.n), 'n')}
            ${td(o.type === 'nulldata' ? (o.text ? `<span class="chain-inline">${escapeHtml(o.text)}</span>` : '<span class="sub">data</span>') : `<span class="mono" title="${escapeHtml(o.address)}">${escapeHtml(o.address ? shorten(o.address, 16, 10) : '–')}</span>`, 'wrap')}
            ${td(escapeHtml(OUTPUT_TYPES[o.type] || o.type))}
            ${td(escapeHtml(btc(o.value, 8)), 'n')}
        </tr>`).join('');
    const more = (shown, total, what) => total > shown ? `<div class="pager">and ${num(total - shown)} more ${what}</div>` : '';
    const block = t.block ? (t.height !== null ? blockLink(t.block, num(t.height)) : blockLink(t.block, shorten(t.block, 12, 8))) : 'waiting in the mempool';
    return `<div class="panel ex-tx-panel"><div class="panel-body">
            <div class="chart-title"><span>Transaction</span><button type="button" class="btn btn-small" data-close-tx>Close</button></div>
            <div class="dash-grid">
                <div>
                    ${infoRow('Id', `<span title="${escapeHtml(t.txid)}">${escapeHtml(t.txid)}</span>`)}
                    ${infoRow('Block', block)}
                    ${infoRow('Confirmations', t.confirmations ? num(t.confirmations) : 'none yet')}
                    ${t.time ? infoRow('Mined at', escapeHtml(new Date(t.time * 1000).toLocaleString())) : ''}
                </div>
                <div>
                    ${infoRow('Paid out', escapeHtml(btc(t.value, 8)))}
                    ${infoRow('Fee', missing(t.fee) ? (t.inputs[0] && t.inputs[0].coinbase ? 'none: new coins' : '–') : `${escapeHtml(btc(t.fee, 8))} · ${escapeHtml(feeRate(t.fee_rate))} sat/vB`)}
                    ${infoRow('Size', `${num(t.vsize)} vB · ${num(t.weight)} WU`)}
                    ${infoRow('Version · lock time', `${num(t.version)} · ${num(t.locktime)}`)}
                </div>
            </div>
            ${t.texts.map(x => `<div class="section-title" style="margin-top:14px">Text written into its outputs</div>${chainText(x.text)}`).join('')}
            <div class="dash-grid" style="margin-top:14px;margin-bottom:0">
                <div><div class="section-title">From · ${num(t.input_count)}</div><div class="table-wrap">${table([{label: 'Address'}, {label: 'Spends'}, {label: 'Amount', n: 1}], [inputs], {})}</div>${more(t.inputs.length, t.input_count, 'inputs')}</div>
                <div><div class="section-title">To · ${num(t.output_count)}</div><div class="table-wrap">${table([{label: '#', n: 1}, {label: 'Address or message'}, {label: 'Type'}, {label: 'Amount', n: 1}], [outputs], {})}</div>${more(t.outputs.length, t.output_count, 'outputs')}</div>
            </div>
        </div></div>`;
}

onTab('explorer', () => {
    const built = skeleton('explorer', `
        <form class="filters" id="ex-form" autocomplete="off">
            <input class="input ex-input mono" id="ex-q" placeholder="Block height, block hash or transaction id" spellcheck="false" aria-label="Block height, block hash or transaction id">
            <button type="submit" class="btn btn-primary">Search</button>
            <span class="tabs" role="group" aria-label="Blocks">
                <button type="button" class="tab" id="ex-prev" title="The block before">‹ Previous</button>
                <button type="button" class="tab" id="ex-next" title="The block after">Next ›</button>
                <button type="button" class="tab" id="ex-latest" title="The newest block">Latest</button>
            </span>
            <span class="range-text" id="ex-busy"></span>
        </form>
        <div id="ex-stories"></div>
        <div id="ex-error"></div>
        <div id="ex-tx"></div>
        <div id="ex-block"></div>`);
    if (!built) return; // the page only changes when something is looked up, not on every poll
    const root = document.getElementById('tab-explorer');
    document.getElementById('ex-form').addEventListener('submit', (e) => {
        e.preventDefault();
        runSearch(document.getElementById('ex-q').value.trim());
    });
    document.getElementById('ex-latest').addEventListener('click', () => runSearch(''));
    for (const id of ['ex-prev', 'ex-next']) {
        document.getElementById(id).addEventListener('click', (e) => {
            if (e.currentTarget.dataset.target !== '') runSearch(e.currentTarget.dataset.target);
        });
    }
    root.addEventListener('click', (e) => {
        const tx = e.target.closest('[data-tx]');
        const blockQuery = e.target.closest('[data-block-query]');
        const page = e.target.closest('[data-page]');
        if (e.target.closest('[data-close-tx]')) {
            explore.tx = null;
            drawExplorer();
        } else if (blockQuery) {
            e.preventDefault();
            explore.tx = null;
            runSearch(blockQuery.dataset.blockQuery);
        } else if (tx) {
            e.preventDefault();
            openTx(tx.dataset.tx, tx.dataset.block);
        } else if (page && !page.disabled) {
            runSearch(null, Number(page.dataset.page));
        }
    });
    if (!explore.data && !explore.tx && !explore.busy) runSearch(explore.query);
    else drawExplorer();
});
