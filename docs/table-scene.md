# Table scene: contract between the asset generators and the demo

The demo shows a hexagonal gaming table in a tavern. The dice roll in a felt tray pocket built into the front side of the
table, wait in a slotted holder pocket in front of it, and the camera orbits the table and glides to the tray for a throw.
Decorations and miniatures can be dragged around.

This file fixes the names, coordinates and interfaces that the Blender generators (`tools/`) and the demo modules share.
Change it first, then the code on both sides.

## Coordinates (demo units, three.js, Y up)

1 unit is about 2.2 cm (the dice are 0.6-1.1 units). The **tray felt centre is the world origin** and the felt top is
`y = 0`, so the dice physics (`physics.js`, walls at `x = +-TRAY_HX`, `z = +-HALF_Z`) needs no offset.
`+z` points toward the player (the camera side), `-z` toward the table centre.

| Thing | Value |
|---|---|
| Tray felt opening (physics walls) | `TRAY_HX = 4.5`, `HALF_Z = 3.4` (9.0 x 6.8), corner radius 0.32 |
| Tray wall top = wood block top = rail top | `y = 0.5` |
| Holder pocket: one row of 10 equal slots | slot 1.6 x 1.6, pitch 1.75, centres `z = 4.65`, slot floor `y = 0.2`, slot depth 0.30 |
| Holder slot centre x (slot 1-10) | `-7.875 + i * 1.75` (i = 0..9): -7.875 ... 7.875 |
| Dice station block (wood around tray + holder) | x -9.6..9.6, z -4.6..6.9, top y 0.5 |
| Table centre (hexagon centre) | `(0, 0.5, -23.1)` at rail-top height |
| Hexagon | regular, across flats 60 (apothem 30), one flat side at `z = 6.9` (front, flush with the station) |
| Rail | 5 wide along all sides, top `y = 0.5` |
| Vault felt (centre play area) | hexagon apothem 25 around the table centre, felt top `y = -2.0` |
| Floor | `y = -32.5` |

(The Blender concept scripts used Z up and the tray at Blender (0, -23.1, -0.5). The generators translate everything by
Blender (0, +23.1, +0.5) before export; the glTF exporter turns Blender Z-up into glTF Y-up: Blender (x, y, z) ->
three (x, z, -y).)

## Assets (all under `scene/`, glTF binary, textures embedded and baked; no procedural-only materials)

| File | Made by | Contents |
|---|---|---|
| `scene/table_A.glb`, `table_B.glb`, `table_C.glb` | `tools/tavern3d.py` | the hexagonal table in theme A / B / C: rail, vault, station with the tray pocket and holder pocket, cup rings, rail pockets, apron, legs. Lit by the demo (PBR). Materials named `wood`, `felt`, `metal` (and others as needed). |
| `scene/room.glb` | `tools/tavern3d.py room` | the tavern, 300 x 300 units at 2.2 cm a unit (left wall: fireplace between two leaded windows; right wall: long bar counter with stools, back bar with kegs, taps and bottle shelves; back wall: wide window and two empty plank tables; front: door; side tables, lanterns, chandelier, rug). The outdoor view behind the windows is a painted dusk band (`baked_outside`, its own JPEG, drawn unlit). Lighting **baked** into the textures (Cycles combined bake); every material name starts with `baked_` and the demo draws it unlit (`MeshBasicMaterial`). The fire flames use a material named `fire` (emissive, drawn additive). |
| `scene/room_lite.glb` | `tools/tavern3d.py room --lite` | the same room, lighter: most bottles, mugs, hanging tankards, crates, sacks, firewood, candle meshes and door ironwork left out, plain window crosses, half-size atlases and backdrop, 128 bake samples. The demo's **Room** setting picks HD, Lite (phones by default; HD when this file is missing) or Table only. |
| `scene/layout.json` | `tools/tavern3d.py` | placement of props and minis, colliders for prop physics, light positions (format below). |
| `scene/props/<name>.glb` | `tools/props3d.py` | one prop each, origin at the centre of its base, standing on `y = 0`, real scale in demo units: `candle`, `potion_red`, `potion_blue`, `potion_green`, `vial`, `coin` (one coin, diameter 0.95, thickness 0.12; placed 14 times in the layout), `tankard`, `goblet`. Material names: `glass` (the demo makes it transmissive), `liquid_red/blue/green/amber`, `flame` (emissive, drawn additive, flickers), others free. |
| `scene/minis/warden.glb`, `scene/minis/wizard.glb`, `scene/minis/goblin.glb`, `scene/minis/dragon.glb` | made for this project in Blender (the scripts in `tools/` do not build them) | the miniatures (Goblin height 1.35, Dragon height 3.25 with its raised wings, about 5 wide); the demo scales each to `height` from layout.json. The wizard's fireball, staff gem and belt gem are emissive (`KHR_materials_emissive_strength`); the demo adds a small warm point light at the fireball. Lights exported inside a model (the refined wizard's `Firelight`, KHR_lights_punctual) are removed on load: Blender's watt values come in far too bright. |

