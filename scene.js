// scene.js - loads the tavern table scene (see docs/table-scene.md): room, the hexagonal table in a theme, props and minis from
// scene/layout.json. Materials are fixed up by name (baked_* unlit, fire/flame additive + slow breathing, glass transmissive), a
// small reflection environment and the room lights are added. A missing asset is skipped with a console warning, never fatal.

import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const V = '1';                                        // bump after regenerating scene/ files so a normal reload fetches them
const url = (p) => new URL(`scene/${p}?v=${V}`, import.meta.url).href;
const THEMES = ['A', 'B', 'C'];
// Item group of a layout entry (the Items panel in main.js hides a group as a whole).
const groupOf = (e) => (/^minis\//.test(e.file) ? 'minis' : /^(tankard|goblet)/.test(e.name) ? 'drinks' : /^candle/.test(e.name) ? 'candles'
  : /^(potion_|vial)/.test(e.name) ? 'potions' : /^coin/.test(e.name) ? 'coins' : 'other');
const NAMES = { A: 'Walnut & green', B: 'Honey oak & burgundy', C: 'Ebony & navy' };

// Tunables. Light intensities are candela (physical units, decay 2): the spot scales with distance^2 so the table gets ~KEY lux.
const KEY = 3.0, FIRE = 1.0, CANDLE = 18, SPELL = 10;
const ENV_INTENSITY = 0.5;                            // the room is dim and warm: the environment only adds reflections
const MAX_POINT = 6;                                  // point lights in total (fire, spell, candles)
const TICK = 1 / 20;                                  // breathing is slow: ask for a redraw 20 times a second, not every frame

// Built-in layout used when scene/layout.json is missing: just the minis on the vault felt.
const DEFAULT = {
  version: 1,
  tableCenter: [0, 0.5, -23.1],
  props: [
    { name: 'warden', file: 'minis/warden.glb', pos: [-4, -2, -21], yaw: 0.4, height: 1.6 },
    { name: 'wizard', file: 'minis/wizard.glb', pos: [4, -2, -24], yaw: -0.4, height: 1.75 },
    { name: 'goblin', file: 'minis/goblin.glb', pos: [0, -2, -16], yaw: 3.14, height: 1.35 },
    { name: 'dragon', file: 'minis/dragon.glb', pos: [0, -2, -32], yaw: 0, height: 3.25 },
  ],
  colliders: { railTop: 0.5, vaultFelt: -2.0, vaultApothem: 25, outerApothem: 30, station: { x: [-9.6, 9.6], z: [-4.6, 6.9] } },
  lights: { chandelier: [0, 38, -20], fire: [-40, 6, -30], candles: [] },
};

