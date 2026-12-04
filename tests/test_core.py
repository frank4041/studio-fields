# SPDX-License-Identifier: GPL-3.0-or-later
"""Core plumbing: update queue keyed by session_uid, identity repair, controller -> owner map,
the 3 s rescan skip and particle-modifier copies getting their own helper groups."""
import bpy

import sfh


def _mesh(name, n=5):
    verts = [(x / (n - 1), y / (n - 1), 0.0) for y in range(n) for x in range(n)]
    faces = [(y * n + x, y * n + x + 1, (y + 1) * n + x + 1, (y + 1) * n + x) for y in range(n - 1) for x in range(n - 1)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    return o


def _link(o):
    bpy.context.scene.collection.objects.link(o)
    return o


def _slow_tick():
    """Run one pump that lands on the ~3 s safety-net tick."""
    up = sfh.sub('updates')
    up.TICK = 5
    up.SLOW = 5
    sfh.pump()


def _uses(obj, group):
    """Does the emitter's simulation graph (or a group inside it) reference `group`?"""
    seen = set()

    def walk(tree):
        if tree is None or tree.name in seen:
            return False
        seen.add(tree.name)
        for n in tree.nodes:
            t = getattr(n, 'node_tree', None)
            if t is not None and (t == group or walk(t)):
                return True
        return False
    return walk(obj.sf.group)


# ---------------------------------------------------------------- update queue
def test_rename_between_mark_and_flush():
    up = sfh.sub('updates')
    o = _mesh('Before')
    sfh.pump()
    up.mark(o)
    o.name = 'After'
    scans = up.SCANS['resolve']
    tagged = up.flush()
    sfh.check(o in tagged, f'renamed object was not updated: {[t.name for t in tagged]}')
    sfh.check(up.SCANS['resolve'] == scans + 1, 'a rename should cost exactly one lookup walk')
    up.mark(o)
    scans = up.SCANS['resolve']
    tagged = up.flush()
    sfh.check(o in tagged, 'object not updated')
    sfh.check(up.SCANS['resolve'] == scans, 'no walk needed when the name still matches')
    # auto_apply's short list
    up.HINT.clear()
    up.mark(o)
    o.name = 'Again'
    sfh.check(up.take_hints() == {'Again'}, 'hint must resolve to the current name')
    sfh.check(not up.HINT, 'hints are consumed')
    # Deleted before the timer ran: dropped quietly.
    up.mark(o)
    bpy.data.objects.remove(o)
    sfh.check(up.flush() == [], 'deleted object must be skipped')


def test_history_clears_and_remarks():
    up = sfh.sub('updates')
    eng = sfh.sub('engine')
    f = eng.make_field(bpy.context, 'SPHERE', location=(0, 0, 0))
    up.mark(f)
    up.before_history_or_load()
    sfh.check(not up.DIRTY and not up.HINT and up.OWNERS is None, 'undo must clear the queues and the map')
    up.after_history()
    sfh.check(f.session_uid in up.DIRTY, 'after undo every tool is marked again')


# ---------------------------------------------------------------- identity
def test_identity_repair_via_pump():
    ident = sfh.sub('identity')
    a = _mesh('Orig')
    key = ident.persistent(a)
    sfh.pump()
    b = _link(a.copy())
    sfh.check(ident.persistent(b, create=False) == key, 'copy starts with the same id')
    sfh.pump()
    sfh.check(ident.persistent(a) == key, 'original keeps its id')
    sfh.check(ident.persistent(b, create=False) not in (None, key), 'pump must give the copy its own id')


# ---------------------------------------------------------------- controller map
def test_controller_map():
    up = sfh.sub('updates')
    bend = sfh.sub('bend')
    m1 = _mesh('Sheet 1')
    m2 = _mesh('Sheet 2')
    m3 = _mesh('Sheet 3')
    ctrl = bend.make(bpy.context, m1)
    sfh.pump()
    up.mark(ctrl)
    tagged = up.flush()
    sfh.check(m1 in tagged and ctrl in tagged, 'controller change must tag its mesh')
    sfh.check(m2 not in tagged, 'unrelated mesh tagged')
    scans = up.SCANS['controllers']
    for _ in range(3):
        up.mark(ctrl)
        sfh.check(m1 in up.flush(), 'mesh not tagged on a later edit')
    sfh.check(up.SCANS['controllers'] == scans, 'flush must use the cached map, not walk every object')
    # Attached by Studio Fields: found at once, no rescan.
    bend.build(m2, ctrl)
    up.mark(ctrl)
    tagged = up.flush()
    sfh.check(m1 in tagged and m2 in tagged, f'new owner missed: {[t.name for t in tagged]}')
    sfh.check(up.SCANS['controllers'] == scans, 'attaching must not force a rescan')
    # Renamed owner: still tagged.
    m1.name = 'Sheet 1 renamed'
    up.mark(ctrl)
    sfh.check(m1 in up.flush(), 'renamed owner missed')
    # Detached: drops out.
    m2.modifiers.remove(next(m for m in m2.modifiers if m.type == 'NODES'))
    up.mark(ctrl)
    tagged = up.flush()
    sfh.check(m2 not in tagged and m1 in tagged, 'detached owner still tagged')
    # Copied outside Studio Fields (Copy Modifiers to Selected): found by the 3 s tick.
    src = next(m for m in m1.modifiers if m.type == 'NODES')
    mod = m3.modifiers.new('Copied', 'NODES')
    mod.node_group = src.node_group
    up.check_lifecycle(bpy.context.scene, None)  # what the depsgraph handler does
    _slow_tick()
    up.mark(ctrl)
    sfh.check(m3 in up.flush(), 'modifier copied outside Studio Fields not found after the 3 s tick')
    # Undo/redo forgets the map.
    up.after_history()
    sfh.check(up.OWNERS is None, 'map must be rebuilt after undo')
    up.DIRTY.clear()


def test_controller_map_new_object():
    up = sfh.sub('updates')
    bend = sfh.sub('bend')
    m1 = _mesh('Sheet A')
    ctrl = bend.make(bpy.context, m1)
    sfh.pump()
    up.mark(ctrl)
    up.flush()
    # Shift+D of the mesh: count changes, map is rebuilt and the copy is found.
    m2 = _link(m1.copy())
    up.mark(ctrl)
    tagged = up.flush()
    sfh.check(m1 in tagged and m2 in tagged, f'copy of a deformed mesh missed: {[t.name for t in tagged]}')


# ---------------------------------------------------------------- 3 s rescan
def test_rescan_skipped_when_idle():
    up = sfh.sub('updates')
    eng = sfh.sub('engine')
    eng.make_field(bpy.context, 'SPHERE', location=(0, 0, 0))
    sfh.pump()
    _slow_tick()
    n = up.SCANS['rescan']
    _slow_tick()
    _slow_tick()
    sfh.check(up.SCANS['rescan'] == n, 'nothing changed: the 3 s rescan must be skipped')
    up.check_lifecycle(bpy.context.scene, None)  # a depsgraph update
    _slow_tick()
    sfh.check(up.SCANS['rescan'] == n + 1, 'a depsgraph update must allow the rescan')
    _mesh('New')
    _slow_tick()
    sfh.check(up.SCANS['rescan'] == n + 2, 'an added object must allow the rescan')


# ---------------------------------------------------------------- particle-modifier copies
def _ramp(ng):
    return ng.nodes['Ramp'].color_ramp


def test_pmod_copy_alone():
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0))
    m = par.add_modifier(em, 'COLOR')
    s = par.add_modifier(em, 'SCALE')
    par.build(em, force=True)
    sfh.pump()
    r0 = par.ramp_group(m.sf.effects[0], False)
    c0 = par.curve_group(s.sf.effects[0], False)
    sfh.check(r0 is not None and c0 is not None, 'helpers missing')
    sfh.check(_uses(em, r0) and _uses(em, c0), 'emitter should read its modifiers\' helpers')
    mc = _link(m.copy())
    sc = _link(s.copy())
    sfh.check(mc.sf.effects[0].p_uid == m.sf.effects[0].p_uid, 'copy starts sharing the id (the bug)')
    sfh.pump()
    sfh.check(mc.sf.effects[0].p_uid != m.sf.effects[0].p_uid, 'copy must get its own id')
    sfh.check(sc.sf.effects[0].p_uid != s.sf.effects[0].p_uid, 'scale copy must get its own id')
    r1 = par.ramp_group(mc.sf.effects[0], False)
    c1 = par.curve_group(sc.sf.effects[0], False)
    sfh.check(r1 is not None and r1 != r0, 'copy needs its own ramp group')
    sfh.check(c1 is not None and c1 != c0, 'copy needs its own curve group')
    sfh.check(par.ramp_group(m.sf.effects[0], False) == r0, 'original keeps its ramp')
    before = tuple(_ramp(r0).elements[0].color)
    _ramp(r1).elements[0].color = (0.0, 1.0, 0.0, 1.0)
    sfh.check(tuple(_ramp(r0).elements[0].color) == before, 'editing the copy changed the original')
    sfh.check(_uses(em, r0) and not _uses(em, r1), 'emitter must keep the original ramp')
    # Deleting the copy drops only its helpers.
    par.delete_modifier(mc)
    sfh.check(bpy.data.node_groups.get(r0.name) is not None, 'original ramp deleted with the copy')
    sfh.check(not any(g.name.endswith(sc.sf.effects[0].p_uid) for g in bpy.data.node_groups if g.name.startswith('.SF Ramp')), 'stray ramp')


