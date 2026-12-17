# Studio Fields 0.17.1 — Feature Inventory

This inventory was generated from the registered add-on (122 operators, 324 `obj.sf` settings) in
Blender 5.1.2, and is meant as a coverage checklist for the guide. Confirm the details in the code.
Run `api.describe()` in Blender for the live list.

## Object kinds (`obj.sf.kind`)

Field · Cloner · Bend · Twist · DynaCurve · Conform to Shape · Effector · Pose Morph · Bulge · Taper ·
Shear · Weight Map · Particle Emitter · Dissolve · Particle Modifier

## Option lists

| Setting | Options |
|---|---|
| Field `shape` | Box / Sphere / Linear / Noise / Plane / Random / Attribute |
| Field `falloff` | Smooth / Linear / Ease In / Ease Out / Exponential |
| Field layer blends | Add / Multiply / Max / Min / Subtract |
| Weight Map `map_mode` | Replace / Maximum / Add / Multiply |
| Cloner `clone_mode` | Grid / Linear / Radial / Honeycomb / Curve / Fracture |
| Fracture `frac_points` | Inside / Vertices / Children / Particles / Annotation |
| Fracture `frac_rec_pick` (recursive) | Random / Biggest / Smallest / Break Field / Near Cursor |
| Linear `line_start` / Radial `radial_from` | Start / Centre / End / Custom |
| Curve `curve_from` | Spread / Start / Centre / End |
| `radial_axis` | X / Y / Z |
| `effector_type` | Plain / Random / Step / Target / Formula |
| Force `force_type` | None / Wind / Push / Attract / Vortex / Turbulence / Drag |
| Noise types | Simplex / Curl / Turbulence / Wavy Turbulence / Voronoise / fBm / Cubic |
| `bend_axis` | X / Y / Z |
| `bend_alignment` | ±X / ±Y / ±Z / Cage orientation |
| `bend_mode` | Limited / Within Box / Whole mesh |
| `paper_preset` | None / Curl / Curl Corner / Curl Edge / Page Turn |
| `paper_edge` | Left / Right / Bottom / Top |
| `paper_corner` | Top Right / Top Left / Bottom Right / Bottom Left |
| `emit_from` | Object / Point / Disc / Sphere / Box / Rectangle / Grid |
| `emit_mode` (from Object) | Surface / Points / Inside / Each Vertex / Each Face |
| `emit_count_mode` | Rate / Total / Burst / Pulse |
| `emit_direction` | Normal / Axis / Outward / Random |
| `emit_shape` (look) | Sphere / Cube / Points / Streaks / Blobby |
| `emit_color_mode` | Material / Single / Inherit |
| Emitter starting points | Blank / Bubbles / Sparks / Dust / Fountain |
| Dissolve `dis_axis` | Up / Down / ±X / ±Y / Fields |
| Dissolve `dis_mode` | Vanish / Material / Maps only |
| `sim_native` | None / Cloth / Soft Body |
| DynaCurve `dyna_mode` | Simple / Source Curve / Turtle |
| DynaCurve `dyna_output` | Curve / Rails / Curve + Rails / Tube / Ribbon / Mesh Wrap |
| Field preview `vp_mode` | Off / Slice / Points (axis X / Y / Z) |

## Particle modifiers (19)

| Group | Modifier | What it does |
|---|---|---|
| Motion | Gravity | Constant pull in one direction |
| | Wind | Carry particles along at a set speed |
| | Turbulence | Noise or curl-noise flow. Push particles or make them follow it. Fine Layers and Drift are 0.17.1 |
| | Drag | Slow particles down |
| | Speed Limit | Keep speed between a minimum and a maximum |
| | Vortex | Swirl around an axis, pull in and lift |
| | Attract | Pull toward an object; negative pushes away |
| | Follow Curve | Flow along curves inside a tube |
| | Follow Geometry | Pull onto a mesh surface and slide along it |
| | Push Apart | Each particle pushes away from its nearest neighbour |
| | Flock | Move together like birds or fish |
| Contact | Collide | Bounce off a floor or a mesh |
| | Kill | Remove particles at random or when slow |
| | Freeze | Stop particles where its Fields reach |
| | Sticky | Stick to a mesh on touch and ride along as it moves or deforms |
| | Spawn | New particles on death, collision or at an age |
| Look | Color | Colour by life, speed, random or a Field |
| | Scale | Size by life, speed, random or a Field |
| | Spin | Spin, or point along the direction of travel |

Ramps and curves have built-in and user presets (Apply, Save and Delete Preset).

## Operators by area

### Create

