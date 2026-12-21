// main.js - 3D dice throw demo (d4 to d20, d100 pair, d100 ball; one die or a handful of up to 10): three.js draws,
// physics.js (cannon-es) simulates. Forced results use "simulate, then turn": a hidden run finds the face that lands up
// on every die, each mesh is turned (by a symmetry of its hull) so its wanted face takes that place, then the SAME throw
// is replayed visibly. The physics shapes are symmetric, so the turns never change the trajectories.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import * as CANNON from 'cannon-es';
import { loadScene } from './scene.js';
import { makeProps } from './props.js';
import { makeRig } from './camera.js';
import { DT, HALF_Z, setArena, MAX_STEPS, mulberry32, faceUp, makeSim, launch, stepOnce, runHeadless, makeHand, handBox, stepHand, symmetryFor, symsFor, arc, rot } from './physics.js';

const $ = (id) => document.getElementById(id);
const canvas = $('c'), elResult = $('result'), elParts = $('parts'), elStatus = $('status');
const elHud = $('hud'), btnLift = $('lifttoggle'), btnThrow = $('throw'), selTarget = $('target'), btnQuality = $('quality'), btnTex = $('texq'), selDie = $('dieSel');
const elStats = $('stats'), btnStats = $('statstoggle'), elLand = $('landOn'), btnServer = $('server');
const btnTheme = $('theme'), btnTable = $('tableview'), btnArea = $('area'), btnItems = $('items'), elItems = $('itemsPanel'), btnReset = $('itemsReset'), btnUi = $('uitoggle');
const elTray = $('tray'), elRows = $('rows'), elCount = $('trCount'), btnClear = $('clear'), btnTray = $('trayBtn'), selStat = $('stDie');
const btnRoll = $('rollBtn'), btnView = $('viewBtn'), btnSet = $('setBtn'), btnInfo = $('infoBtn'), elTrayN = $('trayN');
const DEBUG = new URLSearchParams(location.search).has('debug');   // ?debug shows the fps readout
elHud.hidden = !DEBUG; if (!DEBUG) elHud.style.display = 'none';
const elCrit = $('crit'), elTop = $('top'), elSrv = $('srv'), btnTotal = $('totalBtn'), elTotal = $('totalNum'), elCap = $('cap'), elWrap = $('partsWrap');

// The tray (felt pocket in the table, centre = world origin, felt top y = 0) has physics walls at x = +-TRAY_HX, z = +-HALF_Z.
// The dice wait in the holder row in front of it: 10 equal slots (x/z/floor from docs/table-scene.md), filled left to right.
const TRAY_HX = 4.5, WALL_H = 0.5, WALL_T = 0.4;   // WALL_*: rim of the fallback table only
const SLOT_X = Array.from({ length: 10 }, (_, i) => -7.875 + i * 1.75), SLOT_Z = 4.65, SLOT_Y = 0.2, SLOT_W = 1.6;
const STATION = { x: 9.6, z0: -4.6, z1: 6.9, y: 0.5 };   // wood block around tray + holder (clicking it in table view goes to the tray)
// Big table: the vault felt (hexagon, apothem 25, one flat side at +z) and the station block that stands on it (docs/table-scene.md).
const HEX = { cx: 0, cy: -2.0, cz: -23.1, ap: 25 }, RAIL_Y = 0.5, STN = { x: 9.6, z0: -4.6, z1: 1.9, top: 12 };
const BIG_X = 8, BIG_Z = -6;        // Big throws start on the player side, just beyond the station: x within +-BIG_X, z = BIG_Z
const THEMES = { A: 'Walnut', B: 'Oak', C: 'Ebony' };
const HAND_Y = 2.4;                 // height of the hand box centre while held
const UP = new THREE.Vector3(0, 1, 0);
// Models: scale = visual size (model and physics together) so the set looks even; all polyhedra smaller, the ball a bit
// larger. file = dice/models/<file>.glb/.faces.json (default: the key). faces.json "physics": "sphere" = ball (sphere shape, no hull).
// lift = size when lifted (default LIFT_SCALE). Add a die: entry here + its files + a KINDS entry.
const DICE = { d4: { scale: 0.92 }, d6: { scale: 0.88 }, d8: { scale: 0.8 }, d10: { scale: 0.76 }, d10t: { scale: 0.76 },
               d12: { scale: 0.8 }, d20: { scale: 0.84 }, ball: { scale: 1.1, label: 'd100 ball', lift: 1.8, file: 'd100' } };
// Handful kinds (tray, picker and tally order): the models one entry throws (d100 = tens die 00-90 + d10) and its values 1..sides.
const KINDS = { d4: { dice: ['d4'], sides: 4 }, d6: { dice: ['d6'], sides: 6 }, d8: { dice: ['d8'], sides: 8 }, d10: { dice: ['d10'], sides: 10 },
                d12: { dice: ['d12'], sides: 12 }, d20: { dice: ['d20'], sides: 20 }, d100: { dice: ['d10t', 'd10'], sides: 100, label: 'd100 pair' },
                ball: { dice: ['ball'], sides: 100, label: DICE.ball.label } };
const MAX_DICE = 10;                // the d100 pair counts 2
const kLabel = (k) => KINDS[k].label ?? k;
const MODEL_V = '6';   // bump after every Blender re-export so a normal reload fetches the new model, not the cached copy
const LEAN = 25 * Math.PI / 180;  // vertex dice (d4) in the lift: top corner leans toward the camera

// ---------- renderer, scene, light ----------
let renderer;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
} catch (err) {
  elResult.textContent = 'WebGL is not available here.';
  throw err;
}
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFShadowMap;

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(38, 1, 0.5, 450);      // far: the outdoor backdrop (radius 230) seen from across the room

scene.add(new THREE.HemisphereLight(0xfff4e0, 0x1b2a20, 0.25));             // soft fill (scene.js adds the room lights)
const sun = new THREE.DirectionalLight(0xfff0d8, 2.6);                       // key light for the dice shadows, upper left
sun.position.set(-4, 8, 4); sun.target.position.set(0, 0, 1);
sun.castShadow = true;
const coarse = matchMedia('(pointer: coarse)').matches;
sun.shadow.mapSize.set(coarse ? 1024 : 2048, coarse ? 1024 : 2048);
Object.assign(sun.shadow.camera, { left: -7, right: 7, top: 7, bottom: -7, near: 1, far: 30 });   // tray + holder only (Big table: see setSun)
sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.02;
scene.add(sun, sun.target);

// ---------- table scene (scene.js): tavern room, hexagonal table with the tray pocket, props and miniatures ----------
let theme = 'A';
try { const t = localStorage.getItem('vtt-dice.theme'); if (THEMES[t]) theme = t; } catch { /* no storage: keep the default */ }
// Room level: HD (full tavern), Lite (fewer small things, smaller textures) or Off (the table alone). Phones start on Lite.
const ROOM_NAMES = { hd: 'HD', lite: 'Lite', off: 'Table only' };
let roomLevel = matchMedia('(pointer: coarse)').matches && Math.min(screen.width, screen.height) < 700 ? 'lite' : 'hd';
try { const r = localStorage.getItem('vtt-dice.room'); if (ROOM_NAMES[r]) roomLevel = r; } catch { /* default */ }
elResult.className = 'busy'; elResult.textContent = 'Loading table...';
let sceneInfo, props, fallback = false;
try {
  sceneInfo = await loadScene(THREE, scene, renderer, { theme, room: roomLevel });
  props = makeProps(THREE, CANNON, scene, camera, sceneInfo);
} catch (err) {                                            // no table assets: a plain felt tray + holder shelf, no decorations
  console.error('[table] scene failed, using the plain table', err);
  fallback = true; buildFallbackTable();
  sceneInfo = { layout: null, theme, themes: [theme], props: [], setTheme() {}, setShadows() {}, update: () => false };
  props = { pick: () => -1, dragStart() {}, dragMove() {}, dragEnd() {}, step: () => false, reset() {}, setGroup() {}, setSpin() {}, groups: {} };
}
const rig = makeRig(camera, { tableTarget: new THREE.Vector3(0, -1, -23.1), onLeaveTray: () => dropLift(), instant: () => reduceMq.matches });   // reduced motion: glides finish at once

// Fallback table: felt tray with a low wooden rim, a wooden shelf in front with the 10 holder slots, and the big hexagon felt
// (flat, y -2.0) with its rail behind them, so the Big table works without the Blender assets.
function buildFallbackTable() {
  scene.background = new THREE.Color(0x0d130f);
  const c = document.createElement('canvas'); c.width = c.height = 256;   // tiny noise texture, purely cosmetic
  const g = c.getContext('2d'), img = g.createImageData(256, 256);
  for (let i = 0; i < img.data.length; i += 4) { const v = 190 + Math.random() * 65; img.data.set([v, v, v, 255], i); }
  g.putImageData(img, 0, 0);
  const tex = new THREE.CanvasTexture(c); tex.wrapS = tex.wrapT = THREE.RepeatWrapping; tex.repeat.set(12, 12); tex.colorSpace = THREE.SRGBColorSpace;
  const felt = new THREE.MeshStandardMaterial({ color: 0x226a45, map: tex, roughness: 1 }), wood = new THREE.MeshStandardMaterial({ color: 0x4a3020, roughness: 0.7 });
  const ox = TRAY_HX + WALL_T, oz = HALF_Z + WALL_T, grp = new THREE.Group();
  const plane = new THREE.Mesh(new THREE.PlaneGeometry(ox * 2, oz * 2), felt); plane.rotation.x = -Math.PI / 2; plane.receiveShadow = true; grp.add(plane);
  const box = (sx, sy, sz, px, py, pz) => { const m = new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), wood); m.position.set(px, py, pz); m.castShadow = m.receiveShadow = true; grp.add(m); };
  box(ox * 2, WALL_H, WALL_T, 0, WALL_H / 2, HALF_Z + WALL_T / 2); box(ox * 2, WALL_H, WALL_T, 0, WALL_H / 2, -HALF_Z - WALL_T / 2);
  box(WALL_T, WALL_H, HALF_Z * 2, TRAY_HX + WALL_T / 2, WALL_H / 2, 0); box(WALL_T, WALL_H, HALF_Z * 2, -TRAY_HX - WALL_T / 2, WALL_H / 2, 0);
  box(STATION.x * 2, 1.98, STATION.z1 - STATION.z0, 0, -1.01, (STATION.z0 + STATION.z1) / 2);   // deck under tray + holder (top just below the felt)
  box(STATION.x * 2, SLOT_Y, SLOT_W + 0.8, 0, SLOT_Y / 2, SLOT_Z);       // shelf: top at the slot floor height
  const slot = new THREE.MeshStandardMaterial({ color: 0x143a28, roughness: 1 });
  for (const x of SLOT_X) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(SLOT_W - 0.1, SLOT_W - 0.1), slot);
    m.rotation.x = -Math.PI / 2; m.position.set(x, SLOT_Y + 0.005, SLOT_Z); m.receiveShadow = true; grp.add(m);
  }
  // Big felt: hexagon prism (cylinder with 6 sides has a corner on +z: turn it 30 deg so a flat side faces +z), top at y -2.0.
  const R = HEX.ap / Math.cos(Math.PI / 6), t2 = tex.clone(); t2.repeat.set(60, 60); t2.needsUpdate = true;
  const hex = new THREE.Mesh(new THREE.CylinderGeometry(R, R, 0.2, 6), felt.clone());
  hex.material.map = t2; hex.rotation.y = Math.PI / 6; hex.position.set(HEX.cx, HEX.cy - 0.1, HEX.cz); hex.receiveShadow = true; grp.add(hex);
  // Rail: 5 wide ring between apothem 25 and 30, top at RAIL_Y; the front side is the station, so only its two ends are built.
  const rb = (len, w, px, pz, yaw) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(len, RAIL_Y - HEX.cy, w), wood);
    m.position.set(px, (RAIL_Y + HEX.cy) / 2, pz); m.rotation.y = yaw; m.castShadow = m.receiveShadow = true; grp.add(m);
  };
  const half = 30 * Math.tan(Math.PI / 6);                             // half of the outer side length
  for (let k = 1; k < 6; k++) { const a = k * Math.PI / 3; rb(half * 2, 5, HEX.cx + Math.sin(a) * 27.5, HEX.cz + Math.cos(a) * 27.5, a); }
  for (const s of [-1, 1]) rb(half - STATION.x, 5, s * (STATION.x + half) / 2, HEX.cz + 30 - 2.5, 0);
  scene.add(grp);
}

