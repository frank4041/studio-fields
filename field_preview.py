# SPDX-License-Identifier: GPL-3.0-or-later
"""Field value preview: a coloured slice or a cloud of dots showing the value a Field gives,
plus the falloff strip in the Field panel.

Values come from field_eval, the NumPy twin of the Field's node group, so what you see is what
Geometry Nodes computes. Drawn from guides.draw (one call). Everything is cached per Field by
its runtime key and rebuilt only when its signature changes; with every preview off the cost
is one pass over the scene's objects. Drawing makes only GPU textures, GPU batches and preview
icons, never ID data.
"""
import numpy as np
import bpy
from . import field_eval
from .identity import runtime

CACHE = {}   # runtime key -> (signature, payload)
STRIPS = {}  # runtime key -> (signature, icon_id)
_PREVIEWS = None
_PRUNED = [0.0]  # when strips of deleted Fields were last dropped
MARGIN = 1.25  # slice and dots reach 25% past the Field's box
LEVELS = (0.25, 0.5, 0.75)
STRIP_SIZE = (128, 128)  # samples (width) x height; template_icon shows previews square
SKIP = 0.02  # dots at or below this value are not drawn
DOT_SIZES = (3.0, 5.0, 7.0, 9.0)
AXES = {'X': 0, 'Y': 1, 'Z': 2}


def colour(obj):
    from .icons import kind_colour
    return tuple(kind_colour(obj))


def signature(obj):
    """Everything that changes what the preview shows."""
    s = obj.sf
    node = field_eval.remap_node(obj)
    return (s.shape, s.softness, s.falloff, s.use_ramp_length, s.ramp_length, s.strength, s.invert,
            s.vp_mode, s.vp_axis, s.vp_position, s.vp_resolution, s.vp_points,
            tuple(v for row in obj.matrix_world for v in row),
            field_eval.curve_signature(node.mapping) if node is not None else None,
            field_eval.presence(obj), colour(obj))


def strip_signature(obj):
    s = obj.sf
    node = field_eval.remap_node(obj)
    sc = tuple(obj.matrix_world.to_scale())  # only for the zero-scale guard
    return (s.shape, s.falloff, s.strength, s.invert, sc, field_eval.presence(obj), colour(obj),
            field_eval.curve_signature(node.mapping) if node is not None else None)


# ---------------------------------------------------------------------------- pure maths

def cells(n):
    """n cell centres spanning -MARGIN..MARGIN, so a texture of n texels maps onto the quad."""
    return -MARGIN + (np.arange(n) + 0.5) * (2.0 * MARGIN / n)


def slice_local(axis, position, n):
    """Field-space sample points of an n x n slice (row = second in-plane axis) and the quad's
    four corners, counter-clockwise from (-, -). Position is along the slice axis."""
    a = AXES[axis]
    u, v = [i for i in range(3) if i != a]
    g = cells(n)
    gu, gv = np.meshgrid(g, g)
    pts = np.zeros((n * n, 3))
    pts[:, u] = gu.ravel(); pts[:, v] = gv.ravel(); pts[:, a] = position
    corners = np.zeros((4, 3))
    for i, (cu, cv) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        corners[i, u] = cu * MARGIN; corners[i, v] = cv * MARGIN; corners[i, a] = position
    return pts, corners


def level_edges(v, both=False):
    """True where a neighbour lies on the other side of 25/50/75% (v is a 1D or 2D grid).
    both: mark the texels on both sides, for lines two texels wide."""
    q = np.digitize(v, LEVELS)
    edge = np.zeros(v.shape, bool)
    d = q[..., 1:] != q[..., :-1]
    edge[..., 1:] |= d
    if both:
        edge[..., :-1] |= d
    if v.ndim > 1:
        d = q[1:, :] != q[:-1, :]
        edge[1:, :] |= d
        if both:
            edge[:-1, :] |= d
    return edge


def slice_rgba(values, n, rgb):
    """RGBA texels: 0 transparent, 1 the Field's colour, light lines at 25/50/75%."""
    v = np.asarray(values, np.float64).reshape(n, n)
    out = np.zeros((n, n, 4), np.float32)
    out[..., :3] = rgb
    out[..., 3] = 0.7 * v
    edge = level_edges(v, both=n >= 96)  # one texel is too thin to read on big slices
    out[edge, :3] = 0.4 * np.asarray(rgb) + 0.6
    out[edge, 3] = 0.95
    return out


def point_grid(n):
    """Field-space centres of an n x n x n block of dots."""
    g = cells(n)
    x, y, z = np.meshgrid(g, g, g, indexing='ij')
    return np.stack([x.ravel(), y.ravel(), z.ravel()], axis=1)


