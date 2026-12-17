# SPDX-License-Identifier: GPL-3.0-or-later
"""Particle emitter built on a Geometry Nodes simulation zone, X-Particles style.

The emitter decides where, when and how particles are born. Everything that happens
after birth is a Modifier in the emitter's stack (gravity, turbulence, follow curve,
collide, colour over life...). Modifiers run top to bottom and each one has its own
Fields, so any of them can act only inside a region. Numbers are driven, so dragging
a slider never rebuilds the simulation.

The simulation runs in world space (particles stay behind when the emitter moves),
unless "Move with Emitter" is on.
"""
import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from .engine import Graph, new_tree, blend_stack, activate, ensure_material_nodes

PARTICLES_VERSION=3

# ---------------------------------------------------------------- modifier catalogue
# (key, label, icon, description, group)
PMODS=[
    ('GRAVITY','Gravity','FORCE_FORCE','Constant pull in one direction','Motion'),
    ('WIND','Wind','FORCE_WIND','Carry particles along at a set speed','Motion'),
    ('TURBULENCE','Turbulence','FORCE_TURBULENCE','Noise or curl-noise flow; push particles or make them follow it','Motion'),
    ('DRAG','Drag','FORCE_DRAG','Slow particles down','Motion'),
    ('LIMIT','Speed Limit','DRIVER_DISTANCE','Keep speed between a minimum and a maximum','Motion'),
    ('VORTEX','Vortex','FORCE_VORTEX','Swirl around an axis, pull in and lift','Motion'),
    ('ATTRACT','Attract','FORCE_MAGNETIC','Pull toward an object (negative pushes away)','Motion'),
    ('CURVE','Follow Curve','CON_FOLLOWPATH','Flow along curves inside a tube','Motion'),
    ('FOLLOW','Follow Geometry','SNAP_FACE','Pull particles onto a mesh surface and let them slide along it','Motion'),
    ('SEPARATE','Push Apart','STICKY_UVS_DISABLE','Keep particles from bunching up: each one pushes away from its nearest neighbour','Motion'),
    ('FLOCK','Flock','FORCE_BOID','Move together like birds or fish: stay close, match speed, keep a little room','Motion'),
    ('COLLIDE','Collide','MOD_PHYSICS','Bounce off a floor or a mesh','Contact'),
    ('KILL','Kill','X','Remove particles: random chance or when slow','Contact'),
    ('FREEZE','Freeze','FREEZE','Stop particles where its Fields reach','Contact'),
    ('STICKY','Sticky','PINNED','Particles that touch a mesh stick to it and ride along as it moves or deforms','Contact'),
    ('SPAWN','Spawn','PARTICLES','Make new particles when particles die, collide or reach an age','Contact'),
    ('COLOR','Color','COLOR','Colour by life, speed, random or a Field','Look'),
    ('SCALE','Scale','FULLSCREEN_ENTER','Size by life, speed, random or a Field','Look'),
    ('SPIN','Spin','DRIVER_ROTATIONAL_DIFFERENCE','Spin, or point along the direction of travel','Look'),
]
# Saved files store the enum's number: keep each kind's number for good, new kinds go at the end.
PMOD_NUM={k:n for n,k in enumerate(('GRAVITY','WIND','TURBULENCE','DRAG','LIMIT','VORTEX','ATTRACT','CURVE','FOLLOW','COLLIDE','KILL','FREEZE','STICKY','COLOR','SCALE','SPIN','SPAWN','SEPARATE','FLOCK'))}
PMOD_ITEMS=[(k,l,d,PMOD_NUM[k]) for k,l,_,d,_ in PMODS]
PMOD_LABEL={k:l for k,l,_,_,_ in PMODS}
LOOK_ONLY={'COLOR','SCALE'}
DEFAULTS={
    'GRAVITY':dict(p_amount=9.8),
    'WIND':dict(p_amount=2.0,p_rate=1.0),
    'TURBULENCE':dict(p_amount=1.0,p_scale=1.0,p_detail=1.0,p_speed=0.5,p_curl=True,p_rate=2.0),
    'DRAG':dict(p_amount=0.5),
    'LIMIT':dict(p_min=0.0,p_amount=5.0),
    'VORTEX':dict(p_amount=3.0,p_pull=1.0,p_lift=0.0),
    'ATTRACT':dict(p_amount=3.0),
    'CURVE':dict(p_amount=2.0,p_pull=4.0,p_radius=0.05,p_rate=4.0,p_resolution=128),
    'COLLIDE':dict(p_height=0.0,p_bounce=0.4,p_friction=0.1),
    'KILL':dict(p_amount=1.0,p_min=0.05),
    'FREEZE':dict(),
    'FOLLOW':dict(p_amount=3.0,p_rate=4.0,p_height=0.0,p_radius=0.0,p_resolution=4096),
    'SPAWN':dict(),
    'SEPARATE':dict(p_amount=4.0,p_radius=0.2),
    'FLOCK':dict(p_amount=1.0,p_rate=2.0,p_pull=3.0,p_radius=1.0),
    'STICKY':dict(p_amount=1.0,p_min=0.0,p_height=0.02),
    'COLOR':dict(p_color=(1.0,0.45,0.1,1.0)),
    'SCALE':dict(p_amount=5.0),
    'SPIN':dict(p_amount=0.5,p_random=0.5),
}


def _icons():
    try:return set(bpy.types.UILayout.bl_rna.functions['label'].parameters['icon'].enum_items.keys())
    except Exception:return set()


_ICONS=None


def pmod_icon(key):
    """Addon icon name for a modifier type (drawn from icon_set.py)."""
    return 'PM_'+key if key in PMOD_LABEL else 'PMODIFIER'


MOTION={'GRAVITY','WIND','TURBULENCE','DRAG','LIMIT','VORTEX','ATTRACT','CURVE','FOLLOW','SEPARATE','FLOCK'}


# ---------------------------------------------------------------- starting points ("looks")
# Each look only fills in the emitter and its modifier stack. Everything stays editable.
LOOKS={
    'NONE':(dict(emit_rate=200,emit_speed=0.3,emit_speed_random=0.1,emit_spread=0.35,emit_life=2.0,emit_life_random=0.3,emit_size=0.03,
                 emit_size_random=0.5,emit_grow=0.15,emit_shrink=0.25,emit_shape='POINT',emit_glow=0.0,emit_direction='NORMAL'),[]),
    'BUBBLES':(dict(emit_rate=600,emit_speed=0.05,emit_speed_random=0.02,emit_spread=0.6,emit_life=2.5,emit_life_random=0.4,emit_size=0.025,
                    emit_size_random=0.7,emit_grow=0.2,emit_shrink=0.15,emit_shape='SPHERE',emit_glow=0.0,emit_direction='NORMAL'),
               [dict(pmod='GRAVITY',p_amount=0.8,p_dir=(0,0,1)),dict(pmod='TURBULENCE',p_amount=0.6,p_scale=0.16,p_curl=False),dict(pmod='DRAG',p_amount=0.6)]),
    'SPARKS':(dict(emit_rate=900,emit_speed=1.5,emit_speed_random=0.8,emit_spread=0.6,emit_life=0.7,emit_life_random=0.5,emit_size=0.008,
                   emit_size_random=0.5,emit_grow=0.0,emit_shrink=0.6,emit_shape='SPHERE',emit_glow=8.0,emit_direction='NORMAL'),
              [dict(pmod='GRAVITY',p_amount=9.8,p_dir=(0,0,-1)),dict(pmod='DRAG',p_amount=0.8),dict(pmod='TURBULENCE',p_amount=0.2,p_scale=0.1,p_curl=False),
               dict(pmod='COLOR',p_color_mode='LIFE',ramp=[(0.0,(1,0.95,0.7,1)),(0.4,(1,0.45,0.08,1)),(1.0,(0.5,0.04,0.0,1))])]),
    'DUST':(dict(emit_rate=1500,emit_speed=0.15,emit_speed_random=0.1,emit_spread=1.0,emit_life=3.0,emit_life_random=0.5,emit_size=0.006,
                 emit_size_random=0.6,emit_grow=0.1,emit_shrink=0.5,emit_shape='CUBE',emit_glow=0.0,emit_direction='NORMAL'),
            [dict(pmod='GRAVITY',p_amount=0.3,p_dir=(0,0,-1)),dict(pmod='TURBULENCE',p_amount=0.8,p_scale=0.3,p_curl=True,p_turb_mode='FORCE'),dict(pmod='DRAG',p_amount=1.5)]),
    'FOUNTAIN':(dict(emit_rate=300,emit_speed=3.0,emit_speed_random=0.4,emit_spread=0.2,emit_life=2.0,emit_life_random=0.2,emit_size=0.03,
                     emit_size_random=0.4,emit_grow=0.1,emit_shrink=0.2,emit_shape='SPHERE',emit_glow=0.0,emit_direction='AXIS',emit_axis=(0,0,1)),
                [dict(pmod='GRAVITY',p_amount=9.8,p_dir=(0,0,-1)),dict(pmod='DRAG',p_amount=0.1)]),
}
PRESETS=LOOKS
PRESET_ITEMS=[('NONE','Blank','Empty modifier stack: particles fly straight. Add modifiers yourself'),('BUBBLES','Bubbles','Starts with Gravity up, Turbulence and Drag'),
              ('SPARKS','Sparks','Starts with Gravity, Drag, Turbulence and Color over life'),('DUST','Dust','Starts with light Gravity, curl Turbulence and strong Drag'),
              ('FOUNTAIN','Fountain','Starts with an upward cone, Gravity and Drag')]


# ---------------------------------------------------------------- materials
def particle_material(preset):
    if preset=='NONE':preset=None
    key='sf_particle_'+(preset or 'DEFAULT').lower()
    mat=next((m for m in bpy.data.materials if m.get(key)),None)
    if mat and mat.get('sf_particle_v')==2:return mat
    if mat is None:mat=bpy.data.materials.new('Studio Fields · '+(preset or 'Particle').title());mat[key]=True
    mat['sf_particle_v']=2
    bs=ensure_material_nodes(mat).nodes.get('Principled BSDF')
    if bs:
        if preset=='BUBBLES':
            bs.inputs['Base Color'].default_value=(.82,.93,1,1);bs.inputs['Roughness'].default_value=.04
            bs.inputs['Transmission Weight'].default_value=0.0;bs.inputs['Alpha'].default_value=.35
            bs.inputs['Coat Weight'].default_value=1.0;bs.inputs['Coat Roughness'].default_value=.02
            bs.inputs['Emission Color'].default_value=(.6,.8,1,1);bs.inputs['Emission Strength'].default_value=.25
            mat.surface_render_method='DITHERED';mat.diffuse_color=(.75,.88,1,.5)
        elif preset=='SPARKS':
            bs.inputs['Base Color'].default_value=(1,.4,.05,1);bs.inputs['Emission Color'].default_value=(1,.45,.08,1);bs.inputs['Emission Strength'].default_value=12;mat.diffuse_color=(1,.5,.1,1)
        else:
            bs.inputs['Base Color'].default_value=(.75,.72,.68,1);bs.inputs['Roughness'].default_value=.8
    return mat


def color_material():
    """One shared material that shows each particle's own colour (attribute sf_color) and glow (sf_glow)."""
    mat=next((m for m in bpy.data.materials if m.get('sf_particle_color')),None)
    if mat and mat.get('sf_particle_v')==3:return mat
    if mat is None:mat=bpy.data.materials.new('Studio Fields · Particle Color');mat['sf_particle_color']=True
    mat['sf_particle_v']=3
    nt=ensure_material_nodes(mat)
    for n in list(nt.nodes):
        if n.bl_idname not in {'ShaderNodeBsdfPrincipled','ShaderNodeOutputMaterial'}:nt.nodes.remove(n)
    bs=nt.nodes.get('Principled BSDF')
    if bs is None:return mat
    try:mat.surface_render_method='BLENDED'  # soft haze, not grainy dither
    except (AttributeError,TypeError,ValueError):pass
    def attr(name,kind,y):
        n=nt.nodes.new('ShaderNodeAttribute');n.attribute_name=name;n.attribute_type=kind;n.location=(-700,y);return n
    cg=attr('sf_color','GEOMETRY',0);ci=attr('sf_color','INSTANCER',-180)
    gg=attr('sf_glow','GEOMETRY',-360);gi=attr('sf_glow','INSTANCER',-540)
    add=nt.nodes.new('ShaderNodeVectorMath');add.operation='ADD';add.location=(-450,-60)
    nt.links.new(cg.outputs['Color'],add.inputs[0]);nt.links.new(ci.outputs['Color'],add.inputs[1])
    glow=nt.nodes.new('ShaderNodeMath');glow.operation='ADD';glow.location=(-450,-400)
    nt.links.new(gg.outputs['Fac'],glow.inputs[0]);nt.links.new(gi.outputs['Fac'],glow.inputs[1])
    nt.links.new(add.outputs[0],bs.inputs['Base Color']);nt.links.new(add.outputs[0],bs.inputs['Emission Color'])
    nt.links.new(glow.outputs[0],bs.inputs['Emission Strength'])
    # Opacity (sf_alpha): see-through dust and fade-outs.
    ag=attr('sf_alpha','GEOMETRY',-720);ai=attr('sf_alpha','INSTANCER',-900)
    alpha=nt.nodes.new('ShaderNodeMath');alpha.operation='ADD';alpha.location=(-450,-760);alpha.use_clamp=True
    nt.links.new(ag.outputs['Fac'],alpha.inputs[0]);nt.links.new(ai.outputs['Fac'],alpha.inputs[1])
    nt.links.new(alpha.outputs[0],bs.inputs['Alpha'])
    bs.inputs['Roughness'].default_value=.5
    return mat


# ---------------------------------------------------------------- over-life curves and ramps
def _uid(effect):
    if not effect.p_uid:
        import uuid;effect.p_uid=uuid.uuid4().hex[:10]
    return effect.p_uid


def ramp_group(effect,create=True):
    """A tiny node group holding this modifier's colour ramp. The panel edits it directly,
    and the simulation references it, so ramp edits show up live without a rebuild."""
    if not effect.p_uid and not create:return None
    name='.SF Ramp · '+_uid(effect)
    ng=bpy.data.node_groups.get(name)
    if ng is not None or not create:return ng
    ng=bpy.data.node_groups.new(name,'GeometryNodeTree');ng.use_fake_user=True;ng['studio_fields_helper']=True
    ng.interface.new_socket(name='Factor',in_out='INPUT',socket_type='NodeSocketFloat')
    ng.interface.new_socket(name='Color',in_out='OUTPUT',socket_type='NodeSocketColor')
    gi=ng.nodes.new('NodeGroupInput');go=ng.nodes.new('NodeGroupOutput');r=ng.nodes.new('ShaderNodeValToRGB');r.name='Ramp'
    gi.location=(-300,0);go.location=(300,0)
    ng.links.new(gi.outputs[0],r.inputs[0]);ng.links.new(r.outputs[0],go.inputs[0])
    c=tuple(effect.p_color)
    r.color_ramp.elements[0].color=(1,1,1,1);r.color_ramp.elements[1].color=c
    return ng


def set_ramp(effect,stops):
    ng=ramp_group(effect);r=ng.nodes['Ramp'].color_ramp
    while len(r.elements)>1:r.elements.remove(r.elements[-1])
    r.elements[0].position=stops[0][0];r.elements[0].color=stops[0][1]
    for pos,col in stops[1:]:
        e=r.elements.new(pos);e.color=col


def curve_group(effect,create=True):
    if not effect.p_uid and not create:return None
    name='.SF Curve · '+_uid(effect)
    ng=bpy.data.node_groups.get(name)
    if ng is not None or not create:return ng
    ng=bpy.data.node_groups.new(name,'GeometryNodeTree');ng.use_fake_user=True;ng['studio_fields_helper']=True
    ng.interface.new_socket(name='Factor',in_out='INPUT',socket_type='NodeSocketFloat')
    ng.interface.new_socket(name='Value',in_out='OUTPUT',socket_type='NodeSocketFloat')
    gi=ng.nodes.new('NodeGroupInput');go=ng.nodes.new('NodeGroupOutput');c=ng.nodes.new('ShaderNodeFloatCurve');c.name='Curve'
    gi.location=(-300,0);go.location=(300,0)
    ng.links.new(gi.outputs[0],sock(c,'Value'));ng.links.new(c.outputs[0],go.inputs[0])
    cm=c.mapping;crv=cm.curves[0]
    crv.points[0].location=(0.0,1.0);crv.points[1].location=(1.0,0.0)
    cm.update()
    return ng


HELPER_PREFIXES=('.SF Ramp · ','.SF Curve · ')


def repair_uids(objects=None):
    """Shift+D / Alt+D copies a modifier's p_uid, so the copy would edit the original's ramp
    and curve. The newer copy (higher session_uid) gets its own id and its own copies of the
    helpers, and the emitters using it rebuild to read them. Runs on the timer when objects
    were added and after a file load. Returns the modifiers that got a new id."""
    if objects is None:
        from .engine import sf_objects;objects=sf_objects()
    pool=[o for o in objects if o.library is None and o.sf.kind=='PMODIFIER' and o.sf.effects and o.sf.effects[0].p_uid]
    seen=set();changed=[]
    for m in sorted(pool,key=lambda o:o.session_uid):
        e=m.sf.effects[0]
        if e.p_uid not in seen:seen.add(e.p_uid);continue
        old=(ramp_group(e,False),curve_group(e,False))
        e.p_uid='';_uid(e)
        for ng,prefix in zip(old,HELPER_PREFIXES):
            if ng is None:continue
            c=ng.copy();c.name=prefix+e.p_uid;c.use_fake_user=True
        changed.append(m)
    for u in {u for m in changed for u in modifier_users(m)}:
        build(u,force=True)  # its graph still points at the original's helpers
    return changed


# ---------------------------------------------------------------- small node helpers
def sock(node,name,kind=None,out=False):
    for s in (node.outputs if out else node.inputs):
        if s.name==name and (kind is None or s.type==kind) and getattr(s,'is_available',True):return s
    for s in (node.outputs if out else node.inputs):
        if s.name==name and (kind is None or s.type==kind):return s
    raise KeyError(name)


def rand(g,kind,lo,hi,seed,ident=None,label=''):
    n=g.node('FunctionNodeRandomValue',label,data_type=kind)
    t={'FLOAT':'VALUE','FLOAT_VECTOR':'VECTOR','INT':'INT'}[kind]
    if not isinstance(seed,bpy.types.NodeSocket):seed=int(seed)
    if ident is not None and not isinstance(ident,bpy.types.NodeSocket):ident=int(ident)
    g.feed(sock(n,'Min',t),lo);g.feed(sock(n,'Max',t),hi);g.feed(sock(n,'Seed','INT'),seed)
    if ident is not None:g.feed(sock(n,'ID','INT'),ident)
    return sock(n,'Value',t,out=True)


def store(g,geometry,name,value,kind='FLOAT'):
    n=g.node('GeometryNodeStoreNamedAttribute','Store '+name,data_type=kind,domain='POINT')
    n.inputs['Name'].default_value=name;g.feed(n.inputs['Geometry'],geometry);g.feed(n.inputs['Value'],value)
    return n.outputs[0]


def read(g,name,kind='FLOAT'):
    n=g.node('GeometryNodeInputNamedAttribute','Read '+name,data_type=kind);n.inputs['Name'].default_value=name
    return n.outputs['Attribute']


def delete(g,geometry,selection,domain='POINT'):
    n=g.node('GeometryNodeDeleteGeometry','Delete',domain=domain);g.feed(n.inputs['Geometry'],geometry);g.feed(n.inputs['Selection'],selection)
    return n.outputs[0]


def join(g,*parts):
    n=g.node('GeometryNodeJoinGeometry')
    for p in reversed(parts):g.feed(n.inputs[0],p)
    return n.outputs[0]


def count(g,geometry,component='POINTCLOUD'):
    n=g.node('GeometryNodeAttributeDomainSize',component=component);g.feed(n.inputs['Geometry'],geometry)
    return n.outputs['Point Count']


def smoothstep(g,x):
    return g.math('MULTIPLY',g.math('MULTIPLY',x,x),g.math('SUBTRACT',3.0,g.math('MULTIPLY',2.0,x)))


def combine(g,x=0.0,y=0.0,z=0.0):
    n=g.node('ShaderNodeCombineXYZ');g.feed(n.inputs[0],x);g.feed(n.inputs[1],y);g.feed(n.inputs[2],z)
    return n.outputs[0]


def separate(g,v):
    n=g.node('ShaderNodeSeparateXYZ');g.feed(n.inputs[0],v)
    return n.outputs[0],n.outputs[1],n.outputs[2]


def mix(g,a,b,f):
    """a + (b-a)*f for scalars."""
    return g.math('ADD',a,g.math('MULTIPLY',g.math('SUBTRACT',b,a),f))


def vmix(g,a,b,f):
    return g.vector('ADD',a,g.vector('SCALE',g.vector('SUBTRACT',b,a),f))


def cmix(g,a,b,f):
    n=g.node('ShaderNodeMix','Colour mix',data_type='RGBA')
    g.feed(sock(n,'Factor','VALUE'),f);g.feed(sock(n,'A','RGBA'),a);g.feed(sock(n,'B','RGBA'),b)
    return sock(n,'Result','RGBA',out=True)


def sample_index(g,geometry,value,index,kind='FLOAT_VECTOR'):
    t={'FLOAT':'VALUE','FLOAT_VECTOR':'VECTOR','FLOAT_COLOR':'RGBA','INT':'INT'}[kind]
    n=g.node('GeometryNodeSampleIndex','Sample',data_type=kind,domain='POINT')
    g.feed(n.inputs['Geometry'],geometry);g.feed(sock(n,'Value',t),value);g.feed(n.inputs['Index'],index)
    return sock(n,'Value',t,out=True)


