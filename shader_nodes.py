# SPDX-License-Identifier: GPL-3.0-or-later
"""Shader nodes for clones: Shift+A > Studio Fields in the Shader Editor.

Clone Info      sf_index / sf_random / influence, for instanced and realized cloners.
Clone Colors    a palette of up to 8 colours, picked per clone by index or at random.
Clone Images    pick images in a file browser; each clone shows one (a Multi-Shader).
No attribute names to type: the groups read them for you."""
import os
import bpy

PALETTE = [(0.05, 0.36, 0.85, 1), (0.36, 0.66, 0.95, 1), (0.95, 0.78, 0.25, 1), (0.92, 0.94, 0.97, 1),
           (0.02, 0.18, 0.55, 1), (0.62, 0.84, 0.98, 1), (0.98, 0.55, 0.2, 1), (0.35, 0.35, 0.4, 1)]


def _io(tree, name, in_out, kind, default=None, lo=None, hi=None):
    s = tree.interface.new_socket(name=name, in_out=in_out, socket_type=kind)
    if default is not None:
        s.default_value = default
    if lo is not None:
        s.min_value = lo
    if hi is not None:
        s.max_value = hi
    return s


def _attr(nodes, links, name, x, y):
    """Read an attribute from instanced (Instancer) and realized (Geometry) cloners; sum them."""
    a = nodes.new('ShaderNodeAttribute'); a.attribute_type = 'INSTANCER'; a.attribute_name = name; a.location = (x, y)
    b = nodes.new('ShaderNodeAttribute'); b.attribute_type = 'GEOMETRY'; b.attribute_name = name; b.location = (x, y - 170)
    add = nodes.new('ShaderNodeMath'); add.operation = 'ADD'; add.location = (x + 200, y - 60)
    links.new(a.outputs['Fac'], add.inputs[0]); links.new(b.outputs['Fac'], add.inputs[1])
    return add.outputs[0]


def clone_info_group():
    tree = bpy.data.node_groups.get('SF Clone Info')
    if tree is not None and tree.get('sf_shader_version') == 1:
        return tree
    if tree is None:
        tree = bpy.data.node_groups.new('SF Clone Info', 'ShaderNodeTree')
    tree.nodes.clear(); tree.interface.clear()
    tree['studio_fields'] = True; tree['sf_shader_version'] = 1
    _io(tree, 'Index', 'OUTPUT', 'NodeSocketFloat')
    _io(tree, 'Random', 'OUTPUT', 'NodeSocketFloat')
    _io(tree, 'Influence', 'OUTPUT', 'NodeSocketFloat')
    n, l = tree.nodes, tree.links
    out = n.new('NodeGroupOutput'); out.location = (500, 0)
    l.new(_attr(n, l, 'sf_index', 0, 300), out.inputs['Index'])
    l.new(_attr(n, l, 'sf_random', 0, 0), out.inputs['Random'])
    l.new(_attr(n, l, '_studio_fields_influence', 0, -300), out.inputs['Influence'])
    tree.description = 'Per-clone values from Studio Fields cloners: Index (0, 1, 2…), Random (0–1), Field influence'
    return tree


def _slot(n, l, grp_in, count_socket, x, y):
    """Which slot this clone uses: by index (repeat) or at random, mixed by the Random input."""
    info = n.new('ShaderNodeGroup'); info.node_tree = clone_info_group(); info.location = (x, y)
    mod = n.new('ShaderNodeMath'); mod.operation = 'FLOORED_MODULO'; mod.location = (x + 220, y + 80)
    l.new(info.outputs['Index'], mod.inputs[0]); l.new(count_socket, mod.inputs[1])
    seeded = n.new('ShaderNodeMath'); seeded.operation = 'ADD'; seeded.location = (x + 220, y - 80)
    l.new(info.outputs['Random'], seeded.inputs[0])
    sm = n.new('ShaderNodeMath'); sm.operation = 'MULTIPLY'; sm.location = (x, y - 200); sm.inputs[1].default_value = 0.618034
    l.new(grp_in.outputs['Seed'], sm.inputs[0]); l.new(sm.outputs[0], seeded.inputs[1])
    fr = n.new('ShaderNodeMath'); fr.operation = 'FRACT'; fr.location = (x + 400, y - 80); l.new(seeded.outputs[0], fr.inputs[0])
    sc = n.new('ShaderNodeMath'); sc.operation = 'MULTIPLY'; sc.location = (x + 560, y - 80)
    l.new(fr.outputs[0], sc.inputs[0]); l.new(count_socket, sc.inputs[1])
    fl = n.new('ShaderNodeMath'); fl.operation = 'FLOOR'; fl.location = (x + 720, y - 80); l.new(sc.outputs[0], fl.inputs[0])
    mix = n.new('ShaderNodeMix'); mix.data_type = 'FLOAT'; mix.location = (x + 900, y)
    l.new(grp_in.outputs['Random'], mix.inputs['Factor']); l.new(mod.outputs[0], mix.inputs[2]); l.new(fl.outputs[0], mix.inputs[3])
    rnd = n.new('ShaderNodeMath'); rnd.operation = 'ROUND'; rnd.location = (x + 1080, y); l.new(mix.outputs[0], rnd.inputs[0])
    return rnd.outputs[0]