Themes: A walnut wood + deep green felt, B honey oak + burgundy felt, C near-black ebony + navy felt. Theme = which table
glb is shown; room, props and minis are shared.

Texture budget: table glb about 2-4 MB each (2048 px wood atlas, 1024 px felt), room about 5 MB (Lite about 2.4 MB), each prop under 1 MB.

### layout.json

```json
{
  "version": 1,
  "tableCenter": [0, 0.5, -23.1],
  "props": [
    { "name": "candle", "file": "props/candle.glb", "pos": [x, y, z], "yaw": 0.3,
      "shape": { "type": "cylinder", "r": 0.35, "h": 1.2 } },
    { "name": "warden", "file": "minis/warden.glb", "pos": [x, y, z], "yaw": 0, "height": 1.6,
      "shape": { "type": "cylinder", "r": 0.55, "h": 1.6 } },
    { "name": "wizard", "file": "minis/wizard.glb", "pos": [x, y, z], "yaw": 0, "height": 1.75,
      "shape": { "type": "cylinder", "r": 0.55, "h": 1.75 } }
  ],
  "colliders": {
    "railTop": 0.5, "vaultFelt": -2.0, "vaultApothem": 25, "outerApothem": 30,
    "station": { "x": [-9.6, 9.6], "z": [-4.6, 6.9] }
  },
  "lights": {
    "chandelier": [0, 38, -20], "fire": [x, y, z], "candles": [[x, y, z]]
  },
  "holders": [ { "pos": [x, seatY, z], "r": 1.7 } ]
}
```

`holders`: one entry per cup holder sunk into the rail (`pos` = centre of the seat floor, `r` = inner radius); missing = none.
A prop whose `pos` is a holder's `pos` starts seated there (tankard, goblet). The single `coins` pile is now 14 independent
entries `coin_1`..`coin_14` (`props/coin.glb`: diameter 0.95, thickness 0.12, origin bottom centre), some stacked.
`pos` is where the base centre sits (y = the surface it stands on). Props stay off the station block (the dice area).
`shape` is the simple physics shape the demo uses for dragging and tipping (cylinder or box `{type:"box", x, y, z}` sizes).

## Big table mode

A setting "Throw on: Dice tray / Whole table" in the View drawer (remembered in `localStorage` `vtt-dice.area`; in code the arenas are `small` and `big`). **Dice tray** (`small`) = the side tray as above.
**Whole table** (`big`) = the dice are thrown onto the **vault felt** (the printed play mat in the middle of the hex table):

| Thing | Value |
|---|---|
| Arena floor | `y = -2.0` (vault felt top) |
| Arena centre | `(0, -2.0, -23.1)` |
| Walls | 6 vertical planes, apothem 25 around the centre, one flat side facing +z (front, at `z = 1.9`) |
| Station block inside the felt | static box x -9.6..9.6, z -4.6..1.9 (the part over the felt), from the felt up to y 12 (a wall for dice) |
| Props and minis | static obstacles in the dice world at their position at throw time (cylinder or box from `sceneInfo.props[i].shape`, turned by the prop's yaw); props cannot be dragged while dice roll |

Physics stays in world coordinates; the tray path (Small) does not change with the Big mode (same bodies, same order).

- `physics.js`: `setTable(hx, hz)` still sets a tray, but `main.js` calls `setArena(a)` for both tables; `a = { kind: 'tray', hx, hz }` or `{ kind: 'hex',
  cx, cy, cz, apothem, obstacles: [{ type: 'box', pos: [x, y, z], half: [hx, hy, hz], yaw } | { type: 'cylinder', pos:
  [x, y, z], r, h, yaw }] }` (pos = centre of the shape). `getTable()` returns a copy of the current arena; `makeSim(dice,
  tbl)` / `runHeadless(specs, dice, tbl)` accept either kind. Every "near the floor" test uses the arena floor y.
- `camera.js` (WASD): `rig.setMove(x, z)` with x, z in -1..1 (A/D, S/W) pans the look target across the
  table in the camera's yaw frame at a speed proportional to the distance; the target is clamped to `panRadius` (default
  21) around `tableTarget`; panning from tray mode first leaves the tray (`onLeaveTray`, glide to the table). `rig.recenter()`
  glides the target back to `tableTarget`. Distance limits 6..75 (closer, to read dice in a corner).
