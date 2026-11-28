# SPDX-License-Identifier: GPL-3.0-or-later
"""DynaCurve: procedural curve generation/growth, safe Turtle grammar and mesh wrapping.
Original Blender implementation, not a Cinema 4D formula/solver port.
"""
import bpy,math,re
from mathutils import Vector,Quaternion
from . import engine

MAX_SYMBOLS=20000

def turtle(axiom,rules,iterations,step,angle):
    replacements={}
    for line in rules.splitlines():
        if not line.strip():continue
        if '=' not in line:raise ValueError('Rules use one symbol = replacement, one rule per line.')
        key,value=line.split('=',1);key=key.strip()
        if len(key)!=1 or not key.isalpha():raise ValueError('A rule key must be one letter.')
        replacements[key]=value.strip()
    code=axiom
    if len(code)>MAX_SYMBOLS:raise ValueError('Turtle input exceeds 20,000 symbols.')
    for _ in range(iterations):
        pieces=[];size=0
        for ch in code:
            part=replacements.get(ch,ch);size+=len(part)
            if size>MAX_SYMBOLS:raise ValueError('Turtle expansion exceeds 20,000 symbols. Reduce iterations.')
            pieces.append(part)
        code=''.join(pieces)
    pos=Vector((0,0,0));q=Quaternion();stack=[];paths=[];path=[pos.copy()];i=0;commands=0
    def finish():
        nonlocal path
        if len(path)>1:paths.append(path)
        path=[pos.copy()]
    while i<len(code):
        ch=code[i];i+=1
        if ch.isspace():continue
        value=None
        if i<len(code) and code[i]=='(':
            end=code.find(')',i+1)
            if end<0:raise ValueError('Unclosed Turtle parameter.')
            try:value=float(code[i+1:end])
            except ValueError:raise ValueError('Turtle parameters must be numbers, not code.')
            if not math.isfinite(value):raise ValueError('Turtle parameters must be finite.')
            i=end+1
        if ch in 'Ff':
            count=1 if value is None else int(value)
            if count<1 or count>4096 or (value is not None and count!=value):raise ValueError('F(n) / f(n): n must be an integer from 1 to 4096.')
            commands+=count
            if commands>MAX_SYMBOLS:raise ValueError('Turtle drawing exceeds 20,000 steps.')
            if ch=='f':finish()
            for _ in range(count):
                pos+=q@Vector((0,0,step))
                if ch=='F':path.append(pos.copy())
            if ch=='f':path=[pos.copy()]
        elif ch in '+-&^\\/|':
            a=math.radians(value) if value is not None else angle
            axis,sign={'+' :((0,1,0),1),'-':((0,1,0),-1),'&':((1,0,0),1),'^':((1,0,0),-1),'\\':((0,0,1),1),'/':((0,0,1),-1),'|':((0,1,0),1)}[ch]
            q=q@Quaternion(axis,math.pi if ch=='|' and value is None else a*sign)
        elif ch=='[':
            stack.append((pos.copy(),q.copy()))
            if len(stack)>256:raise ValueError('Turtle branch stack exceeds 256 levels.')
        elif ch==']':
            if not stack:raise ValueError('Unmatched ] in Turtle program.')
            finish();pos,q=stack.pop();path=[pos.copy()]
        elif ch.isalpha():pass # Undrawn L-system variables, e.g. X.
        else:raise ValueError('Unsupported Turtle symbol: '+ch)
    if stack:raise ValueError('Unclosed [ in Turtle program.')
    finish()
    if not paths:raise ValueError('No drawing. Use capital F to draw; lower-case f moves without drawing.')
    return paths

def seed(obj):
    s=obj.sf
    paths=turtle(s.dyna_axiom,s.dyna_rules,s.dyna_iterations,s.dyna_turtle_step,s.dyna_turtle_angle)
    helper=s.dyna_seed
    if helper is None or helper.get('sf_dyna_owner')!=obj:
        curve=bpy.data.curves.new('DynaCurve · managed Turtle seed','CURVE');curve.dimensions='3D'
        helper=bpy.data.objects.new('DynaCurve · Turtle seed (managed)',curve)
        (obj.users_collection[0] if obj.users_collection else bpy.context.collection).objects.link(helper)
        helper['sf_dyna_owner']=obj;helper.hide_render=True;helper.hide_set(True);s.dyna_seed=helper
    helper.data.splines.clear()
    for path in paths:
        spline=helper.data.splines.new('POLY');spline.points.add(len(path)-1)
        spline.points.foreach_set('co',[v for p in path for v in (*p,1)])
    helper.update_tag();return helper