def clone_colors_group():
    tree = bpy.data.node_groups.get('SF Clone Colors')
    if tree is not None and tree.get('sf_shader_version') == 1:
        return tree
    if tree is None:
        tree = bpy.data.node_groups.new('SF Clone Colors', 'ShaderNodeTree')
    tree.nodes.clear(); tree.interface.clear()
    tree['studio_fields'] = True; tree['sf_shader_version'] = 1
    _io(tree, 'Colors Used', 'INPUT', 'NodeSocketFloat', 4.0, 1.0, 8.0)
    _io(tree, 'Random', 'INPUT', 'NodeSocketFloat', 0.0, 0.0, 1.0)
    _io(tree, 'Seed', 'INPUT', 'NodeSocketFloat', 0.0)
    for i, c in enumerate(PALETTE):
        _io(tree, f'Color {i + 1}', 'INPUT', 'NodeSocketColor', c)
    _io(tree, 'Color', 'OUTPUT', 'NodeSocketColor')
    _io(tree, 'Slot', 'OUTPUT', 'NodeSocketFloat')
    n, l = tree.nodes, tree.links
    gi = n.new('NodeGroupInput'); gi.location = (-600, 0)
    out = n.new('NodeGroupOutput'); out.location = (2600, 0)
    cnt = n.new('ShaderNodeMath'); cnt.operation = 'MAXIMUM'; cnt.location = (-400, 300); cnt.inputs[1].default_value = 1.0
    rnd = n.new('ShaderNodeMath'); rnd.operation = 'ROUND'; rnd.location = (-250, 300)
    l.new(gi.outputs['Colors Used'], cnt.inputs[0]); l.new(cnt.outputs[0], rnd.inputs[0])
    slot = _slot(n, l, gi, rnd.outputs[0], -200, 0)
    colour = gi.outputs['Color 1']
    for i in range(1, 8):
        eq = n.new('ShaderNodeMath'); eq.operation = 'COMPARE'; eq.location = (1100 + i * 200, 300)
        l.new(slot, eq.inputs[0]); eq.inputs[1].default_value = float(i); eq.inputs[2].default_value = 0.5
        mix = n.new('ShaderNodeMix'); mix.data_type = 'RGBA'; mix.location = (1100 + i * 200, 0)
        l.new(eq.outputs[0], mix.inputs['Factor']); l.new(colour, mix.inputs[6]); l.new(gi.outputs[f'Color {i + 1}'], mix.inputs[7])
        colour = mix.outputs[2]
    l.new(colour, out.inputs['Color']); l.new(slot, out.inputs['Slot'])
    tree.description = 'A different colour per clone: by clone index (repeating) or at random'
    return tree


