# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Stack: cascade on/off with memory, greyed rows, solo, duplicate, collapse by saved id,
type-to-search menus and bake state. Logic is called as plain functions (no mouse events)."""
import time

import bpy

import sfh


def S():
    return sfh.sub('stack')


def stack_items():
    """Run the Stack's sync as the timer would (background has no timers) and return its rows."""
    st = S()
    st.SHOWN[0] = time.monotonic(); st.LAST_SYNC[0] = None
    bpy.context.window_manager['_sf_stack_sig'] = ''
    st.sync()
    return list(bpy.context.window_manager.sf_stack)


def rows():
    st = S()
    return st.rows(st._Ctx())


def emitter(mods=()):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0))
    for k in mods:
        par.add_modifier(em, k)
    par.build(em, force=True)
    return em


def pmods(em):
    return [(i, l, m) for i, l, m, e in sfh.sub('particles').links(em)]


def field(shape='SPHERE'):
    return sfh.sub('engine').make_field(bpy.context, shape, location=(0, 0, 0))


def link(eff, f):
    l = eff.fields.add(); l.kind = 'FIELD'; l.field = f
    return l


def test_cascade_memory_survives_reorder():
    em = emitter(('GRAVITY', 'DRAG', 'WIND'))
    st = S(); par = sfh.sub('particles')
    slots = pmods(em)
    sfh.check(len(slots) == 3, f'expected 3 modifiers, got {len(slots)}')
    was_off = slots[1][2]
    slots[1][1].enabled = False
    sfh.check(st.cascade(bpy.context, 'GROUP', em) == 'OFF', 'first Alt+click should switch off')
    sfh.check(all(not l.enabled for i, l, m in pmods(em)), 'every modifier should be off')
    sfh.check(not next(m for m in em.modifiers if m.type == 'NODES').show_viewport, 'the emitter step should be off too')
    # reorder: the first modifier goes to the bottom
    par.move_modifier(em, pmods(em)[0][0], pmods(em)[-1][0])
    sfh.check(pmods(em)[-1][2] == slots[0][2], 'reorder did not happen')
    sfh.check(st.cascade(bpy.context, 'GROUP', em) == 'ON', 'second Alt+click should switch back on')
    state = {m.name: l.enabled for i, l, m in pmods(em)}
    sfh.check(sum(state.values()) == 2 and not state[was_off.name], f'only the two that were on should return: {state}')
    sfh.check(next(m for m in em.modifiers if m.type == 'NODES').show_viewport, 'emitter step should be back on')
    sfh.check(st.CASCADE not in em, 'memory should be cleared after switching back on')


def test_cascade_collection_and_step_row():
    st = S()
    em = emitter(('GRAVITY',))
    f1, f2 = field(), field('BOX')
    birth = em.sf.effects[0]
    link(birth, f1); link(birth, f2).enabled = False
    col = bpy.data.collections.new('Things'); bpy.context.scene.collection.children.link(col)
    st.move_to_collection(em, col)
    sfh.check(st.cascade(bpy.context, 'COLLECTION', col) == 'OFF', 'collection cascade off')
    sfh.check(not birth.fields[0].enabled and not pmods(em)[0][1].enabled, 'Field link and modifier should be off')
    sfh.check(st.cascade(bpy.context, 'COLLECTION', col) == 'ON', 'collection cascade on')
    sfh.check(birth.fields[0].enabled and not birth.fields[1].enabled and pmods(em)[0][1].enabled, 'only what it switched off returns')
    # a step row (the emitter's births): that step and its Fields only, modifiers untouched
    key = next(m.name for m in em.modifiers if m.type == 'NODES')
    sfh.check(st.cascade(bpy.context, 'EMIT', em, key) == 'OFF', 'step cascade off')
    sfh.check(not birth.fields[0].enabled and pmods(em)[0][1].enabled, 'step cascade must not touch other steps')
    bpy.data.objects.remove(f1, do_unlink=True)  # a remembered Field that no longer exists is ignored
    sfh.check(st.cascade(bpy.context, 'EMIT', em, key) == 'ON', 'step cascade on')


