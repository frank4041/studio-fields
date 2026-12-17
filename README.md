# Studio Fields 0.17.1 — Blender 5.1+ (verified on 5.3.0)

An original, nondestructive motion-graphics toolkit built on Geometry Nodes. Cinema 4D and NeXus are workflow references only; their code and assets are not bundled. This is not a complete MoGraph replacement or an exact Cinema 4D algorithm port.

Includes **Fields & Forces**, **Cloners** (Linear, Radial, Grid, Honeycomb, Curve, Voronoi Fracture), **Deformers** (Bend, Twist, Bulge, Taper, Shear, Conform, Pose Morph, Sticky/Follow Geometry), **Dissolve**, **Clone Dynamics & Simulations**, **DynaCurve**, **Weight Maps**, **Time Offset**, **Scene Stack**, and an X-Particles-style **Particle System** with 19 modifiers and 7 turbulence noise types.

## Install / upgrade safely

1. Save a backup of your .blend and keep your previous add-on ZIP for rollback.
2. Disable the old Studio Fields. Install this ZIP using Preferences > Add-ons > Install from Disk in the same extension repository. Do not enable two copies.
3. Restart Blender, then enable Studio Fields.
4. In an older project, run **F3 > Refresh Toolkit Nodes** once. This explicitly upgrades old graphs and converts legacy Empty displays into selectable wire meshes. Individual **Apply Changes / Upgrade Layers** buttons also upgrade a tool.
5. Check a duplicate of a production project first. Desktop validation used Blender 5.1.2 on Linux/software OpenGL, not your Windows GPU/driver combination.

Registered settings, Field type IDs, links, remap curves, transforms, actions and drivers are retained by the legacy upgrade. Non-clip legacy NLA strips are rejected rather than silently discarded. Conversion replaces a legacy Empty with a mesh object; keep your backup, especially when external scripts rely on the object's type. Source geometry is not subdivided or overwritten.

## Compact launcher

Click **Studio Fields** in the 3D View header. A small, single-row launcher opens near the top of the viewport:

- **Cloner:** Linear, Radial, Grid, Honeycomb.
- **Fields:** Box, Sphere, Linear, Plane, Noise, Random.
- **Deformers:** Bend, Twist. Conform to Shape is also available from the Deformers menu / F3.
- **Curves:** DynaCurve.

Click a group to reveal its tools **inline in the same row**. Click it again to collapse. Colored icons distinguish the groups. Narrow viewports show arrow controls; use the arrows or mouse wheel over the bar to reveal more tools. The row does not wrap into a large panel. A practical minimum viewport width is 360 pixels at normal UI scale. Close with X, the header button, or Esc with the pointer over the row.

Clicking a tool creates/selects it; it does **not** open a floating options window. For Bend/Twist, select a mesh first. Clicking a deformer while its controller is selected adds the new deformer to its first target mesh.

## One settings model, two native locations

Select a tool and use **N > Studio Fields**, or the **wrench / Modifier Properties > Studio Fields** panel. Both edit the same object and settings through the same draw function. Values, Field layers, layout and foldouts stay synchronized; there are no independent settings copies or extra Attributes popups. There is no Object Properties duplicate panel. Selecting a mesh with a deformer also resolves its active managed modifier's controller (first managed deformer if none is active).

The launch bar is a launcher, not a third properties editor. Blender's own modifier stack remains available below the toolkit panel. Internal display modifiers are collapsed. Ordinary Blender redo/confirmation UI is not replaced.

## Cloner

- **Linear:** Count, XYZ step, centred or starting at the origin.
- **Radial:** Count, radius, XYZ plane, start angle, sweep angle, endpoint inclusion, outward orientation. Leave endpoint inclusion off for a closed ring to avoid a duplicate at 360 degrees. Enable it for an open arc when both endpoints are wanted.
- **Grid:** X/Y/Z clone counts and XYZ pitch, spacing multiplier, centre toggle.
- **Honeycomb:** Alternating half-cell row offset and equilateral-row spacing (sqrt(3)/2), XYZ counts/pitch; copies your source object, it does not generate hexagonal meshes.

