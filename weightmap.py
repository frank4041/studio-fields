# SPDX-License-Identifier: GPL-3.0-or-later
"""Weight Maps: evaluate a controller's field stack per vertex and store it as a named attribute.

The stored attribute is the hand-off point between systems: an Attribute field reads it back
into any other stack, a shader Attribute node reads it for materials, and later particle
emitters can use it as a birth mask.
"""
import bpy
from bpy.props import StringProperty
from .engine import Graph, new_tree, blend_stack, activate, presence, preview_material

MANAGED_KINDS={'FIELD','BEND','TWIST','CONFORM','POSEMORPH','BULGE','TAPER','SHEAR','WEIGHTMAP','CLONER','DYNACURVE'}


def targets(controller):
    for obj in bpy.data.objects:
        for mod in obj.modifiers:
            if mod.type=='NODES' and mod.node_group and mod.node_group.get('sf_weightmap_controller')==controller:yield obj,mod


def can_attach(obj,controller=None):
    return obj is not None and obj.type=='MESH' and not obj.library and obj.sf.kind not in MANAGED_KINDS and obj!=controller


def build(obj,controller,mod=None):
    s=controller.sf
    if mod is None:
        mod=obj.modifiers.new('Studio Fields · Weight Map','NODES')
    tree=mod.node_group
    if tree is None or tree.get('sf_weightmap_owner')!=obj or tree.get('sf_weightmap_controller')!=controller:
        tree=new_tree('SF Weight Map · '+obj.name)
        tree.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry')
        tree.is_modifier=True;mod.node_group=tree
    tree['sf_weightmap_owner']=obj;tree['sf_weightmap_controller']=controller;tree['sf_weightmap_version']=1
    from . import updates;updates.invalidate(obj,controller)  # controller -> owners map
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=Graph(tree)
    inp=g.node('NodeGroupInput');out=g.node('NodeGroupOutput')
    name=(s.map_name or 'sf_weight').strip() or 'sf_weight'
    pos=g.node('GeometryNodeInputPosition').outputs[0]
    value=blend_stack(g,controller,0,pos) if s.effects else 1.0
    if s.map_mode!='REPLACE':
        prior=g.node('GeometryNodeInputNamedAttribute','Existing map',data_type='FLOAT')
        prior.inputs['Name'].default_value=name
        # A missing map is neutral: 0 for Add/Max, 1 for Multiply.
        neutral=1.0 if s.map_mode=='MULTIPLY' else 0.0
        missing=g.math('SUBTRACT',1.0,prior.outputs['Exists'])
        existing=g.math('ADD',g.math('MULTIPLY',prior.outputs['Attribute'],prior.outputs['Exists']),g.math('MULTIPLY',missing,neutral))
        op={'MAX':'MAXIMUM','ADD':'ADD','MULTIPLY':'MULTIPLY'}[s.map_mode]
        value=g.clamp(g.math(op,existing,value))
    store=g.node('GeometryNodeStoreNamedAttribute','Write '+name,data_type='FLOAT',domain='POINT')
    store.inputs['Name'].default_value=name
    g.feed(store.inputs['Geometry'],inp.outputs[0]);g.feed(store.inputs['Value'],value)
    result=store.outputs[0]
    if s.map_preview:
        shown=g.node('GeometryNodeStoreNamedAttribute','Preview value',data_type='FLOAT',domain='POINT')
        shown.inputs['Name'].default_value='_studio_fields_influence'
        g.feed(shown.inputs['Geometry'],result);g.feed(shown.inputs['Value'],value)
        mat=g.node('GeometryNodeSetMaterial');mat.inputs['Material'].default_value=preview_material()
        g.feed(mat.inputs['Geometry'],shown.outputs[0])
        view=g.node('GeometryNodeSwitch','Viewport only',input_type='GEOMETRY')
        g.feed(view.inputs['Switch'],g.node('GeometryNodeIsViewport').outputs[0])
        g.feed(view.inputs['False'],result);g.feed(view.inputs['True'],mat.outputs[0]);result=view.outputs[0]
    # A deleted controller leaves the mesh untouched instead of writing a stale map.
    gate_index=next((i for i,k in enumerate(obj.sf.controller_gates) if k.controller==controller),None)
    if gate_index is None:gate_index=len(obj.sf.controller_gates);obj.sf.controller_gates.add().controller=controller
    valid=g.math('MULTIPLY',g.scalar(obj,f'sf.controller_gates[{gate_index}].alive'),presence(g,controller))
    choose=g.node('GeometryNodeSwitch','Missing controller restores input',input_type='GEOMETRY')
    g.feed(choose.inputs['Switch'],valid);g.feed(choose.inputs['False'],inp.outputs[0]);g.feed(choose.inputs['True'],result)
    g.feed(out.inputs[0],choose.outputs[0])
    mod.name='Studio Fields · Weight Map · '+name
    from . import maintenance
    maintenance.prune(tree);tree.update_tag();obj.update_tag();return mod


