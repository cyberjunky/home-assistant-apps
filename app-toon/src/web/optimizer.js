// Toon dashboard - Optimizer: advice from the measurements, how the house behaves, and tests of a change.
// The numbers come from optimizer.py; this page only words and draws them.

const OPT_PARTS = [{key: 'advice', label: 'Advice'}, {key: 'house', label: 'Your house'}, {key: 'tests', label: 'Tests'}];
const TEST_NAMES = {
    sleep: 'Sleep earlier', comfort: 'Comfort lower', water: 'Cooler heating water', water50: 'Heating water to 50 °C',
    night: 'Night temperature lower', left_on: 'Heating down every night', keep_hot: 'Hot water not kept ready',
    mild: 'Heating off in mild weather', other: 'Something else',
};
const testName = kinds => kinds.filter(k => k !== 'other').map(k => TEST_NAMES[k]).join(' + ');
const opt = {part: 'advice', report: null, tests: null, draft: null, fresh: new Set(), loaded: 0};
const optEl = id => document.getElementById(id);
const optDays = n => `${n} ${n === 1 ? 'day' : 'days'}`;
const optPercent = share => `${num(share * 100, Math.abs(share) < 0.0995 ? 1 : 0)}%`;
const optSpan = (low, high, digits) => num(low, digits) === num(high, digits) ? num(low, digits) : `${num(low, digits)} to ${num(high, digits)}`;

async function showOptimizer() {
    buildChips('opt-parts', OPT_PARTS, opt.part, key => { opt.part = key; renderOptimizer(); });
    if (!opt.report) optEl('opt-body').innerHTML = '<div class="empty-state">Working it out…</div>';
    try {
        [opt.report, opt.tests] = await Promise.all([api('optimizer'), api('tests').then(r => r.tests)]);
    } catch (e) {
        optEl('opt-body').innerHTML = `<div class="empty-state">The Optimizer could not be loaded: ${escapeHtml(e.message)}</div>`;
        return;
    }
    opt.loaded = Date.now();
    markFresh();
    renderOptimizer();
}

// Advice that wasn't there on an earlier visit gets a label. The first visit has nothing to compare with.
function markFresh() {
    const now = (opt.report.advice || []).map(a => a.kind);
    let seen = null;
    try { seen = JSON.parse(localStorage.getItem(LS + 'advice')); } catch (e) { /* nothing remembered */ }
    if (Array.isArray(seen)) now.filter(kind => !seen.includes(kind)).forEach(kind => opt.fresh.add(kind));
    try { localStorage.setItem(LS + 'advice', JSON.stringify(now)); } catch (e) { /* only a convenience */ }
}

// While the page stays open it follows the measurements, except where someone is filling in a test
function refreshOptimizer() {
    if (opt.part === 'tests' || Date.now() - opt.loaded < 600000) return;
    opt.loaded = Date.now();
    showOptimizer();
}

function openOptimizerPart(part) {
    opt.part = part;
    buildChips('opt-parts', OPT_PARTS, opt.part, key => { opt.part = key; renderOptimizer(); });
    renderOptimizer();
}

function renderOptimizer() {
    const r = opt.report;
    if (!r) return;
    optEl('opt-period').textContent = r.ready && opt.part !== 'tests' ? `${fmtDay(r.start)} – ${fmtDay(r.end)}` : '';
    if (opt.part === 'tests') return renderTests();
    if (!r.ready) {
        optEl('opt-body').innerHTML = '<div class="panel"><div class="empty-state">There is too little heating in the last four weeks to say anything. The advice appears when the heating has been on for a while.</div></div>';
        return;
    }
    if (opt.part === 'house') renderHouse(r); else renderAdvice(r);
}

// What keeps part of the page empty, and what to do about it
function optMissing(r) {
    if (!r.outside_sensor) {
        return 'Without the outside temperature the gas can’t be compared with the weather. Set <span class="mono">outside_temperature</span> to a Home Assistant sensor in the app’s configuration.';
    }
    if (missing(r.per_degree)) {
        return `The gas can be compared with the weather after ${r.min_days} complete heating days. There are ${r.heating_days} now.`;
    }
    if (missing(r.model_error)) {
        return `Advice about temperatures and times needs ${r.min_days} days in a row without gaps in the measurements, in which the room follows the heating. That isn’t there yet.`;
    }
    return '';
}
const optNote = text => text ? `<div class="note" style="margin-bottom:14px">${text}</div>` : '';

