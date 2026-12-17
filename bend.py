# SPDX-License-Identifier: GPL-3.0-or-later
"""Original cylindrical mesh bend, with a separate controller and shared Fields."""
import math
import bpy
from mathutils import Matrix, Vector
from .engine import Graph, drive, new_tree, blend_stack, activate, presence


def targets(controller):
    """Objects this deformer is on; ones added by hand first, ones inherited from a parent last."""
    found=[(obj,mod) for obj in bpy.data.objects for mod in obj.modifiers
           if mod.type == 'NODES' and mod.node_group and mod.node_group.get('sf_bend_controller') == controller]
    found.sort(key=lambda p:bool(p[1].node_group.get('sf_inherited')))
    yield from found


def touch_controller(controller):
    for obj, mod in targets(controller):
        if mod.node_group:
            mod.node_group.update_tag()
        obj.update_tag()


def rebuild_controller(controller):
    ensure_cage(controller)
    for obj, mod in list(targets(controller)):
        build(obj, controller, mod)
    controller.sf.needs_rebuild=False


ROLLING={'CURL','CORNER','EDGE'}


def rolling(controller):
    """Curl, Curl Corner and Curl Edge roll the sheet up instead of bending all of it at once."""
    s=controller.sf
    return s.kind=='BEND' and s.paper_preset in ROLLING


def compose(g, xyz):
    n = g.node('ShaderNodeCombineXYZ')
    for socket, value in zip(n.inputs, xyz):
        g.feed(socket, value)
    return n.outputs[0]


def components(g, vector):
    n = g.node('ShaderNodeSeparateXYZ')
    g.feed(n.inputs[0], vector)
    return tuple(n.outputs[k] for k in ('X', 'Y', 'Z'))


