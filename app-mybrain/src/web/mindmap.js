// MyBrain - Mind map: the library on a brain you can turn. Each category belongs to the part of the brain that
// does that kind of work; each saved item is a bead on its part. Click a part for its items on the right half.
// three.js is bundled (static/vendor) and loaded only when this page is opened.

// The parts. Coordinates: x to the right ear, y up, z towards the face. kind: an area on the surface, the
// cerebellum, the brainstem, or a part inside (seen in X-ray).
const MM_PARTS = [
    {id: 'prefrontal', name: 'Prefrontal cortex', role: 'Reasoning and planning', color: '#4c8dff', kind: 'surface', label: [0.45, 0.5, 1.15], cats: ['Tech', 'Work'],
     desc: 'Behind the forehead. Weighs options, plans the next step and works problems out: where the things you build and work on live.'},
    {id: 'orbitofrontal', name: 'Orbitofrontal cortex', role: 'Value and reward', color: '#f59f00', kind: 'surface', label: [-0.42, -0.32, 1.12], cats: ['Crypto & Finance', 'Shopping'],
     desc: 'Just above the eyes. Judges what something is worth and whether it pays off: money, markets and what you want to buy.'},
    {id: 'motor', name: 'Motor cortex', role: 'Doing with your hands', color: '#e8590c', kind: 'surface', label: [0.55, 0.92, 0.25], cats: ['Home & DIY'],
     desc: 'A strip across the top that moves your body. Jobs around the house and the garden, things you make.'},
    {id: 'parietal', name: 'Parietal lobe', role: 'Space and places', color: '#15aabf', kind: 'surface', label: [-0.55, 0.88, -0.55], cats: ['Travel'],
     desc: 'On top, towards the back. Knows where things are and how to get there: travel and places to visit.'},
    {id: 'occipital', name: 'Occipital lobe', role: 'Seeing', color: '#f03e3e', kind: 'surface', label: [0.35, 0.2, -1.3], cats: ['Entertainment'],
     desc: 'At the back of the head. Turns light into pictures: what you watch, photos and films.'},
    {id: 'temporal', name: 'Temporal lobe', role: 'Language and hearing', color: '#be4bdb', kind: 'surface', label: [-1.05, -0.38, 0.05], cats: ['News'],
     desc: 'At the sides, by the ears. Understands what you hear and read: the news and what people say.'},
    {id: 'insula', name: 'Insula', role: 'Taste and gut feeling', color: '#fab005', kind: 'surface', label: [1.05, -0.05, 0.3], cats: ['Recipes & Food'],
     desc: 'Folded away between the lobes at the side. Feels taste, hunger and how your body is doing: recipes and food.'},
    {id: 'cerebellum', name: 'Cerebellum', role: 'Balance and practice', color: '#40c057', kind: 'cerebellum', label: [-0.55, -0.78, -1.15], cats: ['Health & Sport'],
     desc: 'The little brain at the back, under the rest. Keeps your balance and makes practiced movements smooth: sport, training and health.'},
    {id: 'brainstem', name: 'Brainstem', role: 'Runs on its own', color: '#12b886', kind: 'stem', label: [0.3, -1.3, -0.4], cats: ['Home Assistant'],
     desc: 'Where the brain meets the spine. Breathing, heartbeat, sleep: everything that keeps going without you thinking about it. Home automation, in other words.'},
    {id: 'hippocampus', name: 'Hippocampus', role: 'Making memories', color: '#0ca678', kind: 'inside', label: [-0.75, -0.25, -0.2], cats: ['Learning'],
     desc: 'Deep inside, curled like a seahorse. Turns what you learn into memories that last: courses, how-tos and explanations.'},
    {id: 'amygdala', name: 'Amygdala', role: 'Feelings', color: '#e64980', kind: 'inside', label: [0.7, -0.45, 0.45], cats: ['Personal'],
     desc: 'Two almonds deep inside, in front of the hippocampus. Notices what touches you: personal things, family, what matters.'},
    {id: 'dmn', name: 'Default mode network', role: 'The wandering mind', color: '#868e96', kind: 'inside', label: [0.0, 0.62, -0.1], cats: ['Other'],
     desc: 'Spread along the middle, where the halves meet. Runs when you are not busy: daydreams and loose thoughts. Here is everything not sorted yet, and categories of your own.'},
];
const MM_BY_ID = Object.fromEntries(MM_PARTS.map(p => [p.id, p]));
// A category of your own (from the options) has no part: it joins the wandering mind
const mmPartOf = cat => MM_PARTS.find(p => p.cats.includes(cat)) || MM_BY_ID.dmn;

