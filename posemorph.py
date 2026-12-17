# SPDX-License-Identifier: GPL-3.0-or-later
"""Pose Morph: shape keys driven by Fields, vertex by vertex.

Geometry Nodes can't read shape keys, so the chosen keys are copied into mesh
attributes when the deformer is built (Refresh Poses does it again after a key
is edited). The deformer then drives the poses; the key sliders stay at 0.
"""
import array
import bpy
from bpy.props import IntProperty, StringProperty, EnumProperty
from .engine import Graph, new_tree, blend_stack, activate, presence, drive

KEY = 'sf_posemorph_controller'
OWNER = 'sf_posemorph_owner'


def targets(controller):
    for obj in bpy.data.objects:
        for mod in obj.modifiers:
            if mod.type == 'NODES' and mod.node_group and mod.node_group.get(KEY) == controller:
                yield obj, mod


def shape_keys(obj):
    return obj.data.shape_keys if obj is not None and obj.type == 'MESH' else None


def prefix(controller):
    return f'sf_pose:{controller.name}:'


def bake(obj, controller):
    """Copy the chosen shape keys into point attributes. Returns attribute names, in order."""
    me = obj.data
    sk = me.shape_keys
    if sk is None or obj.mode == 'EDIT':
        return [], None
    n = len(me.vertices)
    keep = set()

    def write(name, block):
        a = me.attributes.get(name)
        if a and (a.data_type != 'FLOAT_VECTOR' or a.domain != 'POINT'):
            me.attributes.remove(a)
            a = None
        if a is None:
            a = me.attributes.new(name, 'FLOAT_VECTOR', 'POINT')
        buf = array.array('f', [0.0]) * (n * 3)
        block.data.foreach_get('co', buf)
        me.attributes[name].data.foreach_set('vector', buf)
        keep.add(name)

    base = prefix(controller) + 'base'
    write(base, sk.reference_key)
    names = []
    for i, pk in enumerate(controller.sf.pose_keys):
        block = sk.key_blocks.get(pk.key)
        if not pk.enabled or block is None or block == sk.reference_key:
            continue
        name = prefix(controller) + str(i)
        write(name, block)
        names.append((i, name))
        # The deformer drives this pose now; a raised slider would apply it twice.
        if block.value != 0.0:
            block.value = 0.0
    stale = [a.name for a in me.attributes if a.name.startswith(prefix(controller)) and a.name not in keep]
    for name in stale:
        a = me.attributes.get(name)
        if a:
            me.attributes.remove(a)
    return names, base


def build(obj, controller, mod=None):
    if obj.type != 'MESH':
        raise ValueError('Pose Morph works on meshes with shape keys.')
    if mod is None:
        mod = obj.modifiers.new('Studio Fields · Pose Morph', 'NODES')
    tree = mod.node_group
    if tree is None or tree.get(OWNER) != obj or tree.get(KEY) != controller:
        tree = new_tree('SF Pose Morph · ' + obj.name)
        tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.is_modifier = True
        mod.node_group = tree
    tree[OWNER] = obj
    tree[KEY] = controller
    from . import updates; updates.invalidate(obj, controller)  # controller -> owners map
    tree['sf_posemorph_version'] = 1
    if tree.animation_data:
        tree.animation_data_clear()
    tree.nodes.clear()
    g = Graph(tree)
    inp = g.node('NodeGroupInput')
    out = g.node('NodeGroupOutput')
    names, base_name = bake(obj, controller)
    if not names:
        g.feed(out.inputs[0], inp.outputs[0])
        _finish(obj, tree)
        return mod

    def attr(name):
        n = g.node('GeometryNodeInputNamedAttribute', name, data_type='FLOAT_VECTOR')
        n.inputs['Name'].default_value = name
        return n.outputs['Attribute']

    s = controller.sf
    base = attr(base_name)
    # Sample Fields at the rest shape so the sweep doesn't chase the moving vertices.
    mask = blend_stack(g, controller, 0, base) if s.effects else 1.0
    mask = g.math('MULTIPLY', mask, g.scalar(controller, 'sf.pose_strength'))
    blur = g.node('GeometryNodeBlurAttribute', 'Smooth the travelling edge', data_type='FLOAT')
    g.feed(blur.inputs['Value'], mask)
    drive(blur.inputs['Iterations'], 'default_value', controller, 'sf.pose_smooth')
    mask = blur.outputs[0]

    offset = (0.0, 0.0, 0.0)
    if s.pose_mode == 'SEQUENCE':
        # 0 = basis, then each pose in turn: a vertex at 0.5 of two poses sits exactly on pose 1.
        steps = g.math('MULTIPLY', mask, float(len(names)))
        previous = base
        for j, (i, name) in enumerate(names):
            pose = attr(name)
            t = g.clamp(g.math('SUBTRACT', steps, float(j)))
            offset = g.vector('ADD', offset, g.vector('SCALE', g.vector('SUBTRACT', pose, previous), t))
            previous = pose
    else:
        for i, name in names:
            amount = g.math('MULTIPLY', mask, g.scalar(controller, f'sf.pose_keys[{i}].weight'))
            offset = g.vector('ADD', offset, g.vector('SCALE', g.vector('SUBTRACT', attr(name), base), amount))

    setp = g.node('GeometryNodeSetPosition', 'Pose Morph')
    g.feed(setp.inputs['Geometry'], inp.outputs[0])
    g.feed(setp.inputs['Offset'], offset)
    # A deleted controller restores the mesh instead of freezing a pose.
    gate = next((i for i, k in enumerate(obj.sf.controller_gates) if k.controller == controller), None)
    if gate is None:
        gate = len(obj.sf.controller_gates)
        obj.sf.controller_gates.add().controller = controller
    valid = g.math('MULTIPLY', g.scalar(obj, f'sf.controller_gates[{gate}].alive'), presence(g, controller))
    choose = g.node('GeometryNodeSwitch', 'No controller restores original', input_type='GEOMETRY')
    g.feed(choose.inputs['Switch'], valid)
    g.feed(choose.inputs['False'], inp.outputs[0])
    g.feed(choose.inputs['True'], setp.outputs[0])
    g.feed(out.inputs[0], choose.outputs[0])
    _finish(obj, tree)
    return mod


