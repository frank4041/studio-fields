# Studio Fields 0.8 — focused controls

## DynaCurve
- Six tabs: **Mode, Shape, Layout, Output, Growth, Motion**. Only the selected section is shown. Controls are identical in the N sidebar and Modifier Properties.
- New tools are genuine Curve objects: a flat XY strand fan, Bend = 0, Curve display. Existing scenes keep their previous settings.
- Shape puts **Bend amount** and **Direction** together. Signed Bend works in both directions; Flat, Rise and Fold back presets provide starting points. Direction changes the bend heading without changing base rotation.
- Layout exposes **Uniform spacing** (root-ring radius). At a full 360° spread, roots are evenly spaced around the ring. Advanced per-strand offsets remain available separately.
- Output holds Curve/Ribbon/Tube/Wrap and width-profile controls. Use Ribbon or Tube for renderable thickness; raw Curve display has no bevel surface.
- Growth trims the strands. Motion is procedural wind/turbulence, not physics.

## Cloner and materials
- Cloner tabs: Layout, Layers, Display. Deformers: Shape, Fields, Targets, Display.
- A new cloner without a Source shows green wire placeholders. They are viewport-only and never appear in final renders. Selected objects use Blender's selection highlight. Assign a Source to render actual geometry.
- With **Organize source** enabled, Apply moves an eligible local source into **Studio Fields · Sources**, hides the original in the current view layer and disables its rendering. The generated clones remain visible. Linked sources and sources shared by another scene are not reorganized.
- **Show / Restore Source** restores saved collection membership and visibility, and disables organization for that cloner. This is not a global visibility toggle across every view layer.
- **Color / Material Offset** is now **Material Transition**. Blend and Switch still work with From/To materials and Field masks. Its help text is now only: **Click Apply Changes and Refresh Material Mix.**
- Layers sample preceding-layer positions by default. Old 0.6 original-layout sampling is preserved until explicitly changed.

## Guides and Apply
- Extra guides are enabled by default. The overlay toggle is available in each tool header; per-object guide controls remain available.
- Bend/Twist use a root ring and live curved guide instead of the redundant straight cage. Controller and deformation geometry remain selectable and functional.
- Apply reuses the managed Geometry Nodes group and modifier. Old duplicate DynaCurve modifiers sharing the managed graph are consolidated. User modifiers are left alone.
- Rebuilds prune disconnected generated nodes and remove unused add-on-owned material snapshots/groups. Datablocks with users or Fake User are retained. This is targeted cleanup, not a global orphan purge.
- Smooth material transitions still need shader snapshots and realized geometry. This change prevents unbounded rebuild accumulation; it does not promise zero extra nodes or zero render cost.

## Install / upgrade
1. Back up your project and retain the previous ZIP for rollback.
2. Disable the old add-on. Install **studio_fields-0.8.0.zip** from disk; do not enable two copies.
3. Restart Blender, then enable Studio Fields.
4. Open a copy of an older project and run **F3 → Refresh Toolkit Nodes**, or use the individual tool's **Apply Changes / Upgrade Layers** button.
5. Check results before saving over production work. Existing DynaCurve settings are not reset to the new flat defaults.

Requires Blender 5.1+. Tested in Blender 5.1.2 on Linux, including software OpenGL UI inspection; Windows/macOS and your GPU configuration were not tested.
