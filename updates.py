# SPDX-License-Identifier: GPL-3.0-or-later
"""Queue evaluation tags only. Never rebuild Blender datablocks from callbacks."""
import bpy
from bpy.app.handlers import persistent

DIRTY = {}  # session key -> last known name; no RNA references retained over undo/file loading
# True while the update timer is working. Deleting datablocks outside an undo step corrupts
# Blender's undo memory (crash on Ctrl+Z), so background code must never remove IDs.
# Unused datablocks are dropped by Blender when the file is saved anyway.
BACKGROUND = False
ENABLED = False
BUSY = False
SCENE_DIRTY = False
LAST_OBJECT_COUNT = -1
STAMP = 0  # bumps on every depsgraph update; the Stack only re-scans when it moved
LAST_TOOLS = None


SLOW=0
HINT={}  # objects whose settings changed (session key -> name): auto_apply adds them to its short list
DEFERRED={}  # (session_uid, action_key) -> (last known name, fn(obj)); cleared on undo/load/unregister
# Debug counters for tests: full walks of bpy.data.objects made by this module.
SCANS={'resolve':0,'controllers':0,'rescan':0}

def mark(owner):
    # Keyed by session_uid, so renaming the object before the timer runs loses nothing.
    if not isinstance(owner,bpy.types.Object):return
    try:
        if owner.library:return
        key=owner.session_uid;name=owner.name
    except (AttributeError, ReferenceError):
        return
    HINT[key]=name;DIRTY[key]=name


def defer(owner, action_key, fn):
    """Queue a one-shot data edit for `owner` to run on the next pump tick (never inside a callback).
    Keyed by (session_uid, action_key) so rapid slider drags coalesce and renames stay safe."""
    if not isinstance(owner, bpy.types.Object):
        return
    try:
        if owner.library:
            return
        DEFERRED[(owner.session_uid, action_key)] = (owner.name, fn)
    except (AttributeError, ReferenceError):
        return


def _run_deferred():
    if not DEFERRED:
        return
    pending = dict(DEFERRED)
    DEFERRED.clear()
    keys = {uid: name for (uid, _), (name, _) in pending.items()}
    found = {o.session_uid: o for o in _resolve(keys)}
    for (uid, action_key), (_, fn) in pending.items():
        obj = found.get(uid)
        if obj is None:
            continue
        try:
            fn(obj)
        except Exception as exc:
            _report(f'deferred:{action_key}', exc)


def _resolve(keys):
    """{session key: name} -> live local objects. The name finds it at once; only when it was
    renamed (or deleted) is bpy.data.objects walked, once per call."""
    out=[];lost=[]
    for key,name in keys.items():
        o=bpy.data.objects.get(name)
        if o is not None and o.session_uid==key:out.append(o)
        else:lost.append(key)
    if lost:
        SCANS['resolve']+=1
        by={o.session_uid:o for o in bpy.data.objects}
        out+=[by[k] for k in lost if k in by]
    return [o for o in out if o.library is None]


def take_hints():
    """Current names of the objects marked since the last call (auto_apply's short list)."""
    keys=dict(HINT);HINT.clear()
    return {o.name for o in _resolve(keys)} if keys else set()


# ---- controller -> owner objects, so a deformer edit doesn't walk every modifier in the file
CTRL_KEYS=('sf_bend_controller','sf_conform_controller','sf_posemorph_controller','sf_weightmap_controller','sf_dissolve_controller')
OWNERS=None  # controller key -> {owner key: owner name}; None = rebuild on next use


def _controller(mod):
    tree=mod.node_group if mod.type=='NODES' else None
    if tree is None:return None
    for k in CTRL_KEYS:  # same order as before: the first one set wins
        c=tree.get(k)
        if c:return c
    return None


def invalidate(owner=None,controller=None):
    """Studio Fields attached, moved or copied a controlled modifier. With owner and controller
    the pair is just added; with nothing the map is rebuilt when next needed."""
    global OWNERS
    if owner is None or controller is None:OWNERS=None;return
    if OWNERS is None:return
    try:OWNERS.setdefault(controller.session_uid,{})[owner.session_uid]=owner.name
    except (AttributeError, ReferenceError):OWNERS=None


def controller_owners():
    global OWNERS
    if OWNERS is None:
        SCANS['controllers']+=1;m={}
        for obj in bpy.data.objects:
            if obj.library:continue
            for mod in obj.modifiers:
                c=_controller(mod);k=getattr(c,'session_uid',None)
                if k is not None:m.setdefault(k,{})[obj.session_uid]=obj.name
        OWNERS=m
    return OWNERS


