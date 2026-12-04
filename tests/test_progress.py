# SPDX-License-Identifier: GPL-3.0-or-later
"""Time-offset bake: the stepper gives the same cache as before, and a cancel leaves nothing behind."""
from types import SimpleNamespace

import bpy

import sfh


def _original_bake(to, obj, start, end, context, land='LAST'):
    """The bake loop as it was before the stepper (include_motion=True), kept to compare against."""
    scene = context.scene
    src = obj.sf.source
    to.free(obj)
    col = bpy.data.collections.new(to.CACHE_PREFIX + obj.name)
    col.use_fake_user = True
    key = format(abs(hash(obj.name_full)) % 100000, '05d')
    old_frame, old_sub = scene.frame_current, scene.frame_subframe
    temp_link = src.name not in scene.collection.objects
    if temp_link:
        scene.collection.objects.link(src)
    old_hide = (src.hide_viewport, src.hide_get())
    src.hide_viewport = False
    src.hide_set(False)
    try:
        frames = range(start, end + 1)
        motion = {}
        for f in frames:
            scene.frame_set(f)
            motion[f] = src.matrix_world.copy()
        ref = motion[end if land == 'LAST' else start]
        for f in frames:
            scene.frame_set(f)
            dg = context.evaluated_depsgraph_get()
            dg.update()
            mesh = bpy.data.meshes.new_from_object(src.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
            mesh.name = f'SFT{key} {f - start:05d}'
            delta = ref.inverted_safe() @ motion[f]
            if delta != delta.Identity(4):
                mesh.transform(delta)
            col.objects.link(bpy.data.objects.new(mesh.name, mesh))
    finally:
        src.hide_viewport = old_hide[0]
        if temp_link:
            scene.collection.objects.unlink(src)
        try:
            src.hide_set(old_hide[1])
        except RuntimeError:
            pass
        scene.frame_set(old_frame, subframe=old_sub)
    obj.sf.time_cache = col
    obj.sf.time_cache_start = start
    return col


def _setup():
    eng = sfh.sub('engine')
    C = bpy.context
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 0))
    src = C.active_object
    src.name = 'Hopper'
    src.location = (0, 0, 0)
    src.keyframe_insert('location', frame=1)
    src.location = (0, 0, 3)
    src.keyframe_insert('location', frame=6)
    src.modifiers.new('Bend', 'SIMPLE_DEFORM')
    cl = eng.make_cloner(C, location=(5, 0, 0))
    cl.sf.source = src
    return cl, src


def _snapshot(col):
    return {o.name: [tuple(round(c, 5) for c in v.co) for v in o.data.vertices] for o in col.objects}


def _counts():
    d = bpy.data
    return len(d.objects), len(d.meshes), len(d.collections)


def test_blocking_matches_original():
    to = sfh.sub('timeoffset')
    cl, src = _setup()
    old = _snapshot(_original_bake(to, cl, 2, 8, bpy.context))
    to.free(cl)
    n = to.bake(cl, 2, 8)
    col = cl.sf.time_cache
    sfh.check(n == 7 and len(col.objects) == 7, f'expected 7 frames, got {n}')
    sfh.check(col.name == to.CACHE_PREFIX + cl.name, f'cache collection named {col.name}')
    new = _snapshot(col)
    sfh.check(sorted(new) == sorted(old), f'names differ: {sorted(new)} vs {sorted(old)}')
    sfh.check(new == old, 'cached vertex positions differ from the original bake')
    sfh.check(cl.sf.time_cache_start == 2 and cl.sf.needs_rebuild, 'cache start / rebuild flag not set')
    sfh.check(all(o.get('studio_fields') for o in col.objects) and col.use_fake_user, 'cache tags missing')
    # Re-cache: the old cache goes, the new one gets the same clean names (no .001).
    before = _counts()
    to.bake(cl, 2, 8)
    sfh.check(_snapshot(cl.sf.time_cache) == old, 're-cache changed names or shapes')
    sfh.check(_counts() == before, f're-cache left extra data: {before} -> {_counts()}')
    # The operator's blocking path (what scripts call) still works.
    r = bpy.ops.studio_fields.time_cache_bake(object_name=cl.name, frame_start=1, frame_end=4)
    sfh.check(r == {'FINISHED'} and len(cl.sf.time_cache.objects) == 4, f'operator: {r}')


def _state(scene, src):
    act = src.animation_data.action
    mutes = [fc.mute for fc in sfh.sub('timeoffset')._transform_fcurves(src)]
    return (scene.frame_current, round(scene.frame_subframe, 4), src.hide_viewport, src.hide_get(),
            src.name in scene.collection.objects, mutes, act.name)