// ---------------------------------------------------------------------
// Advice
// ---------------------------------------------------------------------
function adviceText(a) {
    if (a.kind === 'sleep') {
        return {
            title: 'Start Sleep an hour earlier',
            text: `An hour after the evening’s lower temperature began, the room was still ${optSpan(...a.after_hour, 1)} °C. Over a night it cools ${num(a.drop, 1)}° on average; an hour earlier makes the whole night cooler.`,
            buttons: ['program', 'test'],
        };
    }
    if (a.kind === 'comfort') {
        return {
            title: `Set Comfort to ${num(a.to, 1)} instead of ${num(a.from, 1)} °C`,
            text: `This is half a degree during the ${num(a.hours, 1)} hours a day at ${num(a.from, 1)} °C; the house also stays a little cooler afterwards. A whole degree less, all day long, would save about ${optPercent(a.degree_share)} of the gas for heating.`,
            buttons: ['program', 'test'],
        };
    }
    if (a.kind === 'night') {
        return {
            title: `Set the night to ${num(a.to, 1)} instead of ${num(a.from, 1)} °C`,
            text: `On ${a.nights} of ${a.of} nights the room cooled to ${num(a.from, 1)} °C, and the heating then burned to keep it there while you slept.`,
            buttons: ['program', 'test'],
        };
    }
    if (a.kind === 'left_on') {
        return {
            title: 'Let the heating go down every night',
            text: `On ${a.nights} of ${a.of} nights ${num(a.asked, 1)} °C was asked instead of the usual ${num(a.usual, 1)} °C, and the heating burned during the night.`,
            buttons: ['program', 'test'],
        };
    }
    if (a.kind === 'keep_hot') {
        return {
            title: 'Let the boiler stop keeping tap water hot',
            text: `Between 1:00 and 5:00 the burner came on for hot water ${num(a.per_night, 1)} times a night, never longer than ${num(a.longest)} seconds. If your boiler has a setting that keeps hot water ready, switching it off saves this gas. Hot water at the tap then takes a little longer.`,
            buttons: ['test'],
        };
    }
    if (a.kind === 'mild') {
        return {
            title: 'Switch the heating off in mild weather',
            text: `On ${optDays(a.days)} the heating burned while it was ${num(a.outside)} °C or warmer outside. The amount is what those moments used.`,
            buttons: ['program', 'test'],
        };
    }
    return {
        title: `Set the boiler’s heating water to ${num(a.to)} °C`,
        text: `It now gets up to ${num(a.from)} °C${missing(a.keep_supply) ? '' : `, while keeping the house warm takes about ${num(a.keep_supply)} °C`}. Cooler water gives a cooler return, and the boiler then gets more out of the gas. Warming up will take longer. This is a setting on the boiler; the app can’t change it.`,
        buttons: ['boiler', 'test'],
    };
}

// What is looked for all the time, for the advice that isn't needed now
const WATCH_NAMES = {
    sleep: 'starting Sleep earlier', comfort: 'a lower Comfort', water: 'cooler heating water', night: 'a lower night temperature',
    left_on: 'nights the heating stayed on', keep_hot: 'tap water kept hot at night', mild: 'heating in mild weather',
};

const OPT_BUTTONS = {program: 'Open Program', boiler: 'How to do this', test: 'Test this'};

const runningTest = () => (opt.tests || []).find(t => !t.end_day);
const isTested = (test, kind) => Boolean(test) && (test.kinds.includes(kind) || (kind === 'water' && test.kinds.includes('water50')));

