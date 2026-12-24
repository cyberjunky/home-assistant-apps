// Toon dashboard - the heating system drawn as a scene, the other view of the diagram in schematic.js.

// Pipes and cables of a scene: a rounded line, with light dashes and arrows moving along it while something flows.
// They also move when the system asks for less motion: showing the flow is what this view is chosen for.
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
            const step = Math.sign(pipe.flow) * (14 + 50 * Math.abs(pipe.flow)) * dt;
            pipe.offset = (pipe.offset - step) % SCENE_DASH;
            pipe.travelled = pipe.length ? (pipe.travelled + step) % pipe.length : 0;
            pipe.dash.style.strokeDashoffset = pipe.offset;
            this.placeArrows(pipe);
        }
    }
}

// The heating system as a scene: the house cut open, with the boiler, a radiator, the tap and the thermostat
const HEATING_PIPES = {
    gas: {points: [[92, 440], [158, 440], [158, 306]]},
    supply: {points: [[238, 306], [238, 322], [352, 322]]},
    ret: {points: [[352, 372], [212, 372], [212, 306]]},
    water: {points: [[185, 306], [185, 440], [414, 440]]},
};

class HeatingScene {
    constructor(el) {
        el.innerHTML = `<svg viewBox="0 0 530 500" role="img" aria-label="The heating system: gas, boiler, radiators, hot water and thermostat">
            <g class="art"><path class="fill" d="M116,172 V478 H508 V172 L312,46 Z"/><path d="M98,184 L312,46 L526,184"/><path d="M8,478 H526"/><path class="fill" d="M184,146 V74 H206 V132"/><path d="M179,74 H211"/></g>
            <g class="puffs" data-puffs><circle cx="195" cy="58" r="7"/><circle cx="195" cy="58" r="7"/><circle cx="195" cy="58" r="7"/></g>
            <g data-pipes></g>
            <g data-outside><g class="thermo"><path d="M36,100 a8,8 0 0 1 16,0 V148 a14,14 0 1 1 -16,0 Z"/><path class="mercury" data-mercury/><circle class="mercury-bulb" cx="44" cy="160" r="8"/></g>
                <text class="t-label" x="50" y="204">Outside</text><text class="t-mid" x="50" y="226" data-t="outside"></text></g>
            <g class="meter-art"><rect class="case" x="20" y="394" width="72" height="64" rx="8"/><rect class="screen" x="30" y="404" width="52" height="20" rx="3"/><text class="t-screen" x="56" y="418.5" data-t="gasFlow"></text><path class="art-line" d="M34,458 V478 M78,458 V478"/><text class="t-case small" x="56" y="444" data-t="gasUnit"></text></g>
            <text class="t-label" x="56" y="360">Gas</text><text class="t-sub" x="56" y="380" data-t="gasToday"></text>
            <g class="boiler"><rect class="case" x="140" y="162" width="116" height="144" rx="10"/>
                <circle class="window-ring" cx="198" cy="212" r="34"/><path class="mod-ring" data-mod/>
                <g class="flame-pos" data-flame><g class="flame-flicker"><path class="flame-outer" d="M0,-34 C4,-20 20,-12 20,6 A20,20 0 0 1 -20,6 C-20,-6 -13,-9 -10,-20 C-6,-16 -4,-12 -3,-7 C0,-14 0,-22 0,-34 Z"/><path class="flame-core" d="M0,-6 C3,0 9,4 9,12 A9,9 0 0 1 -9,12 C-9,4 -3,0 0,-6 Z"/></g></g>
                <text class="t-mid" x="198" y="269" data-t="burner"></text><text class="t-sub" x="198" y="290" data-t="boilerSetpoint"></text></g>
            <text class="t-sub" x="298" y="288">supply</text><text class="t-mid supply" x="298" y="308" data-t="supply"></text>
            <text class="t-sub" x="298" y="341" data-t="delta"></text>
            <text class="t-mid return" x="298" y="363" data-t="ret"></text><text class="t-sub" x="332" y="393">return</text>
            <g data-gauge><path class="gauge-stem" d="M288,372 V386"/><circle class="gauge" cx="288" cy="403" r="17"/><path class="gauge-low" d="M276,411 A14.4,14.4 0 0 1 278,392.8"/><path class="gauge-hand" data-hand d="M288,403 V390"/><circle class="gauge-pin" cx="288" cy="403" r="2"/></g>
            <text class="t-sub left" x="311" y="415" data-t="pressure"></text>
            <g data-pump><circle class="case" cx="240" cy="372" r="15"/><g transform="translate(240,372)"><path class="rotor" d="M0,0 C-3,-5 1,-11 6,-10 C8,-6 4,-2 0,0 M0,0 C6,0 9,5 6,10 C1,10 -1,5 0,0 M0,0 C-3,5 -10,5 -12,0 C-9,-5 -3,-4 0,0"/></g><text class="t-sub" x="229" y="405" data-t="pump"></text></g>
            <g class="thermostat"><rect class="case" x="352" y="156" width="134" height="104" rx="12"/><text class="t-label" x="419" y="178" data-t="preset"></text><text class="t-huge" x="419" y="215" data-t="room"></text><text class="t-sub" x="419" y="234" data-t="setpoint"></text><text class="t-sub" x="419" y="251" data-t="next"></text></g>
            <g class="heat-waves" data-waves><path d="M376,298 q-6,-6 0,-12 t0,-12"/><path d="M405,298 q-6,-6 0,-12 t0,-12"/><path d="M434,298 q-6,-6 0,-12 t0,-12"/><path d="M463,298 q-6,-6 0,-12 t0,-12"/></g>
            <g class="radiator" data-radiator>${[...Array(8)].map((_, i) => `<rect x="${353 + i * 17}" y="306" width="14" height="80" rx="6"/>`).join('')}<path d="M360,386 v8 M479,386 v8"/></g>
            <g class="tap" data-tap><path class="case" d="M412,433 H444 V423 H438 V418 H458 V423 H452 V433 H462 Q474,433 474,447 H461 Q461,446 458,446 H412 Z"/><path class="stream" d="M467,449 V470"/><path class="art-line" d="M446,470 H488 V478"/></g>
            <text class="t-sub" x="330" y="462" data-t="water"></text>
        </svg>`;
        this.svg = el.querySelector('svg');
        this.pipes = new ScenePipes(this.svg, this.svg.querySelector('[data-pipes]'), HEATING_PIPES);
    }

