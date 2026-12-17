# SPDX-License-Identifier: GPL-3.0-or-later
"""Smooth high-rate emission, stack copy/paste, fine curl layers."""
import bpy

import sfh


def _em(**kw):
    par = sfh.sub('particles')
    em = par.make(bpy.context, source=None, preset='NONE', location=(0, 0, 0), shape='POINT')
    s = em.sf
    s.emit_speed = 1.0; s.emit_life = 50.0; s.show_guides = False
    for k, v in kw.items():
        setattr(s, k, v)
    return em


def _n(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    return len(pc.points) if pc else 0


def _co(em):
    gs = em.evaluated_get(sfh.evaluate()).evaluated_geometry()
    pc = gs.pointcloud
    return [d.vector.copy() for d in pc.attributes['position'].data][:200]


def test_high_rate_no_bursts():
    em = _em(emit_rate=5000.0, emit_life=3.0, emit_life_random=0.0, emit_max=2000)
    sfh.pump(3)
    counts = []
    for f in range(2, 60):
        bpy.context.scene.frame_set(f); counts.append(_n(em))
    d = [b - a for a, b in zip(counts[20:], counts[21:])]
    sfh.check(min(d) > 0 and max(d) < 3 * min(d), f'births per frame swing (bursts): {d}')


def test_copy_paste_stack():
    par = sfh.sub('particles')
    a = _em(); b = _em(); c = _em()
    par.add_modifier(a, 'GRAVITY', p_amount=3.0)
    par.add_modifier(a, 'TURBULENCE')
    sfh.check(par.copy_modifiers(a) == 2, 'copy all')
    par.paste_modifiers(bpy.context, [b], linked=False)
    mb = [m for i, l, m, e in par.links(b)]
    ma = [m for i, l, m, e in par.links(a)]
    sfh.check(len(mb) == 2 and not set(mb) & set(ma), f'paste should make own copies: {mb} vs {ma}')
    sfh.check(abs(mb[0].sf.effects[0].p_amount - 3.0) < 1e-6, 'settings copied')
    idx = par.links(a)[1][0]
    par.copy_modifiers(a, idx)
    par.paste_modifiers(bpy.context, [c], linked=True)
    mc = [m for i, l, m, e in par.links(c)]
    sfh.check(mc == [ma[1]], f'paste linked shares the object: {mc}')
    sfh.pump(3); sfh.play(5)
    sfh.check(_n(b) > 0 and _n(c) > 0, 'pasted emitters still emit')


def test_curl_layers_add_detail():
    par = sfh.sub('particles')
    em = _em(emit_rate=400.0)
    m = par.add_modifier(em, 'TURBULENCE', p_amount=4.0)
    if not isinstance(m, bpy.types.Object):
        m = par.links(em)[-1][2]
    e = m.sf.effects[0]
    e.p_noise_type = 'CURL' if 'CURL' in [i.identifier for i in e.bl_rna.properties['p_noise_type'].enum_items] else e.p_noise_type
    sfh.pump(3); sfh.play(20)
    base = _co(em)
    e.p_layers = 4
    sfh.pump(3); sfh.play(20)
    more = _co(em)
    diff = sum((x - y).length for x, y in zip(base, more))
    sfh.check(diff > 1e-3, 'fine layers changed nothing')
