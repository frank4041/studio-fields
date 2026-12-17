# SPDX-License-Identifier: GPL-3.0-or-later
"""Geometry Nodes evaluation. No polling, shell, networking, or automatic file writes."""
import bpy

LINK_KINDS=[('FIELD','Field','Sample a Field object and blend it into the stack',0),
    ('RANGE','Remap Range','Stretch an input range to 0–1. Raise Low to delay a gradient; narrow the range to sharpen it',1),
    ('CURVE','Curve','Reshape the combined value with a curve',2),
    ('BAND','Band','Keep only a strip around a value, such as the moving edge of a sweep',3),
    ('STEP','Step','Threshold to on/off, with optional softness',4),
    ('INVERT','Invert','1 − value',5),
    ('QUANTIZE','Quantize','Snap the value to a number of even steps',6)]

import re as _re
_MAX_V=_re.compile(r'^\s*max\(\s*v\s*,\s*([0-9.eE+-]+)\s*\)\s*$')
_RECIP_MAX_V=_re.compile(r'^\s*1(?:\.0)?\s*/\s*max\(\s*v\s*,\s*([0-9.eE+-]+)\s*\)\s*$')


class Graph:
    def __init__(self, tree):
        self.tree = tree
        self.nodes = tree.nodes
        self.links = tree.links
        self.cursor = 0
        # Reuse instead of rebuilding: one Value node + driver per property, one node per
        # identical maths step. Blender slows down as a tree grows, so fewer nodes = fast rebuilds.
        self.memo = {}

    @staticmethod
    def _key(v):
        if isinstance(v, bpy.types.NodeSocket):
            return ('s', v.as_pointer())
        if isinstance(v, (tuple, list)):
            return ('t',) + tuple(float(x) for x in v)
        try:
            return ('f', float(v))
        except (TypeError, ValueError):
            return ('o', id(v))

    def node(self, kind, label='', **props):
        n = self.nodes.new(kind)
        n.label = label
        n.location = (self.cursor % 8 * 220, -(self.cursor // 8) * 220)
        self.cursor += 1
        for k, v in props.items():
            setattr(n, k, v)
        return n

    def feed(self, socket, value):
        if isinstance(value, bpy.types.NodeSocket):
            self.links.new(value, socket)
        else:
            socket.default_value = value

    def math(self, operation, a, b=None):
        key = ('m', operation, self._key(a), None if b is None else self._key(b))
        hit = self.memo.get(key)
        if hit is not None:
            return hit
        n = self.node('ShaderNodeMath', operation, operation=operation)
        self.feed(n.inputs[0], a)
        if b is not None:
            self.feed(n.inputs[1], b)
        self.memo[key] = n.outputs[0]
        return n.outputs[0]

    def vector(self, operation, a, b=None):
        key = ('v', operation, self._key(a), None if b is None else self._key(b))
        hit = self.memo.get(key)
        if hit is not None:
            return hit
        n = self.node('ShaderNodeVectorMath', operation, operation=operation)
        self.feed(n.inputs[0], a)
        if b is not None:
            self.feed(n.inputs['Scale'] if operation == 'SCALE' else n.inputs[1], b)
        out = n.outputs['Value' if operation in {'LENGTH', 'DOT_PRODUCT', 'DISTANCE'} else 'Vector']
        self.memo[key] = out
        return out

    def clamp(self, value):
        return self.math('MINIMUM', self.math('MAXIMUM', value, 0.0), 1.0)

    def scalar(self, obj, path, expression='v'):
        key = ('d', obj.as_pointer(), path, expression)
        hit = self.memo.get(key)
        if hit is not None:
            return hit
        floor = _MAX_V.match(expression)
        if floor:
            # Blender drivers output 0 for values at or below 1e-4, so a 'max(v, 0.0001)' guard
            # inside the driver returns 0 at exactly its own minimum. Clamp with a node instead.
            out = self.math('MAXIMUM', self.scalar(obj, path), float(floor.group(1)))
            self.memo[key] = out
            return out
        recip = _RECIP_MAX_V.match(expression)
        if recip:
            out = self.math('DIVIDE', 1.0, self.math('MAXIMUM', self.scalar(obj, path), float(recip.group(1))))
            self.memo[key] = out
            return out
        n = self.node('ShaderNodeValue')
        drive(n.outputs[0], 'default_value', obj, path, expression=expression)
        self.memo[key] = n.outputs[0]
        return n.outputs[0]

    def driven_vector(self, obj, path):
        key = ('dv', obj.as_pointer(), path)
        hit = self.memo.get(key)
        if hit is not None:
            return hit
        n = self.node('ShaderNodeCombineXYZ')
        for i in range(3):
            drive(n.inputs[i], 'default_value', obj, f'{path}[{i}]')
        self.memo[key] = n.outputs[0]
        return n.outputs[0]


def mix_rotation(g,factor,a,b,label='Rotation blend'):
    """Mix two rotations. Sockets are found by type, not position, so it works across Blender versions."""
    mix=g.node('ShaderNodeMix',label,data_type='ROTATION')
    ins=[s for s in mix.inputs if s.type=='ROTATION' and getattr(s,'enabled',True)]
    fac=next(s for s in mix.inputs if s.name=='Factor' and getattr(s,'enabled',True))
    g.feed(fac,factor);g.feed(ins[0],a);g.feed(ins[1],b)
    return next(s for s in mix.outputs if s.type=='ROTATION' and getattr(s,'enabled',True))


def tag_modifier(mod):
    """Mark a modifier as ours. Never fails if a Blender version drops custom properties on modifiers."""
    try:mod['studio_fields']=True
    except (TypeError,AttributeError):pass


def is_ours(mod):
    try:return bool(mod.get('studio_fields'))
    except Exception:return False


def drive(target, prop, obj, path, index=None, expression='v'):
    fc = target.driver_add(prop) if index is None else target.driver_add(prop, index)
    d = fc.driver
    if expression == 'v':
        # Plain single-property driver: AVERAGE evaluates in C without the Python expression engine.
        d.type = 'AVERAGE'
    else:
        d.type = 'SCRIPTED'
        d.expression = expression
    var = d.variables.new()
    var.name = 'v'
    var.type = 'SINGLE_PROP'
    var.targets[0].id_type = getattr(obj, 'id_type', 'OBJECT')
    var.targets[0].id = obj
    var.targets[0].data_path = path


def ensure_material_nodes(mat):
    """Return mat.node_tree without touching deprecated Material.use_nodes in Blender 5.0+."""
    if mat.node_tree is None and hasattr(mat, 'use_nodes'):
        mat.use_nodes = True
    return mat.node_tree


def new_tree(name, output='NodeSocketGeometry'):
    tree = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    tree['studio_fields'] = True
    tree.interface.new_socket(name='Geometry' if output == 'NodeSocketGeometry' else 'Influence',
                              in_out='OUTPUT', socket_type=output)
    return tree


def presence(g,obj,info=None):
    if info is None:
        info=g.node('GeometryNodeObjectInfo','Display exists',transform_space='RELATIVE')
        info.inputs['Object'].default_value=obj
    info.inputs['As Instance'].default_value=True
    size=g.node('GeometryNodeAttributeDomainSize','Missing display = zero',component='INSTANCES')
    g.feed(size.inputs['Geometry'],info.outputs['Geometry'])
    return g.math('MULTIPLY',g.math('GREATER_THAN',size.outputs['Instance Count'],0.0),g.scalar(obj,'sf.display_alive'))


def choose_vector(g,condition,no,yes):
    n=g.node('GeometryNodeSwitch',input_type='VECTOR')
    g.feed(n.inputs['Switch'],condition);g.feed(n.inputs['False'],no);g.feed(n.inputs['True'],yes)
    return n.outputs[0]


def combine(g,values):
    n=g.node('ShaderNodeCombineXYZ')
    for socket,value in zip(n.inputs,values):g.feed(socket,value)
    return n.outputs[0]


def layout_points(g,obj,prefix="sf",target=False,index_value=None):
    s=obj.sf
    line=g.node('GeometryNodeMeshLine','Instance count (safety cap 100,000)',mode='OFFSET')
    drive(line.inputs['Count'],'default_value',obj,'sf.clone_total')
    line.inputs['Offset'].default_value=(0,0,0)
    index=index_value if index_value is not None else g.node('GeometryNodeInputIndex').outputs[0]
    centred=g.scalar(obj,prefix+'.clone_centered')
    counts=[g.scalar(obj,prefix+'.count_'+a,expression='max(v,1)') for a in 'xyz']
    if target:
        # Same point count as source; fill complete rows/slices without disappearing IDs.
        total=g.scalar(obj,'sf.clone_total')
        counts[0]=g.math('MINIMUM',counts[0],total)
        needed_rows=g.math('CEIL',g.math('DIVIDE',total,counts[0]))
        counts[1]=g.math('MINIMUM',counts[1],needed_rows)
        counts[2]=g.math('CEIL',g.math('DIVIDE',needed_rows,counts[1]))
    cx,cy,cz=counts
    ix=g.math('MODULO',index,cx)
    iy=g.math('MODULO',g.math('FLOOR',g.math('DIVIDE',index,cx)),cy)
    iz=g.math('FLOOR',g.math('DIVIDE',index,g.math('MULTIPLY',cx,cy)))
    # Start from (cloner only): 0 = first clone / corner on the origin, 0.5 = centred, 1 = far end.
    anchor=g.scalar(obj,'sf.line_anchor_value') if prefix=='sf' else g.math('MULTIPLY',centred,.5)
    origins=[g.math('MULTIPLY',g.math('SUBTRACT',v,1),anchor) for v in counts]
    steps=g.driven_vector(obj,prefix+'.grid_step')
    sep=g.node('ShaderNodeSeparateXYZ');g.feed(sep.inputs[0],steps)
    pitch=[g.math('MULTIPLY',sep.outputs[a],g.scalar(obj,prefix+'.spacing')) for a in 'XYZ']
    grid=combine(g,[g.math('MULTIPLY',g.math('SUBTRACT',v,o),d) for v,o,d in zip((ix,iy,iz),origins,pitch)])
    odd=g.math('MODULO',iy,2.0)
    hx=g.math('SUBTRACT',g.math('ADD',ix,g.math('MULTIPLY',odd,.5)),origins[0])
    hx=g.math('SUBTRACT',hx,g.math('MULTIPLY',g.math('MULTIPLY',g.math('GREATER_THAN',cy,1),.25),g.math('MULTIPLY',anchor,2.0)))
    honey=combine(g,[g.math('MULTIPLY',hx,pitch[0]),
        g.math('MULTIPLY',g.math('SUBTRACT',iy,origins[1]),g.math('MULTIPLY',pitch[1],.866025403784)),
        g.math('MULTIPLY',g.math('SUBTRACT',iz,origins[2]),pitch[2])])
    count=g.scalar(obj,'sf.clone_total')
    if prefix=='sf':
        # Start from: 0 = first clone on the origin, 0.5 = centred, 1 = last clone on the origin.
        linear_origin=g.math('MULTIPLY',g.math('SUBTRACT',count,1),g.scalar(obj,'sf.line_anchor_value'))
    else:
        linear_origin=g.math('MULTIPLY',g.math('MULTIPLY',g.math('SUBTRACT',count,1),.5),centred)
    linear=g.vector('SCALE',g.driven_vector(obj,prefix+'.line_step'),g.math('SUBTRACT',index,linear_origin))
    denom=g.math('MAXIMUM',g.math('SUBTRACT',count,g.scalar(obj,prefix+'.radial_endpoint')),1)
    theta=g.math('ADD',g.scalar(obj,prefix+'.radial_start'),g.math('MULTIPLY',g.math('DIVIDE',index,denom),g.scalar(obj,prefix+'.radial_sweep')))
    cs=g.math('COSINE',theta);sn=g.math('SINE',theta);radius=g.scalar(obj,prefix+'.radial_radius')
    ax=g.scalar(obj,prefix+'.radial_axis_code')
    eq=lambda a,b:g.math('LESS_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',a,b)),.1)
    normal=choose_vector(g,eq(ax,0),(0,0,1),(1,0,0));normal=choose_vector(g,eq(ax,1),normal,(0,1,0))
    radial_dir=combine(g,(cs,sn,0.0))
    radial_dir=choose_vector(g,eq(ax,0),radial_dir,combine(g,(0.0,cs,sn)))
    radial_dir=choose_vector(g,eq(ax,1),radial_dir,combine(g,(sn,0.0,cs)))
    radial=g.vector('SCALE',radial_dir,radius)
    if prefix=='sf':
        # Start from: move the whole ring so the chosen clone sits on the cloner's origin
        # (Centre = ring centred on the origin). The angles never change.
        ta=g.math('ADD',g.scalar(obj,'sf.radial_start'),g.math('MULTIPLY',g.math('DIVIDE',g.math('MULTIPLY',g.math('SUBTRACT',count,1),g.scalar(obj,'sf.radial_anchor_value')),denom),g.scalar(obj,'sf.radial_sweep')))
        ca=g.math('COSINE',ta);sa=g.math('SINE',ta)
        adir=combine(g,(ca,sa,0.0))
        adir=choose_vector(g,eq(ax,0),adir,combine(g,(0.0,ca,sa)))
        adir=choose_vector(g,eq(ax,1),adir,combine(g,(sa,0.0,ca)))
        shift=g.vector('SCALE',adir,g.math('MULTIPLY',radius,g.scalar(obj,'sf.radial_shift_on')))
        radial=g.vector('SUBTRACT',radial,shift)
    mode=g.scalar(obj,prefix+'.clone_mode_code')
    owner=s if prefix=='sf' else obj.path_resolve(prefix)
    curve_obj=getattr(owner,'curve_object',None)
    curve_pos=curve_rot=None
    if curve_obj is not None:
        info=g.node('GeometryNodeObjectInfo','Curve to clone along',transform_space='RELATIVE')
        info.inputs['Object'].default_value=curve_obj;info.inputs['As Instance'].default_value=False
        loop=g.scalar(obj,prefix+'.curve_loop')
        # A loop spaces n clones over the whole curve; open spacing puts one on each end.
        span=g.math('MAXIMUM',g.math('SUBTRACT',count,g.math('SUBTRACT',1.0,loop)),1.0)
        start=g.scalar(obj,prefix+'.curve_start');end=g.scalar(obj,prefix+'.curve_end')
        t=g.math('ADD',start,g.math('MULTIPLY',g.math('SUBTRACT',end,start),g.math('DIVIDE',index,span)))
        if prefix=='sf':
            # Start from with a fixed Gap: new clones attach at the chosen end instead of re-spacing.
            a=g.scalar(obj,'sf.curve_anchor_value')
            base=g.math('ADD',start,g.math('MULTIPLY',g.math('SUBTRACT',end,start),a))
            fixed=g.math('ADD',base,g.math('MULTIPLY',delayed_gap(g,obj,index),g.math('SUBTRACT',index,g.math('MULTIPLY',g.math('SUBTRACT',count,1),a))))
            use=g.math('GREATER_THAN',g.scalar(obj,'sf.curve_from_code'),0.5)
            t=g.math('ADD',t,g.math('MULTIPLY',use,g.math('SUBTRACT',fixed,t)))
        seconds=g.node('GeometryNodeInputSceneTime').outputs['Seconds']
        speed=g.scalar(obj,prefix+'.curve_speed')
        if prefix=='sf':speed=g.math('MULTIPLY',speed,g.scalar(obj,'sf.animate'))
        t=g.math('ADD',t,g.math('ADD',g.scalar(obj,prefix+'.curve_offset'),g.math('MULTIPLY',speed,seconds)))
        wrapped=g.math('FRACT',t);held=g.clamp(t)
        t=g.math('ADD',held,g.math('MULTIPLY',loop,g.math('SUBTRACT',wrapped,held)))
        sample=g.node('GeometryNodeSampleCurve','Place along curve',mode='FACTOR')
        sample.use_all_curves=True
        g.feed(sample.inputs['Curves'],info.outputs['Geometry']);g.feed(sample.inputs['Factor'],t)
        curve_pos=sample.outputs['Position']
        along=g.node('FunctionNodeAlignEulerToVector','Face along curve',axis='X',pivot_axis='AUTO');g.feed(along.inputs['Vector'],sample.outputs['Tangent'])
        # Upright by default: rolling to the curve normal flips clones wherever the normal twists.
        upvec=choose_vector(g,g.scalar(obj,prefix+'.curve_twist'),(0.0,0.0,1.0),sample.outputs['Normal'])
        roll=g.node('FunctionNodeAlignEulerToVector','Keep clones upright',axis='Z',pivot_axis='X');g.feed(roll.inputs['Rotation'],along.outputs['Rotation']);g.feed(roll.inputs['Vector'],upvec)
        curve_rot=roll.outputs['Rotation']
    position=grid
    pairs=[(1,linear),(2,radial),(3,honey)]+([(4,curve_pos)] if curve_pos is not None else [])
    for code,points in pairs:position=choose_vector(g,eq(mode,code),position,points)
    setp=g.node('GeometryNodeSetPosition');g.feed(setp.inputs['Geometry'],line.outputs['Mesh']);g.feed(setp.inputs['Position'],position)
    points=g.node('GeometryNodeMeshToPoints',mode='VERTICES');g.feed(points.inputs['Mesh'],setp.outputs['Geometry'])
    up=g.node('FunctionNodeAlignEulerToVector','Radial up axis',axis='Z',pivot_axis='AUTO');g.feed(up.inputs['Vector'],normal)
    outward=g.node('FunctionNodeAlignEulerToVector','Radial face outward',axis='X',pivot_axis='Z');g.feed(outward.inputs['Rotation'],up.outputs['Rotation']);g.feed(outward.inputs['Vector'],radial_dir)
    orient=choose_vector(g,g.math('MULTIPLY',eq(mode,2),g.scalar(obj,prefix+'.radial_orient')),(0,0,0),outward.outputs[0])
    if curve_rot is not None:orient=choose_vector(g,g.math('MULTIPLY',eq(mode,4),g.scalar(obj,prefix+'.curve_align')),orient,curve_rot)
    return points,orient,position


