# Studio Fields 0.12: Dissolve, particles, forces, clone dynamics

Backups of 0.10/0.11 and scene copies are in `extensions/studio_fields_backups/`.
New tools are in Add > Studio Fields and in the shelf's new **Effects** group.

## The rule that ties it together
- Any Field can be a **Force** (Field panel > Force). Its shape and falloff decide where it pushes.
- Anything that takes a mask uses the same **field stack**: Fields, stack modifiers, Attribute fields.
- Dissolve and Weight Maps write named **maps**; Emitters, Attribute fields, deformers and shaders read them.

## Dissolve (one object, one slider)
Select meshes (or a cloner) > Effects > Dissolve.
- **Progress** 0–1, **Animate** / **Reverse** keyframe it for you (Frames sets length).
- Direction: Up, Down, ±X, ±Y, or **Fields** (shape the sweep with any fields in the Fields tab).
- Edge: Softness, Edge noise, Edge width, Trail, Hide delay.
- Becomes: **Vanish**, **Material** (pick one; uses the Material Transition code), or Maps only. Glowing edge colour/strength.
- Particles: **None / Bubbles / Sparks / Dust**: one click makes an emitter on the edge; Animate also times it and clears bubbles out at the end.
- Fully dissolved faces are deleted (no shadows, no cost). Maps: `<prefix>_progress`, `_emit`, `_cutout`.

## Particle Emitter
Effects > Particles (with a mesh selected, it becomes the source).
- Source: mesh, cloner, curve; Surface or Points. **Birth map** buttons list every Weight Map/Dissolve edge.
- Fields tab masks births. Rate = particles per second from wherever the mask is active.
- Look presets: Bubbles, Sparks, Dust, Fountain. Lifetime, size, pop-in, shrink-out, gravity (+ floats),
  turbulence, drag, Clear-out frame, max count, seed, any object/cloner as the particle shape.
- Every Force in the scene pushes particles. Bake / Free Bake buttons.

## Forces
Effects > Wind / Push / Turbulence, or any Field > Force: Wind, Push, Attract, Vortex, Turbulence, Drag.
- Act on Studio Fields particles and clone dynamics using the field's full falloff.
- **Affect Blender physics** also makes it a native force field for cloth, soft bodies, rigid bodies and
  legacy particles, with its own **Physics strength** (cloth needs hundreds to thousands; wind pushes cloth faces it hits).

## Clone Dynamics (the "pop")
Cloner > Layout > Dynamics > **Simulate Clones**.
- Follow position/rotation springs, damping (wobble), collision size/push, pop-in with overshoot, substeps.
- Clones keep their grid cell when counts change, so growth makes neighbours jostle instead of reshuffling.
- **Pop Growth** keyframes the grid 1×1×1 → 3×4×3 every 20 frames. All layers, Field masks and Forces still apply.

## Weight Maps → Blender physics
Weight Map > Drive Physics: **Pin Cloth**, **Shrink**, **Stiffness**, **Soft Body Goal**.
Creates the vertex group, adds Cloth/Soft Body if missing and orders the map above it. Animate the map's fields
to release or stiffen cloth over time.

## Guides
Field and deformer guides now always draw for every visible tool (dimmer when not selected; Force fields pink).
Turn off per object with Display > Show Guides.

## Demo scene
"Studio Fields 0.12 · Demos": Bubble Dissolve (Suzanne), Pop cloner, Cloth flag pinned by a Weight Map in native wind + gusts.
Play from frame 1 (simulations build as you play).
