# Studio Fields 0.7.1 — new features and quick start
For Blender 5.1+. Tested with Blender 5.1.2 on Linux. Prototype release: back up real projects first.

## 0.7.1 startup hotfix
The 0.7.0 compatibility migration accessed scene data during restricted add-on registration. This caused `_RestrictData` / missing `objects` on enable. Migration now defers until registration finishes; its pending timer is cancelled on disable. Load-time migration remains available.

If 0.7.0 failed to enable, restart Blender to clear partial registration before replacing it. Install this ZIP as the replacement, restart, and enable only one Studio Fields version. Existing 0.7 example projects remain compatible.

## Install
1. Save your work and keep the 0.6 ZIP for rollback.
2. Disable the old Studio Fields. Preferences → Add-ons → Install from Disk → studio_fields-0.7.1.zip. Keep the ZIP zipped. Do not enable two versions.
3. Restart Blender and enable Studio Fields.
4. Open the included example project. Choose a scene from Blender's scene picker at the top; select its SELECT / OUTER object. Settings are in N → Studio Fields or wrench / Modifier Properties → Studio Fields. Both panels edit the same settings.
5. For an older project, first work on a copy. Run F3 → Refresh Toolkit Nodes to upgrade managed graphs. This does not automatically opt old layers into the new sampling behavior; use the button below when ready.

## 1. Layers now sample the result ABOVE them
New layers enable **Sample preceding layers (sequential)** by default. A Field attached to a Transform BELOW a Radial Layout Morph therefore sees the ring positions. The same Transform ABOVE the Morph sees the earlier honeycomb positions. Evaluation is rebuilt from the stack each frame; no simulation cache or stored history is needed.

Try: Honeycomb base → Layout Morph (Target Radial, Strength 1) → Transform (Z offset 2) → Sphere Field mask. Move the sphere around the ring. Then move the Transform above the Morph to compare.

**Old 0.6 scenes:** their original-layout sampling is deliberately preserved. In Layers, click **Use Sequential Masks** to opt the existing stack in. Undo restores the old choice. The button refuses animated/driven mask-space switches or NLA stacks instead of overwriting their meaning. Individual layers still allow original-layout sampling as an explicit alternative under Field masks.

A full-strength Layout Morph replaces earlier position/rotation offsets with its target. Scale is retained. Transforms AFTER it modify that target. Order matters, but it does not mean every operation is additive or that a full morph must preserve an earlier lift. There is no collision avoidance.

## 2. Color / Material Offset
This is a cloner LAYER, not a new Field type.

1. Give the source object a material. Select the cloner.
2. Layers → Add Layer → **Color / Material Offset**.
3. Choose **To**, the destination material. Leave **From** empty to affect all original material slots, or choose one original material to limit replacement.
4. Choose **Smooth blend** or **Switch**. Smooth blends the complete surface/volume shader rather than only an RGB color; Switch replaces the material when masked Strength exceeds the threshold.
5. Under Field masks, Create Field Mask → Sphere (or link an existing Field). Move/scale it. Strength fades the layer; the Field says where it happens.
6. Click Apply Changes / Refresh Material Mix when shown. View in Material Preview or Rendered mode; ordinary Solid shading is not a reliable preview of shader blending.

**No masks = everywhere. Missing enabled Field = no effect.** Remove the slot to make it global again; merely deleting its Field does not do that. Masks use the positions entering THIS layer, so a Color layer below a lift samples the lifted positions.

**Costs and limits:** material layers realize the cloner's instances, increasing memory use. Smooth creates managed shader snapshots without changing the original materials. After editing a source shader, refresh the material mix. Original shader keyframes/drivers are not automatically live-linked into these snapshots. Common built-in node shaders are supported, not every possible custom/OSL setup; unsupported nodes produce a warning. Use Switch for exact material datablock replacement or unsupported Smooth shaders. Generated/Object coordinates, displacement and object-dependent shader behavior can differ after realization. UV-based source textures are generally the safer choice. From filtering refers to original source slots, even when multiple material layers are stacked. Material slots introduced only by arbitrary custom Geometry Nodes graphs may not be discoverable; DynaCurve's assigned output/wrap materials are handled.

## 3. DynaCurve — Dynamic Curves
Find it: **Studio Fields launcher → Curves → DynaCurve**, F3 → Create DynaCurve, or the Studio Fields Add menu.

### Simple: your first flower-like fan
- Create DynaCurve. Set Strands 12, Length 4, Bend about 130°. Keep Spread Z at 360°.
- Output & width → Ribbon; set Width around 0.3. Open Width profile to taper the ends.
- Animate Bend from 20° to 130° using hover + I at two frames. Or open Blend shape A → B, set Length/Bend/Curl/Twist B and animate Shape blend from 0 to 1.
- Strand distribution controls spread XYZ, base rotation and root spacing. Points per strand controls curve sampling, not the number of strands.