# Bump when build_field changes in a way old files must pick up (see upgrade_fields).
# 6: zero-scale guard (a squashed Field gives 0, not full strength).
FIELD_VERSION=6


def build_field(obj):
    s = obj.sf
    if obj.type=='MESH':
        from . import displays
        displays.field(obj)
    tree = s.group
    if tree is not None and tree.get('sf_owner') != obj:
        tree = s.group = tree.copy()
    if tree is None:
        tree = s.group = new_tree(f'SF Field · {obj.name}', 'NodeSocketFloat')
        tree.interface.new_socket(name='Position', in_out='INPUT', socket_type='NodeSocketVector')
    tree['sf_owner'] = obj
    tree['sf_field_version']=FIELD_VERSION
    # Keep the actual curve mapping datablock intact when the shape changes.
    curve = tree.nodes.get('SF_REMAP')
    if tree.animation_data:
        tree.animation_data_clear()
    for node in list(tree.nodes):
        if node != curve:
            tree.nodes.remove(node)
    g = Graph(tree)
    if curve is None:
        curve = g.node('ShaderNodeFloatCurve', 'Influence remap')
        curve.name = 'SF_REMAP'
        curve.mapping.initialize()
    curve.inputs['Factor'].default_value = 1.0
    inp = g.node('NodeGroupInput')
    out = g.node('NodeGroupOutput')
    info = g.node('GeometryNodeObjectInfo', 'Field transform', transform_space='RELATIVE')
    info.inputs['Object'].default_value = obj
    offset = g.vector('SUBTRACT', inp.outputs['Position'], info.outputs['Location'])
    rotate = g.node('ShaderNodeVectorRotate', 'Into field coordinates', rotation_type='EULER_XYZ', invert=True)
    g.feed(rotate.inputs['Vector'], offset)
    g.feed(rotate.inputs['Rotation'], info.outputs['Rotation'])
    local = g.vector('DIVIDE', rotate.outputs['Vector'], info.outputs['Scale'])
    if s.shape == 'ATTRIBUTE':
        # Evaluated on whatever geometry consumes the stack; missing names read as 0.
        attr=g.node('GeometryNodeInputNamedAttribute','Stored weight',data_type='FLOAT')
        attr.inputs['Name'].default_value=s.attribute_name
        base=g.clamp(attr.outputs['Attribute'])
    elif s.shape == 'RANDOM':
        noise=g.node('ShaderNodeTexWhiteNoise','Stable spatial random',noise_dimensions='4D')
        g.feed(noise.inputs['Vector'],local)
        drive(noise.inputs['W'],'default_value',obj,'sf.random_seed')
        base=noise.outputs['Value']
    elif s.shape == 'NOISE':
        noise = g.node('ShaderNodeTexNoise', 'Unbounded noise', noise_dimensions='4D')
        g.feed(noise.inputs['Vector'], local)
        drive(noise.inputs['Scale'], 'default_value', obj, 'sf.noise_scale')
        drive(noise.inputs['W'], 'default_value', obj, 'sf.noise_phase')
        base = noise.outputs['Fac']
    else:
        if s.shape == 'SPHERE':
            distance = g.vector('LENGTH', local)
        else:
            sep = g.node('ShaderNodeSeparateXYZ')
            g.feed(sep.inputs[0], local if s.shape == 'LINEAR' else g.vector('ABSOLUTE', local))
            if s.shape == 'PLANE':
                distance=sep.outputs['X']
            elif s.shape == 'BOX':
                distance = g.math('MAXIMUM', g.math('MAXIMUM', sep.outputs['X'], sep.outputs['Y']), sep.outputs['Z'])
            else:
                distance = g.math('MULTIPLY', g.math('ADD', sep.outputs['X'], 1.0), 0.5)
        sx = g.node('ShaderNodeSeparateXYZ', 'Field scale')
        g.feed(sx.inputs[0], info.outputs['Scale'])
        if s.shape == 'LINEAR' and s.use_ramp_length:
            # Explicit ramp: the zero edge is the +X face (local X = +1); full strength
            # is ramp_length scene units back along -X, whatever the Field's scale.
            back = g.math('MULTIPLY', g.math('SUBTRACT', 1.0, sep.outputs['X']), g.math('ABSOLUTE', sx.outputs['X']))
            t = g.clamp(g.math('DIVIDE', back, g.scalar(obj, 'sf.ramp_length', expression='max(v, 0.0001)')))
        else:
            t = g.clamp(g.math('DIVIDE', g.math('SUBTRACT', 1.0, distance), g.scalar(obj, 'sf.softness', expression='max(v, 0.001)')))
        base = falloff_curve(g, t, s.falloff)
    g.feed(curve.inputs['Value'], base)
    value = g.clamp(curve.outputs['Value'])
    # Mix value with 1-value using a driven Boolean: v + invert*(1-2v).
    inv = g.scalar(obj, 'sf.invert')
    value = g.math('ADD', value, g.math('MULTIPLY', inv,
                   g.math('SUBTRACT', 1.0, g.math('MULTIPLY', 2.0, value))))
    value = g.clamp(g.math('MULTIPLY', value, g.scalar(obj, 'sf.strength')))
    alive = presence(g, obj, info)
    if s.shape in {'SPHERE', 'BOX', 'PLANE', 'LINEAR'}:
        # Zero-scale guard: the divide into field space is a safe divide, so a zero scale
        # axis puts every point at the centre (full strength). Only the axes a shape reads
        # count: Sphere and Box use all three, Plane and Linear only X. Folded into the
        # existing mute switch, so a squashed Field reads 0.
        ax = lambda k: g.math('ABSOLUTE', sx.outputs[k])
        smallest = ax('X') if s.shape in {'PLANE', 'LINEAR'} else g.math('MINIMUM', g.math('MINIMUM', ax('X'), ax('Y')), ax('Z'))
        alive = g.math('MULTIPLY', alive, g.math('GREATER_THAN', smallest, 1e-6))
    guard=g.node('GeometryNodeSwitch','Deleted display or zero scale mutes Field',input_type='FLOAT')
    g.feed(guard.inputs['Switch'],alive);g.feed(guard.inputs['False'],0.0);g.feed(guard.inputs['True'],value)
    g.feed(out.inputs['Influence'],guard.outputs[0])
    obj.sf.needs_rebuild=False
    obj.empty_display_type='SPHERE' if obj.sf.shape=='SPHERE' else 'CUBE'
    from . import forces
    forces.sync_native(obj)
    tree.update_tag()
    return tree


