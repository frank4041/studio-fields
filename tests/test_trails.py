# SPDX-License-Identifier: GPL-3.0-or-later
"""Trails: one curve per particle, limited length, taper, tubes or bare curves."""
import bpy

import sfh


def _emitter(**kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_direction = 'AXIS'
    s.emit_axis = (1, 0, 0)
    s.emit_spread = 0.0
    s.emit_speed = 5.0
    s.emit_speed_random = 0.0
    s.emit_drag = 0.0
    s.emit_life = 10.0
    s.emit_count_mode = 'BURST'
    s.emit_total = 20
    s.emit_trail = True
    s.emit_trail_length = 8
    s.show_guides = False
    for k, v in kw.items():
        setattr(s, k, v)
    sfh.pump(3)
    return em


def _geo(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    return gs, gs.mesh, gs.curves, gs.pointcloud


def test_curves_one_per_particle():
    em = _emitter(emit_trail_mesh=False)
    sfh.play(20)
    gs, _, cv, pc = _geo(em)
    sfh.check(cv is not None, 'no trail curves')
    sfh.check(len(cv.curves) == 20, f'{len(cv.curves)} curves for 20 particles')
    sizes = {c.points_length for c in cv.curves}
    sfh.check(sizes == {8}, f'trail lengths {sizes}, want 8')
    sfh.check(pc is not None and len(pc.points) == 20, 'particles should still show')
    r = [p.radius for p in cv.curves[0].points]
    sfh.check(max(r) > 5 * min(r) or min(r) < 1e-4, f'no taper: radii {min(r):.4f}..{max(r):.4f}')
    xs = [p.position.x for p in cv.curves[0].points]
    span = max(xs) - min(xs)
    sfh.close(span, 5.0 * 7 / 24, 0.15, 'trail spans 7 frames of travel')


def test_tubes_and_trails_only():
    em = _emitter(emit_trail_only=True)
    sfh.play(12)
    gs, me, cv, pc = _geo(em)
    sfh.check(me is not None and len(me.polygons) > 100, 'no trail tubes')
    sfh.check(pc is None or len(pc.points) == 0, 'Trails Only should hide the particles')
    zs = [v.co.z for v in me.vertices]
    sfh.check(max(zs) - min(zs) < 0.05, f'tubes {max(zs) - min(zs):.3f} m thick, want about 2 x Trail Width (0.02)')
