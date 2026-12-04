# SPDX-License-Identifier: GPL-3.0-or-later
"""Turbulence noise types (noise_types.py): every type builds and moves particles."""
import bpy

import sfh


def _spread(em):
    dg = sfh.evaluate()
    gs = em.evaluated_get(dg).evaluated_geometry()
    pc = gs.pointcloud
    pts = [p.co.copy() for p in pc.points] if pc else []
    if not pts:
        return 0.0, 0
    mx = sum((p.x for p in pts)) / len(pts)
    return sum(abs(p.x - mx) for p in pts) / len(pts), len(pts)


def test_every_type_moves_particles():
    par = sfh.sub('particles')
    nt = sfh.sub('noise_types')
    for kind, *_ in nt.TYPES:
        sfh.fresh()
        em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
        em.sf.emit_speed = 0.0
        em.sf.emit_speed_random = 0.0
        t = par.add_modifier(em, 'TURBULENCE', p_amount=3.0, p_scale=0.5)
        t.sf.effects[0].p_noise_type = kind
        sfh.pump(3)
        sfh.play(24)
        spread, n = _spread(em)
        sfh.check(n > 10, f'{kind}: {n} particles')
        sfh.check(spread > 0.01, f'{kind}: particles did not move (spread {spread:.4f})')


def test_legacy_curl_switch():
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    t = par.add_modifier(em, 'TURBULENCE', p_curl=False)
    e = t.sf.effects[0]
    sfh.check(par.noise_kind(e) == 'SIMPLEX', 'Curl off should mean Simplex')
    e.p_curl = True
    sfh.check(par.noise_kind(e) == 'CURL', 'Curl on should mean Curl')
    e.p_noise_type = 'VORONOISE'
    sfh.check(par.noise_kind(e) == 'VORONOISE', 'a chosen type wins')


def test_force_types_build():
    eng = sfh.sub('engine')
    par = sfh.sub('particles')
    nt = sfh.sub('noise_types')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    f = eng.make_field(bpy.context, 'SPHERE', location=(0, 0, 0))
    f.scale = (5, 5, 5)
    f.sf.force_type = 'TURBULENCE'
    f.sf.force_strength = 3.0
    for kind, *_ in nt.TYPES:
        f.sf.force_noise_type = kind
        sfh.pump(3)
        sfh.play(6)
        sfh.check(sfh.point_count(em) > 0, f'force {kind}: no particles')