def _finish(obj, tree):
    from . import maintenance
    maintenance.prune(tree)
    maintenance.cleanup(obj)
    tree.update_tag()
    obj.update_tag()


def rebuild(controller):
    for obj, mod in list(targets(controller)):
        build(obj, controller, mod)
    controller.sf.needs_rebuild = False


def fill_keys(controller, obj):
    sk = shape_keys(obj)
    if sk is None:
        return
    have = {pk.key for pk in controller.sf.pose_keys}
    for block in sk.key_blocks[1:]:
        if block.name not in have:
            controller.sf.pose_keys.add().key = block.name


def make(context, obj):
    verts = [(x, y, z) for z in [-.25, .25] for y in [-.25, .25] for x in [-.25, .25]]
    edges = [(i, j) for i in range(8) for j in range(i + 1, 8) if sum(a != b for a, b in zip(verts[i], verts[j])) == 1]
    mesh = bpy.data.meshes.new('Pose Morph controller')
    mesh.from_pydata(verts, edges, [])
    controller = bpy.data.objects.new('SF Pose Morph', mesh)
    context.collection.objects.link(controller)
    controller.location = obj.matrix_world.translation
    s = controller.sf
    s.kind = 'POSEMORPH'
    s.effects.add().name = 'Pose Morph'
    controller.hide_render = True
    controller.display_type = 'WIRE'
    controller.color = (*__import__(__package__ + '.icons', fromlist=['x']).PALETTE['DEFORMER'], 1)
    controller.show_in_front = True
    fill_keys(controller, obj)
    build(obj, controller)
    s.needs_rebuild = False
    activate(context, controller)
    return controller


def first_target(controller):
    return next((o for o, _ in targets(controller)), None)


def draw(layout, obj):
    from .ui import section, note
    s = obj.sf
    target = first_target(obj)
    sk = shape_keys(target)
    box = section(layout, 'pose_keys', 'Poses')
    if box:
        if target is None:
            note(box, 'Attach a mesh with shape keys in the Targets tab.')
        elif sk is None:
            note(box, target.name + ' has no shape keys yet. Add them in Object Data > Shape Keys, then Refresh Poses.')
        else:
            box.row(align=True).prop(s, 'pose_mode', expand=True)
            if s.pose_mode == 'SEQUENCE':
                note(box, 'Field 0 = basis, then each pose in order. Sweep a Field across to play them.')
            else:
                note(box, 'Every pose blends in at its own weight, scaled by the Fields.')
            col = box.column(align=True)
            for i, pk in enumerate(s.pose_keys):
                row = col.row(align=True)
                row.prop(pk, 'enabled', text='')
                sub = row.row(align=True)
                sub.active = pk.enabled
                if s.pose_mode == 'SEQUENCE':
                    sub.label(text=f'{i + 1}.')
                sub.prop_search(pk, 'key', sk, 'key_blocks', text='')
                if s.pose_mode == 'MIX':
                    sub.prop(pk, 'weight', text='', slider=True)
                for action, ic in (('UP', 'TRIA_UP'), ('DOWN', 'TRIA_DOWN'), ('REMOVE', 'X')):
                    op = row.operator('studio_fields.pose_key', text='', icon=ic, emboss=False)
                    op.action = action
                    op.index = i
                    op.controller_name = obj.name
            row = box.row(align=True)
            op = row.operator('studio_fields.pose_key', text='Add Pose', icon='ADD')
            op.action = 'ADD'
            op.controller_name = obj.name
            op = row.operator('studio_fields.apply_changes', text='Refresh Poses', icon='FILE_REFRESH')
            op.object_name = obj.name
    box = section(layout, 'pose_amount', 'Amount')
    if box:
        box.prop(s, 'pose_strength', slider=True)
        box.prop(s, 'pose_smooth')
        note(box, 'Smooth softens the travelling edge on low-poly meshes.')


