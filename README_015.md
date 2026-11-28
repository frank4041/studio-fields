# Studio Fields 0.15: Time Offset, rotation order, remapping, scripting

## Time Offset (Step effector)
- Step effector > **Time Offset** (frames) with **Offset by**: Index (clone n waits n × frames), Field (Field value × frames) or Random (0 to frames per clone; uses the effector's Seed).
- Geometry Nodes can't read another frame, so the cloner caches its source's animation: Cloner > Layout > **Time Offset > Cache Source Animation** (scene frame range). Re-cache after changing the source animation. **Loop** wraps clones that run past the end; off holds the first/last frame.
- The cache includes the source's own animated move/turn/scale (relative to the first frame), not only its deformation.
- Works on instanced cloners and on cloners with Bend/Twist/... layers.
- Tip: zero the Step effector's Position, Rotation and Scale for a pure delay.

## Rotations combine in stack order
- Each Transform layer and effector turns the clones *after* the layers above it, as a real rotation (not summed Euler angles).
- New **Rotate in** setting per layer/effector: Local (clone's own axes, default) or World.
- Scenes made with 0.14 that combined rotations on several layers can look different.

## Field remapping
- Field links: **In Low / In High** now work (they did nothing before), plus **Out Min / Out Max**: what 0 and 1 become. Out Min 0.6 = clones outside the Field keep 60%.

## Linear Field
- **Ramp Length** (scene units): zero at the +X face, full strength that far back toward −X, independent of Softness and scale. The panel prints where the edge and the ramp are.
- **Falloff** for Box, Sphere, Plane and Linear: Smooth (the old one), Linear, Ease In, Ease Out, Exponential.
- Viewport guide: rungs at 25/50/75% (after the falloff) and an arrow toward full strength.

## Per-clone attributes for materials
- Every clone carries **sf_index** (0, 1, 2…) and **sf_random** (stable 0–1, seed: Cloner > Per-Clone Materials). Shader Attribute node, type Instancer (Geometry on cloners with deform layers).
- **Multi-Image Material…**: pick images; each clone shows one, by index or at random.

## Source handling
- **Hide Original** is a real toggle now; Show / Hide Source no longer switches auto-hiding off for good.
- The Sources collection is hidden instead of excluded, so an animated source keeps animating inside its clones (excluded objects are not evaluated).
- **Deform Source** on the cloner adds Bend/Twist/... to the hidden source without showing it. `add_bend` also takes `target_name`.

## Scripting
- Every operator has a tooltip.
- `bpy.ops.studio_fields.run(operator='add_bend', active='Sheet', properties='{"kind":"BEND"}')` runs any Studio Fields operator on named objects, selected or not, hidden or not.
- Python: `from bl_ext.user_default.studio_fields import api` → `api.run('add_grid', active='Slab', layout='LINEAR')`, `api.describe()` lists every operator with its description and properties.
- `time_cache_bake`, `time_cache_free`, `restore_source`, `multi_image_material` take `object_name`.

## Checked
- Dynamics with a moving Linear Field: clones settle exactly on the Field values and only lag slightly while it moves. No equivalent of the C4D Delay-effector bug found.
- Bend controller: with Alignment = Cage orientation it is never moved; picking an axis re-fits immediately.

## Cloth on clones (Office Hub style)
- Cloth Simulation Amount Fields are now read **per vertex**, like a Cinema 4D Vertex Map on a Cloth Belt: a Sphere Field + Invert pins each sheet's centre and frees its edges. Before, the whole clone was pinned or free.
- Fixed: the cloth pin mask never reached Blender's cloth (it was a plain attribute, not a vertex group), so nothing was pinned.
- Cloth panel: Bendiness, Air Damping, Gravity, cache Start/End, and **Add Thickness & Smoothing** (Solidify + Subdivision after the cloth, like Cloth Surface + Subdivision Surface).
- Turning cloth on matches the cache range to the scene.

## Crash fix: Ctrl+Z after changing an effector
- Changing an effector (e.g. Step → Plain) and pressing Ctrl+Z crashed Blender. The effector's node group was rebuilt as a new group and swapped in with `user_remap`, which undo can't see; undo then restored cloners pointing at a freed group.
- Effector groups are now rebuilt in place. The background updater never deletes datablocks or edits meshes (Blender drops unused data on save), and the cloth pin helper vertex is made by the Cloth button inside an undo step.
- Tested: 7 type switches with undo/redo after each, then 3 more undos and 2 redos (52 steps), no crash.
