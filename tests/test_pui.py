# SPDX-License-Identifier: GPL-3.0-or-later
"""Particle panel UX: selected modifier row, insert position, reset, ramp/curve presets, pick fields."""
import os

import bpy

import sfh


def _setup(kinds=('GRAVITY','DRAG','WIND')):
    par=sfh.sub('particles')
    em=par.make(bpy.context,preset='NONE',location=(0,0,0))
    mods=[par.add_modifier(em,k) for k in kinds]
    par.build(em,force=True)
    return par,em,mods


def _order(par,em):
    return [m.name for _,_,m,_ in par.links(em)]


def _focus(obj):
    for o in bpy.context.view_layer.objects:o.select_set(False)
    obj.select_set(True);bpy.context.view_layer.objects.active=obj


def _index(par,em,m):
    return next(i for i,_,x,_ in par.links(em) if x==m)


# ---------------------------------------------------------------- insert position
def test_add_goes_below_selected_row():
    par,em,(g,d,w)=_setup()
    em.sf.ui_pmod_active=d;_focus(em)
    sfh.check(bpy.ops.studio_fields.pmod_add(kind='KILL')=={'FINISHED'},'pmod_add failed')
    names=_order(par,em)
    sfh.check(names[:2]==[g.name,d.name] and names[3]==w.name and len(names)==4,f'expected new modifier below Drag, got {names}')
    new=par.links(em)[2][2]
    sfh.check(new.sf.effects[0].pmod=='KILL','third row should be the new Kill')
    sfh.check(em.sf.ui_pmod_active==new,'the new modifier should become the selected row')


def test_add_goes_to_bottom_without_selection():
    par,em,(g,d,w)=_setup()
    _focus(em)
    bpy.ops.studio_fields.pmod_add(kind='KILL')
    names=_order(par,em)
    sfh.check(names[:3]==[g.name,d.name,w.name] and len(names)==4,f'expected new modifier at the bottom, got {names}')


def test_add_from_scene_stack_goes_below_stack_row():
    par,em,(g,d,w)=_setup()
    em.sf.ui_pmod_active=w  # the Stack row must win over the panel's selection
    wm=bpy.context.window_manager
    wm.sf_stack.clear()
    it=wm.sf_stack.add();it.kind='PMOD';it.key=str(_index(par,em,g));it.gowner=em;it.ctrl=g;it.owner=g
    wm.sf_stack_index=0
    try:
        bpy.ops.studio_fields.pmod_add(kind='SPIN',emitter_name=em.name)
    finally:
        wm.sf_stack.clear()
    names=_order(par,em)
    sfh.check(names[0]==g.name and names[2:]==[d.name,w.name] and len(names)==4,f'expected new modifier right below Gravity, got {names}')


def test_use_existing_goes_below_selected_row():
    par,em,(g,d,w)=_setup()
    other=par.make_modifier(bpy.context,'TURBULENCE')
    em.sf.ui_pmod_active=g
    bpy.ops.studio_fields.pmod_link(emitter_name=em.name,modifier_name=other.name)
    names=_order(par,em)
    sfh.check(names==[g.name,other.name,d.name,w.name],f'expected Turbulence below Gravity, got {names}')
    sfh.check(em.sf.ui_pmod_active==other,'linked modifier should become selected')


# ---------------------------------------------------------------- selected row
def test_selection_survives_reorder_and_remove():
    par,em,(g,d,w)=_setup()
    em.sf.ui_pmod_active=d
    sig=par.signature(em)
    em.sf.ui_pmod_active=w
    sfh.check(par.signature(em)==sig,'selecting a row must not change the build signature (it would reset the simulation)')
    em.sf.ui_pmod_active=d
    bpy.ops.studio_fields.pmod_move(emitter_name=em.name,index=_index(par,em,d),direction=-1)
    sfh.check(_order(par,em)==[d.name,g.name,w.name],'move failed')
    sfh.check(par.active_link(em)[2]==d,'selection should follow the moved modifier')
    # Removing another row keeps the selection.
    bpy.ops.studio_fields.pmod_remove(emitter_name=em.name,index=_index(par,em,w))
    sfh.check(par.active_link(em)[2]==d,'removing another row should keep the selection')
    # Removing the selected row selects the one that took its place.
    bpy.ops.studio_fields.pmod_remove(emitter_name=em.name,index=_index(par,em,d))
    sfh.check(par.active_link(em) is not None and par.active_link(em)[2]==g,'should select the row that took its place')
    bpy.ops.studio_fields.pmod_remove(emitter_name=em.name,index=_index(par,em,g))
    sfh.check(par.active_link(em) is None and em.sf.ui_pmod_active is None,'empty stack: nothing selected')


