# SPDX-License-Identifier: GPL-3.0-or-later
"""Studio Fields: an independent, non-destructive motion graphics prototype."""
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty, PointerProperty, StringProperty)
from . import engine
from .particles import PMOD_ITEMS
from .noise_types import TYPES as NOISE_TYPES

bl_info = {
    'name': 'Studio Fields', 'author': 'Studio Kekere', 'version': (0, 17, 0),
    'blender': (5, 1, 0), 'location': '3D View > Studio Fields / N > Studio Fields / Modifier Properties',
    'description': 'Cloners, Fields, field modifiers, Weight Maps, DynaCurve and five field-driven deformers and Track Object',
    'category': 'Object',
}

def force_strength_update(self, context):
    from . import forces
    forces.strength_update(self, context)

def touch(self, context):
    from . import updates
    updates.mark(self.id_data)

def redraw_ui(self,context):
    if context and context.screen:
        for area in context.screen.areas:area.tag_redraw()

def cloner_tab_update(self,context):
    # Fields & Offset always edits the cloner's own effect: its first Transform, made if missing.
    redraw_ui(self,context)

def redraw_deformer_ui(self,context):
    if self.ui_deformer_tab=='FIELDS':self.ui_mask_bar=True
    if self.kind=='EMITTER':
        from . import particles
        particles.focus_tab(self.id_data,self.ui_deformer_tab)
    redraw_ui(self,context)

def refresh_cloner(self, context):
    # A simple flag, not graph rebuilding or context-dependent scene evaluation.
    owner=self.id_data
    if isinstance(owner,bpy.types.Object):
        owner.sf.needs_rebuild=True

def manage_source_update(self, context):
    """Hide or show the source right away (on the next tick: callbacks never edit data)."""
    refresh_cloner(self, context)
    owner=self.id_data
    if not isinstance(owner,bpy.types.Object):return
    name=owner.name
    def later(n=name):
        o=bpy.data.objects.get(n)
        if o is None:return None
        src=o.sf.dyna_mesh if o.sf.kind=='DYNACURVE' else o.sf.source
        if src is None:return None
        from . import scene_tools
        ctx=bpy.context
        try:
            if o.sf.manage_source:scene_tools.organize(src,ctx.scene,ctx.view_layer)
            elif not scene_tools.restore(src,ctx.scene,ctx.view_layer):
                try:src.hide_set(False)
                except RuntimeError:pass
        except Exception as exc:print('Studio Fields source:',exc)
        return None
    bpy.app.timers.register(later,first_interval=0.0)

EFFECTOR_LABELS={'PLAIN':'Plain','RANDOM':'Random','STEP':'Step','TARGET':'Target','FORMULA':'Formula'}

def effector_type_update(self, context):
    """Switching type renames an auto-named effector (Step Effector -> Plain Effector) and the
    cloner layers that show it. Names you typed yourself are left alone."""
    refresh_cloner(self, context)
    obj=self.id_data
    if not isinstance(obj,bpy.types.Object) or obj.sf.kind!='EFFECTOR':return
    import re
    m=re.fullmatch(r'(Plain|Random|Step|Target|Formula) Effector(\.\d{3})?',obj.name)
    if not m:return
    new=EFFECTOR_LABELS.get(self.effector_type,'Plain')+' Effector'
    if obj.name.startswith(new):return
    obj.name=new
    for o in bpy.data.objects:
        if o.sf.kind=='CLONER':
            for l in o.sf.effects:
                if l.layer_type=='EFFECTOR' and l.effector==obj:l.name=obj.name

def get_line_start(self):
    return 0 if not self.clone_centered else self.line_mode_store

def set_line_start(self,value):
    self.line_mode_store=max(1,value) if value else 1
    self.clone_centered=value!=0
    from . import updates
    updates.mark(self.id_data)  # the anchor is driven: just refresh, no rebuild

def refresh_shape(self, context):
    refresh_cloner(self,context)


def alive(obj):
    """Still in a scene. Deleted objects linger in bpy.data while something points at them."""
    try:return bool(obj.users_scene)
    except ReferenceError:return False

def alive_poll(self, obj):
    return alive(obj) and obj!=self.id_data

def field_poll(self, obj):
    if obj.sf.kind != 'FIELD' or not alive(obj):
        return False
    owner = self.id_data
    # A Field from another scene would silently zero the whole stack.
    if not set(owner.original.users_scene).intersection(obj.original.users_scene):
        return False
    try:
        path = self.path_from_id()
        stack = owner.path_resolve(path.rsplit('.fields[', 1)[0])
        me = self.as_pointer()
        return not any(l.field == obj for l in stack.fields if l.as_pointer() != me)
    except Exception:
        return True

def source_poll(self, obj):
    from . import engine
    return alive(obj) and obj.type in {'MESH','CURVE','FONT'} and obj.sf.kind in {'NONE','DYNACURVE','CLONER'} and not engine.source_cycle(self.id_data,obj)

def track_poll(self,obj):
    from . import engine
    return alive(obj) and obj!=self.id_data and not engine.source_cycle(self.id_data,obj)

def curve_poll(self,obj):
    from . import engine
    return alive(obj) and obj.type=='CURVE' and obj!=self.id_data and not engine.source_cycle(self.id_data,obj)

def effector_poll(self,obj):
    return obj.sf.kind=='EFFECTOR' and obj!=self.id_data and alive(obj)

def get_scale(self):
    return tuple(v+1.0 for v in self.scale_delta)

def set_scale(self,values):
    new=tuple(v-1.0 for v in values)
    # Avoid retriggering a tag cycle when animation evaluates an unchanged value.
    if any(abs(a-b)>1e-7 for a,b in zip(new,self.scale_delta)):
        self.scale_delta=new

def get_bend_mode(self):
    return int(self.get('bend_mode_v', 0 if self.bend_limited else 2))

def set_bend_mode(self, value):
    self['bend_mode_v'] = int(value)

def get_alignment(self):
    if self.bend_auto: return 6
    return 'XYZ'.index(self.bend_axis)*2 + int(self.bend_reverse)

