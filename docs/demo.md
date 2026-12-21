# Demo notes: how the 3D dice throw works

The demo at the repository root (`index.html`, `main.js`, `physics.js`) is a standalone page. One die or a handful of up to 10 (d4 to d20, the d100 pair, the d100 ball)
thrown onto a hexagonal tavern table (a felt tray pocket, or the whole felt of the table) with three.js (drawing) and cannon-es (physics). No build step, no network at runtime.
The original simple demo (no tavern) is available as release [v1.0.0](https://github.com/Haxinpro/VTT-Dice/releases/tag/v1.0.0).
The table, the room and the decorations are described in *Table scene* below and in `table-scene.md`.

Run it from the repository root (ES modules need http, `file://` will not work):

```
python3 -m http.server 8790 --bind 127.0.0.1
# open http://127.0.0.1:8790/
```

## Use

The controls sit in a dock at the bottom: drawers on the left (**Dice**, **Roll**, **Stats**, **History**) and right (**View**, **Items**, **Settings**, **Info**),
the **Throw** button in the middle and the hand-throw lock beside it. One drawer is open at a time; Escape, the same button, **Throw** or a press on the table closes it.
On screens up to 520 px wide (phones) drawers use the full width, the History list is at the top of **Stats**, and **How it works** and **Hide UI** are rows in **Settings** (the dock has no room for them).

- **Dice** drawer (handful, see *Several dice* below): one row per kind (d4 ... d20, d100, ball): `- [icon] +`; in the header the **+2** / **Max** toggles (`aria-pressed`, one at a time, stay on until pressed again: + then adds two of that die or fills up to 10 with it, − removes two or all of it (the last added go first); for touch screens; Ctrl + click on + still doubles) and **Clear**. Shift + click on + fills up to 10 dice, Ctrl + click doubles that die.
  A badge on the dock button shows how many dice are on the table. Models load on first use and are cached (each die on the table is a clone of the cached model).
  A face can carry a `value` in `faces.json` that is shown instead of its `number` (d10: the face numbered 0 reads 10).
- **Roll** drawer: **Die** (a quick way to pick one kind; it replaces the handful with one entry), **Land on** (one die) or **Server roll** (several dice), and a status line (`forced: ... | replay matched: ... | seed ...`, plus the hidden-run time and the server picks for forced throws).
- **Throw** button (or Space, unless a button or select has the focus). Or press the tray, shake and release: the **hand box** (below), for one die or a handful. A press on the throwing area scoops the dice; on the Big table that is the whole felt, also from the table view.
  Throw from the table view first glides the camera to the tray (Small), then the dice are picked up from where they rest (holder slot, tray or lifted row, 0.35 s) and thrown.
  A hint above the button explains the hand throw until the first one (remembered, `localStorage` key `vtt-dice.grabbed`).
- **Hand-throw lock** (the lock button beside Throw, or L): while it is on, pressing the throwing area does not grab the dice but turns the camera. Throw and Space still work; decorations can still be dragged. Not remembered.
- **Land on** `free` / the values of the current die: forces the result (simulate-then-turn, see below). The option labels are the shown values (`value ?? number`), the option values are face **indices**, so face 0 can never be mistaken for `free`. With a target set, the hand box is
  disabled (a short note says so): the relabel would show in your hand, so forced throws only use the Throw button.
- **Result:** a hex token at the top shows the total. Click it to show or hide a chip per die (they also fly into the total one by one after a throw). A single die has no chips. A natural 20 or natural 1 on a d20 tints the token and plays a short effect (rays and sparks, or cracks and embers) and a glint on that die; reduced-motion settings skip the movement.
  Under the token is the dice name (`d6`, `2d6 + d8`...). The screen-reader line (`Rolled 17: ...`) is not drawn.
- **History** drawer: the last 10 throws, newest first, each with its dice and its total.
- **Lift result: on** (View drawer, default): the dice stay where physics left them for about 1 s, then float toward the camera
  (0.6 s, ease-in-out), turning in the air so each rolled face looks straight at the camera with its digit upright
  (from the face `normal` and `up` in `<die>.faces.json`), and grow to 1.05x. A d4 has no `up`: its top corner goes to
  screen-up, its `front` direction faces the camera, then the top leans 25 degrees toward the camera (seen from above, an edge toward you).
  They stay there until the next throw: a tap/click drops them (a new free throw, through the hand box: scoop + immediate release), pressing and shaking
  scoops them into the hand box, Throw starts a normal throw. With Land on set they stay floating until Throw (no hand throws then).
- **Lift result: off**: no lift; instead the die turns on the table about the vertical axis (0.35 s, ease-out) so the
  digit reads upright toward the top of the screen (not for the d4: no `up`, so no turn).
- **View** drawer: **Look at the table** (leave the tray and glide to the whole-table view; disabled while rolling, holding or already there), **Throw on: Dice tray / Whole table** (arena `small` = the side tray, `big` = the dice roll on the vault felt, the printed mat in the middle of the hex table, see *Big table* below; only while idle; remembered, `localStorage` key `vtt-dice.area`), **Lift result**, **Recentre** (Home).
- **Items** drawer: a checkbox per item group (Miniatures, Drinks, Candles, Potions, Coins) and **Reset items** (every item back home, cups seated again); remembered (`localStorage` key `vtt-dice.items`); locked while dice roll in Big mode (props are obstacles then). `window.dice.items = { reset, setGroup, groups }`.
- **Settings** drawer, one row per setting:
  - **Theme**: Walnut (A) -> Oak (B) -> Ebony (C); only while idle; remembered (`vtt-dice.theme`).
  - **Dice textures**: Full -> High -> Light. The models are the same everywhere (identical meshes and `faces.json`); only the textures differ:
    `dice/models/` = Full (2048 px), `dice/models/high/` = High (1024 px), `dice/models/light/` = Light (512 px). Default Light on touch-first devices (`pointer: coarse`), else Full;
    remembered (`vtt-dice.tex`). Only while idle; a click reloads the dice on the table from the new folder, same handful. Models are cached per tier, so switching back is instant.
  - **Room**: HD, Lite or Table only (`vtt-dice.room`). Phones (touch, short side under 700 px) start on Lite.
  - **Shadows**: On / Off. Off turns real shadows and the high pixel ratio off (cheap blob shadow instead; also `sceneInfo.setShadows`).
  - **Frame limit**: 30 fps, 60 fps (default) or the display rate (`vtt-dice.fps`).
  - **Joystick / Turn buttons / Zoom buttons** (touch controls only, `.tonly`): each part of the touch pad On or Off (`vtt-dice.pad`, JSON); the pad hides when all are off.
  - **Controls**: Auto (default: touch when the main pointer is a finger, `(pointer: coarse)`, so phones and tablets alike), Touch or Mouse (`vtt-dice.controls`). Sets `body.touch`: the help lines marked `.t` (touch) or `.k` (keyboard and mouse), the grab hint and the joystick follow it. Graphics defaults (textures, shadows, room) still follow the device.
  - **How it works** and **Hide UI**: shown here on screens up to 520 px wide only (the dock has them otherwise).
- **How it works** (Info button): a short drawer that lists the controls.
- **Hide UI** (dock button at the right end, or **H**): hides every panel and button so only the 3D table shows, apart from a small Show UI button at the bottom right; the camera fit uses the full window; Space, WASD and canvas gestures still work. A new result still shows for 4 seconds, then fades. Session only (`window.dice.ui(on)`).
- **WASD / arrow keys** pan the camera across the table (`rig.setMove`), **Home** recentres (`rig.recenter`); ignored while a select or input has the focus or the hand box is held.
- **Touch joystick** (`#stick`, touch controls only, shown in the table view only): the thumb's offset from the stick centre, limited to the knob travel, goes to `rig.setMove` (-1..1 per axis, screen up = forward), so a light push pans slowly; a 12 % dead zone keeps a resting thumb still. It sends 0 while dice are held, recentres on release, and hides with Hide UI or under an open drawer (`body:has(.drawer.open) #pad`). Under it, **− / +** zoom buttons: smooth: while held the zoom speed eases up to 600 wheel units per second (`rig.wheel(v * dt)` every frame, about 1.8x distance per second) and eases back to 0 on release (time constant 0.12 s), so a press pushes for at least 120 ms and a quick tap is a small eased zoom (~7 %); the same guards as the mouse wheel. Above it, **turn** buttons ease the same way up to 1.6 rad/s (`rig.turn`, about 90° per second held, ~11° a tap); left turns the view left. Both rows share one helper (`holdButtons`). Stick, turn and zoom rows share the `#pad` container, so they show and hide together; Settings can turn each off.
- **Q / E** turn a held miniature; on a touch screen a second finger twisting around it does the same.
- Top-left readout: fps, frame time, JS time per frame.
- Settings are kept in `localStorage` only; nothing is sent anywhere.

## Several dice (handful)

- **Handful:** a list of entries (`kinds` in `main.js`, kept in panel order d4, d6, d8, d10, d12, d20, d100, ball). At most **10 dice**; the d100 pair counts 2,
  so a + button is disabled when its dice would not fit. `KINDS` maps an entry to its models (`d100` -> `['d10t', 'd10']`) and its values `1..sides`.
  **Dice drawer** (`#tray`, built in `main.js` from `KINDS`): header `Dice` and `n / 10`, then one row per kind in tray order, each `- [icon + name] +` with the die's
  picture (`dice/icons/<kind>.webp`, 128x128) between the buttons, the name under it (`d4` ... `d20`, `d100`, `d100 ball`) and a gold
  count badge on the icon's corner when the count is above 0 (that row also gets the gold border). - is disabled at 0, + when the die would not fit; **Clear**
  in the header (disabled when empty). Everything is locked while not idle, and every click goes through `setHand`, so the picker, the drawer and the test hooks stay in step.
  Shift + click on + adds as many of that die as fit; Ctrl (or Cmd) + click on + adds as many as that die already has (at least one), up to the limit.
  Every die on the table is one `THREE.Group` with a clone of the cached model and its own blob shadow.
- **Fixed tray:** the tray is `TRAY_HX = 4.5` wide and `HALF_Z` (3.4) deep (inner half sizes, die-units), centre = world origin, felt top y = 0.
  It no longer follows the screen: `fitCamera` only computes the camera pose (below). One `arena` object in `main.js` describes the current throwing area (Small tray or Big felt: floor height, centre, camera fit points, `inside` / `clamp`, throw start, `phys()`);
  every use of the area size goes through it. `launchRoll` takes `arena.phys()` (`{ kind: 'tray', hx, hz }` for Small), calls `setArena` with it and passes the same object to the hidden run and the replay, so they always share one table.
  Hand and flick clamps use the arena (`TRAY_HX` for x, `HALF_Z` for z in Small). A Small throw is reproducible from its seed since the tray never changes size.
- **Physics:** one world, one body per die, added in hand order (`makeSim(dice)`, `launch(sim, specs)`, `runHeadless(specs, dice)` in `physics.js`).
  Drag, ramps and rest detection run per die; the throw ends when **all** dice rest at the same step (or at the 5 s limit).
  Dice knock each other with their own contact material (friction 0.1, restitution 0.35): slippery, so a die leaning on a die tends to slide down.
- **Throw start:** one seed, one random stream, drawn die by die in hand order (own orientation, velocity and spin per die). The dice start on a grid
  (`grid`: rows of 5, 1.3 apart, front row at the single-die spot; a throw only, at rest the dice sit in the holder) with a small jitter. Every throw from the Throw button, free or forced, starts low over the player's edge
  and goes in mostly flat, like a hand throw (Small: speed factor `vk` 1; Big: from the player side beyond the station block, `vk` 3.6, a little toward the middle). A forced throw needs no hidden start: the relabel turn is known before the pick-up,
  so the pick-up glide turns the dice into their new labels in the hand. A handful of one draws exactly the single-die numbers.
- **Server roll** (a stand-in for a server or game master deciding the result; switch shown instead of Land on when the handful has more than one die): Throw first picks a uniform random face per die with
  `crypto.getRandomValues` (as a server or game master would), shows the picks small (`server: 4, 6, 37`, also in the status line), runs the whole handful
  hidden, relabels each die with its own turn (polyhedra: a hull symmetry; the ball: target aimed at its final up), and replays. Per die the same safety
  nets as before apply (settle tween if the replay misses, tilt fix). Hand throws are off while it is on (a note says so).
- **d100 pair:** the tens die `d10t` (faces 00..90, `value` 0..90) + the d10. Result = tens + ones (the d10's `number` 0..9), `00 + 0 = 100`.
  The d10 alone still reads its zero face as 10.
- **Result:** the total (sum of the entries) on the token, and a chip per entry (`d6 4`, `d100 37 30 + 7`) that opens under it on click. The History drawer shows the total of each throw
  (label `sum`, or the kind when all entries are the same kind) with the dice beside it.
- **Lift:** after rest the dice float into one row toward the camera along screen-right, centred, each rolled face to the camera with its digit
  upright (`heldPose` per die with an offset). Spacing follows each die's size (the d100 pair sits closer together); a row wider than the free screen
  shrinks spacing and size together so nothing overlaps. A click drops the whole row as a new free throw: a lifted row is picked up from where it floats (and grows back to normal size on the way), dice lying in the tray from where they lie.
- **Hand:** pressing the tray scoops the dice into the hand box (next section), for one die as well as for several.

## Table scene

`main.js` loads the scene with `loadScene` (`scene.js`), makes the decorations with `makeProps` (`props.js`) and the camera with `makeRig` (`camera.js`); the contract (coordinates, assets,
`layout.json`, module APIs) is in `table-scene.md`.

- **Table and room:** a hexagonal tavern table (glb per theme) in a baked-light tavern room. The dice tray is a felt pocket in the front side of the table; the tray centre is the world origin, so the dice physics is unchanged.
  Next to it, in front, is the **holder**: one row of 10 equal slots (1.6 x 1.6, centres `SLOT_X = -7.875 + i * 1.75`, z 4.65, floor y 0.2). Dice at rest (after loading, changing the handful or the table size) sit in the holder,
  one per slot, left to right in hand order (the d100 ball has no special slot any more). After a throw the dice stay where they landed until the next throw.
- **Camera:** the page starts in **table view**: drag orbits the table (any yaw, limited pitch), wheel or two-finger pinch zooms between a min and a max distance; WASD / arrow keys pan the look target across the table, Home recentres. Tapping the dice station (the wooden block around the tray and holder)
  or **Throw** glides (about 0.8 s, eased) to the **tray view**, the fixed pose `fitCamera` computes: the same direction as before, the smallest distance where the tray box and the holder row fit between the side panels and the bars
  (computed on a scratch camera and handed to `rig.setTrayPose`; the real camera belongs to the rig). In tray view the Lift works as before (in Big the row floats 14 units in front of the camera, so the dice look as big as on the tray). Zooming out, dragging off the tray or **Look at the table** goes back to the table; the lifted row drops first.
- **Input:** a pointer on a decoration or miniature drags it (it slides and tips over in its own small physics world, never the dice world); on the throwing area it scoops the dice (hand box), unless the hand-throw lock is on, in which case it turns the camera; a tap on the station in table view glides to the tray;
  anything else orbits. New presses are ignored while the camera glides. Test hooks `window.dice.rig`, `props`, `sceneInfo` expose the three objects.
- **Throw flow:** `startThrow` (Throw button, Space, `throwTo`, `throwHand`): glide to the tray if needed (state `gliding`), then `pickUp` tweens every die from where it is to its spec start pose (0.35 s, a small arc), then `launchRoll`.
  For a forced throw the hidden run and the relabel come first, and the pick-up turns each die into its relabelled pose, so the numbers never jump on screen. With `window.dice.fast` the glide and the pick-up are skipped and the throw starts at once.
- **Themes:** A walnut + green felt, B honey oak + burgundy felt, C ebony + navy felt (`sceneInfo.setTheme`; a theme's table loads on first use).
- **Lights:** `scene.js` adds the room lights; `main.js` keeps one directional key light (`sun`) whose shadow camera covers the throwing area (`setSun`: tray and holder, about +-7; Big: +-28 around the felt centre, light moved back along the same direction), plus a dim hemisphere fill.
- **Fallback:** if `loadScene` or `makeProps` throws (missing assets), the console logs the error and the demo builds a plain felt tray with a low wooden rim, a wooden shelf with the 10 holder slots, and a flat hexagon felt (y -2.0, apothem 25) with a rail, so Big works too; no room, no decorations, the camera orbits the hexagon centre.
- **Big table:** the **Table** row in the View drawer switches `arena` (at the table view: the camera leaves the tray first, then the dice go back to the holder and `fitCamera` fits the tray pose again). The pose shows the 6 hex corners at felt and rail-top height
  (the camera sits far away, tens of units). Throws start on the player side beyond the station block (`z = -6`, x within +-8 from a second seeded stream, thrown toward `-z` at 3.6 times the Small speed (`vk`), a little toward the middle). At throw time `sceneInfo.props` (position, yaw, cylinder/box shape) are snapshotted with the station box (x -9.6..9.6, z -4.6..1.9, up to y 12) into the physics arena `{ kind: 'hex', ... obstacles }`; starts are pushed out of the
  station and the props, and the props cannot be picked while dice roll or settle. The hand box works over the whole felt (not over the station).
- **Not covered here:** the loading time of the table assets and the frame time of the full scene (the flames keep the page rendering every frame).

## Hand box

Press the tray (felt, the holder row or the wood around them, in tray view) or, on the Big table, the felt (also from the table view); mouse or touch. Shake, release. Works for a handful of any size, one die included.

- **Scoop** (`holdStart` in `main.js`, only while idle): `makeHand(dice, quats, at)` in `physics.js` builds a **separate cannon world** with the same gravity and the same
  die-die and die-wall contact materials (`newWorld`), one body per die in the same order as the throw (`addDie` with `loose`: a **sphere of radius = the die's tip**, which holds the whole die, instead of the hull; orientation still integrates, so friction and wall hits make the dice tumble), and **one kinematic box body**
  of six thin `CANNON.Box` shapes (floor, lid, 4 walls, 0.5 thick) around the inner space. No table, no felt. The dice jump into the box at once, keeping their drawn
  orientation (a lifted row goes back to normal size), on a grid (rows of `ceil(sqrt n)`) standing on the box floor. The box centre starts above the pointer's table point
  at `HAND_Y` (2.4) above the felt and is clamped so the whole box stays over the throwing area. The box and its dice are drawn from the hand bodies; the box itself is invisible, only a faint
  blob shadow (opacity 0.22, the die blob texture) shows where it hovers.
- **Size** (`handBox`): inner width = depth = `1.1 + 0.35 * sqrt(n)` (n = 1: 1.45, 4: 1.8, 10: 2.2), but at least one grid cell per die (`ceil(sqrt n) * 2.05 * the biggest tip`), so 10 dice do not start packed into a box smaller than themselves. Inner height = 0.9, but at least
  2.1 x the biggest tip (the ball, 1.1 wide, would not fit under a 0.9 lid).
- **Shake:** each frame the target is the pointer's point on the `HAND_Y` plane (clamped). `stepHand` sets the box's **velocity** `v = (target - position) / DT`, capped to
  the table's box speed (`arena.box`: Small 25, Big 60 u/s), and steps the hand world with the same fixed `DT` (1/120 s; whole steps from an accumulator, at most 4 per frame while holding, 6 for a roll; drawn between the last two
  steps). So dice rattle against each other and the walls, and holding still lets them settle on the box floor.
- **Why velocity, not teleporting:** cannon only resolves a hit when it sees the wall move. A kinematic body moved by velocity pushes the dice with its real speed in the solver; setting
  its position each frame would let a thin wall jump over a die (no contact, the die is lost) or give the die a wrong, huge impulse. On the Small table the cap (0.21 u per step) is smaller than the wall
  thickness (0.5), so even a hard shake cannot skip a die through a wall; on Big the box moves up to 0.5 u per step, and the safety net below still puts a die that got out back in the box. A safety net puts a die that is still found more than 0.6 outside the box back in its centre.
- **Release** (`holdEnd`, pointerup): per die, position, quaternion, velocity and angular velocity come from the hand world; the **flick** is added to the velocity: the box's velocity over
  the last 0.1 s of hand-world time (`trail`), horizontal, capped per table (`arena.flick`), plus an upward `1 + 0.12 * speed` (the speed counted up to 20 u/s); the resulting speed is capped per table (`arena.throwCap`), positions are
  clamped inside the throwing area (`arena.clamp`: `TRAY_HX - 0.5` in x, `HALF_Z - 0.5` in z in Small; Big also keeps them out of the station and the props). Then a normal **free** `launchRoll` with these specs: no hidden run, no relabel, so the tally counts it. The dice still carry the speed they had
  as the box moved, so the flick comes on top of it (a hard flick is fast; the caps keep it inside the table).
- **Caps per table:** Small: flick 10, box 25, die cap 25 u/s. Big: flick 25, box 60, die cap 33 u/s (the felt is larger and the dice launch harder from the Throw button, `vk` 3.6).
- **Click** (no movement, or a very short press): the dice are dropped from the box and fall (also how a lifted row is dropped). **pointercancel** / lost pointer capture: release without the flick.
- **Hand-throw lock:** with the lock on (button beside Throw, or L) a press on the throwing area turns the camera instead of scooping the dice.
- **Not in the hand box:** Server roll on (several dice) or `Land on` set (one die): pressing only shows a note, the relabel would be visible in the hand. Throw works as before.
- **While held** `dice.state` is `'holding'`; all controls are locked as in any other non-idle state.

## Performance

Measured in pure physics (10 dice of one kind), ms per fixed 1/120 s step before these changes:

| | d4 | d6 | d8 | d10 | d12 | d20 | ball |
| --- | --- | --- | --- | --- | --- | --- | --- |
| hand box | 0.6 | 1.1 | 0.7 | 7.2 | 10.3 | 11.7 | 0.14 |
| table throw | <= 0.3 | <= 0.3 | <= 0.3 | <= 0.3 | 1.6 | 1.1 | <= 0.3 |

Ten d12 or d20 in the hand box needed about 23 ms of physics per 60 Hz frame (2 steps), and the old catch-up (up to 12 steps) then snowballed. Cause: cannon's convex-convex SAT
cost grows with faces x faces, and the trimmed d12/d20 hulls have 32 faces. Changes (`physics.js`, `main.js`):

- **Hand box = spheres.** `makeHand` gives every die a `CANNON.Sphere` of radius = its tip (contains the die, so no overlap at release); `handBox` sizes the box for the biggest tip.
  The throw world still uses the exact hulls.
- **Capped catch-up.** At most 6 fixed steps per frame while rolling and 4 while holding; when the cap is hit the leftover time is dropped (`acc = min(acc, DT)`). The steps and their order are
  unchanged (hidden run and replay stay identical); only the playback speed drops on a slow frame.
- **Hull cache + unique axes.** The trimmed hull of each (hullDef, tip) is built once (`hullShape`); every world gets a new `ConvexPolyhedron` from the cached arrays, with
  `axes` = face normals without parallel/antiparallel duplicates, so the SAT tests half the face directions on d6/d12/d20.
- **Broadphase stays `NaiveBroadphase`.** With about 20 bodies the pair loop is negligible next to the narrowphase, and cannon-es's SAPBroadphase mixes its sort key (AABB lower bound) with
  position +- bounding radius in the sweep and treats the infinite planes poorly, so it could miss pairs for no measurable gain.

Not re-measured after the changes yet.

## Tally

The **Stats** drawer counts how often each number came up, per kind (d4 ... d20, `d100 pair`, `d100 ball`); the **Die** select in the drawer picks the table
(it follows the picker and the last + button; nothing is lost).

- **What counts:** only free throws (Throw button, hand-box throw or click-drop with `Land on = free` / Server roll off). Forced throws are never counted.
  Counted in `showResult`, every die by its kind and shown value (`value ?? number`, so the d10 zero face counts as 10); the d100 pair counts its
  combined value under `d100` (1..100), the ball under `ball`. The header reads `<kind> · N throws`
  and `expected X % each` (100 / sides); each row shows the value, the count, a bar (count / the highest count) and the share of N (`–` while N is 0).
- **Layout:** the **Stats** drawer, opened from the dock; it floats over the table and does not move the camera. The expected share is shown with a decimal comma (`expected 5,0 % each`).
- **Storage:** `localStorage` key `dice-demo-tally-v1`, JSON `{ "v": 2, "d6": { "1": 3, "4": 1 } }`. Every access is in try/catch; if storage is blocked the tally lives in memory until reload.
- **Migration:** older versions stored the ball under `d100`. A stored tally without `"v": 2` is the old layout: on load its `d100` counts move to `ball`
  (once; it is saved back with `"v": 2` right away), and `d100` now means the pair.
- **Reset:** *Reset this die* (the kind shown), and *Reset all* (asks `confirm()` first). Test hooks: `dice.tally` (a copy of the counts) and `dice.resetTally(all)` (no confirm; `true` = every kind, otherwise the one shown).
  Fast throws (`dice.fast`) count too when free.

## Files

| File | Role |
| --- | --- |
| `index.html` | page, styles, importmap |
| `main.js` | scene setup, tray camera fit, input (decorations, hand box, orbit), dock and drawers, throw flow, replay loop (three.js) |
| `scene.js`, `props.js`, `camera.js` | table scene loader, draggable decorations (own cannon world), camera rig (see `table-scene.md`) |
| `scene/` | table, room, props and miniature glb files + `layout.json` |
| `physics.js` | cannon-es world, fixed step 1/120 s, rest detection, headless run, hull trimming, symmetry group from the face normals, hand-box world |
| `dice/models/d4/d6/d8/d10/d10t/d12/d20/d100.glb`, `*.faces.json` | die meshes (circumradius 0.5, gltf Y-up), per-face data and the sharp physics `hull` (`d10t` = tens die of the d100 pair, `d100` = the ball) |
| `dice/icons/`, `dice/results/` | picker icons and result stills |
| `icons/`, `manifest.webmanifest` | page icon, phone home screen icons and the manifest |
| `tools/dice3d.py`, `tools/props3d.py`, `tools/tavern3d.py` | Blender scripts: dice models and stills, decorations, tables / room / layout (see `tools/README.md`) |
| `vendor/` | vendored libraries with their licences |

## How forcing works

1. The throw (position, orientation, velocities per die) is built from a seed and stored as plain numbers.
2. A hidden cannon-es world runs that throw with the fixed 1/120 s step until all dice rest;
   each result is read from the `<die>.faces.json` normals (the entry whose world normal is most aligned with +Y).
3. Each mesh is turned by one of its die's symmetry rotations (see below), chosen so
   the wanted face takes the landed face's place. The physics shape is symmetric, so the turn
   does not change the trajectory (it is equivalent to pre-applying it to the start orientation).
   The turn is applied in the pick-up glide before the throw: the die turns in the hand into its relabelled pose, so the numbers never jump on screen.
   (Free throws involve no relabel.)
4. The same throw is replayed visibly with identical steps (same body order, same specs, same `physDefs()` list). Every die must end on its
   predicted face; a die that does not gets a 0.35 s settle tween to its target and a warning is logged (`roll.fallback`).
   Relabelling never changes a physics shape, so dice knocking each other replay identically too.

## Dice, hulls, symmetries

`h` is the centre-to-face distance, measured from the mesh at load: per face the farthest vertex along the face
direction (all meshes, so recessed numbers never shrink it), averaged, times the die's scale. A resting die sits at
height `h`. There is no per-die shape code: the physics shape comes from `"hull"` in `<die>.faces.json`,
`{ "verts": [[x,y,z],..], "faces": [[i,j,k,..],..] }`, the die's **sharp** polyhedron in glTF axes at the model's own scale
(circumradius 0.5, same units as the `.glb`), faces in cyclic order. `main.js` multiplies the vertices by the die's `DICE` scale and
hands `{ verts, faces }` per die to `makeSim`/`runHeadless`; `physics.js` trims it (below), re-winds every face outward and builds the cannon-es hull.
A `faces.json` without `hull` fails to load with an error.

The bevelled corners of a mesh stop short of the hull's sharp ones, so a sharp hull would prop the die on invisible
tips. Therefore the sharp hull is trimmed (`trim` in `physics.js`): at load the farthest vertex from the centre over all
meshes is measured (`tip`, times the scale; logged next to `h`, model values at scale 1: d4 0.435, d6 0.471, d8 0.458,
against 0.5 for the sharp corners). Every hull corner farther out than `tip` is cut by a plane square to its direction
at distance `tip`: faces keep their cyclic order, the corner becomes the points where the plane crosses its edges, and
each cut corner gets a small cap face (a triangle or quad). `makeSim(dice)` and `runHeadless(specs, dice)` take one `{ h, faces, hullDef, tip, sphere }` per die, `tip`
(default infinity = no trimming); hidden run and replay must pass the same arguments. Visual size comes from the `DICE` table in `main.js`
(all polyhedra x0.8 and the ball a bit larger than the rest: d4 0.92, d6 0.88, d8 0.8, d10 0.76, d10t 0.76, d12 0.8, d20 0.84, ball 1.1):
the scale multiplies model and physics together, so the set looks even. `h` is logged per die in the console.

**Symmetries.** `symsFor(faces)` computes, from the face normals alone, every rotation (3x3, det +1) that maps the set of
`faces[].normal` onto itself, no matter which die: take reference normals `a` = the first and `b` = the first one not parallel to it; for each ordered pair
`(c, d)` of normals with the same angle as `(a, b)`, build the rotation that sends `a` to `c` and `b` to `d` (orthonormal frames
`F(c,d) * F(a,b)^T`), keep it when every normal lands on a normal (dot > 0.999), drop duplicates. Cached per `faces` array.
Counts: d4 12, d6 24, d8 24, d10 10, d12 60, d20 60 (`dice.selfTest()` reports `syms`). Among the candidates for a given
from/to pair the tie-break prefers the one that keeps `up` (or `front` for the d4) closest; without either the first wins.

**Reading.** `read: "face"` (default when missing; d6, d8): the face pointing up is the result. `read: "vertex"` (d4):
`normal` is the corner direction and the corner pointing up is the result; the die rests on the opposite face
(outward normal `-normal`), and `front` is the direction that faces the camera in the show pose.

## Sphere mode (d100 ball)

The ball's `DICE` key is `ball` (label `d100 ball`, `file: 'd100'`, so it loads `d100.glb`/`d100.faces.json`); `d100` is the pair.
`d100.faces.json` has `"physics": "sphere"` (plus the usual `faces[]` with `number`, `normal`, `up`, `read: "face"`; `hull` is optional for it).
`main.js` keeps the flag per model (`m.sphere`) and passes it in the die's `makeSim`/`runHeadless` entry, identically for the hidden run and the replay.
Why a separate mode: 100 near-equal faces make a ball. Its face normals have no useful symmetry group to search for, and a 100-face hull would rest on edges, roll for a long time and need nudging.

- **Shape:** `CANNON.Sphere(h)`, `h` = centre-to-face distance (already times the scale), so a ball lying on a face sits at the right height. No trimming.
- **Rest:** the ball is done when it is `calm` or `still` (never needs a face within `FLAT` of up). Rolling drag applies whenever it is low
  (`y < 1.6 h`, not only when slow) and is stronger (`SPHERE_DRAG` 0.98 per step), so it stops within a few seconds. The 5 s limit still applies.
- **Reading:** at rest the face most up is read as usual, but the ball is never flat on it, so `finishRoll` always runs the 0.35 s `fix` tween (`tiltFix`)
  that tips the ball onto that nearest face (and sinks it to `h`). Then the usual yaw turn / lift follows. Forced throws end on the target: the relabel already put the target
  face where the landed face is, so the tween levels exactly that face.
- **Land on:** any rotation is a symmetry of a sphere, so `symmetryFor(faces, from, to, true)` returns the shortest-arc rotation (3x3 row-major, Rodrigues; half a turn about
  an axis square to the normal for exactly opposite faces) taking `faces[from].normal` onto `faces[to].normal`. No group is built from the 100 normals (`symsFor` is not called for the ball; `dice.selfTest()` reports `syms: 'any'`).
- **Lift:** the ball grows to 1.8x when lifted (`lift` in `DICE`).
- **UI:** the Stats drawer and the Land on select get 100 rows/options (the panel scrolls inside). `dice.sphere` tells tests which mode the first die uses.

## Adding a die

1. Export `dice/models/<name>.glb` (circumradius 0.5, Y-up) and `dice/models/<name>.faces.json` (see `faces-json.md`): `die`, optional `read`, `faces` (one per face, with
   `number`, `normal`, and `up` for face dice or `front` for vertex dice, optional `value` shown instead of `number`) and `hull` (sharp polyhedron, see above).
2. Add `<name>: { scale }` (optional `label`, `lift`, `file` when the file name differs from the key) to `DICE` and an entry to `KINDS`
   (`{ dice: [<name>], sides }`; the panel, picker and tally are built from it) in `main.js`, and `dice/icons/<kind>.webp` (128x128, transparent) for its panel row. That is all the code a new die needs. A ball also sets `"physics": "sphere"` in its `faces.json` (above).
3. Bump `MODEL_V` in `main.js`. Check with `dice.selfTest()` (0 mismatches, `hist` over all faces, `syms` as expected) and a Land on run per face.

## Test hooks (`window.dice`)

`setDie(kind)` / `setHand([...kinds])` (promise, idle only), `throwTo(value, seed)` (one die, Land on), `throwHand(seed, serverRoll)` (whole handful;
`fast = true` finishes synchronously), `last` (the roll: `seed`, `forced`, `matched`, `total`, `entries[{ kind, value, parts }]`,
`dice[{ kind, name, target, want, predicted, matched, face, value, yaw }]`, `server`, `ok` = every forced die shows its wanted value),
`selfTest(n)` (current handful: same throw twice -> same bits; for several dice `syms` and `hist` are per die), `hand`, `die`, `pose()` (first die plus `dice[]`),
`h`/`tip`/`sphere`/`hull` (first die), `tex` (tier key `'full'|'high'|'light'`) / `setTex(t)` (promise<boolean>; same path as the Dice textures setting, idle only), `tally`, `resetTally(all)`, `lift`, `state` (also `'gliding'` while the camera goes to the tray), `area` / `setArea('small'|'big')` (promise<boolean>, idle only; `selfTest`, `bench`, `throwTo`, `throwHand` use the current table), `physArena()` (the arena the next throw would use), `trace`, `breakReplay`, `rig` (camera rig: `mode`, `toTray`, `toTable`...), `props` (decorations), `sceneInfo` (theme, layout). Throws from the table view first glide to the tray; with `fast = true` they start at once.
`hand2` drives the hand box with screen coordinates (px), through the same functions as the pointer events: `start(x, y)` (true when scooped; false and a note for Server roll / Land on, or when not idle), `move(x, y)`, `end()` (release with the flick, the throw starts), `info()` (box position, size, dice positions in the hand world, or null). `state` is `'holding'` in between; the hand world advances in the frame loop, so wait frames between the calls.

## Vendored libraries

See `THIRD_PARTY_NOTICES.md` for versions and licences. The folder layout under `vendor/three/` mirrors the npm package, so GLTFLoader's relative imports work; the importmap in `index.html` maps `three`, `three/addons/` and `cannon-es`.

## Known limits

- Frame times were only measured with software WebGL (SwiftShader) in a headless browser; real GPUs and phones are not benchmarked. The first load is large (about 30 MB on phones).
- If Lift result is switched off while a result is waiting to lift, the die stays as it landed (the on-table turn only runs right after a throw).
- Touch input is implemented with pointer events but has had little testing on real touchscreens.
- The d100 ball's rolling behaviour (drag 0.98, rest time) is tuned by eye and may need adjusting for other tables.
- The hand box (collisions of hull dice with its thin boxes, feel on touch, sizes) has had little testing outside automated checks.
- A lifted row of many dice on a phone is shrunk to fit the screen width, so 10 dice show small.
- **Cocked dice:** a die rests when it has been still or calm for 0.5 s, flat or not. A die
  leaning on a wall or on another die stays cocked as it froze and is read by its face closest to up (`faceUp`), as at a
  real table; there is no hop any more. A flat die that keeps trembling in a jam counts as resting after 0.75 s of
  near-stillness (`QUIET_REST`), and a flat, nearly still die gets rest friction (`SETTLE` 0.92 per step). After 5 s
  (`MAX_STEPS`) every die is frozen where it is. Forced results still land exactly: the hidden run and the replay
  freeze at the same step, and the target is relabelled onto the face closest to up. `window.dice.bench(n, 'free'|'hand')`
  measures settle times (simulated seconds, throws with cocked dice, throws hitting the limit).
- Rolls are decided in the browser in this demo. In a real tabletop a server or game master can decide the result and this method only relabels (see `faces-json.md`).