    q(name) { return this.svg.querySelector(`[data-${name}]`); }
    text(key, value) { this.svg.querySelector(`[data-t="${key}"]`).textContent = value || ''; }

    update(v) {
        // Nothing burns or flows on the last known values of a Toon that can't be reached
        const heating = v.connected && v.circulating;
        const water = v.connected && v.hotWater;
        const on = v.connected && v.flame;
        const modulation = Math.max(0, Math.min(100, Number(v.modulation) || 0));
        const speed = 0.15 + modulation / 100 * 0.85;
        this.pipes.set('gas', on ? speed : 0, 'var(--flame)');
        // How fast the water goes round isn't known: a steady pace, not the flame's
        this.pipes.set('supply', heating ? 0.4 : 0, 'var(--supply)');
        this.pipes.set('ret', heating ? 0.4 : 0, 'var(--return)');
        this.pipes.set('water', water ? Math.max(0.3, speed) : 0, 'var(--dhw)');

        this.q('outside').style.display = missing(v.outside) ? 'none' : '';
        this.text('outside', fmtTemp(v.outside));
        const level = 48 * Math.max(0, Math.min(1, ((v.outside || 0) + 15) / 50));
        this.q('mercury').setAttribute('d', `M44,156 V${150 - level}`);
        this.text('gasFlow', num(v.gasFlow, 2));
        // The meter gives the average of its last 5 minutes, so it still shows some after the flame went out
        this.text('gasUnit', !on && v.gasFlow > 0 ? 'last 5 min' : v.gasUnit);
        this.text('gasToday', missing(v.gasToday) ? '' : `${num(v.gasToday, 2)} m³ today`);

        this.svg.classList.toggle('burning', on);
        this.q('flame').style.transform = `translate(198px, 236px) scale(${on ? 0.55 + modulation / 100 * 0.5 : 0.5}) translateY(-26px)`;
        const a = Math.min(modulation, 99.9) / 100 * 2 * Math.PI;
        this.q('mod').setAttribute('d', on && modulation >= 1 ? `M198,178 A34,34 0 ${a > Math.PI ? 1 : 0},1 ${198 + 34 * Math.sin(a)},${212 - 34 * Math.cos(a)}` : '');
        this.text('burner', on ? `${num(modulation)}%` : !v.connected || !BURNER[v.burner] ? '–' : v.burner === 'error' ? BURNER.error : BURNER.off);
        this.text('boilerSetpoint', v.boilerSetpoint > 0 ? `set ${fmtTemp(v.boilerSetpoint, 0)}` : '');
        this.text('supply', fmtTemp(v.supply));
        this.text('ret', fmtTemp(v.ret));
        this.text('delta', missing(v.supply) || missing(v.ret) ? '' : `Δ ${num(v.supply - v.ret, 1)} °C`);

        const low = !missing(v.pressure) && v.pressure < PRESSURE_LOW;
        this.q('gauge').style.display = missing(v.pressure) ? 'none' : '';
        this.q('gauge').classList.toggle('low', low);
        this.q('hand').setAttribute('transform', `rotate(${-120 + 240 * Math.min(1, (v.pressure || 0) / 3)} 288 403)`);
        this.text('pressure', missing(v.pressure) ? '' : `${low ? '⚠ ' : ''}${num(v.pressure, 2)} bar`);

        // Hidden for a boiler that doesn't tell
        this.q('pump').style.display = v.pump === null ? 'none' : '';
        this.q('pump').classList.toggle('on', heating);
        this.text('pump', heating ? (v.runningOn ? 'running on' : 'pump on') : v.connected ? 'pump off' : 'pump –');

        this.text('preset', v.preset || 'Thermostat');
        this.text('room', fmtTemp(v.room));
        this.text('setpoint', `set ${fmtTemp(v.setpoint)}`);
        this.text('next', v.next);
        this.q('radiator').classList.toggle('on', heating);
        this.q('waves').classList.toggle('on', heating);
        this.q('tap').classList.toggle('on', water);
        // Not dhw_enabled: a Toon says 0 in Sleep and Away, and the boiler still makes hot water then
        this.text('water', `hot water ${fmtTemp(v.dhwSetpoint, 0)}`);
    }
}