function adviceHtml(a) {
    const words = adviceText(a);
    const running = runningTest(), tested = isTested(running, a.kind);
    const small = [`${num(a.m3_week, 2)} m³ a week`, `${optPercent(a.share)} of your gas`];
    let big = `${num(a.m3_week, 2)} m³`;
    if (!missing(a.euro_year)) {
        big = `€ ${num(a.euro_year)}`;
        small.unshift('a year', `${fmtEuro(a.euro_week)} a week now`);
    } else if (!missing(a.euro_week)) {
        big = fmtEuro(a.euro_week);
        small.unshift('a week');
    } else {
        small[0] = missing(a.m3_year) ? 'a week' : `a week, ${num(a.m3_year)} m³ a year`;
    }
    // One test at a time: while one runs, the others can't be started
    const buttons = words.buttons.filter(b => b !== 'test' || !running).map((b, i) => `<button type="button" class="btn${i ? '' : ' btn-primary'}" data-do="${b}" data-kind="${a.kind}" data-to="${a.to || ''}">${OPT_BUTTONS[b]}</button>`).join('')
        + (tested ? '<button type="button" class="btn" data-do="see">See the test</button>' : '');
    return `<div class="advice"><div class="advice-gain"><b>${big}</b>${small.map(s => `<span>${s}</span>`).join('')}</div>
        <div><h3>${words.title}${opt.fresh.has(a.kind) ? ' <span class="badge">new</span>' : ''}${tested ? ` <span class="badge ok">testing since ${fmtIsoDate(running.day)}</span>` : ''}</h3><p>${words.text}</p><div class="detail-actions">${buttons}</div></div></div>`;
}

function checkText(c) {
    const pair = (digits) => [missing(c.keep) ? '' : `${num(c.keep, digits)} °C while keeping warm`, missing(c.warm_up) ? '' : `${num(c.warm_up, digits)} °C while warming up`].filter(Boolean).join(', ');
    switch (c.kind) {
    case 'return': return [c.ok ? 'Return temperature is good' : 'Return water is warm', `${pair(0)}. ${c.hot_share ? `${optPercent(c.hot_share)} of the time it was 55 °C or more, too warm for the boiler to condense.` : 'Always below 55 °C, so the boiler can condense.'}`];
    case 'difference': return [c.ok ? 'Difference between supply and return is normal' : 'Difference between supply and return is unusual', `${pair(0)}. Between 5 and 25 is normal for radiators.`];
    case 'reached': return [c.ok ? 'The room reaches the set temperature' : 'The room didn’t always reach the set temperature', `${c.reached} of ${c.of} times`];
    case 'failed_starts': return c.ok ? ['No failed burner starts', 'The boiler’s counter did not move.'] : [`${c.failed} failed burner ${c.failed === 1 ? 'start' : 'starts'}`, 'By the boiler’s own counter.'];
    case 'short_burns': return [c.ok ? 'Few short burns' : 'Many short burns', `${c.short} of ${c.of} took less than 10 minutes.${missing(c.lowest_power) || c.ok ? '' : ` While keeping warm the burner ran at its lowest power ${optPercent(c.lowest_power)} of the time.`}`];
    default: return [c.ok ? 'Water pressure is good' : c.lowest < PRESSURE_LOW ? 'Water pressure is low' : 'Water pressure is a little low', `Lowest ${num(c.lowest, 2)} bar in the last week.${c.ok ? '' : ' Check what your boiler’s manual asks for.'}`];
    }
}

function runningNote() {
    const running = runningTest();
    return running ? optNote(`A test is running: <b>${escapeHtml(running.name)}</b>, since ${fmtIsoDate(running.day)}. Leave other settings as they are until it ends: a change halfway counts in its result.`) : '';
}

