# SPDX-License-Identifier: GPL-3.0-or-later
"""Weight: heavier particles are pushed less by wind; gravity is the same for all."""
import bpy

import sfh


def _speed(mod, mass, rnd=0.0, **kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_speed = 0.0; s.emit_speed_random = 0.0; s.emit_drag = 0.0
    s.emit_count_mode = 'BURST'; s.emit_total = 200; s.emit_life = 5.0
    s.emit_mass = mass; s.emit_mass_random = rnd
    par.add_modifier(em, mod, **kw)
    sfh.pump(3)
    sfh.play(13)
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    return [d.vector.length for d in pc.attributes['velocity'].data]


def test_heavy_pushed_less_by_wind():
    light = sum(_speed('WIND', 1.0, p_amount=10.0, p_rate=0.5)) / 200
    sfh.fresh()
    heavy = sum(_speed('WIND', 4.0, p_amount=10.0, p_rate=0.5)) / 200
    sfh.check(heavy < 0.4 * light, f'wind: heavy {heavy:.2f} vs light {light:.2f}')


def test_gravity_ignores_weight():
    a = sum(_speed('GRAVITY', 1.0, p_amount=9.8)) / 200
    sfh.fresh()
    b = sum(_speed('GRAVITY', 5.0, p_amount=9.8)) / 200
    sfh.close(a, b, 0.01 * a, 'gravity at weight 1 vs 5')


def test_random_weight_spreads_speeds():
    v = _speed('WIND', 1.0, rnd=1.0, p_amount=10.0, p_rate=0.5)
    sfh.check(max(v) > 3 * min(v), f'speeds {min(v):.2f}..{max(v):.2f} should vary')