def falloff_curve(g, t, kind):
    """0-1 ramp position -> 0-1 value. SMOOTH is the original smoothstep falloff."""
    if kind == 'LINEAR':
        return t
    if kind == 'EASE_IN':
        return g.math('MULTIPLY', t, t)
    if kind == 'EASE_OUT':
        u = g.math('SUBTRACT', 1.0, t)
        return g.math('SUBTRACT', 1.0, g.math('MULTIPLY', u, u))
    if kind == 'EXPO':
        # (2^(10t) - 1) / 1023: exactly 0 at t=0 and 1 at t=1.
        return g.math('DIVIDE', g.math('SUBTRACT', g.math('POWER', 2.0, g.math('MULTIPLY', t, 10.0)), 1.0), 1023.0)
    return smoothstep(g, t)


def falloff_value(t, kind):
    """Python twin of falloff_curve. The maths lives in field_eval (one copy)."""
    from .field_eval import falloff
    return float(falloff(t, kind))


def compose_rotation(g, base, delta, space='LOCAL'):
    """Apply `delta` (Euler) after `base` (Euler) as a real rotation, in stack order.
    LOCAL turns around the clone's own axes, WORLD around the world axes. Returns Euler."""
    a = g.node('FunctionNodeEulerToRotation', 'Rotation so far'); g.feed(a.inputs[0], base)
    b = g.node('FunctionNodeEulerToRotation', 'This layer\'s turn'); g.feed(b.inputs[0], delta)
    rr = g.node('FunctionNodeRotateRotation', 'Turn ' + ('locally' if space == 'LOCAL' else 'in world space'))
    rr.rotation_space = 'LOCAL' if space == 'LOCAL' else 'GLOBAL'
    ins = [x for x in rr.inputs if x.type == 'ROTATION']
    g.feed(ins[0], a.outputs[0]); g.feed(ins[1], b.outputs[0])
    e = g.node('FunctionNodeRotationToEuler'); g.feed(e.inputs[0], rr.outputs[0])
    return e.outputs[0]


def curve_tree(obj, link):
    """Per-link curve storage. A FloatCurve lives in a tiny group so stack rebuilds keep it."""
    tree=link.curve
    if tree is not None and tree.get('sf_curve_owner')!=obj:
        tree=link.curve=tree.copy()  # duplicated owners must not share one curve
    if tree is None:
        tree=bpy.data.node_groups.new('SF Stack Curve','GeometryNodeTree')
        tree.interface.new_socket(name='Value',in_out='INPUT',socket_type='NodeSocketFloat')
        tree.interface.new_socket(name='Value',in_out='OUTPUT',socket_type='NodeSocketFloat')
        inp=tree.nodes.new('NodeGroupInput');out=tree.nodes.new('NodeGroupOutput')
        curve=tree.nodes.new('ShaderNodeFloatCurve');curve.name='SF_CURVE';curve.mapping.initialize()
        inp.location=(-300,0);out.location=(300,0)
        tree.links.new(inp.outputs[0],curve.inputs['Value']);tree.links.new(curve.outputs[0],out.inputs[0])
        link.curve=tree
    tree['studio_fields']=True;tree['sf_curve_owner']=obj
    return tree


def smoothstep(g,x):
    return g.math('MULTIPLY',g.math('MULTIPLY',x,x),g.math('SUBTRACT',3.0,g.math('MULTIPLY',2.0,x)))


def apply_modifier(g, obj, layer, path, value):
    """Stateless stack modifiers. `value` is the running 0–1 stack result."""
    kind=layer.kind
    p=lambda name:g.scalar(obj,path+'.'+name)
    if kind=='INVERT':
        return g.math('SUBTRACT',1.0,value)
    if kind=='RANGE':
        span=g.math('MAXIMUM',g.math('SUBTRACT',p('range_high'),p('range_low')),0.0001)
        out=g.clamp(g.math('DIVIDE',g.math('SUBTRACT',value,p('range_low')),span))
    elif kind=='STEP':
        soft=p('step_softness')
        start=g.math('SUBTRACT',p('step_threshold'),g.math('MULTIPLY',soft,0.5))
        out=g.clamp(g.math('DIVIDE',g.math('SUBTRACT',value,start),g.math('MAXIMUM',soft,0.0001)))
        return smoothstep(g,out)
    elif kind=='BAND':
        c=p('band_center')
        below=g.clamp(g.math('SUBTRACT',1.0,g.math('DIVIDE',g.math('SUBTRACT',c,value),p('band_lead'))))
        above=g.clamp(g.math('SUBTRACT',1.0,g.math('DIVIDE',g.math('SUBTRACT',value,c),p('band_trail'))))
        side=g.math('GREATER_THAN',value,c)
        out=g.math('ADD',below,g.math('MULTIPLY',side,g.math('SUBTRACT',above,below)))
    elif kind=='QUANTIZE':
        n=p('quantize_steps')
        return g.clamp(g.math('DIVIDE',g.math('FLOOR',g.math('MULTIPLY',value,n)),n))
    elif kind=='CURVE':
        n=g.node('GeometryNodeGroup','Stack curve');n.node_tree=curve_tree(obj,layer)
        g.feed(n.inputs[0],value)
        return g.clamp(n.outputs[0])
    else:
        return value
    smooth=p('smooth')
    return g.math('ADD',out,g.math('MULTIPLY',smooth,g.math('SUBTRACT',smoothstep(g,out),out)))


LINK_BLENDS=('ADD','MULTIPLY','MAX','MIN','SUBTRACT')
LINK_GROUP='SF Stack Slot'
LINK_GROUP_VERSION=2


def link_group():
    """One Field slot of a stack, shared by every stack: remap Low/High to Output Min/Max,
    weight, blend into the running total, count enabled slots, and fail CLOSED when an enabled
    Field's display is missing. Same maths as the old per-slot nodes."""
    tree=bpy.data.node_groups.get(LINK_GROUP)
    if tree is not None and tree.get('sf_link_version')==LINK_GROUP_VERSION:return tree
    if tree is None:tree=bpy.data.node_groups.new(LINK_GROUP,'GeometryNodeTree')
    tree['studio_fields']=True;tree['sf_link_version']=LINK_GROUP_VERSION
    tree.interface.clear();tree.nodes.clear()
    for name,kind,default in (('Influence','NodeSocketFloat',0.0),('Field','NodeSocketObject',None),('Has Field','NodeSocketFloat',0.0),
                              ('Display Alive','NodeSocketFloat',1.0),('Alive','NodeSocketFloat',1.0),('Low','NodeSocketFloat',0.0),
                              ('High','NodeSocketFloat',1.0),('Output Min','NodeSocketFloat',0.0),('Output Max','NodeSocketFloat',1.0),
                              ('Weight','NodeSocketFloat',1.0),('Enabled','NodeSocketFloat',1.0),('Blend','NodeSocketInt',0),
                              ('Total','NodeSocketFloat',0.0),('Count','NodeSocketFloat',0.0),('Present','NodeSocketFloat',1.0)):
        sock=tree.interface.new_socket(name,in_out='INPUT',socket_type=kind)
        if default is not None:sock.default_value=default
    for name in ('Total','Count','Present'):tree.interface.new_socket(name,in_out='OUTPUT',socket_type='NodeSocketFloat')
    g=Graph(tree);i=g.node('NodeGroupInput').outputs;o=g.node('NodeGroupOutput').inputs
    has=i['Has Field'];enabled=i['Enabled'];total=i['Total'];count=i['Count']
    span=g.math('MAXIMUM',g.math('SUBTRACT',i['High'],i['Low']),0.0001)
    r=g.clamp(g.math('DIVIDE',g.math('SUBTRACT',i['Influence'],i['Low']),span))
    r=g.math('ADD',i['Output Min'],g.math('MULTIPLY',r,g.math('SUBTRACT',i['Output Max'],i['Output Min'])))
    value=g.math('MULTIPLY',g.math('MULTIPLY',r,i['Weight']),has)
    info=g.node('GeometryNodeObjectInfo','Field display',transform_space='RELATIVE');g.feed(info.inputs['Object'],i['Field']);info.inputs['As Instance'].default_value=True
    size=g.node('GeometryNodeAttributeDomainSize','Missing display = zero',component='INSTANCES');g.feed(size.inputs['Geometry'],info.outputs['Geometry'])
    exists=g.math('MULTIPLY',g.math('MULTIPLY',g.math('GREATER_THAN',size.outputs['Instance Count'],0.0),i['Display Alive']),g.math('MULTIPLY',i['Alive'],has))
    present=g.math('MULTIPLY',i['Present'],g.math('MAXIMUM',g.math('SUBTRACT',1.0,enabled),exists))
    pick=g.node('GeometryNodeIndexSwitch','Blend',data_type='FLOAT');g.feed(pick.inputs['Index'],i['Blend'])
    while len(pick.index_switch_items)<len(LINK_BLENDS):pick.index_switch_items.new()
    slots=[s for s in pick.inputs if s.identifier.startswith('Item_')]  # not the hidden '__extend__' socket
    for sock,op in zip(slots,('ADD','MULTIPLY','MAXIMUM','MINIMUM','SUBTRACT')):g.feed(sock,g.clamp(g.math(op,total,value)))
    mixed=pick.outputs[0]
    prior=g.math('GREATER_THAN',count,0.0)
    candidate=g.math('ADD',g.math('MULTIPLY',mixed,prior),g.math('MULTIPLY',value,g.math('SUBTRACT',1.0,prior)))
    g.feed(o['Total'],g.math('ADD',g.math('MULTIPLY',candidate,enabled),g.math('MULTIPLY',total,g.math('SUBTRACT',1.0,enabled))))
    g.feed(o['Count'],g.math('ADD',count,enabled));g.feed(o['Present'],present)
    return tree


def solo_sync(obj):
    """Keep each stack's `solo_any` (a switched-on Field in it is soloed) up to date. Field slots
    read it with their own enabled/solo, so `enabled` stays live and animatable. Writes only
    what changed. Returns True if any solo flag is set on obj.
    Known gap: an animated `solo`, or animated `enabled` on the soloed Field, refreshes
    `solo_any` only at the next callback or build."""
    flagged=False
    for e in obj.sf.effects:
        fl=e.fields
        want=any(l.solo and l.enabled and l.kind=='FIELD' for l in fl);flagged|=any(l.solo for l in fl)
        if e.solo_any!=want:e.solo_any=want
    return flagged


SOLO_EXPR='e*max(s,1-a)'  # on, and soloed or no solo in the stack; a simple expression (no Python)


def solo_driver(d,obj,path):
    """Make driver `d` read a Field slot's on/off with solo applied."""
    d.type='SCRIPTED';d.expression=SOLO_EXPR
    while d.variables:d.variables.remove(d.variables[0])
    stack=path.rsplit('.fields[',1)[0]
    for name,p in (('e',path+'.enabled'),('s',path+'.solo'),('a',stack+'.solo_any')):
        v=d.variables.new();v.name=name;v.type='SINGLE_PROP';v.targets[0].id=obj;v.targets[0].data_path=p


_SOLO_OLD=_re.compile(r'^sf\.effects\[(\d+)\]\.fields\[(\d+)\]\.enabled$')


