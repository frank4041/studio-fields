# SPDX-License-Identifier: GPL-3.0-or-later
"""Helpers for Studio Fields tests. Import with `import sfh` (boot.py puts it on sys.path).

Each test function runs after sfh.fresh(), so it starts from an empty scene with the add-on
enabled. Background runs have no timers: call sfh.pump() to run the add-on's update timer
body by hand. wtest_* functions only run with a window (run.ps1 -Window).
"""
import importlib

import bpy

PKG = None  # package name of the enabled add-on, e.g. 'bl_ext.user_default.studio_fields'
NAME = 'bl_ext.user_default.studio_fields'


class Skip(Exception):
    """Raise to skip the current test."""


def _raise(exc):
    raise exc


def enable():
    global PKG
    import addon_utils
    try:
        bpy.ops.extensions.repo_refresh_all()
    except Exception:
        pass
    mod = addon_utils.enable(NAME, default_set=True, handle_error=_raise)
    if mod is None:
        raise RuntimeError('Studio Fields could not be enabled as ' + NAME)
    PKG = NAME
    return mod


def disable():
    import addon_utils
    addon_utils.disable(PKG, default_set=True, handle_error=_raise)


def sub(name):
    """A Studio Fields module, e.g. sub('engine')."""
    return importlib.import_module(PKG + '.' + name)


def ctx():
    return bpy.context


def fresh():
    """Empty the file (objects, collections, meshes, node groups, ...) but keep the add-on."""
    scene = bpy.context.scene
    for c in list(scene.collection.children):
        scene.collection.children.unlink(c)
    data = bpy.data
    for coll in (data.objects, data.collections, data.meshes, data.curves, data.pointclouds,
                 data.node_groups, data.materials, data.textures, data.images, data.lights,
                 data.cameras, data.actions):
        items = [x for x in coll if x.library is None]
        if items:
            data.batch_remove(items)
    vl = bpy.context.view_layer
    vl.active_layer_collection = vl.layer_collection
    scene.frame_start, scene.frame_end = 1, 250
    scene.frame_set(1)
    scene.cursor.location = (0.0, 0.0, 0.0)
    try:
        up = sub('updates')
        up.DIRTY.clear()
        up.LAST_OBJECT_COUNT = -1
    except Exception:
        pass
    vl.update()


def evaluate():
    """Update the view layer and return the evaluated depsgraph."""
    bpy.context.view_layer.update()
    return bpy.context.evaluated_depsgraph_get()


def frame(n, subframe=0.0):
    bpy.context.scene.frame_set(n, subframe=subframe)
    return evaluate()


def play(last, first=None):
    """Step frame by frame (simulations need every frame) and return the depsgraph."""
    scene = bpy.context.scene
    start = scene.frame_start if first is None else first
    for f in range(start, last + 1):
        scene.frame_set(f)
    return evaluate()


def pump(times=1):
    """Run the add-on's update-timer body (background runs have no timers)."""
    up = sub('updates')
    was = up.ENABLED
    up.ENABLED = True
    try:
        for _ in range(times):
            up._pump()
    finally:
        up.ENABLED = was


def point_count(obj):
    """Points in the evaluated geometry of `obj` (point cloud, mesh vertices and instances)."""
    dg = evaluate()
    ev = obj.evaluated_get(dg)
    total = 0
    try:
        gs = ev.evaluated_geometry()
    except Exception:
        gs = None
    if gs is not None:
        for attr in ('pointcloud', 'mesh'):
            g = getattr(gs, attr, None)
            if g is not None:
                total += len(g.points) if attr == 'pointcloud' else len(g.vertices)
        inst = getattr(gs, 'instances_pointcloud', None)
        if callable(inst):
            pc = inst()
            if pc is not None:
                total += len(pc.points)
        return total
    data = getattr(ev, 'data', None)
    if data is not None and hasattr(data, 'vertices'):
        return len(data.vertices)
    return 0


def check(cond, msg='check failed'):
    if not cond:
        raise AssertionError(msg)


def close(a, b, tol=1e-4, msg=''):
    if abs(a - b) > tol:
        raise AssertionError(f'{msg} {a!r} != {b!r} (tolerance {tol})')


def need_window():
    if bpy.app.background:
        raise Skip('needs a window (run.ps1 -Window)')


def view3d():
    """(window, area, region) of the first 3D viewport, for context.temp_override()."""
    need_window()
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                region = next(r for r in area.regions if r.type == 'WINDOW')
                return win, area, region
    raise Skip('no 3D viewport in this window layout')


def area_override(area_type='VIEW_3D', region_type='WINDOW'):
    """Keyword arguments for context.temp_override() pointing at an area of that type."""
    need_window()
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == area_type:
                region = next((r for r in area.regions if r.type == region_type), None)
                if region is not None:
                    return dict(window=win, screen=win.screen, area=area, region=region)
    raise Skip(f'no {area_type} area')


def redraw():
    """Draw every window now, so draw handlers run."""
    win, area, region = view3d()
    with bpy.context.temp_override(window=win, area=area, region=region):
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)


def view_window(area_type='VIEW_3D'):
    """(window, area) of a separate window holding one editor of that type (window runs only).
    The main window can sit under the first-run splash, and screenshot_area of it saves 1x1
    images, so screenshots come from a window of their own. Close it with close_extra_windows()."""
    need_window()
    wm = bpy.context.window_manager
    for win in list(wm.windows)[1:]:
        if len(win.screen.areas) == 1 and win.screen.areas[0].type == area_type:
            return win, win.screen.areas[0]
    win, area, region = view3d()
    with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
        bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
    win = wm.windows[-1]
    area = win.screen.areas[0]
    if area.type != area_type:
        area.type = area_type
    return win, area


def close_extra_windows(keep=1):
    """Close every window after the first `keep` (by default all but the main one)."""
    wm = bpy.context.window_manager
    for win in list(wm.windows)[keep:]:
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.wm.window_close()


def screenshot(path, area_type='VIEW_3D'):
    """Save an editor as a PNG from its own window (see view_window). Window runs only."""
    win, area = view_window(area_type)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=2)
        bpy.ops.screen.screenshot(filepath=path)
    return path
