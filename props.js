// props.js - drag-and-drop decorations and miniatures with their own small cannon world (never the dice world). Statics: the vault
// felt (hexagon), the rail ring (6 boxes), the dice station block and the room floor. Props are dynamic bodies that start asleep, so
// the layout stays as placed until something touches them. Dragging drives a body by velocity (like main.js's hand box), which
// gives a natural throw on release; the prop is held upright, a little above the surface under the pointer.
// Cup holders (layout.holders: sunk seats in the rail): a prop standing in one is SEATED = a kinematic body at rest, so the solid
// rail collider around the seat cannot push it out. Released near a free holder, a prop eases into it and is seated again.
// Units: demo units (1 = ~2.2 cm, a candle is ~1.2 tall). Gravity is 40 u/s^2: real gravity would be ~450 u/s^2 (a candle drops
// in 0.1 s and looks like a glitch); 40 gives a visible, weighty fall like the dice world (55, for 0.9-unit dice).

const GRAVITY = 40;
const FIXED = 1 / 60, MAX_SUB = 4;
const LIFT = 1.5;                       // held height of the prop base above the surface
const FOLLOW = 16;                      // drag spring: velocity = error * FOLLOW (about 60 ms to catch up)
const MAX_DRAG_V = 80, MAX_THROW_V = 35;
const DENSITY = 1.5;                    // mass = volume * DENSITY
const HINT = 0.4;                       // held height of the base above the rim while over a free holder it fits
const SNAP_R = 0.8, SNAP_FIT = 0.5;     // seat when the base is within holder r + SNAP_R and the prop radius <= r + SNAP_FIT (handles may overhang)
const QUIET_MAX = 4;                   // seconds a prop may stay awake (not held) before it is put to rest
const SNAP_T = 0.2;                     // seconds to ease into the holder