def test_selection_of_deleted_modifier_is_harmless():
    par,em,(g,d,w)=_setup()
    em.sf.ui_pmod_active=d
    par.delete_modifier(d)
    sfh.check(par.active_link(em) is None,'a deleted modifier is not a selected row')
    _focus(em)
    bpy.ops.studio_fields.pmod_add(kind='DRAG')
    sfh.check(len(par.links(em))==3,'adding still works')


def test_active_row_operator_toggles():
    par,em,(g,d,w)=_setup()
    bpy.ops.studio_fields.pmod_active(emitter_name=em.name,modifier_name=d.name)
    sfh.check(em.sf.ui_pmod_active==d,'click selects')
    bpy.ops.studio_fields.pmod_active(emitter_name=em.name,modifier_name=d.name)
    sfh.check(em.sf.ui_pmod_active is None,'second click closes')


def test_menus_search_on_key_press():
    par=sfh.sub('particles');pp=sfh.sub('pmod_presets')
    for cls in (par.SF_MT_particle_modifiers,par.SF_MT_particle_modifiers_link,pp.SF_MT_pmod_presets):
        sfh.check('SEARCH_ON_KEY_PRESS' in cls.bl_options,cls.__name__+' should search on key press')


# ---------------------------------------------------------------- reset
def _ramp(par,e):
    return par.ramp_group(e,False).nodes['Ramp'].color_ramp


def _curve_points(par,e):
    return [tuple(round(v,4) for v in p.location) for p in par.curve_group(e,False).nodes['Curve'].mapping.curves[0].points]


def test_reset_restores_defaults_and_ramp():
    par,em,(g,c,s)=_setup(('GRAVITY','COLOR','SCALE'))
    eg,ec,es=(m.sf.effects[0] for m in (g,c,s))
    eg.p_amount=1.0;eg.strength=0.3;eg.p_rate=7.0
    ec.p_color_mode='RANDOM';ec.p_color=(0,1,0,1);par.set_ramp(ec,[(0,(1,0,0,1)),(0.3,(0,1,0,1)),(0.6,(0,0,1,1)),(1,(0,0,0,1))])
    _ramp(par,ec).interpolation='CONSTANT'
    cm=par.curve_group(es,False).nodes['Curve'].mapping;cm.curves[0].points.new(0.5,0.5);cm.update()
    c.location=(3,4,5);name=c.name
    for m in (g,c,s):sfh.check(bpy.ops.studio_fields.pmod_reset(modifier_name=m.name)=={'FINISHED'},'reset failed')
    sfh.close(eg.p_amount,par.DEFAULTS['GRAVITY']['p_amount'],msg='gravity amount')
    sfh.close(eg.strength,1.0,msg='influence');sfh.close(eg.p_rate,2.0,msg='RNA default of p_rate')
    sfh.check(ec.p_color_mode=='LIFE','colour mode back to Life')
    sfh.check(tuple(round(v,3) for v in ec.p_color)==tuple(round(v,3) for v in par.DEFAULTS['COLOR']['p_color']),'p_color back to default')
    r=_ramp(par,ec)
    sfh.check(len(r.elements)==2 and r.interpolation=='LINEAR','ramp should have two stops, linear')
    sfh.check(tuple(round(v,3) for v in r.elements[0].color)==(1,1,1,1),'ramp starts white')
    sfh.check(tuple(round(v,3) for v in r.elements[1].color)==tuple(round(v,3) for v in ec.p_color),'ramp ends at the modifier colour')
    sfh.check(_curve_points(par,es)==[(0,1),(1,0)],f'curve back to 1 -> 0, got {_curve_points(par,es)}')
    sfh.check(tuple(c.location)==(3,4,5) and c.name==name,'transform and name kept')
    sfh.check(len(par.links(em))==3,'links kept')


def test_reset_is_undoable_operator():
    par=sfh.sub('particles')
    sfh.check('UNDO' in par.SF_OT_pmod_reset.bl_options,'reset must be undoable')


