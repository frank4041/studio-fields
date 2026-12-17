# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared panel shell: header, tab bars, 'On this object' chips, Create screen, auto-apply.

Every tool uses the same structure so users learn it once:
    header (what am I editing)  →  chips (other tools on this mesh)  →  tab bar  →  sections
"""
import bpy
from bpy.props import StringProperty


def iv(name):
    from .ui import iv as _iv
    return _iv(name)

from .icons import KIND_ICON  # colour-coded addon icon names
KIND_LABEL={'CLONER':'Cloner','FIELD':'Field','BEND':'Bend','TWIST':'Twist','BULGE':'Bulge','TAPER':'Taper','SHEAR':'Shear','CONFORM':'Conform','POSEMORPH':'Pose Morph','EFFECTOR':'Effector',
    'DYNACURVE':'DynaCurve','WEIGHTMAP':'Weight Map','EMITTER':'Particles','DISSOLVE':'Dissolve','PMODIFIER':'Particle Modifier'}
TABS={
    'CLONER':('ui_cloner_tab',[('LAYOUT','Layout','MESH_GRID'),('FIELDS','Effectors','FORCE_FORCE'),('DISPLAY','Display','HIDE_OFF')]),
    'FIELD':('ui_field_tab',[('SHAPE','Shape','MESH_UVSPHERE'),('DYNAMICS','Dynamics','PHYSICS'),('DISPLAY','Display','HIDE_OFF')]),
    'EMITTER':('ui_deformer_tab',[('SHAPE','Emitter','PARTICLES'),('FIELDS','Fields','MOD_VERTEX_WEIGHT'),('DYNAMICS','Modifiers','MODIFIER'),('DISPLAY','Display','HIDE_OFF')]),
    'DISSOLVE':('ui_deformer_tab',[('SHAPE','Dissolve','MOD_PARTICLE_INSTANCE'),('FIELDS','Fields','MOD_VERTEX_WEIGHT'),('DYNAMICS','Dynamics','PHYSICS'),('TARGETS','Targets','LINKED'),('DISPLAY','Display','HIDE_OFF')]),
    'WEIGHTMAP':('ui_deformer_tab',[('SHAPE','Map','GROUP_VERTEX'),('FIELDS','Fields','MOD_VERTEX_WEIGHT'),('DYNAMICS','Dynamics','PHYSICS'),('TARGETS','Targets','LINKED'),('DISPLAY','Display','HIDE_OFF')]),
    'EFFECTOR':('ui_deformer_tab',[('SHAPE','Effector','FORCE_FORCE'),('FIELDS','Fields','MOD_VERTEX_WEIGHT'),('DISPLAY','Display','HIDE_OFF')]),
    'PMODIFIER':('ui_deformer_tab',[('SHAPE','Modifier','MODIFIER'),('FIELDS','Fields','MOD_VERTEX_WEIGHT'),('DISPLAY','Display','HIDE_OFF')]),
    'POSEMORPH':('ui_deformer_tab',[('SHAPE','Poses','SHAPEKEY_DATA'),('FIELDS','Fields','MOD_VERTEX_WEIGHT'),('TARGETS','Targets','LINKED'),('DISPLAY','Display','HIDE_OFF')]),
    'CONFORM':('ui_deformer_tab',[('SHAPE','Shape','MOD_SHRINKWRAP'),('FIELDS','Fields','MOD_VERTEX_WEIGHT'),('TARGETS','Targets','LINKED'),('DISPLAY','Display','HIDE_OFF')]),
}
TREE_KEYS=(('sf_dissolve_controller','DISSOLVE'),('sf_weightmap_controller','WEIGHTMAP'),('sf_bend_controller',None),('sf_conform_controller','CONFORM'),('sf_posemorph_controller','POSEMORPH'))


TOOL_ICON={'MORPH':'MOD_ARRAY','COLOR':'MATERIAL','BEND':'MOD_SIMPLEDEFORM','TWIST':'MOD_SIMPLEDEFORM','BULGE':'MOD_SIMPLEDEFORM','TAPER':'MOD_SIMPLEDEFORM','SHEAR':'MOD_SIMPLEDEFORM','SIM':'PHYSICS','GROW':'KEYFRAME_HLT','TRACK':'CON_TRACKTO','STICKY':'MOD_SHRINKWRAP','FOLLOW':'MOD_SHRINKWRAP','TRANSFORM':'ORIENTATION_LOCAL'}


def base_index(obj):
    """The cloner's own effect, edited in Fields & Offset: its first Transform."""
    return next((i for i,e in enumerate(obj.sf.effects) if e.layer_type=='TRANSFORM'),None)


