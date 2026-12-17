# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport HUD: live particle counts and Geometry Nodes time per emitter.

Numbers are gathered in frame-change / depsgraph handlers (never per redraw) and only while the
HUD is on; turning it off removes every handler, so it costs nothing."""
import bpy
import blf
from bpy.props import BoolProperty

MAX_ROWS=8  # emitters listed; the rest fold into one "+N more" line
STATS={'rows':[],'total':0,'ms':0.0,'stale':True}
HANDLE=None


def _mod(obj):
    s=obj.sf
    for m in obj.modifiers:
        if m.type=='NODES' and (m.name.startswith('Studio Fields · Particles') or (s.group is not None and m.node_group==s.group)):return m
    return None


def particles_of(ev):
    """Live particles in an evaluated emitter: point cloud points plus instances (the wire guide mesh is not counted)."""
    try:gs=ev.evaluated_geometry()
    except Exception:return 0
    n=0
    pc=gs.pointcloud
    if pc is not None:n+=len(pc.points)
    ip=gs.instances_pointcloud()
    if ip is not None:n+=len(ip.points)
    return n


def gather(scene,depsgraph):
    """Fill STATS for the visible emitters of this view layer. Reads only."""
    from .engine import sf_objects
    rows=[];vl=depsgraph.view_layer
    for obj in sf_objects():  # cached list: walking every object per update is costly in big scenes
        try:
            if obj.sf.kind!='EMITTER' or not obj.visible_get(view_layer=vl):continue  # also False outside this view layer
        except (AttributeError,RuntimeError):continue
        m=_mod(obj)
        if m is None or not m.show_viewport:continue
        ev=obj.evaluated_get(depsgraph)
        em=ev.modifiers.get(m.name)
        # 5.1 keeps the timing on the evaluated modifier; the original reads 0.
        t=getattr(em,'execution_time',0.0) if em is not None else 0.0
        t=t or getattr(m,'execution_time',0.0)
        rows.append((obj.name,particles_of(ev),t*1000.0))
    STATS['rows']=rows;STATS['total']=sum(r[1] for r in rows);STATS['ms']=sum(r[2] for r in rows);STATS['stale']=False
    return STATS


@bpy.app.handlers.persistent
def _on_update(scene,depsgraph=None):
    if depsgraph is None:depsgraph=bpy.context.view_layer.depsgraph
    try:gather(scene,depsgraph)
    except Exception as exc:print('Studio Fields HUD:',exc)


def _fmt(n):return f'{n:,}'


def lines():
    """(name, count, time) text rows, capped, with the totals last."""
    rows=sorted(STATS['rows'],key=lambda r:-r[1])
    out=[(n,_fmt(c),f'{t:.1f} ms') for n,c,t in rows[:MAX_ROWS]]
    if len(rows)>MAX_ROWS:
        rest=rows[MAX_ROWS:];out.append((f'+{len(rest)} more',_fmt(sum(r[1] for r in rest)),f'{sum(r[2] for r in rest):.1f} ms'))
    out.append(('Total',_fmt(STATS['total']),f'{STATS["ms"]:.1f} ms'))
    return out


def _left_inset(area):
    """Width hidden under an overlapping toolbar, so text clears it like Blender's own."""
    if not bpy.context.preferences.system.use_region_overlap:return 0
    for r in area.regions:
        if r.type=='TOOLS' and r.width>1 and r.alignment=='LEFT':return r.width
    return 0