def solo_retarget(obj):
    """Graphs built before Solo existed read only `.enabled` for Field slots: turn those drivers
    into the solo form, so old files obey solo at once, without a rebuild. Runs when a solo is set."""
    effects=obj.sf.effects
    for tree in bpy.data.node_groups:
        ad=tree.animation_data
        if ad is None or tree.library:continue
        for fc in list(ad.drivers):
            d=fc.driver
            if not (d.type=='AVERAGE' or (d.type=='SCRIPTED' and d.expression=='v')) or len(d.variables)!=1:continue
            var=d.variables[0];t=var.targets[0]
            if var.type!='SINGLE_PROP' or t.id!=obj:continue
            m=_SOLO_OLD.match(t.data_path)
            if not m:continue
            i,j=int(m.group(1)),int(m.group(2))
            if i<len(effects) and j<len(effects[i].fields) and effects[i].fields[j].kind=='FIELD':
                solo_driver(d,obj,t.data_path[:-len('.enabled')])


def any_solo(scene):
    """Objects in the scene with a soloed Field link (for the panel note and Clear Solo)."""
    return [o for o in scene.objects if any(l.solo for e in o.sf.effects for l in e.fields)]


def blend_stack(g, obj, effect_index, position):
    effect = obj.sf.effects[effect_index]
    solo_sync(obj)  # builds run from operators/the timer, so writing here is safe
    total = None
    active_count = 0.0
    user_on = 0.0  # raw on/off, solo ignored: a soloed slot keyed off must not mean "none on"
    all_present = 1.0
    for i, layer in enumerate(effect.fields):
        path=f'sf.effects[{effect_index}].fields[{i}]'
        enabled=g.scalar(obj,path+'.enabled')
        # Field slots: '1*v', not 'v', so solo_retarget never turns this raw read into solo form.
        user_on=g.math('ADD',user_on,enabled if layer.kind!='FIELD' else g.scalar(obj,path+'.enabled','1*v'))
        if layer.kind!='FIELD':
            # Modifiers act on everything above them; they never gate presence.
            current=0.0 if total is None else total
            modified=apply_modifier(g,obj,layer,path,current)
            mixed=g.math('ADD',current,g.math('MULTIPLY',g.scalar(obj,path+'.weight'),g.math('SUBTRACT',modified,current)))
            total=g.math('ADD',g.math('MULTIPLY',mixed,enabled),g.math('MULTIPLY',current,g.math('SUBTRACT',1.0,enabled)))
            active_count=g.math('ADD',active_count,enabled)
            continue
        # One shared group per slot (see link_group): a stack of 50 Fields is ~100 nodes here,
        # not ~2,000, and Blender slows down with every node a tree gets.
        field=layer.field
        lg=g.node('GeometryNodeGroup',f'Slot {i+1}');lg.node_tree=link_group()
        if field is not None and field.sf.kind=='FIELD':
            if field.sf.group is None:build_field(field)
            n=g.node('GeometryNodeGroup',field.name);n.node_tree=field.sf.group
            g.feed(n.inputs['Position'],position)
            g.feed(lg.inputs['Influence'],n.outputs['Influence'])
            lg.inputs['Field'].default_value=field;lg.inputs['Has Field'].default_value=1.0
            drive(lg.inputs['Display Alive'],'default_value',field,'sf.display_alive')
            drive(lg.inputs['Alive'],'default_value',obj,path+'.alive')
        else:
            lg.inputs['Has Field'].default_value=0.0
        for key,prop in (('Low','range_low'),('High','range_high'),('Output Min','out_min'),('Output Max','out_max'),('Weight','weight')):
            drive(lg.inputs[key],'default_value',obj,path+'.'+prop)
        solo_driver(lg.inputs['Enabled'].driver_add('default_value').driver,obj,path)
        lg.inputs['Blend'].default_value=LINK_BLENDS.index(layer.blend)
        g.feed(lg.inputs['Total'],0.0 if total is None else total);g.feed(lg.inputs['Count'],active_count);g.feed(lg.inputs['Present'],all_present)
        total=lg.outputs['Total'];active_count=lg.outputs['Count'];all_present=lg.outputs['Present']
    # Only an intentionally EMPTY collection means unrestricted influence. A stack whose
    # slots are all switched off behaves the same (switching a layer off = it isn't there).
    if total is None:total=1.0
    else:
        none_on=g.math('LESS_THAN',user_on,0.5)
        total=g.math('ADD',g.math('MULTIPLY',total,g.math('SUBTRACT',1.0,none_on)),none_on)
    total=g.math('MULTIPLY',total,all_present)
    prefix = f'sf.effects[{effect_index}]'
    return g.math('MULTIPLY', g.clamp(total),
        g.math('MULTIPLY', g.scalar(obj, prefix + '.strength'), g.scalar(obj, prefix + '.enabled')))


def random_vector(g,obj,prefix,salt,ident=None,seed='.random_seed'):
    """Per-clone random in -1..1 on each axis. Keyed to the clone, so it travels with it."""
    n=g.node('FunctionNodeRandomValue','Per-clone random',data_type='FLOAT_VECTOR')
    n.inputs['Min'].default_value=(-1.0,-1.0,-1.0);n.inputs['Max'].default_value=(1.0,1.0,1.0)
    if ident is not None:g.feed(n.inputs['ID'],ident)
    drive(n.inputs['Seed'],'default_value',obj,prefix+seed,expression=f'v*7+{salt}')
    return next(s for s in n.outputs if s.type=='VECTOR' and getattr(s,'enabled',True))


def transform_offsets(g,obj,prefix,effect,influence,ident=None,random=None):
    """Move, rotation and scale factor for a Transform layer, optionally randomised per clone."""
    t=g.driven_vector(obj,prefix+'.translation');r=g.driven_vector(obj,prefix+'.rotation');sd=g.driven_vector(obj,prefix+'.scale_delta')
    if effect.transform_random if random is None else random:
        t=g.vector('MULTIPLY',t,random_vector(g,obj,prefix,1,ident))
        r=g.vector('MULTIPLY',r,random_vector(g,obj,prefix,2,ident))
        rs=random_vector(g,obj,prefix,3,ident)
        sep=g.node('ShaderNodeSeparateXYZ');g.feed(sep.inputs[0],rs)
        same=combine(g,(sep.outputs[0],sep.outputs[0],sep.outputs[0]))
        uni=g.scalar(obj,prefix+'.random_uniform')
        rs=g.vector('ADD',g.vector('SCALE',same,uni),g.vector('SCALE',rs,g.math('SUBTRACT',1.0,uni)))
        sd=g.vector('MULTIPLY',sd,rs)
    move=g.vector('SCALE',t,influence);rot=g.vector('SCALE',r,influence)
    factor=g.vector('ADD',(1.0,1.0,1.0),g.vector('SCALE',sd,influence))
    return move,rot,factor


def track_layer(g,obj,prefix,effect,pos,rot,influence):
    """Aim at an object, pull toward it and scale by distance. Returns (move_delta, rotation, scale_factor).
    Numbers are driven, so only the target, axis and turn mode need a rebuild."""
    info=g.node('GeometryNodeObjectInfo','Track target',transform_space='RELATIVE')
    info.inputs['Object'].default_value=effect.track_target
    info.inputs['As Instance'].default_value=False
    target=info.outputs['Location']
    to_target=g.vector('SUBTRACT',target,pos)
    dist=g.vector('LENGTH',to_target)
    near=g.scalar(obj,prefix+'.track_near');far=g.scalar(obj,prefix+'.track_far')
    span=g.math('MAXIMUM',g.math('SUBTRACT',far,near),0.0001)
    prox=smoothstep(g,g.clamp(g.math('DIVIDE',g.math('SUBTRACT',far,dist),span)))
    flip=g.scalar(obj,prefix+'.track_invert')
    prox=g.math('ADD',prox,g.math('MULTIPLY',flip,g.math('SUBTRACT',1.0,g.math('MULTIPLY',2.0,prox))))
    use=1.0 if effect.track_as_field else g.scalar(obj,prefix+'.track_falloff')
    prox=g.math('ADD',g.math('MULTIPLY',use,prox),g.math('SUBTRACT',1.0,use))
    w=g.math('MULTIPLY',influence,prox)
    direction=g.vector('NORMALIZE',to_target)
    # Pull: move toward the target, stopping `gap` short of it.
    stop=g.vector('SUBTRACT',target,g.vector('SCALE',direction,g.scalar(obj,prefix+'.track_gap')))
    delta=g.vector('SCALE',g.vector('SUBTRACT',stop,pos),g.math('MULTIPLY',w,g.scalar(obj,prefix+'.track_pull')))
    # Look: aim the chosen local axis at the target.
    axis=effect.track_axis.lstrip('-')
    aim=direction if not effect.track_axis.startswith('-') else g.vector('SCALE',direction,-1.0)
    pivot=effect.track_pivot if effect.track_pivot!=axis else 'AUTO'
    look=g.node('FunctionNodeAlignEulerToVector','Aim at target',axis=axis,pivot_axis=pivot)
    g.feed(look.inputs['Rotation'],rot);g.feed(look.inputs['Vector'],aim)
    g.feed(look.inputs['Factor'],g.math('MULTIPLY',w,g.scalar(obj,prefix+'.track_look')))
    # Scale: 1 + amount * strength, never below zero.
    size=g.math('MAXIMUM',g.math('ADD',1.0,g.math('MULTIPLY',g.scalar(obj,prefix+'.track_scale'),w)),0.0)
    rotation=look.outputs['Rotation']
    if effect.track_as_field:
        # Field mode: the target's falloff drives the usual Transform offsets.
        delta=g.vector('ADD',delta,g.vector('SCALE',g.driven_vector(obj,prefix+'.translation'),w))
        rotation=compose_rotation(g,rotation,g.vector('SCALE',g.driven_vector(obj,prefix+'.rotation'),w),effect.rotation_space)
        offset=g.vector('ADD',(1.0,1.0,1.0),g.vector('SCALE',g.driven_vector(obj,prefix+'.scale_delta'),w))
        return delta,rotation,g.vector('MULTIPLY',combine(g,(size,size,size)),offset)
    return delta,rotation,combine(g,(size,size,size))


def effector_ready(owner,link):
    e=link.effector
    return e is not None and e!=owner and e.sf.kind=='EFFECTOR' and len(e.sf.effects)>0


def effector_users(effector):
    return [o for o in bpy.data.objects if o.sf.kind=='CLONER' and any(l.layer_type=='EFFECTOR' and l.effector==effector for l in o.sf.effects)]


EFFECTOR_VERSION=4  # 3: all slots off = empty stack. 4: shared slot group


def effector_group(eff,force=False):
    """An effector's whole logic (its Fields, falloff, maths) as ONE node group, built once and
    shared by every cloner that uses it. Cloners add a single node per effector, so rebuilds stay
    fast however many effectors and cloners there are.

    Rebuilt IN PLACE. An earlier version built a fresh group and swapped it in with user_remap;
    that remap is invisible to undo, so Ctrl+Z restored cloners pointing at a group the undo had
    just freed, and Blender crashed."""
    s=eff.sf;tree=s.group
    fresh=tree is not None and tree.get('sf_owner')==eff and tree.get('sf_effector_version')==EFFECTOR_VERSION
    if fresh and not force:return tree
    if tree is None or tree.get('sf_owner')!=eff:
        tree=bpy.data.node_groups.new('SF Effector · '+eff.name,'GeometryNodeTree')
    tree['studio_fields']=True;tree['sf_owner']=eff;tree['sf_effector_version']=EFFECTOR_VERSION
    if tree.get('sf_retired'):del tree['sf_retired']
    wanted=[('Position','INPUT','NodeSocketVector'),('Rotation','INPUT','NodeSocketVector'),('ID','INPUT','NodeSocketInt'),
            ('Count','INPUT','NodeSocketFloat'),('Influence','INPUT','NodeSocketFloat'),
            ('Move','OUTPUT','NodeSocketVector'),('Rotation','OUTPUT','NodeSocketVector'),('Scale','OUTPUT','NodeSocketVector'),('Time','OUTPUT','NodeSocketFloat')]
    have=[(i.name,i.in_out,i.socket_type) for i in tree.interface.items_tree if i.item_type=='SOCKET']
    if sorted(have)!=sorted(wanted):  # Blender lists outputs first; order alone must not clear (that unlinks every cloner using it)
        tree.interface.clear()
        for name,io,kind in wanted:tree.interface.new_socket(name=name,in_out=io,socket_type=kind)
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=Graph(tree)
    inp=g.node('NodeGroupInput');out=g.node('NodeGroupOutput')
    rot_in=inp.outputs['Rotation']
    dm,rot,factor,time=_effector_core(g,eff,inp.outputs['Influence'],inp.outputs['Position'],rot_in,inp.outputs['ID'],inp.outputs['Count'])
    g.feed(out.inputs['Move'],dm);g.feed(out.inputs['Rotation'],rot);g.feed(out.inputs['Scale'],factor);g.feed(out.inputs['Time'],time)
    from . import maintenance
    maintenance.prune(tree)
    s.group=tree;tree.update_tag()
    return tree