def scalar(g,obj,key):return g.scalar(obj,'sf.dyna_'+key)
def vector(g,obj,key):return g.driven_vector(obj,'sf.dyna_'+key)
def equal(g,a,b):return g.math('LESS_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',a,b)),.1)
def fselect(g,condition,no,yes):
    n=g.node('GeometryNodeSwitch',input_type='FLOAT');g.feed(n.inputs[0],condition);g.feed(n.inputs['False'],no);g.feed(n.inputs['True'],yes);return n.outputs[0]
def lerp(g,a,b,t):return g.math('ADD',a,g.math('MULTIPLY',g.math('SUBTRACT',b,a),t))
def vlerp(g,a,b,t):return g.vector('ADD',a,g.vector('SCALE',g.vector('SUBTRACT',b,a),t))
def separate(g,v):
    n=g.node('ShaderNodeSeparateXYZ');g.feed(n.inputs[0],v);return [n.outputs[x] for x in 'XYZ']
def switch_vector(g,condition,no,yes):return engine.choose_vector(g,condition,no,yes)
def safe_unit(g,v,default):return switch_vector(g,g.math('LESS_THAN',g.vector('LENGTH',v),1e-6),g.vector('NORMALIZE',v),default)

def simple(g,obj):
    line=g.node('GeometryNodeCurvePrimitiveLine');line.inputs['End'].default_value=(0,0,1)
    res=g.node('GeometryNodeResampleCurve');g.feed(res.inputs['Curve'],line.outputs[0]);g.feed(res.inputs['Count'],scalar(g,obj,'safe_steps'))
    t=g.node('GeometryNodeSplineParameter').outputs['Factor']
    blend=scalar(g,obj,'blend')
    length=lerp(g,scalar(g,obj,'length'),scalar(g,obj,'length_b'),blend)
    bend=lerp(g,scalar(g,obj,'bend'),scalar(g,obj,'bend_b'),blend)
    curl=lerp(g,scalar(g,obj,'curl'),scalar(g,obj,'curl_b'),blend)
    twist=lerp(g,scalar(g,obj,'twist'),scalar(g,obj,'twist_b'),blend)
    safe=fselect(g,g.math('LESS_THAN',g.math('ABSOLUTE',bend),1e-5),bend,1.0)
    bt=g.math('MULTIPLY',bend,t)
    x=g.math('MULTIPLY',g.math('DIVIDE',length,safe),g.math('SUBTRACT',1,g.math('COSINE',bt)))
    z=g.math('MULTIPLY',g.math('DIVIDE',length,safe),g.math('SINE',bt))
    z=fselect(g,g.math('LESS_THAN',g.math('ABSOLUTE',bend),1e-5),z,g.math('MULTIPLY',length,t))
    ct=g.math('MULTIPLY',curl,t);amp=g.math('MULTIPLY',g.math('MULTIPLY',length,.15),t)
    x=g.math('ADD',x,g.math('MULTIPLY',amp,g.math('SINE',ct)))
    y=g.math('MULTIPLY',amp,g.math('SUBTRACT',1,g.math('COSINE',ct)))
    p=engine.combine(g,(x,y,z))
    heading=g.node('ShaderNodeVectorRotate','Bend direction',rotation_type='AXIS_ANGLE');heading.inputs['Axis'].default_value=(0,1,0);g.feed(heading.inputs['Vector'],p)
    g.feed(heading.inputs['Angle'],lerp(g,scalar(g,obj,'bend_direction'),scalar(g,obj,'bend_direction_b'),blend));p=heading.outputs[0]
    rotate=g.node('ShaderNodeVectorRotate',rotation_type='AXIS_ANGLE');rotate.inputs['Axis'].default_value=(0,0,1);g.feed(rotate.inputs['Vector'],p);g.feed(rotate.inputs['Angle'],g.math('MULTIPLY',twist,t))
    setp=g.node('GeometryNodeSetPosition');g.feed(setp.inputs['Geometry'],res.outputs[0]);g.feed(setp.inputs['Position'],rotate.outputs[0])
    roots=g.node('GeometryNodeMeshLine',mode='OFFSET');g.feed(roots.inputs['Count'],scalar(g,obj,'segments'));g.feed(roots.inputs['Offset'],vector(g,obj,'root_step'))
    index=g.node('GeometryNodeInputIndex').outputs[0]
    fraction=g.math('DIVIDE',index,g.math('MAXIMUM',scalar(g,obj,'segments'),1))
    strand_rotation=g.vector('SCALE',vector(g,obj,'spread'),fraction)
    rotation=g.vector('ADD',vector(g,obj,'rotation'),strand_rotation)
    radius=engine.combine(g,(scalar(g,obj,'spacing'),0,0))
    radial=g.node('ShaderNodeVectorRotate','Uniform root spacing',rotation_type='EULER_XYZ');g.feed(radial.inputs['Vector'],radius);g.feed(radial.inputs['Rotation'],strand_rotation)
    spaced=g.node('GeometryNodeSetPosition');g.feed(spaced.inputs['Geometry'],roots.outputs['Mesh']);g.feed(spaced.inputs['Offset'],radial.outputs[0])
    inst=g.node('GeometryNodeInstanceOnPoints');g.feed(inst.inputs['Points'],spaced.outputs[0]);g.feed(inst.inputs['Instance'],setp.outputs[0]);g.feed(inst.inputs['Rotation'],rotation)
    real=g.node('GeometryNodeRealizeInstances');g.feed(real.inputs[0],inst.outputs[0]);return real.outputs[0]

