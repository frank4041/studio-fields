# SPDX-License-Identifier: GPL-3.0-or-later
"""One-slider Dissolve: sweep, glowing edge, material change and particles in one tool.

It is built from the same general pieces as everything else: it writes three maps
(<prefix>_progress, <prefix>_emit, <prefix>_cutout) that Attribute fields, Emitters,
Weight Maps and shaders can all read, and its Fields tab can replace the sweep.
"""
import bpy
from bpy.props import EnumProperty, StringProperty
from .engine import Graph, new_tree, blend_stack, activate, presence, smoothstep, drive, ensure_material_nodes
from .particles import PRESET_ITEMS

AXES={'POS_X':(0,False),'NEG_X':(0,True),'POS_Y':(1,False),'NEG_Y':(1,True),'POS_Z':(2,False),'NEG_Z':(2,True)}


def targets(controller):
    for obj in bpy.data.objects:
        for mod in obj.modifiers:
            if mod.type=='NODES' and mod.node_group and mod.node_group.get('sf_dissolve_controller')==controller:yield obj,mod


def can_attach(obj,controller=None):
    return obj is not None and obj.type=='MESH' and not obj.library and obj!=controller and obj.sf.kind in {'NONE','CLONER','DYNACURVE'}


def names(controller):
    p=(controller.sf.dis_prefix or 'dissolve').strip() or 'dissolve'
    return p+'_progress',p+'_emit',p+'_cutout'


def transparent():
    mat=next((m for m in bpy.data.materials if m.get('sf_transparent')),None)
    if mat:return mat
    mat=bpy.data.materials.new('Studio Fields · Vanish');mat['sf_transparent']=True
    nt=ensure_material_nodes(mat);nt.nodes.clear()
    t=nt.nodes.new('ShaderNodeBsdfTransparent');o=nt.nodes.new('ShaderNodeOutputMaterial');nt.links.new(t.outputs[0],o.inputs['Surface'])
    mat.surface_render_method='DITHERED';return mat


def material(controller,base,target):
    """Wrapper: base → target by the cutout map, plus an optional glowing edge."""
    from .materials import shader_group
    _,emit,cut=names(controller);s=controller.sf
    key=f'dissolve:{base.name_full}'
    mat=next((m for m in bpy.data.materials if m.get('sf_mix_owner')==controller and m.get('sf_mix_key')==key),None)
    if mat is None:mat=bpy.data.materials.new('SF Dissolve · '+base.name)
    mat['sf_mix_owner']=controller;mat['sf_mix_key']=key
    mat.surface_render_method='DITHERED';mat.diffuse_color=base.diffuse_color
    nt=ensure_material_nodes(mat)
    if nt.animation_data:nt.animation_data_clear()
    nt.nodes.clear()
    a=nt.nodes.new('ShaderNodeGroup');a.node_tree=shader_group(base,controller,key+':A');a.location=(-400,200)
    b=nt.nodes.new('ShaderNodeGroup');b.node_tree=shader_group(target,controller,key+':B');b.location=(-400,-100)
    cut_attr=nt.nodes.new('ShaderNodeAttribute');cut_attr.attribute_name=cut;cut_attr.attribute_type='GEOMETRY';cut_attr.location=(-700,0)
    out=nt.nodes.new('ShaderNodeOutputMaterial');out.location=(500,0)
    surface=nt.nodes.new('ShaderNodeMixShader');surface.location=(0,200)
    nt.links.new(cut_attr.outputs['Fac'],surface.inputs[0]);nt.links.new(a.outputs['Surface'],surface.inputs[1]);nt.links.new(b.outputs['Surface'],surface.inputs[2])
    result=surface.outputs[0]
    if s.dis_glow:
        emit_attr=nt.nodes.new('ShaderNodeAttribute');emit_attr.attribute_name=emit;emit_attr.attribute_type='GEOMETRY';emit_attr.location=(-700,-300)
        keep=nt.nodes.new('ShaderNodeMath');keep.operation='SUBTRACT';keep.inputs[0].default_value=1.0;nt.links.new(cut_attr.outputs['Fac'],keep.inputs[1])
        edge=nt.nodes.new('ShaderNodeMath');edge.operation='MULTIPLY';nt.links.new(emit_attr.outputs['Fac'],edge.inputs[0]);nt.links.new(keep.outputs[0],edge.inputs[1])
        power=nt.nodes.new('ShaderNodeMath');power.operation='MULTIPLY';nt.links.new(edge.outputs[0],power.inputs[0])
        drive(power.inputs[1],'default_value',controller,'sf.dis_glow_strength')
        glow=nt.nodes.new('ShaderNodeEmission');glow.inputs['Color'].default_value=tuple(s.dis_glow_color);nt.links.new(power.outputs[0],glow.inputs['Strength']);glow.location=(0,-250)
        add=nt.nodes.new('ShaderNodeAddShader');add.location=(250,0);nt.links.new(result,add.inputs[0]);nt.links.new(glow.outputs[0],add.inputs[1]);result=add.outputs[0]
    nt.links.new(result,out.inputs['Surface'])
    vol=nt.nodes.new('ShaderNodeMixShader');nt.links.new(cut_attr.outputs['Fac'],vol.inputs[0]);nt.links.new(a.outputs['Volume'],vol.inputs[1]);nt.links.new(b.outputs['Volume'],vol.inputs[2]);nt.links.new(vol.outputs[0],out.inputs['Volume'])
    return mat