def clone_images_group(images, name='SF Clone Images'):
    """A new group holding these images; each clone shows one."""
    tree = bpy.data.node_groups.new(name, 'ShaderNodeTree')
    tree['studio_fields'] = True; tree['sf_shader_version'] = 1
    _io(tree, 'Vector', 'INPUT', 'NodeSocketVector').hide_value = True
    _io(tree, 'Random', 'INPUT', 'NodeSocketFloat', 0.0, 0.0, 1.0)
    _io(tree, 'Seed', 'INPUT', 'NodeSocketFloat', 0.0)
    _io(tree, 'Color', 'OUTPUT', 'NodeSocketColor')
    _io(tree, 'Alpha', 'OUTPUT', 'NodeSocketFloat')
    n, l = tree.nodes, tree.links
    gi = n.new('NodeGroupInput'); gi.location = (-900, 0)
    out = n.new('NodeGroupOutput'); out.location = (1600, 0)
    uv = n.new('ShaderNodeTexCoord'); uv.location = (-900, -300)
    has = n.new('ShaderNodeVectorMath'); has.operation = 'LENGTH'; has.location = (-700, -150)
    # Vector input left empty -> use the UV map.
    vec = n.new('ShaderNodeMix'); vec.data_type = 'VECTOR'; vec.location = (-500, -200)
    l.new(gi.outputs['Vector'], has.inputs[0])
    gt = n.new('ShaderNodeMath'); gt.operation = 'GREATER_THAN'; gt.location = (-600, -60); gt.inputs[1].default_value = 0.0
    l.new(has.outputs['Value'], gt.inputs[0]); l.new(gt.outputs[0], vec.inputs['Factor'])
    l.new(uv.outputs['UV'], vec.inputs[4]); l.new(gi.outputs['Vector'], vec.inputs[5])
    count = n.new('ShaderNodeValue'); count.outputs[0].default_value = float(len(images)); count.label = 'Image count'; count.location = (-700, 300)
    slot = _slot(n, l, gi, count.outputs[0], -500, 200)
    colour = alpha = None
    for k, img in enumerate(images):
        tex = n.new('ShaderNodeTexImage'); tex.image = img; tex.location = (300, -k * 280)
        l.new(vec.outputs[1], tex.inputs['Vector'])
        if colour is None:
            colour, alpha = tex.outputs['Color'], tex.outputs['Alpha']; continue
        eq = n.new('ShaderNodeMath'); eq.operation = 'COMPARE'; eq.location = (600, -k * 280)
        l.new(slot, eq.inputs[0]); eq.inputs[1].default_value = float(k); eq.inputs[2].default_value = 0.5
        mix = n.new('ShaderNodeMix'); mix.data_type = 'RGBA'; mix.location = (850, -k * 280)
        l.new(eq.outputs[0], mix.inputs['Factor']); l.new(colour, mix.inputs[6]); l.new(tex.outputs['Color'], mix.inputs[7])
        colour = mix.outputs[2]
        am = n.new('ShaderNodeMix'); am.data_type = 'FLOAT'; am.location = (1100, -k * 280)
        l.new(eq.outputs[0], am.inputs['Factor']); l.new(alpha, am.inputs[2]); l.new(tex.outputs['Alpha'], am.inputs[3])
        alpha = am.outputs[0]
    l.new(colour, out.inputs['Color']); l.new(alpha, out.inputs['Alpha'])
    tree.description = f'{len(images)} images, one per clone (by index, or at random)'
    return tree


def _place(context, tree):
    """Add a group node at the mouse in the active shader tree and let the user drop it."""
    space = context.space_data
    nt = space.edit_tree
    for nd in nt.nodes:
        nd.select = False
    node = nt.nodes.new('ShaderNodeGroup'); node.node_tree = tree
    node.location = space.cursor_location
    node.select = True; nt.nodes.active = node
    _share_with_clones(context)
    return node


def _share_with_clones(context):
    """Clones show their SOURCE object's materials, not the cloner's. If the active object is a
    cloner whose source has no material, give the source the cloner's material so the shader shows."""
    ob = context.object
    if ob is None or not hasattr(ob, 'sf') or ob.sf.kind != 'CLONER':
        return
    mat = next((sl.material for sl in ob.material_slots if sl.material), None)
    src = getattr(ob.sf, 'source', None)
    if mat is None or src is None or src.type != 'MESH' or src.data is None:
        return
    if not any(src.data.materials):
        src.data.materials.clear()
        src.data.materials.append(mat)
        ob.update_tag()


class _ShaderOp:
    @classmethod
    def poll(cls, context):
        sp = context.space_data
        return sp is not None and sp.type == 'NODE_EDITOR' and sp.tree_type == 'ShaderNodeTree' and sp.edit_tree is not None