def build(obj, controller, mod=None):
    if mod is None:
        mod = obj.modifiers.new('Studio Fields · '+controller.sf.kind.title(), 'NODES')
    tree = mod.node_group
    inherited=bool(tree.get('sf_inherited')) if tree is not None else False
    if tree is None or tree.get('sf_bend_owner') != obj:
        tree = new_tree('SF '+controller.sf.kind.title()+' · ' + obj.name)
        if inherited:tree['sf_inherited']=True
        tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.is_modifier = True
        mod.node_group = tree
    tree['sf_bend_owner'] = obj
    tree['sf_bend_controller'] = controller
    from . import updates; updates.invalidate(obj, controller)  # controller -> owners map
    tree['sf_bend_version'] = 7
    tree['sf_deformer_kind'] = controller.sf.kind
    if tree.animation_data:
        tree.animation_data_clear()
    tree.nodes.clear()
    g = Graph(tree)
    inp = g.node('NodeGroupInput')
    out = g.node('NodeGroupOutput')
    pos = g.node('GeometryNodeInputPosition').outputs['Position']
    info = g.node('GeometryNodeObjectInfo', 'Bend cage transform', transform_space='RELATIVE')
    info.inputs['Object'].default_value = controller
    offset = g.vector('SUBTRACT', pos, info.outputs['Location'])
    inv = g.node('ShaderNodeVectorRotate', rotation_type='EULER_XYZ', invert=True)
    g.feed(inv.inputs['Vector'], offset)
    g.feed(inv.inputs['Rotation'], info.outputs['Rotation'])
    local = g.vector('DIVIDE', inv.outputs['Vector'], info.outputs['Scale'])
    # Follow uses a captured WORLD rest frame, not the moving controller frame.
    # Geometry remains nondestructive: source data and object transforms are untouched.
    if controller.sf.bend_follow:
        rest=g.node('FunctionNodeCombineMatrix','Captured inverse rest frame')
        for socket,value in zip(rest.inputs,controller.sf.bend_rest_inverse):socket.default_value=value
        own=g.node('GeometryNodeObjectInfo','Target world transform only',transform_space='ORIGINAL')
        g.feed(own.inputs['Object'],g.node('GeometryNodeSelfObject').outputs[0])
        mult=g.node('FunctionNodeMatrixMultiply','Target local to rest controller')
        g.feed(mult.inputs[0],rest.outputs[0]);g.feed(mult.inputs[1],own.outputs['Transform'])
        point=g.node('FunctionNodeTransformPoint','Rest coordinates')
        g.feed(point.inputs['Vector'],pos);g.feed(point.inputs['Transform'],mult.outputs[0])
        values=list(components(g,point.outputs[0]));axis='XYZ'.index(controller.sf.bend_axis)
        ratio=g.math('DIVIDE',g.scalar(controller,'sf.bend_length'),g.scalar(controller,'sf.bend_rest_length',expression='max(v,0.001)'))
        values[axis]=g.math('MULTIPLY',values[axis],ratio)
        local=compose(g,values)
    xyz = components(g, local)
    order = {'Z': (0, 1, 2), 'X': (1, 2, 0), 'Y': (2, 0, 1)}[controller.sf.bend_axis]
    x0, y0, z0 = [xyz[i] for i in order]
    sign = g.math('SUBTRACT', 1.0, g.math('MULTIPLY', 2.0, g.scalar(controller,'sf.bend_reverse')))
    x0=g.math('MULTIPLY',x0,sign);z=g.math('MULTIPLY',z0,sign)
    direction=g.scalar(controller,'sf.bend_direction')
    cs=g.math('COSINE',direction);sn=g.math('SINE',direction)
    x=g.math('ADD',g.math('MULTIPLY',x0,cs),g.math('MULTIPLY',y0,sn))
    y=g.math('SUBTRACT',g.math('MULTIPLY',y0,cs),g.math('MULTIPLY',x0,sn))
    if controller.sf.kind=='TWIST':
        amount=g.scalar(controller,'sf.bend_angle')
        length=g.scalar(controller,'sf.bend_length',expression='max(v,0.0001)')
        mode=g.scalar(controller,'sf.bend_mode_code')
        limited=g.math('LESS_THAN',mode,1.5)
        bounded=g.math('MINIMUM',g.math('MAXIMUM',z,0.0),length)
        ez=g.math('ADD',g.math('MULTIPLY',bounded,limited),g.math('MULTIPLY',z,g.math('SUBTRACT',1.0,limited)))
        theta=g.math('MULTIPLY',amount,g.math('DIVIDE',ez,length))
        tc=g.math('COSINE',theta);ts=g.math('SINE',theta)
        nx=g.math('SUBTRACT',g.math('MULTIPLY',x0,tc),g.math('MULTIPLY',y0,ts))
        ny=g.math('ADD',g.math('MULTIPLY',x0,ts),g.math('MULTIPLY',y0,tc))
        result=[None]*3
        for i,value in zip(order,(g.math('MULTIPLY',nx,sign),ny,g.math('MULTIPLY',z,sign))):result[i]=value
        bent=compose(g,result)
        boxed=g.math('MULTIPLY',g.math('GREATER_THAN',mode,.5),limited)
        outside=g.math('MAXIMUM',g.math('LESS_THAN',z,0),g.math('GREATER_THAN',z,length))
        for value,prop in [(x0,'sf.bend_width'),(y0,'sf.bend_depth')]:
            outside=g.math('MAXIMUM',outside,g.math('GREATER_THAN',g.math('ABSOLUTE',value),g.math('MULTIPLY',g.scalar(controller,prop),.5)))
        choose=g.node('GeometryNodeSwitch','Twist within original cage',input_type='VECTOR')
        g.feed(choose.inputs['Switch'],g.math('MULTIPLY',boxed,outside))
        g.feed(choose.inputs['False'],bent);g.feed(choose.inputs['True'],local)
    elif controller.sf.kind in {'BULGE','TAPER','SHEAR'}:
        from . import profiles
        length=g.scalar(controller,'sf.bend_length',expression='max(v,0.0001)')
        mode=g.scalar(controller,'sf.bend_mode_code');limited=g.math('LESS_THAN',mode,1.5)
        coords=profiles.deform(g,controller.sf.kind,x0,y0,z,length,
            g.scalar(controller,'sf.deform_strength'),g.scalar(controller,'sf.deform_curvature'),
            g.scalar(controller,'sf.deform_fillet'),direction,limited)
        result=[None]*3
        for i,value in zip(order,(g.math('MULTIPLY',coords[0],sign),coords[1],g.math('MULTIPLY',coords[2],sign))):result[i]=value
        bent=compose(g,result)
        outside=g.math('MAXIMUM',g.math('LESS_THAN',z,0),g.math('GREATER_THAN',z,length))
        for value,prop in [(x0,'sf.bend_width'),(y0,'sf.bend_depth')]:
            outside=g.math('MAXIMUM',outside,g.math('GREATER_THAN',g.math('ABSOLUTE',value),g.math('MULTIPLY',g.scalar(controller,prop),.5)))
        boxed=g.math('MULTIPLY',g.math('GREATER_THAN',mode,.5),limited)
        choose=g.node('GeometryNodeSwitch','Original-box boundary',input_type='VECTOR')
        g.feed(choose.inputs['Switch'],g.math('MULTIPLY',boxed,outside))
        g.feed(choose.inputs['False'],bent);g.feed(choose.inputs['True'],local)
    else:
        angle = g.scalar(controller, 'sf.bend_angle')
        abs_angle = g.math('ABSOLUTE', angle)
        safe_angle = g.math('ADD', angle, g.math('MULTIPLY',
            g.math('LESS_THAN', abs_angle, 0.0001), 0.0001))
        length = g.scalar(controller, 'sf.bend_length', expression='max(v, 0.0001)')
        cage_length=length;offset=None
        if rolling(controller):
            # Paper rolls: a fixed-radius curl starts at the far end of the cage and travels
            # back as Amount grows. Everything not yet rolled stays exactly where it was.
            r=g.scalar(controller,'sf.paper_radius',expression='max(v,0.0001)')
            rolled=g.math('MAXIMUM',g.math('MINIMUM',g.math('MULTIPLY',r,abs_angle),cage_length),0.0001)
            offset=g.math('SUBTRACT',cage_length,rolled)
            angle=g.math('MULTIPLY',g.math('SIGN',angle),g.math('DIVIDE',rolled,r))
            abs_angle=g.math('ABSOLUTE',angle)
            safe_angle=g.math('ADD',angle,g.math('MULTIPLY',g.math('LESS_THAN',abs_angle,0.0001),0.0001))
            length=rolled;z_cage=z;z=g.math('SUBTRACT',z,offset)
        # Keep Length preserves neutral-axis arc length, not every outer/inner fibre.
        # Off uses chord-preserving stretch; limit amplification near full turns.
        half=g.math('MULTIPLY',abs_angle,0.5)
        denom=g.math('MAXIMUM',g.math('ABSOLUTE',g.math('SINE',half)),0.0001)
        stretch=g.math('MINIMUM',g.math('MAXIMUM',g.math('DIVIDE',half,denom),1.0),4.0)
        keep=1.0 if offset is not None else g.scalar(controller,'sf.bend_keep_length')
        stretch=g.math('ADD',keep,g.math('MULTIPLY',stretch,g.math('SUBTRACT',1.0,keep)))
        radius = g.math('DIVIDE',g.math('MULTIPLY',length,stretch),safe_angle)
        mode=g.scalar(controller,'sf.bend_mode_code')
        limited=g.math('LESS_THAN',mode,1.5)
        boxed=g.math('MULTIPLY',g.math('GREATER_THAN',mode,0.5),limited)
        limited_z = g.math('MINIMUM', g.math('MAXIMUM', z, 0.0), length)
        eval_z = g.math('ADD', g.math('MULTIPLY', limited_z, limited),
                       g.math('MULTIPLY', z, g.math('SUBTRACT', 1.0, limited)))
        theta = g.math('DIVIDE', g.math('MULTIPLY', angle, eval_z), length)
        # Roll Tightness: the radius shrinks along the bend, so turns nest like a scroll.
        frac=g.math('MINIMUM',g.math('MAXIMUM',g.math('DIVIDE',eval_z,length),0.0),1.0)
        rr=g.math('MULTIPLY',radius,g.math('SUBTRACT',1.0,g.math('MULTIPLY',g.scalar(controller,'sf.bend_roll'),frac)))
        radial = g.math('SUBTRACT', rr, x)
        nx = g.math('SUBTRACT', radius, g.math('MULTIPLY', radial, g.math('COSINE', theta)))
        nz = g.math('MULTIPLY', radial, g.math('SINE', theta))
        above = g.math('MULTIPLY', g.math('MAXIMUM', g.math('SUBTRACT', z, length), 0.0), limited)
        if controller.sf.kind=='BEND' and controller.sf.paper_preset=='PAGE':
            # A turning page flexes: past the spine band it curves back, most at 90°, flat again at 0° and 180°.
            lag=g.math('MULTIPLY',g.math('MULTIPLY',g.scalar(controller,'sf.paper_flex'),math.pi/3),g.math('ABSOLUTE',g.math('SINE',angle)))
            kappa=g.math('DIVIDE',g.math('MULTIPLY',g.math('MULTIPLY',g.math('SIGN',angle),-1.0),lag),g.scalar(controller,'sf.paper_page',expression='max(v,0.001)'))
            kappa=g.math('ADD',kappa,g.math('MULTIPLY',g.math('LESS_THAN',g.math('ABSOLUTE',kappa),1e-4),1e-4))
            end=g.math('ADD',angle,g.math('MULTIPLY',kappa,above))
            nx = g.math('ADD', nx, g.math('DIVIDE',g.math('SUBTRACT',g.math('COSINE',angle),g.math('COSINE',end)),kappa))
            nz = g.math('ADD', nz, g.math('DIVIDE',g.math('SUBTRACT',g.math('SINE',end),g.math('SINE',angle)),kappa))
        else:
            nx = g.math('ADD', nx, g.math('MULTIPLY', above, g.math('SINE', angle)))
            nz = g.math('ADD', nz, g.math('MULTIPLY', above, g.math('COSINE', angle)))
        # Rotate cross-section back; box inclusion is tested in the ORIGINAL cage.
        rx=g.math('MULTIPLY',g.math('SUBTRACT',g.math('MULTIPLY',nx,cs),g.math('MULTIPLY',y,sn)),sign)
        ry=g.math('ADD',g.math('MULTIPLY',nx,sn),g.math('MULTIPLY',y,cs))
        if offset is not None:nz=g.math('ADD',nz,offset)
        rz=g.math('MULTIPLY',nz,sign)
        result = [None] * 3
        for i, value in zip(order, (rx, ry, rz)):result[i] = value
        bent = compose(g, result)
        halfwidth=g.math('MULTIPLY',g.scalar(controller,'sf.bend_width'),0.5)
        halfdepth=g.math('MULTIPLY',g.scalar(controller,'sf.bend_depth'),0.5)
        outside=g.math('MAXIMUM',g.math('GREATER_THAN',g.math('ABSOLUTE',x0),halfwidth),
                       g.math('GREATER_THAN',g.math('ABSOLUTE',y0),halfdepth))
        outside=g.math('MAXIMUM',outside,g.math('GREATER_THAN',z,length) if offset is None else g.math('GREATER_THAN',z_cage,cage_length))
        skip=g.math('MAXIMUM',g.math('LESS_THAN',abs_angle,0.0001),
                   g.math('MULTIPLY',limited,g.math('LESS_THAN',z,0.0)))
        skip=g.math('MAXIMUM',skip,g.math('MULTIPLY',boxed,outside))
        choose = g.node('GeometryNodeSwitch', 'Zero / below cage / outside original box', input_type='VECTOR')
        g.feed(choose.inputs['Switch'], skip)
        g.feed(choose.inputs['False'], bent)
        g.feed(choose.inputs['True'], local)
    scaled = g.vector('MULTIPLY', choose.outputs[0], info.outputs['Scale'])
    rotate = g.node('ShaderNodeVectorRotate', rotation_type='EULER_XYZ')
    g.feed(rotate.inputs['Vector'], scaled)
    g.feed(rotate.inputs['Rotation'], info.outputs['Rotation'])
    deformed = g.vector('ADD', rotate.outputs[0], info.outputs['Location'])
    if controller.sf.bend_follow:
        followed=g.node('FunctionNodeTransformPoint','Follow controller including scale')
        g.feed(followed.inputs['Vector'],choose.outputs[0]);g.feed(followed.inputs['Transform'],info.outputs['Transform'])
        deformed=followed.outputs[0]
    mask = blend_stack(g, controller, 0, pos) if controller.sf.effects else 0.0
    displacement = g.vector('SCALE', g.vector('SUBTRACT', deformed, pos), mask)
    realize = g.node('GeometryNodeRealizeInstances', 'Deform mesh geometry, not rigid clones')
    g.feed(realize.inputs['Geometry'], inp.outputs['Geometry'])
    setpos = g.node('GeometryNodeSetPosition')
    g.feed(setpos.inputs['Geometry'], realize.outputs['Geometry'])
    g.feed(setpos.inputs['Offset'], displacement)
    live=g.node('GeometryNodeSwitch','Deleted display restores input geometry',input_type='GEOMETRY')
    gate_index=next((i for i,gate in enumerate(obj.sf.controller_gates) if gate.controller==controller),None)
    if gate_index is None:
        gate_index=len(obj.sf.controller_gates);obj.sf.controller_gates.add().controller=controller
    live_mask=g.math('MULTIPLY',presence(g,controller,info),g.scalar(obj,f'sf.controller_gates[{gate_index}].alive'))
    g.feed(live.inputs['Switch'],live_mask)
    g.feed(live.inputs['False'],inp.outputs['Geometry']);g.feed(live.inputs['True'],setpos.outputs['Geometry'])
    g.feed(out.inputs['Geometry'],live.outputs[0])
    from . import maintenance
    maintenance.prune(tree);maintenance.cleanup(obj)
    tree.update_tag()
    obj.update_tag()
    return mod


