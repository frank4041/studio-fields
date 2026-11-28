# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructive, field-driven material replacement and shader blending."""
import bpy
from . import engine

def fallback():
    mat=next((m for m in bpy.data.materials if m.get('sf_neutral')),None)
    if not mat:
        mat=bpy.data.materials.new('Studio Fields · neutral base');mat.use_nodes=True;mat['sf_neutral']=True
        mat.diffuse_color=(.45,.45,.45,1)
    return mat

def copy_curve(a,b):
    b.initialize()
    for source,dest in zip(a.curves,b.curves):
        while len(dest.points)>2:dest.points.remove(dest.points[1])
        for i,p in enumerate(source.points):
            q=dest.points[0] if i==0 else dest.points[-1] if i==len(source.points)-1 else dest.points.new(*p.location)
            q.location=p.location;q.handle_type=p.handle_type
    b.update()

def shader_group(material,owner,key):
    tree=next((t for t in bpy.data.node_groups if t.get('sf_material_owner')==owner and t.get('sf_material_key')==key),None)
    if tree is None:tree=bpy.data.node_groups.new('SF shader · '+material.name,'ShaderNodeTree')
    tree['sf_material_owner']=owner;tree['sf_material_key']=key
    tree.nodes.clear()
    if not len(tree.interface.items_tree):
        for label,typ in [('Surface','NodeSocketShader'),('Volume','NodeSocketShader'),('Displacement','NodeSocketVector')]:tree.interface.new_socket(name=label,in_out='OUTPUT',socket_type=typ)
    out=tree.nodes.new('NodeGroupOutput')
    if not material.use_nodes or not material.node_tree:
        bs=tree.nodes.new('ShaderNodeBsdfPrincipled');bs.inputs['Base Color'].default_value=material.diffuse_color;bs.inputs['Roughness'].default_value=material.roughness;bs.inputs['Metallic'].default_value=material.metallic
        tree.links.new(bs.outputs[0],out.inputs['Surface']);return tree
    src=material.node_tree
    active=next((n for n in src.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    if not active:raise ValueError(material.name+': no active Material Output')
    # Custom/OSL nodes need their own portability handling; never silently flatten them to RGB.
    if any(n.bl_idname=='ShaderNodeScript' or n.bl_idname=='NodeUndefined' for n in src.nodes):raise ValueError(material.name+': OSL/missing nodes are not supported in Smooth mode; use Switch')
    nodes={}
    for n in src.nodes:
        if n.type in {'OUTPUT_MATERIAL','FRAME'}:continue
        d=tree.nodes.new(n.bl_idname);d.name=n.name;d.label=n.label;d.location=n.location;nodes[n]=d
        for prop in n.bl_rna.properties:
            key=prop.identifier
            if prop.is_readonly or key in {'rna_type','name','label','location','parent','select','inputs','outputs','internal_links','color_ramp','mapping'}:continue
            if prop.type=='COLLECTION':continue
            try:
                value=getattr(n,key)
                if getattr(prop,'is_array',False):value=tuple(value)
                setattr(d,key,value)
            except (AttributeError,TypeError,ValueError,RuntimeError):pass
        if hasattr(n,'color_ramp'):
            a,b=n.color_ramp,d.color_ramp
            b.interpolation=a.interpolation;b.color_mode=a.color_mode;b.hue_interpolation=a.hue_interpolation
            while len(b.elements)>2:b.elements.remove(b.elements[1])
            for j,el in enumerate(a.elements):
                de=b.elements[0] if j==0 else b.elements[-1] if j==len(a.elements)-1 else b.elements.new(el.position)
                de.position=el.position;de.color=el.color
        if hasattr(n,'mapping') and hasattr(n.mapping,'curves'):copy_curve(n.mapping,d.mapping)
        for a,b in list(zip(n.inputs,d.inputs))+list(zip(n.outputs,d.outputs)):
            if hasattr(a,'default_value'):
                try:b.default_value=a.default_value
                except (TypeError,ValueError,AttributeError):pass
    for link in src.links:
        a,b=link.from_node,link.to_node
        if a not in nodes:continue
        if b==active:
            socket=out.inputs.get(link.to_socket.name)
            if socket:tree.links.new(nodes[a].outputs[list(a.outputs).index(link.from_socket)],socket)
        elif b in nodes:
            tree.links.new(nodes[a].outputs[list(a.outputs).index(link.from_socket)],nodes[b].inputs[list(b.inputs).index(link.to_socket)])
    return tree

def mixed(owner,index,base,target,attribute):
    key=f'{index}:{base.name_full}'
    mat=next((m for m in bpy.data.materials if m.get('sf_mix_owner')==owner and m.get('sf_mix_key')==key),None)
    if mat is None:mat=bpy.data.materials.new('SF blend · '+base.name+' → '+target.name)
    mat['sf_mix_owner']=owner;mat['sf_mix_key']=key;mat.use_nodes=True
    tree=mat.node_tree;tree.nodes.clear()
    a=tree.nodes.new('ShaderNodeGroup');a.node_tree=shader_group(base,owner,key+':A')
    b=tree.nodes.new('ShaderNodeGroup');b.node_tree=shader_group(target,owner,key+':B')
    attr=tree.nodes.new('ShaderNodeAttribute');attr.attribute_name=attribute;attr.attribute_type='GEOMETRY'
    out=tree.nodes.new('ShaderNodeOutputMaterial')
    for label in ('Surface','Volume'):
        mix=tree.nodes.new('ShaderNodeMixShader');tree.links.new(attr.outputs['Fac'],mix.inputs[0]);tree.links.new(a.outputs[label],mix.inputs[1]);tree.links.new(b.outputs[label],mix.inputs[2]);tree.links.new(mix.outputs[0],out.inputs[label])
    mix=tree.nodes.new('ShaderNodeMix');mix.data_type='VECTOR';mix.clamp_factor=True
    tree.links.new(attr.outputs['Fac'],mix.inputs[0]);tree.links.new(a.outputs['Displacement'],mix.inputs[4]);tree.links.new(b.outputs['Displacement'],mix.inputs[5]);tree.links.new(mix.outputs[1],out.inputs['Displacement'])
    mat.diffuse_color=base.diffuse_color
    return mat

def gradient_ramp(mat):
    return next((n for n in mat.node_tree.nodes if n.bl_idname=='ShaderNodeValToRGB'),None) if mat and mat.node_tree else None

def gradient(owner,effect,attribute):
    """One editable material per layer: Field value -> colour ramp -> base colour."""
    mat=effect.gradient_material
    if mat is None or mat.get('sf_gradient_owner')!=owner:
        if True:
            mat=bpy.data.materials.new('SF gradient · '+owner.name);mat.use_nodes=True;tree=mat.node_tree;tree.nodes.clear()
            out=tree.nodes.new('ShaderNodeOutputMaterial');out.location=(600,0)
            bsdf=tree.nodes.new('ShaderNodeBsdfPrincipled');bsdf.location=(300,0)
            ramp=tree.nodes.new('ShaderNodeValToRGB');ramp.location=(0,0);ramp.label='Studio Fields gradient'
            ramp.color_ramp.elements[0].color=(0.098,0.878,0.353,1);ramp.color_ramp.elements[1].color=(0.945,0.918,0.839,1)
            attr=tree.nodes.new('ShaderNodeAttribute');attr.location=(-250,0);attr.attribute_type='GEOMETRY'
            tree.links.new(attr.outputs['Fac'],ramp.inputs[0]);tree.links.new(ramp.outputs[0],bsdf.inputs['Base Color']);tree.links.new(bsdf.outputs[0],out.inputs['Surface'])
        mat['sf_gradient_owner']=owner;effect.gradient_material=mat
    for n in mat.node_tree.nodes:
        if n.bl_idname=='ShaderNodeAttribute' and n.attribute_type=='GEOMETRY':n.attribute_name=attribute
    ramp=gradient_ramp(mat)
    if ramp:mat.diffuse_color=ramp.color_ramp.evaluate(0.5)
    return mat

def apply(g,owner,geometry,color_layers,available):
    """Attributes have already been captured per clone before any instance transforms."""
    if not color_layers:return geometry
    realize=g.node('GeometryNodeRealizeInstances','Material layers need per-clone geometry');g.feed(realize.inputs[0],geometry);geometry=realize.outputs[0]
    if None in available:
        default=fallback();sel=g.node('GeometryNodeMaterialSelection');sel.inputs['Material'].default_value=None
        fix=g.node('GeometryNodeSetMaterial','Neutral base for unassigned faces');g.feed(fix.inputs['Geometry'],geometry);g.feed(fix.inputs['Selection'],sel.outputs[0]);fix.inputs['Material'].default_value=default;geometry=fix.outputs[0]
        available=[default if m is None else m for m in available]
    # Preserve original slot identity across earlier Switch layers, even when
    # different source materials have already converged on the same target.
    original_id=-1
    for original_index,material in enumerate(available):
        sel=g.node('GeometryNodeMaterialSelection');sel.inputs['Material'].default_value=material
        pick=g.node('GeometryNodeSwitch',input_type='INT');g.feed(pick.inputs[0],sel.outputs[0]);g.feed(pick.inputs['False'],original_id);pick.inputs['True'].default_value=original_index;original_id=pick.outputs[0]
    saved=g.node('GeometryNodeStoreNamedAttribute',data_type='INT',domain='FACE');saved.inputs['Name'].default_value='_sf_original_material';g.feed(saved.inputs['Geometry'],geometry);g.feed(saved.inputs['Value'],original_id);geometry=saved.outputs[0]
    original_attr=g.node('GeometryNodeInputNamedAttribute',data_type='INT');original_attr.inputs['Name'].default_value='_sf_original_material'
    states=[(m,m) for m in available]
    for i,e,attribute in color_layers:
        e.material_warning=''
        if e.material_mode!='GRADIENT' and e.target_material is None:
            e.material_warning='Choose a To material, then Apply Changes.';continue
        value=g.node('GeometryNodeInputNamedAttribute',data_type='FLOAT');value.inputs['Name'].default_value=attribute
        for j,(original,current) in enumerate(list(states)):
            if e.from_material is not None and e.from_material!=original:continue
            select=g.node('GeometryNodeMaterialSelection');select.inputs['Material'].default_value=current
            same_original=g.math('LESS_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',original_attr.outputs['Attribute'],available.index(original))),.1)
            selection=g.math('MULTIPLY',select.outputs[0],same_original)
            result=e.target_material
            if e.material_mode=='GRADIENT':
                result=gradient(owner,e,attribute)
            elif e.material_mode=='SMOOTH':
                try:result=mixed(owner,i,current,e.target_material,attribute)
                except ValueError as exc:e.material_warning=str(exc);continue
            else:
                selection=g.math('MULTIPLY',selection,g.math('GREATER_THAN',value.outputs['Attribute'],g.scalar(owner,f'sf.effects[{i}].material_threshold')))
            setmat=g.node('GeometryNodeSetMaterial','Color / Material Offset')
            g.feed(setmat.inputs['Geometry'],geometry);g.feed(setmat.inputs['Selection'],selection);setmat.inputs['Material'].default_value=result;geometry=setmat.outputs[0]
            # Smooth assigns one wrapper; Switch can leave both materials on the mesh.
            if e.material_mode in {'SMOOTH','GRADIENT'}:states[j]=(original,result)
            elif (original,result) not in states:states.append((original,result))
    return geometry