def rebuild(controller):
    for obj,mod in list(targets(controller)):build(obj,controller,mod)
    controller.sf.needs_rebuild=False


def make(context,objects):
    verts=[(x,y,z) for z in [-.2,.2] for y in [-.2,.2] for x in [-.2,.2]]
    edges=[(i,j) for i in range(8) for j in range(i+1,8) if sum(a!=b for a,b in zip(verts[i],verts[j]))==1]
    mesh=bpy.data.meshes.new('Weight Map controller');mesh.from_pydata(verts,edges,[])
    controller=bpy.data.objects.new('SF Weight Map',mesh);context.collection.objects.link(controller)
    first=objects[0]
    controller.location=first.matrix_world.translation
    s=controller.sf;s.kind='WEIGHTMAP';s.effects.add().name='Weight Map';s.ui_deformer_tab='FIELDS'
    taken={o.sf.map_name for o in bpy.data.objects if o.sf.kind=='WEIGHTMAP' and o!=controller}
    base='sf_weight';name=base;i=2
    while name in taken:name=f'{base}_{i}';i+=1
    s.map_name=name
    controller.hide_render=True;controller.display_type='WIRE';controller.color=(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['EFFECT'],1);controller.show_in_front=True
    for obj in objects:build(obj,controller)
    s.needs_rebuild=False;activate(context,controller);return controller


def owner(context):
    from .ui import editor_object
    obj=editor_object(context)
    return obj if obj and obj.sf.kind=='WEIGHTMAP' else None


class SF_OT_add_weight_map(bpy.types.Operator):
    bl_idname='studio_fields.add_weight_map';bl_label='Weight Map'
    bl_description='Store a field stack on the selected meshes as a named attribute that other tools and materials can read'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,context):return any(can_attach(o) for o in context.selected_objects) or can_attach(context.object)
    def execute(self,context):
        objects=[o for o in context.selected_objects if can_attach(o)]
        if not objects and can_attach(context.object):objects=[context.object]
        make(context,objects);self.report({'INFO'},'Weight Map added. Add Fields in its Fields tab')
        return {'FINISHED'}


class SF_OT_attach_weight_map(bpy.types.Operator):
    bl_idname='studio_fields.attach_weight_map';bl_label='Attach Selected Meshes to Weight Map'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        ctrl=owner(context)
        if not ctrl:return {'CANCELLED'}
        existing={o for o,_ in targets(ctrl)}
        for obj in context.selected_objects:
            if can_attach(obj,ctrl) and obj not in existing:build(obj,ctrl)
        return {'FINISHED'}


class SF_OT_detach_weight_map(bpy.types.Operator):
    bl_idname='studio_fields.detach_weight_map';bl_label='Detach Mesh · Remove Its Map'
    bl_options={'REGISTER','UNDO'}
    controller_name:StringProperty();target_name:StringProperty()
    def execute(self,context):
        ctrl=bpy.data.objects.get(self.controller_name);target=bpy.data.objects.get(self.target_name)
        if not ctrl or not target:return {'CANCELLED'}
        for obj,mod in list(targets(ctrl)):
            if obj==target:obj.modifiers.remove(mod)
        return {'FINISHED'}


class SF_OT_remove_weight_map(bpy.types.Operator):
    bl_idname='studio_fields.remove_weight_map';bl_label='Remove Weight Map · Keep Meshes'
    bl_options={'REGISTER','UNDO'}
    controller_name:StringProperty()
    def execute(self,context):
        ctrl=bpy.data.objects.get(self.controller_name) or owner(context)
        if not ctrl:return {'CANCELLED'}
        for obj,mod in list(targets(ctrl)):obj.modifiers.remove(mod)
        bpy.data.objects.remove(ctrl,do_unlink=True);return {'FINISHED'}


class SF_OT_add_attribute_field(bpy.types.Operator):
    bl_idname='studio_fields.add_attribute_field';bl_label='Read This Map as a Field'
    bl_description='Create an Attribute field that reads this Weight Map; link it into any other field stack'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        from . import engine
        ctrl=owner(context)
        if not ctrl:return {'CANCELLED'}
        field=engine.make_field(context,'ATTRIBUTE',location=ctrl.location.copy())
        field.sf.attribute_name=ctrl.sf.map_name;field.name='SF Attribute · '+ctrl.sf.map_name
        field.scale=(.5,.5,.5);engine.build_field(field);activate(context,field)
        self.report({'INFO'},f'Attribute field reads "{ctrl.sf.map_name}". Add it to a stack with Link Existing')
        return {'FINISHED'}


class SF_OT_weightmap_cloth(bpy.types.Operator):
    bl_idname='studio_fields.weightmap_cloth';bl_label='Drive Cloth'
    bl_description='Let this map control Blender cloth on the attached meshes. Adds Cloth if missing and keeps the map above it'
    bl_options={'REGISTER','UNDO'}
    slot:bpy.props.EnumProperty(items=[('PIN','Pin','Map 1 = pinned in place, 0 = free. Animate the map to release cloth'),
        ('SHRINK','Shrink','Map shrinks the cloth where it is active'),('STIFFNESS','Stiffness','Map makes the cloth stiff where it is active'),
        ('GOAL','Soft Body Goal','Map holds a soft body to its shape where it is active')])
    def execute(self,context):
        ctrl=owner(context)
        if not ctrl:return {'CANCELLED'}
        drive(context,ctrl,self.slot)
        self.report({'INFO'},f'Cloth now reads "{ctrl.sf.map_name}". Animate the map\'s Fields to change it over time')
        return {'FINISHED'}


