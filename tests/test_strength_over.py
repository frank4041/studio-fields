# SPDX-License-Identifier: GPL-3.0-or-later
"""Strength over life / speed scales a modifier per particle."""
import bpy

import sfh


def _fall(**over):
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_speed = 0.0; s.emit_speed_random = 0.0; s.emit_drag = 0.0
    s.emit_count_mode = 'BURST'; s.emit_total = 20; s.emit_life = 2.0; s.emit_life_random = 0.0
    par.add_modifier(em, 'GRAVITY', p_amount=10.0, **over)
    sfh.pump(3)
    sfh.play(25)  # ~1 s: half the life
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    v = [d.vector.length for d in pc.attributes['velocity'].data]
    return sum(v) / len(v)


def test_constant():
    sfh.close(_fall(), 10.0, 0.6, 'plain gravity after 1 s')


def test_over_life_fades():
    # Strength 1 -> 0 over 2 s: after 1 s, speed = integral of 10(1 - t/2) = 7.5.
    sfh.close(_fall(p_over='LIFE', p_over_start=1.0, p_over_end=0.0), 7.5, 0.6, 'gravity fading over life')


def test_over_speed_caps():
    # Strength 1 -> 0 as speed goes 0 -> 4: speed approaches 4 and never passes it.
    v = _fall(p_over='SPEED', p_over_start=1.0, p_over_end=0.0, p_over_speed=4.0)
    sfh.check(2.5 < v < 4.0, f'speed {v:.2f} should creep toward 4')
