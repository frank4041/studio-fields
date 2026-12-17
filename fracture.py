# SPDX-License-Identifier: GPL-3.0-or-later
"""Voronoi Break for the Fracture cloner.

The Source mesh is never edited. Python works out the Voronoi cells (exact, fast), writes them
into one cached mesh on a hidden helper object, and the helper's Geometry Nodes cut the Source
with one Manifold boolean per cell. The Fracture cloner reads the helper, so every piece is a
clone and every effector, Field and Stack layer works on the pieces.

The helper only re-evaluates when its own inputs change (source, break settings, Break Field),
never on frame change, so animating effectors doesn't re-cut the mesh.

The cell maths (bounding planes, sorted neighbour planes, early exit once the next point can no
longer touch the cell) is adapted from Blender's Cell Fracture add-on, fracture_cell_calc.py,
Copyright 2012 Blender Foundation, GPL-2.0-or-later.
"""
import bpy, bmesh, random, hashlib
from math import sqrt, ceil
from mathutils import Vector, geometry, noise
from mathutils.bvhtree import BVHTree

HELPER_PREFIX = 'SF Break · '
TREE_PREFIX = 'SF Break · '
BREAK_VERSION = 2
CELL_KEYS = ('frac_points','frac_count','frac_seed','frac_noise','frac_margin','frac_scale','frac_recursion',
             'frac_rec_count','frac_rec_chance','frac_rec_pick')


# ---------------------------------------------------------------------------- Field (Python side)

def field_value(field, world):
    """A Field's value at a world point, matching build_field for the shaped Fields.
    Noise and Random are approximated (they only weight where points land)."""
    if field is None or field.sf.kind != 'FIELD':
        return 1.0
    s = field.sf
    sc = field.matrix_world.to_scale()
    if min(abs(sc.x), abs(sc.y), abs(sc.z)) < 1e-6:
        return 0.0
    local = field.matrix_world.inverted_safe() @ world
    shape = s.shape
    if shape == 'ATTRIBUTE':
        v = 1.0
    elif shape == 'RANDOM':
        v = noise.cell(local * 7.0 + Vector((s.random_seed, 0, 0))) * .5 + .5
    elif shape == 'NOISE':
        v = noise.noise(local * s.noise_scale + Vector((0, 0, s.noise_phase if hasattr(s, 'noise_phase') else 0))) * .5 + .5
    else:
        from .engine import falloff_value
        if shape == 'LINEAR' and s.use_ramp_length:
            back = (1.0 - local.x) * abs(sc.x)
            t = back / max(s.ramp_length, 0.001)
        else:
            if shape == 'SPHERE':
                d = local.length
            elif shape == 'BOX':
                d = max(abs(local.x), abs(local.y), abs(local.z))
            elif shape == 'PLANE':
                d = abs(local.x)
            else:
                d = (local.x + 1.0) * 0.5
            t = (1.0 - d) / max(s.softness, 0.001)
        v = falloff_value(min(max(t, 0.0), 1.0), s.falloff)
    curve = s.group.nodes.get('SF_REMAP') if s.group else None
    if curve is not None:
        try:
            v = curve.mapping.evaluate(curve.mapping.curves[0], v)
        except (AttributeError, IndexError, RuntimeError):
            pass
    v = min(max(v, 0.0), 1.0)
    if s.invert:
        v = 1.0 - v
    return min(max(v * s.strength, 0.0), 1.0)


# ---------------------------------------------------------------------------- seed points

def _bounds(verts, pad):
    lo = Vector((min(v.x for v in verts), min(v.y for v in verts), min(v.z for v in verts))) - Vector((pad,) * 3)
    hi = Vector((max(v.x for v in verts), max(v.y for v in verts), max(v.z for v in verts))) + Vector((pad,) * 3)
    return lo, hi


def _box_planes(lo, hi):
    return [Vector((1, 0, 0, -hi.x)), Vector((-1, 0, 0, lo.x)), Vector((0, 1, 0, -hi.y)),
            Vector((0, -1, 0, lo.y)), Vector((0, 0, 1, -hi.z)), Vector((0, 0, -1, lo.z))]


