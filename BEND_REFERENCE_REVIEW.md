# Supplied Bend tutorial: implementation audit

Reference reviewed across the full 547.85-second video, with sampled frames and an audio transcript.

| Reference time | Capability | 0.5 status |
| --- | --- | --- |
| 14–61s | Object dimensions, per-axis segments | Object dimensions remain available through Blender’s native Item/Transform controls; Segments XYZ deliberately excluded per user request. No automatic topology changes. |
| 95–133s | Move cage and Fit to Parent | Normal controller transforms plus explicit Fit to Target. |
| 134–179s | Limited / Within Box / Unlimited | Three live modes; Within Box checks original cage coordinates. |
| 179–197s | Independent bend direction | Direction angle separate from Bend amount, with native handles. |
| 197–248s | Keep longitudinal length | Keep Length preserves neutral-axis arc length; off uses our explicitly documented, capped chord-stretch model, not claimed exact algorithm parity. |
| 255–295s | Linear Field mask | Shared Fields stack, linear transition, weights/blending and remap. Displacement masking. |
| 300–364s | Alignment, fit long strip | All six signed axes plus manually oriented cage fitting. |
| 364–434s | Large amounts / roll / unroll | Unbounded amount input, finite high-angle math, movable/animatable cage; self-intersections possible. |
| 434–493s | Page flips and timing-offset clones | Bend/controller animation supported. Per-clone time offsets/Step timing are a separate cloner feature and remain out of scope. |
| 496s onward | Object/character shaping, multiple Bends | Several Bend modifiers per mesh, native modifier ordering, multi-target attach/detach. No character-rig or arbitrary third-party modifier guarantees. |

The UI is an original Blender-native interpretation: a compact single-row launcher with inline Cloner, Fields and Deformers groups. Settings use one shared draw function in the Studio Fields N-panel and Modifier Properties, without automatic floating options or duplicate Object Properties panels. No unsupported new native Properties context is injected. Native selectable wire meshes are the actual Field/deformer controllers; deletion is gated by datablock existence and scene membership.

Twist and the four Cloner layouts are original additions in 0.5; the supplied Bend tutorial is not evidence for exact algorithm parity in those tools.
