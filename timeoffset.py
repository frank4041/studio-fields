# SPDX-License-Identifier: GPL-3.0-or-later
"""Time Offset: cache a cloner source's animation so every clone can play it at its own frame.

Geometry Nodes cannot evaluate another frame, so the source's evaluated mesh is baked once per
frame into plain meshes inside a hidden collection. The cloner then picks, for each clone, the
cached frame `scene frame - offset` (see engine.clone_geometry). Only explicit operators write data."""
import time

import bpy
from bpy.app.handlers import persistent

CACHE_PREFIX = 'SF Time Cache · '
_LOADING = False  # between load_pre and load_post: the old file's data is going away


@persistent
def _load_pre(*args):
    global _LOADING
    _LOADING = True


@persistent
def _load_post(*args):
    global _LOADING
    _LOADING = False


def _frame_range(obj, scene):
    return scene.frame_start, scene.frame_end


def free(obj):
    """Delete this cloner's cached frames. Never touches the source."""
    col = obj.sf.time_cache
    if col is None:
        return 0
    count = 0
    for o in list(col.objects):
        data = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if data is not None and data.users == 0:
            bpy.data.meshes.remove(data)
        count += 1
    obj.sf.time_cache = None
    bpy.data.collections.remove(col)
    return count


TRANSFORM_PATHS = {'location', 'rotation_euler', 'rotation_quaternion', 'rotation_axis_angle', 'scale',
                   'delta_location', 'delta_rotation_euler', 'delta_rotation_quaternion', 'delta_scale'}


def _transform_fcurves(src):
    """The source's own move / turn / scale F-curves (layered and legacy Actions)."""
    ad = src.animation_data
    a = ad.action if ad else None
    if a is None:
        return []
    out = []
    for layer in getattr(a, 'layers', []):
        for strip in layer.strips:
            for bag in getattr(strip, 'channelbags', []):
                out.extend(fc for fc in bag.fcurves if fc.data_path in TRANSFORM_PATHS)
    if not out and hasattr(a, 'fcurves'):
        try:
            out.extend(fc for fc in a.fcurves if fc.data_path in TRANSFORM_PATHS)
        except (AttributeError, RuntimeError):
            pass
    return out


