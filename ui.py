# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import bpy
import bpy.utils.previews
from bpy.props import BoolProperty, EnumProperty, IntProperty, StringProperty
from . import engine

PREVIEWS = None
REGISTERED_TOOLS = []
SHAPES = [('BOX','Box',''),('SPHERE','Sphere',''),('LINEAR','Linear',''),('PLANE','Plane',''),('NOISE','Noise',''),('RANDOM','Random',''),('ATTRIBUTE','Attribute','')]


def icon(shape):
    from . import icons
    return icons.get(shape) or (PREVIEWS[shape].icon_id if PREVIEWS and shape in PREVIEWS else 0)


def iv(name):
    """Keyword for an icon: a colour-coded addon icon when one exists, else a Blender icon name."""
    from . import icons
    v=icons.get(name)
    return {'icon_value':v} if v else {'icon':name if name else 'NONE'}


def editor_object(context):
    obj=context.object
    if obj is None:return None
    if obj.sf.kind!='NONE':return obj
    legacy=obj.get('sf_cage_owner')
    if legacy:return legacy
    keys=('sf_bend_controller','sf_conform_controller','sf_posemorph_controller','sf_dissolve_controller','sf_weightmap_controller')
    from .stack import live_ctrl
    # Deleted controllers linger in bpy.data while their trees point at them: never open one.
    managed={m:c for m in obj.modifiers if m.type=='NODES' for c in [live_ctrl(obj,m.node_group,keys)] if c}
    active=obj.modifiers.active
    mod=active if active in managed else (list(managed)[-1] if managed else None)
    return managed[mod] if mod else obj


def cloner(context):
    obj = editor_object(context)
    return obj if obj and obj.sf.kind == 'CLONER' else None


def effect_owner(context):
    obj = editor_object(context)
    return obj if obj and obj.sf.kind in {'CLONER','BEND','TWIST','DYNACURVE','CONFORM','POSEMORPH','EFFECTOR','BULGE','TAPER','SHEAR','WEIGHTMAP','EMITTER','DISSOLVE','PMODIFIER'} else None

def rebuild_owner(context):
    obj = effect_owner(context)
    if obj and obj.sf.kind == 'CLONER':
        engine.build_cloner(obj)
    elif obj and obj.sf.kind=='CONFORM':
        from . import conform
        conform.rebuild(obj)
    elif obj and obj.sf.kind=='POSEMORPH':
        from . import posemorph
        posemorph.rebuild(obj)
    elif obj and obj.sf.kind in {'EFFECTOR','PMODIFIER'}:
        from . import panel
        panel.apply_object(obj)
    elif obj and obj.sf.kind=='WEIGHTMAP':
        from . import weightmap
        weightmap.rebuild(obj)
    elif obj and obj.sf.kind=='EMITTER':
        from . import particles
        particles.build(obj,force=True)
    elif obj and obj.sf.kind=='DISSOLVE':
        from . import dissolve
        dissolve.rebuild(obj)
    elif obj and obj.sf.kind=='DYNACURVE':
        from . import dynacurve
        dynacurve.build(obj)
    elif obj:
        from . import bend
        bend.rebuild_controller(obj)

def effect(context):
    obj = effect_owner(context)
    if obj and obj.sf.effects:
        return obj.sf.effects[min(obj.sf.active_effect, len(obj.sf.effects) - 1)]
    return None


class SF_OT_add_field(bpy.types.Operator):
    bl_idname = 'studio_fields.add_field'
    bl_label = 'Add Field at 3D Cursor'
    bl_options = {'REGISTER', 'UNDO'}
    shape: EnumProperty(items=SHAPES, default='BOX')

    def execute(self, context):
        target = effect_owner(context)
        active_effect = effect(context)
        obj = engine.make_field(context, self.shape, target.matrix_world.translation.copy() if target is not None and target.sf.kind in {'EFFECTOR','PMODIFIER'} else None)
        if active_effect:
            link = active_effect.fields.add()
            link.field = obj  # Rebuild only inside this explicit undoable operator.
            active_effect.active_field = len(active_effect.fields) - 1
        if target:
            if target.sf.kind=='CLONER':engine.build_cloner(target)
            elif target.sf.kind=='CONFORM':
                from . import conform
                conform.rebuild(target)
            elif target.sf.kind in {'WEIGHTMAP','EMITTER','DISSOLVE','POSEMORPH','EFFECTOR','PMODIFIER'}:
                rebuild_owner(context)
            elif target.sf.kind=='DYNACURVE':
                from . import dynacurve
                dynacurve.build(target)
            else:
                from . import bend
                bend.rebuild_controller(target)
        engine.activate(context, obj)  # the new Field is selected, ready to move
        self.report({'INFO'}, 'Field added' + (' and linked to ' + target.name if target else ''))
        return {'FINISHED'}


EFFECTOR_TYPES=[('PLAIN','Plain'),('RANDOM','Random'),('STEP','Step'),('TARGET','Target'),('FORMULA','Formula')]


def selected_cloners(context):
    out=[o for o in context.selected_objects if o.sf.kind=='CLONER']
    obj=editor_object(context)
    if obj is not None and obj.sf.kind=='CLONER' and obj not in out:out.append(obj)
    return out


class SF_OT_add_effector(bpy.types.Operator):
    bl_idname='studio_fields.add_effector';bl_label='Add Effector'
    bl_description='Add an effector. Selected cloners use it straight away, like Cinema 4D'
    bl_options={'REGISTER','UNDO'}
    kind:EnumProperty(items=[(k,n,'') for k,n in EFFECTOR_TYPES],default='PLAIN')
    cloner_name:StringProperty()
    def execute(self,context):
        targets=[bpy.data.objects[self.cloner_name]] if self.cloner_name in bpy.data.objects else selected_cloners(context)
        others=[o for o in context.selected_objects if o.sf.kind=='NONE']
        eff=engine.make_effector(context,self.kind)
        if self.kind=='TARGET' and others:eff.sf.effects[0].track_target=others[0]
        for c in targets:engine.link_effector(c,eff)
        engine.activate(context,eff)
        return {'FINISHED'}


class SF_OT_link_effector(bpy.types.Operator):
    bl_idname='studio_fields.link_effector';bl_label='Use Effector'
    bl_description='Let this cloner use an effector that is already in the scene'
    bl_options={'REGISTER','UNDO'}
    cloner_name:StringProperty();effector_name:StringProperty()
    def execute(self,context):
        c=bpy.data.objects.get(self.cloner_name);e=bpy.data.objects.get(self.effector_name)
        if not c or not e:return {'CANCELLED'}
        engine.link_effector(c,e);return {'FINISHED'}


class SF_OT_unlink_effector(bpy.types.Operator):
    bl_idname='studio_fields.unlink_effector';bl_label='Remove from Cloner'
    bl_description='Stop this cloner using the effector. The effector object stays in the scene'
    bl_options={'REGISTER','UNDO'}
    cloner_name:StringProperty();index:bpy.props.IntProperty()
    def execute(self,context):
        c=bpy.data.objects.get(self.cloner_name)
        if not c or not 0<=self.index<len(c.sf.effects):return {'CANCELLED'}
        c.sf.active_effect=self.index
        with context.temp_override(object=c,active_object=c,selected_objects=[c]):bpy.ops.studio_fields.effect_remove()
        return {'FINISHED'}


class SF_OT_effector_to_selected(bpy.types.Operator):
    bl_idname='studio_fields.effector_to_selected';bl_label='Add to Selected Cloners'
    bl_description='Every selected cloner starts using this effector'
    bl_options={'REGISTER','UNDO'}
    effector_name:StringProperty()
    def execute(self,context):
        e=bpy.data.objects.get(self.effector_name)
        if not e:return {'CANCELLED'}
        cl=[o for o in context.selected_objects if o.sf.kind=='CLONER']
        if not cl:self.report({'INFO'},'Select one or more cloners too (Shift+click), then try again.');return {'CANCELLED'}
        for c in cl:engine.link_effector(c,e)
        return {'FINISHED'}


def convert_cloner(context,c):
    """Old Transform / Track layers become effector objects, in the same stack position."""
    from .layers import copy_settings, remap, curves
    s=c.sf;done=0
    for i,l in enumerate(list(s.effects)):
        if l.layer_type not in {'TRANSFORM','TRACK'}:continue
        # Blender 5 actions have no .fcurves: read the curves of the object's own slot.
        animated=any(fc.data_path.startswith(f'sf.effects[{i}].') for _,fc in curves(c.animation_data))
        if animated:continue
        kind='TARGET' if l.layer_type=='TRACK' else ('RANDOM' if l.transform_random else 'PLAIN')
        eff=engine.make_effector(context,kind,c.matrix_world.translation.copy())
        e=eff.sf.effects[0];copy_settings(l,e);e.layer_type='TRANSFORM';e.name=eff.name
        if kind=='TARGET':e.track_as_field=l.track_as_field
        l.layer_type='EFFECTOR';l.effector=eff;l.name=eff.name;l.strength=1.0
        for j in reversed(range(len(l.fields))):l.fields.remove(j)
        done+=1
    if done:engine.build_cloner(c)
    return done


class SF_OT_convert_to_effectors(bpy.types.Operator):
    bl_idname='studio_fields.convert_to_effectors';bl_label='Turn Into Effectors'
    bl_description='Turn this cloner\'s older Transform and Track layers into effector objects. Keyframed layers are left alone'
    bl_options={'REGISTER','UNDO'}
    cloner_name:StringProperty()
    def execute(self,context):
        cl=[bpy.data.objects[self.cloner_name]] if self.cloner_name in bpy.data.objects else [o for o in bpy.data.objects if o.sf.kind=='CLONER' and not o.library]
        n=sum(convert_cloner(context,c) for c in cl)
        self.report({'INFO'},f'{n} layer(s) turned into effectors');return {'FINISHED'}


class SF_MT_effectors_new(bpy.types.Menu):
    bl_label='Add Effector';bl_idname='SF_MT_effectors_new';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        for k,n in EFFECTOR_TYPES:self.layout.operator('studio_fields.add_effector',text=n,icon=EFFECTOR_ICON[k]).kind=k


class SF_MT_effectors_link(bpy.types.Menu):
    bl_label='Use Existing Effector';bl_idname='SF_MT_effectors_link'
    def draw(self,context):
        c=editor_object(context)
        effs=[o for o in context.scene.objects if o.sf.kind=='EFFECTOR']
        if not effs or c is None or c.sf.kind!='CLONER':self.layout.label(text='No effectors in this scene yet');return
        used={l.effector for l in c.sf.effects if l.layer_type=='EFFECTOR'}
        for e in effs:
            row=self.layout.row();row.enabled=e not in used
            op=row.operator('studio_fields.link_effector',text=e.name,icon=EFFECTOR_ICON.get(e.sf.effector_type,'FORCE_FORCE'));op.cloner_name=c.name;op.effector_name=e.name


class SF_OT_grid(bpy.types.Operator):
    bl_idname = 'studio_fields.add_grid'
    bl_label = 'Create Cloner'
    layout:EnumProperty(items=[('LINEAR','Linear',''),('RADIAL','Radial',''),('GRID','Grid',''),('HONEYCOMB','Honeycomb',''),('CURVE','Curve',''),('FRACTURE','Fracture','')],default='GRID')
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        source=context.object
        obj = engine.make_cloner(context,layout=self.layout,neutral=True)
        if self.layout=='CURVE' and source and source.type=='CURVE':
            obj.sf.curve_object=source  # the selected curve is the path, not the thing to clone
        elif source and source.type in {'MESH','CURVE','FONT'} and source.sf.kind in {'NONE','DYNACURVE','CLONER'}:
            obj.sf.source=source
        engine.fit_layout(obj);engine.build_cloner(obj)
        engine.activate(context, obj)
        return {'FINISHED'}


class SF_OT_demo(bpy.types.Operator):
    bl_idname = 'studio_fields.create_demo'
    bl_label = 'Create Fields Demo'
    bl_description = 'Create a new grid and linked Sphere Field at the 3D cursor; keep existing objects'
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = engine.make_cloner(context)
        field = engine.make_field(context, 'SPHERE', context.scene.cursor.location.copy())
        field.scale = (4.0, 4.0, 4.0)
        eff=engine.make_effector(context,'PLAIN')
        link=eff.sf.effects[0].fields.add();link.field=field
        engine.link_effector(obj,eff)
        engine.activate(context, obj)
        self.report({'INFO'}, 'Select the Sphere Field and move it with G; the grid responds')
        return {'FINISHED'}


