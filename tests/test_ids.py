# SPDX-License-Identifier: GPL-3.0-or-later
"""Particle IDs come from a counter: unique among live particles, stable for a particle's life."""
import bpy

import sfh


def _ids(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    if pc is None or 'sf_id' not in pc.attributes:
        return []
    return [v.value for v in pc.attributes['sf_id'].data]


def _emitter(shape, **kw):
    par = sfh.sub('particles')
    src = None
    if shape == 'OBJECT':
        bpy.ops.mesh.primitive_uv_sphere_add(location=(4, 0, 0))
        src = bpy.context.object
    em = par.make(bpy.context, source=src, preset='NONE', location=(0, 0, 0), shape=shape)
    em.sf.emit_rate = 3000
    em.sf.emit_life = 0.4
    for k, v in kw.items():
        setattr(em.sf, k, v)
    sfh.pump(3)
    return em


def test_unique_after_many_deaths():
    for shape in ('POINT', 'DISC', 'SPHERE', 'BOX', 'OBJECT'):
        sfh.fresh()
        em = _emitter(shape)
        sfh.play(60)  # ~3000/s for 2.5 s with 0.4 s lives: thousands born and dead
        ids = _ids(em)
        sfh.check(len(ids) > 200, f'{shape}: only {len(ids)} particles')
        sfh.check(len(set(ids)) == len(ids), f'{shape}: {len(ids) - len(set(ids))} repeated IDs')
        sfh.check(min(ids) > 1000, f'{shape}: IDs restarted (min {min(ids)}); the counter should keep climbing')


def test_ids_stable_across_frames():
    em = _emitter('POINT', emit_life=5.0)
    sfh.play(20)
    a = set(_ids(em))
    sfh.play(21, first=21)
    b = set(_ids(em))
    sfh.check(a and a <= b, f'{len(a - b)} particles changed ID between frames')
    sfh.check(min(b - a) > max(a), 'new births must take higher numbers')


def test_burst_ids_sequential():
    em = _emitter('POINT', emit_count_mode='BURST', emit_total=500, emit_life=5.0)
    sfh.play(5)
    ids = sorted(_ids(em))
    sfh.check(ids == list(range(1, 501)), f'burst IDs {ids[:3]}..{ids[-3:]} ({len(ids)})')