class Bake:
    """One cache run, done a few frames at a time so the operator can show progress and stop on Esc.

    start() changes the scene, step() bakes until its time budget runs out, finish() swaps the new
    cache in, cancel() removes what was made. The old cache is kept until finish(), so a cancel
    leaves the cloner as it was."""

    def __init__(self, obj, start=None, end=None, include_motion=True, context=None, land='LAST'):
        context = context or bpy.context
        self.scene = scene = context.scene
        self.obj, self.src = obj, obj.sf.source
        src = self.src
        if src is None:
            raise RuntimeError('This cloner has no source object to cache')
        if src.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META'}:
            raise RuntimeError('Time Offset needs a mesh-like source')
        s0, s1 = _frame_range(obj, scene)
        start = s0 if start is None else int(start)
        end = s1 if end is None else int(end)
        if end < start:
            start, end = end, start
        if end - start > 2000:
            raise RuntimeError('Cache at most 2000 frames at a time')
        self.start_frame, self.end_frame, self.land = start, end, land
        self.include_motion = include_motion
        self.frames = range(start, end + 1)
        self.phase = 'MOTION' if include_motion else 'MESH'
        self.i = 0
        self.frame = start
        self.motion, self.made = {}, []
        self.col = None
        self._restored = True

    @property
    def total(self):
        return len(self.frames) * (2 if self.include_motion else 1)

    @property
    def done_steps(self):
        return self.i + (len(self.frames) if self.phase != 'MOTION' and self.include_motion else 0)

    @property
    def done(self):
        return self.phase == 'DONE'

    def status(self):
        what = 'Reading motion' if self.phase == 'MOTION' else 'Caching frame'
        return f'{what} {self.frame} / {self.end_frame} — Esc to cancel'

    def start(self):
        scene, src, obj = self.scene, self.src, self.obj
        col = self.col = bpy.data.collections.new(CACHE_PREFIX + obj.name)
        col.use_fake_user = True  # stays in the file; not linked to any scene
        col['studio_fields'] = True
        col['sf_time_owner'] = obj.name
        self.key = format(abs(hash(obj.name_full)) % 100000, '05d')
        self.old_frame, self.old_sub = scene.frame_current, scene.frame_subframe
        self.old_hide = (src.hide_viewport, src.hide_get())
        self.curves = _transform_fcurves(src) if self.include_motion else []
        self.muted = [fc.mute for fc in self.curves]
        # A hidden source (the Sources collection) is not evaluated: show it for the bake only.
        self.temp_link = src.name not in scene.collection.objects
        self._restored = False
        if self.temp_link:
            scene.collection.objects.link(src)
        src.hide_viewport = False
        src.hide_set(False)

    def step(self, context=None, budget=0.05):
        """Bake frames for about `budget` seconds (0: one frame). True when every frame is done."""
        context = context or bpy.context
        t0 = time.perf_counter()
        while not self.done:
            self._one(context)
            if time.perf_counter() - t0 >= budget:
                break
        return self.done

    def _one(self, context):
        scene, src = self.scene, self.src
        f = self.frame = self.frames[self.i]
        scene.frame_set(f)
        self.i += 1
        if self.phase == 'MOTION':
            self.motion[f] = src.matrix_world.copy()
            if self.i == len(self.frames):
                self.ref = self.motion[self.end_frame if self.land == 'LAST' else self.start_frame]
                self.phase, self.i = 'MESH', 0
            return
        dg = context.evaluated_depsgraph_get()
        dg.update()
        ev = src.evaluated_get(dg)
        mesh = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        name = f'SFT{self.key} {f - self.start_frame:05d}'
        mesh.name = name
        if self.include_motion:
            delta = self.ref.inverted_safe() @ self.motion[f]
            if delta != delta.Identity(4):
                mesh.transform(delta)
        o = bpy.data.objects.new(mesh.name, mesh)
        o['studio_fields'] = True
        self.made.append((o, mesh, name))
        self.col.objects.link(o)
        if self.i == len(self.frames):
            self.phase = 'DONE'

    def _restore(self, evaluate=True):
        """Put the scene back. evaluate=False sets the frame without evaluating it (the window
        is closing). Each step tolerates data deleted mid-bake."""
        if self._restored:
            return
        self._restored = True
        src, scene = self.src, self.scene
        for fc, m in zip(self.curves, self.muted):
            try:
                fc.mute = m
            except ReferenceError:
                pass
        try:
            src.hide_viewport = self.old_hide[0]
        except ReferenceError:
            pass
        if self.temp_link:
            try:
                scene.collection.objects.unlink(src)
            except (ReferenceError, RuntimeError):
                pass
        try:
            src.hide_set(self.old_hide[1])
        except (ReferenceError, RuntimeError):
            pass
        try:
            if evaluate:
                scene.frame_set(self.old_frame, subframe=self.old_sub)
            else:
                scene.frame_current, scene.frame_subframe = self.old_frame, self.old_sub
        except ReferenceError:
            pass

    def finish(self):
        """Swap the new cache in for the old one. Returns the number of frames cached."""
        try:
            self.obj.name
        except ReferenceError:
            self.cancel()
            raise RuntimeError('The cloner was deleted while caching')
        self._restore()
        obj, col = self.obj, self.col
        free(obj)
        # Names taken by the old cache got a .001 suffix: give them back now it is gone.
        for o, mesh, name in self.made:
            if mesh.name != name:
                mesh.name = name
            if o.name != mesh.name:
                o.name = mesh.name
        if col.name != CACHE_PREFIX + obj.name:
            col.name = CACHE_PREFIX + obj.name
        obj.sf.time_cache = col
        obj.sf.time_cache_start = self.start_frame
        obj.sf.needs_rebuild = True
        return len(self.made)

    def cancel(self, evaluate=True):
        """Remove everything this run made and put the scene back. Returns the frame it stopped at."""
        try:
            for o, mesh, _ in self.made:
                bpy.data.objects.remove(o, do_unlink=True)
                if mesh.users == 0:
                    bpy.data.meshes.remove(mesh)
            self.made.clear()
            if self.col is not None:
                bpy.data.collections.remove(self.col)
                self.col = None
        finally:
            self._restore(evaluate)
        return self.frame