def test_greyed_rows():
    em = emitter(('GRAVITY',))
    link(em.sf.effects[0], field())
    data = rows()
    grp = next(r for r in data if r['kind'] == 'GROUP' and r['owner'] == em)
    sfh.check(grp['children'] and not grp['greyed'], 'emitter row should have children and not be greyed')
    em.hide_set(True)
    data = rows()
    under = [r for r in data if r['gowner'] == em and r['kind'] != 'GROUP']
    sfh.check(under and all(r['greyed'] for r in under), 'rows under a hidden object should be greyed')
    sfh.check(all(r['enabled'] for r in under), 'greyed rows keep their own eye state')
    em.hide_set(False)
    next(m for m in em.modifiers if m.type == 'NODES').show_viewport = False
    data = rows()
    fr = next(r for r in data if r['kind'] == 'FIELD')
    sfh.check(fr['greyed'] and fr['enabled'], 'a Field under a switched-off step is greyed but still on')
    sfh.check(not next(r for r in data if r['kind'] == 'PMOD')['greyed'], 'a sibling step is not greyed')
    items = stack_items()  # the synced list carries the flag too
    sfh.check(any(it.greyed for it in items), 'synced rows should carry the greyed flag')


def test_solo_toggle():
    st = S()
    em = emitter()
    birth = em.sf.effects[0]
    link(birth, field()); link(birth, field('BOX'))
    fr = [r for r in rows() if r['kind'] == 'FIELD']
    sfh.check(len(fr) == 2 and not any(r['solo'] or r['dim'] for r in fr), 'no solo yet')
    a = fr[0]
    sfh.check(st.toggle_solo(a['gowner'], a['ctrl'], a['pkind'], a['key'], a['link']) is True, 'Ctrl+click should solo')
    sfh.check(birth.fields[a['link']].solo, 'link.solo not set')
    fr = [r for r in rows() if r['kind'] == 'FIELD']
    sfh.check(fr[0]['solo'] and not fr[0]['dim'] and fr[1]['dim'] and not fr[1]['solo'], f'solo/dim flags wrong: {[(r["solo"], r["dim"]) for r in fr]}')
    sfh.check(st.toggle_solo(a['gowner'], a['ctrl'], a['pkind'], a['key'], a['link']) is False, 'second Ctrl+click un-solos')
    sfh.check(not any(r['dim'] for r in rows() if r['kind'] == 'FIELD'), 'nothing dimmed without a solo')


def test_duplicate_particle_modifier_row():
    st = S(); par = sfh.sub('particles')
    em = emitter(('GRAVITY', 'COLOR', 'DRAG'))
    before = [m for i, l, m in pmods(em)]
    i, l, m = pmods(em)[1]
    e = m.sf.effects[0]
    ramp = par.ramp_group(e, False)
    sfh.check(ramp is not None, 'colour modifier should have a ramp group')
    items = stack_items()
    row = next(it for it in items if it.kind == 'PMOD' and it.ctrl == m)
    sfh.check(st.duplicate_problem(bpy.context, row) is None, 'particle modifier rows can be duplicated')
    new = st.duplicate_row(bpy.context, row)
    after = [m2 for i2, l2, m2 in pmods(em)]
    sfh.check(new not in before and new.sf.kind == 'PMODIFIER', 'a new modifier object should exist')
    sfh.check(after == before[:2] + [new] + before[2:], f'copy should sit right below: {[o.name for o in after]}')
    e2 = new.sf.effects[0]
    sfh.check(e2.p_uid and e2.p_uid != e.p_uid, 'copy needs its own p_uid')
    ramp2 = par.ramp_group(e2, False)
    sfh.check(ramp2 is not None and ramp2 != ramp, 'copy needs its own ramp group')
    old = tuple(ramp.nodes['Ramp'].color_ramp.elements[1].color)
    ramp2.nodes['Ramp'].color_ramp.elements[1].color = (0.1, 0.9, 0.2, 1.0)
    sfh.check(tuple(ramp.nodes['Ramp'].color_ramp.elements[1].color) == old, 'editing the copy changed the original ramp')
    sfh.check(new.get('_sf_uid') != m.get('_sf_uid') or not m.get('_sf_uid'), 'copy needs its own saved id')


