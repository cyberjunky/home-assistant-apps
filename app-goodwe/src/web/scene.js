// GoodWe dashboard - the energy flow drawn as a scene, the other view of the diagram in flow.js.

// Pipes and cables of a scene: a rounded line, with light dashes and arrows moving along it while something flows
const SCENE_DASH = 22;
const SCENE_ARROW_GAP = 130;
function pipePath(points, radius = 12) {
    let d = `M${points[0][0]},${points[0][1]}`;
    for (let i = 1; i < points.length - 1; i++) {
        const [p, c, n] = [points[i - 1], points[i], points[i + 1]];
        const near = (a, b) => {
            const len = Math.hypot(a[0] - b[0], a[1] - b[1]);
            const r = Math.min(radius, len / 2) / len;
            return `${b[0] + (a[0] - b[0]) * r},${b[1] + (a[1] - b[1]) * r}`;
        };
        d += ` L${near(p, c)} Q${c[0]},${c[1]} ${near(n, c)}`;
    }
    const last = points[points.length - 1];
    return d + ` L${last[0]},${last[1]}`;
}

class ScenePipes {
    // defs: {key: {points}}
    constructor(svg, host, defs) {
        this.svg = svg;
        this.host = host;
        this.pipes = {};
        host.innerHTML = Object.entries(defs).map(([key, def]) => {
            this.pipes[key] = {flow: 0, offset: 0, travelled: 0, length: 0};
            const d = pipePath(def.points);
            return `<g class="pipe" data-pipe="${key}"><path class="pipe-body" d="${d}"/><path class="pipe-dash" d="${d}"/></g>`;
        }).join('');
        for (const [key, pipe] of Object.entries(this.pipes)) {
            pipe.el = host.querySelector(`[data-pipe="${key}"]`);
            pipe.dash = pipe.el.querySelector('.pipe-dash');
            pipe.arrows = [];
        }
        this.calm = window.matchMedia('(prefers-reduced-motion: reduce)');
        this.last = 0;
        this.loop = now => this.draw(now);
        requestAnimationFrame(this.loop);
    }

    // flow: -1..1, its sign is the direction along the points and its size the speed; 0 is still
    set(key, flow, color) {
        const pipe = this.pipes[key];
        pipe.flow = flow;
        pipe.el.classList.toggle('on', flow !== 0);
        pipe.el.style.setProperty('--pipe', flow ? color : 'var(--scene-line)');
    }

    // Arrows evenly over the pipe, moved on by what has flowed: they follow its bends and fade at both ends
    placeArrows(pipe) {
        if (!pipe.length) {
            // Measured once the scene is shown: a hidden path has no length in every browser
            pipe.length = pipe.dash.getTotalLength();
            const count = pipe.length < 36 ? 0 : Math.max(1, Math.round(pipe.length / SCENE_ARROW_GAP));
            pipe.el.insertAdjacentHTML('beforeend', '<path class="pipe-arrow" d="M-5,-7 L7,0 L-5,7 Z"/>'.repeat(count));
            pipe.arrows = [...pipe.el.querySelectorAll('.pipe-arrow')];
        }
        const {length, arrows} = pipe;
        arrows.forEach((arrow, i) => {
            const at = (((i + 0.5) / arrows.length * length + pipe.travelled) % length + length) % length;
            const p = pipe.dash.getPointAtLength(at);
            const a = pipe.dash.getPointAtLength(Math.max(0, at - 3)), b = pipe.dash.getPointAtLength(Math.min(length, at + 3));
            const angle = Math.atan2(b.y - a.y, b.x - a.x) * 180 / Math.PI + (pipe.flow < 0 ? 180 : 0);
            arrow.setAttribute('transform', `translate(${p.x},${p.y}) rotate(${angle})`);
            arrow.style.opacity = Math.max(0, Math.min(1, (Math.min(at, length - at) - 4) / 12));
        });
    }