// ---------- arena: where the dice roll ----------
// Small = the side tray (fixed walls); Big = the vault felt of the whole table (hexagon, station block in front, props as
// obstacles). Everything that depends on the size of the throwing area goes through the current `arena`: the camera fit, throw
// starts, hand box bounds, hit tests, lift focus, fake shadow height, the sun's shadow box and the physics arena.
// { name, big, floorY (felt top), centre (look-at point + lift focus), fitPts (what the tray pose must show), d0/dStep/dMax (camera
//   distance search), holderZ (z beyond which a die sits in the holder), zn (Throw button start z), vk (throw speed
//   factor), inside(x, z, m) = over the throwing area, m inside its edge (negative = outside); clamp(x, z, m, props) -> [x, z],
//   the nearest point m inside (Big: also out of the station block, and out of the props when asked); spot(r) -> a random
//   [x, z] for the bench's hand throws; phys() -> arena description for physics.js (Big: the props as they are now) }
const clampTo = (v, m) => Math.max(-m, Math.min(m, v));
const HEX_N = Array.from({ length: 6 }, (_, k) => [Math.sin(k * Math.PI / 3), Math.cos(k * Math.PI / 3)]);   // outward side normals (x, z), side 0 faces +z
const hexIn = (x, z, m) => HEX_N.every(([nx, nz]) => (x - HEX.cx) * nx + (z - HEX.cz) * nz <= HEX.ap - m);
function hexClamp(x, z, m) {                   // push back over each side it crosses (a few passes: corners)
  for (let k = 0; k < 3; k++) for (const [nx, nz] of HEX_N) {
    const d = (x - HEX.cx) * nx + (z - HEX.cz) * nz - (HEX.ap - m);
    if (d > 0) { x -= d * nx; z -= d * nz; }
  }
  return [x, z];
}
function outStation(x, z, m) {                 // out of the station block over the felt, through the nearest side (left, right or back)
  if (Math.abs(x) >= STN.x + m || z <= STN.z0 - m) return [x, z];
  return STN.x + m - Math.abs(x) < z - (STN.z0 - m) ? [(x < 0 ? -1 : 1) * (STN.x + m), z] : [x, STN.z0 - m];
}
const _w = new THREE.Vector3();
function propObstacles() {                     // props standing on the felt now: shape centre, yaw = object.rotation.y
  const out = [];
  for (const { object: o, shape: s } of sceneInfo.props) {
    if (!s || !o.visible) continue;            // hidden items (Items panel) are not obstacles
    o.updateWorldMatrix(true, false); o.getWorldPosition(_w);
    if (!hexIn(_w.x, _w.z, -2)) continue;      // on the rail or beyond: not in the dice world
    const yaw = o.rotation.y;
    out.push(s.type === 'box' ? { type: 'box', pos: [_w.x, _w.y + s.y / 2, _w.z], half: [s.x / 2, s.y / 2, s.z / 2], yaw }
                              : { type: 'cylinder', pos: [_w.x, _w.y + s.h / 2, _w.z], r: s.r, h: s.h, yaw });
  }
  return out;
}
function outProps(x, z, m) {                   // push a die start out of every prop (cylinder: radially, box: through its nearest side)
  for (const o of propObstacles()) {
    const dx = x - o.pos[0], dz = z - o.pos[2];
    if (o.type === 'cylinder') {
      const d = Math.hypot(dx, dz), R = o.r + m;
      if (d < R) { const k = d > 1e-6 ? R / d : 0; x = o.pos[0] + (d > 1e-6 ? dx * k : R); z = o.pos[2] + dz * k; }
    } else {
      const c = Math.cos(o.yaw), s = Math.sin(o.yaw), lx = dx * c - dz * s, lz = dx * s + dz * c, hx = o.half[0] + m, hz = o.half[2] + m;
      if (Math.abs(lx) >= hx || Math.abs(lz) >= hz) continue;
      const [px, pz] = hx - Math.abs(lx) < hz - Math.abs(lz) ? [(lx < 0 ? -hx : hx), lz] : [lx, (lz < 0 ? -hz : hz)];
      x = o.pos[0] + px * c + pz * s; z = o.pos[2] - px * s + pz * c;
    }
  }
  return [x, z];
}
function makeArena(big) {
  const pts = (list) => list.map(([x, y, z]) => new THREE.Vector3(x, y, z));
  if (!big) {
    const hx = TRAY_HX, hz = HALF_Z, fit = [];
    for (const [x0, x1, z0, z1, y0, y1] of [[-hx, hx, -hz, hz, 0, 0.5], [-8.8, 8.8, 3.8, 5.5, 0.2, 1.2]])   // tray box + the holder row
      for (const x of [x0, x1]) for (const z of [z0, z1]) for (const y of [y0, y1]) fit.push([x, y, z]);
    return { name: 'small', big, floorY: 0, centre: new THREE.Vector3(0, 0, 0), fitPts: pts(fit), d0: 5, dStep: 0.2, dMax: 90,
             holderZ: hz, zn: hz - 0.6, vk: 1, flick: 10, box: 25, throwCap: 25,
             inside: (x, z, m) => Math.abs(x) <= hx - m && Math.abs(z) <= hz - m,
             clamp: (x, z, m) => [clampTo(x, Math.max(hx - m, 0)), clampTo(z, Math.max(hz - m, 0))],
             spot: (r) => [(r() - 0.5) * hx, (r() - 0.5) * hz],
             phys: () => ({ kind: 'tray', hx, hz }) };
  }
  const R = HEX.ap / Math.cos(Math.PI / 6), fit = [];
  for (let k = 0; k < 6; k++) fit.push([HEX.cx + R * Math.sin(Math.PI / 6 + k * Math.PI / 3), HEX.cy, HEX.cz + R * Math.cos(Math.PI / 6 + k * Math.PI / 3)]);   // felt corners
  // Lower view than the tray (about 50 deg) and capped under the room's ceiling (y 84.5): a narrow free area would otherwise put
  // the camera above the ceiling; then the far corners may be cut, which WASD / zoom reach.
  return { name: 'big', big, floorY: HEX.cy, centre: new THREE.Vector3(HEX.cx, HEX.cy, HEX.cz), fitPts: pts(fit), d0: 20, dStep: 0.5, dMax: 260,
           dir: new THREE.Vector3(0, 0.77, 0.64).normalize(), yCap: 74,
           holderZ: STN.z1, zn: BIG_Z, vk: 3.6, flick: 25, box: 60, throwCap: 33,   // Big: harder launch; the hand box keeps up with the pointer; release caps tuned by hand
           inside: (x, z, m) => hexIn(x, z, m) && !(Math.abs(x) < STN.x + m && z > STN.z0 - m),
           clamp(x, z, m, props = false) {
             let p = hexClamp(x, z, m);
             p = hexClamp(...outStation(p[0], p[1], m), m);
             return props ? hexClamp(...outProps(p[0], p[1], m), m) : p;
           },
           spot: (r) => [(r() - 0.5) * 2 * BIG_X, BIG_Z - 4 + (r() - 0.5) * 8],
           phys: () => ({ kind: 'hex', cx: HEX.cx, cy: HEX.cy, cz: HEX.cz, apothem: HEX.ap, obstacles: [
             { type: 'box', pos: [0, (HEX.cy + STN.top) / 2, (STN.z0 + STN.z1) / 2], half: [STN.x, (STN.top - HEX.cy) / 2, (STN.z1 - STN.z0) / 2], yaw: 0 }, ...propObstacles()] }) };
}
const ARENAS = { small: makeArena(false), big: makeArena(true) };
let arena = ARENAS.small;
// The sun's shadow box must cover the throwing area: tray + holder (+-7) or the whole big felt (+-28, light moved back along the same direction).
function setSun() {
  const c = sun.shadow.camera;
  if (arena.big) {
    sun.target.position.copy(arena.centre); sun.position.set(arena.centre.x - 12, arena.centre.y + 24, arena.centre.z + 9);
    Object.assign(c, { left: -28, right: 28, top: 28, bottom: -28, near: 1, far: 100 });
  } else {
    sun.target.position.set(0, 0, 1); sun.position.set(-4, 8, 4);
    Object.assign(c, { left: -7, right: 7, top: 7, bottom: -7, near: 1, far: 30 });
  }
  c.updateProjectionMatrix();
}

// Cheap fake shadow (one per die) shown when real shadows are off (weak phones).
const blobTex = (() => {
  const c = document.createElement('canvas'); c.width = c.height = 64;
  const g = c.getContext('2d'), r = g.createRadialGradient(32, 32, 2, 32, 32, 32);
  r.addColorStop(0, 'rgba(0,0,0,0.8)'); r.addColorStop(1, 'rgba(0,0,0,0)');
  g.fillStyle = r; g.fillRect(0, 0, 64, 64); return new THREE.CanvasTexture(c);
})();
const blobGeo = new THREE.PlaneGeometry(1.1, 1.1);

// ---------- camera: the tray pose looks down at an angle and fits the tray + holder between the UI bars ----------
const camDir = new THREE.Vector3(0, 0.84, 0.54).normalize();   // tray view direction; the rig (camera.js) owns the real camera
const tc = new THREE.PerspectiveCamera(), tmpF = new THREE.Vector3();
let dirty = true;
let view = { l: 16, r: 16, t: 0, b: 0 };  // free screen area (px) for the lifted row: 16 px side margins, between the top area and the dock

// The table is fitted between the top area and the dock (+ the 40 px the THROW medallion stands above it); drawers float over
// the table and never move the camera.
const MEDAL = 40;
function fitCamera() {
  const W = innerWidth, H = innerHeight;
  const off = document.body.classList.contains('ui-off');   // Hide UI: no dock, the whole window is free
  const top = off ? 0 : $('top').getBoundingClientRect().bottom, bot = off ? 0 : H - $('dock').getBoundingClientRect().top + MEDAL;
  camera.aspect = W / H;
  camera.setViewOffset(W, H, 0, -(top - bot) / 2, W, H);                 // centre the table in the band between top area and dock
  const yMax = 1 - 2 * (top + 2) / H, yMin = -1 + 2 * (bot + 2) / H, xMax = 0.99, xMin = -0.99;
  view = { l: 16, r: W - 16, t: top + 4, b: H - bot - 4 };
  // Tray pose: on a scratch camera (same projection and view offset), so the real camera stays wherever the rig has it.
  tc.copy(camera);
  const A = arena;                                          // the pose shows the whole throwing area (tray + holder, or the big felt)
  const dir = A.dir ?? camDir, dMax = A.yCap ? Math.min(A.dMax, (A.yCap - A.centre.y) / dir.y) : A.dMax;
  for (let dist = A.d0; dist <= dMax; dist = Math.min(dist + A.dStep, dMax + 1)) {   // smallest distance where every fit point is on screen
    tc.position.copy(dir).multiplyScalar(Math.min(dist, dMax)).add(A.centre);
    tc.lookAt(A.centre); tc.updateMatrixWorld();
    if (A.fitPts.every((p) => { const q = tmpF.copy(p).project(tc); return q.x > xMin && q.x < xMax && q.y < yMax && q.y > yMin; })) break;
  }
  rig.setTrayPose(tc.position.clone(), A.centre.clone());
  camera.updateMatrixWorld();
  if (lift && lift.phase === 'held') applyLift(1);          // keep a lifted row glued to the new view
  dirty = true;
}
// Drawer row buttons show "label  value" (value in gold at the right); the label alone when value is omitted.
function row(btn, label, value) {
  const part = (cls, text) => Object.assign(document.createElement('span'), { className: cls, textContent: text });
  btn.replaceChildren(part('rl', label), ...(value === undefined ? [] : [part('rv', value)]));
}
let dprCap = 2;
function resize() {
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, dprCap));
  renderer.setSize(innerWidth, innerHeight, false);
  fitCamera();
}
addEventListener('resize', resize);

// ---------- quality toggle (shadows + pixel ratio) ----------
let shadowsOn = true;
function setQuality(on) {
  shadowsOn = on;
  renderer.shadowMap.enabled = on; sun.castShadow = on; sceneInfo.setShadows?.(on); for (const d of hand) d.blob.visible = !on;
  dprCap = on ? 2 : 1;
  scene.traverse((o) => { if (o.material) o.material.needsUpdate = true; });
  row(btnQuality, 'Shadows', on ? 'On' : 'Off'); btnQuality.setAttribute('aria-pressed', String(on));
  resize();
}
btnQuality.addEventListener('click', () => setQuality(!shadowsOn));
const btnRoom = $('roomLvl'), showRoom = () => row(btnRoom, 'Room', ROOM_NAMES[sceneInfo.room ?? roomLevel] ?? 'HD');
btnRoom.addEventListener('click', async () => {
  const k = Object.keys(ROOM_NAMES), next = k[(k.indexOf(roomLevel) + 1) % k.length];
  btnRoom.disabled = true;
  try { await sceneInfo.setRoom?.(next); roomLevel = next; } finally { btnRoom.disabled = false; }
  try { localStorage.setItem('vtt-dice.room', roomLevel); } catch { /* not remembered */ }
  showRoom(); dirty = true;
});

// ---------- load dice + face data ----------
// hand = the dice on the table, one per model instance: { name (DICE key), kind (KINDS key), entry (index in kinds; the
// d100 pair = two dice, one entry), m (loaded model data), g (THREE.Group the physics/lift move; a clone of the model
// inside), offQ (relabel turn: mesh = body * offQ), blob, pp/pq (previous step, for drawing between steps) }.
let hand = [], kinds = [];                     // kinds = handful entries in KINDS order, e.g. ['d6', 'd6', 'd100']
const models = {};                             // `${tier}:${name}` -> promise of { faces, read, h, tip, hull, root, scale, sphere }
// Texture tiers: same meshes and faces.json in every folder, only the texture size differs. Cycle order = key order.
const TEX = { full: { label: 'Full', dir: 'dice/models/' }, high: { label: 'High', dir: 'dice/models/high/' }, light: { label: 'Light', dir: 'dice/models/light/' } };
let tex = coarse ? 'light' : 'full';           // phones start light; a saved choice wins
try { const t = localStorage.getItem('vtt-dice.tex'); if (TEX[t]) tex = t; } catch { /* no storage: keep the default */ }
const val = (f) => f.value ?? f.number;        // shown/read value of a face (d10: the face numbered 0 reads 10; d10t: 0..90)

function fetchDie(name) {
  const key = `${tex}:${name}`, dir = TEX[tex].dir;   // per tier, so switching back is instant
  return models[key] ??= (async () => {
    const file = DICE[name].file ?? name;
    const [json, gltf] = await Promise.all([fetch(`${dir}${file}.faces.json?v=${MODEL_V}`).then((r) => r.json()), new GLTFLoader().loadAsync(`${dir}${file}.glb?v=${MODEL_V}`)]);
    const fs = json.faces, rd = json.read ?? 'face', sc = DICE[name].scale, root = gltf.scene;
    const sph = json.physics === 'sphere';     // ball: no hull needed (the physics shape is a sphere of radius h)
    if (!sph && (!json.hull?.verts || !json.hull.faces)) throw new Error(`${file}.faces.json has no hull`);
    const hl = json.hull?.verts ? { verts: json.hull.verts.map((v) => v.map((x) => x * sc)), faces: json.hull.faces } : null;   // sharp physics shape, same scale as the model
    // Face directions: face dice use the normal, vertex dice (d4) rest on the face opposite the corner, so -normal.
    const dirs = fs.map((f) => f.normal.map((x) => (rd === 'vertex' ? -x : x)));
    // Face plane distance: per face, the farthest vertex along its direction over ALL parts of the model (body and the
    // recessed numbers mesh), then averaged over the faces; a recessed part never makes the die look smaller.
    const far = fs.map(() => -1);
    let reach = 0;                             // farthest vertex from the centre (bevelled corners): trims the physics hull
    root.traverse((o) => {
      if (!o.isMesh) return;
      o.castShadow = o.receiveShadow = true;
      // The "numbers" material is metallic gold in the file; without an environment map a metal renders almost black,
      // so here it is a mostly non-metal gold with a faint glow that reads as gold under the scene's lights.
      for (const m of [o.material].flat()) {
        if (m && m.name === 'numbers') { m.metalness = 0.15; m.roughness = 0.4; m.emissive.copy(m.color).multiplyScalar(0.18); }
      }
      const p = o.geometry.attributes.position;
      for (let i = 0; i < p.count; i++) reach = Math.max(reach, Math.hypot(p.getX(i), p.getY(i), p.getZ(i)));
      dirs.forEach((d, k) => {
        for (let i = 0; i < p.count; i++) far[k] = Math.max(far[k], p.getX(i) * d[0] + p.getY(i) * d[1] + p.getZ(i) * d[2]);
      });
    });
    const hh = far.reduce((a, b) => a + b, 0) / far.length * sc;
    const tp = reach * sc;
    root.scale.setScalar(sc);                  // the group's scale stays free for the lift; every die clones this root
    console.log(`[dice] ${name}: face distance h=${hh.toFixed(4)} (model ${(hh / sc).toFixed(4)} x scale ${sc}), tip ${tp.toFixed(4)} (model ${reach.toFixed(4)}), read at ${rd}${sph ? ', sphere physics' : ''}`);
    return { faces: fs, read: rd, h: hh, tip: tp, hull: hl, root, scale: sc, sphere: sph };
  })().catch((err) => { delete models[key]; throw err; });
}

// One visible die: its own group with a clone of the cached model (geometry and materials shared) and its own blob shadow.
function makeDie(name, m, kind, entry) {
  const g = new THREE.Group(); g.add(m.root.clone(true)); scene.add(g);
  const blob = new THREE.Mesh(blobGeo, new THREE.MeshBasicMaterial({ map: blobTex, transparent: true, depthWrite: false }));
  blob.rotation.x = -Math.PI / 2; blob.position.y = 0.01; blob.visible = !shadowsOn; scene.add(blob);
  return { name, kind, entry, m, g, blob, offQ: new THREE.Quaternion(), pp: new THREE.Vector3(), pq: new THREE.Quaternion() };
}
const countDice = (list) => list.reduce((n, k) => n + KINDS[k].dice.length, 0);
const order = Object.keys(KINDS), sortKinds = (list) => [...list].sort((a, b) => order.indexOf(a) - order.indexOf(b));

// Swap the handful (any state): rest pose, fresh Land on list, no old roll. Throws when a model cannot load (hand unchanged).
async function loadHand(list) {
  state = 'loading'; cancelLift(); syncUi();
  showLine('Loading...');
  try {
    const names = [], ents = [];
    list.forEach((k, e) => KINDS[k].dice.forEach((n) => { names.push(n); ents.push([k, e]); }));
    const ms = await Promise.all(names.map(fetchDie));
    for (const d of hand) { scene.remove(d.g, d.blob); d.blob.material.dispose(); }
    kinds = list; hand = names.map((n, i) => makeDie(n, ms[i], ...ents[i]));
    const one = hand.length === 1 ? hand[0].m.faces : [];   // Land on: one die only (option value = face index; 0 is a real face)
    selTarget.replaceChildren(new Option('free', 'free'), ...one.map((f, i) => new Option(String(val(f)), String(i))));
    roll = null; window.dice.last = null; elStatus.textContent = 'forced: - | replay matched: -';
    restPose(); renderTray(); renderTally();
  } finally {
    state = 'idle'; syncUi(); syncPicker();
  }
  setIdleText(); fitCamera();                   // Land on vs Server roll change the bar height
}
// Picker / tray / test hook: only when idle. Resolves true when the handful is now `list`, false if it could not switch.
async function setHand(list) {
  for (const k of list) if (!KINDS[k]) throw new Error('unknown die ' + k);
  if (countDice(list) > MAX_DICE) throw new Error(`at most ${MAX_DICE} dice (the d100 pair counts 2)`);
  list = sortKinds(list);
  if (state !== 'idle') { syncPicker(); return false; }
  if (list.join() === kinds.join()) return true;
  try { await loadHand(list); return true; }
  catch (err) { console.error(err); note('Could not load ' + list.join(', ')); setIdleText(); return false; }
}
const setDie = (name) => setHand([name]);       // picker: a handful of one
// Dice texture tier (only the dice texture size): only when idle. Reloads the same handful from the new tier's folder
// (loadHand directly: setHand skips an unchanged list).
const showTex = () => row(btnTex, 'Dice textures', TEX[tex].label);
async function setTex(t) {
  if (!TEX[t] || state !== 'idle') return false;
  if (t === tex) return true;
  const prev = tex; tex = t;
  try { await loadHand(kinds); }
  catch (err) { console.error(err); tex = prev; note('Could not load ' + TEX[t].label + ' textures'); setIdleText(); return false; }   // hand unchanged
  try { localStorage.setItem('vtt-dice.tex', t); } catch { /* not remembered */ }
  showTex(); return true;
}
btnTex.addEventListener('click', () => { const k = Object.keys(TEX); setTex(k[(k.indexOf(tex) + 1) % k.length]); });
selDie.add(new Option('handful', ''));           // shown while the handful is not exactly one entry
for (const k of order) selDie.add(new Option(kLabel(k), k));
function syncPicker() {
  const one = kinds.length === 1;
  selDie.options[0].text = kinds.length ? 'handful' : '-'; selDie.options[0].hidden = one;
  selDie.value = one ? kinds[0] : '';
}
selDie.addEventListener('change', () => { if (selDie.value) { statKind = selDie.value; setDie(selDie.value); } });