function renderAdvice(r) {
    const total = key => r.advice.reduce((all, a) => all + (a[key] || 0), 0);
    const together = !r.advice.length ? '' : r.advice.some(a => !missing(a.euro_year)) ? `together about € ${num(total('euro_year'))} a year`
        : !missing(r.advice[0].euro_week) ? `together about ${fmtEuro(total('euro_week'))} a week` : `together about ${num(total('m3_week'), 1)} m³ a week`;
    const w = r.warm_ups, hours = r.first_hour;
    const back = [r.keep, r.warm_up].filter(Boolean);
    optEl('opt-body').innerHTML = `
        <div class="tiles">
            ${tile('Gas for each degree', withUnit(num(r.per_degree, 2), 'm³'), 'a day, per degree colder outside')}
            ${tile('Return while keeping warm', unit((r.keep || back[0]).return, 0, '°C'), r.warm_up ? `${num(r.warm_up.return)} °C while warming up` : '')}
            ${tile(w ? `Warming up to ${num(w.to, 1)} °C` : 'Warming up', w ? withUnit(w.shortest === w.longest ? num(w.shortest) : `${num(w.shortest)}–${num(w.longest)}`, 'min') : '–', w ? `from about ${num(w.from, 1)} °C, ${w.count}×` : 'not measured yet')}
            ${tile('First hour of the night', hours.length ? withUnit(num(hours.reduce((a, b) => a + b, 0) / hours.length, 1), '°C') : '–', hours.length ? `average of ${hours.length} evenings` : 'no evening measured yet')}
        </div>
        ${optNote(optMissing(r))}${runningNote()}
        <div class="opt-two">
            <div class="panel"><div class="panel-body">
                <div class="chart-title"><span>Worth changing</span><span class="hint">estimates · ${together}</span></div>
                ${r.advice.length ? r.advice.map(adviceHtml).join('') : '<div class="empty-state">Nothing to advise from these measurements.</div>'}
                ${(r.watching || []).length ? `<p class="panel-sub opt-watch">Checked all the time, nothing to gain now: ${r.watching.map(k => WATCH_NAMES[k]).join(', ')}.</p>` : ''}
                ${r.advice.length && missing(r.gas_price) ? '<p class="panel-sub">To see this in euro, set your gas price under <span class="mono">prices</span> in the app’s configuration.</p>' : ''}
                ${r.advice.length && r.advice.every(a => missing(a.m3_year)) ? '<p class="panel-sub">An amount per year appears once there is a whole year of gas readings.</p>' : ''}
            </div></div>
            <div class="panel"><div class="panel-body">
                <div class="chart-title"><span>Checked</span></div>
                ${r.checks.map(c => { const [title, text] = checkText(c); return `<div class="opt-check"><span class="state ${c.ok ? 'ok' : 'warn'}">${title}</span><p>${text}</p></div>`; }).join('')}
            </div></div>
        </div>
        ${r.example ? `<div class="panel"><div class="panel-body">
            <div class="chart-title"><span>Warming up and keeping warm</span><span class="hint">${fmtDay(r.example.start)} · °C</span></div>
            <div id="opt-example" class="chart"></div><div class="legend" id="opt-example-legend"></div>
        </div></div>` : ''}`;
    optEl('opt-body').querySelectorAll('[data-do]').forEach(b => b.addEventListener('click', () => adviceAction(b.dataset.do, b.dataset.kind, b.dataset.to)));
    if (r.example) drawExample(r.example);
}

async function adviceAction(what, kind, to) {
    if (what === 'program') return switchTab('program');
    if (what === 'see') return openOptimizerPart('tests');
    if (what === 'boiler') {
        const running = runningTest();
        const yes = await confirmDialog({
            title: `Heating water at ${to} °C`,
            message: `<ol class="opt-steps"><li>Look up in your boiler’s manual how to set the highest temperature of the <b>heating</b> water, and write down what it is now.</li>
                <li>Set it to ${escapeHtml(to)} °C.</li><li>Leave the <b>hot water</b> for taps and shower at 60 °C or higher. That is a separate setting, and it keeps legionella away.</li>
                <li>${running ? '' : 'Start a test here, to see what it does. '}Is the house no longer warm enough on a cold day? Then set it back.</li></ol>`,
            confirmLabel: running ? 'Close' : 'Start a test',
        });
        if (!yes || running) return;
    }
    opt.draft = {kinds: [kind]};
    openOptimizerPart('tests');
}