class _Inside:
    """Point-in-mesh by ray parity (closed meshes). Open meshes fall back to the bounding box."""
    def __init__(self, me):
        self.ok = len(me.polygons) > 0
        if self.ok:
            self.bvh = BVHTree.FromPolygons([v.co for v in me.vertices], [p.vertices[:] for p in me.polygons])
        self.dir = Vector((0.5773, 0.5774, 0.5772)).normalized()

    def __call__(self, p):
        if not self.ok:
            return True
        n = 0; o = p.copy()
        for _ in range(64):
            hit = self.bvh.ray_cast(o, self.dir)[0]
            if hit is None:
                break
            n += 1; o = hit + self.dir * 1e-5
        return n % 2 == 1


FIELD_FLOOR = 0.05  # outside the Break Field a few points remain, so the rest breaks into big chunks


def _depsgraph_for(src):
    """Evaluate the Source in a scene that holds it. The active scene's depsgraph skips objects
    from other scenes, so watching from another scene saw the bare mesh (no Solidify), the cell
    signature never matched and the Fracture re-broke itself every half second."""
    ctx = bpy.context.scene
    if ctx is not None and src.name in ctx.objects:
        return bpy.context.evaluated_depsgraph_get()
    for sc in src.users_scene:
        for vl in sc.view_layers:
            if vl.use:
                return vl.depsgraph
    return bpy.context.evaluated_depsgraph_get()


class _Evaluated:
    """The Source as it looks in the viewport (with its modifiers, e.g. Solidify), in local space.
    Without modifiers or shape keys the mesh itself is used: no scene evaluation needed."""
    def __init__(self, src):
        self.ev = None
        if len(src.modifiers) == 0 and src.data.shape_keys is None:
            self.me = src.data
        else:
            self.ev = src.evaluated_get(_depsgraph_for(src))
            self.me = self.ev.to_mesh()

    def __enter__(self):
        return self.me

    def __exit__(self, *exc):
        if self.ev is not None:
            try:
                self.ev.to_mesh_clear()
            except (ReferenceError, RuntimeError):
                pass


def is_solid(me):
    """Closed with consistent normals: the fast Manifold boolean can cut it. Planes, open
    shells and meshes with flipped faces are cut with the slower, hole-tolerant Exact boolean."""
    if not len(me.polygons):
        return False
    bm = bmesh.new(); bm.from_mesh(me)
    ok = all(e.is_manifold and e.is_contiguous for e in bm.edges)
    bm.free()
    return ok


def surface_points(me, rng, n):
    """n random points on the surface, spread by area."""
    me.calc_loop_triangles()
    tris = [[me.vertices[i].co for i in t.vertices] for t in me.loop_triangles]
    areas = [geometry.area_tri(*t) for t in tris]
    if not tris or sum(areas) <= 0:
        return [v.co.copy() for v in me.vertices][:n]
    out = []
    for t in rng.choices(tris, weights=areas, k=n):
        a, b = rng.random(), rng.random()
        if a + b > 1:
            a, b = 1 - a, 1 - b
        out.append(t[0] + (t[1] - t[0]) * a + (t[2] - t[0]) * b)
    return out


def _accept(rng, field, src_matrix, p):
    if field is None:
        return True
    return rng.random() < FIELD_FLOOR + (1.0 - FIELD_FLOOR) * field_value(field, src_matrix @ p)