def unit_random(g,seed,ident,salt):
    """Uniformly distributed random direction (per point)."""
    z=g.math('SUBTRACT',g.math('MULTIPLY',rand(g,'FLOAT',0.0,1.0,g.math('ADD',seed,salt),ident),2.0),1.0)
    a=g.math('MULTIPLY',rand(g,'FLOAT',0.0,6.2831853,g.math('ADD',seed,salt+1),ident),1.0)
    r=g.math('SQRT',g.math('MAXIMUM',g.math('SUBTRACT',1.0,g.math('MULTIPLY',z,z)),0.0))
    return combine(g,g.math('MULTIPLY',r,g.math('COSINE',a)),g.math('MULTIPLY',r,g.math('SINE',a)),z)


def noise(g,q,w,detail):
    n=g.node('ShaderNodeTexNoise','Turbulence',noise_dimensions='4D');n.inputs['Scale'].default_value=1.0
    g.feed(n.inputs['Vector'],q);g.feed(n.inputs['W'],w);g.feed(n.inputs['Detail'],detail)
    return n.outputs['Color']


def noise_kind(e):
    """The modifier's noise type. Files from before the type list only stored the Curl switch."""
    if e.is_property_set('p_noise_type'):return e.p_noise_type
    return 'CURL' if e.p_curl else 'SIMPLEX'


def turbulence_vector(g,obj,path,e,pos,seconds):
    """A -1..1 flow vector at pos, shaped by the modifier's noise type (noise_types.py)."""
    from .noise_types import flow
    P=lambda name,expr='v':g.scalar(obj,path+'.'+name,expr)
    scale=P('p_scale','1/max(v,0.001)');kind=noise_kind(e)
    out=flow(g,kind,pos,seconds,scale,detail=P('p_detail'),speed=P('p_speed'))
    # Fine layers: smaller copies of the same flow, each sampled at its own size so its
    # curls keep their detail (one noise with more octaves blurs the smallest ones away).
    for k in range(1,max(1,e.p_layers)):
        sk=g.math('DIVIDE',scale,g.math('POWER',P('p_layer_size'),float(k)))
        fk=flow(g,kind,pos,seconds,sk,detail=P('p_detail'),speed=g.math('MULTIPLY',P('p_speed'),1+0.6*k),seed=17.3*k)
        out=g.vector('ADD',out,g.vector('SCALE',fk,g.math('POWER',P('p_layer_strength'),float(k))))
    return out


def links(obj):
    """(layer index, layer, modifier object, its settings) for each modifier this emitter uses, top to bottom."""
    out=[]
    for i,l in enumerate(obj.sf.effects):
        if i==0 or l.layer_type!='PMOD':continue
        m=l.p_modifier
        try:
            if m is None or m.sf.kind!='PMODIFIER' or not m.sf.effects or not m.users_scene:continue
        except ReferenceError:continue
        out.append((i,l,m,m.sf.effects[0]))
    return out


def modifier_users(m):
    return [o for o in bpy.data.objects if o.sf.kind=='EMITTER' and any(l.layer_type=='PMOD' and l.p_modifier==m for l in o.sf.effects)]


# ---------------------------------------------------------------- build
def signature(obj):
    import hashlib
    from .engine import _code_hash,_state
    s=obj.sf
    parts=[_code_hash(),obj.name_full,_state(s),bpy.app.version,PARTICLES_VERSION]
    if s.emit_forces:
        from . import forces
        parts.append(tuple((f.name_full,f.sf.force_type,f.sf.group.name_full if f.sf.group else None) for f in forces.scene_forces(obj)))
    def fields(e):
        for f in e.fields:
            fo=f.field
            if fo is not None:parts.append((fo.name_full,fo.sf.kind,fo.sf.group.name_full if fo.sf.group else None,bool(fo.users_scene)))
    for e in s.effects:fields(e)
    for i,l,m,e in links(obj):
        parts.append((i,m.name_full,_state(m.sf),bool(ramp_group(e,False)),bool(curve_group(e,False))));fields(e)
    return hashlib.md5(repr(parts).encode('utf-8','replace')).hexdigest()


def migrate(obj):
    """Bring older emitters up to date, once.
    v1: built-in gravity, turbulence and drag become modifiers (and keep moving with the emitter).
    v2: modifiers stored inside the emitter become modifier objects, in the same order."""
    s=obj.sf
    v=obj.get('sf_particles_v',0)
    if v>=PARTICLES_VERSION or not obj.users_scene:return  # deleted emitters are left alone
    obj['sf_particles_v']=PARTICLES_VERSION
    if not s.effects:s.effects.add().name='Birth mask'
    if v==2:
        _objects_from_layers(obj);return
    s.emit_local=True
    import math
    if abs(s.emit_gravity)>1e-6:
        add_modifier(obj,'GRAVITY',p_amount=abs(s.emit_gravity),p_dir=(0,0,1 if s.emit_gravity>0 else -1))
    if s.emit_turbulence>1e-6:
        add_modifier(obj,'TURBULENCE',p_amount=s.emit_turbulence,p_scale=s.emit_turbulence_scale/5.0,p_curl=False,p_speed=0.5)
    if s.emit_drag>1e-6:add_modifier(obj,'DRAG',p_amount=s.emit_drag)
    if s.emit_speed_random>0:
        s.emit_spread=min(math.atan2(s.emit_speed_random,max(abs(s.emit_speed),1e-3)),math.pi/2)
    s.emit_gravity=0.0;s.emit_turbulence=0.0;s.emit_drag=0.0


def build(obj,mod=None,force=False):
    s=obj.sf
    migrate(obj)
    mine=[m for m in obj.modifiers if m.type=='NODES' and (m.name.startswith('Studio Fields · Particles') or (s.group is not None and m.node_group==s.group))]
    mod=mod or (mine[0] if mine else None)
    for extra in mine:
        if extra!=mod:obj.modifiers.remove(extra)  # one simulation per emitter
    if mod is None:
        mod=obj.modifiers.new('Studio Fields · Particles','NODES')
    tree=s.group
    if tree is not None and tree.get('sf_owner')!=obj:tree=s.group=tree.copy()
    if not force and tree is not None and mod.node_group==tree and len(tree.nodes)>0:
        try:
            if tree.get('sf_sig')==signature(obj):
                s.needs_rebuild=False;return mod
        except (AttributeError,ReferenceError,RuntimeError,TypeError):pass
    if tree is None:
        tree=s.group=new_tree('SF Particles · '+obj.name)
        tree.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry');tree.is_modifier=True
    tree['sf_owner']=obj;tree['sf_particles_version']=PARTICLES_VERSION
    mod.node_group=tree
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=Graph(tree)
    _build(g,obj)
    from . import maintenance
    maintenance.prune(tree);s.needs_rebuild=False;tree.update_tag();obj.update_tag()
    try:tree['sf_sig']=signature(obj)
    except (AttributeError,ReferenceError,RuntimeError,TypeError):pass
    return mod


class _ParticleCtx:
    """Shared graph-building context for one emitter's simulation tree."""

    def __init__(self, g, obj, sim_in, sim_out):
        self.g = g
        self.obj = obj
        self.s = obj.sf
        self.world = not self.s.emit_local
        self.space = 'ORIGINAL' if self.world else 'RELATIVE'
        time = g.node('GeometryNodeInputSceneTime')
        self.frame = time.outputs['Frame']
        self.seconds = time.outputs['Seconds']
        self.dt = sim_in.outputs['Delta Time']
        self.prev = sim_in.outputs['Geometry']
        self._xform_cache = {}
        self._frames = {}

        if self.world:
            me = g.node('GeometryNodeObjectInfo', 'Emitter transform', transform_space='ORIGINAL')
            g.feed(me.inputs['Object'], g.node('GeometryNodeSelfObject').outputs[0])
            self.M = me.outputs['Transform']
            inv = g.node('FunctionNodeInvertMatrix')
            g.feed(inv.inputs[0], self.M)
            self.Minv = inv.outputs['Matrix']
            self.origin = me.outputs['Location']
            sim_out.state_items.new('VECTOR', 'Emitter location')
            sim_out.state_items.new('INT', 'Emitter seen')
            sim_out.state_items.new('MATRIX', 'Emitter transform')
            was = sim_in.outputs['Emitter location']
            seen = sim_in.outputs['Emitter seen']
            sw = g.node('GeometryNodeSwitch', 'Last transform', input_type='MATRIX')
            g.feed(sw.inputs['Switch'], g.math('GREATER_THAN', seen, 0.5))
            g.feed(sw.inputs['False'], self.M)
            g.feed(sw.inputs['True'], sim_in.outputs['Emitter transform'])
            self.M_prev = sw.outputs[0]
            self.em_vel = g.vector(
                'SCALE',
                g.vector('SUBTRACT', self.origin, was),
                g.math('DIVIDE', g.math('GREATER_THAN', seen, 0.5), g.math('MAXIMUM', self.dt, 1e-6)),
            )
        else:
            self.M = self.Minv = self.M_prev = self.em_vel = None
            self.origin = (0.0, 0.0, 0.0)

        self.pos = g.node('GeometryNodeInputPosition').outputs[0]
        self.lpos = self.to_local(self.pos)
        self.vel = read(g, 'velocity', 'FLOAT_VECTOR')
        self.pid = read(g, 'sf_id', 'INT')
        self.inv_mass = g.math('DIVIDE', 1.0, g.math('MAXIMUM', g.math('ADD', read(g, 'sf_mass1'), 1.0), 0.01))

    def P(self, name, expr='v'):
        return self.g.scalar(self.obj, 'sf.' + name, expr)

    def _xform(self, kind, v, m, label):
        if m is None:
            return v
        key = (kind, self.g._key(v), id(m))
        if key not in self._xform_cache:
            n = self.g.node(kind, label)
            self.g.feed(n.inputs[0], v)
            self.g.feed(n.inputs[1], m)
            self._xform_cache[key] = n.outputs[0]
        return self._xform_cache[key]

    def to_world(self, v):
        return self._xform('FunctionNodeTransformPoint', v, self.M, 'To world')

    def to_world_dir(self, v):
        return self._xform('FunctionNodeTransformDirection', v, self.M, 'To world (direction)')

    def to_local(self, v):
        return self._xform('FunctionNodeTransformPoint', v, self.Minv, 'To emitter space')

    def to_local_dir(self, v):
        return self._xform('FunctionNodeTransformDirection', v, self.Minv, 'To emitter space (direction)')

    def obj_info(self, o, label, geometry=True):
        n = self.g.node('GeometryNodeObjectInfo', label, transform_space=self.space)
        n.inputs['Object'].default_value = o
        n.inputs['As Instance'].default_value = False
        return n

    def geometry_of(self, info):
        if not self.world:
            return info.outputs['Geometry']
        tg = self.g.node('GeometryNodeTransform', 'To world')
        self.g.feed(tg.inputs['Geometry'], info.outputs['Geometry'])
        tg.inputs['Mode'].default_value = 'Matrix'
        self.g.feed(tg.inputs['Transform'], info.outputs['Transform'])
        return tg.outputs[0]

    def frame_of(self, m):
        if m.name_full not in self._frames:
            self._frames[m.name_full] = self.obj_info(m, 'Modifier · ' + m.name)
        return self._frames[m.name_full]

    def axis_of(self, m, z):
        n = self.g.node('FunctionNodeTransformDirection', 'Modifier axis')
        n.inputs['Direction'].default_value = (0.0, 0.0, z)
        self.g.feed(n.inputs['Transform'], self.frame_of(m).outputs['Transform'])
        return self.g.vector('NORMALIZE', n.outputs[0])

    def weight(self, m, i, position):
        g = self.g
        w_ = g.math('MULTIPLY', blend_stack(g, m, 0, position), g.scalar(self.obj, f'sf.effects[{i}].enabled'))
        grp = m.sf.effects[0].p_group if m.sf.effects else 'ALL'
        if grp != 'ALL':
            inb = g.math('GREATER_THAN', read(g, 'sf_group'), 0.5)
            w_ = g.math('MULTIPLY', w_, inb if grp == 'B' else g.math('SUBTRACT', 1.0, inb))
        return w_

    def iadd(self, a, b_, label):
        n = self.g.node('FunctionNodeIntegerMath', label, operation='ADD')
        self.g.feed(n.inputs[0], a)
        self.g.feed(n.inputs[1], b_)
        return n.outputs[0]


def _mod_turbulence(ctx, m, e, Q, v, wdt):
    """Sample Turbulence in modifier local space, rotate flow back to simulation space, and add Drift along -Z."""
    g = ctx.g
    finfo = ctx.frame_of(m)
    inv = g.node('FunctionNodeInvertMatrix')
    g.feed(inv.inputs[0], finfo.outputs['Transform'])
    mp = g.node('FunctionNodeTransformPoint', 'Into turbulence space')
    g.feed(mp.inputs[0], ctx.pos)
    g.feed(mp.inputs[1], inv.outputs['Matrix'])
    local_flow = turbulence_vector(g, m, 'sf.effects[0]', e, mp.outputs[0], ctx.seconds)
    rot_flow = g.node('FunctionNodeRotateVector', 'Out of turbulence space')
    g.feed(rot_flow.inputs['Vector'], local_flow)
    g.feed(rot_flow.inputs['Rotation'], finfo.outputs['Rotation'])
    flow = g.vector('SCALE', rot_flow.outputs['Vector'], Q('p_amount'))
    drift = g.vector('SCALE', ctx.axis_of(m, -1.0), Q('p_drift'))
    flow = g.vector('ADD', flow, drift)
    if e.p_turb_mode == 'FLOW':
        return vmix(g, v, flow, g.clamp(g.math('MULTIPLY', Q('p_rate'), wdt)))
    return g.vector('ADD', v, g.vector('SCALE', flow, wdt))


def _mod_vortex_attract(ctx, t, m, Q, v, wdt):
    g = ctx.g
    c = ctx.frame_of(m).outputs['Location']
    axis = ctx.axis_of(m, 1.0)
    r = g.vector('SUBTRACT', ctx.pos, c)
    if t == 'ATTRACT':
        acc = g.vector('SCALE', g.vector('NORMALIZE', r), g.math('MULTIPLY', Q('p_amount'), -1.0))
    else:
        ax = g.vector('NORMALIZE', axis)
        rp = g.vector('SUBTRACT', r, g.vector('SCALE', ax, g.vector('DOT_PRODUCT', r, ax)))
        tangent = g.vector('NORMALIZE', g.vector('CROSS_PRODUCT', ax, rp))
        acc = g.vector(
            'ADD',
            g.vector(
                'ADD',
                g.vector('SCALE', tangent, Q('p_amount')),
                g.vector('SCALE', g.vector('NORMALIZE', rp), g.math('MULTIPLY', Q('p_pull'), -1.0)),
            ),
            g.vector('SCALE', ax, Q('p_lift')),
        )
    return g.vector('ADD', v, g.vector('SCALE', acc, wdt))