- `main.js`: an `arena` object for the current mode drives everything that used `TRAY_HX` / `HALF_Z`: the camera fit
  (tray pose = the whole arena in view), throw start positions, the hand box bounds, the "press on the throwing area" test,
  the lift (focus = arena centre instead of the origin), the fake shadow height, the sun's shadow camera (covers the
  arena). W/A/S/D (and arrow keys) call `rig.setMove`, Home calls `rig.recenter()`, not while a select or input has focus.

## Demo modules

- `scene.js`: `loadScene(THREE, scene, renderer, { theme = 'A', room = 'hd', onProgress })` (async) -> `{ layout, theme (getter),
  themes, themeName(t), setTheme(t), room (getter), setRoom(level), props: [{ name, object, shape, group, light? }], holders,
  update(dt), setShadows(on) }`. `room` is `'hd'`, `'lite'` or `'off'`; `onProgress` gets 0..1 while the files load. `update(dt)` advances
  the slow flame and light breathing and returns true when something changed (the page redraws). `group` = `minis` (file under `minis/`), `drinks` (tankard, goblet), `candles`, `potions` (`potion_*`, `vial`), `coins`, else `other`. Loads the room, the theme's table (others on first use, cached), props, minis;
  materials by name (`baked_*` -> unlit, `glass` -> transmissive, `flame`/`fire` -> additive + slow flicker); adds the
  room lights (warm chandelier spot with shadow, fireplace point light, a few candle point lights, dim fill). A prop without a `shape` in
  layout.json gets one fitted to its bounding box.
- `props.js`: `makeProps(THREE, CANNON, scene, camera, sceneInfo)` -> `{ pick(clientX, clientY) -> index|-1,
  dragStart(i, clientX, clientY), dragMove(clientX, clientY), dragEnd(), step(dt) -> moved, reset(), setGroup(group, on), groups,
  setSpin(dir), turnBy(rad), spinnable, dragging, moving }`. Its own small cannon world
  (never the dice world): static vault felt, rail ring, station block; props as dynamic bodies that sleep. Dragging holds
  the prop a little above the surface under the pointer; release drops it, it can tip over. A prop standing in a cup holder is
  seated (kinematic body at rest, so the rail collider cannot push it out); released with its base within `r + 0.8` of a free
  holder (prop radius <= `r + 0.3`) it eases in (0.2 s, upright, same yaw) and is seated again; while held over such a holder it
  hovers just above the rim with a gold ring. `reset()` puts every item back home; `setGroup` hides/shows a group (object,
  light, body out of / back in the props world; hidden items cannot be picked); `groups` = `{ name: on }`.
  `setSpin(dir)` (Q / E: -1, 0, 1) and `turnBy(rad)` (two-finger twist) turn the held miniature about the vertical axis; `spinnable` is
  true while a miniature is held; `dragging` while any item is held; `moving` while an item is held, easing into a holder or still awake
  (the page keeps redrawing then).
- `camera.js`: `makeRig(camera, { tableTarget, limits, start, panRadius, glideTime, onLeaveTray, instant })` -> `{ mode ('table'|'tray'|'glide'),
  busy, yaw, pitch, dist, target, setTrayPose(pos, target), toTray(done), toTable(done), orbitDown(id, x, y), orbitMove(id, x, y),
  orbitUp(id), wheel(deltaY), setMove(x, z), recenter(), update(dt) -> moved }`. Table mode orbits the look target (yaw any, pitch 12-80 deg,
  distance 6-75); `setMove` pans that target (WASD, clamped to `panRadius`, default 21, around `tableTarget`); two pointers pinch-zoom.
  `onLeaveTray` runs when the camera leaves the tray (drag, zoom out, pan); the page drops a lifted result there.
  Glides ease in and out over about 0.8 s.
- `main.js`: the current arena (Small tray or Big felt) goes to the physics through `setArena(arena.phys())`, the camera fit
  computes the tray pose for `rig.setTrayPose`, dice rest in the holder slots, a throw glides to the tray, picks the dice up from where
  they are and throws; the lift works in tray mode as before. Input: a pointer on a prop drags it; on the throwing area (the tray
  in tray view, or the felt on the Big table) it scoops the dice (hand box), unless the hand-throw lock is on, in which case it orbits;
  on the tray in table view it glides to the tray; anywhere else orbits. Wheel zooms (zooming out of the tray goes back to the
  table). The controls are in the dock drawers (see `demo.md`): the table style is in Settings, Table view, Small / Big and Recentre in View, the
  item groups in Items.
