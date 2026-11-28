# Studio Fields 0.13: UX pass

## One structure everywhere
Header (what you are editing) → "On <mesh>" switcher → tab bar → sections.

| Tool | Tabs |
|---|---|
| Cloner | Layout · Layers · Fields · **Dynamics** · Display |
| Field | Shape · **Dynamics** (force) · Display |
| Particles | Particles · Fields · **Dynamics** (motion, forces, clear-out, bake) · Display |
| Dissolve | Dissolve · Fields · **Dynamics** (particles) · Targets · Display |
| Weight Map | Map · Fields · **Dynamics** (cloth / soft body, forces) · Targets · Display |
| Deformers, Conform | Shape · Fields · Targets · Display |

## Beginner fixes
- Start screen: **Add to <selected mesh>** (Clone It, Deform, Dissolve, Emit Particles, Weight Map, Conform) and **Add to Scene** (Field, Force, Cloner, DynaCurve).
- Clicking a mesh opens its effect; **On <mesh>** chips switch between all tools on it, plus **Add Another Effect**.
- **Auto Apply**: structural changes rebuild by themselves (toggle in Display > Maintenance). Errors show in the panel with Try Again.
- Stack: **Add Adjustment** (was "Add Modifier"), **Use Existing** lists the scene's Fields, "Fields control:" label.
- Plain-language labels (Snap Back, Damping (less = bouncier), Particles per Second, Launch Speed, Animation Length…).
- Expanded option rows are horizontal; advanced Dissolve edge options under **More**; notes wrap to panel width.
- Dynamics tabs: **Replay from Start** + note that simulations build as you play.
- Particles show **Made by <Dissolve>**; Dissolve main tab links to its particles.
- Forces added from a Weight Map's Dynamics tab move cloth straight away (native physics on, cloth-strength defaults).

## Bugs fixed
- Header button duplicated after reloads.
- Forces from other scenes pushed simulations.
