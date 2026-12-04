# SPDX-License-Identifier: GPL-3.0-or-later
"""Colour ramp and curve presets for particle modifiers (Color's ramp, Scale's curve and any
other modifier with a curve). Built-ins live here; the user's own are JSON files in the
extension's user folder. Ramps and curves sit in helper node groups the simulation references,
so applying a preset shows up live, without a rebuild."""
import json
import os

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

KINDS=[('RAMP','Color Ramp',''),('CURVE','Curve','')]
RAMPS={
    'Fire':dict(interpolation='LINEAR',stops=[(0.0,(1.0,0.95,0.7,1.0)),(0.25,(1.0,0.6,0.1,1.0)),(0.6,(0.8,0.15,0.02,1.0)),(1.0,(0.1,0.02,0.01,1.0))]),
    'Smoke Fade':dict(interpolation='EASE',stops=[(0.0,(0.75,0.75,0.75,1.0)),(0.5,(0.4,0.4,0.4,1.0)),(1.0,(0.06,0.06,0.06,1.0))]),
    'Spark':dict(interpolation='LINEAR',stops=[(0.0,(1.0,1.0,1.0,1.0)),(0.15,(1.0,0.9,0.5,1.0)),(0.5,(1.0,0.4,0.05,1.0)),(1.0,(0.4,0.03,0.0,1.0))]),
    'Rainbow':dict(interpolation='LINEAR',stops=[(0.0,(1.0,0.0,0.0,1.0)),(0.2,(1.0,0.5,0.0,1.0)),(0.4,(1.0,1.0,0.0,1.0)),(0.6,(0.0,1.0,0.0,1.0)),(0.8,(0.0,0.3,1.0,1.0)),(1.0,(0.5,0.0,1.0,1.0))]),
    'Ice':dict(interpolation='LINEAR',stops=[(0.0,(1.0,1.0,1.0,1.0)),(0.4,(0.55,0.85,1.0,1.0)),(1.0,(0.05,0.2,0.6,1.0))]),
}
CURVES={
    'Fade Out':[(0.0,1.0,'AUTO'),(1.0,0.0,'AUTO')],
    'Fade In':[(0.0,0.0,'AUTO'),(1.0,1.0,'AUTO')],
    'Pop In-Out':[(0.0,0.0,'AUTO'),(0.12,1.0,'AUTO'),(0.8,1.0,'AUTO'),(1.0,0.0,'AUTO')],
    'Pulse':[(0.0,0.3,'AUTO'),(0.25,1.0,'AUTO'),(0.5,0.3,'AUTO'),(0.75,1.0,'AUTO'),(1.0,0.3,'AUTO')],
    'Steady':[(0.0,1.0,'AUTO'),(1.0,1.0,'AUTO')],
}
BUILTIN={'RAMP':RAMPS,'CURVE':CURVES}
FILES={'RAMP':'ramps.json','CURVE':'curves.json'}


# ---------------------------------------------------------------- files
def folder():
    try:return bpy.utils.extension_path_user(__package__,path='presets',create=True)
    except Exception:
        d=os.path.join(bpy.utils.user_resource('CONFIG'),'studio_fields_presets');os.makedirs(d,exist_ok=True);return d


def user_presets(kind):
    """{name: data} saved by the user. A broken file reads as empty rather than breaking the menu."""
    try:
        with open(os.path.join(folder(),FILES[kind]),'r',encoding='utf-8') as f:data=json.load(f)
        return {str(k):v for k,v in data.items() if _valid(kind,v)} if isinstance(data,dict) else {}
    except (OSError,ValueError):return {}


def _write(kind,data):
    path=os.path.join(folder(),FILES[kind]);tmp=path+'.tmp'
    with open(tmp,'w',encoding='utf-8') as f:json.dump(data,f,indent=1,sort_keys=True)
    os.replace(tmp,path)  # never leave a half-written file


def save_user(kind,name,value):
    data=user_presets(kind);data[name]=value;_write(kind,data)


def delete_user(kind,name):
    data=user_presets(kind)
    if data.pop(name,None) is None:return False
    _write(kind,data);return True