class SF_OT_effect_add(bpy.types.Operator):
    bl_idname = 'studio_fields.effect_add'
    bl_label = 'Add Effect Layer'
    bl_description = 'Add a non-destructive layer; evaluated from top to bottom'
    layer_type: EnumProperty(items=[('TRANSFORM','Transform',''),('MORPH','Layout Morph',''),('COLOR','Material Transition',''),('BEND','Bend',''),('TWIST','Twist',''),('BULGE','Bulge',''),('TAPER','Taper',''),('SHEAR','Shear',''),('SIM','Simulation Amount',''),('GROW','Grow In',''),('TRACK','Track Object',''),('STICKY','Sticky',''),('FOLLOW','Follow Geo','')],default='TRANSFORM')
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return cloner(context) is not None

    def execute(self, context):
        obj = cloner(context)
        item = obj.sf.effects.add()
        item.layer_type=self.layer_type
        item.translation=(0,0,0)
        if self.layer_type=='MORPH':
            item.clone_mode='RADIAL';item.strength=0.0
            item.count_x=obj.sf.count_x;item.count_y=obj.sf.count_y
            item.grid_step=tuple(obj.sf.grid_step);item.spacing=obj.sf.spacing
            item.radial_radius=max(1.0,obj.sf.radial_radius)
        item.name = {'MORPH':'Layout Morph','COLOR':'Material Transition','TRANSFORM':'Transform','BEND':'Bend','TWIST':'Twist','BULGE':'Bulge','TAPER':'Taper','SHEAR':'Shear','SIM':'Simulation Amount','GROW':'Grow In','TRACK':'Track Object','STICKY':'Sticky','FOLLOW':'Follow Geo'}[self.layer_type]
        if self.layer_type=='COLOR':
            item.material_mode='GRADIENT'
            from . import materials
            materials.gradient(obj,item,f'_sf_material_{len(obj.sf.effects)-1}')
        if self.layer_type=='TRACK':
            # Pick up a selected object as the target so the layer works straight away.
            for other in context.selected_objects:
                if other!=obj and not engine.source_cycle(obj,other):item.track_target=other;break
            # Field mode is on by default, so make Far reach every clone to start with.
            reach=(obj.matrix_world.translation-item.track_target.matrix_world.translation).length if item.track_target else 0.0
            item.track_far=max(10.0,(reach+max(obj.dimensions))/max(max(obj.matrix_world.to_scale()),1e-4)*1.2)
        if self.layer_type in {'STICKY','FOLLOW'}:
            # Pick a selected mesh, else the first mesh in the scene, so the layer works straight away.
            choices=[o for o in context.selected_objects if o!=obj and o.type=='MESH' and not engine.source_cycle(obj,o)]
            if not choices:
                choices=[o for o in bpy.data.objects if o!=obj and o.type=='MESH' and not engine.source_cycle(obj,o)
                         and o.visible_get()]
            if choices:item.surface_target=choices[0]
            # Sticky glues to the surface; Follow Geo keeps a small standoff and stands on the normal.
            item.surface_offset=0.25 if self.layer_type=='FOLLOW' else 0.0
            item.surface_align=1.0 if self.layer_type=='FOLLOW' else 0.0
        obj.sf.active_effect = len(obj.sf.effects) - 1
        if self.layer_type in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
            from . import deform_layers
            deform_layers.fit_layer(obj,item)
        engine.build_cloner(obj)
        return {'FINISHED'}


class SF_OT_effect_remove(bpy.types.Operator):
    bl_idname = 'studio_fields.effect_remove'
    bl_label = 'Remove Layer'
    bl_description = 'Remove the selected layer and its keyframes; keep the source geometry'

    def invoke(self,context,event):return context.window_manager.invoke_confirm(self,event)
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return cloner(context) is not None and effect(context) is not None

    def execute(self, context):
        obj = cloner(context)
        old=min(obj.sf.active_effect,len(obj.sf.effects)-1)
        from . import layers
        try:layers.remap(obj,{i:(None if i==old else i-1 if i>old else i) for i in range(len(obj.sf.effects))})
        except ValueError as exc:
            self.report({'WARNING'},str(exc));return {'CANCELLED'}
        obj.sf.effects.remove(old)
        obj.sf.active_effect = max(0, min(obj.sf.active_effect, len(obj.sf.effects) - 1))
        engine.build_cloner(obj)
        return {'FINISHED'}


class SF_OT_effect_move(bpy.types.Operator):
    bl_idname='studio_fields.effect_move'
    bl_label='Move Effect Layer'
    bl_description='Reorder the selected layer; keep its keyframes and driver references attached'
    bl_options={'UNDO'}
    direction: IntProperty(default=-1)
    @classmethod
    def poll(cls,context):return cloner(context) is not None and len(cloner(context).sf.effects)>1
    def execute(self,context):
        obj=cloner(context);s=obj.sf;old=s.active_effect;new=old+self.direction
        if self.direction not in {-1,1} or not 0<=old<len(s.effects) or not 0<=new<len(s.effects):return {'CANCELLED'}
        from . import layers
        try:layers.remap(obj,{old:new,new:old})
        except ValueError as exc:
            self.report({'WARNING'},str(exc));return {'CANCELLED'}
        s.effects.move(old,new);s.active_effect=new;engine.build_cloner(obj)
        return {'FINISHED'}

class SF_OT_effect_duplicate(bpy.types.Operator):
    bl_idname='studio_fields.effect_duplicate'
    bl_label='Duplicate Layer Settings'
    bl_description='Duplicate settings and Field links; keyframes and drivers stay on the original layer'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,context):return cloner(context) is not None and effect(context) is not None
    def execute(self,context):
        obj=cloner(context);s=obj.sf;old=s.active_effect
        from . import layers
        # Appending preserves all existing animation indices.
        dst=s.effects.add();layers.copy_settings(s.effects[old],dst)
        dst.name=s.effects[old].name+' copy';s.active_effect=len(s.effects)-1
        engine.build_cloner(obj)
        self.report({'INFO'},'Layer settings copied to bottom; animation stays on original')
        return {'FINISHED'}

class SF_MT_effect_layers(bpy.types.Menu):
    bl_label='Add Layer';bl_idname='SF_MT_effect_layers';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        self.layout.operator('studio_fields.effect_add',text='Transform',icon='ORIENTATION_LOCAL').layer_type='TRANSFORM'
        self.layout.operator('studio_fields.effect_add',text='Layout Morph',icon='MOD_ARRAY').layer_type='MORPH'
        self.layout.operator('studio_fields.effect_add',text='Material Transition',icon='MATERIAL').layer_type='COLOR'
        self.layout.operator('studio_fields.effect_add',text='Bend',icon='MOD_SIMPLEDEFORM').layer_type='BEND'
        self.layout.operator('studio_fields.effect_add',text='Twist',icon='MOD_SIMPLEDEFORM').layer_type='TWIST'
        for kind in ('BULGE','TAPER','SHEAR'):self.layout.operator('studio_fields.effect_add',text=kind.title(),icon='MOD_SIMPLEDEFORM').layer_type=kind
        self.layout.operator('studio_fields.effect_add',text='Track Object',icon='CON_TRACKTO').layer_type='TRACK'
        self.layout.operator('studio_fields.effect_add',text='Sticky',icon='MOD_SHRINKWRAP').layer_type='STICKY'
        self.layout.operator('studio_fields.effect_add',text='Follow Geo',icon='MOD_SHRINKWRAP').layer_type='FOLLOW'
        self.layout.separator()
        self.layout.operator('studio_fields.effect_add',text='Grow In',icon='KEYFRAME_HLT').layer_type='GROW'


class SF_OT_turtle_preset(bpy.types.Operator):
    bl_idname='studio_fields.turtle_preset'
    bl_label='Apply Turtle Preset'
    bl_options={'UNDO'}
    preset:EnumProperty(items=[('TREE','Branching tree',''),('ZIGZAG','Zigzag','')])
    def execute(self,context):
        obj=editor_object(context)
        if not obj or obj.sf.kind!='DYNACURVE':return {'CANCELLED'}
        s=obj.sf;s.dyna_mode='TURTLE'
        if self.preset=='TREE':s.dyna_axiom='F';s.dyna_rules='F=F[+F]F[-F]F';s.dyna_iterations=2;s.dyna_turtle_angle=.48869219
        else:s.dyna_axiom='F(4)-(90)F(4)+(90)F(4)';s.dyna_rules='';s.dyna_iterations=0
        from . import dynacurve
        dynacurve.build(obj);return {'FINISHED'}

class SF_MT_turtle_presets(bpy.types.Menu):
    bl_label='Turtle Presets';bl_idname='SF_MT_turtle_presets'
    def draw(self,context):
        self.layout.operator('studio_fields.turtle_preset',text='Branching tree').preset='TREE'
        self.layout.operator('studio_fields.turtle_preset',text='Zigzag').preset='ZIGZAG'

class SF_OT_add_dynacurve(bpy.types.Operator):
    bl_idname='studio_fields.add_dynacurve'
    bl_label='Create DynaCurve'
    bl_description='Generate dynamic curves with growth, profiles, Field-masked motion and mesh wrap'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        from . import dynacurve
        dynacurve.make(context);return {'FINISHED'}

class SF_OT_sequential_masks(bpy.types.Operator):
    bl_idname='studio_fields.sequential_masks'
    bl_label='Use Sequential Masks'
    bl_description='Set all layers to sample the result of preceding layers; keep original-space sampling available per layer'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,context):return cloner(context) is not None
    def execute(self,context):
        obj=cloner(context)
        from . import layers
        animated=[fc.data_path for _,fc in layers.curves(obj.animation_data)]
        if obj.animation_data:
            if obj.animation_data.nla_tracks:
                self.report({'WARNING'},'NLA tracks exist. Change each mask-space switch manually after checking its animation.');return {'CANCELLED'}
            animated += [fc.data_path for fc in obj.animation_data.drivers]
        if any(p.endswith('.sample_current') for p in animated):
            self.report({'WARNING'},'A mask-space switch is animated/driven. Edit it manually.');return {'CANCELLED'}
        for item in obj.sf.effects:item.sample_current=True
        self.report({'INFO'},'Fields now sample each preceding layer result')
        return {'FINISHED'}

class SF_OT_layer_add(bpy.types.Operator):
    bl_idname = 'studio_fields.layer_add'
    bl_label = 'Add Existing Field Slot'
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return effect(context) is not None

    def execute(self, context):
        item = effect(context)
        item.fields.add()
        item.active_field = len(item.fields) - 1
        rebuild_owner(context)
        return {'FINISHED'}


class SF_OT_layer_remove(bpy.types.Operator):
    bl_idname = 'studio_fields.layer_remove'
    bl_label = 'Remove Field Slot'
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        item = effect(context)
        return item is not None and len(item.fields) > 0

    def execute(self, context):
        item = effect(context)
        index = max(0, min(item.active_field, len(item.fields) - 1))
        from . import layers
        try:layers.remap_fields(item, layers.remove_mapping(len(item.fields), index))
        except ValueError as exc:
            self.report({'ERROR'}, str(exc));return {'CANCELLED'}
        item.fields.remove(index)
        item.active_field = max(0, min(index, len(item.fields) - 1))
        rebuild_owner(context)
        return {'FINISHED'}


class SF_OT_layer_move(bpy.types.Operator):
    bl_idname = 'studio_fields.layer_move'
    bl_label = 'Move Field Layer'
    bl_options = {'UNDO'}
    direction: IntProperty(default=1)

    @classmethod
    def poll(cls, context):
        item = effect(context)
        return item is not None and len(item.fields) > 1

    def execute(self, context):
        item = effect(context)
        old = max(0, min(item.active_field, len(item.fields) - 1))
        new = max(0, min(old + self.direction, len(item.fields) - 1))
        if new == old:
            item.active_field = old;return {'CANCELLED'}
        from . import layers
        try:layers.remap_fields(item, layers.move_mapping(len(item.fields), old, new))
        except ValueError as exc:
            self.report({'ERROR'}, str(exc));return {'CANCELLED'}
        item.fields.move(old, new)
        item.active_field = new
        rebuild_owner(context)
        return {'FINISHED'}


