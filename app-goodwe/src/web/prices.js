// GoodWe dashboard - Settings > Energy prices: the contracts, one row each, with a dialog to change one.

function fmtMoney(v, digits) {
    if (missing(v)) return '–';
    const currency = (app.control.prices || {}).currency || 'EUR';
    const d = digits === undefined ? 2 : digits;
    // Never "-€0.00"
    const value = Math.abs(Number(v)) < 0.5 / 10 ** d ? 0 : Number(v);
    return new Intl.NumberFormat([], {style: 'currency', currency, minimumFractionDigits: d, maximumFractionDigits: d}).format(value);
}
const fmtPrice = v => `${fmtMoney(v, 3)}<small>/kWh</small>`;
const hasPrices = () => Boolean(((app.control.prices || {}).contracts || []).length);

function renderPrices() {
    const p = app.control.prices || {}, contracts = p.contracts || [];
    const el = document.getElementById('set-prices');
    const row = (c, i) => {
        const buy = c.two_rates ? `${fmtMoney(c.buy, 3)} normal · ${fmtMoney(c.buy_low, 3)} low` : fmtMoney(c.buy, 3);
        const cost = c.sell_cost ? `, minus ${fmtMoney(c.sell_cost, 3)} cost` : '';
        const sell = c.net_metering ? `net metering${cost}` : `${fmtMoney(c.sell, 3)}${cost}`;
        return `<tr><td><b>${escapeHtml(c.name || 'Contract')}</b>${c.from === p.active_from ? ' <span class="pill ok">now</span>' : ''}<br><small>from ${fmtIsoDate(c.from, true)}</small></td>
            <td>${buy}<br><small>bought</small></td><td>${sell}<br><small>fed back</small></td>
            <td class="miner-mode"><button type="button" class="btn btn-small" onclick="editContract(${i})">Change</button></td></tr>`;
    };
    const today = p.today;
    el.innerHTML = `
        ${contracts.length ? `<table class="miners-table"><tbody>${contracts.map(row).join('')}</tbody></table>`
            : '<div class="panel-sub">Fill in what a kWh costs and what one fed back brings in. The app then shows what the day cost and what the solar panels and the battery saved, for the days it already recorded too.</div>'}
        ${today ? `<div class="live-note">Today so far: ${fmtMoney(today.paid)} paid. The solar panels saved ${fmtMoney(today.saved_solar)}, the battery ${fmtMoney(today.saved_battery)}.</div>` : ''}
        <div class="detail-actions" style="margin-top:10px">
            <button type="button" class="btn btn-small" onclick="editContract(-1)">Add a contract</button>
            <select class="select" aria-label="Currency" onchange="saveContracts(app.control.prices.contracts, this.value)">${(p.currencies || []).map(c => `<option${c === p.currency ? ' selected' : ''}>${c}</option>`).join('')}</select>
        </div>
        <p class="panel-sub" style="margin-top:10px">All prices per kWh, with taxes. Fixed costs per day are left out: they stay the same whatever the battery does. When a price changes, add a contract from that day on, so the days before keep theirs.</p>`;
}

async function saveContracts(contracts, currency) {
    try {
        app.control = await api('prices', {method: 'POST', body: {currency: currency || (app.control.prices || {}).currency, contracts}});
        renderPrices();
        renderControl(true);
        statsLoadedFor = null;  // the statistics show money too
        toast('Prices saved', 'success');
        return true;
    } catch (e) {
        toast(e.message, 'error');
        return false;
    }
}

function editContract(index) {
    const contracts = (app.control.prices || {}).contracts || [];
    const c = contracts[index] || {from: todayIso(), low_from: 23, low_to: 7, low_weekend: true};
    const text = (key, label, hint, attrs) => `<div class="form-field"><label>${label}<input class="input" name="${key}" value="${missing(c[key]) ? '' : escapeHtml(String(c[key]))}" ${attrs || ''}></label>${hint ? `<small class="panel-sub">${hint}</small>` : ''}</div>`;
    const price = (key, label, hint) => text(key, label, hint, 'type="number" step="0.00001" min="-5" max="5" placeholder="0.00"');
    const check = (key, label) => `<label class="check"><input type="checkbox" name="${key}"${c[key] ? ' checked' : ''}> ${label}</label>`;
    const overlay = openModal({
        title: contracts[index] ? 'Change the contract' : 'Add a contract',
        bodyHTML: `<form class="price-form">
            ${text('from', 'Starts on', '', 'type="date"')}
            ${text('name', 'Name', '', 'maxlength="60" placeholder="Fixed, one year"')}
            ${check('two_rates', 'A normal and a low rate')}
            ${price('buy', '<span data-one>Price</span><span data-two>Normal rate</span>')}
            <div data-two class="form-pair">${price('buy_low', 'Low rate')}</div>
            <div data-two class="form-pair">${text('low_from', 'Low from (hour)', '', 'type="number" min="0" max="23"')}${text('low_to', 'Low until (hour)', '', 'type="number" min="0" max="23"')}</div>
            <div data-two>${check('low_weekend', 'Low all weekend')}</div>
            ${check('net_metering', 'Net metering: a kWh fed back is worth the price of one bought')}
            <div data-sell>${price('sell', 'Paid for a kWh fed back')}</div>
            ${price('sell_cost', 'Cost of a kWh fed back', 'Leave at 0 when your supplier asks nothing, or when it is already taken off the amount above.')}
        </form>`,
        footHTML: `${contracts[index] ? '<button class="btn btn-danger" data-remove>Remove</button>' : ''}<button class="btn" data-close>Cancel</button><button class="btn btn-primary" data-save>Save</button>`,
    });
    const form = overlay.querySelector('form');
    const show = () => {
        const two = form.two_rates.checked;
        form.querySelectorAll('[data-two]').forEach(n => { n.hidden = !two; });
        form.querySelectorAll('[data-one]').forEach(n => { n.hidden = two; });
        form.querySelector('[data-sell]').hidden = form.net_metering.checked;
    };
    form.addEventListener('change', show);
    show();
    const save = async list => { if (await saveContracts(list)) closeModal(); };
    const submit = () => {
        const entry = {};
        ['from', 'name', 'buy', 'buy_low', 'low_from', 'low_to', 'sell', 'sell_cost'].forEach(k => { entry[k] = form[k].value.trim(); });
        ['two_rates', 'low_weekend', 'net_metering'].forEach(k => { entry[k] = form[k].checked; });
        save([...contracts.filter((_, i) => i !== index), entry]);
    };
    form.addEventListener('submit', e => { e.preventDefault(); submit(); });
    overlay.querySelector('[data-save]').addEventListener('click', submit);
    const remove = overlay.querySelector('[data-remove]');
    if (remove) remove.addEventListener('click', () => save(contracts.filter((_, i) => i !== index)));
}