def build(obj,controller,mod=None):
    s=controller.sf
    if mod is None:mod=obj.modifiers.new('Studio Fields · Dissolve','NODES')
    tree=mod.node_group
    if tree is None or tree.get('sf_dissolve_owner')!=obj or tree.get('sf_dissolve_controller')!=controller:
        tree=new_tree('SF Dissolve · '+obj.name);tree.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry')
        tree.is_modifier=True;mod.node_group=tree
    tree['sf_dissolve_owner']=obj;tree['sf_dissolve_controller']=controller;tree['sf_dissolve_version']=1
    from . import updates;updates.invalidate(obj,controller)  # controller -> owners map
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=Graph(tree)
    inp=g.node('NodeGroupInput');out=g.node('NodeGroupOutput')
    P=lambda name,expr='v':g.scalar(controller,'sf.'+name,expr)
    real=g.node('GeometryNodeRealizeInstances');g.feed(real.inputs[0],inp.outputs[0]);geo=real.outputs[0]
    pos=g.node('GeometryNodeInputPosition').outputs[0]
    noise=g.node('ShaderNodeTexNoise','Edge noise',noise_dimensions='3D');noise.inputs['Detail'].default_value=3.0
    g.feed(noise.inputs['Vector'],pos);g.feed(noise.inputs['Scale'],P('dis_noise_scale'))
    wobble=g.math('MULTIPLY',g.math('SUBTRACT',noise.outputs['Fac'],0.5),P('dis_noise'))
    if s.dis_axis=='FIELDS':
        base=blend_stack(g,controller,0,pos) if s.effects else 0.0
        progress=g.clamp(g.math('ADD',base,wobble))
    else:
        index,flip=AXES[s.dis_axis]
        box=g.node('GeometryNodeBoundBox');g.feed(box.inputs[0],geo)
        sep_p=g.node('ShaderNodeSeparateXYZ');g.feed(sep_p.inputs[0],pos)
        sep_lo=g.node('ShaderNodeSeparateXYZ');g.feed(sep_lo.inputs[0],box.outputs['Min'])
        sep_hi=g.node('ShaderNodeSeparateXYZ');g.feed(sep_hi.inputs[0],box.outputs['Max'])
        lo=sep_lo.outputs[index];hi=sep_hi.outputs[index]
        t=g.math('DIVIDE',g.math('SUBTRACT',sep_p.outputs[index],lo),g.math('MAXIMUM',g.math('SUBTRACT',hi,lo),1e-5))
        if flip:t=g.math('SUBTRACT',1.0,t)
        t=g.math('ADD',t,wobble)
        half=g.math('MULTIPLY',P('dis_noise'),0.5)
        start=g.math('SUBTRACT',0.0,half)
        end=g.math('ADD',g.math('ADD',1.0,half),P('dis_softness'))
        sweep=g.math('ADD',start,g.math('MULTIPLY',P('dis_progress'),g.math('SUBTRACT',end,start)))
        progress=g.clamp(g.math('DIVIDE',g.math('SUBTRACT',sweep,t),P('dis_softness','max(v,0.001)')))
    # Edge band around the middle of the transition, longer on the passed side.
    below=g.clamp(g.math('SUBTRACT',1.0,g.math('DIVIDE',g.math('SUBTRACT',0.5,progress),P('dis_edge','max(v,0.001)'))))
    above=g.clamp(g.math('SUBTRACT',1.0,g.math('DIVIDE',g.math('SUBTRACT',progress,0.5),P('dis_trail','max(v,0.001)'))))
    emit=smoothstep(g,g.math('ADD',below,g.math('MULTIPLY',g.math('GREATER_THAN',progress,0.5),g.math('SUBTRACT',above,below))))
    low=g.math('ADD',0.5,P('dis_delay'))
    cutout=smoothstep(g,g.clamp(g.math('DIVIDE',g.math('SUBTRACT',progress,low),g.math('MAXIMUM',g.math('SUBTRACT',1.0,low),0.02))))
    n_progress,n_emit,n_cut=names(controller)
    for name,value in ((n_progress,progress),(n_emit,emit),(n_cut,cutout)):
        st=g.node('GeometryNodeStoreNamedAttribute','Write '+name,data_type='FLOAT',domain='POINT');st.inputs['Name'].default_value=name
        g.feed(st.inputs['Geometry'],geo);g.feed(st.inputs['Value'],value);geo=st.outputs[0]
    if s.dis_mode!='NONE':
        cut_read=g.node('GeometryNodeInputNamedAttribute',data_type='FLOAT');cut_read.inputs['Name'].default_value=n_cut
        # Faces that are completely gone are removed so they cast no shadow and cost nothing.
        face_cut=g.node('GeometryNodeFieldOnDomain','Face fully dissolved',domain='FACE',data_type='FLOAT');g.feed(face_cut.inputs[0],cut_read.outputs['Attribute'])
        gone=g.node('GeometryNodeDeleteGeometry','Remove dissolved faces',domain='FACE');g.feed(gone.inputs['Geometry'],geo);g.feed(gone.inputs['Selection'],g.math('GREATER_THAN',face_cut.outputs[0],0.995));geo=gone.outputs[0]
        target=s.dis_material if s.dis_mode=='MATERIAL' and s.dis_material else transparent()
        from .materials import fallback
        slots=list(dict.fromkeys(obj.data.materials)) or [None]
        for base in slots:
            wrapper=material(controller,base or fallback(),target)
            sm=g.node('GeometryNodeSetMaterial','Dissolve material');g.feed(sm.inputs['Geometry'],geo);sm.inputs['Material'].default_value=wrapper
            if base is not None and len(slots)>1:
                sel=g.node('GeometryNodeMaterialSelection');sel.inputs['Material'].default_value=base;g.feed(sm.inputs['Selection'],sel.outputs[0])
            geo=sm.outputs[0]
    gate_index=next((i for i,k in enumerate(obj.sf.controller_gates) if k.controller==controller),None)
    if gate_index is None:gate_index=len(obj.sf.controller_gates);obj.sf.controller_gates.add().controller=controller
    valid=g.math('MULTIPLY',g.scalar(obj,f'sf.controller_gates[{gate_index}].alive'),presence(g,controller))
    choose=g.node('GeometryNodeSwitch','Missing controller restores input',input_type='GEOMETRY')
    g.feed(choose.inputs['Switch'],valid);g.feed(choose.inputs['False'],inp.outputs[0]);g.feed(choose.inputs['True'],geo)
    g.feed(out.inputs[0],choose.outputs[0])
    from . import maintenance
    maintenance.prune(tree);tree.update_tag();obj.update_tag();return mod