def bake(obj, start=None, end=None, include_motion=True, context=None, land='LAST'):
    """Cache obj.sf.source, evaluated per frame, as meshes in a hidden collection (blocking).

    include_motion: the source's animated move/turn/scale is baked into the meshes, measured
    from the frame where it lands (land='LAST': the end of its move, so every clone finishes on
    its slot on the cloner; 'FIRST': starts on its slot)."""
    context = context or bpy.context
    b = Bake(obj, start, end, include_motion, context, land)
    try:
        b.start()
        b.step(context, budget=float('inf'))
    except BaseException:
        b.cancel()
        raise
    return b.finish()


RUNNING = None  # the modal bake operator while it runs (tests drive it through this)


class SF_OT_time_cache_bake(bpy.types.Operator):
    bl_idname = 'studio_fields.time_cache_bake'
    bl_label = 'Cache Source Animation'
    bl_description = ('Bake the cloner source\'s animation, frame by frame, so a Step effector\'s Time Offset '
                      'can play it on every clone at its own delay. Re-run after changing the source animation')
    bl_options = {'UNDO'}
    object_name: bpy.props.StringProperty(name='Cloner', description='Cloner to cache. Empty: the active cloner')
    frame_start: bpy.props.IntProperty(name='Start', default=0, description='0 with End 0 = scene range')
    frame_end: bpy.props.IntProperty(name='End', default=0)
    include_motion: bpy.props.BoolProperty(name='Include object motion', default=True,
        description='Also cache the source\'s own animated move, turn and scale, not only its deformation')
    land: bpy.props.EnumProperty(name='Clones land', default='LAST',
        items=[('LAST', 'At the end of the move', 'Each clone finishes its move on its slot'),
               ('FIRST', 'At the start of the move', 'Each clone starts on its slot and moves away')])

    def _target(self, context):
        from .api import resolve_owner
        return resolve_owner(context, self.object_name, {'CLONER'})

    @classmethod
    def poll(cls, context):
        return True

    def _range(self):
        return (self.frame_start, self.frame_end) if (self.frame_start or self.frame_end) else (None, None)

    def _done(self, context, obj, n):
        from . import engine
        engine.build_cloner(obj, force=True)
        self.report({'INFO'}, f'Cached {n} frames of {obj.sf.source.name}')
        return {'FINISHED'}

    def execute(self, context):
        """Blocking path, for scripts (bpy.ops calls from Python run this)."""
        obj = self._target(context)
        if obj is None:
            self.report({'ERROR'}, 'Select a cloner (or pass object_name)')
            return {'CANCELLED'}
        try:
            n = bake(obj, *self._range(), include_motion=self.include_motion, context=context, land=self.land)
        except RuntimeError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return self._done(context, obj, n)

    def invoke(self, context, event):
        """From a button: bake a few frames per timer tick, with progress, so Esc can stop it."""
        global RUNNING
        if context.window is None:
            return self.execute(context)
        obj = self._target(context)
        if obj is None:
            self.report({'ERROR'}, 'Select a cloner (or pass object_name)')
            return {'CANCELLED'}
        try:
            self._bake = Bake(obj, *self._range(), include_motion=self.include_motion, context=context, land=self.land)
        except RuntimeError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        try:
            self._bake.start()
        except Exception as exc:
            self._bake.cancel()
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        wm = context.window_manager
        self._workspace = context.workspace
        self._timer = wm.event_timer_add(0.01, window=context.window)
        wm.progress_begin(0, self._bake.total)
        self._workspace.status_text_set(self._bake.status())
        wm.modal_handler_add(self)
        RUNNING = self
        return {'RUNNING_MODAL'}

    def _close(self, context, status=True):
        global RUNNING
        RUNNING = None
        self._bake = None
        wm = context.window_manager
        if getattr(self, '_timer', None) is not None:
            wm.event_timer_remove(self._timer)
            self._timer = None
        wm.progress_end()
        if status:
            try:
                self._workspace.status_text_set(None)
            except (AttributeError, ReferenceError, RuntimeError):  # the workspace may be going away with its window
                pass

    def _stop(self, context, b):
        try:
            return b.cancel()
        finally:
            self._close(context)

    def modal(self, context, event):
        b = getattr(self, '_bake', None)
        if b is None:  # already ended (a test drove it to the end)
            return {'CANCELLED'}
        if event.type == 'ESC' and event.value == 'PRESS':
            frame = self._stop(context, b)
            self.report({'WARNING'}, f'Cancelled at frame {frame}')
            return {'CANCELLED'}
        if event.type != 'TIMER':
            return {'RUNNING_MODAL'}  # block other input: the scene is mid-bake
        try:
            finished = b.step(context, budget=0.05)
        except Exception as exc:
            frame = self._stop(context, b)
            self.report({'ERROR'}, f'Cancelled at frame {frame}: {exc}')
            return {'CANCELLED'}
        if not finished:
            context.window_manager.progress_update(b.done_steps)
            self._workspace.status_text_set(b.status())
            return {'RUNNING_MODAL'}
        try:
            n = b.finish()
        except Exception as exc:
            self._close(context)
            self.report({'ERROR'}, f'Caching failed: {exc}')
            return {'CANCELLED'}
        self._close(context)
        return self._done(context, b.obj, n)

    def cancel(self, context):
        # Blender dropped the handler. On file load the data is going away, so only drop the
        # timer. Otherwise (window closed) remove what was made and put the scene back, without
        # evaluating a frame for a window that is closing.
        b = getattr(self, '_bake', None)
        if b is None:
            return
        if _LOADING:
            self._close(context, status=False)
            return
        try:
            b.cancel(evaluate=False)
        except ReferenceError:
            pass
        self._close(context, status=True)