class SF_OT_rebuild(bpy.types.Operator):
    bl_idname = 'studio_fields.rebuild'
    bl_label = 'Refresh Toolkit Nodes'
    bl_description = 'Refresh managed Field, cloner and Bend graphs; preserve Field remap curves'
    bl_options = {'UNDO'}

    def execute(self, context):
        from . import displays
        for name in [o.name for o in bpy.data.objects if o.sf.kind in {'FIELD','BEND','TWIST','BULGE','TAPER','SHEAR'} and o.type=='EMPTY']:
            displays.native(bpy.data.objects[name])
        for obj in list(bpy.data.objects):
            if obj.sf.kind == 'FIELD':
                engine.build_field(obj)
        for obj in bpy.data.objects:
            if obj.sf.kind == 'CLONER':
                engine.build_cloner(obj,force=True)
        from . import dynacurve
        for obj in bpy.data.objects:
            if obj.sf.kind=='DYNACURVE':
                try:dynacurve.build(obj)
                except ValueError as exc:self.report({'WARNING'},obj.name+': '+str(exc))
        from . import conform, posemorph
        for obj in bpy.data.objects:
            if obj.sf.kind=='CONFORM':conform.rebuild(obj)
            elif obj.sf.kind=='POSEMORPH':posemorph.rebuild(obj)
        from . import weightmap
        for obj in bpy.data.objects:
            if obj.sf.kind=='WEIGHTMAP':weightmap.rebuild(obj)
        from . import dissolve, particles
        for obj in bpy.data.objects:
            if obj.sf.kind=='DISSOLVE':dissolve.rebuild(obj)
        for obj in bpy.data.objects:
            if obj.sf.kind=='EMITTER':particles.build(obj,force=True)
        from . import bend
        for obj in bpy.data.objects:
            if obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
                if obj.sf.axis_pending:
                    bend.fit(obj)
                    obj.sf.axis_pending=False
                bend.rebuild_controller(obj)
        for helper in list(bpy.data.objects):
            if 'sf_cage_owner' in helper and helper.get('sf_cage_owner') is None:
                mesh=helper.data;bpy.data.objects.remove(helper,do_unlink=True)
                if mesh and mesh.users==0:bpy.data.meshes.remove(mesh)
        # Explicit recovery after a controller was deleted with Blender's Delete.
        for obj in bpy.data.objects:
            for mod in list(obj.modifiers):
                tree=mod.node_group if mod.type=='NODES' else None
                if tree and 'sf_bend_controller' in tree:
                    from . import shared_scene
                    ctrl=tree.get('sf_bend_controller')
                    if ctrl is None or not shared_scene(obj,ctrl):
                        obj.modifiers.remove(mod)
                        for gate in obj.sf.controller_gates:
                            if gate.controller==ctrl:gate.controller=None
        self.report({'INFO'}, 'Toolkit nodes refreshed')
        return {'FINISHED'}


class SF_OT_duplicate(bpy.types.Operator):
    bl_idname = 'studio_fields.duplicate'
    bl_label = 'Duplicate Toolkit Object'
    bl_description = 'Duplicate a Field or cloner with independent managed nodes'
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.object is not None and context.object.sf.kind in {'FIELD', 'CLONER','DYNACURVE'}

    def execute(self, context):
        src = context.object
        obj = src.copy()
        if src.data:
            obj.data = src.data.copy()
        context.collection.objects.link(obj)
        if obj.sf.kind == 'FIELD':
            engine.build_field(obj)
        elif obj.sf.kind=='CONFORM':
            from . import conform
            try:conform.rebuild(obj)
            except ValueError as exc:
                self.report({'WARNING'},str(exc));return {'CANCELLED'}
        elif obj.sf.kind=='DYNACURVE':
            from . import dynacurve
            try:dynacurve.build(obj)
            except ValueError as exc:
                bpy.data.objects.remove(obj,do_unlink=True);self.report({'WARNING'},str(exc));return {'CANCELLED'}
        else:
            engine.build_cloner(obj)
        engine.activate(context, obj)
        self.report({'INFO'}, 'Independent copy created; G to move')
        return {'FINISHED'}



class SF_OT_apply_changes(bpy.types.Operator):
    bl_idname='studio_fields.apply_changes'
    bl_label='Apply Toolkit Structural Changes'
    bl_options={'REGISTER','UNDO'}
    object_name:StringProperty()
    def execute(self,context):
        obj=bpy.data.objects.get(self.object_name) if self.object_name else context.object
        if obj is None or obj.library:return {'CANCELLED'}
        if obj.type=='EMPTY' and obj.sf.kind in {'FIELD','BEND','TWIST','BULGE','TAPER','SHEAR'}:
            from . import displays
            obj=displays.native(obj)
        if obj.sf.kind in {'CLONER','BEND','TWIST','DYNACURVE','CONFORM','POSEMORPH','EFFECTOR','BULGE','TAPER','SHEAR','WEIGHTMAP','EMITTER','DISSOLVE','PMODIFIER'}:
            pending_names={link.field.name for item in obj.sf.effects for link in item.fields
                           if link.field and link.field.sf.needs_rebuild}
            for name in pending_names:
                field=bpy.data.objects.get(name)
                if field:engine.build_field(field)
        if obj.sf.kind=='FIELD':
            engine.build_field(obj)
            from . import forces
            forces.rebuild_consumers()
        elif obj.sf.kind=='CLONER':engine.build_cloner(obj,force=True)
        elif obj.sf.kind=='CONFORM':
            from . import conform
            try:conform.rebuild(obj)
            except ValueError as exc:
                self.report({'WARNING'},str(exc));return {'CANCELLED'}
        elif obj.sf.kind=='POSEMORPH':
            from . import posemorph
            posemorph.rebuild(obj)
        elif obj.sf.kind=='WEIGHTMAP':
            from . import weightmap
            weightmap.rebuild(obj)
        elif obj.sf.kind=='EMITTER':
            from . import particles
            particles.build(obj,force=True)
        elif obj.sf.kind=='PMODIFIER':
            from . import particles
            for u in particles.modifier_users(obj):particles.build(u,force=True)
        elif obj.sf.kind=='DISSOLVE':
            from . import dissolve
            dissolve.rebuild(obj)
        elif obj.sf.kind=='DYNACURVE':
            from . import dynacurve
            try:dynacurve.build(obj)
            except ValueError as exc:
                self.report({'WARNING'},str(exc));return {'CANCELLED'}
        elif obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
            from . import bend
            if obj.sf.axis_pending:
                bend.fit(obj)
                obj.sf.axis_pending=False
            bend.rebuild_controller(obj)
        else:return {'CANCELLED'}
        obj.sf.needs_rebuild=False
        return {'FINISHED'}


class SF_OT_select_owner(bpy.types.Operator):
    bl_idname='studio_fields.select_owner'
    bl_label='Select Toolkit Controller'
    object_name: StringProperty()
    def execute(self,context):
        obj=bpy.data.objects.get(self.object_name)
        if obj is None or obj.name not in context.view_layer.objects:
            return {'CANCELLED'}
        engine.activate(context,obj)
        return {'FINISHED'}