def rebuild(controller):
    for obj,mod in list(targets(controller)):build(obj,controller,mod)
    for em in emitters(controller):
        em.sf.emit_map=names(controller)[1]
        from . import particles;particles.build(em)
    controller.sf.needs_rebuild=False


def emitters(controller):
    return [o for o in bpy.data.objects if o.sf.kind=='EMITTER' and o.get('sf_dissolve_owner')==controller]


def make(context,objects):
    verts=[(x,y,z) for z in [-.15,.15] for y in [-.15,.15] for x in [-.15,.15]]
    edges=[(i,j) for i in range(8) for j in range(i+1,8) if sum(a!=b for a,b in zip(verts[i],verts[j]))==1]
    mesh=bpy.data.meshes.new('Dissolve controller');mesh.from_pydata(verts,edges,[])
    ctrl=bpy.data.objects.new('SF Dissolve',mesh);context.collection.objects.link(ctrl)
    first=objects[0];ctrl.location=first.matrix_world.translation+__import__('mathutils').Vector((0,0,max(first.dimensions)*0.75))
    s=ctrl.sf;s.kind='DISSOLVE';s.effects.add().name='Custom sweep';s.ui_deformer_tab='SHAPE'
    taken={o.sf.dis_prefix for o in bpy.data.objects if o.sf.kind=='DISSOLVE' and o!=ctrl}
    name='dissolve';i=2
    while name in taken:name=f'dissolve_{i}';i+=1
    s.dis_prefix=name
    ctrl.hide_render=True;ctrl.display_type='WIRE';ctrl.color=(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['EFFECT'],1);ctrl.show_in_front=True
    for obj in objects:build(obj,ctrl)
    s.needs_rebuild=False;activate(context,ctrl);return ctrl