def source(g,obj):
    s=obj.sf
    if s.dyna_mode=='SIMPLE':return simple(g,obj)
    source=s.dyna_seed if s.dyna_mode=='TURTLE' else s.dyna_source
    if source is None:return simple(g,obj)
    info=g.node('GeometryNodeObjectInfo',transform_space='ORIGINAL' if s.dyna_mode=='TURTLE' else 'RELATIVE');info.inputs['Object'].default_value=source;info.inputs['As Instance'].default_value=False
    size=g.node('GeometryNodeAttributeDomainSize',component='CURVE');g.feed(size.inputs['Geometry'],info.outputs['Geometry'])
    budget=g.math('MAXIMUM',2,g.math('FLOOR',g.math('DIVIDE',100000,g.math('MAXIMUM',1,size.outputs['Spline Count']))))
    res=g.node('GeometryNodeResampleCurve');g.feed(res.inputs['Curve'],info.outputs['Geometry']);g.feed(res.inputs['Count'],g.math('MINIMUM',scalar(g,obj,'steps'),budget));return res.outputs[0]

def growth(g,obj,curves):
    # Capture an independent spline index, not the control-point index.
    cap=g.node('GeometryNodeCaptureAttribute',domain='CURVE');cap.capture_items.new('INT','Curve ID');g.feed(cap.inputs['Geometry'],curves);g.feed(cap.inputs['Curve ID'],g.node('GeometryNodeInputIndex').outputs[0]);curves=cap.outputs['Geometry']
    index=cap.outputs['Curve ID'];t=g.node('GeometryNodeSplineParameter').outputs['Factor']
    size=g.node('GeometryNodeAttributeDomainSize',component='CURVE');g.feed(size.inputs['Geometry'],curves)
    count=size.outputs['Spline Count']
    start=g.math('ADD',scalar(g,obj,'start'),scalar(g,obj,'offset'));end=g.math('ADD',scalar(g,obj,'end'),scalar(g,obj,'offset'))
    seq_start=g.math('SUBTRACT',g.math('MULTIPLY',start,count),index);seq_end=g.math('SUBTRACT',g.math('MULTIPLY',end,count),index)
    # Sequential mode clamps each spline: one finishes before the next starts.
    start=fselect(g,scalar(g,obj,'separate'),g.clamp(seq_start),start)
    end=fselect(g,scalar(g,obj,'separate'),g.clamp(seq_end),end)
    raw=lerp(g,start,end,t)
    raw=fselect(g,scalar(g,obj,'restrict'),raw,g.clamp(raw))
    sample=g.node('GeometryNodeSampleCurve',mode='FACTOR',data_type='FLOAT');sample.use_all_curves=False
    g.feed(sample.inputs['Curves'],curves);g.feed(sample.inputs['Curve Index'],index);g.feed(sample.inputs['Factor'],g.clamp(raw));g.feed(sample.inputs['Value'],g.node('GeometryNodeSplineLength').outputs['Length'])
    extension=g.vector('SCALE',sample.outputs['Tangent'],g.math('MULTIPLY',g.math('SUBTRACT',raw,g.clamp(raw)),sample.outputs['Value']))
    setp=g.node('GeometryNodeSetPosition');g.feed(setp.inputs['Geometry'],curves);g.feed(setp.inputs['Position'],g.vector('ADD',sample.outputs['Position'],extension))
    return setp.outputs[0]

