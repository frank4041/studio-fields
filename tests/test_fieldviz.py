# SPDX-License-Identifier: GPL-3.0-or-later
"""Field value twin (field_eval.py), value preview and falloff strip (field_preview.py).

The parity test is the important one: the NumPy twin must give what the Field's real
Geometry Nodes group gives, everywhere, to 1e-3.
"""
import math
import os
import random

import bpy
import numpy as np

import sfh

SHOTS = r'C:\Users\LENOVO\Documents\sf_work\shots'
TOL = 1e-3


# ---------------------------------------------------------------------------- helpers

def _field(shape, **settings):
    eng = sfh.sub('engine')
    f = eng.make_field(bpy.context, shape, location=(0, 0, 0))
    for k, v in settings.items():
        setattr(f.sf, k, v)
    return f


def _edit_curve(f):
    """A remap curve that is clearly not the identity: lifted start, a bump, lowered end."""
    mapping = f.sf.group.nodes['SF_REMAP'].mapping
    pts = mapping.curves[0].points
    pts[0].location = (0.0, 0.1)
    pts[-1].location = (1.0, 0.6)
    pts.new(0.35, 0.85).handle_type = 'VECTOR'
    pts.new(0.7, 0.4)
    mapping.update()
    return mapping


def _probe(count):
    """A point mesh whose Geometry Nodes modifier stores a Field group's Influence at each
    vertex as 'sf_v'. Returns (object, group node)."""
    me = bpy.data.meshes.new('fv probe')
    me.vertices.add(count)
    ob = bpy.data.objects.new('fv probe', me)
    bpy.context.scene.collection.objects.link(ob)
    tree = bpy.data.node_groups.new('fv probe', 'GeometryNodeTree')
    tree.interface.new_socket(name='Geometry', in_out='INPUT', socket_type='NodeSocketGeometry')
    tree.interface.new_socket(name='Geometry', in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n, l = tree.nodes, tree.links
    gi = n.new('NodeGroupInput'); go = n.new('NodeGroupOutput')
    pos = n.new('GeometryNodeInputPosition')
    grp = n.new('GeometryNodeGroup')
    store = n.new('GeometryNodeStoreNamedAttribute')
    store.data_type = 'FLOAT'; store.domain = 'POINT'
    store.inputs['Name'].default_value = 'sf_v'
    l.new(gi.outputs[0], store.inputs['Geometry'])
    l.new(store.outputs['Geometry'], go.inputs[0])
    ob.modifiers.new('probe', 'NODES').node_group = tree
    return ob, grp, pos, store


def _gn_values(probe, field, points):
    """Influence of `field` at world `points`, computed by its real node group."""
    ob, grp, pos, store = probe
    ob.data.vertices.foreach_set('co', np.asarray(points, np.float32).ravel())
    ob.data.update()
    tree = grp.id_data
    grp.node_tree = field.sf.group
    for link in list(tree.links):
        if link.to_node == grp or link.from_node == grp:
            tree.links.remove(link)
    tree.links.new(pos.outputs['Position'], grp.inputs['Position'])
    tree.links.new(grp.outputs['Influence'], store.inputs['Value'])
    dg = sfh.evaluate()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        data = me.attributes['sf_v'].data
        out = np.empty(len(data), np.float32)
        data.foreach_get('value', out)
    finally:
        ev.to_mesh_clear()
    return out.astype(np.float64)


def _world_points(field, n, rng, spread=1.6):
    local = rng.uniform(-spread, spread, (n, 3))
    mw = np.array(field.matrix_world)
    return local @ mw[:3, :3].T + mw[:3, 3]


def _place(f, i):
    """Distinct non-uniform scale, rotation and location per case."""
    r = random.Random(i)
    f.location = (r.uniform(-2, 2), r.uniform(-2, 2), r.uniform(-1, 1))
    f.rotation_euler = (r.uniform(-math.pi, math.pi), r.uniform(-1.2, 1.2), r.uniform(-math.pi, math.pi))
    f.scale = (r.uniform(0.6, 3.0), r.uniform(0.6, 3.0), r.uniform(0.6, 3.0))


# ---------------------------------------------------------------------------- parity

def test_twin_matches_geometry_nodes():
    fe = sfh.sub('field_eval'); eng = sfh.sub('engine')
    shapes = [('SPHERE', {}), ('BOX', {}), ('PLANE', {}), ('LINEAR', {}),
              ('LINEAR', {'use_ramp_length': True, 'ramp_length': 1.7})]
    falloffs = ['SMOOTH', 'LINEAR', 'EASE_IN', 'EASE_OUT', 'EXPO']
    softs = [0.65, 0.2, 1.0, 0.02, 0.45]  # 0.001 (the minimum) is checked in test_twin_steep_ramp
    rng = np.random.default_rng(7)
    probe = _probe(3000)
    case = 0
    worst = 0.0
    for shape, extra in shapes:
        for j, kind in enumerate(falloffs):
            case += 1
            f = _field(shape, falloff=kind, softness=softs[(j + case) % len(softs)], **extra)
            f.sf.invert = case % 3 == 0
            f.sf.strength = (1.0, 0.7, 0.35)[case % 3]
            if case % 2:
                _edit_curve(f)
            _place(f, case)
            eng.build_field(f)
            sfh.evaluate()  # matrix_world follows the new transform
            pts = _world_points(f, 3000, rng)
            gn = _gn_values(probe, f, pts)
            tw = fe.values(f, pts)
            err = float(np.abs(gn - tw).max())
            worst = max(worst, err)
            label = f'{shape}{"+ramp" if extra else ""} {kind} soft={f.sf.softness:.3f} inv={f.sf.invert} str={f.sf.strength}'
            sfh.check(err < TOL, f'{label}: twin differs from Geometry Nodes by {err:.2e}')
            sfh.check(gn.max() - gn.min() > 0.05, f'{label}: sample points miss the falloff (GN range {gn.min()}..{gn.max()})')
            bpy.data.objects.remove(f, do_unlink=True)
    print(f'fieldviz parity: {case} cases, worst error {worst:.2e}')  # 5.2e-05 on Blender 5.1.2


def test_twin_steep_ramp():
    """Softness 0.001 makes the ramp 1000x steeper than the Field, so GN's float32 positions
    (about 1e-7 relative) move values inside that thin shell by more than 1e-3. Everywhere
    else the twin must still match to 1e-3; inside the shell the gap stays small."""
    fe = sfh.sub('field_eval'); eng = sfh.sub('engine')
    rng = np.random.default_rng(11)
    probe = _probe(3000)
    for i, shape in enumerate(('SPHERE', 'BOX', 'PLANE', 'LINEAR')):
        f = _field(shape, softness=0.001, falloff='LINEAR')
        _place(f, 100 + i)
        eng.build_field(f); sfh.evaluate()
        pts = _world_points(f, 3000, rng)
        gn = _gn_values(probe, f, pts); tw = fe.values(f, pts)
        t = fe.ramp(f, fe.to_local(f, pts))
        shell = (t > 0.0) & (t < 1.0)
        err = np.abs(gn - tw)
        sfh.check(err[~shell].max() < TOL, f'{shape}: outside the ramp shell error {err[~shell].max():.2e}')
        sfh.check(err.max() < 1e-2, f'{shape}: inside the ramp shell error {err.max():.2e}')


def test_twin_guards_match_geometry_nodes():
    """Zero scale and a Field taken out of the scene both give 0 in GN and in the twin."""
    fe = sfh.sub('field_eval'); eng = sfh.sub('engine')
    rng = np.random.default_rng(3)
    probe = _probe(500)
    for shape in ('SPHERE', 'PLANE'):
        f = _field(shape, softness=0.5)
        f.scale = (0.0, 2.0, 2.0)
        eng.build_field(f)
        pts = rng.uniform(-1, 1, (500, 3))
        gn = _gn_values(probe, f, pts); tw = fe.values(f, pts)
        sfh.check(np.abs(gn).max() < TOL and np.abs(tw).max() < TOL, f'{shape}: zero X scale should mute the Field')
        f.scale = (2.0, 0.0, 2.0)  # Plane only reads X; Sphere reads all three
        sfh.evaluate()
        gn = _gn_values(probe, f, pts); tw = fe.values(f, pts)
        sfh.check(np.abs(gn - tw).max() < TOL, f'{shape}: zero Y scale twin/GN mismatch')
        sfh.check((gn.max() > 0.5) == (shape == 'PLANE'), f'{shape}: zero Y scale guard wrong (GN max {gn.max()})')
    f = _field('BOX', softness=0.5)
    pts = rng.uniform(-1, 1, (500, 3))
    sfh.check(_gn_values(probe, f, pts).max() > 0.5, 'Box should be on before unlinking')
    bpy.context.scene.collection.objects.unlink(f)
    gn = _gn_values(probe, f, pts); tw = fe.values(f, pts)
    sfh.check(np.abs(gn).max() < TOL and np.abs(tw).max() < TOL, 'a Field outside every scene should give 0')


def test_remap_lookup_accuracy():
    fe = sfh.sub('field_eval')
    f = _field('SPHERE')
    mapping = _edit_curve(f)
    xs, ys = fe.remap_table(f)
    probe = np.random.default_rng(1).uniform(0, 1, 4000)
    direct = np.array([mapping.evaluate(mapping.curves[0], float(x)) for x in probe])
    err = float(np.abs(np.interp(probe, xs, ys) - direct).max())
    sfh.check(err < 1e-4, f'remap lookup error {err:.2e}')
    sfh.check(fe.remap_table(f) is fe.remap_table(f), 'lookup not cached')


def test_unsupported_shapes_have_no_twin():
    fe = sfh.sub('field_eval')
    for shape in ('NOISE', 'RANDOM', 'ATTRIBUTE'):
        f = _field(shape)
        sfh.check(not fe.supported(f) and fe.why_unsupported(f), f'{shape} should be unsupported with a reason')
        try:
            fe.values(f, [(0, 0, 0)])
        except ValueError:
            pass
        else:
            raise AssertionError(f'{shape}: values() should refuse')


def test_guides_use_twin():
    """Guide rungs sit where the twin reaches 25/50/75%; one copy of the falloff maths."""
    fe = sfh.sub('field_eval'); guides = sfh.sub('guides'); eng = sfh.sub('engine')
    for kind in ('SMOOTH', 'LINEAR', 'EASE_IN', 'EASE_OUT', 'EXPO'):
        for t in (0.0, 0.3, 0.77, 1.0):
            sfh.close(eng.falloff_value(t, kind), float(fe.falloff(t, kind)), 1e-12, kind)
    for extra in ({}, {'use_ramp_length': True, 'ramp_length': 0.8}):
        f = _field('LINEAR', falloff='EASE_OUT', softness=0.4, **extra)
        f.scale = (2.5, 1.0, 1.0); f.rotation_euler = (0.3, 0.2, 1.0)
        sfh.evaluate()
        rungs = guides.linear_ramp(f)
        mw = f.matrix_world
        for i, target in enumerate((0.25, 0.5, 0.75)):
            x = rungs[2 * i][0][0]
            sfh.close(float(fe.values(f, [tuple(mw @ __import__('mathutils').Vector((x, 0.3, -0.2)))])[0]), target, 1e-6, f'rung {target}')
        outer, inner = guides.guide_segments('LINEAR', f.sf.softness, f)
        sfh.close(inner[0][0][0], fe.inner_extent(f), 1e-12, 'linear inner plane')
    outer, inner = guides.guide_segments('BOX', 0.3)
    sfh.close(max(abs(c) for seg in inner for p in seg for c in p), 0.7, 1e-9, 'box inner')


def test_guide_cache_uses_runtime_keys():
    guides = sfh.sub('guides'); ident = sfh.sub('identity')
    import inspect
    src = inspect.getsource(guides.draw)
    sfh.check('as_pointer() in selected' not in src and 'key=obj.as_pointer()' not in src, 'guides still key by pointer')
    f = _field('BOX')
    sfh.check(isinstance(ident.runtime(f), int), 'runtime key missing')


# ---------------------------------------------------------------------------- preview maths

def test_slice_grid_and_colours():
    fp = sfh.sub('field_preview')
    pts, corners = fp.slice_local('Y', 0.4, 8)
    sfh.check(pts.shape == (64, 3) and np.allclose(pts[:, 1], 0.4), 'slice points off the plane')
    sfh.check(np.isclose(pts[:, 0].min(), -fp.MARGIN + fp.MARGIN / 8), 'first texel centre wrong')
    sfh.check(np.allclose(np.abs(corners[:, [0, 2]]), fp.MARGIN), 'quad must reach 25% past the box')
    sfh.check(np.allclose(corners[0], (-fp.MARGIN, 0.4, -fp.MARGIN)), 'first corner must be (-,-) = texCoord (0,0)')
    # Row-major: the first in-plane axis changes fastest, matching texture rows.
    sfh.check(pts[1, 0] > pts[0, 0] and pts[1, 2] == pts[0, 2], 'slice is not row-major')
    v = np.linspace(0, 1, 16 * 16)
    rgba = fp.slice_rgba(v, 16, (0.2, 0.5, 1.0))
    sfh.check(rgba[0, 0, 3] == 0.0, 'value 0 must be transparent')
    sfh.check(np.allclose(rgba[-1, -1, :3], (0.2, 0.5, 1.0)), 'value 1 must be the Field colour')
    edges = fp.level_edges(v.reshape(16, 16))
    sfh.check(edges.any() and edges.sum() < 16 * 16 * 0.4, 'level lines missing or too thick')
    vals = np.array([0.0, 0.01, 0.1, 0.3, 0.6, 0.99, 1.0])
    groups = fp.point_buckets(vals)
    drawn = sorted(int(i) for g in groups for i in g)
    sfh.check(drawn == [2, 3, 4, 5, 6], f'near-zero dots must be skipped, got {drawn}')
    sfh.check(list(groups[3]) == [5, 6] and list(groups[0]) == [2], 'dot sizes not bucketed by value')
    sfh.check(fp.point_grid(32).shape == (32 ** 3, 3), 'points grid size')


def test_slice_values_match_twin():
    fp = sfh.sub('field_preview'); fe = sfh.sub('field_eval')
    f = _field('SPHERE', softness=0.5)
    f.rotation_euler = (0.4, 0.1, 0.9); f.scale = (2.0, 1.0, 3.0)
    sfh.evaluate()
    pts, _ = fp.slice_local('Z', 0.0, 32)
    world = fp.to_world(f, pts)
    v = fe.values(f, world)
    centre = np.argmin(np.abs(pts).sum(axis=1))
    sfh.close(float(v[centre]), 1.0, 1e-6, 'centre of a sphere slice')
    sfh.check(v.min() == 0.0, 'slice corners (25% outside) must be 0')


def test_strip_pixels():
    fp = sfh.sub('field_preview'); fe = sfh.sub('field_eval')
    f = _field('BOX', falloff='LINEAR')
    w, h = fp.STRIP_SIZE
    sfh.check(w <= 256, 'at most 256 samples')
    vals = fe.ramp_values(f, np.linspace(0, 1, w))
    sfh.close(float(vals[0]), 0.0, 1e-9, 'strip starts at the outer edge'); sfh.close(float(vals[-1]), 1.0, 1e-9, 'strip ends at full')
    img = fp.strip_pixels(vals, (0.4, 0.7, 1.0), h)
    sfh.check(img.shape == (h, w, 4), 'strip size')
    sfh.check(np.allclose(img[h // 5 - 1, -1, :3], (0.4, 0.7, 1.0)), 'full end of the band must be the Field colour')
    sfh.check(np.allclose(img[h // 5 - 1, 0, :3], (0.06, 0.06, 0.07)), 'outer end of the band must be dark')
    sfh.check(img[-1, -1, :3].min() > 0.7 and img[-1, 0, :3].max() < 0.2, 'graph line must rise from edge to full')
    ticks = np.nonzero(fp.level_edges(vals))[0]
    sfh.check(len(ticks) == 3 and abs(ticks[1] - w // 2) <= 1, f'ticks at 25/50/75%: {ticks}')
    f.sf.invert = True
    sfh.close(float(fe.ramp_values(f, [0.0])[0]), 1.0, 1e-9, 'inverted strip starts full')


def test_preview_rebuilds_only_on_change():
    fp = sfh.sub('field_preview')
    f = _field('BOX')
    f.sf.vp_mode = 'SLICE'
    built = []
    real = fp._build_slice, fp._build_points
    fp._build_slice = lambda o: built.append('S') or ('SLICE', None, None, None, (1, 1, 1))
    fp._build_points = lambda o: built.append('P') or ('POINTS', [])
    try:
        fp.CACHE.clear()
        for _ in range(3):
            fp.payload(f)
        sfh.check(built == ['S'], f'unchanged Field rebuilt: {built}')
        f.sf.vp_position = 0.3; fp.payload(f)
        f.location.x += 1; sfh.evaluate(); fp.payload(f)
        _edit_curve(f); fp.payload(f)
        f.sf.vp_mode = 'POINTS'; fp.payload(f); fp.payload(f)
        sfh.check(built == ['S', 'S', 'S', 'S', 'P'], f'rebuilds: {built}')
        key = sfh.sub('identity').runtime(f)
        sfh.check(set(fp.CACHE) == {key}, 'cache must be keyed by runtime key')
        f.name = 'Renamed'; fp.payload(f)
        sfh.check(built[-1] == 'P' and len(built) == 5, 'rename must not rebuild')
    finally:
        fp._build_slice, fp._build_points = real
        fp.CACHE.clear()


def test_strip_icon_cached():
    fp = sfh.sub('field_preview')
    f = _field('SPHERE')
    fp.STRIPS.clear()
    a = fp.strip_icon(f)  # icon ids are 0 in background runs (no icon system); the cache still fills
    sfh.check(sfh.sub('identity').runtime(f) in fp.STRIPS, 'no strip made')
    sig = fp.STRIPS[sfh.sub('identity').runtime(f)][0]
    sfh.check(fp.strip_icon(f) == a and fp.STRIPS[sfh.sub('identity').runtime(f)][0] is sig, 'strip rebuilt without a change')
    f.sf.strength = 0.5
    fp.strip_icon(f)
    sfh.check(fp.STRIPS[sfh.sub('identity').runtime(f)][0] != sig, 'strip did not follow Strength')
    prev = fp._PREVIEWS['strip_%d' % sfh.sub('identity').runtime(f)]
    px = np.array(prev.image_pixels_float[:])
    sfh.check(px.size == fp.STRIP_SIZE[0] * fp.STRIP_SIZE[1] * 4, 'strip pixel count')
    sfh.check(fp.strip_icon(_field('NOISE')) == 0, 'Noise must not get a strip')


# ---------------------------------------------------------------------------- window

def _window(area_type):
    """A separate window holding only one area of this type. Works around sfh.screenshot
    (screenshot_area) saving 1x1 images here, and the splash covering the main window."""
    wm = bpy.context.window_manager
    for win in wm.windows:
        if len(win.screen.areas) == 1 and win.screen.areas[0].type == area_type:
            return win, win.screen.areas[0]
    kw = sfh.area_override(area_type)
    with bpy.context.temp_override(**kw):
        bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
    win = wm.windows[-1]
    return win, win.screen.areas[0]


def _shot(area_type, path):
    win, area = _window(area_type)
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=2)
        bpy.ops.screen.screenshot(filepath=path)
    return path


def _preview_shots():
    os.makedirs(SHOTS, exist_ok=True)
    fp = sfh.sub('field_preview'); ident = sfh.sub('identity')
    f = _field('SPHERE', softness=0.7)
    f.scale = (3.0, 2.0, 2.0)
    for o in bpy.context.view_layer.objects:
        o.select_set(o == f)
    bpy.context.view_layer.objects.active = f
    win, area = _window('VIEW_3D')
    space = area.spaces.active
    space.shading.type = 'SOLID'
    r3d = space.region_3d
    r3d.view_perspective = 'PERSP'
    r3d.view_location = (0, 0, 0); r3d.view_distance = 14.0
    from mathutils import Euler
    r3d.view_rotation = Euler((math.radians(55), 0, math.radians(30))).to_quaternion()
    f.sf.vp_mode = 'SLICE'; f.sf.vp_axis = 'Z'
    _shot('VIEW_3D', os.path.join(SHOTS, 'fieldviz_slice.png'))
    sfh.check(ident.runtime(f) in fp.CACHE, 'slice was not built while drawing')
    f.sf.vp_mode = 'POINTS'; f.sf.vp_points = 20
    _shot('VIEW_3D', os.path.join(SHOTS, 'fieldviz_points.png'))
    sfh.check(fp.CACHE[ident.runtime(f)][1][0] == 'POINTS', 'points were not built while drawing')
    lin = _field('LINEAR', softness=0.5, falloff='EASE_IN')
    lin.scale = (3.0, 2.0, 2.0)
    f.hide_set(True)
    lin.sf.vp_mode = 'SLICE'; lin.sf.vp_axis = 'Z'
    _edit_curve(lin)
    _shot('VIEW_3D', os.path.join(SHOTS, 'fieldviz_slice_linear.png'))
    # Field panel: falloff strip (Shape tab) and the Value Preview section (Display tab).
    for o in bpy.context.view_layer.objects:
        o.select_set(o == lin)
    bpy.context.view_layer.objects.active = lin
    # A big Properties window: a copied viewport window turned into Properties.
    kw = sfh.area_override('VIEW_3D')
    with bpy.context.temp_override(**kw):
        bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
    props = bpy.context.window_manager.windows[-1].screen.areas[0]
    props.type = 'PROPERTIES'
    pwin = bpy.context.window_manager.windows[-1]
    for _ in range(3):  # the tab list of a new Properties editor fills in on its first draws
        with bpy.context.temp_override(window=pwin, screen=pwin.screen, area=props):
            bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)
        try:
            props.spaces.active.context = 'MODIFIER'
            break
        except TypeError:
            pass
    sfh.check(props.spaces.active.context == 'MODIFIER', 'could not open the Modifier tab')
    bpy.context.preferences.view.ui_scale = 0.8
    lin.sf.ui_field_tab = 'SHAPE'
    _shot('PROPERTIES', os.path.join(SHOTS, 'fieldviz_strip.png'))
    sfh.check(ident.runtime(lin) in fp.STRIPS and fp.STRIPS[ident.runtime(lin)][1], 'strip was not made while the panel drew')
    lin.sf.ui_field_tab = 'DISPLAY'
    _shot('PROPERTIES', os.path.join(SHOTS, 'fieldviz_panel.png'))
    bpy.context.preferences.view.ui_scale = 1.0
    lin.sf.vp_mode = 'OFF'; f.sf.vp_mode = 'OFF'
    _shot('VIEW_3D', os.path.join(SHOTS, 'fieldviz_off.png'))
    sfh.check(not fp.CACHE, 'turning every preview off must free the cache')


def _close_extra_windows(keep):
    wm = bpy.context.window_manager
    for win in list(wm.windows)[keep:]:
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.wm.window_close()


def wtest_preview_screenshots():
    sfh.need_window()
    keep = len(bpy.context.window_manager.windows)
    try:
        _preview_shots()
    finally:
        bpy.context.preferences.view.ui_scale = 1.0
        _close_extra_windows(keep)


def test_preview_settings_never_rebuild():
    """Value Preview settings are display only: they must not change any build signature,
    or moving the slice would rebuild every cloner and deformer that uses the Field."""
    eng = sfh.sub('engine')
    f = _field('SPHERE')
    before = eng._state(f.sf)
    f.sf.vp_mode = 'SLICE'
    f.sf.vp_axis = 'Y'
    f.sf.vp_position = 0.5
    f.sf.vp_resolution = 64
    f.sf.vp_points = 8
    sfh.check(eng._state(f.sf) == before, 'a Value Preview setting changed the build state')


def test_twin_matches_uniform_rotated_consumer():
    """B6: field_eval assumes a uniformly scaled consumer; with one (rotated, moved) it matches GN."""
    fe = sfh.sub('field_eval'); eng = sfh.sub('engine')
    probe = _probe(3000)
    ob, grp, pos, store = probe
    ob.scale = (2.0, 2.0, 2.0); ob.rotation_euler = (0.3, 0.7, -0.4); ob.location = (1, 0, 0)
    rng = np.random.default_rng(5)
    for shape in ('SPHERE', 'BOX', 'LINEAR'):
        f = _field(shape, falloff='LINEAR', softness=0.5)
        f.rotation_euler = (0.5, 0.2, 0.9); f.scale = (2.0, 1.2, 1.5); f.location = (0.3, -0.2, 0.1)
        eng.build_field(f)
        sfh.evaluate()
        world = _world_points(f, 3000, rng)
        inv = np.linalg.inv(np.array(ob.matrix_world))
        local = world @ inv[:3, :3].T + inv[:3, 3]
        err = float(np.abs(_gn_values(probe, f, local) - fe.values(f, world)).max())
        sfh.check(err < TOL, f'{shape}: twin differs from GN with a uniform rotated consumer by {err:.2e}')
        bpy.data.objects.remove(f, do_unlink=True)