def owner(context):
    from .ui import editor_object
    obj=editor_object(context)
    return obj if obj and obj.sf.kind=='DISSOLVE' else None


class SF_OT_add_dissolve(bpy.types.Operator):
    bl_idname='studio_fields.add_dissolve';bl_label='Dissolve'
    bl_description='One slider dissolves the selected meshes: glowing edge, vanish or change material, and optional particles'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,context):return any(can_attach(o) for o in context.selected_objects)
    def execute(self,context):
        objects=[o for o in context.selected_objects if can_attach(o)]
        make(context,objects);self.report({'INFO'},'Dissolve added. Drag Progress or click Animate')
        return {'FINISHED'}


class SF_OT_dissolve_animate(bpy.types.Operator):
    bl_idname='studio_fields.dissolve_animate';bl_label='Animate'
    bl_description='Keyframe Progress from 0 to 1, starting at the current frame; particles follow automatically'
    bl_options={'REGISTER','UNDO'}
    reverse:bpy.props.BoolProperty(default=False)
    def execute(self,context):
        ctrl=owner(context)
        if not ctrl:return {'CANCELLED'}
        s=ctrl.sf;f0=context.scene.frame_current;f1=f0+s.dis_duration
        for frame,value in ((f0,1.0 if self.reverse else 0.0),(f1,0.0 if self.reverse else 1.0)):
            s.dis_progress=value;ctrl.keyframe_insert('sf.dis_progress',frame=frame)
        if context.scene.frame_end<f1+30:context.scene.frame_end=f1+30
        fps=context.scene.render.fps/context.scene.render.fps_base
        for em in emitters(ctrl):
            em.sf.emit_start=f0;em.sf.emit_end=f1
            em.sf.emit_clear_frame=int(f1+min(em.sf.emit_life*fps*0.5,40)) if em.sf.emit_preset=='BUBBLES' else 0
        context.scene.frame_set(f0)
        return {'FINISHED'}