def capture_rest(controller):
    bpy.context.view_layer.update()
    if abs(controller.matrix_world.determinant())<1e-10:
        raise ValueError('Controller scale must be nonzero before binding.')
    inverse=controller.matrix_world.inverted()
    controller.sf.bend_rest_inverse=tuple(inverse[row][col] for col in range(4) for row in range(4))
    controller.sf.bend_rest_length=controller.sf.bend_length


FIT_GUARD=False


def fit(controller, target=None, all_targets=False, sheet=False):
    """Fit the cage, guarding against re-entrant fits from axis callbacks.

    With Alignment = Cage orientation (bend_auto) the controller is hand-placed:
    only the cage dimensions update; its matrix is never written. axis_pending is
    always consumed here, so a stale flag can never re-fit a placed controller."""
    global FIT_GUARD
    FIT_GUARD=True
    try:
        _fit_inner(controller, target=target, all_targets=all_targets, sheet=sheet)
    finally:
        FIT_GUARD=False
        try:controller.sf.axis_pending=False
        except (AttributeError,ReferenceError):pass


def _fit_inner(controller, target=None, all_targets=False, sheet=False):
    """Fit evaluated modifier INPUT vertices, not an already deformed output."""
    pairs=list(targets(controller))
    if not pairs and target is None:return
    primary=target or pairs[0][0]
    sources=list(dict.fromkeys(o for o,_ in pairs)) if all_targets else [primary]
    if controller.sf.bend_auto:
        basis=controller.matrix_world.copy()  # hand-placed cage: measure in its full frame, never rewrite it
    else:basis=primary.matrix_world.copy()
    inverse=basis.inverted_safe();corners=[]
    for obj in sources:
        own=[m for o,m in pairs if o==obj]
        start=min((list(obj.modifiers).index(m) for m in own),default=len(obj.modifiers))
        disabled=[(m,m.show_viewport) for m in list(obj.modifiers)[start:]]
        try:
            for mod,_ in disabled:mod.show_viewport=False
            bpy.context.view_layer.update()
            ev=obj.evaluated_get(bpy.context.evaluated_depsgraph_get());me=ev.to_mesh()
            local=[v.co.copy() for v in me.vertices] if me and me.vertices else [Vector(p) for p in ev.bound_box]
            ev.to_mesh_clear();transform=inverse@obj.matrix_world
            corners.extend(transform@p for p in local)
        finally:
            for mod,flag in disabled:mod.show_viewport=flag
    if not corners:return
    lower=Vector(tuple(min(p[i] for p in corners) for i in range(3)));upper=Vector(tuple(max(p[i] for p in corners) for i in range(3)))
    dims0=upper-lower;resheet=False
    if sheet and controller.sf.kind=='BEND':
        # A flat object (paper, card, banner): bend along its longest side, toward its face.
        thin=min(range(3),key=lambda i:dims0[i])
        if dims0[thin]<0.05*max(dims0):
            along=max((i for i in range(3) if i!=thin),key=lambda i:dims0[i])
            controller.sf.bend_axis='XYZ'[along];resheet=True
            order={'Z':(0,1,2),'X':(1,2,0),'Y':(2,0,1)}['XYZ'[along]]
            controller.sf.bend_direction=0.0 if order[0]==thin else math.pi/2
    axis='XYZ'.index(controller.sf.bend_axis);centre=(lower+upper)*.5
    centre[axis]=upper[axis] if controller.sf.bend_reverse else lower[axis]
    if not controller.sf.bend_auto:controller.matrix_world=basis@Matrix.Translation(centre)
    dims=upper-lower
    floor=max(dims[axis],.001)*0.1 if resheet else .001  # a flat sheet still gets a visible, grabbable cage
    controller.sf.bend_length=max(dims[axis],.001);controller.sf.bend_width=max(dims[(axis+1)%3],floor);controller.sf.bend_depth=max(dims[(axis+2)%3],floor)
    if resheet:
        for obj,mod in list(targets(controller)):build(obj,controller,mod)
    if controller.sf.bend_follow:
        capture_rest(controller)
        for obj,mod in list(targets(controller)):build(obj,controller,mod)
    ensure_cage(controller);touch_controller(controller)


