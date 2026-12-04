# SPDX-License-Identifier: GPL-3.0-or-later
"""Moving emitters: smooth births along the path, and Inherit Motion."""
import bpy

import sfh


def _flying(smooth=True, inherit=0.0):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_rate = 2400
    s.emit_life = 5.0
    s.emit_speed = 0.0
    s.emit_speed_random = 0.0
    s.emit_drag = 0.0
    s.emit_smooth = smooth
    s.emit_inherit = inherit
    # 1 m per frame along X, linear.
    em.location.x = 0.0
    em.keyframe_insert('location', index=0, frame=1)
    em.location.x = 30.0
    em.keyframe_insert('location', index=0, frame=31)
    act = em.animation_data.action
    for fc in getattr(act, 'fcurves', []) or []:
        for k in fc.keyframe_points:
            k.interpolation = 'LINEAR'
    sfh.pump(3)
    return em


def _world_points(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    mw = em.matrix_world
    pts = [mw @ p.co for p in pc.points] if pc else []
    vel = [v.vector.copy() for v in pc.attributes['velocity'].data] if pc and 'velocity' in pc.attributes else []
    return pts, vel


def _biggest_gap(xs):
    xs = sorted(xs)
    return max(b - a for a, b in zip(xs, xs[1:]))


def test_smooth_births_fill_the_path():
    em = _flying(smooth=True)
    sfh.play(20)
    pts, _ = _world_points(em)
    xs = [p.x for p in pts if 2.0 < p.x < 16.0]
    sfh.check(len(xs) > 500, f'{len(xs)} particles on the path')
    gap = _biggest_gap(xs)
    sfh.check(gap < 0.15, f'biggest gap along the path {gap:.3f} m (pulses)')


def test_without_smoothing_pulses_show():
    em = _flying(smooth=False)
    sfh.play(20)
    pts, _ = _world_points(em)
    xs = [p.x for p in pts if 2.0 < p.x < 16.0]
    sfh.check(_biggest_gap(xs) > 0.8, 'expected one clump per frame without smoothing')


def test_inherit_motion():
    em = _flying(smooth=True, inherit=100.0)
    sfh.play(19)
    x19 = em.matrix_world.translation.x
    sfh.play(20, first=20)
    x20 = em.matrix_world.translation.x
    fps = bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
    want = (x20 - x19) * fps
    pts, vel = _world_points(em)
    sfh.check(vel, 'no velocities')
    newest = [v.x for p, v in zip(pts, vel) if p.x > x19]
    sfh.check(newest, 'no particles born on the last frame')
    vx = sorted(newest)[len(newest) // 2]
    sfh.close(vx, want, 0.1 * want, 'median inherited x speed')


def _spinning(smooth):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_rate = 4800
    s.emit_life = 5.0
    s.emit_speed = 5.0
    s.emit_speed_random = 0.0
    s.emit_drag = 0.0
    s.emit_direction = 'AXIS'
    s.emit_axis = (1.0, 0.0, 0.0)
    s.emit_spread = 0.0
    s.emit_smooth = smooth
    # 15 degrees per frame around Z (a simple driver expression: no easing).
    d = em.driver_add('rotation_euler', 2).driver
    d.type = 'SCRIPTED'
    d.expression = 'frame*0.2617994'
    sfh.pump(3)
    return em


def _angle_gaps(em):
    import math
    pts, _ = _world_points(em)
    # Particles from the last half-turn, far enough out to read their direction.
    angs = sorted(math.degrees(math.atan2(p.y, p.x)) % 360 for p in pts if 1.0 < p.length < 3.0)
    gaps = sorted(b - a for a, b in zip(angs + [angs[0] + 360], angs[1:] + [angs[0] + 360]))
    # The largest gap is the part of the circle these particles have not reached yet.
    return gaps[-2], len(angs)


def test_spinning_emitter_smooth():
    em = _spinning(True)
    sfh.play(30)
    gap, n = _angle_gaps(em)
    sfh.check(n > 300, f'only {n} particles in the ring')
    sfh.check(gap < 4.0, f'biggest angle gap {gap:.1f} deg (spokes)')


def test_spinning_emitter_spokes_without_smoothing():
    em = _spinning(False)
    sfh.play(30)
    gap, _ = _angle_gaps(em)
    sfh.check(gap > 10.0, f'expected 15 deg spokes without smoothing, biggest gap {gap:.1f}')
