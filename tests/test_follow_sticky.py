# SPDX-License-Identifier: GPL-3.0-or-later
"""Follow Geometry and Sticky particle modifiers."""
import bpy

import sfh


def _points(obj):
    dg = sfh.evaluate()
    gs = obj.evaluated_get(dg).evaluated_geometry()
    pc = gs.pointcloud
    return [tuple(p.co) for p in pc.points] if pc else []


def _sphere(name, r=1.0, loc=(0, 0, 0)):
    import bmesh
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=r)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = loc
    return ob


def _plane(name, size=4.0, z=0.0):
    import bmesh
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=4, y_segments=4, size=size / 2)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.location.z = z
    return ob


def _emitter(loc=(0, 0, 0)):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=loc, shape='POINT')
    em.sf.emit_rate = 200
    return em


def test_registered():
    par = sfh.sub('particles')
    sfh.check('FOLLOW' in par.PMOD_LABEL and 'STICKY' in par.PMOD_LABEL, 'modifiers missing')
    sfh.check('FOLLOW' in par.MOTION, 'Follow Geometry should be a motion modifier')


def test_follow_geometry_hugs_surface():
    par = sfh.sub('particles')
    ball = _sphere('Ball', 1.0)
    em = _emitter((0, 0, 2.5))
    par.add_modifier(em, 'GRAVITY', p_amount=1.0)
    par.add_modifier(em, 'FOLLOW', p_object=ball, p_amount=6.0, p_rate=8.0, p_follow_mode='SLIDE')
    sfh.pump(3)
    sfh.play(48)
    pts = _points(em)
    sfh.check(len(pts) > 20, f'only {len(pts)} particles')
    mw = em.matrix_world
    from mathutils import Vector
    dists = sorted(abs((mw @ Vector(p)).length - 1.0) for p in pts)
    med = dists[len(dists) // 2]
    sfh.check(med < 0.15, f'median distance from surface {med:.3f}')


def test_sticky_sticks_and_rides():
    par = sfh.sub('particles')
    floor = _plane('Floor', 6.0, 0.0)
    em = _emitter((0, 0, 1.0))
    em.sf.emit_end = 10
    par.add_modifier(em, 'GRAVITY', p_amount=9.8)
    par.add_modifier(em, 'STICKY', p_object=floor)
    floor.keyframe_insert('location', frame=40)
    floor.location.x = 1.0
    floor.keyframe_insert('location', frame=50)
    floor.location.x = 0.0
    sfh.pump(3)
    sfh.play(40)
    from mathutils import Vector
    mw = em.matrix_world
    before = [(mw @ Vector(p)) for p in _points(em)]
    sfh.check(before, 'no particles')
    sfh.check(min(p.z for p in before) > -0.2, f'particles fell through: min z {min(p.z for p in before):.3f}')
    sfh.check(max(p.z for p in before) < 0.3, f'particles did not land: max z {max(p.z for p in before):.3f}')
    sfh.play(50, first=41)
    after = [(mw @ Vector(p)) for p in _points(em)]
    sfh.check(len(after) > 0, 'particles gone')
    dx = sum(p.x for p in after) / len(after) - sum(p.x for p in before) / len(before)
    sfh.check(0.7 < dx < 1.3, f'stuck particles moved {dx:.3f} in x, expected about 1')


def test_follow_form_spreads_over_shape():
    """Form Shape: scattered particles fill the whole surface, not just the side facing them."""
    par = sfh.sub('particles')
    ball = _sphere('Ball', 1.0)
    em = _emitter((3.0, 0, 0))
    em.sf.emit_end = 5
    em.sf.emit_life = 20.0
    par.add_modifier(em, 'FOLLOW', p_object=ball)
    sfh.pump(3)
    sfh.play(80)
    from mathutils import Vector
    mw = em.matrix_world
    pts = [mw @ Vector(p) for p in _points(em)]
    sfh.check(len(pts) > 20, f'only {len(pts)} particles')
    d = sorted(abs(p.length - 1.0) for p in pts)
    sfh.check(d[len(d) // 2] < 0.05, f'median distance from surface {d[len(d) // 2]:.3f}')
    far = sum(1 for p in pts if p.x < -0.3) / len(pts)
    sfh.check(far > 0.2, f'only {far:.0%} reached the far side')


def test_form_holds_shape_past_lifetime():
    """Hold Shape: a burst that formed the shape is still there long after its lifetime."""
    par = sfh.sub('particles')
    ball = _sphere('Ball', 1.0)
    em = _emitter((0, 0, 0))
    em.sf.emit_count_mode = 'BURST'
    em.sf.emit_total = 300
    em.sf.emit_life = 1.0
    par.add_modifier(em, 'FOLLOW', p_object=ball, p_hold=True)
    sfh.pump(3)
    sfh.play(30)
    n30 = len(_points(em))
    sfh.play(120, first=31)
    n120 = len(_points(em))
    sfh.check(n30 > 50 and n120 > 0.9 * n30, f'{n30} at frame 30, {n120} at frame 120')


def test_form_starts_on_object():
    """Start On Object: new particles appear on the mesh right away, wherever the emitter is."""
    par = sfh.sub('particles')
    ball = _sphere('Ball', 1.0)
    em = _emitter((5.0, 0, 0))
    par.add_modifier(em, 'FOLLOW', p_object=ball)
    sfh.pump(3)
    sfh.play(6)
    from mathutils import Vector
    mw = em.matrix_world
    pts = [mw @ Vector(p) for p in _points(em)]
    sfh.check(len(pts) > 5, f'only {len(pts)} particles')
    # Born on the surface, then each cuts across to its own spot, so older ones sit a little
    # inside the ball (about 0.3 at frame 6 in 0.17.0 and 0.17.1). Check the bulk, with a loose cap.
    d = sorted(abs(p.length - 1.0) for p in pts)
    sfh.check(d[len(d) // 2] < 0.1, f'median {d[len(d) // 2]:.2f} off the surface')
    sfh.check(d[-1] < 0.5, f'a particle is {d[-1]:.2f} off the surface')
