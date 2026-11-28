# SPDX-License-Identifier: GPL-3.0-or-later
"""Scripting support: run any Studio Fields operator on objects named in the call.

From Python:
    from bl_ext.user_default.studio_fields import api
    api.run('add_bend', active='Sheet', kind='BEND')
    api.run('add_grid', active='Slab', layout='LINEAR')
    api.run('add_field', active='Slab Cloner', shape='LINEAR')

Or as an operator (works from any script, button or MCP call):
    bpy.ops.studio_fields.run(operator='add_bend', active='Sheet', properties='{"kind": "BEND"}')

Nothing needs to be selected or visible: the call builds its own context, so hidden objects,
such as a cloner source in the hidden Sources collection, work too."""
import json
import bpy


def resolve_owner(context, name, kinds=None):
    """Object by name, else the tool being edited. kinds limits sf.kind."""
    if name:
        obj = bpy.data.objects.get(name)
    else:
        from .ui import editor_object
        obj = editor_object(context)
    if obj is None:
        return None
    if kinds and obj.sf.kind not in kinds:
        return None
    return obj


def _objects(names):
    if not names:
        return []
    if isinstance(names, str):
        names = [n.strip() for n in names.split(',') if n.strip()]
    out = []
    for n in names:
        o = n if isinstance(n, bpy.types.Object) else bpy.data.objects.get(n)
        if o is None:
            raise KeyError(f'No object named {n!r}')
        out.append(o)
    return out


def override(context=None, active=None, selected=None):
    """A context override with `active` as context.object and `selected` as the selection."""
    context = context or bpy.context
    act = _objects([active])[0] if active else None
    sel = _objects(selected) if selected else ([act] if act else [])
    if act is not None and act not in sel:
        sel = [act] + sel
    kw = {'selected_objects': sel, 'selected_editable_objects': [o for o in sel if o.is_editable]}
    if act is not None:
        kw.update(object=act, active_object=act)
    window = context.window or (context.window_manager.windows[0] if context.window_manager.windows else None)
    if window is not None:
        kw['window'] = window
        area = next((a for a in window.screen.areas if a.type == 'VIEW_3D'), None)
        if area is not None:
            kw.update(area=area, region=next((r for r in area.regions if r.type == 'WINDOW'), None))
    return context.temp_override(**kw)


def run(operator, active=None, selected=None, context=None, **props):
    """Run studio_fields.<operator> with `active` (name) as the active object and
    `selected` (names, list or comma string) as the selection. Returns the operator result set."""
    op_name = operator.split('.')[-1]
    op = getattr(bpy.ops.studio_fields, op_name)
    with override(context, active, selected):
        if not op.poll():
            raise RuntimeError(f'studio_fields.{op_name}: not available for active={active!r}, selected={selected!r}')
        return op('EXEC_DEFAULT', **props)


def describe(operator=None):
    """{idname: description and property names} for every Studio Fields operator (or one)."""
    out = {}
    for cls in bpy.types.Operator.__subclasses__():
        idn = getattr(cls, 'bl_idname', '')
        if not idn.startswith('studio_fields.'):
            continue
        if operator and idn.split('.')[-1] != operator.split('.')[-1]:
            continue
        props = list(getattr(cls, '__annotations__', {}).keys())
        out[idn] = {'label': getattr(cls, 'bl_label', ''), 'description': getattr(cls, 'bl_description', '') or (cls.__doc__ or '').strip(), 'properties': props}
    return out


