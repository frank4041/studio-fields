# SPDX-License-Identifier: GPL-3.0-or-later
"""NumPy twin of engine.build_field for the analytic shapes (Sphere, Box, Plane, Linear).

Lets Python know the value a Field gives at any point without running Geometry Nodes: the
value preview, the falloff strip and the guides use it. tests/test_fieldviz.py checks it
against the real node group, so change both together. Noise, Random and Attribute Fields
are not supported here (no approximations).

Assumes a uniformly scaled consumer: GN evaluates a Field relative to the object that reads
it (cloner, mesh), and with a non-uniformly scaled consumer the world-space values here drift
from GN's. Uniform scale with any rotation matches (tests/test_fieldviz.py).
"""
import numpy as np

SHAPES = frozenset({'SPHERE', 'BOX', 'PLANE', 'LINEAR'})
# Same floors as build_field: softness 'max(v, 0.001)', ramp length 'max(v, 0.0001)' and the
# zero-scale guard.
SOFT_MIN = 0.001
RAMP_MIN = 0.0001
SCALE_MIN = 1e-6
LUT_SIZE = 2049  # remap lookup samples on 0-1; error vs CurveMapping.evaluate stays far below 1e-3
_LUT = {}  # (node tree runtime key, curve signature) -> sampled remap curve


def supported(obj):
    """True for Fields whose value this module can compute exactly."""
    try:
        s = obj.sf
        return s.kind == 'FIELD' and s.shape in SHAPES
    except (AttributeError, ReferenceError):
        return False


def why_unsupported(obj):
    """Short reason a Field has no Python twin, or '' when it has one."""
    if supported(obj):
        return ''
    shape = getattr(getattr(obj, 'sf', None), 'shape', '')
    return {'NOISE': 'Noise values come from Geometry Nodes noise; no preview.',
            'RANDOM': 'Random values come from Geometry Nodes; no preview.',
            'ATTRIBUTE': 'Attribute values live on the affected meshes; no preview.'}.get(shape, 'No preview for this shape.')


# ---------------------------------------------------------------------------- shape maths

def falloff(t, kind):
    """0-1 ramp position -> 0-1 value. Twin of engine.falloff_curve (scalars or arrays)."""
    t = np.clip(np.asarray(t, dtype=np.float64), 0.0, 1.0)
    if kind == 'LINEAR':
        return t
    if kind == 'EASE_IN':
        return t * t
    if kind == 'EASE_OUT':
        return 1.0 - (1.0 - t) ** 2
    if kind == 'EXPO':
        return (np.exp2(10.0 * t) - 1.0) / 1023.0
    return t * t * (3.0 - 2.0 * t)


def falloff_inverse(target, kind):
    """Ramp position where falloff() reaches `target` (bisection; every kind rises)."""
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) * .5
        if float(falloff(mid, kind)) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) * .5


def inner(shape, softness, use_ramp_length=False, ramp_length=1.0, scale_x=1.0):
    """Local coordinate where the ramp reaches full (before remap). Sphere: radius; Box and
    Plane: half size; Linear: local X (its zero edge is X = +1)."""
    if shape == 'LINEAR':
        if use_ramp_length:
            return 1.0 - max(ramp_length, RAMP_MIN) / (abs(scale_x) or 1e-6)
        return 1.0 - 2.0 * max(softness, SOFT_MIN)
    return 1.0 - max(softness, SOFT_MIN)


def inner_extent(obj):
    """inner() for a Field object."""
    s = obj.sf
    sx = obj.matrix_world.to_scale().x if s.shape == 'LINEAR' and s.use_ramp_length else 1.0
    return inner(s.shape, s.softness, s.use_ramp_length, s.ramp_length, sx)


def level_x(obj, target):
    """Linear Field: local X where the falloff (before remap) reaches `target`."""
    t = falloff_inverse(target, obj.sf.falloff)
    return 1.0 - t * (1.0 - inner_extent(obj))


def transform(obj):
    """(location, rotation 3x3, scale) the way Object Info splits the matrix. Using the split,
    not the inverse matrix, matches Geometry Nodes even for sheared parents."""
    loc, rot, scale = obj.matrix_world.decompose()
    return np.array(loc, dtype=np.float64), np.array(rot.to_matrix(), dtype=np.float64), np.array(scale, dtype=np.float64)


