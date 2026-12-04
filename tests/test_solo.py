# SPDX-License-Identifier: GPL-3.0-or-later
"""Field solo: soloed Fields alone count in their stack; modifier layers still apply; old graphs
pick it up without a rebuild; Clear Solo; copies start unsoloed."""
import bpy

import sfh

XS = [-5.0, -2.5, 0.0, 2.5, 5.0]


def _setup():
    eng = sfh.sub('engine')
    wm = sfh.sub('weightmap')
    C = bpy.context
    mesh = bpy.data.meshes.new('Probe')
    mesh.from_pydata([(x, 0.0, 0.0) for x in XS], [], [])
    target = bpy.data.objects.new('Probe', mesh)
    C.collection.objects.link(target)
    a = eng.make_field(C, 'SPHERE', location=(-5, 0, 0))
    b = eng.make_field(C, 'BOX', location=(5, 0, 0))
    ctrl = wm.make(C, [target])
    eff = ctrl.sf.effects[0]
    for f in (a, b):
        eff.fields.add().field = f
    wm.rebuild(ctrl)
    return eng, wm, target, ctrl, eff


def _weights(target):
    dg = sfh.evaluate()
    ev = target.evaluated_get(dg)
    attr = ev.data.attributes.get('sf_weight')
    sfh.check(attr is not None, 'weight map attribute missing')
    return [round(d.value, 4) for d in attr.data]


def _same(got, want, msg):
    sfh.check(all(abs(x - y) < 1e-3 for x, y in zip(got, want)), f'{msg}: {got} != {want}')


def _baselines(target, eff):
    a, b = eff.fields[0], eff.fields[1]
    both = _weights(target)
    b.enabled = False; sfh.pump(); only_a = _weights(target); b.enabled = True; sfh.pump()
    a.enabled = False; sfh.pump(); only_b = _weights(target); a.enabled = True; sfh.pump()
    sfh.check(only_a != only_b and only_a != both and only_b != both, f'fields not distinct: {both} {only_a} {only_b}')
    _same(_weights(target), both, 'back to both')
    return both, only_a, only_b


def test_solo_switches_fields():
    eng, wm, target, ctrl, eff = _setup()
    both, only_a, only_b = _baselines(target, eff)
    a, b = eff.fields[0], eff.fields[1]
    a.solo = True; sfh.pump()
    _same(_weights(target), only_a, 'solo A')
    sfh.check(eff.solo_any, 'stack solo flag not set')
    a.solo = False; b.solo = True; sfh.pump()
    _same(_weights(target), only_b, 'solo B')
    a.solo = True; sfh.pump()
    _same(_weights(target), both, 'both soloed')
    a.solo = False; b.solo = False; sfh.pump()
    _same(_weights(target), both, 'unsolo')
    # A soloed but switched off does not silence the others.
    a.solo = True; a.enabled = False; sfh.pump()
    _same(_weights(target), only_b, 'solo on a switched-off Field')
    a.enabled = True; sfh.pump()
    _same(_weights(target), only_a, 'switching the soloed Field back on')
    # No rebuild needed: Field slots read enabled, solo and the stack flag.
    sfh.check(not ctrl.sf.needs_rebuild, 'solo should not need a rebuild')


def test_modifier_layer_still_applies():
    eng, wm, target, ctrl, eff = _setup()
    b = eff.fields[1]
    m = eff.fields.add(); m.kind = 'INVERT'
    sfh.pump(2)
    sfh.check(not ctrl.sf.needs_rebuild, 'modifier layer was not built')
    b.enabled = False; sfh.pump(); want = _weights(target); b.enabled = True; sfh.pump()
    eff.fields[0].solo = True; sfh.pump()
    _same(_weights(target), want, 'solo A with Invert after it')
    sfh.check(m.enabled, 'solo must not switch off modifier layers')


def test_old_graph_picks_up_solo():
    eng, wm, target, ctrl, eff = _setup()
    both, only_a, only_b = _baselines(target, eff)
    tree = next(m.node_group for m in target.modifiers if m.type == 'NODES')
    _make_old(tree)
    sfh.pump(); _same(_weights(target), both, 'old graph, no solo')
    eff.fields[1].solo = True; sfh.pump()
    _same(_weights(target), only_b, 'old graph, solo B')
    sfh.check(not ctrl.sf.needs_rebuild, 'old graph should not need a rebuild')
    eff.fields[1].solo = False; sfh.pump()
    _same(_weights(target), both, 'old graph, unsolo')


