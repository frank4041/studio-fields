# SPDX-License-Identifier: GPL-3.0-or-later
"""Ordered whole-cloner mesh deformation; centres retain stable clone identity."""
import bpy,math
from . import engine

def rotated(g,v,rotation,invert=False):
    n=g.node('ShaderNodeVectorRotate',rotation_type='EULER_XYZ',invert=invert);g.feed(n.inputs['Vector'],v);g.feed(n.inputs['Rotation'],rotation);return n.outputs[0]

def store(g,geometry,name,value,kind='FLOAT_VECTOR'):
    n=g.node('GeometryNodeStoreNamedAttribute',data_type=kind,domain='POINT');n.inputs['Name'].default_value=name;g.feed(n.inputs['Geometry'],geometry);g.feed(n.inputs['Value'],value);return n.outputs[0]

def named(g,name,kind='FLOAT_VECTOR'):
    n=g.node('GeometryNodeInputNamedAttribute',data_type=kind);n.inputs['Name'].default_value=name;return n.outputs['Attribute']

def deform(g,obj,prefix,settings,point,centre=None,rotation=None):
    scalar=lambda key,**kw:g.scalar(obj,prefix+'.'+key,**kw)
    per_clone=centre is not None and getattr(settings,'deform_space','CLONER')=='CLONE'
    if per_clone:
        # Clone-local frame: measure from the clone's own centre, in its own rotation.
        point=rotated(g,g.vector('SUBTRACT',point,centre),rotation,True)
    origin=g.driven_vector(obj,prefix+'.deform_origin');local=g.vector('SUBTRACT',point,origin)
    separate=g.node('ShaderNodeSeparateXYZ');g.feed(separate.inputs[0],local)
    order={'X':(1,2,0),'Y':(2,0,1),'Z':(0,1,2)}[settings.deform_axis]
    x0,y0,z=[separate.outputs[i] for i in order];length=scalar('deform_length',expression='max(v,0.0001)');angle=scalar('deform_angle');limited=scalar('deform_limited')
    ez=g.math('ADD',g.math('MULTIPLY',g.math('MINIMUM',g.math('MAXIMUM',z,0),length),limited),g.math('MULTIPLY',z,g.math('SUBTRACT',1,limited)))
    if settings.layer_type in {'BULGE','TAPER','SHEAR'}:
        from . import profiles
        xyz=profiles.deform(g,settings.layer_type,x0,y0,z,length,scalar('deform_strength'),scalar('deform_curvature'),scalar('deform_fillet'),scalar('deform_direction'),limited)
    elif settings.layer_type=='TWIST':
        theta=g.math('DIVIDE',g.math('MULTIPLY',angle,ez),length);cs=g.math('COSINE',theta);sn=g.math('SINE',theta)
        xyz=[g.math('SUBTRACT',g.math('MULTIPLY',x0,cs),g.math('MULTIPLY',y0,sn)),g.math('ADD',g.math('MULTIPLY',x0,sn),g.math('MULTIPLY',y0,cs)),z]
    else:
        direction=scalar('deform_direction');cs=g.math('COSINE',direction);sn=g.math('SINE',direction)
        x=g.math('ADD',g.math('MULTIPLY',x0,cs),g.math('MULTIPLY',y0,sn));y=g.math('SUBTRACT',g.math('MULTIPLY',y0,cs),g.math('MULTIPLY',x0,sn))
        absangle=g.math('ABSOLUTE',angle);safe=g.math('ADD',angle,g.math('MULTIPLY',g.math('LESS_THAN',absangle,.0001),.0001))
        half=g.math('MULTIPLY',absangle,.5);stretch=g.math('MINIMUM',g.math('MAXIMUM',g.math('DIVIDE',half,g.math('MAXIMUM',g.math('ABSOLUTE',g.math('SINE',half)),.0001)),1),4)
        keep=scalar('deform_keep_length');stretch=g.math('ADD',keep,g.math('MULTIPLY',stretch,g.math('SUBTRACT',1,keep)))
        radius=g.math('DIVIDE',g.math('MULTIPLY',length,stretch),safe);theta=g.math('DIVIDE',g.math('MULTIPLY',angle,ez),length);radial=g.math('SUBTRACT',radius,x)
        nx=g.math('SUBTRACT',radius,g.math('MULTIPLY',radial,g.math('COSINE',theta)));nz=g.math('MULTIPLY',radial,g.math('SINE',theta))
        above=g.math('MULTIPLY',g.math('MAXIMUM',g.math('SUBTRACT',z,length),0),limited);nx=g.math('ADD',nx,g.math('MULTIPLY',above,g.math('SINE',angle)));nz=g.math('ADD',nz,g.math('MULTIPLY',above,g.math('COSINE',angle)))
        xyz=[g.math('SUBTRACT',g.math('MULTIPLY',nx,cs),g.math('MULTIPLY',y,sn)),g.math('ADD',g.math('MULTIPLY',nx,sn),g.math('MULTIPLY',y,cs)),nz]
    result=[0,0,0]
    for axis,v in zip(order,xyz):result[axis]=v
    new=engine.combine(g,result)
    if settings.layer_type=='BEND':
        skip=g.math('MAXIMUM',g.math('LESS_THAN',absangle,.0001),g.math('MULTIPLY',limited,g.math('LESS_THAN',z,0)))
        new=engine.choose_vector(g,skip,new,local)
    new=g.vector('ADD',new,origin)
    if per_clone:
        new=g.vector('ADD',rotated(g,new,rotation),centre)
    return new