def seed_points(obj, src, rng, me, solid):
    """Points in the Source's local space. `me` is the evaluated Source mesh."""
    s = obj.sf; mode = s.frac_points; field = s.frac_field
    M = src.matrix_world; Mi = M.inverted_safe()
    pts = []
    if mode == 'VERTS':
        pts = [v.co.copy() for v in me.vertices]
    elif mode == 'CHILDREN':
        for child in src.children:
            if child.type == 'MESH' and len(child.data.vertices):
                cm = Mi @ child.matrix_world
                pts += [cm @ v.co for v in child.data.vertices]
            else:
                pts.append(Mi @ child.matrix_world.translation)
    elif mode == 'PARTICLES' and len(src.particle_systems):
        try:
            ev = src.evaluated_get(bpy.context.evaluated_depsgraph_get())
            pts = [Mi @ p.location for ps in ev.particle_systems for p in ps.particles]
        except Exception:
            pts = []
    elif mode == 'ANNOTATION':
        gp = getattr(bpy.context.scene, 'grease_pencil', None)
        try:
            layer = gp.layers.active if gp else None
            frame = layer.active_frame if layer else None
            pts = [Mi @ pt.co for st in frame.strokes for pt in st.points] if frame else []
        except Exception:
            pts = []
    # Drop doubles (two identical points make an empty cell).
    pts = list({p.to_tuple(4): p for p in pts}.values())
    if mode != 'VOLUME' and pts:
        if field is not None:
            pts = [p for p in pts if _accept(rng, field, M, p)] or pts[:1]
        rng.shuffle(pts)
        pts = pts[:max(1, s.frac_count)]
    if not pts and not solid:
        # A plane or an open shell has no inside: scatter on the surface instead.
        want = max(1, s.frac_count); tries = 0
        while len(pts) < want and tries < 40:
            tries += 1
            pts += [p for p in surface_points(me, rng, want * 2) if _accept(rng, field, M, p)]
        pts = list({p.to_tuple(5): p for p in pts}.values())[:want] or surface_points(me, rng, 1)
    if not pts:
        # VOLUME, or another source that gave nothing: random points inside the mesh.
        lo, hi = _bounds([v.co for v in me.vertices], 0.0)
        inside = _Inside(me)
        want = max(1, s.frac_count); tries = 0
        while len(pts) < want and tries < want * 400:
            tries += 1
            p = Vector((rng.uniform(lo.x, hi.x), rng.uniform(lo.y, hi.y), rng.uniform(lo.z, hi.z)))
            if inside(p) and _accept(rng, field, M, p):
                pts.append(p)
        if not pts:
            pts = [(lo + hi) * 0.5]
    if s.frac_noise > 0:
        lo, hi = _bounds([v.co for v in me.vertices], 0.0)
        r = s.frac_noise * (hi - lo).length * 0.5
        pts = [p + _unit(rng) * (r * rng.random()) for p in pts]
    return pts


def _unit(rng):
    while True:
        v = Vector((rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)))
        if 1e-6 < v.length_squared <= 1.0:
            return v.normalized()


# ---------------------------------------------------------------------------- cells

def voronoi_cells(points, bound_planes, margin=0.0, scale=None):
    """[(point, [corner, ...]), ...] clipped by bound_planes (n.x + d <= 0 is inside).
    Adapted from Cell Fracture's points_as_bmesh_cells."""
    if scale is not None and tuple(scale) == (1.0, 1.0, 1.0):
        scale = None
    cells = []
    for p in points:
        planes = [b.copy() for b in bound_planes]
        for pl in planes:
            pl[3] += pl.xyz.dot(p)
        others = sorted(points, key=lambda q: (q - p).length_squared)
        dmax = 1e10
        corners, _ = geometry.points_in_planes(planes)
        for q in others[1:]:
            nrm = q - p; nl = nrm.length
            if nl < 1e-9:
                continue
            if scale is not None:
                alt = Vector((nrm.x * scale[0], nrm.y * scale[1], nrm.z * scale[2]))
                nl *= abs(alt.normalized().dot(nrm.normalized())); nrm = alt
            if nl > dmax:
                break
            pl = nrm.normalized().to_4d(); pl[3] = -nl / 2.0 + margin * 0.5
            planes.append(pl)
            corners, keep = geometry.points_in_planes(planes)
            if not corners:
                break
            if len(keep) != len(planes):
                planes = [planes[k] for k in keep]
            dmax = 2.0 * sqrt(max(c.length_squared for c in corners))
        if corners:
            cells.append((p, [c + p for c in corners]))
    return cells


