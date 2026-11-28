# SPDX-License-Identifier: GPL-3.0-or-later
"""Cinema 4D hierarchy rule: a deformer on an object also deforms that object's children.

Parent a mesh under a deformed object (Ctrl+P, or drop it onto that object in the Stack) and
it picks up the same deformer; unparent it and the inherited copy goes away. Inherited
modifiers are marked on their node tree ('sf_inherited') so they're never confused with ones
added by hand. Runs from the update timer, and only re-checks when parenting or links change."""
import bpy

DEFORMERS={'BEND','TWIST','BULGE','TAPER','SHEAR'}
LAST=[None]


def _links():
    """(object, controller, modifier, inherited) for every deformer modifier in the file."""
    out=[]
    for o in bpy.data.objects:
        if o.library or o.type!='MESH' or not o.modifiers:continue
        for m in o.modifiers:
            t=m.node_group if m.type=='NODES' else None
            c=t.get('sf_bend_controller') if t is not None else None
            if c is not None and c.sf.kind in DEFORMERS:out.append((o,c,m,bool(t.get('sf_inherited'))))
    return out


def sync(force=False):
    parents=tuple((o.name_full,o.parent.name_full) for o in bpy.data.objects if o.parent is not None)
    links=_links()
    if not parents and not any(l[3] for l in links):
        LAST[0]=None;return False
    sig=(parents,tuple((o.name_full,c.name_full,m.name,inh,m.show_viewport) for o,c,m,inh in links),
         tuple((c.name_full,c.sf.deform_children) for c in {l[1] for l in links}))
    if not force and sig==LAST[0]:return False
    LAST[0]=sig
    from . import bend
    direct={}
    for o,c,m,inh in links:
        if not inh:direct.setdefault(c,[]).append((o,m))
    wanted={}  # (child, controller) -> source modifier, so on/off follows the parent's
    for c,pairs in direct.items():
        if not c.sf.deform_children:continue
        for o,m in pairs:
            for child in o.children_recursive:
                if child.type!='MESH' or child.library or child.sf.kind!='NONE' or 'sf_cage_owner' in child:continue
                if any(oo==child and cc==c and not ii for oo,cc,mm,ii in links):continue  # already has it directly
                wanted.setdefault((child,c),m)
    changed=False
    have={(o,c):m for o,c,m,inh in links if inh}
    for (o,c),m in have.items():
        if (o,c) not in wanted:
            tree=m.node_group;o.modifiers.remove(m);changed=True
            from .maintenance import may_delete
            if tree is not None and tree.users==0 and may_delete():bpy.data.node_groups.remove(tree)
    for (child,c),src in wanted.items():
        m=have.get((child,c))
        if m is None:
            m=bend.build(child,c);m.node_group['sf_inherited']=True;changed=True
            m.name='Studio Fields · '+c.sf.kind.title()+' (from parent)'
        on=src.show_viewport
        if m.show_viewport!=on:m.show_viewport=on;changed=True
        if m.show_render!=src.show_render:m.show_render=src.show_render;changed=True
    if changed:LAST[0]=None  # pick up the new state on the next pass
    return changed