class SF_OT_dissolve_particles(bpy.types.Operator):
    bl_idname='studio_fields.dissolve_particles';bl_label='Dissolve Particles'
    bl_description='Emit particles from the dissolving edge. None removes them'
    bl_options={'REGISTER','UNDO'}
    preset:EnumProperty(items=[('NONE','None','')]+[i for i in PRESET_ITEMS if i[0]!='NONE'])
    def execute(self,context):
        from . import particles
        ctrl=owner(context)
        if not ctrl:return {'CANCELLED'}
        existing={o.sf.emit_source:o for o in emitters(ctrl)}
        if self.preset=='NONE':
            for em in existing.values():bpy.data.objects.remove(em,do_unlink=True)
            activate(context,ctrl);return {'FINISHED'}
        for target,_ in targets(ctrl):
            em=existing.get(target)
            if em is None:
                em=particles.make(context,target,self.preset);em['sf_dissolve_owner']=ctrl;em.name='SF Particles · '+target.name
            else:particles.apply_preset(em,self.preset,rebuild=False)
            em.sf.emit_map=names(ctrl)[1]
            if self.preset=='BUBBLES':em.sf.emit_rate=max(em.sf.emit_rate,400)
            particles.build(em)
        activate(context,ctrl);return {'FINISHED'}


class SF_OT_attach_dissolve(bpy.types.Operator):
    bl_idname='studio_fields.attach_dissolve';bl_label='Attach Selected Meshes'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        ctrl=owner(context)
        if not ctrl:return {'CANCELLED'}
        have={o for o,_ in targets(ctrl)}
        for obj in context.selected_objects:
            if can_attach(obj,ctrl) and obj not in have:build(obj,ctrl)
        return {'FINISHED'}


class SF_OT_detach_dissolve(bpy.types.Operator):
    bl_idname='studio_fields.detach_dissolve';bl_label='Detach Mesh · Restore It'
    bl_options={'REGISTER','UNDO'}
    controller_name:StringProperty();target_name:StringProperty()
    def execute(self,context):
        ctrl=bpy.data.objects.get(self.controller_name);target=bpy.data.objects.get(self.target_name)
        if not ctrl or not target:return {'CANCELLED'}
        for obj,mod in list(targets(ctrl)):
            if obj==target:obj.modifiers.remove(mod)
        for em in emitters(ctrl):
            if em.sf.emit_source==target:bpy.data.objects.remove(em,do_unlink=True)
        return {'FINISHED'}


class SF_OT_remove_dissolve(bpy.types.Operator):
    bl_idname='studio_fields.remove_dissolve';bl_label='Remove Dissolve · Keep Meshes'
    bl_options={'REGISTER','UNDO'}
    controller_name:StringProperty()
    def execute(self,context):
        ctrl=bpy.data.objects.get(self.controller_name) or owner(context)
        if not ctrl:return {'CANCELLED'}
        for obj,mod in list(targets(ctrl)):obj.modifiers.remove(mod)
        for em in emitters(ctrl):bpy.data.objects.remove(em,do_unlink=True)
        bpy.data.objects.remove(ctrl,do_unlink=True);return {'FINISHED'}


