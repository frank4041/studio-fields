# SPDX-License-Identifier: GPL-3.0-or-later
"""Collisions: no tunnelling, Sides, collection colliders, Scatter, frame-rate independent drag."""
import math

import bpy

import sfh


def _mesh(name, op, **kw):
    getattr(bpy.ops.mesh, op)(**kw)
    ob = bpy.context.object
    ob.name = name
    return ob


def _emitter(loc=(0, 0, 0), **kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=loc, shape='POINT')
    s = em.sf
    s.emit_spread = 0.0
    s.emit_speed_random = 0.0
    s.emit_drag = 0.0
    s.emit_life = 10.0
    for k, v in kw.items():
        setattr(s, k, v)
    return em


def _points(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    mw = em.matrix_world
    pts = [mw @ p.co for p in pc.points] if pc else []
    vel = [v.vector.copy() for v in pc.attributes['velocity'].data] if pc and 'velocity' in pc.attributes else []
    return pts, vel


def _tunnel(rot_y, side):
    par = sfh.sub('particles')
    wall = _mesh('Wall', 'primitive_plane_add', size=4, location=(4.0, 0, 0), rotation=(0, math.radians(rot_y), 0))
    em = _emitter(emit_direction='AXIS', emit_axis=(1, 0, 0), emit_speed=60.0, emit_rate=500)
    par.add_modifier(em, 'COLLIDE', p_collide_mode='OBJECT', p_object=wall, p_bounce=0.3, p_collide_side=side)
    sfh.pump(3)
    sfh.play(30)
    pts, _ = _points(em)
    sfh.check(len(pts) > 50, f'only {len(pts)} particles')
    through = [p for p in pts if p.x > 4.05]
    sfh.check(not through, f'{side}: {len(through)} of {len(pts)} particles went through the wall (60 m/s = 2.5 m a frame)')


def test_fast_particles_do_not_tunnel():
    _tunnel(-90, 'OUTSIDE')  # wall facing the stream


def test_both_sides_catches_a_back_facing_wall():
    _tunnel(90, 'ANY')  # same wall turned away: only Both stops it


def test_inside_keeps_particles_in():
    par = sfh.sub('particles')
    ball = _mesh('Jar', 'primitive_ico_sphere_add', subdivisions=3, radius=1.0, location=(0, 0, 0))
    em = _emitter(emit_direction='RANDOM', emit_speed=4.0, emit_rate=400)
    par.add_modifier(em, 'GRAVITY', p_amount=9.8)
    par.add_modifier(em, 'COLLIDE', p_collide_mode='OBJECT', p_object=ball, p_collide_side='INSIDE', p_bounce=0.5)
    sfh.pump(3)
    sfh.play(60)
    pts, _ = _points(em)
    sfh.check(len(pts) > 50, f'only {len(pts)} particles')
    out = [p for p in pts if p.length > 1.05]
    sfh.check(not out, f'{len(out)} of {len(pts)} escaped the jar (max r {max(p.length for p in pts):.2f})')


def test_collection_collider():
    par = sfh.sub('particles')
    coll = bpy.data.collections.new('Floors')
    bpy.context.scene.collection.children.link(coll)
    floor = _mesh('Floor A', 'primitive_plane_add', size=6, location=(0, 0, -1.0))
    for c in floor.users_collection:
        c.objects.unlink(floor)
    coll.objects.link(floor)
    em = _emitter(emit_speed=0.0, emit_rate=300)
    par.add_modifier(em, 'GRAVITY', p_amount=9.8)
    par.add_modifier(em, 'COLLIDE', p_collide_mode='COLLECTION', p_collection=coll, p_bounce=0.2)
    sfh.pump(3)
    sfh.play(48)
    pts, _ = _points(em)
    sfh.check(pts and min(p.z for p in pts) > -1.1, f'fell through the collection floor: min z {min(p.z for p in pts):.2f}')


def _floor_bounce(scatter):
    par = sfh.sub('particles')
    em = _emitter(loc=(0, 0, 1.0), emit_speed=0.0, emit_count_mode='BURST', emit_total=300)
    par.add_modifier(em, 'GRAVITY', p_amount=9.8)
    par.add_modifier(em, 'COLLIDE', p_bounce=0.8, p_friction=0.0, p_bounce_scatter=scatter)
    sfh.pump(3)
    sfh.play(14)  # just after the first bounce
    _, vel = _points(em)
    return sum(math.hypot(v.x, v.y) for v in vel) / max(len(vel), 1)


def test_scatter_roughens_bounces():
    smooth = _floor_bounce(0.0)
    sfh.fresh()
    rough = _floor_bounce(1.0)
    sfh.check(smooth < 0.05, f'mirror bounce should stay vertical, sideways speed {smooth:.3f}')
    sfh.check(rough > 0.5, f'scatter should throw particles sideways, got {rough:.3f}')


def _speed_after_one_second(fps):
    par = sfh.sub('particles')
    sc = bpy.context.scene
    sc.render.fps = fps
    em = _emitter(emit_direction='AXIS', emit_axis=(1, 0, 0), emit_speed=10.0, emit_count_mode='BURST', emit_total=50)
    par.add_modifier(em, 'DRAG', p_amount=1.0)
    sfh.pump(3)
    sfh.play(1 + fps)
    _, vel = _points(em)
    return sum(v.length for v in vel) / len(vel)


def test_drag_same_at_any_frame_rate():
    try:
        a = _speed_after_one_second(24)
        sfh.fresh()
        b = _speed_after_one_second(48)
    finally:
        bpy.context.scene.render.fps = 24
    sfh.close(a, b, 0.05 * a, 'speed after 1 s at 24 vs 48 fps')
    sfh.close(a, 10.0 * math.exp(-1.0), 0.6, 'exp(-k t) slow-down')