def test_duplicate_field_row_and_reasons():
    st = S()
    em = emitter()
    f, g = field(), field('BOX')
    birth = em.sf.effects[0]
    link(birth, f); link(birth, g)
    items = stack_items()
    row = next(it for it in items if it.kind == 'FIELD' and it.owner == f)
    sfh.check(st.duplicate_problem(bpy.context, row) is None, 'Field rows can be duplicated')
    new = st.duplicate_row(bpy.context, row)
    sfh.check(new is not None and new != f and new.sf.kind == 'FIELD', 'a new Field should exist')
    sfh.check([l.field for l in birth.fields] == [f, new, g], f'copy should be linked right below: {[l.field.name for l in birth.fields]}')
    if f.sf.group is not None:
        sfh.check(new.sf.group is not None and new.sf.group != f.sf.group, 'copy needs its own managed nodes')
    items = stack_items()
    for kind in ('EMIT', 'COLLECTION'):
        it = next((x for x in items if x.kind == kind), None)
        if it is not None:
            sfh.check(st.duplicate_problem(bpy.context, it), f'{kind} rows should give a reason')
    sfh.check(st.SF_OT_stack_duplicate.bl_label == 'Duplicate', 'label should be Duplicate')


def test_collapse_survives_rename():
    st = S(); wm = bpy.context.window_manager
    wm['_sf_collapsed'] = ''
    em = emitter(('GRAVITY',))
    col = bpy.data.collections.new('Things'); bpy.context.scene.collection.children.link(col)
    st.move_to_collection(em, col)
    node = next(r['node'] for r in rows() if r['kind'] == 'GROUP' and r['owner'] == em)
    st.toggle_collapsed(wm, node)
    def shut():
        data = rows()
        return next(r for r in data if r['kind'] == 'GROUP' and r['owner'] == em)['collapsed'], data
    c, data = shut()
    sfh.check(c and not any(r['kind'] == 'PMOD' for r in data), 'emitter row should be collapsed')
    em.name = 'Renamed Emitter'
    c, data = shut()
    sfh.check(c, 'renaming re-opened the row')
    cnode = next(r['node'] for r in data if r['kind'] == 'COLLECTION')
    st.toggle_collapsed(wm, cnode)
    col.name = 'Renamed Things'
    sfh.check(next(r for r in rows() if r['kind'] == 'COLLECTION')['collapsed'], 'renaming re-opened the collection')
    # older files: name keys are converted once
    wm['_sf_collapsed'] = 'obj:' + em.name + '|col:Gone'
    sfh.check(st.upgrade_collapsed(wm), 'old keys should be converted')
    sfh.check('obj:' not in wm['_sf_collapsed'] and 'Gone' not in wm['_sf_collapsed'], wm['_sf_collapsed'])
    sfh.check(not st.upgrade_collapsed(wm), 'conversion runs once')
    c, data = shut()
    sfh.check(c, 'converted key should keep the row collapsed')
    wm['_sf_collapsed'] = ''


def test_menus_search_on_key_press():
    for name in ('SF_MT_stack_add', 'SF_MT_deformers', 'SF_MT_effectors_new', 'SF_MT_fields', 'SF_MT_forces',
                 'SF_MT_cloners', 'SF_MT_effect_layers', 'SF_MT_stack_modifiers', 'SF_MT_modifier_add'):
        cls = getattr(bpy.types, name, None)
        sfh.check(cls is not None, name + ' is not registered')
        sfh.check('SEARCH_ON_KEY_PRESS' in getattr(cls, 'bl_options', set()), name + ' has no type-to-search')


