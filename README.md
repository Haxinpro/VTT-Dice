# vtt-dice

A set of 3D dice for virtual tabletops, plus a browser demo that throws them
on a tavern table. The dice are black marble with engraved gold numbers: d4,
d6, d8, d10, d12, d20, the percentile pair (d10 tens + d10) and a 100-face
ball. You can use the models in your own tabletop; the demo shows one way to
throw them with physics and how to make a throw end on a chosen number.

**Try it in your browser: [haxinpro.github.io/VTT-Dice](https://haxinpro.github.io/VTT-Dice/)**

![VTT dice demo: seven marble dice lifted above a hexagonal tavern table, total 49 with a natural 20, and the control dock below](docs/screenshot.webp)

The first version of this project, with the dice set and a simple throw demo
without the tavern, is still available as release
[v1.0.0](https://github.com/Haxinpro/VTT-Dice/releases/tag/v1.0.0).

## Run the demo

The demo is plain HTML and JavaScript with no build step and no network use at
runtime (the libraries are in `vendor/`). ES modules need http, so serve the
folder:

```
python3 -m http.server 8790 --bind 127.0.0.1
# open http://127.0.0.1:8790/
```

Because it is static, the folder also works on GitHub Pages; the live demo
linked above is served that way from this repository.

Requirements:

- A browser with WebGL and support for ES modules and import maps.
- A large first load: the table, the room and the miniatures are several
  megabytes each, about 30 MB on a phone.
- Settings are kept in the browser's `localStorage`. Nothing is sent anywhere.
- Touch is supported, but it has had little testing on real devices.

## The demo

The dice roll on a hexagonal table in a tavern. The table has a felt tray
pocket in front and a holder with ten slots where the dice wait.

- **Throw on** (View): the Dice tray (the tray pocket) or the Whole table (the
  dice roll on the whole felt). Three themes: Walnut, Oak, Ebony.
- **Room** (Settings): HD, Lite or Table only. Phones start on Lite.
- **Dock** at the bottom with drawers: **Dice**, **Roll**, **Stats**,
  **History** on the left; **View**, **Items**, **Settings** and
  **How it works** (Info button) on the right. The **Throw** button sits in the
  middle.
- **Dice**: one die, or up to 10 at once (the d100 pair counts as two).
  The +2 and Max toggles in the drawer header change what + and − do while on:
  + adds two of that die or fills up to 10 with it, and − removes two or all
  of it. With a keyboard, Ctrl + click on + doubles that die and Shift + click
  fills up to 10. Clear puts them all back.
- **Throw**: the Throw button or Space. Or throw by hand: press the tray, shake
  and release; a faster flick throws harder. When you throw on the whole table
  you can do this straight from the table view.
- **Hand-throw lock** (the lock button beside Throw, or L): while it is on,
  pressing the felt turns the camera instead of grabbing the dice. Throw and
  Space still work. Handy while moving the miniatures.
- **Result**: a hex token shows the total. Click it to see each die. A natural
  20 or natural 1 on a d20 gets its own effect on the token and a glint on the
  die.
- **History**: the last 10 throws, each with its dice and total.
- **Real physics**: three.js draws, cannon-es simulates; fixed time step, rest
  detection and a safe fallback so a die always ends on a face.
- **Chosen results**: "Land on" (one die) and "Server roll" (a handful, a
  random result per die picked as a server or game master would) simulate the
  throw, then relabel the dice by a symmetry so the throw ends on the chosen
  number, and replay it. See `docs/faces-json.md`.
- **Stats**: counts how often each number came up, per die (free throws only).
- **Camera**: drag to orbit, wheel or pinch to zoom, W A S D or the arrow keys
  to move the view (on a touch screen: the joystick at the bottom left, with
  turn buttons above it, − / + zoom buttons under it; each can be turned off
  in Settings), Home to recentre, **Look at the table** to leave
  the tray.
- **Decorations and miniatures**: drag them around; they tip over and can be
  put back in the cup holders. While holding a miniature, Q and E turn it (on a
  touch screen: twist a second finger around it). **Items** hides a group or
  puts everything back.
- **Hide UI** (button in the dock, or H): only the table stays on screen. A new
  result still shows for a few seconds.
- **Settings**: Theme, Dice textures (Full / High / Light), Room (HD / Lite /
  Table only), Shadows (On / Off), Frame limit (30 fps, 60 fps or the display
  rate), Controls (Auto / Touch / Mouse: touch controls add the joystick and
  touch wording in How it works; Auto picks by device).

### Controls

| Input | What it does |
| --- | --- |
| Throw button, Space | Throw the dice waiting in the holder |
| Press the tray, shake, release | Throw by hand |
| L, lock button | Lock or unlock the hand throw |
| Drag on the table | Orbit the camera |
| Wheel, pinch | Zoom |
| W A S D, arrow keys, touch joystick | Move the view |
| Home | Recentre the view |
| Drag a decoration or miniature | Move it |
| Q / E, two-finger twist | Turn a held miniature |
| Max on, then + (or Shift + click on +) | Fill the handful up to 10 dice |
| +2 on, then + / − | Add or remove two of that die |
| Ctrl + click on + | Double that die |
| ⟳ / ⟲ above the joystick | Turn the view (touch controls) |
| − / + under the joystick | Zoom (touch controls) |
| H | Hide or show the UI |
| Esc | Close the open drawer |

More detail about the demo is in `docs/demo.md` and `docs/table-scene.md`.

## Use the dice in your VTT

Everything you need is in `dice/`:

- **3D**: `dice/models/<die>.glb` + `<die>.faces.json`. The `.glb` has two
  materials (`body` and `numbers`); the `.faces.json` says which face is which,
  how to read a result and gives a physics hull. The full set has 2048 px
  textures; `dice/models/high/` (1024 px) and `dice/models/light/` (512 px) are
  the same models with lighter textures for phones and weaker GPUs; your VTT
  picks the set (the demo starts on Full, or on Light on touch devices, and
  Settings changes it).
- **2D**: `dice/results/<die>/<value>.webp`, 512 x 512 pictures with
  transparent background of every die showing every value.
- **Icons**: `dice/icons/<kind>.webp` for a picker.

The integration guide is **[docs/faces-json.md](docs/faces-json.md)**: file
format, reading a result, and forcing a result. You do the integration in your
own engine; the demo code (`main.js`, `physics.js`) is a working example.

## Regenerating the models

`tools/dice3d.py` builds the dice models and pictures, `tools/props3d.py` the
decorations and `tools/tavern3d.py` the table, the room and the layout. All
three run in Blender 5.x, see [tools/README.md](tools/README.md).

## Project layout

```
index.html, main.js, physics.js   the demo: page and UI, throw flow, dice physics
scene.js, props.js, camera.js     the tavern scene loader, draggable items, camera rig
vendor/                           three.js and cannon-es (MIT)
dice/models, icons, results       the dice set
scene/                            tables, room, props, miniatures, layout.json
icons/                            page icon, phone home screen icons
manifest.webmanifest              home screen entry
docs/                             integration guide, demo notes, scene contract
tools/                            Blender generator scripts (dice3d.py, props3d.py,
                                  tavern3d.py), glb_tiers.py, stamp_xmp.py
```

## Licences

| What | Licence |
| --- | --- |
| Code (`index.html`, `main.js`, `physics.js`, `scene.js`, `props.js`, `camera.js`, `tools/glb_tiers.py`, `tools/stamp_xmp.py`, docs) | MIT, see `LICENSE` |
| Assets in `dice/`, `scene/` and `icons/` | CC BY 4.0, see `LICENSE-ASSETS.md` (credit: Haxinpro) |
| `tools/dice3d.py`, `tools/props3d.py`, `tools/tavern3d.py` | GPL-3.0-or-later, see `tools/LICENSE` (they run inside Blender's Python API) |
| `vendor/` | MIT (three.js, cannon-es), see `THIRD_PARTY_NOTICES.md` |

The digits use the letter shapes of Noto Sans Bold (SIL Open Font License 1.1).

## Credits

Dice, scene, code and pictures by Haxinpro. Built with
[three.js](https://threejs.org), [cannon-es](https://github.com/pmndrs/cannon-es)
and [Blender](https://www.blender.org). Full list: `THIRD_PARTY_NOTICES.md`.

This project is not affiliated with or endorsed by any tabletop game publisher.