def _touch_owners(ctrl_keys,tagged):
    """Tag every object whose Studio Fields modifier reads one of these controllers.
    Entries are checked on use: detached or deleted owners just drop out."""
    m=controller_owners();want={k:m[k] for k in ctrl_keys if k in m}
    if not want:return
    pairs={}
    for k,owners in want.items():pairs.update(owners)
    found={o.session_uid:o for o in _resolve(pairs)}
    for k,owners in want.items():
        for okey in list(owners):
            obj=found.get(okey);hit=False
            if obj is not None:
                for mod in obj.modifiers:
                    c=_controller(mod)
                    if c is not None and getattr(c,'session_uid',None)==k:mod.node_group.update_tag();hit=True
            if not hit:del owners[okey];continue
            owners[okey]=obj.name
            obj.update_tag(refresh={'OBJECT'})
            if obj not in tagged:tagged.append(obj)


@persistent
def check_lifecycle(*args):
    global LAST_OBJECT_COUNT,SCENE_DIRTY,STAMP,OWNERS
    if args:STAMP+=1
    count=(len(bpy.data.objects),sum(len(scene.objects) for scene in bpy.data.scenes))
    if count!=LAST_OBJECT_COUNT:
        LAST_OBJECT_COUNT=count;SCENE_DIRTY=True;OWNERS=None


def flush():
    """Tag what was marked. Returns the objects tagged (tests read it)."""
    global BUSY,SCENE_DIRTY
    check_lifecycle()
    if BUSY:
        return []
    BUSY = True
    tagged=[]
    try:
        if SCENE_DIRTY:
            SCENE_DIRTY=False
            global LAST_TOOLS
            try:
                from . import maintenance
                maintenance.drop_deleted_fields()
            except Exception as exc:_report('field cleanup',exc)
            # Only when a Studio Fields object itself appeared or went away: adding or deleting
            # ordinary objects must not re-evaluate every effect in the scene.
            tools=frozenset((o.name_full,tuple(s.name for s in o.users_scene)) for o in bpy.data.objects if o.sf.kind!='NONE')
            if tools!=LAST_TOOLS:
                LAST_TOOLS=tools
                # Dependency invalidation only, never rebuilding or deleting data.
                for tree in bpy.data.node_groups:
                    if tree.get('studio_fields'):tree.update_tag()
                for obj in bpy.data.objects:
                    if obj.sf.kind!='NONE' or any(m.type=='NODES' and m.node_group and m.node_group.get('studio_fields') for m in obj.modifiers):
                        obj.update_tag(refresh={'OBJECT'})
                # A deleted cloner gives its hidden original back.
                try:
                    from . import scene_tools
                    scene_tools.release_orphans()
                except Exception as exc:_report('source restore',exc)
        keys=dict(DIRTY)
        DIRTY.clear()
        ctrl_keys=set()
        for owner in (_resolve(keys) if keys else ()):
            owner.update_tag(refresh={'OBJECT'});tagged.append(owner)
            if owner.sf.group:
                owner.sf.group.update_tag()
            if owner.sf.kind in {'BEND','TWIST','CONFORM','POSEMORPH','BULGE','TAPER','SHEAR','WEIGHTMAP','DISSOLVE'}:ctrl_keys.add(owner.session_uid)
        # The meshes these controllers deform, from the cached map: no scene scan per batch.
        if ctrl_keys:_touch_owners(ctrl_keys,tagged)
    finally:
        BUSY = False
    return tagged


TICK=0
ADOPTED_COUNT=None
HIER_STAMP=None
PUID_CHECK=False  # set after a file load: older files may hold copies sharing helpers
RESCAN_KEY=None


def _safety_net(engine):
    global RESCAN_KEY
    key=(STAMP,LAST_OBJECT_COUNT)
    if key==RESCAN_KEY:return False
    RESCAN_KEY=key;SCANS['rescan']+=1
    engine.sf_objects(refresh=True)
    invalidate()  # finds modifiers copied outside Studio Fields (Copy Modifiers to Selected)
    return True


def pump():
    global BACKGROUND
    if not ENABLED:
        return None
    BACKGROUND = True
    try:
        return _pump()
    finally:
        BACKGROUND = False


