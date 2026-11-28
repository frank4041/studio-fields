# Studio Fields 0.9.0 — ordered deformation layers

Requires Blender 5.1+. Tested in Blender 5.1.2 on Linux/software OpenGL. This is the normal add-on; no activation, trial, password or licensing-service changes are included.

## Bend and Twist in Add Layer
Select a Cloner → Layers → Add Layer → Bend or Twist. The same controls are available in N → Studio Fields and Modifier Properties.

- These deform actual mesh vertices across the whole cloner; they do not merely turn each clone.
- Layers evaluate top to bottom. Move them with the arrows. Bend → Twist and Twist → Bend produce different geometry. Moving a deformation across Layout Morph changes the result too.
- Each layer has Strength, amount, axis, length, root position and Limit to length. Bend also has Direction and Keep Length.
- Root/length are in cloner-local coordinates; the selected axis runs from Root to Root + Length. A new layer initializes its region from the current evaluated bounds. Refit manually after large layout changes.
- Field masks are per layer. Sequential sampling uses the clone centres entering that layer; original sampling uses base-layout centres. Influence is per clone, not a separate per-vertex mask inside each clone.
- Adding a Bend/Twist layer realizes the cloner geometry, increasing memory cost. Use appropriately subdivided source meshes for smooth curvature. No automatic subdivisions are added.
- Whole-cloner layers do not expose standalone controller features such as Follow deformer, reverse root or Within Box. Use the separate Bend/Twist modifiers when you need those controls.
- Existing Transform, Morph and Material Transition layers and their editable values remain supported. Cloners without deformation layers keep the existing instance pipeline.

## Fit to Boundary for standalone Bend / Twist
Select the controller → Shape → Fit Boundary. This measures the evaluated mesh entering the first modifier using that controller, excluding that modifier and the later stack, so it does not recursively fit the already bent result. It fits all meshes attached to that controller. Axis and reverse-root choices are respected.

Boundary box displays a rectangular wire cage. It follows the controller's orientation, not a world-axis-aligned cube. Length, Width and Depth match the input bounds; a non-cubic input produces a rectangular box, not an equal-sided cube. No object geometry is replaced. With Follow enabled, fitting recaptures the reference pose.

## Conform to Shape
For the separate request to reshape geometry onto a surface:
1. Select a subdivided source mesh.
2. F3 → Conform to Shape (also available in the Deformers menu).
3. Select Target Shape in the controller panel and click Apply Changes.
4. Adjust Strength and Surface Offset, and optionally link Field masks.
5. Reorder the source mesh's native Conform modifier after Bend/Twist to project their output onto the target.

This is nearest-surface projection, like Shrinkwrap's nearest-surface approach, not a retopology or volumetric shape-fitting solver. At full strength, zero offset and unmasked influence, source vertices land on target faces. Sparse source polygons can bridge concavities; silhouettes, thickness, volume, non-intersection and exact topology matching are not guaranteed. Add sufficient subdivisions yourself. Use an independent target: self-targeting and recognized modifier feedback loops are rejected. This is a standalone modifier, not an Add Layer type in 0.9.

Deleting a linked Field retains fail-closed masking. Deleting a Conform target/controller restores the input rather than collapsing the mesh.

## Upgrade
Back up the .blend, disable the older Studio Fields, install studio_fields-0.9.0.zip and restart Blender. Do not enable two copies. On a duplicate of an existing project run F3 → Refresh Toolkit Nodes (or the visible Apply Changes button). Existing enum IDs, Field links and older DynaCurve/Cloner settings are retained. See README_081.md for Follow deformer and README_08.md for prior UI and cleanup changes.

## Validation
Automated checks cover 36 layer/reference vertex cases, noncommuting Bend/Twist and Morph ordering, sequential/original masks, missing-Field safety, material identity, repeated rebuild plateau and save/reopen. The previous runtime, startup/upgrade, 108 standalone deformation cases, 324 follow comparisons, Conform surface-distance checks and fitted-boundary tests pass. A real 0.8.1 project opens with DynaCurve/Cloner types retained. Bend/Twist panels were visually checked in the sidebar and Modifier Properties. Windows/macOS and physical GPU configurations were not tested.