def motion(g,obj,curves):
    pos=g.node('GeometryNodeInputPosition').outputs[0];t=g.node('GeometryNodeSplineParameter').outputs['Factor']
    influence=engine.blend_stack(g,obj,0,pos) if obj.sf.effects else 1.0
    pin=g.math('POWER',t,scalar(g,obj,'root_pin'));influence=g.math('MULTIPLY',influence,pin)
    noise=g.node('ShaderNodeTexNoise',noise_dimensions='4D');g.feed(noise.inputs['Vector'],pos);g.feed(noise.inputs['Scale'],scalar(g,obj,'noise_scale'))
    seconds=g.node('GeometryNodeInputSceneTime').outputs['Seconds']
    g.feed(noise.inputs['W'],g.math('ADD',scalar(g,obj,'phase'),g.math('MULTIPLY',seconds,scalar(g,obj,'speed'))))
    random=g.vector('SCALE',g.vector('SUBTRACT',noise.outputs['Color'],(.5,.5,.5)),g.math('MULTIPLY',scalar(g,obj,'noise'),2))
    displacement=g.vector('SCALE',g.vector('ADD',vector(g,obj,'wind'),random),influence)
    setp=g.node('GeometryNodeSetPosition');g.feed(setp.inputs['Geometry'],curves);g.feed(setp.inputs['Offset'],displacement)
    return setp.outputs[0]

def profile(g,obj,curves,curve):
    t=g.node('GeometryNodeSplineParameter').outputs['Factor'];g.feed(curve.inputs['Value'],t);curve.inputs['Factor'].default_value=1
    width=g.math('MULTIPLY',scalar(g,obj,'width'),g.math('MAXIMUM',curve.outputs[0],0))
    radius=g.node('GeometryNodeSetCurveRadius');g.feed(radius.inputs['Curve'],curves);g.feed(radius.inputs['Radius'],width)
    tilt=g.node('GeometryNodeSetCurveTilt');g.feed(tilt.inputs['Curve'],radius.outputs[0]);g.feed(tilt.inputs['Tilt'],g.math('MULTIPLY',scalar(g,obj,'roll'),t))
    return tilt.outputs[0],width