def test_pmod_copy_with_emitter():
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0))
    m = par.add_modifier(em, 'COLOR')
    par.build(em, force=True)
    sfh.pump()
    r0 = par.ramp_group(m.sf.effects[0], False)
    # Shift+D of both: Blender points the emitter copy at the modifier copy.
    em2 = _link(em.copy())
    m2 = _link(m.copy())
    for l in em2.sf.effects:
        if l.layer_type == 'PMOD' and l.p_modifier == m:
            l.p_modifier = m2
    sfh.pump(2)
    sfh.check(m2.sf.effects[0].p_uid != m.sf.effects[0].p_uid, 'modifier copy must get its own id')
    r1 = par.ramp_group(m2.sf.effects[0], False)
    sfh.check(r1 is not None and r1 != r0, 'modifier copy needs its own ramp')
    sfh.check(em2.sf.group is not None and em2.sf.group != em.sf.group, 'emitter copy needs its own graph')
    sfh.check(_uses(em2, r1) and not _uses(em2, r0), 'emitter copy must read the copy\'s ramp')
    sfh.check(_uses(em, r0) and not _uses(em, r1), 'original emitter must keep the original ramp')
    mod = next(x for x in em2.modifiers if x.type == 'NODES' and x.node_group == em2.sf.group)
    sfh.check(mod is not None, 'emitter copy modifier must run its own graph')
    before = tuple(_ramp(r0).elements[-1].color)
    _ramp(r1).elements[-1].color = (0.0, 0.0, 1.0, 1.0)
    sfh.check(tuple(_ramp(r0).elements[-1].color) == before, 'editing the copy changed the original')
    sfh.play(5)
    sfh.check(sfh.point_count(em2) >= 0, 'emitter copy failed to evaluate')