def test_cancel_partway_leaves_nothing():
    to = sfh.sub('timeoffset')
    cl, src = _setup()
    scene = bpy.context.scene
    to.bake(cl, 1, 3)
    old_col, old_names = cl.sf.time_cache, sorted(o.name for o in cl.sf.time_cache.objects)
    fcs = to._transform_fcurves(src)
    sfh.check(fcs, 'test source should have location F-curves')
    fcs[0].mute = True  # a user-muted curve must stay muted
    scene.frame_set(7, subframe=0.25)
    src.hide_viewport = True
    before, counts = _state(scene, src), _counts()
    b = to.Bake(cl, 1, 20)
    b.start()
    for _ in range(25):  # 20 motion frames, then 5 meshes
        sfh.check(not b.step(budget=0), 'bake finished too early')
    sfh.check(len(b.made) == 5 and b.phase == 'MESH', f'made {len(b.made)} in {b.phase}')
    sfh.check('Esc to cancel' in b.status(), b.status())
    frame = b.cancel()
    sfh.check(frame == 5, f'cancelled at frame {frame}')
    sfh.check(_counts() == counts, f'leftovers after cancel: {counts} -> {_counts()}')
    sfh.check(_state(scene, src) == before, f'state not restored: {before} -> {_state(scene, src)}')
    sfh.check(cl.sf.time_cache == old_col and sorted(o.name for o in old_col.objects) == old_names,
              'cancel must keep the previous cache')
    sfh.check(not any(c.name.startswith(to.CACHE_PREFIX) and c != old_col for c in bpy.data.collections),
              'a cache collection was left behind')


def test_error_midway_cleans_up():
    to = sfh.sub('timeoffset')
    cl, src = _setup()
    scene = bpy.context.scene
    scene.frame_set(4)
    before, counts = _state(scene, src), _counts()
    real = to.Bake._one

    def boom(self, context):
        if len(self.made) == 2:
            raise RuntimeError('boom')
        real(self, context)
    to.Bake._one = boom
    try:
        try:
            to.bake(cl, 1, 6)
            sfh.check(False, 'bake should have raised')
        except RuntimeError as exc:
            sfh.check(str(exc) == 'boom', str(exc))
    finally:
        to.Bake._one = real
    sfh.check(_counts() == counts and _state(scene, src) == before, 'error left data or state behind')
    sfh.check(cl.sf.time_cache is None, 'no cache should be set')


class _Ev(SimpleNamespace):
    pass


def wtest_modal_end_to_end():
    to = sfh.sub('timeoffset')
    cl, src = _setup()
    scene = bpy.context.scene
    scene.frame_set(3)
    ov = sfh.area_override('VIEW_3D')
    timer = _Ev(type='TIMER', value='NOTHING')
    with bpy.context.temp_override(**ov):
        r = bpy.ops.studio_fields.time_cache_bake('INVOKE_DEFAULT', object_name=cl.name, frame_start=1, frame_end=12)
        sfh.check(r == {'RUNNING_MODAL'} and to.RUNNING is not None, f'invoke returned {r}')
        op = to.RUNNING
        sfh.check(op.modal(bpy.context, _Ev(type='A', value='PRESS')) == {'RUNNING_MODAL'}, 'other keys are blocked')
        for _ in range(500):
            r = op.modal(bpy.context, timer)
            if r != {'RUNNING_MODAL'}:
                break
        sfh.check(r == {'FINISHED'} and to.RUNNING is None, f'modal ended with {r}')
        sfh.check(len(cl.sf.time_cache.objects) == 12 and scene.frame_current == 3, 'modal bake result')
        counts = _counts()
        # Second run, cancelled with Esc after one tick: old cache kept, nothing left over.
        bpy.ops.studio_fields.time_cache_bake('INVOKE_DEFAULT', object_name=cl.name, frame_start=1, frame_end=200)
        op = to.RUNNING
        op.modal(bpy.context, timer)
        r = op.modal(bpy.context, _Ev(type='ESC', value='PRESS'))
        sfh.check(r == {'CANCELLED'} and to.RUNNING is None, f'Esc gave {r}')
        sfh.check(_counts() == counts and scene.frame_current == 3, 'cancel left data or moved the frame')
        sfh.check(len(cl.sf.time_cache.objects) == 12, 'cancel must keep the previous cache')
        # The real handler is still queued: it must end quietly when Blender calls it.
        sfh.check(op.modal(bpy.context, timer) == {'CANCELLED'}, 'stale handler should just end')


