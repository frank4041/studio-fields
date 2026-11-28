# SPDX-License-Identifier: GPL-3.0-or-later
"""Queue evaluation tags only. Never rebuild Blender datablocks from callbacks."""
import bpy
from bpy.app.handlers import persistent

DIRTY = set()  # names only; no RNA references retained over undo/file loading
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
HINT=set()  # objects whose settings changed: auto_apply adds them to its short list

def mark(owner):
    try:
        HINT.add(owner.name)
        DIRTY.add(owner.name_full)
    except (AttributeError, ReferenceError):
        pass


@persistent
def check_lifecycle(*args):
    global LAST_OBJECT_COUNT,SCENE_DIRTY,STAMP
    if args:STAMP+=1
    count=(len(bpy.data.objects),sum(len(scene.objects) for scene in bpy.data.scenes))
    if count!=LAST_OBJECT_COUNT:
        LAST_OBJECT_COUNT=count;SCENE_DIRTY=True


def flush():
    global BUSY,SCENE_DIRTY
    check_lifecycle()
    if BUSY:
        return
    BUSY = True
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
        names = tuple(DIRTY)
        DIRTY.clear()
        bend_names=set()
        for name in names:
            owner=bpy.data.objects.get(name)
            if owner is None or owner.library:
                continue
            owner.update_tag(refresh={'OBJECT'})
            if owner.sf.group:
                owner.sf.group.update_tag()
            if owner.sf.kind in {'BEND','TWIST','CONFORM','POSEMORPH','BULGE','TAPER','SHEAR','WEIGHTMAP','DISSOLVE'}:bend_names.add(owner.name_full)
        # One read-only scan per batch, not a full scene scan per numeric callback.
        if bend_names:
            for obj in bpy.data.objects:
                if obj.library:continue
                for mod in obj.modifiers:
                    tree=mod.node_group if mod.type=='NODES' else None
                    ctrl=(tree.get('sf_bend_controller') or tree.get('sf_conform_controller') or tree.get('sf_posemorph_controller') or tree.get('sf_weightmap_controller') or tree.get('sf_dissolve_controller')) if tree else None
                    if ctrl and ctrl.name_full in bend_names:
                        tree.update_tag()
                        obj.update_tag(refresh={'OBJECT'})
    finally:
        BUSY = False


TICK=0
ADOPTED_COUNT=None
HIER_STAMP=None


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
    global ADOPTED_COUNT
    if ADOPTED_COUNT!=LAST_OBJECT_COUNT:
        # Objects were added: copies of meshes with deformers get their own setup.
        ADOPTED_COUNT=LAST_OBJECT_COUNT
        try:
            from . import duplicates;duplicates.adopt()
        except Exception as exc:_report('duplicates',exc)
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
            # rescan every ~3 s (adding/removing objects or editing settings rescans at once).
            if SLOW==0:engine.sf_objects(refresh=True)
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
    DIRTY.clear()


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


@persistent
def after_history(*args):
    global SCENE_DIRTY,LAST_TOOLS,STAMP
    SCENE_DIRTY=True;LAST_TOOLS=None;STAMP+=1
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
    DIRTY.clear()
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
