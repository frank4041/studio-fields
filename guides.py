# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport-only guide drawing; no helper objects and nothing added to renders."""
import math
import bpy
from mathutils import Vector

HANDLE = None
CACHE = {}  # object pointer -> (signature, [outer batch, inner batch])
DEFORM_KEYS=('kind','bend_axis','bend_reverse','bend_width','bend_depth','bend_length','bend_angle','bend_mode','bend_direction',
             'bend_keep_length','bend_roll','deform_strength','deform_curvature','deform_fillet','paper_preset','paper_radius','paper_flex','paper_page')


def _signature(obj):
    s=obj.sf
    keys=DEFORM_KEYS if s.kind!='FIELD' else ('kind','shape','softness','falloff','use_ramp_length','ramp_length')
    return (tuple(getattr(s,k) for k in keys),tuple(v for row in obj.matrix_world for v in row))


def box_segments(radius=1.0):
    pts = [(x * radius, y * radius, z * radius)
           for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    return [(a, b) for i, a in enumerate(pts) for b in pts[i+1:]
            if sum(abs(a[k]-b[k]) > 1e-7 for k in range(3)) == 1]


def sphere_segments(radius=1.0):
    result = []
    for plane in range(3):
        for i in range(96):
            a, b = i * math.tau / 96, (i+1) * math.tau / 96
            def point(t):
                p = [0.0, 0.0, 0.0]
                p[(plane+1) % 3] = radius * math.cos(t)
                p[(plane+2) % 3] = radius * math.sin(t)
                return tuple(p)
            result.append((point(a), point(b)))
    return result


def plane_segments(x):
    p = [(x, -1, -1), (x, 1, -1), (x, 1, 1), (x, -1, 1)]
    return list(zip(p, p[1:]+p[:1]))


def linear_inner(obj):
    """Local X where a Linear Field reaches full strength (the zero edge is X = +1)."""
    s=obj.sf
    if s.use_ramp_length:
        sx=abs(obj.matrix_world.to_scale().x) or 1e-6
        return 1.0-s.ramp_length/sx
    return 1.0-2.0*s.softness


def linear_ramp(obj):
    """Extra guide for a Linear Field: rungs where the value reaches 25/50/75% (after the
    falloff curve) and an arrow pointing toward full strength."""
    from .engine import falloff_value
    inner=linear_inner(obj);kind=obj.sf.falloff
    rungs=[]
    for target in (0.25,0.5,0.75):
        lo,hi=0.0,1.0
        for _ in range(30):  # invert the falloff numerically
            mid=(lo+hi)*.5
            if falloff_value(mid,kind)<target:lo=mid
            else:hi=mid
        t=(lo+hi)*.5;x=1.0-t*(1.0-inner)
        rungs.append(((x,-1,0),(x,1,0)))
        w=0.25+0.5*target
        rungs.append(((x,0,-w),(x,0,w)))
    arrow=[((1.0,0,0),(inner,0,0)),((inner,0,0),(inner+0.12,0.08,0)),((inner,0,0),(inner+0.12,-0.08,0))]
    return rungs+arrow


def guide_segments(shape, softness, obj=None):
    """Canonical positions match engine.py's pre-remap shape equations."""
    if shape == 'LINEAR' and obj is not None:
        return plane_segments(1.0), plane_segments(linear_inner(obj))+linear_ramp(obj)
    if shape == 'BOX':
        return box_segments(), box_segments(1.0-softness)
    if shape == 'SPHERE':
        return sphere_segments(), sphere_segments(1.0-softness)
    if shape == 'PLANE':
        return plane_segments(-1.0)+plane_segments(1.0),plane_segments(-1.0+softness)+plane_segments(1.0-softness)
    if shape == 'LINEAR':
        return plane_segments(1.0), plane_segments(1.0-2.0*softness)
    return [], []


def dashed(segments):
    result = []
    for a, b in segments:
        a, b = Vector(a), Vector(b)
        # Short circle segments alternate; longer box/plane edges get 10 dashes.
        count = 1 if (a-b).length < 0.15 else 10
        if count == 1:
            result.append((tuple(a), tuple(a+(b-a)*0.5)))
        else:
            for i in range(count):
                result.append((tuple(a+(b-a)*i/count), tuple(a+(b-a)*(i+0.55)/count)))
    return result


def draw():
    context = bpy.context
    space=context.space_data
    if not space or space.type != 'VIEW_3D':
        return
    # Guides are part of the tool, not an optional overlay: every visible Field and
    # deformer always shows its shape and falloff. Selection only changes brightness.
    scene_objects=context.view_layer.objects if context.view_layer else []
    selected={o.as_pointer() for o in context.selected_objects}
    fields = [o for o in scene_objects
              if o.sf.kind in {'FIELD','BEND','TWIST','BULGE','TAPER','SHEAR'} and o.sf.show_guides and o.visible_get()]
    placeholders=[o for o in scene_objects if o.sf.kind=='CLONER' and o.sf.wire_placeholder and not o.sf.source and o.sf.show_guides and o.visible_get()]
    trackers=[(o,e) for o in scene_objects if o.sf.kind=='CLONER' and o.sf.show_guides and o.visible_get()
              for e in o.sf.effects if e.layer_type=='TRACK' and e.enabled and e.track_target is not None]
    if not fields and not placeholders and not trackers:return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    old_depth = gpu.state.depth_test_get()
    old_blend = gpu.state.blend_get()
    old_width = gpu.state.line_width_get()
    try:
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('ALPHA')
        gpu.state.line_width_set(1.5)
        if placeholders:
            dg=context.evaluated_depsgraph_get();placeholder_ids={o.original.as_pointer():o for o in placeholders};coords=[];amount=0
            for instance in dg.object_instances:
                parent=instance.parent
                if not instance.is_instance or parent is None:continue
                owner=placeholder_ids.get(parent.original.as_pointer())
                if owner is None:continue
                for a,b in box_segments(owner.sf.cube_size*.5):
                    coords.extend((instance.matrix_world@Vector(a),instance.matrix_world@Vector(b)))
                amount+=1
                if amount>=2000:break
            if coords:
                batch=batch_for_shader(shader,'LINES',{'pos':coords});shader.bind();shader.uniform_float('color',(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['CLONER'],1));batch.draw(shader)
        for owner,effect in trackers:
            colour=(*__import__(__package__+'.icons',fromlist=['x']).PALETTE['EFFECT'],1.0 if owner.as_pointer() in selected else 0.45)
            centre=effect.track_target.matrix_world.translation
            coords=[]
            if effect.track_falloff or effect.track_as_field:
                # Distances are measured in the cloner's own space, so rings follow its scale.
                size=sum(abs(v) for v in owner.matrix_world.to_scale())/3.0
                for radius,dash in ((effect.track_near,False),(effect.track_far,True)):
                    ring=sphere_segments(radius*size)
                    for a,b in (dashed(ring) if dash else ring):coords.extend((centre+Vector(a),centre+Vector(b)))
            for a,b in dashed([(tuple(owner.matrix_world.translation),tuple(centre))]):coords.extend((Vector(a),Vector(b)))
            batch=batch_for_shader(shader,'LINES',{'pos':coords});shader.bind();shader.uniform_float('color',colour);batch.draw(shader)
        seen=set()
        for obj in fields:
            key=obj.as_pointer();seen.add(key)
            sig=_signature(obj)
            cached=CACHE.get(key)
            if cached is None or cached[0]!=sig:
                # Only rebuilt when this guide's shape or placement changes, not on every redraw.
                if obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
                    from .bend import cage_segments
                    _, curved = cage_segments(obj.sf)
                    outer, inner = curved, []
                else:
                    outer, inner = guide_segments(obj.sf.shape, obj.sf.softness, obj)
                    inner=dashed(inner)
                mw=obj.matrix_world
                batches=[batch_for_shader(shader,'LINES',{'pos':[mw@Vector(p) for edge in segs for p in edge]}) if segs else None for segs in (outer,inner)]
                cached=CACHE[key]=(sig,batches)
            alpha=1.0 if key in selected else 0.45
            outer_colour=(*__import__(__package__+'.icons',fromlist=['x']).kind_colour(obj),0.9*alpha)
            for batch, colour in zip(cached[1],(outer_colour,(1.0, 0.58, 0.14, alpha))):
                if batch is None:continue
                shader.bind()
                shader.uniform_float('color', colour)
                batch.draw(shader)
        if len(CACHE)>len(seen):
            for k in [k for k in CACHE if k not in seen]:del CACHE[k]
    finally:
        gpu.state.depth_test_set(old_depth)
        gpu.state.blend_set(old_blend)
        gpu.state.line_width_set(old_width)


def register():
    global HANDLE
    if not bpy.app.background and HANDLE is None:
        HANDLE = bpy.types.SpaceView3D.draw_handler_add(draw, (), 'WINDOW', 'POST_VIEW')


def unregister():
    global HANDLE
    if HANDLE is not None:
        bpy.types.SpaceView3D.draw_handler_remove(HANDLE, 'WINDOW')
        HANDLE = None
