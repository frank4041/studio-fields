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
from bpy.props import EnumProperty, IntProperty, StringProperty
from .engine import Graph, new_tree, blend_stack, activate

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
    ('COLLIDE','Collide','MOD_PHYSICS','Bounce off a floor or a mesh','Contact'),
    ('KILL','Kill','X','Remove particles: random chance or when slow','Contact'),
    ('FREEZE','Freeze','FREEZE','Stop particles where its Fields reach','Contact'),
    ('STICKY','Sticky','PINNED','Particles that touch a mesh stick to it and ride along as it moves or deforms','Contact'),
    ('COLOR','Color','COLOR','Colour by life, speed, random or a Field','Look'),
    ('SCALE','Scale','FULLSCREEN_ENTER','Size by life, speed, random or a Field','Look'),
    ('SPIN','Spin','DRIVER_ROTATIONAL_DIFFERENCE','Spin, or point along the direction of travel','Look'),
]
PMOD_ITEMS=[(k,l,d,i) for i,(k,l,_,d,_) in enumerate(PMODS)]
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


MOTION={'GRAVITY','WIND','TURBULENCE','DRAG','LIMIT','VORTEX','ATTRACT','CURVE','FOLLOW'}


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
    mat['sf_particle_v']=2;mat.use_nodes=True
    bs=mat.node_tree.nodes.get('Principled BSDF')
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
    mat['sf_particle_v']=3;mat.use_nodes=True
    nt=mat.node_tree
    for n in list(nt.nodes):
        if n.bl_idname not in {'ShaderNodeBsdfPrincipled','ShaderNodeOutputMaterial'}:nt.nodes.remove(n)
    bs=nt.nodes.get('Principled BSDF')
    if bs is None:return mat
    try:mat.surface_render_method='BLENDED'  # soft haze, not grainy dither
    except Exception:pass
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
    return flow(g,noise_kind(e),pos,seconds,P('p_scale','1/max(v,0.001)'),detail=P('p_detail'),speed=P('p_speed'))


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
        except Exception:pass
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
    except Exception:pass
    return mod


