# SPDX-License-Identifier: GPL-3.0-or-later
"""Forces: any Field can push. Its shape, softness, remap and strength are the falloff.

Studio Fields simulations (particles, clone dynamics) sum every force in the graph.
With `force_native`, the same object also becomes a Blender force field so cloth,
soft bodies, rigid bodies and legacy particles react to it too.
"""
import bpy
from bpy.props import EnumProperty

NATIVE={'WIND':'WIND','PUSH':'FORCE','ATTRACT':'FORCE','VORTEX':'VORTEX','TURBULENCE':'TURBULENCE','DRAG':'DRAG'}


def scene_forces(owner=None):
    """Forces that share a scene with `owner`. A force in another scene never pushes this one."""
    scenes=set(owner.users_scene) if owner is not None else None
    return [o for o in bpy.data.objects if o.sf.kind=='FIELD' and o.sf.force_type!='NONE' and not o.library
            and (scenes is None or scenes.intersection(o.users_scene))]


def force_vector(g, owner, position, velocity, seconds):
    """Sum of every Force at `position` (owner-relative space). Returns an acceleration socket or None."""
    from .engine import build_field, presence, drive
    total=None
    for field in scene_forces(owner):
        s=field.sf
        if s.group is None:build_field(field)
        n=g.node('GeometryNodeGroup','Force falloff · '+field.name);n.node_tree=s.group
        g.feed(n.inputs['Position'],position)
        info=g.node('GeometryNodeObjectInfo','Force transform',transform_space='RELATIVE');info.inputs['Object'].default_value=field
        rot=g.node('ShaderNodeVectorRotate','Force local Z',rotation_type='EULER_XYZ')
        rot.inputs['Vector'].default_value=(0,0,1);g.feed(rot.inputs['Rotation'],info.outputs['Rotation'])
        axis=rot.outputs['Vector']
        away=g.vector('NORMALIZE',g.vector('SUBTRACT',position,info.outputs['Location']))
        t=s.force_type
        if t=='WIND':direction=axis
        elif t=='PUSH':direction=away
        elif t=='ATTRACT':direction=g.vector('SCALE',away,-1.0)
        elif t=='VORTEX':direction=g.vector('NORMALIZE',g.vector('CROSS_PRODUCT',axis,away))
        elif t=='TURBULENCE':
            from .noise_types import flow
            direction=flow(g,s.force_noise_type,position,seconds,g.scalar(field,'sf.force_noise_scale',expression='1/max(v,0.001)'))
        elif t=='DRAG':direction=g.vector('SCALE',velocity,-1.0)
        else:continue
        amount=g.math('MULTIPLY',g.math('MULTIPLY',n.outputs['Influence'],g.scalar(field,'sf.force_strength')),presence(g,field,info))
        push=g.vector('SCALE',direction,amount)
        total=push if total is None else g.vector('ADD',total,push)
    return total


def sync_native(field):
    """Mirror a Studio Fields force onto Blender's own force field settings for native physics."""
    s=field.sf
    want=s.kind=='FIELD' and s.force_native and s.force_type in NATIVE
    fs=field.field
    if fs is None:
        if not want:return
        # Mesh objects only get force-field data through Blender's own toggle.
        try:
            with bpy.context.temp_override(object=field,active_object=field,selected_objects=[field]):
                bpy.ops.object.forcefield_toggle()
        except Exception:return
        fs=field.field
        if fs is None:return
    try:fs.driver_remove('strength')
    except (RuntimeError,AttributeError):pass
    if not want:
        if field.get('sf_native_force'):fs.type='NONE';del field['sf_native_force']
        return
    fs.type=NATIVE[s.force_type];field['sf_native_force']=True
    fs.shape='POINT'
    if s.shape=='SPHERE':
        fs.falloff_type='SPHERE';fs.use_max_distance=True
        fs.distance_max=max(field.scale)*1.0;fs.falloff_power=1.0
    else:
        fs.use_max_distance=False;fs.falloff_power=0.0
    if s.force_type=='TURBULENCE':fs.size=s.force_noise_scale
    # Set directly, not with a driver: a driver on the object's own force settings that reads
    # the same object is a dependency cycle. Animated values are copied on frame change.
    push_strength(field)


def push_strength(field):
    s=field.sf;fs=field.field
    if fs is None or not field.get('sf_native_force'):return
    ad=field.animation_data
    if ad and any(d.data_path=='field.strength' for d in ad.drivers):
        fs.driver_remove('strength')  # older files: the self-referencing driver
    v=-s.force_native_strength if s.force_type=='ATTRACT' else s.force_native_strength
    if fs.strength!=v:fs.strength=v


def strength_update(self,context):
    push_strength(self.id_data)
    from . import updates
    updates.mark(self.id_data)


