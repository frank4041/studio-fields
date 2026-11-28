# SPDX-License-Identifier: GPL-3.0-or-later
"""Real selectable viewport display objects; conversions only in explicit operators."""
import bpy
from mathutils import Matrix


def write_edges(mesh,segments):
    points=[];edges=[]
    for a,b in segments:
        edges.append((len(points),len(points)+1));points.extend([a,b])
    mesh.clear_geometry();mesh.from_pydata(points,edges,[]);mesh.update()


def copy_rna(src,dst,skip=()):
    for p in src.bl_rna.properties:
        if p.identifier in {'rna_type',*skip} or p.is_readonly or p.type=='COLLECTION':continue
        try:setattr(dst,p.identifier,getattr(src,p.identifier))
        except (TypeError,ValueError,AttributeError):pass


def copy_settings(src,dst):
    # Registered PropertyGroups are not exposed by ID.items() in Blender 5.1.
    # Copy their RNA explicitly, including ordered effect/Field collections.
    for prop in src.bl_rna.properties:
        key=prop.identifier
        if key=='rna_type':continue
        value=getattr(src,key)
        if prop.type=='COLLECTION':
            target=getattr(dst,key);target.clear()
            for item in value:copy_settings(item,target.add())
        elif not prop.is_readonly:
            setattr(dst,key,value)


def native(obj):
    """Upgrade legacy Empty while retaining ID references, transforms and animation."""
    if obj.type=='MESH':
        obj.hide_select=False;obj.show_in_front=True;obj.display_type='WIRE';obj.hide_render=True
        return obj
    if obj.type!='EMPTY':raise RuntimeError('Toolkit displays must be Empty or mesh objects')
    # Unsupported NLA strip types are rejected BEFORE modifying the old object.
    if obj.animation_data and any(st.type!='CLIP' for tr in obj.animation_data.nla_tracks for st in tr.strips):
        raise RuntimeError('Legacy display has non-clip NLA strips. Keep this controller or migrate its animation manually first.')
    name=obj.name;selected=obj.select_get();active=bpy.context.view_layer.objects.active==obj
    mesh=bpy.data.meshes.new(name+' · Wire');new=bpy.data.objects.new(name+' · New Display',mesh)
    for collection in obj.users_collection:collection.objects.link(new)
    for key,value in obj.items():new[key]=value.to_dict() if hasattr(value,'to_dict') else value
    copy_settings(obj.sf,new.sf)
    new.rotation_mode=obj.rotation_mode
    for prop in ['parent','parent_type','parent_bone','matrix_parent_inverse','location','rotation_euler','rotation_quaternion','rotation_axis_angle','scale','delta_location','delta_rotation_euler','delta_rotation_quaternion','delta_scale','lock_location','lock_rotation','lock_scale']:
        setattr(new,prop,getattr(obj,prop))
    for constraint in obj.constraints:
        other=new.constraints.new(constraint.type);copy_rna(constraint,other)
    anim=obj.animation_data
    if anim:
        ad=new.animation_data_create()
        ad.action=anim.action
        if anim.action and anim.action_slot:ad.action_slot=anim.action_slot
        for prop in ['action_blend_type','action_extrapolation','action_influence','use_nla']:
            setattr(ad,prop,getattr(anim,prop))
        for track in anim.nla_tracks:
            nt=ad.nla_tracks.new();nt.name=track.name;nt.mute=track.mute;nt.is_solo=track.is_solo
            for strip in track.strips:
                ns=nt.strips.new(strip.name,int(strip.frame_start),strip.action)
                copy_rna(strip,ns,skip={'action','action_slot'})
                if strip.action_slot:ns.action_slot=strip.action_slot
        for f in anim.drivers:
            nf=new.driver_add(f.data_path,f.array_index) if f.array_index>=0 else new.driver_add(f.data_path)
            copy_rna(f,nf,skip={'driver','group','data_path','array_index'})
            nf.driver.type=f.driver.type;nf.driver.expression=f.driver.expression;nf.driver.use_self=f.driver.use_self
            for variable in f.driver.variables:
                nv=nf.driver.variables.new();nv.name=variable.name;nv.type=variable.type
                for a,b in zip(variable.targets,nv.targets):copy_rna(a,b)
            for mod in f.modifiers:copy_rna(mod,nf.modifiers.new(mod.type))
    # Remove only obsolete toolkit helper children, not user meshes/targets.
    for helper in list(bpy.data.objects):
        if helper.get('sf_cage_owner')==obj:
            data=helper.data;bpy.data.objects.remove(helper,do_unlink=True)
            if data and data.users==0:bpy.data.meshes.remove(data)
    obj.user_remap(new)
    bpy.data.objects.remove(obj,do_unlink=True);new.name=name
    new.hide_render=True;new.hide_select=False;new.show_in_front=True;new.display_type='WIRE'
    new.select_set(selected)
    if active:bpy.context.view_layer.objects.active=new
    return new