def _mod_curve(ctx, i, e, Q, v, w, wdt, pre_store, kills):
    if e.p_object is None:
        return v
    g = ctx.g
    info = ctx.obj_info(e.p_object, 'Follow curve')
    fac_cap = g.node('GeometryNodeCaptureAttribute', 'Curve factor', domain='POINT')
    fac_cap.capture_items.new('FLOAT', 'Factor')
    g.feed(fac_cap.inputs['Geometry'], ctx.geometry_of(info))
    g.feed(fac_cap.inputs['Factor'], g.node('GeometryNodeSplineParameter').outputs['Factor'])
    cp = g.node('GeometryNodeCurveToPoints', 'Curve samples', mode='COUNT')
    g.feed(cp.inputs['Curve'], fac_cap.outputs['Geometry'])
    g.feed(cp.inputs['Count'], Q('p_resolution'))
    pts = cp.outputs['Points']
    near_i = g.node('GeometryNodeSampleNearest', 'Nearest on curve', domain='POINT')
    g.feed(near_i.inputs['Geometry'], pts)
    g.feed(near_i.inputs['Sample Position'], ctx.pos)
    idx = near_i.outputs['Index']
    near = sample_index(g, pts, g.node('GeometryNodeInputPosition').outputs[0], idx)
    tan = g.vector('NORMALIZE', sample_index(g, pts, cp.outputs['Tangent'], idx))
    fac = sample_index(g, pts, fac_cap.outputs['Factor'], idx, 'FLOAT')
    to = g.vector('SUBTRACT', near, ctx.pos)
    dist = g.vector('LENGTH', to)
    outside = g.math('MAXIMUM', g.math('SUBTRACT', dist, Q('p_radius')), 0.0)
    pull = g.vector('SCALE', g.vector('NORMALIZE', to), g.math('MULTIPLY', outside, Q('p_pull')))
    desired = g.vector('ADD', g.vector('SCALE', tan, Q('p_amount')), pull)
    out_dir = g.vector('NORMALIZE', g.vector('ADD', g.vector('SCALE', to, -1.0), g.vector('SCALE', unit_random(g, 7.0, ctx.pid, 93), 0.01)))
    desired = g.vector('ADD', desired, g.vector('SCALE', g.vector('NORMALIZE', g.vector('CROSS_PRODUCT', tan, out_dir)), Q('p_spiral')))
    if e.p_release or e.p_release_chance > 0:
        rel = 'sf_rel%d' % i
        go = g.math('LESS_THAN', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', ctx.frame, i * 211.0), ctx.pid, 'Release chance'), g.math('MULTIPLY', Q('p_release_chance'), ctx.dt))
        if e.p_release:
            go = g.math('MAXIMUM', go, g.math('MULTIPLY', g.math('GREATER_THAN', fac, 0.995), g.math('LESS_THAN', dist, g.math('ADD', Q('p_radius'), 0.1))))
        pre_store.append((rel, g.math('MAXIMUM', read(g, rel), g.math('MULTIPLY', go, g.math('GREATER_THAN', w, 0.001)))))
        wdt = g.math('MULTIPLY', wdt, g.math('SUBTRACT', 1.0, read(g, rel)))
    v = vmix(g, v, desired, g.clamp(g.math('MULTIPLY', Q('p_rate'), wdt)))
    end = g.math('MULTIPLY', g.math('MULTIPLY', Q('p_kill_end'), g.math('GREATER_THAN', fac, 0.995)), g.math('LESS_THAN', dist, g.math('ADD', Q('p_radius'), 0.05)))
    kills.append(g.math('MULTIPLY', end, g.math('GREATER_THAN', w, 0.001)))
    return v


def _mod_follow(ctx, i, e, Q, v, w, wdt, pre_store, starts, held):
    if e.p_object is None or e.p_object.type != 'MESH':
        return v, held
    g = ctx.g
    cgeo = ctx.geometry_of(ctx.obj_info(e.p_object, 'Follow geometry'))
    if e.p_follow_mode == 'FORM':
        tri = g.node('GeometryNodeTriangulate')
        g.feed(tri.inputs[0], cgeo)
        area = g.node('GeometryNodeAttributeStatistic', 'Surface area', data_type='FLOAT', domain='FACE')
        g.feed(area.inputs['Geometry'], tri.outputs[0])
        g.feed(area.inputs['Attribute'], g.node('GeometryNodeInputMeshFaceArea').outputs[0])
        dist = g.node('GeometryNodeDistributePointsOnFaces', 'Surface spots', distribute_method='RANDOM')
        g.feed(dist.inputs['Mesh'], tri.outputs[0])
        g.feed(dist.inputs['Density'], g.math('DIVIDE', Q('p_resolution'), g.math('MAXIMUM', area.outputs['Sum'], 1e-6)))
        dist.inputs['Seed'].default_value = i * 31 + 7
        spots = dist.outputs['Points']
        size = g.node('GeometryNodeAttributeDomainSize', 'Spot count', component='POINTCLOUD')
        g.feed(size.inputs[0], spots)
        pick = rand(g, 'INT', 0, g.math('SUBTRACT', size.outputs['Point Count'], 1), i * 53 + 11, ctx.pid, 'Spot')
        spot = sample_index(g, spots, g.node('GeometryNodeInputPosition').outputs[0], pick)
        snorm = sample_index(g, spots, dist.outputs['Normal'], pick)
        target = g.vector('ADD', spot, g.vector('SCALE', snorm, Q('p_height')))
        if e.p_tex_color is not None:
            uv = sample_index(g, spots, read(g, e.p_tex_uv or 'UVMap', 'FLOAT_VECTOR'), pick)
            tx = g.node('GeometryNodeImageTexture', 'Form colour')
            tx.inputs['Image'].default_value = e.p_tex_color
            g.feed(tx.inputs['Vector'], uv)
            pre_store.append(('sf_color', tx.outputs['Color'], 'FLOAT_COLOR', g.math('GREATER_THAN', w, 0.001)))
        to = g.vector('SUBTRACT', target, ctx.pos)
        desired = g.vector('SCALE', to, Q('p_amount'))
        if e.p_form_start == 'OBJECT':
            px = g.node('GeometryNodeProximity', 'Nearest surface (form)', target_element='FACES')
            g.feed(px.inputs['Geometry'], tri.outputs[0])
            g.feed(px.inputs['Sample Position'], ctx.pos)
            desired = g.vector('ADD', desired, g.vector('SCALE', g.vector('SUBTRACT', px.outputs['Position'], ctx.pos), g.math('MULTIPLY', Q('p_amount'), 3.0)))
        reach = g.math('MAXIMUM', g.math('LESS_THAN', Q('p_radius'), 1e-6), g.math('LESS_THAN', g.vector('LENGTH', to), Q('p_radius')))
        v = vmix(g, v, desired, g.clamp(g.math('MULTIPLY', g.math('MULTIPLY', Q('p_rate'), wdt), reach)))
        if e.p_hold:
            arrived = g.math('MULTIPLY', g.math('LESS_THAN', g.vector('LENGTH', to), g.math('MAXIMUM', g.math('MULTIPLY', read(g, 'sf_size'), 2.0), 0.02)), g.math('GREATER_THAN', w, 0.001))
            held = arrived if held is None else g.math('MAXIMUM', held, arrived)
        off = g.vector('SCALE', unit_random(g, i * 71.0, ctx.pid, 5), g.math('MULTIPLY', Q('p_scatter'), rand(g, 'FLOAT', 0.0, 1.0, i * 71 + 9, ctx.pid, 'Scatter radius')))
        if e.p_form_start == 'OBJECT':
            other = rand(g, 'INT', 0, g.math('SUBTRACT', size.outputs['Point Count'], 1), i * 53 + 29, ctx.pid, 'Birth spot')
            starts.append((g.vector('ADD', sample_index(g, spots, g.node('GeometryNodeInputPosition').outputs[0], other), off), g.math('GREATER_THAN', w, 0.001)))
        else:
            starts.append((g.vector('ADD', target, off), g.math('MULTIPLY', g.math('GREATER_THAN', Q('p_scatter'), 1e-6), g.math('GREATER_THAN', w, 0.001))))
        return v, held
    prox = g.node('GeometryNodeProximity', 'Nearest surface (follow)', target_element='FACES')
    g.feed(prox.inputs['Geometry'], cgeo)
    g.feed(prox.inputs['Sample Position'], ctx.pos)
    ns = g.node('GeometryNodeSampleNearestSurface', 'Surface normal (follow)', data_type='FLOAT_VECTOR')
    g.feed(ns.inputs['Mesh'], cgeo)
    g.feed(sock(ns, 'Value', 'VECTOR'), g.node('GeometryNodeInputNormal').outputs[0])
    g.feed(ns.inputs['Sample Position'], ctx.pos)
    n = g.vector('NORMALIZE', sock(ns, 'Value', 'VECTOR', out=True))
    target = g.vector('ADD', prox.outputs['Position'], g.vector('SCALE', n, Q('p_height')))
    to = g.vector('SUBTRACT', target, ctx.pos)
    vt = g.vector('SUBTRACT', v, g.vector('SCALE', n, g.vector('DOT_PRODUCT', v, n)))
    desired = g.vector('ADD', vt, g.vector('SCALE', to, Q('p_amount')))
    reach = g.math('MAXIMUM', g.math('LESS_THAN', Q('p_radius'), 1e-6), g.math('LESS_THAN', prox.outputs['Distance'], Q('p_radius')))
    return vmix(g, v, desired, g.clamp(g.math('MULTIPLY', g.math('MULTIPLY', Q('p_rate'), wdt), reach))), held


def _mod_separate_flock(ctx, t, Q, v, wdt):
    g = ctx.g
    near = g.node('GeometryNodeIndexOfNearest', 'Nearest particle')
    g.feed(near.inputs['Position'], ctx.pos)
    at = g.node('GeometryNodeFieldAtIndex', 'Neighbour position', data_type='FLOAT_VECTOR', domain='POINT')
    g.feed(at.inputs['Value'], g.node('GeometryNodeInputPosition').outputs[0])
    g.feed(at.inputs['Index'], near.outputs['Index'])
    away = g.vector('SUBTRACT', ctx.pos, at.outputs[0])
    gap = g.vector('LENGTH', away)
    rad = Q('p_radius', 'max(v,0.0001)') if t == 'SEPARATE' else g.math('MULTIPLY', Q('p_radius', 'max(v,0.0001)'), 0.3)
    close = g.math('MULTIPLY', g.math('MAXIMUM', g.math('SUBTRACT', 1.0, g.math('DIVIDE', gap, rad)), 0.0), near.outputs['Has Neighbor'])
    push = g.vector('SCALE', g.vector('NORMALIZE', away), g.math('MULTIPLY', close, Q('p_amount' if t == 'SEPARATE' else 'p_pull')))
    v = g.vector('ADD', v, g.vector('SCALE', push, g.math('MULTIPLY', wdt, ctx.inv_mass)))
    if t == 'FLOCK':
        cell = g.vector('FLOOR', g.vector('SCALE', ctx.pos, g.math('DIVIDE', 1.0, Q('p_radius', 'max(v,0.0001)'))))
        cx_ = g.node('ShaderNodeSeparateXYZ')
        g.feed(cx_.inputs[0], cell)
        wrap = lambda c: g.math('FLOORED_MODULO', c, 256.0)
        cid = g.math('ADD', wrap(cx_.outputs[0]), g.math('ADD', g.math('MULTIPLY', wrap(cx_.outputs[1]), 256.0), g.math('MULTIPLY', wrap(cx_.outputs[2]), 65536.0)))
        cid_i = g.node('FunctionNodeFloatToInt', rounding_mode='ROUND')
        g.feed(cid_i.inputs[0], cid)

        def total(val, kind):
            n = g.node('GeometryNodeAccumulateField', 'Flock ' + kind, data_type=kind, domain='POINT')
            g.feed(n.inputs['Value'], val)
            g.feed(n.inputs['Group ID'], cid_i.outputs[0])
            return n.outputs['Total']

        k = g.math('MAXIMUM', total(1.0, 'FLOAT'), 1.0)
        centre = g.vector('SCALE', total(ctx.pos, 'FLOAT_VECTOR'), g.math('DIVIDE', 1.0, k))
        avg_v = g.vector('SCALE', total(ctx.vel, 'FLOAT_VECTOR'), g.math('DIVIDE', 1.0, k))
        v = g.vector('ADD', v, g.vector('SCALE', g.vector('SUBTRACT', centre, ctx.pos), g.math('MULTIPLY', Q('p_amount'), wdt)))
        v = vmix(g, v, avg_v, g.clamp(g.math('MULTIPLY', Q('p_rate'), wdt)))
    return v


def _apply_motion_modifiers(ctx, mods):
    g = ctx.g
    v = ctx.vel
    clear_on = g.math('MULTIPLY', g.math('GREATER_THAN', ctx.P('emit_clear_frame'), 0.5), g.math('GREATER_THAN', ctx.frame, g.math('SUBTRACT', ctx.P('emit_clear_frame'), 0.5)))
    v = g.vector('ADD', v, g.vector('SCALE', combine(g, 0.0, 0.0, g.math('MULTIPLY', clear_on, ctx.P('emit_clear_strength'))), ctx.dt))
    if ctx.s.emit_forces:
        from . import forces
        f = forces.force_vector(g, ctx.obj, ctx.lpos, ctx.to_local_dir(ctx.vel), ctx.seconds)
        if f is not None:
            v = g.vector('ADD', v, g.vector('SCALE', ctx.to_world_dir(f), g.math('MULTIPLY', ctx.dt, ctx.inv_mass)))
    freeze = None
    kills = []
    collide = []
    spin = None
    sticky = []
    starts = []
    held = None
    spawns = []
    pre_store = []
    for i, layer, m, e in mods:
        t = e.pmod
        Q = lambda name, expr='v', m=m: g.scalar(m, 'sf.effects[0].' + name, expr)
        if t in LOOK_ONLY:
            continue
        w = ctx.weight(m, i, ctx.lpos)
        if e.p_over != 'NONE':
            if e.p_over == 'LIFE':
                ot = g.math('DIVIDE', read(g, 'sf_age'), g.math('MAXIMUM', read(g, 'sf_life'), 1e-4))
            else:
                ot = g.math('DIVIDE', g.vector('LENGTH', read(g, 'velocity', 'FLOAT_VECTOR')), Q('p_over_speed'))
            w = g.math('MULTIPLY', w, mix(g, Q('p_over_start'), Q('p_over_end'), g.clamp(ot)))
        if t in {'WIND', 'TURBULENCE', 'DRAG', 'VORTEX', 'ATTRACT'}:
            w = g.math('MULTIPLY', w, ctx.inv_mass)
        wdt = g.math('MULTIPLY', w, ctx.dt)
        if t == 'GRAVITY':
            v = g.vector('ADD', v, g.vector('SCALE', ctx.axis_of(m, -1.0), g.math('MULTIPLY', Q('p_amount'), wdt)))
        elif t == 'WIND':
            target = g.vector('SCALE', ctx.axis_of(m, -1.0), Q('p_amount'))
            v = vmix(g, v, target, g.clamp(g.math('MULTIPLY', Q('p_rate'), wdt)))
        elif t == 'TURBULENCE':
            v = _mod_turbulence(ctx, m, e, Q, v, wdt)
        elif t == 'DRAG':
            v = g.vector('SCALE', v, g.math('EXPONENT', g.math('MULTIPLY', g.math('MULTIPLY', Q('p_amount'), wdt), -1.0)))
        elif t == 'LIMIT':
            sp = g.vector('LENGTH', v)
            want = g.math('MINIMUM', g.math('MAXIMUM', sp, Q('p_min')), Q('p_amount'))
            v = g.vector('SCALE', v, mix(g, 1.0, g.math('DIVIDE', want, g.math('MAXIMUM', sp, 1e-5)), w))
        elif t in {'VORTEX', 'ATTRACT'}:
            v = _mod_vortex_attract(ctx, t, m, Q, v, wdt)
        elif t == 'CURVE':
            v = _mod_curve(ctx, i, e, Q, v, w, wdt, pre_store, kills)
        elif t == 'FOLLOW':
            v, held = _mod_follow(ctx, i, e, Q, v, w, wdt, pre_store, starts, held)
        elif t in {'SEPARATE', 'FLOCK'}:
            v = _mod_separate_flock(ctx, t, Q, v, wdt)
        elif t == 'STICKY':
            sticky.append((i, e, w, m))
        elif t == 'SPAWN':
            spawns.append((i, e, w, m))
        elif t == 'FREEZE':
            keep = g.math('SUBTRACT', 1.0, g.clamp(w))
            freeze = keep if freeze is None else g.math('MULTIPLY', freeze, keep)
        elif t == 'COLLIDE':
            collide.append((i, e, w, m))
        elif t == 'KILL':
            if e.p_kill_mode == 'SLOW':
                kills.append(g.math('MULTIPLY', g.math('LESS_THAN', g.vector('LENGTH', ctx.vel), Q('p_min')), g.math('GREATER_THAN', w, 0.001)))
            else:
                chance = rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', ctx.frame, i * 131.0), ctx.pid, 'Kill chance')
                kills.append(g.math('LESS_THAN', chance, g.math('MULTIPLY', Q('p_amount'), wdt)))
        elif t == 'SPIN' and e.p_spin_mode == 'SPIN':
            axis = unit_random(g, i * 17.0, ctx.pid, 3)
            rate = g.math('MULTIPLY', g.math('MULTIPLY', Q('p_amount'), 6.2831853), mix(g, 1.0, rand(g, 'FLOAT', 0.0, 2.0, i * 17.0 + 9, ctx.pid), Q('p_random')))
            step = g.vector('SCALE', axis, g.math('MULTIPLY', rate, wdt))
            spin = step if spin is None else g.vector('ADD', spin, step)
    if freeze is not None:
        v = g.vector('SCALE', v, freeze)
    if sticky:
        v = g.vector('SCALE', v, g.math('SUBTRACT', 1.0, read(g, 'sf_stuck')))
    return v, kills, collide, spin, sticky, starts, held, spawns, pre_store


def _apply_collisions(ctx, state, collide):
    if not collide:
        return state
    g = ctx.g
    state = store(g, state, 'sf_hit', 0.0)
    state = store(g, state, 'sf_prev', g.vector('SUBTRACT', g.node('GeometryNodeInputPosition').outputs[0], g.vector('SCALE', read(g, 'velocity', 'FLOAT_VECTOR'), ctx.dt)), 'FLOAT_VECTOR')
    for i, e, w, m in collide:
        Q = lambda name, expr='v', m=m: g.scalar(m, 'sf.effects[0].' + name, expr)
        on = g.math('GREATER_THAN', w, 0.001)

        def bounce(cv, n, i=i, Q=Q):
            vn = g.vector('DOT_PRODUCT', cv, n)
            vt = g.vector('SUBTRACT', cv, g.vector('SCALE', n, vn))
            out = g.vector('SUBTRACT', g.vector('SCALE', vt, g.math('SUBTRACT', 1.0, Q('p_friction'))), g.vector('SCALE', n, g.math('MULTIPLY', vn, Q('p_bounce'))))
            rough = g.vector('SCALE', unit_random(g, g.math('ADD', ctx.frame, i * 97.0), ctx.pid, 71), g.math('MULTIPLY', g.vector('LENGTH', out), Q('p_bounce_scatter')))
            out = g.vector('ADD', out, rough)
            out = g.vector('SUBTRACT', out, g.vector('SCALE', n, g.math('MINIMUM', g.vector('DOT_PRODUCT', out, n), 0.0)))
            return out, vn

        radius = read(g, 'sf_size')
        mode = e.p_collide_mode
        if mode in {'OBJECT', 'COLLECTION'}:
            if mode == 'OBJECT':
                if e.p_object is None or e.p_object.type != 'MESH':
                    continue
                cgeo = ctx.geometry_of(ctx.obj_info(e.p_object, 'Collider'))
            else:
                if e.p_collection is None:
                    continue
                ci = g.node('GeometryNodeCollectionInfo', 'Collider collection', transform_space=ctx.space)
                ci.inputs['Collection'].default_value = e.p_collection
                ci.inputs['Separate Children'].default_value = False
                ci.inputs['Reset Children'].default_value = False
                rl = g.node('GeometryNodeRealizeInstances')
                g.feed(rl.inputs[0], ci.outputs[0])
                cgeo = rl.outputs[0]
            side = e.p_collide_side
            p = g.node('GeometryNodeInputPosition').outputs[0]
            cv = read(g, 'velocity', 'FLOAT_VECTOR')
            was = read(g, 'sf_prev', 'FLOAT_VECTOR')
            step = g.vector('SUBTRACT', p, was)
            ray = g.node('GeometryNodeRaycast', 'Path through collider', data_type='FLOAT')
            g.feed(ray.inputs['Target Geometry'], cgeo)
            g.feed(ray.inputs['Source Position'], was)
            g.feed(ray.inputs['Ray Direction'], g.vector('NORMALIZE', step))
            g.feed(ray.inputs['Ray Length'], g.math('ADD', g.vector('LENGTH', step), radius))
            hn = g.vector('NORMALIZE', ray.outputs['Hit Normal'])
            facing = g.vector('DOT_PRODUCT', cv, hn)
            if side == 'OUTSIDE':
                nr = hn
                ok = g.math('LESS_THAN', facing, 0.0)
            elif side == 'INSIDE':
                nr = g.vector('SCALE', hn, -1.0)
                ok = g.math('GREATER_THAN', facing, 0.0)
            else:
                nr = g.vector('SCALE', hn, g.math('MULTIPLY', g.math('SIGN', facing), -1.0))
                ok = 1.0
            crossed = g.math('MULTIPLY', g.math('MULTIPLY', ray.outputs['Is Hit'], ok), on)
            bv, _ = bounce(cv, nr)
            sel = g.math('GREATER_THAN', crossed, 0.5)
            state = store(g, state, 'sf_hit', g.math('MAXIMUM', read(g, 'sf_hit'), crossed))
            sp = g.node('GeometryNodeSetPosition', 'Back to the surface')
            g.feed(sp.inputs['Geometry'], state)
            g.feed(sp.inputs['Selection'], sel)
            g.feed(sp.inputs['Position'], g.vector('ADD', ray.outputs['Hit Position'], g.vector('SCALE', nr, radius)))
            state = sp.outputs[0]
            state = store(g, state, 'velocity', vmix(g, cv, bv, crossed), 'FLOAT_VECTOR')
            p = g.node('GeometryNodeInputPosition').outputs[0]
            cv = read(g, 'velocity', 'FLOAT_VECTOR')
            prox = g.node('GeometryNodeProximity', 'Nearest surface', target_element='FACES')
            g.feed(prox.inputs['Geometry'], cgeo)
            g.feed(prox.inputs['Sample Position'], p)
            ns = g.node('GeometryNodeSampleNearestSurface', 'Surface normal', data_type='FLOAT_VECTOR')
            g.feed(ns.inputs['Mesh'], cgeo)
            g.feed(sock(ns, 'Value', 'VECTOR'), g.node('GeometryNodeInputNormal').outputs[0])
            g.feed(ns.inputs['Sample Position'], p)
            n = g.vector('NORMALIZE', sock(ns, 'Value', 'VECTOR', out=True))
            base = prox.outputs['Position']
            if side == 'INSIDE':
                n = g.vector('SCALE', n, -1.0)
            elif side == 'ANY':
                prev_side = g.vector('DOT_PRODUCT', g.vector('SUBTRACT', read(g, 'sf_prev', 'FLOAT_VECTOR'), base), n)
                n = g.vector('SCALE', n, g.math('SIGN', g.math('ADD', prev_side, 1e-6)))
            near = g.math('LESS_THAN', prox.outputs['Distance'], g.math('ADD', g.math('ADD', radius, g.math('MULTIPLY', g.vector('LENGTH', cv), g.math('MULTIPLY', ctx.dt, 2.0))), 0.02))
        else:
            p = g.node('GeometryNodeInputPosition').outputs[0]
            cv = read(g, 'velocity', 'FLOAT_VECTOR')
            n = ctx.axis_of(m, 1.0)
            base = ctx.frame_of(m).outputs['Location']
            near = 1.0
        sd = g.math('SUBTRACT', g.vector('DOT_PRODUCT', g.vector('SUBTRACT', p, base), n), radius)
        hit = g.math('MULTIPLY', g.math('MULTIPLY', g.math('LESS_THAN', sd, 0.0), near), on)
        bounced, vn = bounce(cv, n)
        incoming = g.math('MULTIPLY', hit, g.math('LESS_THAN', vn, 0.0))
        state = store(g, state, 'sf_hit', g.math('MAXIMUM', read(g, 'sf_hit'), incoming))
        state = store(g, state, 'velocity', vmix(g, cv, bounced, incoming), 'FLOAT_VECTOR')
        push = g.node('GeometryNodeSetPosition', 'Push out of ' + ('floor' if mode == 'FLOOR' else 'collider'))
        g.feed(push.inputs['Geometry'], state)
        g.feed(push.inputs['Offset'], g.vector('SCALE', n, g.math('MULTIPLY', g.math('MULTIPLY', sd, -1.0), hit)))
        state = push.outputs[0]
    return state


def _apply_sticky(ctx, state, sticky):
    g = ctx.g
    for i, e, w, m in sticky:
        if e.p_object is None or e.p_object.type != 'MESH':
            continue
        Q = lambda name, expr='v', m=m: g.scalar(m, 'sf.effects[0].' + name, expr)
        info = ctx.obj_info(e.p_object, 'Sticky surface')
        cgeo = ctx.geometry_of(info)
        T = info.outputs['Transform'] if ctx.world else None

        def rot(vec, inverse=False, T=T):
            if T is None:
                return vec
            mat = T
            if inverse:
                iv = g.node('FunctionNodeInvertMatrix')
                g.feed(iv.inputs[0], T)
                mat = iv.outputs['Matrix']
            n = g.node('FunctionNodeTransformDirection', 'Sticky ' + ('into mesh' if inverse else 'out of mesh'))
            g.feed(n.inputs[0], vec)
            g.feed(n.inputs[1], mat)
            return n.outputs[0]

        def face_centre(index):
            n = g.node('GeometryNodeSampleIndex', 'Stuck face centre', data_type='FLOAT_VECTOR', domain='FACE')
            g.feed(n.inputs['Geometry'], cgeo)
            g.feed(sock(n, 'Value', 'VECTOR'), g.node('GeometryNodeInputPosition').outputs[0])
            g.feed(n.inputs['Index'], index)
            return sock(n, 'Value', 'VECTOR', out=True)

        p = g.node('GeometryNodeInputPosition').outputs[0]
        cv = read(g, 'velocity', 'FLOAT_VECTOR')
        stuck = read(g, 'sf_stuck')
        prox = g.node('GeometryNodeProximity', 'Nearest surface (sticky)', target_element='FACES')
        g.feed(prox.inputs['Geometry'], cgeo)
        g.feed(prox.inputs['Sample Position'], p)
        nf = g.node('GeometryNodeSampleNearest', 'Nearest face', domain='FACE')
        g.feed(nf.inputs['Geometry'], cgeo)
        g.feed(nf.inputs['Sample Position'], p)
        reach = g.math('ADD', g.math('ADD', read(g, 'sf_size'), Q('p_height')), g.math('MULTIPLY', g.vector('LENGTH', cv), ctx.dt))
        touch = g.math('MULTIPLY', g.math('LESS_THAN', prox.outputs['Distance'], reach), g.math('GREATER_THAN', w, 0.001))
        lucky = g.math('LESS_THAN', rand(g, 'FLOAT', 0.0, 1.0, i * 313.0 + 5, ctx.pid, 'Stick chance'), Q('p_amount'))
        new = g.math('MULTIPLY', g.math('MULTIPLY', touch, lucky), g.math('LESS_THAN', stuck, 0.5))
        face = mix(g, read(g, 'sf_stick_face'), nf.outputs['Index'], new)
        state = store(g, state, 'sf_stick_face', face, 'INT')
        off = rot(g.vector('SUBTRACT', prox.outputs['Position'], face_centre(read(g, 'sf_stick_face', 'INT'))), inverse=True)
        state = store(g, state, 'sf_stick_off', vmix(g, read(g, 'sf_stick_off', 'FLOAT_VECTOR'), off, new), 'FLOAT_VECTOR')
        release = g.math('LESS_THAN', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', ctx.frame, i * 977.0), ctx.pid, 'Release chance'), g.math('MULTIPLY', Q('p_min'), ctx.dt))
        now = g.math('MULTIPLY', g.math('MAXIMUM', stuck, new), g.math('SUBTRACT', 1.0, release))
        state = store(g, state, 'sf_stuck', now)
        ride = g.vector('ADD', face_centre(read(g, 'sf_stick_face', 'INT')), rot(read(g, 'sf_stick_off', 'FLOAT_VECTOR')))
        sp = g.node('GeometryNodeSetPosition', 'Ride the mesh')
        g.feed(sp.inputs['Geometry'], state)
        g.feed(sp.inputs['Selection'], g.math('GREATER_THAN', read(g, 'sf_stuck'), 0.5))
        g.feed(sp.inputs['Position'], ride)
        state = sp.outputs[0]
        state = store(g, state, 'velocity', g.vector('SCALE', read(g, 'velocity', 'FLOAT_VECTOR'), g.math('SUBTRACT', 1.0, read(g, 'sf_stuck'))), 'FLOAT_VECTOR')
    return state


def _apply_camera_kill(ctx, dead):
    g, s = ctx.g, ctx.s
    cam = (s.emit_cam_object or bpy.context.scene.camera) if s.emit_cam_kill else None
    if cam is None or cam.type != 'CAMERA':
        return dead
    ci = ctx.obj_info(cam, 'Kill camera', geometry=False)
    ivc = g.node('FunctionNodeInvertMatrix')
    g.feed(ivc.inputs[0], ci.outputs['Transform'])
    cp = g.node('FunctionNodeTransformPoint', 'Into camera')
    g.feed(cp.inputs[0], g.node('GeometryNodeInputPosition').outputs[0])
    g.feed(cp.inputs[1], ivc.outputs['Matrix'])
    sx = g.node('ShaderNodeSeparateXYZ')
    g.feed(sx.inputs[0], cp.outputs[0])
    depth = g.math('MULTIPLY', sx.outputs[2], -1.0)
    scn = bpy.context.scene
    rx = g.scalar(scn, 'render.resolution_x')
    ry = g.scalar(scn, 'render.resolution_y')
    big = g.math('MAXIMUM', rx, ry)
    ortho = g.math('COMPARE', g.scalar(cam, 'data.type'), 1.0)
    th = mix(g, g.math('TANGENT', g.math('MULTIPLY', g.scalar(cam, 'data.angle'), 0.5)), g.math('MULTIPLY', g.scalar(cam, 'data.ortho_scale'), 0.5), ortho)
    grow = g.math('ADD', 1.0, ctx.P('emit_cam_margin'))
    tx = g.math('MULTIPLY', g.math('MULTIPLY', th, g.math('DIVIDE', rx, big)), grow)
    ty = g.math('MULTIPLY', g.math('MULTIPLY', th, g.math('DIVIDE', ry, big)), grow)
    d = mix(g, g.math('MAXIMUM', depth, 1e-5), 1.0, ortho)
    inside = g.math(
        'MULTIPLY',
        g.math('GREATER_THAN', depth, 0.0),
        g.math(
            'MULTIPLY',
            g.math('LESS_THAN', g.math('DIVIDE', g.math('ABSOLUTE', sx.outputs[0]), d), tx),
            g.math('LESS_THAN', g.math('DIVIDE', g.math('ABSOLUTE', sx.outputs[1]), d), ty),
        ),
    )
    old = g.math('GREATER_THAN', read(g, 'sf_age'), ctx.P('emit_cam_grace'))
    return g.math('MAXIMUM', dead, g.math('MULTIPLY', g.math('SUBTRACT', 1.0, inside), old))


def _apply_spawns(ctx, state, dead, spawns, collide, next_id):
    g = ctx.g
    children = []
    for i, e, w, m in spawns:
        Q = lambda name, expr='v', m=m: g.scalar(m, 'sf.effects[0].' + name, expr)
        ev = e.p_event
        age = read(g, 'sf_age')
        if ev == 'DEATH':
            trig = dead
        elif ev == 'COLLIDE':
            if not collide:
                continue
            trig = g.math('GREATER_THAN', read(g, 'sf_hit'), 0.5)
        elif ev == 'AGE':
            at = g.math('SUBTRACT', Q('p_spawn_age'), 1e-4)
            trig = g.math('MULTIPLY', g.math('GREATER_THAN', age, at), g.math('LESS_THAN', g.math('SUBTRACT', age, ctx.dt), at))
        else:
            trig = 1.0
        chance = g.math('MULTIPLY', Q('p_spawn_chance'), w)
        if ev == 'RANDOM':
            chance = g.math('MULTIPLY', chance, ctx.dt)
        lucky = g.math('LESS_THAN', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', ctx.frame, i * 389.0), ctx.pid, 'Spawn chance'), chance)
        young = g.math('LESS_THAN', read(g, 'sf_gen'), e.p_spawn_gens - 0.5)
        sel = g.math('MULTIPLY', g.math('MULTIPLY', trig, lucky), young)
        if e.p_spawn_kill and ev != 'DEATH':
            dead = g.math('MAXIMUM', dead, sel)
        src = delete(g, state, g.math('LESS_THAN', sel, 0.5))
        dup = g.node('GeometryNodeDuplicateElements', 'Spawn ' + m.name, domain='POINT')
        g.feed(dup.inputs['Geometry'], src)
        g.feed(dup.inputs['Amount'], Q('p_spawn_count'))
        kid = dup.outputs['Geometry']
        idx = g.node('GeometryNodeInputIndex').outputs[0]
        seed = g.math('ADD', ctx.frame, i * 131.0 + 17.0)
        pv = read(g, 'velocity', 'FLOAT_VECTOR')
        d0 = g.vector('NORMALIZE', g.vector('ADD', pv, g.vector('SCALE', unit_random(g, seed, idx, 81), 1e-4)))
        rv = unit_random(g, seed, idx, 83)
        perp = g.vector('NORMALIZE', g.vector('SUBTRACT', rv, g.vector('SCALE', d0, g.vector('DOT_PRODUCT', rv, d0))))
        cmin = g.math('COSINE', Q('p_spawn_spread'))
        ca = g.math('SUBTRACT', 1.0, g.math('MULTIPLY', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 5.0), idx), g.math('SUBTRACT', 1.0, cmin)))
        sa = g.math('SQRT', g.math('MAXIMUM', g.math('SUBTRACT', 1.0, g.math('MULTIPLY', ca, ca)), 0.0))
        dirn = g.vector('ADD', g.vector('SCALE', d0, ca), g.vector('SCALE', perp, sa))
        sp_ = g.math('MULTIPLY', Q('p_spawn_speed'), g.math('ADD', 0.75, g.math('MULTIPLY', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 6.0), idx), 0.5)))
        kid = store(g, kid, 'velocity', g.vector('ADD', g.vector('SCALE', pv, Q('p_spawn_inherit')), g.vector('SCALE', dirn, sp_)), 'FLOAT_VECTOR')
        kid = store(g, kid, 'sf_age', 0.0)
        kid = store(g, kid, 'sf_life', g.math('MULTIPLY', Q('p_spawn_life'), g.math('ADD', 0.8, g.math('MULTIPLY', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 7.0), idx), 0.4))))
        kid = store(g, kid, 'sf_size', g.math('MULTIPLY', read(g, 'sf_size'), Q('p_spawn_size')))
        kid = store(g, kid, 'sf_gen', g.math('ADD', read(g, 'sf_gen'), 1.0))
        for a in ('sf_hit', 'sf_stuck', 'sf_hold'):
            kid = store(g, kid, a, 0.0)
        used = count(g, state)
        for c in children:
            used = g.math('ADD', used, count(g, c))
        kid = delete(g, kid, g.math('GREATER_THAN', idx, g.math('SUBTRACT', g.math('SUBTRACT', ctx.P('emit_max'), used), 0.5)))
        idx = g.node('GeometryNodeInputIndex').outputs[0]
        kid = store(g, kid, 'sf_id', ctx.iadd(next_id, idx, 'Spawned ID'), 'INT')
        size = g.node('GeometryNodeAttributeDomainSize', 'Spawned', component='POINTCLOUD')
        g.feed(size.inputs[0], kid)
        next_id = ctx.iadd(next_id, size.outputs['Point Count'], 'Next ID after spawn')
        children.append(kid)
    return dead, children, next_id