def _build(g,obj):
    s=obj.sf
    out=g.node('NodeGroupOutput')
    time=g.node('GeometryNodeInputSceneTime');frame=time.outputs['Frame'];seconds=time.outputs['Seconds']
    P=lambda name,expr='v':g.scalar(obj,'sf.'+name,expr)
    world=not s.emit_local
    space='ORIGINAL' if world else 'RELATIVE'
    # ---- emitter transform: births go to world space, the output comes back to object space
    if world:
        me=g.node('GeometryNodeObjectInfo','Emitter transform',transform_space='ORIGINAL')
        g.feed(me.inputs['Object'],g.node('GeometryNodeSelfObject').outputs[0])
        M=me.outputs['Transform']
        inv=g.node('FunctionNodeInvertMatrix');g.feed(inv.inputs[0],M);Minv=inv.outputs['Matrix']
        origin=me.outputs['Location']
    else:
        M=Minv=None;origin=(0.0,0.0,0.0)
    cache={}
    def xform(kind,v,m,label):
        if m is None:return v
        key=(kind,g._key(v),id(m))
        if key in cache:return cache[key]
        n=g.node(kind,label);g.feed(n.inputs[0],v);g.feed(n.inputs[1],m)
        cache[key]=n.outputs[0];return n.outputs[0]
    to_world=lambda v:xform('FunctionNodeTransformPoint',v,M,'To world')
    to_world_dir=lambda v:xform('FunctionNodeTransformDirection',v,M,'To world (direction)')
    to_local=lambda v:xform('FunctionNodeTransformPoint',v,Minv,'To emitter space')
    to_local_dir=lambda v:xform('FunctionNodeTransformDirection',v,Minv,'To emitter space (direction)')
    def obj_info(o,label,geometry=True):
        n=g.node('GeometryNodeObjectInfo',label,transform_space=space);n.inputs['Object'].default_value=o;n.inputs['As Instance'].default_value=False
        return n
    def geometry_of(info):
        # ORIGINAL space leaves geometry in the object's own space: place it in the world.
        if not world:return info.outputs['Geometry']
        tg=g.node('GeometryNodeTransform','To world');g.feed(tg.inputs['Geometry'],info.outputs['Geometry'])
        tg.inputs['Mode'].default_value='Matrix';g.feed(tg.inputs['Transform'],info.outputs['Transform'])
        return tg.outputs[0]

    sim_in=g.node('GeometryNodeSimulationInput','Particles · previous frame');sim_out=g.node('GeometryNodeSimulationOutput','Particles · next frame')
    sim_in.pair_with_output(sim_out)
    dt=sim_in.outputs['Delta Time'];prev=sim_in.outputs['Geometry']
    pos=g.node('GeometryNodeInputPosition').outputs[0]
    lpos=to_local(pos)
    vel=read(g,'velocity','FLOAT_VECTOR');pid=read(g,'sf_id','INT')
    mods=links(obj)
    frames={}
    def frame_of(m):
        if m.name_full not in frames:frames[m.name_full]=obj_info(m,'Modifier · '+m.name)
        return frames[m.name_full]
    def axis_of(m,z):
        n=g.node('FunctionNodeTransformDirection','Modifier axis');n.inputs['Direction'].default_value=(0.0,0.0,z)
        g.feed(n.inputs['Transform'],frame_of(m).outputs['Transform']);return g.vector('NORMALIZE',n.outputs[0])
    def weight(m,i,position):
        return g.math('MULTIPLY',blend_stack(g,m,0,position),g.scalar(obj,f'sf.effects[{i}].enabled'))

    # ---- velocity: global extras, then every motion modifier, top to bottom -------------
    v=vel
    clear_on=g.math('MULTIPLY',g.math('GREATER_THAN',P('emit_clear_frame'),0.5),g.math('GREATER_THAN',frame,g.math('SUBTRACT',P('emit_clear_frame'),0.5)))
    v=g.vector('ADD',v,g.vector('SCALE',combine(g,0.0,0.0,g.math('MULTIPLY',clear_on,P('emit_clear_strength'))),dt))
    if s.emit_forces:
        from . import forces
        f=forces.force_vector(g,obj,lpos,to_local_dir(vel),seconds)
        if f is not None:v=g.vector('ADD',v,g.vector('SCALE',to_world_dir(f),dt))
    freeze=None;kills=[];collide=[];spin=None;sticky=[];starts=[];held=None
    for i,layer,m,e in mods:
        t=e.pmod;path='sf.effects[0]'
        Q=lambda name,expr='v',m=m:g.scalar(m,'sf.effects[0].'+name,expr)
        if t in LOOK_ONLY:continue
        w=weight(m,i,lpos)
        wdt=g.math('MULTIPLY',w,dt)
        if t=='GRAVITY':
            # The modifier object's arrow (-Z) is the direction: rotate the object to aim it.
            v=g.vector('ADD',v,g.vector('SCALE',axis_of(m,-1.0),g.math('MULTIPLY',Q('p_amount'),wdt)))
        elif t=='WIND':
            target=g.vector('SCALE',axis_of(m,-1.0),Q('p_amount'))
            v=vmix(g,v,target,g.clamp(g.math('MULTIPLY',Q('p_rate'),wdt)))
        elif t=='TURBULENCE':
            inv=g.node('FunctionNodeInvertMatrix');g.feed(inv.inputs[0],frame_of(m).outputs['Transform'])
            mp=g.node('FunctionNodeTransformPoint','Into turbulence space');g.feed(mp.inputs[0],pos);g.feed(mp.inputs[1],inv.outputs['Matrix'])
            flow=g.vector('SCALE',turbulence_vector(g,m,path,e,mp.outputs[0],seconds),Q('p_amount'))
            if e.p_turb_mode=='FLOW':v=vmix(g,v,flow,g.clamp(g.math('MULTIPLY',Q('p_rate'),wdt)))
            else:v=g.vector('ADD',v,g.vector('SCALE',flow,wdt))
        elif t=='DRAG':
            v=g.vector('SCALE',v,g.math('MAXIMUM',g.math('SUBTRACT',1.0,g.math('MULTIPLY',Q('p_amount'),wdt)),0.0))
        elif t=='LIMIT':
            sp=g.vector('LENGTH',v)
            want=g.math('MINIMUM',g.math('MAXIMUM',sp,Q('p_min')),Q('p_amount'))
            v=g.vector('SCALE',v,mix(g,1.0,g.math('DIVIDE',want,g.math('MAXIMUM',sp,1e-5)),w))
        elif t in {'VORTEX','ATTRACT'}:
            c=frame_of(m).outputs['Location'];axis=axis_of(m,1.0)
            r=g.vector('SUBTRACT',pos,c)
            if t=='ATTRACT':
                acc=g.vector('SCALE',g.vector('NORMALIZE',r),g.math('MULTIPLY',Q('p_amount'),-1.0))
            else:
                ax=g.vector('NORMALIZE',axis)
                rp=g.vector('SUBTRACT',r,g.vector('SCALE',ax,g.vector('DOT_PRODUCT',r,ax)))
                tangent=g.vector('NORMALIZE',g.vector('CROSS_PRODUCT',ax,rp))
                acc=g.vector('ADD',g.vector('ADD',g.vector('SCALE',tangent,Q('p_amount')),g.vector('SCALE',g.vector('NORMALIZE',rp),g.math('MULTIPLY',Q('p_pull'),-1.0))),g.vector('SCALE',ax,Q('p_lift')))
            v=g.vector('ADD',v,g.vector('SCALE',acc,wdt))
        elif t=='CURVE':
            if e.p_object is None:continue
            info=obj_info(e.p_object,'Follow curve')
            fac_cap=g.node('GeometryNodeCaptureAttribute','Curve factor',domain='POINT');fac_cap.capture_items.new('FLOAT','Factor')
            g.feed(fac_cap.inputs['Geometry'],geometry_of(info));g.feed(fac_cap.inputs['Factor'],g.node('GeometryNodeSplineParameter').outputs['Factor'])
            cp=g.node('GeometryNodeCurveToPoints','Curve samples',mode='COUNT');g.feed(cp.inputs['Curve'],fac_cap.outputs['Geometry']);g.feed(cp.inputs['Count'],Q('p_resolution'))
            pts=cp.outputs['Points']
            near_i=g.node('GeometryNodeSampleNearest','Nearest on curve',domain='POINT');g.feed(near_i.inputs['Geometry'],pts);g.feed(near_i.inputs['Sample Position'],pos)
            idx=near_i.outputs['Index']
            near=sample_index(g,pts,g.node('GeometryNodeInputPosition').outputs[0],idx)
            tan=g.vector('NORMALIZE',sample_index(g,pts,cp.outputs['Tangent'],idx))
            fac=sample_index(g,pts,fac_cap.outputs['Factor'],idx,'FLOAT')
            to=g.vector('SUBTRACT',near,pos);dist=g.vector('LENGTH',to)
            outside=g.math('MAXIMUM',g.math('SUBTRACT',dist,Q('p_radius')),0.0)
            pull=g.vector('SCALE',g.vector('NORMALIZE',to),g.math('MULTIPLY',outside,Q('p_pull')))
            desired=g.vector('ADD',g.vector('SCALE',tan,Q('p_amount')),pull)
            v=vmix(g,v,desired,g.clamp(g.math('MULTIPLY',Q('p_rate'),wdt)))
            end=g.math('MULTIPLY',g.math('MULTIPLY',Q('p_kill_end'),g.math('GREATER_THAN',fac,0.995)),g.math('LESS_THAN',dist,g.math('ADD',Q('p_radius'),0.05)))
            kills.append(g.math('MULTIPLY',end,g.math('GREATER_THAN',w,0.001)))
        elif t=='FOLLOW':
            if e.p_object is None or e.p_object.type!='MESH':continue
            cgeo=geometry_of(obj_info(e.p_object,'Follow geometry'))
            if e.p_follow_mode=='FORM':
                # Spots spread evenly over the surface (fixed seed: the same spots every frame, and they
                # move with the mesh). Each particle keeps one spot, picked from its ID.
                tri=g.node('GeometryNodeTriangulate');g.feed(tri.inputs[0],cgeo)
                area=g.node('GeometryNodeAttributeStatistic','Surface area',data_type='FLOAT',domain='FACE')
                g.feed(area.inputs['Geometry'],tri.outputs[0]);g.feed(area.inputs['Attribute'],g.node('GeometryNodeInputMeshFaceArea').outputs[0])
                dist=g.node('GeometryNodeDistributePointsOnFaces','Surface spots',distribute_method='RANDOM')
                g.feed(dist.inputs['Mesh'],tri.outputs[0]);g.feed(dist.inputs['Density'],g.math('DIVIDE',Q('p_resolution'),g.math('MAXIMUM',area.outputs['Sum'],1e-6)))
                dist.inputs['Seed'].default_value=i*31+7
                spots=dist.outputs['Points']
                size=g.node('GeometryNodeAttributeDomainSize','Spot count',component='POINTCLOUD');g.feed(size.inputs[0],spots)
                pick=rand(g,'INT',0,g.math('SUBTRACT',size.outputs['Point Count'],1),i*53+11,pid,'Spot')
                spot=sample_index(g,spots,g.node('GeometryNodeInputPosition').outputs[0],pick)
                snorm=sample_index(g,spots,dist.outputs['Normal'],pick)
                target=g.vector('ADD',spot,g.vector('SCALE',snorm,Q('p_height')))
                to=g.vector('SUBTRACT',target,pos)
                # Arrive: speed proportional to the distance left, so particles ease in and settle.
                desired=g.vector('SCALE',to,Q('p_amount'))
                if e.p_form_start=='OBJECT':
                    # Travel over the surface, not through the mesh: also pull toward the nearest surface point.
                    px=g.node('GeometryNodeProximity','Nearest surface (form)',target_element='FACES')
                    g.feed(px.inputs['Geometry'],tri.outputs[0]);g.feed(px.inputs['Sample Position'],pos)
                    desired=g.vector('ADD',desired,g.vector('SCALE',g.vector('SUBTRACT',px.outputs['Position'],pos),g.math('MULTIPLY',Q('p_amount'),3.0)))
                reach=g.math('MAXIMUM',g.math('LESS_THAN',Q('p_radius'),1e-6),g.math('LESS_THAN',g.vector('LENGTH',to),Q('p_radius')))
                v=vmix(g,v,desired,g.clamp(g.math('MULTIPLY',g.math('MULTIPLY',Q('p_rate'),wdt),reach)))
                if e.p_hold:
                    arrived=g.math('MULTIPLY',g.math('LESS_THAN',g.vector('LENGTH',to),g.math('MAXIMUM',g.math('MULTIPLY',read(g,'sf_size'),2.0),0.02)),g.math('GREATER_THAN',w,0.001))
                    held=arrived if held is None else g.math('MAXIMUM',held,arrived)
                # Newborns jump to a random point around their own spot (spherical cloud, denser near the spot).
                off=g.vector('SCALE',unit_random(g,i*71.0,pid,5),g.math('MULTIPLY',Q('p_scatter'),rand(g,'FLOAT',0.0,1.0,i*71+9,pid,'Scatter radius')))
                if e.p_form_start=='OBJECT':
                    # Born at another random spot on the mesh, then flow to its own.
                    other=rand(g,'INT',0,g.math('SUBTRACT',size.outputs['Point Count'],1),i*53+29,pid,'Birth spot')
                    starts.append((g.vector('ADD',sample_index(g,spots,g.node('GeometryNodeInputPosition').outputs[0],other),off),g.math('GREATER_THAN',w,0.001)))
                else:
                    starts.append((g.vector('ADD',target,off),g.math('MULTIPLY',g.math('GREATER_THAN',Q('p_scatter'),1e-6),g.math('GREATER_THAN',w,0.001))))
                continue
            prox=g.node('GeometryNodeProximity','Nearest surface (follow)',target_element='FACES')
            g.feed(prox.inputs['Geometry'],cgeo);g.feed(prox.inputs['Sample Position'],pos)
            ns=g.node('GeometryNodeSampleNearestSurface','Surface normal (follow)',data_type='FLOAT_VECTOR')
            g.feed(ns.inputs['Mesh'],cgeo);g.feed(sock(ns,'Value','VECTOR'),g.node('GeometryNodeInputNormal').outputs[0]);g.feed(ns.inputs['Sample Position'],pos)
            n=g.vector('NORMALIZE',sock(ns,'Value','VECTOR',out=True))
            target=g.vector('ADD',prox.outputs['Position'],g.vector('SCALE',n,Q('p_height')))
            to=g.vector('SUBTRACT',target,pos)
            # Keep the speed along the surface, swap the part across it for a pull onto the surface.
            vt=g.vector('SUBTRACT',v,g.vector('SCALE',n,g.vector('DOT_PRODUCT',v,n)))
            desired=g.vector('ADD',vt,g.vector('SCALE',to,Q('p_amount')))
            reach=g.math('MAXIMUM',g.math('LESS_THAN',Q('p_radius'),1e-6),g.math('LESS_THAN',prox.outputs['Distance'],Q('p_radius')))
            v=vmix(g,v,desired,g.clamp(g.math('MULTIPLY',g.math('MULTIPLY',Q('p_rate'),wdt),reach)))
        elif t=='STICKY':sticky.append((i,e,w,m))
        elif t=='FREEZE':
            keep=g.math('SUBTRACT',1.0,g.clamp(w))
            freeze=keep if freeze is None else g.math('MULTIPLY',freeze,keep)
        elif t=='COLLIDE':collide.append((i,e,w,m))
        elif t=='KILL':
            if e.p_kill_mode=='SLOW':
                kills.append(g.math('MULTIPLY',g.math('LESS_THAN',g.vector('LENGTH',vel),Q('p_min')),g.math('GREATER_THAN',w,0.001)))
            else:
                chance=rand(g,'FLOAT',0.0,1.0,g.math('ADD',frame,i*131.0),pid,'Kill chance')
                kills.append(g.math('LESS_THAN',chance,g.math('MULTIPLY',Q('p_amount'),wdt)))
        elif t=='SPIN' and e.p_spin_mode=='SPIN':
            axis=unit_random(g,i*17.0,pid,3)
            rate=g.math('MULTIPLY',g.math('MULTIPLY',Q('p_amount'),6.2831853),mix(g,1.0,rand(g,'FLOAT',0.0,2.0,i*17.0+9,pid),Q('p_random')))
            step=g.vector('SCALE',axis,g.math('MULTIPLY',rate,wdt))
            spin=step if spin is None else g.vector('ADD',spin,step)
    if freeze is not None:v=g.vector('SCALE',v,freeze)
    if sticky:v=g.vector('SCALE',v,g.math('SUBTRACT',1.0,read(g,'sf_stuck')))
    state=store(g,prev,'velocity',v,'FLOAT_VECTOR')
    if held is not None:state=store(g,state,'sf_hold',g.math('MAXIMUM',read(g,'sf_hold'),held))
    setp=g.node('GeometryNodeSetPosition','Integrate');g.feed(setp.inputs['Geometry'],state)
    g.feed(setp.inputs['Offset'],g.vector('SCALE',read(g,'velocity','FLOAT_VECTOR'),dt));state=setp.outputs[0]
    if spin is not None:state=store(g,state,'sf_spin',g.vector('ADD',read(g,'sf_spin','FLOAT_VECTOR'),spin),'FLOAT_VECTOR')
    # ---- contact: collisions after moving ----------------------------------------------
    for i,e,w,m in collide:
        Q=lambda name,expr='v',m=m:g.scalar(m,'sf.effects[0].'+name,expr)
        p=g.node('GeometryNodeInputPosition').outputs[0];cv=read(g,'velocity','FLOAT_VECTOR')
        radius=read(g,'sf_size')
        if e.p_collide_mode=='OBJECT':
            if e.p_object is None or e.p_object.type!='MESH':continue
            info=obj_info(e.p_object,'Collider');cgeo=geometry_of(info)
            prox=g.node('GeometryNodeProximity','Nearest surface',target_element='FACES')
            g.feed(prox.inputs['Geometry'],cgeo);g.feed(prox.inputs['Sample Position'],p)
            ns=g.node('GeometryNodeSampleNearestSurface','Surface normal',data_type='FLOAT_VECTOR')
            g.feed(ns.inputs['Mesh'],cgeo);g.feed(sock(ns,'Value','VECTOR'),g.node('GeometryNodeInputNormal').outputs[0]);g.feed(ns.inputs['Sample Position'],p)
            n=g.vector('NORMALIZE',sock(ns,'Value','VECTOR',out=True));base=prox.outputs['Position']
            near=g.math('LESS_THAN',prox.outputs['Distance'],g.math('ADD',g.math('ADD',radius,g.math('MULTIPLY',g.vector('LENGTH',cv),g.math('MULTIPLY',dt,2.0))),0.02))
        else:
            # The floor is the modifier object's own plane: move and tilt the object.
            n=axis_of(m,1.0);base=frame_of(m).outputs['Location'];near=1.0
        sd=g.math('SUBTRACT',g.vector('DOT_PRODUCT',g.vector('SUBTRACT',p,base),n),radius)
        hit=g.math('MULTIPLY',g.math('MULTIPLY',g.math('LESS_THAN',sd,0.0),near),g.math('GREATER_THAN',w,0.001))
        vn=g.vector('DOT_PRODUCT',cv,n)
        vt=g.vector('SUBTRACT',cv,g.vector('SCALE',n,vn))
        bounced=g.vector('SUBTRACT',g.vector('SCALE',vt,g.math('SUBTRACT',1.0,Q('p_friction'))),g.vector('SCALE',n,g.math('MULTIPLY',vn,Q('p_bounce'))))
        incoming=g.math('MULTIPLY',hit,g.math('LESS_THAN',vn,0.0))
        state=store(g,state,'velocity',vmix(g,cv,bounced,incoming),'FLOAT_VECTOR')
        push=g.node('GeometryNodeSetPosition','Push out of '+('collider' if e.p_collide_mode=='OBJECT' else 'floor'))
        g.feed(push.inputs['Geometry'],state);g.feed(push.inputs['Offset'],g.vector('SCALE',n,g.math('MULTIPLY',g.math('MULTIPLY',sd,-1.0),hit)));state=push.outputs[0]
    for i,e,w,m in sticky:
        if e.p_object is None or e.p_object.type!='MESH':continue
        Q=lambda name,expr='v',m=m:g.scalar(m,'sf.effects[0].'+name,expr)
        info=obj_info(e.p_object,'Sticky surface');cgeo=geometry_of(info)
        # Directions follow the mesh object's transform (identity when it is already baked into the geometry).
        T=info.outputs['Transform'] if world else None
        def rot(vec,inverse=False,T=T):
            if T is None:return vec
            mat=T
            if inverse:iv=g.node('FunctionNodeInvertMatrix');g.feed(iv.inputs[0],T);mat=iv.outputs['Matrix']
            n=g.node('FunctionNodeTransformDirection','Sticky '+('into mesh' if inverse else 'out of mesh'));g.feed(n.inputs[0],vec);g.feed(n.inputs[1],mat);return n.outputs[0]
        def face_centre(index):
            n=g.node('GeometryNodeSampleIndex','Stuck face centre',data_type='FLOAT_VECTOR',domain='FACE')
            g.feed(n.inputs['Geometry'],cgeo);g.feed(sock(n,'Value','VECTOR'),g.node('GeometryNodeInputPosition').outputs[0]);g.feed(n.inputs['Index'],index)
            return sock(n,'Value','VECTOR',out=True)
        p=g.node('GeometryNodeInputPosition').outputs[0];cv=read(g,'velocity','FLOAT_VECTOR');stuck=read(g,'sf_stuck')
        prox=g.node('GeometryNodeProximity','Nearest surface (sticky)',target_element='FACES')
        g.feed(prox.inputs['Geometry'],cgeo);g.feed(prox.inputs['Sample Position'],p)
        nf=g.node('GeometryNodeSampleNearest','Nearest face',domain='FACE');g.feed(nf.inputs['Geometry'],cgeo);g.feed(nf.inputs['Sample Position'],p)
        reach=g.math('ADD',g.math('ADD',read(g,'sf_size'),Q('p_height')),g.math('MULTIPLY',g.vector('LENGTH',cv),dt))
        touch=g.math('MULTIPLY',g.math('LESS_THAN',prox.outputs['Distance'],reach),g.math('GREATER_THAN',w,0.001))
        lucky=g.math('LESS_THAN',rand(g,'FLOAT',0.0,1.0,i*313.0+5,pid,'Stick chance'),Q('p_amount'))
        new=g.math('MULTIPLY',g.math('MULTIPLY',touch,lucky),g.math('LESS_THAN',stuck,0.5))
        face=mix(g,read(g,'sf_stick_face'),nf.outputs['Index'],new)
        state=store(g,state,'sf_stick_face',face,'INT')
        # Offset from the face centre, kept in the mesh's own orientation so it turns with the mesh.
        off=rot(g.vector('SUBTRACT',prox.outputs['Position'],face_centre(read(g,'sf_stick_face','INT'))),inverse=True)
        state=store(g,state,'sf_stick_off',vmix(g,read(g,'sf_stick_off','FLOAT_VECTOR'),off,new),'FLOAT_VECTOR')
        release=g.math('LESS_THAN',rand(g,'FLOAT',0.0,1.0,g.math('ADD',frame,i*977.0),pid,'Release chance'),g.math('MULTIPLY',Q('p_min'),dt))
        now=g.math('MULTIPLY',g.math('MAXIMUM',stuck,new),g.math('SUBTRACT',1.0,release))
        state=store(g,state,'sf_stuck',now)
        ride=g.vector('ADD',face_centre(read(g,'sf_stick_face','INT')),rot(read(g,'sf_stick_off','FLOAT_VECTOR')))
        sp=g.node('GeometryNodeSetPosition','Ride the mesh');g.feed(sp.inputs['Geometry'],state);g.feed(sp.inputs['Selection'],g.math('GREATER_THAN',read(g,'sf_stuck'),0.5))
        g.feed(sp.inputs['Position'],ride);state=sp.outputs[0]
        state=store(g,state,'velocity',g.vector('SCALE',read(g,'velocity','FLOAT_VECTOR'),g.math('SUBTRACT',1.0,read(g,'sf_stuck'))),'FLOAT_VECTOR')
    state=store(g,state,'sf_age',g.math('ADD',read(g,'sf_age'),g.math('MULTIPLY',dt,g.math('SUBTRACT',1.0,read(g,'sf_hold')))))
    dead=g.math('GREATER_THAN',read(g,'sf_age'),read(g,'sf_life'))
    for k in kills:dead=g.math('MAXIMUM',dead,k)
    alive=delete(g,state,dead)

    # ---- births --------------------------------------------------------------------------
    window=g.math('MULTIPLY',g.math('GREATER_THAN',frame,g.math('SUBTRACT',P('emit_start'),0.5)),g.math('LESS_THAN',frame,g.math('ADD',P('emit_end'),0.5)))
    room=g.math('MAXIMUM',g.math('SUBTRACT',P('emit_max'),count(g,prev)),0.0)
    if s.emit_count_mode=='TOTAL':
        wanted=g.math('DIVIDE',P('emit_total'),g.math('MAXIMUM',g.math('ADD',g.math('SUBTRACT',P('emit_end'),P('emit_start')),1.0),1.0))
        wanted=g.math('MULTIPLY',wanted,window)
    elif s.emit_count_mode=='BURST':
        wanted=g.math('MULTIPLY',P('emit_total'),g.math('LESS_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',frame,P('emit_start'))),0.5))
    else:
        wanted=g.math('MULTIPLY',g.math('MULTIPLY',P('emit_rate'),dt),window)
    seed=g.math('ADD',frame,g.math('MULTIPLY',P('emit_seed'),7919.0))
    births=None;color_src=None
    if s.emit_from=='OBJECT':
        if s.emit_source:
            info=obj_info(s.emit_source,'Emission source')
            real=g.node('GeometryNodeRealizeInstances');g.feed(real.inputs[0],geometry_of(info));src=real.outputs[0]
            spos=to_local(g.node('GeometryNodeInputPosition').outputs[0])
            mask=blend_stack(g,obj,0,spos) if s.effects and s.effects[0].fields else 1.0
            if s.emit_map.strip():
                m=g.node('GeometryNodeInputNamedAttribute','Birth map',data_type='FLOAT');m.inputs['Name'].default_value=s.emit_map.strip()
                mask=g.math('MULTIPLY',mask,g.clamp(m.outputs['Attribute']))
            inherit=s.emit_color_mode=='INHERIT'
            if inherit:
                if s.emit_color_image is not None:
                    tex=g.node('GeometryNodeImageTexture','Inherit texture');tex.inputs['Image'].default_value=s.emit_color_image
                    g.feed(tex.inputs['Vector'],read(g,s.emit_uv or 'UVMap','FLOAT_VECTOR'));src_col=tex.outputs['Color']
                else:src_col=read(g,s.emit_color_attr.strip() or 'Color','FLOAT_COLOR')
            if s.emit_mode=='SURFACE':
                face_area=g.node('GeometryNodeInputMeshFaceArea').outputs[0]
                area=g.node('GeometryNodeAttributeStatistic','Source area',data_type='FLOAT',domain='FACE')
                g.feed(area.inputs['Geometry'],src);g.feed(area.inputs['Attribute'],face_area)
                active=g.node('GeometryNodeAttributeStatistic','Active area',data_type='FLOAT',domain='FACE')
                g.feed(active.inputs['Geometry'],src);g.feed(active.inputs['Attribute'],g.math('MULTIPLY',face_area,mask))
                floor=g.math('MAXIMUM',g.math('MULTIPLY',area.outputs['Sum'],0.02),1e-6)
                # Scatter evenly, then keep each point with the mask's value AT that point. Masking per
                # face instead would smear Fields across long faces (a cylinder's sides span its length).
                density=g.math('DIVIDE',g.math('MULTIPLY',wanted,g.math('GREATER_THAN',room,0.5)),g.math('MAXIMUM',active.outputs['Sum'],floor))
                dist=g.node('GeometryNodeDistributePointsOnFaces','Births',distribute_method='RANDOM')
                g.feed(dist.inputs['Mesh'],src);g.feed(dist.inputs['Density'],density);g.feed(dist.inputs['Seed'],seed)
                raw=dist.outputs['Points'];raw_normal=dist.outputs['Normal']
                if isinstance(mask,bpy.types.NodeSocket):
                    keep=rand(g,'FLOAT',0.0,1.0,g.math('ADD',seed,77.0),label='Mask test')
                    raw=delete(g,raw,g.math('GREATER_THAN',keep,g.clamp(mask)))
                raw_col=src_col if inherit else None
            else:
                cap=g.node('GeometryNodeCaptureAttribute','Point normal',domain='POINT');cap.capture_items.new('VECTOR','Normal')
                cap.capture_items.new('FLOAT','Mask')
                if inherit:cap.capture_items.new('RGBA','Color')
                g.feed(cap.inputs['Geometry'],src);g.feed(cap.inputs['Normal'],g.node('GeometryNodeInputNormal').outputs[0]);g.feed(cap.inputs['Mask'],mask)
                if inherit:g.feed(cap.inputs['Color'],src_col)
                mp=g.node('GeometryNodeMeshToPoints',mode='VERTICES');g.feed(mp.inputs['Mesh'],cap.outputs['Geometry'])
                cpn=g.node('GeometryNodeCurveToPoints',mode='EVALUATED');g.feed(cpn.inputs['Curve'],cap.outputs['Geometry'])
                sep=g.node('GeometryNodeSeparateComponents');g.feed(sep.inputs[0],cap.outputs['Geometry'])
                pts=join(g,mp.outputs[0],cpn.outputs['Points'],sep.outputs['Point Cloud'])
                act=g.node('GeometryNodeAttributeStatistic','Active points',data_type='FLOAT',domain='POINT');g.feed(act.inputs['Geometry'],pts);g.feed(act.inputs['Attribute'],cap.outputs['Mask'])
                prob=g.math('MULTIPLY',g.math('DIVIDE',wanted,g.math('MAXIMUM',act.outputs['Sum'],g.math('MAXIMUM',g.math('MULTIPLY',count(g,pts),0.02),1.0))),cap.outputs['Mask'])
                pick=rand(g,'FLOAT',0.0,1.0,seed,label='Birth chance')
                raw=delete(g,pts,g.math('GREATER_THAN',pick,prob))
                raw_normal=cap.outputs['Normal'];raw_col=cap.outputs['Color'] if inherit else None
            # Fresh points: births carry only what particles need, never the source's attributes.
            n=g.node('GeometryNodePoints','Births');g.feed(n.inputs['Count'],g.math('MINIMUM',count(g,raw),room))
            idx=g.node('GeometryNodeInputIndex').outputs[0]
            g.feed(n.inputs['Position'],sample_index(g,raw,g.node('GeometryNodeInputPosition').outputs[0],idx))
            births=n.outputs[0];normal=g.vector('NORMALIZE',sample_index(g,raw,raw_normal,idx))
            if raw_col is not None:color_src=sample_index(g,raw,raw_col,idx,'FLOAT_COLOR')
    else:
        r0=rand(g,'FLOAT',0.0,1.0,g.math('ADD',seed,101.0),frame,'Fraction')
        n=g.node('GeometryNodePoints','Births');g.feed(n.inputs['Count'],g.math('FLOOR',g.math('MINIMUM',g.math('ADD',wanted,r0),room)))
        idx=g.node('GeometryNodeInputIndex').outputs[0]
        u=rand(g,'FLOAT',0.0,1.0,g.math('ADD',seed,11.0),idx);vv=rand(g,'FLOAT',0.0,1.0,g.math('ADD',seed,12.0),idx)
        R=P('emit_radius');inner=P('emit_inner')
        if s.emit_from=='DISC':
            rr=g.math('MULTIPLY',R,g.math('SQRT',mix(g,g.math('MULTIPLY',inner,inner),1.0,u)))
            a=g.math('MULTIPLY',vv,6.2831853)
            lp=combine(g,g.math('MULTIPLY',rr,g.math('COSINE',a)),g.math('MULTIPLY',rr,g.math('SINE',a)),0.0);ln=(0.0,0.0,1.0)
        elif s.emit_from=='SPHERE':
            d=unit_random(g,seed,idx,21)
            i3=g.math('MULTIPLY',g.math('MULTIPLY',inner,inner),inner)
            shell=g.math('POWER',mix(g,i3,1.0,u),1.0/3.0)
            rs=mix(g,1.0,shell,P('emit_volume'))
            lp=g.vector('SCALE',d,g.math('MULTIPLY',R,rs));ln=d
        elif s.emit_from=='BOX':
            lp=g.vector('MULTIPLY',rand(g,'FLOAT_VECTOR',(-0.5,-0.5,-0.5),(0.5,0.5,0.5),g.math('ADD',seed,31.0),idx),g.driven_vector(obj,'sf.emit_box'));ln=(0.0,0.0,1.0)
        else:  # POINT
            lp=(0.0,0.0,0.0);ln=unit_random(g,seed,idx,41)
        g.feed(n.inputs['Position'],to_world(lp) if world else lp)
        births=n.outputs[0];normal=g.vector('NORMALIZE',to_world_dir(ln)) if world else ln
    if births is not None:
        idx=g.node('GeometryNodeInputIndex').outputs[0]
        bpos=g.node('GeometryNodeInputPosition').outputs[0]
        dm=s.emit_direction
        if dm=='AXIS':d0=g.vector('NORMALIZE',to_world_dir(g.driven_vector(obj,'sf.emit_axis')) if world else g.driven_vector(obj,'sf.emit_axis'))
        elif dm=='OUTWARD':d0=g.vector('NORMALIZE',g.vector('SUBTRACT',bpos,origin))
        elif dm=='RANDOM':d0=unit_random(g,seed,idx,51)
        else:d0=normal
        # Cone spread around the direction, uniform over the cone's solid angle.
        rv=unit_random(g,seed,idx,61)
        perp=g.vector('NORMALIZE',g.vector('SUBTRACT',rv,g.vector('SCALE',d0,g.vector('DOT_PRODUCT',rv,d0))))
        ang=g.math('MULTIPLY',P('emit_spread'),g.math('SQRT',rand(g,'FLOAT',0.0,1.0,g.math('ADD',seed,63.0),idx)))
        direction=g.vector('ADD',g.vector('SCALE',d0,g.math('COSINE',ang)),g.vector('SCALE',perp,g.math('SINE',ang)))
        speed=g.math('ADD',P('emit_speed'),g.math('MULTIPLY',rand(g,'FLOAT',-1.0,1.0,g.math('ADD',seed,1.0),idx),P('emit_speed_random')))
        b=store(g,births,'velocity',g.vector('SCALE',direction,speed),'FLOAT_VECTOR')
        b=store(g,b,'sf_age',0.0)
        lv=rand(g,'FLOAT',-1.0,1.0,g.math('ADD',seed,2.0),idx,'Life jitter')
        b=store(g,b,'sf_life',g.math('MULTIPLY',P('emit_life'),g.math('ADD',1.0,g.math('MULTIPLY',lv,P('emit_life_random')))))
        sv=rand(g,'FLOAT',-1.0,1.0,g.math('ADD',seed,3.0),idx,'Size jitter')
        b=store(g,b,'sf_size',g.math('MULTIPLY',P('emit_size'),g.math('ADD',1.0,g.math('MULTIPLY',sv,P('emit_size_random')))))
        b=store(g,b,'sf_spin',g.vector('SCALE',rand(g,'FLOAT_VECTOR',(0,0,0),(6.2832,6.2832,6.2832),g.math('ADD',seed,4.0),idx,'Rotation'),P('emit_rot_random')),'FLOAT_VECTOR')
        b=store(g,b,'sf_id',rand(g,'INT',0,1<<30,g.math('ADD',seed,5.0),idx,'Particle ID'),'INT')
        if s.emit_color_mode=='SINGLE':b=store(g,b,'sf_color',g.driven_vector(obj,'sf.emit_color'),'FLOAT_COLOR')
        elif color_src is not None:b=store(g,b,'sf_color',color_src,'FLOAT_COLOR')
        # Follow Geometry (Form Shape) places its particles the moment they are born.
        for start,on in starts:
            sp=g.node('GeometryNodeSetPosition','Start on the shape');g.feed(sp.inputs['Geometry'],b);g.feed(sp.inputs['Selection'],on);g.feed(sp.inputs['Position'],start);b=sp.outputs[0]
            b=store(g,b,'velocity',g.vector('SCALE',read(g,'velocity','FLOAT_VECTOR'),g.math('SUBTRACT',1.0,on)),'FLOAT_VECTOR')
        state=join(g,alive,b)
    else:state=alive
    g.feed(sim_out.inputs['Geometry'],state)
    parts=sim_out.outputs['Geometry']

    # ---- look (after the simulation: costs nothing to change, never resets the cache) ----
    lid=read(g,'sf_id','INT')
    show=g.math('LESS_THAN',rand(g,'FLOAT',0.0,1.0,977,lid,'Viewport share'),P('emit_viewport','v/100'))
    parts=delete(g,parts,g.math('MULTIPLY',g.node('GeometryNodeIsViewport').outputs[0],g.math('SUBTRACT',1.0,show)))
    a=read(g,'sf_age');l=g.math('MAXIMUM',read(g,'sf_life'),1e-4)
    life_t=g.clamp(g.math('DIVIDE',a,l))
    grow=smoothstep(g,g.clamp(g.math('DIVIDE',a,g.math('MAXIMUM',P('emit_grow'),1e-4))))
    grow=g.math('MAXIMUM',grow,g.math('LESS_THAN',P('emit_grow'),1e-4))
    fade=smoothstep(g,g.clamp(g.math('DIVIDE',g.math('SUBTRACT',l,a),g.math('MAXIMUM',g.math('MULTIPLY',P('emit_shrink'),l),1e-4))))
    fade=g.math('MAXIMUM',fade,g.math('LESS_THAN',P('emit_shrink'),1e-4))
    scale=g.math('MULTIPLY',g.math('MULTIPLY',read(g,'sf_size'),grow),fade)
    lvel=read(g,'velocity','FLOAT_VECTOR');speed=g.vector('LENGTH',lvel)
    lp=to_local(g.node('GeometryNodeInputPosition').outputs[0])
    has_color=s.emit_color_mode!='MATERIAL' or s.emit_opacity<0.999 or s.emit_fade>1e-4
    color=read(g,'sf_color','FLOAT_COLOR') if has_color else (1.0,1.0,1.0,1.0)
    rotation=read(g,'sf_spin','FLOAT_VECTOR');aligned=None
    for i,layer,m,e in mods:
        t=e.pmod
        driver_of=lambda name,expr='v',m=m:g.scalar(m,'sf.effects[0].'+name,expr)
        if t not in {'COLOR','SCALE','SPIN'}:continue
        if t=='SPIN' and e.p_spin_mode!='ALIGN':continue
        w=weight(m,i,lp)
        if t=='SPIN':
            al=g.node('FunctionNodeAlignRotationToVector','Align to motion',axis='Z',pivot_axis='AUTO')
            g.feed(al.inputs['Rotation'],rotation if aligned is None else aligned);g.feed(al.inputs['Factor'],g.math('MULTIPLY',w,g.math('GREATER_THAN',speed,1e-4)));g.feed(al.inputs['Vector'],lvel)
            aligned=al.outputs[0];continue
        mode=e.p_color_mode if t=='COLOR' else e.p_scale_mode
        strength=g.math('MULTIPLY',g.math('MULTIPLY',driver_of('strength'),driver_of('enabled')),g.scalar(obj,f'sf.effects[{i}].enabled'))
        if mode=='LIFE':x=life_t
        elif mode=='SPEED':x=g.clamp(g.math('DIVIDE',speed,driver_of('p_amount','max(v,0.0001)')))
        elif mode=='RANDOM':x=rand(g,'FLOAT',0.0,1.0,313+i,lid,'Random pick')
        else:x=w
        factor=strength if mode=='FIELD' else w
        if t=='COLOR':
            has_color=True
            if mode=='CONSTANT':target=g.driven_vector(m,'sf.effects[0].p_color')
            else:
                gn=g.node('GeometryNodeGroup','Colour ramp');gn.node_tree=ramp_group(e);g.feed(gn.inputs[0],x);target=gn.outputs[0]
            color=cmix(g,color,target,factor)
        else:
            gn=g.node('GeometryNodeGroup','Scale curve');gn.node_tree=curve_group(e);g.feed(gn.inputs[0],x)
            scale=g.math('MULTIPLY',scale,mix(g,1.0,gn.outputs[0],factor))
    if aligned is not None:rotation=aligned
    if has_color:
        parts=store(g,parts,'sf_color',color,'FLOAT_COLOR')
        parts=store(g,parts,'sf_glow',P('emit_glow'))
        # Opacity, fading out over the last part of each particle's life.
        fa=smoothstep(g,g.clamp(g.math('DIVIDE',g.math('SUBTRACT',l,a),g.math('MAXIMUM',g.math('MULTIPLY',P('emit_fade'),l),1e-4))))
        fa=g.math('MAXIMUM',fa,g.math('LESS_THAN',P('emit_fade'),1e-4))
        parts=store(g,parts,'sf_alpha',g.math('MULTIPLY',P('emit_opacity'),fa))
    mat_for=lambda:color_material() if has_color else particle_material(s.emit_preset or None)
    if s.emit_shape=='POINT' and not s.emit_instance:
        rad=g.node('GeometryNodeSetPointRadius');g.feed(rad.inputs['Points'],parts);g.feed(rad.inputs['Radius'],scale);result=rad.outputs[0]
        mat=g.node('GeometryNodeSetMaterial');g.feed(mat.inputs['Geometry'],result);mat.inputs['Material'].default_value=mat_for();result=mat.outputs[0]
    else:
        inst=g.node('GeometryNodeInstanceOnPoints','Particle shape');g.feed(inst.inputs['Points'],parts)
        if s.emit_instance:
            oi=g.node('GeometryNodeObjectInfo','Particle object',transform_space='ORIGINAL');oi.inputs['Object'].default_value=s.emit_instance;oi.inputs['As Instance'].default_value=True
            g.feed(inst.inputs['Instance'],oi.outputs['Geometry'])
        else:
            if s.emit_shape=='CUBE':
                shape=g.node('GeometryNodeMeshCube');shape.inputs['Size'].default_value=(2,2,2)
            else:
                shape=g.node('GeometryNodeMeshIcoSphere');shape.inputs['Radius'].default_value=1.0;shape.inputs['Subdivisions'].default_value=2
            smooth=g.node('GeometryNodeSetShadeSmooth');g.feed(smooth.inputs['Geometry'],shape.outputs['Mesh']);smooth.inputs['Shade Smooth'].default_value=s.emit_shape!='CUBE'
            mat=g.node('GeometryNodeSetMaterial');g.feed(mat.inputs['Geometry'],smooth.outputs[0]);mat.inputs['Material'].default_value=mat_for()
            g.feed(inst.inputs['Instance'],mat.outputs[0])
        g.feed(inst.inputs['Rotation'],rotation)
        g.feed(inst.inputs['Scale'],scale)
        result=inst.outputs['Instances']
    if world:
        back=g.node('GeometryNodeTransform','Back to object space');g.feed(back.inputs['Geometry'],result)
        back.inputs['Mode'].default_value='Matrix';g.feed(back.inputs['Transform'],Minv);result=back.outputs[0]
    guide=emitter_guide(g,obj)
    if guide is not None:result=join(g,result,guide)
    g.feed(out.inputs[0],result)


