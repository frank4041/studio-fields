# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve 0.6 mask defaults without touching scene data during registration."""
import bpy
from bpy.app.handlers import persistent

@persistent
def preserve_old_mask_space(*args):
    objects=getattr(bpy.data,'objects',None)
    if objects is None or not hasattr(bpy.types.Object,'sf'):
        return
    for obj in objects:
        if obj.library or obj.sf.kind!='CLONER':continue
        tree=obj.sf.group
        # Before 0.16 a Fracture cloner always used a pre-broken Source: keep that for old files.
        if obj.sf.clone_mode=='FRACTURE' and tree and tree.get('sf_cloner_version',0)<10 and not obj.sf.is_property_set('frac_break'):
            obj.sf.frac_break=False
        if tree and tree.get('sf_cloner_version',0)<7:
            for layer in obj.sf.effects:
                if not layer.is_property_set('sample_current'):layer.sample_current=False

def deferred_migration():
    # Add-on enable runs inside Blender's RestrictBlend context. A timer runs
    # after that context exits, not during register(). Do not retain scene IDs.
    if not hasattr(bpy.types.Object,'sf'):return None
    if not hasattr(bpy.data,'objects'):return .1
    preserve_old_mask_space()
    return None

def register():
    if preserve_old_mask_space not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(preserve_old_mask_space)
    if hasattr(bpy.data,'objects'):
        preserve_old_mask_space()
    elif not bpy.app.timers.is_registered(deferred_migration):
        bpy.app.timers.register(deferred_migration,first_interval=.1)

def unregister():
    if bpy.app.timers.is_registered(deferred_migration):
        bpy.app.timers.unregister(deferred_migration)
    if preserve_old_mask_space in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(preserve_old_mask_space)