def set_alignment(self, value):
    self.bend_auto = value == 6
    if value != 6:
        self.bend_axis = 'XYZ'[value//2]
        self.bend_reverse = bool(value%2)
    self.needs_rebuild=True
    self.axis_pending=True
    _schedule_axis_fit(self.id_data)

def paper_update(self, context):
    owner=self.id_data
    if isinstance(owner,bpy.types.Object) and owner.sf.paper_preset!='NONE':
        try:
            from . import bend;bend.place_paper(owner)
        except Exception as exc:print('Studio Fields paper:',exc)

def _axis_fit_now(name):
    obj=bpy.data.objects.get(name)
    if obj is not None and obj.sf.axis_pending:
        try:
            from . import panel;panel.apply_object(obj)
        except Exception as exc:print('Studio Fields alignment:',exc)
    return None


def _schedule_axis_fit(owner):
    """Run the Apply path for this controller on the next event-loop tick.

    Property update callbacks may not evaluate the depsgraph, so the fit is
    deferred by a 0-second timer instead of waiting for Auto Apply."""
    if isinstance(owner,bpy.types.Object):
        name=owner.name
        bpy.app.timers.register((lambda n=name:_axis_fit_now(n)),first_interval=0.0)


def bend_axis_update(self, context):
    owner=self.id_data
    if not isinstance(owner,bpy.types.Object):return
    from . import bend
    if getattr(bend,'FIT_GUARD',False):return  # a running fit is writing these; don't schedule another
    owner.sf.needs_rebuild=True
    owner.sf.axis_pending=True
    _schedule_axis_fit(owner)


def deform_space_update(self, context):
    """Changing Space re-fits the layer's cage to the new frame, then rebuilds."""
    refresh_cloner(self, context)
    owner=self.id_data
    if not isinstance(owner,bpy.types.Object):return
    name=owner.name;path=self.path_from_id()
    def later(n=name,p=path):
        o=bpy.data.objects.get(n)
        if o is None:return None
        try:item=o.path_resolve(p)
        except ValueError:return None
        from . import deform_layers, engine
        try:
            deform_layers.fit_layer(o,item)
            engine.build_cloner(o)
        except Exception as exc:print('Studio Fields space:',exc)
        return None
    bpy.app.timers.register(later,first_interval=0.0)


def shared_scene(owner,display):
    return bool(display and set(owner.original.users_scene).intersection(display.original.users_scene))

class SF_ControllerGate(bpy.types.PropertyGroup):
    controller: PointerProperty(type=bpy.types.Object)
    alive: BoolProperty(get=lambda self:shared_scene(self.id_data,self.controller))

LINK_KINDS=engine.LINK_KINDS

def solo_update(self,context):
    # Stack solo flag and old driver paths only (no rebuild), so solo shows at once.
    obj=self.id_data
    if isinstance(obj,bpy.types.Object):
        if engine.solo_sync(obj):engine.solo_retarget(obj)
    touch(self,context)

class SF_FieldLink(bpy.types.PropertyGroup):
    alive: BoolProperty(get=lambda self:self.kind!='FIELD' or shared_scene(self.id_data,self.field))
    kind: EnumProperty(name='Layer type',items=LINK_KINDS,default='FIELD',options=set(),update=refresh_cloner,
        description='Field layers add values. Modifier layers change everything above them in the stack')
    field: PointerProperty(type=bpy.types.Object, poll=field_poll, update=refresh_cloner)
    enabled: BoolProperty(name='Enabled', default=True, update=solo_update)
    solo: BoolProperty(name='Solo', default=False, update=solo_update,
        description='Only soloed Fields in this stack count; the others act as if switched off. For finding which Field does what')
    weight: FloatProperty(name='Weight', default=1.0, min=0.0, max=1.0, update=touch,
        description='Field: amount blended in. Modifier: mix between the unmodified and modified value')
    blend: EnumProperty(name='Blend', items=[(x, n, '') for x, n in [
        ('ADD', 'Add'), ('MULTIPLY', 'Multiply'), ('MAX', 'Maximum'),
        ('MIN', 'Minimum'), ('SUBTRACT', 'Subtract')]], options=set(), update=refresh_cloner)
    range_low: FloatProperty(name='Low',default=0.0,soft_min=0.0,soft_max=1.0,update=touch,description='Input value that maps to 0')
    range_high: FloatProperty(name='High',default=1.0,soft_min=0.0,soft_max=1.0,update=touch,description='Input value that maps to 1')
    smooth: BoolProperty(name='Smooth',default=True,update=touch,description='Ease the result with smoothstep instead of a straight ramp')
    out_min: FloatProperty(name='Output Min',default=0.0,soft_min=0.0,soft_max=1.0,update=touch,description='Field link: value this Field gives where it reads 0, before blending. Example: 0.6 = clones outside the Field still get 60%')
    out_max: FloatProperty(name='Output Max',default=1.0,soft_min=0.0,soft_max=1.0,update=touch,description='Field link: value this Field gives where it reads 1, before blending')
    band_center: FloatProperty(name='Centre',default=0.5,min=0.0,max=1.0,update=touch,description='Input value where the band is strongest')
    band_lead: FloatProperty(name='Leading width',default=0.15,min=0.001,max=1.0,update=touch,description='Width on the low side: points the sweep has not reached yet')
    band_trail: FloatProperty(name='Trailing width',default=0.15,min=0.001,max=1.0,update=touch,description='Width on the high side: points the sweep already passed. Wider leaves a longer fading trail')
    step_threshold: FloatProperty(name='Threshold',default=0.5,min=0.0,max=1.0,update=touch)
    step_softness: FloatProperty(name='Softness',default=0.0,min=0.0,max=1.0,update=touch)
    quantize_steps: IntProperty(name='Steps',default=4,min=1,max=64,update=touch)
    curve: PointerProperty(type=bpy.types.NodeTree,options={'HIDDEN'})

class SF_Effect(bpy.types.PropertyGroup):
    from_material: PointerProperty(name='From (optional)',type=bpy.types.Material,update=refresh_cloner,description='Empty: affect all source material slots. Otherwise affect only faces originally using this material')
    target_material: PointerProperty(name='To',type=bpy.types.Material,update=refresh_cloner)
    material_mode: EnumProperty(name='Transition',items=[('GRADIENT','Color gradient','Colour clones from a ramp: Field value 0 = left colour, 1 = right colour. Click + for more colours'),('SMOOTH','Smooth blend','Mix the complete surface/volume shaders; source shader snapshots refresh with Apply'),('SWITCH','Switch','Replace the material above the threshold; preserves the original material datablocks')],default='SMOOTH',options=set(),update=refresh_cloner)
    gradient_material: PointerProperty(name='Gradient material',type=bpy.types.Material,options={'HIDDEN'})
    material_threshold: FloatProperty(name='Switch threshold',default=.5,min=0.0,max=1.0,update=touch)
    material_warning: StringProperty(options={'HIDDEN'})

    sim_kind: EnumProperty(name='Simulation',items=[('DYNAMICS','Clone Dynamics',''),('SOFT_BODY','Soft Body',''),('CLOTH','Cloth','')],default='DYNAMICS',update=refresh_cloner)
    layer_type: EnumProperty(name='Layer type',items=[('TRANSFORM','Transform','Position, rotation and scale offsets'),('MORPH','Layout Morph','Blend into a target layout with stable clone identity'),('COLOR','Material Transition','Use Field masks to switch or blend complete materials'),('BEND','Bend','Bend the realized cloner mesh in stack order'),('TWIST','Twist','Twist the realized cloner mesh in stack order'),('BULGE','Bulge','Bulge the realized mesh'),('TAPER','Taper','Taper the realized mesh'),('SHEAR','Shear','Shear the realized mesh'),('SIM','Simulation Amount','Fields decide how much each clone is simulated: 1 = free, 0 = held in place'),('GROW','Grow In','Clones pop in where the Fields reach them'),('EFFECTOR','Effector','A linked effector object drives the clones'),('TRACK','Track Object','Clones aim at an object, can be pulled toward it, and scale with distance'),('PMOD','Particle Modifier','Acts on particles after birth')],default='TRANSFORM',options=set(),update=refresh_cloner)
    sample_current: BoolProperty(name='Sample current positions',default=True,update=touch,description='Off: masks use the original layout. On: masks use the result of preceding layers')
    count_x: IntProperty(name='Columns',default=12,min=1,max=100000,update=touch)
    count_y: IntProperty(name='Rows per slice',default=8,min=1,max=100000,update=touch)
    spacing: FloatProperty(name='Spacing multiplier',default=1.0,min=0.001,update=touch)
    clone_mode: EnumProperty(name='Layout',items=[('GRID','Grid','Rectangular / 3D lattice',0),('LINEAR','Linear','Step vector along a line',1),('RADIAL','Radial','Circle or arc',2),('HONEYCOMB','Honeycomb','Staggered hexagonal lattice',3),('CURVE','Curve','Along a curve object',4),('FRACTURE','Fracture','Every separate piece of the source mesh becomes a clone',5)],default='GRID',update=touch,options=set())
    clone_mode_code: FloatProperty(get=lambda self:float({'GRID':0,'LINEAR':1,'RADIAL':2,'HONEYCOMB':3,'CURVE':4,'FRACTURE':5}[self.clone_mode]))
    count_z: IntProperty(name='Layers',default=1,min=1,max=200,update=touch)
    grid_step: FloatVectorProperty(name='Spacing XYZ',default=(1,1,1),min=0.001,subtype='XYZ',update=touch)
    clone_centered: BoolProperty(name='Centre layout',default=True,update=touch)
    line_step: FloatVectorProperty(name='Step XYZ',default=(1,0,0),subtype='TRANSLATION',update=touch)
    radial_radius: FloatProperty(name='Radius',default=4.0,min=0.0,subtype='DISTANCE',update=touch)
    radial_start: FloatProperty(name='Start',default=0.0,subtype='ANGLE',update=touch)
    radial_sweep: FloatProperty(name='Sweep',default=6.283185307,subtype='ANGLE',update=touch)
    radial_endpoint: BoolProperty(name='Include end point',default=False,update=touch)
    radial_axis: EnumProperty(name='Plane normal',items=[(a,a,'') for a in 'XYZ'],default='Z',options=set(),update=touch)
    radial_axis_code: FloatProperty(get=lambda self:float('XYZ'.index(self.radial_axis)))
    radial_orient: BoolProperty(name='Face outward',default=False,update=touch)
    curve_object: PointerProperty(name='Curve',type=bpy.types.Object,poll=curve_poll,update=refresh_cloner,description='Curve the clones are placed along')
    curve_start: FloatProperty(name='Start',default=0.0,min=0.0,max=1.0,subtype='FACTOR',update=touch,description='Where along the curve the clones begin')
    curve_end: FloatProperty(name='End',default=1.0,min=0.0,max=1.0,subtype='FACTOR',update=touch,description='Where they end. Animate from 0 to 1 to grow them along the curve')
    curve_offset: FloatProperty(name='Offset',default=0.0,soft_min=-1.0,soft_max=1.0,update=touch,description='Slide every clone along the curve. Animate it to make them flow')
    curve_speed: FloatProperty(name='Speed',default=0.0,soft_min=-1.0,soft_max=1.0,update=touch,description='Keep sliding on its own: curve lengths per second. 0 = still')
    curve_loop: BoolProperty(name='Loop',default=True,update=touch,description='Clones that slide off the end come back at the start')
    curve_align: BoolProperty(name='Align to curve',default=True,update=touch,description='Each clone faces along the curve')
    curve_twist: BoolProperty(name='Follow curve twist',default=False,update=touch,description='Off: clones stay upright (world Z up) and turn smoothly. On: they roll with the curve\'s own twist and tilt')
    deform_strength: FloatProperty(name='Strength',default=0.5,soft_min=-1,soft_max=1,min=-10,max=10,update=touch,description='Signed shape amount. Bulge +1 doubles the middle; Taper +1 closes the top; Shear +1 shifts the top by one cage length')
    deform_curvature: FloatProperty(name='Curvature',default=0,min=-1,max=1,update=touch,description='Change the longitudinal shape profile; zero gives straight-sided taper / shear')
    deform_fillet: BoolProperty(name='Fillet Profile',default=False,update=touch,description='Smooth profile transitions without adding or beveling geometry')
    deform_axis: EnumProperty(name='Axis',items=[(a,a,'Longitudinal axis: clone-local in Per clone, cloner-local in Whole cloner') for a in 'XYZ'],default='X',options=set(),update=refresh_cloner)
    deform_space: EnumProperty(name='Space',items=[
        ('CLONE','Per clone','Deform each clone in its own local frame, around its own centre; Root position and Length are measured on the source object'),
        ('CLONER','Whole cloner','Deform the combined cloner output around one shared origin')],
        default='CLONE',options=set(),update=deform_space_update)
    deform_angle: FloatProperty(name='Amount',default=.7853981634,subtype='ANGLE',update=touch)
    deform_length: FloatProperty(name='Length',default=8,min=.001,subtype='DISTANCE',update=touch)
    deform_origin: FloatVectorProperty(name='Root position',default=(-4,0,0),subtype='TRANSLATION',update=touch)
    deform_direction: FloatProperty(name='Direction',default=0,subtype='ANGLE',update=touch)
    deform_limited: BoolProperty(name='Limit to length',default=False,update=touch)
    deform_keep_length: BoolProperty(name='Keep Length',default=True,update=touch)
    track_target: PointerProperty(name='Target',type=bpy.types.Object,poll=track_poll,update=refresh_cloner,description='Object the clones follow. Move or animate it and the clones react')
    track_look: FloatProperty(name='Face target',default=1.0,min=0.0,max=1.0,update=touch,description='How far each clone turns to aim at the target. 0 keeps its orientation')
    track_axis: EnumProperty(name='Aim axis',items=[('X','X','Point the clone\'s +X axis at the target'),('Y','Y',''),('Z','Z',''),('-X','-X',''),('-Y','-Y','Blender\'s front axis: the clone\'s front looks at the target'),('-Z','-Z','')],default='-Y',options=set(),update=refresh_cloner)
    track_pivot: EnumProperty(name='Turn',items=[('AUTO','Free','Aim fully in 3D with the smallest turn'),('Z','Flat (Z up)','Only spin around Z, so clones never tip over')],default='AUTO',options=set(),update=refresh_cloner)
    track_pull: FloatProperty(name='Pull',default=0.0,soft_min=-1.0,soft_max=1.0,min=-10.0,max=10.0,update=touch,description='Move toward the target: 1 reaches it, negative pushes away')
    track_gap: FloatProperty(name='Keep distance',default=0.0,min=0.0,subtype='DISTANCE',update=touch,description='Stop this far short of the target when pulling')
    track_scale: FloatProperty(name='Scale near target',default=0.0,soft_min=-1.0,soft_max=3.0,min=-1.0,max=10.0,update=touch,description='-1 shrinks clones to nothing at the target, +1 doubles them')
    track_falloff: BoolProperty(name='Distance falloff',default=False,update=touch,description='Only clones close to the target react, easing out between Near and Far')
    track_near: FloatProperty(name='Near',default=2.0,min=0.0,subtype='DISTANCE',update=touch,description='Full effect inside this distance')
    track_far: FloatProperty(name='Far',default=10.0,min=0.001,subtype='DISTANCE',update=touch,description='No effect beyond this distance')
    track_as_field: BoolProperty(name='Use as Field',default=True,update=refresh_cloner,description='The target also acts like a Field: clones near it get the Position, Rotation and Scale offsets below')
    track_invert: BoolProperty(name='Stronger far away',default=False,update=touch,description='Flip the falloff: clones far from the target react most')
    name: StringProperty(name='Name', default='Transform')
    enabled: BoolProperty(name='Enabled', default=True, update=touch)
    strength: FloatProperty(name='Strength', default=1.0, min=0.0, max=1.0, update=touch)
    translation: FloatVectorProperty(name='Move', subtype='TRANSLATION', default=(0, 0, 2.5), update=touch)
    rotation: FloatVectorProperty(name='Rotate', subtype='EULER', default=(0, 0, 0), update=touch)
    scale_delta: FloatVectorProperty(name='Scale change', default=(0, 0, 0), min=-1.0, update=touch,
        description='Zero preserves size; -1 shrinks to zero; +1 doubles size at full influence')
    effector: PointerProperty(name='Effector',type=bpy.types.Object,poll=effector_poll,update=refresh_cloner)
    formula_shape: EnumProperty(name='Wave',items=[('INDEX','Along the clones','A wave travels from the first clone to the last'),('DISTANCE','Ripple','Rings spread out from the effector'),('X','Along X','A wave sweeps along the X axis')],default='INDEX',options=set(),update=refresh_cloner)
    formula_freq: FloatProperty(name='Waves',default=1.0,soft_min=0.0,soft_max=10.0,update=touch,description='How many waves fit across the clones (or per unit for Ripple / Along X)')
    formula_speed: FloatProperty(name='Speed',default=1.0,soft_min=-5.0,soft_max=5.0,update=touch,description='Waves per second. 0 = frozen')
    transform_random: BoolProperty(name='Random',default=False,update=refresh_cloner,description='Like a Random Effector: every clone gets its own random amount, plus or minus, on each axis. It stays with the clone as it moves')
    random_seed: IntProperty(name='Seed',default=0,min=0,update=touch)
    rotation_space: EnumProperty(name='Rotate in',items=[('LOCAL','Local','Turn each clone around its own axes, after the layers above it'),('WORLD','World','Turn each clone around the world axes, after the layers above it')],default='LOCAL',options=set(),update=refresh_cloner,description='How this layer\'s rotation combines with the rotation from the layers above it')
    time_offset: FloatProperty(name='Time Offset',default=0.0,soft_min=-50.0,soft_max=50.0,update=refresh_cloner,description='Frames each clone\'s copy of the source animation is delayed. Needs the source animation cached: Cloner > Layout > Time Offset Cache')
    time_mode: EnumProperty(name='Offset by',items=[('INDEX','Index','Clone n is delayed by n × Time Offset frames'),('FIELD','Field','Delayed by the effector\'s Field value × Time Offset'),('RANDOM','Random','Each clone gets a random delay between 0 and Time Offset')],default='INDEX',options=set(),update=refresh_cloner)
    random_animate: BoolProperty(name='Auto Animation',default=False,update=touch,description='Clones keep tumbling over time without keyframes')
    random_spin: FloatProperty(name='Spin',default=0.5,soft_min=0.0,soft_max=2.0,update=touch,description='Each clone keeps tumbling on its own random axis, up to this many turns per second')
    random_uniform: BoolProperty(name='Uniform Scale',default=True,update=touch,description='Scale every axis by the same random amount instead of squashing clones')
    scale_factor: FloatVectorProperty(name='Scale', get=get_scale, set=set_scale, min=0.0,
        description='Actual scale factors: 1 preserves size, 0 collapses, 2 doubles')
    fields: CollectionProperty(type=SF_FieldLink)
    # A switched-on Field here is soloed; Field slot drivers read it (kept by solo_sync).
    solo_any: BoolProperty(default=False,options={'HIDDEN'})
    active_field: IntProperty(default=0)
    # ---- particle modifiers (layer_type PMOD on an emitter). Numbers are driven: no rebuild.
    pmod: EnumProperty(name='Modifier',items=PMOD_ITEMS,default='GRAVITY',options=set(),update=refresh_cloner)
    p_amount: FloatProperty(name='Amount',default=1.0,soft_min=-20,soft_max=20,update=touch)
    p_dir: FloatVectorProperty(name='Direction',default=(0.0,0.0,-1.0),size=3,subtype='XYZ',update=touch)
    p_scale: FloatProperty(name='Size',default=1.0,min=0.001,soft_max=10,update=touch,description='Size of the noise pattern in metres')
    p_detail: FloatProperty(name='Detail',default=1.0,min=0.0,max=15.0,update=touch)
    p_speed: FloatProperty(name='Evolve',default=0.5,min=0.0,soft_max=5,update=touch,description='How fast the pattern changes over time')
    p_rate: FloatProperty(name='Grip',default=2.0,min=0.0,soft_max=50,update=touch,description='How quickly particles take on this motion. High = instantly')
    p_min: FloatProperty(name='Min',default=0.0,min=0.0,soft_max=50,update=touch)
    p_pull: FloatProperty(name='Pull',default=1.0,soft_min=-20,soft_max=20,update=touch)
    p_lift: FloatProperty(name='Lift',default=0.0,soft_min=-20,soft_max=20,update=touch)
    p_radius: FloatProperty(name='Radius',default=0.05,min=0.0,soft_max=5,update=touch)
    p_bounce: FloatProperty(name='Bounce',default=0.4,min=0.0,max=1.0,update=touch)
    p_friction: FloatProperty(name='Friction',default=0.1,min=0.0,max=1.0,update=touch)
    p_height: FloatProperty(name='Floor height',default=0.0,update=touch,subtype='DISTANCE')
    p_random: FloatProperty(name='Variation',default=0.0,min=0.0,max=1.0,update=touch)
    p_resolution: IntProperty(name='Curve Samples',default=128,min=8,max=4096,update=touch,description='Points sampled along the curve. More = more precise on long curves')
    p_kill_end: BoolProperty(name='Remove at end',default=False,update=touch)
    p_spiral: FloatProperty(name='Spiral',default=0.0,soft_min=-10.0,soft_max=10.0,update=touch,description='Swirl around the curve while flowing along it (m/s; negative turns the other way)')
    p_release: BoolProperty(name='Release at End',default=False,update=refresh_cloner,description='Let go of particles at the end of the curve so they fly on with their speed')
    p_release_chance: FloatProperty(name='Release Chance',default=0.0,min=0.0,soft_max=5.0,update=touch,description='Chance per second that a particle lets go anywhere along the curve')
    p_noise_type: EnumProperty(name='Noise',items=NOISE_TYPES,default='CURL',options=set(),update=refresh_cloner,description='How the turbulence pattern is shaped')
    p_curl: BoolProperty(name='Curl',default=True,update=refresh_cloner,description='Divergence-free curl noise: smooth swirls that never clump')
    p_object: PointerProperty(name='Object',type=bpy.types.Object,poll=alive_poll,update=refresh_cloner)
    p_color: FloatVectorProperty(name='Color',default=(1.0,0.45,0.1,1.0),size=4,min=0.0,max=1.0,subtype='COLOR',update=touch)
    p_turb_mode: EnumProperty(name='Mode',items=[('FORCE','Push','Adds the noise as a force: particles keep their own momentum'),('FLOW','Follow','Particles take on the flow\'s velocity (advection)')],default='FORCE',options=set(),update=refresh_cloner)
    p_color_mode: EnumProperty(name='Color by',items=[('CONSTANT','Single',''),('LIFE','Life','Ramp over each particle\'s life'),('SPEED','Speed','Ramp by speed'),('RANDOM','Random','Random spot on the ramp'),('FIELD','Field','The Fields choose the spot on the ramp')],default='LIFE',options=set(),update=refresh_cloner)
    p_scale_mode: EnumProperty(name='Scale by',items=[('LIFE','Life','Curve over each particle\'s life'),('SPEED','Speed','Curve by speed'),('RANDOM','Random','Random spot on the curve'),('FIELD','Field','The Fields choose the spot on the curve')],default='LIFE',options=set(),update=refresh_cloner)
    p_spin_mode: EnumProperty(name='Mode',items=[('SPIN','Spin','Tumble at a set speed'),('ALIGN','Align to Motion','Point along the direction of travel')],default='SPIN',options=set(),update=refresh_cloner)
    p_collide_mode: EnumProperty(name='Collider',items=[('FLOOR','Floor','Infinite flat floor'),('OBJECT','Mesh','Any mesh object'),('COLLECTION','Collection','Every mesh in a collection')],default='FLOOR',options=set(),update=refresh_cloner)
    p_form_start: EnumProperty(name='Start',items=[('OBJECT','On Object','New particles are born on the target mesh and flow over its surface to their spots'),('EMITTER','From Emitter','Particles fly in from wherever the emitter makes them')],default='OBJECT',options=set(),update=refresh_cloner)
    p_hold: BoolProperty(name='Hold Shape',default=False,update=refresh_cloner,description='Particles that reach their spot stop ageing, so the finished shape stays instead of dying away and rebuilding')
    p_scatter: FloatProperty(name='Start Scatter',default=0.0,min=0.0,soft_max=10.0,subtype='DISTANCE',update=touch,description='New particles start this far around their own spot on the surface, so the shape gathers from a cloud. 0 = they fly in from where the emitter makes them')
    p_follow_mode: EnumProperty(name='Mode',items=[('FORM','Form Shape','Each particle flies to its own spot on the surface, so they spread over the whole mesh and hold its shape'),('SLIDE','Slide','Particles are pulled to the nearest point and slide along the surface')],default='FORM',options=set(),update=refresh_cloner)
    p_collection: PointerProperty(name='Collection',type=bpy.types.Collection,update=refresh_cloner)
    p_collide_side: EnumProperty(name='Sides',items=[('OUTSIDE','Outside','Keep particles out of the mesh'),('INSIDE','Inside','Keep particles inside the mesh, like a container'),('ANY','Both','Bounce off either side')],default='OUTSIDE',options=set(),update=refresh_cloner)
    p_group: EnumProperty(name='Group',items=[('ALL','All','Act on every particle'),('A','A','Only group A'),('B','B','Only group B')],default='ALL',options=set(),update=refresh_cloner)
    p_tex_color: PointerProperty(name='Colour Image',type=bpy.types.Image,update=refresh_cloner,description='Colour each particle from this image at its spot on the mesh')
    p_tex_uv: StringProperty(name='UV Map',default='UVMap',update=refresh_cloner)
    p_over: EnumProperty(name='Strength Over',items=[('NONE','Constant','Same strength for every particle'),('LIFE','Life','Strength changes from birth to death'),('SPEED','Speed','Strength changes with how fast the particle moves')],default='NONE',options=set(),update=refresh_cloner)
    p_over_start: FloatProperty(name='Start',default=1.0,soft_min=0.0,soft_max=1.0,update=touch,description='Strength multiplier at birth (Life) or when still (Speed)')
    p_over_end: FloatProperty(name='End',default=0.0,soft_min=0.0,soft_max=1.0,update=touch,description='Strength multiplier at death (Life) or at Top Speed (Speed)')
    p_over_speed: FloatProperty(name='Top Speed',default=5.0,min=0.001,soft_max=50.0,update=touch,description='Speed that counts as the End of the range')
    p_event: EnumProperty(name='When',items=[('DEATH','Death','When a particle dies'),('COLLIDE','Collision','When a particle bounces off a Collide modifier'),('AGE','Age','When a particle reaches an age'),('RANDOM','Random','A random chance every second')],default='DEATH',options=set(),update=refresh_cloner)
    p_spawn_count: IntProperty(name='Count',default=8,min=1,soft_max=100,update=touch,description='New particles made per event')
    p_spawn_speed: FloatProperty(name='Speed',default=2.0,min=0.0,soft_max=20.0,update=touch,description='Launch speed of the new particles')
    p_spawn_spread: FloatProperty(name='Spread',default=3.14159,min=0.0,max=3.14159,subtype='ANGLE',update=touch,description='Cone around the parent direction: 180 degrees = every direction')
    p_spawn_inherit: FloatProperty(name='Inherit',default=0.0,min=0.0,soft_max=1.0,update=touch,description='How much of the parent velocity the new particles keep')
    p_spawn_life: FloatProperty(name='Life',default=1.0,min=0.01,soft_max=10.0,update=touch,description='Seconds the new particles live')
    p_spawn_size: FloatProperty(name='Size',default=0.5,min=0.0,soft_max=2.0,update=touch,description='Size of the new particles, times the parent size')
    p_spawn_age: FloatProperty(name='At Age',default=1.0,min=0.0,soft_max=10.0,update=touch,description='Seconds of life when the event fires')
    p_spawn_chance: FloatProperty(name='Chance',default=1.0,min=0.0,max=1.0,update=touch,description='Share of events that spawn (Random: chance per second)')
    p_spawn_kill: BoolProperty(name='Kill Parent',default=False,update=refresh_cloner,description='The parent particle dies when it spawns')
    p_spawn_gens: IntProperty(name='Generations',default=1,min=1,max=4,update=refresh_cloner,description='How many times spawned particles can spawn again')
    p_bounce_scatter: FloatProperty(name='Scatter',default=0.0,min=0.0,max=1.0,update=touch,description='Randomise the bounce direction: 0 = mirror bounce, 1 = rough surface')
    p_kill_mode: EnumProperty(name='Kill',items=[('CHANCE','Random','A chance every second'),('SLOW','When Slow','Once they slow below a speed')],default='CHANCE',options=set(),update=refresh_cloner)
    p_uid: StringProperty(options={'HIDDEN'})
    p_modifier: PointerProperty(name='Modifier',type=bpy.types.Object,poll=alive_poll,update=refresh_cloner,description='Particle modifier object used at this point of the emitter\'s stack')

def conform_target_poll(self,obj):
    if not alive(obj) or obj.type!='MESH' or obj==self.id_data or obj.sf.kind=='CONFORM':return False
    from . import conform
    return not any(target==obj for target,_ in conform.targets(self.id_data))

def curve_source_poll(self,obj):return alive(obj) and obj!=self.id_data and obj.type=='CURVE' and obj.sf.kind=='NONE'
def mesh_source_poll(self,obj):return alive(obj) and obj!=self.id_data and obj.type=='MESH' and obj.sf.kind=='NONE' and not obj.get('sf_dyna_owner')

class SF_PoseKey(bpy.types.PropertyGroup):
    key: StringProperty(name='Shape key',update=refresh_cloner,description='Shape key used for this pose')
    enabled: BoolProperty(name='Use',default=True,update=refresh_cloner)
    weight: FloatProperty(name='Weight',default=1.0,min=0.0,max=1.0,update=touch,description='Mix mode: how much of this pose the Fields can add')

class SF_Settings(bpy.types.PropertyGroup):
    ui_dyna_tab: EnumProperty(name='DynaCurve section',items=[('MODE','Mode','Generator and sampling'),('SHAPE','Shape','Bend, direction, curl and twist'),('LAYOUT','Layout','Uniform spacing and strand distribution'),('OUTPUT','Output','Curves, profiles and mesh wrap'),('GROWTH','Growth','Start, end and offset'),('MOTION','Motion','Procedural wind and turbulence'),('FIELDS','Fields','Ordered field masks')],default='MODE',options=set(),update=redraw_ui)
    ui_cloner_tab: EnumProperty(name='Cloner section',items=[('LAYOUT','Layout','Arrangement and source'),('LAYERS','Layers','Ordered effects and masks'),('FIELDS','Fields','Ordered field masks'),('DISPLAY','Display','Guides and maintenance'),('DYNAMICS','Dynamics','Springs, collisions, pop-in and forces')],default='LAYOUT',options=set(),update=cloner_tab_update)
    ui_field_tab: EnumProperty(name='Field section',items=[('SHAPE','Shape','Shape, falloff and remap'),('DYNAMICS','Dynamics','Use this Field as a force'),('DISPLAY','Display','Transform, guides and maintenance')],default='SHAPE',options=set(),update=redraw_ui)
    ui_deformer_tab: EnumProperty(name='Tool section',items=[('SHAPE','Shape','Main settings'),('FIELDS','Fields','Masked influence'),('TARGETS','Targets','Attach or remove meshes'),('DISPLAY','Display','Guides and maintenance'),('DYNAMICS','Dynamics','Motion, forces, particles and physics')],default='SHAPE',options=set(),update=redraw_deformer_ui)
    ui_more: BoolProperty(name='More options',default=False,options=set())
    sf_error: StringProperty(options={'HIDDEN'})
    dyna_bend_direction: FloatProperty(name='Bend direction',default=0,subtype='ANGLE',update=touch,description='Turn the initial curve heading within its bending plane; independent of strand distribution')
    dyna_bend_direction_b: FloatProperty(name='Direction B',default=0,subtype='ANGLE',update=touch)
    dyna_spacing: FloatProperty(name='Uniform spacing',default=0,min=0,soft_max=10,subtype='DISTANCE',update=touch,description='Uniform radial root spacing in local units. Moves roots, not the source mesh; no Apply Transform needed')
    manage_source: BoolProperty(name='Organize & hide source',default=False,options=set(),update=manage_source_update,description='On: the source moves into a hidden Studio Fields Sources collection. Off: it goes back to its own collections and is shown again. Toggle any time')
    wire_placeholder: BoolProperty(default=False,options={'HIDDEN'})

    dyna_mode: EnumProperty(name='Mode',items=[('SIMPLE','Simple','Generate procedural strands'),('SPLINE','Source Curve','Resample an existing Blender Curve'),('TURTLE','Turtle','Bounded, non-executable drawing grammar')],default='SIMPLE',options=set(),update=refresh_cloner)
    dyna_source: PointerProperty(name='Source Curve',type=bpy.types.Object,poll=curve_source_poll,update=refresh_cloner)
    dyna_seed: PointerProperty(type=bpy.types.Object,options={'HIDDEN'})
    dyna_segments: IntProperty(name='Strands',default=12,min=1,max=256,update=touch)
    dyna_steps: IntProperty(name='Points per strand',default=64,min=2,max=512,update=touch)
    dyna_safe_steps: IntProperty(get=lambda self:min(self.dyna_steps,max(2,100000//self.dyna_segments)))
    dyna_length: FloatProperty(name='Length',default=4,min=.001,max=10000,update=touch)
    dyna_bend: FloatProperty(name='Bend',default=1.1,subtype='ANGLE',soft_min=-6.283,soft_max=6.283,update=touch)
    dyna_curl: FloatProperty(name='Curl',default=0,subtype='ANGLE',soft_min=-12.56,soft_max=12.56,update=touch)
    dyna_twist: FloatProperty(name='Twist',default=0,subtype='ANGLE',soft_min=-12.56,soft_max=12.56,update=touch)
    dyna_spread: FloatVectorProperty(name='Spread XYZ',default=(0,0,6.283185307),subtype='EULER',update=touch)
    dyna_rotation: FloatVectorProperty(name='Base rotation',default=(0,0,0),subtype='EULER',update=touch)
    dyna_root_step: FloatVectorProperty(name='Root spacing',default=(0,0,0),subtype='TRANSLATION',update=touch)
    dyna_blend: FloatProperty(name='Shape blend A → B',default=0,min=0,max=1,update=touch)
    dyna_length_b: FloatProperty(name='Length B',default=5,min=.001,max=10000,update=touch)
    dyna_bend_b: FloatProperty(name='Bend B',default=2.5,subtype='ANGLE',update=touch)
    dyna_curl_b: FloatProperty(name='Curl B',default=0,subtype='ANGLE',update=touch)
    dyna_twist_b: FloatProperty(name='Twist B',default=0,subtype='ANGLE',update=touch)
    dyna_start: FloatProperty(name='Start',default=0,soft_min=0,soft_max=1,min=-10,max=10,update=touch)
    dyna_end: FloatProperty(name='End / growth',default=1,soft_min=0,soft_max=1,min=-10,max=10,update=touch)
    dyna_offset: FloatProperty(name='Growth offset',default=0,soft_min=-1,soft_max=1,min=-10,max=10,update=touch)
    dyna_separate: BoolProperty(name='Grow strands together',default=True,update=touch)
    dyna_restrict: BoolProperty(name='Restrict to 0–1',default=True,update=touch)
    dyna_width: FloatProperty(name='Width / radius',default=.08,min=0,max=100,update=touch)
    dyna_sides: IntProperty(name='Tube sides',default=8,min=3,max=64,update=touch)
    dyna_roll: FloatProperty(name='Profile roll',default=0,subtype='ANGLE',update=touch)
    dyna_output: EnumProperty(name='Output',items=[('CURVE','Curve','Center lines'),('RAILS','Rails','Two width rails'),('BOTH','Curve + Rails','Center line and width rails'),('TUBE','Tube','Swept circular profile'),('RIBBON','Ribbon','Swept flat profile'),('WRAP','Mesh Wrap','Deform one mesh copy along each curve')],default='TUBE',options=set(),update=refresh_cloner)
    dyna_material: PointerProperty(name='Material',type=bpy.types.Material,update=refresh_cloner)
    dyna_mesh: PointerProperty(name='Mesh to wrap',type=bpy.types.Object,poll=mesh_source_poll,update=refresh_cloner)
    dyna_wrap_axis: EnumProperty(name='Mesh long axis',items=[('POS_X','+X','',0),('NEG_X','−X','',1),('POS_Y','+Y','',2),('NEG_Y','−Y','',3),('POS_Z','+Z','',4),('NEG_Z','−Z','',5)],default='POS_Z',options=set(),update=touch)
    dyna_wrap_axis_code: FloatProperty(get=lambda self:float(['POS_X','NEG_X','POS_Y','NEG_Y','POS_Z','NEG_Z'].index(self.dyna_wrap_axis)))
    dyna_fit: BoolProperty(name='Stretch to fit',default=True,update=touch,description='Off: preserve source longitudinal scale and extend along curve end tangents')
    dyna_wrap_offset: FloatProperty(name='Mesh offset',default=0,min=-10,max=10,update=touch)
    dyna_wind: FloatVectorProperty(name='Wind offset',default=(0,0,0),subtype='TRANSLATION',update=touch)
    dyna_noise: FloatProperty(name='Turbulence amount',default=0,min=0,max=100,update=touch)
    dyna_noise_scale: FloatProperty(name='Noise scale',default=1,min=.001,max=100,update=touch)
    dyna_speed: FloatProperty(name='Noise speed',default=1,min=-100,max=100,update=touch)
    dyna_phase: FloatProperty(name='Phase / seed',default=0,update=touch)
    dyna_root_pin: FloatProperty(name='Root pin falloff',default=2,min=0,max=8,update=touch)
    dyna_axiom: StringProperty(name='Program / axiom',default='F',update=refresh_cloner)
    dyna_rules: StringProperty(name='Rules',default='F=F[+F]F[-F]F',update=refresh_cloner)
    dyna_iterations: IntProperty(name='Iterations',default=2,min=0,max=6,options=set(),update=refresh_cloner)
    dyna_turtle_step: FloatProperty(name='Forward step',default=.4,min=.001,max=100,options=set(),update=refresh_cloner)
    dyna_turtle_angle: FloatProperty(name='Turn angle',default=.48869219,subtype='ANGLE',options=set(),update=refresh_cloner)
    ui_dyna_distribution: BoolProperty(name='Distribution',default=False,options=set())
    ui_dyna_profile: BoolProperty(name='Width profile',default=False,options=set())
    ui_dyna_blend: BoolProperty(name='Shape B',default=False,options=set())
    ui_dyna_growth: BoolProperty(name='Growth',default=False,options=set())
    ui_dyna_output: BoolProperty(name='Output & width',default=True,options=set())
    ui_dyna_motion: BoolProperty(name='Motion & Fields',default=False,options=set())

    controller_gates: CollectionProperty(type=SF_ControllerGate)
    display_alive: BoolProperty(get=lambda self:bool(self.id_data.original.users_scene))
    kind: EnumProperty(items=[('NONE', 'None', ''), ('FIELD', 'Field', ''), ('CLONER', 'Cloner', ''), ('BEND', 'Bend', ''), ('TWIST','Twist',''),('DYNACURVE','DynaCurve',''),('CONFORM','Conform to Shape',''),('EFFECTOR','Effector','Plain, Random, Step, Target or Formula effector'),('POSEMORPH','Pose Morph','Shape keys driven by Fields'),('BULGE','Bulge','Expand or pinch the middle'),('TAPER','Taper','Narrow or flare along an axis'),('SHEAR','Shear','Slide cross-sections along an axis'),('WEIGHTMAP','Weight Map','Store a field stack on meshes as a named attribute'),('EMITTER','Particle Emitter','Field-driven particles'),('DISSOLVE','Dissolve','One-slider dissolve with edge, material and particles'),('PMODIFIER','Particle Modifier','Gravity, Turbulence, Collide... used by particle emitters')], options=set())
    shape: EnumProperty(name='Shape', items=[('BOX','Box','Finite box',0),('SPHERE','Sphere','Radial falloff',1),
        ('LINEAR','Linear','Full at local X=-1, zero at X=+1',2),
        ('NOISE','Noise','Unbounded smooth 4D noise in field-local coordinates',3),
        ('PLANE','Plane','Symmetric slab around local X=0; infinite in Y/Z',4),
        ('RANDOM','Random','Deterministic spatial random values; seed controls variation',5),
        ('ATTRIBUTE','Attribute','Read a named float attribute, such as a Weight Map, from the geometry being processed',6)],
        options=set(),update=refresh_shape)
    attribute_name: StringProperty(name='Attribute',default='sf_weight',update=refresh_cloner,
        description='Named float attribute to read. Weight Maps write one; vertex groups work too')
    map_name: StringProperty(name='Attribute name',default='sf_weight',update=refresh_cloner,
        description='Named float attribute written on each attached mesh. Read it with an Attribute field or a shader Attribute node')
    map_mode: EnumProperty(name='Combine',items=[('REPLACE','Replace','Overwrite any existing attribute of this name'),
        ('MAX','Maximum','Keep the larger of this map and an existing one'),('ADD','Add','Add to an existing map'),
        ('MULTIPLY','Multiply','Multiply an existing map')],default='REPLACE',options=set(),update=refresh_cloner)
    # ---- Force: any Field can push things --------------------------------------------
    force_type: EnumProperty(name='Force',items=[('NONE','None','Mask only; does not push anything',0),
        ('WIND','Wind','Push along the field\'s local Z axis',1),('PUSH','Push','Push away from the field centre',2),
        ('ATTRACT','Attract','Pull toward the field centre',3),('VORTEX','Vortex','Swirl around the field\'s local Z axis',4),
        ('TURBULENCE','Turbulence','Random swirling motion',5),('DRAG','Drag','Slow things down',6)],
        default='NONE',options=set(),update=refresh_cloner,
        description='Turn this Field into a force for Studio Fields particles and clone dynamics. Its shape and falloff decide where it acts')
    force_strength: FloatProperty(name='Strength',default=2.0,soft_min=-20,soft_max=20,update=touch)
    force_noise_type: EnumProperty(name='Noise',items=NOISE_TYPES,default='SIMPLEX',options=set(),update=refresh_cloner,description='How the turbulence pattern is shaped')
    force_noise_scale: FloatProperty(name='Noise size',default=1.0,min=0.01,soft_max=10,update=touch)
    force_native_strength: FloatProperty(name='Physics strength',default=300.0,soft_min=-5000,soft_max=5000,update=force_strength_update,
        description='Strength for Blender cloth, soft and rigid bodies. Cloth usually needs a few hundred or more')
    force_native: BoolProperty(name='Affect Blender physics',default=False,update=refresh_cloner,
        description='Also act on Blender cloth, soft bodies, rigid bodies and legacy particles. Native physics only supports the field\'s distance falloff')
    # ---- Particle Emitter ----------------------------------------------------------------
    emit_source: PointerProperty(name='Emit from',type=bpy.types.Object,poll=alive_poll,update=refresh_cloner,
        description='Mesh, cloner or curve whose surface emits particles. Its modifiers, Weight Maps and Dissolves are included')
    emit_mode: EnumProperty(name='From',items=[('SURFACE','Surface','Random points on faces'),('POINTS','Points','Vertices, curve points or clones'),('VOLUME','Inside','Random points inside a closed mesh'),('EACH_VERT','Each Vertex','Exactly one particle on every vertex per emission'),('EACH_FACE','Each Face','Exactly one particle at every face centre per emission')],default='SURFACE',options=set(),update=refresh_cloner)
    emit_map: StringProperty(name='Birth map',default='',update=refresh_cloner,
        description='Optional named attribute on the source (Weight Map or Dissolve edge). Particles are only born where it is above 0')
    emit_rate: FloatProperty(name='Rate',default=200,min=0,soft_max=5000,update=touch,description='Particles per second, spread over wherever the birth mask is active')
    emit_start: IntProperty(name='Start',default=1,update=touch)
    emit_end: IntProperty(name='End',default=250,update=touch)
    emit_speed: FloatProperty(name='Speed',default=0.3,soft_min=-10,soft_max=10,update=touch,description='Initial speed along the surface normal (m/s)')
    emit_speed_random: FloatProperty(name='Random speed',default=0.1,min=0,soft_max=10,update=touch)
    emit_inherit: FloatProperty(name='Inherit Motion',default=0.0,soft_min=0.0,soft_max=100.0,subtype='PERCENTAGE',update=touch,description='New particles carry this share of the velocity of the emitter')
    emit_smooth: BoolProperty(name='Smooth Births',default=True,update=refresh_cloner,description='Spread births over the frame along the path of the emitter, so a moving emitter leaves an even trail instead of pulses')
    emit_life: FloatProperty(name='Lifetime',default=2.0,min=0.01,soft_max=20,update=touch,description='Seconds')
    emit_life_random: FloatProperty(name='Life variation',default=0.3,min=0,max=1,update=touch)
    emit_size: FloatProperty(name='Size',default=0.03,min=0,soft_max=1,update=touch)
    emit_size_random: FloatProperty(name='Size variation',default=0.5,min=0,max=1,update=touch)
    emit_gravity: FloatProperty(name='Gravity',default=0.0,soft_min=-20,soft_max=20,update=touch,description='Up (+) or down (−) acceleration in m/s². Positive floats like bubbles')
    emit_turbulence: FloatProperty(name='Turbulence',default=0.0,min=0,soft_max=10,update=touch)
    emit_turbulence_scale: FloatProperty(name='Turbulence size',default=1.0,min=0.01,soft_max=10,update=touch)
    emit_drag: FloatProperty(name='Drag',default=0.2,min=0,soft_max=10,update=touch)
    emit_max: IntProperty(name='Max particles',default=20000,min=1,max=2000000,update=touch)
    emit_collection: PointerProperty(name='Collection',type=bpy.types.Collection,update=refresh_cloner,description='Each particle shows a random object from this collection (confetti, debris variants)')
    emit_group_b: FloatProperty(name='Group B',default=0.0,min=0.0,max=1.0,subtype='FACTOR',update=touch,description='Share of particles in group B (the rest are A). Modifiers can act on one group only')
    emit_streak: FloatProperty(name='Stretch',default=0.05,min=0.0,soft_max=0.5,update=touch,description='Seconds of motion each streak covers: faster particles make longer streaks')
    emit_blob: FloatProperty(name='Blob Size',default=1.5,min=0.1,soft_max=5.0,update=touch,description='Radius of each blob, times the particle size')
    emit_blob_voxel: FloatProperty(name='Detail',default=0.03,min=0.002,soft_max=0.2,subtype='DISTANCE',update=touch,description='Voxel size of the blobby mesh: smaller is finer and slower')
    emit_seed: IntProperty(name='Seed',default=0,update=touch)
    emit_instance: PointerProperty(name='Particle object',type=bpy.types.Object,poll=alive_poll,update=refresh_cloner,description='Object or cloner used for each particle. Empty: built-in sphere')
    emit_shape: EnumProperty(name='Built-in shape',items=[('SPHERE','Sphere',''),('CUBE','Cube',''),('POINT','Points','Fastest; renders as points'),('STREAK','Streaks','Stretched along the motion: longer when faster'),('BLOB','Blobby','Particles melt into one smooth mesh, for goo and liquid')],default='SPHERE',options=set(),update=refresh_cloner)
    emit_grow: FloatProperty(name='Pop in',default=0.15,min=0,soft_max=2,update=touch,description='Seconds to grow from nothing at birth (0 = instant)')
    emit_shrink: FloatProperty(name='Shrink out',default=0.25,min=0,max=1,update=touch,description='Fraction of the lifetime spent shrinking away before dying')
    emit_forces: BoolProperty(name='Scene forces',default=True,update=refresh_cloner,description='Every Field with a Force pushes these particles')
    emit_clear_frame: IntProperty(name='Clear out at frame',default=0,min=0,update=touch,description='From this frame, particles accelerate upward and leave the shot (0 = off)')
    emit_clear_strength: FloatProperty(name='Clear strength',default=20,min=0,soft_max=200,update=touch)
    emit_preset: StringProperty(options={'HIDDEN'})
    emit_from: EnumProperty(name='Emit from',items=[('OBJECT','Object','An object\'s surface or points','OBJECT_DATA',0),('POINT','Point','The emitter\'s centre','EMPTY_AXIS',1),('DISC','Disc','A disc or ring','MESH_CIRCLE',2),('SPHERE','Sphere','A sphere\'s surface or volume','MESH_UVSPHERE',3),('BOX','Box','A box volume','MESH_CUBE',4),('RECT','Rectangle','A flat rectangle','MESH_PLANE',5),('GRID','Grid','Points on a regular grid or hex grid','MESH_GRID',6)],default='OBJECT',options=set(),update=refresh_cloner)
    emit_radius: FloatProperty(name='Radius',default=0.5,min=0.0,soft_max=10,subtype='DISTANCE',update=touch)
    emit_inner: FloatProperty(name='Hole',default=0.0,min=0.0,max=1.0,update=touch,description='Inner radius as a share of the radius: makes a ring or a shell')
    emit_box: FloatVectorProperty(name='Size',default=(1.0,1.0,1.0),size=3,min=0.0,subtype='XYZ',update=touch)
    emit_volume: BoolProperty(name='Volume',default=False,update=touch)
    emit_count_mode: EnumProperty(name='Count',items=[('RATE','Rate','Particles per second'),('TOTAL','Total','A set number spread over the frame range'),('BURST','Burst','All at once on one frame'),('PULSE','Pulse','A burst every few frames')],default='RATE',options=set(),update=refresh_cloner)
    emit_pulse: IntProperty(name='Every',default=12,min=1,soft_max=240,update=touch,description='Frames between pulses')
    emit_grid: bpy.props.IntVectorProperty(name='Grid',default=(8,8,1),size=3,min=1,soft_max=100,update=refresh_cloner,description='Points along X, Y and Z, spread over the Size')
    emit_grid_hex: BoolProperty(name='Hex',default=False,update=refresh_cloner,description='Shift every other row by half a step: a hexagonal layout')
    emit_total: IntProperty(name='Total',default=1000,min=0,soft_max=1000000,update=touch)
    emit_direction: EnumProperty(name='Direction',items=[('NORMAL','Normal','Along the surface normal (shapes: their natural direction)'),('AXIS','Axis','One direction for every particle'),('OUTWARD','Outward','Away from the emitter\'s centre'),('RANDOM','Random','Any direction')],default='NORMAL',options=set(),update=refresh_cloner)
    emit_axis: FloatVectorProperty(name='Axis',default=(0.0,0.0,1.0),size=3,subtype='XYZ',update=touch)
    emit_spread: FloatProperty(name='Spread',default=0.0,min=0.0,max=3.14159265,subtype='ANGLE',update=touch,description='Cone angle around the direction. 180° = every direction')
    emit_local: BoolProperty(name='Move with emitter',default=False,update=refresh_cloner,description='Off: particles stay where they were born when the emitter moves (world space). On: the whole cloud travels with the emitter')
    emit_color_mode: EnumProperty(name='Color',items=[('MATERIAL','Material','Use the particle material'),('SINGLE','Single','One colour'),('INHERIT','Inherit','Take the colour from the source surface: a colour attribute or an image')],default='MATERIAL',options=set(),update=refresh_cloner)
    emit_color: FloatVectorProperty(name='Color',default=(1.0,1.0,1.0,1.0),size=4,min=0.0,max=1.0,subtype='COLOR',update=touch)
    emit_color_attr: StringProperty(name='Color attribute',default='',update=refresh_cloner,description='Empty: "Color"')
    emit_color_image: PointerProperty(name='Image',type=bpy.types.Image,update=refresh_cloner)
    emit_uv: StringProperty(name='UV map',default='UVMap',update=refresh_cloner)
    emit_glow: FloatProperty(name='Glow',default=0.0,min=0.0,soft_max=50,update=touch,description='Emission strength of the particle colour')
    emit_viewport: FloatProperty(name='Viewport display',default=100.0,min=0.0,max=100.0,subtype='PERCENTAGE',update=touch,description='Share of particles drawn in the viewport. Renders always show all of them')
    emit_opacity: FloatProperty(name='Opacity',default=1.0,min=0.0,max=1.0,update=refresh_cloner,description='See-through particles: low values read as dust, mist or smoke')
    emit_trail: BoolProperty(name='Trails',default=False,update=refresh_cloner,description='Draw a curve behind every particle')
    emit_trail_length: IntProperty(name='Trail Length',default=12,min=2,soft_max=100,update=refresh_cloner,description='Frames of history each trail keeps')
    emit_trail_width: FloatProperty(name='Trail Width',default=0.01,min=0.0,soft_max=0.2,subtype='DISTANCE',update=touch,description='Radius at the head of the trail')
    emit_trail_taper: FloatProperty(name='Taper',default=1.0,min=0.0,max=1.0,update=touch,description='How much thinner the tail end is: 1 = comes to a point')
    emit_trail_fade: FloatProperty(name='Fade',default=1.0,min=0.0,max=1.0,update=touch,description='How see-through the tail end is (uses the particle material alpha)')
    emit_trail_mesh: BoolProperty(name='Tubes',default=True,update=refresh_cloner,description='On: round tubes that render anywhere. Off: bare curves (hair, line art, your own Curve to Mesh)')
    emit_trail_only: BoolProperty(name='Trails Only',default=False,update=refresh_cloner,description='Hide the particles themselves and keep just their trails')
    emit_fade: FloatProperty(name='Fade out',default=0.0,min=0.0,max=1.0,update=refresh_cloner,description='Share of each particle\'s life spent fading to invisible')
    emit_cam_kill: BoolProperty(name='Kill Outside Camera',default=False,update=refresh_cloner,description='Remove particles that leave the camera view: saves memory and render time')
    emit_cam_object: PointerProperty(type=bpy.types.Object,name='Camera',poll=lambda self,o:o.type=='CAMERA',update=refresh_cloner,description='Camera to test against. Empty: the scene camera')
    emit_cam_margin: FloatProperty(name='Margin',default=0.1,min=0.0,soft_max=1.0,update=touch,description='Extra room around the frame, as a share of its size, so particles just off screen survive')
    emit_cam_grace: FloatProperty(name='Grace',default=0.0,min=0.0,soft_max=5.0,update=touch,description='Seconds after birth before a particle can be killed, so ones born off screen can fly in')
    emit_mass: FloatProperty(name='Weight',default=1.0,min=0.01,soft_max=10.0,update=touch,description='How heavy particles are: heavier ones are pushed less by wind, turbulence, drag, vortex, attract and force fields. Gravity pulls everything the same')
    emit_mass_random: FloatProperty(name='Weight Random',default=0.0,min=0.0,max=1.0,update=touch,description='Vary the weight per particle: 1 = from almost nothing to twice the weight')
    emit_rot_random: FloatProperty(name='Random rotation',default=1.0,min=0.0,max=1.0,update=touch)
    # ---- Dissolve -------------------------------------------------------------------------
    dis_progress: FloatProperty(name='Progress',default=0.0,min=0.0,max=1.0,update=touch,description='0 = intact, 1 = fully dissolved. Animate this')
    dis_axis: EnumProperty(name='Direction',items=[('POS_Z','Up','Bottom to top',0),('NEG_Z','Down','Top to bottom',1),('POS_X','+X','',2),('NEG_X','−X','',3),('POS_Y','+Y','',4),('NEG_Y','−Y','',5),('FIELDS','Fields','Use the Fields tab to shape the sweep',6)],default='POS_Z',options=set(),update=refresh_cloner)
    dis_softness: FloatProperty(name='Softness',default=0.25,min=0.01,max=1.0,update=touch,description='Width of the transition, as a fraction of the object size')
    dis_noise: FloatProperty(name='Edge noise',default=0.15,min=0.0,max=1.0,update=touch)
    dis_noise_scale: FloatProperty(name='Noise size',default=3.0,min=0.01,soft_max=20,update=touch)
    dis_edge: FloatProperty(name='Edge width',default=0.12,min=0.01,max=1.0,update=touch,description='Width of the active edge that glows and emits')
    dis_trail: FloatProperty(name='Trail',default=0.3,min=0.01,max=1.0,update=touch,description='How long the edge keeps fizzing after it passes')
    dis_delay: FloatProperty(name='Hide delay',default=0.15,min=0.0,max=0.45,update=touch,description='How far behind the edge the surface disappears. Higher hides the cut inside the particles')
    dis_mode: EnumProperty(name='Becomes',items=[('VANISH','Vanish','Fade to nothing'),('MATERIAL','Material','Turn into another material'),('NONE','Maps only','Only write maps; leave materials alone')],default='VANISH',options=set(),update=refresh_cloner)
    dis_material: PointerProperty(name='Material',type=bpy.types.Material,update=refresh_cloner)
    dis_glow: BoolProperty(name='Glowing edge',default=True,update=refresh_cloner)
    dis_glow_color: FloatVectorProperty(name='Glow colour',subtype='COLOR',size=4,min=0,max=1,default=(1.0,0.45,0.08,1.0),update=refresh_cloner)
    dis_glow_strength: FloatProperty(name='Glow strength',default=6.0,min=0,soft_max=50,update=touch)
    dis_prefix: StringProperty(name='Map prefix',default='dissolve',update=refresh_cloner)
    dis_duration: IntProperty(name='Frames',default=80,min=1,options=set())
    # ---- Cloner dynamics -------------------------------------------------------------------
    sim_native: EnumProperty(name='Body simulation',items=[('NONE','None',''),('CLOTH','Cloth',''),('SOFT_BODY','Soft Body','')],default='NONE',options=set())
    sb_stiffness: FloatProperty(name='Stiffness',default=120,min=1,soft_max=1000,update=touch,description='How firmly each part springs back. Lower = wobblier')
    sb_inflate: FloatProperty(name='Inflate',default=1.0,min=0.2,soft_max=2.0,max=4.0,update=refresh_cloner,description='Puff the clones up (above 1) or let the air out (below 1). They grow or shrink smoothly while simulating')
    sb_shape: FloatProperty(name='Firmness',default=0.12,min=0.01,max=1.0,update=touch,description='How strongly each clone pulls back into its own shape. Low = squishy jelly, high = firm rubber')
    sb_drag: FloatProperty(name='Air Drag',default=0.3,min=0,soft_max=5,update=touch,description='Slows movement through the air')
    sb_friction: FloatProperty(name='Floor Friction',default=0.6,min=0,max=1,update=touch)
    sb_use_floor: BoolProperty(name='Floor',default=True,update=refresh_cloner)
    sb_floor: FloatProperty(name='Floor Height',default=-2.0,subtype='DISTANCE',update=touch,description='World height of the ground the clones land on')
    sb_collide: BoolProperty(name='Clones Collide',default=True,update=refresh_cloner,description='Clones squash against each other instead of passing through')
    sb_substeps: IntProperty(name='Accuracy',default=4,min=1,max=16,update=refresh_cloner)
    sb_gravity: FloatProperty(name='Gravity',default=1.0,min=0,soft_max=5,update=touch,description='How much the soft parts sag and jiggle under their own weight')
    sb_damping: FloatProperty(name='Damping',default=5,min=0,soft_max=50,update=touch,description='How fast the wobble settles')
    sim_tabs: StringProperty(options={'HIDDEN'})
    sim_mute: BoolProperty(name='Mute simulation',default=False,update=refresh_cloner,description='Turn the simulation off without losing its settings or Fields')
    ui_sim: EnumProperty(name='Simulation',items=[('DYNAMICS','Dynamics',''),('SOFT_BODY','Soft Body',''),('CLOTH','Cloth',''),('POP','Pop Growth',''),('FORCES','Forces','')],default='DYNAMICS',options=set(),update=redraw_ui)
    dyn_enabled: BoolProperty(name='Dynamics',default=False,update=refresh_cloner,description='Simulate clones: springs to their layout spots, collisions, pop-in when the count grows, and Force fields')
    dyn_follow: FloatProperty(name='Follow position',default=18,min=0,soft_max=400,update=touch,description='Spring pulling each clone back to its spot')
    dyn_follow_rot: FloatProperty(name='Follow rotation',default=3,min=0,soft_max=400,update=touch)
    dyn_damping: FloatProperty(name='Damping',default=7,min=0,soft_max=50,update=touch,description='Lower = more wobble')
    dyn_radius: FloatProperty(name='Collision size',default=0.0,min=0,soft_max=5,subtype='DISTANCE',update=touch,description='Clone radius for collisions. 0 = automatic from the clone size')
    dyn_push: FloatProperty(name='Collision push',default=900,min=0,soft_max=4000,update=touch)
    dyn_pop: FloatProperty(name='Pop in',default=0.25,min=0,soft_max=3,update=touch,description='Seconds a new clone takes to grow in, with overshoot')
    dyn_overshoot: FloatProperty(name='Overshoot',default=0.15,min=0,max=1.5,update=touch)
    dyn_solid: FloatProperty(name='Solidity',default=1.0,min=0,max=1,update=touch,description='How strongly clones refuse to pass through each other. 1 = solid, no clipping')
    dyn_bounce: FloatProperty(name='Bounce',default=0.5,min=0,max=1,update=touch,description='How much of a collision turns into motion. Higher = clones knock each other around more')
    dyn_jumble: FloatProperty(name='Jumble',default=1.0,min=0,max=5,soft_max=3,update=touch,description='How randomly clones settle: each rests slightly off its spot at its own tilt. 0 = neat grid, 1 = loose pile, above 1 = messier still')
    dyn_spin: FloatProperty(name='Spin',default=1.0,min=0,soft_max=3,update=touch,description='How much clones tumble when they are pushed, rub past each other or pop in. 0 = no rotation')
    dyn_burst: FloatProperty(name='Burst',default=0.2,min=0,max=1,update=touch,description='New clones start this far inside the cluster and burst out, bumping their neighbours')
    dyn_glide: FloatProperty(name='Glide',default=6.0,min=0,soft_max=30,update=touch,description='How quickly the whole cluster drifts to its new centre when the layout changes. 0 = jump instantly')
    dyn_substeps: IntProperty(name='Substeps',default=8,min=1,max=32,update=refresh_cloner)
    dyn_forces: BoolProperty(name='Scene forces',default=True,update=refresh_cloner)
    map_preview: BoolProperty(name='Viewport preview',default=False,update=refresh_cloner,
        description='Colour attached meshes by the map in the viewport only. Use Material Preview or Rendered shading')
    softness: FloatProperty(name='Softness', default=0.65, min=0.001, max=1.0, update=touch)
    falloff: EnumProperty(name='Falloff',items=[('SMOOTH','Smooth','Ease in and out (smoothstep). The original Studio Fields falloff',0),('LINEAR','Linear','Straight ramp',1),('EASE_IN','Ease In','Starts gently at the outer edge, strongest change near full',2),('EASE_OUT','Ease Out','Rises quickly from the outer edge, then settles',3),('EXPO','Exponential','Stays low for most of the ramp, then rises sharply',4)],default='SMOOTH',options=set(),update=refresh_shape,description='Shape of the transition from 0 to full')
    use_ramp_length: BoolProperty(name='Ramp Length',default=False,update=refresh_shape,description='Linear Field: set the ramp in scene units instead of Softness. The zero edge stays at the Field\'s +X face')
    ramp_length: FloatProperty(name='Length',default=1.0,min=0.001,subtype='DISTANCE',update=touch,description='Distance from the zero edge (the +X face) to where the Field reaches full strength')
    clone_seed: IntProperty(name='Random Seed',default=0,min=0,update=touch,description='Seed of the per-clone sf_random attribute that materials can read')
    time_cache: PointerProperty(type=bpy.types.Collection,options={'HIDDEN'})
    time_cache_start: IntProperty(name='Cache start',default=1,options={'HIDDEN'})
    time_loop: BoolProperty(name='Loop',default=False,update=refresh_cloner,description='Clones that run past the end of the cached animation start again from the beginning. Off: they hold the first and last frame')
    strength: FloatProperty(name='Strength', default=1.0, min=0.0, max=1.0, update=touch)
    invert: BoolProperty(name='Invert', default=False, update=touch)
    noise_scale: FloatProperty(name='Noise scale', default=2.0, min=0.001, max=100.0, update=touch)
    random_seed: FloatProperty(name='Seed', default=0.0, update=touch)
    noise_phase: FloatProperty(name='Noise phase', default=0.0, update=touch)
    count_x: IntProperty(name='Columns', default=12, min=1, max=200, update=touch)
    count_y: IntProperty(name='Rows', default=8, min=1, max=200, update=touch)
    spacing: FloatProperty(name='Spacing', default=1.0, min=0.001, update=touch)
    clone_mode: EnumProperty(name='Layout',items=[('GRID','Grid','Rectangular / 3D lattice',0),('LINEAR','Linear','Step vector along a line',1),('RADIAL','Radial','Circle or arc',2),('HONEYCOMB','Honeycomb','Staggered hexagonal lattice',3),('CURVE','Curve','Along a curve object',4),('FRACTURE','Fracture','Every separate piece of the source mesh becomes a clone',5)],default='GRID',update=touch,options=set())
    clone_mode_code: FloatProperty(get=lambda self:float({'GRID':0,'LINEAR':1,'RADIAL':2,'HONEYCOMB':3,'CURVE':4,'FRACTURE':5}[self.clone_mode]))
    count_z: IntProperty(name='Layers',default=1,min=1,max=200,update=touch)
    grid_step: FloatVectorProperty(name='Spacing XYZ',default=(1,1,1),min=0.001,subtype='XYZ',update=touch)
    clone_count: IntProperty(name='Count',default=12,min=1,max=10000,update=touch)
    clone_total: IntProperty(get=lambda self:min(100000,self.count_x*self.count_y*self.count_z) if self.clone_mode in {'GRID','HONEYCOMB'} else self.clone_count)
    # ---- Fracture: Voronoi Break (fracture.py). Cell settings re-cut on the timer; no drivers.
    frac_break: BoolProperty(name='Break',default=True,update=refresh_cloner,description='On: Studio Fields breaks the Source into Voronoi pieces (the Source stays intact). Off: the Source is already broken; each separate part is a piece')
    frac_points: EnumProperty(name='Points',items=[('VOLUME','Inside','Random points inside the mesh',0),('VERTS','Vertices','The Source\'s own vertices',1),('CHILDREN','Children','Vertices of the Source\'s child objects (empties: their origin)',2),('PARTICLES','Particles','Particles of the Source\'s particle systems',3),('ANNOTATION','Annotation','Points of the scene\'s annotation strokes',4)],default='VOLUME',options=set(),update=refresh_cloner,description='Where the cells start. One piece grows around each point')
    frac_count: IntProperty(name='Pieces',default=24,min=1,max=5000,soft_max=500,update=refresh_cloner,description='How many pieces (for Vertices, Children, Particles and Annotation: the most points used)')
    frac_seed: IntProperty(name='Seed',default=0,min=0,update=refresh_cloner,description='A different random break')
    frac_noise: FloatProperty(name='Noise',default=0.0,min=0.0,max=1.0,subtype='FACTOR',update=refresh_cloner,description='Jitter the points, so pieces made from regular points look less even')
    frac_margin: FloatProperty(name='Gap',default=0.0,min=0.0,soft_max=0.2,subtype='DISTANCE',update=refresh_cloner,description='Space between neighbouring pieces')
    frac_scale: FloatVectorProperty(name='Cell Scale',default=(1.0,1.0,1.0),min=0.01,soft_max=4.0,size=3,subtype='XYZ',update=refresh_cloner,description='Stretch the cells: below 1 on an axis makes pieces long along it (wood, slate)')
    frac_recursion: IntProperty(name='Recursion',default=0,min=0,max=4,update=refresh_cloner,description='Break some pieces again, this many times')
    frac_rec_count: IntProperty(name='Pieces Each',default=4,min=2,max=100,update=refresh_cloner,description='How many smaller pieces each re-broken piece becomes')
    frac_rec_chance: FloatProperty(name='Amount',default=0.25,min=0.0,max=1.0,subtype='FACTOR',update=refresh_cloner,description='Share of the pieces broken again on each level')
    frac_rec_pick: EnumProperty(name='Which',items=[('RANDOM','Random','',0),('BIGGEST','Biggest','',1),('SMALLEST','Smallest','',2),('FIELD','Break Field','Where the Break Field is strongest',3),('CURSOR','Near Cursor','Closest to the 3D cursor',4)],default='BIGGEST',options=set(),update=refresh_cloner,description='Which pieces break again')
    frac_field: PointerProperty(name='Break Field',type=bpy.types.Object,poll=field_poll,update=refresh_cloner,description='More, smaller pieces where this Field is strong. Also scales Edge Damage, and can pick which pieces break again')
    frac_damage: FloatProperty(name='Edge Damage',default=0.0,min=0.0,max=1.0,subtype='FACTOR',update=refresh_cloner,description='Rough cracked faces and chipped edges. 0 = clean flat cuts')
    frac_damage_seed: IntProperty(name='Seed',default=0,min=0,update=refresh_cloner,description='A different damage pattern; the break itself stays the same')
    frac_inner_material: PointerProperty(name='Inside Material',type=bpy.types.Material,update=refresh_cloner,description='Material for the cut faces. Shaders can also read the sf_inner attribute (1 on cut faces)')
    frac_helper: PointerProperty(type=bpy.types.Object,options={'HIDDEN'})
    clone_centered: BoolProperty(name='Centre layout',default=True,update=touch)
    line_step: FloatVectorProperty(name='Step XYZ',default=(1,0,0),subtype='TRANSLATION',update=touch)
    radial_radius: FloatProperty(name='Radius',default=4.0,min=0.0,subtype='DISTANCE',update=touch)
    radial_start: FloatProperty(name='Start',default=0.0,subtype='ANGLE',update=touch)
    radial_sweep: FloatProperty(name='Sweep',default=6.283185307,subtype='ANGLE',update=touch)
    radial_endpoint: BoolProperty(name='Include end point',default=False,update=touch)
    radial_axis: EnumProperty(name='Plane normal',items=[(a,a,'') for a in 'XYZ'],default='Z',options=set(),update=touch)
    radial_axis_code: FloatProperty(get=lambda self:float('XYZ'.index(self.radial_axis)))
    radial_orient: BoolProperty(name='Face outward',default=False,update=touch)
    curve_object: PointerProperty(name='Curve',type=bpy.types.Object,poll=curve_poll,update=refresh_cloner,description='Curve the clones are placed along')
    curve_start: FloatProperty(name='Start',default=0.0,min=0.0,max=1.0,subtype='FACTOR',update=touch,description='Where along the curve the clones begin')
    curve_end: FloatProperty(name='End',default=1.0,min=0.0,max=1.0,subtype='FACTOR',update=touch,description='Where they end. Animate from 0 to 1 to grow them along the curve')
    curve_offset: FloatProperty(name='Offset',default=0.0,soft_min=-1.0,soft_max=1.0,update=touch,description='Slide every clone along the curve. Animate it to make them flow')
    curve_speed: FloatProperty(name='Speed',default=0.0,soft_min=-1.0,soft_max=1.0,update=touch,description='Keep sliding on its own: curve lengths per second. 0 = still')
    curve_loop: BoolProperty(name='Loop',default=True,update=touch,description='Clones that slide off the end come back at the start')
    curve_align: BoolProperty(name='Align to curve',default=True,update=touch,description='Each clone faces along the curve')
    curve_twist: BoolProperty(name='Follow curve twist',default=False,update=touch,description='Off: clones stay upright (world Z up) and turn smoothly. On: they roll with the curve\'s own twist and tilt')
    effector_type: EnumProperty(name='Effector',items=[('PLAIN','Plain','Move, rotate and scale clones'),('RANDOM','Random','Every clone gets its own random amount'),('STEP','Step','Each clone gets a little more than the one before'),('TARGET','Target','Clones aim at an object'),('FORMULA','Formula','A wave travels through the clones')],default='PLAIN',options=set(),update=effector_type_update)
    line_start: EnumProperty(name='Start from',items=[('START','Start','The first clone sits on the cloner\'s origin; the row grows along Step (e.g. bottom to top)',0),
        ('CENTER','Centre','Clones spread evenly on both sides of the origin',1),
        ('END','End','The last clone sits on the origin; the row grows against Step (e.g. top to bottom)',2),
        ('CUSTOM','Custom','Pick the anchor point along the row with the slider',3)],
        get=get_line_start,set=set_line_start,options=set(),
        description='Where the row is anchored. Matters when you animate Count: new clones appear at the far end instead of from the middle')
    line_mode_store: IntProperty(default=1,options={'HIDDEN'})
    radial_from: EnumProperty(name='Start from',items=[('START','Start','The first clone sits on the cloner\'s origin; the ring extends from there',0),
        ('CENTER','Centre','The ring is centred on the cloner\'s origin (the usual radial layout)',1),
        ('END','End','The last clone sits on the cloner\'s origin',2),
        ('CUSTOM','Custom','A point along the arc, picked with the slider, sits on the origin',3)],default='CENTER',options=set(),update=touch,
        description='Which point of the ring sits on the cloner\'s origin. The angles stay the same; the whole ring moves')
    radial_shift_on: FloatProperty(get=lambda self:0.0 if self.radial_from=='CENTER' else 1.0)
    curve_from: EnumProperty(name='Start from',items=[('SPREAD','Spread','Clones spread evenly from Start to End; changing Count re-spaces them',0),
        ('START','Start','Fixed Gap; the first clone sits at Start and new clones are added toward End',1),
        ('CENTER','Centre','Fixed Gap; the row is centred between Start and End and grows both ways',2),
        ('END','End','Fixed Gap; the last clone sits at End and new clones are added toward Start',3)],default='SPREAD',options=set(),update=touch)
    curve_from_code: FloatProperty(get=lambda self:float(['SPREAD','START','CENTER','END'].index(self.curve_from)))
    curve_anchor_value: FloatProperty(get=lambda self:{'START':0.0,'CENTER':0.5,'END':1.0}.get(self.curve_from,0.0))
    curve_gap: FloatProperty(name='Gap',default=0.05,min=0.0,soft_max=0.5,subtype='FACTOR',update=touch,description='Distance between clones, as a share of the curve length')
    radial_anchor: FloatProperty(name='Anchor',default=0.0,min=0.0,max=1.0,subtype='FACTOR',update=touch)
    radial_anchor_value: FloatProperty(get=lambda self:{'START':0.0,'CENTER':0.0,'END':1.0}.get(self.radial_from,self.radial_anchor))
    line_anchor: FloatProperty(name='Anchor',default=0.5,min=0.0,max=1.0,subtype='FACTOR',update=touch,description='0 = first clone on the origin, 0.5 = centred, 1 = last clone on the origin')
    line_anchor_value: FloatProperty(get=lambda self:(0.0 if not self.clone_centered else {0:0.0,1:0.5,2:1.0}.get(self.line_mode_store,self.line_anchor)))
    animate: BoolProperty(name='Auto Animation',default=False,update=touch,description='Clones move by themselves over time, no keyframes needed')
    anim_spin: FloatProperty(name='Spin',default=0.0,soft_min=0.0,soft_max=2.0,update=touch,description='Each clone tumbles on its own random axis, up to this many turns per second')
    anim_seed: IntProperty(name='Seed',default=0,min=0,update=touch)
    ui_layout: BoolProperty(name='Layout',default=True,options=set())
    ui_effects: BoolProperty(name='Effectors',default=True,options=set())
    ui_fields: BoolProperty(name='Fields',default=True,options=set())
    ui_transform: BoolProperty(name='Object transform',default=False,options=set())
    ui_display: BoolProperty(name='Display & maintenance',default=False,options=set())
    ui_targets: BoolProperty(name='Targets',default=False,options=set())
    cube_size: FloatProperty(name='Cube size', default=0.65, min=0.001, update=touch)
    source: PointerProperty(name='Source object', type=bpy.types.Object,
        poll=source_poll, update=refresh_cloner,
        description='Optional source geometry; leave empty to generate cubes')
    effects: CollectionProperty(type=SF_Effect)
    active_effect: IntProperty(default=0, update=touch)
    ui_mask_bar: BoolProperty(name='Field masks',default=False,options=set())
    conform_target: PointerProperty(name='Target Shape',type=bpy.types.Object,poll=conform_target_poll,update=refresh_cloner)
    conform_strength: FloatProperty(name='Strength',default=1,min=0,max=1,update=touch)
    conform_offset: FloatProperty(name='Surface offset',default=0,subtype='DISTANCE',update=touch)
    pose_keys: CollectionProperty(type=SF_PoseKey)
    pose_mode: EnumProperty(name='Mode',items=[('SEQUENCE','Sequence','Field 0 = basis, rising through each pose in order'),('MIX','Mix','Each pose blends in at its own weight, scaled by the Fields')],default='SEQUENCE',options=set(),update=refresh_cloner)
    pose_strength: FloatProperty(name='Strength',default=1.0,min=0.0,max=1.0,update=touch)
    pose_smooth: IntProperty(name='Smooth',default=0,min=0,soft_max=20,max=200,update=touch,description='Blur the Field across neighbouring vertices so the travelling edge looks soft')
    bend_boundary_box: BoolProperty(name='Boundary box',default=False,update=refresh_cloner,description='Display the fitted input bounds as a selectable wire box; Apply to change display topology')
    bend_follow: BoolProperty(name='Follow deformer',default=False,update=touch,description='Carry the mesh with the controller and scale its length from the captured rest pose')
    bend_rest_length: FloatProperty(default=4.0,min=0.001,options={'HIDDEN'})
    bend_rest_inverse: FloatVectorProperty(size=16,default=(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1),options={'HIDDEN'})
    deform_strength: FloatProperty(name='Strength',default=0.5,soft_min=-1,soft_max=1,min=-10,max=10,update=touch,description='Signed shape amount. Bulge +1 doubles the middle; Taper +1 closes the top; Shear +1 shifts the top by one cage length')
    deform_curvature: FloatProperty(name='Curvature',default=0,min=-1,max=1,update=touch,description='Change the longitudinal shape profile; zero gives straight-sided taper / shear')
    deform_fillet: BoolProperty(name='Fillet Profile',default=False,update=touch,description='Smooth profile transitions without adding or beveling geometry')
    bend_angle: FloatProperty(name='Bend amount', subtype='ANGLE', default=0.7853981634, soft_min=-6.283185307, soft_max=6.283185307, update=touch)
    bend_axis: EnumProperty(name='Axis', items=[(a,a,'Mesh-local longitudinal axis') for a in 'XYZ'],
        default='Z', options=set(), update=bend_axis_update)
    bend_reverse: BoolProperty(name='Reverse axis',default=False,options=set(),update=bend_axis_update)
    bend_auto: BoolProperty(name='Use cage orientation',default=False,options=set(),update=bend_axis_update)
    bend_alignment: EnumProperty(name='Alignment',items=[
        ('POS_X','+X','Fit along target local +X',0),('NEG_X','−X','Fit along target local −X',1),
        ('POS_Y','+Y','Fit along target local +Y',2),('NEG_Y','−Y','Fit along target local −Y',3),
        ('POS_Z','+Z','Fit along target local +Z',4),('NEG_Z','−Z','Fit along target local −Z',5),
        ('AUTO','Cage orientation','Fit bounds in your manually rotated cage frame',6)],
        get=get_alignment,set=set_alignment,options=set())
    bend_mode: EnumProperty(name='Mode',items=[
        ('LIMITED','Limited','Limit the active longitudinal region; continue end cross-sections outside',0),
        ('WITHIN_BOX','Within Box','Only points in the original cage move; hard boundary',1),
        ('UNLIMITED','Whole mesh','Extend this deformation beyond the cage; Field masks still apply',2)],
        get=get_bend_mode,set=set_bend_mode,update=touch,options=set())
    bend_mode_code: FloatProperty(get=lambda self:float(get_bend_mode(self)))
    bend_direction: FloatProperty(name='Direction',subtype='ANGLE',default=0.0,update=touch,
        description='Rotate the bend plane around the longitudinal axis, independently of bend amount')
    bend_keep_length: BoolProperty(name='Keep Length',default=True,update=touch,
        description='On: preserve neutral-axis arc length. Off: chord-preserving stretch, safely capped at 4×')
    bend_length: FloatProperty(name='Length', default=4.0, min=0.001, subtype='DISTANCE', update=touch)
    bend_roll: FloatProperty(name='Roll Tightness',default=0.0,min=0.0,max=0.95,update=touch,description='0 = a round bend. Higher = the curl tightens as it goes, so past a full turn it rolls up like a scroll instead of passing through itself')
    paper_preset: EnumProperty(name='Paper',items=[('NONE','None',''),('CURL','Curl',''),('CORNER','Curl Corner',''),('EDGE','Curl Edge',''),('PAGE','Page Turn','')],default='NONE',options=set())
    paper_edge: EnumProperty(name='Edge',items=[('LEFT','Left',''),('RIGHT','Right',''),('BOTTOM','Bottom',''),('TOP','Top','')],default='RIGHT',options=set(),update=paper_update)
    paper_corner: EnumProperty(name='Corner',items=[('TR','Top Right',''),('TL','Top Left',''),('BR','Bottom Right',''),('BL','Bottom Left','')],default='TR',options=set(),update=paper_update)
    deform_children: BoolProperty(name='Deform Children',default=True,update=touch,description='Like Cinema 4D: this deformer also bends the children of every object it is on. Parent a mesh under it (Ctrl+P or drop it onto that object in the Stack) to add it; unparent to remove it')
    paper_radius: FloatProperty(name='Curl Radius',default=0.2,min=0.001,soft_max=2.0,subtype='DISTANCE',update=touch,description='Radius of the roll. Amount rolls the sheet up from the edge at this radius; the rest of the sheet stays put')
    paper_flex: FloatProperty(name='Flex',default=0.5,min=0.0,max=1.0,subtype='FACTOR',update=touch,description='Page Turn: how much the page bends back while it turns. Flat again when it lands')
    paper_page: FloatProperty(default=1.0,min=0.001,options={'HIDDEN'},update=touch)
    paper_reach: FloatProperty(name='Reach',default=1.0,min=0.02,max=1.0,subtype='FACTOR',update=paper_update,description='How much of the sheet curls, from the chosen corner or edge')
    bend_width: FloatProperty(name='Cage width', default=1.0, min=0.001, update=touch)
    bend_depth: FloatProperty(name='Cage depth', default=1.0, min=0.001, update=touch)
    bend_limited: BoolProperty(name='Limited region', default=True, update=touch)
    show_handles: BoolProperty(name='Viewport handles',default=True,options=set())
    show_guides: BoolProperty(name='Falloff guides', default=True, update=touch)
    preview: BoolProperty(name='Influence preview', default=False, update=refresh_cloner,
        description='Colour clones by the selected effect influence; viewport only, use Material Preview')

    # ---- Field value preview (field_preview.py) ----
    vp_mode: EnumProperty(name='Value Preview',items=[('OFF','Off','No value preview'),('SLICE','Slice','Colour a plane through the Field by its value'),
        ('POINTS','Points','A block of dots, larger and brighter where the value is higher')],default='OFF',options=set(),update=redraw_ui,
        description='Show the value this Field gives, in the viewport only')
    vp_axis: EnumProperty(name='Slice Axis',items=[('X','X','Slice across the Field\'s local X'),('Y','Y','Slice across the Field\'s local Y'),('Z','Z','Slice across the Field\'s local Z')],
        default='Z',options=set(),update=redraw_ui)
    vp_position: FloatProperty(name='Position',default=0.0,min=-1.25,max=1.25,update=redraw_ui,description='Where the slice cuts along its axis. −1 and +1 are the Field\'s faces')
    vp_resolution: IntProperty(name='Resolution',default=128,min=16,max=256,update=redraw_ui,description='Samples along each side of the slice')
    vp_points: IntProperty(name='Points per Side',default=16,min=4,max=32,update=redraw_ui,description='Dots along each side of the block (up to 32 × 32 × 32)')

    # ---- particle panel (particles.py, pmod_presets.py) ----
    def _pui(name):
        def call(self,arg):  # poll(self,obj) and update(self,context): Blender wants exactly 2 arguments
            from . import particles
            return getattr(particles,name)(self,arg)
        return call
    # ui_ prefix: kept out of build signatures, so picking a row never rebuilds the simulation.
    ui_pmod_active: PointerProperty(type=bpy.types.Object,poll=_pui('pmod_poll'),options={'HIDDEN'},name='Selected Modifier')
    ui_pick_emitter: PointerProperty(type=bpy.types.Object,poll=_pui('pick_emitter_poll'),update=_pui('pick_emitter'),name='Add Emitter',
        description='Pick an emitter (eyedropper, or drag one in from the Outliner) to make it use this modifier')
    ui_pick_modifier: PointerProperty(type=bpy.types.Object,poll=_pui('pick_modifier_poll'),update=_pui('pick_modifier'),name='Use Modifier',
        description='Pick a particle modifier that is already in the scene (eyedropper, or drag one in from the Outliner). It is shared, not copied')

    # ---- viewport HUD and gizmos (hud.py, pgizmos.py) ----

    # ---- Stack (stack.py) ----

    needs_rebuild: BoolProperty(default=False,options={'HIDDEN'})
    axis_pending: BoolProperty(default=False,options={'HIDDEN'})
    group: PointerProperty(type=bpy.types.NodeTree)

CLASSES = (SF_ControllerGate, SF_FieldLink, SF_Effect, SF_PoseKey, SF_Settings)
# Newer parts, registered after everything else (each may define register/unregister).
# A name whose file does not exist is skipped.
EXTRA_MODULES = ('field_preview', 'hud', 'pgizmos', 'pmod_presets')

def _all_operator_classes():
    import importlib
    for name in ['bend','dissolve','posemorph','simulations','stack','ui','weightmap','panel','particles','shelf','dynamics','forces','conform','layers','materials']:
        try:mod=importlib.import_module(__name__+'.'+name)
        except Exception:continue
        for value in vars(mod).values():
            if isinstance(value,type) and issubclass(value,bpy.types.Operator) and value is not bpy.types.Operator:yield value

def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.sf = PointerProperty(type=SF_Settings)
    from . import api, timeoffset, multimaterial
    api.apply_descriptions(list(_all_operator_classes()))
    for cls in api.CLASSES+timeoffset.CLASSES+multimaterial.CLASSES:
        bpy.utils.register_class(cls)
    timeoffset.register()
    from . import icons
    icons.register()
    from . import updates
    updates.register()
    from . import migrations
    migrations.register()
    from . import bend
    bend.register()
    from . import ui
    ui.register()
    from . import guides
    guides.register()
    from . import shelf
    shelf.register()
    from . import handles
    handles.register()
    from . import weightmap
    weightmap.register()
    from . import particles
    particles.register()
    from . import dissolve
    dissolve.register()
    from . import forces
    forces.register()
    from . import dynamics
    dynamics.register()
    from . import simulations
    simulations.register()
    from . import panel
    panel.register()
    from . import stack
    stack.register()
    from . import posemorph
    posemorph.register()
    from . import shader_nodes
    shader_nodes.register()
    import importlib
    for name in EXTRA_MODULES:
        try:mod=importlib.import_module(__name__+'.'+name)
        except ModuleNotFoundError as exc:
            if exc.name!=__name__+'.'+name:raise
            continue
        if hasattr(mod,'register'):mod.register()

def unregister():
    import importlib
    for name in reversed(EXTRA_MODULES):
        try:mod=importlib.import_module(__name__+'.'+name)
        except ModuleNotFoundError:continue
        try:
            if hasattr(mod,'unregister'):mod.unregister()
        except Exception as exc:print('Studio Fields: unregister',name,exc)
    for name in ['shader_nodes','icons','posemorph','stack','panel','simulations','dynamics', 'forces', 'dissolve', 'particles', 'weightmap', 'migrations', 'shelf', 'handles', 'updates', 'guides', 'ui', 'bend']:
        # Keep going if one part fails so nothing stays half-registered.
        try:importlib.import_module(__name__+'.'+name).unregister()
        except Exception as exc:print('Studio Fields: unregister',name,exc)
    from . import api, timeoffset, multimaterial
    try:timeoffset.unregister()
    except Exception as exc:print('Studio Fields: unregister timeoffset',exc)
    for cls in reversed(api.CLASSES+timeoffset.CLASSES+multimaterial.CLASSES):
        try:bpy.utils.unregister_class(cls)
        except RuntimeError:pass
    del bpy.types.Object.sf
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
