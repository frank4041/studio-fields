# Studio Fields 0.8.1 — shared Field masks and mesh following

This is the normal, unrestricted add-on. No activation, timer, password or licensing-service changes are included.

## Field masks on every tool tab
The same compact **Field masks** bar appears directly below the tabs in both the N sidebar and Modifier Properties for Cloner, Bend, Twist and DynaCurve. Expand it to create/link Fields and adjust their blending/weight; collapse it to keep the controls compact. The plus button creates a mask without changing tabs.

- **Cloner:** the selector inside the bar chooses which layer receives the masks. It is the same active layer used by the Layers tab, not a new global mask stack. The sequential-sampling toggle remains here.
- **Bend / Twist:** masks control the mix between the original mesh and the deformed/followed result. The Fields tab opens the bar and also exposes the overall Mix control.
- **DynaCurve:** masks still affect procedural motion, not Shape, Growth or every curve parameter. The bar explicitly labels that scope.
- **Field objects:** a Fields creation menu remains available while editing a Field itself; a Field does not mask itself.

## Bend / Twist: whole mesh and Follow deformer
**Shape → Mode → Whole mesh** affects all vertices, including those outside the controller region. This is the existing Unlimited mode with clearer naming. Limited and Within Box remain available. Field masks can still limit the result.

To make length changes stretch/squash the mesh:
1. Select the Bend or Twist controller. Use **Fit to Target** and choose the intended axis first.
2. Under **Shape**, click **Follow deformer**. This captures the current controller transform and Length as a rest frame, and selects Whole mesh mode.
3. Change **Length**. Twice the captured length stretches the mesh 2× along the selected longitudinal axis; half the length squashes it to 0.5×. The root is the anchor.
4. Move, rotate or scale the controller to carry the mesh. Bend/Twist amount still works on the result. At amount zero, follow movement and length scaling still work.
5. Add Field masks for partial influence, or adjust Mix under Fields.
6. Click **Follow deformer** again to return to ordinary independent-controller behavior.

The refresh icon beside Follow **rebinds the neutral reference** to the current controller transform and Length. It does not bake the visible result. Fit to Target also resets the reference while Follow is on. These actions may change the visible result; they are undoable.

This is nondestructive deformation, not parenting, a volume-preserving squash solver, or physics. Width/Depth remain region dimensions; they do not automatically scale mesh thickness. Use controller object scale for cross-axis scaling. The source mesh needs enough subdivisions for smooth bending/twisting. No subdivisions are added automatically.

## Upgrade
Back up the .blend, disable the old version, install **studio_fields-0.8.1.zip**, and restart Blender. For existing scenes run **F3 → Refresh Toolkit Nodes**, or the controller's Apply Changes button. Follow is off by default, so upgrading alone does not introduce stretching or controller-follow movement. The old Unlimited mode maps to the new Whole mesh label without changing its saved behavior.

Requires Blender 5.1+. Validation used Blender 5.1.2 on Linux/software OpenGL; Windows/macOS and physical GPU configurations were not tested. See README_08.md for the previous release's UI and cleanup changes.
