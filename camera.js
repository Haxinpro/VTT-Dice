// Orbit camera rig for the table scene: orbit / zoom around a look target that WASD (setMove) pans across the table
// (clamped to panRadius), and an eased glide between the table view and the fixed tray pose. main.js owns the projection (fov, aspect, setViewOffset).
import * as THREE from 'three';

const DEG = Math.PI / 180, LEAVE_PX = 8;
const smooth = (s) => s * s * (3 - 2 * s);
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));

export function makeRig(camera, opts = {}) {
  const tableTarget = (opts.tableTarget || new THREE.Vector3(0, -1, -23.1)).clone();
  const s0 = { yaw: 0, pitch: 40 * DEG, dist: 62, ...opts.start };
  const lim = { pitchMin: 12 * DEG, pitchMax: 80 * DEG, distMin: 6, distMax: 75, ...opts.limits };
  const glideTime = opts.glideTime ?? 0.8, onLeaveTray = opts.onLeaveTray || (() => {});
  const instant = opts.instant || (() => false);            // read live (reduced motion can change): glides then finish in one frame
  const dur = (t) => (instant() ? 1e-3 : t);
  const panR = opts.panRadius ?? 21, PAN_SPEED = 0.9, RECENTER_TIME = 0.5;
  let yaw = s0.yaw, pitch = clamp(s0.pitch, lim.pitchMin, lim.pitchMax), dist = clamp(s0.dist, lim.distMin, lim.distMax);
  let mode = 'table', moved = true;                         // first update() draws the start pose
  const trayPos = new THREE.Vector3(), trayTgt = new THREE.Vector3(); let hasTray = false;
  const curTgt = tableTarget.clone();                       // what the camera looks at right now
  const panTgt = tableTarget.clone();                       // table-mode look target (panned); y stays fixed
  let mx = 0, mz = 0, rc = null;                            // held move input; recenter glide { t, from }
  let g = null;                                             // glide: { dest, t, from, fromTgt, dones }
  const pts = new Map(); let pinch0 = 0, dist0 = 0;         // pointers: id -> { x, y, sx, sy }

  const tablePos = (out) => out.set(Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch)).multiplyScalar(dist).add(panTgt);
  function aim(pos, tgt) {                                  // put the camera at pos looking at tgt
    camera.position.copy(pos); curTgt.copy(tgt);
    camera.updateMatrixWorld(); camera.lookAt(tgt); camera.updateMatrixWorld(); moved = true;
  }
  const _p = new THREE.Vector3();
  const applyTable = () => aim(tablePos(_p), panTgt);  // table mode pose from yaw / pitch / dist

  // Start a glide to 'tray' or 'table' from wherever the camera is now; done() runs on arrival.
  function glide(dest, done) {
    if (mode === dest) { if (done) done(); return; }
    if (dest === 'tray' && !hasTray) { if (done) done(); return; }
    if (g && g.dest === dest) { if (done) g.dones.push(done); return; }   // same target: just add the callback
    g = { dest, t: 0, from: camera.position.clone(), fromTgt: curTgt.clone(), dones: done ? [done] : [] };
    mode = 'glide';
  }
  const _a = new THREE.Vector3(), _b = new THREE.Vector3(), _c = new THREE.Vector3();
  function stepGlide(dt) {                                  // advance the glide: eased lerp plus an arc lift
    const toTray = g.dest === 'tray';
    const to = toTray ? trayPos : tablePos(_a), tgt = toTray ? trayTgt : panTgt;
    g.t += dt; const s = Math.min(1, g.t / dur(glideTime)), e = smooth(s);
    _b.copy(g.from).lerp(to, e);
    _b.y += 0.1 * g.from.distanceTo(to) * Math.sin(Math.PI * e);   // lift ~10 % of the travel mid-way: clears the rail
    aim(_b, _c.copy(g.fromTgt).lerp(tgt, e));
    if (s < 1) return;
    aim(to, tgt);                                           // land exactly
    const d = g.dones; mode = g.dest; g = null;
    for (const f of d) f();
    if (mode === 'tray' && (mx || mz)) leave();             // a move key still held on arrival: carry on out of the tray
  }

  applyTable();
  const orbit = (p, x, y) => { yaw -= (x - p.x) * 0.008; pitch = clamp(pitch + (y - p.y) * 0.006, lim.pitchMin, lim.pitchMax); applyTable(); };
  function leave() { onLeaveTray(); glide('table'); }       // drag / zoom-out in the tray: back to the table
  const clampPan = () => {                                  // keep panTgt within panR (horizontal) of tableTarget
    const dx = panTgt.x - tableTarget.x, dz = panTgt.z - tableTarget.z, d = Math.hypot(dx, dz);
    if (d > panR) { panTgt.x = tableTarget.x + dx * panR / d; panTgt.z = tableTarget.z + dz * panR / d; }
  };
  function pan(dt) {                                        // move panTgt in the camera's yaw frame
    const fx = -Math.sin(yaw), fz = -Math.cos(yaw);         // forward = horizontal look direction; right = (-fz, fx)
    let vx = fx * mz - fz * mx, vz = fz * mz + fx * mx;
    const n = Math.hypot(vx, vz); if (n > 1) { vx /= n; vz /= n; }   // diagonals are not faster
    const k = PAN_SPEED * dist * dt;
    panTgt.x += vx * k; panTgt.z += vz * k; clampPan(); applyTable();
  }
  const atCenter = () => panTgt.x === tableTarget.x && panTgt.z === tableTarget.z;
  const pinchDist = () => { const [a, b] = [...pts.values()]; return Math.hypot(a.x - b.x, a.y - b.y) || 1; };

  return {
    get mode() { return mode; },
    get busy() { return mode === 'glide'; },
    get yaw() { return yaw; }, get pitch() { return pitch; }, get dist() { return dist; },
    get target() { return curTgt.clone(); },
    // Held move keys: x = A/D strafe, z = W/S forward (-1..1). Panning runs in update(); from the tray it first leaves it.
    setMove(x, z) {
      mx = clamp(x, -1, 1); mz = clamp(z, -1, 1);
      if ((mx || mz) && mode === 'tray') leave();
    },
    // Glide the look target back to tableTarget (yaw / pitch / dist kept); from the tray it leaves it onto the centre.
    recenter() {
      if (mode === 'tray') { panTgt.copy(tableTarget); rc = null; leave(); return; }
      if (atCenter()) return;
      if (mode === 'glide') { panTgt.copy(tableTarget); return; }   // the running glide lands on the centre
      rc = { t: 0, from: panTgt.clone() };
    },
    // Tray camera pose from main's fitCamera (every resize); applied at once while in tray mode.
    setTrayPose(pos, target) {
      trayPos.copy(pos); trayTgt.copy(target); hasTray = true;
      if (mode === 'tray') aim(trayPos, trayTgt);
    },
    toTray: (done) => glide('tray', done),
    toTable: (done) => glide('table', done),
    orbitDown(id, x, y) {
      pts.set(id, { x, y, sx: x, sy: y }); pinch0 = 0;
    },
    orbitMove(id, x, y) {
      const p = pts.get(id); if (!p) return;
      if (mode === 'glide') { p.x = x; p.y = y; return; }   // tracked only: the drag orbits after the glide
      if (mode === 'tray') {
        if (pts.size === 1 && Math.hypot(x - p.sx, y - p.sy) > LEAVE_PX) { p.x = x; p.y = y; leave(); return; }
        p.x = x; p.y = y; return;
      }
      if (pts.size === 1) orbit(p, x, y);
      else if (pts.size === 2) {                            // pinch zoom by the distance ratio, no rotation
        p.x = x; p.y = y;
        const d = pinchDist();
        if (!pinch0) { pinch0 = d; dist0 = dist; }
        else { dist = clamp(dist0 * pinch0 / d, lim.distMin, lim.distMax); applyTable(); }
        return;
      }
      p.x = x; p.y = y;
    },
    orbitUp(id) {
      pts.delete(id); pinch0 = 0;
      for (const p of pts.values()) { p.sx = p.x; p.sy = p.y; }   // the remaining finger starts a fresh drag
    },
    // Turn the view around the look target by a radians (touch turn buttons); table mode only, like a sideways orbit drag.
    turn(a) { if (mode !== 'table') return; yaw += a; applyTable(); },
    wheel(deltaY) {
      if (mode === 'glide') return;
      if (mode === 'tray') { if (deltaY > 0) leave(); return; }
      dist = clamp(dist * Math.exp(deltaY * 0.001), lim.distMin, lim.distMax); applyTable();
    },
    // Advance the glide; true when the camera moved since the last call (input included).
    update(dt) {
      dt = Math.min(dt, 0.1);
      if (g) stepGlide(dt);
      if (mode !== 'table') rc = null;                      // a glide or the tray cancels a recenter
      else if (mx || mz) { rc = null; pan(dt); }            // keys win over a running recenter
      else if (rc) {
        rc.t += dt; const s = Math.min(1, rc.t / dur(RECENTER_TIME));
        panTgt.copy(rc.from).lerp(tableTarget, smooth(s)); panTgt.y = tableTarget.y;
        if (s >= 1) rc = null;
        applyTable();
      }
      const m = moved; moved = false; return m;
    },
  };
}