const mm = {
    built: false, loading: null, data: null, loadedAt: 0, whose: 'mine', topics: false, xray: true,
    selected: null, list: [], listTotal: 0, listQ: '', listTag: '', running: false,
};

function mmScript(src) {
    return new Promise((resolve, reject) => {
        const s = document.createElement('script');
        s.src = src;
        s.onload = resolve;
        s.onerror = () => reject(new Error('Cannot load the 3D library'));
        document.head.appendChild(s);
    });
}
async function mmThree() {
    if (window.THREE && THREE.OrbitControls) return;
    const v = encodeURIComponent(app.status.version);
    if (!window.THREE) await mmScript(`static/vendor/three/three.min.js?v=${v}`);
    await mmScript(`static/vendor/three/OrbitControls.js?v=${v}`);
}

onTab('mindmap', async () => {
    if (skeleton('mindmap', `
        <div class="page-head">
            <div><h1>Mind map</h1><div class="muted" id="mm-sub">Loading…</div></div>
            <span class="spacer"></span>
            <div class="tabs" id="mm-show"></div>
            <div class="tabs" id="mm-whose"></div>
        </div>
        <div class="mm-layout" id="mm-layout">
            <div class="mm-stage" id="mm-stage">
                <canvas id="mm-canvas" aria-label="A brain you can turn. Its parts are coloured areas, and each saved item is a bead on the part that handles its topic."></canvas>
                <div class="mm-labels" id="mm-labels"></div>
                <div class="mm-tip" id="mm-tip" hidden></div>
                <div class="mm-key" aria-hidden="true">
                    <span><i class="mm-area"></i>A part of the brain</span>
                    <span><i class="mm-bead"></i>One saved item</span>
                </div>
                <div class="mm-tools">
                    <button type="button" class="btn btn-small" id="mm-xray" aria-pressed="true">X-ray</button>
                    <button type="button" class="btn btn-small" id="mm-rotate" aria-pressed="true">⟳ Turning</button>
                    <button type="button" class="btn btn-small" id="mm-home">Side view</button>
                </div>
                <div class="mm-hint">Drag to turn · scroll or pinch to zoom · click a part</div>
            </div>
            <aside class="mm-side" id="mm-side"></aside>
        </div>`)) {
        buildChips('mm-show', [{key: 'items', label: 'Items'}, {key: 'topics', label: 'Topics'}], 'items', (k) => { mm.topics = k === 'topics'; mmApplyView(); });
        buildChips('mm-whose', [{key: 'mine', label: 'Mine'}, {key: 'everyone', label: 'Household'}], mm.whose, (k) => { mm.whose = k; mm.loadedAt = 0; mmLoad(); if (mm.selected) mmLoadList(false); });
    }
    try {
        if (!mm.built) {
            mm.loading = mm.loading || mmThree().then(mmBuild);
            await mm.loading;
        }
        // The poll redraws open pages; the map only asks again after a minute
        if (Date.now() - mm.loadedAt > 60000) await mmLoad();
        mmStart();
    } catch (e) {
        fill('mm-sub', escapeHtml(e.message));
    }
});

async function mmLoad() {
    mm.data = await api('mindmap?whose=' + mm.whose);
    mm.loadedAt = Date.now();
    for (const p of MM_PARTS) { p.n = 0; p.tags = []; p.items = []; p.present = []; }
    for (const c of mm.data.categories) {
        const p = mmPartOf(c.name);
        p.n += c.n;
        p.present.push(c.name);
        p.tags.push(...c.tags);
        p.items.push(...c.items);
    }
    for (const p of MM_PARTS) {
        p.items.sort((a, b) => b.created_at - a.created_at);
        const tags = {};
        p.tags.forEach(t => { tags[t.name] = (tags[t.name] || 0) + t.n; });
        p.tags = Object.entries(tags).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([name]) => name);
    }
    fill('mm-sub', `${num(mm.data.total)} items on ${MM_PARTS.length} parts of the brain`);
    mmBeads();
    mmTopics();
    mmLabels();
    mmSide();
}

// ---------------------------------------------------------------------
// The scene
// ---------------------------------------------------------------------
const MM = {};

