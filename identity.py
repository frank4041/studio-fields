# SPDX-License-Identifier: GPL-3.0-or-later
"""Stable identities for caches and saved UI state.

Names change when the user renames something, and memory addresses (as_pointer) are reused
after undo or deletion, so neither may key a cache. Two kinds of key:

* runtime(id): Blender's session_uid. Unique in this session, survives renames and undo,
  changes when the file is reloaded. Use it for in-memory caches (dirty sets, draw caches).
* persistent(obj): a short random id stored on the object as the custom property '_sf_uid'
  (the leading underscore keeps it out of the Custom Properties panel). Saved with the file.
  Shift+D copies custom properties, so repair() gives copies their own id; call it when
  objects were added and after undo, redo and file load.
"""
import uuid
import bpy

KEY = '_sf_uid'


def runtime(idb):
    """Session key of an ID (object, node tree, ...), or None if it is gone."""
    try:
        return idb.session_uid
    except (AttributeError, ReferenceError):
        return None


def find_runtime(uid, collection=None):
    """The ID with this session key, or None. Walks the collection, so callers that need many
    lookups should build their own {key: id} map once."""
    if uid is None:
        return None
    for idb in (bpy.data.objects if collection is None else collection):
        if idb.session_uid == uid:
            return idb
    return None


def _new():
    return uuid.uuid4().hex[:12]


def persistent(obj, create=True):
    """Saved id of `obj`. Creates one when missing; returns None when that is not allowed
    (while Blender draws, or for linked data)."""
    try:
        value = obj.get(KEY)
    except (AttributeError, ReferenceError):
        return None
    if isinstance(value, str) and value:
        return value
    if not create or getattr(obj, 'library', None) is not None or getattr(obj, 'override_library', None) is not None:
        return None
    value = _new()
    try:
        obj[KEY] = value
    except Exception:  # read-only context (drawing) or non-editable data
        return None
    return value


# Saved with the id but describing the ORIGINAL's members: a copy given a new id drops them.
STALE = ('_sf_cascade', '_sf_baked')


def _local(idb):
    return idb.library is None and getattr(idb, 'override_library', None) is None


def repair(objects=None):
    """Make persistent ids unique, for objects and collections. When copies share one, the one
    created first in this session keeps it and the others get new ones (and lose the state
    saved under the old id). Pass every object (the default) so no collision is missed.
    Returns the IDs that got a new id."""
    changed = []
    pools = [bpy.data.objects if objects is None else objects]
    if objects is None:
        pools.append(bpy.data.collections)
    for ids in pools:
        owners = {}
        try:
            pool = [o for o in ids if _local(o)]
        except ReferenceError:
            continue
        for obj in sorted(pool, key=lambda o: o.session_uid):
            try:
                value = obj.get(KEY)
                if not isinstance(value, str) or not value:
                    continue
                if value in owners:
                    obj[KEY] = _new()
                    for k in STALE:
                        if k in obj:
                            del obj[k]
                    changed.append(obj)
                else:
                    owners[value] = obj
            except Exception:  # one bad ID must not stop the others
                continue
    return changed