def _hull_planes(corners):
    """Bounding planes of a convex cell (for breaking it again)."""
    bm = bmesh.new()
    for c in corners:
        bm.verts.new(c)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6)
    try:
        bmesh.ops.convex_hull(bm, input=bm.verts)
    except RuntimeError:
        bm.free(); return [], 0.0
    bm.normal_update()
    centre = sum((v.co for v in bm.verts), Vector()) / max(len(bm.verts), 1)
    planes = []
    for f in bm.faces:
        n = f.normal.copy()
        if n.dot(f.calc_center_median() - centre) < 0:
            n = -n
        planes.append(Vector((n.x, n.y, n.z, -n.dot(f.verts[0].co))))
    vol = abs(bm.calc_volume())
    bm.free()
    return planes, vol


def _in_planes(planes, p):
    return all(pl.xyz.dot(p) + pl[3] <= 0.0 for pl in planes)


def recurse(obj, src, cells, rng, inside, pool=None):
    """Break some cells again, like Cell Fracture's Recursion. Pick: Random, Biggest, Smallest,
    strongest Break Field, or nearest the 3D cursor."""
    s = obj.sf
    M = src.matrix_world
    cursor = M.inverted_safe() @ bpy.context.scene.cursor.location
    for _level in range(s.frac_recursion):
        info = []
        for i, (p, corners) in enumerate(cells):
            planes, vol = _hull_planes(corners)
            if planes:
                info.append((i, planes, vol, p))
        if not info:
            break
        pick = s.frac_rec_pick
        if pick == 'RANDOM':
            rng.shuffle(info)
        elif pick == 'BIGGEST':
            info.sort(key=lambda t: -t[2])
        elif pick == 'SMALLEST':
            info.sort(key=lambda t: t[2])
        elif pick == 'FIELD':
            info.sort(key=lambda t: -field_value(s.frac_field, M @ t[3]))
        elif pick == 'CURSOR':
            info.sort(key=lambda t: (t[3] - cursor).length_squared)
        take = info[:max(1, ceil(len(info) * s.frac_rec_chance))]
        chosen = {t[0] for t in take}
        out = [c for i, c in enumerate(cells) if i not in chosen]
        for i, planes, vol, p in take:
            corners = cells[i][1]
            lo, hi = _bounds(corners, 0.0)
            sub = []; tries = 0
            if pool is not None:
                # Open surface: new points come from the surface inside this cell.
                sub = [q for q in pool if _in_planes(planes, q)]
                rng.shuffle(sub); sub = sub[:s.frac_rec_count]; tries = s.frac_rec_count * 300
            while len(sub) < s.frac_rec_count and tries < s.frac_rec_count * 300:
                tries += 1
                q = Vector((rng.uniform(lo.x, hi.x), rng.uniform(lo.y, hi.y), rng.uniform(lo.z, hi.z)))
                if _in_planes(planes, q) and inside(q):
                    sub.append(q)
            if len(sub) < 2:
                out.append(cells[i]); continue
            out += voronoi_cells(sub, planes, s.frac_margin, s.frac_scale)
        cells = out
    return cells


def cells_to_mesh(cells, me):
    """All cells as one mesh, one convex island per cell, written into `me` in place."""
    bm = bmesh.new()
    for _p, corners in cells:
        new = [bm.verts.new(c) for c in corners]
        bmesh.ops.remove_doubles(bm, verts=new, dist=1e-6)
        live = [v for v in new if v.is_valid]
        if len(live) < 4:
            bmesh.ops.delete(bm, geom=live, context='VERTS'); continue
        try:
            hull = bmesh.ops.convex_hull(bm, input=live)
        except RuntimeError:
            bmesh.ops.delete(bm, geom=live, context='VERTS'); continue
        loose = list(dict.fromkeys(v for v in hull['geom_interior'] + hull['geom_unused'] if isinstance(v, bmesh.types.BMVert) and v.is_valid))
        if loose:
            bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bm.to_mesh(me); bm.free(); me.update()


# ---------------------------------------------------------------------------- helper object

def helper_of(obj):
    h = obj.sf.frac_helper
    if h is not None and h.get('sf_break_owner') == obj and h.type == 'MESH':
        return h
    return None