def _valid(kind,v):
    try:
        if kind=='RAMP':return all(len(c)==4 for _,c in v['stops']) and len(v['stops'])>=1
        return len(v)>=2 and all(len(p)>=2 for p in v)
    except Exception:return False


# ---------------------------------------------------------------- read / write the helper groups
def _ramp(effect,create=True):
    from .particles import ramp_group
    ng=ramp_group(effect,create)
    return (ng,ng.nodes['Ramp'].color_ramp) if ng is not None and 'Ramp' in ng.nodes else (None,None)


def _curve(effect,create=True):
    from .particles import curve_group
    ng=curve_group(effect,create)
    return (ng,ng.nodes['Curve'].mapping) if ng is not None and 'Curve' in ng.nodes else (None,None)


def read(effect,kind):
    if kind=='RAMP':
        _,r=_ramp(effect,False)
        if r is None:return None
        return dict(interpolation=r.interpolation,stops=[(round(e.position,4),tuple(round(c,4) for c in e.color)) for e in r.elements])
    _,cm=_curve(effect,False)
    if cm is None:return None
    return [(round(p.location.x,4),round(p.location.y,4),p.handle_type) for p in cm.curves[0].points]


def write(effect,kind,value):
    if kind=='RAMP':
        ng,r=_ramp(effect)
        stops=sorted(value['stops'],key=lambda s:s[0])
        while len(r.elements)>1:r.elements.remove(r.elements[-1])
        r.elements[0].position=stops[0][0];r.elements[0].color=tuple(stops[0][1])
        for pos,col in stops[1:]:r.elements.new(pos).color=tuple(col)
        try:r.interpolation=value.get('interpolation','LINEAR')
        except TypeError:pass
    else:
        ng,cm=_curve(effect)
        pts=sorted(([float(p[0]),float(p[1]),p[2] if len(p)>2 else 'AUTO'] for p in value),key=lambda p:p[0])
        crv=cm.curves[0]
        while len(crv.points)>2:crv.points.remove(crv.points[-1])
        crv.points[0].location=pts[0][:2];crv.points[1].location=pts[-1][:2]
        for x,y,_ in pts[1:-1]:crv.points.new(x,y)
        for p,(_,_,h) in zip(sorted(crv.points,key=lambda p:p.location.x),pts):
            try:p.handle_type=h
            except TypeError:p.handle_type='AUTO'
        cm.update()
    ng.update_tag()


def kinds_for(e):
    """Which presets fit this modifier: a ramp when it shows one, a curve when it has one."""
    from .particles import curve_group
    out=[]
    if e.pmod=='COLOR' and e.p_color_mode!='CONSTANT':out.append('RAMP')
    if e.pmod=='SCALE' or curve_group(e,False) is not None:out.append('CURVE')
    return out


def apply(m,kind,name,builtin=True):
    e=m.sf.effects[0]
    value=(BUILTIN[kind] if builtin else user_presets(kind)).get(name)
    if value is None:return False
    write(e,kind,value)
    from .particles import modifier_users
    for u in modifier_users(m):u.update_tag()
    return True


# ---------------------------------------------------------------- operators and menus
def _modifier(name):
    m=bpy.data.objects.get(name)
    return m if m is not None and m.sf.kind=='PMODIFIER' and m.sf.effects else None


class SF_OT_pmod_preset_apply(bpy.types.Operator):
    bl_idname='studio_fields.pmod_preset_apply';bl_label='Apply Preset'
    bl_description='Replace this modifier\'s ramp or curve with the preset'
    bl_options={'REGISTER','UNDO','INTERNAL'}
    modifier_name:StringProperty();kind:EnumProperty(items=KINDS);name:StringProperty();builtin:BoolProperty(default=True)
    def execute(self,context):
        m=_modifier(self.modifier_name)
        if m is None or not apply(m,self.kind,self.name,self.builtin):return {'CANCELLED'}
        return {'FINISHED'}