class SF_OT_time_cache_free(bpy.types.Operator):
    bl_idname = 'studio_fields.time_cache_free'
    bl_label = 'Free Animation Cache'
    bl_description = 'Delete the cached source animation. Clones go back to the live source'
    bl_options = {'UNDO'}
    object_name: bpy.props.StringProperty(name='Cloner', description='Empty: the active cloner')

    def execute(self, context):
        from .api import resolve_owner
        obj = resolve_owner(context, self.object_name, {'CLONER'})
        if obj is None:
            return {'CANCELLED'}
        n = free(obj)
        from . import engine
        engine.build_cloner(obj, force=True)
        self.report({'INFO'}, f'Freed {n} cached frames')
        return {'FINISHED'}


def draw_cloner(layout, obj):
    """Time Offset section on the cloner's Layout tab."""
    from . import engine
    s = obj.sf
    users = engine.time_layers(obj)
    frames = engine.time_cache_frames(obj)
    if not users and not frames:
        return
    box = layout.box()
    box.label(text='Time Offset', icon='TIME')
    if frames:
        box.label(text=f'{len(frames)} frames cached from frame {s.time_cache_start}', icon='CHECKMARK')
    else:
        box.label(text='Cache the source animation to use Time Offset', icon='ERROR')
    row = box.row(align=True)
    row.operator('studio_fields.time_cache_bake', text='Re-cache' if frames else 'Cache Source Animation', icon='FILE_REFRESH').object_name = obj.name
    if frames:
        row.operator('studio_fields.time_cache_free', text='', icon='TRASH').object_name = obj.name
    box.prop(s, 'time_loop')


CLASSES = (SF_OT_time_cache_bake, SF_OT_time_cache_free)


def register():
    for group, fn in ((bpy.app.handlers.load_pre, _load_pre), (bpy.app.handlers.load_post, _load_post)):
        if fn not in group:
            group.append(fn)


def unregister():
    for group, fn in ((bpy.app.handlers.load_pre, _load_pre), (bpy.app.handlers.load_post, _load_post)):
        if fn in group:
            group.remove(fn)