def drive(context,ctrl,slot):
        self=type('S',(),{'slot':slot})()
        name=ctrl.sf.map_name
        for obj,mod in targets(ctrl):
            if name not in obj.vertex_groups:obj.vertex_groups.new(name=name)
            if self.slot=='GOAL':
                sim=next((m for m in obj.modifiers if m.type=='SOFT_BODY'),None) or obj.modifiers.new('Softbody','SOFT_BODY')
                obj.soft_body.use_goal=True;obj.soft_body.vertex_group_goal=name
            else:
                sim=next((m for m in obj.modifiers if m.type=='CLOTH'),None) or obj.modifiers.new('Cloth','CLOTH')
                st=sim.settings
                if self.slot=='PIN':st.vertex_group_mass=name;st.pin_stiffness=max(st.pin_stiffness,1.0)
                elif self.slot=='SHRINK':st.vertex_group_shrink=name;st.shrink_min=0.0;st.shrink_max=max(st.shrink_max,0.5)
                else:st.vertex_group_structural_stiffness=name;st.tension_stiffness_max=max(st.tension_stiffness_max,80.0);st.compression_stiffness_max=max(st.compression_stiffness_max,80.0)
            # The map must be evaluated before the simulation reads it.
            mods=list(obj.modifiers);want=mods.index(sim)
            if mods.index(mod)>want:
                with context.temp_override(object=obj,active_object=obj):bpy.ops.object.modifier_move_to_index(modifier=mod.name,index=want)
            if hasattr(sim,'point_cache'):sim.point_cache.frame_start=context.scene.frame_start


def draw_settings(layout,obj):
    from .ui import section, note
    s=obj.sf
    box=section(layout,'weightmap_output','Map Output')
    if box:
        box.prop(s,'map_name',text='Name');box.prop(s,'map_mode')
        box.prop(s,'map_preview')
        if s.map_preview:note(box,'Viewport only. Switch to Material Preview to see the map.')
    box=section(layout,'weightmap_use','Use This Map')
    if box:
        box.operator('studio_fields.add_attribute_field',icon='LINKED')
        note(box,f'Shader: Attribute node, name "{s.map_name}". Stack order: keep this modifier above anything that reads it.')



def draw_physics(layout,obj):
    from .ui import section, note
    s=obj.sf
    box=section(layout,'weightmap_physics','Drive Blender Physics')
    if box:
        note(box,'The map controls cloth or soft body on the attached meshes. Animate the map\'s Fields to change it over time.')
        flow=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
        for key,label,icon in [('PIN','Pin Cloth','PINNED'),('SHRINK','Shrink Cloth','FULLSCREEN_EXIT'),('STIFFNESS','Stiffen Cloth','MOD_CLOTH'),('GOAL','Soft Body Goal','MOD_SOFT')]:
            flow.operator('studio_fields.weightmap_cloth',text=label,icon=icon).slot=key
    box=section(layout,'weightmap_forces','Push It')
    if box:
        note(box,'Adds a force that moves cloth. Point it at the cloth: wind pushes the faces it hits head-on.')
        row=box.row(align=True)
        op=row.operator('studio_fields.add_force',text='Wind',icon='FORCE_WIND');op.force='WIND';op.native=True
        op=row.operator('studio_fields.add_force',text='Turbulence',icon='FORCE_TURBULENCE');op.force='TURBULENCE';op.native=True


def draw_targets(layout,obj):
    from .ui import section
    box=section(layout,'weightmap_targets','Attached Meshes')
    if not box:return
    for target,mod in targets(obj):
        row=box.row(align=True);row.operator('studio_fields.select_owner',text=target.name).object_name=target.name
        op=row.operator('studio_fields.detach_weight_map',text='',icon='X');op.target_name=target.name;op.controller_name=obj.name
    box.operator('studio_fields.attach_weight_map',text='Attach Selected Meshes',icon='ADD')
    box.operator('studio_fields.remove_weight_map',text='Remove Weight Map · Keep Meshes',icon='TRASH').controller_name=obj.name


CLASSES=(SF_OT_weightmap_cloth,SF_OT_add_weight_map,SF_OT_attach_weight_map,SF_OT_detach_weight_map,SF_OT_remove_weight_map,SF_OT_add_attribute_field)


def add_menu(self,context):
    self.layout.operator('studio_fields.add_weight_map',text='Weight Map',icon='GROUP_VERTEX')


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.SF_MT_add.append(add_menu)


def unregister():
    try:bpy.types.SF_MT_add.remove(add_menu)
    except (AttributeError,ValueError):pass
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
