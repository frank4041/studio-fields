# SPDX-License-Identifier: GPL-3.0-or-later
"""Layer collection editing; animation-safe index remapping at explicit operators only."""
import re
import bpy
PATTERN=re.compile(r'^sf\.effects\[(\d+)\]')

def curves(anim):
    if not anim or not anim.action:return []
    action=anim.action
    result=[]
    if hasattr(action,'fcurves'):
        result.extend((action.fcurves,fc) for fc in action.fcurves)
    else:
        slot=anim.action_slot
        if slot:
            for layer in action.layers:
                for strip in layer.strips:
                    if strip.type=='KEYFRAME':
                        bag=strip.channelbag(slot)
                        if bag:result.extend((bag.fcurves,fc) for fc in bag.fcurves)
    return result

def mapped(path,mapping):
    m=PATTERN.match(path)
    if not m:return path
    old=int(m.group(1))
    new=mapping.get(old,old)
    if new is None:return None
    return f'sf.effects[{new}]'+path[m.end():]

def effect_mapper(mapping):
    return lambda path:mapped(path,mapping)

def field_mapper(eff,mapping):
    """Path rewriter for the field slots of one layer: fields[old] -> fields[mapping[old]] (None = delete)."""
    pattern=re.compile('^'+re.escape(eff.path_from_id()+'.fields[')+r'(\d+)\]')
    def rewrite(path):
        m=pattern.match(path)
        if not m:return path
        old=int(m.group(1));new=mapping.get(old,old)
        if new is None:return None
        return path[:m.start(1)]+str(new)+path[m.end(1):]
    return rewrite

def move_mapping(count,old,new):
    """Index mapping for collection.move(old,new)."""
    order=list(range(count));order.insert(new,order.pop(old))
    return {o:i for i,o in enumerate(order)}

def remove_mapping(count,index):
    return {k:(None if k==index else k-1 if k>index else k) for k in range(count)}

def remap_fields(eff,mapping):
    """Keep keyframes and drivers on the same Field when slots of `eff` are moved or removed.
    Call BEFORE changing the collection. Raises ValueError when it is not safe (NLA, linked driver)."""
    _rewrite(eff.id_data,field_mapper(eff,mapping))

def copy_field_anim(src_eff,src_index,dst_eff,dst_index):
    """Copy the keyframes of src_eff.fields[src_index] onto dst_eff.fields[dst_index] (any owner)."""
    src=src_eff.id_data;dst=dst_eff.id_data
    prefix=src_eff.path_from_id()+f'.fields[{src_index}]'
    target=dst_eff.path_from_id()+f'.fields[{dst_index}]'
    found=[fc for _,fc in curves(src.animation_data) if fc.data_path.startswith(prefix+'.')]
    if not found:return
    ad=dst.animation_data_create()
    if ad.action is None:ad.action=bpy.data.actions.new(dst.name+'Action')
    for fc in found:
        path=target+fc.data_path[len(prefix):]
        if hasattr(ad.action,'fcurve_ensure_for_datablock'):
            new=ad.action.fcurve_ensure_for_datablock(dst,path,index=fc.array_index)
        else:
            new=ad.action.fcurves.find(path,index=fc.array_index) or ad.action.fcurves.new(path,index=fc.array_index)
        new.keyframe_points.clear();new.keyframe_points.add(len(fc.keyframe_points))
        for a,b in zip(fc.keyframe_points,new.keyframe_points):
            for k in ('co','handle_left','handle_right'):setattr(b,k,tuple(getattr(a,k)))
            for k in ('interpolation','easing','handle_left_type','handle_right_type','back','amplitude','period'):
                try:setattr(b,k,getattr(a,k))
                except (AttributeError,TypeError,ValueError):pass
        new.extrapolation=fc.extrapolation;new.mute=fc.mute
        new.update()

def remap(owner,mapping):
    _rewrite(owner,effect_mapper(mapping))

def _rewrite(owner,rewrite):
    anim=owner.animation_data
    # NLA may own several actions/slots; never silently change those mappings.
    if anim and anim.nla_tracks:
        raise ValueError('Layer structure is locked while NLA tracks exist. Edit layers before pushing actions to NLA.')
    external=[]
    ids=[]
    for prop in bpy.data.bl_rna.properties:
        if prop.type=='COLLECTION':
            ids.extend(item for item in getattr(bpy.data,prop.identifier) if isinstance(item,bpy.types.ID))
    for datablock in ids:
        if isinstance(datablock,bpy.types.NodeTree) and datablock.get('sf_owner')==owner:continue
        ad=getattr(datablock,'animation_data',None)
        if not ad:continue
        for fc in ad.drivers:
            for var in fc.driver.variables:
                for target in var.targets:
                    if target.id==owner and target.data_path.startswith('sf.'):
                        new=rewrite(target.data_path)
                        if new==target.data_path:continue
                        if new is None:raise ValueError('This layer is referenced by a driver. Remove that reference before deleting it.')
                        if datablock.library:raise ValueError('A linked driver references this stack; its layer order cannot be changed.')
                        external.append((target,new))
    if not any(rewrite(fc.data_path)!=fc.data_path for _,fc in curves(anim)+([(None,fc) for fc in anim.drivers] if anim else [])):
        for target,new in external:target.data_path=new
        return
    if anim and anim.action and anim.action.users>1:
        # Shared action: give this object its own copy so other users keep their curves.
        slot=anim.action_slot
        identifier=slot.identifier if slot else None
        anim.action=anim.action.copy()
        if identifier:
            anim.action_slot=next((s for s in anim.action.slots if s.identifier==identifier),anim.action.slots[0])
    entries=curves(anim)
    if anim:entries+= [(anim.drivers,fc) for fc in anim.drivers]
    changes=[(group,fc,rewrite(fc.data_path)) for group,fc in entries]
    for group,fc,new in changes:
        if new==fc.data_path:continue
        if new is None:group.remove(fc)
        else:fc.data_path=new
    for target,new in external:target.data_path=new

def copy_settings(src,dst):
    for prop in src.bl_rna.properties:
        if prop.identifier=='rna_type' or prop.is_readonly or prop.type=='COLLECTION':continue
        value=getattr(src,prop.identifier)
        if getattr(prop,'is_array',False):value=tuple(value)
        setattr(dst,prop.identifier,value)
    for link in src.fields:
        clone=dst.fields.add()
        for prop in link.bl_rna.properties:
            key=prop.identifier
            if key in {'rna_type','name','curve','solo'} or prop.is_readonly:continue  # copies start unsoloed
            setattr(clone,key,getattr(link,key))
        # Copy, not share, a modifier curve so editing one layer cannot change another.
        if link.curve:clone.curve=link.curve.copy()