def deform_point(settings, point):
    """Pure-Python guide/reference math matching the Geometry Nodes deformation."""
    order={'Z':(0,1,2),'X':(1,2,0),'Y':(2,0,1)}[settings.bend_axis]
    x0,y0,z0=[point[i] for i in order]
    sign=-1.0 if settings.bend_reverse else 1.0
    x0*=sign;z=z0*sign
    angle=settings.bend_angle;length=max(settings.bend_length,0.0001)
    mode=settings.bend_mode
    if settings.kind in {'BULGE','TAPER','SHEAR'}:
        if mode=='WITHIN_BOX' and (z<0 or z>length or abs(x0)>settings.bend_width/2+1e-9 or abs(y0)>settings.bend_depth/2+1e-9):return tuple(point)
        from . import profiles
        coords=profiles.deform(profiles.Numeric(),settings.kind,x0,y0,z,length,settings.deform_strength,settings.deform_curvature,float(settings.deform_fillet),settings.bend_direction,float(mode!='UNLIMITED'))
        result=[0.0]*3
        for i,v in zip(order,(coords[0]*sign,coords[1],coords[2]*sign)):result[i]=v
        return tuple(result)
    offset=0.0;z_cage=z;cage_length=length
    if settings.kind=='BEND' and settings.paper_preset in ROLLING:
        r=max(settings.paper_radius,0.0001)
        rolled=max(min(r*abs(angle),length),0.0001);offset=length-rolled
        angle=math.copysign(rolled/r,angle) if abs(angle)>=0.0001 else 0.0
        length=rolled;z=z-offset
    if abs(angle)<0.0001:return tuple(point)
    if mode!='UNLIMITED' and z<0:return tuple(point)
    if mode=='WITHIN_BOX' and (z_cage>cage_length or abs(x0)>settings.bend_width/2+1e-9 or abs(y0)>settings.bend_depth/2+1e-9):
        return tuple(point)
    if settings.kind=='TWIST':
        ez=z if mode=='UNLIMITED' else min(max(z,0.0),length)
        theta=angle*ez/length;cs=math.cos(theta);sn=math.sin(theta)
        result=[0.0]*3
        for i,v in zip(order,((x0*cs-y0*sn)*sign,x0*sn+y0*cs,z*sign)):result[i]=v
        return tuple(result)
    cs=math.cos(settings.bend_direction);sn=math.sin(settings.bend_direction)
    x=x0*cs+y0*sn;y=y0*cs-x0*sn
    half=abs(angle)*.5
    stretch=1.0 if (settings.bend_keep_length or offset) else min(4.0,max(1.0,half/max(abs(math.sin(half)),.0001)))
    radius=length*stretch/angle
    ez=z if mode=='UNLIMITED' else min(max(z,0.0),length)
    theta=angle*ez/length
    rr=radius*(1.0-settings.bend_roll*min(max(ez/length,0.0),1.0))
    nx=radius-(rr-x)*math.cos(theta);nz=(rr-x)*math.sin(theta)
    if mode!='UNLIMITED':
        above=max(z-length,0.0)
        if settings.kind=='BEND' and settings.paper_preset=='PAGE':
            lag=settings.paper_flex*math.pi/3*abs(math.sin(angle))
            kappa=-math.copysign(1.0,angle)*lag/max(settings.paper_page,.001)
            if abs(kappa)<1e-4:kappa+=1e-4
            end=angle+kappa*above
            nx+=(math.cos(angle)-math.cos(end))/kappa;nz+=(math.sin(end)-math.sin(angle))/kappa
        else:nx+=above*math.sin(angle);nz+=above*math.cos(angle)
    nz+=offset
    result=[0.0]*3
    for i,v in zip(order,((nx*cs-y*sn)*sign,nx*sn+y*cs,nz*sign)):result[i]=v
    return tuple(result)