async function drawExample({start, end}) {
    const series = [
        {name: 'Asked', key: 'boiler_setpoint', color: color('flame'), dash: '5 4'},
        {name: 'Supply', key: 'boiler_temperature', color: color('supply')},
        {name: 'Return', key: 'boiler_return_temperature', color: color('return')},
    ];
    let data;
    try { data = await api(`history?metrics=${series.map(s => s.key).join(',')}&start=${start}&end=${end}`); } catch (e) { data = {}; }
    const el = optEl('opt-example');
    if (!el) return;  // Another part was opened meanwhile
    const step = 120;
    lineChart(el, {
        x: gridTimes(start, end, step), series: series.map(s => ({...s, values: grid(data[s.key], start, end, step, 1800)})),
        height: 230, formatX: fmtDateTime, formatY: v => fmtTemp(v), xTicks: hourTicks(start, end, 2), zero: true,
    });
    optEl('opt-example-legend').innerHTML = legendHtml(series.map(s => ({name: s.name, color: s.color, kind: 'line'})));
}

// ---------------------------------------------------------------------
// Your house
// ---------------------------------------------------------------------
function renderHouse(r) {
    const h = r.house, cold = h.cold;
    optEl('opt-body').innerHTML = `
        ${optNote(optMissing(r))}
        <div class="stats-grid">
            <div class="panel"><div class="panel-body">
                <div class="chart-title"><span>Gas against the outside temperature</span><span class="hint">m³ a day · ${optDays(h.days.length)}</span></div>
                <div id="opt-scatter" class="chart"></div>
                ${h.line ? `<p class="panel-sub">Each dot is a day from 7:00 to 7:00. The line is what your house normally uses with ${num(h.line.room, 1)} °C inside.</p>` : ''}
            </div></div>
            <div class="panel"><div class="panel-body">
                <div class="chart-title"><span>Cooling in the evening</span><span class="hint">room, °C · from the moment the temperature is set lower</span></div>
                <div id="opt-cooling" class="chart"></div>
            </div></div>
            <div class="panel"><div class="panel-body">
                <div class="chart-title"><span>On a cold day</span><span class="hint">calculated${cold ? ` · coldest day measured ${num(cold.coldest_day, 1)} °C` : ''}</span></div>
                ${cold ? infoRow('Gas at 0 °C outside', optDayCost(cold.gas_0, r.gas_price)) + infoRow('Gas at −10 °C outside', optDayCost(cold.gas_10, r.gas_price)) + infoRow('Heat needed at −10 °C', `about ${num(cold.power_10, 1)} kW`) : '<div class="empty-state">Not known yet</div>'}
                ${cold && cold.coldest_day > 0 ? '<p class="panel-sub" style="margin-top:8px">No day below zero was measured yet, so these are rough.</p>' : ''}
            </div></div>
            <div class="panel"><div class="panel-body">
                <div class="chart-title"><span>Ready for a heat pump?</span></div>
                ${heatPumpHtml(h.heat_pump)}
            </div></div>
        </div>`;
    drawScatter(h);
    drawCooling(h.nights);
    const button = optEl('opt-body').querySelector('[data-do]');
    if (button) button.addEventListener('click', () => adviceAction('test', 'water50'));
}

const optDayCost = (m3, price) => `about ${num(m3, 1)} m³${missing(price) ? '' : ` · ${fmtEuro(m3 * price)}`}`;

function heatPumpHtml(p) {
    const days = `On ${p.warm} of ${p.low} cold days the house was warm enough with heating water of about 50 °C.`;
    const states = {yes: ['ok', '50 °C is enough'], no: ['bad', '50 °C is not enough'], unknown: ['', 'Not known yet']};
    let text = `${days} The coldest day was ${num(p.coldest, 1)} °C on average.`;
    if (p.state === 'unknown') {
        text = p.low ? `${days} At least three such days with a clear answer are needed.`
            : p.cold ? `There were ${optDays(p.cold)} of 3 °C or colder in the last four weeks, but the heating water was warmer than 50 °C.`
                : 'There was no day of 3 °C or colder in the last four weeks.';
    }
    return `<p>${stateLabel(...states[p.state])}</p><p class="opt-text">A heat pump works best with heating water of 50 °C or less. The question is whether that keeps your house warm in cold weather. ${text}</p>
        ${p.state === 'unknown' ? `<p class="opt-text">Set your boiler’s heating water to 50 °C for a cold week, and this fills in by itself.</p>${runningTest() ? '' : '<button type="button" class="btn" data-do="test">Prepare the 50 °C test</button>'}` : ''}`;
}

