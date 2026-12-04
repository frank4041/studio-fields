# SPDX-License-Identifier: GPL-3.0-or-later
"""Collections, groups, push apart, flocking, streaks, blobs, inspect, Form Shape texture colour."""
import bpy

import sfh


def _em(src=None, **kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, source=src, preset='NONE', location=(0, 0, 0), shape='OBJECT' if src else 'POINT')
    s = em.sf
    s.emit_speed = 0.0; s.emit_speed_random = 0.0; s.emit_drag = 0.0; s.emit_life = 50.0; s.show_guides = False
    for k, v in kw.items():
        setattr(s, k, v)
    return em


def _gs(em):
    return em.evaluated_get(sfh.evaluate()).evaluated_geometry()


def _pc(gs):
    return gs.pointcloud


def test_saved_kind_numbers_stable():
    import importlib
    pm = importlib.import_module(sfh.NAME + '.particles') if hasattr(sfh, 'NAME') else None
    if pm is None:
        return
    nums = {k: n for k, _, _, n in pm.PMOD_ITEMS}
    sfh.check(nums['COLLIDE'] == 9 and nums['COLOR'] == 13 and nums['SPIN'] == 15, f'old kinds renumbered: {nums}')


def test_collection_variants():
    coll = bpy.data.collections.new('Bits')
    for op in ('primitive_cube_add', 'primitive_cone_add', 'primitive_monkey_add'):
        getattr(bpy.ops.mesh, op)(location=(30, 0, 0))
        o = bpy.context.object
        for c in o.users_collection:
            c.objects.unlink(o)
        coll.objects.link(o)
    em = _em(emit_collection=coll, emit_count_mode='BURST', emit_total=300, emit_direction='RANDOM', emit_speed=2.0)
    sfh.pump(3)
    sfh.play(5)
    gs = _gs(em)
    refs = gs.instance_references()
    used = {len(gs.instances_pointcloud().points) if gs.instances_pointcloud() else 0}
    sfh.check(len(refs) >= 3, f'{len(refs)} instance kinds, want the 3 objects')
    sfh.check(used != {0}, 'no instances')


def test_groups_split_and_target():
    par = sfh.sub('particles')
    em = _em(emit_count_mode='BURST', emit_total=1000, emit_group_b=0.2)
    par.add_modifier(em, 'GRAVITY', p_amount=10.0, p_group='B')
    sfh.pump(3)
    sfh.play(13)
    gs = _gs(em); pc = gs.pointcloud
    vz = [d.vector.z for d in pc.attributes['velocity'].data]
    moving = sum(v < -1.0 for v in vz)
    sfh.check(140 < moving < 260, f'{moving} of 1000 fell: group B should be about 20%')


def test_push_apart_spreads():
    par = sfh.sub('particles')
    em = _em(emit_from='SPHERE', emit_radius=0.05, emit_count_mode='BURST', emit_total=200)
    par.add_modifier(em, 'SEPARATE', p_amount=20.0, p_radius=0.3)
    sfh.pump(3)
    sfh.play(30)
    gs = _gs(em); pc = gs.pointcloud
    r = max(p.co.length for p in pc.points)
    sfh.check(r > 0.3, f'cloud only grew to {r:.2f}')


def test_flock_aligns():
    par = sfh.sub('particles')
    em = _em(emit_from='BOX', emit_box=(1.0, 1.0, 1.0), emit_count_mode='BURST', emit_total=200, emit_direction='RANDOM', emit_speed=2.0)
    par.add_modifier(em, 'FLOCK', p_radius=2.0, p_rate=4.0, p_amount=0.0, p_pull=0.0)
    sfh.pump(3)
    sfh.play(30)
    gs = _gs(em); pc = gs.pointcloud
    vs = [d.vector for d in pc.attributes['velocity'].data]
    mean = sum(vs, vs[0] * 0) / len(vs)
    spread = sum((v - mean).length for v in vs) / len(vs)
    sfh.check(spread < 0.5, f'velocities should line up, spread {spread:.2f}')


def test_streaks_stretch():
    em = _em(emit_shape='STREAK', emit_streak=0.2, emit_direction='AXIS', emit_axis=(1, 0, 0), emit_speed=10.0, emit_count_mode='BURST', emit_total=5, emit_size=0.05)
    sfh.pump(3)
    sfh.play(5)
    gs = _gs(em)
    m = [t for t in gs.instances_pointcloud().attributes['instance_transform'].data][0].value
    sx, sz = m.to_scale().x, m.to_scale().z
    sfh.check(sz > 10 * sx, f'streak not stretched: {sx:.3f} x {sz:.3f}')


def test_blobs_make_a_mesh():
    em = _em(emit_shape='BLOB', emit_from='SPHERE', emit_radius=0.3, emit_count_mode='BURST', emit_total=100, emit_size=0.05)
    sfh.pump(3)
    sfh.play(3)
    gs = _gs(em); me = gs.mesh
    sfh.check(me is not None and len(me.polygons) > 50, 'no blobby mesh')


def test_form_shape_texture_colour():
    par = sfh.sub('particles')
    bpy.ops.mesh.primitive_plane_add(size=2, location=(0, 0, 0))
    plane = bpy.context.object
    img = bpy.data.images.new('Half', 4, 4)
    px = []
    for y in range(4):
        for x in range(4):
            px += [1, 0, 0, 1] if x < 2 else [0, 0, 1, 1]
    img.pixels = px
    em = _em(emit_count_mode='BURST', emit_total=200, emit_color_mode='SINGLE')
    par.add_modifier(em, 'FOLLOW', p_object=plane, p_follow_mode='FORM', p_tex_color=img)
    sfh.pump(3)
    sfh.play(60)
    gs = _gs(em); pc = gs.pointcloud
    ok = 0
    for p, c in zip(pc.points, pc.attributes['sf_color'].data):
        red = c.color[0] > c.color[2]
        ok += (p.co.x < 0) == red
    sfh.check(ok > 0.9 * len(pc.points), f'{ok} of {len(pc.points)} coloured by the image')


def wtest_inspect_opens_spreadsheet():
    em = _em(emit_count_mode='BURST', emit_total=10)
    bpy.context.view_layer.objects.active = em
    n = len(bpy.context.window_manager.windows)
    win = bpy.context.window_manager.windows[0]
    with bpy.context.temp_override(window=win, object=em):
        bpy.ops.studio_fields.particle_inspect()
    wins = bpy.context.window_manager.windows
    sfh.check(len(wins) == n + 1 and wins[-1].screen.areas[0].type == 'SPREADSHEET', 'no spreadsheet window')
    sfh.close_extra_windows()