def emitter_guide(g,obj):
    """Wire outline of a shape emitter, viewport only (edges never render)."""
    s=obj.sf;kind=s.emit_from
    if kind not in {'DISC','SPHERE','BOX'}:return None
    R=g.scalar(obj,'sf.emit_radius')
    def circle(radius,rot=None):
        c=g.node('GeometryNodeMeshCircle','Guide',fill_type='NONE');c.inputs['Vertices'].default_value=48;g.feed(c.inputs['Radius'],radius)
        if rot is None:return c.outputs[0]
        tr=g.node('GeometryNodeTransform','Guide turn');g.feed(tr.inputs['Geometry'],c.outputs[0]);tr.inputs['Rotation'].default_value=rot
        return tr.outputs[0]
    if kind=='DISC':parts=[circle(R),circle(g.math('MULTIPLY',R,g.scalar(obj,'sf.emit_inner')))]
    elif kind=='SPHERE':parts=[circle(R),circle(R,(1.5708,0,0)),circle(R,(0,1.5708,0))]
    else:
        cube=g.node('GeometryNodeMeshCube','Guide box');g.feed(cube.inputs['Size'],g.driven_vector(obj,'sf.emit_box'))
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
        except Exception:pass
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
            box.row(align=True).prop(s,'emit_mode',expand=True)
            maps=sorted({o.sf.map_name for o in bpy.data.objects if o.sf.kind=='WEIGHTMAP'}|{o.sf.dis_prefix+'_emit' for o in bpy.data.objects if o.sf.kind=='DISSOLVE'})
            box.prop(s,'emit_map',text='Only Where',icon='GROUP_VERTEX')
            if maps and not s.emit_map:
                flow=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
                for n in maps[:6]:flow.operator('studio_fields.emitter_use_map',text=n,icon='ADD').name=n
        elif s.emit_from in {'DISC','SPHERE'}:
            col=box.column(align=True);col.prop(s,'emit_radius');col.prop(s,'emit_inner',slider=True,text='Hole' if s.emit_from=='DISC' else 'Inner Radius')
            if s.emit_from=='SPHERE':box.prop(s,'emit_volume',text='Fill Volume (not just the surface)')
        elif s.emit_from=='BOX':box.prop(s,'emit_box',text='Size')
        if s.effects and s.effects[0].fields:box.label(text='Births are masked by the Fields tab',icon='MOD_VERTEX_WEIGHT')
    box=section(layout,'emit_birth','Birth')
    if box:
        box.row(align=True).prop(s,'emit_count_mode',expand=True)
        if s.emit_count_mode=='RATE':box.prop(s,'emit_rate',text='Particles per Second')
        else:box.prop(s,'emit_total',text='Particles' if s.emit_count_mode=='TOTAL' else 'Particles in Burst')
        row=box.row(align=True);row.prop(s,'emit_start',text='At Frame' if s.emit_count_mode=='BURST' else 'From')
        if s.emit_count_mode!='BURST':row.prop(s,'emit_end',text='To')
        col=box.column(align=True);col.prop(s,'emit_life',text='Lifetime (s)');col.prop(s,'emit_life_random',text='Lifetime Variation',slider=True)
    box=section(layout,'emit_direction','Direction & Speed')
    if box:
        box.row(align=True).prop(s,'emit_direction',expand=True)
        if s.emit_direction=='AXIS':box.prop(s,'emit_axis',text='')
        box.prop(s,'emit_spread',text='Spread (cone)')
        col=box.column(align=True);col.prop(s,'emit_speed',text='Speed (m/s)');col.prop(s,'emit_speed_random',text='Speed Variation')
    box=section(layout,'emit_shape','Particle')
    if box:
        box.prop(s,'emit_instance',text='Object')
        if not s.emit_instance:box.row(align=True).prop(s,'emit_shape',expand=True)
        col=box.column(align=True);col.prop(s,'emit_size',text='Size');col.prop(s,'emit_size_random',text='Size Variation',slider=True)
        col=box.column(align=True);col.prop(s,'emit_grow',text='Pop In (s)');col.prop(s,'emit_shrink',text='Shrink Out',slider=True)
        box.prop(s,'emit_rot_random',text='Random Rotation',slider=True)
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
        c=col.column(align=True);c.prop(e,'p_scale',text='Size');c.prop(e,'p_detail');c.prop(e,'p_speed',text='Evolve Speed')
        note(col,'Move, rotate or scale this object to move the pattern.')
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
        col.prop(e,'p_kill_end',text='Remove at Curve End');col.prop(e,'p_resolution')
    elif t=='COLLIDE':
        col.row(align=True).prop(e,'p_collide_mode',expand=True)
        if e.p_collide_mode=='FLOOR':note(col,'The floor is this object\'s plane. Move and tilt it.')
        else:
            col.prop(e,'p_object',text='Mesh')
            if e.p_object is not None and e.p_object.type!='MESH':note(col,'Collide needs a mesh object.')
        c=col.column(align=True);c.prop(e,'p_bounce',slider=True);c.prop(e,'p_friction',slider=True)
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
        if e.p_follow_mode=='FORM':col.row(align=True).prop(e,'p_form_start',expand=True);col.prop(e,'p_hold');col.prop(e,'p_scatter');col.prop(e,'p_resolution',text='Surface Spots')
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
            o=row.operator('studio_fields.pmod_remove',text='',icon='X',emboss=False);o.emitter_name=obj.name;o.index=i
        row=box.row(align=True)
        row.menu('SF_MT_particle_modifiers',text='Add Modifier',icon='ADD')
        row.menu('SF_MT_particle_modifiers_link',text='Use Existing',icon='LINKED')
        box.prop(s,'ui_pick_modifier',text='Use',icon='LINKED')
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


PUI_CLASSES=(SF_OT_pmod_active,SF_OT_pmod_reset)


def draw_modifier_settings(layout,m,e):
    """Influence, presets and reset, then the modifier's own settings."""
    row=layout.row(align=True)
    row.prop(e,'strength',slider=True,text='Influence')
    try:
        from . import pmod_presets;pmod_presets.draw_button(row,m,e)
    except ImportError:pass
    row.operator('studio_fields.pmod_reset',text='',icon='LOOP_BACK').modifier_name=m.name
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


CLASSES=(SF_OT_add_emitter,SF_OT_emitter_preset,SF_OT_emitter_bake,SF_OT_emitter_use_map,SF_OT_pmod_add,SF_OT_pmod_link,SF_OT_pmod_to_selected,
         SF_OT_pmod_select,SF_OT_pmod_move,SF_OT_pmod_remove,SF_MT_particle_modifiers,SF_MT_particle_modifiers_link,SF_MT_emitters)+PUI_CLASSES


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.SF_MT_add.append(add_menu)


def unregister():
    try:bpy.types.SF_MT_add.remove(add_menu)
    except Exception:pass
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