function drawScatter(h) {
    const el = optEl('opt-scatter');
    if (!h.days.length) return emptyChart(el, 'No complete heating days with an outside temperature yet');
    mountChart(el, () => {
        const xs = h.days.map(d => d.outside);
        const across = axis(Math.min(...xs) - 1, Math.max(...xs) + 1, 6);
        const line = h.line && (t => Math.max(0, h.line.base + h.line.per_degree * (h.line.room - t)));
        const {svg, plot, y} = chartFrame(el, 230, axis(0, Math.max(...h.days.map(d => d.gas), line ? line(across.lo) : 0), 4));
        const x = v => plot.x + (v - across.lo) / (across.hi - across.lo) * plot.w;
        across.values.forEach(v => {
            const label = svgEl('text', {class: 'tick', x: Math.max(plot.x + 10, Math.min(plot.x + plot.w - 10, x(v))), y: plot.y + plot.h + 14, 'text-anchor': 'middle'});
            label.textContent = `${tickLabel(v)}°`;
            svg.appendChild(label);
        });
        if (line) {
            // Warmer than this the house needs no gas: the line stops there instead of bending
            const none = h.line.room + h.line.base / h.line.per_degree;
            const to = Math.max(across.lo, Math.min(across.hi, none));
            svg.appendChild(svgEl('line', {class: 'marker', x1: x(across.lo), x2: x(to), y1: y(line(across.lo)), y2: y(line(to))}));
        }
        h.days.forEach(d => {
            const dot = svgEl('circle', {class: 'opt-dot', cx: x(d.outside), cy: y(d.gas), r: h.days.length > 60 ? 3.5 : 5, tabindex: 0});
            const tip = () => {
                const box = dot.getBoundingClientRect();
                const rows = [{value: fmtGas(d.gas), name: 'gas'}, {value: fmtTemp(d.outside), name: 'outside'}];
                if (line) rows.push({value: fmtGas(line(d.outside)), name: 'expected'});
                showTip(box.right, box.top, fmtIsoDate(d.day), rows);
            };
            dot.addEventListener('pointerenter', tip);
            dot.addEventListener('focus', tip);
            dot.addEventListener('pointerleave', hideTip);
            dot.addEventListener('blur', hideTip);
            svg.appendChild(dot);
        });
    });
}

function drawCooling(nights) {
    const minutes = nights.length ? nights[0].curve.map((_, i) => i * 15) : [];
    lineChart(optEl('opt-cooling'), {
        x: minutes, height: 230, empty: 'No evening yet on which the heating stayed off for three hours',
        series: nights.map(n => ({name: `${fmtDay(n.ts)}${missing(n.outside) ? '' : `, ${num(n.outside)}° outside`}`, color: color('return'), values: n.curve, width: 1.8})),
        formatX: m => m ? `After ${fmtDuration(m * 60)}` : 'At the start', formatY: v => fmtTemp(v, 1), formatTick: v => num(v, 1),
        xTicks: [0, 60, 120, 180].map(at => ({at, label: at ? `+${at / 60} h` : 'start'})),
    });
}

// ---------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------
function renderTests() {
    const running = opt.tests.find(t => !t.end_day);
    optEl('opt-body').innerHTML = `
        ${running ? testHtml(running) : testFormHtml()}
        ${opt.tests.filter(t => t.end_day).map(testHtml).join('')}`;
    if (!running) {
        const name = optEl('opt-name'), boxes = [...optEl('opt-form').querySelectorAll('[name=kind]')];
        const chosen = () => boxes.filter(b => b.checked).map(b => b.value);
        // The name follows the choices until someone writes their own
        let own = false;
        name.addEventListener('input', () => { own = name.value.trim() !== ''; });
        const follow = () => {
            if (!own) name.value = testName(chosen());
            optEl('opt-sum').innerHTML = expectedSum(chosen());
        };
        boxes.forEach(box => box.addEventListener('change', () => {
            // One new temperature for the heating water
            const twin = {water: 'water50', water50: 'water'}[box.value];
            if (box.checked && twin) boxes.find(b => b.value === twin).checked = false;
            follow();
        }));
        follow();
        optEl('opt-form').addEventListener('submit', (e) => {
            e.preventDefault();
            if (!chosen().length) return toast('Choose what you change');
            changeTests({action: 'start', kinds: chosen(), name: name.value, day: optEl('opt-day').value});
        });
    }
    optEl('opt-body').querySelectorAll('[data-end]').forEach(b => b.addEventListener('click', () => changeTests({action: 'end', id: Number(b.dataset.id), outcome: b.dataset.end})));
    optEl('opt-body').querySelectorAll('[data-delete]').forEach(b => b.addEventListener('click', async () => {
        const test = opt.tests.find(t => t.id === Number(b.dataset.delete));
        if (await confirmDialog({title: 'Delete this test?', message: `“${escapeHtml(test.name)}” and its result go away. Your measurements stay.`, danger: true, confirmLabel: 'Delete'})) {
            changeTests({action: 'delete', id: test.id});
        }
    }));
}