def _world_points(controller,primary):
    """World positions of the target's undeformed vertices (this deformer and later ones off)."""
    own=[m for o,m in targets(controller) if o==primary]
    start=min((list(primary.modifiers).index(m) for m in own),default=len(primary.modifiers))
    disabled=[(m,m.show_viewport) for m in list(primary.modifiers)[start:]]
    try:
        for mod,_ in disabled:mod.show_viewport=False
        bpy.context.view_layer.update()
        ev=primary.evaluated_get(bpy.context.evaluated_depsgraph_get());me=ev.to_mesh()
        local=[v.co.copy() for v in me.vertices] if me and me.vertices else [Vector(p) for p in ev.bound_box]
        ev.to_mesh_clear()
    finally:
        for mod,flag in disabled:mod.show_viewport=flag
    return [primary.matrix_world@p for p in local]


# preset: (reach, roll tightness, amount)
PAPER_DEFAULTS={'CURL':(1.0,0.6,math.radians(540)),'CORNER':(0.35,0.4,math.radians(200)),'EDGE':(0.3,0.4,math.radians(200)),'PAGE':(0.3,0.0,math.radians(120))}


def place_paper(controller):
    """Put the Bend where a paper preset needs it, measured on the sheet in world space."""
    s=controller.sf
    pairs=list(targets(controller))
    if not pairs or s.paper_preset=='NONE':return
    primary=pairs[0][0]
    pts=_world_points(controller,primary)
    if not pts:return
    rot=primary.matrix_world.to_3x3().normalized()
    axes=[(rot@Vector(v)).normalized() for v in ((1,0,0),(0,1,0),(0,0,1))]
    lo=[min(p.dot(a) for p in pts) for a in axes];hi=[max(p.dot(a) for p in pts) for a in axes]
    dims=[h-l for l,h in zip(lo,hi)]
    t=min(range(3),key=lambda i:dims[i]);a,b=[i for i in range(3) if i!=t]
    n=axes[t];U=axes[a];V=axes[b]
    def P(u,v):  # a point on the sheet from fractions 0..1 along its two sides
        return n*((lo[t]+hi[t])*.5)+U*(lo[a]+u*dims[a])+V*(lo[b]+v*dims[b])
    reach=s.paper_reach;preset=s.paper_preset
    if preset=='CORNER':
        cu,cv={'TR':(1,1),'TL':(0,1),'BR':(1,0),'BL':(0,0)}[s.paper_corner]
        corner=P(cu,cv);d=P(.5,.5)-corner;D=d.length*2;d.normalize()
        start=corner+d*(D*reach);towards=-d;length=D*reach;side=D
    else:
        mid,inward,extent,across={'LEFT':(P(0,.5),U,dims[a],dims[b]),'RIGHT':(P(1,.5),-U,dims[a],dims[b]),
                                  'BOTTOM':(P(.5,0),V,dims[b],dims[a]),'TOP':(P(.5,1),-V,dims[b],dims[a])}[s.paper_edge]
        if preset=='PAGE':
            start=mid;towards=inward;length=extent*reach  # bends at the spine; the rest swings over
            s.paper_page=max(extent-length,.001)
        else:
            start=mid+inward*(extent*reach);towards=-inward;length=extent*reach
        side=across
    # Controller frame: Z runs along the curl, X is the sheet's face (the bend goes toward +X).
    X=n.copy();Z=towards.normalized();Y=Z.cross(X).normalized();X=Y.cross(Z).normalized()
    m=Matrix((X,Y,Z)).transposed().to_4x4();m.translation=start
    controller.matrix_world=m
    s.bend_auto=True
    s.bend_axis='Z';s.bend_reverse=False;s.bend_direction=0.0;s.bend_mode='LIMITED';s.bend_keep_length=True
    s.bend_length=max(length,.001);s.bend_width=max(dims[t],length*.1);s.bend_depth=max(side,.001)
    if preset in ROLLING:
        full=PAPER_DEFAULTS[preset][2]
        s.paper_radius=max(s.bend_length/full,.001)  # the default Amount rolls up exactly the Reach band
    for obj,mod in pairs:build(obj,controller,mod)
    if s.bend_follow:capture_rest(controller)
    s.axis_pending=False;s.needs_rebuild=False
    ensure_cage(controller);touch_controller(controller)


