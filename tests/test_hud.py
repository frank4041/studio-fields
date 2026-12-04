# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport HUD (hud.py) and particle size handles (pgizmos.py)."""
import bpy

import sfh

SHOTS = r'C:\Users\LENOVO\Documents\sf_work\shots'


def _emitter(shape='POINT', preset='BUBBLES'):
    par = sfh.sub('particles')
    return par.make(bpy.context, preset=preset, location=(0, 0, 0), shape=shape)


def _guide_verts(obj):
    gs = obj.evaluated_get(sfh.evaluate()).evaluated_geometry()
    return len(gs.mesh.vertices) if gs.mesh else 0


def test_counts_match_point_count():
    hud = sfh.sub('hud')
    a = _emitter('POINT')
    b = _emitter('DISC')
    b.location.x = 3
    sfh.play(12)
    st = hud.gather(bpy.context.scene, sfh.evaluate())
    rows = {r[0]: r for r in st['rows']}
    sfh.check(set(rows) == {a.name, b.name}, f'rows {list(rows)}')
    na = sfh.point_count(a)
    sfh.check(na > 0, 'no particles')
    sfh.check(rows[a.name][1] == na, f'HUD {rows[a.name][1]} != point_count {na}')
    # Shape emitters carry a viewport wire guide; the HUD counts particles only.
    nb = sfh.point_count(b) - _guide_verts(b)
    sfh.check(nb > 0 and rows[b.name][1] == nb, f'HUD {rows[b.name][1]} != particles {nb}')
    sfh.check(st['total'] == na + nb, 'total')
    sfh.check(all(r[2] > 0 for r in st['rows']), f'no node time: {st["rows"]}')
    sfh.close(st['ms'], sum(r[2] for r in st['rows']), 1e-6, 'time total')
    # Emitters in another scene and hidden ones are left out.
    other = bpy.data.scenes.new('Other')
    try:
        c = _emitter('POINT')
        bpy.context.scene.collection.objects.unlink(c)
        other.collection.objects.link(c)
        st = hud.gather(bpy.context.scene, sfh.evaluate())
        sfh.check(c.name not in [r[0] for r in st['rows']], 'emitter from another scene listed')
    finally:
        bpy.data.scenes.remove(other)
    b.hide_set(True)
    st = hud.gather(bpy.context.scene, sfh.evaluate())
    sfh.check([r[0] for r in st['rows']] == [a.name], 'hidden emitter listed')


def test_toggle_handlers():
    hud = sfh.sub('hud')
    wm = bpy.context.window_manager
    H = bpy.app.handlers
    sfh.check(not wm.sf_hud and not hud.is_on(), 'HUD must start off')
    sfh.check(hud._on_update not in H.frame_change_post, 'handler while off')
    em = _emitter('POINT')
    wm.sf_hud = True
    try:
        sfh.check(hud.is_on() and hud._on_update in H.frame_change_post, 'handlers not added')
        sfh.play(8)
        sfh.check(hud.STATS['rows'] and hud.STATS['rows'][0][0] == em.name, 'frame change did not gather')
        sfh.check(hud.STATS['total'] == sfh.point_count(em), 'count after playback')
    finally:
        wm.sf_hud = False
    sfh.check(not hud.is_on() and hud._on_update not in H.frame_change_post, 'handlers left behind')
    sfh.check(hud.STATS['rows'] == [], 'stats not cleared')
    sfh.frame(9)
    sfh.check(hud.STATS['rows'] == [], 'gathered while off')


def test_lines_cap():
    hud = sfh.sub('hud')
    old = dict(hud.STATS)
    try:
        hud.STATS.update(rows=[(f'E{i}', i * 10, 0.5) for i in range(12)], total=660, ms=6.0)
        out = hud.lines()
        sfh.check(len(out) == hud.MAX_ROWS + 2, f'{len(out)} lines')
        sfh.check(out[0][0] == 'E11' and out[-2][0] == '+4 more' and out[-1][0] == 'Total', str(out))
        sfh.check(out[-1][1] == '660' and out[-2][1] == '60', str(out[-2:]))
    finally:
        hud.STATS.clear()
        hud.STATS.update(old)


def test_overlay_panel_and_gizmo_registered():
    sfh.check(hasattr(bpy.types, 'VIEW3D_PT_sf_overlay'), 'overlay panel missing')
    sfh.check('bl_rna' in sfh.sub('pgizmos').SF_GGT_particle_sizes.__dict__, 'gizmo group missing')
    sfh.check('bl_rna' in sfh.sub('handles').SF_GGT_bend.__dict__, 'bend gizmo group missing')
    wm = bpy.context.window_manager
    sfh.check(wm.sf_particle_handles and not wm.sf_hud, 'toggle defaults')


def test_gizmo_poll():
    pg = sfh.sub('pgizmos')
    par = sfh.sub('particles')
    G = pg.SF_GGT_particle_sizes
    vl = bpy.context.view_layer
    em = _emitter('DISC')
    vl.objects.active = em
    sfh.check(G.poll(bpy.context), 'disc emitter')
    for shape, want in (('SPHERE', True), ('BOX', True), ('POINT', False), ('OBJECT', False)):
        em.sf.emit_from = shape
        sfh.check(G.poll(bpy.context) == want, shape)
    em.sf.emit_from = 'DISC'
    bpy.context.window_manager.sf_particle_handles = False
    try:
        sfh.check(not G.poll(bpy.context), 'toggle off')
    finally:
        bpy.context.window_manager.sf_particle_handles = True
    for kind, want in (('TURBULENCE', True), ('CURVE', True), ('GRAVITY', False), ('VORTEX', False)):
        m = par.add_modifier(em, kind)
        vl.objects.active = m
        sfh.check(G.poll(bpy.context) == want, kind)
    sfh.check(pg.PMOD_SIZES['CURVE'] == 'p_radius', 'curve radius')


