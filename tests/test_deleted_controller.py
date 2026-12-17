# SPDX-License-Identifier: GPL-3.0-or-later
"""A deformer controller removed with Blender's Delete lingers in bpy.data (its own node trees
still point at it). It must vanish from the Stack tags, the 'On <mesh>' chips and the tool
panel, and come back after undo puts it back in the scene."""
import time

import bpy

import sfh


def _stack_tags(obj):
    st = sfh.sub('stack')
    st.SHOWN[0] = time.monotonic(); st.LAST_SYNC[0] = None
    bpy.context.window_manager['_sf_stack_sig'] = ''
    st.sync()
    import json
    for it in bpy.context.window_manager.sf_stack:
        if it.kind == 'GROUP' and it.owner == obj:
            return [t[3] for t in json.loads(it.tags or '[]')]
    return []


def _delete(ob):
    """What Blender's Delete leaves behind: out of every collection, still in bpy.data."""
    for c in list(ob.users_collection):
        c.objects.unlink(ob)


def _setup():
    bend = sfh.sub('bend')
    bpy.ops.mesh.primitive_cube_add()
    cube = bpy.context.active_object; cube.name = 'Cube'
    keep = bend.make(bpy.context, cube, kind='BEND')
    gone = bend.make(bpy.context, cube, kind='BULGE')
    sfh.pump()
    return cube, keep, gone


def test_deleted_controller_leaves_stack():
    cube, keep, gone = _setup()
    assert sorted(_stack_tags(cube)) == sorted([keep.name, gone.name]), _stack_tags(cube)
    _delete(gone)
    assert gone.name in bpy.data.objects, 'test setup: controller should linger in bpy.data'
    assert _stack_tags(cube) == [keep.name], _stack_tags(cube)


def test_deleted_controller_leaves_chips_and_panel():
    cube, keep, gone = _setup()
    panel = sfh.sub('panel'); ui = sfh.sub('ui')
    _delete(gone)
    assert [c.name for c, *_ in panel.attached(cube)] == [keep.name]
    # Make the dead controller's modifier active: the panel must not open the dead controller.
    dead_mod = next(m for m in cube.modifiers if m.node_group and m.node_group.get('sf_bend_controller') == gone)
    cube.modifiers.active = dead_mod
    bpy.context.view_layer.objects.active = cube
    assert ui.editor_object(bpy.context) != gone


def test_controller_back_in_scene_shows_again():
    cube, keep, gone = _setup()
    _delete(gone)
    bpy.context.scene.collection.objects.link(gone)  # what undo does
    assert sorted(_stack_tags(cube)) == sorted([keep.name, gone.name])