function mmBuild() {
    const stage = document.getElementById('mm-stage'), canvas = document.getElementById('mm-canvas');
    const renderer = new THREE.WebGLRenderer({canvas, antialias: true, alpha: true});
    renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 100);
    const home = new THREE.Vector3(-4.2, 1.4, 2.6); // from the left front, a little above: the face side reads at once
    camera.position.copy(home);
    const controls = new THREE.OrbitControls(camera, canvas);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 2.8;
    controls.maxDistance = 10;
    controls.target.set(0, -0.15, -0.05);
    controls.autoRotate = !matchMedia('(prefers-reduced-motion: reduce)').matches;
    controls.autoRotateSpeed = 0.7;
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8890a0, 0.75));
    const sun = new THREE.DirectionalLight(0xffffff, 0.75);
    sun.position.set(3, 5, 4);
    scene.add(sun);
    const rim = new THREE.DirectionalLight(0xffffff, 0.3);
    rim.position.set(-4, -1, -3);
    scene.add(rim);
    Object.assign(MM, {stage, canvas, renderer, scene, camera, controls, home, rnd: mmSeeded(7)});

    MM.halves = [mmHemisphere(1), mmHemisphere(-1)];
    MM.halves.forEach(h => scene.add(h));
    MM.cereb = mmCerebellum();
    scene.add(MM.cereb);
    MM.stem = new THREE.Mesh(new THREE.CylinderGeometry(0.2, 0.13, 1.05, 32, 8), new THREE.MeshStandardMaterial({roughness: 0.75, transparent: true}));
    MM.stem.position.set(0, -0.95, -0.32);
    MM.stem.rotation.x = 0.28;
    MM.stem.userData.part = 'brainstem';
    scene.add(MM.stem);
    MM.inside = [];
    const insidePart = (id, mesh) => { mesh.userData.part = id; mesh.material.transparent = true; MM.inside.push(mesh); scene.add(mesh); };
    for (const s of [1, -1]) {
        const curve = new THREE.CatmullRomCurve3([
            new THREE.Vector3(s * 0.38, -0.36, 0.2), new THREE.Vector3(s * 0.44, -0.3, -0.12),
            new THREE.Vector3(s * 0.4, -0.16, -0.42), new THREE.Vector3(s * 0.3, 0.02, -0.56)]);
        insidePart('hippocampus', new THREE.Mesh(new THREE.TubeGeometry(curve, 40, 0.07, 12), new THREE.MeshStandardMaterial({color: MM_BY_ID.hippocampus.color, roughness: 0.6})));
        const almond = new THREE.Mesh(new THREE.SphereGeometry(0.09, 24, 16), new THREE.MeshStandardMaterial({color: MM_BY_ID.amygdala.color, roughness: 0.6}));
        almond.scale.set(1, 0.8, 1.35);
        almond.position.set(s * 0.36, -0.38, 0.34);
        insidePart('amygdala', almond);
    }
    for (const [x, y, z] of [[0.12, 0.42, 0.7], [0.12, 0.5, -0.15], [0.12, 0.3, -0.65], [-0.12, 0.42, 0.7], [-0.12, 0.5, -0.15], [-0.12, 0.3, -0.65]]) {
        const node = new THREE.Mesh(new THREE.SphereGeometry(0.075, 20, 14), new THREE.MeshStandardMaterial({color: MM_BY_ID.dmn.color, roughness: 0.5, emissive: 0x333333}));
        node.position.set(x, y, z);
        insidePart('dmn', node);
    }
    MM.spots = mmSurfaceSpots();
    MM.beads = [];
    MM.beadGeo = new THREE.SphereGeometry(0.026, 12, 10);

    // Part names, and where the face is
    const labels = document.getElementById('mm-labels');
    for (const p of MM_PARTS) {
        p.at = new THREE.Vector3(...p.label);
        p.n = p.n || 0;
        const el = document.createElement('div');
        el.className = 'mm-label';
        el.style.setProperty('--c', p.color);
        el.tabIndex = 0;
        el.addEventListener('click', () => mmSelect(p, true));
        el.addEventListener('keydown', e => { if (e.key === 'Enter') mmSelect(p, true); });
        labels.appendChild(el);
        p.labelEl = el;
    }
    MM.compass = [['Front · face', [0, -0.1, 2.05]], ['Back of the head', [0, -0.1, -2.0]], ['Top', [0, 1.3, 0]]].map(([text, at]) => {
        const el = document.createElement('div');
        el.className = 'mm-compass';
        el.textContent = text;
        labels.appendChild(el);
        return {el, at: new THREE.Vector3(...at)};
    });
    MM.topicEls = [];

    new ResizeObserver(mmResize).observe(stage);
    mmResize();
    mmPointer();
    controls.addEventListener('start', () => mmRotate(false));
    document.getElementById('mm-rotate').onclick = () => mmRotate(!controls.autoRotate);
    document.getElementById('mm-home').onclick = () => { mmRotate(false); MM.fly = {from: camera.position.clone(), to: home.clone(), t: 0}; };
    document.getElementById('mm-xray').onclick = () => { mm.xray = !mm.xray; mmPaint(); };
    if (!controls.autoRotate) mmRotate(false);
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && activeTab === 'mindmap' && mm.selected && !sheetItem && !e.target.matches('input, textarea, select')) mmSelect(null);
    });
    mm.built = true;
    mmPaint();
    mmSide();
}