// Put the dice at rest in the holder row, a face up (d4: a corner up): one die per slot, left to right in hand order.
function restPose() {
  hand.forEach((d, i) => {
    d.offQ.identity(); d.g.scale.setScalar(1); d.g.position.set(SLOT_X[i], SLOT_Y + d.m.h, SLOT_Z);
    d.g.quaternion.setFromUnitVectors(new THREE.Vector3(...d.m.faces[0].normal), UP);
  });
  dirty = true;
}
// Centred [dx, dz] start offsets for n dice, front row first; GAP fits the ball (1.1 wide) with room. Rows of 5, or as many as fit
// the tray (the dice are then spread evenly over the rows needed). Only used for where a throw starts.
const GAP = 1.3;
function grid(n) {
  const fit = Math.max(5, Math.floor((2 * TRAY_HX - 1.5) / GAP) + 1), rows = Math.ceil(n / fit), per = fit > 5 ? Math.ceil(n / rows) : 5;
  const out = [];
  for (let i = 0; i < n; i++) {
    const row = Math.floor(i / per), inRow = Math.min(per, n - row * per);
    out.push([(i % per - (inRow - 1) / 2) * GAP, ((rows - 1) / 2 - row) * GAP]);
  }
  return out;
}

// ---------- handful panel ----------
// One tile per kind, built from KINDS (dice/icons/<kind>.webp): icon with count badge, name, then [-] [+]. Tiles are built once;
// renderTray updates counts, syncUi the disabled state. The clicks go through setHand, the same path as the picker and the test hooks.
const rows = {};                                // kind -> { li, dn (badge), minus, plus }
const countOf = (k) => kinds.filter((x) => x === k).length;
for (const k of order) {
  const li = document.createElement('li'); li.className = 'drow';
  const btn = (attr, label, icon, tip = '') => `<button type="button" data-${attr}="${k}" aria-label="${label} ${kLabel(k)}"${tip && ` title="${tip}"`}><svg class="ic" aria-hidden="true"><use href="#i-${icon}"/></svg></button>`;
  li.innerHTML = `<span class="ico"><img src="dice/icons/${k}.webp" alt="" width="48" height="48" draggable="false"><b class="dn" hidden></b></span>` +
    `<span class="dname">${k === 'd100' ? 'd100' : kLabel(k)}</span>` +
    `<span class="pm">${btn('del', 'Remove one', 'minus')}${btn('add', 'Add', 'plus', 'Add one (+2 or Max on: two, fill). Shift: fill to 10. Ctrl: double.')}</span>`;
  rows[k] = { li, dn: li.querySelector('.dn'), minus: li.querySelector('[data-del]'), plus: li.querySelector('[data-add]') };
  elRows.append(li);
}
// +2 / Max toggles in the drawer header: while one is on, + adds two of that die or fills up to the limit with it, and - removes
// two or all of it. One at a time; it
// stays on until pressed again (or the other one is pressed), so a touch screen gets what Ctrl and Shift do with a mouse.
let addMode = null;                             // null | 'two' | 'max'
function setAddMode(m) {
  addMode = m;
  for (const t of elTray.querySelectorAll('[data-mode]')) t.setAttribute('aria-pressed', String(t.dataset.mode === m));
}
function renderTray() {
  for (const k of order) {
    const c = countOf(k), r = rows[k];
    r.dn.textContent = c; r.dn.hidden = !c; r.li.classList.toggle('on', c > 0);
  }
  elCount.textContent = `${countDice(kinds)} / ${MAX_DICE}`;
  elTrayN.textContent = hand.length; elTrayN.hidden = !hand.length;   // dock badge: dice on the table
  btnTray.setAttribute('aria-label', hand.length ? `Dice, ${hand.length} chosen` : 'Dice');   // the badge itself is aria-hidden
}
elTray.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  if (state !== 'idle') return;
  if (b.dataset.add) {                          // +: one; Max on (or Shift): fill up to the limit; +2 on: two; Ctrl / Cmd: double that die
    const k = b.dataset.add, fit = Math.floor((MAX_DICE - countDice(kinds)) / KINDS[k].dice.length);
    const fill = addMode === 'max' || e.shiftKey;
    const n = Math.min(fit, fill ? fit : addMode === 'two' ? 2 : e.ctrlKey || e.metaKey ? Math.max(1, countOf(k)) : 1);
    statKind = k; if (n > 0) setHand([...kinds, ...Array(n).fill(k)]);
  }
  else if (b.dataset.mode) setAddMode(addMode === b.dataset.mode ? null : b.dataset.mode);
  else if (b.dataset.del) {                     // -: one; +2 on: two; Max on: all of that die. The last ones added go first.
    const k = b.dataset.del, c = countOf(k), m = addMode === 'max' ? c : addMode === 'two' ? Math.min(2, c) : 1;
    let left = m; const keep = [];
    for (let j = kinds.length - 1; j >= 0; j--) { if (kinds[j] === k && left > 0) left--; else keep.push(kinds[j]); }
    setHand(keep.reverse());
  }
  else if (b === btnClear) setHand([]);
});
// ---------- dock + drawers ----------
// Six dock buttons each open one drawer (id -> button); one is open at a time. Closes on Escape (focus back to its button), the same
// button again, another drawer, Throw, Hide UI, or a press on the canvas (capture phase: that press must not also start a hand throw).
// Drawers never move the camera: they float over the table.
const DRAWERS = { tray: btnTray, rollPanel: btnRoll, stats: btnStats, viewPanel: btnView, itemsPanel: btnItems, setPanel: btnSet, infoPanel: btnInfo, histPanel: $('histBtn') };
let openId = null;
function setDrawer(id, refocus) {
  const prev = openId; openId = id;
  for (const [k, b] of Object.entries(DRAWERS)) {
    const on = k === id;
    $(k).classList.toggle('open', on); b.classList.toggle('on', on); b.setAttribute('aria-expanded', String(on));
  }
  if (refocus && prev) { const b = DRAWERS[prev]; (b.getClientRects().length ? b : btnSet).focus(); }   // opener hidden (phones): Settings
}
function focusIn(k) {                           // keyboard open: focus moves into the drawer (first visible control, the close button at worst)
  const d = $(k), c = [...d.querySelectorAll('button, input, select, textarea, a[href]')].find((el) => !el.disabled && el.getClientRects().length);
  c?.focus(); if (!d.contains(document.activeElement)) d.querySelector('.x')?.focus();
}
for (const [k, b] of Object.entries(DRAWERS)) {
  b.addEventListener('click', (e) => {
    const open = openId !== k; setDrawer(open ? k : null);
    if (e.detail > 0) b.blur();                 // pointer click: Space keeps throwing
    else if (open) focusIn(k);
  });
  $(k).querySelector('.x').addEventListener('click', (e) => { setDrawer(null, e.detail === 0); if (e.detail > 0) e.currentTarget.blur(); });   // keyboard: focus back to the opener
}
addEventListener('keydown', (e) => { if (e.key === 'Escape' && openId) setDrawer(null, true); });
document.addEventListener('pointerdown', (e) => {
  if (openId && e.target === canvas) { setDrawer(null); e.stopPropagation(); }
}, true);
$('recenter').addEventListener('click', () => rig.recenter());

// ---------- Items: show / hide the decoration groups, put everything back ----------
// A drawer with one checkbox per group in the scene and a reset button. The choice is remembered (localStorage vtt-dice.items,
// group -> bool). Big table: the props are dice obstacles, so the panel is locked while dice roll or settle.
const ITEM_NAMES = { minis: 'Miniatures', drinks: 'Drinks', candles: 'Candles', potions: 'Potions', coins: 'Coins', other: 'Other' };
const itemBoxes = {};
const itemsLocked = () => arena.big && state !== 'idle';
function saveItems() { try { localStorage.setItem('vtt-dice.items', JSON.stringify(props.groups)); } catch { /* not remembered */ } }
function setItems(g, on) { if (!itemsLocked()) { props.setGroup(g, on); saveItems(); dirty = true; } syncItems(); }
function syncItems() {                          // checkboxes follow the props; locked while busy
  const g = props.groups, lock = itemsLocked();
  for (const k in itemBoxes) { itemBoxes[k].checked = g[k] !== false; itemBoxes[k].disabled = lock; }
  btnReset.disabled = lock;
}
{
  const names = Object.keys(props.groups);
  btnItems.hidden = !names.length;
  let saved = {}; try { saved = JSON.parse(localStorage.getItem('vtt-dice.items')) || {}; } catch { /* no storage or bad value: all shown */ }
  for (const k of names) {
    if (saved[k] === false) props.setGroup(k, false);
    const label = document.createElement('label'), box = document.createElement('input');
    label.className = 'opt'; box.type = 'checkbox'; box.addEventListener('change', () => setItems(k, box.checked));
    label.append(box, ' ' + (ITEM_NAMES[k] ?? k)); btnReset.before(label);
    itemBoxes[k] = box;
  }
}
btnReset.addEventListener('click', () => { if (!itemsLocked()) { props.reset(); dirty = true; } });