class SF_OT_pmod_preset_save(bpy.types.Operator):
    bl_idname='studio_fields.pmod_preset_save';bl_label='Save Preset'
    bl_description='Save this ramp or curve as your own preset, for every file'
    bl_options={'INTERNAL'}
    modifier_name:StringProperty();kind:EnumProperty(items=KINDS);name:StringProperty(name='Name',default='My Preset')
    def invoke(self,context,event):return context.window_manager.invoke_props_dialog(self)
    def execute(self,context):
        m=_modifier(self.modifier_name);name=self.name.strip()
        if m is None or not name:return {'CANCELLED'}
        value=read(m.sf.effects[0],self.kind)
        if value is None:self.report({'WARNING'},'Nothing to save yet');return {'CANCELLED'}
        try:save_user(self.kind,name,value)
        except OSError as exc:self.report({'ERROR'},f'Could not save: {exc}');return {'CANCELLED'}
        self.report({'INFO'},f'Saved preset "{name}"');return {'FINISHED'}


class SF_OT_pmod_preset_delete(bpy.types.Operator):
    bl_idname='studio_fields.pmod_preset_delete';bl_label='Delete Preset'
    bl_description='Delete this preset of yours. Ramps and curves already made with it stay'
    bl_options={'INTERNAL'}
    kind:EnumProperty(items=KINDS);name:StringProperty()
    def invoke(self,context,event):return context.window_manager.invoke_confirm(self,event)
    def execute(self,context):
        try:ok=delete_user(self.kind,self.name)
        except OSError as exc:self.report({'ERROR'},f'Could not delete: {exc}');return {'CANCELLED'}
        return {'FINISHED'} if ok else {'CANCELLED'}


def _menu_modifier(context):
    m=getattr(context,'sf_pmod',None)
    return m if m is not None and getattr(m,'sf',None) and m.sf.kind=='PMODIFIER' and m.sf.effects else None


class SF_MT_pmod_presets(bpy.types.Menu):
    bl_label='Presets';bl_idname='SF_MT_pmod_presets';bl_options={'SEARCH_ON_KEY_PRESS'}
    bl_description='Ready-made ramps and curves, and your own'
    def draw(self,context):
        L=self.layout;m=_menu_modifier(context)
        if m is None:L.label(text='No modifier');return
        kinds=kinds_for(m.sf.effects[0])
        for n,kind in enumerate(kinds):
            if n:L.separator()
            label=dict(KINDS)[kind];L.label(text=label,icon='COLOR' if kind=='RAMP' else 'FCURVE')
            for name in BUILTIN[kind]:
                op=L.operator('studio_fields.pmod_preset_apply',text=name);op.modifier_name=m.name;op.kind=kind;op.name=name;op.builtin=True
            for name in sorted(user_presets(kind)):
                op=L.operator('studio_fields.pmod_preset_apply',text=name,icon='USER');op.modifier_name=m.name;op.kind=kind;op.name=name;op.builtin=False
            op=L.operator('studio_fields.pmod_preset_save',text='Save '+label+' Preset...',icon='ADD');op.modifier_name=m.name;op.kind=kind
        if any(user_presets(k) for k in kinds):
            L.separator();L.context_pointer_set('sf_pmod',m);L.menu('SF_MT_pmod_presets_delete',icon='TRASH')


class SF_MT_pmod_presets_delete(bpy.types.Menu):
    bl_label='Delete Preset';bl_idname='SF_MT_pmod_presets_delete'
    def draw(self,context):
        L=self.layout;m=_menu_modifier(context)
        if m is None:return
        for kind in kinds_for(m.sf.effects[0]):
            for name in sorted(user_presets(kind)):
                op=L.operator('studio_fields.pmod_preset_delete',text=name,icon='COLOR' if kind=='RAMP' else 'FCURVE');op.kind=kind;op.name=name


def draw_button(layout,m,e):
    """Presets menu button, only for modifiers with a ramp or a curve."""
    if not kinds_for(e):return
    layout.context_pointer_set('sf_pmod',m)
    layout.menu('SF_MT_pmod_presets',text='',icon='PRESET')


CLASSES=(SF_OT_pmod_preset_apply,SF_OT_pmod_preset_save,SF_OT_pmod_preset_delete,SF_MT_pmod_presets,SF_MT_pmod_presets_delete)


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        try:bpy.utils.unregister_class(cls)
        except RuntimeError:pass