    draw(now) {
        requestAnimationFrame(this.loop);
        const dt = Math.min((now - (this.last || now)) / 1000, 0.05);
        this.last = now;
        // Nothing to move while the scene isn't shown
        if (!this.svg.getClientRects().length) return;
        for (const pipe of Object.values(this.pipes)) {
            if (!pipe.flow) continue;
            // Without motion the arrows stand still and only show the direction
            const step = this.calm.matches ? 0 : Math.sign(pipe.flow) * (14 + 50 * Math.abs(pipe.flow)) * dt;
            pipe.offset = (pipe.offset - step) % SCENE_DASH;
            pipe.travelled = pipe.length ? (pipe.travelled + step) % pipe.length : 0;
            pipe.dash.style.strokeDashoffset = pipe.offset;
            this.placeArrows(pipe);
        }
    }
}

// The energy flow as a scene: grid, inverter, house with panels on its roof, battery and miners.
// Everything on the AC side hangs on one line above the inverter; panels and battery come in below it.
const ENERGY_PIPES = {
    grid: {points: [[70, 152], [70, 182], [112, 182]]},
    bus: {points: [[112, 182], [260, 182]]},
    ac: {points: [[260, 236], [260, 182]]},
    home: {points: [[260, 182], [338, 182], [338, 284], [372, 284]]},
    miners: {points: [[112, 182], [112, 222]]},
    solar: {points: [[486, 192], [512, 206], [512, 402], [290, 402], [290, 366]]},
    battery: {points: [[230, 366], [230, 440]]},
};

class EnergyScene {
    constructor(el) {
        el.innerHTML = `<svg viewBox="0 0 530 530" role="img" aria-label="Live energy flow: grid, solar panels, inverter, battery and home">
            <g data-pipes></g>
            <g class="art"><path d="M44,152 L64,36 L70,24 L76,36 L96,152 M36,152 H104 M34,62 H106 M34,62 V70 M106,62 V70 M26,88 H114 M26,88 V97 M114,88 V97 M59,62 L77,88 L54,112 L90,152 M81,62 L63,88 L86,112 L50,152"/></g>
            <text class="t-label left" x="126" y="52">Grid</text><text class="t-big left" x="126" y="80" data-t="grid"></text><text class="t-sub left" x="126" y="101" data-t="gridState"></text>
            <text class="t-sub left" x="126" y="120" data-t="gridToday"></text>
            <g class="sun" data-sun><g class="rays">${[...Array(12)].map((_, i) => `<path d="M0,-27 V-35" transform="rotate(${i * 30})"/>`).join('')}</g><circle r="20"/></g>
            <g class="moon" data-moon transform="translate(300,62)"><path d="M6,-24 A25,25 0 1 0 24,8 A20,20 0 0 1 6,-24 Z"/><path class="star" d="M22,-22 l2.4,6 6,2.4 -6,2.4 -2.4,6 -2.4,-6 -6,-2.4 6,-2.4 Z"/></g>
            <text class="t-label" x="430" y="36">Solar</text><text class="t-big" x="430" y="66" data-t="solar"></text><text class="t-sub" x="430" y="87" data-t="solarToday"></text><text class="t-sub fine" x="430" y="106" data-t="strings"></text>
            <text class="t-note warn" x="300" y="146" data-t="curtailed"></text>
            <g class="art"><path class="fill" d="M372,222 V322 H500 V222 L436,158 Z"/><path d="M356,238 L436,158 L516,238"/></g>
            <g class="panel-art" data-panels transform="translate(439,152) rotate(45)"><rect width="86" height="13" rx="2"/><path d="M21.5,0 V13 M43,0 V13 M64.5,0 V13 M0,6.5 H86"/></g>
            <g class="window" data-window><rect x="392" y="246" width="40" height="40" rx="2"/><path d="M412,246 V286 M392,266 H432"/></g>
            <path class="art-line" d="M454,322 V262 H482 V322 M476,293 h0.5"/>
            <text class="t-big" x="436" y="350" data-t="home"></text><text class="t-sub" x="436" y="370" data-t="homeToday"></text><text class="t-note ok" x="436" y="389" data-t="surplus"></text>
            <g class="inverter"><rect class="case" x="204" y="236" width="112" height="130" rx="10"/><path class="stripe" d="M204,264 H316"/><circle class="led" cx="302" cy="250" r="4" data-led/>
                <text class="t-case left" x="216" y="255">Inverter</text><rect class="screen" x="214" y="274" width="92" height="50" rx="5"/>
                <text class="t-screen big" x="260" y="295" data-t="inverter"></text><text class="t-screen" x="260" y="314" data-t="inverterState"></text>
                <text class="t-case" x="260" y="349" data-t="inverterTemp"></text></g>
            <g class="battery-art"><rect class="case" x="176" y="432" width="24" height="10" rx="2"/><rect class="case" x="260" y="432" width="24" height="10" rx="2"/><rect class="case" x="160" y="440" width="140" height="72" rx="9"/>
                <text class="t-big" x="230" y="474" data-t="soc"></text><rect class="bar" x="174" y="485" width="112" height="14" rx="4"/><rect class="charge" x="174" y="485" width="0" height="14" rx="4" data-charge/><path class="floor" data-floor/></g>
            <text class="t-label left" x="316" y="446">Battery</text><text class="t-mid left" x="316" y="467" data-t="battery"></text><text class="t-sub left" x="316" y="486" data-t="batteryTime"></text><text class="t-sub left" x="316" y="505" data-t="batteryToday"></text>
            <g data-miners><g class="miner-art"><rect class="case" x="68" y="222" width="88" height="54" rx="7"/><g class="fan" data-fan><circle r="17"/><path d="M0,0 C-3,-8 3,-15 8,-13 C10,-8 5,-3 0,0 M0,0 C8,-3 15,3 13,8 C8,10 3,5 0,0 M0,0 C3,8 -3,15 -8,13 C-10,8 -5,3 0,0 M0,0 C-8,3 -15,-3 -13,-8 C-8,-10 -3,-5 0,0"/></g><path class="art-line" d="M124,237 H144 M124,249 H144 M124,261 H136"/></g>
                <text class="t-label" x="112" y="298">Miners</text><text class="t-mid" x="112" y="320" data-t="miners"></text><text class="t-sub" x="112" y="339" data-t="minersToday"></text></g>
            <g class="ring"><circle cx="76" cy="444" r="36"/><path data-ring/><text class="t-mid" x="76" y="450" data-t="self"></text><text class="t-sub" x="76" y="503">self-sufficient</text><text class="t-sub" x="76" y="520">today</text></g>
        </svg>`;
        this.svg = el.querySelector('svg');
        this.pipes = new ScenePipes(this.svg, this.svg.querySelector('[data-pipes]'), ENERGY_PIPES);
    }

