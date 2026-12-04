# SPDX-License-Identifier: GPL-3.0-or-later
"""Spawn: new particles on death, collision and age, with unique IDs and a generation limit."""
import bpy

import sfh


def _emitter(**kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 1.0), shape='POINT')
    s = em.sf
    s.emit_spread = 0.0
    s.emit_speed = 0.0
    s.emit_speed_random = 0.0
    s.emit_life_random = 0.0
    s.emit_drag = 0.0
    s.emit_count_mode = 'BURST'
    s.emit_total = 10
    s.emit_life = 0.5
    for k, v in kw.items():
        setattr(s, k, v)
    return em


def _attr(em, name):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    if pc is None or name not in pc.attributes:
        return []
    return [getattr(v, 'value', None) for v in pc.attributes[name].data]


def test_spawn_on_death():
    par = sfh.sub('particles')
    em = _emitter()
    par.add_modifier(em, 'SPAWN', p_event='DEATH', p_spawn_count=5, p_spawn_life=2.0)
    sfh.pump(3)
    sfh.play(10)
    sfh.check(len(_attr(em, 'sf_id')) == 10, 'parents alive before death')
    sfh.play(20, first=11)  # parents die at 0.5 s (frame ~13)
    ids = _attr(em, 'sf_id')
    sfh.check(len(ids) == 50, f'{len(ids)} children, want 10 x 5')
    sfh.check(len(set(ids)) == len(ids) and min(ids) > 10, 'children need new, unique IDs')
    gens = _attr(em, 'sf_gen')
    sfh.check(set(gens) == {1.0}, f'generations {set(gens)}')


def test_generation_limit_stops_chain():
    par = sfh.sub('particles')
    em = _emitter(emit_life=0.2)
    par.add_modifier(em, 'SPAWN', p_event='DEATH', p_spawn_count=2, p_spawn_life=0.2, p_spawn_gens=2)
    sfh.pump(3)
    sfh.play(40)
    sfh.check(len(_attr(em, 'sf_id')) == 0, 'chain should end after 2 generations')


def test_spawn_on_collision():
    par = sfh.sub('particles')
    em = _emitter(emit_life=5.0)
    par.add_modifier(em, 'GRAVITY', p_amount=9.8)
    par.add_modifier(em, 'COLLIDE', p_bounce=0.3)
    par.add_modifier(em, 'SPAWN', p_event='COLLIDE', p_spawn_count=3, p_spawn_life=5.0, p_spawn_kill=True, p_spawn_gens=1)
    sfh.pump(3)
    sfh.play(40)  # falls 1 m in ~0.45 s
    gens = _attr(em, 'sf_gen')
    sfh.check(gens and all(g == 1.0 for g in gens), f'parents should die on the hit, gens {sorted(set(gens))}')
    sfh.check(len(gens) == 30, f'{len(gens)} sparks, want 30')


def test_spawn_at_age():
    par = sfh.sub('particles')
    em = _emitter(emit_life=5.0)
    par.add_modifier(em, 'SPAWN', p_event='AGE', p_spawn_age=0.5, p_spawn_count=4, p_spawn_life=5.0)
    sfh.pump(3)
    sfh.play(30)
    n = len(_attr(em, 'sf_id'))
    sfh.check(n == 50, f'{n} particles, want 10 parents + 40 children (fires once)')


def test_spawn_respects_max():
    par = sfh.sub('particles')
    em = _emitter(emit_total=100, emit_max=300)
    par.add_modifier(em, 'SPAWN', p_event='DEATH', p_spawn_count=10, p_spawn_life=5.0)
    sfh.pump(3)
    sfh.play(20)
    n = len(_attr(em, 'sf_id'))
    sfh.check(0 < n <= 300, f'{n} particles with Max 300 (100 deaths x 10 would be 1000)')