class SF_OT_run(bpy.types.Operator):
    bl_idname = 'studio_fields.run'
    bl_label = 'Run Studio Fields Operator'
    bl_description = ('Scripting helper: run any Studio Fields operator on objects named here, without selecting them. '
                      'Hidden objects work too')
    bl_options = {'REGISTER', 'UNDO'}
    operator: bpy.props.StringProperty(name='Operator', description='Studio Fields operator, such as add_bend or add_field')
    active: bpy.props.StringProperty(name='Active', description='Object that acts as the active object')
    selected: bpy.props.StringProperty(name='Selected', description='Comma-separated object names that act as the selection')
    properties: bpy.props.StringProperty(name='Properties', default='{}', description='Operator properties as JSON, such as {"kind": "BEND"}')

    def execute(self, context):
        try:
            props = json.loads(self.properties or '{}')
            result = run(self.operator, self.active or None, self.selected or None, context, **props)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return {'FINISHED'} if 'FINISHED' in result else {'CANCELLED'}


# Descriptions for operators that shipped without one ("undocumented operator" in tooltips).
DESCRIPTIONS = {
    'studio_fields.fit_bend': 'Refit the deformer cage to its target mesh. With Alignment = Cage orientation the controller never moves; only the cage size updates',
    'studio_fields.bend_demo': 'Create a ready-made demo of this deformer on a new subdivided mesh',
    'studio_fields.attach_bend': 'Add the selected meshes to this deformer (active object = the deformer)',
    'studio_fields.detach_bend': 'Remove this deformer from one mesh. The mesh and the deformer stay',
    'studio_fields.attach_dissolve': 'Add the selected meshes to this Dissolve (active object = the Dissolve)',
    'studio_fields.detach_dissolve': 'Remove the Dissolve from one mesh and restore it',
    'studio_fields.remove_dissolve': 'Delete this Dissolve. The meshes stay, intact',
    'studio_fields.attach_posemorph': 'Add the selected meshes to this Pose Morph (active object = the Pose Morph)',
    'studio_fields.detach_posemorph': 'Remove the Pose Morph from one mesh. Its geometry stays',
    'studio_fields.remove_posemorph': 'Delete this Pose Morph. The meshes stay',
    'studio_fields.sim_link_field': 'Use a Field that already exists in the scene in this simulation\'s Field stack',
    'studio_fields.stack_tag': 'Select the deformer shown on this Stack row',
    'studio_fields.add_field': 'Add a Field at the 3D cursor. If a tool is active, the Field is added to its Fields stack (or its active layer)',
    'studio_fields.add_grid': 'Create a Cloner. With a mesh selected, it becomes the source and is hidden in the Studio Fields Sources collection',
    'studio_fields.turtle_preset': 'Load a ready-made Turtle drawing program into this DynaCurve',
    'studio_fields.layer_add': 'Add an empty Field slot to the active layer\'s Fields stack',
    'studio_fields.layer_remove': 'Remove the active Field slot from the stack. The Field object stays',
    'studio_fields.layer_move': 'Move the active Field slot up or down; order matters for blending and adjustments',
    'studio_fields.apply_changes': 'Rebuild this tool now (object_name: tool to rebuild; empty = active). Auto Apply normally does this for you',
    'studio_fields.select_owner': 'Select the Studio Fields tool that owns this object (object_name: tool to select)',
    'studio_fields.attach_conform': 'Add the selected meshes to this Conform (active object = the Conform)',
    'studio_fields.detach_conform': 'Remove the Conform from one mesh. Its geometry stays',
    'studio_fields.remove_conform': 'Delete this Conform. The meshes stay',
    'studio_fields.mask_layer': 'Choose which layer the Field masks panel edits',
    'studio_fields.attach_weight_map': 'Add the selected meshes to this Weight Map (active object = the Weight Map)',
    'studio_fields.detach_weight_map': 'Remove this Weight Map from one mesh and delete its map attribute there',
    'studio_fields.remove_weight_map': 'Delete this Weight Map. The meshes stay',
}


def apply_descriptions(classes):
    """Give undocumented operators a tooltip. Call before register_class."""
    for cls in classes:
        idn = getattr(cls, 'bl_idname', '')
        if idn in DESCRIPTIONS and not (cls.__dict__.get('bl_description') or cls.__doc__):
            cls.bl_description = DESCRIPTIONS[idn]


CLASSES = (SF_OT_run,)