def _build_births(ctx, alive, starts, next_id):
    g, obj, s, P = ctx.g, ctx.obj, ctx.s, ctx.P
    window = g.math('MULTIPLY', g.math('GREATER_THAN', ctx.frame, g.math('SUBTRACT', P('emit_start'), 0.5)), g.math('LESS_THAN', ctx.frame, g.math('ADD', P('emit_end'), 0.5)))
    room = g.math('MAXIMUM', g.math('SUBTRACT', P('emit_max'), count(g, alive)), 0.0)
    if s.emit_count_mode == 'TOTAL':
        wanted = g.math('DIVIDE', P('emit_total'), g.math('MAXIMUM', g.math('ADD', g.math('SUBTRACT', P('emit_end'), P('emit_start')), 1.0), 1.0))
        wanted = g.math('MULTIPLY', wanted, window)
    elif s.emit_count_mode == 'PULSE':
        beat = g.math('LESS_THAN', g.math('FLOORED_MODULO', g.math('SUBTRACT', ctx.frame, P('emit_start')), g.math('MAXIMUM', P('emit_pulse'), 1.0)), 0.5)
        wanted = g.math('MULTIPLY', g.math('MULTIPLY', P('emit_total'), beat), window)
    elif s.emit_count_mode == 'BURST':
        wanted = g.math('MULTIPLY', P('emit_total'), g.math('LESS_THAN', g.math('ABSOLUTE', g.math('SUBTRACT', ctx.frame, P('emit_start'))), 0.5))
    else:
        steady = g.math('DIVIDE', P('emit_max'), g.math('MAXIMUM', g.math('MULTIPLY', P('emit_life'), g.math('ADD', 1.0, P('emit_life_random'))), 1e-3))
        wanted = g.math('MULTIPLY', g.math('MULTIPLY', g.math('MINIMUM', P('emit_rate'), steady), ctx.dt), window)
    seed = g.math('ADD', ctx.frame, g.math('MULTIPLY', P('emit_seed'), 7919.0))
    births = None
    color_src = None
    all_at_once = s.emit_count_mode in {'BURST', 'PULSE'}

    def each_prob(n):
        if all_at_once:
            return g.math('GREATER_THAN', wanted, 0.5)
        return g.math('DIVIDE', wanted, g.math('MAXIMUM', n, 1.0))

    if s.emit_from == 'OBJECT':
        if s.emit_source:
            info = ctx.obj_info(s.emit_source, 'Emission source')
            real = g.node('GeometryNodeRealizeInstances')
            g.feed(real.inputs[0], ctx.geometry_of(info))
            src = real.outputs[0]
            spos = ctx.to_local(g.node('GeometryNodeInputPosition').outputs[0])
            mask = blend_stack(g, obj, 0, spos) if s.effects and s.effects[0].fields else 1.0
            if s.emit_map.strip():
                m = g.node('GeometryNodeInputNamedAttribute', 'Birth map', data_type='FLOAT')
                m.inputs['Name'].default_value = s.emit_map.strip()
                mask = g.math('MULTIPLY', mask, g.clamp(m.outputs['Attribute']))
            inherit = s.emit_color_mode == 'INHERIT'
            if inherit:
                if s.emit_color_image is not None:
                    tex = g.node('GeometryNodeImageTexture', 'Inherit texture')
                    tex.inputs['Image'].default_value = s.emit_color_image
                    g.feed(tex.inputs['Vector'], read(g, s.emit_uv or 'UVMap', 'FLOAT_VECTOR'))
                    src_col = tex.outputs['Color']
                else:
                    src_col = read(g, s.emit_color_attr.strip() or 'Color', 'FLOAT_COLOR')
            if s.emit_mode == 'SURFACE':
                face_area = g.node('GeometryNodeInputMeshFaceArea').outputs[0]
                area = g.node('GeometryNodeAttributeStatistic', 'Source area', data_type='FLOAT', domain='FACE')
                g.feed(area.inputs['Geometry'], src)
                g.feed(area.inputs['Attribute'], face_area)
                active = g.node('GeometryNodeAttributeStatistic', 'Active area', data_type='FLOAT', domain='FACE')
                g.feed(active.inputs['Geometry'], src)
                g.feed(active.inputs['Attribute'], g.math('MULTIPLY', face_area, mask))
                floor = g.math('MAXIMUM', g.math('MULTIPLY', area.outputs['Sum'], 0.02), 1e-6)
                density = g.math('DIVIDE', g.math('MULTIPLY', wanted, g.math('GREATER_THAN', room, 0.5)), g.math('MAXIMUM', active.outputs['Sum'], floor))
                dist = g.node('GeometryNodeDistributePointsOnFaces', 'Births', distribute_method='RANDOM')
                g.feed(dist.inputs['Mesh'], src)
                g.feed(dist.inputs['Density'], density)
                g.feed(dist.inputs['Seed'], seed)
                raw = dist.outputs['Points']
                raw_normal = dist.outputs['Normal']
                if isinstance(mask, bpy.types.NodeSocket):
                    keep = rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 77.0), label='Mask test')
                    raw = delete(g, raw, g.math('GREATER_THAN', keep, g.clamp(mask)))
                raw_col = src_col if inherit else None
            elif s.emit_mode == 'VOLUME':
                tri = g.node('GeometryNodeTriangulate')
                g.feed(tri.inputs[0], src)
                fa = g.node('GeometryNodeInputMeshFaceArea').outputs[0]
                vol = g.node('GeometryNodeAttributeStatistic', 'Mesh volume', data_type='FLOAT', domain='FACE')
                g.feed(vol.inputs['Geometry'], tri.outputs[0])
                g.feed(vol.inputs['Attribute'], g.math('MULTIPLY', g.vector('DOT_PRODUCT', g.node('GeometryNodeInputPosition').outputs[0], g.node('GeometryNodeInputNormal').outputs[0]), g.math('DIVIDE', fa, 3.0)))
                mv = g.node('GeometryNodeMeshToVolume', 'Inside')
                g.feed(mv.inputs['Mesh'], src)
                if 'Resolution Mode' in mv.inputs:
                    mv.inputs['Resolution Mode'].default_value = 'Amount'
                dv = g.node('GeometryNodeDistributePointsInVolume', 'Births inside')
                g.feed(dv.inputs['Volume'], mv.outputs[0])
                g.feed(dv.inputs['Density'], g.math('DIVIDE', g.math('MULTIPLY', wanted, g.math('GREATER_THAN', room, 0.5)), g.math('MAXIMUM', g.math('ABSOLUTE', vol.outputs['Sum']), 1e-6)))
                g.feed(dv.inputs['Seed'], seed)
                raw = dv.outputs['Points']
                if isinstance(mask, bpy.types.NodeSocket):
                    keep = rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 77.0), label='Mask test')
                    raw = delete(g, raw, g.math('GREATER_THAN', keep, g.clamp(mask)))
                raw_normal = unit_random(g, seed, g.node('GeometryNodeInputIndex').outputs[0], 91)
                if inherit:
                    sn = g.node('GeometryNodeSampleNearestSurface', 'Inside colour', data_type='FLOAT_COLOR')
                    g.feed(sn.inputs['Mesh'], src)
                    g.feed(sock(sn, 'Value', 'RGBA'), src_col)
                    raw_col = sock(sn, 'Value', 'RGBA', out=True)
                else:
                    raw_col = None
            elif s.emit_mode in {'EACH_VERT', 'EACH_FACE'}:
                faces = s.emit_mode == 'EACH_FACE'
                cap = g.node('GeometryNodeCaptureAttribute', 'Element normal', domain='FACE' if faces else 'POINT')
                cap.capture_items.new('VECTOR', 'Normal')
                cap.capture_items.new('FLOAT', 'Mask')
                if inherit:
                    cap.capture_items.new('RGBA', 'Color')
                g.feed(cap.inputs['Geometry'], src)
                g.feed(cap.inputs['Normal'], g.node('GeometryNodeInputNormal').outputs[0])
                g.feed(cap.inputs['Mask'], mask)
                if inherit:
                    g.feed(cap.inputs['Color'], src_col)
                mp = g.node('GeometryNodeMeshToPoints', mode='FACES' if faces else 'VERTICES')
                g.feed(mp.inputs['Mesh'], cap.outputs['Geometry'])
                pts = mp.outputs[0]
                if not faces:
                    cpn = g.node('GeometryNodeCurveToPoints', mode='EVALUATED')
                    g.feed(cpn.inputs['Curve'], cap.outputs['Geometry'])
                    sep = g.node('GeometryNodeSeparateComponents')
                    g.feed(sep.inputs[0], cap.outputs['Geometry'])
                    pts = join(g, pts, cpn.outputs['Points'], sep.outputs['Point Cloud'])
                pick = rand(g, 'FLOAT', 0.0, 1.0, seed, label='Birth chance')
                raw = delete(g, pts, g.math('GREATER_THAN', pick, g.math('MULTIPLY', each_prob(count(g, pts)), cap.outputs['Mask'])))
                raw_normal = cap.outputs['Normal']
                raw_col = cap.outputs['Color'] if inherit else None
            else:
                cap = g.node('GeometryNodeCaptureAttribute', 'Point normal', domain='POINT')
                cap.capture_items.new('VECTOR', 'Normal')
                cap.capture_items.new('FLOAT', 'Mask')
                if inherit:
                    cap.capture_items.new('RGBA', 'Color')
                g.feed(cap.inputs['Geometry'], src)
                g.feed(cap.inputs['Normal'], g.node('GeometryNodeInputNormal').outputs[0])
                g.feed(cap.inputs['Mask'], mask)
                if inherit:
                    g.feed(cap.inputs['Color'], src_col)
                mp = g.node('GeometryNodeMeshToPoints', mode='VERTICES')
                g.feed(mp.inputs['Mesh'], cap.outputs['Geometry'])
                cpn = g.node('GeometryNodeCurveToPoints', mode='EVALUATED')
                g.feed(cpn.inputs['Curve'], cap.outputs['Geometry'])
                sep = g.node('GeometryNodeSeparateComponents')
                g.feed(sep.inputs[0], cap.outputs['Geometry'])
                pts = join(g, mp.outputs[0], cpn.outputs['Points'], sep.outputs['Point Cloud'])
                act = g.node('GeometryNodeAttributeStatistic', 'Active points', data_type='FLOAT', domain='POINT')
                g.feed(act.inputs['Geometry'], pts)
                g.feed(act.inputs['Attribute'], cap.outputs['Mask'])
                prob = g.math('MULTIPLY', g.math('DIVIDE', wanted, g.math('MAXIMUM', act.outputs['Sum'], g.math('MAXIMUM', g.math('MULTIPLY', count(g, pts), 0.02), 1.0))), cap.outputs['Mask'])
                pick = rand(g, 'FLOAT', 0.0, 1.0, seed, label='Birth chance')
                raw = delete(g, pts, g.math('GREATER_THAN', pick, prob))
                raw_normal = cap.outputs['Normal']
                raw_col = cap.outputs['Color'] if inherit else None
            n = g.node('GeometryNodePoints', 'Births')
            g.feed(n.inputs['Count'], g.math('MINIMUM', count(g, raw), room))
            idx = g.node('GeometryNodeInputIndex').outputs[0]
            g.feed(n.inputs['Position'], sample_index(g, raw, g.node('GeometryNodeInputPosition').outputs[0], idx))
            births = n.outputs[0]
            normal = g.vector('NORMALIZE', sample_index(g, raw, raw_normal, idx))
            if raw_col is not None:
                color_src = sample_index(g, raw, raw_col, idx, 'FLOAT_COLOR')
    elif s.emit_from == 'GRID':
        nx, ny, nz = (max(1, int(c)) for c in s.emit_grid)
        n = g.node('GeometryNodePoints', 'Grid')
        n.inputs['Count'].default_value = nx * ny * nz
        idx = g.node('GeometryNodeInputIndex').outputs[0]
        ix = g.math('FLOORED_MODULO', idx, float(nx))
        iy = g.math('FLOORED_MODULO', g.math('FLOOR', g.math('DIVIDE', idx, float(nx))), float(ny))
        iz = g.math('FLOOR', g.math('DIVIDE', idx, float(nx * ny)))
        if s.emit_grid_hex:
            ix = g.math('ADD', ix, g.math('MULTIPLY', g.math('FLOORED_MODULO', g.math('ADD', iy, iz), 2.0), 0.5))
        unit = lambda i, cnt: g.math('SUBTRACT', g.math('DIVIDE', i, float(cnt - 1)), 0.5) if cnt > 1 else 0.0
        lp = g.vector('MULTIPLY', combine(g, unit(ix, nx), unit(iy, ny), unit(iz, nz)), g.driven_vector(obj, 'sf.emit_box'))
        g.feed(n.inputs['Position'], ctx.to_world(lp) if ctx.world else lp)
        pick = rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 103.0), idx, 'Grid chance')
        grid = delete(g, n.outputs[0], g.math('GREATER_THAN', pick, each_prob(float(nx * ny * nz))))
        births = delete(g, grid, g.math('GREATER_THAN', g.node('GeometryNodeInputIndex').outputs[0], g.math('SUBTRACT', room, 0.5)))
        ln = (0.0, 0.0, 1.0)
        normal = g.vector('NORMALIZE', ctx.to_world_dir(ln)) if ctx.world else ln
    else:
        r0 = rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 101.0), ctx.frame, 'Fraction')
        n = g.node('GeometryNodePoints', 'Births')
        g.feed(n.inputs['Count'], g.math('FLOOR', g.math('MINIMUM', g.math('ADD', wanted, r0), room)))
        idx = g.node('GeometryNodeInputIndex').outputs[0]
        u = rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 11.0), idx)
        vv = rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 12.0), idx)
        R = P('emit_radius')
        inner = P('emit_inner')
        if s.emit_from == 'DISC':
            rr = g.math('MULTIPLY', R, g.math('SQRT', mix(g, g.math('MULTIPLY', inner, inner), 1.0, u)))
            a = g.math('MULTIPLY', vv, 6.2831853)
            lp = combine(g, g.math('MULTIPLY', rr, g.math('COSINE', a)), g.math('MULTIPLY', rr, g.math('SINE', a)), 0.0)
            ln = (0.0, 0.0, 1.0)
        elif s.emit_from == 'SPHERE':
            d = unit_random(g, seed, idx, 21)
            i3 = g.math('MULTIPLY', g.math('MULTIPLY', inner, inner), inner)
            shell = g.math('POWER', mix(g, i3, 1.0, u), 1.0 / 3.0)
            rs = mix(g, 1.0, shell, P('emit_volume'))
            lp = g.vector('SCALE', d, g.math('MULTIPLY', R, rs))
            ln = d
        elif s.emit_from == 'RECT':
            lp = g.vector('MULTIPLY', rand(g, 'FLOAT_VECTOR', (-0.5, -0.5, 0.0), (0.5, 0.5, 0.0), g.math('ADD', seed, 33.0), idx), g.driven_vector(obj, 'sf.emit_box'))
            ln = (0.0, 0.0, 1.0)
        elif s.emit_from == 'BOX':
            lp = g.vector('MULTIPLY', rand(g, 'FLOAT_VECTOR', (-0.5, -0.5, -0.5), (0.5, 0.5, 0.5), g.math('ADD', seed, 31.0), idx), g.driven_vector(obj, 'sf.emit_box'))
            ln = (0.0, 0.0, 1.0)
        else:
            lp = (0.0, 0.0, 0.0)
            ln = unit_random(g, seed, idx, 41)
        g.feed(n.inputs['Position'], ctx.to_world(lp) if ctx.world else lp)
        births = n.outputs[0]
        normal = g.vector('NORMALIZE', ctx.to_world_dir(ln)) if ctx.world else ln

    if births is None:
        return alive, next_id

    idx = g.node('GeometryNodeInputIndex').outputs[0]
    bpos = g.node('GeometryNodeInputPosition').outputs[0]
    dm = s.emit_direction
    if dm == 'AXIS':
        d0 = g.vector('NORMALIZE', ctx.to_world_dir(g.driven_vector(obj, 'sf.emit_axis')) if ctx.world else g.driven_vector(obj, 'sf.emit_axis'))
    elif dm == 'OUTWARD':
        d0 = g.vector('NORMALIZE', g.vector('SUBTRACT', bpos, ctx.origin))
    elif dm == 'RANDOM':
        d0 = unit_random(g, seed, idx, 51)
    else:
        d0 = normal
    rv = unit_random(g, seed, idx, 61)
    perp = g.vector('NORMALIZE', g.vector('SUBTRACT', rv, g.vector('SCALE', d0, g.vector('DOT_PRODUCT', rv, d0))))
    ang = g.math('MULTIPLY', P('emit_spread'), g.math('SQRT', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 63.0), idx)))
    direction = g.vector('ADD', g.vector('SCALE', d0, g.math('COSINE', ang)), g.vector('SCALE', perp, g.math('SINE', ang)))
    speed = g.math('ADD', P('emit_speed'), g.math('MULTIPLY', rand(g, 'FLOAT', -1.0, 1.0, g.math('ADD', seed, 1.0), idx), P('emit_speed_random')))
    smooth = ctx.em_vel is not None and s.emit_smooth
    if smooth:
        ago = g.math('MULTIPLY', rand(g, 'FLOAT', 0.0, 1.0, g.math('ADD', seed, 6.0), idx, 'Birth moment'), ctx.dt)
        t = g.math('SUBTRACT', 1.0, g.math('DIVIDE', ago, g.math('MAXIMUM', ctx.dt, 1e-6)))

        def parts(m, label):
            n = g.node('FunctionNodeSeparateTransform', label)
            g.feed(n.inputs[0], m)
            return n.outputs

        a_, b_ = parts(ctx.M_prev, 'Last frame'), parts(ctx.M, 'This frame')
        rm = g.node('ShaderNodeMix', 'Rotation then', data_type='ROTATION')
        g.feed(sock(rm, 'Factor', 'VALUE'), t)
        g.feed(sock(rm, 'A', 'ROTATION'), a_['Rotation'])
        g.feed(sock(rm, 'B', 'ROTATION'), b_['Rotation'])
        ct = g.node('FunctionNodeCombineTransform', 'Transform then')
        g.feed(ct.inputs['Translation'], vmix(g, a_['Translation'], b_['Translation'], t))
        g.feed(ct.inputs['Rotation'], sock(rm, 'Result', 'ROTATION', out=True))
        g.feed(ct.inputs['Scale'], vmix(g, a_['Scale'], b_['Scale'], t))
        mm = g.node('FunctionNodeMatrixMultiply', 'Then from now')
        g.feed(mm.inputs[0], ct.outputs[0])
        g.feed(mm.inputs[1], ctx.Minv)
        delta = mm.outputs[0]
        td = g.node('FunctionNodeTransformDirection', 'Launch direction then')
        g.feed(td.inputs[0], direction)
        g.feed(td.inputs[1], delta)
        direction = g.vector('NORMALIZE', td.outputs[0])
    bvel = g.vector('SCALE', direction, speed)
    if ctx.em_vel is not None:
        bvel = g.vector('ADD', bvel, g.vector('SCALE', ctx.em_vel, P('emit_inherit', 'v/100')))
    b = store(g, births, 'velocity', bvel, 'FLOAT_VECTOR')
    if smooth:
        tp = g.node('FunctionNodeTransformPoint', 'Birth point then')
        g.feed(tp.inputs[0], g.node('GeometryNodeInputPosition').outputs[0])
        g.feed(tp.inputs[1], delta)
        sp = g.node('GeometryNodeSetPosition', 'Smooth births')
        g.feed(sp.inputs['Geometry'], b)
        g.feed(sp.inputs['Position'], g.vector('ADD', tp.outputs[0], g.vector('SCALE', read(g, 'velocity', 'FLOAT_VECTOR'), ago)))
        b = sp.outputs[0]
        b = store(g, b, 'sf_age', ago)
    else:
        b = store(g, b, 'sf_age', 0.0)
    lv = rand(g, 'FLOAT', -1.0, 1.0, g.math('ADD', seed, 2.0), idx, 'Life jitter')
    b = store(g, b, 'sf_life', g.math('MULTIPLY', P('emit_life'), g.math('ADD', 1.0, g.math('MULTIPLY', lv, P('emit_life_random')))))
    sv = rand(g, 'FLOAT', -1.0, 1.0, g.math('ADD', seed, 3.0), idx, 'Size jitter')
    b = store(g, b, 'sf_size', g.math('MULTIPLY', P('emit_size'), g.math('ADD', 1.0, g.math('MULTIPLY', sv, P('emit_size_random')))))
    mv = rand(g, 'FLOAT', -1.0, 1.0, g.math('ADD', seed, 8.0), idx, 'Weight jitter')
    b = store(g, b, 'sf_mass1', g.math('SUBTRACT', g.math('MULTIPLY', P('emit_mass'), g.math('ADD', 1.0, g.math('MULTIPLY', mv, g.math('MULTIPLY', P('emit_mass_random'), 0.95)))), 1.0))
    b = store(g, b, 'sf_spin', g.vector('SCALE', rand(g, 'FLOAT_VECTOR', (0, 0, 0), (6.2832, 6.2832, 6.2832), g.math('ADD', seed, 4.0), idx, 'Rotation'), P('emit_rot_random')), 'FLOAT_VECTOR')
    b = store(g, b, 'sf_id', ctx.iadd(next_id, idx, 'Particle ID'), 'INT')
    b = store(g, b, 'sf_group', g.math('LESS_THAN', rand(g, 'FLOAT', 0.0, 1.0, 4242, read(g, 'sf_id', 'INT'), 'Group pick'), P('emit_group_b')))
    size = g.node('GeometryNodeAttributeDomainSize', 'Births', component='POINTCLOUD')
    g.feed(size.inputs[0], births)
    next_id = ctx.iadd(next_id, size.outputs['Point Count'], 'Next ID after births')
    if s.emit_color_mode == 'SINGLE':
        b = store(g, b, 'sf_color', g.driven_vector(obj, 'sf.emit_color'), 'FLOAT_COLOR')
    elif color_src is not None:
        b = store(g, b, 'sf_color', color_src, 'FLOAT_COLOR')
    for start, on in starts:
        sp = g.node('GeometryNodeSetPosition', 'Start on the shape')
        g.feed(sp.inputs['Geometry'], b)
        g.feed(sp.inputs['Selection'], on)
        g.feed(sp.inputs['Position'], start)
        b = sp.outputs[0]
        b = store(g, b, 'velocity', g.vector('SCALE', read(g, 'velocity', 'FLOAT_VECTOR'), g.math('SUBTRACT', 1.0, on)), 'FLOAT_VECTOR')
    return join(g, alive, b), next_id