const adviceFor = kind => ((opt.report && opt.report.advice) || []).find(a => a.kind === kind);

// What the chosen changes should save together. Only a sum: they overlap a little
function expectedSum(kinds) {
    const known = kinds.map(adviceFor).filter(Boolean);
    if (!known.length) return '';
    const total = key => known.reduce((all, a) => all + a[key], 0);
    const euro = known.every(a => !missing(a.euro_week)) ? `, ${fmtEuro(total('euro_week'))}` : '';
    return `Calculated to save${known.length > 1 ? ' together' : ''}: about ${optPercent(total('share'))}, ${num(total('m3_week'), 2)} m³${euro} a week.`;
}

function expectedHtml(t) {
    const known = t.kinds.filter(k => !missing(t.expected[k]));
    if (!known.length) return t.kinds.length > 1 ? `<div class="section-title opt-gap">Changes</div>${t.kinds.map(k => infoRow(TEST_NAMES[k], '')).join('')}` : '';
    const total = known.reduce((all, k) => all + t.expected[k], 0);
    return `<div class="section-title opt-gap">Calculated beforehand, not measured</div>
        ${t.kinds.map(k => infoRow(TEST_NAMES[k], missing(t.expected[k]) ? 'not known' : `about ${optPercent(t.expected[k])} less gas`)).join('')}
        ${known.length > 1 ? infoRow('Together', `about ${optPercent(total)} less gas`) : ''}`;
}

async function changeTests(body) {
    const buttons = optEl('opt-body').querySelectorAll('button');
    buttons.forEach(b => { b.disabled = true; });
    try {
        await apiPost('tests', body);
        opt.draft = null;
        opt.tests = (await api('tests')).tests;
        if (activeTab === 'optimizer' && opt.part === 'tests') renderTests();
    } catch (e) {
        toast(e.message);
        buttons.forEach(b => { b.disabled = false; });
    }
}

function testFormHtml() {
    const draft = opt.draft || {kinds: []};
    const choice = ([kind, label]) => {
        const a = adviceFor(kind);
        return `<label class="opt-choice"><input type="checkbox" name="kind" value="${kind}"${draft.kinds.includes(kind) ? ' checked' : ''}><span>${label}${a && a.to ? ` <b>to ${num(a.to, kind === 'water' ? 0 : 1)} °C</b>` : ''}</span><small>${a ? `about ${optPercent(a.share)}` : ''}</small></label>`;
    };
    return `<div class="panel"><div class="panel-body">
        <div class="chart-title"><span>Start a test</span></div>
        <p class="opt-text">Make one or more changes, and nothing else, for about three weeks. The app compares your gas with the three weeks before, corrected for the weather. Starting a test changes nothing on the Toon or the boiler: you do that yourself. With several changes you get one result, for all of them together: one gas meter can’t tell them apart.</p>
        <form id="opt-form" class="opt-form">
            <fieldset class="opt-choices"><legend>What you change</legend>${Object.entries(TEST_NAMES).map(choice).join('')}</fieldset>
            <p class="opt-sum" id="opt-sum" aria-live="polite"></p>
            <div class="form-field"><label for="opt-name">Name</label><input class="input" id="opt-name" maxlength="160" required autocomplete="off"></div>
            <div class="form-field"><label for="opt-day">Changed on</label><input class="input" id="opt-day" type="date" required value="${todayIso()}" min="${shiftDate(todayIso(), -60)}" max="${todayIso()}"></div>
            <button type="submit" class="btn btn-primary">Start the test</button>
        </form>
    </div></div>`;
}