# ---------------------------------------------------------------- presets
def test_presets_save_load_delete_roundtrip():
    pp=sfh.sub('pmod_presets')
    par,em,(c,s)=_setup(('COLOR','SCALE'))
    ec,es=c.sf.effects[0],s.sf.effects[0]
    sfh.check(pp.kinds_for(ec)==['RAMP'] and pp.kinds_for(es)==['CURVE'],'preset kinds')
    folder=pp.folder()
    sfh.check(os.path.isdir(folder),'preset folder')
    # Built-ins change the ramp / curve.
    sfh.check(bpy.ops.studio_fields.pmod_preset_apply(modifier_name=c.name,kind='RAMP',name='Rainbow')=={'FINISHED'},'apply ramp preset')
    sfh.check(len(_ramp(par,ec).elements)==6,'Rainbow has six stops')
    bpy.ops.studio_fields.pmod_preset_apply(modifier_name=s.name,kind='CURVE',name='Pulse')
    sfh.check(len(_curve_points(par,es))==5,'Pulse has five points')
    # Save, reset, load back.
    want_r=pp.read(ec,'RAMP');want_c=pp.read(es,'CURVE')
    bpy.ops.studio_fields.pmod_preset_save(modifier_name=c.name,kind='RAMP',name='SF Test Ramp')
    bpy.ops.studio_fields.pmod_preset_save(modifier_name=s.name,kind='CURVE',name='SF Test Curve')
    sfh.check(os.path.isfile(os.path.join(folder,'ramps.json')),'ramps.json written')
    sfh.check('SF Test Ramp' in pp.user_presets('RAMP') and 'SF Test Curve' in pp.user_presets('CURVE'),'presets saved')
    bpy.ops.studio_fields.pmod_reset(modifier_name=c.name);bpy.ops.studio_fields.pmod_reset(modifier_name=s.name)
    sfh.check(len(_ramp(par,ec).elements)==2,'reset in between')
    bpy.ops.studio_fields.pmod_preset_apply(modifier_name=c.name,kind='RAMP',name='SF Test Ramp',builtin=False)
    bpy.ops.studio_fields.pmod_preset_apply(modifier_name=s.name,kind='CURVE',name='SF Test Curve',builtin=False)
    got_r=pp.read(ec,'RAMP');got_c=pp.read(es,'CURVE')
    sfh.check(len(got_r['stops'])==len(want_r['stops']),'ramp stop count round-trips')
    for (pa,ca),(pb,cb) in zip(got_r['stops'],want_r['stops']):
        sfh.close(pa,pb,1e-3,'stop position');[sfh.close(x,y,1e-3,'stop colour') for x,y in zip(ca,cb)]
    sfh.check([p[:2] for p in got_c]==[tuple(p[:2]) for p in want_c],f'curve round-trips {got_c} vs {want_c}')
    # Delete.
    bpy.ops.studio_fields.pmod_preset_delete(kind='RAMP',name='SF Test Ramp')
    bpy.ops.studio_fields.pmod_preset_delete(kind='CURVE',name='SF Test Curve')
    sfh.check('SF Test Ramp' not in pp.user_presets('RAMP') and 'SF Test Curve' not in pp.user_presets('CURVE'),'presets deleted')
    sfh.check(bpy.ops.studio_fields.pmod_preset_apply(modifier_name=c.name,kind='RAMP',name='SF Test Ramp',builtin=False)=={'CANCELLED'},'deleted preset cannot apply')


def test_broken_preset_file_reads_empty():
    pp=sfh.sub('pmod_presets')
    path=os.path.join(pp.folder(),'curves.json')
    old=open(path,encoding='utf-8').read() if os.path.isfile(path) else None
    try:
        with open(path,'w',encoding='utf-8') as f:f.write('{not json')
        sfh.check(pp.user_presets('CURVE')=={},'broken file should read as no presets')
    finally:
        if old is None:os.remove(path)
        else:
            with open(path,'w',encoding='utf-8') as f:f.write(old)


def _mean_color(em):
    dg=sfh.evaluate();ev=em.evaluated_get(dg)
    gs=ev.evaluated_geometry();pc=gs.pointcloud  # keep gs alive while reading
    if pc is None or 'sf_color' not in pc.attributes:return None
    vals=[tuple(v.color) for v in pc.attributes['sf_color'].data]
    if not vals:return None
    return tuple(sum(v[k] for v in vals)/len(vals) for k in range(3))


def test_ramp_preset_updates_live():
    pp=sfh.sub('pmod_presets')
    par,em,(c,)=_setup(('COLOR',))
    sfh.play(10)
    before=_mean_color(em)
    if before is None:raise sfh.Skip('no sf_color on the evaluated point cloud')
    sig=par.signature(em)
    pp.apply(c,'RAMP','Ice')
    sfh.check(par.signature(em)==sig,'a ramp preset should not need a rebuild')
    after=_mean_color(em)
    sfh.check(after is not None and max(abs(a-b) for a,b in zip(after,before))>0.02,f'colours should change without a rebuild: {before} -> {after}')


# ---------------------------------------------------------------- pick fields
def test_pick_emitter_links_and_clears():
    par,em,(g,d)=_setup(('GRAVITY','DRAG'))
    m=par.make_modifier(bpy.context,'WIND')
    sfh.check(par.pick_emitter_poll(m.sf,em),'emitter should pass the poll')
    sfh.check(not par.pick_emitter_poll(m.sf,g),'a modifier is not an emitter')
    em.sf.ui_pmod_active=g;em.sf.needs_rebuild=False
    m.sf.ui_pick_emitter=em
    sfh.check(m.sf.ui_pick_emitter is None,'field clears after picking')
    sfh.check(_order(par,em)==[g.name,m.name,d.name],f'picked emitter uses it below its selected row: {_order(par,em)}')
    sfh.check(em.sf.needs_rebuild,'emitter queued for a rebuild')
    sfh.check(not par.pick_emitter_poll(m.sf,em),'an emitter already using it is filtered out')