def _build_look(ctx, parts, sim_out, mods):
    g, obj, s, P = ctx.g, ctx.obj, ctx.s, ctx.P
    lid = read(g, 'sf_id', 'INT')
    show = g.math('LESS_THAN', rand(g, 'FLOAT', 0.0, 1.0, 977, lid, 'Viewport share'), P('emit_viewport', 'v/100'))
    parts = delete(g, parts, g.math('MULTIPLY', g.node('GeometryNodeIsViewport').outputs[0], g.math('SUBTRACT', 1.0, show)))
    a = read(g, 'sf_age')
    l = g.math('MAXIMUM', read(g, 'sf_life'), 1e-4)
    life_t = g.clamp(g.math('DIVIDE', a, l))
    grow = smoothstep(g, g.clamp(g.math('DIVIDE', a, g.math('MAXIMUM', P('emit_grow'), 1e-4))))
    grow = g.math('MAXIMUM', grow, g.math('LESS_THAN', P('emit_grow'), 1e-4))
    fade = smoothstep(g, g.clamp(g.math('DIVIDE', g.math('SUBTRACT', l, a), g.math('MAXIMUM', g.math('MULTIPLY', P('emit_shrink'), l), 1e-4))))
    fade = g.math('MAXIMUM', fade, g.math('LESS_THAN', P('emit_shrink'), 1e-4))
    scale = g.math('MULTIPLY', g.math('MULTIPLY', read(g, 'sf_size'), grow), fade)
    lvel = read(g, 'velocity', 'FLOAT_VECTOR')
    speed = g.vector('LENGTH', lvel)
    lp = ctx.to_local(g.node('GeometryNodeInputPosition').outputs[0])
    has_color = s.emit_color_mode != 'MATERIAL' or s.emit_opacity < 0.999 or s.emit_fade > 1e-4
    color = read(g, 'sf_color', 'FLOAT_COLOR') if has_color else (1.0, 1.0, 1.0, 1.0)
    rotation = read(g, 'sf_spin', 'FLOAT_VECTOR')
    aligned = None
    for i, layer, m, e in mods:
        t = e.pmod
        driver_of = lambda name, expr='v', m=m: g.scalar(m, 'sf.effects[0].' + name, expr)
        if t not in {'COLOR', 'SCALE', 'SPIN'}:
            continue
        if t == 'SPIN' and e.p_spin_mode != 'ALIGN':
            continue
        w = ctx.weight(m, i, lp)
        if t == 'SPIN':
            al = g.node('FunctionNodeAlignRotationToVector', 'Align to motion', axis='Z', pivot_axis='AUTO')
            g.feed(al.inputs['Rotation'], rotation if aligned is None else aligned)
            g.feed(al.inputs['Factor'], g.math('MULTIPLY', w, g.math('GREATER_THAN', speed, 1e-4)))
            g.feed(al.inputs['Vector'], lvel)
            aligned = al.outputs[0]
            continue
        mode = e.p_color_mode if t == 'COLOR' else e.p_scale_mode
        strength = g.math('MULTIPLY', g.math('MULTIPLY', driver_of('strength'), driver_of('enabled')), g.scalar(obj, f'sf.effects[{i}].enabled'))
        if mode == 'LIFE':
            x = life_t
        elif mode == 'SPEED':
            x = g.clamp(g.math('DIVIDE', speed, driver_of('p_amount', 'max(v,0.0001)')))
        elif mode == 'RANDOM':
            x = rand(g, 'FLOAT', 0.0, 1.0, 313 + i, lid, 'Random pick')
        else:
            x = w
        factor = strength if mode == 'FIELD' else w
        if t == 'COLOR':
            has_color = True
            if mode == 'CONSTANT':
                target = g.driven_vector(m, 'sf.effects[0].p_color')
            else:
                gn = g.node('GeometryNodeGroup', 'Colour ramp')
                gn.node_tree = ramp_group(e)
                g.feed(gn.inputs[0], x)
                target = gn.outputs[0]
            color = cmix(g, color, target, factor)
        else:
            gn = g.node('GeometryNodeGroup', 'Scale curve')
            gn.node_tree = curve_group(e)
            g.feed(gn.inputs[0], x)
            scale = g.math('MULTIPLY', scale, mix(g, 1.0, gn.outputs[0], factor))
    if aligned is not None:
        rotation = aligned
    if has_color:
        parts = store(g, parts, 'sf_color', color, 'FLOAT_COLOR')
        parts = store(g, parts, 'sf_glow', P('emit_glow'))
        fa = smoothstep(g, g.clamp(g.math('DIVIDE', g.math('SUBTRACT', l, a), g.math('MAXIMUM', g.math('MULTIPLY', P('emit_fade'), l), 1e-4))))
        fa = g.math('MAXIMUM', fa, g.math('LESS_THAN', P('emit_fade'), 1e-4))
        parts = store(g, parts, 'sf_alpha', g.math('MULTIPLY', P('emit_opacity'), fa))
    mat_for = lambda: color_material() if has_color else particle_material(s.emit_preset or None)
    shape_kind = 'OBJECT' if (s.emit_instance or s.emit_collection is not None) else s.emit_shape
    if shape_kind == 'STREAK':
        al = g.node('FunctionNodeAlignRotationToVector', 'Streak along motion', axis='Z', pivot_axis='AUTO')
        g.feed(al.inputs['Vector'], lvel)
        g.feed(al.inputs['Factor'], g.math('GREATER_THAN', speed, 1e-5))
        rotation = al.outputs[0]
        long = g.math('ADD', scale, g.math('MULTIPLY', g.math('MULTIPLY', speed, P('emit_streak')), 0.5))
        scale = combine(g, scale, scale, long)
    if shape_kind == 'BLOB':
        pv = g.node('GeometryNodePointsToVolume', 'Blobs')
        g.feed(pv.inputs['Points'], parts)
        g.feed(pv.inputs['Radius'], g.math('MULTIPLY', scale, P('emit_blob')))
        pv.inputs['Resolution Mode'].default_value = 'Size'
        g.feed(pv.inputs['Voxel Size'], P('emit_blob_voxel', 'max(v,0.002)'))
        vm = g.node('GeometryNodeVolumeToMesh', 'Blobby mesh')
        g.feed(vm.inputs['Volume'], pv.outputs[0])
        blob = vm.outputs[0]
        if has_color:
            nn = g.node('GeometryNodeSampleNearest', 'Nearest particle', domain='POINT')
            g.feed(nn.inputs['Geometry'], parts)
            g.feed(nn.inputs['Sample Position'], g.node('GeometryNodeInputPosition').outputs[0])
            for an, kd in (('sf_color', 'FLOAT_COLOR'), ('sf_alpha', 'FLOAT'), ('sf_glow', 'FLOAT')):
                blob = store(g, blob, an, sample_index(g, parts, read(g, an, kd), nn.outputs['Index'], kd), kd)
        sm = g.node('GeometryNodeSetShadeSmooth')
        g.feed(sm.inputs['Geometry'], blob)
        mat = g.node('GeometryNodeSetMaterial')
        g.feed(mat.inputs['Geometry'], sm.outputs[0])
        mat.inputs['Material'].default_value = mat_for()
        result = mat.outputs[0]
    elif s.emit_shape == 'POINT' and not s.emit_instance and s.emit_collection is None:
        rad = g.node('GeometryNodeSetPointRadius')
        g.feed(rad.inputs['Points'], parts)
        g.feed(rad.inputs['Radius'], scale)
        mat = g.node('GeometryNodeSetMaterial')
        g.feed(mat.inputs['Geometry'], rad.outputs[0])
        mat.inputs['Material'].default_value = mat_for()
        result = mat.outputs[0]
    else:
        inst = g.node('GeometryNodeInstanceOnPoints', 'Particle shape')
        g.feed(inst.inputs['Points'], parts)
        if s.emit_collection is not None and not s.emit_instance:
            ci = g.node('GeometryNodeCollectionInfo', 'Particle collection', transform_space='ORIGINAL')
            ci.inputs['Collection'].default_value = s.emit_collection
            ci.inputs['Separate Children'].default_value = True
            ci.inputs['Reset Children'].default_value = True
            g.feed(inst.inputs['Instance'], ci.outputs[0])
            inst.inputs['Pick Instance'].default_value = True
            g.feed(inst.inputs['Instance Index'], rand(g, 'INT', 0, len(s.emit_collection.all_objects) - 1 if s.emit_collection.all_objects else 0, 5151, lid, 'Which object'))
        elif s.emit_instance:
            oi = g.node('GeometryNodeObjectInfo', 'Particle object', transform_space='ORIGINAL')
            oi.inputs['Object'].default_value = s.emit_instance
            oi.inputs['As Instance'].default_value = True
            g.feed(inst.inputs['Instance'], oi.outputs['Geometry'])
        else:
            if s.emit_shape == 'CUBE':
                shape = g.node('GeometryNodeMeshCube')
                shape.inputs['Size'].default_value = (2, 2, 2)
            else:
                shape = g.node('GeometryNodeMeshIcoSphere')
                shape.inputs['Radius'].default_value = 1.0
                shape.inputs['Subdivisions'].default_value = 2
            smooth = g.node('GeometryNodeSetShadeSmooth')
            g.feed(smooth.inputs['Geometry'], shape.outputs['Mesh'])
            smooth.inputs['Shade Smooth'].default_value = s.emit_shape != 'CUBE'
            mat = g.node('GeometryNodeSetMaterial')
            g.feed(mat.inputs['Geometry'], smooth.outputs[0])
            mat.inputs['Material'].default_value = mat_for()
            g.feed(inst.inputs['Instance'], mat.outputs[0])
        g.feed(inst.inputs['Rotation'], rotation)
        g.feed(inst.inputs['Scale'], scale)
        result = inst.outputs['Instances']
    if s.emit_trail_only and s.emit_trail:
        result = None
    if s.emit_trail:
        tr = sim_out.outputs['Trails']
        tr = delete(g, tr, g.math('MULTIPLY', g.node('GeometryNodeIsViewport').outputs[0], g.math('GREATER_THAN', rand(g, 'FLOAT', 0.0, 1.0, 977, read(g, 'sf_id', 'INT'), 'Viewport share'), P('emit_viewport', 'v/100'))))
        t = g.math('DIVIDE', read(g, 'sf_tage'), g.math('MAXIMUM', g.math('SUBTRACT', P('emit_trail_length'), 1.0), 1.0))
        tr = store(g, tr, 'sf_trail', t)
        tr = store(g, tr, 'sf_alpha', g.math('MULTIPLY', P('emit_opacity'), g.math('SUBTRACT', 1.0, g.math('MULTIPLY', t, P('emit_trail_fade')))))
        pc = g.node('GeometryNodePointsToCurves', 'Trails')
        g.feed(pc.inputs['Points'], tr)
        g.feed(pc.inputs['Curve Group ID'], read(g, 'sf_id', 'INT'))
        g.feed(pc.inputs['Weight'], read(g, 'sf_tage'))
        cr = g.node('GeometryNodeSetCurveRadius', 'Trail taper')
        g.feed(cr.inputs['Curve'], pc.outputs[0])
        g.feed(cr.inputs['Radius'], g.math('MULTIPLY', P('emit_trail_width'), g.math('SUBTRACT', 1.0, g.math('MULTIPLY', t, P('emit_trail_taper')))))
        trails = cr.outputs[0]
        if s.emit_trail_mesh:
            prof = g.node('GeometryNodeCurvePrimitiveCircle', 'Trail profile')
            prof.inputs['Resolution'].default_value = 6
            prof.inputs['Radius'].default_value = 1.0
            cm = g.node('GeometryNodeCurveToMesh', 'Trail tubes')
            g.feed(cm.inputs['Curve'], trails)
            g.feed(cm.inputs['Profile Curve'], prof.outputs['Curve'])
            if 'Scale' in cm.inputs:
                g.feed(cm.inputs['Scale'], g.node('GeometryNodeInputRadius').outputs[0])
            sm = g.node('GeometryNodeSetShadeSmooth')
            g.feed(sm.inputs['Geometry'], cm.outputs[0])
            trails = sm.outputs[0]
        tm = g.node('GeometryNodeSetMaterial', 'Trail material')
        g.feed(tm.inputs['Geometry'], trails)
        tm.inputs['Material'].default_value = mat_for()
        result = tm.outputs[0] if result is None else join(g, result, tm.outputs[0])
    if ctx.world:
        back = g.node('GeometryNodeTransform', 'Back to object space')
        g.feed(back.inputs['Geometry'], result)
        back.inputs['Mode'].default_value = 'Matrix'
        g.feed(back.inputs['Transform'], ctx.Minv)
        result = back.outputs[0]
    guide = emitter_guide(g, obj)
    if guide is not None:
        result = join(g, result, guide)
    return result


