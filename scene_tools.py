# SPDX-License-Identifier: GPL-3.0-or-later
"""Undoable source organization and explicit managed-collection visibility."""
import bpy,json
KEY='sf_source_original_state'

def disable_sources(collection,scene):
    # Only the add-on-owned collection, never the user's original collections.
    if not collection.get('sf_source_collection'):return
    collection.hide_render=True
    def walk(layer):
        # Hidden, not excluded: excluded objects leave the depsgraph, so an animated
        # source would stop playing inside its clones.
        if layer.collection==collection:
            layer.exclude=False;layer.hide_viewport=True
        for child in layer.children:walk(child)
    for view_layer in scene.view_layers:walk(view_layer.layer_collection)

def organize(source,scene,view_layer):
    if source is None or source.library:return
    if KEY in source:
        for collection in source.users_collection:
            if collection.get('sf_source_collection'):disable_sources(collection,scene)
        return
    if any(other!=scene and source.name in other.objects for other in bpy.data.scenes):return
    data={'collections':[c.name for c in source.users_collection],'hide_render':source.hide_render,'hide_viewport':source.hide_get(view_layer=view_layer)}
    collection=next((c for c in scene.collection.children if c.get('sf_source_collection')),None)
    if collection is None:
        collection=bpy.data.collections.new('Studio Fields · Sources');collection['sf_source_collection']=True;scene.collection.children.link(collection)
    if source.name not in collection.objects:collection.objects.link(source)
    for c in list(source.users_collection):
        if c!=collection:c.objects.unlink(source)
    source[KEY]=json.dumps(data);source.hide_render=True
    # Collection exclusion handles viewport visibility, including future additions.
    disable_sources(collection,scene)

def restore(source,scene,view_layer,drop_empty=True):
    if source is None or KEY not in source:return False
    data=json.loads(source[KEY]);collections=[bpy.data.collections.get(name) for name in data['collections']];collections=[c for c in collections if c and not c.get('sf_source_collection')]
    if not collections:collections=[scene.collection]
    for collection in collections:
        if source.name not in collection.objects:collection.objects.link(source)
    for collection in list(source.users_collection):
        if collection.get('sf_source_collection'):
            collection.objects.unlink(source)
            if drop_empty and not collection.objects and not collection.children:bpy.data.collections.remove(collection)
    view_layer.update()
    source.hide_render=data['hide_render'];source.hide_set(data['hide_viewport'],view_layer=view_layer);del source[KEY];return True


def _in_use(source):
    """Does any live cloner / DynaCurve still use this hidden original?"""
    for o in bpy.data.objects:
        s=o.sf
        if ((s.kind=='CLONER' and s.source==source) or (s.kind=='DYNACURVE' and s.dyna_mesh==source)) and o.users_scene:return True
    return False


def release_orphans():
    """An original hidden for a cloner comes back when its last cloner is deleted, instead of
    staying invisible in the Sources collection. Moves collection links only (no data removed),
    so it is safe from the update timer; Undo brings the cloner and the hidden state back."""
    back=[]
    for src in bpy.data.objects:
        if KEY not in src or src.library or not src.users_scene:continue
        if not any(c.get('sf_source_collection') for c in src.users_collection):continue
        if _in_use(src):continue
        for scene in list(src.users_scene):
            try:
                if restore(src,scene,scene.view_layers[0],drop_empty=False):back.append(src.name)
            except Exception as exc:print('Studio Fields: could not bring back',src.name,exc)
            break
    return back