class SF_OT_bend_paper(bpy.types.Operator):
    bl_idname='studio_fields.bend_paper';bl_label='Paper Preset'
    bl_description='Set this Bend up for paper. Every control stays editable afterwards'
    bl_options={'REGISTER','UNDO'}
    preset:bpy.props.EnumProperty(items=[('CURL','Curl','Roll the whole sheet up from one edge, like a scroll'),
        ('CORNER','Curl Corner','Lift and roll one corner'),('EDGE','Curl Edge','Lift and roll one whole side'),
        ('PAGE','Page Turn','Bend at the spine and swing the sheet over, like a book page. Animate Amount')])
    def execute(self,context):
        from .ui import editor_object
        c=editor_object(context)
        if c is None or c.sf.kind!='BEND':return {'CANCELLED'}
        pairs=list(targets(c))
        if not pairs:self.report({'WARNING'},'Attach a sheet first');return {'CANCELLED'}
        s=c.sf
        if s.paper_preset==self.preset:
            # Clicking the active preset again turns paper off: back to an ordinary Bend fitted to the sheet.
            s.paper_preset='NONE';s.bend_roll=0.0;s.bend_auto=False;s.bend_angle=math.radians(45)
            fit(c,pairs[0][0],sheet=True)
            for obj,mod in pairs:build(obj,c,mod)
            s.axis_pending=False;s.needs_rebuild=False
            self.report({'INFO'},'Paper off. This is a normal Bend again')
            return {'FINISHED'}
        s['paper_last']=self.preset
        reach,roll,angle=PAPER_DEFAULTS[self.preset]
        s.paper_preset=self.preset
        s['paper_reach']=reach  # stored directly so the preset places once
        if self.preset=='PAGE' and s.paper_edge in {'RIGHT','TOP'}:s['paper_edge']=0  # spine on the left
        s.bend_roll=roll;s.bend_angle=angle
        place_paper(c)
        return {'FINISHED'}