def selected_tool(obj):
    """The selected layer when it is a tool of its own (anything but the cloner's own effect)."""
    s=obj.sf
    if not s.effects:return None
    i=min(s.active_effect,len(s.effects)-1)
    if i==base_index(obj) or s.effects[i].layer_type in {'SIM','EFFECTOR'}:return None
    return s.effects[i]


def tab_bar(layout,s,prop,items):
    """Up to three tabs per row; the current tab is always visible and labelled.
    A cloner also gets a tab for each simulation picked from the Physics bar."""
    entries=list(items)
    if s.kind=='CLONER':
        tool=selected_tool(s.id_data)
        if tool is not None:entries.insert(1,('LAYERS',tool.name,TOOL_ICON.get(tool.layer_type,'ORIENTATION_LOCAL')))
        from . import simulations
        entries+=[('SIM:'+k,l,i) for k,l,i in simulations.tabs(s.id_data)]
    per=3 if len(entries)>4 else 2
    for start in range(0,len(entries),per):
        row=layout.row(align=True);row.scale_y=1.2
        for value,label,icon in entries[start:start+per]:
            if value.startswith('SIM:'):
                k=value[4:]
                row.operator('studio_fields.sim_open',text=label,icon=icon,depress=getattr(s,prop)=='DYNAMICS' and s.ui_sim==k).sim=k
            else:row.prop_enum(s,prop,value,text=label,icon=icon)
    layout.separator(factor=.3)


def attached(obj):
    """Every Studio Fields tool that acts on, or uses, this object."""
    if obj is None:return []
    from . import shared_scene
    out=[]
    for mod in obj.modifiers:
        tree=mod.node_group if mod.type=='NODES' else None
        if not tree:continue
        for key,kind in TREE_KEYS:
            ctrl=tree.get(key)
            if ctrl:
                # A controller removed with Blender's Delete lingers in bpy.data: not a chip.
                if shared_scene(obj,ctrl):out.append((ctrl,KIND_LABEL.get(kind or ctrl.sf.kind,'Tool'),KIND_ICON.get(ctrl.sf.kind,'MODIFIER'),mod.name))
                break
    for other in bpy.data.objects:
        if other.sf.kind=='EMITTER' and other.sf.emit_source==obj and shared_scene(obj,other):out.append((other,'Particles','PARTICLES',''))
        elif other.sf.kind=='CLONER' and other.sf.source==obj and shared_scene(obj,other):out.append((other,'Cloned by','GRID',''))
    return out


def chips(layout,context,editing):
    """'On <mesh>' row: one click switches between every tool on the selected object."""
    sel=context.object
    if sel is None or sel.sf.kind!='NONE':return
    tools=attached(sel)
    if len(tools)<1:return
    box=layout.box();col=box.column(align=True)
    col.label(text='On '+sel.name,icon='OBJECT_DATA')
    flow=col.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
    for ctrl,label,icon,mod in tools:
        op=flow.operator('studio_fields.focus_tool',text=f'{label} · {ctrl.name}' if len(tools)>3 else ctrl.name,**iv(icon),depress=ctrl==editing)
        op.target=sel.name;op.tool=ctrl.name;op.modifier=mod
    col.operator('studio_fields.show_create',text='Add Another Effect',icon='ADD')


def header(layout,context,obj):
    s=obj.sf
    row=layout.row(align=True)
    name=obj.name;kind=KIND_LABEL.get(s.kind,s.kind.title())
    row.label(text=name if kind.lower() in name.lower() else f'{kind} · {name}',**iv(KIND_ICON.get(s.kind,'OBJECT_DATA')))
    if context.object!=obj:row.operator('studio_fields.select_owner',text='',icon='RESTRICT_SELECT_OFF').object_name=obj.name
    if s.sf_error:
        box=layout.box();box.alert=True
        from .ui import note
        note(box,s.sf_error)
        box.operator('studio_fields.apply_changes',text='Try Again',icon='FILE_REFRESH').object_name=obj.name
    elif s.needs_rebuild or s.axis_pending:
        layout.label(text='Updating…',icon='TIME')