def fit_layer(obj,item):
    bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get()
    if getattr(item,'deform_space','CLONER')=='CLONE':
        # Per clone the cage lives in clone-local space, so fit it to the source object.
        src=obj.sf.source
        points=list(src.evaluated_get(dg).bound_box) if src is not None else []
        if not points or max(abs(v) for p in points for v in p)<1e-7:
            h=max(getattr(obj.sf,'cube_size',1.0),.001)*.5;points=[(-h,-h,-h),(h,h,h)]
    else:
        points=list(obj.evaluated_get(dg).bound_box)
        if not points or max(abs(v) for p in points for v in p)<1e-7:points=[(-4,-4,-4),(4,4,4)]
    low=[min(p[i] for p in points) for i in range(3)];high=[max(p[i] for p in points) for i in range(3)]
    dims=[h-l for l,h in zip(low,high)]
    if item.layer_type=='BEND':
        # Flat cloners (sheets of paper laid out flat): bend along the longest side, toward the face.
        thin=min(range(3),key=lambda i:dims[i])
        if dims[thin]<0.05*max(dims):
            along=max((i for i in range(3) if i!=thin),key=lambda i:dims[i])
            item.deform_axis='XYZ'[along]
            order={'X':(1,2,0),'Y':(2,0,1),'Z':(0,1,2)}['XYZ'[along]]
            item.deform_direction=0.0 if order[0]==thin else 1.5707963267948966
    axis='XYZ'.index(item.deform_axis);origin=[(a+b)*.5 for a,b in zip(low,high)];origin[axis]=low[axis]
    item.deform_origin=origin;item.deform_length=max(high[axis]-low[axis],.001)

