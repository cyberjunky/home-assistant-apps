// GoodWe dashboard - money, and Settings > Energy prices: the contracts of the app's configuration.

function fmtMoney(v, digits) {
    if (missing(v)) return '–';
    const currency = (app.control.prices || {}).currency || 'EUR';
    const d = digits === undefined ? 2 : digits;
    // Never "-€0.00"
    const value = Math.abs(Number(v)) < 0.5 / 10 ** d ? 0 : Number(v);
    return new Intl.NumberFormat([], {style: 'currency', currency, minimumFractionDigits: d, maximumFractionDigits: d}).format(value);
}

// Only shown here: the prices are set on the app's Configuration tab
function renderPrices() {
    const p = app.control.prices || {}, contracts = p.contracts || [], today = p.today;
    const pair = (normal, low) => missing(low) ? fmtMoney(normal, 3) : `${fmtMoney(normal, 3)} normal · ${fmtMoney(low, 3)} low`;
    const row = c => `<tr><td><b>${escapeHtml(c.name || 'Contract')}</b>${c.start === p.active_from ? ' <span class="pill ok">now</span>' : ''}<br><small>from ${fmtIsoDate(c.start, true)}</small></td>
        <td>${pair(c.electricity_normal, c.electricity_low)}<br><small>bought</small></td>
        <td>${missing(c.return_normal) ? 'net metering' : pair(c.return_normal, c.return_low)}${c.return_cost ? `, minus ${fmtMoney(c.return_cost, 3)} cost` : ''}<br><small>fed back</small></td></tr>`;
    document.getElementById('set-prices').innerHTML = `
        ${contracts.length ? `<table class="miners-table"><tbody>${contracts.map(row).join('')}</tbody></table>` : '<div class="panel-sub">Not set: no costs or savings are shown.</div>'}
        ${today ? `<div class="live-note">Today so far: ${fmtMoney(today.paid)} paid. The solar panels saved ${fmtMoney(today.saved_solar)}, the battery ${fmtMoney(today.saved_battery)}.</div>` : ''}
        <p class="panel-sub" style="margin-top:10px">Prices are set under <span class="mono">prices</span> on the app's Configuration tab in Home Assistant. When a price changes, add an entry from that day on, so the days before keep theirs.</p>`;
}