function mmSeeded(seed) { return () => (seed = (seed * 16807) % 2147483647) / 2147483647; }

// Gyri: ridges from crossing waves, so the surface looks folded rather than bumpy
function mmFolds(x, y, z) {
    const n = Math.sin(9 * x + 3.2 * Math.sin(6 * z)) + Math.sin(10 * y + 2.6 * Math.sin(7 * x)) + Math.sin(8.5 * z + 2.8 * Math.sin(7.5 * y));
    return 1 - Math.abs(n) / 3;
}

// Which part a point on a hemisphere belongs to, from where it sits on the unit hemisphere
function mmPartAt(lx, ly, lz, side) {
    const out = lx * side; // >0: the outer side, <0: the inner face towards the other half
    const w = 0.07 * Math.sin(9 * lx + 5 * ly) + 0.05 * Math.sin(13 * lz + 3 * lx); // wavy borders, like sulci
    ly += w; lz += 0.8 * w;
    if (out > 0.62 && ly > -0.28 && ly < 0.12 && lz > -0.05 && lz < 0.5) return 'insula';
    if (lz > 0.42) return ly < -0.22 ? 'orbitofrontal' : 'prefrontal';
    if (lz > 0.06 && ly > 0.2) return 'motor';
    if (lz < -0.6) return 'occipital';
    if (ly < -0.05) return 'temporal';
    return lz > 0.06 ? 'temporal' : 'parietal';
}

const MM_NEUTRAL = '#e8d6d2';
const mmTint = (hex, amount) => new THREE.Color(MM_NEUTRAL).lerp(new THREE.Color(hex), amount);

function mmHemisphere(side) {
    const geo = new THREE.SphereGeometry(1, 150, 110);
    const pos = geo.attributes.position, owner = [];
    for (let i = 0; i < pos.count; i++) {
        const lx = pos.getX(i), ly = pos.getY(i), lz = pos.getZ(i);
        owner.push(mmPartAt(lx, ly, lz, side));
        let x = lx * 0.62, y = ly * 0.86;
        const z = lz * 1.28;
        if (lx * side < -0.2) x *= 0.86; // the inner faces are flat and close together
        if (y < -0.36) y = -0.36 + (y + 0.36) * 0.5; // a flatter base
        if (lz > 0.0 && lz < 0.6 && ly < -0.15) { x *= 1.08; y -= 0.06; } // the temporal lobes hang lower at the sides
        if (lz < -0.55) y *= 0.92;
        const f = 1 + 0.055 * (mmFolds(lx, ly, lz) - 0.5);
        pos.setXYZ(i, side * 0.44 + x * f, y * f + 0.05, z * f);
    }
    geo.computeVertexNormals();
    geo.setAttribute('color', new THREE.BufferAttribute(new Float32Array(pos.count * 3), 3));
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({vertexColors: true, roughness: 0.78, metalness: 0, transparent: true}));
    mesh.userData = {owner, side};
    return mesh;
}

function mmCerebellum() {
    const geo = new THREE.SphereGeometry(1, 120, 80);
    const pos = geo.attributes.position;
    for (let i = 0; i < pos.count; i++) {
        const lx = pos.getX(i), ly = pos.getY(i), lz = pos.getZ(i);
        const f = 1 + 0.035 * Math.sin(46 * ly + 4 * Math.abs(lx)); // fine stripes
        const pinch = 1 - 0.18 * Math.exp(-lx * lx * 40); // a groove down the middle
        pos.setXYZ(i, lx * 0.78 * f, -0.66 + ly * 0.3 * f * pinch, -0.95 + lz * 0.42 * f);
    }
    geo.computeVertexNormals();
    const mesh = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({roughness: 0.8, transparent: true}));
    mesh.userData.part = 'cerebellum';
    return mesh;
}

