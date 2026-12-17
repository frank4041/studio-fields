# Studio Fields — User Guide Brief (for a cloud session)

## Task

Write a complete, standalone user guide for Studio Fields (this repo), with GIFs and short videos.
It starts with a summary of the tool, then goes **really in depth** on every feature.
It may later be added to the owner's website, so build it as a portable static site.

## Version

Document **0.17.1** (branch `particles-ui-noise`). `main` is still on 0.16.3.
Read the modules for real behaviour: `README.md` is partly out of date (its launcher section, for
example, lists fewer tools than the code, and it does not cover the particle system in depth).

## Structure

1. **Summary**
   - What Studio Fields is: nondestructive motion-graphics toolkit for Blender 5.1+, built on Geometry Nodes
     from Python.
   - Who it's for.
   - Feature overview, with one clip per family.
   - Install and safe upgrade (see `README.md`: "Install / upgrade safely", F3 > Refresh Toolkit Nodes).
   - A 5-minute quick start: cloner + Field + effector, then a particle emitter with Turbulence.
2. **In depth, one section per feature.** For each one cover:
   - What it does.
   - How to create it: launcher, F3, Modifier tab, `api.run`.
   - Every setting and what it changes.
   - Tips, gotchas and limits.
   - A worked example with a clip.

   [`feature-inventory.md`](feature-inventory.md) lists every operator and the main option lists, so
   nothing is missed.
3. **Reference**
   - Scene Stack.
   - Python API (`api.py`: `api.run`, `api.describe`, `bpy.ops.studio_fields.run`).
   - Troubleshooting and FAQ: fail-closed Field deletion, Apply Changes, baking, undo, Refresh Toolkit Nodes.
   - Version notes.

## Media

- Make the clips in headless Blender 5.1+. Downloading the official Linux build from blender.org into
  the container is fine.
- Install the add-on into a throwaway `BLENDER_USER_RESOURCES` folder at
  `extensions/user_default/studio_fields`, the same way `tests/run.ps1` does, then enable
  `bl_ext.user_default.studio_fields`.
- Background runs have no timers. After changing settings, call the update pump (`updates.pump()`, see
  `tests/harness/sfh.py`) before rendering.
- Build scenes with `api.run('add_grid', active='Cube', ...)` and the other operators, or the property
  groups (`obj.sf.*`).
- Render with Workbench or EEVEE at a small size (for example 960×540), 2–5 s loops.
- Export every clip as both MP4 (H.264, for the page) and GIF (ffmpeg palettegen/paletteuse, ≤ 6 MB).
- Make a few 9:16 short-form versions (1080×1920 or 540×960) of the most striking ones: particles with
  Turbulence, Dissolve, Fracture with Dynamics, Layout Morph and Paper curl.
- The UI can't be captured headless (panels, launcher, Scene Stack). Leave clearly marked placeholders
  and list them in `guide/README.md` so the owner can record those by hand.

## Output

- `guide/index.html`, a single page with sidebar navigation, plus `guide/media/`.
- It must work offline from the file system, with no build step and no CDN dependencies.
- Use clean, dark, readable styling suitable for a Blender add-on site.
- `guide/README.md` should list what's covered, the placeholders still to record, and anything found to
  be broken or unclear in the add-on while making clips.
- Commit to a new branch `docs/user-guide` and push it. Don't open a PR and don't change the add-on code.

## Rules

- Cinema 4D and INSYDIUM NeXus are workflow references only. No branding, no implied affiliation.
  Saying an idea is "like Cinema 4D's" is OK where the UI tooltips already do so.
- Studio Fields is by Studio Kekere, licensed GPL-3.0-or-later.
- Be accurate: when unsure how something behaves, check the code or test it in Blender. Never guess.

## Architecture notes (from the developer handover)

- **Particle system.** An emitter is a mesh with `sf.kind == 'EMITTER'` and a Geometry Nodes modifier.
  `particles.build()` writes its simulation-zone graph. Each frame runs:
  1. Birth: rate, cap, Only Where.
  2. The modifier stack, top to bottom.
  3. Store and kill: velocity, age, deaths.
  4. Output as points or instances: look, trails, streaks.
- **Particle modifiers are objects** (`sf.kind == 'PMODIFIER'`). One modifier can be shared by several
  emitters. Copy / Paste / Paste Linked work in the emitter stack and the Scene Stack. Order matters
  (for example, Drag after Gravity limits the fall).
- **Max Particles caps the rate.** In Rate mode, birth is held to `max / (life × (1 + life variation))`.
  A Raise Max button appears when Rate × Life exceeds Max.
- **Turbulence** has 7 noise types (`noise_types.py`): Simplex, Curl, Turbulence, Wavy Turbulence,
  Voronoise, fBm and Cubic. It runs in Flow or Force mode.
  - **Fine Layers** add smaller copies of the flow (Layer Size, Layer Strength).
  - **Drift** (new in 0.17.1) adds steady travel along the modifier's −Z arrow, so particles follow the
    curls and travel at the same time. Rotate the modifier object to aim it.
- **Kill modifier.** Curve `p_kill_end` was fixed in 0.17.1.
- **Only Where** limits emission to a vertex group or a Weight Map ("Use Map").
- **Numbers are driven, structure is rebuilt.** Sliders update live. Mode or shape changes rebuild the
  graph, usually automatically (Auto Apply), otherwise with the Apply button.
- **Field deletion is fail-closed.** Deleting a linked Field mutes the effect rather than giving it full
  influence. No Field slots at all means global influence.
- **Cloner layers** evaluate top to bottom: Transform, Layout Morph, Sticky / Follow Geometry, plus
  effectors as objects. Reordering keeps keyframes attached. Structural edits are refused while the
  object has NLA tracks.