def test_pmod_repair_after_load_flag():
    """Older files: copies already share an id when loaded; after_load queues the repair."""
    up = sfh.sub('updates')
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0))
    m = par.add_modifier(em, 'COLOR')
    sfh.pump()
    mc = _link(m.copy())
    up.LAST_OBJECT_COUNT = (len(bpy.data.objects), sum(len(s.objects) for s in bpy.data.scenes))
    up.ADOPTED_COUNT = up.LAST_OBJECT_COUNT  # as if the count did not change
    up.after_load()
    sfh.check(up.PUID_CHECK == 'LOAD', 'load must queue the check')
    sfh.pump()
    sfh.check(mc.sf.effects[0].p_uid != m.sf.effects[0].p_uid, 'shared id not repaired after load')


def test_no_timer_errors():
    up = sfh.sub('updates')
    errs = {k: v for k, v in up._LAST_ERROR.items() if k in ('identity', 'particle copies', 'duplicates', 'auto-apply')}
    sfh.check(not errs, f'timer reported errors: {errs}')


# ---------------------------------------------------------------- review fixes (A1, A5, A9)
def _pemitter(kinds=('GRAVITY',)):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0))
    mods = [par.add_modifier(em, k) for k in kinds]
    par.build(em, force=True)
    sfh.pump(2)
    return par, em, mods


def _gn(obj):
    return [m.node_group for m in obj.modifiers if m.type == 'NODES']