def _pump():
    # Dependency tags, not data edits; safe to coalesce. No scene rebuilding.
    check_lifecycle()
    if DIRTY or SCENE_DIRTY:
        flush()
    if DEFERRED:
        _run_deferred()
    global ADOPTED_COUNT,PUID_CHECK
    if ADOPTED_COUNT!=LAST_OBJECT_COUNT:
        # Objects were added: copies of meshes with deformers get their own setup.
        ADOPTED_COUNT=LAST_OBJECT_COUNT;PUID_CHECK=PUID_CHECK or True
        try:
            from . import identity;identity.repair()
        except Exception as exc:_report('identity',exc)
        try:
            from . import duplicates;duplicates.adopt()
        except Exception as exc:_report('duplicates',exc)
    if PUID_CHECK:
        # Copied particle modifiers get their own colour ramp and scale curve. After a load the
        # cached tool list may still describe the old file, so walk every object then.
        pool=bpy.data.objects if PUID_CHECK=='LOAD' else None;PUID_CHECK=False
        try:
            from . import particles;particles.repair_uids(pool)
        except Exception as exc:_report('particle copies',exc)
    # Structural changes rebuild here, on the timer, never inside property callbacks.
    try:
        from . import panel, stack, icons
        icons.recolour_once()
        global TICK
        TICK=(TICK+1)%6
        if TICK==0:
            from . import engine
            global SLOW
            SLOW=(SLOW+1)%6
            # Safety net for tools whose type changed without an object being added: a full
            # rescan every ~3 s (adding/removing objects or editing settings rescans at once),
            # skipped when nothing changed since the last one.
            if SLOW==0:_safety_net(engine)
            engine.upgrade_effectors()
            engine.upgrade_fields()
            engine.prune_missing()
            from . import fracture
            fracture.watch()
            engine.purge_retired()
        panel.auto_apply()
        global HIER_STAMP
        if HIER_STAMP!=STAMP:
            HIER_STAMP=STAMP
            screen=getattr(bpy.context,'screen',None)
            if not (screen and screen.is_animation_playing):
                from . import hierarchy;hierarchy.sync()
        stack.sync()
    except Exception as exc:
        _report('auto-apply',exc)
    return 0.08


_LAST_ERROR={}


def _report(where,exc):
    """The timer runs 12 times a second: print each distinct error once, not on every tick."""
    msg=f'{type(exc).__name__}: {exc}'
    if _LAST_ERROR.get(where)!=msg:
        _LAST_ERROR[where]=msg
        print(f'Studio Fields {where}:',msg)


@persistent
def before_history_or_load(*args):
    global OWNERS
    DIRTY.clear();HINT.clear();DEFERRED.clear();OWNERS=None


@persistent
def after_load(*args):
    # A freshly loaded file has no undo history yet: one-time upgrades are safe here.
    try:
        from . import engine
        engine.upgrade_effectors()
        engine.upgrade_fields()
        from . import fracture
        fracture.purge()  # helpers of deleted Fracture cloners
    except Exception as exc:print('Studio Fields upgrade:',exc)
    global PUID_CHECK
    PUID_CHECK='LOAD'  # files saved before the fix may hold particle modifiers sharing helpers


@persistent
def after_history(*args):
    global SCENE_DIRTY,LAST_TOOLS,STAMP,OWNERS,ADOPTED_COUNT
    SCENE_DIRTY=True;LAST_TOOLS=None;STAMP+=1;OWNERS=None
    # Undo can restore a copy taken before the timer repaired it (same object count): the next
    # pump reruns identity.repair, duplicates.adopt and repair_uids.
    ADOPTED_COUNT=None
    # Redo can bring back a copy that still shares its saved id; only ids are written here.
    try:
        from . import identity;identity.repair()
    except Exception as exc:_report('identity',exc)
    # Resolve all IDs afresh, never hold old pointers across history changes.
    for obj in bpy.data.objects:
        if obj.sf.kind != 'NONE':
            mark(obj)


def register():
    global ENABLED
    ENABLED = True
    for group, fn in [(bpy.app.handlers.depsgraph_update_post,check_lifecycle),
                      (bpy.app.handlers.undo_pre,before_history_or_load),
                      (bpy.app.handlers.redo_pre,before_history_or_load),
                      (bpy.app.handlers.load_pre,before_history_or_load),
                      (bpy.app.handlers.undo_post,after_history),
                      (bpy.app.handlers.redo_post,after_history),
                      (bpy.app.handlers.load_post,after_history),
                      (bpy.app.handlers.load_post,after_load)]:
        if fn not in group:group.append(fn)
    if not bpy.app.background and not bpy.app.timers.is_registered(pump):
        bpy.app.timers.register(pump,first_interval=0.08,persistent=True)


def unregister():
    global ENABLED
    ENABLED = False
    DIRTY.clear();HINT.clear();DEFERRED.clear()
    if bpy.app.timers.is_registered(pump):bpy.app.timers.unregister(pump)
    for group, fn in [(bpy.app.handlers.depsgraph_update_post,check_lifecycle),
                      (bpy.app.handlers.undo_pre,before_history_or_load),
                      (bpy.app.handlers.redo_pre,before_history_or_load),
                      (bpy.app.handlers.load_pre,before_history_or_load),
                      (bpy.app.handlers.undo_post,after_history),
                      (bpy.app.handlers.redo_post,after_history),
                      (bpy.app.handlers.load_post,after_history),
                      (bpy.app.handlers.load_post,after_load)]:
        if fn in group:group.remove(fn)