// ---------- Hide UI: only the 3D table shows (session only; H, the dock button or a quiet Show UI pill) ----------
let uiOn = true;
function setUi(on) {
  uiOn = !!on;
  document.body.classList.toggle('ui-off', !uiOn);
  $('uiLabel').textContent = uiOn ? 'Hide UI' : 'Show UI';
  if (!uiOn) setDrawer(null);
  else { clearTimeout(peekT); document.body.classList.remove('peek', 'peek-out'); }
  btnUi.blur();                                     // Space must keep throwing, not press this button
  fitCamera();                                      // the camera fit uses the whole window while the panels are hidden
}
btnUi.addEventListener('click', () => setUi(!uiOn));
$('infoAlt').addEventListener('click', () => setDrawer('infoPanel'));   // narrow screens: Info lives in Settings
$('uiAlt').addEventListener('click', () => btnUi.click());   // narrow screens: the dock has no room, Settings carries it
addEventListener('keydown', (e) => {
  if (e.code === 'KeyH' && !e.repeat && !e.ctrlKey && !e.metaKey && !e.altKey && !['SELECT', 'INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) setUi(!uiOn);
});

// Buttons follow the state: everything locked while not idle; - at count 0; + also when the die would not fit (max 10).
// Several dice: the Server roll switch replaces Land on.
// Hand-throw hint above the Throw button: shown while a hand throw is possible, until the first one (remembered).
let grabLearned = false;
try { grabLearned = localStorage.getItem('vtt-dice.grabbed') === '1'; } catch { /* no storage: show it */ }
const elGrab = $('grabHint');
function syncUi() {
  elGrab.hidden = grabLearned || !canGrab();
  const busy = state !== 'idle', multi = hand.length > 1, n = countDice(kinds);
  btnThrow.disabled = busy || !hand.length || rig.mode === 'glide' || propsMoving();
  selTarget.disabled = selDie.disabled = btnServer.disabled = btnTex.disabled = busy;
  btnClear.disabled = busy || !kinds.length;
  for (const k of order) { rows[k].minus.disabled = busy || !countOf(k); rows[k].plus.disabled = busy || n + KINDS[k].dice.length > MAX_DICE; }
  btnTable.disabled = busy || rig.mode !== 'tray'; btnTheme.disabled = busy; btnArea.disabled = busy || rig.mode === 'glide';
  syncItems();
  elLand.hidden = multi; btnServer.hidden = !multi;
  if (multi) selTarget.value = 'free';
}
let serverOn = false;
btnServer.addEventListener('click', () => {
  serverOn = !serverOn; row(btnServer, 'Server roll', serverOn ? 'On' : 'Off'); btnServer.setAttribute('aria-pressed', String(serverOn)); syncUi();
});
selTarget.addEventListener('change', syncUi);   // Land on decided: no hand throw (grab hint follows)
// Big table: the props become dice obstacles from a snapshot, so no throw or hand hold while one is held or still moving (props.js `moving`).
const propsMoving = () => arena.big && (props.moving ?? false);
// A decided result (Land on / Server roll) is thrown with the Throw button only: the hand cannot turn the dice to it.
const decided = () => (hand.length > 1 ? serverOn : hand.length === 1 && targetIdx() >= 0);

// ---------- throws ----------
let state = 'loading';                         // loading | idle | gliding (camera to the tray) | holding | rolling | settling
let sim = null, roll = null, acc = 0, tween = null;
const curQ = new THREE.Quaternion();
let grabOff = false;                            // hand-throw lock (see setGrabOff)
const history = [];

function randomQuat(r) {                       // uniform random rotation (Shoemake)
  const u = r(), v = r() * 2 * Math.PI, w = r() * 2 * Math.PI;
  return [Math.sqrt(1 - u) * Math.sin(v), Math.sqrt(1 - u) * Math.cos(v), Math.sqrt(u) * Math.sin(w), Math.sqrt(u) * Math.cos(w)];
}
function randomSpin(r, speed) {                // random axis, 14..32 rad/s
  const a = [r() - 0.5, r() - 0.5, r() - 0.5], m = Math.hypot(...a) || 1, s = Math.min(14 + r() * 18 + speed, 40);
  return a.map((x) => (x / m) * s);
}
// Is a die at p (conservative radius rad) inside the camera view?
const frustum = new THREE.Frustum(), pv = new THREE.Matrix4(), bsph = new THREE.Sphere(new THREE.Vector3(), 0.6);
function inView(p, rad) {
  camera.updateMatrixWorld(); pv.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
  frustum.setFromProjectionMatrix(pv); bsph.center.copy(p); bsph.radius = rad; return frustum.intersectsSphere(bsph);
}
// One spec per die from one seed, drawn in hand order from one stream; dice start on the grid (front row at the old spot).
// Every Throw-button throw (free or forced) starts low over the player's edge and goes in mostly flat, like a hand throw (Big:
// from the player side beyond the station, faster, a little toward the middle). A forced throw needs no hidden start: its
// relabel turn is known before the pick-up, which turns the dice into it in the hand (see relabel and pickUp).
function handSpecs(seed) {
  const A = arena, r = mulberry32(seed), s = grid(hand.length), j = hand.length === 1 ? 1 : 0.1, back = s.length ? s[0][1] : 0;
  const gx = A.big ? (mulberry32(seed ^ 0x9e3779b1)() - 0.5) * 2 * BIG_X : 0;   // Big: where the group starts along the player side
  return hand.map((d, i) => {
    const quat = randomQuat(r), dx = s[i][0] + gx, dz = s[i][1] - back, m = d.m.tip + 0.3;
    const pos = [(r() - 0.5) * 1.4 * j + dx, A.floorY + 1.1 + r() * 0.4, A.zn + dz];
    if (A.big) [pos[0], pos[2]] = A.clamp(pos[0], pos[2], m, true);
    const vel = [(r() - 0.5) * 2 * A.vk, 0.4 + r() * 0.8, -(5 + r() * 3) * A.vk];   // flat: a little up, mostly across
    if (A.big) vel[0] -= pos[0] * 0.12;
    return { pos, quat, vel, ang: randomSpin(r, 0) };
  });
}
const newSeed = () => crypto.getRandomValues(new Uint32Array(1))[0];
function randInt(n) {                           // uniform 0..n-1 from crypto (rejection, no modulo bias)
  const lim = 2 ** 32 - (2 ** 32 % n), a = new Uint32Array(1);
  do crypto.getRandomValues(a); while (a[0] >= lim);
  return a[0] % n;
}
// Server roll: a uniform face per die, like a server or game master would pick (d100 pair: tens 0-9 and ones 0-9, 00 + 0 = 100).
const pickTargets = () => hand.map((d) => randInt(d.m.faces.length));
// Physics description per die, in hand order; the hidden run and the replay get the very same list.
const physDefs = () => hand.map(({ m }) => ({ h: m.h, faces: m.faces, hullDef: m.hull, tip: m.tip, sphere: m.sphere }));

function setOffset(q, S) {                     // 3x3 row-major -> quaternion q
  q.setFromRotationMatrix(new THREE.Matrix4().set(S[0], S[1], S[2], 0, S[3], S[4], S[5], 0, S[6], S[7], S[8], 0, 0, 0, 0, 1));
}

// Hidden run + relabel turn per die (offQ: mesh = body * offQ, a symmetry of the hull, so the shape looks the same), done
// BEFORE the pick-up: the pick-up glide then turns each die into its relabelled pose, so the numbers never jump on screen.
// The arena is fixed here (Big: the props as they are now) and the replay uses the same one. -> { tb, defs, hidden, ms }
function relabel(specs, targets) {
  const defs = physDefs(), tb = arena.phys(); setArena(tb);
  hand.forEach((d) => d.offQ.identity());
  if (!targets.some((t) => t >= 0)) return { tb, defs, hidden: null, ms: 0 };
  const t0 = performance.now(), hidden = runHeadless(specs, defs, tb);
  hand.forEach((d, i) => {
    const t = targets[i], hd = hidden.dice[i], fs = d.m.faces;
    if (t < 0) return;
    // Ball: point the target exactly at the hidden run's final "up" (irregular faces: after a plain swap a neighbour
    // could end up higher; any turn is safe for a sphere). Polyhedra: a symmetry of the hull.
    if (d.m.sphere) { const [x, y, z, w] = hd.quat; setOffset(d.offQ, arc(fs[t].normal, rot({ x: -x, y: -y, z: -z, w }, [0, 1, 0]))); }
    else setOffset(d.offQ, symmetryFor(fs, t, hd.face));
  });
  return { tb, defs, hidden, ms: performance.now() - t0 };
}

// targets[i] = face index die i must land on, -1 = free. pre = relabel(specs, targets) when the pick-up already used it.
function launchRoll(seed, specs, targets, pre = relabel(specs, targets)) {
  cancelLift();
  state = 'rolling'; syncUi();
  showLine('Rolling...');
  const forced = targets.some((t) => t >= 0), one = hand.length === 1;
  roll = { seed, target: one ? targets[0] : targets, forced, predicted: null, matched: null, hiddenMs: 0, fallback: false,
           dice: hand.map((d, i) => ({ kind: d.kind, name: d.name, target: targets[i], want: targets[i] >= 0 ? val(d.m.faces[targets[i]]) : null, predicted: null, matched: null })) };
  const { tb, defs, hidden } = pre;
  let replay = specs;
  if (forced) {
    roll.hiddenMs = pre.ms;
    hand.forEach((d, i) => { roll.dice[i].predicted = hidden.dice[i].face; });
    roll.predicted = one ? hidden.dice[0].face : hidden.dice.map((x) => x.face);
    if (!one) { roll.server = entryResults(targets).map((e) => e.value); elSrv.textContent = 'server: ' + roll.server.join(', '); }
    if (window.dice.breakReplay) replay = specs.map((s, i) => (i ? s : { ...s, vel: [s.vel[0] + 0.7, s.vel[1], s.vel[2]] }));   // test hook
  }
  sim = makeSim(defs, tb); launch(sim, replay);                               // 3) identical throw, visible
  acc = 0;
  hand.forEach((d, i) => { d.pp.set(...replay[i].pos); d.pq.set(...replay[i].quat); placeDie(d, d.pp, d.pq); });
  if (forced) traceNow('start');
  setStatus();
  if (window.dice.fast) { while (!sim.done) stepOnce(sim); finishRoll(); }
}

function placeDie(d, pos, q) { d.g.position.copy(pos); d.g.quaternion.copy(q).multiply(d.offQ); }

// Per die: forced and off its predicted face -> settle tween onto the target (safety net); the ball (never flat on one
// face) -> turn onto the nearest face and sink to h; a cocked die stays as it is. All tweens run together, then beginTurn.
function finishRoll() {
  const fix = [];
  hand.forEach((d, i) => {
    const b = sim.dice[i].body, x = roll.dice[i];
    placeDie(d, new THREE.Vector3(b.position.x, b.position.y, b.position.z), new THREE.Quaternion(b.quaternion.x, b.quaternion.y, b.quaternion.z, b.quaternion.w));
    if (x.target >= 0) {
      x.matched = faceUp(b.quaternion, d.m.faces).index === x.predicted;
      if (!x.matched) {
        console.warn(`[dice] ${d.name} (#${i}) replay landed on another face than predicted - using settle tween`);
        roll.fallback = true; fix.push(fixTween(d, x.target, false)); return;
      }
    }
    // A cocked die (tilted against a wall or a die) stays as it froze, read by its face closest to up; the ball has no flat
    // side, so it turns onto its nearest face.
    if (d.m.sphere) { roll.tiltFix = true; fix.push(fixTween(d, faceUp(d.g.quaternion, d.m.faces).index, true)); }
  });
  if (roll.forced) roll.matched = roll.dice.every((x) => x.target < 0 || x.matched);
  runTweens(fix, 'fix', beginTurn);
}
// Turn face fi of die d (mesh) to +Y; sink = also settle to rest height h (tilted stop / ball).
function fixTween(d, fi, sink) {
  const from = d.g.quaternion.clone(), want = new THREE.Vector3(...d.m.faces[fi].normal).applyQuaternion(from);
  const low = d.g.position.y < d.m.h * 1.5;     // only near the felt: a die resting on another die is laid flat where it is
  return { d, from, to: new THREE.Quaternion().setFromUnitVectors(want, UP).multiply(from), y: sink && low ? [d.g.position.y, d.m.h] : null };
}
// Per-die tweens of one kind, all 0.35 s together; none, fast mode or `instant` -> jump to the end. `next` runs after.
function runTweens(list, kind, next, instant = false) {
  if (!list.length || instant || window.dice.fast) { for (const w of list) setTween(w, 1); next(); return; }
  tween = { list, kind, next, t: 0, dur: reduceMq.matches ? 1e-3 : 0.35 }; state = 'settling'; setStatus();   // reduced motion: one frame
}
function setTween(w, e) {                       // e = 1 lands exactly on `to` (three.js slerp copies qb at t = 1)
  w.d.g.quaternion.slerpQuaternions(w.from, w.to, e);
  if (w.y) w.d.g.position.y = w.y[0] + (w.y[1] - w.y[0]) * e;
  if (w.p) {                                    // pick-up: position along a small arc, scale back to 1
    w.d.g.position.lerpVectors(w.p[0], w.p[1], e); w.d.g.position.y += Math.sin(Math.PI * e) * 0.6;
    w.d.g.scale.setScalar(w.s + (1 - w.s) * e);
  }
}
// Pick-up: every die glides from where it rests (holder slot, tray, or lifted) to its throw start pose, then `next` (launchRoll).
// Forced: the glide ends at body * offQ (relabel already known), so the dice turn smoothly into their new labels in the hand.
function pickUp(specs, next) {
  const list = hand.map((d, i) => ({ d, from: d.g.quaternion.clone(), to: new THREE.Quaternion(...specs[i].quat).multiply(d.offQ), s: d.g.scale.x,
                                     p: [d.g.position.clone(), new THREE.Vector3(...specs[i].pos)] }));
  lift = null;                                  // a lifted row goes with the pick-up (scale is tweened too)
  runTweens(list, 'pick', next); syncUi();
}

// Yaw of die d's rolled digit (dice without `up`, the d4, have none -> 0): 0 = its "up" vector (faces.json) points to the
// top of the screen (-Z, away from the camera), positive/negative = turned to one side. Degrees, in (-180, 180].
function digitYaw(d) {
  const f = d.m.faces[faceUp(d.g.quaternion, d.m.faces).index];
  if (!f.up) return 0;
  const u = new THREE.Vector3(...f.up).applyQuaternion(d.g.quaternion);
  return Math.atan2(u.x, -u.z) * 180 / Math.PI;
}

// Settle turn (only with Lift result off): once the dice rest, spin each about the vertical axis through its centre until
// its digit reads upright. Pure yaw, so the face stays flat on the felt (the next throw builds a fresh world).
function beginTurn() {
  if (liftOn) { showResult(); return; }                                  // lift on: the dice turn in the air later, not on the table
  const list = hand.map((d) => {
    const phi = digitYaw(d) * Math.PI / 180, from = d.g.quaternion.clone();   // rotating by phi about +Y brings the angle to 0
    return { d, phi, from, to: new THREE.Quaternion().setFromAxisAngle(UP, phi).multiply(from) };
  });
  runTweens(list, 'yaw', showResult, list.every((w) => Math.abs(w.phi) < 1e-3));
}

// Per handful entry { kind, value, parts } from a face index per die: one die = its value; the d100 pair = tens value
// (0..90) + the d10's number (0..9), 00 + 0 = 100.
function entryResults(faceIdx) {
  return kinds.map((kind, e) => {
    const fs = [];
    hand.forEach((d, i) => { if (d.entry === e) fs.push(d.m.faces[faceIdx[i]]); });
    if (kind === 'd100') { const t = val(fs[0]), o = fs[1].number; return { kind, value: t + o || 100, parts: [t, o] }; }
    return { kind, value: val(fs[0]), parts: [val(fs[0])] };
  });
}
function chip(label, n, cls, title, extra) {
  const c = Object.assign(document.createElement('span'), { className: 'chip' + (cls ? ' ' + cls : ''), title: title ?? '' });
  c.append(Object.assign(document.createElement('i'), { textContent: label }), ' ' + n);
  if (extra) c.append(' ', Object.assign(document.createElement('i'), { textContent: extra }));
  return c;
}
// History drawer (phones: top of Stats): the last throws, newest first, the total and each die (natural 20 / 1 marked by dieChip).
function histRow(e, k) {
  const li = document.createElement('li'), dice = document.createElement('div');
  dice.className = 'hd'; dice.append(...e.es.map((x) => dieChip(x, e.forced)));
  li.append(Object.assign(document.createElement('b'), { className: 'ht', textContent: e.n }), dice,
            Object.assign(document.createElement('span'), { className: 'hk', textContent: (k === 0 ? 'latest, ' : '') + (e.forced ? 'decided roll' : 'free throw') }));
  li.setAttribute('aria-label', `${e.n}: ${e.title}`);
  return li;
}
function renderHistory() {
  $('histList').replaceChildren(...history.map(histRow)); $('histEmpty').hidden = history.length > 0;
  $('histStats').replaceChildren(...history.slice(0, 10).map(histRow));
}
const pairText = (p) => `${String(p[0]).padStart(2, '0')} + ${p[1]}`;
const partsText = (es) => es.map((e) => `${e.kind} ${e.value}` + (e.kind === 'd100' ? ` (${pairText(e.parts)})` : '')).join(', ');
function handName() {                           // '2d6 + d8 + d100 + ball'
  return order.map((k) => [k, kinds.filter((x) => x === k).length]).filter(([, c]) => c)
    .map(([k, c]) => (c === 1 ? k : k === 'ball' ? `${c} balls` : c + k)).join(' + ');
}

// ---------- result view: idle line, or a big total that the dice values add into; clicking it shows each die ----------
// #result is the live region: the idle / busy line (visible) or, after a throw, one final sentence (screen-reader only), so the
// counting steps are never announced. The visible total, caption and chips are separate (the total is a button).
const reduceMq = matchMedia('(prefers-reduced-motion: reduce)');
const SHAPE = { d4: 'd4', d6: 'd6', d8: 'd8', d10: 'd10', d12: 'd12', d20: 'd20', d100: 'd10', ball: 'ball' };   // outline symbol per kind
const FLY = 340;                                 // ms a chip value takes to fly into the total
let fx = null, chipsOpen = false, curTotal = 0;  // fx = running animation { timers, anims, ghosts }
function stopFx() {
  if (!fx) return;
  fx.timers.forEach(clearTimeout); fx.anims.forEach((a) => a.cancel()); fx.ghosts.forEach((g) => g.remove()); fx = null;
}
function syncChips() {
  elWrap.classList.toggle('open', chipsOpen);
  if (!btnTotal.disabled) btnTotal.setAttribute('aria-expanded', String(chipsOpen));   // a single die has no chip row, so no toggle state
}
function showLine(text) {                        // idle / busy text; cancels any running result animation
  stopFx(); chipsOpen = false; syncChips();
  btnTotal.classList.remove('nat20', 'nat1', 'flare'); elCrit.textContent = ''; elCrit.className = '';
  elFx.replaceChildren(); for (const g of glints) g.t = g.dur;                // a new throw ends the moment
  elTop.classList.remove('has-result'); elResult.className = 'busy'; elResult.textContent = text; elSrv.textContent = ''; elParts.replaceChildren();
}
function dieChip(e, forced) {
  const nat = e.kind === 'd20' && (e.value === 20 ? ' nat20' : e.value === 1 ? ' nat1' : '');   // natural 20 / 1 (d20 only)
  const c = document.createElement('span'); c.className = 'chip dc' + (forced ? ' forced' : '') + (nat || '');
  c.innerHTML = `<svg class="ic ci" aria-hidden="true"><use href="#k-${SHAPE[e.kind]}"/></svg><span class="ck">${e.kind}</span><b class="dv">${e.value}</b>` +
    (e.kind === 'd100' ? `<i class="cp">${String(e.parts[0]).padStart(2, '0')}+${e.parts[1]}</i>` : '');
  return c;
}
function pulse(k, ms) {                          // the total grows to k and settles back
  fx?.anims.push(elTotal.animate([{ transform: 'scale(1)' }, { transform: `scale(${k})` }, { transform: 'scale(1)' }], { duration: ms, easing: 'ease-out' }));
}
function fly(src) {                              // a copy of the chip value flies to the total and fades; the chip keeps its value
  const a = src.getBoundingClientRect(), b = elTotal.getBoundingClientRect(), g = src.cloneNode(true);
  g.className = 'ghost'; g.style.left = a.left + 'px'; g.style.top = a.top + 'px'; document.body.append(g); fx.ghosts.push(g);
  const dx = b.left + b.width / 2 - (a.left + a.width / 2), dy = b.top + b.height / 2 - (a.top + a.height / 2);
  const an = g.animate([{ transform: 'none', opacity: 1 }, { transform: `translate(${dx}px, ${dy}px) scale(.5)`, opacity: 0 }], { duration: FLY, easing: 'cubic-bezier(.5, 0, .8, .4)' });
  an.onfinish = () => g.remove(); fx.anims.push(an);
}
function finishFx() {                            // skip to the end: final total, every chip shown
  stopFx(); elTotal.textContent = curTotal; elParts.querySelectorAll('.pre').forEach((c) => c.classList.remove('pre'));
}
// Builds the visible result and plays the count-up: chips appear one by one (step = min(110 ms, 900 ms / n)), each value flies into
// the total, which steps to the running sum; then it settles, and ~1.2 s later the chip row folds away. Test mode (window.dice.fast)
// and reduced motion jump to the final state (chips folded).
function runResult(es, total, forced) {
  stopFx();
  const solo = es.length === 1, chips = solo ? [] : es.map((e) => dieChip(e, forced)), n = chips.length;
  curTotal = total; elSrv.textContent = ''; elTop.classList.add('has-result');
  elParts.replaceChildren(...chips); elWrap.hidden = solo;
  btnTotal.disabled = solo; btnTotal.classList.toggle('solo', solo);
  if (solo) { btnTotal.removeAttribute('aria-expanded'); btnTotal.removeAttribute('aria-controls'); btnTotal.removeAttribute('aria-label'); }
  else { btnTotal.setAttribute('aria-controls', 'partsWrap'); btnTotal.setAttribute('aria-label', `Total ${total}, ${handName()}. Show or hide each die`); }
  elCap.textContent = solo ? kLabel(kinds[0]) : handName();
  btnTotal.dataset.len = String(total).length;                            // smaller digits for 3-4 digit totals (fit the token)
  const n20 = es.some((e) => e.kind === 'd20' && e.value === 20), n1 = es.some((e) => e.kind === 'd20' && e.value === 1);
  btnTotal.classList.toggle('nat20', n20); btnTotal.classList.toggle('nat1', n1 && !n20);   // a 20 outranks a 1 on the token
  elCrit.textContent = n20 ? 'Natural 20' : n1 ? 'Natural 1' : '';            // the total shows one: a 20 outranks a 1
  elCrit.className = n20 ? 'n20' : n1 ? 'n1' : '';
  peek();
  chipsOpen = false;
  if (solo || window.dice.fast || reduceMq.matches) { elTotal.textContent = total; syncChips(); crit(); return; }
  chipsOpen = true; elTotal.textContent = '0';
  elWrap.classList.add('snap'); syncChips(); void elWrap.offsetWidth; elWrap.classList.remove('snap');   // open at once: the chips fly from fixed spots
  fx = { timers: [], anims: [], ghosts: [] };
  const at = (ms, f) => fx.timers.push(setTimeout(f, ms)), step = Math.min(110, 900 / n);
  let sum = 0;
  chips.forEach((c, i) => {
    const run = sum += es[i].value; c.classList.add('pre');
    at(i * step, () => {
      c.classList.remove('pre');
      fx.anims.push(c.animate([{ opacity: 0, transform: 'translateY(-6px)' }, { opacity: 1, transform: 'none' }], { duration: 160, easing: 'ease-out' }));
      fly(c.querySelector('.dv'));
    });
    at(i * step + FLY, () => { elTotal.textContent = run; pulse(1.06, 160); });
  });
  const end = (n - 1) * step + FLY;
  at(end + 160, () => { pulse(1.1, 260); crit(); });                             // settle (+ the natural 20 / 1 moment)
  at(end + 160 + 260 + 1200, () => { chipsOpen = false; syncChips(); fx = null; });   // fold
}
// Natural 20 / 1: one short moment on the token (gold flare + ring, or an ember shake); the tint stays until the next throw.
function crit() {
  const n20 = btnTotal.classList.contains('nat20'), n1 = btnTotal.classList.contains('nat1');
  if (!n20 && !n1) return;
  btnTotal.classList.remove('flare'); void btnTotal.offsetWidth; btnTotal.classList.add('flare');
  elCrit.classList.add('show');
  const quiet = reduceMq.matches || window.dice.fast;
  if (!quiet) {
    if (n20) particles(16, { color: '#ffd77a', out: [48, 96], fall: 0, ms: [650, 1050] });   // sparks fly out
    else particles(12, { color: '#e8774f', out: [10, 34], fall: 70, ms: [900, 1500] });      // embers drift down
  }
  hand.forEach((d, i) => {                                                     // glint on each die that rolled it
    const v = roll?.dice?.[i]?.value;
    if (d.kind === 'd20' && (v === 20 || v === 1)) glint(d, v === 20, quiet);   // each die shows its own (a 20 and a 1 in one throw: both)
  });
}
// Small dots from the token centre (Web Animations, removed when done). out = [min, max] px outward, fall = px down at the end.
const elFx = $('critFx');
function particles(n, { color, out, fall, ms }) {
  for (let k = 0; k < n; k++) {
    const a = (k / n) * Math.PI * 2 + Math.random() * 0.4, r = out[0] + Math.random() * (out[1] - out[0]);
    const x = Math.cos(a) * r * 1.15, y = Math.sin(a) * r * 0.9, sz = 2 + Math.random() * 3;
    const p = Object.assign(document.createElement('i'), { className: 'pt' });
    p.style.cssText = `width:${sz}px;height:${sz}px;background:${color};box-shadow:0 0 ${sz * 2}px ${color}`;
    elFx.append(p);
    const dur = ms[0] + Math.random() * (ms[1] - ms[0]);
    p.animate([{ transform: 'translate(-50%,-50%)', opacity: 1 },
               { transform: `translate(calc(-50% + ${x}px), calc(-50% + ${y + fall * 0.4}px))`, opacity: 0.9, offset: 0.45 },
               { transform: `translate(calc(-50% + ${x * 1.2}px), calc(-50% + ${y + fall}px))`, opacity: 0 }],
              { duration: dur, easing: 'cubic-bezier(.2,.7,.3,1)' }).onfinish = () => p.remove();
  }
}
// Table glint: an additive star (20, gold) or a soft ember glow (1, red) on the die; grows, holds briefly, fades (~1.3 s).
const glintTex = (() => {
  const c = document.createElement('canvas'); c.width = c.height = 128;
  const g = c.getContext('2d'), r = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  r.addColorStop(0, 'rgba(255,255,255,1)'); r.addColorStop(0.18, 'rgba(255,255,255,.55)'); r.addColorStop(1, 'rgba(255,255,255,0)');
  g.fillStyle = r; g.fillRect(0, 0, 128, 128);
  g.globalCompositeOperation = 'lighter';
  for (const [w, h] of [[128, 5], [5, 128]]) {                                 // the 4-point star
    const l = g.createLinearGradient(64 - w / 2, 64 - h / 2, 64 + w / 2, 64 + h / 2);
    l.addColorStop(0, 'rgba(255,255,255,0)'); l.addColorStop(0.5, 'rgba(255,255,255,.9)'); l.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = l; g.fillRect(64 - w / 2, 64 - h / 2, w, h);
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
})();
const glints = [];
function glint(d, gold, quiet) {
  const m = new THREE.SpriteMaterial({ map: glintTex, color: gold ? 0xffd77a : 0xff6a3a, blending: THREE.AdditiveBlending, depthTest: false, depthWrite: false, transparent: true, opacity: 0 });
  const sp = new THREE.Sprite(m); sp.renderOrder = 10; scene.add(sp);
  glints.push({ sp, d, t: 0, dur: quiet ? 0.6 : 1.3, size: d.m.h * (gold ? 5 : 3.6), gold, quiet });
  dirty = true;
}
function stepGlints(dt) {                                                      // true while any glint is showing (the frame redraws)
  for (let k = glints.length - 1; k >= 0; k--) {
    const g = glints[k]; g.t += dt;
    const e = g.t / g.dur;
    if (e >= 1) { scene.remove(g.sp); g.sp.material.dispose(); glints.splice(k, 1); continue; }
    const up = Math.min(1, e / 0.2), fade = e < 0.45 ? 1 : 1 - (e - 0.45) / 0.55;   // quick rise, short hold, long fade
    g.sp.material.opacity = (g.quiet ? 0.5 : 0.95) * up * fade;
    g.sp.scale.setScalar(g.size * g.d.g.scale.x * (0.4 + 0.6 * up) * (g.gold && !g.quiet ? 1 + 0.15 * Math.sin(g.t * 9) : 1));
    g.sp.material.rotation = g.gold && !g.quiet ? g.t * 0.6 : 0;
    g.sp.position.copy(g.d.g.position);
  }
  return glints.length > 0;
}
// Hide UI on: a new result shows for a few seconds, then fades (the panels stay hidden).
const PEEK_MS = 4000;
let peekT = 0;
function peek() {
  clearTimeout(peekT); document.body.classList.remove('peek-out');
  if (uiOn) { document.body.classList.remove('peek'); return; }
  document.body.classList.add('peek');
  peekT = setTimeout(() => { document.body.classList.add('peek-out'); peekT = setTimeout(() => document.body.classList.remove('peek', 'peek-out'), 600); }, PEEK_MS);
}
btnTotal.addEventListener('click', (e) => {
  if (fx) { finishFx(); chipsOpen = true; } else chipsOpen = !chipsOpen;        // a click during the count shows the chips and stays open
  syncChips();
  if (e.detail > 0) btnTotal.blur();                                             // pointer click: Space keeps throwing (keyboard focus stays)
});

function showResult() {
  state = 'idle'; sim = null;
  const fis = hand.map((d) => faceUp(d.g.quaternion, d.m.faces).index);   // face most aligned with +Y, per die
  hand.forEach((d, i) => Object.assign(roll.dice[i], { face: fis[i], value: val(d.m.faces[fis[i]]), yaw: digitYaw(d) }));
  const es = entryResults(fis), total = es.reduce((a, e) => a + e.value, 0), single = hand.length === 1;
  Object.assign(roll, { entries: es, total, result: total, yaw: roll.dice[0].yaw, die: single ? kinds[0] : handName(),
                        ok: roll.dice.every((x) => x.want === null || x.value === x.want) });
  window.dice.last = roll;
  if (!roll.forced) { for (const e of es) bump(e.kind, e.value); saveTally(); renderTally(); }   // Land on / server rolls are not counted
  elResult.className = 'sr';                                                // final sentence, announced once
  elResult.textContent = `Rolled ${total}` + (kinds.length === 1 ? ` (${kLabel(kinds[0])})` : ': ' + partsText(es));
  if (es.some((e) => e.kind === 'd20' && e.value === 20)) elResult.textContent += '. Natural 20!';
  else if (es.some((e) => e.kind === 'd20' && e.value === 1)) elResult.textContent += '. Natural 1.';
  announce(elResult.textContent);
  const how = roll.forced ? 'forced' : 'free';
  runResult(es, total, roll.forced);
  const keep = es.map((e) => ({ kind: e.kind, value: e.value, parts: [...e.parts] }));   // each die, for the earlier-result card
  history.unshift(single ? { n: total, d: kinds[0], forced: roll.forced, es: keep, title: `${kinds[0]}, ${how}` }
                         : { n: total, d: kinds.length === 1 ? kinds[0] : 'sum', forced: roll.forced, es: keep, title: `${handName()}: ${partsText(es)}, ${how}` });
  history.length = Math.min(history.length, 10);
  renderHistory();
  syncUi(); setStatus(); dirty = true;
  lift = liftOn && !window.dice.fast ? { phase: 'wait', t: 0 } : null;
}

function setIdleText() {
  showLine(!hand.length ? 'Add dice to throw' : hand.length === 1 ? 'Throw the ' + kLabel(kinds[0]) : 'Throw ' + handName());
}
function setStatus() {
  if (!roll) return;
  const m = roll.matched === null ? '-' : roll.matched ? 'yes' : 'no (settle tween used)';
  elStatus.textContent = `forced: ${roll.forced ? 'yes' : 'no'} | replay matched: ${m} | seed ${roll.seed}` +
    (roll.forced ? ` | hidden run ${roll.hiddenMs.toFixed(1)} ms` : '') + (roll.server ? ` | server: ${roll.server.join(', ')}` : '');
}

let noteTimer = 0;
function note(text) {                           // short-lived hint above the bar (CSS fades .on); the text is cleared after the fade
  const el = $('note'); el.textContent = text; el.classList.add('on');
  clearTimeout(noteTimer); noteTimer = setTimeout(() => { el.classList.remove('on'); noteTimer = setTimeout(() => { el.textContent = ''; }, 300); }, 3500);
}
let liveT = 0;
function announce(text) {                       // #srLive sits outside #top, so it is read while Hide UI hides the panels; cleared first so a repeat is read again
  const el = $('srLive'); if (!el) return;
  el.textContent = ''; clearTimeout(liveT); liveT = setTimeout(() => { el.textContent = text; }, 60);
}
const targetIdx = () => (selTarget.value === 'free' ? -1 : Number(selTarget.value));   // face index, -1 = free (one die only)
// Every throw starts here: camera to the tray first (unless already there), dice picked up from where they rest, then launchRoll.
// `getTargets` runs once the camera is at the tray (a forced start pose depends on what the camera sees); face index per die, -1 = free.
function failThrow(err) {                       // a throw could not start: dice back in the holder, idle again
  console.error(err); hold = null; sim = null; tween = null; boxShadow.visible = false; state = 'idle';
  restPose(); setIdleText(); note('That throw failed; try again'); syncUi();
}
function startThrow(seed, getTargets) {
  endOrbits(); releaseKeys();                   // no camera drag or move key may leave the tray mid-throw
  const go = () => {
    try {
      const t = getTargets(), specs = handSpecs(seed), pre = relabel(specs, t);
      const run = () => { try { launchRoll(seed, specs, t, pre); } catch (err) { failThrow(err); } };
      if (window.dice.fast) run(); else pickUp(specs, run);
    } catch (err) { failThrow(err); }
  };
  if (window.dice.fast || rig.mode === 'tray') { go(); return; }
  cancelLift(); state = 'gliding'; syncUi();
  showLine('Throwing...');
  rig.toTray(go);
}
function throwNow(seed, server) {               // Throw button / test hook: one die uses Land on, several the server switch
  startThrow(seed, () => {
    const srv = server ?? serverOn;
    return hand.length > 1 || server !== undefined ? (srv ? pickTargets() : hand.map(() => -1)) : [targetIdx()];
  });
}
btnThrow.addEventListener('click', () => { if (state === 'idle' && hand.length && rig.mode !== 'glide' && !propsMoving()) { setDrawer(null); throwNow(newSeed()); } });
// Space throws, unless a select or another button has the focus (Space presses that button, e.g. + d6).
addEventListener('keydown', (e) => { if (e.code === 'Space' && !e.repeat && state === 'idle' && rig.mode !== 'glide' && !['SELECT', 'BUTTON', 'INPUT'].includes(document.activeElement?.tagName)) { e.preventDefault(); btnThrow.click(); } });

// ---------- tally: how often each number came up (free throws only) ----------
// tally = { d6: { '1': 3, '4': 1 }, d100: {..}, ball: {..} } keyed by the SHOWN value (d10 zero face = '10'; d100 pair =
// its combined value 1..100). The in-memory object is the truth; localStorage is only a mirror, so everything still works
// (until reload) when storage is blocked. Stored as { v: 2, ...tally }; without v it is the old layout where 'd100' was the ball.
const TALLY_KEY = 'dice-demo-tally-v1';
let migrated = false;
function loadTally() {
  const out = {};
  try {
    const raw = JSON.parse(localStorage.getItem(TALLY_KEY));
    const old = raw && raw.v !== 2;                                        // older saves used 'd100' for the ball: move it once
    migrated = !!(old && raw.d100);
    for (const k of order) {                                               // only known kinds, only plain counts: stored data is not trusted
      const src = old ? (k === 'ball' ? raw.d100 : k === 'd100' ? null : raw[k]) : raw?.[k];
      for (const [v, n] of Object.entries(src ?? {})) if (/^\d+$/.test(v) && Number.isInteger(n) && n > 0) (out[k] ??= {})[v] = n;
    }
  } catch { /* no storage or bad JSON: start empty */ }
  return out;
}
let tally = loadTally(), statKind = 'd8';       // statKind = the kind the panel shows
function saveTally() { try { localStorage.setItem(TALLY_KEY, JSON.stringify({ v: 2, ...tally })); } catch { /* keep in memory */ } }
if (migrated) saveTally();
const elStTitle = $('stTitle'), elStExp = $('stExp'), elStBody = $('stTable').tBodies[0];
for (const k of order) selStat.add(new Option(kLabel(k), k));
selStat.addEventListener('change', () => { statKind = selStat.value; renderTally(); });

function renderTally() {
  const k = statKind, t = tally[k] ?? {}, sides = KINDS[k].sides, vals = Array.from({ length: sides }, (_, i) => i + 1);
  const counts = vals.map((v) => t[v] ?? 0), n = counts.reduce((a, b) => a + b, 0), max = Math.max(0, ...counts);
  selStat.value = k;
  elStats.classList.toggle('two', sides > 12); elStats.style.setProperty('--half', Math.ceil(sides / 2));   // > 12 numbers: two columns
  elStTitle.textContent = `${kLabel(k)} · ${n} ${n === 1 ? 'throw' : 'throws'}`;
  elStExp.textContent = `expected ${(100 / sides).toFixed(1).replace('.', ',')} % each`;
  elStBody.innerHTML = vals.map((v, i) => `<tr><th scope="row">${v}</th><td>${counts[i]}</td>` +
    `<td><span class="b" aria-hidden="true"><i style="width:${max ? (100 * counts[i] / max).toFixed(1) : 0}%"></i></span></td>` +
    `<td>${n ? (100 * counts[i] / n).toFixed(1).replace('.', ',') +' %' : '–'}</td></tr>`).join('');
}
function bump(k, v) { const t = tally[k] ??= {}; t[v] = (t[v] ?? 0) + 1; }
function resetTally(all) { if (all) tally = {}; else delete tally[statKind]; saveTally(); renderTally(); }
$('stReset').addEventListener('click', () => resetTally(false));
$('stResetAll').addEventListener('click', () => { if (confirm('Reset the tally of all dice?')) resetTally(true); });

// ---------- lift: present the result ----------
// ~1 s after they come to rest (as physics left them) the dice float toward the camera into one row along screen-right,
// each rolled face square to the view with its digit upright (turning in the air), and grow a little. A click drops them
// as a new throw; pressing the table scoops the dice into the hand box instead (see below).
// LIFT_REACH: how far the held row floats from the arena centre toward the camera (0 = centre, 1 = camera); not too close.
// The Big pose is far away: there the row floats LIFT_NEAR units in front of the camera instead, so the dice look as big as on the tray.
const LIFT_WAIT = 1.0, LIFT_UP = 0.6, LIFT_DOWN = 0.35, LIFT_SCALE = 1.05, LIFT_REACH = 0.25, LIFT_NEAR = 14;
const ROW_GAP = 0.2, PAIR_GAP = 0.04;          // space between lifted dice (the d100 pair sits closer)
let liftOn = true, lift = null;                // lift = { phase: wait|move|held, t, k (0 rest..1 held), dir, items: [{ p0, q0, face }] }
const smooth = (k) => k * k * (3 - 2 * k);     // ease-in-out
const liftScale = (d) => DICE[d.name].lift ?? LIFT_SCALE;

// Row centre (on the camera ray through the arena centre, which sits in the middle of the free screen band) and the
// screen axes there: v toward the camera, u screen-up, r screen-right.
function viewAxes() {
  const c = arena.centre, off = camera.position.clone().sub(c), reach = arena.big ? Math.max(LIFT_REACH, 1 - LIFT_NEAR / off.length()) : LIFT_REACH;
  const pos = off.multiplyScalar(reach).add(c), v = camera.position.clone().sub(pos).normalize();
  const cu = new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion);
  const u = cu.addScaledVector(v, -cu.dot(v)).normalize();
  return { pos, v, u, r: u.clone().cross(v) };
}
// Where die d hovers, `off` units along screen-right from the row centre. Face dice: the face normal toward the camera
// and the face's `up` toward screen-up. Vertex dice (d4): the corner (normal) toward screen-up and `front` toward the
// camera, then the top leans LEAN toward the camera about the screen-right axis (seen from above, an edge toward the viewer).
function heldPose(d, faceIdx, off) {
  const { pos, v, u, r } = viewAxes(), f = d.m.faces[faceIdx];
  const n = new THREE.Vector3(...f.normal).normalize(), vtx = d.m.read === 'vertex', ref = f.up ?? f.front;
  const lu = ref ? new THREE.Vector3(...ref) : n.clone().cross(new THREE.Vector3(...(Math.abs(n.z) < 0.9 ? [0, 0, 1] : [1, 0, 0])));
  lu.addScaledVector(n, -lu.dot(n)).normalize();                          // reference direction, made exactly square to the normal
  const mk = (y, z) => new THREE.Matrix4().makeBasis(y.clone().cross(z), y, z);   // right-handed frame from two square axes
  const L = vtx ? mk(n, lu) : mk(lu, n);                                  // local frame: vertex y=corner z=front; face y=up z=normal
  const W = mk(u, v);                                                     // wanted frame: y -> screen up, z -> camera
  const q = new THREE.Quaternion().setFromRotationMatrix(W.multiply(L.invert()));
  if (vtx) q.premultiply(new THREE.Quaternion().setFromAxisAngle(r, LEAN));   // positive angle about right = top toward camera
  return { pos: pos.addScaledVector(r, off), q };
}
// Per die: offset along the row and held scale. A die's drawn width = 2 x tip (farthest vertex) x lift. In a row of 2+ the
// lift is capped at ROW_LIFT (the ball, lift 1.8 alone, would swamp its neighbours). The WHOLE row must fit the free screen
// area (rowRoom): spacing shrinks first (down to touching), then the size of everything (also when the tallest die is too
// tall for the band). The row stays centred on the area. One die: its own lift, centred, never shrunk.
const ROW_LIFT = 1.15;
function rowLayout() {
  if (hand.length === 1) return [{ off: 0, s: liftScale(hand[0]) }];
  const lf = hand.map((d) => Math.min(liftScale(d), ROW_LIFT)), w = hand.map((d, i) => 2 * d.m.tip * lf[i]);
  const gap = hand.map((d, i) => (i ? (d.entry === hand[i - 1].entry ? PAIR_GAP : ROW_GAP) : 0));
  const sumW = w.reduce((a, b) => a + b, 0), sumG = gap.reduce((a, b) => a + b, 0), room = rowRoom();
  const size = Math.min(1, room.h / Math.max(...w), room.w / sumW);               // size factor (1 = no shrink)
  const gf = sumG > 0 ? Math.max(0, Math.min(1, (room.w - sumW * size) / sumG)) : 1;   // spacing factor, shrunk before the size
  const x = [];
  let len = 0;
  hand.forEach((d, i) => { len += gap[i] * gf; x.push(len + w[i] * size / 2); len += w[i] * size; });
  return hand.map((d, i) => ({ off: x[i] - len / 2, s: lf[i] * size }));
}
// World size { w along screen-right, h along screen-up } at the row centre that fits `view`, symmetric about the row centre
// (the table centre is centred in the free area, so this is also the centre of the area).
function rowRoom() {
  const { pos, r, u } = viewAxes(), W = innerWidth, H = innerHeight, c = pos.clone().project(camera);
  const px = (c.x + 1) / 2 * W, py = (1 - c.y) / 2 * H;                            // row centre on screen (px)
  const perX = Math.abs(pos.clone().add(r).project(camera).x - c.x) / 2 * W;       // px per world unit along r / u
  const perY = Math.abs(pos.clone().add(u).project(camera).y - c.y) / 2 * H;
  const hw = Math.max(Math.min(px - view.l, view.r - px), 20), hh = Math.max(Math.min(py - view.t, view.b - py), 20);
  return { w: perX > 0 ? 2 * hw / perX : Infinity, h: perY > 0 ? 2 * hh / perY : Infinity };
}
function applyLift(k) {                         // k: 0 = resting pose, 1 = held row
  const e = smooth(k), row = rowLayout();
  hand.forEach((d, i) => {
    const it = lift.items[i], t = heldPose(d, it.face, row[i].off);
    d.g.position.lerpVectors(it.p0, t.pos, e);
    d.g.quaternion.slerpQuaternions(it.q0, t.q, e);
    d.g.scale.setScalar(1 + (row[i].s - 1) * e);
  });
  dirty = true;
}
function startLift() {
  lift = { phase: 'move', dir: 1, k: 0, t: 0, items: hand.map((d) => ({ p0: d.g.position.clone(), q0: d.g.quaternion.clone(), face: faceUp(d.g.quaternion, d.m.faces).index })) };
}
function dropLift() {                           // also the camera leaving the tray: waiting -> never starts, lifted -> back down
  if (lift?.phase === 'wait') lift = null;
  else if (lift && (lift.phase === 'held' || (lift.phase === 'move' && lift.dir > 0))) { lift.phase = 'move'; lift.dir = -1; }
}
function cancelLift() { if (lift) { for (const d of hand) d.g.scale.setScalar(1); lift = null; } }
function updateLift(dt) {
  if (!lift) return;
  if (lift.phase === 'wait') { lift.t += dt; if (lift.t >= LIFT_WAIT && rig.mode === 'tray') startLift(); else if (lift.t >= LIFT_WAIT) lift = null; return; }   // lift works in the tray view only
  if (lift.phase !== 'move') return;
  lift.k += lift.dir * dt / (reduceMq.matches ? 1e-3 : lift.dir > 0 ? LIFT_UP : LIFT_DOWN);
  if (lift.k >= 1) { lift.k = 1; lift.phase = 'held'; }
  if (lift.k <= 0) {
    hand.forEach((d, i) => { d.g.position.copy(lift.items[i].p0); d.g.quaternion.copy(lift.items[i].q0); d.g.scale.setScalar(1); });
    lift = null; dirty = true; return;
  }
  applyLift(lift.k);
}
btnLift.addEventListener('click', () => {
  liftOn = !liftOn; row(btnLift, 'Lift result', liftOn ? 'On' : 'Off'); btnLift.setAttribute('aria-pressed', String(liftOn));
  if (!liftOn && lift) { if (lift.phase === 'wait') lift = null; else dropLift(); }
});

// ---------- hand box: press to scoop, shake, release (any number of dice, one included) ----------
// Pressing the canvas (while idle) puts the dice into an invisible closed box under the pointer, in a separate physics world
// (physics.js makeHand). The box follows the pointer by velocity (stepHand), so the dice rattle against each other and the
// walls. Releasing reads every die's pose and speed from that world, adds the box's recent speed as the flick, and starts a
// normal free throw from them. A click (no movement) just drops the dice from the box. Server roll / Land on: no hand throw.
const ray = new THREE.Raycaster(), plane = new THREE.Plane(UP, -HAND_Y), ndc = new THREE.Vector2(), tmpH = new THREE.Vector3();
const TRAIL = 0.1;                            // window the box's speed is measured over (s); the flick cap is arena.flick (u/s)
const LIFT_MAX = 20;                          // the flick's upward part grows with its speed up to this (u/s): hard throws stay low
let hold = null;                               // { id, sim, tx, tz, acc, t, trail: [{ t, x, z }] } while state === 'holding'
const boxShadow = new THREE.Mesh(blobGeo, new THREE.MeshBasicMaterial({ map: blobTex, transparent: true, depthWrite: false, opacity: 0.22 }));
boxShadow.rotation.x = -Math.PI / 2; boxShadow.position.y = 0.012; boxShadow.visible = false; scene.add(boxShadow);

function toTable(e, out) {                     // e = anything with clientX/clientY; the pointer ray on the hand plane (HAND_Y above the felt)
  ndc.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  ray.setFromCamera(ndc, camera); plane.constant = -(arena.floorY + HAND_Y);
  return !!ray.ray.intersectPlane(plane, out);
}
// Box target = the pointer's point, kept far enough inside the throwing area that the whole box (and its dice) stays over the felt.
function aimHold(e) {
  if (!toTable(e, tmpH)) return;
  [hold.tx, hold.tz] = arena.clamp(tmpH.x, tmpH.z, hold.sim.s / 2 + 0.2);
}
// Scoop: the dice keep their drawn orientation (a lifted row: as floating, at normal size) and jump into the box at once.
function holdStart(e, id) {
  if (state !== 'idle' || !hand.length || propsMoving()) return false;
  if (hand.length > 1 && serverOn) { note('Server roll uses the Throw button (a decided result cannot be turned in the hand)'); return false; }   // relabel would be visible in hand
  if (hand.length === 1 && targetIdx() >= 0) { note('Land on uses the Throw button (a decided result cannot be turned in the hand)'); return false; }
  if (!toTable(e, tmpH)) return false;
  cancelLift(); endOrbits();
  const quats = hand.map((d) => { d.offQ.identity(); return d.g.quaternion.toArray(); });
  const defs = physDefs(), [x, z] = arena.clamp(tmpH.x, tmpH.z, handBox(defs).s / 2 + 0.2);
  const sim = makeHand(defs, quats, [x, arena.floorY + HAND_Y, z]);
  hold = { id, sim, tx: x, tz: z, acc: 0, t: 0, trail: [{ t: 0, x, z }] };
  state = 'holding'; syncUi(); releaseKeys();
  hand.forEach((d, i) => { const b = sim.dice[i].body; d.pp.copy(b.position); d.pq.set(b.quaternion.x, b.quaternion.y, b.quaternion.z, b.quaternion.w); });
  boxShadow.scale.setScalar((sim.s + 0.8) / 1.1); boxShadow.position.y = arena.floorY + 0.012; boxShadow.visible = true;
  showLine('Shake and release');
  return true;
}
// Release: poses and speeds from the hand world + the flick (box speed over the last TRAIL seconds, capped, a little upward),
// dice kept over the felt, then a normal free throw (no hidden run, no relabel). cancelled = no flick.
function holdEnd(cancelled) {
  if (state !== 'holding') return false;
  if (!cancelled && !grabLearned) { grabLearned = true; try { localStorage.setItem('vtt-dice.grabbed', '1'); } catch { /* not remembered */ } }
  const { sim, trail, t } = hold, last = trail[trail.length - 1], first = trail.find((s) => t - s.t <= TRAIL), dt = last.t - first.t;
  hold = null; boxShadow.visible = false;
  let vx = 0, vz = 0;
  if (!cancelled && dt > 0.008) { vx = (last.x - first.x) / dt; vz = (last.z - first.z) / dt; }
  const FLICK_MAX = arena.flick, speed = Math.hypot(vx, vz), k = speed > FLICK_MAX ? FLICK_MAX / speed : 1;
  // Lift only with a real flick: a still click or a cancel just drops the dice.
  const fl = [vx * k, speed > 0.05 ? 1 + Math.min(speed, FLICK_MAX, LIFT_MAX) * 0.12 : 0, vz * k];
  const specs = hand.map((d, i) => {
    const m = Math.max(0.5, d.m.tip + 0.05);   // per die: the 1.1 ball (radius ~0.55) must not start inside a wall (Big: a prop or the station)
    const b = sim.dice[i].body, v = [b.velocity.x + fl[0], b.velocity.y + fl[1], b.velocity.z + fl[2]], c = Math.min(1, arena.throwCap / (Math.hypot(...v) || 1));
    const [px, pz] = arena.clamp(b.position.x, b.position.z, m, true);
    return { pos: [px, Math.max(b.position.y, arena.floorY + d.m.h + 0.05), pz], quat: [b.quaternion.x, b.quaternion.y, b.quaternion.z, b.quaternion.w],
             vel: v.map((x) => x * c), ang: [b.angularVelocity.x, b.angularVelocity.y, b.angularVelocity.z] };
  });
  try { launchRoll(newSeed(), specs, hand.map(() => -1)); } catch (err) { failThrow(err); return false; }
  return true;
}

// ---------- input: decorations, hand box, table camera ----------
// One pointerdown goes to exactly one of: a decoration (drag), the hand box (tray in tray view), a tap on the dice station in table
// view (glide to the tray; a drag from there orbits), or the camera orbit. `owner` remembers which, per pointer, until it ends.
const plane2 = new THREE.Plane(UP, 0), owner = new Map();
function hitY(e, y, out) {                      // pointer ray on the horizontal plane at height y
  ndc.set((e.clientX / innerWidth) * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
  ray.setFromCamera(ndc, camera); plane2.constant = -y;
  return !!ray.ray.intersectPlane(plane2, out);
}
function overArea(e) {                          // the throwing area: Small = tray felt (a little margin) or the holder row; Big = the felt, not the station block
  if (arena.big) return !overStation(e) && hitY(e, arena.floorY, tmpH) && arena.inside(tmpH.x, tmpH.z, 0);
  if (overStation(e)) return true;              // Small: the whole tray block, wood rim included, so a near miss still grabs
  if (hitY(e, 0, tmpH) && arena.inside(tmpH.x, tmpH.z, -0.6)) return true;
  return hitY(e, SLOT_Y, tmpH) && Math.abs(tmpH.x) <= SLOT_X[9] + SLOT_W / 2 + 0.1 && tmpH.z >= SLOT_Z - SLOT_W / 2 - 0.1 && tmpH.z <= SLOT_Z + SLOT_W / 2 + 0.1;
}
function overStation(e) {
  return hitY(e, STATION.y, tmpH) && Math.abs(tmpH.x) <= STATION.x && tmpH.z >= STATION.z0 && tmpH.z <= STATION.z1;
}
const rigBusy = () => rig.mode === 'glide' || !!rig.busy;
function endOrbits() {                          // a throw starts: camera drags end (a later move must not leave the tray mid-throw)
  for (const [id, o] of owner) if (o.k === 'orbit' || o.k === 'tap') { rig.orbitUp(id); owner.delete(id); }
}
canvas.addEventListener('pointerdown', (e) => {
  if (rigBusy() || state === 'holding' || state === 'gliding') return;
  const id = e.pointerId, primary = e.pointerType !== 'mouse' || e.button === 0, x = e.clientX, y = e.clientY;
  let i;
  const still = state !== 'idle';               // decorations stay put while the dice roll or settle (Big: they are obstacles)
  const held = [...owner.values()].find((o) => o.k === 'prop');
  if (held && e.pointerType === 'touch' && props.spinnable) {                     // second finger while holding a miniature: twist turns it
    owner.set(id, { k: 'twist', a: Math.atan2(y - held.y, x - held.x) }); canvas.setPointerCapture(id); return;
  }
  if (primary && owner.size === 0 && !still && (i = props.pick(x, y)) >= 0) { props.dragStart(i, x, y); owner.set(id, { k: 'prop', x, y }); canvas.style.cursor = 'grabbing'; }
  // The hand box: in the throw view (tray pose), and in Big also straight from the table view (the felt fills it). Orbit then
  // starts on the rail or the room, or with the right / middle mouse button.
  else if (primary && owner.size === 0 && !grabOff && !propsMoving() && (rig.mode === 'tray' || (arena.big && rig.mode === 'table')) && state === 'idle' && overArea(e)) {
    if (!holdStart(e, id)) return;              // a note explained why: no grab and no orbit from the throwing area. Locked or another pointer busy: falls through to the camera
    owner.set(id, { k: 'hold' }); canvas.style.cursor = 'grabbing';
  } else {
    owner.set(id, rig.mode === 'table' && primary && overStation(e) ? { k: 'tap', x, y, t: performance.now() } : { k: 'orbit' });
    rig.orbitDown(id, x, y);
  }
  canvas.setPointerCapture(id);
});
canvas.addEventListener('contextmenu', (e) => e.preventDefault());   // right-drag orbits; no browser menu over the table
// Hover cursor (mouse only): a grab hand where a press grabs the dice or a decoration; prop picking is throttled (mesh raycast).
let hoverT = 0;
function hoverCursor(e) {
  if (e.pointerType !== 'mouse' || performance.now() - hoverT < 60) return;
  hoverT = performance.now();
  const dice = canGrab() && overArea(e), prop = !dice && state === 'idle' && !rigBusy() && props.pick(e.clientX, e.clientY) >= 0;
  canvas.style.cursor = dice || prop ? 'grab' : '';
}
const canGrab = () => !grabOff && state === 'idle' && hand.length > 0 && !decided() && !propsMoving() && !rigBusy() && (rig.mode === 'tray' || (arena.big && rig.mode === 'table'));
// Hand-throw lock (button beside Throw, key L): a press over the throwing area no longer grabs the dice (it moves a decoration or turns the
// camera); Throw / Space still throw.
// Not remembered: it is meant for a moment (moving miniatures without grabbing the dice by mistake).
const btnLock = $('grabLock');
function setGrabOff(on) {
  grabOff = !!on; btnLock.setAttribute('aria-pressed', String(grabOff));
  btnLock.title = grabOff ? 'Grabbing the dice is locked (L). Dragging the felt turns the camera' : 'Lock grabbing the dice (L)';
  note(grabOff ? 'Dice grab locked: dragging the felt turns the camera' : 'Hand throw on');
  syncUi();
}
btnLock.addEventListener('click', (e) => { setGrabOff(!grabOff); if (e.detail > 0) btnLock.blur(); });
addEventListener('keydown', (e) => {
  if (e.code === 'KeyL' && !e.repeat && !e.ctrlKey && !e.metaKey && !e.altKey && !['SELECT', 'INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) setGrabOff(!grabOff);
});
canvas.addEventListener('pointermove', (e) => {
  const o = owner.get(e.pointerId);
  if (!o) { hoverCursor(e); return; }
  if (o.k === 'prop') { o.x = e.clientX; o.y = e.clientY; props.dragMove(e.clientX, e.clientY); }
  else if (o.k === 'twist') {                                                     // angle change of the line finger 1 -> finger 2
    const held = [...owner.values()].find((v) => v.k === 'prop');
    if (!held) return;
    const a = Math.atan2(e.clientY - held.y, e.clientX - held.x);
    let da = a - o.a; da -= Math.round(da / (2 * Math.PI)) * 2 * Math.PI; o.a = a;
    props.turnBy?.(-da);                                                          // clockwise on screen = clockwise seen from above
  }
  else if (o.k === 'hold') { if (hold && e.pointerId === hold.id) aimHold(e); }
  else if (state !== 'holding') rig.orbitMove(e.pointerId, e.clientX, e.clientY);   // (a glide only tracks the pointer inside rig)
});
function endPointer(e, cancelled) {
  const o = owner.get(e.pointerId);
  if (!o) return;
  owner.delete(e.pointerId);
  if (o.k !== 'orbit' && o.k !== 'tap') canvas.style.cursor = '';
  if (o.k === 'twist') return;
  if (o.k === 'prop') props.dragEnd();
  else if (o.k === 'hold') { if (hold && e.pointerId === hold.id) holdEnd(cancelled); }
  else {
    rig.orbitUp(e.pointerId);
    // a short press without movement on the station = tap: go to the tray
    if (o.k === 'tap' && !cancelled && Math.hypot(e.clientX - o.x, e.clientY - o.y) < 6 && performance.now() - o.t < 600 && !rigBusy()) rig.toTray();
  }
}
canvas.addEventListener('pointerup', (e) => endPointer(e, false));
for (const ev of ['pointercancel', 'lostpointercapture']) canvas.addEventListener(ev, (e) => endPointer(e, true));
canvas.addEventListener('wheel', (e) => {
  e.preventDefault();
  const px = e.deltaY * (e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? innerHeight : 1);   // lines (Firefox) / pages -> pixels
  if (!rigBusy() && state !== 'holding' && state !== 'gliding') rig.wheel(px);
}, { passive: false });

// WASD / arrow keys pan the camera across the table (rig.setMove, the camera.js rig leaves the tray by itself), Home recentres.
// Ignored while a select / input has the focus or the hand box is held; every key is released on blur.
const MOVE = { KeyW: [0, 1], ArrowUp: [0, 1], KeyS: [0, -1], ArrowDown: [0, -1], KeyD: [1, 0], ArrowRight: [1, 0], KeyA: [-1, 0], ArrowLeft: [-1, 0] };
const keysDown = new Set();                    // held move keys (event.code)
function pushMove() {
  let x = 0, z = 0;
  for (const c of keysDown) { x += MOVE[c][0]; z += MOVE[c][1]; }
  rig.setMove(clampTo(x, 1), clampTo(z, 1));
}
function releaseKeys() { if (keysDown.size) { keysDown.clear(); pushMove(); } }
addEventListener('keydown', (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || hold || state === 'gliding' || ['SELECT', 'INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
  if (e.code === 'Home') { e.preventDefault(); rig.recenter(); }
  else if (MOVE[e.code]) { e.preventDefault(); if (!keysDown.has(e.code)) { keysDown.add(e.code); pushMove(); } }
});
addEventListener('keyup', (e) => { if (keysDown.delete(e.code)) pushMove(); });
addEventListener('blur', releaseKeys);

// Q / E turn a held miniature (left / right). props.js applies it only while a mini is being dragged; other props ignore it.
const spinKeys = new Set();
const pushSpin = () => props.setSpin?.((spinKeys.has('KeyQ') ? 1 : 0) - (spinKeys.has('KeyE') ? 1 : 0));
addEventListener('keydown', (e) => {
  if ((e.code !== 'KeyQ' && e.code !== 'KeyE') || e.ctrlKey || e.metaKey || e.altKey || ['SELECT', 'INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) return;
  if (props.spinnable) e.preventDefault();
  if (!spinKeys.has(e.code)) { spinKeys.add(e.code); pushSpin(); }
});
addEventListener('keyup', (e) => { if (spinKeys.delete(e.code)) pushSpin(); });
addEventListener('blur', () => { spinKeys.clear(); pushSpin(); });

// ---------- theme + Look at the table + Throw on buttons ----------
const showTheme = () => { row(btnTheme, 'Theme', THEMES[theme]); document.body.dataset.theme = theme; };   // data-theme: Dice drawer felt and wood
btnTheme.addEventListener('click', async () => {
  if (state !== 'idle') return;
  const k = Object.keys(THEMES), next = k[(k.indexOf(theme) + 1) % k.length];
  try {
    const got = await sceneInfo.setTheme(next);   // the theme actually shown
    if (got !== next) { note(`Could not load that table; kept ${THEMES[got] ?? THEMES[theme]}`); return; }
    theme = next; dirty = true;
  } catch (err) { console.error(err); note('Could not load the ' + THEMES[next] + ' table'); return; }
  try { localStorage.setItem('vtt-dice.theme', theme); } catch { /* not remembered */ }
  showTheme();
});
btnTable.addEventListener('click', () => { if (state !== 'idle' || rig.mode !== 'tray') return; dropLift(); rig.toTable(); });

// Throw on: Dice tray (arena 'small', the side tray) or Whole table (arena 'big', the vault felt). Only while idle. The camera first leaves the tray (a pose change would
// make it jump), then at the table view the arena changes, the dice go back to the holder and the tray pose is fitted again.
const showArea = () => { row(btnArea, 'Throw on', arena.big ? 'Whole table' : 'Dice tray'); btnArea.setAttribute('aria-pressed', String(arena.big)); };
function useArena(name) { arena = ARENAS[name]; setSun(); showArea(); dirty = true; }
function setArea(name) {                        // -> promise<boolean>: true when the table now has this size
  if (!ARENAS[name]) throw new Error('unknown table size ' + name);
  if (state !== 'idle' || rig.mode === 'glide') return Promise.resolve(false);
  if (ARENAS[name] === arena) return Promise.resolve(true);
  dropLift();
  return new Promise((done) => rig.toTable(() => {
    if (state !== 'idle') { done(false); return; }
    cancelLift(); useArena(name); restPose(); fitCamera();
    try { localStorage.setItem('vtt-dice.area', name); } catch { /* not remembered */ }
    done(true);
  }));
}
btnArea.addEventListener('click', () => setArea(arena.big ? 'small' : 'big'));

// ---------- frame limit (Settings): 30 / 60 fps or the display rate; remembered ----------
const FPS = { 30: 30, 60: 60, display: 0 };
let fpsMode = '60', lastDrawn = 0;
try { const f = localStorage.getItem('vtt-dice.fps'); if (f in FPS) fpsMode = f; } catch { /* no storage: keep 60 */ }
function setFps(v) {
  if (!(String(v) in FPS)) return false;
  fpsMode = String(v); row($('fpsCap'), 'Frame limit', fpsMode === 'display' ? 'Display' : fpsMode + ' fps');
  try { localStorage.setItem('vtt-dice.fps', fpsMode); } catch { /* not remembered */ }
  return true;
}
$('fpsCap').addEventListener('click', () => { const k = Object.keys(FPS); setFps(k[(k.indexOf(fpsMode) + 1) % k.length]); });

// ---------- controls (Settings): Auto = by device (a finger as the main pointer), Touch or Mouse; remembered ----------
// body.touch picks the help wording (index.html .k / .t), the grab hint and the joystick. Tablets count as touch, like phones.
const CONTROLS = { auto: 'Auto', touch: 'Touch', mouse: 'Mouse' }, fingerMq = matchMedia('(pointer: coarse)');
let controls = 'auto';
try { const c = localStorage.getItem('vtt-dice.controls'); if (c in CONTROLS) controls = c; } catch { /* no storage: auto */ }
const isTouch = () => controls === 'touch' || (controls === 'auto' && fingerMq.matches);
function applyControls() {
  const t = isTouch();
  document.body.classList.toggle('touch', t);
  row($('controls'), 'Controls', CONTROLS[controls]);
  elGrab.textContent = t ? 'Press and hold the tray to pick up the dice, shake, let go' : 'Hold the left button on the tray to grab the dice, shake, release';
  syncStick();
}
$('controls').addEventListener('click', () => {
  const k = Object.keys(CONTROLS); controls = k[(k.indexOf(controls) + 1) % k.length];
  try { localStorage.setItem('vtt-dice.controls', controls); } catch { /* not remembered */ }
  applyControls();
});
fingerMq.addEventListener('change', applyControls);   // e.g. a tablet docked to a keyboard and trackpad

// ---------- touch joystick: in the table view with touch controls; the thumb's offset from the centre pans like WASD ----------
// rig.setMove takes -1..1 per axis, so a light push moves slowly. A small dead zone keeps a resting thumb from drifting.
const pad = $('pad'), stick = $('stick'), STICK_DEAD = 0.12;
let stickId = null;
function stickAt(e) {
  const r = stick.getBoundingClientRect(), R = r.width / 2 - 8;            // how far the knob may travel
  let dx = e.clientX - (r.left + r.width / 2), dy = e.clientY - (r.top + r.height / 2);
  const n = Math.hypot(dx, dy); if (n > R) { dx *= R / n; dy *= R / n; }
  stick.style.setProperty('--sx', dx + 'px'); stick.style.setProperty('--sy', dy + 'px');
  let x = dx / R, z = -dy / R; const m = Math.hypot(x, z);                // screen up = forward
  if (hold || m < STICK_DEAD) x = z = 0;                                   // the hand box owns the view while dice are held
  else { const k = (m - STICK_DEAD) / (1 - STICK_DEAD) / m; x *= k; z *= k; }   // past the dead zone: 0..1 again
  rig.setMove(x, z);
}
function stickEnd() {
  if (stickId === null) return;
  stickId = null; stick.classList.remove('on'); stick.style.setProperty('--sx', '0px'); stick.style.setProperty('--sy', '0px'); rig.setMove(0, 0);
}
stick.addEventListener('pointerdown', (e) => {
  if (stickId !== null) return;
  e.preventDefault(); stickId = e.pointerId; stick.setPointerCapture(e.pointerId); stick.classList.add('on'); stickAt(e);
});
stick.addEventListener('pointermove', (e) => { if (e.pointerId === stickId) stickAt(e); });
for (const t of ['pointerup', 'pointercancel', 'lostpointercapture']) stick.addEventListener(t, (e) => { if (e.pointerId === stickId) stickEnd(); });
function syncStick() {                         // pad: only in the table view (not the tray view or a glide), parts as Settings say
  for (const k in padOn) $(k).hidden = !padOn[k];
  if (!padOn.stick) stickEnd();
  if (!padOn.turn) turnHold.end(true);
  if (!padOn.zoom) zoomHold.end(true);
  const show = isTouch() && rig.mode === 'table' && Object.values(padOn).some(Boolean);
  if (pad.hidden === show) { pad.hidden = !show; if (!show) { stickEnd(); zoomHold.end(true); turnHold.end(true); } }
}
// Hold buttons beside the stick (turn above, zoom under): smooth, not steps. While held the speed eases up to `rate` (units per
// second), on release back to 0. A press pushes for at least HOLD_MIN_MS, so a quick tap still moves a little.
const HOLD_EASE = 0.12, HOLD_MIN_MS = 120;      // ease time constant, s; shortest push
function holdButtons(ids, rate, apply) {        // ids: [[button id, direction]]; apply(amount) moves the camera by speed * dt
  const h = { dir: 0, v: 0, btn: null, held: false, until: 0 };
  h.end = (stop) => {                           // finger up: the push stops after HOLD_MIN_MS; stop (pad hidden): at once, no coasting
    h.held = false; h.btn?.classList.remove('on'); h.btn = null;
    if (stop) { h.dir = 0; h.v = 0; }
  };
  h.step = (dt) => {                            // from frame(): one small move per frame
    if (!h.dir && !h.v) return;
    if (!h.held && performance.now() >= h.until) h.dir = 0;
    h.v += (h.dir * rate - h.v) * (1 - Math.exp(-dt / HOLD_EASE));
    if (!h.dir && Math.abs(h.v) < rate * 0.003) { h.v = 0; return; }
    if (!rigBusy() && state !== 'holding' && state !== 'gliding') apply(h.v * dt);
  };
  for (const [id, dir] of ids) {
    const b = $(id);
    b.addEventListener('pointerdown', (e) => {
      e.preventDefault(); h.end(); h.btn = b; b.classList.add('on'); h.dir = dir; h.held = true; h.until = performance.now() + HOLD_MIN_MS;
    });
    for (const t of ['pointerup', 'pointercancel', 'pointerleave']) b.addEventListener(t, () => h.end());
  }
  return h;
}
const zoomHold = holdButtons([['zoomIn', -1], ['zoomOut', 1]], 600, (u) => rig.wheel(u));   // wheel units / s: ~1.8x distance per second
const turnHold = holdButtons([['turnL', -1], ['turnR', 1]], 1.6, (a) => rig.turn(a));       // rad / s: ~90 deg per second; left = the view turns left (the table swings right, as the arrow on the left icon)

// ---------- touch pad parts (Settings): joystick, turn buttons, zoom buttons, each on or off; remembered ----------
const padOn = { stick: true, turn: true, zoom: true };                  // keys = element ids in #pad
try { const v = JSON.parse(localStorage.getItem('vtt-dice.pad')); for (const k in padOn) if (typeof v?.[k] === 'boolean') padOn[k] = v[k]; } catch { /* defaults */ }
function showPad() { for (const b of document.querySelectorAll('[data-pad]')) row(b, b.querySelector('.rl').textContent, padOn[b.dataset.pad] ? 'On' : 'Off'); }
for (const b of document.querySelectorAll('[data-pad]')) b.addEventListener('click', () => {
  padOn[b.dataset.pad] = !padOn[b.dataset.pad];
  try { localStorage.setItem('vtt-dice.pad', JSON.stringify(padOn)); } catch { /* not remembered */ }
  showPad(); syncStick();
});
showPad();
applyControls();

// ---------- main loop ----------
let lastMode = rig.mode, lastPm = false, lastT = 0, ema = 16.7, jsEma = 0, wasIdle = true, hudT = 0, lastHud = '';
const tmpA = new THREE.Vector3(), tmpP = new THREE.Vector3(), tmpQ = new THREE.Quaternion();
// Remember each body's pose before a step, and draw the dice between that pose and the current one (a = 0..1).
function keepPrev(s) {
  s.dice.forEach(({ body: b }, i) => { hand[i].pp.copy(b.position); hand[i].pq.set(b.quaternion.x, b.quaternion.y, b.quaternion.z, b.quaternion.w); });
}
function drawBodies(s, a) {
  s.dice.forEach(({ body: b }, i) => {
    const d = hand[i];
    curQ.set(b.quaternion.x, b.quaternion.y, b.quaternion.z, b.quaternion.w);
    tmpA.set(b.position.x, b.position.y, b.position.z);
    placeDie(d, tmpP.copy(d.pp).lerp(tmpA, a), tmpQ.copy(d.pq).slerp(curQ, a));
  });
}
function traceNow(s) {                                                    // test hook: one trace entry (see window.dice.trace)
  if (window.dice.trace) window.dice.trace.push({ s, v: hand.some((d) => inView(d.g.position, 0.6 * d.m.scale)), o: hand.map((d) => d.offQ.toArray().map((n) => +n.toFixed(3)).join(',')).join('|') });
}
function frame(now) {
  requestAnimationFrame(frame);
  const cap = FPS[fpsMode];
  if (cap) {                                    // skipped browser frames do no work and leave lastT alone, so dt stays real time
    const iv = 1000 / cap;
    if (now - lastDrawn < iv * 0.75) return;    // too soon: skip this browser frame (a quarter frame of slack for refresh jitter)
    lastDrawn += iv;                            // next slot on a fixed schedule, so the average rate is the cap on any refresh rate
    if (now - lastDrawn > iv) lastDrawn = now;  // fell behind (slow frame, hidden tab): restart the schedule
  }
  const dt = Math.min((now - lastT) / 1000, 0.1); lastT = now;
  const t0 = performance.now();

  if (state === 'rolling' && sim) {
    acc += dt;                                                            // fixed timestep: run whole steps, keep the remainder
    for (let n = 0; acc >= DT && !sim.done && n < 6; n++) { keepPrev(sim); stepOnce(sim); acc -= DT; }   // at most 6 steps a frame
    acc = Math.min(acc, DT);                                              // cap hit: drop the backlog (slower playback, same steps in the same order)
    if (sim.done) finishRoll(); else drawBodies(sim, acc / DT);           // draw between the last two steps
  } else if (state === 'holding') {
    const H = hold;
    H.acc += dt;                                                          // same fixed timestep for the hand world
    for (let n = 0; H.acc >= DT && n < 4; n++) {                          // at most 4 steps a frame
      keepPrev(H.sim); stepHand(H.sim, H.tx, H.tz, arena.box); H.acc -= DT; H.t += DT;
      H.trail.push({ t: H.t, x: H.sim.box.position.x, z: H.sim.box.position.z });
      while (H.trail[0].t < H.t - 2 * TRAIL) H.trail.shift();
    }
    H.acc = Math.min(H.acc, DT);                                          // cap hit: drop the backlog so a slow frame never snowballs
    drawBodies(H.sim, H.acc / DT);
    boxShadow.position.x = H.sim.box.position.x; boxShadow.position.z = H.sim.box.position.z;
  } else if (state === 'settling') {
    tween.t = Math.min(1, tween.t + dt / tween.dur);
    const e = tween.kind === 'yaw' ? 1 - Math.pow(1 - tween.t, 3) : tween.t * tween.t * (3 - 2 * tween.t);   // yaw: ease-out
    for (const w of tween.list) setTween(w, e);
    if (tween.t >= 1) tween.next();
  }

  if (state === 'idle') updateLift(dt);
  zoomHold.step(dt); turnHold.step(dt);                                   // touch zoom / turn buttons (smooth; idle = early return)
  if (rig.update(dt)) dirty = true;                                       // camera glide / orbit
  if (props.step(dt)) dirty = true;                                       // dragged decorations
  if (sceneInfo.update(dt)) dirty = true;                                 // flames
  if (glints.length && stepGlints(dt)) dirty = true;                       // natural 20 / 1 glint on the die
  if (rig.mode !== lastMode) { lastMode = rig.mode; syncUi(); syncStick(); }   // Throw, Look at the table and the joystick follow the camera mode
  const pm = propsMoving(); if (pm !== lastPm) { lastPm = pm; syncUi(); }   // Throw follows the props (Big table)
  const active = dirty || state === 'rolling' || state === 'holding' || state === 'settling';
  if (active) {
    for (const { g, blob, m } of hand) {                                  // fake shadow follows its die, fades with height
      if (!blob.visible) continue;
      blob.position.x = g.position.x; blob.position.z = g.position.z; blob.position.y = g.position.z > arena.holderZ + 0.3 ? SLOT_Y + 0.01 : arena.floorY + 0.01;   // holder floor / felt
      blob.scale.setScalar((1 + g.position.y * 0.25) * m.scale); blob.material.opacity = 0.9 / (1 + g.position.y * 0.7);
    }
    traceNow(state);
    renderer.render(scene, camera); dirty = false;
    if (wasIdle) wasIdle = false;                                         // first frame after idle has a long dt: skip it
    else { ema += (dt * 1000 - ema) * 0.1; jsEma += (performance.now() - t0 - jsEma) * 0.1; }
  } else wasIdle = true;

  if (DEBUG && now - hudT > 250) {
    hudT = now;
    const txt = `${(1000 / ema).toFixed(0)} fps | ${ema.toFixed(1)} ms/frame | js ${jsEma.toFixed(1)} ms` + (active ? '' : ' | idle');
    if (txt !== lastHud) { elHud.textContent = txt; lastHud = txt; }
  }
}

// ---------- test hooks (used by the verification script, harmless otherwise) ----------
// Single-die getters (h, tip, sphere, hull, pose) describe the first die of the handful.
const first = () => hand[0]?.m;
window.dice = {
  fast: false, breakReplay: false, last: null,
  get state() { return state; },
  get die() { return hand.length === 1 ? kinds[0] : handName(); },   // 'd8', 'ball', or '2d6 + d100' for a handful
  get hand() { return [...kinds]; },
  get h() { return first()?.h; },               // centre-to-face distance the physics uses (tests build their own sims)
  get tip() { return first()?.tip; },           // farthest model vertex (hull corners are trimmed to it)
  get sphere() { return first()?.sphere; },     // true for the d100 ball (sphere physics shape)
  get hull() { return first()?.hull; },         // scaled physics shape {verts, faces} (tests build their own sims)
  setDie,                                       // (kind) -> promise<boolean>; a handful of one; only works when idle
  setHand,                                      // ([...kinds]) -> promise<boolean>; e.g. ['d6', 'd6', 'd8', 'd100', 'ball']; only when idle
  get tex() { return tex; },                    // texture tier key: 'full' | 'high' | 'light'
  setTex,                                       // ('full'|'high'|'light') -> promise<boolean>; same path as the button; false when not idle / unknown
  get tally() { return structuredClone(tally); },   // copy of { kind: { shownValue: count } } (free throws only)
  resetTally,                                   // (all) -> clears the kind shown in the panel, or every kind when all is true; no confirm()
  throwTo(no, seed) {                           // one die: no = shown value to land on (d10 zero face = 10); 0/undefined = free
    if (hand.length !== 1) throw new Error('throwTo needs a handful of one die; use throwHand');
    const i = no ? hand[0].m.faces.findIndex((f) => val(f) === no) : -1;
    if (no && i < 0) throw new Error(`${kinds[0]} has no face ${no}`);
    const s = seed ?? newSeed();
    selTarget.value = i >= 0 ? String(i) : 'free'; startThrow(s, () => [i]);
  },
  throwHand(seed, serverRoll = false) {         // whole handful; serverRoll = random target per die (see last.dice[].want, last.ok)
    if (!hand.length) throw new Error('empty handful');
    throwNow(seed ?? newSeed(), !!serverRoll);
  },
  pose: () => {
    const p = (d) => ({ q: d.g.quaternion.toArray(), p: d.g.position.toArray(), s: d.g.scale.x });
    return { ...p(hand[0]), faces: first().faces, dice: hand.map(p), cam: { p: camera.position.toArray(), up: new THREE.Vector3(0, 1, 0).applyQuaternion(camera.quaternion).toArray() } };
  },
  hand2: {                                      // hand box with screen coordinates (px), same code as the pointer events
    start: (x, y) => holdStart({ clientX: x, clientY: y }, -1),                 // -> true when the dice were scooped (idle, free)
    move: (x, y) => { if (hold && hold.id === -1) aimHold({ clientX: x, clientY: y }); },
    end: () => !!hold && hold.id === -1 && holdEnd(false),                       // release with the flick; the throw starts (state 'rolling')
    info: () => hold && { box: hold.sim.box.position.toArray(), s: hold.sim.s, hh: hold.sim.hh, resets: hold.sim.resets || 0, t: hold.t, dice: hold.sim.dice.map((d) => d.body.position.toArray()) },
  },
  get lift() { return lift ? lift.phase + ':' + lift.k : 'none'; },
  items: { reset: () => props.reset(), setGroup: (g, on) => { props.setGroup(g, on); saveItems(); syncItems(); dirty = true; }, get groups() { return props.groups; } },
  ui: (on) => { if (on !== undefined) setUi(on); return uiOn; },   // true = panels shown
  fpsCap: (v) => { if (v !== undefined) setFps(v); return fpsMode; },   // '30' | '60' | 'display'; same path as the Settings button
  rig, props, sceneInfo,                        // camera rig (mode, toTray/toTable...), decorations, scene (theme, layout) for checks
  trace: null,                                  // set to [] to record {state, any die inView, offsets per die '|'-joined} per drawn frame
  get area() { return arena.name; },            // 'small' | 'big'
  setArea,                                      // ('small'|'big') -> promise<boolean>; same path as the button (idle only; the camera leaves the tray first)
  physArena: () => arena.phys(),                // the arena description the next throw would use (Big: props snapshot)
  selfTest(n = 200) {                          // determinism check for the current handful on the current arena: same throw twice -> same bits
    const defs = physDefs(), ar = arena.phys(), hists = hand.map((d) => Array(d.m.faces.length).fill(0)), one = hand.length === 1;
    let bad = 0, steps = 0; const t0 = performance.now();
    for (let s = 1; s <= n; s++) {
      const a = runHeadless(handSpecs(s), defs, ar), b = runHeadless(handSpecs(s), defs, ar);
      if (a.steps !== b.steps || a.dice.some((x, i) => x.face !== b.dice[i].face || x.quat.some((v, k) => v !== b.dice[i].quat[k]))) bad++;
      a.dice.forEach((x, i) => hists[i][x.face]++); steps += a.steps;
    }
    const syms = hand.map((d) => (d.m.sphere ? 'any' : symsFor(d.m.faces).length));
    return { die: window.dice.die, syms: one ? syms[0] : syms, runs: n, mismatches: bad, hist: one ? hists[0] : hists,
             msPerRun: (performance.now() - t0) / (2 * n), avgSimSeconds: steps / n / 120 };
  },
  // Settle-time check for the current handful, n hidden throws (seeds 1..n): 'free' = the Throw button's launch, 'hand' =
  // scoop at a seeded spot, shake 1 s, flick in a seeded direction (as holdEnd builds it). Seconds are simulated time.
  bench(n = 100, mode = 'free') {
    const defs = physDefs(), secs = [], ar = arena.phys();
    let throwsTilted = 0, tilted = 0, stops = 0;
    for (let s = 1; s <= n; s++) {
      let specs;
      if (mode === 'hand') {
        const r = mulberry32(s), [sx, sz] = arena.spot(r), at = [sx, arena.floorY + HAND_Y, sz];
        const sim = makeHand(defs, hand.map(() => randomQuat(r)), at);
        for (let k = 0; k < 120; k++) stepHand(sim, at[0] + (Math.floor(k / 6) % 2 ? 0.8 : -0.8), at[2], arena.box);
        const FLICK_MAX = arena.flick, a = r() * 2 * Math.PI, fl = [Math.cos(a) * FLICK_MAX, 1 + Math.min(FLICK_MAX, LIFT_MAX) * 0.12, Math.sin(a) * FLICK_MAX];
        specs = hand.map((d, i) => {
          const m = Math.max(0.5, d.m.tip + 0.05), b = sim.dice[i].body;
          const v = [b.velocity.x + fl[0], b.velocity.y + fl[1], b.velocity.z + fl[2]], c = Math.min(1, arena.throwCap / (Math.hypot(...v) || 1));
          const [px, pz] = arena.clamp(b.position.x, b.position.z, m, true);
          return { pos: [px, Math.max(b.position.y, arena.floorY + d.m.h + 0.05), pz],
                   quat: [b.quaternion.x, b.quaternion.y, b.quaternion.z, b.quaternion.w], vel: v.map((x) => x * c), ang: [b.angularVelocity.x, b.angularVelocity.y, b.angularVelocity.z] };
        });
      } else specs = handSpecs(s);
      const res = runHeadless(specs, defs, ar);
      if (res.steps >= MAX_STEPS && window.dice.why && window.dice.why.length < 3) {   // why = [] collects up to 3 stuck throws
        const sim = makeSim(defs, ar); launch(sim, specs);
        while (!sim.done) stepOnce(sim);
        const r2 = (v) => v.map((x) => +x.toFixed(2));
        window.dice.why.push({ seed: s, dice: sim.dice.map((d) => ({ p: r2(d.body.position.toArray()), v: +d.body.velocity.length().toFixed(2),
          w: +d.body.angularVelocity.length().toFixed(2), dot: d.sphere ? 1 : +faceUp(d.body.quaternion, d.faces).dot.toFixed(3), calm: d.calm, quiet: d.quiet })) });
      }
      const tl = res.dice.filter((x) => x.tilted).length;
      secs.push(res.steps / 120); tilted += tl; if (tl) throwsTilted++; if (res.steps >= MAX_STEPS) stops++;
    }
    secs.sort((a, b) => a - b);
    const f = (x) => +x.toFixed(2);
    return { die: window.dice.die, mode, runs: n, avgSec: f(secs.reduce((a, b) => a + b, 0) / n), p90Sec: f(secs[Math.floor(n * 0.9) - 1]),
             maxSec: f(secs[n - 1]), throwsWithTiltedPct: Math.round(100 * throwsTilted / n), tiltedPerThrow: f(tilted / n), stopsAtLimit: stops };
  },
};

// ---------- go ----------
{ let a = 'small'; try { const s = localStorage.getItem('vtt-dice.area'); if (ARENAS[s]) a = s; } catch { /* no storage: keep the default */ } useArena(a); }
setQuality(true);                             // shadows on by default; the button turns them off for weak phones
showTex(); showTheme(); showRoom(); setFps(fpsMode);
requestAnimationFrame(frame);
renderTally();
loadHand(['d8']).then(() => resize()).catch((err) => { elResult.textContent = 'Could not load the die: ' + err.message; console.error(err); });
