# SPDX-License-Identifier: GPL-3.0-or-later
"""Shift+D / Alt+D on a mesh and its deformer: the copy gets its own setup.

Blender copies the modifier but keeps it pointing at the original's node tree, so a copied
mesh would keep following the ORIGINAL deformer. Blender does remap the copy's own object
references (its controller gates) to whatever was duplicated with it, which tells us the
deformer the copy belongs to. Runs from the update timer only when the object count changes."""
import importlib
import bpy

# controller key -> (owner key, module that builds it)
TOOLS={'sf_bend_controller':('sf_bend_owner','bend'),
       'sf_conform_controller':('sf_conform_owner','conform'),
       'sf_dissolve_controller':('sf_dissolve_owner','dissolve'),
       'sf_posemorph_controller':('sf_posemorph_owner','posemorph'),
       'sf_weightmap_controller':('sf_weightmap_owner','weightmap')}
DEFORMERS={'BEND','TWIST','BULGE','TAPER','SHEAR'}
OWNED={'FIELD','CLONER','EMITTER','DYNACURVE'}  # builds set tree['sf_owner']=obj and copy on a mismatch


def partner(copy,original,ctrl):
    """The controller the copy should use: the one duplicated with it, else the original's."""
    if original is None:return ctrl
    a=original.sf.controller_gates;b=copy.sf.controller_gates
    if len(a)!=len(b):return ctrl
    for ga,gb in zip(a,b):
        if ga.controller==ctrl and gb.controller is not None and gb.controller.sf.kind==ctrl.sf.kind:return gb.controller
    return ctrl


def adopt():
    rebuilt=set()
    for obj in list(bpy.data.objects):
        if obj.library or obj.type not in {'MESH','CURVE'} or not obj.modifiers:continue
        for mod in list(obj.modifiers):
            tree=mod.node_group if mod.type=='NODES' else None
            if tree is None:continue
            for ckey,(okey,module) in TOOLS.items():
                ctrl=tree.get(ckey)
                if ctrl is None:continue
                owner=tree.get(okey)
                if owner==obj:break
                if owner is not None and not any(m.node_group==tree for m in owner.modifiers):owner=None
                new=partner(obj,owner,ctrl)
                try:
                    importlib.import_module(__package__+'.'+module).build(obj,new,mod)
                    rebuilt.add(new)
                except Exception as exc:print('Studio Fields duplicate:',exc)
                break
    # A duplicated deformer must draw its own cage, not the original's.
    from . import displays
    for c in bpy.data.objects:
        if c.library or c.sf.kind not in DEFORMERS:continue
        g=c.sf.group
        if c in rebuilt or (g is not None and g.get('sf_display') and g.get('sf_owner')!=c):
            try:displays.cage(c)
            except Exception as exc:print('Studio Fields duplicate cage:',exc)
    # Copies of tools whose build copies a node group owned by another object (sf_owner): the
    # timer rebuilds them, so the copy gets its own graph instead of driving the original's.
    from . import updates
    for o in bpy.data.objects:
        if o.library or o.sf.kind not in OWNED:continue
        g=o.sf.group
        if g is not None and not g.get('sf_display') and g.get('sf_owner')!=o:
            o.sf.needs_rebuild=True;updates.mark(o)
    return rebuilt