def to_local(obj, points_world):
    """World points (N x 3) into Field space: rotate back, then a safe divide by scale."""
    loc, rot, scale = transform(obj)
    p = (np.asarray(points_world, dtype=np.float64).reshape(-1, 3) - loc) @ rot
    safe = np.where(scale == 0.0, 1.0, scale)
    return np.where(scale == 0.0, 0.0, p / safe)


def ramp(obj, local):
    """Clamped 0-1 ramp position (0 = outer edge, 1 = full) for Field-space points."""
    s = obj.sf
    if s.shape == 'SPHERE':
        d = np.sqrt((local * local).sum(axis=1))
    elif s.shape == 'BOX':
        d = np.abs(local).max(axis=1)
    elif s.shape == 'PLANE':
        d = np.abs(local[:, 0])
    else:
        if s.use_ramp_length:
            sx = abs(obj.matrix_world.decompose()[2].x)
            return np.clip((1.0 - local[:, 0]) * sx / max(s.ramp_length, RAMP_MIN), 0.0, 1.0)
        d = (local[:, 0] + 1.0) * 0.5
    return np.clip((1.0 - d) / max(s.softness, SOFT_MIN), 0.0, 1.0)


# ---------------------------------------------------------------------------- remap curve

def remap_node(obj):
    tree = getattr(obj.sf, 'group', None)
    return tree.nodes.get('SF_REMAP') if tree is not None else None


def curve_signature(mapping):
    """Everything about a remap curve that changes its output."""
    c = mapping.curves[0]
    return (tuple((p.location[0], p.location[1], p.handle_type) for p in c.points),
            mapping.extend, mapping.use_clip, mapping.clip_min_x, mapping.clip_min_y,
            mapping.clip_max_x, mapping.clip_max_y)


def remap_table(obj):
    """(xs, ys) samples of the Field's remap curve on 0-1, or None when it has none.
    Cached per curve signature; inputs to the curve are always 0-1 for analytic shapes."""
    node = remap_node(obj)
    if node is None:
        return None
    mapping = node.mapping
    from .identity import runtime
    key = (runtime(node.id_data), curve_signature(mapping))
    hit = _LUT.get(key)
    if hit is not None:
        return hit
    curve = mapping.curves[0]
    xs = np.linspace(0.0, 1.0, LUT_SIZE)
    try:
        mapping.evaluate(curve, 0.5)
    except RuntimeError:
        # Table not built yet (fresh file). Builds the runtime lookup only, like the curve
        # widget does when it draws; no saved data changes.
        mapping.initialize()
    ys = np.array([mapping.evaluate(curve, float(x)) for x in xs], dtype=np.float64)
    if len(_LUT) > 64:
        _LUT.clear()
    _LUT[key] = (xs, ys)
    return xs, ys


# ---------------------------------------------------------------------------- final value

def presence(obj):
    """Twin of engine.presence(): a Field whose object left every scene gives 0."""
    try:
        return bool(obj.original.users_scene)
    except (AttributeError, ReferenceError):
        return False


def alive(obj):
    """presence() plus the zero-scale guard (Plane and Linear only read the X scale)."""
    if not presence(obj):
        return False
    sc = np.abs(transform(obj)[2])
    smallest = sc[0] if obj.sf.shape in {'PLANE', 'LINEAR'} else sc.min()
    return bool(smallest > SCALE_MIN)


def finish(obj, base):
    """Falloff output -> final Influence: remap, clamp, invert, strength, clamp, guards."""
    s = obj.sf
    v = np.asarray(base, dtype=np.float64)
    table = remap_table(obj)
    if table is not None:
        v = np.interp(v, table[0], table[1])
    v = np.clip(v, 0.0, 1.0)
    if s.invert:
        v = 1.0 - v
    v = np.clip(v * s.strength, 0.0, 1.0)
    return v if alive(obj) else np.zeros_like(v)


def values(obj, points_world):
    """Influence of a Field at world points (N x 3 in, N out), as Geometry Nodes computes it."""
    if not supported(obj):
        raise ValueError(why_unsupported(obj) or 'not a Field')
    local = to_local(obj, points_world)
    return finish(obj, falloff(ramp(obj, local), obj.sf.falloff))


def ramp_values(obj, t):
    """Final value along the ramp, from the outer edge (t = 0) to full strength (t = 1)."""
    return finish(obj, falloff(t, obj.sf.falloff))