@bpy.app.handlers.persistent
def frame_strengths(scene,*_):
    for obj in scene.objects:
        if obj.get('sf_native_force') and obj.animation_data:push_strength(obj)


@bpy.app.handlers.persistent
def loaded(*_):
    for obj in bpy.data.objects:
        if obj.get('sf_native_force') and not obj.library:push_strength(obj)
    # Turbulence modifiers saved before the noise type list only had the Curl switch: show the type they use.
    from .particles import noise_kind
    for obj in bpy.data.objects:
        if obj.library or obj.sf.kind!='PMODIFIER' or not obj.sf.effects:continue
        e=obj.sf.effects[0]
        if e.pmod=='TURBULENCE' and not e.is_property_set('p_noise_type'):e.p_noise_type=noise_kind(e)


def rebuild_consumers():
    """Forces are gathered when a simulation is built; rebuild simulations after force changes."""
    from . import engine, particles
    for obj in bpy.data.objects:
        if obj.library:continue
        if obj.sf.kind=='EMITTER':particles.build(obj)
        elif obj.sf.kind=='CLONER' and obj.sf.dyn_enabled:engine.build_cloner(obj)


class SF_OT_add_force(bpy.types.Operator):
    bl_idname='studio_fields.add_force';bl_label='Add Force'
    bl_description='Add a Field that pushes particles and clone dynamics (and optionally Blender physics)'
    bl_options={'REGISTER','UNDO'}
    force:EnumProperty(items=[('WIND','Wind',''),('PUSH','Push',''),('ATTRACT','Attract',''),('VORTEX','Vortex',''),('TURBULENCE','Turbulence',''),('DRAG','Drag','')],default='WIND')
    native:bpy.props.BoolProperty(name='Affect Blender physics',default=False,description='Also push cloth, soft bodies and rigid bodies')
    def execute(self,context):
        from . import engine
        shape='BOX' if self.force in {'WIND','TURBULENCE','DRAG'} else 'SPHERE'
        obj=engine.make_field(context,shape)
        obj.name='SF '+self.force.title()+' Force';obj.sf.force_type=self.force
        obj.sf.force_strength={'WIND':3,'PUSH':6,'ATTRACT':6,'VORTEX':4,'TURBULENCE':3,'DRAG':2}[self.force]
        if self.native:
            obj.sf.force_native=True
            obj.sf.force_native_strength={'WIND':3000,'TURBULENCE':600,'PUSH':800,'ATTRACT':800,'VORTEX':800,'DRAG':5}[self.force]
            obj.scale=(3,3,3)
        engine.build_field(obj);rebuild_consumers();engine.activate(context,obj)
        self.report({'INFO'},f'{obj.name} added at the 3D cursor. Move it to push things')
        return {'FINISHED'}


class SF_MT_forces(bpy.types.Menu):
    bl_label='Forces';bl_idname='SF_MT_forces';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        for key,label,icon in [('WIND','Wind','FORCE_WIND'),('PUSH','Push','FORCE_FORCE'),('ATTRACT','Attract','FORCE_FORCE'),('VORTEX','Vortex','FORCE_VORTEX'),('TURBULENCE','Turbulence','FORCE_TURBULENCE'),('DRAG','Drag','FORCE_DRAG')]:
            self.layout.operator('studio_fields.add_force',text=label,icon=icon).force=key


def draw_force(layout,obj):
    from .ui import section, note
    s=obj.sf
    box=section(layout,'field_force','Force')
    if not box:return
    grid=box.grid_flow(row_major=True,columns=3,even_columns=True,align=True);grid.prop(s,'force_type',expand=True)
    if s.force_type=='NONE':
        note(box,'Pick a force to make this Field push particles, clones and (optionally) cloth. Its shape decides where.');return
    box.prop(s,'force_strength')
    if s.force_type=='TURBULENCE':box.prop(s,'force_noise_type');box.prop(s,'force_noise_scale')
    box.prop(s,'force_native')
    if s.force_native:
        box.prop(s,'force_native_strength')
        note(box,'Blender physics uses distance falloff only (Sphere fields); other shapes act everywhere. Wind pushes cloth faces it hits head-on.')


def add_menu(self,context):
    self.layout.menu('SF_MT_forces',icon='FORCE_WIND')


CLASSES=(SF_OT_add_force,SF_MT_forces)


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.SF_MT_add.append(add_menu)
    bpy.app.handlers.frame_change_pre.append(frame_strengths)
    bpy.app.handlers.load_post.append(loaded)


def unregister():
    for lst,fn in ((bpy.app.handlers.frame_change_pre,frame_strengths),(bpy.app.handlers.load_post,loaded)):
        if fn in lst:lst.remove(fn)
    try:bpy.types.SF_MT_add.remove(add_menu)
    except (AttributeError,ValueError):pass
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