def field(obj):
    from .guides import guide_segments,box_segments
    obj=native(obj)
    if obj.sf.shape in {'NOISE','RANDOM','ATTRIBUTE'}:segments=box_segments()
    else:segments=guide_segments(obj.sf.shape,obj.sf.softness,obj)[0]
    write_edges(obj.data,segments)
    obj.color=(*__import__(__package__+'.icons',fromlist=['x']).kind_colour(obj),1)
    return obj


def cage(controller):
    """Controller IS the cage; no unselectable proxy or separate transform state."""
    from .engine import Graph,new_tree
    controller=native(controller)
    s=controller.sf;order={'Z':(0,1,2),'X':(1,2,0),'Y':(2,0,1)}[s.bend_axis]
    sign=-1 if s.bend_reverse else 1
    import math
    points=[]
    for index in range(64):
        angle=index*math.tau/64;p=[0.0]*3
        for axis,value in zip(order,(.5*math.cos(angle)*sign,.5*math.sin(angle),0)):
            p[axis]=value
        points.append(tuple(p))
    edges=[(i,(i+1)%64) for i in range(64)]
    if s.bend_boundary_box:
        start=len(points)
        for z in (0,sign):
            for y in (-.5,.5):
                for x in (-.5,.5):
                    p=[0.0]*3
                    for axis,value in zip(order,(x,y,z)):p[axis]=value
                    points.append(tuple(p))
        edges.extend((start+i,start+j) for i in range(8) for j in range(i+1,8) if sum(a!=b for a,b in zip(points[start+i],points[start+j]))==1)
    controller.data.clear_geometry();controller.data.from_pydata(points,edges,[]);controller.data.update()
    tree=s.group
    if tree is None or not tree.get('sf_display') or tree.get('sf_owner') not in (None,controller):tree=s.group=new_tree('SF Display · '+controller.name)
    tree['sf_display']=True;tree['sf_display_version']=9;tree['sf_owner']=controller;tree.is_modifier=True
    if not any(i.in_out=='INPUT' for i in tree.interface.items_tree if i.item_type=='SOCKET'):
        tree.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry')
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=Graph(tree)
    inp=g.node('NodeGroupInput');out=g.node('NodeGroupOutput');position=g.node('GeometryNodeInputPosition')
    scale=g.node('ShaderNodeCombineXYZ')
    for index,prop in zip(order,('sf.bend_width','sf.bend_depth','sf.bend_length')):g.feed(scale.inputs[index],g.scalar(controller,prop))
    setp=g.node('GeometryNodeSetPosition');g.feed(setp.inputs['Geometry'],inp.outputs['Geometry']);g.feed(setp.inputs['Position'],g.vector('MULTIPLY',position.outputs[0],scale.outputs[0]))
    g.feed(out.inputs[0],setp.outputs[0])
    mod=next((m for m in controller.modifiers if m.type=='NODES' and m.node_group and m.node_group.get('sf_display')),None)
    if mod is None:mod=controller.modifiers.new('Studio Fields · Display','NODES')
    mod.node_group=tree;mod.show_expanded=False
    controller.color=(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['DEFORMER'],1)
    tree.update_tag();controller.update_tag()
    return controller