def draw(layout,context,obj):
    from .ui import section, note
    s=obj.sf
    col=layout.column();col.scale_y=1.4;col.prop(s,'dis_progress',slider=True)
    row=layout.row(align=True);row.scale_y=1.1
    row.operator('studio_fields.dissolve_animate',text='Animate',icon='PLAY');row.operator('studio_fields.dissolve_animate',text='Reverse',icon='LOOP_BACK').reverse=True
    row=layout.row(align=True);row.prop(s,'dis_duration',text='Animation Length (frames)')
    box=section(layout,'dis_direction','Direction')
    if box:
        grid=box.grid_flow(row_major=True,columns=4,even_columns=True,align=True);grid.prop(s,'dis_axis',expand=True)
        if s.dis_axis=='FIELDS':note(box,'The Fields tab shapes the sweep. Animate your Fields instead of Progress.')
    box=section(layout,'dis_edge','Edge')
    if box:
        box.prop(s,'dis_softness',slider=True);box.prop(s,'dis_edge',slider=True);box.prop(s,'dis_trail',slider=True)
        row=box.row();row.prop(s,'ui_more',text='More',icon='TRIA_DOWN' if s.ui_more else 'TRIA_RIGHT',emboss=False)
        if s.ui_more:
            col=box.column(align=True);col.prop(s,'dis_noise',slider=True);col.prop(s,'dis_noise_scale');box.prop(s,'dis_delay',slider=True)
    box=section(layout,'dis_look','Becomes')
    if box:
        box.row(align=True).prop(s,'dis_mode',expand=True)
        if s.dis_mode=='MATERIAL':box.prop(s,'dis_material',text='')
        if s.dis_mode!='NONE':
            row=box.row(align=True);row.prop(s,'dis_glow',text='Glowing Edge',toggle=True)
            sub=row.row(align=True);sub.active=s.dis_glow;sub.prop(s,'dis_glow_color',text='');sub.prop(s,'dis_glow_strength',text='')
    ems=emitters(obj)
    row=layout.row(align=True);row.scale_y=1.1
    row.prop_enum(s,'ui_deformer_tab','DYNAMICS',text=('Particles: '+ems[0].sf.emit_preset.title()) if ems else 'Add Particles from the Edge',icon='PARTICLES')
    box=section(layout,'dis_maps','Maps for Other Tools',True)
    if box:
        box.prop(s,'dis_prefix',text='Name')
        for n in names(obj):box.label(text=n,icon='GROUP_VERTEX')
        note(box,'Read these with an Attribute Field in any tool, or an Attribute node in a shader.')


def draw_dynamics(layout,obj):
    from .ui import section, note
    s=obj.sf
    box=section(layout,'dis_particles','Particles from the Edge')
    if box:
        ems=emitters(obj);current=ems[0].sf.emit_preset if ems else 'NONE'
        flow=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
        for key,label,icon in [('NONE','None','X'),('BUBBLES','Bubbles','SHADING_RENDERED'),('SPARKS','Sparks','LIGHT_SUN'),('DUST','Dust','PARTICLES')]:
            flow.operator('studio_fields.dissolve_particles',text=label,icon=icon,depress=current==key).preset=key
        if ems:
            e=ems[0].sf
            col=box.column(align=True);col.prop(e,'emit_rate',text='Particles per Second');col.prop(e,'emit_size',text='Size')
            box.prop(e,'emit_instance',text='Shape')
            box.operator('studio_fields.select_owner',text='All Particle Settings',icon='PREFERENCES').object_name=ems[0].name
        else:note(box,'Pick a look to emit particles exactly where the surface is dissolving.')
    if emitters(obj):
        from .panel import sim_footer
        sim_footer(layout)


def draw_targets(layout,obj):
    from .ui import section
    box=section(layout,'dissolve_targets','Attached Meshes')
    if not box:return
    for target,mod in targets(obj):
        row=box.row(align=True);row.operator('studio_fields.select_owner',text=target.name).object_name=target.name
        op=row.operator('studio_fields.detach_dissolve',text='',icon='X');op.target_name=target.name;op.controller_name=obj.name
    box.operator('studio_fields.attach_dissolve',icon='ADD')
    box.operator('studio_fields.remove_dissolve',icon='TRASH').controller_name=obj.name


CLASSES=(SF_OT_add_dissolve,SF_OT_dissolve_animate,SF_OT_dissolve_particles,SF_OT_attach_dissolve,SF_OT_detach_dissolve,SF_OT_remove_dissolve)


def add_menu(self,context):
    self.layout.operator('studio_fields.add_dissolve',text='Dissolve',icon='MOD_PARTICLE_INSTANCE')


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.SF_MT_add.append(add_menu)


def unregister():
    try:bpy.types.SF_MT_add.remove(add_menu)
    except (AttributeError,ValueError):pass
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
