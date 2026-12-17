# SPDX-License-Identifier: GPL-3.0-or-later
"""Multi-image material: every clone shows a different image, like Cinema 4D's Multi-Shader
driven by MoGraph index. Reads the per-clone sf_index / sf_random attributes cloners write."""
import os
import bpy


def _clone_value(nodes, links, name, x):
    """sf_index or sf_random from instanced cloners (Instancer) and realized ones (Geometry)."""
    total = None
    for i, kind in enumerate(('INSTANCER', 'GEOMETRY')):
        a = nodes.new('ShaderNodeAttribute')
        a.attribute_type = kind
        a.attribute_name = name
        a.location = (x, -i * 180)
        if total is None:
            total = a.outputs['Fac']
        else:
            add = nodes.new('ShaderNodeMath'); add.operation = 'ADD'; add.location = (x + 200, -90)
            links.new(total, add.inputs[0]); links.new(a.outputs['Fac'], add.inputs[1])
            total = add.outputs[0]
    return total


def build(images, name='SF Multi-Image', pick='INDEX'):
    """Material whose colour is images[n] for clone n (index modulo the image count),
    or a random image per clone when pick == 'RANDOM'."""
    if not images:
        raise RuntimeError('Choose at least one image')
    from .engine import ensure_material_nodes
    mat = bpy.data.materials.new(name)
    nt = ensure_material_nodes(mat)
    nodes, links = nt.nodes, nt.links
    nodes.clear()
    out = nodes.new('ShaderNodeOutputMaterial'); out.location = (1400, 0)
    bsdf = nodes.new('ShaderNodeBsdfPrincipled'); bsdf.location = (1100, 0)
    links.new(bsdf.outputs[0], out.inputs['Surface'])
    count = float(len(images))
    if pick == 'RANDOM':
        raw = _clone_value(nodes, links, 'sf_random', -900)
        scaled = nodes.new('ShaderNodeMath'); scaled.operation = 'MULTIPLY'; scaled.location = (-500, 0)
        links.new(raw, scaled.inputs[0]); scaled.inputs[1].default_value = count
        slot = nodes.new('ShaderNodeMath'); slot.operation = 'FLOOR'; slot.location = (-300, 0)
        links.new(scaled.outputs[0], slot.inputs[0])
    else:
        raw = _clone_value(nodes, links, 'sf_index', -900)
        slot = nodes.new('ShaderNodeMath'); slot.operation = 'FLOORED_MODULO'; slot.location = (-300, 0)
        links.new(raw, slot.inputs[0]); slot.inputs[1].default_value = count
    colour = None
    alpha = None
    for k, img in enumerate(images):
        tex = nodes.new('ShaderNodeTexImage'); tex.image = img; tex.location = (0, -k * 300)
        if colour is None:
            colour, alpha = tex.outputs['Color'], tex.outputs['Alpha']
            continue
        eq = nodes.new('ShaderNodeMath'); eq.operation = 'COMPARE'; eq.location = (300, -k * 300)
        links.new(slot.outputs[0], eq.inputs[0]); eq.inputs[1].default_value = float(k); eq.inputs[2].default_value = 0.5
        mix = nodes.new('ShaderNodeMix'); mix.data_type = 'RGBA'; mix.location = (550, -k * 300)
        links.new(eq.outputs[0], mix.inputs['Factor'])
        links.new(colour, mix.inputs[6]); links.new(tex.outputs['Color'], mix.inputs[7])
        colour = mix.outputs[2]
        amix = nodes.new('ShaderNodeMath'); amix.operation = 'MULTIPLY_ADD'; amix.location = (800, -k * 300)
        # alpha = prev + eq * (tex_alpha - prev)
        diff = nodes.new('ShaderNodeMath'); diff.operation = 'SUBTRACT'; diff.location = (650, -k * 300 - 120)
        links.new(tex.outputs['Alpha'], diff.inputs[0]); links.new(alpha, diff.inputs[1])
        links.new(eq.outputs[0], amix.inputs[0]); links.new(diff.outputs[0], amix.inputs[1]); links.new(alpha, amix.inputs[2])
        alpha = amix.outputs[0]
    links.new(colour, bsdf.inputs['Base Color'])
    links.new(alpha, bsdf.inputs['Alpha'])
    mat['studio_fields_multi_image'] = True
    return mat


class SF_OT_multi_image_material(bpy.types.Operator):
    bl_idname = 'studio_fields.multi_image_material'
    bl_label = 'Multi-Image Material'
    bl_description = ('Make a material that shows a different image on every clone (by clone index, or at random) '
                      'and put it on the cloner\'s source. Pick the images in the file browser')
    bl_options = {'REGISTER', 'UNDO'}
    directory: bpy.props.StringProperty(subtype='DIR_PATH', options={'SKIP_SAVE'})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={'SKIP_SAVE'})
    filter_image: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    filter_folder: bpy.props.BoolProperty(default=True, options={'HIDDEN', 'SKIP_SAVE'})
    pick: bpy.props.EnumProperty(name='Pick by', items=[('INDEX', 'Index', 'Clone 0 gets image 1, clone 1 image 2… then repeat'), ('RANDOM', 'Random', 'Each clone gets a random image')], default='INDEX')
    object_name: bpy.props.StringProperty(name='Cloner', description='Cloner by name. Empty: the active cloner', options={'SKIP_SAVE'})
    image_names: bpy.props.StringProperty(name='Images', description='Scripting: comma-separated names of images already loaded, instead of files', options={'SKIP_SAVE'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        from .api import resolve_owner
        cloner = resolve_owner(context, self.object_name, {'CLONER'})
        if cloner is None or cloner.sf.source is None or not hasattr(cloner.sf.source.data, 'materials'):
            self.report({'ERROR'}, 'Choose a cloner that has a source mesh')
            return {'CANCELLED'}
        if self.image_names:
            images = [bpy.data.images[n.strip()] for n in self.image_names.split(',') if n.strip() in bpy.data.images]
        else:
            images = [bpy.data.images.load(os.path.join(self.directory, f.name), check_existing=True)
                      for f in sorted(self.files, key=lambda f: f.name) if f.name]
        try:
            mat = build(images, 'SF Multi-Image · ' + cloner.name, self.pick)
        except RuntimeError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        mats = cloner.sf.source.data.materials
        if len(mats):
            mats[0] = mat
        else:
            mats.append(mat)
        cloner.sf.needs_rebuild = True
        self.report({'INFO'}, f'{len(images)} images, one per clone ({self.pick.lower()})')
        return {'FINISHED'}


CLASSES = (SF_OT_multi_image_material,)