def point_buckets(values):
    """Indices of the dots to draw, grouped by size (one group per entry of DOT_SIZES)."""
    v = np.asarray(values)
    keep = v > SKIP
    size = np.minimum((v * len(DOT_SIZES)).astype(int), len(DOT_SIZES) - 1)
    return [np.nonzero(keep & (size == i))[0] for i in range(len(DOT_SIZES))]


def point_colours(values, rgb):
    v = np.asarray(values, np.float64)[:, None]
    out = np.empty((len(v), 4), np.float32)
    out[:, :3] = np.asarray(rgb) * (0.45 + 0.55 * v) + 0.25 * v * v
    out[:, 3:] = 0.35 + 0.6 * v
    return np.clip(out, 0.0, 1.0)


def strip_pixels(values, rgb, height=STRIP_SIZE[1]):
    """Falloff strip, left = outer edge, right = full. Bottom band: dark (0) to the Field's
    colour (1) with light ticks where the value crosses 25/50/75%. Above it the same values
    as a filled graph, since icons show square (a thin wide image would be tiny)."""
    v = np.asarray(values, np.float64)
    w = len(v)
    base = np.array((0.06, 0.06, 0.07))
    grad = base + (np.asarray(rgb) - base) * v[:, None]  # per column
    img = np.ones((height, w, 4), np.float32)
    img[..., :3] = base
    band = max(2, height // 5)
    img[:band, :, :3] = grad  # rows start at the bottom
    img[:band // 2, level_edges(v), :3] = 0.95
    top = height - 1
    rows = np.arange(band + 1, height)[:, None]
    level = band + 1 + np.round(v * (top - band - 1)).astype(int)  # curve row per column
    fill = rows < level[None, :]
    img[band + 1:][fill, :3] = (base + 0.45 * (grad - base))[np.nonzero(fill)[1]]
    for lv in LEVELS:  # faint guides at 25/50/75%
        img[band + 1 + int(round(lv * (top - band - 1))), :, :3] += 0.05
    img[level, np.arange(w), :3] = 0.35 * np.asarray(rgb) + 0.65
    return np.clip(img, 0.0, 1.0)


def to_world(obj, local):
    mw = np.array(obj.matrix_world, dtype=np.float64)
    return local @ mw[:3, :3].T + mw[:3, 3]


# ---------------------------------------------------------------------------- GPU payloads

def _buffer(arr):
    import gpu
    flat = np.ascontiguousarray(arr, dtype=np.float32).ravel()
    try:
        return gpu.types.Buffer('FLOAT', flat.size, flat)
    except Exception:
        return gpu.types.Buffer('FLOAT', flat.size, flat.tolist())


def _build_slice(obj):
    import gpu
    from gpu_extras.batch import batch_for_shader
    s = obj.sf
    n = max(8, min(256, s.vp_resolution))
    local, corners = slice_local(s.vp_axis, s.vp_position, n)
    rgb = colour(obj)
    vals = field_eval.values(obj, to_world(obj, local))
    tex = gpu.types.GPUTexture((n, n), format='RGBA16F', data=_buffer(slice_rgba(vals, n, rgb)))
    quad = [tuple(p) for p in to_world(obj, corners)]
    image = gpu.shader.from_builtin('IMAGE')
    fill = batch_for_shader(image, 'TRI_FAN', {'pos': quad, 'texCoord': ((0, 0), (1, 0), (1, 1), (0, 1))})
    flat = gpu.shader.from_builtin('UNIFORM_COLOR')
    frame = batch_for_shader(flat, 'LINE_LOOP', {'pos': quad})
    return ('SLICE', tex, fill, frame, rgb)


def _build_points(obj):
    from gpu_extras.batch import batch_for_shader
    import gpu
    s = obj.sf
    n = max(2, min(32, s.vp_points))
    world = to_world(obj, point_grid(n))
    vals = field_eval.values(obj, world)
    cols = point_colours(vals, colour(obj))
    shader = gpu.shader.from_builtin('POINT_FLAT_COLOR')
    groups = []
    for size, idx in zip(DOT_SIZES, point_buckets(vals)):
        if len(idx):
            groups.append((size, batch_for_shader(shader, 'POINTS', {'pos': world[idx].astype(np.float32), 'color': cols[idx]})))
    return ('POINTS', groups)


def payload(obj):
    """Cached GPU payload for a Field, rebuilt only when its signature changes."""
    key = runtime(obj)
    sig = signature(obj)
    hit = CACHE.get(key)
    if hit is not None and hit[0] == sig:
        return hit[1]
    data = _build_slice(obj) if obj.sf.vp_mode == 'SLICE' else _build_points(obj)
    CACHE[key] = (sig, data)
    return data


def draw(context, objects):
    """Called from guides.draw for every 3D viewport redraw."""
    prune()
    live = [o for o in objects if o.sf.kind == 'FIELD' and o.sf.vp_mode != 'OFF']
    if not live:
        if CACHE:
            CACHE.clear()  # frees the textures
        return
    live = [o for o in live if o.visible_get() and field_eval.supported(o)]
    import gpu
    old_depth = gpu.state.depth_test_get(); old_blend = gpu.state.blend_get()
    seen = set()
    try:
        gpu.state.depth_test_set('NONE'); gpu.state.blend_set('ALPHA')
        selected = {runtime(o) for o in context.selected_objects}
        for obj in live:
            key = runtime(obj); seen.add(key)
            try:
                data = payload(obj)
            except Exception as exc:  # never break the viewport over a preview
                print('Studio Fields value preview:', exc)
                continue
            if data[0] == 'SLICE':
                _, tex, fill, frame, rgb = data
                image = gpu.shader.from_builtin('IMAGE')
                image.bind(); image.uniform_sampler('image', tex); fill.draw(image)
                flat = gpu.shader.from_builtin('UNIFORM_COLOR')
                flat.bind(); flat.uniform_float('color', (*rgb, 0.8 if key in selected else 0.35)); frame.draw(flat)
            else:
                shader = gpu.shader.from_builtin('POINT_FLAT_COLOR')
                scale = getattr(context.preferences.system, 'ui_scale', 1.0) if context.preferences else 1.0
                for size, batch in data[1]:
                    gpu.state.point_size_set(size * scale); batch.draw(shader)
    finally:
        gpu.state.point_size_set(1.0)
        gpu.state.depth_test_set(old_depth); gpu.state.blend_set(old_blend)
    for k in [k for k in CACHE if k not in seen]:
        del CACHE[k]


# ---------------------------------------------------------------------------- falloff strip

def prune(force=False):
    """Drop strip icons of Fields that no longer exist. At most once a second unless forced."""
    import time
    now = time.monotonic()
    if not STRIPS or (not force and now - _PRUNED[0] < 1.0):
        return
    _PRUNED[0] = now
    alive = {o.session_uid for o in bpy.data.objects}
    for k in [k for k in STRIPS if k not in alive]:
        del STRIPS[k]
        name = 'strip_%d' % k
        if _PREVIEWS is not None and name in _PREVIEWS:
            del _PREVIEWS[name]

def strip_icon(obj):
    """Icon id of the Field's falloff strip, regenerated only when its signature changes."""
    if _PREVIEWS is None or not field_eval.supported(obj):
        return 0
    prune()
    key = runtime(obj)
    sig = strip_signature(obj)
    hit = STRIPS.get(key)
    if hit is not None and hit[0] == sig:
        return hit[1]
    name = 'strip_%d' % key
    prev = _PREVIEWS.get(name) or _PREVIEWS.new(name)
    w, h = STRIP_SIZE
    vals = field_eval.ramp_values(obj, np.linspace(0.0, 1.0, w))
    prev.image_size = (w, h)
    prev.image_pixels_float = strip_pixels(vals, colour(obj), h).ravel()
    STRIPS[key] = (sig, prev.icon_id)
    return prev.icon_id


def draw_strip(layout, obj):
    """Falloff strip for the Field panel: the final value from the outer edge to full."""
    try:
        icon = strip_icon(obj)
    except Exception as exc:
        print('Studio Fields falloff strip:', exc)
        return
    if not icon:
        return
    col = layout.column(align=True)
    col.template_icon(icon_value=icon, scale=5.0)
    row = col.row(); row.alignment = 'CENTER'; row.scale_y = 0.7
    row.label(text='Edge  →  Full')


# ---------------------------------------------------------------------------- panel

def draw_panel(layout, obj):
    """'Value Preview' section of a Field's Display tab."""
    from .ui import section, note
    box = section(layout, 'field_value_preview', 'Value Preview')
    if not box:
        return
    reason = field_eval.why_unsupported(obj)
    if reason:
        note(box, reason)
        return
    s = obj.sf
    box.row(align=True).prop(s, 'vp_mode', expand=True)
    if s.vp_mode == 'SLICE':
        box.row(align=True).prop(s, 'vp_axis', expand=True)
        box.prop(s, 'vp_position', slider=True)
        box.prop(s, 'vp_resolution')
    elif s.vp_mode == 'POINTS':
        box.prop(s, 'vp_points')
    if s.vp_mode != 'OFF':
        note(box, 'Viewport only. Lines and size steps mark 25, 50 and 75%.')


def register():
    global _PREVIEWS
    if _PREVIEWS is None:
        import bpy.utils.previews
        _PREVIEWS = bpy.utils.previews.new()


def unregister():
    global _PREVIEWS
    CACHE.clear(); STRIPS.clear()
    if _PREVIEWS is not None:
        import bpy.utils.previews
        bpy.utils.previews.remove(_PREVIEWS)
        _PREVIEWS = None
