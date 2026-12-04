# SPDX-License-Identifier: GPL-3.0-or-later
"""Follow Curve: spiral around the curve, release at the end or by chance."""
import math

import bpy

import sfh


def _setup(**kw):
    bpy.ops.curve.primitive_bezier_curve_add(location=(0, 0, 0))
    cv = bpy.context.object
    sp = cv.data.splines[0]
    sp.bezier_points[0].co = (0, 0, 0); sp.bezier_points[0].handle_left = (-1, 0, 0); sp.bezier_points[0].handle_right = (1, 0, 0)
    sp.bezier_points[1].co = (6, 0, 0); sp.bezier_points[1].handle_left = (5, 0, 0); sp.bezier_points[1].handle_right = (7, 0, 0)
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_speed = 0.0; s.emit_speed_random = 0.0; s.emit_drag = 0.0; s.emit_life = 20.0
    s.emit_count_mode = 'BURST'; s.emit_total = 100
    par.add_modifier(em, 'CURVE', p_object=cv, p_amount=3.0, p_radius=0.3, **kw)
    sfh.pump(3)
    return em


def _pv(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    return [p.co.copy() for p in pc.points], [d.vector.copy() for d in pc.attributes['velocity'].data]


def test_spiral_swirls():
    em = _setup(p_spiral=4.0)
    sfh.play(30)
    pts, vel = _pv(em)
    swirl = sum(math.hypot(v.y, v.z) for v in vel) / len(vel)
    sfh.check(swirl > 1.5, f'sideways swirl speed {swirl:.2f}')
    sfh.check(sum(p.x for p in pts) / len(pts) > 1.0, 'still flows along the curve')


def test_release_at_end_flies_on():
    em = _setup(p_release=True)
    sfh.play(100)  # 6 m at 3 m/s: reach the end in ~2 s, then fly on
    pts, _ = _pv(em)
    sfh.check(sum(p.x > 7.0 for p in pts) > 80, f'released particles should pass the end: max x {max(p.x for p in pts):.2f}')


def test_without_release_they_stay():
    em = _setup()
    sfh.play(100)
    pts, _ = _pv(em)
    sfh.check(max(p.x for p in pts) < 7.5, f'should cling to the curve end, max x {max(p.x for p in pts):.2f}')