class SF_UL_effects(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        row=layout.row(align=True)
        row.prop(item,'enabled',text='')
        body=row.row(align=True);body.active=item.enabled
        body.prop(item,'name',text='',emboss=False,icon={'MORPH':'MOD_ARRAY','COLOR':'MATERIAL','BEND':'MOD_SIMPLEDEFORM','TWIST':'MOD_SIMPLEDEFORM','BULGE':'MOD_SIMPLEDEFORM','TAPER':'MOD_SIMPLEDEFORM','SHEAR':'MOD_SIMPLEDEFORM','SIM':'PHYSICS','GROW':'KEYFRAME_HLT','TRACK':'CON_TRACKTO','STICKY':'MOD_SHRINKWRAP','FOLLOW':'MOD_SHRINKWRAP'}.get(item.layer_type,'ORIENTATION_LOCAL'))
    def filter_items(self,context,data,propname):
        items=getattr(data,propname)
        # A simulation's Fields live with the simulation, not in the layer list.
        return [0 if it.layer_type=='SIM' else self.bitflag_filter_item for it in items],[]

MOD_ICONS={'RANGE':'IPO_LINEAR','CURVE':'FCURVE','BAND':'IPO_SINE','STEP':'IPO_CONSTANT','INVERT':'ARROW_LEFTRIGHT','QUANTIZE':'IPO_CONSTANT'}
MOD_LABELS={k:n for k,n,_d,_i in engine.LINK_KINDS}

class SF_UL_fields(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        layout.prop(item,'enabled',text='')
        if item.kind!='FIELD':
            row=layout.row();row.active=item.enabled
            row.label(text=MOD_LABELS.get(item.kind,item.kind)+' · adjustment',icon=MOD_ICONS.get(item.kind,'MODIFIER'))
            return
        # Dim Fields that another Field's solo switches off (the stack's stored flag, no scan per row).
        body=layout.row();body.active=item.solo or not (item.enabled and data.solo_any)
        if item.field and item.alive:body.label(text=item.field.name,icon_value=globals()['icon'](item.field.sf.shape))
        else:
            body.alert=item.enabled;body.label(text='Missing Field · effect muted',icon='ERROR')
        layout.prop(item,'solo',text='',icon='SOLO_ON' if item.solo else 'SOLO_OFF',emboss=False)


def draw_axes(layout,item,prop,label):
    layout.label(text=label)
    row=layout.row(align=True);row.scale_y=1.1
    for i,axis in enumerate('XYZ'):row.prop(item,prop,index=i,text=axis)


def note(layout,text):
    import textwrap
    region=getattr(bpy.context,'region',None)
    scale=bpy.context.preferences.view.ui_scale if bpy.context.preferences else 1.0
    width=max(22,int(((region.width if region else 300)-80)/(7.4*scale)))
    col=layout.column(align=True);col.scale_y=.8
    for i,line in enumerate(textwrap.wrap(text,width)):col.label(text=line,icon='INFO' if i==0 else 'BLANK1')


def fold(layout,s,prop,label,icon_id='NONE'):
    box=layout.box();row=box.row(align=True)
    row.prop(s,prop,text=label,emboss=False,icon='TRIA_DOWN' if getattr(s,prop) else 'TRIA_RIGHT')
    return box if getattr(s,prop) else None


class SF_OT_fit_boundary(bpy.types.Operator):
    bl_idname='studio_fields.fit_boundary';bl_label='Fit to Boundary'
    bl_description='Fit the evaluated modifier-input bounds and show a wire box; Fit resets Follow rest pose'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        from . import bend
        obj=editor_object(context)
        if not obj or obj.sf.kind not in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:return {'CANCELLED'}
        obj.sf.bend_boundary_box=True;bend.fit(obj,all_targets=True);bend.rebuild_controller(obj);return {'FINISHED'}

class SF_OT_add_conform(bpy.types.Operator):
    bl_idname='studio_fields.add_conform';bl_label='Conform to Shape'
    bl_description='Add a nondestructive nearest-surface modifier; choose its target shape in Studio Fields'
    bl_options={'REGISTER','UNDO'}
    @classmethod
    def poll(cls,context):return context.object is not None and not context.object.library and context.object.type=='MESH' and context.object.sf.kind not in {'FIELD','BEND','TWIST','CONFORM','BULGE','TAPER','SHEAR'}
    def execute(self,context):
        from . import conform
        conform.make(context,context.object);return {'FINISHED'}

class SF_OT_attach_conform(bpy.types.Operator):
    bl_idname='studio_fields.attach_conform';bl_label='Attach Selected Meshes to Conform'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        from . import conform
        ctrl=editor_object(context)
        if not ctrl or ctrl.sf.kind!='CONFORM':return {'CANCELLED'}
        existing={o for o,_ in conform.targets(ctrl)}
        for obj in context.selected_objects:
            if obj!=ctrl and obj!=ctrl.sf.conform_target and obj.type=='MESH' and obj.sf.kind not in {'BEND','TWIST','FIELD','CONFORM','BULGE','TAPER','SHEAR'} and obj not in existing:conform.build(obj,ctrl)
        return {'FINISHED'}

class SF_OT_detach_conform(bpy.types.Operator):
    bl_idname='studio_fields.detach_conform';bl_label='Detach Mesh · Keep Geometry'
    bl_options={'REGISTER','UNDO'}
    controller_name:StringProperty();target_name:StringProperty()
    def execute(self,context):
        from . import conform
        ctrl=bpy.data.objects.get(self.controller_name);target=bpy.data.objects.get(self.target_name)
        if not ctrl or not target:return {'CANCELLED'}
        for obj,mod in list(conform.targets(ctrl)):
            if obj==target:obj.modifiers.remove(mod)
        return {'FINISHED'}


class SF_OT_remove_conform(bpy.types.Operator):
    bl_idname='studio_fields.remove_conform';bl_label='Remove Conform · Keep Mesh'
    bl_options={'REGISTER','UNDO'}
    controller_name:StringProperty()
    def execute(self,context):
        from . import conform
        ctrl=bpy.data.objects.get(self.controller_name)
        if not ctrl:return {'CANCELLED'}
        for obj,mod in list(conform.targets(ctrl)):obj.modifiers.remove(mod)
        bpy.data.objects.remove(ctrl,do_unlink=True);return {'FINISHED'}


class SF_OT_mask_layer(bpy.types.Operator):
    bl_idname='studio_fields.mask_layer'
    bl_label='Choose Layer for Field Masks'
    index:IntProperty()
    def execute(self,context):
        obj=cloner(context)
        if not obj or not 0<=self.index<len(obj.sf.effects):return {'CANCELLED'}
        obj.sf.active_effect=self.index
        return {'FINISHED'}

class SF_MT_mask_layers(bpy.types.Menu):
    bl_idname='SF_MT_mask_layers';bl_label='Mask layer'
    def draw(self,context):
        obj=cloner(context)
        if obj:
            for i,item in enumerate(obj.sf.effects):
                self.layout.operator('studio_fields.mask_layer',text=item.name,icon='CHECKMARK' if i==obj.sf.active_effect else 'NONE').index=i

class SF_OT_follow_deformer(bpy.types.Operator):
    bl_idname='studio_fields.follow_deformer'
    bl_label='Toggle Follow Deformer / Rebind Rest Pose'
    bl_description='Capture the current controller pose, then move the whole mesh and stretch it with Length. Rebind resets the neutral reference'
    bl_options={'REGISTER','UNDO'}
    rebind:BoolProperty(default=False)
    def execute(self,context):
        from . import bend
        obj=editor_object(context)
        if not obj or obj.sf.kind not in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:return {'CANCELLED'}
        if self.rebind or not obj.sf.bend_follow:
            try:bend.capture_rest(obj)
            except ValueError as exc:
                self.report({'WARNING'},str(exc));return {'CANCELLED'}
            obj.sf.bend_follow=True
            obj.sf.bend_mode='UNLIMITED'
        else:obj.sf.bend_follow=False
        bend.rebuild_controller(obj)
        return {'FINISHED'}

EFFECTOR_ICON={'PLAIN':'OBJECT_ORIGIN','RANDOM':'MOD_NOISE','STEP':'SORTSIZE','TARGET':'CON_TRACKTO','FORMULA':'IPO_SINE'}


def draw_cloner_effectors(layout,context,obj):
    s=obj.sf
    box=section(layout,'cloner_effectors','Effectors')
    if not box:return
    links=[(i,l) for i,l in enumerate(s.effects) if l.layer_type=='EFFECTOR']
    if not links:note(box,'No effectors yet. Add one below. Effectors move, rotate and scale the clones; their Fields decide where.')
    col=box.column(align=True)
    for i,l in links:
        row=col.row(align=True);eff=l.effector
        row.prop(l,'enabled',text='',icon='HIDE_OFF' if l.enabled else 'HIDE_ON',emboss=False)
        sub=row.row(align=True);sub.active=l.enabled
        if eff:sub.operator('studio_fields.select_owner',text=eff.name,icon=EFFECTOR_ICON.get(eff.sf.effector_type,'FORCE_FORCE')).object_name=eff.name
        else:sub.label(text='Missing effector',icon='ERROR')
        op=row.operator('studio_fields.unlink_effector',text='',icon='X',emboss=False);op.cloner_name=obj.name;op.index=i
    row=box.row(align=True)
    row.menu('SF_MT_effectors_new',text='Add Effector',icon='ADD')
    row.menu('SF_MT_effectors_link',text='Use Existing',icon='LINKED')
    old=[l for l in s.effects if l.layer_type in {'TRANSFORM','TRACK'}]
    if old:
        b=layout.box();note(b,f'{len(old)} older Transform / Track layer(s) still live on this cloner.')
        b.operator('studio_fields.convert_to_effectors',text='Turn Them into Effectors',icon='FILE_REFRESH').cloner_name=obj.name


def draw_effector(layout,context,obj):
    s=obj.sf;e=s.effects[0] if s.effects else None
    if e is None:return
    box=section(layout,'effector_main','Effector')
    if box:
        box.prop(s,'effector_type',text='Type')
        box.prop(e,'strength',slider=True)
        kind=s.effector_type
        if kind=='RANDOM':
            row=box.row(align=True);row.prop(e,'random_seed');box.prop(e,'random_uniform')
            note(box,'Each clone gets its own random amount up to these values, plus or minus, and keeps it as it moves.')
        elif kind=='STEP':
            note(box,'The first clone gets nothing, the last gets the full amount, and every clone between gets a bit more.')
            tb=box.box();tb.label(text='Time Offset',icon='TIME')
            row=tb.row(align=True);row.prop(e,'time_offset',text='Frames');row.prop(e,'time_mode',text='')
            if e.time_mode=='RANDOM':tb.prop(e,'random_seed')
            if engine.time_active(obj):
                for u in engine.effector_users(obj):
                    if not engine.time_cache_frames(u):
                        r=tb.row();r.alert=True;r.label(text=u.name+': source animation not cached',icon='ERROR')
                        tb.operator('studio_fields.time_cache_bake',text='Cache '+u.name,icon='FILE_REFRESH').object_name=u.name
            else:note(tb,'Each clone plays the source\'s animation this many frames later than the one before. Zero the Position, Rotation and Scale below for a pure delay.')
        elif kind=='FORMULA':
            box.prop(e,'formula_shape');row=box.row(align=True);row.prop(e,'formula_freq');row.prop(e,'formula_speed')
        if kind=='TARGET':
            box.prop(e,'track_target')
            if e.track_target is None:note(box,'Pick an object for the clones to aim at.')
            col=box.column(align=True);col.prop(e,'track_look',slider=True);col.prop(e,'track_axis');col.prop(e,'track_pivot')
            col=box.column(align=True);col.prop(e,'track_pull',slider=True);col.prop(e,'track_gap');col.prop(e,'track_scale')
        else:
            for key,label in [('translation','Position'),('rotation','Rotation'),('scale_factor','Scale (1 = same size, 0 = vanish)')]:draw_axes(box,e,key,label)
            box.prop(e,'rotation_space')
    users=engine.effector_users(obj)
    box=section(layout,'effector_users','Used By')
    if box:
        if not users:note(box,'Not on any cloner yet. Select cloners and click Add to Selected Cloners.')
        for u in users:box.operator('studio_fields.select_owner',text=u.name,**iv('GRID')).object_name=u.name
        box.operator('studio_fields.effector_to_selected',text='Add to Selected Cloners',icon='ADD').effector_name=obj.name
    if not e.fields:note(layout,'No Fields: it affects every clone. Add a Field in the Fields tab to choose where.')


def draw_random(layout,item):
    row=layout.row(align=True);row.prop(item,'transform_random',toggle=True,icon='MOD_NOISE')
    if item.transform_random:
        row.prop(item,'random_seed');layout.prop(item,'random_uniform')
        note(layout,'Each clone gets its own random amount up to these values, plus or minus, on every axis.')


def draw_mask_bar(layout,context,obj,force=False):
    s=obj.sf
    dedicated=force or (s.kind=='CLONER' and s.ui_cloner_tab=='FIELDS') or (s.kind=='DYNACURVE' and s.ui_dyna_tab=='FIELDS') or (s.kind in {'BEND','TWIST','CONFORM','POSEMORPH','EFFECTOR','BULGE','TAPER','SHEAR','WEIGHTMAP','EMITTER','DISSOLVE','PMODIFIER'} and s.ui_deformer_tab=='FIELDS')
    if not dedicated:return
    item=effect(context)
    if not item:
        layout.menu('SF_MT_effect_layers',text='Add Layer',icon='ADD');return
    box=section(layout,'field_stack','Field Stack')
    if box:draw_fields(box,context)
    if s.kind=='CLONER' and not force and item.layer_type=='TRANSFORM':
        box=section(layout,'cloner_offset','Offset')
        if box:
            note(box,'What clones do where the Fields reach them.')
            draw_random(box,item)
            for key,label in [('translation','Position'),('rotation','Rotation'),('scale_factor','Scale (1 = same size, 0 = vanish)')]:draw_axes(box,item,key,label)
            box.prop(item,'rotation_space')
    box=section(layout,'field_influence','Influence',True)
    if box:
        box.prop(item,'strength',slider=True)
        if s.kind=='CLONER':box.prop(item,'sample_current',text='Sample Preceding Layers')


def draw_fields(layout,context):
    item=effect(context)
    if not item:return
    row=layout.row(align=True)
    row.menu('SF_MT_fields',text='Add Field',icon_value=icon('FIELDS'))
    row.menu('SF_MT_link_field',text='Use Existing',icon='LINKED')
    layout.menu('SF_MT_stack_modifiers',text='Add Adjustment',icon='MOD_HUE_SATURATION')
    if not item.fields:
        note(layout,'No Fields yet, so the effect applies everywhere. Add a Field to control where it happens.');return
    row=layout.row()
    row.template_list('SF_UL_fields','',item,'fields',item,'active_field',rows=4)
    col=row.column(align=True)
    col.operator('studio_fields.layer_remove',text='',icon='REMOVE')
    col.operator('studio_fields.layer_move',text='',icon='TRIA_UP').direction=-1
    col.operator('studio_fields.layer_move',text='',icon='TRIA_DOWN').direction=1
    draw_solo_note(layout,item)
    link=item.fields[min(max(0,item.active_field),len(item.fields)-1)]
    box=section(layout,'field_settings','Field Settings',True)
    if box:
        if link.kind=='FIELD':
            box.prop(link,'field',text='Field');box.prop(link,'enabled');box.prop(link,'blend');box.prop(link,'weight',slider=True)
            col=box.column(align=True);col.label(text='Remap this Field')
            row=col.row(align=True);row.prop(link,'range_low',text='In Low');row.prop(link,'range_high',text='In High')
            row=col.row(align=True);row.prop(link,'out_min',text='Out Min');row.prop(link,'out_max',text='Out Max')
            if (link.range_low,link.range_high,link.out_min,link.out_max)==(0.0,1.0,0.0,1.0):note(box,'In: the part of the Field used. Out: what 0 and 1 become. Out Min 0.6 = clones outside the Field keep 60%.')
        else:draw_modifier(box,link)
        if any(l.kind=='FIELD' and l.enabled and not l.alive for l in item.fields):box.label(text='Unlinked Field Slot — Assign and Apply',icon='ERROR')


def draw_solo_note(layout,item):
    """Solo silences the other Fields: say so plainly, so it isn't left on by mistake."""
    if not any(l.solo for l in item.fields):return
    row=layout.row(align=True);row.alert=True
    row.label(text='Solo is on: other Fields here are off',icon='SOLO_ON')
    row.operator('studio_fields.clear_solo',text='Clear Solo',icon='X')


class SF_OT_clear_solo(bpy.types.Operator):
    bl_idname='studio_fields.clear_solo';bl_label='Clear Solo'
    bl_description='Turn off every Field solo in the scene, so all Fields count again'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        n=0
        for obj in engine.any_solo(context.scene):
            for e in obj.sf.effects:
                for l in e.fields:
                    if l.solo:l.solo=False;n+=1
        self.report({'INFO'},f'Cleared {n} solo' if n==1 else f'Cleared {n} solos')
        return {'FINISHED'}


def draw_modifier(box,link):
    box.label(text=MOD_LABELS.get(link.kind,link.kind)+' · adjusts the layers above',icon=MOD_ICONS.get(link.kind,'MODIFIER'))
    box.prop(link,'enabled');box.prop(link,'weight',text='Mix',slider=True)
    if link.kind=='RANGE':
        row=box.row(align=True);row.prop(link,'range_low');row.prop(link,'range_high');box.prop(link,'smooth')
    elif link.kind=='BAND':
        box.prop(link,'band_center',slider=True);box.prop(link,'band_lead',slider=True);box.prop(link,'band_trail',slider=True);box.prop(link,'smooth')
    elif link.kind=='STEP':
        box.prop(link,'step_threshold',slider=True);box.prop(link,'step_softness',slider=True)
    elif link.kind=='QUANTIZE':box.prop(link,'quantize_steps')
    elif link.kind=='CURVE':
        node=link.curve.nodes.get('SF_CURVE') if link.curve else None
        if node:box.template_curve_mapping(node,'mapping')
        else:box.label(text='Click Apply Field Links to create the curve',icon='INFO')


class SF_OT_modifier_add(bpy.types.Operator):
    bl_idname='studio_fields.modifier_add'
    bl_label='Add Adjustment'
    bl_description='Add an adjustment that reshapes the combined value of every layer above it'
    bl_options={'UNDO'}
    kind:EnumProperty(items=[(k,n,d) for k,n,d,_i in engine.LINK_KINDS if k!='FIELD'])
    @classmethod
    def poll(cls,context):return effect(context) is not None
    def execute(self,context):
        item=effect(context);link=item.fields.add();link.kind=self.kind
        if self.kind=='BAND':link.smooth=True
        item.active_field=len(item.fields)-1
        if self.kind=='CURVE':engine.curve_tree(effect_owner(context),link)
        rebuild_owner(context)
        return {'FINISHED'}


class SF_MT_stack_modifiers(bpy.types.Menu):
    bl_label='Adjustments';bl_idname='SF_MT_stack_modifiers';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        for k,n,d,_i in engine.LINK_KINDS:
            if k!='FIELD':self.layout.operator('studio_fields.modifier_add',text=n,icon=MOD_ICONS.get(k,'MODIFIER')).kind=k


def draw_effects(layout,context):
    obj=cloner(context)
    if not obj:return
    s=obj.sf
    # The layer list lives in the Stack at the top; this tab edits the selected layer.
    if any(not e.sample_current for e in s.effects):layout.operator('studio_fields.sequential_masks',text='Use Sequential Masks',icon='SORT_ASC')
    item=effect(context)
    if not item:
        note(layout,'No layers yet. Click + in the Stack above to add one.')
        return
    detail=section(layout,'layer_settings',item.name or 'Settings')
    if detail is None:return
    detail.label(text={'MORPH':'Layout Morph','COLOR':'Material Transition','BEND':'Bend','TWIST':'Twist','BULGE':'Bulge','TAPER':'Taper','SHEAR':'Shear','SIM':'Simulation Amount','GROW':'Grow In','TRACK':'Track Object','STICKY':'Sticky','FOLLOW':'Follow Geo'}.get(item.layer_type,'Transform'),icon={'MORPH':'MOD_ARRAY','COLOR':'MATERIAL','BEND':'MOD_SIMPLEDEFORM','TWIST':'MOD_SIMPLEDEFORM','BULGE':'MOD_SIMPLEDEFORM','TAPER':'MOD_SIMPLEDEFORM','SHEAR':'MOD_SIMPLEDEFORM','SIM':'PHYSICS','GROW':'KEYFRAME_HLT','TRACK':'CON_TRACKTO','STICKY':'MOD_SHRINKWRAP','FOLLOW':'MOD_SHRINKWRAP'}.get(item.layer_type,'ORIENTATION_LOCAL'))
    detail.prop(item,'name',text='Name')
    if not item.enabled:detail.label(text='Turned off · click the eye in the Stack',icon='INFO')
    detail.prop(item,'strength',slider=True)
    if item.layer_type=='SIM':
        note(detail,'Fields decide which clones simulate: inside = free and tumbling, outside = held in place. Also controls which parts of Cloth / Soft Body stay pinned.')
    elif item.layer_type=='GROW':
        note(detail,'Clones appear where the Fields reach them (value above half). With Clone Dynamics on they pop in and shove their neighbours. Animate a Field to grow the cluster.')
    if item.layer_type=='COLOR':
        detail.prop(item,'material_mode',text='Mode')
        if item.material_mode=='GRADIENT':
            from . import materials
            ramp=materials.gradient_ramp(item.gradient_material)
            if ramp:
                note(detail,'Field value 0 = left, 1 = right. Click + to add a colour.')
                detail.template_color_ramp(ramp,'color_ramp',expand=True)
            else:note(detail,'Click Apply Changes to create the gradient.')
            detail.prop(item,'from_material',text='Only on')
        else:
            detail.prop(item,'from_material',text='From');detail.prop(item,'target_material')
        if item.material_mode=='SWITCH':detail.prop(item,'material_threshold',slider=True)

        if item.material_warning:note(detail,item.material_warning)
        note(detail,'Click Apply Changes and Refresh Material Mix.')
        op=detail.operator('studio_fields.apply_changes',text='Refresh Material Mix',icon='FILE_REFRESH');op.object_name=obj.name
    elif item.layer_type in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
        if item.layer_type in {'BULGE','TAPER','SHEAR'}:
            detail.prop(item,'deform_strength',text='Shape Strength');detail.prop(item,'deform_curvature',slider=True);detail.prop(item,'deform_fillet')
            if item.layer_type=='SHEAR':detail.prop(item,'deform_direction')
        else:detail.prop(item,'deform_angle',text='Bend amount' if item.layer_type=='BEND' else 'Twist amount')
        detail.prop(item,'deform_space')
        detail.prop(item,'deform_axis');detail.prop(item,'deform_length')
        draw_axes(detail,item,'deform_origin','Root position')
        detail.prop(item,'deform_limited')
        if item.layer_type=='BEND':detail.prop(item,'deform_direction');detail.prop(item,'deform_keep_length')
        detail.label(text="Per-clone deformation, in each clone's local space" if item.deform_space=='CLONE' else 'Whole-cloner mesh deformation',icon='MESH_DATA')
    elif item.layer_type=='TRACK':
        detail.prop(item,'track_target')
        if item.track_target is None:note(detail,'Pick an object for the clones to follow. An Empty works well; move or animate it.')
        elif engine.source_cycle(obj,item.track_target):note(detail,'This object depends on the cloner, which would make a loop. Choose another target.')
        col=detail.column(align=True)
        col.prop(item,'track_look',slider=True);col.prop(item,'track_axis');col.prop(item,'track_pivot')
        col=detail.column(align=True)
        col.prop(item,'track_pull',slider=True);col.prop(item,'track_gap');col.prop(item,'track_scale')
        detail.prop(item,'track_as_field',icon='OUTLINER_OB_FORCE_FIELD')
        if item.track_as_field:
            note(detail,'Clones inside Near get the full offsets, easing out to nothing at Far.')
            for key,label in [('translation','Position'),('rotation','Rotation'),('scale_factor','Scale (1 = same size, 0 = vanish)')]:
                box=section(detail,'track_'+key,label)
                if box:draw_axes(box,item,key,label)
        fall=section(detail,'track_falloff','Distance falloff')
        if fall:
            if not item.track_as_field:fall.prop(item,'track_falloff',text='Only clones near the target react')
            sub=fall.column(align=True);sub.active=item.track_falloff or item.track_as_field
            sub.prop(item,'track_near');sub.prop(item,'track_far');sub.prop(item,'track_invert')
    elif item.layer_type in {'STICKY','FOLLOW'}:
        sticky=item.layer_type=='STICKY'
        detail.prop(item,'surface_target')
        if item.surface_target is None:
            note(detail,'Pick a mesh for the clones to '+('stick to' if sticky else 'follow')+'. Animated and deformed meshes work too.')
        elif item.surface_target.type!='MESH':
            detail.label(text='Surface layers sample mesh geometry. Pick a mesh object.',icon='ERROR')
        elif engine.source_cycle(obj,item.surface_target):
            note(detail,'This object depends on the cloner, which would make a loop. Choose another target.')
        col=detail.column(align=True)
        col.prop(item,'surface_mode')
        col.prop(item,'surface_offset')
        col.prop(item,'surface_reach')
        if item.surface_mode=='FACES':col.prop(item,'surface_outside')
        else:note(detail,'Edges samples the nearest edge instead of the nearest face.')
        box=section(detail,'surface_align','Orientation')
        if box:
            box.prop(item,'surface_align',slider=True)
            sub=box.column(align=True);sub.active=item.surface_align>0
            sub.prop(item,'surface_axis')
        note(detail,'Every clone snaps to the closest point on the surface.' if sticky else 'Clones keep the surface shape, hovering Offset away from it.')
    elif item.layer_type=='MORPH':
        detail.prop(item,'clone_mode',text='Target')
        mode=item.clone_mode
        if mode in {'GRID','HONEYCOMB'}:
            detail.prop(item,'count_x',text='Columns')
            detail.prop(item,'count_y',text='Rows / slice')
            draw_axes(detail,item,'grid_step','Spacing XYZ')
            detail.prop(item,'spacing')
            detail.prop(item,'clone_centered')
            note(detail,'Rows / slices fill automatically. Last row may be partial.')
        elif mode=='LINEAR':
            draw_axes(detail,item,'line_step','Step XYZ');detail.prop(item,'clone_centered')
        elif mode=='CURVE':
            detail.prop(item,'curve_object');detail.prop(item,'curve_start',slider=True);detail.prop(item,'curve_end',slider=True)
            detail.prop(item,'curve_offset');detail.prop(item,'curve_loop');detail.prop(item,'curve_align')
        else:
            detail.prop(item,'radial_radius');detail.prop(item,'radial_axis',text='Plane')
            detail.prop(item,'radial_start');detail.prop(item,'radial_sweep')
            detail.prop(item,'radial_endpoint');detail.prop(item,'radial_orient')
        detail.label(text=f'{s.clone_total:,} clones · count follows base',icon='LINKED')
        if item.strength==0:note(detail,'Strength 0: unchanged. Animate to 1 to reach the target.')
    else:
        draw_random(detail,item)
        for key,label in [('translation','Position'),('rotation','Rotation'),('scale_factor','Scale (1 = same size, 0 = vanish)')]:
            sub=section(detail,'layer_'+key,label)
            if sub:
                draw_axes(sub,item,key,label)
                if key=='rotation':sub.prop(item,'rotation_space')


def tabs(layout,s,prop,groups):
    for group in groups:
        row=layout.row(align=True);row.scale_y=1.25
        for value,label in group:row.prop_enum(s,prop,value,text=label)
    layout.separator(factor=.4)


def draw_dynacurve(layout,context,obj):
    s=obj.sf
    tabs(layout,s,'ui_dyna_tab',[[('MODE','Mode'),('SHAPE','Shape'),('LAYOUT','Layout')],[('OUTPUT','Output'),('GROWTH','Growth'),('MOTION','Motion')],[('FIELDS','Fields')]])
    draw_mask_bar(layout,context,obj)
    if obj.get('sf_dyna_error'):
        error=layout.box();error.alert=True;note(error,obj['sf_dyna_error']+' Fix and Apply again.')
    tab=s.ui_dyna_tab
    if tab=='FIELDS':return
    content=section(layout,'dyna_'+tab.lower(),{'MODE':'Generator','SHAPE':'Curve Shape','LAYOUT':'Distribution','OUTPUT':'Geometry Output','GROWTH':'Growth Range','MOTION':'Motion' }[tab])
    if content is None:return
    layout=content
    if tab=='MODE':
        layout.prop(s,'dyna_mode',text='Type')
        if s.dyna_mode=='SIMPLE':
            layout.prop(s,'dyna_segments');layout.prop(s,'dyna_length')
        elif s.dyna_mode=='SPLINE':
            layout.prop(s,'dyna_source',text='Curve')
            if not s.dyna_source:layout.label(text='Choose a source Curve, then Apply.',icon='INFO')
        else:
            layout.menu('SF_MT_turtle_presets',text='Turtle Presets',icon='PRESET')
            layout.prop(s,'dyna_axiom',text='Program');layout.prop(s,'dyna_rules')
            layout.prop(s,'dyna_iterations');layout.prop(s,'dyna_turtle_step');layout.prop(s,'dyna_turtle_angle')
            note(layout,'F draws · f skips · [ ] branch')
        layout.prop(s,'dyna_steps',text='Points / strand')
    elif tab=='SHAPE':
        if s.dyna_mode=='SIMPLE':
            layout.prop(s,'dyna_bend',text='Bend amount');layout.prop(s,'dyna_bend_direction',text='Direction')
            row=layout.row(align=True)
            for kind,label in [('FLAT','Flat'),('RISE','Rise'),('FOLD','Fold back')]:row.operator('studio_fields.dyna_shape_preset',text=label).preset=kind
            layout.separator(factor=.5);layout.prop(s,'dyna_curl');layout.prop(s,'dyna_twist')
            sub=fold(layout,s,'ui_dyna_blend','Shape A → B')
            if sub:
                sub.prop(s,'dyna_blend',text='Blend',slider=True)
                for key in ('length_b','bend_b','bend_direction_b','curl_b','twist_b'):sub.prop(s,'dyna_'+key)
        else:note(layout,'Shape follows your source curve or Turtle program. Edit it in Mode.')
    elif tab=='LAYOUT':
        if s.dyna_mode=='SIMPLE':
            layout.prop(s,'dyna_spacing',text='Uniform spacing')
            draw_axes(layout,s,'dyna_spread','Strand spread')
            draw_axes(layout,s,'dyna_rotation','Base rotation')
            box=fold(layout,s,'ui_dyna_distribution','Advanced root offsets')
            if box:draw_axes(box,s,'dyna_root_step','Per-strand step')
        else:note(layout,'Layout follows the source splines. Use Simple for distributed strands.')
    elif tab=='OUTPUT':
        layout.prop(s,'dyna_output',text='Display')
        if s.dyna_output=='WRAP':
            layout.prop(s,'dyna_mesh',text='Source mesh');layout.prop(s,'dyna_wrap_axis',text='Long axis')
            layout.prop(s,'dyna_fit');layout.prop(s,'dyna_wrap_offset',text='Offset')
            source_box=section(layout,'dyna_wrap_source_visibility','Source Visibility')
            if source_box:
                source_box.prop(s,'manage_source')
                source_box.operator('studio_fields.restore_source',text='Hide Wrap Source' if not s.manage_source else 'Show Wrap Source',icon='HIDE_ON' if not s.manage_source else 'HIDE_OFF')
        elif s.dyna_output!='CURVE':
            layout.prop(s,'dyna_width');layout.prop(s,'dyna_roll')
            if s.dyna_output=='TUBE':layout.prop(s,'dyna_sides')
            if s.dyna_output in {'TUBE','RIBBON'}:layout.prop(s,'dyna_material')
            shape=fold(layout,s,'ui_dyna_profile','Width profile')
            if shape and s.group and s.group.nodes.get('DYNA_WIDTH_PROFILE'):shape.template_curve_mapping(s.group.nodes['DYNA_WIDTH_PROFILE'],'mapping')
        else:layout.label(text='Curve display · no mesh profile',icon='CURVE_DATA')
    elif tab=='GROWTH':
        layout.prop(s,'dyna_start');layout.prop(s,'dyna_end');layout.prop(s,'dyna_offset')
        layout.separator(factor=.5);layout.prop(s,'dyna_restrict');layout.prop(s,'dyna_separate')
    else:
        wind=section(layout,'dyna_wind','Wind')
        if wind:draw_axes(wind,s,'dyna_wind','Wind Offset')
        noise=section(layout,'dyna_noise','Turbulence')
        if noise:
            for key in ('dyna_noise','dyna_noise_scale','dyna_speed','dyna_phase','dyna_root_pin'):noise.prop(s,key)
        if s.effects:layout.prop(s.effects[0],'strength',text='Strength',slider=True)
        layout.label(text='Procedural motion · not physics',icon='INFO')
    layout.separator(factor=.7)
    row=layout.row(align=True);row.scale_y=1.15
    op=row.operator('studio_fields.apply_changes',text='Apply Changes',icon='FILE_REFRESH');op.object_name=obj.name
    row.operator('studio_fields.duplicate',text='',icon='DUPLICATE')


def bend_for_target(obj):
    if obj:
        return next((m.node_group.get('sf_bend_controller') for m in obj.modifiers if m.type=='NODES' and m.node_group and m.node_group.get('sf_bend_controller')),None)
    return None


DEFORMERS={'BEND','TWIST','BULGE','TAPER','SHEAR'}


def draw_display(layout,context,obj):
    s=obj.sf
    box=section(layout,'display_guides','Viewport')
    if box:
        box.prop(s,'show_guides',text='Show Guides')
        if s.kind in DEFORMERS:box.prop(s,'show_handles')
        if s.kind=='CLONER':box.prop(s,'preview',text='Colour by Influence')
        if s.kind in {'FIELD','CLONER','DYNACURVE'}:box.operator('studio_fields.duplicate',text='Duplicate',icon='DUPLICATE')
    if s.kind=='FIELD':from . import field_preview;field_preview.draw_panel(layout,obj)
    box=section(layout,'object_transform','Transform',True)
    if box:
        for key,label in [('location','Position'),('rotation_euler','Rotation'),('scale','Scale')]:draw_axes(box,obj,key,label)
    box=section(layout,'maintenance','Maintenance',True)
    if box:
        box.prop(context.window_manager,'sf_auto_apply')
        row=box.row(align=True)
        row.operator('studio_fields.apply_changes',text='Rebuild',icon='FILE_REFRESH').object_name=obj.name
        row.operator('studio_fields.cleanup_nodes',text='Clean Up',icon='BRUSH_DATA')
        box.operator('studio_fields.rebuild',text='Rebuild Everything',icon='FILE_REFRESH')


def draw_cloner_layout(layout,context,obj):
    s=obj.sf
    box=section(layout,'cloner_source','Source')
    if box:
        box.prop(s,'source',text='Clone')
        if s.source:
            row=box.row(align=True);row.prop(s,'manage_source',text='Hide Original',toggle=True,icon='HIDE_ON' if s.manage_source else 'HIDE_OFF')
            if s.source and s.source.type=='MESH':row.operator_menu_enum('studio_fields.add_bend','kind',text='Deform Source',icon='MOD_SIMPLEDEFORM')
        else:box.prop(s,'cube_size',text='Guide Size' if s.wire_placeholder else 'Cube Size')
    box=section(layout,'cloner_distribution','Distribution')
    if box:
        box.prop(s,'clone_mode',text='Pattern')
        if s.clone_mode in {'GRID','HONEYCOMB'}:
            row=box.row(align=True)
            for a in 'xyz':row.prop(s,'count_'+a,text=a.upper())
        elif s.clone_mode=='FRACTURE':
            draw_fracture(box,s)
        else:box.prop(s,'clone_count')
        if s.clone_mode!='FRACTURE':box.label(text=f'{s.clone_total:,} clone'+('' if s.clone_total==1 else 's'),icon='INFO')
        if s.clone_mode in {'GRID','HONEYCOMB'} and s.count_x*s.count_y*s.count_z>100000:box.label(text='Capped at 100,000 clones',icon='ERROR')
    box=section(layout,'cloner_spacing','Spacing & Orientation')
    if box:
        if s.clone_mode in {'GRID','HONEYCOMB'}:
            draw_axes(box,s,'grid_step','Spacing');box.prop(s,'spacing',text='Overall Spacing')
            draw_start_from(box,s,'line_start','line_anchor','Centred: animating the counts grows the grid out of the middle. Start puts the first corner on the origin and fills +X, then +Y, then +Z.')
        elif s.clone_mode=='LINEAR':
            draw_axes(box,s,'line_step','Step')
            draw_start_from(box,s,'line_start','line_anchor','Centred: animating Count grows the row out of the middle. Pick Start or End to grow it from one end.')
        elif s.clone_mode=='CURVE':
            box.prop(s,'curve_object')
            if s.curve_object is None:note(box,'Pick a curve. Any Bezier or NURBS curve works, open or closed.')
            col=box.column(align=True);col.prop(s,'curve_start',slider=True);col.prop(s,'curve_end',slider=True)
            box.label(text='Start from');box.row(align=True).prop(s,'curve_from',expand=True)
            if s.curve_from!='SPREAD':box.prop(s,'curve_gap',slider=True)
            box.prop(s,'curve_offset')
            box.prop(s,'curve_loop');box.prop(s,'curve_align')
            if s.curve_align:box.prop(s,'curve_twist')
        else:
            for key in ('radial_radius','radial_axis','radial_start','radial_sweep','radial_endpoint','radial_orient'):box.prop(s,key)
            draw_start_from(box,s,'radial_from','radial_anchor','Centred: the ring sits around the cloner\'s origin. Start or End puts that clone on the origin instead.')
    box=section(layout,'cloner_animate','Animate')
    if box:
        box.prop(s,'animate')
        col=box.column(align=True);col.active=s.animate
        if s.clone_mode=='CURVE':col.prop(s,'curve_speed',text='Speed (along curve)')
        col.prop(s,'anim_spin');col.prop(s,'anim_seed')
        if not s.animate:note(box,'Off: clones only move with keyframes and Fields.')
    from . import timeoffset
    timeoffset.draw_cloner(layout,obj)
    box=section(layout,'cloner_materials','Per-Clone Materials',True)
    if box:
        note(box,'Every clone carries sf_index (0, 1, 2…) and sf_random (0–1). Read them with a shader Attribute node set to Instancer.')
        box.prop(s,'clone_seed')
        op=box.operator('studio_fields.multi_image_material',text='Multi-Image Material…',icon='IMAGE_DATA');op.object_name=obj.name
    box=section(layout,'cloner_nest','Nest',True)
    if box:box.menu('SF_MT_cloners',text='Clone This Cloner',icon='MOD_ARRAY')


def draw_start_from(box,s,prop,anchor,centre_note):
    box.label(text='Start from');box.row(align=True).prop(s,prop,expand=True)
    mode=getattr(s,prop)
    if mode=='CUSTOM':box.prop(s,anchor,slider=True)
    if mode=='CENTER':note(box,centre_note)


def draw_field_shape(layout,context,obj):
    s=obj.sf
    box=section(layout,'field_shape','Shape')
    if box:
        box.prop(s,'shape',text='Type')
        if s.shape=='NOISE':box.prop(s,'noise_scale');box.prop(s,'noise_phase')
        elif s.shape=='RANDOM':box.prop(s,'random_seed')
        elif s.shape=='ATTRIBUTE':
            box.prop(s,'attribute_name')
            note(box,'Reads a map from the object being affected. Moving this Field does nothing.')
        else:
            if s.shape=='LINEAR':
                row=box.row(align=True);row.prop(s,'use_ramp_length',text='Ramp Length',toggle=True)
                if s.use_ramp_length:row.prop(s,'ramp_length',text='')
                else:row.prop(s,'softness',slider=True)
                sx=abs(obj.matrix_world.to_scale().x)
                length=s.ramp_length if s.use_ramp_length else 2.0*s.softness*sx
                note(box,f'Zero at the +X face ({sx:.2f} from the centre). Full {length:.2f} back toward −X.')
            else:box.prop(s,'softness',slider=True)
            box.prop(s,'falloff')
            from . import field_preview;field_preview.draw_strip(box,obj)
        row=box.row(align=True);row.prop(s,'strength',slider=True);row.prop(s,'invert',toggle=True,icon='ARROW_LEFTRIGHT',text='')
    box=section(layout,'field_remap','Remap',True)
    if box and s.group and s.group.nodes.get('SF_REMAP'):box.template_curve_mapping(s.group.nodes['SF_REMAP'],'mapping')
    users=[o for o in bpy.data.objects if o.sf.kind not in {'NONE','FIELD'} and any(l.field==obj for e in o.sf.effects for l in e.fields)]
    box=section(layout,'field_users','Used By')
    if box:
        if not users:note(box,'Not used yet. Select a tool, open its Fields tab and choose Use Existing Field.')
        for owner in users:
            from .panel import KIND_ICON
            box.operator('studio_fields.select_owner',text=owner.name,**iv(KIND_ICON.get(owner.sf.kind,'OBJECT_DATA'))).object_name=owner.name


def draw_tool_targets(layout,obj):
    s=obj.sf
    box=section(layout,'deformer_targets','Attached Objects')
    if not box:return
    if s.kind=='CONFORM':
        from . import conform
        targets=conform.targets(obj);detach='studio_fields.detach_conform';attach='studio_fields.attach_conform';remove='studio_fields.remove_conform'
    else:
        from . import bend
        targets=bend.targets(obj);detach='studio_fields.detach_bend';attach='studio_fields.attach_bend';remove='studio_fields.remove_bend'
    for target,mod in targets:
        row=box.row(align=True);row.operator('studio_fields.select_owner',text=target.name).object_name=target.name
        op=row.operator(detach,text='',icon='X');op.target_name=target.name;op.controller_name=obj.name
    box.operator(attach,text='Attach Selected Objects',icon='ADD')
    op=box.operator(remove,text='Remove Tool · Keep Objects',icon='TRASH')
    if s.kind=='CONFORM':op.controller_name=obj.name


def draw_toolkit(layout,context):
    from . import panel, stack
    layout.use_property_split=False;layout.use_property_decorate=True
    try:stack.draw(layout,context)
    except Exception as exc:layout.label(text='Stack unavailable: '+str(exc),icon='ERROR')
    from . import simulations
    hidden=simulations.focus(context)
    if hidden is not None:
        box=layout.box();box.label(text=hidden.name+'  (hidden source · edited here)',icon='HIDE_ON')
        simulations.draw_mesh(layout,hidden);return
    obj=editor_object(context)
    if obj is None or obj.sf.kind=='NONE':
        panel.chips(layout,context,None)
        panel.create(layout,context)
        return
    s=obj.sf
    panel.header(layout,context,obj)
    panel.chips(layout,context,obj)
    if s.kind=='DYNACURVE':draw_dynacurve(layout,context,obj);return
    if s.kind in DEFORMERS:draw_deformer(layout,context,obj);return
    prop,items=panel.TABS[s.kind]
    panel.tab_bar(layout,s,prop,items)
    tab=getattr(s,prop)
    if tab=='FIELDS':
        if s.kind=='CLONER':draw_cloner_effectors(layout,context,obj);return
        if s.kind=='EMITTER':
            if s.active_effect!=0:
                layout.operator('studio_fields.pmod_select',text='Edit Birth Fields',icon='MOD_VERTEX_WEIGHT').index=0;return
            note(layout,'Where particles are born. Each Modifier has its own Fields in the Modifiers tab.')
        draw_mask_bar(layout,context,obj);return
    if tab=='DISPLAY':
        if s.kind=='EMITTER':
            from . import particles;particles.draw_display(layout,obj)
        draw_display(layout,context,obj);return
    k=s.kind
    if k=='CLONER':
        if tab=='LAYOUT':draw_cloner_layout(layout,context,obj)
        elif tab=='LAYERS':
            from .panel import selected_tool
            tool=selected_tool(obj)
            if tool is None:note(layout,'Click a tool in the Stack to edit it.')
            else:
                draw_effects(layout,context)
                fields=section(layout,'tool_fields','Fields')
                if fields:draw_mask_bar(fields,context,obj,force=True)
        elif tab=='DYNAMICS':
            from . import simulations;simulations.draw_cloner(layout,context,obj)
    elif k=='FIELD':
        if tab=='SHAPE':draw_field_shape(layout,context,obj)
        elif tab=='DYNAMICS':
            from . import forces;forces.draw_force(layout,obj)
    elif k=='EMITTER':
        from . import particles
        if tab=='SHAPE':particles.draw(layout,context,obj)
        elif tab=='DYNAMICS':particles.draw_dynamics(layout,obj);panel.sim_footer(layout)
    elif k=='DISSOLVE':
        from . import dissolve
        if tab=='SHAPE':dissolve.draw(layout,context,obj)
        elif tab=='DYNAMICS':dissolve.draw_dynamics(layout,obj)
        elif tab=='TARGETS':dissolve.draw_targets(layout,obj)
    elif k=='WEIGHTMAP':
        from . import weightmap
        if tab=='SHAPE':weightmap.draw_settings(layout,obj)
        elif tab=='DYNAMICS':weightmap.draw_physics(layout,obj)
        elif tab=='TARGETS':weightmap.draw_targets(layout,obj)
    elif k=='CONFORM':
        if tab=='SHAPE':
            box=section(layout,'conform_surface','Surface')
            if box:box.prop(s,'conform_target');box.prop(s,'conform_strength',slider=True);box.prop(s,'conform_offset')
        elif tab=='TARGETS':draw_tool_targets(layout,obj)
    elif k=='EFFECTOR':
        if tab=='SHAPE':draw_effector(layout,context,obj)
    elif k=='PMODIFIER':
        from . import particles
        if tab=='SHAPE':particles.draw_modifier_object(layout,context,obj)
    elif k=='POSEMORPH':
        from . import posemorph
        if tab=='SHAPE':posemorph.draw(layout,obj)
        elif tab=='TARGETS':posemorph.draw_targets(layout,obj)



class SF_PT_sidebar(bpy.types.Panel):
    bl_label='Studio Fields'
    bl_idname='SF_PT_sidebar'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Studio Fields'
    def draw(self,context):draw_toolkit(self.layout,context)

class SF_PT_modifier_properties(bpy.types.Panel):
    bl_label='Studio Fields'
    bl_idname='SF_PT_modifier_properties'
    bl_space_type='PROPERTIES'
    bl_region_type='WINDOW'
    bl_context='modifier'
    bl_order=-1000
    @classmethod
    def poll(cls,context):return wants_modifier_panel(context.object)
    def draw_header_preset(self,context):
        obj=context.object
        if obj is not None and obj.get('sf_panel') and not _uses_studio_fields(obj):
            self.layout.operator('studio_fields.show_panel',text='',icon='X',emboss=False).hide=True
    def draw(self,context):draw_toolkit(self.layout,context)


def _uses_studio_fields(obj):
    """The object is a Studio Fields object, or a Studio Fields tool acts on it."""
    if obj.sf.kind!='NONE':return True
    return any(m.type=='NODES' and m.node_group is not None and m.node_group.get('studio_fields') for m in obj.modifiers)


def wants_modifier_panel(obj):
    """Only where it's relevant: Studio Fields objects, objects a tool acts on, or objects where
    Studio Fields was picked from Add Modifier. Plain objects stay uncluttered."""
    if obj is None or obj.type not in {'MESH','CURVE'}:return False
    return bool(obj.get('sf_panel')) or _uses_studio_fields(obj)


class SF_OT_show_panel(bpy.types.Operator):
    bl_idname='studio_fields.show_panel';bl_label='Studio Fields';bl_options={'UNDO'}
    bl_description='Show Studio Fields for this object in the Modifier tab: clone it, deform it, emit particles from it and more'
    hide:BoolProperty(default=False)
    def execute(self,context):
        obj=context.object
        if obj is None:return {'CANCELLED'}
        obj['sf_panel']=not self.hide
        for a in context.screen.areas:a.tag_redraw()
        return {'FINISHED'}


class SF_OT_use_deformer(bpy.types.Operator):
    """Put a deformer that already exists on the selected meshes too: one deformer, many objects."""
    bl_idname='studio_fields.use_deformer';bl_label='Use Existing Deformer'
    bl_description='Add this deformer to the selected meshes as well. It stays one deformer: change it once, every mesh follows'
    bl_options={'REGISTER','UNDO'}
    controller:StringProperty()
    def execute(self,context):
        from . import bend
        ctrl=bpy.data.objects.get(self.controller)
        if ctrl is None or ctrl.sf.kind not in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:return {'CANCELLED'}
        have={o for o,m in bend.targets(ctrl) if not m.node_group.get('sf_inherited')}
        meshes=[o for o in {*context.selected_objects,context.object} if o is not None and o.type=='MESH' and o.is_editable
                and o.sf.kind=='NONE' and 'sf_cage_owner' not in o and o not in have]
        if not meshes:self.report({'WARNING'},'Select the meshes to add it to');return {'CANCELLED'}
        for o in meshes:
            inherited=next((m for t,m in bend.targets(ctrl) if t==o),None)
            if inherited is not None:o.modifiers.remove(inherited)  # now added by hand instead
            mod=bend.build(o,ctrl);o.modifiers.active=mod
        self.report({'INFO'},f'{ctrl.name} now also deforms {len(meshes)} more object'+('s' if len(meshes)!=1 else ''))
        return {'FINISHED'}


class SF_MT_modifier_add(bpy.types.Menu):
    """Studio Fields deformers as ordinary steps of the modifier stack: they go to the bottom,
    after whatever is already there (Subdivision, Bevel...), and the mesh stays selected."""
    bl_label='Studio Fields';bl_idname='SF_MT_modifier_add';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        L=self.layout
        for kind,label in [('BEND','Bend'),('TWIST','Twist'),('BULGE','Bulge'),('TAPER','Taper'),('SHEAR','Shear')]:
            op=L.operator('studio_fields.add_bend',text=label,**iv(kind));op.kind=kind;op.in_stack=True
        existing=[o for o in context.scene.objects if o.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'}]
        if existing:
            L.separator();L.label(text='Use Existing')
            for c in existing[:24]:L.operator('studio_fields.use_deformer',text=c.name,**iv(c.sf.kind)).controller=c.name
        L.separator()
        L.operator('studio_fields.show_panel',text='Studio Fields Panel',**iv('FIELDS')).hide=False


def add_modifier_menu(self,context):
    obj=context.object
    if obj is None or obj.type not in {'MESH','CURVE'}:return
    self.layout.separator()
    self.layout.menu('SF_MT_modifier_add',**iv('FIELDS'))

class SF_MT_fields(bpy.types.Menu):
    bl_label='Fields';bl_idname='SF_MT_fields';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        for shape,label,_ in SHAPES:self.layout.operator('studio_fields.add_field',text=label,icon_value=icon(shape)).shape=shape

class SF_MT_cloners(bpy.types.Menu):
    bl_label='Cloner';bl_idname='SF_MT_cloners';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        for mode,label in [('LINEAR','Linear'),('RADIAL','Radial'),('GRID','Grid'),('HONEYCOMB','Honeycomb'),('CURVE','Curve'),('FRACTURE','Fracture')]:self.layout.operator('studio_fields.add_grid',text=label,icon_value=icon('RADIAL' if mode=='RADIAL' else 'GRID')).layout=mode

class SF_MT_deformers(bpy.types.Menu):
    bl_label='Deformers';bl_idname='SF_MT_deformers';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        for kind,label in [('BEND','Bend'),('TWIST','Twist'),('BULGE','Bulge'),('TAPER','Taper'),('SHEAR','Shear')]:self.layout.operator('studio_fields.add_bend',text=label,icon_value=icon(kind)).kind=kind
        self.layout.operator('studio_fields.add_conform',text='Conform to Shape',icon_value=icon('CONFORM'))
        self.layout.operator('studio_fields.add_posemorph',text='Pose Morph',icon='SHAPEKEY_DATA')
        self.layout.operator('studio_fields.add_weight_map',text='Weight Map',icon_value=icon('WEIGHTMAP'))
        self.layout.operator('studio_fields.add_dissolve',text='Dissolve',icon_value=icon('DISSOLVE'))
        existing=[o for o in context.scene.objects if o.sf.kind in DEFORMERS] if context.scene else []
        obj=context.object
        if existing and obj is not None and obj.type=='MESH' and obj.sf.kind=='NONE':
            # The same deformer on this mesh too: one deformer, many objects.
            self.layout.separator();self.layout.label(text='Use Existing')
            for c in existing[:24]:self.layout.operator('studio_fields.use_deformer',text=c.name,icon_value=icon(c.sf.kind)).controller=c.name
        self.layout.separator()
        for kind,label in [('BEND','Bend demo'),('TWIST','Twist demo'),('BULGE','Bulge demo'),('TAPER','Taper demo'),('SHEAR','Shear demo')]:self.layout.operator('studio_fields.bend_demo',text=label,icon='PLAY').kind=kind

class SF_MT_add(bpy.types.Menu):
    bl_label='Studio Fields';bl_idname='SF_MT_add'
    def draw(self,context):
        self.layout.operator('studio_fields.add_dynacurve',text='DynaCurve · Dynamic Curves',icon='CURVE_DATA')
        self.layout.menu('SF_MT_cloners',icon_value=icon('GRID'));self.layout.menu('SF_MT_fields',icon_value=icon('FIELDS'));self.layout.menu('SF_MT_deformers',icon_value=icon('BEND'))
        self.layout.operator('studio_fields.create_demo',text='Fields demo',icon='PLAY')


def draw_topbar(self,context):self.layout.operator('studio_fields.toggle_shelf',text='Studio Fields',icon_value=icon('FIELDS'))
def add_menu(self,context):self.layout.menu('SF_MT_add',icon_value=icon('FIELDS'))


class SF_OT_dyna_shape_preset(bpy.types.Operator):
    bl_idname='studio_fields.dyna_shape_preset'
    bl_label='Set Curve Bend'
    bl_description='Change bend amount/direction only; preserve strand layout and source mesh'
    bl_options={'UNDO'}
    preset:EnumProperty(items=[('FLAT','Flat',''),('RISE','Rise',''),('FOLD','Fold back','')])
    @classmethod
    def poll(cls,context):return context.object is not None and context.object.sf.kind=='DYNACURVE' and context.object.sf.dyna_mode=='SIMPLE'
    def execute(self,context):
        import math
        s=context.object.sf;s.dyna_bend={'FLAT':0,'RISE':-math.pi/2,'FOLD':-math.pi}[self.preset];s.dyna_bend_direction=0
        return {'FINISHED'}

class SF_OT_restore_source(bpy.types.Operator):
    bl_idname='studio_fields.restore_source'
    bl_label='Show / Hide Source'
    bl_description='Toggle the source: show it in its own collections again, or hide it in the Studio Fields Sources collection. Same as the Hide Original switch'
    bl_options={'UNDO'}
    object_name:StringProperty(name='Owner',description='Cloner or DynaCurve, by name. Empty: the active one',options={'SKIP_SAVE'})
    action:EnumProperty(items=[('TOGGLE','Toggle',''),('SHOW','Show',''),('HIDE','Hide','')],default='TOGGLE',options={'SKIP_SAVE'})
    @classmethod
    def poll(cls,context):return True
    def execute(self,context):
        from . import scene_tools
        obj=bpy.data.objects.get(self.object_name) if self.object_name else effect_owner(context)
        if obj is None or not ((obj.sf.kind=='CLONER' and obj.sf.source is not None) or (obj.sf.kind=='DYNACURVE' and obj.sf.dyna_mesh is not None)):
            self.report({'ERROR'},'Choose a cloner or DynaCurve with a source');return {'CANCELLED'}
        source=obj.sf.dyna_mesh if obj.sf.kind=='DYNACURVE' else obj.sf.source
        hide={'TOGGLE':not obj.sf.manage_source,'SHOW':False,'HIDE':True}[self.action]
        obj.sf.manage_source=hide  # its update repeats this on a timer; both steps are idempotent
        if hide:scene_tools.organize(source,context.scene,context.view_layer)
        elif not scene_tools.restore(source,context.scene,context.view_layer):
            try:source.hide_set(False)
            except RuntimeError:pass
            source.hide_render=False
        return {'FINISHED'}

class SF_OT_cleanup_nodes(bpy.types.Operator):
    bl_idname='studio_fields.cleanup_nodes'
    bl_label='Clean Unused Managed Nodes'
    bl_description='Remove unused Studio Fields-owned support data only; preserve user data and shared groups'
    bl_options={'UNDO'}
    def execute(self,context):
        from . import maintenance
        obj=editor_object(context)
        if obj:maintenance.cleanup(obj)
        return {'FINISHED'}

CLASSES=(SF_OT_add_effector,SF_OT_link_effector,SF_OT_unlink_effector,SF_OT_effector_to_selected,SF_OT_convert_to_effectors,SF_MT_effectors_new,SF_MT_effectors_link,SF_OT_detach_conform,SF_OT_fit_boundary,SF_OT_add_conform,SF_OT_attach_conform,SF_OT_remove_conform,SF_OT_mask_layer,SF_MT_mask_layers,SF_OT_follow_deformer,SF_OT_dyna_shape_preset,SF_OT_restore_source,SF_OT_cleanup_nodes,SF_OT_turtle_preset,SF_MT_turtle_presets,SF_OT_add_dynacurve,SF_OT_sequential_masks,SF_OT_add_field,SF_OT_grid,SF_OT_demo,SF_OT_effect_add,SF_OT_effect_remove,
 SF_OT_effect_move,SF_OT_effect_duplicate,SF_MT_effect_layers,
 SF_OT_layer_add,SF_OT_layer_remove,SF_OT_modifier_add,SF_MT_stack_modifiers,SF_OT_layer_move,SF_OT_rebuild,SF_OT_duplicate,
 SF_OT_apply_changes,SF_OT_select_owner,SF_UL_effects,SF_UL_fields,SF_PT_sidebar,
 SF_PT_modifier_properties,SF_OT_show_panel,SF_OT_use_deformer,SF_MT_modifier_add,SF_MT_fields,SF_MT_cloners,SF_MT_deformers,SF_MT_add)
CLASSES+=(SF_OT_clear_solo,)


def _strip(menu,name):
    """Remove leftovers from earlier loads so reloading never duplicates header buttons."""
    try:funcs=menu._dyn_ui_initialize()
    except Exception:return
    for f in list(funcs):
        if getattr(f,'__name__','')==name and 'studio_fields' in getattr(f,'__module__',''):funcs.remove(f)


def register():
    global PREVIEWS
    if PREVIEWS is not None:
        bpy.utils.previews.remove(PREVIEWS)
    PREVIEWS=bpy.utils.previews.new()
    for shape,_,_ in [('FIELDS','Fields','')]+SHAPES:
        path=Path(__file__).parent/'icons'/(shape.lower()+'.png')
        if path.exists():PREVIEWS.load(shape,str(path),'IMAGE')
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.WindowManager.sf_custom_guides_enabled=BoolProperty(name='Extra guide overlays',default=True)
    _strip(bpy.types.VIEW3D_HT_header,'draw_topbar');_strip(bpy.types.VIEW3D_MT_add,'add_menu')
    bpy.types.VIEW3D_HT_header.prepend(draw_topbar);bpy.types.VIEW3D_MT_add.append(add_menu)
    _strip(bpy.types.OBJECT_MT_modifier_add,'add_modifier_menu');bpy.types.OBJECT_MT_modifier_add.append(add_modifier_menu)


def unregister():
    global PREVIEWS
    bpy.types.VIEW3D_MT_add.remove(add_menu);bpy.types.VIEW3D_HT_header.remove(draw_topbar)
    try:bpy.types.OBJECT_MT_modifier_add.remove(add_modifier_menu)
    except (AttributeError,ValueError):pass
    del bpy.types.WindowManager.sf_custom_guides_enabled
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
    if PREVIEWS is not None:bpy.utils.previews.remove(PREVIEWS);PREVIEWS=None


def draw_fracture(box,s):
    """Fracture: Voronoi Break settings. Every piece is a clone, so effectors and Fields move them."""
    if not s.source or s.source.type!='MESH':box.label(text='Pick a mesh to break in Source',icon='ERROR')
    box.prop(s,'frac_break',text='Voronoi Break',toggle=True,icon='MOD_EXPLODE')
    if not s.frac_break:
        note(box,'Every separate part of the Source is a piece. Use a pre-broken mesh (Cell Fracture, or one made in Houdini).');return
    col=box.column(align=True)
    col.prop(s,'frac_points',text='Points')
    row=col.row(align=True);row.prop(s,'frac_count');row.prop(s,'frac_seed',text='Seed')
    col=box.column(align=True)
    col.prop(s,'frac_noise',slider=True);col.prop(s,'frac_margin')
    row=box.row(align=True);row.prop(s,'frac_damage',slider=True);row.prop(s,'frac_damage_seed',text='Seed')
    box.prop(s,'frac_inner_material',text='Inside')
    box.prop(s,'frac_field',text='Break Field',icon='MOD_VERTEX_WEIGHT')
    header,body=box.panel('studio_fields_fracture_more',default_closed=True)
    header.label(text='Recursion & Cell Shape')
    if body:
        body.prop(s,'frac_recursion')
        if s.frac_recursion:
            col=body.column(align=True);col.prop(s,'frac_rec_count');col.prop(s,'frac_rec_chance',slider=True)
            body.prop(s,'frac_rec_pick')
            if s.frac_rec_pick=='FIELD' and s.frac_field is None:body.label(text='Pick a Break Field',icon='ERROR')
        body.row().prop(s,'frac_scale')
    if s.frac_helper is None and s.source:note(box,'Press Apply Changes to break it.')

def section(layout,key,label,closed=False):
    try:
        header,body=layout.panel('studio_fields_'+key,default_closed=closed)
    except RuntimeError:
        # Popovers and menus can't host layout panels; fall back to a plain box.
        body=layout.box();body.label(text=label)
        return body
    header.label(text=label)
    return body


def draw_deformer(layout,context,obj):
    """Task-first UI shared by sidebar and Modifier Properties for all five tools."""
    from . import bend
    s=obj.sf
    tabs(layout,s,'ui_deformer_tab',[[('SHAPE','Shape'),('FIELDS','Fields')],[('TARGETS','Targets'),('DISPLAY','Display')]])
    if s.ui_deformer_tab=='FIELDS':
        draw_mask_bar(layout,context,obj)
        note(layout,'Field objects can be linked to several deformers. Stack order and blend modes control the combined influence.')
        return
    if s.ui_deformer_tab=='SHAPE':
        box=section(layout,'deform_shape','Deformation')
        if box:
            if s.effects:box.prop(s.effects[0],'enabled',text='Enabled')
            if s.kind in {'BULGE','TAPER','SHEAR'}:
                box.prop(s,'deform_strength',text='Strength')
                if s.kind=='SHEAR':box.prop(s,'bend_direction',text='Direction')
                box.prop(s,'deform_curvature',slider=True)
                box.prop(s,'deform_fillet')
                notes={'BULGE':'Positive expands the middle; negative pinches.','TAPER':'Positive narrows the tip; negative flares it.','SHEAR':'Signed strength slides the tip; Direction sets the plane.'}
                note(box,notes[s.kind])
            else:
                box.prop(s,'bend_angle',text='Angle')
                if s.kind=='BEND':box.prop(s,'bend_direction');box.prop(s,'bend_roll',slider=True);box.prop(s,'bend_keep_length')
            box.prop(s,'bend_mode',text='Bounds')
        if s.kind=='BEND':
            header,box=layout.panel('studio_fields_deform_paper',default_closed=False)
            on=s.paper_preset!='NONE'
            header.operator('studio_fields.paper_toggle',text='',icon='CHECKBOX_HLT' if on else 'CHECKBOX_DEHLT',emboss=False)
            header.label(text='Paper')
            if box:
                grid=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
                for key,label,icon in (('CURL','Curl','MOD_SCREW'),('CORNER','Curl Corner','MOD_CURVE'),('EDGE','Curl Edge','MOD_SIMPLEDEFORM'),('PAGE','Page Turn','FILE_BLANK')):
                    grid.operator('studio_fields.bend_paper',text=label,icon=icon,depress=s.paper_preset==key).preset=key
                if s.paper_preset!='NONE':
                    col=box.column(align=True)
                    if s.paper_preset=='CORNER':col.prop(s,'paper_corner',text='Corner')
                    else:col.prop(s,'paper_edge',text='Spine' if s.paper_preset=='PAGE' else 'Edge')
                    col=box.column(align=True)
                    col.prop(s,'bend_angle',text='Amount')
                    col.prop(s,'paper_reach',text='Band Width' if s.paper_preset=='PAGE' else 'Reach',slider=True)
                    if s.paper_preset!='PAGE':col.prop(s,'paper_radius')
                    else:col.prop(s,'paper_flex',slider=True)
                    col.prop(s,'bend_roll',text='Roll Tightness',slider=True)
                    note(box,'Animate Amount to curl or turn the page. A sheet needs enough subdivisions to bend smoothly.' if s.paper_preset!='PAGE' else 'Animate Amount from 0° to 180° to turn the page over.')
                    note(box,'Click the lit preset again to turn paper off.')
                else:
                    note(box,'Presets for flat sheets: paper, cards, pages. Click one to turn it on, click it again to turn it off.')
        box=section(layout,'deform_bounds','Axis & Cage')
        if box:
            box.prop(s,'bend_alignment',text='Alignment')
            row=box.row(align=True)
            row.operator('studio_fields.fit_bend',text='Fit to Object',icon='FULLSCREEN_ENTER')
            row.operator('studio_fields.fit_boundary',text='Fit All Targets',icon='SHADING_BBOX')
            if s.axis_pending:note(box,'Alignment changed — Apply Changes to refit.')
            box.prop(s,'bend_length',text='Length')
            row=box.row(align=True);row.prop(s,'bend_width',text='Width');row.prop(s,'bend_depth',text='Depth')
            box.prop(s,'bend_boundary_box',text='Show Boundary Box')
        box=section(layout,'deform_advanced','Follow & Rest Pose',True)
        if box:
            box.operator('studio_fields.follow_deformer',text='Follow Controller',depress=s.bend_follow)
            if s.bend_follow:box.operator('studio_fields.follow_deformer',text='Rebind Rest Pose').rebind=True
        attached=list(bend.targets(obj))
        if any(target.type=='MESH' and len(target.data.vertices)<24 and target.sf.kind=='NONE' for target,mod in attached):
            note(layout,'This mesh has few vertices. Add subdivisions before the deformer for a smooth result; source topology is never changed automatically.')
    elif s.ui_deformer_tab=='TARGETS':
        pairs=list(bend.targets(obj))
        layout.label(text=f'{len(pairs)} Attached Object'+('s' if len(pairs)!=1 else ''))
        for target,mod in pairs:
            row=layout.row(align=True)
            inherited=bool(mod.node_group.get('sf_inherited'))
            row.operator('studio_fields.select_owner',text=target.name+('  · child' if inherited else ''),icon='MESH_DATA').object_name=target.name
            if inherited:row.label(text='',icon='LINKED')
            else:op=row.operator('studio_fields.detach_bend',text='',icon='X');op.target_name=target.name;op.controller_name=obj.name
        if not pairs:note(layout,'No targets. Select mesh objects together with this controller to attach them.')
        layout.operator('studio_fields.attach_bend',text='Attach Selected Meshes',icon='ADD')
        layout.prop(s,'deform_children')
        note(layout,'Like Cinema 4D: parent a mesh under a deformed object (Ctrl+P, or drop it onto that object in the Stack) and it is deformed too. Or pick this deformer under Add Modifier › Studio Fields on any mesh.')
        layout.separator();layout.operator('studio_fields.remove_bend',text='Remove Deformer · Keep Objects',icon='TRASH')
    elif s.ui_deformer_tab=='DISPLAY':
        box=section(layout,'deform_display','Viewport')
        if box:
            box.prop(s,'show_handles',text='Interactive Handles');box.prop(s,'show_guides',text='Deformed Cage Guide')
            box.prop(context.window_manager,'sf_custom_guides_enabled',text='Extra Guides')
            note(box,'Orange: amount · Blue: direction · Green: cage length')
        box=section(layout,'deform_transform','Controller Transform',True)
        if box:
            for key,label in [('location','Position'),('rotation_euler','Rotation'),('scale','Scale')]:draw_axes(box,obj,key,label)
        box=section(layout,'deform_maintenance','Maintenance',True)
        if box:
            layout.operator('studio_fields.cleanup_nodes',text='Clean Unused Nodes')
            layout.operator('studio_fields.rebuild',text='Refresh Toolkit Nodes')
    if s.needs_rebuild or s.axis_pending:layout.operator('studio_fields.apply_changes',text='Apply Changes',icon='FILE_REFRESH').object_name=obj.name