def test_clear_solo_and_copies():
    eng, wm, target, ctrl, eff = _setup()
    layers = sfh.sub('layers')
    both = _weights(target)
    eff.fields[0].solo = True; sfh.pump()
    sfh.check(_weights(target) != both, 'solo had no effect')
    sfh.check(eng.any_solo(bpy.context.scene) == [ctrl], 'any_solo should find the controller')
    copy = ctrl.sf.effects.add(); layers.copy_settings(eff, copy)
    sfh.check(len(copy.fields) == 2 and not any(l.solo for l in copy.fields), 'copies should start unsoloed')
    sfh.check(not copy.solo_any, 'a copied stack with no solo must not keep the solo flag')
    ctrl.sf.effects.remove(len(ctrl.sf.effects) - 1)
    sfh.check(bpy.ops.studio_fields.clear_solo() == {'FINISHED'}, 'Clear Solo failed')
    sfh.pump()
    sfh.check(not eng.any_solo(bpy.context.scene), 'a solo is still on')
    _same(_weights(target), both, 'after Clear Solo')


class _Lay:
    """Stand-in UI layout that records calls, to run draw code without a window."""
    def __init__(self, log): self.log = log; self.active = True; self.alert = False
    def row(self, **k): return _Lay(self.log)
    def prop(self, data, key, **k): self.log.append(('prop', key, k.get('icon'))); getattr(data, key)
    def label(self, **k): self.log.append(('label', k.get('text')))
    def operator(self, op, **k): self.log.append(('op', op)); return self


def test_fields_list_draws_solo():
    eng, wm, target, ctrl, eff = _setup()
    ui = sfh.sub('ui')
    eff.fields[0].solo = True
    log = []
    for i, l in enumerate(eff.fields):
        ui.SF_UL_fields.draw_item(None, bpy.context, _Lay(log), eff, l, 0, eff, 'active_field', i)
    sfh.check(('prop', 'solo', 'SOLO_ON') in log and ('prop', 'solo', 'SOLO_OFF') in log, f'solo toggles missing: {log}')
    log.clear(); ui.draw_solo_note(_Lay(log), eff)
    sfh.check(('op', 'studio_fields.clear_solo') in log, f'Solo note missing: {log}')
    eff.fields[0].solo = False; log.clear(); ui.draw_solo_note(_Lay(log), eff)
    sfh.check(not log, 'note shown with no solo')


def _make_old(tree):
    """Make Field slot drivers look like a graph built before Solo: one variable, `.enabled`."""
    eng = sfh.sub('engine')
    n = 0
    for fc in tree.animation_data.drivers:
        d = fc.driver
        if d.expression != eng.SOLO_EXPR: continue
        sfh.check(d.is_simple_expression, 'solo driver must be a simple expression (no Python)')
        path = d.variables[0].targets[0].data_path; obj = d.variables[0].targets[0].id
        while d.variables: d.variables.remove(d.variables[0])
        d.expression = 'v'; v = d.variables.new(); v.name = 'v'; v.type = 'SINGLE_PROP'
        v.targets[0].id = obj; v.targets[0].data_path = path; n += 1
    sfh.check(n == 2, f'expected 2 Field slot drivers, found {n}')


def _animate_off(target, eff, label):
    b = eff.fields[1]
    ctrl = eff.id_data
    b.keyframe_insert('enabled', frame=1)
    b.enabled = False; b.keyframe_insert('enabled', frame=10); b.enabled = True
    sfh.frame(1); w1 = _weights(target)
    sfh.frame(10); w10 = _weights(target)
    sfh.check(not eff.solo_any, 'no solo should be on')
    ctrl.animation_data_clear(); b.enabled = True; sfh.frame(1)
    return w1, w10


def test_animated_enabled_followed():
    eng, wm, target, ctrl, eff = _setup()
    both, only_a, only_b = _baselines(target, eff)
    w1, w10 = _animate_off(target, eff, 'new graph')
    _same(w1, both, 'new graph, frame 1 (B keyed on)')
    _same(w10, only_a, 'new graph, frame 10 (B keyed off)')
    # Old graph, then retargeted by a solo set and cleared: animation must still drive it.
    tree = next(m.node_group for m in target.modifiers if m.type == 'NODES')
    _make_old(tree)
    w1, w10 = _animate_off(target, eff, 'old graph')
    _same(w1, both, 'old graph, frame 1'); _same(w10, only_a, 'old graph, frame 10')
    eff.fields[0].solo = True; eff.fields[0].solo = False; sfh.pump()
    sfh.check(sum(fc.driver.expression == eng.SOLO_EXPR for fc in tree.animation_data.drivers) >= 2, 'old drivers not retargeted')
    w1, w10 = _animate_off(target, eff, 'retargeted graph')
    _same(w1, both, 'retargeted graph, frame 1'); _same(w10, only_a, 'retargeted graph, frame 10')

def test_soloed_field_keyed_off_gives_no_influence():
    """A4: the soloed slot animated off leaves no slot on, so the stack gives 0, not 1."""
    eng, wm, target, ctrl, eff = _setup()
    A = eff.fields[0]
    A.solo = True; sfh.pump()
    A.keyframe_insert('enabled', frame=1)
    A.enabled = False; A.keyframe_insert('enabled', frame=10); A.enabled = True
    sfh.pump()
    sfh.frame(10)
    w10 = _weights(target)
    _same(w10, [0.0] * len(XS), 'soloed Field keyed off')