def _view_window():
    """A separate window holding only a 3D viewport: the first-run splash covers the main one."""
    wm = bpy.context.window_manager
    for win in wm.windows:
        if len(win.screen.areas) == 1 and win.screen.areas[0].type == 'VIEW_3D':
            return win, win.screen.areas[0]
    win, area, region = sfh.view3d()
    with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
        bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
    win = wm.windows[-1]
    return win, win.screen.areas[0]


def _shot(path):
    win, area = _view_window()
    region = next(r for r in area.regions if r.type == 'WINDOW')
    with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=2)
        bpy.ops.screen.screenshot(filepath=path)


def _show(obj, distance=5.0, center=None):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    from mathutils import Euler
    win, area = _view_window()
    space = area.spaces.active
    space.shading.type = 'SOLID'
    r3d = space.region_3d
    r3d.view_perspective = 'PERSP'
    r3d.view_location = (center or obj).matrix_world.translation.copy()
    r3d.view_rotation = Euler((1.1, 0, 0.6)).to_quaternion()
    r3d.view_distance = distance


def wtest_hud_and_gizmos_screenshots():
    import os
    os.makedirs(SHOTS, exist_ok=True)
    par = sfh.sub('particles')
    a = _emitter('DISC')
    b = _emitter('BOX', preset='NONE')
    b.location = (1.6, 0, 0)
    b.sf.emit_box = (0.8, 0.6, 0.4)
    c = _emitter('SPHERE')
    c.location = (-1.6, 0, 0)
    c.sf.emit_inner = 0.5
    sfh.play(20)
    bpy.context.window_manager.sf_hud = True
    try:
        for obj, name in ((a, 'disc'), (b, 'box'), (c, 'sphere')):
            _show(obj, 3.5)
            _shot(os.path.join(SHOTS, f'hud_{name}.png'))
        t = par.add_modifier(a, 'TURBULENCE')
        t.location = (0, 0, 0.8)
        sfh.frame(20)
        t.sf.effects[0].p_scale = 0.6
        _show(t, 4.0)
        _shot(os.path.join(SHOTS, 'hud_turbulence.png'))
        cu = bpy.data.curves.new('Path', 'CURVE')
        cu.dimensions = '3D'
        sp = cu.splines.new('POLY')
        sp.points.add(2)
        for p, co in zip(sp.points, ((0, 0, 0), (1.5, 0.5, 0.5), (3, 0, 1))):
            p.co = (*co, 1)
        path = bpy.data.objects.new('Path', cu)
        bpy.context.collection.objects.link(path)
        path.location = (-1, -1.5, 0)
        f = par.add_modifier(a, 'CURVE', p_object=path, p_radius=0.4)
        sfh.frame(20)
        _show(f, 4.0, center=path)
        _shot(os.path.join(SHOTS, 'hud_curve.png'))
        hud = sfh.sub('hud')
        sfh.check(hud.HANDLE is not None and len(hud.STATS['rows']) == 3, f'HUD not drawing {hud.STATS}')
    finally:
        bpy.context.window_manager.sf_hud = False
        win, area = _view_window()
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.wm.window_close()


def wtest_box_handles_bind_every_axis():
    """Each Box size handle must bind its own axis. An arrow's offset holds one float and
    target_set_prop only accepts index 0 of a vector, so Y and Z go through handlers."""
    pg = sfh.sub('pgizmos')
    G = pg.SF_GGT_particle_sizes
    b = _emitter('BOX', preset='NONE')
    b.sf.emit_box = (0.8, 0.6, 0.4)
    seen, errors = [], []
    original = G.refresh

    def refresh(self, context):
        try:
            original(self, context)
            vals = []
            for gz in self.box:
                v = gz.target_get_value('offset')
                vals.append(round(v[0] if hasattr(v, '__len__') else v, 4))
            seen.append(tuple(vals))
        except Exception:
            import traceback
            errors.append(traceback.format_exc())
            raise

    G.refresh = refresh
    try:
        _show(b, 3.5)
        win, area = _view_window()
        region = next(r for r in area.regions if r.type == 'WINDOW')
        with bpy.context.temp_override(window=win, screen=win.screen, area=area, region=region):
            bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=2)
            # What a drag does: the handlers write and read the axis they are bound to.
            for i, v in enumerate((1.1, 0.9, 0.7)):
                get, put = pg._box_axis(i)
                put(v)
                sfh.close(b.sf.emit_box[i], v, 1e-6, f'axis {i} set')
                sfh.close(get(), v, 1e-6, f'axis {i} get')
    finally:
        G.refresh = original
        win, area = _view_window()
        with bpy.context.temp_override(window=win, screen=win.screen):
            bpy.ops.wm.window_close()
    sfh.check(not errors, 'refresh raised:\n' + ''.join(errors))
    sfh.check(seen and seen[0] == (0.8, 0.6, 0.4), f'box handles read {seen}')
    # Outside any viewport (no context object) the handlers fall back to the active object.
    get, put = pg._box_axis(2)
    put(0.5)
    sfh.close(b.sf.emit_box[2], 0.5, 1e-6, 'fallback set')


def test_toggle_survives_reenable():
    """A6: the HUD toggle left on across disable/enable has its handlers back."""
    wm = bpy.context.window_manager
    wm.sf_hud = True
    try:
        sfh.disable()
        sfh.enable()
        hud = sfh.sub('hud')
        sfh.check(bool(wm.sf_hud) == hud.is_on(), f'toggle shows {wm.sf_hud} but handlers on={hud.is_on()}')
    finally:
        wm.sf_hud = False