// Every part a soft tint, the picked one in full; X-ray makes the outside see-through
function mmPaint() {
    const sel = mm.selected;
    const amount = id => sel ? (sel.id === id ? 0.85 : 0.35) : 0.5;
    for (const h of MM.halves) {
        const col = h.geometry.attributes.color, owner = h.userData.owner, cache = {};
        for (let i = 0; i < owner.length; i++) {
            const id = owner[i];
            if (!cache[id]) cache[id] = mmTint(MM_BY_ID[id].color, amount(id));
            col.setXYZ(i, cache[id].r, cache[id].g, cache[id].b);
        }
        col.needsUpdate = true;
    }
    MM.cereb.material.color.copy(mmTint(MM_BY_ID.cerebellum.color, amount('cerebellum')));
    MM.stem.material.color.copy(mmTint(MM_BY_ID.brainstem.color, amount('brainstem')));
    const see = mm.xray || (sel && sel.kind === 'inside');
    for (const h of MM.halves) { h.material.opacity = see ? 0.18 : 1; h.material.depthWrite = !see; }
    MM.cereb.material.opacity = see ? 0.25 : 1;
    MM.stem.material.opacity = see ? 0.35 : 1;
    for (const m of MM.inside) m.visible = see;
    for (const b of MM.beads) b.material.opacity = !sel || b.userData.part === sel ? 1 : 0.3;
    const x = document.getElementById('mm-xray');
    x.setAttribute('aria-pressed', String(mm.xray));
    x.classList.toggle('active', mm.xray);
}

// Where beads can sit: points on each surface part, on the half where its name is
function mmSurfaceSpots() {
    const spots = {};
    for (const h of MM.halves) {
        const pos = h.geometry.attributes.position, nrm = h.geometry.attributes.normal;
        h.userData.owner.forEach((id, i) => {
            (spots[id] = spots[id] || []).push({p: new THREE.Vector3(pos.getX(i), pos.getY(i), pos.getZ(i)), n: new THREE.Vector3(nrm.getX(i), nrm.getY(i), nrm.getZ(i)), side: h.userData.side});
        });
    }
    const out = {};
    for (const p of MM_PARTS) {
        const near = new THREE.Vector3(...p.label);
        if (p.kind === 'surface') {
            out[p.id] = spots[p.id].filter(s => s.side === (p.label[0] >= 0 ? 1 : -1) && s.p.distanceTo(near) < 0.55);
        } else if (p.kind === 'cerebellum' || p.kind === 'stem') {
            const mesh = p.kind === 'stem' ? MM.stem : MM.cereb;
            mesh.updateMatrixWorld();
            const pos = mesh.geometry.attributes.position, nrm = mesh.geometry.attributes.normal, list = [];
            const nm = new THREE.Matrix3().getNormalMatrix(mesh.matrixWorld);
            for (let i = 0; i < pos.count; i += 3) {
                const v = new THREE.Vector3(pos.getX(i), pos.getY(i), pos.getZ(i)).applyMatrix4(mesh.matrixWorld);
                const n = new THREE.Vector3(nrm.getX(i), nrm.getY(i), nrm.getZ(i)).applyMatrix3(nm).normalize();
                if (p.kind === 'cerebellum' ? v.y < -0.55 && v.x * Math.sign(p.label[0]) > -0.1 : v.y < -0.6) list.push({p: v, n});
            }
            out[p.id] = list;
        } else {
            const list = [];
            for (const m of MM.inside.filter(m => m.userData.part === p.id)) {
                const c = new THREE.Box3().setFromObject(m).getCenter(new THREE.Vector3());
                for (let i = 0; i < 40; i++) {
                    const d = new THREE.Vector3(MM.rnd() * 2 - 1, MM.rnd() * 2 - 1, MM.rnd() * 2 - 1).normalize();
                    list.push({p: c.clone().addScaledVector(d, 0.1), n: d});
                }
            }
            out[p.id] = list;
        }
    }
    return out;
}