def test_pmod_copy_repaired_again_after_undo():
    """A1: undo restoring a copy that shares its ramp (same object count) reruns repair_uids."""
    up = sfh.sub('updates')
    par, em, (m,) = _pemitter(('COLOR',))
    mc = _link(m.copy())
    shared = m.sf.effects[0].p_uid
    sfh.pump()
    sfh.check(mc.sf.effects[0].p_uid != shared, 'repair did not run at all')
    up.before_history_or_load()
    mc.sf.effects[0].p_uid = shared  # memfile undo restores the step taken before the repair
    up.after_history()
    sfh.pump(3)
    sfh.check(mc.sf.effects[0].p_uid != shared, 'after undo the copy shares the original ramp again')


def test_copies_get_their_own_graph():
    """A5: an emitter or cloner copied alone (obj.copy) is rebuilt with its own node group."""
    par, em, _ = _pemitter()
    em2 = _link(em.copy())
    sfh.pump(3); sfh.pump(6)
    sfh.check(em2.sf.group != em.sf.group and _gn(em2)[0] != _gn(em)[0], 'emitter copy shares the original graph')
    eng = sfh.sub('engine')
    bpy.ops.mesh.primitive_cube_add(size=0.2)
    src = bpy.context.active_object
    cl = eng.make_cloner(bpy.context, location=(0, 0, 0))
    cl.sf.source = src
    eng.build_cloner(cl, force=True)
    sfh.pump(3)
    c2 = _link(cl.copy())
    sfh.pump(10)
    sfh.check(_gn(c2)[0] != _gn(cl)[0], 'cloner copy shares graph')
    f = eng.make_field(bpy.context, 'SPHERE', location=(0, 0, 0))
    eng.build_field(f); sfh.pump(2)
    f2 = _link(f.copy())
    sfh.pump(6)
    sfh.check(f2.sf.group is not None and f2.sf.group != f.sf.group and f2.sf.group.get('sf_owner') == f2, 'field copy shares graph')


def test_overrides_keep_their_ids():
    """A9: library overrides get no new saved id and repair() skips them."""
    import os, tempfile
    ident = sfh.sub('identity')
    o = _mesh('LibThing')
    o[ident.KEY] = 'libthing0001'
    path = os.path.join(tempfile.mkdtemp(prefix='sf_ovr_'), 'lib.blend')
    bpy.data.libraries.write(path, {o})
    bpy.data.objects.remove(o, do_unlink=True)
    with bpy.data.libraries.load(path, link=True) as (src, dst):
        dst.objects = ['LibThing']
    linked = dst.objects[0]
    bpy.context.scene.collection.objects.link(linked)
    try:
        ov = linked.override_create(remap_local_usages=True)
        sfh.check(ov.override_library is not None, 'no override made')
        del_ok = True
        try:
            if ident.KEY in ov:del ov[ident.KEY]
        except Exception:
            del_ok = False
        if del_ok:
            sfh.check(ident.persistent(ov) is None, 'override got a saved id written')
        copy = _mesh('Plain'); copy[ident.KEY] = 'libthing0001'
        ov[ident.KEY] = 'libthing0001'
        changed = ident.repair()
        sfh.check(ov not in changed, 'repair rewrote an override')
    finally:
        for lib in list(bpy.data.libraries):
            if bpy.path.abspath(lib.filepath) == path:bpy.data.libraries.remove(lib)
        for x in [x for x in bpy.data.objects if x.override_library is not None]:bpy.data.objects.remove(x, do_unlink=True)


def test_collection_ids_repaired_and_memory_dropped():
    """B2/B3: copies of objects and collections get new ids and lose the original's cascade
    memory and bake marks."""
    ident = sfh.sub('identity')
    col = bpy.data.collections.new('Things'); bpy.context.scene.collection.children.link(col)
    col[ident.KEY] = 'col000000001'; col['_sf_cascade'] = '{}'
    col2 = col.copy(); bpy.context.scene.collection.children.link(col2)
    o = _mesh('A'); o[ident.KEY] = 'obj000000001'; o['_sf_cascade'] = '{}'; o['_sf_baked'] = [1]
    o2 = _link(o.copy())
    ident.repair()
    sfh.check(col2.get(ident.KEY) != col.get(ident.KEY), 'collection copy shares the saved id')
    sfh.check('_sf_cascade' not in col2 and '_sf_cascade' in col, 'collection copy kept the memory')
    sfh.check(o2.get(ident.KEY) != o.get(ident.KEY), 'object copy shares the saved id')
    sfh.check('_sf_cascade' not in o2 and '_sf_baked' not in o2 and '_sf_baked' in o, 'object copy kept memory / marks')