def draw_targets(layout, obj):
    from .ui import section
    box = section(layout, 'deformer_targets', 'Attached Objects')
    if not box:
        return
    for target, mod in targets(obj):
        row = box.row(align=True)
        row.operator('studio_fields.select_owner', text=target.name).object_name = target.name
        op = row.operator('studio_fields.detach_posemorph', text='', icon='X')
        op.target_name = target.name
        op.controller_name = obj.name
    box.operator('studio_fields.attach_posemorph', text='Attach Selected Meshes', icon='ADD')
    box.operator('studio_fields.remove_posemorph', text='Remove Pose Morph · Keep Mesh', icon='TRASH').controller_name = obj.name


def _ok_target(obj):
    return obj is not None and not obj.library and obj.type == 'MESH' and obj.sf.kind == 'NONE'


class SF_OT_add_posemorph(bpy.types.Operator):
    bl_idname = 'studio_fields.add_posemorph'
    bl_label = 'Pose Morph'
    bl_description = 'Drive this mesh\'s shape keys with Fields, so a pose can sweep across it instead of happening all at once'
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _ok_target(context.object)

    def execute(self, context):
        obj = context.object
        if shape_keys(obj) is None:
            self.report({'WARNING'}, obj.name + ' has no shape keys yet. Add a Basis and a pose, then Refresh Poses.')
        make(context, obj)
        return {'FINISHED'}


class SF_OT_attach_posemorph(bpy.types.Operator):
    bl_idname = 'studio_fields.attach_posemorph'
    bl_label = 'Attach Selected Meshes to Pose Morph'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        from .ui import editor_object
        ctrl = editor_object(context)
        if not ctrl or ctrl.sf.kind != 'POSEMORPH':
            return {'CANCELLED'}
        existing = {o for o, _ in targets(ctrl)}
        for obj in context.selected_objects:
            if obj != ctrl and _ok_target(obj) and obj not in existing:
                fill_keys(ctrl, obj)
                build(obj, ctrl)
        return {'FINISHED'}


class SF_OT_detach_posemorph(bpy.types.Operator):
    bl_idname = 'studio_fields.detach_posemorph'
    bl_label = 'Detach Mesh · Keep Geometry'
    bl_options = {'REGISTER', 'UNDO'}
    controller_name: StringProperty()
    target_name: StringProperty()

    def execute(self, context):
        ctrl = bpy.data.objects.get(self.controller_name)
        target = bpy.data.objects.get(self.target_name)
        if not ctrl or not target:
            return {'CANCELLED'}
        for obj, mod in list(targets(ctrl)):
            if obj == target:
                obj.modifiers.remove(mod)
        return {'FINISHED'}


class SF_OT_remove_posemorph(bpy.types.Operator):
    bl_idname = 'studio_fields.remove_posemorph'
    bl_label = 'Remove Pose Morph · Keep Mesh'
    bl_options = {'REGISTER', 'UNDO'}
    controller_name: StringProperty()

    def execute(self, context):
        ctrl = bpy.data.objects.get(self.controller_name)
        if not ctrl:
            return {'CANCELLED'}
        for obj, mod in list(targets(ctrl)):
            obj.modifiers.remove(mod)
        bpy.data.objects.remove(ctrl, do_unlink=True)
        return {'FINISHED'}


class SF_OT_pose_key(bpy.types.Operator):
    bl_idname = 'studio_fields.pose_key'
    bl_label = 'Edit Poses'
    bl_description = 'Add, remove or reorder poses. In Sequence the order is the order they play'
    bl_options = {'REGISTER', 'UNDO'}
    action: EnumProperty(items=[('ADD', 'Add', ''), ('REMOVE', 'Remove', ''), ('UP', 'Up', ''), ('DOWN', 'Down', '')])
    index: IntProperty()
    controller_name: StringProperty()

    def execute(self, context):
        ctrl = bpy.data.objects.get(self.controller_name)
        if ctrl is None:
            return {'CANCELLED'}
        keys = ctrl.sf.pose_keys
        if self.action == 'ADD':
            sk = shape_keys(first_target(ctrl))
            used = {pk.key for pk in keys}
            spare = next((b.name for b in sk.key_blocks[1:] if b.name not in used), '') if sk else ''
            keys.add().key = spare
        elif 0 <= self.index < len(keys):
            if self.action == 'REMOVE':
                keys.remove(self.index)
            elif self.action == 'UP' and self.index > 0:
                keys.move(self.index, self.index - 1)
            elif self.action == 'DOWN' and self.index < len(keys) - 1:
                keys.move(self.index, self.index + 1)
        rebuild(ctrl)
        return {'FINISHED'}


CLASSES = (SF_OT_add_posemorph, SF_OT_attach_posemorph, SF_OT_detach_posemorph, SF_OT_remove_posemorph, SF_OT_pose_key)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except RuntimeError:
            pass