def wrap(g,obj,curves):
    s=obj.sf
    if s.dyna_mesh is None:return curves
    source=g.node('GeometryNodeObjectInfo',transform_space='ORIGINAL');source.inputs['Object'].default_value=s.dyna_mesh;source.inputs['As Instance'].default_value=False
    mesh=source.outputs['Geometry']
    save=g.node('GeometryNodeStoreNamedAttribute',data_type='FLOAT_VECTOR',domain='POINT');save.inputs['Name'].default_value='_sf_wrap_source';g.feed(save.inputs['Geometry'],mesh);g.feed(save.inputs['Value'],g.node('GeometryNodeInputPosition').outputs[0])
    points=g.node('GeometryNodeCurveToPoints',mode='COUNT');g.feed(points.inputs['Curve'],curves);points.inputs['Count'].default_value=1
    ids=g.node('GeometryNodeStoreNamedAttribute',data_type='INT',domain='POINT');ids.inputs['Name'].default_value='_sf_wrap_curve';g.feed(ids.inputs['Geometry'],points.outputs['Points']);g.feed(ids.inputs['Value'],g.node('GeometryNodeInputIndex').outputs[0])
    origin=g.node('GeometryNodeSetPosition');g.feed(origin.inputs['Geometry'],ids.outputs[0]);origin.inputs['Position'].default_value=(0,0,0)
    inst=g.node('GeometryNodeInstanceOnPoints');g.feed(inst.inputs['Points'],origin.outputs[0]);g.feed(inst.inputs['Instance'],save.outputs[0])
    real=g.node('GeometryNodeRealizeInstances');g.feed(real.inputs[0],inst.outputs[0])
    p=g.node('GeometryNodeInputNamedAttribute',data_type='FLOAT_VECTOR');p.inputs['Name'].default_value='_sf_wrap_source'
    ci=g.node('GeometryNodeInputNamedAttribute',data_type='INT');ci.inputs['Name'].default_value='_sf_wrap_curve'
    axis=scalar(g,obj,'wrap_axis_code');sign=fselect(g,g.math('GREATER_THAN',g.math('MODULO',axis,2),.5),1,-1)
    ax=g.math('FLOOR',g.math('DIVIDE',axis,2))
    xyz=separate(g,p.outputs['Attribute']);long=xyz[2]
    for i in (0,1):long=fselect(g,equal(g,ax,i),long,xyz[i])
    long=g.math('MULTIPLY',long,sign)
    bounds=g.node('GeometryNodeBoundBox');g.feed(bounds.inputs['Geometry'],mesh)
    low=separate(g,bounds.outputs['Min']);high=separate(g,bounds.outputs['Max'])
    lo=low[2];hi=high[2]
    for i in (0,1):lo=fselect(g,equal(g,ax,i),lo,low[i]);hi=fselect(g,equal(g,ax,i),hi,high[i])
    lo2=fselect(g,g.math('LESS_THAN',sign,0),lo,g.math('MULTIPLY',hi,-1))
    span=g.math('MAXIMUM',g.math('SUBTRACT',hi,lo),1e-6)
    sample=g.node('GeometryNodeSampleCurve',mode='FACTOR',data_type='FLOAT');sample.use_all_curves=False;g.feed(sample.inputs['Curves'],curves);g.feed(sample.inputs['Curve Index'],ci.outputs['Attribute']);g.feed(sample.inputs['Value'],g.node('GeometryNodeSplineLength').outputs['Length'])
    sample.inputs['Factor'].default_value=0
    length=g.math('MAXIMUM',sample.outputs['Value'],1e-6)
    denominator=fselect(g,scalar(g,obj,'fit'),length,span)
    factor=g.math('ADD',scalar(g,obj,'wrap_offset'),g.math('DIVIDE',g.math('SUBTRACT',long,lo2),denominator))
    at=g.node('GeometryNodeSampleCurve',mode='FACTOR');at.use_all_curves=False;g.feed(at.inputs['Curves'],curves);g.feed(at.inputs['Curve Index'],ci.outputs['Attribute']);g.feed(at.inputs['Factor'],g.clamp(factor))
    tangent=safe_unit(g,at.outputs['Tangent'],(0,0,1));normal=safe_unit(g,at.outputs['Normal'],(1,0,0));binormal=safe_unit(g,g.vector('CROSS_PRODUCT',tangent,normal),(0,1,0))
    transverse_a=xyz[0];transverse_b=xyz[1]
    transverse_a=fselect(g,equal(g,ax,0),transverse_a,xyz[1]);transverse_b=fselect(g,equal(g,ax,0),transverse_b,xyz[2])
    transverse_a=fselect(g,equal(g,ax,1),transverse_a,xyz[2]);transverse_b=fselect(g,equal(g,ax,1),transverse_b,xyz[0])
    offset=g.vector('ADD',g.vector('SCALE',normal,transverse_a),g.vector('SCALE',binormal,transverse_b))
    extra=g.vector('SCALE',tangent,g.math('MULTIPLY',g.math('SUBTRACT',factor,g.clamp(factor)),length))
    position=g.vector('ADD',at.outputs['Position'],g.vector('ADD',offset,extra))
    setp=g.node('GeometryNodeSetPosition');g.feed(setp.inputs['Geometry'],real.outputs[0]);g.feed(setp.inputs['Position'],position);return setp.outputs[0]