def wtest_undo_after_bake():
    to = sfh.sub('timeoffset')
    cl, src = _setup()
    name = cl.name
    ov = sfh.area_override('VIEW_3D')
    with bpy.context.temp_override(**ov):
        bpy.ops.ed.undo_push(message='before bake')
        # undo=True: a button press pushes the undo step; script calls only do when asked.
        r = bpy.ops.studio_fields.time_cache_bake('EXEC_DEFAULT', True, object_name=name, frame_start=1, frame_end=5)
        sfh.check(r == {'FINISHED'}, f'bake: {r}')
        bpy.ops.ed.undo()
        cl = bpy.data.objects[name]
        sfh.check(cl.sf.time_cache is None, 'undo should drop the cache')
        bpy.ops.ed.redo()
        cl = bpy.data.objects[name]
        sfh.check(cl.sf.time_cache is not None and len(cl.sf.time_cache.objects) == 5, 'redo should bring it back')
        # Undo after a cancelled run must not crash either.
        bpy.ops.studio_fields.time_cache_bake('INVOKE_DEFAULT', object_name=name, frame_start=1, frame_end=50)
        op = to.RUNNING
        op.modal(bpy.context, _Ev(type='TIMER', value='NOTHING'))
        op.modal(bpy.context, _Ev(type='ESC', value='PRESS'))
        bpy.ops.ed.undo()
        sfh.check(bpy.data.objects[name].sf.time_cache is None, 'undo after a cancelled run')
        bpy.ops.ed.redo()
        cl = bpy.data.objects[name]
        sfh.check(len(cl.sf.time_cache.objects) == 5, 'cache after undo/redo of a cancelled run')


def test_cloner_deleted_midbake_cleans_up():
    """A7: the cloner deleted while caching: finish() cancels, raises, leaves nothing."""
    to = sfh.sub('timeoffset')
    cl, src = _setup()
    b = to.Bake(cl, 1, 10)
    b.start()
    for _ in range(14):
        b.step(budget=0)
    bpy.data.objects.remove(cl)
    while not b.step(budget=0):
        pass
    err = None
    try:
        b.finish()
    except RuntimeError as exc:
        err = exc
    left = [c.name for c in bpy.data.collections if c.name.startswith(to.CACHE_PREFIX)]
    objs = sum(1 for o in bpy.data.objects if o.name.startswith('SFT'))
    sfh.check(err is not None and 'deleted' in str(err), f'expected a RuntimeError, got {err!r}')
    sfh.check(not left and not objs, f'leftovers: collections={left}, cache objects={objs}')


def test_cancel_without_evaluating():
    """A3: cancel(evaluate=False) sets the frame back without frame_set; a load in progress
    makes the operator's cancel only drop its timer."""
    to = sfh.sub('timeoffset')
    cl, src = _setup()
    scene = bpy.context.scene
    scene.frame_set(3)
    counts = _counts()
    b = to.Bake(cl, 1, 20)
    b.start()
    for _ in range(25):
        b.step(budget=0)
    b.cancel(evaluate=False)
    sfh.check(scene.frame_current == 3 and _counts() == counts, 'cancel(evaluate=False) did not restore')
    H = bpy.app.handlers
    sfh.check(to._load_pre in H.load_pre and to._load_post in H.load_post, 'load handlers not registered')
    to._load_pre()
    sfh.check(to._LOADING, 'load_pre did not set the flag')
    to._load_post()
    sfh.check(not to._LOADING, 'load_post did not clear the flag')


def wtest_window_close_midbake():
    """A3: closing the window mid-bake removes what was made and puts the scene back."""
    to = sfh.sub('timeoffset')
    C = bpy.context
    cl, src = _setup()
    src.hide_viewport = True
    C.scene.frame_set(3)
    ov = sfh.area_override('VIEW_3D')
    wm = C.window_manager
    n_before = len(wm.windows)
    with C.temp_override(**ov):
        bpy.ops.wm.window_new()
    new = [w for w in wm.windows][-1]
    sfh.check(len(wm.windows) == n_before + 1, 'no new window')
    area = next((a for a in new.screen.areas if a.type == 'VIEW_3D'), new.screen.areas[0])
    region = next(r for r in area.regions if r.type == 'WINDOW')
    counts = _counts()
    with C.temp_override(window=new, screen=new.screen, area=area, region=region):
        r = bpy.ops.studio_fields.time_cache_bake('INVOKE_DEFAULT', object_name=cl.name, frame_start=1, frame_end=60)
        sfh.check(r == {'RUNNING_MODAL'}, f'invoke {r}')
        op = to.RUNNING
        for _ in range(3):
            op.modal(C, SimpleNamespace(type='TIMER', value='NOTHING'))
    with C.temp_override(window=new):
        bpy.ops.wm.window_close()
    left = [c.name for c in bpy.data.collections if c.name.startswith(to.CACHE_PREFIX)]
    state = dict(running=to.RUNNING is not None, frame=C.scene.frame_current, src_hidden=src.hide_viewport, counts=(counts, _counts()), cache_cols=left)
    sfh.check(not state['running'], f'RUNNING not cleared: {state}')
    sfh.check(_counts() == counts and not left and src.hide_viewport and C.scene.frame_current == 3,
              f'window close mid-bake left the scene changed / data behind: {state}')