def _build(g, obj):
    s = obj.sf
    out = g.node('NodeGroupOutput')
    sim_in = g.node('GeometryNodeSimulationInput', 'Particles · previous frame')
    sim_out = g.node('GeometryNodeSimulationOutput', 'Particles · next frame')
    sim_in.pair_with_output(sim_out)
    sim_out.state_items.new('INT', 'Next ID')
    sim_in.inputs['Next ID'].default_value = 1
    next_id = sim_in.outputs['Next ID']

    ctx = _ParticleCtx(g, obj, sim_in, sim_out)
    mods = links(obj)

    v, kills, collide, spin, sticky, starts, held, spawns, pre_store = _apply_motion_modifiers(ctx, mods)
    prev = ctx.prev
    for item in pre_store:
        if len(item) == 2:
            prev = store(g, prev, item[0], item[1])
        else:
            name, val, kind, sel = item
            n = g.node('GeometryNodeStoreNamedAttribute', name, data_type=kind, domain='POINT')
            g.feed(n.inputs['Geometry'], prev)
            n.inputs['Name'].default_value = name
            g.feed(n.inputs['Selection'], sel)
            g.feed(n.inputs['Value'], val)
            prev = n.outputs[0]

    state = store(g, prev, 'velocity', v, 'FLOAT_VECTOR')
    if held is not None:
        state = store(g, state, 'sf_hold', g.math('MAXIMUM', read(g, 'sf_hold'), held))
    setp = g.node('GeometryNodeSetPosition', 'Integrate')
    g.feed(setp.inputs['Geometry'], state)
    g.feed(setp.inputs['Offset'], g.vector('SCALE', read(g, 'velocity', 'FLOAT_VECTOR'), ctx.dt))
    state = setp.outputs[0]
    if spin is not None:
        state = store(g, state, 'sf_spin', g.vector('ADD', read(g, 'sf_spin', 'FLOAT_VECTOR'), spin), 'FLOAT_VECTOR')

    state = _apply_collisions(ctx, state, collide)
    state = _apply_sticky(ctx, state, sticky)
    state = store(g, state, 'sf_age', g.math('ADD', read(g, 'sf_age'), g.math('MULTIPLY', ctx.dt, g.math('SUBTRACT', 1.0, read(g, 'sf_hold')))))

    dead = g.math('GREATER_THAN', read(g, 'sf_age'), read(g, 'sf_life'))
    for k in kills:
        dead = g.math('MAXIMUM', dead, k)
    dead = _apply_camera_kill(ctx, dead)
    dead, children, next_id = _apply_spawns(ctx, state, dead, spawns, collide, next_id)

    alive = delete(g, state, dead)
    if children:
        alive = join(g, alive, *children)

    state, next_id = _build_births(ctx, alive, starts, next_id)
    g.feed(sim_out.inputs['Geometry'], state)
    if s.emit_trail:
        sim_out.state_items.new('GEOMETRY', 'Trails')
        aged = store(g, sim_in.outputs['Trails'], 'sf_tage', g.math('ADD', read(g, 'sf_tage'), 1.0))
        aged = delete(g, aged, g.math('GREATER_THAN', read(g, 'sf_tage'), g.math('SUBTRACT', ctx.P('emit_trail_length'), 0.5)))
        g.feed(sim_out.inputs['Trails'], join(g, aged, store(g, state, 'sf_tage', 0.0)))
    g.feed(sim_out.inputs['Next ID'], next_id)
    if ctx.world:
        g.feed(sim_out.inputs['Emitter location'], ctx.origin)
        sim_out.inputs['Emitter seen'].default_value = 1
        g.feed(sim_out.inputs['Emitter transform'], ctx.M)

    result = _build_look(ctx, sim_out.outputs['Geometry'], sim_out, mods)
    g.feed(out.inputs[0], result)


def emitter_guide(g,obj):
    """Wire outline of a shape emitter, viewport only (edges never render)."""
    s=obj.sf;kind=s.emit_from
    if kind not in {'DISC','SPHERE','BOX','RECT','GRID'}:return None
    R=g.scalar(obj,'sf.emit_radius')
    def circle(radius,rot=None):
        c=g.node('GeometryNodeMeshCircle','Guide',fill_type='NONE');c.inputs['Vertices'].default_value=48;g.feed(c.inputs['Radius'],radius)
        if rot is None:return c.outputs[0]
        tr=g.node('GeometryNodeTransform','Guide turn');g.feed(tr.inputs['Geometry'],c.outputs[0]);tr.inputs['Rotation'].default_value=rot
        return tr.outputs[0]
    if kind=='DISC':parts=[circle(R),circle(g.math('MULTIPLY',R,g.scalar(obj,'sf.emit_inner')))]
    elif kind=='SPHERE':parts=[circle(R),circle(R,(1.5708,0,0)),circle(R,(0,1.5708,0))]
    else:
        size=g.driven_vector(obj,'sf.emit_box')
        if kind=='RECT' or (kind=='GRID' and s.emit_grid[2]<=1):size=g.vector('MULTIPLY',size,(1.0,1.0,0.0))
        cube=g.node('GeometryNodeMeshCube','Guide box');g.feed(cube.inputs['Size'],size)
        wire=g.node('GeometryNodeDeleteGeometry','Edges only',domain='FACE',mode='ONLY_FACE');g.feed(wire.inputs['Geometry'],cube.outputs['Mesh'])
        parts=[wire.outputs[0]]
    sw=g.node('GeometryNodeSwitch','Viewport only',input_type='GEOMETRY')
    g.feed(sw.inputs['Switch'],g.node('GeometryNodeIsViewport').outputs[0]);g.feed(sw.inputs['True'],join(g,*parts))
    return sw.outputs[0]


# ---------------------------------------------------------------- modifier objects
# Like X-Particles / NeXus: every modifier is an object in the scene. Its transform is its
# handle (Gravity's arrow aims the pull, a Vortex spins around its own Z, a Collide floor is
# its own plane), its Fields say where it acts, and any number of emitters can use it.
# An emitter's stack is the ordered list of modifiers it uses; order matters.
SPATIAL={'GRAVITY','WIND','TURBULENCE','VORTEX','ATTRACT','COLLIDE'}


def _polyline(points,closed=False):
    return points,[(a,a+1) for a in range(len(points)-1)]+([(len(points)-1,0)] if closed else [])


def _circle(r,z=0.0,n=32,plane='XY'):
    import math
    pts=[]
    for i in range(n):
        a=i/n*math.tau;c,s_=r*math.cos(a),r*math.sin(a)
        pts.append((c,s_,z) if plane=='XY' else (c,z,s_) if plane=='XZ' else (z,c,s_))
    return _polyline(pts,True)


def _arrow(length=1.0,head=0.18):
    return [((0,0,0),(0,0,-length)),((0,0,-length),(head,0,-length+head*1.6)),((0,0,-length),(-head,0,-length+head*1.6)),
            ((0,0,-length),(0,head,-length+head*1.6)),((0,0,-length),(0,-head,-length+head*1.6))]


def pm_mesh(kind):
    """Wire guide for a modifier object. Edges only, so it never renders."""
    import math
    parts=[]  # (points, edges) pairs
    segs=[]   # loose segments
    if kind=='GRAVITY':
        segs+=_arrow(1.0);parts.append(_circle(0.12))
    elif kind=='WIND':
        for x in (-0.25,0.0,0.25):segs+=[((x,0,0),(x,0,-1.0 if x==0 else -0.7))]
        segs+=_arrow(1.0)
    elif kind=='TURBULENCE':
        n=96;pts=[(0.05+0.45*i/n)*math.cos(i/n*math.tau*2.5) for i in range(n+1)]
        parts.append(_polyline([((0.05+0.45*i/n)*math.cos(i/n*math.tau*2.5),(0.05+0.45*i/n)*math.sin(i/n*math.tau*2.5),0) for i in range(n+1)]))
        r=0.5;v=[(x,y,z) for z in (-r,r) for y in (-r,r) for x in (-r,r)]
        segs+=[(v[i],v[j]) for i in range(8) for j in range(i+1,8) if sum(a!=b for a,b in zip(v[i],v[j]))==1]
        segs+=_arrow(1.0)
    elif kind=='VORTEX':
        for z,r in ((0.6,0.6),(0.2,0.42),(-0.2,0.26),(-0.6,0.12)):parts.append(_circle(r,z))
        segs+=[((0,0,-0.8),(0,0,0.9)),((0,0,0.9),(0.08,0,0.75)),((0,0,0.9),(-0.08,0,0.75))]
    elif kind=='ATTRACT':
        parts+=[_circle(0.15),_circle(0.15,plane='XZ'),_circle(0.15,plane='YZ')]
        for d in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1)):
            segs.append((tuple(0.6*c for c in d),tuple(0.25*c for c in d)))
    elif kind=='COLLIDE':
        s_=1.0;parts.append(_polyline([(-s_,-s_,0),(s_,-s_,0),(s_,s_,0),(-s_,s_,0)],True))
        for t in (-0.5,0.0,0.5):segs+=[((t,-s_,0),(t,s_,0)),((-s_,t,0),(s_,t,0))]
        segs+=[((0,0,0),(0,0,0.4)),((0,0,0.4),(0.07,0,0.3)),((0,0,0.4),(-0.07,0,0.3))]
    elif kind=='CURVE':
        parts.append(_polyline([(-0.5+i/20,0,0.25*math.sin(i/20*math.tau)) for i in range(21)]))
        segs+=[((0.5,0,0),(0.4,0,0.08)),((0.5,0,0),(0.4,0,-0.08))]
    elif kind=='KILL':
        parts.append(_circle(0.3));segs+=[((-0.2,-0.2,0),(0.2,0.2,0)),((-0.2,0.2,0),(0.2,-0.2,0))]
    elif kind=='FOLLOW':
        parts.append(_polyline([(-0.5+i/10,0,0.15*math.cos((i/10-0.5)*math.pi)) for i in range(11)]))
        segs+=[((0,0,0.5),(0,0,0.2)),((0,0,0.2),(0.07,0,0.3)),((0,0,0.2),(-0.07,0,0.3))]
    elif kind=='SPAWN':
        parts.append(_circle(0.1))
        for a in range(0,360,45):
            c,s_=math.cos(math.radians(a)),math.sin(math.radians(a));segs.append(((0.18*c,0.18*s_,0),(0.4*c,0.4*s_,0)))
    elif kind=='STICKY':
        parts.append(_circle(0.12,0.12));segs+=[((-0.4,0,0),(0.4,0,0)),((0,0,0.6),(0,0,0.28))]
    elif kind=='FREEZE':
        for a in range(0,180,60):
            c,s_=0.3*math.cos(math.radians(a)),0.3*math.sin(math.radians(a));segs.append(((-c,-s_,0),(c,s_,0)))
    elif kind=='DRAG':
        parts.append(_polyline([(0.3*math.cos(math.radians(a)),0,0.3*math.sin(math.radians(a))) for a in range(0,181,15)]))
        segs+=[((0.3,0,0),(0,0,-0.3)),((-0.3,0,0),(0,0,-0.3)),((0,0,0.3),(0,0,-0.3))]
    elif kind=='LIMIT':
        parts.append(_polyline([(0.3*math.cos(math.radians(a)),0,0.3*math.sin(math.radians(a))) for a in range(0,181,15)]));segs.append(((0,0,0),(0.15,0,0.22)))
    elif kind=='SPIN':
        parts.append(_polyline([(0.3*math.cos(math.radians(a)),0.3*math.sin(math.radians(a)),0) for a in range(-60,241,15)]))
    elif kind=='COLOR':
        parts.append(_polyline([(-0.35,0,-0.08),(0.35,0,-0.08),(0.35,0,0.08),(-0.35,0,0.08)],True));segs+=[((-0.12,0,-0.08),(-0.12,0,0.08)),((0.12,0,-0.08),(0.12,0,0.08))]
    else:  # SCALE
        parts+=[_polyline([(-0.3,-0.3,0),(0.0,-0.3,0),(0.0,0.0,0),(-0.3,0.0,0)],True),_polyline([(-0.3,-0.3,0),(0.3,-0.3,0),(0.3,0.3,0),(-0.3,0.3,0)],True)]
    verts=[];edges=[]
    for pts,ed in parts:
        o=len(verts);verts+=list(pts);edges+=[(a+o,b+o) for a,b in ed]
    for a,b in segs:
        o=len(verts);verts+=[a,b];edges.append((o,o+1))
    mesh=bpy.data.meshes.new(PMOD_LABEL.get(kind,kind)+' guide');mesh.from_pydata(verts,edges,[])
    return mesh


def make_modifier(context,kind,near=None,**values):
    """A new modifier object, placed by the emitter it is made for."""
    import math
    from mathutils import Vector
    from . import icons
    m=bpy.data.objects.new(PMOD_LABEL.get(kind,kind),pm_mesh(kind))
    cols=list(near.users_collection) if near is not None else []
    (cols[0] if cols else context.collection).objects.link(m)
    m.display_type='WIRE';m.show_in_front=True;m.hide_render=True
    s=m.sf;s.kind='PMODIFIER';s.ui_deformer_tab='SHAPE'
    e=s.effects.add();e.name=m.name;e.layer_type='PMOD';e.pmod=kind;e.strength=1.0;e.enabled=True
    ramp=values.pop('ramp',None);direction=values.pop('p_dir',None);height=values.pop('p_height',None)
    for k,v in {**DEFAULTS.get(kind,{}),**values}.items():setattr(e,k,v)
    _uid(e)
    if kind=='COLOR':
        ramp_group(e)
        if ramp:set_ramp(e,ramp)
    if kind=='SCALE':curve_group(e)
    base=near.matrix_world.translation.copy() if near is not None else context.scene.cursor.location.copy()
    if kind=='COLLIDE':m.location=(base.x,base.y,0.0 if height is None else height)
    elif kind in {'VORTEX','ATTRACT','TURBULENCE'}:m.location=base
    else:
        others=len(links(near)) if near is not None else 0
        m.location=base+Vector((1.4,0.0,0.6*others))
    if direction is not None and Vector(direction).length>1e-6:
        m.rotation_euler=Vector((0,0,-1)).rotation_difference(Vector(direction).normalized()).to_euler()
    elif kind=='WIND':m.rotation_euler=(0.0,-math.pi/2,0.0)
    m.color=(*icons.kind_colour(m),1.0)
    s.needs_rebuild=False
    return m


def link_modifier(obj,m,index=None):
    """Put modifier object `m` in this emitter's stack (bottom, or at stack position `index`)."""
    s=obj.sf
    if not s.effects:s.effects.add().name='Birth mask'
    for i,l in enumerate(s.effects):
        if i>0 and l.layer_type=='PMOD' and l.p_modifier==m:return i
    l=s.effects.add();l.layer_type='PMOD';l.p_modifier=m;l.name=m.name;l.enabled=True;l.strength=1.0
    l['sf_linked']=True
    if m.sf.effects:l.pmod=m.sf.effects[0].pmod
    i=len(s.effects)-1
    if index is not None:
        try:i=move_modifier(obj,i,index)
        except ValueError:pass  # NLA tracks lock the layer order: the slot stays at the bottom
    return i


NLA_NOTE=' was added at the bottom: NLA tracks lock the order of this stack'


def _bottom(obj,want,got):
    """True when link_modifier could not put the slot where it was asked (NLA lock)."""
    return want is not None and got>max(1,want) and got==len(obj.sf.effects)-1


def unlink_modifier(obj,index):
    from . import layers
    s=obj.sf
    if not 0<index<len(s.effects):return False
    layers.remap(obj,{i:(None if i==index else i-1 if i>index else i) for i in range(len(s.effects))})
    s.effects.remove(index);s.active_effect=0
    return True


def delete_modifier(m):
    """Delete a modifier object; every emitter that used it drops it."""
    users=modifier_users(m)
    if m.sf.effects:drop_helpers(m.sf.effects[0],m)
    data=m.data;bpy.data.objects.remove(m,do_unlink=True)
    if data is not None and data.users==0:bpy.data.meshes.remove(data)
    for u in users:prune(u)
    return users


def prune(obj):
    """Drop stack slots whose modifier object was deleted. Returns True when something changed."""
    s=obj.sf;dead=[]
    for i,l in enumerate(s.effects):
        if i==0 or l.layer_type!='PMOD' or not l.get('sf_linked'):continue
        m=l.p_modifier
        try:bad=m is None or not m.users_scene
        except ReferenceError:bad=True
        if bad:dead.append(i)
    for i in reversed(dead):
        try:unlink_modifier(obj,i)
        except ValueError:pass
    return bool(dead)


def prune_all():
    from .engine import sf_objects
    changed=[o for o in sf_objects() if o.sf.kind=='EMITTER' and o.users_scene and prune(o)]
    for o in changed:build(o,force=True)
    return bool(changed)


def move_modifier(obj,old,new):
    from . import layers
    s=obj.sf;new=max(1,min(new,len(s.effects)-1))
    if old==new or old<1:return old
    order=list(range(len(s.effects)));item=order.pop(old);order.insert(new,item)
    layers.remap(obj,{o:i for i,o in enumerate(order)})
    s.effects.move(old,new)
    return new


def rebuild_users(m):
    for u in modifier_users(m):build(u)


def add_modifier(obj,kind,context=None,**values):
    """Make a modifier object for this emitter and put it at the bottom of its stack."""
    m=make_modifier(context or bpy.context,kind,near=obj,**values)
    link_modifier(obj,m)
    return m


def _objects_from_layers(obj):
    """Modifiers that lived inside the emitter (0.21 preview) become modifier objects, same order."""
    from .layers import copy_settings
    from mathutils import Vector
    for i,l in list(enumerate(obj.sf.effects)):
        if i==0 or l.layer_type!='PMOD' or l.p_modifier is not None:continue
        m=make_modifier(bpy.context,l.pmod,near=obj)
        copy_settings(l,m.sf.effects[0]);m.sf.effects[0].name=m.name;m.sf.effects[0].p_modifier=None
        if l.pmod in {'GRAVITY','WIND'} and Vector(l.p_dir).length>1e-6:
            m.rotation_euler=Vector((0,0,-1)).rotation_difference(Vector(l.p_dir).normalized()).to_euler()
        if l.pmod=='COLLIDE':
            z=l.p_height
            m.location=(obj.matrix_world@Vector((0,0,z))) if obj.sf.emit_local else Vector((m.location.x,m.location.y,z))
        if l.pmod in {'VORTEX','ATTRACT'} and l.p_object is not None:
            m.location=l.p_object.matrix_world.translation.copy();m.rotation_euler=l.p_object.matrix_world.to_euler()
        from . import layers
        try:layers.remap_fields(l,{j:None for j in range(len(l.fields))})
        except ValueError:pass
        for f in reversed(range(len(l.fields))):l.fields.remove(f)
        l.p_modifier=m;l.name=m.name;l['sf_linked']=True;l.strength=1.0


def target_emitters(context):
    """Emitters a new modifier should go on: selected emitters, the emitter being edited, the
    emitters using the selected modifier, or the only emitter in the scene."""
    from .ui import editor_object
    out=[o for o in context.selected_objects if o.sf.kind=='EMITTER']
    ed=editor_object(context)
    if ed is not None and ed.sf.kind=='EMITTER' and ed not in out:out.append(ed)
    if ed is not None and ed.sf.kind=='PMODIFIER':out+=[u for u in modifier_users(ed) if u not in out]
    if not out:
        try:
            from .stack import current
            it=current(context)
            if it is not None and it.gowner is not None and it.gowner.sf.kind=='EMITTER':out.append(it.gowner)
        except (AttributeError,ReferenceError,ImportError):pass
    if not out:
        ems=[o for o in context.scene.objects if o.sf.kind=='EMITTER']
        if len(ems)==1:out=ems
    return out


def drop_helpers(effect,owner=None):
    if not effect.p_uid:return
    others=[o for o in bpy.data.objects if o!=owner and o.sf.kind=='PMODIFIER' and o.sf.effects and o.sf.effects[0].p_uid==effect.p_uid]
    if others:return
    for get in (ramp_group,curve_group):
        ng=get(effect,create=False)
        if ng is not None:bpy.data.node_groups.remove(ng)


def apply_preset(obj,preset,rebuild=True):
    base,stack=LOOKS.get(preset,LOOKS['NONE'])
    s=obj.sf
    obj['sf_particles_v']=PARTICLES_VERSION
    for key,value in base.items():setattr(s,key,value)
    for i,l,m,e in reversed(links(obj)):
        unlink_modifier(obj,i)
        if not modifier_users(m):delete_modifier(m)
    for i in range(len(s.effects)-1,0,-1):
        if s.effects[i].layer_type=='PMOD':unlink_modifier(obj,i)
    for spec in stack:
        spec=dict(spec);add_modifier(obj,spec.pop('pmod'),**spec)
    s.emit_preset=preset;s.active_effect=0
    if rebuild:build(obj,force=True)


def make(context,source=None,preset='NONE',location=None,shape=None):
    mesh=bpy.data.meshes.new('SF Emitter host')
    obj=bpy.data.objects.new('SF Particles',mesh);context.collection.objects.link(obj)
    obj.location=context.scene.cursor.location.copy() if location is None and source is None else ((0,0,0) if location is None else location)
    obj['sf_particles_v']=PARTICLES_VERSION
    s=obj.sf;s.kind='EMITTER';s.effects.add().name='Birth mask';s.ui_deformer_tab='SHAPE'
    s.emit_source=source;s.emit_local=False
    s.emit_from=shape or ('OBJECT' if source is not None else 'DISC')
    apply_preset(obj,preset,rebuild=False)
    sc=context.scene;s.emit_start=sc.frame_start;s.emit_end=sc.frame_end
    build(obj,force=True);return obj


def emitters_for(source):
    return [o for o in bpy.data.objects if o.sf.kind=='EMITTER' and o.sf.emit_source==source]


def _emitter(context,name=''):
    if name:
        o=bpy.data.objects.get(name)
        return o if o and o.sf.kind=='EMITTER' else None
    from .ui import editor_object
    obj=editor_object(context)
    return obj if obj and obj.sf.kind=='EMITTER' else None


def focus_tab(obj,tab):
    # An emitter's own Field stack (births) is always slot 0; modifiers carry their own Fields.
    obj.sf.active_effect=0


# ---------------------------------------------------------------- operators
EMIT_SHAPES=[('OBJECT','From Object','Emit from the selected object'),('POINT','Point','Emit from a point at the 3D cursor'),
             ('DISC','Disc','Emit from a disc or ring at the 3D cursor'),('SPHERE','Sphere','Emit from a sphere at the 3D cursor'),('BOX','Box','Emit from a box volume at the 3D cursor')]


class SF_OT_add_emitter(bpy.types.Operator):
    bl_idname='studio_fields.add_emitter';bl_label='Particle Emitter'
    bl_description='Emit particles from the selected object, or from a shape if nothing is selected. Then add Modifiers to move, collide and colour them'
    bl_options={'REGISTER','UNDO'}
    preset:EnumProperty(items=PRESET_ITEMS,default='NONE')
    shape:EnumProperty(items=[('AUTO','Auto','Selected object, else a disc')]+EMIT_SHAPES,default='AUTO')
    def execute(self,context):
        ob=context.object
        src=ob if ob and ob.select_get() and ob.type in {'MESH','CURVE','CURVES'} and ob.sf.kind not in {'FIELD','EMITTER','WEIGHTMAP','DISSOLVE','PMODIFIER','EFFECTOR'} else None
        if self.shape=='OBJECT' and src is None:
            self.report({'WARNING'},'Select the mesh or curve to emit from first');return {'CANCELLED'}
        shape=None if self.shape=='AUTO' else self.shape
        obj=make(context,src if shape in (None,'OBJECT') else None,self.preset,shape=shape)
        if obj.sf.emit_from!='OBJECT':self.report({'INFO'},'Emitter added at the 3D cursor. Add Modifiers from the Particles tab')
        activate(context,obj);return {'FINISHED'}