| Operator | Label | What it does |
|---|---|---|
| `add_grid` | Create Cloner | A selected mesh becomes the source |
| `add_field` | Add Field at 3D Cursor | Auto-links to the active tool |
| `add_effector` | Add Effector | |
| `add_force` | Add Force | |
| `add_emitter` | Particle Emitter | |
| `add_bend` | Add Deformer | Bend, Twist, Bulge, Taper, Shear |
| `add_conform` | Conform to Shape | |
| `add_posemorph` | Pose Morph | |
| `add_dissolve` | Dissolve | |
| `add_dynacurve` | Create DynaCurve | |
| `add_weight_map` | Weight Map | |
| `add_simulation` | Add Simulation | Cloth or Soft Body via a Weight Map |
| `create_demo` | Create Fields Demo | |
| `bend_demo` | Create Deformer Demo | |
| `toggle_shelf` | Compact Toolbar | The launcher |
| `show_panel` | Studio Fields | Modifier-tab entry |
| `show_create` | Add Another Effect | |

### Fields and layers

`link_field`, `layer_add`, `layer_remove`, `layer_move`, `modifier_add` (Add Adjustment), `clear_solo`,
`add_attribute_field` (Read This Map as a Field), `effect_add`, `effect_duplicate`, `effect_move`,
`effect_remove`, `mask_layer`, `sequential_masks`

### Effectors

`link_effector`, `unlink_effector`, `effector_to_selected`, `convert_to_effectors` (old Transform and Track
layers become effector objects), `time_cache_bake` and `time_cache_free` (Step effector Time Offset plays
the source animation per clone)

### Cloner extras

`restore_source` (Show / Hide Source), `duplicate`, `multi_image_material`, `dyn_look` (Scattered / Keep
Shape), `dyn_pop_preset` (Pop Growth), `sb_floor_here`, `sim_grow_field` (Grow by Field), `sim_native`
(Cloth / Soft Body on clones), `sim_open`, `sim_close`, `sim_layer`, `sim_add_field`, `sim_link_field`,
`sim_unlink_field`, `replay`

### Deformers

`attach_bend`, `detach_bend`, `remove_bend`, `fit_bend`, `fit_boundary`, `follow_deformer` (Follow Deformer
/ Rebind Rest Pose), `use_deformer`, `bend_paper` and `paper_toggle` (Paper), `paper_finish` (thickness
and smoothing), `attach_conform`, `detach_conform`, `remove_conform`, `attach_posemorph`,
`detach_posemorph`, `remove_posemorph`, `pose_key` (Edit Poses, Sequence order)

### Particles

`emitter_preset` (Starting Point), `emit_raise_max`, `emitter_bake`, `emitter_use_map` (Only Where via a
map), `particle_inspect` (Spreadsheet), `pmod_add`, `pmod_link`, `pmod_to_selected`, `pmod_remove`,
`pmod_move`, `pmod_active`, `pmod_select` (Edit Birth Fields), `pmod_reset`, `pmod_copy`, `pmod_paste`,
`pmod_preset_apply`, `pmod_preset_save`, `pmod_preset_delete`

### Dissolve

`attach_dissolve`, `detach_dissolve`, `remove_dissolve`, `dissolve_animate` (keys Progress 0 to 1),
`dissolve_particles` (particles from the dissolving edge)

### Weight Maps

`attach_weight_map`, `detach_weight_map`, `remove_weight_map`, `weightmap_cloth` (Drive Cloth)

### DynaCurve

`dyna_shape_preset` (Set Curve Bend), `turtle_preset`

### Shader nodes

| Operator | Label | What it does |
|---|---|---|
| `shader_clone_info` | Clone Info | Index, Random, Field influence |
| `shader_clone_colors` | Clone Colors | Palette of up to 8, by order or random |
| `shader_clone_images` | Clone Images | |

### Scene Stack

`stack_select`, `stack_toggle`, `stack_move`, `stack_drag_start` (press-drag rows; a line places between
rows, a box puts under), `stack_duplicate`, `stack_remove` (also the Delete key), `stack_copy`,
`stack_paste` (Shift+click pastes linked), `stack_collapse`, `stack_new_collection`, `stack_add_layer`,
`stack_baked`, `stack_tag`, `focus_tool`

### Maintenance and scripting

| Operator | What it does |
|---|---|
| `apply_changes` | Rebuild now. Auto Apply usually does this |
| `rebuild` | F3 > Refresh Toolkit Nodes, for old projects |
| `cleanup_nodes` | |
| `select_owner` | |
| `run` | Scripting: run any operator on named objects; hidden objects work |