def draw():
    context=bpy.context;space=context.space_data
    if space is None or space.type!='VIEW_3D' or not space.overlay.show_overlays:return
    if STATS['stale']:
        try:gather(context.scene,context.view_layer.depsgraph)  # first draw after turning on; reads only
        except Exception:return
    if not STATS['rows']:return
    ui=context.preferences.system.ui_scale;font=0
    blf.size(font,11*ui)
    blf.enable(font,blf.SHADOW);blf.shadow(font,5,0,0,0,1);blf.shadow_offset(font,1,-1)
    rows=lines();gap=12*ui;lh=15*ui
    w0=max(blf.dimensions(font,r[0])[0] for r in rows+[('Particles',)])
    w1=max(blf.dimensions(font,r[1])[0] for r in rows);w2=max(blf.dimensions(font,r[2])[0] for r in rows)
    x=_left_inset(context.area)+10*ui;y=10*ui+lh*len(rows)
    blf.color(font,.75,.75,.75,1);blf.position(font,x,y,0);blf.draw(font,'Particles')
    for i,(name,count,ms) in enumerate(rows):
        y-=lh;last=i==len(rows)-1
        c=(1,1,1,1) if last else (.9,.9,.9,1);blf.color(font,*c)
        blf.position(font,x,y,0);blf.draw(font,name)
        blf.position(font,x+w0+gap+w1-blf.dimensions(font,count)[0],y,0);blf.draw(font,count)
        blf.position(font,x+w0+2*gap+w1+w2-blf.dimensions(font,ms)[0],y,0);blf.draw(font,ms)
    blf.disable(font,blf.SHADOW)


def _redraw():
    wm=bpy.context.window_manager
    for win in getattr(wm,'windows',()):
        for area in win.screen.areas:
            if area.type=='VIEW_3D':area.tag_redraw()


def enable(on):
    """Add or remove the draw callback and the gathering handlers."""
    global HANDLE
    H=bpy.app.handlers
    pairs=((H.frame_change_post,_on_update),(H.depsgraph_update_post,_on_update))
    if on:
        for lst,fn in pairs:
            if fn not in lst:lst.append(fn)
        if HANDLE is None and not bpy.app.background:HANDLE=bpy.types.SpaceView3D.draw_handler_add(draw,(),'WINDOW','POST_PIXEL')
        STATS['stale']=True
    else:
        for lst,fn in pairs:
            while fn in lst:lst.remove(fn)
        if HANDLE is not None:
            bpy.types.SpaceView3D.draw_handler_remove(HANDLE,'WINDOW');HANDLE=None
        STATS['rows']=[];STATS['total']=0;STATS['ms']=0.0;STATS['stale']=True
    try:_redraw()
    except (AttributeError,RuntimeError):pass


def is_on():return _on_update in bpy.app.handlers.depsgraph_update_post


def _toggle(self,context):enable(self.sf_hud)


@bpy.app.handlers.persistent
def _sync(*_):
    # The window manager (and its toggle) can come from the loaded file.
    wm=bpy.context.window_manager
    enable(bool(wm and wm.sf_hud))


class VIEW3D_PT_sf_overlay(bpy.types.Panel):
    bl_space_type='VIEW_3D'
    bl_region_type='HEADER'
    bl_parent_id='VIEW3D_PT_overlay'
    bl_label='Studio Fields'

    def draw(self,context):
        wm=context.window_manager;col=self.layout.column()
        col.active=context.space_data.overlay.show_overlays
        col.prop(wm,'sf_hud')
        if hasattr(wm,'sf_particle_handles'):col.prop(wm,'sf_particle_handles')


def register():
    bpy.types.WindowManager.sf_hud=BoolProperty(name='Particle Stats',default=False,update=_toggle,options=set(),
        description='Show each emitter\'s live particle count and simulation time in the viewport corner')
    bpy.utils.register_class(VIEW3D_PT_sf_overlay)
    if _sync not in bpy.app.handlers.load_post:bpy.app.handlers.load_post.append(_sync)
    try:_sync()  # re-enabling the add-on: the toggle may still be on from before
    except (AttributeError,RuntimeError):pass


def unregister():
    enable(False)
    if _sync in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(_sync)
    bpy.utils.unregister_class(VIEW3D_PT_sf_overlay)
    del bpy.types.WindowManager.sf_hud