def effector_apply(g,owner,influence,eff,pos,rot,ident=None,count=1.0,with_time=False):
    """One effector acting on the clones: returns (move, new rotation, scale factor),
    plus the per-clone Time Offset in frames when with_time is set.
    The effector's own Fields are its falloff, like Cinema 4D."""
    e=eff.sf.effects[0]
    if eff.sf.effector_type=='TARGET' and (e.track_target is None or source_cycle(owner,e.track_target)):
        return ((0.0,0.0,0.0),rot,(1.0,1.0,1.0),0.0) if with_time else ((0.0,0.0,0.0),rot,(1.0,1.0,1.0))
    n=g.node('GeometryNodeGroup',eff.name);n.node_tree=effector_group(eff)
    g.feed(n.inputs['Position'],pos);g.feed(n.inputs['Rotation'],rot);g.feed(n.inputs['Count'],count);g.feed(n.inputs['Influence'],influence)
    g.feed(n.inputs['ID'],ident if ident is not None else g.node('GeometryNodeInputIndex').outputs[0])
    if with_time:return n.outputs['Move'],n.outputs['Rotation'],n.outputs['Scale'],n.outputs['Time']
    return n.outputs['Move'],n.outputs['Rotation'],n.outputs['Scale']


def _effector_core(g,eff,influence,pos,rot,ident,count):
    s=eff.sf;e=s.effects[0];prefix='sf.effects[0]';kind=s.effector_type
    w=g.math('MULTIPLY',influence,blend_stack(g,eff,0,pos))
    if kind=='TARGET':
        if e.track_target is None:return (0.0,0.0,0.0),rot,(1.0,1.0,1.0),0.0
        return (*track_layer(g,eff,prefix,e,pos,rot,w),0.0)
    index=ident
    time=0.0
    if kind=='STEP':
        if time_active(eff):
            # Time Offset, like Cinema 4D: each clone plays the cached source animation later.
            frames=g.scalar(eff,prefix+'.time_offset')
            if e.time_mode=='INDEX':amount=g.math('MULTIPLY',index,w)
            elif e.time_mode=='RANDOM':
                rnd=g.node('FunctionNodeRandomValue','Random delay',data_type='FLOAT')
                rnd.inputs['Min'].default_value=0.0;rnd.inputs['Max'].default_value=1.0
                g.feed(rnd.inputs['ID'],ident);drive(rnd.inputs['Seed'],'default_value',eff,prefix+'.random_seed',expression='v*7+5')
                amount=g.math('MULTIPLY',next(o for o in rnd.outputs if o.type=='VALUE' and getattr(o,'enabled',True)),w)
            else:amount=w
            time=g.math('MULTIPLY',amount,frames)
        w=g.math('MULTIPLY',w,g.math('DIVIDE',index,g.math('MAXIMUM',g.math('SUBTRACT',count,1.0),1.0)))
    elif kind=='FORMULA':
        if e.formula_shape=='INDEX':phase=g.math('DIVIDE',index,g.math('MAXIMUM',count,1.0))
        elif e.formula_shape=='DISTANCE':
            info=g.node('GeometryNodeObjectInfo','Ripple centre',transform_space='RELATIVE');info.inputs['Object'].default_value=eff
            phase=g.vector('DISTANCE',pos,info.outputs['Location'])
        else:
            sep=g.node('ShaderNodeSeparateXYZ');g.feed(sep.inputs[0],pos);phase=sep.outputs[0]
        seconds=g.node('GeometryNodeInputSceneTime').outputs['Seconds']
        arg=g.math('MULTIPLY',g.math('SUBTRACT',g.math('MULTIPLY',phase,g.scalar(eff,prefix+'.formula_freq')),g.math('MULTIPLY',seconds,g.scalar(eff,prefix+'.formula_speed'))),6.283185307)
        w=g.math('MULTIPLY',w,g.math('ADD',.5,g.math('MULTIPLY',.5,g.math('SINE',arg))))
    dm,dr,factor=transform_offsets(g,eff,prefix,e,w,ident,random=kind=='RANDOM')
    return dm,compose_rotation(g,rot,dr,e.rotation_space),factor,time


def _animated(owner,path):
    ad=owner.animation_data
    if ad is None:return False
    if any(d.data_path==path for d in ad.drivers):return True
    return _fcurve(owner,path) is not None


def _fcurve(owner,path):
    """The F-Curve animating `path` on this object. Only the action slot the object actually
    uses counts (Blender 5 actions can hold other objects' curves in other slots)."""
    from .layers import curves
    for _,f in curves(owner.animation_data):
        if f.data_path==path:return f
    return None


def delayed_gap(g,obj,index):
    """Gap for each clone. With a Step effector's Time Offset (by Index) and an animated Gap,
    clone i plays the Gap animation Time Offset x i frames late, so clones leave one by one.
    The Gap keys are sampled once per frame into a Float Curve when the cloner is built."""
    plain=g.scalar(obj,'sf.curve_gap')
    fc=_fcurve(obj,'sf.curve_gap')
    effs=[l.effector for i,l in time_layers(obj) if l.effector.sf.effects[0].time_mode=='INDEX']
    if fc is None or len(fc.keyframe_points)<2 or not effs:return plain
    f0=int(fc.keyframe_points[0].co[0]);f1=int(round(fc.keyframe_points[-1].co[0]))
    if f1<=f0:return plain
    vals=[fc.evaluate(f) for f in range(f0,f1+1)]
    lo,hi=min(vals),max(vals);span=(hi-lo) or 1.0
    node=g.node('ShaderNodeFloatCurve','Gap animation (sampled from its keys)')
    cm=node.mapping;cv=cm.curves[0]
    while len(cv.points)>2:cv.points.remove(cv.points[-1])
    n=len(vals)-1
    cv.points[0].location=(0.0,(vals[0]-lo)/span);cv.points[1].location=(1.0,(vals[-1]-lo)/span)
    for k in range(1,n):cv.points.new(k/n,(vals[k]-lo)/span)
    for pt in cv.points:pt.handle_type='VECTOR'
    cm.clip_min_y=0;cm.clip_max_y=1;cm.update()
    delay=g.scalar(effs[0],'sf.effects[0].time_offset')
    for e in effs[1:]:delay=g.math('ADD',delay,g.scalar(e,'sf.effects[0].time_offset'))
    frame=g.node('GeometryNodeInputSceneTime').outputs['Frame']
    local=g.math('SUBTRACT',frame,g.math('MULTIPLY',index,delay))
    x=g.clamp(g.math('DIVIDE',g.math('SUBTRACT',local,float(f0)),float(f1-f0)))
    g.feed(node.inputs['Value'],x);node.inputs['Factor'].default_value=1.0
    return g.math('ADD',lo,g.math('MULTIPLY',node.outputs['Value'],span))


def time_active(eff):
    """A Step effector whose Time Offset is set (or animated)."""
    if eff is None or eff.sf.kind!='EFFECTOR' or eff.sf.effector_type!='STEP' or not eff.sf.effects:return False
    return abs(eff.sf.effects[0].time_offset)>1e-6 or _animated(eff,'sf.effects[0].time_offset')


def time_layers(obj):
    return [(i,l) for i,l in enumerate(obj.sf.effects) if l.layer_type=='EFFECTOR' and l.enabled and effector_ready(obj,l) and time_active(l.effector)]


def time_cache_frames(obj):
    col=obj.sf.time_cache
    return sorted(col.objects,key=lambda o:o.name) if col is not None else []


def clone_geometry(g,obj,position,index,count):
    """Instance input for a cloner. With a Time Offset effector and a cache, every clone picks
    its own frame of the cached source animation. Returns (geometry, pick_index or None)."""
    layers=time_layers(obj);frames=time_cache_frames(obj)
    if not layers or not frames:return None,None
    time=0.0
    for i,l in layers:
        weight=blend_stack(g,obj,i,position)
        out=effector_apply(g,obj,weight,l.effector,position,(0.0,0.0,0.0),index,count,with_time=True)
        time=g.math('ADD',time,out[3])
    info=g.node('GeometryNodeCollectionInfo','Cached source animation',transform_space='ORIGINAL')
    info.inputs['Collection'].default_value=obj.sf.time_cache
    info.inputs['Separate Children'].default_value=True;info.inputs['Reset Children'].default_value=True
    frame=g.node('GeometryNodeInputSceneTime').outputs['Frame']
    local=g.math('ROUND',g.math('SUBTRACT',g.math('SUBTRACT',frame,time),float(obj.sf.time_cache_start)))
    n=float(len(frames))
    held=g.math('MINIMUM',g.math('MAXIMUM',local,0.0),n-1.0)
    looped=g.math('FLOORED_MODULO',local,n)
    loop=g.scalar(obj,'sf.time_loop')
    pick=g.math('ADD',held,g.math('MULTIPLY',loop,g.math('SUBTRACT',looped,held)))
    return info.outputs['Instances'],pick


def ensure_pin_carrier(obj):
    """Cloth pins only through a real vertex group. The cloner's own mesh gets one helper vertex
    in 'sf_pin'; the cloner joins it so the clones inherit the group, then removes the vertex.
    Call only from operators (undoable), never from the update timer."""
    if obj.type!='MESH':return
    if obj.data.users>1:
        # A linked duplicate shares its mesh: give this cloner its own, so the helper vertex
        # and group never land in the other objects using that mesh.
        obj.data=obj.data.copy()
    vg=obj.vertex_groups.get('sf_pin') or obj.vertex_groups.new(name='sf_pin')
    me=obj.data
    if len(me.vertices)==0:
        me.vertices.add(1);me.update();me['sf_pin_helper']=True
    if not any(g.group==vg.index for g in me.vertices[0].groups):vg.add([0],0.0,'REPLACE')


def remove_pin_carrier(obj):
    """Undo ensure_pin_carrier when cloth is switched off: drop the helper vertex and the group.
    Only removes what Studio Fields added. Operators only (undoable)."""
    if obj.type!='MESH':return
    me=obj.data
    if me.get('sf_pin_helper') and len(me.vertices)==1 and me.users==1:
        import bmesh
        bm=bmesh.new();bm.from_mesh(me);bm.verts.ensure_lookup_table()
        bmesh.ops.delete(bm,geom=list(bm.verts),context='VERTS');bm.to_mesh(me);bm.free();me.update()
        del me['sf_pin_helper']
    vg=obj.vertex_groups.get('sf_pin')
    if vg is not None:obj.vertex_groups.remove(vg)


def cloth_mask_layers(obj):
    """Cloth Simulation Amount layers with Fields: evaluated per vertex on the realized clones."""
    s=obj.sf
    if s.sim_native!='CLOTH' or s.sim_mute:return []
    return [i for i,e in enumerate(s.effects) if e.layer_type=='SIM' and e.sim_kind=='CLOTH' and e.enabled
            and any(l.kind=='FIELD' and l.field and l.enabled for l in e.fields)]