def create(layout,context):
    """Start screen. Effects that act on the selection come first, then things for the scene."""
    from .ui import section, note, icon
    sel=context.object
    target=sel if sel is not None and sel.type in {'MESH','CURVE','FONT'} and sel.sf.kind=='NONE' else None
    if target:
        box=section(layout,'create_on','Add to '+target.name)
        if box:
            grid=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
            grid.operator('studio_fields.add_grid',text='Clone It',**iv('GRID')).layout='GRID'
            grid.menu('SF_MT_deformers',text='Deform',**iv('BEND'))
            if target.type=='MESH':
                grid.operator('studio_fields.add_dissolve',text='Dissolve',**iv('DISSOLVE'))
                grid.operator('studio_fields.add_emitter',text='Emit Particles',**iv('PARTICLES')).preset='NONE'
                grid.operator('studio_fields.add_weight_map',text='Weight Map',**iv('WEIGHTMAP'))
                grid.operator('studio_fields.add_conform',text='Conform',**iv('CONFORM'))
                grid.operator('studio_fields.add_posemorph',text='Pose Morph',icon='SHAPEKEY_DATA')
        if target.type=='MESH':
            from . import simulations;simulations.draw_mesh(layout,target)
    box=section(layout,'create_scene','Add to Scene')
    if box:
        grid=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
        grid.menu('SF_MT_effectors_new',text='Effector',**iv('EFFECTS'))
        grid.menu('SF_MT_fields',text='Field',**iv('FIELDS'))
        grid.menu('SF_MT_forces',text='Force',**iv('FORCE'))
        grid.menu('SF_MT_cloners',text='Cloner',**iv('GRID'))
        grid.operator('studio_fields.add_dynacurve',text='DynaCurve',**iv('DYNACURVE'))
        if not target:note(box,'Tip: select a mesh first to dissolve it, emit particles from it, clone or deform it.')


def sim_footer(layout):
    from .ui import note
    row=layout.row(align=True)
    row.operator('studio_fields.replay',text='Replay from Start',icon='REW')
    note(layout,'Simulations build as you play. After a change, replay from the start to see it.')


def apply_object(obj):
    """Same work as Apply Changes, callable from the update timer. Errors are kept for the panel."""
    from . import engine
    s=obj.sf
    s.sf_error=''
    try:
        if obj.type=='EMPTY' and s.kind in {'FIELD','BEND','TWIST','BULGE','TAPER','SHEAR'}:
            from . import displays
            obj=displays.native(obj);s=obj.sf
        for item in s.effects:
            for link in item.fields:
                if link.field and link.field.sf.needs_rebuild:engine.build_field(link.field)
        k=s.kind
        if k=='FIELD':
            engine.build_field(obj)
            from . import forces;forces.rebuild_consumers()
        elif k=='CLONER':engine.build_cloner(obj)
        elif k=='NONE' and s.sim_native!='NONE':
            from . import simulations;simulations.build_mesh_sim(obj)
        elif k=='CONFORM':
            from . import conform;conform.rebuild(obj)
        elif k=='POSEMORPH':
            from . import posemorph;posemorph.rebuild(obj)
        elif k=='EFFECTOR':
            # Only the effector's own group changes; every cloner using it updates by itself.
            engine.effector_group(obj,force=True)
            for user in engine.effector_users(obj):
                # build_cloner skips the rebuild unless something structural (like Time Offset) changed.
                engine.build_cloner(user);user.update_tag()
        elif k=='WEIGHTMAP':
            from . import weightmap;weightmap.rebuild(obj)
        elif k=='EMITTER':
            from . import particles;particles.build(obj,force=True)
        elif k=='PMODIFIER':
            # Only emitters using this modifier change; each rebuilds only if something really did.
            from . import particles;particles.rebuild_users(obj)
        elif k=='DISSOLVE':
            from . import dissolve;dissolve.rebuild(obj)
        elif k=='DYNACURVE':
            from . import dynacurve;dynacurve.build(obj)
        elif k in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
            from . import bend
            if s.axis_pending:bend.fit(obj);s.axis_pending=False
            bend.rebuild_controller(obj)
    except Exception as exc:  # keep the scene usable and tell the user why
        s.sf_error=str(exc) or exc.__class__.__name__
    s.needs_rebuild=False
    return obj


