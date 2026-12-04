# SPDX-License-Identifier: GPL-3.0-or-later
"""Smoke test: the add-on registers, its main tools build and evaluate, and it unregisters."""
import bpy

import sfh


def test_field_cloner_emitter_build():
    eng = sfh.sub('engine')
    par = sfh.sub('particles')
    C = bpy.context
    f = eng.make_field(C, 'SPHERE', location=(0, 0, 0))
    sfh.check(f.sf.group is not None, 'Field has no node group')
    cl = eng.make_cloner(C, location=(0, 0, 0))
    sfh.check(any(m.type == 'NODES' for m in cl.modifiers), 'cloner has no Geometry Nodes modifier')
    em = par.make(C, preset='BUBBLES', location=(0, 0, 0))
    sfh.play(12)
    n = sfh.point_count(em)
    sfh.check(n > 0, f'emitter made no particles by frame 12 (count {n})')
    sfh.pump(3)


def wtest_screenshot_helper():
    import os
    import tempfile
    path = os.path.join(tempfile.mkdtemp(prefix='sfshot_'), 'view.png')
    try:
        sfh.screenshot(path)
        img = bpy.data.images.load(path)
        w, h = img.size
        bpy.data.images.remove(img)
        sfh.check(w > 100 and h > 100, f'screenshot is {w}x{h}')
    finally:
        sfh.close_extra_windows()


def test_identity_keys():
    ident = sfh.sub('identity')
    a = bpy.data.objects.new('A', None)
    bpy.context.scene.collection.objects.link(a)
    key = ident.persistent(a)
    sfh.check(key and ident.persistent(a) == key, 'persistent id not stable')
    b = a.copy()
    bpy.context.scene.collection.objects.link(b)
    sfh.check(ident.persistent(b) == key, 'a copy should start with the same id (that is the bug repair fixes)')
    changed = ident.repair()
    sfh.check(changed == [b], f'repair should re-key only the copy, got {[o.name for o in changed]}')
    sfh.check(ident.persistent(a) == key and ident.persistent(b) != key, 'original must keep its id')
    sfh.check(ident.runtime(a) != ident.runtime(b), 'session keys must differ')
    a.name = 'Renamed'
    sfh.check(ident.find_runtime(ident.runtime(a)) == a, 'session key must survive a rename')