function testVerdict(r) {
    const g = r.gas;
    if (!g) return `<p>Still collecting. Before the change there are ${optDays(r.days[0])}, after it ${optDays(r.days[1])}. At least ${r.needed} complete heating days on both sides are needed, ${r.aim} is better.</p>`;
    const less = g.change < 0;
    const ends = [g.change - g.margin, g.change + g.margin].map(v => num(-v * 100, 0)).map(v => v === '-0' ? '0' : v);
    const saved = r.saved, amount = saved ? [`${num(Math.abs(saved.m3_week), 2)} m³`, missing(saved.euro_week) ? '' : fmtEuro(Math.abs(saved.euro_week))].filter(Boolean).join(', ') : '';
    const verdict = !g.enough ? `Too early to say: at least ${r.needed} heating days before and after are needed, ${r.aim} is better.`
        : g.certain ? 'That is more than the normal difference between days.'
            : 'That is within the normal difference between days, so it is not certain.';
    return `<p><b>${optPercent(Math.abs(g.change))} ${less ? 'less' : 'more'} gas for the same weather</b>${amount ? `: ${amount} a week` : ''}.</p>
        <p class="opt-text">${verdict} The saving is most likely between ${ends[1]}% and ${ends[0]}%.</p>`;
}

function testHtml(t) {
    const r = t.result, g = r.gas, a = r.before || {}, b = r.after || {};
    const top = g ? Math.max(g.expected_day, g.used_day) : 1;
    const bar = (name, v, cls) => `<div class="opt-bar"><span>${name}</span><i class="${cls}" style="width:${(v / top * 100).toFixed(1)}%"></i><b>${fmtGas(v)}</b></div>`;
    const change = (label, key, format) => missing(a[key]) && missing(b[key]) ? '' : infoRow(label, `${format(a[key])} → ${format(b[key])}`);
    const minutes = v => missing(v) ? '–' : `${num(v)} min`;
    const reached = p => missing(p.warm_ups) || !p.warm_ups ? '–' : `${p.reached} of ${p.warm_ups}`;
    const ended = t.end_day ? `${fmtIsoDate(t.day)} – ${fmtIsoDate(t.end_day)} · ${t.outcome === 'kept' ? 'kept' : 'put back'}` : `running since ${fmtIsoDate(t.day)}`;
    return `<div class="panel"><div class="panel-body">
        <div class="chart-title"><span class="opt-name">${escapeHtml(t.name)}</span><span class="hint">${ended}</span></div>
        <div class="opt-half"><div>
            ${g ? `<p class="panel-sub">Gas a day in the same weather · ${optDays(g.before_days)} before, ${optDays(g.after_days)} after</p>${bar('Before', g.expected_day, '')}${bar('After', g.used_day, g.used_day <= g.expected_day ? 'ok' : 'warn')}` : ''}
            ${testVerdict(r)}
            ${expectedHtml(t)}
            <div class="detail-actions opt-gap">${t.end_day ? `<button type="button" class="btn" data-delete="${t.id}">Delete</button>`
        : `<button type="button" class="btn btn-primary" data-end="kept" data-id="${t.id}">End, I keep it</button><button type="button" class="btn" data-end="reverted" data-id="${t.id}">End, I put it back</button><button type="button" class="btn" data-delete="${t.id}">Delete</button>`}</div>
        </div><div>
            <div class="section-title">What else changed</div>
            ${change('Outside, average', 'outside', v => fmtTemp(v))}${change('Room, average', 'room', v => fmtTemp(v))}${change('Warming up', 'warm_up_minutes', minutes)}
            ${infoRow('Set temperature reached', `${reached(a)} → ${reached(b)}`)}
            ${change('Heating water while burning', 'supply', v => fmtTemp(v))}${change('Return while warming up', 'warm_up_return', v => fmtTemp(v))}
        </div></div>
    </div></div>`;
}

onTab('optimizer', showOptimizer, refreshOptimizer);