def test_pick_modifier_links_and_clears():
    par,em,(g,d)=_setup(('GRAVITY','DRAG'))
    m=par.make_modifier(bpy.context,'KILL')
    sfh.check(par.pick_modifier_poll(em.sf,m),'modifier should pass the poll')
    sfh.check(not par.pick_modifier_poll(em.sf,g),'already used modifiers are filtered out')
    sfh.check(not par.pick_modifier_poll(em.sf,em),'an emitter is not a modifier')
    em.sf.ui_pick_modifier=m
    sfh.check(em.sf.ui_pick_modifier is None,'field clears after picking')
    sfh.check(_order(par,em)==[g.name,d.name,m.name],f'no selection: goes to the bottom: {_order(par,em)}')
    sfh.check(em.sf.ui_pmod_active==m,'picked modifier becomes selected')
    sfh.pump(2)


# ---------------------------------------------------------------- drawing (window runs only)
def wtest_draw_modifier_panels():
    par,em,(c,s,g)=_setup(('COLOR','SCALE','GRAVITY'))
    sfh.sub('particles').link_modifier(par.make(bpy.context,preset='NONE'),c)  # shared: draws the note
    em.sf.ui_pmod_active=c
    seen=[];errors=[]
    class SF_PT_pui_test(bpy.types.Panel):
        bl_space_type='VIEW_3D';bl_region_type='UI';bl_category='Item';bl_label='SF pui test'
        def draw(self,context):
            try:
                par.draw_dynamics(self.layout,em)
                for m in (c,s,g):par.draw_modifier_object(self.layout,context,m)
                seen.append(1)
            except Exception as exc:
                import traceback;errors.append(traceback.format_exc())
    ov=sfh.area_override('VIEW_3D','WINDOW')
    ov['area'].spaces.active.show_region_ui=True
    sfh.redraw()
    ui=next(r for r in ov['area'].regions if r.type=='UI')
    cat=getattr(ui,'active_panel_category','') or 'Item'
    if cat in {'UNSUPPORTED',''}:cat='Item'
    SF_PT_pui_test.bl_category=cat  # the sidebar only draws its open tab
    bpy.utils.register_class(SF_PT_pui_test)
    try:
        ui.tag_redraw()
        for _ in range(3):sfh.redraw()
    finally:
        bpy.utils.unregister_class(SF_PT_pui_test)
    sfh.check(not errors,'draw errors:\n'+'\n'.join(errors))
    if not seen:raise sfh.Skip(f'the test panel was not drawn (sidebar {ui.width}px, tab {cat})')


# ---- A2: NLA tracks lock the layer order: linking still works, at the bottom
def _nla(em):
    em.keyframe_insert('location',frame=1);em.location.x=2;em.keyframe_insert('location',frame=10)
    ad=em.animation_data;t=ad.nla_tracks.new();t.strips.new('a',1,ad.action);ad.action=None


def test_nla_link_goes_to_bottom():
    par,em,(g,d,w)=_setup(('GRAVITY','DRAG','WIND'))
    _nla(em)
    other=par.make_modifier(bpy.context,'TURBULENCE')
    em.sf.ui_pmod_active=g
    r=bpy.ops.studio_fields.pmod_link(emitter_name=em.name,modifier_name=other.name)
    sfh.check(r=={'FINISHED'},f'pmod_link {r}')
    sfh.check(_order(par,em)[-1]==other.name,f'not at the bottom: {_order(par,em)}')
    other2=par.make_modifier(bpy.context,'TURBULENCE')
    em.sf.ui_pmod_active=g
    em.sf.ui_pick_modifier=other2
    sfh.check(_order(par,em)[-1]==other2.name,f'pick with NLA: {_order(par,em)}')


def test_nla_add_goes_to_bottom_no_orphan():
    par,em,(g,d,w)=_setup(('GRAVITY','DRAG','WIND'))
    _nla(em)
    em.sf.ui_pmod_active=g
    _focus(em)
    before=set(bpy.data.objects)
    r=bpy.ops.studio_fields.pmod_add(kind='KILL')
    sfh.check(r=={'FINISHED'},f'pmod_add {r}')
    new=[o for o in bpy.data.objects if o not in before]
    sfh.check(len(new)==1,f'expected exactly one new object: {[o.name for o in new]}')
    sfh.check(_order(par,em)[-1]==new[0].name,f'new modifier not used at the bottom: {_order(par,em)}')
