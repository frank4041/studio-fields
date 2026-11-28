# SPDX-License-Identifier: GPL-3.0-or-later
"""Time Offset: cache a cloner source's animation so every clone can play it at its own frame.

Geometry Nodes cannot evaluate another frame, so the source's evaluated mesh is baked once per
frame into plain meshes inside a hidden collection. The cloner then picks, for each clone, the
cached frame `scene frame - offset` (see engine.clone_geometry). Only explicit operators write data."""
import bpy

CACHE_PREFIX = 'SF Time Cache · '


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
        except Exception:
            pass
    return out


def bake(obj, start=None, end=None, include_motion=True, context=None, land='LAST'):
    """Cache obj.sf.source, evaluated per frame, as meshes in a hidden collection.

    include_motion: the source's animated move/turn/scale is baked into the meshes, measured
    from the frame where it lands (land='LAST': the end of its move, so every clone finishes on
    its slot on the cloner; 'FIRST': starts on its slot)."""
    context = context or bpy.context
    scene = context.scene
    src = obj.sf.source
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
    free(obj)
    col = bpy.data.collections.new(CACHE_PREFIX + obj.name)
    col.use_fake_user = True  # stays in the file; not linked to any scene
    col['studio_fields'] = True
    col['sf_time_owner'] = obj.name
    key = format(abs(hash(obj.name_full)) % 100000, '05d')
    old_frame = scene.frame_current
    old_sub = scene.frame_subframe
    made = 0
    # A hidden source (the Sources collection) is not evaluated: show it for the bake only.
    temp_link = src.name not in scene.collection.objects
    if temp_link:
        scene.collection.objects.link(src)
    old_hide = (src.hide_viewport, src.hide_get())
    src.hide_viewport = False
    src.hide_set(False)
    curves = _transform_fcurves(src) if include_motion else []
    muted = [fc.mute for fc in curves]
    try:
        frames = range(start, end + 1)
        motion = {}
        if include_motion:
            for f in frames:
                scene.frame_set(f)
                motion[f] = src.matrix_world.copy()
            ref = motion[end if land == 'LAST' else start]
        for f in frames:
            scene.frame_set(f)
            dg = context.evaluated_depsgraph_get()
            dg.update()
            ev = src.evaluated_get(dg)
            mesh = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
            mesh.name = f'SFT{key} {f - start:05d}'
            if include_motion:
                delta = ref.inverted_safe() @ motion[f]
                if delta != delta.Identity(4):
                    mesh.transform(delta)
            o = bpy.data.objects.new(mesh.name, mesh)
            o['studio_fields'] = True
            col.objects.link(o)
            made += 1
    finally:
        for fc, m in zip(curves, muted):
            fc.mute = m
        src.hide_viewport = old_hide[0]
        if temp_link:
            scene.collection.objects.unlink(src)
        try:
            src.hide_set(old_hide[1])
        except RuntimeError:
            pass
        scene.frame_set(old_frame, subframe=old_sub)
    obj.sf.time_cache = col
    obj.sf.time_cache_start = start
    obj.sf.needs_rebuild = True
    return made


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

    def execute(self, context):
        obj = self._target(context)
        if obj is None:
            self.report({'ERROR'}, 'Select a cloner (or pass object_name)')
            return {'CANCELLED'}
        rng = (self.frame_start, self.frame_end) if (self.frame_start or self.frame_end) else (None, None)
        try:
            n = bake(obj, *rng, include_motion=self.include_motion, context=context, land=self.land)
        except RuntimeError as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        from . import engine
        engine.build_cloner(obj, force=True)
        self.report({'INFO'}, f'Cached {n} frames of {obj.sf.source.name}')
        return {'FINISHED'}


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
