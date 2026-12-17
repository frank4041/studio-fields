# SPDX-License-Identifier: GPL-3.0-or-later
"""Turbulence Drift follows the modifier's -Z arrow; the Kill modifier removes particles."""
import math
import bpy

import sfh


def _em(**kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, source=None, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_speed = 1.0; s.emit_life = 50.0; s.show_guides = False
    for k, v in kw.items():
        setattr(s, k, v)
    return em


def _pc(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    return gs, gs.pointcloud


def _n(em):
    gs, pc = _pc(em)
    return len(pc.points) if pc else 0


def _co(em):
    gs, pc = _pc(em)
    return [d.vector.copy() for d in pc.attributes['position'].data] if pc else []


def _mean(vs):
    n = max(len(vs), 1)
    return sum((v for v in vs), vs[0] * 0) / n if vs else None


def _turb(par, em, **kw):
    m = par.add_modifier(em, 'TURBULENCE', **kw)
    if not isinstance(m, bpy.types.Object):
        m = par.links(em)[-1][2]
    return m


def test_drift_follows_arrow():
    par = sfh.sub('particles')
    em = _em(emit_rate=200.0, emit_speed=0.0)
    m = _turb(par, em, p_amount=0.2)
    m.sf.effects[0].p_drift = 3.0
    sfh.pump(3); sfh.play(24)
    c = _mean(_co(em))
    sfh.check(c.z < -0.5 and abs(c.x) < 0.3 and abs(c.y) < 0.3, f'default arrow is -Z, mean {tuple(round(x, 2) for x in c)}')
    m.rotation_euler = (math.radians(90), 0, 0)  # -Z turns to +Y
    sfh.pump(3); sfh.play(24)
    c = _mean(_co(em))
    sfh.check(c.y > 0.5 and abs(c.z) < 0.3, f'rotated arrow should drift +Y, mean {tuple(round(x, 2) for x in c)}')


def test_kill_removes_particles():
    par = sfh.sub('particles')
    a = _em(emit_rate=200.0)
    b = _em(emit_rate=200.0)
    par.add_modifier(b, 'KILL', p_amount=5.0)
    sfh.pump(3); sfh.play(30)
    na, nb = _n(a), _n(b)
    sfh.check(na > 50 and nb < 0.5 * na, f'kill should thin the count: {nb} vs {na} without')