def build(obj):
    engine.validate_source(obj)
    s=obj.sf;previous=s.group;tree=s.group
    if tree is not None and tree.get('sf_owner')!=obj:tree=s.group=tree.copy()
    if tree is None:tree=s.group=engine.new_tree('SF Ordered Layers · '+obj.name);tree.is_modifier=True
    tree['sf_owner']=obj;tree['sf_cloner_version']=10
    broken=None
    if s.clone_mode=='FRACTURE' and s.frac_break and s.source is not None and s.source.type=='MESH':
        # Cut before this graph is cleared: reading the Source may evaluate the scene, and it
        # must not see a half-built cloner.
        from . import fracture as voronoi
        try:broken=voronoi.build(obj)
        except Exception as exc:print('Studio Fields Fracture:',type(exc).__name__,exc)
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=engine.Graph(tree)
    if s.clone_mode=='FRACTURE':return fracture(obj,g,tree,previous,broken)
    points,orientation,base=engine.layout_points(g,obj)
    pointgeo=store(g,engine.clone_attributes(g,points.outputs['Points'],obj),'_sf_center',base);pointgeo=store(g,pointgeo,'_sf_rest_center',base);pointgeo=store(g,pointgeo,'_sf_rotation',orientation);pointgeo=store(g,pointgeo,'_sf_clone_id',g.node('GeometryNodeInputIndex').outputs[0],'INT')
    if s.source:
        source=g.node('GeometryNodeObjectInfo','Source geometry',transform_space='ORIGINAL');source.inputs['Object'].default_value=s.source;source.inputs['As Instance'].default_value=False;geo=source.outputs['Geometry'];available=list(dict.fromkeys(s.source.data.materials)) or [None]
        if s.source.sf.kind=='DYNACURVE':
            ds=s.source.sf;available=(list(dict.fromkeys(ds.dyna_mesh.data.materials)) or [None]) if ds.dyna_output=='WRAP' and ds.dyna_mesh else [ds.dyna_material]
    else:
        cube=g.node('GeometryNodeMeshCube');size=g.scalar(obj,'sf.cube_size');g.feed(cube.inputs['Size'],engine.combine(g,(size,size,size)));geo=cube.outputs['Mesh'];available=[None]
        if s.wire_placeholder:
            curve=g.node('GeometryNodeMeshToCurve');g.feed(curve.inputs['Mesh'],geo);back=g.node('GeometryNodeCurveToMesh');g.feed(back.inputs['Curve'],curve.outputs[0]);geo=back.outputs[0]
    timed,pick=engine.clone_geometry(g,obj,base,g.node('GeometryNodeInputIndex').outputs[0],g.scalar(obj,'sf.clone_total'))
    inst=g.node('GeometryNodeInstanceOnPoints');g.feed(inst.inputs['Points'],pointgeo);g.feed(inst.inputs['Rotation'],orientation)
    if timed is not None:
        geo=timed;inst.inputs['Pick Instance'].default_value=True;g.feed(inst.inputs['Instance Index'],pick)
    g.feed(inst.inputs['Instance'],geo)
    real=g.node('GeometryNodeRealizeInstances','Bend / Twist layers deform actual mesh vertices');g.feed(real.inputs['Geometry'],inst.outputs[0])
    return layers(obj,g,tree,previous,real.outputs[0],available,g.scalar(obj,'sf.clone_total'))


def fracture(obj,g,tree,previous,broken_object=None):
    """Each separate piece of the source mesh is a clone, turning about its own centre."""
    s=obj.sf
    if s.source is None or s.source.type!='MESH':
        out=g.node('NodeGroupOutput');_finish(obj,tree,previous);return tree
    broken=s.source
    if s.frac_break:
        # Voronoi Break: the pieces come from the hidden helper (cut in build()); the Source stays intact.
        broken=broken_object
        if broken is None:
            # The helper can only be created from an operator; Apply Changes does it.
            out=g.node('NodeGroupOutput');_finish(obj,tree,previous);s.needs_rebuild=True;return tree
    source=g.node('GeometryNodeObjectInfo','Voronoi pieces' if s.frac_break else 'Pre-broken mesh',transform_space='ORIGINAL');source.inputs['Object'].default_value=broken;source.inputs['As Instance'].default_value=False
    real=g.node('GeometryNodeRealizeInstances');g.feed(real.inputs['Geometry'],source.outputs['Geometry'])
    available=list(dict.fromkeys(s.source.data.materials)) or [None]
    if s.frac_break and s.frac_inner_material is not None and s.frac_inner_material not in available:available.append(s.frac_inner_material)
    island=g.node('GeometryNodeInputMeshIsland','Pieces')
    pos=g.node('GeometryNodeInputPosition').outputs[0]
    total=g.node('GeometryNodeAccumulateField','Sum of piece points',data_type='FLOAT_VECTOR',domain='POINT');g.feed(total.inputs['Value'],pos);g.feed(total.inputs['Group ID'],island.outputs['Island Index'])
    count=g.node('GeometryNodeAccumulateField','Points per piece',data_type='FLOAT',domain='POINT');count.inputs['Value'].default_value=1.0;g.feed(count.inputs['Group ID'],island.outputs['Island Index'])
    centre=g.vector('DIVIDE',total.outputs['Total'],engine.combine(g,[g.math('MAXIMUM',count.outputs['Total'],1.0)]*3))
    geo=store(g,real.outputs[0],'_sf_center',centre);geo=store(g,geo,'_sf_rest_center',centre);geo=store(g,geo,'_sf_rotation',(0.0,0.0,0.0))
    geo=store(g,geo,'_sf_clone_id',island.outputs['Island Index'],'INT')
    pieces=g.node('GeometryNodeInputMeshIsland','Piece count');return layers(obj,g,tree,previous,geo,available,pieces.outputs['Island Count'])


