# SPDX-License-Identifier: GPL-3.0-or-later
"""Kill Outside Camera: particles leaving the view are removed, ones inside survive."""
import math

import bpy

import sfh


def _setup(**kw):
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = 1920, 1080
    cd = bpy.data.cameras.new('Cam')
    cam = bpy.data.objects.new('Cam', cd)
    sc.collection.objects.link(cam)
    cam.location = (0, -10, 0)
    cam.rotation_euler = (math.radians(90), 0, 0)  # looks along +Y at the origin
    sc.camera = cam
    par = sfh.sub('particles')
    em = par.make(bpy.context, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_direction = 'RANDOM'; s.emit_speed = 6.0; s.emit_speed_random = 0.0; s.emit_drag = 0.0
    s.emit_count_mode = 'BURST'; s.emit_total = 500; s.emit_life = 10.0
    s.emit_cam_kill = True; s.emit_cam_margin = 0.0
    for k, v in kw.items():
        setattr(s, k, v)
    sfh.pump(3)
    return em, cam


def _pts(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    return [em.matrix_world @ p.co for p in pc.points] if pc else []


def _in_view(cam, p, margin=0.0):
    loc = cam.matrix_world.inverted() @ p
    depth = -loc.z
    if depth <= 0:
        return False
    sc = bpy.context.scene
    big = max(sc.render.resolution_x, sc.render.resolution_y)
    t = math.tan(cam.data.angle / 2) * (1 + margin)
    return abs(loc.x) / depth < t * sc.render.resolution_x / big + 1e-3 and abs(loc.y) / depth < t * sc.render.resolution_y / big + 1e-3


def test_only_visible_particles_left():
    em, cam = _setup()
    sfh.play(30)  # 7.5 m out: many past the frame edges
    pts = _pts(em)
    sfh.check(50 < len(pts) < 500, f'{len(pts)} left of 500')
    out = [p for p in pts if not _in_view(cam, p)]
    sfh.check(not out, f'{len(out)} particles outside the view survived')


def test_off_by_default():
    em, _ = _setup(emit_cam_kill=False)
    sfh.play(30)
    sfh.check(len(_pts(em)) == 500, 'nothing should die when the option is off')


def test_orthographic_camera():
    em, cam = _setup()
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = 6.0
    sfh.pump(3)
    sfh.play(30)
    pts = _pts(em)
    sc = bpy.context.scene
    out = [p for p in pts if abs(p.x) > 3.0 + 1e-3 or abs(p.z) > 3.0 * sc.render.resolution_y / sc.render.resolution_x + 1e-3]
    sfh.check(pts and not out, f'{len(out)} of {len(pts)} outside the orthographic frame')