class SF_OT_emitter_preset(bpy.types.Operator):
    bl_idname='studio_fields.emitter_preset';bl_label='Starting Point'
    bl_description='Replace this emitter\'s modifiers and birth settings with a starting point. Everything stays editable'
    bl_options={'REGISTER','UNDO'}
    preset:EnumProperty(items=PRESET_ITEMS)
    def execute(self,context):
        obj=_emitter(context)
        if not obj:return {'CANCELLED'}
        try:apply_preset(obj,self.preset)
        except ValueError as exc:self.report({'WARNING'},str(exc));return {'CANCELLED'}
        return {'FINISHED'}


class SF_OT_emitter_bake(bpy.types.Operator):
    bl_idname='studio_fields.emitter_bake';bl_label='Bake Simulation'
    bl_description='Cache the simulation for smooth playback and rendering. Free the bake before changing settings'
    bl_options={'REGISTER'}
    free:bpy.props.BoolProperty(default=False)
    def execute(self,context):
        from .ui import editor_object
        obj=editor_object(context)
        if not obj:return {'CANCELLED'}
        with context.temp_override(selected_objects=[obj],active_object=obj,object=obj):
            if self.free:bpy.ops.object.simulation_nodes_cache_delete(selected=True)
            else:bpy.ops.object.simulation_nodes_cache_bake(selected=True)
        from .stack import note_bake;note_bake(context,obj,not self.free)  # the Stack's bake icon
        return {'FINISHED'}


class SF_OT_pmod_add(bpy.types.Operator):
    bl_idname='studio_fields.pmod_add';bl_label='Add Particle Modifier'
    bl_description='Add a modifier object. Selected emitters use it straight away, below their selected modifier'
    bl_options={'REGISTER','UNDO'}
    kind:EnumProperty(items=PMOD_ITEMS)
    emitter_name:StringProperty()  # only the Scene Stack's Add menu sets it
    @classmethod
    def description(cls,context,props):
        return next((d for k,_,_,d,_ in PMODS if k==props.kind),cls.bl_description)+'. Selected emitters use it straight away'
    def execute(self,context):
        targets=[_emitter(context,self.emitter_name)] if self.emitter_name else target_emitters(context)
        targets=[t for t in targets if t is not None]
        m=make_modifier(context,self.kind,near=targets[0] if targets else None)
        for t in targets:
            want=insert_index(t,context,bool(self.emitter_name));got=link_modifier(t,m,want)
            if _bottom(t,want,got):self.report({'INFO'},m.name+NLA_NOTE)
            t.sf.ui_pmod_active=m;build(t,force=True)
        activate(context,m)
        if not targets:self.report({'INFO'},m.name+' added. Select emitters and click Add to Selected Emitters to use it')
        return {'FINISHED'}


class SF_OT_pmod_link(bpy.types.Operator):
    bl_idname='studio_fields.pmod_link';bl_label='Use Modifier'
    bl_description='Let this emitter use a modifier that is already in the scene (it is shared, not copied)'
    bl_options={'REGISTER','UNDO'}
    emitter_name:StringProperty();modifier_name:StringProperty()
    def execute(self,context):
        e=_emitter(context,self.emitter_name);m=bpy.data.objects.get(self.modifier_name)
        if not e or not m:return {'CANCELLED'}
        want=insert_index(e);got=link_modifier(e,m,want)
        if _bottom(e,want,got):self.report({'INFO'},m.name+NLA_NOTE)
        e.sf.ui_pmod_active=m;build(e,force=True);return {'FINISHED'}


class SF_OT_pmod_to_selected(bpy.types.Operator):
    bl_idname='studio_fields.pmod_to_selected';bl_label='Add to Selected Emitters'
    bl_description='Every selected emitter starts using this modifier, at the bottom of its stack'
    bl_options={'REGISTER','UNDO'}
    modifier_name:StringProperty()
    def execute(self,context):
        m=bpy.data.objects.get(self.modifier_name)
        if not m:return {'CANCELLED'}
        ems=[o for o in context.selected_objects if o.sf.kind=='EMITTER']
        if not ems:self.report({'INFO'},'Select one or more emitters too (Shift+click), then try again.');return {'CANCELLED'}
        for e in ems:link_modifier(e,m);build(e,force=True)
        return {'FINISHED'}


class SF_OT_pmod_select(bpy.types.Operator):
    bl_idname='studio_fields.pmod_select';bl_label='Edit Birth Fields'
    bl_description='Edit the Fields that decide where this emitter gives birth'
    index:IntProperty()
    def execute(self,context):
        obj=_emitter(context)
        if not obj:return {'CANCELLED'}
        obj.sf.active_effect=0;return {'FINISHED'}


class SF_OT_pmod_move(bpy.types.Operator):
    bl_idname='studio_fields.pmod_move';bl_label='Move Modifier'
    bl_description='Modifiers run from top to bottom. Order matters: Drag after Gravity limits the fall'
    bl_options={'UNDO'}
    emitter_name:StringProperty();index:IntProperty();direction:IntProperty()
    def execute(self,context):
        obj=_emitter(context,self.emitter_name)
        if not obj:return {'CANCELLED'}
        keys=[i for i,_,_,_ in links(obj)]
        if self.index not in keys:return {'CANCELLED'}
        n=keys.index(self.index)+self.direction
        if not 0<=n<len(keys):return {'CANCELLED'}
        try:move_modifier(obj,self.index,keys[n])
        except ValueError as exc:self.report({'WARNING'},str(exc));return {'CANCELLED'}
        build(obj,force=True);return {'FINISHED'}


CLIPBOARD=[]  # names of copied particle modifier objects, top to bottom


def copy_modifiers(obj,index=-1):
    """Put one modifier (stack slot `index`) or the whole stack of `obj` on the clipboard."""
    mods=[m for i,l,m,e in links(obj) if index<0 or i==index]
    CLIPBOARD[:]=[m.name for m in mods]
    return len(mods)


def paste_modifiers(context,targets,linked=False):
    """Add the copied modifiers to the bottom of each target's stack. Not linked: each emitter
    gets its own independent copies. Linked: they share the same modifier objects."""
    from .stack import copy_pmod
    src=[bpy.data.objects.get(n) for n in CLIPBOARD]
    src=[m for m in src if m is not None and m.sf.kind=='PMODIFIER']
    if not src:return 0
    n=0
    for obj in targets:
        for m in src:
            if linked and any(l.layer_type=='PMOD' and l.p_modifier==m for l in obj.sf.effects):continue
            link_modifier(obj,m if linked else copy_pmod(m));n+=1
        build(obj,force=True)
    return n


def paste_targets(context,name=''):
    o=bpy.data.objects.get(name) if name else None
    if o is not None:return [o] if o.sf.kind=='EMITTER' else []
    sel=[o for o in context.selected_objects if o.sf.kind=='EMITTER']
    a=context.active_object
    if a is not None and a.sf.kind=='EMITTER' and a not in sel:sel.append(a)
    return sel


class SF_OT_pmod_copy(bpy.types.Operator):
    bl_idname='studio_fields.pmod_copy';bl_label='Copy Modifiers'
    bl_description='Copy this modifier (or the whole stack) so you can paste it onto other emitters'
    emitter_name:StringProperty();index:IntProperty(default=-1)
    def execute(self,context):
        obj=_emitter(context,self.emitter_name)
        if not obj:return {'CANCELLED'}
        n=copy_modifiers(obj,self.index)
        if not n:self.report({'WARNING'},'Nothing to copy');return {'CANCELLED'}
        self.report({'INFO'},f'Copied {n} modifier'+('s' if n>1 else ''));return {'FINISHED'}


class SF_OT_pmod_paste(bpy.types.Operator):
    bl_idname='studio_fields.pmod_paste';bl_label='Paste Modifiers'
    bl_options={'UNDO'}
    emitter_name:StringProperty();linked:BoolProperty(default=False)
    @classmethod
    def description(cls,context,props):
        names=', '.join(CLIPBOARD) or 'nothing copied yet'
        if props.linked:return f'Paste linked ({names}): this emitter shares the same modifiers, so editing one changes both'
        return f'Paste ({names}): this emitter gets its own copies, at the bottom of its stack'
    @classmethod
    def poll(cls,context):
        if not CLIPBOARD:cls.poll_message_set('Copy a modifier first');return False
        return True
    def execute(self,context):
        targets=paste_targets(context,self.emitter_name)
        if not targets:self.report({'WARNING'},'Select an emitter to paste onto');return {'CANCELLED'}
        n=paste_modifiers(context,targets,self.linked)
        if not n:self.report({'WARNING'},'The copied modifiers are gone or already there');return {'CANCELLED'}
        self.report({'INFO'},f'Pasted {n} modifier'+('s' if n>1 else ''));return {'FINISHED'}


class SF_OT_pmod_remove(bpy.types.Operator):
    bl_idname='studio_fields.pmod_remove';bl_label='Remove from Emitter'
    bl_description='Stop this emitter using the modifier. The modifier object stays in the scene'
    bl_options={'UNDO'}
    emitter_name:StringProperty();index:IntProperty()
    def execute(self,context):
        obj=_emitter(context,self.emitter_name)
        if not obj:return {'CANCELLED'}
        before=links(obj)
        try:unlink_modifier(obj,self.index)
        except ValueError as exc:self.report({'WARNING'},str(exc));return {'CANCELLED'}
        after_unlink(obj,before,self.index)
        build(obj,force=True);return {'FINISHED'}


class SF_OT_emitter_use_map(bpy.types.Operator):
    bl_idname='studio_fields.emitter_use_map';bl_label='Use Map'
    bl_description='Only emit where this map is active'
    bl_options={'UNDO'}
    name:bpy.props.StringProperty()
    def execute(self,context):
        obj=_emitter(context)
        if not obj:return {'CANCELLED'}
        obj.sf.emit_map=self.name;build(obj);return {'FINISHED'}


class SF_OT_emit_raise_max(bpy.types.Operator):
    bl_idname='studio_fields.emit_raise_max';bl_label='Raise Max Particles'
    bl_description='Raise Max Particles so the emitter can hold Rate x Life particles and emit smoothly'
    bl_options={'REGISTER','UNDO'}
    value:bpy.props.IntProperty()
    def execute(self,context):
        obj=_emitter(context)
        if not obj:return {'CANCELLED'}
        obj.sf.emit_max=min(self.value,2000000);return {'FINISHED'}


class SF_MT_particle_modifiers(bpy.types.Menu):
    bl_label='Add Particle Modifier';bl_idname='SF_MT_particle_modifiers';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        from .ui import iv
        row=self.layout.row()
        for group in ('Motion','Contact','Look'):
            col=row.column();col.label(text=group)
            for k,l,_,_,gr in PMODS:
                if gr==group:col.operator('studio_fields.pmod_add',text=l,**iv(pmod_icon(k))).kind=k


class SF_MT_particle_modifiers_link(bpy.types.Menu):
    bl_label='Use Existing Modifier';bl_idname='SF_MT_particle_modifiers_link';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        from .ui import iv
        obj=_emitter(context)
        if obj is None:return
        used={m for _,_,m,_ in links(obj)}
        mods=[o for o in context.scene.objects if o.sf.kind=='PMODIFIER' and o not in used and o.sf.effects]
        if not mods:self.layout.label(text='No other modifiers in this scene');return
        for m in mods:
            op=self.layout.operator('studio_fields.pmod_link',text=m.name,**iv(pmod_icon(m.sf.effects[0].pmod)));op.emitter_name=obj.name;op.modifier_name=m.name


class SF_MT_emitters(bpy.types.Menu):
    bl_label='Particles';bl_idname='SF_MT_emitters'
    def draw(self,context):
        from .ui import iv
        for key,label,_ in EMIT_SHAPES:self.layout.operator('studio_fields.add_emitter',text=label,**iv('EM_'+key)).shape=key
        self.layout.separator()
        self.layout.menu('SF_MT_particle_modifiers',text='Modifier',**iv('PMODIFIER'))


# ---------------------------------------------------------------- panels
def draw(layout,context,obj):
    """Emitter tab: where, when and how particles are born."""
    from .ui import section, note
    s=obj.sf
    owner=obj.get('sf_dissolve_owner')
    if owner:
        row=layout.row(align=True);row.label(text='Made by '+owner.name,icon='LINKED')
        row.operator('studio_fields.select_owner',text='',icon='RESTRICT_SELECT_OFF').object_name=owner.name
    box=section(layout,'emit_source','Emit From')
    if box:
        box.row(align=True).prop(s,'emit_from',expand=True)
        if s.emit_from=='OBJECT':
            box.prop(s,'emit_source',text='')
            if not s.emit_source:note(box,'Pick the object particles come from.')
            box.prop(s,'emit_mode',text='From')
            if s.emit_mode in {'EACH_VERT','EACH_FACE'} and s.emit_count_mode in {'BURST','PULSE'}:note(box,'Every element fires on each burst; the particle count is ignored.')
            maps=sorted({o.sf.map_name for o in bpy.data.objects if o.sf.kind=='WEIGHTMAP'}|{o.sf.dis_prefix+'_emit' for o in bpy.data.objects if o.sf.kind=='DISSOLVE'})
            src=s.emit_source
            if src is not None and getattr(src,'vertex_groups',None) is not None and len(src.vertex_groups):
                # Pick one of the source's vertex groups (any name still works for Weight Map attributes).
                box.prop_search(s,'emit_map',src,'vertex_groups',text='Only Where',icon='GROUP_VERTEX')
            else:
                row=box.row();row.prop(s,'emit_map',text='Only Where',icon='GROUP_VERTEX')
                if src is not None and src.type=='MESH' and not s.emit_map:note(box,'Add a vertex group to the source mesh to pick it here.')
            if maps and not s.emit_map:
                flow=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
                for n in maps[:6]:flow.operator('studio_fields.emitter_use_map',text=n,icon='ADD').name=n
        elif s.emit_from in {'DISC','SPHERE'}:
            col=box.column(align=True);col.prop(s,'emit_radius');col.prop(s,'emit_inner',slider=True,text='Hole' if s.emit_from=='DISC' else 'Inner Radius')
            if s.emit_from=='SPHERE':box.prop(s,'emit_volume',text='Fill Volume (not just the surface)')
        elif s.emit_from=='BOX':box.prop(s,'emit_box',text='Size')
        elif s.emit_from=='RECT':
            col=box.column(align=True);col.prop(s,'emit_box',index=0,text='Size X');col.prop(s,'emit_box',index=1,text='Size Y')
        elif s.emit_from=='GRID':
            box.prop(s,'emit_grid',text='Points');box.prop(s,'emit_box',text='Size');box.prop(s,'emit_grid_hex',text='Hex Layout')
        if s.effects and s.effects[0].fields:box.label(text='Births are masked by the Fields tab',icon='MOD_VERTEX_WEIGHT')
    box=section(layout,'emit_birth','Birth')
    if box:
        box.row(align=True).prop(s,'emit_count_mode',expand=True)
        if s.emit_count_mode=='RATE':
            box.prop(s,'emit_rate',text='Particles per Second')
            need=int(s.emit_rate*s.emit_life*(1+s.emit_life_random))+1
            if need>s.emit_max:
                note(box,f'Max Particles ({s.emit_max:,}) limits this to {int(s.emit_max/max(s.emit_life*(1+s.emit_life_random),1e-3)):,}/s.')
                box.operator('studio_fields.emit_raise_max',text=f'Raise Max to {need:,}',icon='TRIA_UP').value=need
        else:box.prop(s,'emit_total',text={'TOTAL':'Particles','BURST':'Particles in Burst','PULSE':'Particles per Pulse'}[s.emit_count_mode])
        if s.emit_count_mode=='PULSE':box.prop(s,'emit_pulse',text='Every (frames)')
        row=box.row(align=True);row.prop(s,'emit_start',text='At Frame' if s.emit_count_mode=='BURST' else 'From')
        if s.emit_count_mode!='BURST':row.prop(s,'emit_end',text='To')
        col=box.column(align=True);col.prop(s,'emit_life',text='Lifetime (s)');col.prop(s,'emit_life_random',text='Lifetime Variation',slider=True)
    box=section(layout,'emit_direction','Direction & Speed')
    if box:
        box.row(align=True).prop(s,'emit_direction',expand=True)
        if s.emit_direction=='AXIS':box.prop(s,'emit_axis',text='')
        box.prop(s,'emit_spread',text='Spread (cone)')
        col=box.column(align=True);col.prop(s,'emit_speed',text='Speed (m/s)');col.prop(s,'emit_speed_random',text='Speed Variation')
        if not s.emit_local:col.prop(s,'emit_inherit');col.prop(s,'emit_smooth')
    box=section(layout,'emit_shape','Particle')
    if box:
        box.prop(s,'emit_instance',text='Object')
        if not s.emit_instance:box.prop(s,'emit_collection',text='Collection')
        if not s.emit_instance and s.emit_collection is None:
            box.prop(s,'emit_shape',text='Shape')
            if s.emit_shape=='STREAK':box.prop(s,'emit_streak')
            elif s.emit_shape=='BLOB':
                col=box.column(align=True);col.prop(s,'emit_blob');col.prop(s,'emit_blob_voxel')
        box.prop(s,'emit_group_b',slider=True)
        box.operator('studio_fields.particle_inspect',icon='SPREADSHEET')
        col=box.column(align=True);col.prop(s,'emit_size',text='Size');col.prop(s,'emit_size_random',text='Size Variation',slider=True)
        col=box.column(align=True);col.prop(s,'emit_grow',text='Pop In (s)');col.prop(s,'emit_shrink',text='Shrink Out',slider=True)
        box.prop(s,'emit_rot_random',text='Random Rotation',slider=True)
        box.prop(s,'emit_cam_kill')
        if s.emit_cam_kill:
            col=box.column(align=True);col.prop(s,'emit_cam_object');col.prop(s,'emit_cam_margin',slider=True);col.prop(s,'emit_cam_grace')
            if (s.emit_cam_object or bpy.context.scene.camera) is None:note(box,'No camera: add one or pick one here.')
        col=box.column(align=True);col.prop(s,'emit_mass');col.prop(s,'emit_mass_random',text='Random',slider=True)
    box=section(layout,'emit_color','Color',True)
    if box:
        box.row(align=True).prop(s,'emit_color_mode',expand=True)
        if s.emit_color_mode=='SINGLE':box.prop(s,'emit_color',text='')
        elif s.emit_color_mode=='INHERIT':
            if s.emit_from!='OBJECT':note(box,'Inherit needs Emit From: Object.')
            box.prop(s,'emit_color_image',text='Image')
            if s.emit_color_image:box.prop(s,'emit_uv',text='UV Map')
            else:box.prop(s,'emit_color_attr',text='Color Attribute')
        col=box.column(align=True);col.prop(s,'emit_opacity',text='Opacity',slider=True);col.prop(s,'emit_fade',text='Fade Out',slider=True)
        box.prop(s,'emit_trail',text='Trails')
        if s.emit_trail:
            col=box.column(align=True);col.prop(s,'emit_trail_length',text='Length (frames)');col.prop(s,'emit_trail_width',text='Width')
            col.prop(s,'emit_trail_taper',text='Taper',slider=True);col.prop(s,'emit_trail_fade',text='Fade',slider=True)
            row=box.row(align=True);row.prop(s,'emit_trail_mesh',text='Tubes',toggle=True);row.prop(s,'emit_trail_only',text='Trails Only',toggle=True)
        if s.emit_color_mode!='MATERIAL' or any(e.pmod=='COLOR' for _,_,_,e in links(obj)):
            box.prop(s,'emit_glow',text='Glow')
            note(box,'Each particle stores its colour as "sf_color" for your own materials.')
    box=section(layout,'emit_look','Starting Points',True)
    if box:
        note(box,'Fills the Birth settings and the Modifier stack. Everything stays editable; it does not lock anything.')
        flow=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
        for key,label,_ in PRESET_ITEMS:flow.operator('studio_fields.emitter_preset',text=label,depress=s.emit_preset==key).preset=key