// sceneInfo = { layout, props: [{ name, object, shape, group, light? }], holders: [{ pos: [x, seatY, z], r }] } from scene.js; optional sceneInfo.canvas (default: the first canvas).
export function makeProps(THREE, CANNON, scene, camera, sceneInfo) {
  const { layout } = sceneInfo, col = layout.colliders;
  const [cx, , cz] = layout.tableCenter;
  const railTop = col.railTop, felt = col.vaultFelt, vA = col.vaultApothem, oA = col.outerApothem;
  const floorY = col.floor ?? -32.5;
  const st = col.station, SX = st.x, SZ = st.z;
  const canvas = sceneInfo.canvas ?? sceneInfo.renderer?.domElement ?? document.querySelector('canvas');

  const world = new CANNON.World({ gravity: new CANNON.Vec3(0, -GRAVITY, 0) });
  world.allowSleep = true;
  world.defaultContactMaterial.friction = 0.4;
  world.defaultContactMaterial.restitution = 0.1;
  world.solver.iterations = 12;

  // ---------- static colliders ----------
  const fixed = (shape, x, y, z, yaw = 0) => {
    const b = new CANNON.Body({ mass: 0, shape });
    b.position.set(x, y, z); b.quaternion.setFromAxisAngle(new CANNON.Vec3(0, 1, 0), yaw);
    world.addBody(b); return b;
  };
  const TH = 4;                                                                   // thick enough that nothing tunnels through
  // Vault felt: 6-sided prism (cannon's Cylinder with 6 segments has a corner on +z, so turn it 30 deg: a flat side faces +z).
  const R = vA / Math.cos(Math.PI / 6);
  fixed(new CANNON.Cylinder(R, R, TH, 6), cx, felt - TH / 2, cz, Math.PI / 6);
  // Rail: one box per side between the vault and outer apothem, long enough to cover the outer corners.
  const railH = railTop - felt + TH, railLen = oA * Math.tan(Math.PI / 6);        // half the outer side length
  for (let k = 0; k < 6; k++) {
    const a = k * Math.PI / 3, mid = (vA + oA) / 2;                               // side k faces direction (sin a, cos a)
    fixed(new CANNON.Box(new CANNON.Vec3(railLen + 0.05, railH / 2, (oA - vA) / 2)),
      cx + Math.sin(a) * mid, railTop - railH / 2, cz + Math.cos(a) * mid, a);
  }
  // Station block (tray + holder): solid from below the vault felt up to the rail top.
  fixed(new CANNON.Box(new CANNON.Vec3((SX[1] - SX[0]) / 2, (railTop - felt + TH) / 2, (SZ[1] - SZ[0]) / 2)),
    (SX[0] + SX[1]) / 2, railTop - (railTop - felt + TH) / 2, (SZ[0] + SZ[1]) / 2);
  fixed(new CANNON.Box(new CANNON.Vec3(300, 3, 300)), cx, floorY - 3, cz);        // room floor

  // ---------- props ----------
  const UP = new CANNON.Vec3(0, 1, 0);
  const items = sceneInfo.props.map((p) => {
    const s = p.shape, box = s.type === 'box';
    const hx = box ? s.x / 2 : s.r, hy = (box ? s.y : s.h) / 2, hz = box ? s.z / 2 : s.r;
    const shape = box ? new CANNON.Box(new CANNON.Vec3(hx, hy, hz)) : new CANNON.Cylinder(s.r, s.r, s.h, 10);
    const vol = box ? s.x * s.y * s.z : Math.PI * s.r * s.r * s.h;
    const body = new CANNON.Body({ mass: Math.max(0.05, vol * DENSITY), shape, linearDamping: 0.05, angularDamping: 0.3 });
    body.allowSleep = true; body.sleepSpeedLimit = 0.3; body.sleepTimeLimit = 0.5;
    const o = p.object, mass = body.mass;
    body.quaternion.set(o.quaternion.x, o.quaternion.y, o.quaternion.z, o.quaternion.w);
    body.position.set(o.position.x, o.position.y + hy, o.position.z);           // body centre = base centre + half height
    world.addBody(body);
    body.sleep();                                                                // stays exactly as the layout placed it
    return { obj: o, body, hy, rad: Math.max(hx, hz), mass, group: p.group ?? 'other', light: p.light, on: true,
      home: body.position.clone(), homeQ: body.quaternion.clone(), homeSeat: null, seat: null, snap: null, ghost: false, was: false };
  });

  // ---------- cup holders ----------
  const holders = (sceneInfo.holders ?? layout.holders ?? []).map((h) => ({ x: h.pos[0], y: h.pos[1], z: h.pos[2], r: h.r, occ: null }));
  const twist = (q) => 2 * Math.atan2(q.y, q.w);                                // turn about Y of a quaternion
  const qTo = new CANNON.Quaternion();
  function kin(it, on) {                                                        // kinematic (seated, mass 0) <-> dynamic
    const b = it.body;
    b.type = on ? CANNON.Body.KINEMATIC : CANNON.Body.DYNAMIC; b.mass = on ? 0 : it.mass;
    b.fixedRotation = false; b.updateMassProperties();
    b.velocity.setZero(); b.angularVelocity.setZero();
  }
  function seat(it, h, yaw) {                                                   // upright in holder h, at rest
    const b = it.body;
    it.seat = h; h.occ = it; it.snap = null; kin(it, true);
    b.position.set(h.x, h.y + it.hy, h.z); b.quaternion.setFromAxisAngle(UP, yaw);
    b.aabbNeedsUpdate = true; b.sleep();
  }
  function unseat(it) {                                                         // out of its holder: dynamic, ignores the rail until it clears it
    if (it.seat) { it.seat.occ = null; it.seat = null; }
    it.snap = null; kin(it, false); it.ghost = true; it.body.collisionResponse = false;
  }
  function holderFor(it) {                                                      // nearest free holder this prop would snap into, or null
    let best = null, bd = Infinity;
    for (const h of holders) {
      const d = Math.hypot(it.body.position.x - h.x, it.body.position.z - h.z);
      if ((!h.occ || h.occ === it) && d <= h.r + SNAP_R && it.rad <= h.r + SNAP_FIT && d < bd) { best = h; bd = d; }
    }
    return best;
  }
  for (const it of items) {                                                     // props that start on a holder are seated
    const h = holders.find((q) => !q.occ && Math.hypot(it.home.x - q.x, it.home.z - q.z) < 0.05 && Math.abs(it.home.y - it.hy - q.y) < 0.1);
    if (h) { it.homeSeat = h; seat(it, h, twist(it.homeQ)); }
  }
  // Ring on the rim of the holder a held prop would drop into.
  let ring = null, ringAt = null;
  if (holders.length) {
    const g = new THREE.RingGeometry(0.88, 1, 48); g.rotateX(-Math.PI / 2);
    ring = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: 0xd9a94f, transparent: true, opacity: 0.7, depthWrite: false }));
    ring.visible = false; scene.add(ring);
  }
  function hint(h) {
    if (h === ringAt) return;
    ringAt = h; ring.visible = !!h;
    if (h) { ring.position.set(h.x, railTop + 0.03, h.z); ring.scale.setScalar(h.r); }
  }

  // The object's origin is the base centre: body centre minus the (turned) half height.
  const off = new CANNON.Vec3(), hyV = new CANNON.Vec3();
  function sync(it) {
    const b = it.body;
    b.quaternion.vmult(hyV.set(0, it.hy, 0), off);
    it.obj.position.set(b.position.x - off.x, b.position.y - off.y, b.position.z - off.z);
    it.obj.quaternion.set(b.quaternion.x, b.quaternion.y, b.quaternion.z, b.quaternion.w);
  }

  // ---------- picking ----------
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2();
  function aim(cxp, cyp) {                                                      // pointer (client px) -> ray from the camera
    const r = canvas ? canvas.getBoundingClientRect() : { left: 0, top: 0, width: innerWidth, height: innerHeight };
    ndc.set(((cxp - r.left) / r.width) * 2 - 1, -((cyp - r.top) / r.height) * 2 + 1);
    camera.updateMatrixWorld();
    ray.setFromCamera(ndc, camera);
  }
  function pick(clientX, clientY) {                                             // index of the nearest prop under the pointer, or -1
    aim(clientX, clientY);
    const hit = ray.intersectObjects(items.filter((it) => it.on).map((it) => it.obj), true)[0];
    if (!hit) return -1;
    for (let o = hit.object; o; o = o.parent) { const i = items.findIndex((it) => it.obj === o); if (i >= 0) return i; }
    return -1;
  }

  // ---------- surfaces and the keep-out zone ----------
  const hexDist = (dx, dz) => {                                                 // distance to the table centre measured in apothem units (hex metric)
    let m = 0;
    for (let k = 0; k < 3; k++) { const a = k * Math.PI / 3; m = Math.max(m, Math.abs(dx * Math.sin(a) + dz * Math.cos(a))); }
    return m;
  };
  // Height of what is under (x, z): vault felt inside the vault, rail top elsewhere (off the table too: a held prop stays at
  // table height there, and falls to the floor when released).
  const surfAt = (x, z) => (hexDist(x - cx, z - cz) <= vA ? felt : railTop);
  function clear(t, rad) {                                                      // push (t.x, t.z) out of the station block + prop radius
    const x0 = SX[0] - rad, x1 = SX[1] + rad, z0 = SZ[0] - rad, z1 = SZ[1] + rad;
    if (t.x <= x0 || t.x >= x1 || t.z <= z0 || t.z >= z1) return;
    const d = [t.x - x0, x1 - t.x, t.z - z0, z1 - t.z], m = Math.min(...d), k = d.indexOf(m);
    if (k === 0) t.x = x0; else if (k === 1) t.x = x1; else if (k === 2) t.z = z0; else t.z = z1;
  }

  // ---------- dragging ----------
  let drag = null;                                                              // { it, gx, gz, gy, px, py, target }
  const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), hitP = new THREE.Vector3();
  function target() {                                                           // where the held prop's base should be (y = base height)
    const d = drag;
    aim(d.px, d.py);
    // The surface under the pointer: the rail top when the ray meets it over the rail, else the felt. (Testing the felt only
    // missed the rail from a low view, so props could not reach the cup holders.)
    const at = (s) => { plane.constant = -(s + LIFT + d.gy); return ray.ray.intersectPlane(plane, hitP) ? [hitP.x - d.gx, hitP.z - d.gz] : null; };
    let s = railTop, p = at(railTop);
    if (!p || surfAt(p[0], p[1]) !== railTop) { s = felt; p = at(felt); }
    if (!p) return d.target;                                                    // pointing above the horizon: keep the last target
    let [tx, tz] = p;
    s = Math.max(s, surfAt(tx, tz));                                            // a felt hit past the vault edge: hold at rail height
    const dx = tx - cx, dz = tz - cz, dist = Math.hypot(dx, dz);
    if (dist > 60) { tx = cx + dx * 60 / dist; tz = cz + dz * 60 / dist; }       // grazing rays: stay near the table
    d.target = { x: tx, y: s + LIFT, z: tz };
    clear(d.target, d.it.rad);
    const h = ring ? holderFor(d.it) : null;                                    // over a free holder it fits: hover low and show the ring
    if (h) d.target.y = Math.max(s, railTop) + HINT;
    if (ring) hint(h);
    return d.target;
  }
  const upright = new CANNON.Quaternion();
  function drive(dt) {                                                          // one substep: velocity toward the target, kept upright
    const d = drag, b = d.it.body, t = target();
    b.wakeUp();                                                                 // a held prop never falls asleep
    if (d.it.ghost && b.position.y - d.it.hy > railTop - 0.05) { d.it.ghost = false; b.collisionResponse = true; }   // clear of the rail
    const vx = (t.x - b.position.x) * FOLLOW, vy = (t.y + d.it.hy - b.position.y) * FOLLOW + GRAVITY * dt, vz = (t.z - b.position.z) * FOLLOW;
    const k = Math.min(1, MAX_DRAG_V / Math.max(1e-6, Math.hypot(vx, vy, vz)));
    b.velocity.set(vx * k, vy * k, vz * k);
    b.angularVelocity.set(0, 0, 0);
    if ((spin || turn) && d.it.group === 'minis') {                             // Q / E held or a two-finger twist: turn the miniature about Y
      d.yaw = (d.yaw ?? twist(b.quaternion)) + spin * SPIN * dt + turn; turn = 0;
      b.quaternion.setFromAxisAngle(UP, d.yaw);
      return;
    }
    d.yaw = null;
    upright.setFromAxisAngle(UP, 2 * Math.atan2(b.quaternion.y, b.quaternion.w));   // keep only the turn about Y (the twist)
    b.quaternion.slerp(upright, 0.3, b.quaternion);
  }
  // Turning a held miniature: +1 = counter-clockwise seen from above (Q), -1 = clockwise (E), 0 = stop. Other props ignore it.
  const SPIN = 2.5;                                                             // rad/s (about 140 degrees a second)
  let spin = 0;
  function setSpin(dir) { spin = Math.sign(dir) || 0; }
  let turn = 0;                                                                 // pending turn (rad) from a touch twist, applied at the next substep
  function turnBy(rad) { if (drag?.it.group === 'minis') turn += rad; }

  function dragStart(i, clientX, clientY) {
    const it = items[i];
    if (!it || !it.on || drag) return;
    turn = 0;
    aim(clientX, clientY);
    const base = it.obj.position, hit = ray.intersectObject(it.obj, true)[0];
    const p = hit ? hit.point : new THREE.Vector3(base.x, base.y + it.hy, base.z);   // grabbed point: it stays under the pointer
    if (it.seat) unseat(it);                                                    // lifted out of its holder
    it.body.wakeUp();
    it.body.fixedRotation = true; it.body.updateMassProperties();
    drag = { it, gx: p.x - base.x, gz: p.z - base.z, gy: p.y - base.y, px: clientX, py: clientY, target: { x: base.x, y: base.y, z: base.z } };
  }
  function dragMove(clientX, clientY) { if (drag) { drag.px = clientX; drag.py = clientY; } }
  function stopDrag() {                                                         // common end of a drag: dynamic body, normal collisions, no ring
    const it = drag.it, b = it.body;
    drag = null; turn = 0; it.ghost = false; b.collisionResponse = true;      // turn: a twist not yet applied must not reach the next drag
    b.fixedRotation = false; b.updateMassProperties();
    if (ring) hint(null);
    return it;
  }
  function dragEnd() {                                                          // release: into a free holder, else dynamic with the drag velocity (capped)
    if (!drag) return;
    const it = stopDrag(), b = it.body, v = b.velocity, h = holderFor(it);
    redraw = true;
    if (h) {                                                                    // ease down into the holder, upright, keeping the yaw
      h.occ = it; it.seat = h; kin(it, true);
      it.snap = { t: 0, x: b.position.x, y: b.position.y, z: b.position.z, q: b.quaternion.clone(), yaw: twist(b.quaternion) };
      return;
    }
    const k = Math.min(1, MAX_THROW_V / Math.max(1e-6, Math.hypot(v.x, v.y, v.z)));
    b.velocity.set(v.x * k, v.y * k, v.z * k);
    b.angularVelocity.set(v.z * k * 0.15, 0, -v.x * k * 0.15);                   // a little tumble in the throw direction
    b.wakeUp();
  }
  function snapStep(it, dt) {                                                   // advance the ease into the holder; done -> seated at rest
    const s = it.snap, h = it.seat, b = it.body;
    s.t += dt;
    const k = Math.min(1, s.t / SNAP_T), e = 1 - (1 - k) * (1 - k);
    b.position.set(s.x + (h.x - s.x) * e, s.y + (h.y + it.hy - s.y) * e, s.z + (h.z - s.z) * e);
    qTo.setFromAxisAngle(UP, s.yaw); s.q.slerp(qTo, e, b.quaternion);
    b.aabbNeedsUpdate = true;
    if (k >= 1) seat(it, h, s.yaw);
  }

  // ---------- reset and groups ----------
  let redraw = false;                                                           // a change outside step() that needs one more draw
  function goHome(it) {                                                         // back at its layout place: seated again if that is a free holder
    const b = it.body, h = it.homeSeat;
    if (it.seat && it.seat !== h) { it.seat.occ = null; it.seat = null; }
    it.snap = null; it.ghost = false; it.busy = 0; b.collisionResponse = true;
    if (h && (!h.occ || h.occ === it)) seat(it, h, twist(it.homeQ));
    else { kin(it, false); b.position.copy(it.home); b.quaternion.copy(it.homeQ); b.aabbNeedsUpdate = true; b.sleep(); }
    sync(it); it.was = false;
  }
  function reset() {                                                            // every item back at its layout place
    if (drag) stopDrag();
    for (const h of holders) h.occ = null;
    for (const it of items) { it.seat = null; goHome(it); }
    redraw = true;
  }
  function setGroup(g, on) {                                                    // show / hide a group; hidden bodies leave the props world
    on = !!on;
    for (const it of items) {
      if (it.group !== g || it.on === on) continue;
      it.on = it.obj.visible = on;
      if (it.light) it.light.visible = on;
      if (on) world.addBody(it.body);                                           // back at the pose it had
      else {
        if (drag?.it === it) stopDrag();
        if (it.snap) { it.snap.t = SNAP_T; snapStep(it, 0); }                   // finish the ease so the pose is final
        if (!it.seat) { it.body.velocity.setZero(); it.body.angularVelocity.setZero(); it.body.sleep(); }   // shown again at rest, not mid-flight
        world.removeBody(it.body);
      }
      redraw = true;
    }
  }
  const groups = () => { const out = {}; for (const it of items) out[it.group] = it.on; return out; };

  // ---------- stepping ----------
  let acc = 0;
  function step(dt) {                                                           // true while anything moved (so the caller redraws)
    acc = Math.min(acc + dt, MAX_SUB * FIXED);
    while (acc >= FIXED) {
      if (drag) drive(FIXED);
      world.step(FIXED);
      acc -= FIXED;
    }
    let moved = !!drag || redraw;
    redraw = false;
    for (const it of items) {
      if (!it.on) continue;
      if (it.snap) snapStep(it, Math.min(dt, 0.05));
      const b = it.body, awake = b.sleepState !== CANNON.Body.SLEEPING || !!it.snap;
      if (b.position.y < floorY - 5) goHome(it);                               // fell through: back home
      else if (awake && !it.snap && drag?.it !== it && (it.busy = (it.busy || 0) + dt) > QUIET_MAX) {   // jitters on: put it to rest
        b.velocity.setZero(); b.angularVelocity.setZero(); b.sleep(); it.busy = 0;
      } else if (!awake) it.busy = 0;
      if (awake || it.was) { sync(it); moved = true; }
      it.was = awake;
    }
    return moved;
  }

  // True while a prop is held, easing into a holder, or any shown prop at table height is not asleep (seated and resting props are
  // asleep). Props down on the room floor are ignored: they cannot become dice obstacles.
  function moving() {
    if (drag) return true;
    for (const it of items) if (it.on && (it.snap || (it.body.sleepState !== CANNON.Body.SLEEPING && it.body.position.y > felt - 2))) return true;
    return false;
  }

  return { pick, dragStart, dragMove, dragEnd, step, reset, setGroup, setSpin, turnBy, get groups() { return groups(); }, get dragging() { return drag !== null; },
           get moving() { return moving(); },
           get spinnable() { return drag?.it.group === 'minis'; } };
}