class SF_OT_paper_toggle(bpy.types.Operator):
    bl_idname='studio_fields.paper_toggle';bl_label='Paper'
    bl_description='Turn paper on (last preset used, Curl the first time) or off (back to an ordinary Bend)'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        from .ui import editor_object
        c=editor_object(context)
        if c is None or c.sf.kind!='BEND':return {'CANCELLED'}
        s=c.sf
        preset=s.paper_preset if s.paper_preset!='NONE' else (s.get('paper_last') or 'CURL')
        return bpy.ops.studio_fields.bend_paper(preset=preset)


def ensure_cage(controller):
    from . import displays
    return displays.cage(controller)


def make(context, obj, axis='Z', kind='BEND'):
    name='SF '+kind.title()
    mesh=bpy.data.meshes.new(name+' Display')
    controller = bpy.data.objects.new(name+' Controller', mesh)
    context.collection.objects.link(controller)
    controller.sf.kind = kind
    controller.sf.deform_curvature=1.0 if kind=='BULGE' else 0.0
    controller.sf.bend_axis = axis
    controller.sf.effects.add().name = kind.title()+' influence'
    controller.display_type = 'WIRE'
    controller.hide_render=True
    controller.hide_select=False
    controller.empty_display_size = 0.5
    controller.show_in_front = True
    ensure_cage(controller)
    build(obj, controller)
    fit(controller, obj, sheet=True)
    controller.sf.needs_rebuild=False
    controller.sf.axis_pending=False
    return controller



def cage_segments(settings):
    """Original and deformed guide edges, canonical axis mapping shared with build."""
    from .guides import box_segments
    order={'Z':(0,1,2),'X':(1,2,0),'Y':(2,0,1)}[settings.bend_axis]
    original=[];curved=[]
    def map_point(p,bend_point):
        sign=-1.0 if settings.bend_reverse else 1.0
        values=(p[0]*settings.bend_width/2,p[1]*settings.bend_depth/2,(p[2]+1)*settings.bend_length/2)
        result=[0.0]*3
        for i,v in zip(order,(values[0]*sign,values[1],values[2]*sign)):result[i]=v
        return deform_point(settings,result) if bend_point else tuple(result)
    for a,b in box_segments():
        original.append((map_point(a,False),map_point(b,False)))
        subdivisions=min(256,max(32,int(abs(settings.bend_angle)*12))) if a[2]!=b[2] else 1
        for i in range(subdivisions):
            p=tuple(a[k]+(b[k]-a[k])*i/subdivisions for k in range(3))
            q=tuple(a[k]+(b[k]-a[k])*(i+1)/subdivisions for k in range(3))
            curved.append((map_point(p,True),map_point(q,True)))
    return original,curved


class SF_OT_bend_remove(bpy.types.Operator):
    bl_idname='studio_fields.remove_bend'
    bl_label='Remove Bend · Keep Mesh'
    bl_description='Remove this controller and its managed Bend modifiers; keep target meshes unchanged'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,context):
        from .ui import editor_object
        obj=editor_object(context)
        return obj is not None and obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'}
    def execute(self,context):
        from .ui import editor_object
        controller=editor_object(context)
        pairs=list(targets(controller))
        for obj,mod in pairs:obj.modifiers.remove(mod)
        for helper in list(bpy.data.objects):
            if helper.get('sf_cage_owner')==controller:
                mesh=helper.data;bpy.data.objects.remove(helper,do_unlink=True)
                if mesh and mesh.users==0:bpy.data.meshes.remove(mesh)
        mesh=controller.data
        bpy.data.objects.remove(controller,do_unlink=True)
        if mesh and mesh.users==0:bpy.data.meshes.remove(mesh)
        if pairs:activate(context,pairs[0][0])
        return {'FINISHED'}

class SF_OT_bend_add(bpy.types.Operator):
    bl_idname = 'studio_fields.add_bend'
    bl_label = 'Add Deformer to Selected Mesh'
    bl_description = 'Create a controller fitted along mesh local Z; no topology is added automatically'
    bl_options = {'REGISTER', 'UNDO'}

    kind:bpy.props.EnumProperty(items=[('BEND','Bend',''),('TWIST','Twist',''),('BULGE','Bulge',''),('TAPER','Taper',''),('SHEAR','Shear','')],default='BEND')
    in_stack:bpy.props.BoolProperty(name='Stay on Mesh',description='Added from Add Modifier: keep the mesh selected and make the new step the active modifier',default=False,options={'SKIP_SAVE','HIDDEN'})
    target_name:bpy.props.StringProperty(name='Target',description='Mesh to deform, by name. It may be hidden, such as a cloner source. Empty: the active mesh, or the active cloner\'s source',options={'SKIP_SAVE'})

    @staticmethod
    def _ok(obj):
        return obj is not None and obj.type == 'MESH' and obj.is_editable and obj.sf.kind not in {'FIELD','BEND','TWIST','BULGE','TAPER','SHEAR'} and 'sf_cage_owner' not in obj

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':return False
        obj=context.object
        if cls._ok(obj):return True
        # A cloner deforms its (usually hidden) source: no need to restore the source first.
        return obj is not None and obj.sf.kind=='CLONER' and cls._ok(obj.sf.source)

    def execute(self, context):
        if self.target_name:
            target=bpy.data.objects.get(self.target_name)
        else:
            target=context.object
            if target is not None and target.sf.kind=='CLONER':target=target.sf.source
        if not self._ok(target):
            self.report({'ERROR'},'Choose a mesh to deform');return {'CANCELLED'}
        controller = make(context, target,kind=self.kind)
        if self.in_stack and target.visible_get():
            # Like any modifier: it lands at the bottom of the stack, the mesh stays selected,
            # and the new step is active so the Studio Fields panel shows its controls.
            activate(context, target)
            mod=next((m for o,m in targets(controller) if o==target),None)
            if mod is not None:target.modifiers.active=mod
            self.report({'INFO'},self.kind.title()+' added at the bottom of the stack. Its controls are in the Studio Fields panel above')
        else:
            activate(context, controller)
            self.report({'INFO'},self.kind.title()+' added. Controls: N > Studio Fields or Modifier Properties')
        return {'FINISHED'}


