# SPDX-License-Identifier: GPL-3.0-or-later
"""Targeted cleanup. Never purge user data or another object's managed graph."""
import bpy

def prune(tree,keep=()):
    # One pass over the links (socket.links rescans every link each time: slow on big trees).
    feeds={}
    for link in tree.links:feeds.setdefault(link.to_node.name,[]).append(link.from_node.name)
    needed={n.name for n in tree.nodes if n.type=='GROUP_OUTPUT' or n.name in keep}
    pending=list(needed)
    while pending:
        for src in feeds.get(pending.pop(),()):
            if src not in needed:needed.add(src);pending.append(src)
    dead=[n for n in tree.nodes if n.name not in needed]
    if not dead:return
    if tree.animation_data:
        prefixes=tuple(n.path_from_id()+'.' for n in dead)
        for curve in [c for c in tree.animation_data.drivers if c.data_path.startswith(prefixes)]:
            tree.animation_data.drivers.remove(curve)
    for node in dead:tree.nodes.remove(node)

def drop_deleted_fields():
    """When a Field is deleted from the scene, take it out of every stack that used it, so no
    empty slot is left behind. Empty slots a user added on purpose (no Field yet) are kept.
    Undo brings the Field and its slots back together."""
    changed=False
    for obj in bpy.data.objects:
        if obj.library:continue
        hit=False
        for e in obj.sf.effects:
            for j in reversed(range(len(e.fields))):
                f=e.fields[j].field
                if e.fields[j].kind=='FIELD' and f is not None and not f.users_scene:
                    from . import layers
                    try:layers.remap_fields(e,layers.remove_mapping(len(e.fields),j))
                    except ValueError:pass
                    e.fields.remove(j);hit=True
            if hit:e.active_field=max(0,min(e.active_field,len(e.fields)-1))
        if hit:
            obj.sf.needs_rebuild=True;changed=True
    return changed


def may_delete():
    """Only explicit operators may delete datablocks; never the background update timer."""
    from . import updates
    return not updates.BACKGROUND


def cleanup(owner):
    # Iteration accounts for dependencies between material snapshots. Never
    # remove a group/material with users or one explicitly marked Fake User.
    if not may_delete():return
    while True:
        removed=0
        for material in list(bpy.data.materials):
            if material.get('sf_mix_owner')==owner and material.users==0 and not material.use_fake_user:
                bpy.data.materials.remove(material);removed+=1
        for tree in list(bpy.data.node_groups):
            owned=(tree.get('sf_material_owner')==owner or tree.get('sf_owner')==owner or tree.get('sf_bend_owner')==owner or tree.get('sf_conform_owner')==owner or tree.get('sf_posemorph_owner')==owner or tree.get('sf_weightmap_owner')==owner or tree.get('sf_dissolve_owner')==owner)
            if owned and tree!=owner.sf.group and tree.users==0 and not tree.use_fake_user:
                bpy.data.node_groups.remove(tree);removed+=1
        if not removed:break