def clone_attributes(g,geometry,obj):
    """Public per-clone attributes for materials (Attribute node, type Instancer, or
    Geometry on realized cloners): sf_index = clone number, sf_random = stable 0-1."""
    index=g.node('GeometryNodeInputIndex').outputs[0]
    a=g.node('GeometryNodeStoreNamedAttribute','sf_index (for materials)',data_type='INT',domain='POINT')
    a.inputs['Name'].default_value='sf_index';g.feed(a.inputs['Geometry'],geometry);g.feed(a.inputs['Value'],index)
    rnd=g.node('FunctionNodeRandomValue','sf_random',data_type='FLOAT')
    rnd.inputs['Min'].default_value=0.0;rnd.inputs['Max'].default_value=1.0;g.feed(rnd.inputs['ID'],index)
    drive(rnd.inputs['Seed'],'default_value',obj,'sf.clone_seed')
    b=g.node('GeometryNodeStoreNamedAttribute','sf_random (for materials)',data_type='FLOAT',domain='POINT')
    b.inputs['Name'].default_value='sf_random';g.feed(b.inputs['Geometry'],a.outputs[0])
    g.feed(b.inputs['Value'],next(o for o in rnd.outputs if o.type=='VALUE' and getattr(o,'enabled',True)))
    return b.outputs[0]


def track_ready(owner,effect):
    return effect.track_target is not None and not source_cycle(owner,effect.track_target)


_CODE_HASH=None


def _code_hash():
    """Fingerprint of the addon's own code, so an addon update always forces fresh builds."""
    global _CODE_HASH
    if _CODE_HASH is None:
        import hashlib,os
        h=hashlib.md5()
        folder=os.path.dirname(__file__)
        for name in sorted(os.listdir(folder)):
            if name.endswith('.py'):
                with open(os.path.join(folder,name),'rb') as f:h.update(f.read())
        _CODE_HASH=h.hexdigest()
    return _CODE_HASH


_VOLATILE={'rna_type','needs_rebuild','axis_pending','sf_error','group','material_warning',
    'vp_mode','vp_axis','vp_position','vp_resolution','vp_points'}  # Value Preview is display only: never a rebuild


def _state(pg,depth=0):
    """Every setting of a property group, recursively. Any difference at all = rebuild."""
    out=[]
    for p in pg.bl_rna.properties:
        k=p.identifier
        if k in _VOLATILE or k.startswith('ui_'):continue
        try:v=getattr(pg,k)
        except Exception:continue
        if p.type=='POINTER':
            if v is None:out.append((k,None))
            elif isinstance(v,bpy.types.ID):out.append((k,v.name_full,v.as_pointer()))
            elif depth<4:out.append((k,_state(v,depth+1)))
        elif p.type=='COLLECTION':
            if depth<4:out.append((k,tuple(_state(i,depth+1) for i in v)))
        elif getattr(p,'is_array',False):out.append((k,tuple(v)))
        else:out.append((k,v))
    return tuple(out)


def cloner_signature(obj):
    import hashlib
    s=obj.sf
    parts=[_code_hash(),obj.name_full,_state(s),bpy.app.version,len(time_cache_frames(obj))]
    src=s.source
    if src is not None:
        mats=tuple(m.name_full if m else None for m in getattr(src.data,'materials',[])) if src.data is not None else ()
        parts.append((src.name_full,src.type,mats,_state(src.sf)))
    for l in s.effects:
        e=l.effector if l.layer_type=='EFFECTOR' else None
        if e is not None:
            es=e.sf
            # Not the effector's group name: a rebuilt group is swapped in automatically.
            parts.append((e.name_full,es.effector_type,es.effects[0].track_target.name_full if es.effects and es.effects[0].track_target else None,
                          time_active(e),es.effects[0].time_mode if es.effects else None,es.effects[0].rotation_space if es.effects else None))
        for f in l.fields:
            fo=f.field
            if fo is not None:parts.append((fo.name_full,fo.sf.kind,fo.sf.group.name_full if fo.sf.group else None,bool(fo.users_scene)))
    return hashlib.md5(repr(parts).encode('utf-8','replace')).hexdigest()


def build_cloner(obj,force=False):
    """Rebuild the cloner's graph - unless absolutely nothing about it changed since the last build."""
    if not force:
        tree=obj.sf.group
        try:
            same=(tree is not None and tree.get('sf_owner')==obj and len(tree.nodes)>0
                  and any(m.type=='NODES' and m.node_group==tree for m in obj.modifiers)
                  and tree.get('sf_sig')==cloner_signature(obj))
        except Exception:
            same=False
        if same:
            obj.sf.needs_rebuild=False
            return tree
    tree=_build_cloner(obj)
    try:
        if tree is not None:tree['sf_sig']=cloner_signature(obj)
    except (AttributeError,ReferenceError,RuntimeError,TypeError):
        pass
    return tree