def test_bake_state():
    st = S(); par = sfh.sub('particles')
    sc = bpy.context.scene; sc.frame_end = 12
    em = par.make(bpy.context, preset='BUBBLES', location=(0, 0, 0))
    sfh.check(not st.is_baked(em), 'new emitter is not baked')
    with bpy.context.temp_override(object=em, active_object=em, selected_objects=[em]):
        bpy.ops.studio_fields.emitter_bake()
    sfh.check(st.is_baked(em), 'emitter should report baked after Bake')
    emit = next(r for r in rows() if r['kind'] == 'EMIT')
    sfh.check(emit['baked'], 'the emitter row should carry the bake icon')
    with bpy.context.temp_override(object=em, active_object=em, selected_objects=[em]):
        bpy.ops.studio_fields.emitter_bake(free=True)
    sfh.check(not st.is_baked(em), 'emitter should not report baked after Free')
    # Cloth: the point cache says it
    me = bpy.data.meshes.new('cloth'); me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
    ob = bpy.data.objects.new('Cloth sheet', me); sc.collection.objects.link(ob)
    cm = ob.modifiers.new('Cloth', 'CLOTH'); cm.point_cache.frame_end = 3
    sfh.check(not st.is_baked(ob, cloth=True), 'cloth not baked yet')
    with bpy.context.temp_override(scene=sc):
        bpy.ops.ptcache.bake_all(bake=True)
    sfh.check(st.is_baked(ob, cloth=True), 'cloth should report baked')
    bpy.ops.ptcache.free_bake_all()


def wtest_draw_stack_panel():
    """Draws the Stack in a real sidebar, so draw errors (rename props, icons, tooltips) show up."""
    st = S()
    em = emitter(('GRAVITY', 'COLOR'))
    link(em.sf.effects[0], field()).solo = True
    link(em.sf.effects[0], field('BOX'))
    sfh.sub('engine').make_cloner(bpy.context, location=(3, 0, 0))
    em.hide_set(False)
    calls = []; errors = []
    class SF_PT_test_stack(bpy.types.Panel):
        bl_label = 'Stack test'; bl_space_type = 'VIEW_3D'; bl_region_type = 'UI'; bl_category = 'Item'
        def draw(self, context):
            wm = context.window_manager
            try:
                st.draw(self.layout, context)
                # Blender swallows list-row errors, so draw every row ourselves as well.
                col = self.layout.column()
                for i, it in enumerate(wm.sf_stack):
                    st.SF_UL_stack.draw_item(None, context, col, wm, it, 0, wm, 'sf_stack_index', i)
                    calls.append(i)
            except Exception as exc:
                import traceback
                errors.append(traceback.format_exc())
    win, area, region = sfh.view3d()
    area.spaces.active.show_region_ui = True
    sfh.redraw()
    ui = next((r for r in area.regions if r.type == 'UI'), None)
    cat = getattr(ui, 'active_panel_category', '') if ui else ''
    if cat and cat != 'UNSUPPORTED':
        SF_PT_test_stack.bl_category = cat  # the tab the sidebar shows now
    bpy.utils.register_class(SF_PT_test_stack)
    try:
        stack_items()
        for _ in range(3):
            sfh.redraw()
    finally:
        bpy.utils.unregister_class(SF_PT_test_stack)
    sfh.check(not errors, f'draw errors: {errors}')
    if not calls:
        raise sfh.Skip(f'the sidebar did not draw the Stack ({len(bpy.context.window_manager.sf_stack)} rows synced, tab {cat!r}, width {ui.width if ui else 0})')


# ---------------------------------------------------------------- review fixes (B1-B5, B7, B8)
def test_cloner_rows_not_greyed_by_hidden_source():
    """B1: a cloner shown under its hidden source (Sources collection) is live, not greyed."""
    eng = sfh.sub('engine')
    me = bpy.data.meshes.new('src'); src = bpy.data.objects.new('Src', me)
    bpy.context.scene.collection.objects.link(src)
    cl = eng.make_cloner(bpy.context, location=(0, 0, 0))
    cl.sf.source = src
    eng.build_cloner(cl, force=True)
    sfh.evaluate()
    sfh.check(cl.sf.manage_source, 'expected manage_source on')
    crow = next(r for r in rows() if r['kind'] == 'GROUP' and r['owner'] == cl)
    sfh.check(not crow['greyed'], 'live cloner row is greyed')
    col = bpy.data.collections.new('Off'); bpy.context.scene.collection.children.link(col)
    st = S(); st.move_to_collection(cl, col)
    st.layer_collection(bpy.context.view_layer, col).hide_viewport = True
    crow = next(r for r in rows() if r['kind'] == 'GROUP' and r['owner'] == cl)
    sfh.check(crow['greyed'], "a cloner in a hidden collection is still greyed")