// One bead per item (the latest ones of each part), pinned on its part
function mmBeads() {
    for (const b of MM.beads) { MM.scene.remove(b); b.material.dispose(); b.dispose(); }
    MM.beads = [];
    const dummy = new THREE.Object3D();
    for (const p of MM_PARTS) {
        const spots = MM.spots[p.id];
        const count = Math.min(p.items.length, 10 + Math.round(p.n / 5));
        if (!count || !spots.length) continue;
        const mat = new THREE.MeshStandardMaterial({color: p.color, roughness: 0.3, metalness: 0.1, emissive: new THREE.Color(p.color).multiplyScalar(0.25), transparent: true});
        const mesh = new THREE.InstancedMesh(MM.beadGeo, mat, count);
        for (let i = 0; i < count; i++) {
            const s = spots[Math.floor(MM.rnd() * spots.length)];
            dummy.position.copy(s.p).addScaledVector(s.n, 0.035 + MM.rnd() * 0.03);
            dummy.updateMatrix();
            mesh.setMatrixAt(i, dummy.matrix);
        }
        mesh.userData = {part: p, items: p.items.slice(0, count)};
        mesh.visible = !mm.topics;
        MM.scene.add(mesh);
        MM.beads.push(mesh);
    }
    mmPaint();
}

// Topics: a part's most used tags around it
function mmTopics() {
    MM.topicEls.forEach(t => t.el.remove());
    MM.topicEls = [];
    const labels = document.getElementById('mm-labels');
    for (const p of MM_PARTS) {
        const out = p.at.clone().normalize();
        const side = new THREE.Vector3(-out.z, 0, out.x).normalize();
        const up = new THREE.Vector3().crossVectors(out, side).normalize();
        const shown = p.tags.slice(0, 5);
        shown.forEach((tag, i) => {
            const a = (i / shown.length) * Math.PI * 2;
            const r = 0.3 + Math.sqrt(p.n) * 0.008;
            const at = p.at.clone().addScaledVector(out, 0.25).addScaledVector(side, Math.cos(a) * r).addScaledVector(up, Math.sin(a) * r);
            const el = document.createElement('span');
            el.className = 'mm-topic';
            el.style.color = p.color;
            el.textContent = '#' + tag;
            labels.appendChild(el);
            MM.topicEls.push({el, at});
        });
    }
}

function mmLabels() {
    for (const p of MM_PARTS) {
        p.labelEl.innerHTML = `<b>${escapeHtml(p.name)}</b><small>${num(p.n)}</small>${p.kind === 'inside' ? '<i>inside</i>' : ''}`;
        p.labelEl.title = `${p.role}: ${p.cats.join(', ')}`;
    }
}

function mmApplyView() {
    MM.beads.forEach(b => { b.visible = !mm.topics; });
}

function mmResize() {
    const w = MM.stage.clientWidth, h = MM.stage.clientHeight;
    if (!w || !h) return;
    MM.renderer.setSize(w, h, false);
    MM.camera.aspect = w / h;
    MM.camera.updateProjectionMatrix();
}

function mmRotate(on) {
    MM.controls.autoRotate = on;
    const b = document.getElementById('mm-rotate');
    b.setAttribute('aria-pressed', String(on));
    b.textContent = on ? '⟳ Turning' : '⟳ Turn';
}