These are clone counts, **not mesh Segments XYZ**. Layouts and numeric controls update live without rebuilding node graphs. Grid/Honeycomb output is capped at the first 100,000 clones (a partial lattice if exceeded); Linear/Radial count is capped at 10,000. These limits are not a guarantee of GPU capacity: high-poly sources, realization and stacked deformers can still be expensive. Start small.

Choose an optional source object, or use generated cubes. Source changes require the visible Apply button. Sources may be ordinary mesh/curve/text objects or DynaCurve outputs, not toolkit displays or cloners. This prevents direct self-references, not every possible indirect dependency cycle in a custom scene.

## Layers

The **Layers** section replaces Effectors · XYZ. Existing Transform layers keep their stored settings and animation paths. Layers evaluate **top to bottom**. Select a row to edit it below; the sidebar and Modifier Properties share the same state.

- **Add Layer > Transform:** move, rotate and scale offsets, with animatable Strength. New layers are neutral; scale 1 is unchanged.
- **Add Layer > Layout Morph:** animate Strength from 0 (unchanged) to 1 (target). Choose Grid, Honeycomb, Linear or Radial as the target. New morph layers start at 0 to avoid an insertion jump.
- Checkbox: mute a layer. Arrows: move it up/down. Rename in the row or the selected layer's Name field.
- Duplicate icon: **Duplicate Layer Settings**. Appends an independent copy of settings and mask slots to the bottom. Field objects remain shared references. Keyframes/drivers are NOT duplicated; they remain on the original. This is stated in the tooltip and operator report.
- Remove: confirmation in the UI, deleting that layer's own keyframes and reindexing survivors. Undo restores the operation.

### Morph semantics

All morph targets use the **base cloner's current count**; there is no second target count and no hidden birth/death. Clone index is the correspondence key, exposed as the integer `_sf_clone_id` attribute. Animate Strength, not the target Layout enum. Changing a target enum while Strength is nonzero selects a different target immediately; use another morph layer to transition to another layout.

Positions interpolate from the result of preceding layers toward the target in **cloner-local space**. Orientations use shortest-path quaternion interpolation. Scale from preceding layers is retained. A full-strength morph replaces preceding position/rotation offsets; subsequent Transform layers still affect it. Transform rotation offsets retain the previous additive Euler-offset semantics for compatibility.

Grid/Honeycomb targets expose Columns and Rows / slice; depth fills automatically to retain count. Counts exceeding the available clones are clamped for evaluation. An incomplete final row/slice is allowed. Target centering uses the full lattice bounds, not the centroid of a partial lattice. Linear and Radial target counts always follow the base. For a closed circle, leave Include end point off.

This is **index-matched interpolation**, not mesh topology morphing, an optimal point-assignment solver, collision avoidance or per-clone birth/death. Clones may cross or intersect at intermediate strengths. Keep the base count fixed during a shot if identity continuity matters; changing the base count intentionally changes the clone population.

### Field masks

Each selected layer owns its own **Field masks**. Create Field Mask makes and links a new Field; Link Existing Field adds a slot for a reusable Field. No slots means global influence. Disabled slots/missing Fields retain the fail-closed behavior described below.

New masks default to **Sample preceding layers (sequential)**: they use positions entering the current layer, including earlier morphs and moves. Turn it off for original base-layout sampling. Old 0.6 scenes retain original sampling until you explicitly choose **Use Sequential Masks**. It updates live; it can deliberately change influence as upstream motion crosses a mask. New Field creation is applied immediately by its operator; relinking an existing Field or changing a blend mode still uses Apply Changes.

### Animation-safe editing

Reorder remaps active-action keyframe paths, object driver paths and external driver variable references to keep them attached to their original layer. Shared active actions are copied before editing. Blender native undo/redo restores the layer order and graph together.