class SF_OT_shader_clone_info(_ShaderOp, bpy.types.Operator):
    bl_idname = 'studio_fields.shader_clone_info'
    bl_label = 'Clone Info'
    bl_description = 'Per-clone Index, Random and Field influence from Studio Fields cloners. No attribute names to type'
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        _place(context, clone_info_group())
        return bpy.ops.node.translate_attach_remove_on_cancel('INVOKE_DEFAULT')

    def execute(self, context):
        _place(context, clone_info_group()); return {'FINISHED'}


class SF_OT_shader_clone_colors(_ShaderOp, bpy.types.Operator):
    bl_idname = 'studio_fields.shader_clone_colors'
    bl_label = 'Clone Colors'
    bl_description = 'A colour per clone from a palette of up to 8: by clone order (repeating) or at random. Plug Color into Base Color'
    bl_options = {'REGISTER', 'UNDO'}

    def invoke(self, context, event):
        _place(context, clone_colors_group())
        return bpy.ops.node.translate_attach_remove_on_cancel('INVOKE_DEFAULT')

    def execute(self, context):
        _place(context, clone_colors_group()); return {'FINISHED'}


class SF_OT_shader_clone_images(_ShaderOp, bpy.types.Operator):
    bl_idname = 'studio_fields.shader_clone_images'
    bl_label = 'Clone Images…'
    bl_description = 'Pick images in the file browser: each clone shows one, by clone order or at random (a Multi-Shader). Plug Color into Base Color'
    bl_options = {'REGISTER', 'UNDO'}
    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'SKIP_SAVE'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'SKIP_SAVE'})
    filter_image: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    image_names: bpy.props.StringProperty(options={'SKIP_SAVE', 'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if self.image_names:
            images = [bpy.data.images[n.strip()] for n in self.image_names.split(',') if n.strip() in bpy.data.images]
        else:
            images = [bpy.data.images.load(os.path.join(self.directory, f.name), check_existing=True)
                      for f in sorted(self.files, key=lambda f: f.name) if f.name]
        if not images:
            self.report({'ERROR'}, 'Pick at least one image'); return {'CANCELLED'}
        _place(context, clone_images_group(images, f'SF Clone Images ({len(images)})'))
        self.report({'INFO'}, f'{len(images)} images: plug Color into Base Color')
        return {'FINISHED'}


class SF_MT_shader_add(bpy.types.Menu):
    bl_idname = 'SF_MT_shader_add'
    bl_label = 'Studio Fields'

    def draw(self, context):
        L = self.layout
        L.operator_context = 'INVOKE_DEFAULT'
        L.operator('studio_fields.shader_clone_info', icon='LINENUMBERS_ON')
        L.operator('studio_fields.shader_clone_colors', icon='COLOR')
        L.operator('studio_fields.shader_clone_images', icon='IMAGE_DATA')


class SF_PT_shader(bpy.types.Panel):
    bl_space_type = 'NODE_EDITOR'; bl_region_type = 'UI'; bl_category = 'Studio Fields'; bl_label = 'Clone Shading'

    @classmethod
    def poll(cls, context):
        sp = context.space_data
        return sp is not None and sp.tree_type == 'ShaderNodeTree'

    def draw(self, context):
        L = self.layout
        L.label(text='Add to this material:')
        col = L.column(align=True); col.scale_y = 1.2
        col.operator('studio_fields.shader_clone_colors', icon='COLOR')
        col.operator('studio_fields.shader_clone_images', icon='IMAGE_DATA')
        col.operator('studio_fields.shader_clone_info', icon='LINENUMBERS_ON')
        box = L.box(); box.scale_y = 0.8
        for line in ('Plug Color into Base Color.', 'Random 0 = in clone order, 1 = random.', 'Also in Shift+A > Studio Fields.'):
            box.label(text=line)


def _menu(self, context):
    if context.space_data and getattr(context.space_data, 'tree_type', '') == 'ShaderNodeTree':
        self.layout.separator()
        self.layout.menu('SF_MT_shader_add', icon='GRID')


CLASSES = (SF_OT_shader_clone_info, SF_OT_shader_clone_colors, SF_OT_shader_clone_images, SF_MT_shader_add, SF_PT_shader)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.NODE_MT_add.append(_menu)


def unregister():
    try:
        bpy.types.NODE_MT_add.remove(_menu)
    except (AttributeError, ValueError):
        pass
    for c in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