def _build_cloner(obj):
    validate_source(obj)
    if obj.sf.clone_mode=='FRACTURE' or any(e.layer_type in {'BEND','TWIST','BULGE','TAPER','SHEAR'} for e in obj.sf.effects):
        from . import deform_layers
        return deform_layers.build(obj)
    s = obj.sf
    previous_tree = s.group
    tree = s.group
    if tree is not None and tree.get('sf_owner') != obj:
        tree = s.group = tree.copy()
    if tree is None:
        tree = s.group = new_tree(f'SF Cloner · {obj.name}')
        tree.is_modifier = True
    tree['sf_owner'] = obj
    tree['sf_cloner_version']=9
    if tree.animation_data:
        tree.animation_data_clear()
    tree.nodes.clear()
    g = Graph(tree)
    points,base_orientation,base_position=layout_points(g,obj)
    pos = g.node('GeometryNodeInputPosition').outputs['Position']
    move, rot, scale = (0.0,0.0,0.0), base_orientation, (1.0,1.0,1.0)
    preview_value = 0.0
    color_layers=[];sim_layers=[];grow_layers=[]
    for i, effect in enumerate(s.effects):
        if effect.layer_type=='COLOR' and effect.name=='Color / Material Offset':effect.name='Material Transition'
        current_position=g.vector('ADD',base_position,move)
        sample=choose_vector(g,g.scalar(obj,f'sf.effects[{i}].sample_current'),base_position,current_position)
        influence = blend_stack(g, obj, i, sample)
        selected=g.math('LESS_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',g.scalar(obj,'sf.active_effect'),i)),.1)
        preview_value=g.math('ADD',preview_value,g.math('MULTIPLY',selected,influence))
        prefix = f'sf.effects[{i}]'
        if effect.layer_type=='COLOR':
            color_layers.append((i,effect,f'_sf_material_{i}',influence));continue
        if effect.layer_type=='SIM':
            # No active Field = simulate everywhere.
            if effect.enabled and any(l.kind=='FIELD' and l.field and l.enabled for l in effect.fields):
                sim_layers.append((effect.sim_kind,influence))
            continue
        if effect.layer_type=='GROW':
            grow_layers.append(influence);continue
        if effect.layer_type=='EFFECTOR':
            if effector_ready(obj,effect):
                if effect.name!=effect.effector.name:effect.name=effect.effector.name
                dm,rot,factor=effector_apply(g,obj,influence,effect.effector,current_position,rot,count=g.scalar(obj,'sf.clone_total'))
                move=g.vector('ADD',move,dm);scale=g.vector('MULTIPLY',scale,factor)
            continue
        if effect.layer_type=='TRACK':
            if track_ready(obj,effect):
                delta,rot,factor=track_layer(g,obj,prefix,effect,current_position,rot,influence)
                move=g.vector('ADD',move,delta);scale=g.vector('MULTIPLY',scale,factor)
            continue
        if effect.layer_type=='MORPH':
            _,target_rotation,target_position=layout_points(g,obj,prefix,target=True)
            move=g.vector('ADD',move,g.vector('SCALE',g.vector('SUBTRACT',target_position,current_position),influence))
            blended=mix_rotation(g,influence,rot,target_rotation,'Shortest-path orientation blend')
            to_euler=g.node('FunctionNodeRotationToEuler')
            g.feed(to_euler.inputs[0],blended);rot=to_euler.outputs[0]
            continue
        dm,dr,factor=transform_offsets(g,obj,prefix,effect,influence)
        move=g.vector('ADD',move,dm);rot=compose_rotation(g,rot,dr,effect.rotation_space)
        scale = g.vector('MULTIPLY', scale, factor)
    # Animate on their own: each clone tumbles steadily on its own random axis.
    seconds=g.node('GeometryNodeInputSceneTime').outputs['Seconds']
    turns=g.math('MULTIPLY',g.math('MULTIPLY',g.math('MULTIPLY',g.scalar(obj,'sf.anim_spin'),g.scalar(obj,'sf.animate')),seconds),6.283185307)
    rot=compose_rotation(g,rot,g.vector('SCALE',random_vector(g,obj,'sf',4,seed='.anim_seed'),turns),'LOCAL')
    if s.source:
        source = g.node('GeometryNodeObjectInfo', 'Source geometry', transform_space='ORIGINAL')
        source.inputs['Object'].default_value = s.source
        source.inputs['As Instance'].default_value = False
        geometry = source.outputs['Geometry']
        available=list(dict.fromkeys(getattr(getattr(s.source,'data',None),'materials',None) or [])) or [None]
        if s.source.sf.kind=='DYNACURVE':
            ds=s.source.sf
            available=(list(dict.fromkeys(ds.dyna_mesh.data.materials)) or [None]) if ds.dyna_output=='WRAP' and ds.dyna_mesh else [ds.dyna_material]
    else:
        cube = g.node('GeometryNodeMeshCube', 'Default cube')
        size = g.scalar(obj, 'sf.cube_size')
        combine = g.node('ShaderNodeCombineXYZ')
        for socket in combine.inputs:
            g.feed(socket, size)
        g.feed(cube.inputs['Size'], combine.outputs[0])
        geometry = cube.outputs['Mesh']
        if s.wire_placeholder:
            wire=g.node('GeometryNodeMeshToCurve','Viewport placeholder edges');g.feed(wire.inputs['Mesh'],geometry)
            back=g.node('GeometryNodeCurveToMesh','Edges only, no render faces');g.feed(back.inputs['Curve'],wire.outputs[0]);geometry=back.outputs[0]
        available=[None]
    # Capture translation BEFORE any transform: moving instances must not change
    # their own field sampling positions during a single evaluation.
    capture = g.node('GeometryNodeCaptureAttribute', 'Rest-point translation', domain='POINT')
    capture.capture_items.new('VECTOR', 'Move')
    capture.capture_items.new('FLOAT', 'Influence')
    capture.capture_items.new('VECTOR','Rotation')
    capture.capture_items.new('VECTOR','Scale')
    identity=g.node('GeometryNodeStoreNamedAttribute','Stable clone identity',data_type='INT',domain='POINT')
    identity.inputs['Name'].default_value='_sf_clone_id'
    cloth_masks=cloth_mask_layers(obj)
    clone_points=clone_attributes(g,points.outputs['Points'],obj)
    if cloth_masks:
        # Rest frame of each clone, so cloth pin masks can be read per vertex on the layout.
        for name,value,kind in (('_sf_rest_center',base_position,'FLOAT_VECTOR'),('_sf_rest_rot',base_orientation,'FLOAT_VECTOR')):
            st=g.node('GeometryNodeStoreNamedAttribute','Clone rest frame',data_type=kind,domain='POINT');st.inputs['Name'].default_value=name
            g.feed(st.inputs['Geometry'],clone_points);g.feed(st.inputs['Value'],value);clone_points=st.outputs[0]
    g.feed(identity.inputs['Geometry'],clone_points)
    g.feed(identity.inputs['Value'],g.node('GeometryNodeInputIndex').outputs[0])
    g.feed(capture.inputs['Geometry'], identity.outputs['Geometry'])
    g.feed(capture.inputs['Move'], move)
    g.feed(capture.inputs['Rotation'],rot);g.feed(capture.inputs['Scale'],scale)
    g.feed(capture.inputs['Influence'], preview_value)
    store = g.node('GeometryNodeStoreNamedAttribute', 'Preview influence', data_type='FLOAT', domain='POINT')
    store.inputs['Name'].default_value = '_studio_fields_influence'
    g.feed(store.inputs['Geometry'], capture.outputs['Geometry'])
    g.feed(store.inputs['Value'], capture.outputs['Influence'])
    instance = g.node('GeometryNodeInstanceOnPoints')
    points_geometry=store.outputs['Geometry']
    for i,e,attribute,influence in color_layers:
        store_color=g.node('GeometryNodeStoreNamedAttribute','Per-clone material influence',data_type='FLOAT',domain='POINT')
        store_color.inputs['Name'].default_value=attribute;g.feed(store_color.inputs['Geometry'],points_geometry);g.feed(store_color.inputs['Value'],influence);points_geometry=store_color.outputs[0]
    # Simulation Amount (product) and Grow In (max) travel with each clone as attributes.
    # Each simulation has its own Field stack: 1 = free to simulate, 0 = held in place.
    amounts={'DYNAMICS':1.0,'SOFT_BODY':1.0,'CLOTH':1.0}
    for kind,v in sim_layers:amounts[kind]=g.math('MULTIPLY',amounts[kind],v)
    grow=None
    for v in grow_layers:grow=v if grow is None else g.math('MAXIMUM',grow,v)
    for name,value in (('_sf_simw',amounts['DYNAMICS']),('_sf_softw',amounts['SOFT_BODY']),('_sf_clothw',amounts['CLOTH']),('_sf_grow',grow)):
        if value is None:continue
        st=g.node('GeometryNodeStoreNamedAttribute','Simulation control',data_type='FLOAT',domain='POINT')
        st.inputs['Name'].default_value=name;g.feed(st.inputs['Geometry'],points_geometry);g.feed(st.inputs['Value'],value);points_geometry=st.outputs[0]
    g.feed(instance.inputs['Points'], points_geometry)
    timed,pick=clone_geometry(g,obj,base_position,g.node('GeometryNodeInputIndex').outputs[0],g.scalar(obj,'sf.clone_total'))
    if timed is not None:
        geometry=timed;instance.inputs['Pick Instance'].default_value=True;g.feed(instance.inputs['Instance Index'],pick)
    elif cloth_masks:
        loc=g.node('GeometryNodeStoreNamedAttribute','Vertex position inside its clone',data_type='FLOAT_VECTOR',domain='POINT');loc.inputs['Name'].default_value='_sf_local'
        g.feed(loc.inputs['Geometry'],geometry);g.feed(loc.inputs['Value'],g.node('GeometryNodeInputPosition').outputs[0]);geometry=loc.outputs[0]
    g.feed(instance.inputs['Instance'], geometry)
    g.feed(instance.inputs['Rotation'], capture.outputs['Rotation'])
    g.feed(instance.inputs['Scale'], capture.outputs['Scale'])
    translate = g.node('GeometryNodeTranslateInstances')
    translate.inputs['Local Space'].default_value = False
    g.feed(translate.inputs['Instances'], instance.outputs['Instances'])
    g.feed(translate.inputs['Translation'], capture.outputs['Move'])
    output_geometry=translate.outputs['Instances']
    if grow_layers:
        from .particles import read
        hide=g.node('GeometryNodeDeleteGeometry','Not grown yet',domain='INSTANCE')
        g.feed(hide.inputs['Geometry'],output_geometry);g.feed(hide.inputs['Selection'],g.math('LESS_THAN',read(g,'_sf_grow'),0.5))
        output_geometry=hide.outputs[0]
    if s.dyn_enabled:
        from . import dynamics
        output_geometry=dynamics.apply(g,obj,output_geometry)
    if color_layers and not (s.wire_placeholder and not s.source):
        from . import materials
        output_geometry=materials.apply(g,obj,output_geometry,[(i,e,a) for i,e,a,_ in color_layers],available)
    if s.wire_placeholder and not s.source:
        viewport_only=g.node('GeometryNodeSwitch','Placeholders never render',input_type='GEOMETRY')
        g.feed(viewport_only.inputs['Switch'],g.node('GeometryNodeIsViewport').outputs['Is Viewport']);g.feed(viewport_only.inputs['True'],output_geometry);output_geometry=viewport_only.outputs[0]
    if s.sim_native!='NONE' and not s.sim_mute:
        # Cloth / Soft Body run on the realized clones; 'sf_pin' holds clones the Simulation Amount keeps still.
        from .particles import read
        ctr=g.node('GeometryNodeStoreNamedAttribute','Clone centre',data_type='FLOAT_VECTOR',domain='INSTANCE');ctr.inputs['Name'].default_value='_sf_ctr'
        g.feed(ctr.inputs['Geometry'],output_geometry);g.feed(ctr.inputs['Value'],g.node('GeometryNodeInputPosition').outputs[0])
        cid=g.node('GeometryNodeStoreNamedAttribute','Clone id',data_type='INT',domain='INSTANCE');cid.inputs['Name'].default_value='_sf_cid'
        g.feed(cid.inputs['Geometry'],ctr.outputs[0]);g.feed(cid.inputs['Value'],g.node('GeometryNodeInputIndex').outputs[0]);ctr=cid
        real=g.node('GeometryNodeRealizeInstances','Clones as one mesh for cloth / soft body');g.feed(real.inputs['Geometry'],ctr.outputs[0])
        attr=g.node('GeometryNodeInputNamedAttribute','Simulation amount',data_type='FLOAT');attr.inputs['Name'].default_value='_sf_clothw' if s.sim_native=='CLOTH' else '_sf_softw'
        amount=g.math('ADD',g.math('MULTIPLY',attr.outputs['Attribute'],attr.outputs['Exists']),g.math('SUBTRACT',1.0,attr.outputs['Exists']))
        if cloth_masks:
            # Cloth: the Fields are read per VERTEX, like a Cinema 4D Vertex Map on a Cloth Belt,
            # so each sheet can be pinned at its centre and free at its edges.
            from .deform_layers import named,rotated
            current=g.node('GeometryNodeInputPosition').outputs[0]
            if timed is None:
                rest=g.vector('ADD',named(g,'_sf_rest_center'),rotated(g,named(g,'_sf_local'),named(g,'_sf_rest_rot')))
            else:rest=current  # cached Time Offset frames: masks follow the current shape
            amount=1.0
            for i in cloth_masks:
                sample=choose_vector(g,g.scalar(obj,f'sf.effects[{i}].sample_current'),rest,current)
                amount=g.math('MULTIPLY',amount,blend_stack(g,obj,i,sample))
        # Blender's cloth only pins with a real vertex group. Generated meshes have none, so join
        # the cloner's own (empty) mesh, which carries the 'sf_pin' group: Store Named Attribute
        # then writes into that vertex group instead of a plain attribute.
        if not any(i.item_type=='SOCKET' and i.in_out=='INPUT' and i.socket_type=='NodeSocketGeometry' for i in tree.interface.items_tree):
            tree.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry')
        # The helper vertex and group are made by the Cloth button (ensure_pin_carrier), inside
        # an undo step. Never edit the mesh here: this also runs from the background timer.
        own=g.node('NodeGroupInput','Cloner mesh: carries the sf_pin vertex group')
        join=g.node('GeometryNodeJoinGeometry','Give the clones the sf_pin vertex group')
        mark=g.node('GeometryNodeStoreNamedAttribute','Mark the helper vertex',data_type='BOOLEAN',domain='POINT');mark.inputs['Name'].default_value='_sf_helper'
        g.links.new(own.outputs[0],mark.inputs['Geometry']);mark.inputs['Value'].default_value=True
        g.links.new(mark.outputs[0],join.inputs[0]);g.links.new(real.outputs[0],join.inputs[0])
        pin=g.node('GeometryNodeStoreNamedAttribute','Pin group',data_type='FLOAT',domain='POINT');pin.inputs['Name'].default_value='sf_pin'
        g.feed(pin.inputs['Geometry'],join.outputs[0]);g.feed(pin.inputs['Value'],g.math('SUBTRACT',1.0,g.clamp(amount)))
        drop=g.node('GeometryNodeDeleteGeometry','Remove the helper vertex',domain='POINT')
        g.feed(drop.inputs['Geometry'],pin.outputs[0])
        helper=g.node('GeometryNodeInputNamedAttribute','Helper vertex?',data_type='BOOLEAN');helper.inputs['Name'].default_value='_sf_helper'
        g.feed(drop.inputs['Selection'],helper.outputs['Attribute'])
        output_geometry=drop.outputs[0]
        if s.sim_native=='SOFT_BODY':
            from . import simulations
            output_geometry=simulations.softbody(g,obj,output_geometry)
    out = g.node('NodeGroupOutput')
    if s.preview:
        realize = g.node('GeometryNodeRealizeInstances', 'Viewport preview only')
        g.feed(realize.inputs['Geometry'], output_geometry)
        material = g.node('GeometryNodeSetMaterial', 'Temporary preview material')
        material.inputs['Material'].default_value = preview_material()
        g.feed(material.inputs['Geometry'], realize.outputs['Geometry'])
        viewport = g.node('GeometryNodeIsViewport')
        switch = g.node('GeometryNodeSwitch', 'Never override final renders', input_type='GEOMETRY')
        g.feed(switch.inputs['Switch'], viewport.outputs['Is Viewport'])
        g.feed(switch.inputs['False'], output_geometry)
        g.feed(switch.inputs['True'], material.outputs['Geometry'])
        g.feed(out.inputs['Geometry'], switch.outputs[0])
    else:
        g.feed(out.inputs['Geometry'], output_geometry)
    mod = next((m for m in obj.modifiers if m.type == 'NODES' and (is_ours(m) or (m.node_group in {tree, previous_tree} and m.name.startswith(('Studio Fields · Grid','Studio Fields · Cloner'))))), None)
    if mod is None:
        mod = obj.modifiers.new('Studio Fields · Cloner', 'NODES')
        tag_modifier(mod)
    mod.node_group = tree
    tag_modifier(mod)
    obj.sf.needs_rebuild=False
    if s.wire_placeholder:
        obj.display_type='WIRE' if not s.source else 'TEXTURED';obj.color=(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['CLONER'],1)
    if s.source and s.manage_source:
        from . import scene_tools
        scene_tools.organize(s.source,bpy.context.scene,bpy.context.view_layer)
    from . import maintenance
    maintenance.prune(tree);maintenance.cleanup(obj)
    tree.update_tag()
    obj.update_tag()
    return tree



def preview_material():
    """Shared debug shader: generated geometry only, never source materials."""
    mat = next((m for m in bpy.data.materials if m.get('studio_fields_preview')), None)
    if mat:
        return mat
    mat = bpy.data.materials.new('Studio Fields · Influence Preview')
    mat['studio_fields_preview'] = True
    mat.diffuse_color = (0.06, 0.55, 0.9, 1.0)
    tree = ensure_material_nodes(mat)
    tree.nodes.clear()
    attr = tree.nodes.new('ShaderNodeAttribute')
    attr.attribute_name = '_studio_fields_influence'
    attr.location = (-440, 0)
    ramp = tree.nodes.new('ShaderNodeValToRGB')
    ramp.location = (-220, 0)
    ramp.color_ramp.elements[0].color = (0.025, 0.035, 0.065, 1.0)
    ramp.color_ramp.elements[1].color = (0.025, 0.65, 1.0, 1.0)
    ramp.color_ramp.elements.new(0.5).color = (1.0, 0.32, 0.025, 1.0)
    shader = tree.nodes.new('ShaderNodeBsdfPrincipled')
    shader.location = (40, 0)
    shader.inputs['Roughness'].default_value = 0.65
    shader.inputs['Emission Strength'].default_value = 0.12
    output = tree.nodes.new('ShaderNodeOutputMaterial')
    output.location = (240, 0)
    tree.links.new(attr.outputs['Fac'], ramp.inputs[0])
    tree.links.new(ramp.outputs['Color'], shader.inputs['Base Color'])
    tree.links.new(ramp.outputs['Color'], shader.inputs['Emission Color'])
    tree.links.new(shader.outputs[0], output.inputs['Surface'])
    return mat