export async function loadScene(THREE, scene, renderer, { theme = 'A', room: roomLevel = 'hd', onProgress } = {}) {
  const loader = new GLTFLoader();
  const aniso = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  const coarse = matchMedia('(pointer: coarse)').matches;
  let done = 0, total = 1;
  const tick = () => onProgress?.(Math.min(1, ++done / total));

  // ---------- breathing: slow sine mixes (periods 5-15 s), shared state for lights, flame materials and flame meshes ----------
  const rnd = (a, b) => a + Math.random() * (b - a);
  const breath = () => ({ p1: rnd(5, 15), p2: rnd(5, 15), ph: rnd(0, 6.28) });
  const wave = (t, b) => 0.65 * Math.sin(t * 6.2832 / b.p1 + b.ph) + 0.35 * Math.sin(t * 6.2832 / b.p2 + b.ph * 1.7);
  const lights = [], mats = [], flames = [];          // {light, base, amp, ...breath}, {mat, base, ...}, {mesh, s0, p0, off, ...}
  let T = 0, acc = 0;

  // ---------- materials by name ----------
  const conv = new Map();                             // old material -> new one, so clones keep sharing
  function convert(m) {
    if (conv.has(m)) return conv.get(m);
    const n = m.name || '';
    let out = m;
    if (n.startsWith('baked_')) {                     // lighting is baked into the texture: draw it unlit
      out = new THREE.MeshBasicMaterial({ map: m.map, color: m.color, side: m.side, transparent: m.transparent, opacity: m.opacity, alphaTest: m.alphaTest });
    } else if (/^(fire|flame)/i.test(n)) {            // emissive glow, additive
      // The soft-edged picture may be the emissive map (fire) or the colour map (candle flame); without it the tongues fill solid.
      // The room fire's layers overlap, so it is drawn fainter: at full strength they add up to flat white.
      const lit = m.emissive && m.emissive.getHex() !== 0, room = /^fire/i.test(n), op = room ? 0.45 : 0.92;
      out = new THREE.MeshBasicMaterial({ map: m.map ?? m.emissiveMap, color: lit ? m.emissive : m.color, side: m.side, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, opacity: op });
      mats.push({ mat: out, base: op, ...breath() });
    } else if (/^glass/i.test(n)) {
      out = new THREE.MeshPhysicalMaterial({ color: m.color, transmission: 0.9, roughness: 0.05, metalness: 0, thickness: 0.3, ior: 1.5, side: m.side });
    }
    out.name = n;
    for (const v of Object.values(out)) if (v?.isTexture) v.anisotropy = aniso;
    conv.set(m, out);
    return out;
  }
  const isFlame = (o) => /flame/i.test(o.name) || [o.material].flat().some((m) => /^flame/i.test(m?.name || ''));

  // ---------- files: each loaded once, materials fixed, shadow flags set; props are cloned from the cached root ----------
  const files = new Map();                            // path -> promise of root | null (a failed load is dropped, so a later call retries)
  function glb(path) {
    if (!files.has(path)) files.set(path, loader.loadAsync(url(path)).then((g) => {
      const room = path.startsWith('room');
      g.scene.traverse((o) => {
        if (!o.isMesh) return;
        o.material = Array.isArray(o.material) ? o.material.map(convert) : convert(o.material);
        const glow = [o.material].flat().some((m) => m.blending === THREE.AdditiveBlending);
        o.castShadow = !room && !glow; o.receiveShadow = !room && !glow;
      });
      return g.scene;
    }).catch((e) => { console.warn(`scene: ${path} not loaded (${e?.message || e})`); files.delete(path); return null; }).finally(tick));
    return files.get(path);
  }

  // ---------- layout ----------
  const fetched = await fetch(url('layout.json')).then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status)))).catch((e) => { console.warn(`scene: layout.json not loaded (${e?.message || e}), using the built-in one`); return null; });
  const layout = { ...DEFAULT, ...fetched, colliders: { ...DEFAULT.colliders, ...fetched?.colliders }, lights: { ...DEFAULT.lights, ...fetched?.lights } };
  if (!Array.isArray(layout.props)) layout.props = [];
  if (!Array.isArray(layout.holders)) layout.holders = [];                  // cup holders in the rail: { pos: [x, seatY, z], r }
  const distinct = [...new Set(layout.props.map((p) => p.file))];
  total = 3 + distinct.length;                      // layout, room, first table, each prop file
  tick();

  // ---------- environment: a dark warm box with a few bright panels, prefiltered, for reflections (metal, glass, dice) ----------
  const env = new THREE.Scene();
  env.add(new THREE.Mesh(new THREE.BoxGeometry(100, 60, 100), new THREE.MeshBasicMaterial({ color: 0x24160c, side: THREE.BackSide })));
  const panel = (w, h, rgb, x, y, z) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color().setRGB(...rgb), side: THREE.DoubleSide }));
    m.position.set(x, y, z); m.lookAt(0, 0, 0); env.add(m);
  };
  panel(30, 20, [4, 3, 1.8], 0, 28, 0);               // chandelier glow overhead
  panel(14, 22, [3.2, 1.5, 0.5], -40, 8, -10);        // fireplace side
  panel(14, 10, [1.2, 1.5, 2.4], 40, 10, 20);         // cool window
  panel(10, 8, [2.4, 1.9, 1.1], 0, 5, 40);            // candle-lit wall behind the camera
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(env, 0.04).texture;
  scene.environmentIntensity = ENV_INTENSITY;
  pmrem.dispose();
  env.traverse((o) => { o.geometry?.dispose(); o.material?.dispose(); });

  // ---------- lights ----------
  const tc = new THREE.Vector3(...layout.tableCenter);
  const spot = new THREE.SpotLight(0xffd7a0, 0, 0, 0.8, 0.5, 2);       // chandelier: warm key light with the shadows
  spot.position.set(...layout.lights.chandelier);
  spot.target.position.copy(tc);
  spot.intensity = KEY * spot.position.distanceToSquared(tc);
  spot.castShadow = true;
  spot.shadow.mapSize.set(coarse ? 1024 : 2048, coarse ? 1024 : 2048);
  Object.assign(spot.shadow.camera, { near: 5, far: 110 });
  spot.shadow.bias = -0.0004; spot.shadow.normalBias = 0.06;
  scene.add(spot, spot.target);
  scene.add(new THREE.HemisphereLight(0x8a9cc0, 0x2a1a10, 0.35));      // dim cool fill

  let points = 0;
  function addPoint(parent, pos, color, intensity, distance, amp) {    // small flickering point light, no shadow
    if (points >= MAX_POINT) return null;
    points++;
    const l = new THREE.PointLight(color, intensity, distance, 2);
    l.position.copy(pos); parent.add(l);
    lights.push({ light: l, base: intensity, amp, ...breath() });
    return l;
  }
  const fireLight = addPoint(scene, new THREE.Vector3(...layout.lights.fire), 0xff8a3c, FIRE * new THREE.Vector3(...layout.lights.fire).distanceToSquared(tc), 0, 0.05);

  // ---------- room: HD (room.glb), Lite (room_lite.glb: fewer small things, smaller textures; HD when missing) or off ----------
  const ROOMS = { hd: 'room.glb', lite: 'room_lite.glb' };
  let roomObj = null, roomNow = 'off', roomReq = 0;                 // roomReq: newest request; an older one finishing later changes nothing
  async function setRoom(level) {
    const my = ++roomReq;
    let obj = null, got = 'off';
    if (ROOMS[level]) {
      obj = await glb(ROOMS[level]); got = level;
      if (my !== roomReq) return roomNow;
      if (!obj && level === 'lite') { obj = await glb(ROOMS.hd); got = 'hd'; if (my !== roomReq) return roomNow; }
      if (!obj) got = 'off';
    }
    if (roomObj) scene.remove(roomObj);
    roomObj = obj; roomNow = got;
    if (obj) scene.add(obj);
    if (fireLight) fireLight.visible = !!obj;                       // the fireplace light belongs to the room
    return got;
  }

  // ---------- table (theme) ----------
  let table = null, current = null, themeReq = 0;
  async function setTheme(t) {
    if (!THEMES.includes(t)) return current;
    const my = ++themeReq;
    const root = await glb(`table_${t}.glb`);                // cached by glb()
    if (!root || my !== themeReq) return current;            // failed, or a newer request started: keep what is shown
    if (table) scene.remove(table);
    table = root; current = t;
    scene.add(root);
    return current;
  }

  // ---------- load everything in parallel, then place ----------
  if (!ROOMS[roomLevel]) tick();                                     // no room file to count in the progress
  const [, , ...roots] = await Promise.all([setRoom(roomLevel), setTheme(theme), ...distinct.map(glb)]);
  const byFile = new Map(distinct.map((f, i) => [f, roots[i]]));

  const props = [];
  for (const e of layout.props) {
    const src = byFile.get(e.file);
    if (!src) { console.warn(`scene: prop ${e.name} skipped (${e.file} missing)`); continue; }
    const object = new THREE.Group(), inner = src.clone(true);
    object.name = e.name; object.add(inner);
    // Lights exported inside a model (glTF KHR_lights_punctual, e.g. the wizard's Firelight) are dropped:
    // scene.js places its own lights so the point-light budget and intensities stay in one place.
    const gl = []; inner.traverse((o) => { if (o.isLight) gl.push(o); }); for (const l of gl) l.removeFromParent();
    const box = new THREE.Box3().setFromObject(inner);
    if (e.height) { inner.scale.setScalar(e.height / (box.max.y - box.min.y)); box.setFromObject(inner); }
    // Physics shape: the layout's, else fitted to the bounding box (cylinder for round things, box when width/depth > 1.6).
    const sx = box.max.x - box.min.x, sy = box.max.y - box.min.y, sz = box.max.z - box.min.z, ratio = Math.max(sx, sz) / Math.max(1e-6, Math.min(sx, sz));
    const shape = e.shape ?? (ratio > 1.6 ? { type: 'box', x: sx, y: sy, z: sz } : { type: 'cylinder', r: Math.max(sx, sz) / 2 * 0.9, h: sy });
    object.position.set(...e.pos); object.rotation.y = e.yaw || 0;
    scene.add(object); object.updateMatrixWorld(true);

    const entry = { name: e.name, object, shape, group: groupOf(e) };
    inner.traverse((o) => {                           // per-clone flame scale breathing (scales about the flame's base)
      if (!o.isMesh || !isFlame(o)) return;
      o.geometry.computeBoundingBox();
      const b = o.geometry.boundingBox, bottom = new THREE.Vector3((b.min.x + b.max.x) / 2, b.min.y, (b.min.z + b.max.z) / 2).multiply(o.scale);
      flames.push({ mesh: o, s0: o.scale.clone(), p0: o.position.clone(), off: bottom.applyQuaternion(o.quaternion), ...breath() });
    });
    if (/candle/i.test(e.name)) {                     // warm light at the flame; a child, so it follows the dragged candle
      let fm = null; inner.traverse((o) => { if (o.isMesh && isFlame(o)) fm ??= o; });
      const wb = new THREE.Box3().setFromObject(fm ?? inner);
      const p = object.worldToLocal(new THREE.Vector3((wb.min.x + wb.max.x) / 2, wb.max.y, (wb.min.z + wb.max.z) / 2));
      entry.light = addPoint(object, p, 0xffb060, CANDLE, 14, 0.05) ?? undefined;
    }
    let spell = null;                                 // the wizard's fireball
    inner.traverse((o) => { if (o.isMesh && !spell && (/spell|solar heart/i.test(o.name) || [o.material].flat().some((m) => /spell|solar heart/i.test(m?.name || '')))) spell = o; });
    if (spell && /wizard/i.test(e.name)) {
      const c = new THREE.Box3().setFromObject(spell).getCenter(new THREE.Vector3());
      entry.light = addPoint(object, object.worldToLocal(c), 0xff7a30, SPELL, 10, 0.08) ?? undefined;
    }
    props.push(entry);
  }

  // ---------- per-frame breathing; true when something visible changed (about TICK s apart) ----------
  // Breathing is off: it was too slight to see and kept an idle table redrawing 20 times a second. The flames stay still.
  const BREATHE = false;
  function update(dt) {
    if (!BREATHE) return false;
    T += dt;
    for (const l of lights) l.light.intensity = l.base * (1 + l.amp * wave(T, l));
    for (const m of mats) m.mat.opacity = m.base * (1 + 0.04 * wave(T, m));
    for (const f of flames) {
      const s = 1 + 0.04 * wave(T, f);
      f.mesh.scale.copy(f.s0).multiplyScalar(s);
      f.mesh.position.copy(f.p0).addScaledVector(f.off, 1 - s);
    }
    acc += dt;
    if (acc < TICK) return false;
    acc = 0;
    return lights.length + mats.length + flames.length > 0;
  }

  return {
    layout,
    get theme() { return current; },
    themes: THEMES,
    themeName: (t) => NAMES[t] ?? t,
    setTheme,
    setRoom,
    get room() { return roomNow; },
    props,
    holders: layout.holders,
    update,
    setShadows(on) { spot.castShadow = !!on; },
  };
}