def build(obj):
    s=obj.sf
    if s.dyna_mode=='TURTLE':
        try:seed(obj) # Validate before touching the graph.
        except ValueError as exc:
            obj['sf_dyna_error']=str(exc);raise
    if 'sf_dyna_error' in obj:del obj['sf_dyna_error']
    tree=s.group;previous_tree=tree
    if tree is not None and tree.get('sf_owner')!=obj:tree=s.group=tree.copy()
    if tree is None:tree=s.group=engine.new_tree('DynaCurve · '+obj.name);tree.is_modifier=True
    tree['sf_owner']=obj;tree['sf_dyna_version']=8
    curve=tree.nodes.get('DYNA_WIDTH_PROFILE')
    if tree.animation_data:tree.animation_data_clear()
    for n in list(tree.nodes):
        if n!=curve:tree.nodes.remove(n)
    g=engine.Graph(tree)
    if curve is None:
        curve=g.node('ShaderNodeFloatCurve','Width along each curve');curve.name='DYNA_WIDTH_PROFILE';curve.mapping.initialize()
        curve.mapping.curves[0].points[0].location=(0,.15);curve.mapping.curves[0].points[-1].location=(1,.15);curve.mapping.curves[0].points.new(.5,1);curve.mapping.update()
    curves=source(g,obj);curves=growth(g,obj,curves);curves=motion(g,obj,curves);curves,width=profile(g,obj,curves,curve)
    output=curves
    if s.dyna_output in {'TUBE','RIBBON'}:
        if s.dyna_output=='TUBE':
            shape=g.node('GeometryNodeCurvePrimitiveCircle',mode='RADIUS');shape.inputs['Radius'].default_value=1;g.feed(shape.inputs['Resolution'],scalar(g,obj,'sides'))
        else:
            shape=g.node('GeometryNodeCurvePrimitiveLine');shape.inputs['Start'].default_value=(-1,0,0);shape.inputs['End'].default_value=(1,0,0)
        mesh=g.node('GeometryNodeCurveToMesh');g.feed(mesh.inputs['Curve'],curves);g.feed(mesh.inputs['Profile Curve'],shape.outputs[0]);mesh.inputs['Fill Caps'].default_value=True;g.feed(mesh.inputs['Scale'],width);output=mesh.outputs[0]
        if s.dyna_output=='TUBE':
            smooth=g.node('GeometryNodeSetShadeSmooth',domain='FACE');g.feed(smooth.inputs['Geometry'],output);smooth.inputs['Shade Smooth'].default_value=True;output=smooth.outputs[0]
    elif s.dyna_output in {'RAILS','BOTH'}:
        normal=g.node('GeometryNodeInputNormal').outputs[0];join=g.node('GeometryNodeJoinGeometry')
        for sign in (-1,1):
            shift=g.node('GeometryNodeSetPosition');g.feed(shift.inputs['Geometry'],curves);g.feed(shift.inputs['Offset'],g.vector('SCALE',normal,g.math('MULTIPLY',width,sign)));g.feed(join.inputs[0],shift.outputs[0])
        if s.dyna_output=='BOTH':g.feed(join.inputs[0],curves)
        output=join.outputs[0]
    elif s.dyna_output=='WRAP':
        # Keep source face smoothing and sharp-edge attributes; never force output shading.
        output=wrap(g,obj,curves)
    if s.dyna_material and s.dyna_output in {'TUBE','RIBBON'}:
        mat=g.node('GeometryNodeSetMaterial');g.feed(mat.inputs['Geometry'],output);mat.inputs['Material'].default_value=s.dyna_material;output=mat.outputs[0]
    out=g.node('NodeGroupOutput');g.feed(out.inputs[0],output)
    # Setting node_group can reset arbitrary modifier ID properties in Blender.
    # Identify our modifier by the owned group instead, and repair old duplicates.
    managed=[m for m in obj.modifiers if m.type=='NODES' and m.node_group in {tree,previous_tree} and m.node_group and m.node_group.get('sf_dyna_version')]
    mod=managed[0] if managed else obj.modifiers.new('Studio Fields · DynaCurve','NODES')
    for duplicate in managed[1:]:obj.modifiers.remove(duplicate)
    mod.node_group=tree;s.needs_rebuild=False
    from . import maintenance
    maintenance.prune(tree,keep={'DYNA_WIDTH_PROFILE'});maintenance.cleanup(obj)
    if s.dyna_output=='WRAP' and s.dyna_mesh and s.manage_source:
        from . import scene_tools
        scene_tools.organize(s.dyna_mesh,bpy.context.scene,bpy.context.view_layer)
    tree.update_tag();obj.update_tag();return tree

def make(context):
    curve=bpy.data.curves.new('DynaCurve Host','CURVE');curve.dimensions='3D';obj=bpy.data.objects.new('DynaCurve',curve);context.collection.objects.link(obj);obj.location=context.scene.cursor.location
    obj.sf.kind='DYNACURVE';obj.sf.manage_source=True;obj.sf.dyna_bend=0;obj.sf.dyna_output='CURVE';obj.sf.dyna_rotation=(0,math.pi/2,0);obj.sf.effects.add().name='Motion influence';build(obj);engine.activate(context,obj);return obj