def make_field(context, shape='BOX', location=None):
    mesh=bpy.data.meshes.new('SF '+shape.title()+' Display')
    obj = bpy.data.objects.new('SF ' + shape.title() + ' Field', mesh)
    context.collection.objects.link(obj)
    obj.sf.kind = 'FIELD'
    obj.sf.shape = shape
    obj.empty_display_type = 'SPHERE' if shape == 'SPHERE' else 'CUBE'
    obj.empty_display_size = 1.0
    obj.show_in_front = True
    obj.location = context.scene.cursor.location if location is None else location
    obj.scale = (3.0, 3.0, 3.0)
    build_field(obj)
    return obj


def make_cloner(context, location=None, layout='GRID', neutral=False):
    mesh = bpy.data.meshes.new('SF Cloner Host')
    obj = bpy.data.objects.new('SF Cloner', mesh)
    context.collection.objects.link(obj)
    obj.location = context.scene.cursor.location if location is None else location
    obj.sf.kind = 'CLONER'
    obj.sf.wire_placeholder=True;obj.sf.manage_source=True
    # No built-in layer: what clones do comes from effectors (Plain, Random, ...), like Cinema 4D.
    obj.sf.clone_mode=layout
    build_cloner(obj)
    return obj


EFFECTOR_DEFAULTS={'PLAIN':dict(translation=(0,0,1.0)),'RANDOM':dict(translation=(.5,.5,.5)),'STEP':dict(translation=(0,0,0),scale_delta=(0,0,0)),
    'TARGET':dict(translation=(0,0,0)),'FORMULA':dict(translation=(0,0,1.0))}
EFFECTOR_NAMES={'PLAIN':'Plain','RANDOM':'Random','STEP':'Step','TARGET':'Target','FORMULA':'Formula'}


def effector_mesh(kind):
    import math
    if kind=='TARGET':
        n=24;verts=[(0.5*math.cos(i/n*math.tau),0.5*math.sin(i/n*math.tau),0) for i in range(n)]+[(0,0,0),(0,0,0.8)]
        edges=[(i,(i+1)%n) for i in range(n)]+[(n,n+1)]
    elif kind=='FORMULA':
        n=32;verts=[(-0.6+1.2*i/(n-1),0,0.3*math.sin(i/(n-1)*math.tau)) for i in range(n)];edges=[(i,i+1) for i in range(n-1)]
    else:
        r=.3;verts=[(x,y,z) for z in (-r,r) for y in (-r,r) for x in (-r,r)]
        edges=[(i,j) for i in range(8) for j in range(i+1,8) if sum(a!=b for a,b in zip(verts[i],verts[j]))==1]
    mesh=bpy.data.meshes.new(EFFECTOR_NAMES[kind]+' Effector shape');mesh.from_pydata(verts,edges,[])
    return mesh


def make_effector(context,kind='PLAIN',location=None):
    obj=bpy.data.objects.new(EFFECTOR_NAMES[kind]+' Effector',effector_mesh(kind))
    context.collection.objects.link(obj)
    obj.location=context.scene.cursor.location if location is None else location
    obj.display_type='WIRE';obj.show_in_front=True;obj.hide_render=True
    obj.color=(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['EFFECT'],1)
    s=obj.sf;s.kind='EFFECTOR';s.effector_type=kind
    e=s.effects.add();e.name=obj.name;e.translation=(0,0,0)
    for key,value in EFFECTOR_DEFAULTS[kind].items():setattr(e,key,value)
    if kind=='TARGET':e.track_as_field=False;e.track_look=1.0;e.track_falloff=False
    s.needs_rebuild=False
    return obj


def link_problem(stack, field):
    """Why `field` can't go into this Field stack, or None if it can."""
    if field is None:return 'No such object'
    if field.sf.kind!='FIELD':return f'{field.name} is not a Field'
    owner=stack.id_data
    if not set(owner.users_scene).intersection(field.users_scene):return f'{field.name} is in another scene'
    if any(l.field==field for l in stack.fields):return f'{field.name} is already in this stack'
    return None


_SF={'count':None,'names':[]}


def sf_objects(refresh=False,extra=()):
    """Local objects that are Studio Fields tools (or carry a Studio Fields simulation).
    Walking bpy.data.objects is costly in big scenes, so the list is cached and refreshed when
    the object count changes or the caller asks (the timer does every half second)."""
    from . import updates
    c=updates.LAST_OBJECT_COUNT  # counted once per timer tick already (len() walks the list)
    count=c[0] if isinstance(c,tuple) else len(bpy.data.objects)
    if refresh or count!=_SF['count']:
        _SF['count']=count
        _SF['names']=[o.name for o in bpy.data.objects if not o.library and (o.sf.kind!='NONE' or o.sf.sim_native!='NONE')]
    for n in extra:  # just edited: may have become a tool since the last scan
        if n not in _SF['names']:
            o=bpy.data.objects.get(n)
            if o is not None and not o.library and (o.sf.kind!='NONE' or o.sf.sim_native!='NONE'):_SF['names'].append(n)
    out=[]
    for n in _SF['names']:
        o=bpy.data.objects.get(n)
        if o is not None and not o.library:out.append(o)
    return out


def upgrade_fields():
    """Fields built by an older build_field are flagged; auto_apply rebuilds them on the timer."""
    for obj in sf_objects():
        if obj.library or obj.sf.kind!='FIELD' or obj.sf.needs_rebuild:continue
        tree=obj.sf.group
        if tree is not None and tree.get('sf_field_version',0)<FIELD_VERSION:
            obj.sf.needs_rebuild=True


def upgrade_effectors():
    """Effectors made as Empties (0.20.0) become wire meshes, keeping settings and links."""
    from .maintenance import may_delete
    if not may_delete():return  # replaces objects: only on file load, never from the timer
    from .layers import copy_settings
    for old in [o for o in bpy.data.objects if o.sf.kind=='EFFECTOR' and o.type=='EMPTY' and not o.library]:
        kind=old.sf.effector_type
        new=bpy.data.objects.new(old.name,effector_mesh(kind))
        for c in old.users_collection:c.objects.link(new)
        new.matrix_world=old.matrix_world.copy();new.parent=old.parent
        new.display_type='WIRE';new.show_in_front=True;new.hide_render=True;new.color=old.color
        new.sf.kind='EFFECTOR';new.sf.effector_type=kind
        for e in old.sf.effects:copy_settings(e,new.sf.effects.add())
        users=effector_users(old)
        for c in users:
            for l in c.sf.effects:
                if l.layer_type=='EFFECTOR' and l.effector==old:l.effector=new
        name=old.name;bpy.data.objects.remove(old,do_unlink=True);new.name=name
        for c in users:build_cloner(c)


def gone(obj,owner=None):
    """Deleted, or no longer in any scene the owner is in."""
    if obj is None:return True
    try:
        scenes=set(obj.users_scene)
    except ReferenceError:return True
    if not scenes:return True
    return owner is not None and not scenes.intersection(owner.users_scene)


def purge_retired():
    from .maintenance import may_delete
    if not may_delete():return  # retired groups have no users; saving the file drops them
    for tree in [t for t in bpy.data.node_groups if t.get('sf_retired') and t.users==0]:
        try:bpy.data.node_groups.remove(tree)
        except (RuntimeError,ReferenceError):pass
    try:
        from . import fracture;fracture.purge()
    except Exception as exc:print('Studio Fields Fracture cleanup:',exc)


def prune_missing():
    """Deleting a guide (effector or Field) takes its effect away: drop its slots and rebuild."""
    from . import layers
    rebuild=set()
    for owner in [o for o in sf_objects() if o.sf.kind!='NONE' and o.users_scene]:
        s=owner.sf
        for e in s.effects:
            for j in reversed(range(len(e.fields))):
                l=e.fields[j]
                if l.kind=='FIELD' and gone(l.field,owner):
                    try:layers.remap_fields(e,layers.remove_mapping(len(e.fields),j))
                    except ValueError:pass
                    e.fields.remove(j);e.active_field=max(0,min(e.active_field,len(e.fields)-1));rebuild.add(owner)
        if s.kind=='CLONER':
            dead=[i for i,l in enumerate(s.effects) if l.layer_type=='EFFECTOR' and gone(l.effector,owner)]
            for i in reversed(dead):
                try:layers.remap(owner,{k:(None if k==i else k-1 if k>i else k) for k in range(len(s.effects))})
                except ValueError:continue
                s.effects.remove(i);rebuild.add(owner)
            a=max(0,min(s.active_effect,len(s.effects)-1))
            if s.active_effect!=a:s.active_effect=a  # writing the same value still fires its update and re-evaluates the cloner
    for owner in rebuild:
        from . import panel;panel.apply_object(owner)
    from . import particles
    return particles.prune_all() or bool(rebuild)


def link_effector(cloner,effector):
    if any(l.layer_type=='EFFECTOR' and l.effector==effector for l in cloner.sf.effects):return None
    link=cloner.sf.effects.add();link.layer_type='EFFECTOR';link.translation=(0,0,0);link.effector=effector;link.name=effector.name
    cloner.sf.active_effect=len(cloner.sf.effects)-1
    build_cloner(cloner)
    return link


def fit_layout(obj):
    """Start every layout tidy: counts that read well and spacing from the clone's real size,
    so clones sit side by side with a small gap instead of overlapping or floating apart."""
    import math
    s=obj.sf
    src=s.source
    if src is not None and src.type=='MESH' and len(src.data.vertices):
        bb=[v for v in src.bound_box];size=[max(c[i] for c in bb)-min(c[i] for c in bb) for i in range(3)]
    elif src is not None:size=list(src.dimensions)
    else:size=[s.cube_size]*3
    size=[max(v,1e-3) for v in size];big=max(size);gap=big*0.1
    step=[v+gap for v in size]
    s.spacing=1.0
    if s.clone_mode=='GRID':
        s.count_x,s.count_y,s.count_z=4,4,1;s.grid_step=step
    elif s.clone_mode=='HONEYCOMB':
        s.count_x,s.count_y,s.count_z=4,4,1;s.grid_step=step
    elif s.clone_mode=='LINEAR':
        s.clone_count=6;s.line_step=(step[0],0.0,0.0)
    elif s.clone_mode=='CURVE':
        s.clone_count=24
    elif s.clone_mode=='FRACTURE':
        pass
    elif s.clone_mode=='RADIAL':
        # inner edges must clear each other too, not just the centres
        s.clone_count=8;s.radial_radius=(big+gap)/(2*math.sin(math.pi/8))+big*0.5


def activate(context, obj):
    for item in context.selected_objects:
        try:
            if item is not None:item.select_set(False)
        except ReferenceError:pass  # removed during this operator
    obj.select_set(True)
    context.view_layer.objects.active = obj

def source_cycle(owner, candidate):
    """Reject self and indirect Studio Fields source dependencies before graph edits."""
    pending=[candidate];seen=set()
    while pending:
        obj=pending.pop()
        if obj==owner:return True
        if obj is None or obj.as_pointer() in seen:continue
        seen.add(obj.as_pointer())
        s=obj.sf
        if s.kind=='CLONER' and s.source:pending.append(s.source)
        if s.kind=='DYNACURVE':pending.extend(x for x in (s.dyna_mesh,s.dyna_source) if x)
        if obj.parent:pending.append(obj.parent)
        for m in obj.modifiers:
            tree=m.node_group if m.type=='NODES' else None
            if tree:
                for n in tree.nodes:
                    if n.bl_idname=='GeometryNodeObjectInfo' and n.inputs['Object'].default_value:
                        pending.append(n.inputs['Object'].default_value)
    return False

def validate_source(obj):
    if obj.sf.source and source_cycle(obj,obj.sf.source):
        raise ValueError('Cloner source creates a dependency cycle. Choose another object.')