    q(name) { return this.svg.querySelector(`[data-${name}]`); }
    text(key, value) { this.svg.querySelector(`[data-t="${key}"]`).textContent = value || ''; }

    update(v) {
        const on = w => Math.abs(w) >= 30;
        // Nothing moves on the last known values of an inverter that doesn't answer
        const flow = w => v.online && on(w) ? Math.sign(w) * Math.min(1, Math.sqrt(Math.abs(w) / 3600)) : 0;
        const miners = v.miners ? v.miners.watts || 0 : 0;
        const inverter = v.pload - v.pgrid;       // what the inverter puts on the AC side; below 0 it charges from the grid
        const source = v.pbat < 0 && -v.pbat > v.ppv ? 'var(--bat-dis)' : 'var(--solar)';
        const imp = v.pgrid > 0;
        const main = imp && v.pgrid > inverter ? 'var(--grid-imp)' : source;
        const set = (key, w, color) => this.pipes.set(key, flow(w), color);
        set('grid', v.pgrid, imp ? 'var(--grid-imp)' : 'var(--grid-exp)');
        set('miners', miners, 'var(--miners)');
        set('bus', v.pgrid - miners, v.pgrid - miners > 0 ? 'var(--grid-imp)' : v.pgrid < 0 ? 'var(--grid-exp)' : source);
        set('ac', inverter, inverter > 0 ? source : 'var(--grid-imp)');
        set('home', Math.max(0, v.pload - miners), main);
        set('solar', v.ppv, 'var(--solar)');
        set('battery', v.pbat, v.pbat > 0 ? 'var(--bat-chg)' : 'var(--bat-dis)');
        this.pipes.pipes.miners.el.style.display = this.q('miners').style.display = v.miners ? '' : 'none';

        this.text('grid', fmtW(Math.abs(v.pgrid)));
        this.text('gridState', on(v.pgrid) ? (imp ? 'importing' : 'exporting') : 'idle');
        this.text('gridToday', `↓ ${num(v.importToday, 1)}  ↑ ${num(v.exportToday, 1)} kWh`);
        this.text('solar', fmtW(v.ppv));
        this.text('solarToday', `${num(v.solarToday, 1)} kWh today`);
        this.text('strings', on(v.ppv) && v.strings.length > 1 ? v.strings.map(s => `PV${s.n} ${fmtW(s.p)}`).join(' · ') : '');
        this.text('curtailed', on(v.curtailed) ? `≈ ${fmtW(v.curtailed)} curtailed` : '');
        this.text('home', fmtW(v.pload));
        this.text('homeToday', `${num(v.homeToday, 1)} kWh today`);
        this.text('surplus', v.surplus ? `surplus ≈ ${fmtW(v.surplusW)}` : '');
        this.text('inverter', fmtW(Math.abs(inverter)));
        this.text('inverterState', !v.online ? 'offline' : !on(inverter) ? 'standby' : inverter > 0 ? 'DC → AC' : 'AC → DC');
        this.text('inverterTemp', fmtTemp(v.temperature));
        this.q('led').classList.toggle('on', v.online);

        const soc = Math.max(0, Math.min(100, v.soc || 0));
        this.text('soc', missing(v.soc) ? '–' : `${Math.round(soc)}%`);
        this.q('charge').setAttribute('width', 112 * soc / 100);
        this.q('charge').style.fill = soc > 60 ? 'var(--bat-chg)' : soc > 20 ? 'var(--warning-color)' : 'var(--danger-color)';
        this.q('floor').setAttribute('d', v.floor > 0 ? `M${174 + 112 * v.floor / 100},481 v22` : '');
        this.text('battery', on(v.pbat) ? `${v.pbat > 0 ? 'Charging' : 'Discharging'} ${fmtW(Math.abs(v.pbat))}` : v.held ? 'Held' : 'Idle');
        this.text('batteryTime', this.remaining(v, soc));
        this.text('batteryToday', `+${num(v.chargedToday, 1)}  −${num(v.dischargedToday, 1)} kWh today`);

        if (v.miners) {
            this.text('miners', v.miners.on ? fmtW(miners) : v.miners.on === false ? 'off' : '–');
            this.text('minersToday', `${num(v.miners.kwhToday, 1)} kWh today`);
            this.q('fan').classList.toggle('on', Boolean(v.miners.on));
        }
        this.text('self', missing(v.self) ? '–' : `${Math.round(v.self)}%`);
        const a = Math.min(v.self || 0, 99.9) / 100 * 2 * Math.PI;
        this.q('ring').setAttribute('d', v.self >= 1 ? `M76,408 A36,36 0 ${a > Math.PI ? 1 : 0},1 ${76 + 36 * Math.sin(a)},${444 - 36 * Math.cos(a)}` : '');

        const strength = Math.min(1, v.ppv / 3000);
        this.q('sun').style.display = v.night ? 'none' : '';
        this.q('moon').style.display = v.night ? '' : 'none';
        this.q('sun').setAttribute('transform', `translate(300,62) scale(${0.8 + strength * 0.35})`);
        this.q('sun').classList.toggle('on', on(v.ppv));
        this.q('panels').classList.toggle('on', on(v.ppv));
        this.q('window').classList.toggle('on', Boolean(v.night));
    }

    // Until full, or until the discharge floor, at the power of this moment
    remaining(v, soc) {
        if (v.held && v.pbat > -50 && v.pbat < 50) return 'no discharge';
        if (!v.capacity || Math.abs(v.pbat) < 50) return missing(v.floor) ? '' : `floor ${v.floor}%`;
        if (v.pbat < 0 && missing(v.floor)) return '';
        const left = v.pbat > 0 ? 100 - soc : soc - v.floor;
        if (left <= 0) return '';
        const minutes = left / 100 * v.capacity * 1000 / Math.abs(v.pbat) * 60;
        const time = minutes >= 90 ? `${Math.round(minutes / 60)} h` : `${Math.round(minutes)} min`;
        return `≈ ${time} to ${v.pbat > 0 ? 'full' : `${v.floor}%`}`;
    }
}