def auto_apply():
    """Called from the update timer: rebuild anything whose structure changed. Never from RNA callbacks."""
    wm=bpy.context.window_manager
    if not getattr(wm,'sf_auto_apply',True):return
    # Only Studio Fields objects can need a rebuild. Finding them walks every object, so the list
    # is refreshed when objects come or go, a setting changes, or every sixth tick, not 12x a second.
    from . import updates
    from .engine import sf_objects
    extra=updates.take_hints()  # current names, even if renamed since they were marked
    pending=[o for o in sf_objects(extra=extra) if (o.sf.needs_rebuild or o.sf.axis_pending) and (o.sf.kind!='NONE' or o.sf.sim_native!='NONE')]
    # Fields first so the tools that use them rebuild with the new shape.
    pending.sort(key=lambda o:0 if o.sf.kind=='FIELD' else 1)
    for obj in pending[:6]:apply_object(obj)


class SF_OT_focus_tool(bpy.types.Operator):
    bl_idname='studio_fields.focus_tool';bl_label='Edit Tool'
    bl_description='Show this tool\'s settings. Particles and cloners are selected; modifiers on this mesh become active'
    bl_options={'UNDO'}
    target:StringProperty();tool:StringProperty();modifier:StringProperty()
    def execute(self,context):
        target=bpy.data.objects.get(self.target);tool=bpy.data.objects.get(self.tool)
        if not target or not tool:return {'CANCELLED'}
        if self.modifier and self.modifier in target.modifiers:
            target.modifiers.active=target.modifiers[self.modifier]
        else:
            from .engine import activate
            activate(context,tool)
        for area in context.screen.areas:area.tag_redraw()
        return {'FINISHED'}


class SF_OT_show_create(bpy.types.Operator):
    bl_idname='studio_fields.show_create';bl_label='Add Another Effect'
    bl_description='Add another Studio Fields effect to this object'
    def invoke(self,context,event):
        context.window_manager.popover(draw_create_popover,ui_units_x=14)
        return {'FINISHED'}
    def execute(self,context):return {'FINISHED'}


def draw_create_popover(self,context):
    create(self.layout,context)


class SF_OT_replay(bpy.types.Operator):
    bl_idname='studio_fields.replay';bl_label='Replay from Start'
    bl_description='Jump to the first frame and play, so simulations rebuild from the beginning'
    def execute(self,context):
        scene=context.scene
        if context.screen and context.screen.is_animation_playing:bpy.ops.screen.animation_cancel(restore_frame=False)
        scene.frame_set(scene.frame_start)
        try:bpy.ops.screen.animation_play()
        except RuntimeError:pass
        return {'FINISHED'}


class SF_OT_link_field(bpy.types.Operator):
    bl_idname='studio_fields.link_field';bl_label='Use Existing Field'
    bl_description='Add a Field that is already in the scene to this stack'
    bl_options={'UNDO'}
    name:StringProperty()
    def execute(self,context):
        from .ui import effect, rebuild_owner
        item=effect(context);field=bpy.data.objects.get(self.name)
        if item is None:return {'CANCELLED'}
        from .engine import link_problem
        problem=link_problem(item,field)
        if problem:
            self.report({'WARNING'},problem);return {'CANCELLED'}
        link=item.fields.add();link.field=field;item.active_field=len(item.fields)-1
        rebuild_owner(context);return {'FINISHED'}


class SF_MT_link_field(bpy.types.Menu):
    bl_label='Use Existing Field';bl_idname='SF_MT_link_field'
    def draw(self,context):
        from .ui import effect, icon
        item=effect(context);used={l.field for l in item.fields} if item else set()
        fields=[o for o in context.scene.objects if o.sf.kind=='FIELD']
        if not fields:self.layout.label(text='No Fields in this scene yet');return
        for f in fields:
            row=self.layout.row();row.enabled=f not in used
            row.operator('studio_fields.link_field',text=f.name,icon_value=icon(f.sf.shape) or 0).name=f.name


CLASSES=(SF_OT_focus_tool,SF_OT_show_create,SF_OT_replay,SF_OT_link_field,SF_MT_link_field)


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.WindowManager.sf_auto_apply=bpy.props.BoolProperty(name='Auto Apply',default=True,
        description='Rebuild tools automatically a moment after a structural change')


def unregister():
    try:del bpy.types.WindowManager.sf_auto_apply
    except AttributeError:pass
    for cls in reversed(CLASSES):
        try:bpy.utils.unregister_class(cls)
        except RuntimeError:pass