// Hover a bead: its title. Click a bead: open the item. Click a part: open the part.
function mmPointer() {
    const ray = new THREE.Raycaster(), mouse = new THREE.Vector2(), canvas = MM.canvas, tip = document.getElementById('mm-tip');
    let hover = null, downAt = null;
    canvas.addEventListener('pointermove', e => {
        const r = canvas.getBoundingClientRect();
        mouse.set((e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
        ray.setFromCamera(mouse, MM.camera);
        const bead = mm.topics ? null : ray.intersectObjects(MM.beads)[0];
        if (bead) {
            const item = bead.object.userData.items[bead.instanceId];
            tip.textContent = `${item.title || item.url || 'Untitled'}${item.site ? ' · ' + item.site : ''} · ${fmtAge(item.created_at)}`;
            tip.style.left = `${e.clientX - r.left}px`;
            tip.style.top = `${e.clientY - r.top}px`;
            tip.hidden = false;
            hover = {item};
        } else {
            tip.hidden = true;
            const see = mm.xray || (mm.selected && mm.selected.kind === 'inside');
            const hit = ray.intersectObjects(see ? [...MM.inside, MM.cereb, MM.stem] : [...MM.halves, MM.cereb, MM.stem])[0];
            hover = !hit ? null : {part: hit.object.userData.owner ? MM_BY_ID[hit.object.userData.owner[hit.face.a]] : MM_BY_ID[hit.object.userData.part]};
        }
        canvas.style.cursor = hover ? 'pointer' : 'grab';
    });
    canvas.addEventListener('pointerleave', () => { tip.hidden = true; });
    canvas.addEventListener('pointerdown', e => { downAt = [e.clientX, e.clientY]; });
    canvas.addEventListener('pointerup', e => {
        const click = downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) < 5;
        downAt = null;
        if (!click || !hover) return;
        if (hover.item) openItem(hover.item.id);
        else mmSelect(hover.part, false);
    });
}

function mmFlyTo(p) {
    const dir = p.at.clone().sub(MM.controls.target).normalize();
    if (p.kind === 'inside') dir.set(p.at.x >= 0 ? 1 : -1, 0.35, 0.35).normalize();
    if (p.kind === 'stem') dir.set(0.5, -0.3, -1).normalize();
    MM.fly = {from: MM.camera.position.clone(), to: dir.multiplyScalar(4.4).add(MM.controls.target), t: 0};
}

// Draw while the page is open and visible; stop otherwise
function mmStart() {
    if (mm.running) return;
    mm.running = true;
    const clock = new THREE.Clock(), v = new THREE.Vector3(), toCam = new THREE.Vector3();
    const place = (el, at) => {
        v.copy(at).project(MM.camera);
        el.style.left = `${(v.x + 1) / 2 * MM.stage.clientWidth}px`;
        el.style.top = `${(1 - v.y) / 2 * MM.stage.clientHeight}px`;
        return v.z;
    };
    const frame = () => {
        if (activeTab !== 'mindmap' || document.hidden) { mm.running = false; return; }
        const dt = clock.getDelta();
        if (MM.fly) {
            MM.fly.t = Math.min(1, MM.fly.t + dt * 1.3);
            MM.camera.position.lerpVectors(MM.fly.from, MM.fly.to, 1 - Math.pow(1 - MM.fly.t, 3));
            if (MM.fly.t >= 1) MM.fly = null;
        }
        MM.controls.update();
        MM.renderer.render(MM.scene, MM.camera);
        const see = mm.xray || (mm.selected && mm.selected.kind === 'inside');
        for (const p of MM_PARTS) {
            const z = place(p.labelEl, p.at);
            toCam.copy(MM.camera.position).sub(p.at).normalize();
            const facing = p.at.clone().sub(MM.controls.target).normalize().dot(toCam);
            p.labelEl.classList.toggle('back', p !== mm.selected && (p.kind === 'inside' ? !see : facing < -0.1));
            p.labelEl.classList.toggle('sel', p === mm.selected);
            p.labelEl.style.zIndex = String(Math.round((1 - z) * 1000) + (p === mm.selected ? 1000 : 0));
            p.labelEl.hidden = mm.topics && p !== mm.selected;
        }
        // Front and back only mean something seen from the side: looking at the face, they would sit on the brain
        const view = MM.camera.position.clone().sub(MM.controls.target).normalize();
        for (const c of MM.compass) {
            place(c.el, c.at);
            c.el.hidden = Math.abs(c.at.clone().sub(MM.controls.target).normalize().dot(view)) > 0.75;
        }
        for (const t of MM.topicEls) { place(t.el, t.at); t.el.hidden = !mm.topics; }
        requestAnimationFrame(frame);
    };
    requestAnimationFrame(frame);
}
document.addEventListener('visibilitychange', () => { if (!document.hidden && activeTab === 'mindmap' && mm.built) mmStart(); });

// ---------------------------------------------------------------------
// The side: the parts, or the picked part's items
// ---------------------------------------------------------------------
function mmSelect(p, move) {
    mm.selected = p;
    mm.listQ = '';
    mm.listTag = '';
    document.getElementById('mm-layout').classList.toggle('open', !!p);
    mmPaint();
    mmSide();
    if (p) {
        mmRotate(false);
        if (move) mmFlyTo(p);
        mmLoadList(false);
    }
}

function mmSide() {
    const side = document.getElementById('mm-side');
    if (!side) return;
    const p = mm.selected;
    if (!p) {
        side.innerHTML = `<div class="panel"><div class="panel-body">
            <div class="section-title">Parts of your brain</div>
            <div class="mm-legend">${[...MM_PARTS].sort((a, b) => (b.n || 0) - (a.n || 0)).map(q => `
                <button type="button" data-part="${q.id}"><span class="mm-dot" style="--c:${q.color}"></span>
                <span class="mm-nm">${escapeHtml(q.name)} <span class="muted">· ${escapeHtml((q.present && q.present.length ? q.present : q.cats).join(', '))}</span></span>
                <span class="mm-n">${num(q.n || 0)}</span></button>`).join('')}</div>
            <p class="muted">Every category belongs to the part of the brain that does that kind of work; a category of your own joins the wandering mind. Each bead is one saved item. Click a part to see its items.</p>
        </div></div>`;
        side.querySelectorAll('[data-part]').forEach(b => { b.onclick = () => mmSelect(MM_BY_ID[b.dataset.part], true); });
        return;
    }
    const cats = p.present && p.present.length ? p.present : p.cats;
    side.innerHTML = `<div class="panel mm-part" style="--c:${p.color}">
        <div class="mm-part-head">
            <div class="mm-part-title"><span class="mm-dot"></span><h2>${escapeHtml(p.name)}</h2>
                <button type="button" class="modal-close" id="mm-close" aria-label="Close" title="Close (Esc)">✕</button></div>
            <div class="mm-role">${escapeHtml(p.role)}</div>
            <p class="muted mm-desc">${escapeHtml(p.desc)}</p>
            <div class="mm-facts"><span><b>${num(p.n)}</b> items</span>
                ${mm.data && mm.data.total ? `<span><b>${num(p.n / mm.data.total * 100, 1)}%</b> of ${mm.whose === 'mine' ? 'your library' : 'the household'}</span>` : ''}
                ${cats.map(c => `<button type="button" class="badge cat" data-library="${escapeHtml(c)}" title="Open ${escapeHtml(c)} in the Library">${escapeHtml(c)} ↗</button>`).join('')}</div>
        </div>
        <div class="mm-part-tools">
            <input class="input" id="mm-q" type="search" placeholder="Search in ${escapeHtml(p.name)}…" autocomplete="off" spellcheck="false">
            ${p.tags.map(t => `<button type="button" class="tagchip${t === mm.listTag ? ' on' : ''}" data-filter-tag="${escapeHtml(t)}">#${escapeHtml(t)}</button>`).join('')}
        </div>
        <div class="row-list mm-list" id="mm-list"><div class="empty-state">Loading…</div></div>
        <div class="pager" id="mm-more"></div>
    </div>`;
    document.getElementById('mm-close').onclick = () => mmSelect(null);
    side.querySelectorAll('[data-library]').forEach(b => {
        b.onclick = () => {
            Object.assign(library, {q: '', whose: mm.whose, status: '', category: b.dataset.library, source: '', purpose: '', tag: '', dated: false});
            switchTab('library');
        };
    });
    side.querySelectorAll('[data-filter-tag]').forEach(b => {
        b.onclick = () => {
            mm.listTag = mm.listTag === b.dataset.filterTag ? '' : b.dataset.filterTag;
            side.querySelectorAll('[data-filter-tag]').forEach(x => x.classList.toggle('on', x.dataset.filterTag === mm.listTag));
            mmLoadList(false);
        };
    });
    bindSearch(document.getElementById('mm-q'), (q) => { mm.listQ = q; mmLoadList(false); });
    bindItems(document.getElementById('mm-list'), () => setTimeout(() => mmLoadList(false), 260));
}

async function mmLoadList(more) {
    const p = mm.selected;
    if (!p) return;
    const params = new URLSearchParams({whose: mm.whose, sort: 'new', limit: '40', offset: String(more ? mm.list.length : 0)});
    (p.present && p.present.length ? p.present : p.cats).forEach(c => params.append('category', c));
    if (mm.listQ) params.set('q', mm.listQ);
    if (mm.listTag) params.set('tag', mm.listTag);
    const result = await api('items?' + params);
    if (mm.selected !== p) return; // another part was picked meanwhile
    mm.list = more ? mm.list.concat(result.items) : result.items;
    mm.listTotal = result.total;
    fill('mm-list', mm.list.length ? mm.list.map(it => rowItem(it, {dates: true})).join('')
        : `<div class="empty-state">${mm.listQ || mm.listTag ? 'Nothing here matches.' : 'Nothing saved here yet.'}</div>`);
    pager('mm-more', mm.list.length, mm.listTotal, () => mmLoadList(true));
}
