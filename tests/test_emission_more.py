# SPDX-License-Identifier: GPL-3.0-or-later
"""More emission options: pulse, grid/hex, rectangle, each vertex/face, inside a mesh."""
import bpy

import sfh


def _em(src=None, **kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, source=src, preset='NONE', location=(0, 0, 0), shape='OBJECT' if src else 'POINT')
    s = em.sf
    s.emit_speed = 0.0; s.emit_speed_random = 0.0; s.emit_drag = 0.0; s.emit_life = 50.0
    for k, v in kw.items():
        setattr(s, k, v)
    sfh.pump(3)
    return em


def _pts(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    return [em.matrix_world @ p.co for p in pc.points] if pc else []


def test_pulse():
    em = _em(emit_count_mode='PULSE', emit_total=10, emit_pulse=5, emit_start=1, emit_end=100)
    sfh.play(12)  # pulses on 1, 6, 11
    sfh.check(len(_pts(em)) == 30, f'{len(_pts(em))} after 3 pulses')


def test_grid_and_hex():
    em = _em(emit_from='GRID', emit_grid=(4, 3, 1), emit_box=(3.0, 2.0, 1.0), emit_count_mode='BURST')
    sfh.play(3)
    pts = _pts(em)
    sfh.check(len(pts) == 12, f'{len(pts)} grid points')
    xs = sorted({round(p.x, 3) for p in pts})
    sfh.check(xs == [-1.5, -0.5, 0.5, 1.5], f'grid x {xs}')
    em.sf.emit_grid_hex = True
    sfh.pump(3)
    sfh.play(3)
    xs = sorted({round(p.x, 3) for p in _pts(em)})
    sfh.check(len(xs) == 8, f'hex rows should be offset: x {xs}')


def test_rectangle_flat():
    em = _em(emit_from='RECT', emit_box=(4.0, 1.0, 9.0), emit_count_mode='BURST', emit_total=300)
    sfh.play(3)
    pts = _pts(em)
    sfh.check(len(pts) == 300 and all(abs(p.z) < 1e-4 and abs(p.x) <= 2.0 and abs(p.y) <= 0.5 for p in pts), 'rectangle bounds')
    sfh.check(max(p.x for p in pts) > 1.5, 'fills the width')


def test_each_vertex_and_face():
    bpy.ops.mesh.primitive_cube_add(location=(5, 0, 0))
    cube = bpy.context.object
    em = _em(cube, emit_mode='EACH_VERT', emit_count_mode='BURST')
    sfh.play(3)
    sfh.check(len(_pts(em)) == 8, f'{len(_pts(em))} on 8 vertices')
    em.sf.emit_mode = 'EACH_FACE'
    sfh.pump(3)
    sfh.play(3)
    pts = _pts(em)
    sfh.check(len(pts) == 6, f'{len(pts)} on 6 faces')
    sfh.check(all(abs(abs(p.x - 5) + abs(p.y) + abs(p.z) - 1.0) < 1e-3 for p in pts), 'face centres')


def test_inside_mesh():
    bpy.ops.mesh.primitive_uv_sphere_add(radius=1.0, location=(0, 0, 0), segments=32, ring_count=16)
    ball = bpy.context.object
    em = _em(ball, emit_mode='VOLUME', emit_rate=2400, emit_max=200000)
    sfh.play(25)  # ~1 s: ~2400
    pts = _pts(em)
    sfh.check(1600 < len(pts) < 3200, f'{len(pts)} born inside, want about 2400')
    sfh.check(all(p.length < 1.02 for p in pts), 'all inside the sphere')
    sfh.check(sum(p.length < 0.5 for p in pts) > 0.05 * len(pts), 'fills the middle, not just the shell')