Structural reorder/removal is refused while the object has NLA tracks; this avoids silently reassigning strip actions. Plan the stack before pushing animation into NLA. Removing a layer referenced by a driver is also refused until the reference is removed. Appending layers and duplicating settings do not reindex existing animation.


## Fields, selection and deletion

The visible wire mesh **is the Field object**, not an unselectable drawing proxy. Click a wire edge in the viewport, or select it in the Outliner. G/R/S move/rotate/scale it. It is hidden from final rendering. Noise and Random are unbounded spatial fields: their box is a selection/display guide, not a clipping boundary.

Add a Field with a cloner/deformer active to link it automatically. In the Field layers foldout you can link an existing Field, reorder, blend, change weight or remove a slot. Shape/source/blend structural edits use **Apply** to keep graph mutation out of property callbacks. Numeric transforms/strength and animation remain live.

**Deletion is fail-closed:** deleting a Field stops every effect that has an enabled link to it, including when another Field survives in that effect. Scene-unlinked displays also mute even if Blender retains their referenced datablocks. Each link requires the owner and display to share a scene. An enabled missing Field slot is shown as missing/muted; relink it or remove that slot intentionally. Do not silently substitute full influence.

- No Field slots at all: full influence (an intentional global effect).
- Slots exist but all are disabled: zero influence.
- Any enabled slot references a deleted/missing Field: zero influence for that effect.
- Deleting a shared Field mutes all effects with an enabled link to it.
- Undo restores the object, links and effect through Blender's history.

Five layer blends: Add, Multiply, Max, Min, Subtract; strength, invert and editable remap curve are available. Sampling happens at rest positions before that evaluation's displacement. Noise/Random are spatial, not clone-index hashes.

## Bend and Twist

Select a sufficiently segmented mesh, then use Deformers > Bend or Twist. The selectable cage mesh **is the controller**. Transforming it changes the deformation frame; fit adjusts it to the target input bounds. The target mesh stays separate and is not overwritten.

- Bend: amount, independent bend-plane direction, Keep Length, signed XYZ alignment, fit, length/width/depth and viewport handles.
- Twist: angle accumulated along the longitudinal axis, signed XYZ alignment, fit, dimensions and handles.
- Modes: **Limited** deforms along the cage length with continuation outside it; **Within Box** leaves original points outside XYZ bounds untouched; **Unlimited** extends the deformation beyond the length. Twist's limited continuation retains the terminal cross-section rotation above the cage and leaves the region below unchanged.
- Shared Field layers mask either deformer. Masking interpolates displacement, not a physically integrated variable-curvature bend.
- Targets foldout supports attach/detach and removal without deleting target meshes.
- Deleting the cage/controller directly immediately bypasses its target deformation; Refresh can later clean up orphan managed modifiers. Undo restores it.

Keep Length preserves the bend's neutral-axis arc length, not every fibre or overall volume. Off uses chord-preserving stretch with bounded amplification near full turns. Within Box is a hard inclusion boundary and can create discontinuities. Twist and high-angle bends can self-intersect. Fit uses evaluated input bounds before this/downstream deformation; it does not add geometry.

**Segments XYZ / automatic topology generation are intentionally not implemented.** Subdivide your source using Blender's normal modelling tools/modifiers before the deformer when needed. F3 > Create Deformer Demo provides a segmented sample beam; choose Bend/Twist in its redo settings.

## Stability and limitations

- Numeric callbacks queue object names and dependency tags only, never graph rebuilding or context-dependent scene evaluation.
- Structural graph changes occur in explicit undoable operators.
- Deletion gates bypass missing controllers and mute missing Field links; lifecycle processing invalidates evaluation caches without rebuilding data.
- The launcher keeps integer window/area IDs, not cached object RNA references across undo/load.
- Extra GPU guides remain optional/off by default; native wire displays are always selectable.
- No network, shell execution, background jobs, polling services or automatic project/file writes in the installed add-on.

See VALIDATION.json for tests actually run. Passing local tests is not a promise that Blender cannot crash on every machine/scene. If a failure remains, retain the Blender crash log, GPU/backend details and a minimal duplicate scene.