### Modes
- **Simple:** procedural strands with Length, Bend, Curl, Twist, distributed rotations and root spacing. A/B blends these shape parameters; it is not an arbitrary source-object shape morph.
- **Source Curve:** choose an ordinary Blender Curve, then Apply. Its splines are resampled and can use the growth, output and motion controls. Use an unbeveled center-line Curve, not mesh-only evaluated output. The original curve data is not overwritten. Without a source, a Simple preview remains visible.
- **Turtle:** bounded drawing rules and presets. Edit the program/rules, then Apply / Rebuild. These are structural edits, not a live grammar simulation.

### Growth
Start 0 and End / growth 1 show the complete strand. Animate End from 0 to 1 to reveal it. Offset shifts the displayed range. Values are fractions (0.5 = half), not percentages.

Grow strands together ON grows every spline at once; OFF finishes one before starting the next. Restrict to 0–1 keeps samples on the curve. With it off, ends extend along endpoint tangents; it does not generate new curved sections beyond the source. At zero growth, points collapse; no new topology is born.

### Output
- Curve, Rails, Curve + Rails: center lines / two width rails. They are curve geometry, not automatically renderable tubes.
- Tube: swept circular profile; Tube sides sets cross-section resolution.
- Ribbon: flat swept strip.
- Mesh Wrap: select a sufficiently subdivided ordinary mesh. Pick its long signed axis and Apply. One mesh copy is wrapped per curve. Stretch to fit maps its length over the full curve; off preserves longitudinal scale and can extend along end tangents. Mesh offset moves it along the path. Apply source scale first; no automatic subdivisions or collision correction are added. Source materials are retained. Width profile controls the swept outputs, not the wrapped mesh's cross-section.

The example flower uses Mesh Wrap with an editable subdivided +Z petal. Select OUTER or INNER DynaCurve and play frames 1–120. This is two independent strand sets, not a Cinema 4D cloner hierarchy port.

### Motion & Fields
Wind offset XYZ adds a root-pinned directional displacement. Turbulence amount adds time-varying noise; Noise scale, speed, phase and root pin falloff control it. Add/link a Field under Motion & Fields to localize it. Motion strength fades it. The same Field can be shared with cloner layers or deformers.

Motion is **deterministic procedural deformation**, not a physics solver. Scrubbing to the same frame returns the same shape; no bake is needed. It does not consume Blender Force objects or implement collisions, inertia or spring dynamics. To multiply a DynaCurve setup, use Duplicate DynaCurve (independent managed nodes), or choose it as a cloner's Source.

### Turtle cheat sheet
- `F`: draw one step. `f`: move without drawing. `F(4)` / `f(4)`: repeat that many steps.
- `+` / `-`: turn; `&` / `^`: pitch; `\` / `/`: roll; `|`: reverse. Default angle comes from the Angle control. `+(90)` uses an explicit angle in degrees.
- `[` stores position/orientation; `]` returns to it to branch.
- Program `F`, rule `F=F[+F]F[-F]F`, iterations 2 is a simple branching start.
- One replacement rule per line, one-letter key. Presets include Tree and Zigzag.

No Python/eval is executed. Limits: 20,000 expanded symbols/drawing steps, 6 iterations, branch depth 256 and per-command repeat up to 4096. Invalid programs report an error and retain the last valid graph. Structural grammar/step/angle changes require Apply; animate growth or motion afterward instead.

Simple supports up to 256 strands. Sampling is reduced toward a 100,000-point budget; an externally supplied source already containing more than 50,000 splines can exceed that minimum two-point budget. Mesh Wrap, tube sides and cloned outputs can multiply this dramatically. These are safety guardrails, not a promise of interactive performance. Start small.

## Reference-video coverage / honest scope
Included: procedural strand count/length/steps; rotation spread; bend/curl/twist; parameter A/B blending; animated opening; mesh-on-strand wrapping and fit/keep-length; source-curve mode; width profile, rails/center/both; start/end/offset, bounded/unbounded extension, together/sequential growth; noise and field-masked motion; bounded Turtle drawing/branching rules.

Not claimed: exact MoSpline mathematical behavior, native Cinema 4D effectors/forces, full Turtle language compatibility, automatic arbitrary cloner-hierarchy shape blending, topology generation for arbitrary source meshes, collision avoidance or a full dynamics solver. It is an original Blender Geometry Nodes implementation, not MoSpline/NeXus/X-Particles parity.

## Included example project
- Scene 01: Honeycomb → ring, Field-masked lift, ceramic → copper shader blending. Play 1–120.
- Scene 02: animated Mesh Wrap flower. Select OUTER / INNER DynaCurve. Play 1–120.
- Scene 03: Turtle branches with procedural noise.
- Text block START HERE contains quick scene instructions. Sources are off-stage and editable.

## Validation and known boundaries
Runtime tests cover the exact layer-order case, a real 0.6 migration fixture, original shader preservation/filtering, fractional material weights, missing masks, independent duplicates, six wrap axes, output modes, bounded grammar, save/reopen and no graph allocation on numeric changes. Desktop checks cover the native controls and sequential-mask undo/redo. A render exposed Blender 5.1's explicit Curve to Mesh Scale input; this is connected and radius regression-tested in this build.

Linux Blender 5.1.2 is the tested environment; this is not a guarantee for every Windows/macOS GPU or production scene. Keep backups. Full testing details are in VALIDATION.json inside the add-on archive.