def _finish(obj,tree,previous):
    s=obj.sf
    mod=next((m for m in obj.modifiers if m.type=='NODES' and (engine.is_ours(m) or (m.node_group in {tree,previous} and m.name.startswith(('Studio Fields · Grid','Studio Fields · Cloner'))))),None)
    if mod is None:mod=obj.modifiers.new('Studio Fields · Cloner','NODES')
    mod.node_group=tree;engine.tag_modifier(mod);s.needs_rebuild=False
    if s.source and s.manage_source:
        from . import scene_tools
        scene_tools.organize(s.source,bpy.context.scene,bpy.context.view_layer)
    from . import maintenance
    maintenance.prune(tree);maintenance.cleanup(obj);tree.update_tag();obj.update_tag()


def layers(obj,g,tree,previous,geometry,available,total):
    s=obj.sf;colors=[]
    for i,e in enumerate(s.effects):
        prefix=f'sf.effects[{i}]';centre=named(g,'_sf_center');rotation=named(g,'_sf_rotation');rest=named(g,'_sf_rest_center')
        sample=engine.choose_vector(g,g.scalar(obj,prefix+'.sample_current'),rest,centre);weight=engine.blend_stack(g,obj,i,sample)
        cap=g.node('GeometryNodeCaptureAttribute',f'Freeze layer {i+1} input',domain='POINT')
        for kind,label in [('VECTOR','Position'),('VECTOR','Center'),('VECTOR','Rotation'),('FLOAT','Weight')]:cap.capture_items.new(kind,label)
        g.feed(cap.inputs['Geometry'],geometry);g.feed(cap.inputs['Position'],g.node('GeometryNodeInputPosition').outputs[0]);g.feed(cap.inputs['Center'],centre);g.feed(cap.inputs['Rotation'],rotation);g.feed(cap.inputs['Weight'],weight)
        geometry=cap.outputs['Geometry'];pos=cap.outputs['Position'];centre=cap.outputs['Center'];rotation=cap.outputs['Rotation'];w=cap.outputs['Weight'];newrot=rotation;newcentre=centre;newpos=pos
        if e.layer_type=='COLOR':
            attribute=f'_sf_material_{i}';geometry=store(g,geometry,attribute,w,'FLOAT');colors.append((i,e,attribute))
        elif e.layer_type in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
            if getattr(e,'deform_space','CLONER')=='CLONE':
                # Each clone deforms in its own frame; centres stay put.
                bent=deform(g,obj,prefix,e,pos,centre,rotation)
                newpos=g.vector('ADD',pos,g.vector('SCALE',g.vector('SUBTRACT',bent,pos),w))
            else:
                bent=deform(g,obj,prefix,e,pos);bc=deform(g,obj,prefix,e,centre)
                newpos=g.vector('ADD',pos,g.vector('SCALE',g.vector('SUBTRACT',bent,pos),w));newcentre=g.vector('ADD',centre,g.vector('SCALE',g.vector('SUBTRACT',bc,centre),w))
        elif e.layer_type in {'SIM','GROW','STICKY','FOLLOW'}:
            pass  # simulation controls and surface layers apply on the instanced path only
        elif e.layer_type=='EFFECTOR':
            local=rotated(g,g.vector('SUBTRACT',pos,centre),rotation,True)
            if engine.effector_ready(obj,e):
                dm,newrot,factor=engine.effector_apply(g,obj,w,e.effector,centre,rotation,named(g,'_sf_clone_id','INT'),total)
                newcentre=g.vector('ADD',centre,dm);local=g.vector('MULTIPLY',local,factor)
            newpos=g.vector('ADD',newcentre,rotated(g,local,newrot))
        elif e.layer_type=='TRACK':
            local=rotated(g,g.vector('SUBTRACT',pos,centre),rotation,True)
            if engine.track_ready(obj,e):
                delta,newrot,factor=engine.track_layer(g,obj,prefix,e,centre,rotation,w)
                newcentre=g.vector('ADD',centre,delta);local=g.vector('MULTIPLY',local,factor)
            newpos=g.vector('ADD',newcentre,rotated(g,local,newrot))
        else:
            local=rotated(g,g.vector('SUBTRACT',pos,centre),rotation,True)
            if e.layer_type=='MORPH':
                _,targetrot,targetpos=engine.layout_points(g,obj,prefix,target=True,index_value=named(g,'_sf_clone_id','INT'))
                newcentre=g.vector('ADD',centre,g.vector('SCALE',g.vector('SUBTRACT',targetpos,centre),w))
                to_euler=g.node('FunctionNodeRotationToEuler');g.feed(to_euler.inputs[0],engine.mix_rotation(g,w,rotation,targetrot));newrot=to_euler.outputs[0]
            else:
                dm,dr,factor=engine.transform_offsets(g,obj,prefix,e,w,named(g,'_sf_clone_id','INT'))
                newcentre=g.vector('ADD',centre,dm);newrot=engine.compose_rotation(g,rotation,dr,e.rotation_space)
                local=g.vector('MULTIPLY',local,factor)
            newpos=g.vector('ADD',newcentre,rotated(g,local,newrot))
        # Capture outputs before replacing same-named attributes. Anonymous input
        # attributes keep all expressions pinned to the preceding layer's geometry.
        geometry=store(g,geometry,'_sf_center',newcentre);geometry=store(g,geometry,'_sf_rotation',newrot)
        setp=g.node('GeometryNodeSetPosition',f'Layer {i+1} · {e.layer_type}');g.feed(setp.inputs['Geometry'],geometry);g.feed(setp.inputs['Position'],newpos);geometry=setp.outputs[0]
        selected=g.math('LESS_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',g.scalar(obj,'sf.active_effect'),i)),.1)
        # Sum selection masks; only one active layer contributes.
        prev=named(g,'_studio_fields_influence','FLOAT') if i else 0
        geometry=store(g,geometry,'_studio_fields_influence',g.math('ADD',prev,g.math('MULTIPLY',w,selected)),'FLOAT')
    if colors and not(s.wire_placeholder and not s.source):
        from . import materials
        geometry=materials.apply(g,obj,geometry,colors,available)
    if s.wire_placeholder and not s.source:
        visible=g.node('GeometryNodeSwitch',input_type='GEOMETRY');g.feed(visible.inputs['Switch'],g.node('GeometryNodeIsViewport').outputs[0]);g.feed(visible.inputs['True'],geometry);geometry=visible.outputs[0]
    if s.preview:
        mat=g.node('GeometryNodeSetMaterial');g.feed(mat.inputs['Geometry'],geometry);mat.inputs['Material'].default_value=engine.preview_material()
        visible=g.node('GeometryNodeSwitch',input_type='GEOMETRY');g.feed(visible.inputs['Switch'],g.node('GeometryNodeIsViewport').outputs[0]);g.feed(visible.inputs['False'],geometry);g.feed(visible.inputs['True'],mat.outputs[0]);geometry=visible.outputs[0]
    out=g.node('NodeGroupOutput');g.feed(out.inputs[0],geometry)
    mod=next((m for m in obj.modifiers if m.type=='NODES' and (engine.is_ours(m) or (m.node_group in {tree,previous} and m.name.startswith(('Studio Fields · Grid','Studio Fields · Cloner'))))),None)
    if mod is None:mod=obj.modifiers.new('Studio Fields · Cloner','NODES')
    mod.node_group=tree;engine.tag_modifier(mod);s.needs_rebuild=False
    if s.wire_placeholder:obj.display_type='WIRE' if not s.source else 'TEXTURED';obj.color=(.12,.8,.3,1)
    if s.source and s.manage_source:
        from . import scene_tools
        scene_tools.organize(s.source,bpy.context.scene,bpy.context.view_layer)
    from . import maintenance
    maintenance.prune(tree);maintenance.cleanup(obj);tree.update_tag();obj.update_tag();return tree
