# Studio Fields 0.17.1 user guide

This folder is a self-contained user guide for Studio Fields 0.17.1 (the add-on on the `particles-ui-noise` branch). Open `index.html` in any browser. It works offline: no build step, no CDN, no web fonts. Clips are in `media/` as MP4 (H.264) with a GIF of each.

Studio Fields is by Studio Kekere and licensed GPL-3.0-or-later. Cinema 4D and NeXus are mentioned only as workflow references; the guide has no branding from them and claims no affiliation.

## What is covered

Every section of `docs/guide-brief/feature-inventory.md` maps to a part of the guide:

- **Object kinds**: each kind has its own section (Fields, Cloners, Effectors, Layers, Deformers, Paper, Conform, Pose Morph, Weight Maps, Dissolve, DynaCurve, Particles)
- **Option lists**: shown as tables of options in the section of the setting that uses them (for example Field shapes, cloner patterns, emitter shapes, noise types, blend modes)
- **Particle modifiers (19)**: [Particles > Particle modifiers](index.html#particles), one subsection each (`#pm-gravity` … `#pm-spin`)
- **Operators by area**: [Operator index](index.html#operators), generated from the inventory and checked against the registered operators; each also appears in the section that uses it
- **Scene Stack**: [Scene Stack](index.html#stack)
- **Maintenance and scripting**: [Where everything is](index.html#workspace), [Python API](index.html#api), [Troubleshooting & FAQ](index.html#troubleshooting)

Sections, in order:

- [What Studio Fields is](index.html#what)
- [Who it is for](index.html#who)
- [Feature overview](index.html#overview)
- [Install and upgrade safely](index.html#install)
- [5-minute quick start](index.html#quickstart)
- [Where everything is](index.html#workspace)
- [Fields](index.html#fields)
- [Forces](index.html#forces)
- [Cloners](index.html#cloners)
- [Fracture](index.html#fracture)
- [Effectors](index.html#effectors)
- [Cloner layers](index.html#layers)
- [Clone Dynamics](index.html#dynamics)
- [Soft Body and Cloth](index.html#simulations)
- [Deformers: Bend, Twist, Bulge, Taper, Shear](index.html#deformers)
- [Paper presets](index.html#paper)
- [Conform to Shape](index.html#conform)
- [Pose Morph](index.html#posemorph)
- [Weight Maps](index.html#weightmaps)
- [Dissolve](index.html#dissolve)
- [DynaCurve](index.html#dynacurve)
- [Particles](index.html#particles)
- [Shader nodes and per-clone materials](index.html#shaders)
- [Scene Stack](index.html#stack)
- [Python API](index.html#api)
- [Operator index](index.html#operators)
- [Troubleshooting &amp; FAQ](index.html#troubleshooting)
- [Version notes](index.html#versions)
- [Known issues and limits](index.html#issues)

Setting names, defaults and tooltips in the tables were read from the add-on registered in Blender 5.1.2, not written from memory. Claims about behaviour were checked in the code or by running Blender.

## Clips

Rendered headless with Blender 5.1.2 (the `bpy` module), Workbench for most and EEVEE where particle colour matters, at about 960 × 540 (540 × 960 for the 9:16 versions), 24 fps, 2–5 second loops. Every GIF is under 6 MB.

| Section | Clip | MP4 | GIF |
|---|---|---|---|
| Feature overview | `cloner_layouts` | 0.2 MB | 1.1 MB |
| Feature overview | `effector_random` | 0.4 MB | 1.8 MB |
| Feature overview | `field_noise` | 0.5 MB | 3.7 MB |
| Feature overview | `layout_morph` | 0.3 MB | 1.4 MB |
| Feature overview | `deform_bend` | 0.1 MB | 0.5 MB |
| Feature overview | `paper_curl` | 0.1 MB | 0.8 MB |
| Feature overview | `fracture` | 0.7 MB | 1.6 MB |
| Feature overview | `dynamics_pop` | 0.3 MB | 1.7 MB |
| Feature overview | `softbody` | 0.1 MB | 1.0 MB |
| Feature overview | `posemorph` | 0.1 MB | 0.2 MB |
| Feature overview | `conform` | 0.2 MB | 0.7 MB |
| Feature overview | `dissolve` | 0.2 MB | 1.2 MB |
| Feature overview | `dynacurve` | 0.2 MB | 1.1 MB |
| Feature overview | `particles_turbulence` | 1.7 MB | 3.0 MB |
| 5-minute quick start | `qs_cloner` | 0.7 MB | 1.4 MB |
| Fields | `field_linear` | 0.3 MB | 0.7 MB |
| Cloners | `cloner_curve` | 0.1 MB | 1.8 MB |
| Fracture | `fracture_vertical` | 0.5 MB | 1.6 MB |
| Effectors | `effector_target` | 0.6 MB | 2.6 MB |
| Effectors | `effector_formula` | 0.7 MB | 4.0 MB |
| Cloner layers | `layout_morph_vertical` | 0.2 MB | 1.7 MB |
| Paper presets | `paper_curl_vertical` | 0.1 MB | 1.3 MB |
| Dissolve | `dissolve_vertical` | 0.2 MB | 1.8 MB |
| Particles | `particles_turbulence_vertical` | 1.7 MB | 5.7 MB |
| Particles | `particles_fountain` | 0.7 MB | 1.3 MB |
| Particles | `particles_vortex` | 1.7 MB | 3.1 MB |
| Particles | `particles_curve` | 1.2 MB | 2.7 MB |

## UI captures still to record

These need the Blender interface, which can't be captured headless. Each is a dashed box in the page marked **UI capture to record**, with an id. To fill one, record the clip, save it as `media/ui-<id>.mp4` (and a GIF), and replace the `<div class="placeholder" id="ph-<id>">` block with a `<figure class="clip">` like the others.

| Id | Section | What to record |
|---|---|---|
| `launcher` | Where everything is | The launcher bar open on the Cloner group, then on Particles > Motion. |
| `panel` | Where everything is | The Studio Fields panel in the N sidebar with a cloner selected, Layout tab open. |
| `field-preview` | Fields | A Sphere Field with Value Preview set to Slice, then to Points. |
| `weightmap` | Weight Maps | A Weight Map with Viewport preview on, painted by a moving Sphere Field, in Material Preview. |
| `shader-nodes` | Shader nodes and per-clone materials | The Shader Editor Shift+A > Studio Fields menu, and a Clone Colors node wired into a Principled BSDF. |
| `scene-stack` | Scene Stack | The Stack with a cloner (two effectors, a Layout Morph layer and their Fields), a mesh with a Bend, and an emitter with three particle modifiers. Show a drag in progress with the insertion line. |

## Broken or unclear things found while writing

Checked in the code or in Blender 5.1.2. They are also listed for users under [Known issues](index.html#issues) where they affect them.

- **Sticky and Follow Geo cloner layers fail.** The Stack + menu offers them, but the layer type is not in the registered enum and the `surface_*` settings the panel draws for them do not exist, so adding one raises an error. (The Sticky and Follow Geometry *particle modifiers* are fine.)
- **Clone Dynamics and forces do nothing on Fracture cloners or on cloners with deformer layers** (Bend, Twist, Bulge, Taper, Shear), although the Dynamics tab is offered.
- **The cloner Forces simulation tab cannot be opened.** `simulations.draw_cloner` has a FORCES branch (Dynamics reacts to Force Fields, Push, Vortex, Wind, Turbulence), but nothing adds `FORCES` to the cloner's simulation tabs and its on-state is never true. `sf.dyn_forces` is therefore only reachable from Python.
- **DynaCurve's Curve output does not show in Workbench renders.**
- `layer.random_animate` and `layer.random_spin` are registered but nothing reads them and the panel does not draw them.
- `sf.emit_gravity`, `sf.emit_turbulence` and `sf.emit_drag` are registered but not drawn; the matching particle modifiers do the job.
- The repository README's launcher section no longer matches `shelf.py` (groups and tool lists differ). The guide follows `shelf.py`.
- The README header says "verified on 5.3.0" while its install step says the build was validated on 5.1.2. The guide says it was tested on 5.1.2.
- Particle and cloner simulations begin at the scene's Start frame, so a frame range that starts later than the effect should be under way shows it empty at first. Not a bug, but easy to trip over; it is in Troubleshooting.

## How this guide was made

`index.html` is a single static page written from the code and the registered properties of the add-on. The add-on code was not changed. To update a setting's text, edit the page directly.