class SF_OT_bend_fit(bpy.types.Operator):
    bl_idname = 'studio_fields.fit_bend'
    bl_label = 'Fit Cage to Target'
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        from .ui import editor_object
        obj=editor_object(context)
        return obj is not None and obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'}

    def execute(self, context):
        from . import displays
        from .ui import editor_object
        ctrl=displays.native(editor_object(context))
        activate(context,ctrl)
        fit(ctrl)
        rebuild_controller(ctrl)
        context.object.sf.axis_pending=False
        context.object.sf.needs_rebuild=False
        return {'FINISHED'}


class SF_OT_bend_demo(bpy.types.Operator):
    bl_idname = 'studio_fields.bend_demo'
    bl_label = 'Create Deformer Demo'
    kind:bpy.props.EnumProperty(items=[('BEND','Bend',''),('TWIST','Twist',''),('BULGE','Bulge',''),('TAPER','Taper',''),('SHEAR','Shear','')],default='BEND')
    bl_options = {'UNDO'}

    def execute(self, context):
        # Quad strip with 40 vertical segments: smooth bend without modifying an existing mesh.
        verts, faces = [], []
        for i in range(41):
            for x, y in [(-.35, -.35), (.35, -.35), (.35, .35), (-.35, .35)]:
                verts.append((x, y, 6.0*i/40))
        faces.append((3, 2, 1, 0))
        for i in range(40):
            for j in range(4):
                a=i*4+j; b=i*4+(j+1)%4
                faces.append((a,b,b+4,a+4))
        faces.append((160,161,162,163))
        mesh=bpy.data.meshes.new('SF '+self.kind.title()+' Demo · segmented mesh');mesh.from_pydata(verts,[],faces);mesh.update()
        obj=bpy.data.objects.new('SF '+self.kind.title()+' Demo',mesh);context.collection.objects.link(obj)
        obj.location=context.scene.cursor.location
        controller=make(context,obj,kind=self.kind)
        controller.sf.bend_angle=math.radians(180 if self.kind=='TWIST' else 90)
        controller.sf.deform_strength=.65
        activate(context,controller)
        return {'FINISHED'}



class SF_OT_attach_bend(bpy.types.Operator):
    bl_idname='studio_fields.attach_bend'
    bl_label='Attach Selected Meshes to Bend'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,context):
        from .ui import editor_object
        obj=editor_object(context)
        return obj is not None and obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'} and context.mode=='OBJECT'
    def execute(self,context):
        from .ui import editor_object
        ctrl=editor_object(context)
        existing={o.name for o,m in targets(ctrl)}
        meshes=[o for o in context.selected_objects if o.type=='MESH' and o.is_editable and o.name not in existing and o.sf.kind not in {'FIELD','BEND','TWIST','BULGE','TAPER','SHEAR'} and 'sf_cage_owner' not in o]
        if not meshes:
            self.report({'WARNING'},'Select mesh targets too, keeping the deformer controller active')
            return {'CANCELLED'}
        for obj in meshes:build(obj,ctrl)
        self.report({'INFO'},f'Attached {len(meshes)} mesh targets; cage placement kept')
        return {'FINISHED'}


class SF_OT_detach_bend(bpy.types.Operator):
    bl_idname='studio_fields.detach_bend'
    bl_label='Detach Bend Target · Keep Mesh'
    bl_options={'UNDO'}
    target_name:bpy.props.StringProperty()
    controller_name:bpy.props.StringProperty()
    def execute(self,context):
        obj=bpy.data.objects.get(self.target_name);ctrl=bpy.data.objects.get(self.controller_name)
        if not obj or not ctrl:return {'CANCELLED'}
        for target,mod in list(targets(ctrl)):
            if target==obj:target.modifiers.remove(mod)
        return {'FINISHED'}

def register():
    for cls in (SF_OT_bend_add,SF_OT_bend_fit,SF_OT_bend_demo,SF_OT_bend_remove,SF_OT_attach_bend,SF_OT_detach_bend,SF_OT_bend_paper,SF_OT_paper_toggle):bpy.utils.register_class(cls)


def unregister():
    for cls in reversed((SF_OT_bend_add,SF_OT_bend_fit,SF_OT_bend_demo,SF_OT_bend_remove,SF_OT_attach_bend,SF_OT_detach_bend,SF_OT_bend_paper,SF_OT_paper_toggle)):
        try:bpy.utils.unregister_class(cls)
        except RuntimeError:pass
