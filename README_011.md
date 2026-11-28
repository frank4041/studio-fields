# Studio Fields 0.11.0: stack modifiers, Weight Maps, Attribute field

Backups of 0.10.0 are in `extensions/studio_fields_backups/`.

## Stack modifiers
Any field stack (Cloner layers, deformers, Conform, DynaCurve, Weight Maps) now has **Add Modifier** under Add Field.
A modifier changes the combined value of every layer above it. **Mix** blends between the unmodified and modified value.

| Modifier | Use |
|---|---|
| Remap Range | Low/High → 0–1. Raise Low to delay a gradient (cutouts), narrow it to sharpen |
| Curve | Free curve on the combined value |
| Band | Keep a strip around Centre. Leading width = not reached yet, Trailing width = already passed (longer trail) |
| Step | Threshold with optional softness |
| Invert | 1 − value |
| Quantize | Snap to N even steps |

All modifiers are stateless: they scrub and render out of order correctly.

## Weight Map
Add > Studio Fields > Weight Map (or Deformers menu) with meshes selected.
The controller's Fields tab is an ordinary stack; its result is written per vertex to the attribute named in Map Output.
- Combine: Replace, Maximum, Add or Multiply with an existing map of the same name.
- If a vertex group with the same name exists on the mesh, it receives the values too, so native modifiers can use the map.
- Viewport preview colours the mesh (Material Preview) without touching renders.
- Read it in a shader with an Attribute node using the map name.

## Attribute field
Field type **Attribute** reads a named float attribute from the geometry being processed. Use "Read This Map as a Field" on a Weight Map, then Link Existing in another stack. Keep the Weight Map modifier above whatever reads it.
On cloners, attributes are read from clone points, not the source mesh.

## Demo
Scene "SF 0.11 · Weight Map Demo": one Linear sweep → `sf_progress`; `sf_emit` = progress + Band; `sf_cutout` = progress + Remap Range 0.55–0.9; material uses emit for glow and 1 − cutout for alpha. Scrub frames 1–100.