def ensure_helper(obj, context=None):
    """The hidden object holding the cells and the cutting nodes. Creates IDs: operators only."""
    h = helper_of(obj)
    if h is not None:
        return h
    context = context or bpy.context
    me = bpy.data.meshes.new(HELPER_PREFIX + obj.name)
    h = bpy.data.objects.new(HELPER_PREFIX + obj.name, me)
    h['sf_break_owner'] = obj
    h.hide_render = True; h.hide_select = True
    scene = context.scene
    col = next((c for c in scene.collection.children if c.get('sf_source_collection')), None)
    if col is None:
        col = bpy.data.collections.new('Studio Fields · Sources'); col['sf_source_collection'] = True
        scene.collection.children.link(col)
    col.objects.link(h)
    from . import scene_tools
    scene_tools.disable_sources(col, scene)
    tree = bpy.data.node_groups.new(TREE_PREFIX + obj.name, 'GeometryNodeTree')
    tree.interface.new_socket('Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    tree.interface.new_socket('Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    tree.is_modifier = True; tree['studio_fields'] = True; tree['sf_owner'] = h
    # A valid (empty) graph from the start, so nothing evaluates a half-made tree.
    tree.links.new(tree.nodes.new('NodeGroupInput').outputs[0], tree.nodes.new('NodeGroupOutput').inputs[0])
    mod = h.modifiers.new('Studio Fields · Break', 'NODES'); mod.node_group = tree
    obj.sf.frac_helper = h
    return h


def _mesh_hash(me):
    import numpy as np
    n = len(me.vertices)
    co = np.empty(n * 3, dtype=np.float32); me.vertices.foreach_get('co', co)
    return hashlib.md5(co.tobytes() + str(len(me.polygons)).encode()).hexdigest()


def cell_signature(obj, src, me=None):
    s = obj.sf
    if me is None:
        with _Evaluated(src) as me_:
            return cell_signature(obj, src, me_)
    parts = [str(BREAK_VERSION), _mesh_hash(me)]
    for k in CELL_KEYS:
        v = getattr(s, k)
        parts.append(str(tuple(v) if hasattr(v, '__len__') and not isinstance(v, str) else v))
    f = s.frac_field
    if f is not None:
        parts.append(f.name + str([round(x, 5) for row in (src.matrix_world.inverted_safe() @ f.matrix_world) for x in row]))
        parts.append(str((f.sf.shape, f.sf.softness, f.sf.falloff, f.sf.invert, f.sf.strength)))
    if s.frac_recursion and s.frac_rec_pick == 'CURSOR':
        parts.append(str(tuple(round(x, 4) for x in bpy.context.scene.cursor.location)))
    return hashlib.md5('|'.join(parts).encode()).hexdigest()


def update_cells(obj, h, src):
    """Recompute the cells only when something they depend on changed."""
    with _Evaluated(src) as me:
        return _update_cells(obj, h, src, me)


def _update_cells(obj, h, src, me):
    sig = cell_signature(obj, src, me)
    if h.get('sf_cells') == sig and len(h.data.polygons):
        return False
    s = obj.sf
    rng = random.Random(s.frac_seed * 7919 + 17)
    verts = [v.co.copy() for v in me.vertices]
    if not verts:
        h.data.clear_geometry(); h['sf_cells'] = sig; return True
    solid = is_solid(me)
    lo, hi = _bounds(verts, 0.0)
    pad = max((hi - lo).length * 0.02, 1e-4)
    pts = seed_points(obj, src, rng, me, solid)
    cells = voronoi_cells(pts, _box_planes(lo - Vector((pad,) * 3), hi + Vector((pad,) * 3)), s.frac_margin, s.frac_scale)
    if s.frac_recursion:
        if solid:
            cells = recurse(obj, src, cells, rng, _Inside(me) if s.frac_points == 'VOLUME' else (lambda q: True))
        else:
            pool = surface_points(me, rng, max(2000, len(cells) * s.frac_rec_count * 8))
            cells = recurse(obj, src, cells, rng, lambda q: True, pool)
    cells_to_mesh(cells, h.data)
    size = hi - lo
    if solid:
        h['sf_cell_size'] = max((max(size.x, 1e-4) * max(size.y, 1e-4) * max(size.z, 1e-4) / max(len(pts), 1)) ** (1 / 3), 1e-4)
    else:
        # Sheets: measure by area, not volume (a plane has none).
        me.calc_loop_triangles()
        area = sum(t.area for t in me.loop_triangles) or 1e-4
        h['sf_cell_size'] = max(sqrt(area / max(len(pts), 1)), 1e-4)
    h['sf_solid'] = solid
    h['sf_cells'] = sig
    return True


def build_tree(obj, h, src):
    """The cutting graph. Plain values, no drivers: the helper must not re-evaluate on frame change."""
    from .engine import Graph
    s = obj.sf
    tree = h.modifiers[0].node_group if h.modifiers and h.modifiers[0].type == 'NODES' else None
    if tree is None:
        return
    tree.nodes.clear(); g = Graph(tree)
    inp = g.node('NodeGroupInput'); out = g.node('NodeGroupOutput')
    info = g.node('GeometryNodeObjectInfo', 'Source', transform_space='ORIGINAL')
    info.inputs['Object'].default_value = src; info.inputs['As Instance'].default_value = False
    real = g.node('GeometryNodeRealizeInstances'); g.feed(real.inputs['Geometry'], info.outputs['Geometry'])
    outer = _store(g, real.outputs[0], False)
    cells = _store(g, inp.outputs[0], True)
    if s.frac_damage > 0:
        cells = _damage(g, obj, h, cells)
    island = g.node('GeometryNodeInputMeshIsland', 'One cell')
    split = g.node('GeometryNodeSplitToInstances', 'Cells', domain='FACE')
    g.feed(split.inputs['Geometry'], cells); g.feed(split.inputs['Group ID'], island.outputs['Island Index'])
    zin = g.node('GeometryNodeForeachGeometryElementInput', 'For each cell')
    zout = g.node('GeometryNodeForeachGeometryElementOutput', 'Pieces'); zin.pair_with_output(zout); zout.domain = 'INSTANCE'
    g.feed(zin.inputs['Geometry'], split.outputs['Instances'])
    one = g.node('GeometryNodeRealizeInstances'); g.feed(one.inputs['Geometry'], zin.outputs['Element'])
    solid = bool(h.get('sf_solid', True))
    # Closed meshes: fast Manifold. Planes / open shells / flipped faces: hole-tolerant Exact.
    cut = g.node('GeometryNodeMeshBoolean', 'Source ∩ cell', operation='INTERSECT', solver='MANIFOLD' if solid else 'EXACT')
    if not solid and 'Hole Tolerant' in cut.inputs:
        cut.inputs['Hole Tolerant'].default_value = True
    g.feed(cut.inputs['Mesh 2'], one.outputs[0]); g.feed(cut.inputs['Mesh 2'], outer)
    g.feed(zout.inputs['Geometry'], cut.outputs['Mesh'])
    pieces = zout.outputs[2]
    if s.frac_inner_material is not None:
        inner = g.node('GeometryNodeInputNamedAttribute', 'Inside faces', data_type='BOOLEAN')
        inner.inputs['Name'].default_value = 'sf_inner'
        mat = g.node('GeometryNodeSetMaterial', 'Inside Material')
        g.feed(mat.inputs['Geometry'], pieces); g.feed(mat.inputs['Selection'], inner.outputs['Attribute'])
        mat.inputs['Material'].default_value = s.frac_inner_material
        pieces = mat.outputs[0]
    g.feed(out.inputs[0], pieces)
    tree.update_tag()


def _store(g, geo, value):
    n = g.node('GeometryNodeStoreNamedAttribute', 'sf_inner = cut face' if value else 'sf_inner = outside', data_type='BOOLEAN', domain='FACE')
    n.inputs['Name'].default_value = 'sf_inner'; n.inputs['Value'].default_value = value
    g.feed(n.inputs['Geometry'], geo)
    return n.outputs[0]


def _damage(g, obj, h, cells):
    """Edge Damage: roughen the cells before they cut. Neighbouring cells share the same noise,
    so pieces still fit; where a rough cell meets the outside the edge comes out chipped."""
    s = obj.sf
    size = float(h.get('sf_cell_size', 1.0))
    tri = g.node('GeometryNodeTriangulate'); g.feed(tri.inputs['Mesh'], cells)
    sub = g.node('GeometryNodeSubdivideMesh', 'Detail'); g.feed(sub.inputs['Mesh'], tri.outputs[0]); sub.inputs['Level'].default_value = 3 if len(h.data.polygons) < 2500 else 2  # lighter on big breaks
    pos = g.node('GeometryNodeInputPosition').outputs[0]
    nz = g.node('ShaderNodeTexNoise', 'Damage noise', noise_dimensions='4D')
    g.feed(nz.inputs['Vector'], pos)
    # Fine, rough noise reads as chipped stone; a coarse one would just look wavy.
    nz.inputs['Scale'].default_value = 4.0 / size; nz.inputs['Detail'].default_value = 8.0
    nz.inputs['Roughness'].default_value = 0.72; nz.inputs['W'].default_value = s.frac_damage_seed * 1.618
    centred = g.vector('SUBTRACT', nz.outputs['Color'], (0.5, 0.5, 0.5))
    amount = s.frac_damage * size * 0.45
    offset = g.vector('SCALE', centred, amount)
    f = s.frac_field
    if f is not None and f.sf.kind == 'FIELD' and f.sf.group is not None:
        fg = g.node('GeometryNodeGroup', 'Break Field'); fg.node_tree = f.sf.group
        g.feed(fg.inputs['Position'], pos)
        offset = g.vector('SCALE', offset, fg.outputs['Influence'])
    sp = g.node('GeometryNodeSetPosition', 'Edge Damage'); g.feed(sp.inputs['Geometry'], sub.outputs[0]); g.feed(sp.inputs['Offset'], offset)
    return sp.outputs[0]


def build(obj):
    """Bring the helper up to date. Returns it, or None when it can't be made right now
    (creating objects is only allowed from operators, not from the update timer)."""
    s = obj.sf; src = s.source
    if src is None or src.type != 'MESH':
        return None
    h = helper_of(obj)
    if h is None:
        # Creating is fine from the timer too (cloner graphs are created there as well);
        # only deleting datablocks must wait for an operator.
        h = ensure_helper(obj)
    h.matrix_world = src.matrix_world.copy()
    update_cells(obj, h, src)
    build_tree(obj, h, src)
    h.update_tag()
    return h


def watch():
    """Timer, cheap: re-break when the Source mesh or the Break Field moved."""
    from .engine import sf_objects
    for obj in sf_objects():
        s = obj.sf
        if obj.library or s.kind != 'CLONER' or s.clone_mode != 'FRACTURE' or not s.frac_break or s.needs_rebuild:
            continue
        h = helper_of(obj); src = s.source
        if h is None or src is None or src.type != 'MESH':
            continue
        try:
            if h.get('sf_cells') != cell_signature(obj, src):
                s.needs_rebuild = True
        except (AttributeError, ReferenceError, RuntimeError):
            pass


def purge():
    """Operators / file load only: drop helpers whose cloner is gone or no longer breaks."""
    for h in [o for o in bpy.data.objects if o.get('sf_break_owner') is not None or o.name.startswith(HELPER_PREFIX)]:
        owner = h.get('sf_break_owner')
        alive = owner is not None and bool(owner.users_scene) and owner.sf.frac_helper == h and owner.sf.clone_mode == 'FRACTURE' and owner.sf.frac_break
        if not alive:
            tree = h.modifiers[0].node_group if h.modifiers else None
            me = h.data
            bpy.data.objects.remove(h)
            if tree is not None and tree.users == 0:
                bpy.data.node_groups.remove(tree)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)


def remove(obj):
    """Operators only: delete the helper with its mesh and tree."""
    h = helper_of(obj)
    if h is None:
        return
    tree = h.modifiers[0].node_group if h.modifiers else None
    me = h.data
    bpy.data.objects.remove(h)
    if tree is not None and tree.users == 0:
        bpy.data.node_groups.remove(tree)
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)