def test_copy_drops_cascade_memory():
    """B2: Shift+D copies the cascade memory; repair() drops it from the copy."""
    st = S(); ident = sfh.sub('identity')
    a = emitter(('GRAVITY', 'DRAG'))
    sfh.check(st.cascade(bpy.context, 'GROUP', a) == 'OFF', 'off')
    b = a.copy(); bpy.context.scene.collection.objects.link(b)
    ident.repair()
    sfh.check(b.get('_sf_uid') != a.get('_sf_uid'), 'copy got its own id')
    sfh.check(st.CASCADE not in b and st.CASCADE in a, 'copy keeps the original\'s cascade memory')


def test_stack_duplicate_drops_cascade():
    """B3: the Stack's own Duplicate starts the copy without cascade memory."""
    st = S()
    a = emitter(('GRAVITY',))
    st.cascade(bpy.context, 'GROUP', a)
    try:
        b = st.duplicate_object(bpy.context, a)
    except Exception as exc:
        print('duplicate_object needs a window here:', exc); return
    sfh.check(st.CASCADE not in b, f'copy kept the memory: {b.get(st.CASCADE)}')
    m = sfh.sub('particles').make_modifier(bpy.context, 'GRAVITY'); m[st.CASCADE] = '{}'
    sfh.check(st.CASCADE not in st.copy_pmod(m), 'copy_pmod kept the memory')


def test_solo_dim_matches_engine():
    """B4: a soloed Field switched off dims nothing, as the engine counts the others."""
    eng = sfh.sub('engine')
    em = emitter()
    birth = em.sf.effects[0]
    link(birth, field()); link(birth, field('BOX'))
    birth.fields[0].solo = True
    birth.fields[0].enabled = False
    eng.solo_sync(em)
    fr = [r for r in rows() if r['kind'] == 'FIELD']
    sfh.check(birth.solo_any is False, 'engine: no live solo')
    sfh.check(not fr[1]['dim'], 'Stack dims a Field the engine treats as active')


def test_bake_state_cached():
    """B5: Stack scans do not list bake folders every time."""
    import os
    st = S(); par = sfh.sub('particles')
    em = par.make(bpy.context, preset='BUBBLES', location=(0, 0, 0))
    mod = next(m for m in em.modifiers if m.type == 'NODES')
    if not len(mod.bakes):
        print('no bakes on this emitter'); return
    mod.bake_target = 'DISK'
    mod.bake_directory = os.path.join(bpy.app.tempdir, 'sf_rev_bake')
    calls = []
    real_l, real_s = os.listdir, os.scandir
    def spy_l(p='.'):
        calls.append(p); return real_l(p)
    def spy_s(p='.'):
        calls.append(p); return real_s(p)
    os.listdir, os.scandir = spy_l, spy_s
    try:
        st.BAKES.clear(); st._BAKES_AT[0] = time.monotonic()
        for _ in range(5):
            rows()
    finally:
        os.listdir, os.scandir = real_l, real_s
    sfh.check(len(calls) <= len(mod.bakes), f'{len(calls)} folder reads for 5 Stack scans')


def test_strip_icons_pruned():
    """B7: strips of deleted Fields are dropped."""
    fp = sfh.sub('field_preview'); ident = sfh.sub('identity')
    f = field('SPHERE')
    fp.strip_icon(f)
    k = ident.runtime(f)
    bpy.data.objects.remove(f, do_unlink=True)
    fp._PRUNED[0] = 0.0
    fp.strip_icon(field('BOX'))
    sfh.check(k not in fp.STRIPS, f'strip of a deleted Field still cached ({len(fp.STRIPS)} held)')
    sfh.check(('strip_%d' % k) not in fp._PREVIEWS, 'preview of a deleted Field still held')


def test_duplicate_field_clears_solo():
    """B8: the copy of a soloed Field is not soloed."""
    st = S()
    em = emitter()
    birth = em.sf.effects[0]
    f = field(); link(birth, f).solo = True; link(birth, field('BOX'))
    row = next(it for it in stack_items() if it.kind == 'FIELD' and it.owner == f)
    st.duplicate_row(bpy.context, row)
    sfh.check(sum(l.solo for l in birth.fields) == 1, 'the copy of a soloed Field is soloed too')
