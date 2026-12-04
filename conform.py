# SPDX-License-Identifier: GPL-3.0-or-later
"""Nondestructive nearest-surface conformance with shared live Field masks."""
import bpy
from .engine import Graph,new_tree,blend_stack,activate,presence

def targets(controller):
    for obj in bpy.data.objects:
        for mod in obj.modifiers:
            if mod.type=='NODES' and mod.node_group and mod.node_group.get('sf_conform_controller')==controller:yield obj,mod

def depends_on(target,source):
    queue=[target];seen=set()
    while queue:
        obj=queue.pop()
        if obj==source:return True
        if obj in seen:continue
        seen.add(obj)
        for mod in obj.modifiers:
            tree=mod.node_group if mod.type=='NODES' else None
            ctrl=tree.get('sf_conform_controller') if tree else None
            if ctrl and ctrl.sf.conform_target:queue.append(ctrl.sf.conform_target)
            elif getattr(mod,'target',None):queue.append(mod.target)
    return False


def build(obj,controller,mod=None):
    if controller.sf.conform_target==obj:raise ValueError('The shape target cannot be the mesh being conformed.')
    target=controller.sf.conform_target
    if target and depends_on(target,obj):raise ValueError('This target creates a deformation feedback loop. Choose an independent shape.')
    if mod is None:mod=obj.modifiers.new('Studio Fields · Conform to Shape','NODES')
    tree=mod.node_group
    if tree is None or tree.get('sf_conform_owner')!=obj or tree.get('sf_conform_controller')!=controller:
        tree=new_tree('SF Conform · '+obj.name);tree.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry');tree.is_modifier=True;mod.node_group=tree
    tree['sf_conform_owner']=obj;tree['sf_conform_controller']=controller;tree['sf_conform_version']=1
    from . import updates;updates.invalidate(obj,controller)  # controller -> owners map
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=Graph(tree);inp=g.node('NodeGroupInput');out=g.node('NodeGroupOutput')
    if target:
        info=g.node('GeometryNodeObjectInfo','Target surface in source coordinates',transform_space='RELATIVE');info.inputs['Object'].default_value=target;info.inputs['As Instance'].default_value=False
        target_real=g.node('GeometryNodeRealizeInstances','Realize target surfaces');g.feed(target_real.inputs['Geometry'],info.outputs['Geometry']);target_geometry=target_real.outputs[0]
        realized=g.node('GeometryNodeRealizeInstances','Conform individual vertices');g.feed(realized.inputs['Geometry'],inp.outputs[0])
        pos=g.node('GeometryNodeInputPosition').outputs[0]
        nearest=g.node('GeometryNodeProximity','Nearest target surface',target_element='FACES');g.feed(nearest.inputs['Target'],target_geometry);g.feed(nearest.inputs['Source Position'],pos)
        normal=g.node('GeometryNodeSampleNearestSurface','Target surface normal',data_type='FLOAT_VECTOR')
        g.feed(normal.inputs['Mesh'],target_geometry);g.feed(normal.inputs['Value'],g.node('GeometryNodeInputNormal').outputs[0]);g.feed(normal.inputs['Sample Position'],pos)
        desired=g.vector('ADD',nearest.outputs['Position'],g.vector('SCALE',g.vector('NORMALIZE',normal.outputs['Value']),g.scalar(controller,'sf.conform_offset')))
        mask=blend_stack(g,controller,0,pos) if controller.sf.effects else 0.0
        mask=g.clamp(g.math('MULTIPLY',mask,g.scalar(controller,'sf.conform_strength')))
        setp=g.node('GeometryNodeSetPosition');g.feed(setp.inputs['Geometry'],realized.outputs[0]);g.feed(setp.inputs['Offset'],g.vector('SCALE',g.vector('SUBTRACT',desired,pos),mask))
        # A missing/deleted target or controller must restore input, not collapse to zero.
        size=g.node('GeometryNodeAttributeDomainSize',component='MESH');g.feed(size.inputs['Geometry'],target_geometry)
        gate_index=next((i for i,k in enumerate(obj.sf.controller_gates) if k.controller==controller),None)
        if gate_index is None:gate_index=len(obj.sf.controller_gates);obj.sf.controller_gates.add().controller=controller
        valid=g.math('MULTIPLY',g.math('GREATER_THAN',size.outputs['Face Count'],0),g.scalar(obj,f'sf.controller_gates[{gate_index}].alive'))
        valid=g.math('MULTIPLY',valid,presence(g,controller))
        choose=g.node('GeometryNodeSwitch','No target/controller restores original',input_type='GEOMETRY');g.feed(choose.inputs['Switch'],valid);g.feed(choose.inputs['False'],inp.outputs[0]);g.feed(choose.inputs['True'],setp.outputs[0]);result=choose.outputs[0]
    else:result=inp.outputs[0]
    g.feed(out.inputs[0],result)
    from . import maintenance
    maintenance.prune(tree);maintenance.cleanup(obj);tree.update_tag();obj.update_tag();return mod

def rebuild(controller):
    for obj,mod in list(targets(controller)):build(obj,controller,mod)
    controller.sf.needs_rebuild=False

def make(context,obj):
    # Small selectable wire cube: it is a controller, not the shape target.
    verts=[(x,y,z) for z in [-.25,.25] for y in [-.25,.25] for x in [-.25,.25]]
    edges=[(i,j) for i in range(8) for j in range(i+1,8) if sum(a!=b for a,b in zip(verts[i],verts[j]))==1]
    mesh=bpy.data.meshes.new('Conform controller');mesh.from_pydata(verts,edges,[]);controller=bpy.data.objects.new('SF Conform Controller',mesh);context.collection.objects.link(controller)
    controller.location=obj.matrix_world.translation;controller.sf.kind='CONFORM';controller.sf.effects.add().name='Surface conformance';controller.hide_render=True;controller.display_type='WIRE';controller.color=(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['DEFORMER'],1);controller.show_in_front=True
    build(obj,controller);controller.sf.needs_rebuild=False;activate(context,controller);return controller