def draw_modifier(layout,m,e):
    """Settings of one modifier object."""
    from .ui import note
    t=e.pmod;col=layout.column()
    if t=='GRAVITY':
        col.prop(e,'p_amount',text='Strength (m/s²)');note(col,'Pulls along the arrow. Rotate this object to aim it.')
    elif t=='WIND':
        col.prop(e,'p_amount',text='Wind Speed');col.prop(e,'p_rate',text='Grip');note(col,'Blows along the arrow. Rotate this object to aim it.')
    elif t=='TURBULENCE':
        col.row(align=True).prop(e,'p_turb_mode',expand=True)
        col.prop(e,'p_noise_type')
        col.prop(e,'p_amount',text='Strength' if e.p_turb_mode=='FORCE' else 'Flow Speed')
        if e.p_turb_mode=='FLOW':col.prop(e,'p_rate',text='Grip')
        col.prop(e,'p_drift',text='Drift')
        c=col.column(align=True);c.prop(e,'p_scale',text='Size');c.prop(e,'p_detail');c.prop(e,'p_speed',text='Evolve Speed')
        c=col.column(align=True);c.prop(e,'p_layers')
        if e.p_layers>1:c.prop(e,'p_layer_size');c.prop(e,'p_layer_strength')
        note(col,'Move, rotate or scale to shape the pattern. The arrow shows the Drift direction.')
    elif t=='DRAG':col.prop(e,'p_amount',text='Drag')
    elif t=='LIMIT':
        c=col.column(align=True);c.prop(e,'p_min',text='Min Speed');c.prop(e,'p_amount',text='Max Speed')
    elif t=='VORTEX':
        c=col.column(align=True);c.prop(e,'p_amount',text='Swirl');c.prop(e,'p_pull',text='Pull In');c.prop(e,'p_lift',text='Lift')
        note(col,'Swirls around this object\'s Z axis. Move and tilt it to place the vortex.')
    elif t=='ATTRACT':
        col.prop(e,'p_amount',text='Strength (− pushes away)');note(col,'Pulls toward this object. Move it, or parent it to something.')
    elif t=='CURVE':
        col.prop(e,'p_object',text='Curve')
        if e.p_object is None:note(col,'Pick a curve object. All its splines are used.')
        c=col.column(align=True);c.prop(e,'p_amount',text='Flow Speed');c.prop(e,'p_pull',text='Pull to Curve');c.prop(e,'p_radius',text='Tube Radius');c.prop(e,'p_rate',text='Grip')
        col.prop(e,'p_spiral')
        r=col.row(align=True);r.prop(e,'p_release',toggle=True);r.prop(e,'p_kill_end',text='Remove at End',toggle=True)
        col.prop(e,'p_release_chance',text='Let Go per Second');col.prop(e,'p_resolution')
    elif t=='COLLIDE':
        col.row(align=True).prop(e,'p_collide_mode',expand=True)
        if e.p_collide_mode=='FLOOR':note(col,'The floor is this object\'s plane. Move and tilt it.')
        else:
            if e.p_collide_mode=='OBJECT':
                col.prop(e,'p_object',text='Mesh')
                if e.p_object is not None and e.p_object.type!='MESH':note(col,'Collide needs a mesh object.')
            else:col.prop(e,'p_collection')
            col.row(align=True).prop(e,'p_collide_side',expand=True)
        c=col.column(align=True);c.prop(e,'p_bounce',slider=True);c.prop(e,'p_friction',slider=True);c.prop(e,'p_bounce_scatter',slider=True)
    elif t=='KILL':
        col.row(align=True).prop(e,'p_kill_mode',expand=True)
        if e.p_kill_mode=='SLOW':col.prop(e,'p_min',text='Below Speed')
        else:col.prop(e,'p_amount',text='Chance per Second')
        note(col,'Add a Field to kill only inside a region.')
    elif t=='FOLLOW':
        col.prop(e,'p_object',text='Mesh')
        if e.p_object is None or e.p_object.type!='MESH':note(col,'Pick a mesh object to follow.')
        col.row(align=True).prop(e,'p_follow_mode',expand=True)
        c=col.column(align=True);c.prop(e,'p_amount',text='Speed' if e.p_follow_mode=='FORM' else 'Pull to Surface');c.prop(e,'p_rate',text='Grip');c.prop(e,'p_height',text='Offset');c.prop(e,'p_radius',text='Reach (0 = everywhere)')
        if e.p_follow_mode=='FORM':
            col.row(align=True).prop(e,'p_form_start',expand=True);col.prop(e,'p_hold');col.prop(e,'p_scatter');col.prop(e,'p_resolution',text='Surface Spots')
            col.prop(e,'p_tex_color',text='Colour From')
            if e.p_tex_color is not None:col.prop(e,'p_tex_uv');note(col,'Needs Colour set to anything but Material on the emitter.')
    elif t=='SPAWN':
        col.row(align=True).prop(e,'p_event',expand=True)
        if e.p_event=='AGE':col.prop(e,'p_spawn_age')
        if e.p_event=='COLLIDE':note(col,'Needs a Collide modifier on the same emitter.')
        col.prop(e,'p_spawn_chance',slider=True,text='Chance per Second' if e.p_event=='RANDOM' else 'Chance')
        c=col.column(align=True);c.prop(e,'p_spawn_count');c.prop(e,'p_spawn_speed');c.prop(e,'p_spawn_spread');c.prop(e,'p_spawn_inherit',slider=True)
        c=col.column(align=True);c.prop(e,'p_spawn_life');c.prop(e,'p_spawn_size')
        row=col.row(align=True);row.prop(e,'p_spawn_gens')
        if e.p_event!='DEATH':row.prop(e,'p_spawn_kill',toggle=True)
        note(col,'New particles keep the parent colour and get their own IDs.')
    elif t=='SEPARATE':
        col.prop(e,'p_amount',text='Push');col.prop(e,'p_radius',text='Personal Space')
    elif t=='FLOCK':
        col.prop(e,'p_radius',text='Neighbourhood')
        c=col.column(align=True);c.prop(e,'p_amount',text='Stay Together');c.prop(e,'p_rate',text='Match Speed');c.prop(e,'p_pull',text='Keep Apart')
    elif t=='STICKY':
        col.prop(e,'p_object',text='Mesh')
        if e.p_object is None or e.p_object.type!='MESH':note(col,'Pick a mesh object to stick to.')
        c=col.column(align=True);c.prop(e,'p_amount',text='Stick Chance',slider=True);c.prop(e,'p_min',text='Release per Second');c.prop(e,'p_height',text='Contact Distance')
        note(col,'Stuck particles ride the mesh as it moves, turns or deforms.')
    elif t=='FREEZE':note(col,'Particles stop wherever this modifier\'s Fields reach. Without Fields everything stops; animate Strength to release them.')
    elif t in {'COLOR','SCALE'}:
        prop='p_color_mode' if t=='COLOR' else 'p_scale_mode'
        col.row(align=True).prop(e,prop,expand=True)
        mode=getattr(e,prop)
        if t=='COLOR' and mode=='CONSTANT':col.prop(e,'p_color',text='')
        elif t=='COLOR':
            ng=ramp_group(e,create=False)
            if ng and 'Ramp' in ng.nodes:col.template_color_ramp(ng.nodes['Ramp'],'color_ramp',expand=True)
            else:note(col,'Ramp missing: Apply Changes rebuilds it.')
        else:
            ng=curve_group(e,create=False)
            if ng and 'Curve' in ng.nodes:col.template_curve_mapping(ng.nodes['Curve'],'mapping')
            else:note(col,'Curve missing: Apply Changes rebuilds it.')
        if mode=='SPEED':col.prop(e,'p_amount',text='Speed at Right End')
        hint={'LIFE':'Left = birth, right = death.','SPEED':'Left = still, right = this speed or faster.','RANDOM':'Each particle picks its own spot on the '+('ramp.' if t=='COLOR' else 'curve.'),'FIELD':'The Fields tab picks the spot: 0 = left, 1 = right.'}.get(mode)
        if hint:note(col,hint)
    elif t=='SPIN':
        col.row(align=True).prop(e,'p_spin_mode',expand=True)
        if e.p_spin_mode=='SPIN':
            c=col.column(align=True);c.prop(e,'p_amount',text='Turns per Second');c.prop(e,'p_random',text='Variation',slider=True)
        else:note(col,'Points each particle\'s Z axis along its motion. Use with a stretched object for streaks.')


def draw_modifier_object(layout,context,m):
    """Modifier tab of a modifier object."""
    from .ui import section, note, iv
    e=m.sf.effects[0] if m.sf.effects else None
    if e is None:return
    box=section(layout,'pmod_main',PMOD_LABEL.get(e.pmod,'Modifier'))
    if box:draw_modifier_settings(box,m,e)
    users=modifier_users(m)
    box=section(layout,'pmod_users','Used By')
    if box:
        if not users:note(box,'No emitter uses it yet. Pick one below, or select emitters and click Add to Selected Emitters.')
        for u in users:box.operator('studio_fields.select_owner',text=u.name,**iv('PARTICLES')).object_name=u.name
        box.prop(m.sf,'ui_pick_emitter',text='Add',icon='PARTICLES')
        box.operator('studio_fields.pmod_to_selected',text='Add to Selected Emitters',icon='ADD').modifier_name=m.name
    if not e.fields:note(layout,'No Fields: it acts on every particle. Add a Field in the Fields tab to choose where.')


def draw_dynamics(layout,obj):
    """Emitter's Modifiers tab: the ordered stack of modifier objects it uses."""
    from .ui import section, note, iv
    s=obj.sf
    box=section(layout,'emit_modifiers','Modifier Stack')
    if box:
        mods=links(obj)
        if not mods:note(box,'No modifiers: particles fly straight from birth. Add Gravity, Turbulence, Collide... They run top to bottom.')
        col=box.column(align=True)
        sel=active_link(obj)
        for n,(i,l,m,e) in enumerate(mods):
            row=col.row(align=True)
            row.prop(l,'enabled',text='',icon='HIDE_OFF' if l.enabled else 'HIDE_ON',emboss=False)
            sub=row.row(align=True);sub.active=l.enabled and e.enabled
            o=sub.operator('studio_fields.pmod_active',text=m.name,depress=sel is not None and sel[2]==m,**iv(pmod_icon(e.pmod)));o.emitter_name=obj.name;o.modifier_name=m.name
            if e.fields:sub.label(text='',icon='MOD_VERTEX_WEIGHT')
            if len(modifier_users(m))>1:sub.label(text='',icon='LINKED')
            row.operator('studio_fields.select_owner',text='',icon='RESTRICT_SELECT_OFF',emboss=False).object_name=m.name
            up=row.row(align=True);up.enabled=n>0
            o=up.operator('studio_fields.pmod_move',text='',icon='TRIA_UP',emboss=False);o.emitter_name=obj.name;o.index=i;o.direction=-1
            dn=row.row(align=True);dn.enabled=n<len(mods)-1
            o=dn.operator('studio_fields.pmod_move',text='',icon='TRIA_DOWN',emboss=False);o.emitter_name=obj.name;o.index=i;o.direction=1
            o=row.operator('studio_fields.pmod_copy',text='',icon='COPYDOWN',emboss=False);o.emitter_name=obj.name;o.index=i
            o=row.operator('studio_fields.pmod_remove',text='',icon='X',emboss=False);o.emitter_name=obj.name;o.index=i
        row=box.row(align=True)
        row.menu('SF_MT_particle_modifiers',text='Add Modifier',icon='ADD')
        row.menu('SF_MT_particle_modifiers_link',text='Use Existing',icon='LINKED')
        box.prop(s,'ui_pick_modifier',text='Use',icon='LINKED')
        row=box.row(align=True)
        rc=row.row(align=True);rc.enabled=bool(mods)
        o=rc.operator('studio_fields.pmod_copy',text='Copy Stack',icon='COPYDOWN');o.emitter_name=obj.name;o.index=-1
        o=row.operator('studio_fields.pmod_paste',text='Paste',icon='PASTEDOWN');o.emitter_name=obj.name;o.linked=False
        o=row.operator('studio_fields.pmod_paste',text='',icon='LINKED');o.emitter_name=obj.name;o.linked=True
        draw_selected_modifier(layout,obj,sel,bool(mods))
    box=section(layout,'emit_forces','Scene Forces',True)
    if box:
        box.prop(s,'emit_forces',text='React to Force Fields')
        flow=box.grid_flow(row_major=True,columns=3,even_columns=True,align=True)
        for key,label,icon in [('WIND','Wind','FORCE_WIND'),('TURBULENCE','Turbulence','FORCE_TURBULENCE'),('VORTEX','Vortex','FORCE_VORTEX')]:
            flow.operator('studio_fields.add_force',text=label,icon=icon).force=key
    box=section(layout,'emit_clear','Clear Out',True)
    if box:
        note(box,'From this frame, every particle accelerates upward and leaves the shot. 0 turns it off.')
        row=box.row(align=True);row.prop(s,'emit_clear_frame',text='Frame');row.prop(s,'emit_clear_strength',text='Strength')
    box=section(layout,'emit_cache','Bake',True)
    if box:
        row=box.row(align=True);row.operator('studio_fields.emitter_bake',text='Bake',icon='FILE_CACHE');row.operator('studio_fields.emitter_bake',text='Free',icon='TRASH').free=True


def draw_display(layout,obj):
    from .ui import section, note
    s=obj.sf
    box=section(layout,'emit_perf','Performance')
    if box:
        box.prop(s,'emit_max')
        box.prop(s,'emit_viewport',text='Show in Viewport',slider=True)
        note(box,'Points are the fastest shape. Viewport share only hides particles while you work; renders show all of them. Bake for smooth playback.')
        box.prop(s,'emit_seed')
        box.prop(s,'emit_local',text='Move with Emitter')


# ---------------------------------------------------------------- particle panel: selection, insert, reset, pick
# Its operators (PUI_CLASSES) are registered with CLASSES at the end of this file.
def _alive(o):
    try:return bool(o.users_scene)
    except ReferenceError:return False


def active_link(obj):
    """(layer index, layer, modifier, settings) of the emitter's selected modifier row, or None."""
    m=obj.sf.ui_pmod_active
    if m is None:return None
    return next((t for t in links(obj) if t[2]==m),None)


def insert_index(obj,context=None,stack_row=False):
    """Where a modifier added to this emitter goes: below the Scene Stack's selected modifier row
    of this emitter (stack_row), else below the emitter's selected modifier, else None = bottom."""
    mods=links(obj)
    if stack_row and context is not None:
        try:
            from .stack import current
            it=current(context)
        except Exception:it=None
        if it is not None and it.kind=='PMOD' and it.gowner==obj:
            hit=next((i for i,_,m,_ in mods if m==it.ctrl),None)
            if hit is None and it.key.isdigit() and int(it.key) in [i for i,_,_,_ in mods]:hit=int(it.key)
            if hit is not None:return hit+1
    a=active_link(obj)
    return a[0]+1 if a else None


def after_unlink(obj,before,index):
    """The removed row was the selected one: select the row that took its place, else the one above."""
    gone=next((m for i,_,m,_ in before if i==index),None)
    if gone is None or obj.sf.ui_pmod_active!=gone:return
    n=[i for i,_,_,_ in before].index(index);mods=links(obj)
    obj.sf.ui_pmod_active=mods[min(n,len(mods)-1)][2] if mods else None


def pmod_poll(self,obj):return obj.sf.kind=='PMODIFIER' and _alive(obj)


def pick_emitter_poll(self,obj):
    m=self.id_data
    return obj.sf.kind=='EMITTER' and _alive(obj) and not any(x==m for _,_,x,_ in links(obj))


def pick_modifier_poll(self,obj):
    em=self.id_data
    return obj.sf.kind=='PMODIFIER' and bool(obj.sf.effects) and _alive(obj) and em.sf.kind=='EMITTER' and not any(x==obj for _,_,x,_ in links(em))


def _queue_build(em):
    # Callbacks never rebuild: flag it, the update timer rebuilds.
    from . import updates
    em.sf.needs_rebuild=True;updates.mark(em)


def pick_emitter(self,context):
    """Modifier's 'Used By' field: the picked emitter starts using this modifier, then the field clears."""
    em=self.ui_pick_emitter
    if em is None:return
    self.ui_pick_emitter=None
    m=self.id_data
    if m.sf.kind!='PMODIFIER' or not m.sf.effects or em.sf.kind!='EMITTER':return
    link_modifier(em,m,insert_index(em));em.sf.ui_pmod_active=m;_queue_build(em)


def pick_modifier(self,context):
    """Emitter's 'Use' field: link the picked modifier below the selected one, then the field clears."""
    m=self.ui_pick_modifier
    if m is None:return
    self.ui_pick_modifier=None
    em=self.id_data
    if em.sf.kind!='EMITTER' or m.sf.kind!='PMODIFIER' or not m.sf.effects:return
    link_modifier(em,m,insert_index(em));em.sf.ui_pmod_active=m;_queue_build(em)


def reset_ramp(effect):
    """The ramp make_modifier starts with: white to the modifier's colour, linear."""
    ng=ramp_group(effect);r=ng.nodes['Ramp'].color_ramp
    while len(r.elements)>2:r.elements.remove(r.elements[-1])
    if len(r.elements)<2:r.elements.new(1.0)
    r.color_mode='RGB';r.interpolation='LINEAR'
    r.elements[0].position=0.0;r.elements[0].color=(1,1,1,1)
    r.elements[1].position=1.0;r.elements[1].color=tuple(effect.p_color)
    ng.update_tag()


def reset_curve(effect):
    """The curve make_modifier starts with: 1 at birth down to 0."""
    ng=curve_group(effect);cm=ng.nodes['Curve'].mapping;crv=cm.curves[0]
    while len(crv.points)>2:crv.points.remove(crv.points[-1])
    crv.points[0].location=(0.0,1.0);crv.points[1].location=(1.0,0.0)
    for p in crv.points:p.handle_type='AUTO'
    cm.update();ng.update_tag()


def reset_modifier(m):
    """Back to its kind's defaults. Keeps transform, name, picked objects, Fields and which emitters use it."""
    e=m.sf.effects[0];kind=e.pmod
    for p in e.bl_rna.properties:
        k=p.identifier
        if not k.startswith('p_') or k in {'p_uid','p_modifier'} or p.is_readonly or p.type in {'POINTER','COLLECTION'}:continue
        v=tuple(p.default_array) if getattr(p,'is_array',False) else p.default
        try:
            if (tuple(getattr(e,k)) if getattr(p,'is_array',False) else getattr(e,k))!=v:setattr(e,k,v)
        except (TypeError,ValueError):pass
    for k,v in DEFAULTS.get(kind,{}).items():setattr(e,k,v)
    e.strength=1.0;e.enabled=True
    if kind=='COLOR' or ramp_group(e,False) is not None:reset_ramp(e)
    if kind=='SCALE' or curve_group(e,False) is not None:reset_curve(e)
    for u in modifier_users(m):build(u);u.update_tag()


class SF_OT_pmod_active(bpy.types.Operator):
    bl_idname='studio_fields.pmod_active';bl_label='Edit Modifier'
    bl_description='Edit this modifier here, under the stack. New modifiers go below it'
    bl_options={'UNDO','INTERNAL'}
    emitter_name:StringProperty();modifier_name:StringProperty()
    def execute(self,context):
        obj=_emitter(context,self.emitter_name);m=bpy.data.objects.get(self.modifier_name)
        if not obj or not m:return {'CANCELLED'}
        obj.sf.ui_pmod_active=None if obj.sf.ui_pmod_active==m else m  # click again to close
        return {'FINISHED'}


class SF_OT_pmod_reset(bpy.types.Operator):
    bl_idname='studio_fields.pmod_reset';bl_label='Reset to Defaults'
    bl_description='Put every setting of this modifier back to its default, ramp and curve too. Keeps its place, name and the emitters using it'
    bl_options={'REGISTER','UNDO'}
    modifier_name:StringProperty()
    def execute(self,context):
        m=bpy.data.objects.get(self.modifier_name)
        if not m or m.sf.kind!='PMODIFIER' or not m.sf.effects:return {'CANCELLED'}
        reset_modifier(m);return {'FINISHED'}


class SF_OT_particle_inspect(bpy.types.Operator):
    bl_idname='studio_fields.particle_inspect';bl_label='Inspect Particles'
    bl_description='Open a Spreadsheet with every live particle and its attributes (ID, age, velocity, colour)'
    def execute(self,context):
        obj=context.object
        if obj is None:return {'CANCELLED'}
        bpy.ops.wm.window_new()
        win=context.window_manager.windows[-1];area=win.screen.areas[0]
        area.type='SPREADSHEET'
        sp=area.spaces.active
        try:sp.geometry_component_type='POINTCLOUD'
        except (TypeError,AttributeError):pass
        try:sp.object_evaluation_state='EVALUATED'
        except (TypeError,AttributeError):pass
        return {'FINISHED'}


PUI_CLASSES=(SF_OT_pmod_copy,SF_OT_pmod_paste,SF_OT_pmod_active,SF_OT_pmod_reset,SF_OT_particle_inspect)


def draw_modifier_settings(layout,m,e):
    """Influence, presets and reset, then the modifier's own settings."""
    row=layout.row(align=True)
    row.prop(e,'strength',slider=True,text='Influence')
    try:
        from . import pmod_presets;pmod_presets.draw_button(row,m,e)
    except ImportError:pass
    row.operator('studio_fields.pmod_reset',text='',icon='LOOP_BACK').modifier_name=m.name
    layout.row(align=True).prop(e,'p_group',expand=True)
    if e.pmod not in LOOK_ONLY:
        row=layout.row(align=True);row.prop(e,'p_over',text='Over')
        if e.p_over!='NONE':
            r=layout.row(align=True);r.prop(e,'p_over_start');r.prop(e,'p_over_end')
            if e.p_over=='SPEED':layout.prop(e,'p_over_speed')
    draw_modifier(layout,m,e)


def draw_selected_modifier(layout,obj,sel,any_mods):
    """The selected row's settings, under the emitter's stack."""
    from .ui import section, note, iv
    if sel is None:
        if any_mods:note(layout,'Click a modifier to edit it here.')
        return
    i,l,m,e=sel
    box=section(layout,'emit_modifier_edit','Selected Modifier')
    if box is None:return
    row=box.row(align=True);row.label(text=m.name,**iv(pmod_icon(e.pmod)))
    row.operator('studio_fields.select_owner',text='',icon='RESTRICT_SELECT_OFF').object_name=m.name
    n=len(modifier_users(m))
    if n>1:box.label(text=f'Shared by {n} emitters: changes affect all of them',icon='LINKED')
    draw_modifier_settings(box,m,e)


def add_menu(self,context):
    from .ui import iv
    self.layout.menu('SF_MT_emitters',**iv('PARTICLES'))


CLASSES=(SF_OT_emit_raise_max,SF_OT_add_emitter,SF_OT_emitter_preset,SF_OT_emitter_bake,SF_OT_emitter_use_map,SF_OT_pmod_add,SF_OT_pmod_link,SF_OT_pmod_to_selected,
         SF_OT_pmod_select,SF_OT_pmod_move,SF_OT_pmod_remove,SF_MT_particle_modifiers,SF_MT_particle_modifiers_link,SF_MT_emitters)+PUI_CLASSES


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.SF_MT_add.append(add_menu)


def unregister():
    try:bpy.types.SF_MT_add.remove(add_menu)
    except (AttributeError,ValueError):pass
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
