# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulations hub: one place listing every simulation an object can use, each driven by Fields.

Cloners: Clone Dynamics, Pop Growth (count or Field-grown), Simulation Amount (Fields choose what
simulates), Cloth / Soft Body on the clones, Forces.
Plain meshes: Cloth and Soft Body held by a Field (through a Weight Map), Particles, Dissolve.
"""
import bpy
from bpy.props import EnumProperty


def softbody(g,obj,geometry):
    """Real soft body for clones (shape matching). Each clone is a free body: gravity pulls it,
    it lands on the floor, squashes against the floor and its neighbours, and pulls back into its
    own shape. Its Fields hold parts in place (0) or let them simulate (1).
    Restarts cleanly if the vertex count changes."""
    from .particles import store, read, count
    from .dynamics import auto_radius
    P=lambda n:g.scalar(obj,'sf.'+n)
    s=obj.sf
    R=max(auto_radius(obj)*0.95*max(s.sb_inflate,0.2),1e-3)
    pos_in=lambda:g.node('GeometryNodeInputPosition').outputs[0]
    me=g.node('GeometryNodeSelfObject');info=g.node('GeometryNodeObjectInfo','Cloner placement',transform_space='ORIGINAL')
    g.feed(info.inputs['Object'],me.outputs[0]);L=info.outputs['Location']
    idx=g.node('GeometryNodeInputIndex').outputs[0]
    cid=read(g,'_sf_cid','INT')
    def group_mean(value):
        a=g.node('GeometryNodeAccumulateField','Per clone',data_type='FLOAT_VECTOR',domain='POINT')
        g.feed(a.inputs[0],value);g.feed(a.inputs[1],cid)
        n=g.node('GeometryNodeAccumulateField','Per clone count',data_type='FLOAT',domain='POINT')
        g.feed(n.inputs[0],1.0);g.feed(n.inputs[1],cid)
        return g.vector('SCALE',a.outputs['Total'],g.math('DIVIDE',1.0,g.math('MAXIMUM',n.outputs['Total'],1.0)))
    # ---- frame state
    sim_in=g.node('GeometryNodeSimulationInput','Soft body · previous frame');sim_out=g.node('GeometryNodeSimulationOutput','Soft body · next frame')
    sim_in.pair_with_output(sim_out)
    prev=sim_in.outputs['Geometry'];dt=sim_in.outputs['Delta Time']
    same=g.math('LESS_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',count(g,prev,'MESH'),count(g,geometry,'MESH'))),0.5)
    def from_prev(name):
        n=g.node('GeometryNodeSampleIndex','Previous '+name,data_type='FLOAT_VECTOR',domain='POINT')
        g.feed(n.inputs['Geometry'],prev);g.feed(n.inputs['Value'],read(g,name,'FLOAT_VECTOR'));g.feed(n.inputs['Index'],idx)
        return n.outputs[0]
    target=g.vector('ADD',pos_in(),L)
    geo=store(g,geometry,'_sb_t',target,'FLOAT_VECTOR')
    geo=store(g,geo,'sf_sbp',g.vector('ADD',g.vector('SCALE',from_prev('sf_sbp'),same),g.vector('SCALE',read(g,'_sb_t','FLOAT_VECTOR'),g.math('SUBTRACT',1.0,same))),'FLOAT_VECTOR')
    geo=store(g,geo,'sf_sbv',g.vector('SCALE',from_prev('sf_sbv'),same),'FLOAT_VECTOR')
    # rest shape of each clone, around its own centre (follows the cloner's animation)
    # Inflate scales each clone's rest shape: above 1 it puffs up, below 1 it deflates.
    geo=store(g,geo,'_sb_q',g.vector('SCALE',g.vector('SUBTRACT',read(g,'_sb_t','FLOAT_VECTOR'),group_mean(read(g,'_sb_t','FLOAT_VECTOR'))),P('sb_inflate')),'FLOAT_VECTOR')
    # ---- substeps
    rep_in=g.node('GeometryNodeRepeatInput','Soft body substeps');rep_out=g.node('GeometryNodeRepeatOutput');rep_in.pair_with_output(rep_out)
    g.feed(rep_in.inputs['Iterations'],P('sb_substeps'));g.feed(rep_in.inputs['Geometry'],geo)
    h=g.math('DIVIDE',dt,g.math('MAXIMUM',P('sb_substeps'),1.0));hh=g.math('MAXIMUM',h,1e-5)
    G=rep_in.outputs['Geometry']
    p=read(g,'sf_sbp','FLOAT_VECTOR');v=read(g,'sf_sbv','FLOAT_VECTOR');w=g.clamp(read(g,'_sf_softw'))
    drag=g.math('MAXIMUM',g.math('SUBTRACT',1.0,g.math('MULTIPLY',P('sb_drag'),h)),0.0)
    v1=g.vector('ADD',g.vector('SCALE',v,drag),g.vector('SCALE',(0.0,0.0,-9.81),g.math('MULTIPLY',g.math('MULTIPLY',P('sb_gravity'),h),g.math('SUBTRACT',1.0,g.clamp(g.math('MULTIPLY',g.math('SUBTRACT',0.5,w),2.0))))))
    G=store(g,G,'_sb_o',p,'FLOAT_VECTOR')
    G=store(g,G,'sf_sbp',g.vector('ADD',p,g.vector('SCALE',v1,h)),'FLOAT_VECTOR')
    def shape_step(G):
        # shape matching: pull every point toward (clone centre + its rest offset)
        p=read(g,'sf_sbp','FLOAT_VECTOR')
        c=group_mean(p);q=read(g,'_sb_q','FLOAT_VECTOR')
        # Keep volume: when a clone is squashed vertically it bulges out sideways, and the reverse.
        def zsq(vec):
            sp=g.node('ShaderNodeSeparateXYZ');g.feed(sp.inputs[0],vec);return g.math('MULTIPLY',sp.outputs[2],sp.outputs[2])
        def mean1(value):
            a=g.node('GeometryNodeAccumulateField','Per clone',data_type='FLOAT',domain='POINT');g.feed(a.inputs[0],value);g.feed(a.inputs[1],cid)
            n=g.node('GeometryNodeAccumulateField','Per clone count',data_type='FLOAT',domain='POINT');g.feed(n.inputs[0],1.0);g.feed(n.inputs[1],cid)
            return g.math('DIVIDE',a.outputs['Total'],g.math('MAXIMUM',n.outputs['Total'],1.0))
        sz=g.math('SQRT',g.math('DIVIDE',mean1(zsq(g.vector('SUBTRACT',p,c))),g.math('MAXIMUM',mean1(zsq(q)),1e-8)))
        sz=g.math('MINIMUM',g.math('MAXIMUM',sz,0.35),1.6)
        wide=g.math('DIVIDE',1.0,g.math('SQRT',sz))
        sq=g.node('ShaderNodeSeparateXYZ');g.feed(sq.inputs[0],q)
        qc=g.node('ShaderNodeCombineXYZ');g.feed(qc.inputs[0],g.math('MULTIPLY',sq.outputs[0],wide));g.feed(qc.inputs[1],g.math('MULTIPLY',sq.outputs[1],wide));g.feed(qc.inputs[2],sq.outputs[2])  # height still springs back; only the sides bulge
        goal=g.vector('ADD',c,qc.outputs[0])
        G=store(g,G,'sf_sbp',g.vector('ADD',p,g.vector('SCALE',g.vector('SUBTRACT',goal,p),P('sb_shape'))),'FLOAT_VECTOR')
        return G
    def collide_step(G):
        # clones squash against each other: points that enter a neighbour are pushed back onto its surface
        if s.sb_collide:
            p=read(g,'sf_sbp','FLOAT_VECTOR')
            G=store(g,G,'_sb_c',group_mean(p),'FLOAT_VECTOR')
            lead=g.node('GeometryNodeAccumulateField','First point of each clone',data_type='FLOAT',domain='POINT')
            g.feed(lead.inputs[0],1.0);g.feed(lead.inputs[1],cid)
            cloud=g.node('GeometryNodeDeleteGeometry','One point per clone',domain='POINT');g.feed(cloud.inputs['Geometry'],G)
            g.feed(cloud.inputs['Selection'],g.math('GREATER_THAN',lead.outputs['Leading'],1.5))
            C=cloud.outputs[0]
            ri=g.node('GeometryNodeRepeatInput','Every other clone');ro=g.node('GeometryNodeRepeatOutput');ri.pair_with_output(ro)
            ro.repeat_items.new('INT','J')
            g.feed(ri.inputs['Iterations'],count(g,C,'MESH'));g.feed(ri.inputs['Geometry'],G)
            J=ri.outputs['J']
            def at(value,kind='FLOAT_VECTOR'):
                n=g.node('GeometryNodeSampleIndex','Neighbour',data_type=kind,domain='POINT')
                g.feed(n.inputs['Geometry'],C);g.feed(n.inputs['Value'],value);g.feed(n.inputs['Index'],J);return n.outputs[0]
            cj=at(read(g,'_sb_c','FLOAT_VECTOR'));other=at(cid,'INT')
            p=read(g,'sf_sbp','FLOAT_VECTOR')
            d=g.vector('SUBTRACT',p,cj);dist=g.vector('LENGTH',d)
            inside=g.math('MULTIPLY',g.math('LESS_THAN',dist,R),g.math('GREATER_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',other,cid)),0.5))
            onto=g.vector('ADD',cj,g.vector('SCALE',g.vector('NORMALIZE',d),R))
            # meet halfway so both clones flatten against each other
            push=g.vector('SCALE',g.vector('SUBTRACT',onto,p),g.math('MULTIPLY',inside,0.5))
            # gentle per-pass push: deep overlaps (inflating, crowded starts) ease apart instead of exploding
            pl=g.vector('LENGTH',push)
            push=g.vector('SCALE',push,g.math('DIVIDE',g.math('MINIMUM',pl,R*0.08),g.math('MAXIMUM',pl,1e-6)))
            moved=g.vector('ADD',p,push)
            out=store(g,ri.outputs['Geometry'],'sf_sbp',moved,'FLOAT_VECTOR')
            g.feed(ro.inputs['Geometry'],out);g.feed(ro.inputs['J'],g.math('ADD',J,1.0))
            G=ro.outputs['Geometry']
        return G
    def floor_step(G):
        if not s.sb_use_floor:return G
        p=read(g,'sf_sbp','FLOAT_VECTOR')
        sep=g.node('ShaderNodeSeparateXYZ');g.feed(sep.inputs[0],p)
        comb=g.node('ShaderNodeCombineXYZ');g.feed(comb.inputs[0],sep.outputs[0]);g.feed(comb.inputs[1],sep.outputs[1]);g.feed(comb.inputs[2],g.math('MAXIMUM',sep.outputs[2],P('sb_floor')))
        return store(g,G,'sf_sbp',comb.outputs[0],'FLOAT_VECTOR')
    # Constraints in order, twice: floor and neighbours push, then the shape spreads that push
    # through the whole body (so it sits ON the floor instead of melting into it).
    G=floor_step(G)
    if s.sb_collide:G=collide_step(G)
    G=shape_step(G);G=floor_step(G)
    G=shape_step(G);G=floor_step(G)
    p=read(g,'sf_sbp','FLOAT_VECTOR')
    if s.sb_use_floor:
        sz_=g.node('ShaderNodeSeparateXYZ');g.feed(sz_.inputs[0],p)
        on_floor=g.math('LESS_THAN',sz_.outputs[2],g.math('ADD',P('sb_floor'),1e-3))
    else:on_floor=0.0
    # held parts follow the clones exactly
    # Half inside the Field or more = fully soft; only the outer edge blends toward held.
    hold=g.clamp(g.math('MULTIPLY',g.math('SUBTRACT',0.5,w),2.0))
    p=g.vector('ADD',p,g.vector('SCALE',g.vector('SUBTRACT',read(g,'_sb_t','FLOAT_VECTOR'),p),hold))
    G=store(g,G,'sf_sbp',p,'FLOAT_VECTOR')
    newv=g.vector('SCALE',g.vector('SUBTRACT',read(g,'sf_sbp','FLOAT_VECTOR'),read(g,'_sb_o','FLOAT_VECTOR')),g.math('DIVIDE',1.0,hh))
    fr=g.math('SUBTRACT',1.0,g.math('MULTIPLY',on_floor,P('sb_friction')))
    sv=g.node('ShaderNodeSeparateXYZ');g.feed(sv.inputs[0],newv)
    cv=g.node('ShaderNodeCombineXYZ');g.feed(cv.inputs[0],g.math('MULTIPLY',sv.outputs[0],fr));g.feed(cv.inputs[1],g.math('MULTIPLY',sv.outputs[1],fr));g.feed(cv.inputs[2],sv.outputs[2])
    vv=cv.outputs[0];vl=g.vector('LENGTH',vv)
    vv=g.vector('SCALE',vv,g.math('DIVIDE',g.math('MINIMUM',vl,R*25.0),g.math('MAXIMUM',vl,1e-6)))  # speed limit
    G=store(g,G,'sf_sbv',vv,'FLOAT_VECTOR')
    g.feed(rep_out.inputs['Geometry'],G)
    g.feed(sim_out.inputs['Geometry'],rep_out.outputs['Geometry'])
    sp=g.node('GeometryNodeSetPosition','Soft body result');g.feed(sp.inputs['Geometry'],sim_out.outputs['Geometry'])
    g.feed(sp.inputs['Position'],g.vector('SUBTRACT',read(g,'sf_sbp','FLOAT_VECTOR'),L))
    return sp.outputs[0]


MESH_MOD='Studio Fields · Physics'


def mesh_sim_mod(obj):
    return next((m for m in obj.modifiers if m.type=='NODES' and m.node_group and m.node_group.get('sf_physics_owner')==obj),None)


def build_mesh_sim(obj):
    """Soft Body / Cloth on a plain mesh (for example a cloner's source): the same solver and
    the same Field stack as on clones, as one modifier on the object."""
    from .engine import Graph, new_tree, blend_stack
    from .particles import store
    s=obj.sf;kind=s.sim_native
    mod=mesh_sim_mod(obj)
    if kind=='NONE':
        if mod:obj.modifiers.remove(mod)
        for m in [m for m in obj.modifiers if m.type=='CLOTH' and m.name.startswith('Studio Fields')]:obj.modifiers.remove(m)
        return
    if mod is None:mod=obj.modifiers.new(MESH_MOD,'NODES')
    tree=mod.node_group
    if tree is None or tree.get('sf_physics_owner')!=obj:
        tree=new_tree('SF Physics · '+obj.name)
        tree.interface.new_socket(name='Geometry',in_out='INPUT',socket_type='NodeSocketGeometry')
        tree.is_modifier=True;mod.node_group=tree
    tree['sf_physics_owner']=obj
    if tree.animation_data:tree.animation_data_clear()
    tree.nodes.clear();g=Graph(tree)
    inp=g.node('NodeGroupInput');out=g.node('NodeGroupOutput')
    i=_sim_layer(obj,kind)
    e=obj.sf.effects[i] if i is not None else None
    live=e is not None and e.enabled and any(l.kind=='FIELD' and l.field and l.enabled for l in e.fields)
    w=blend_stack(g,obj,i,g.node('GeometryNodeInputPosition').outputs[0]) if live else 1.0
    geo=store(g,inp.outputs[0],'_sf_softw' if kind=='SOFT_BODY' else '_sf_clothw',w)
    geo=store(g,geo,'_sf_cid',0,'INT')
    if kind=='SOFT_BODY':
        geo=softbody(g,obj,geo)
    else:
        if 'sf_pin' not in obj.vertex_groups:obj.vertex_groups.new(name='sf_pin')
        from .particles import read
        geo=store(g,geo,'sf_pin',g.math('SUBTRACT',1.0,g.clamp(read(g,'_sf_clothw'))))
        cloth=next((m for m in obj.modifiers if m.type=='CLOTH'),None) or obj.modifiers.new('Studio Fields · Cloth','CLOTH')
        cloth.settings.vertex_group_mass='sf_pin';cloth.settings.pin_stiffness=max(cloth.settings.pin_stiffness,1.0)
        cloth.show_viewport=cloth.show_render=not s.sim_mute
    g.feed(out.inputs[0],geo)
    mods=list(obj.modifiers)
    cloth=next((m for m in mods if m.type=='CLOTH'),None)
    if cloth and mods.index(mod)>mods.index(cloth):
        with bpy.context.temp_override(object=obj,active_object=obj):bpy.ops.object.modifier_move_to_index(modifier=mod.name,index=mods.index(cloth))
    mod.show_viewport=mod.show_render=not s.sim_mute
    s.needs_rebuild=False
    obj.update_tag()


def _sub(layout,key,label,icon,closed=True,toggle=None):
    header,body=layout.panel('studio_fields_sim_'+key,default_closed=closed)
    if toggle:header.prop(toggle[0],toggle[1],text='')
    header.label(text=label,icon=icon)
    return body


def _layer(obj,kind):
    return next((i for i,e in enumerate(obj.sf.effects) if e.layer_type==kind),None)


def _layer_row(layout,obj,kind,label,add_text):
    i=_layer(obj,kind)
    row=layout.row(align=True)
    if i is None:
        row.operator('studio_fields.sim_layer',text=add_text,icon='ADD').kind=kind
    else:
        e=obj.sf.effects[i]
        n=sum(1 for l in e.fields if l.kind=='FIELD' and l.field)
        row.operator('studio_fields.sim_layer',text=f'{label}: {n} Field{"s" if n!=1 else ""} · Edit',icon='MOD_VERTEX_WEIGHT').kind=kind


def _sim_layer(obj,sim):
    return next((i for i,e in enumerate(obj.sf.effects) if e.layer_type=='SIM' and e.sim_kind==sim),None)


SIM_NAMES={'DYNAMICS':'Clone Dynamics','SOFT_BODY':'Soft Body','CLOTH':'Cloth'}


def draw_fields(layout,obj,caption,sim='DYNAMICS'):
    """Fields driving the simulation, right where you use it. Stored in a Simulation Amount layer.
    One set of buttons only: before there is a layer, Add Field makes it; after, the full Field
    stack (Add Field, Use Existing, Adjustments, blend modes) is shown inline."""
    import bpy
    from . import ui
    from .engine import gone
    box=layout.box();box.label(text='Driven by Fields: '+caption,icon='MOD_VERTEX_WEIGHT')
    i=_sim_layer(obj,sim)
    if i is None:
        row=box.row(align=True)
        row.operator_menu_enum('studio_fields.sim_add_field_'+sim.lower(),'shape',text='Add Field',icon='ADD')
        row.operator_menu_enum('studio_fields.sim_link_field_'+sim.lower(),'name',text='Use Existing',icon='LINKED')
        return
    e=obj.sf.effects[i]
    if obj.sf.active_effect==i:
        box.prop(e,'sample_current',text='Sample current positions')
        ui.draw_fields(box,bpy.context)
        return
    live=[l for l in e.fields if l.kind=='FIELD' and not gone(l.field,obj)]
    for l in live:
        row=box.row(align=True);row.active=l.enabled
        row.label(text=l.field.name,icon='MESH_UVSPHERE')
    op=box.operator('studio_fields.sim_layer',text='Edit Fields · Blend Modes',icon='PREFERENCES');op.sim=sim


def _stack(box,obj,i,button):
    """The layer's full Field stack inline, once it is the active layer; otherwise a button that opens it."""
    import bpy
    from . import ui
    if obj.sf.active_effect!=i:
        button(box);return
    e=obj.sf.effects[i]
    inner=box.box();inner.label(text='Blend Modes · Adjustments',icon='PREFERENCES')
    inner.prop(e,'sample_current',text='Sample current positions')
    if not e.sample_current:ui.note(inner,'Off: the Fields are read on the rest layout, so the mask stays on each clone as the effectors move it.')
    ui.draw_fields(inner,bpy.context)


def _ensure_sim_layer(obj,sim='DYNAMICS'):
    i=_sim_layer(obj,sim)
    if i is None:
        e=obj.sf.effects.add();e.layer_type='SIM';e.sim_kind=sim;e.name=SIM_NAMES[sim];e.translation=(0,0,0);i=len(obj.sf.effects)-1
    return obj.sf.effects[i]


_FIELD_ITEMS=[]


def _fields_items(self,context):
    # Blender keeps only pointers to these strings: the list must outlive the call, or the
    # menu can read freed memory (a known crash pattern for dynamic enums).
    out=[(o.name,o.name,'') for o in context.scene.objects if o.sf.kind=='FIELD'] if context and context.scene else []
    _FIELD_ITEMS[:]=out or [('','No Fields in the file','')]
    return _FIELD_ITEMS


class SF_OT_sim_add_field(bpy.types.Operator):
    sim='DYNAMICS'
    bl_idname='studio_fields.sim_add_field';bl_label='Add Field to Simulation'
    bl_description='Create a Field that controls where this simulation happens'
    bl_options={'REGISTER','UNDO'}
    shape:EnumProperty(items=[('SPHERE','Sphere',''),('BOX','Box',''),('LINEAR','Linear',''),('PLANE','Plane',''),('NOISE','Noise',''),('RANDOM','Random','')])
    def execute(self,context):
        from . import engine
        obj=_cloner(context)
        if not obj:return {'CANCELLED'}
        e=_ensure_sim_layer(obj,self.sim)
        f=engine.make_field(context,self.shape,location=obj.matrix_world.translation.copy());f.scale=(2.0,)*3
        engine.build_field(f)
        l=e.fields.add();l.field=f;e.active_field=len(e.fields)-1
        obj.sf.active_effect=_sim_layer(obj,self.sim)
        _rb(obj);engine.activate(context,f)
        return {'FINISHED'}


class SF_OT_sim_link_field(bpy.types.Operator):
    sim='DYNAMICS'
    bl_idname='studio_fields.sim_link_field';bl_label='Use Existing Field'
    bl_options={'REGISTER','UNDO'}
    name:EnumProperty(items=_fields_items)
    def execute(self,context):
        from . import engine
        obj=_cloner(context);f=bpy.data.objects.get(self.name)
        if not obj or not f:return {'CANCELLED'}
        i=_sim_layer(obj,self.sim)
        problem=engine.link_problem(obj.sf.effects[i],f) if i is not None else engine.link_problem(type('S',(),{'id_data':obj,'fields':[]})(),f)
        if problem:
            self.report({'WARNING'},problem);return {'CANCELLED'}
        e=_ensure_sim_layer(obj,self.sim);l=e.fields.add();l.field=f;e.active_field=len(e.fields)-1
        obj.sf.active_effect=_sim_layer(obj,self.sim)
        _rb(obj);return {'FINISHED'}


class SF_OT_sim_unlink_field(bpy.types.Operator):
    bl_idname='studio_fields.sim_unlink_field';bl_label='Stop Using This Field'
    bl_description='Remove the Field from this simulation (the Field object stays)'
    bl_options={'REGISTER','UNDO'}
    index:bpy.props.IntProperty()
    sim:EnumProperty(items=[('DYNAMICS','Clone Dynamics',''),('SOFT_BODY','Soft Body',''),('CLOTH','Cloth','')])
    def execute(self,context):
        from . import engine
        obj=_cloner(context);i=_sim_layer(obj,self.sim) if obj else None
        if i is None:return {'CANCELLED'}
        e=obj.sf.effects[i]
        if 0<=self.index<len(e.fields):
            from . import layers
            try:layers.remap_fields(e,layers.remove_mapping(len(e.fields),self.index))
            except ValueError as exc:
                self.report({'ERROR'},str(exc));return {'CANCELLED'}
            e.fields.remove(self.index)
        e.active_field=max(0,min(e.active_field,len(e.fields)-1))
        _rb(obj);return {'FINISHED'}


SIMS=(('DYNAMICS','Dynamics','MOD_PHYSICS'),('SOFT_BODY','Soft Body','MOD_SOFT'),('CLOTH','Cloth','MOD_CLOTH'),('POP','Pop Growth','KEYFRAME_HLT'),('FORCES','Forces','FORCE_WIND'))


def is_on(obj,key):
    s=obj.sf
    return {'DYNAMICS':s.dyn_enabled,'SOFT_BODY':s.sim_native=='SOFT_BODY','CLOTH':s.sim_native=='CLOTH'}.get(key,False)


def _picked(obj):
    return [k for k in (obj.sf.sim_tabs or '').split(',') if k]


def tabs(obj):
    """Simulations shown as tabs: the ones picked from the Physics bar, plus any that are on."""
    picked=set(_picked(obj))|{k for k,_,_ in SIMS if is_on(obj,k)}
    return [(k,l,i) for k,l,i in SIMS if k in picked]


def add_tab(obj,key):
    p=_picked(obj)
    if key not in p:p.append(key);obj.sf.sim_tabs=','.join(p)


def remove_tab(obj,key):
    obj.sf.sim_tabs=','.join(k for k in _picked(obj) if k!=key)
    if obj.sf.ui_cloner_tab=='DYNAMICS' and obj.sf.ui_sim==key:obj.sf.ui_cloner_tab='LAYOUT'


def from_shelf(context,kind):
    """Physics bar: add a simulation to the selected cloner (or mesh) and open its tab."""
    from .ui import editor_object
    from . import engine
    key={'DYNAMICS':'DYNAMICS','SOFTBODY':'SOFT_BODY','CLOTH':'CLOTH','POP':'POP'}[kind]
    obj=editor_object(context)
    if obj is None or obj.sf.kind!='CLONER':
        o=context.object
        if key in {'SOFT_BODY','CLOTH'} and o is not None and o.type=='MESH' and o.sf.kind=='NONE':
            with context.temp_override(object=o,active_object=o):bpy.ops.studio_fields.sim_native(mode=key)
            return None
        return 'Select a cloner first'+(' (or a mesh for Soft Body / Cloth).' if key in {'SOFT_BODY','CLOTH'} else '.')
    s=obj.sf
    if key=='DYNAMICS' and not s.dyn_enabled:s.dyn_enabled=True;engine.build_cloner(obj)
    elif key in {'SOFT_BODY','CLOTH'} and s.sim_native!=key:
        with context.temp_override(object=obj,active_object=obj):bpy.ops.studio_fields.sim_native(mode=key)
    add_tab(obj,key);s.ui_sim=key;s.ui_cloner_tab='DYNAMICS'
    for a in context.screen.areas if context.screen else []:a.tag_redraw()
    return None


class SF_OT_sim_close(bpy.types.Operator):
    bl_idname='studio_fields.sim_close';bl_label='Remove Tab'
    bl_description='Remove this simulation\'s tab (turns the simulation off)'
    bl_options={'REGISTER','UNDO'}
    sim:EnumProperty(items=[(k,l,'') for k,l,_ in SIMS])
    def execute(self,context):
        from . import engine
        obj=_cloner(context)
        if not obj:return {'CANCELLED'}
        s=obj.sf
        if obj.sf.kind!='CLONER':
            s.sim_native='NONE';build_mesh_sim(obj);return {'FINISHED'}
        if self.sim=='DYNAMICS' and s.dyn_enabled:s.dyn_enabled=False;engine.build_cloner(obj)
        elif self.sim==s.sim_native:
            with context.temp_override(object=obj,active_object=obj):bpy.ops.studio_fields.sim_native(mode='NONE')
        remove_tab(obj,self.sim);return {'FINISHED'}


class SF_OT_sim_open(bpy.types.Operator):
    bl_idname='studio_fields.sim_open';bl_label='Simulation'
    bl_description='Show this simulation\'s settings'
    sim:EnumProperty(items=[(k,l,'') for k,l,_ in SIMS])
    def execute(self,context):
        obj=_cloner(context)
        if not obj:return {'CANCELLED'}
        focus_sim(obj,self.sim)
        return {'FINISHED'}


def focus_sim(obj,sim):
    """Open a simulation's tab with its own Field stack active, so Blend Modes · Adjustments show right away."""
    s=obj.sf;s.ui_sim=sim;s.ui_cloner_tab='DYNAMICS'
    i=_layer(obj,'GROW') if sim=='POP' else _sim_layer(obj,sim) if sim in SIM_NAMES else None
    if i is not None:s.active_effect=i


def draw_cloner(layout,context,obj,force_key=None):
    from .ui import note
    from . import dynamics, panel
    s=obj.sf
    key=force_key or s.ui_sim
    label,ic=next(((l,i) for k,l,i in SIMS if k==key),('Dynamics','MOD_PHYSICS'))
    head=layout.row();head.label(text=label,icon=ic);head.operator('studio_fields.sim_close',text='',icon='X',emboss=False).sim=key
    body=layout.column()
    if key=='DYNAMICS':
        if not s.dyn_enabled:
            row=body.row(align=True);row.scale_y=1.2;row.prop(s,'dyn_enabled',text='Turn On Dynamics',toggle=True,icon='MOD_PHYSICS')
            note(body,'Clones spring to their spots, collide, tumble and pop in when the count grows.');return
        draw_fields(body,obj,'Simulates where the Field is (empty = everywhere)','DYNAMICS')
        dynamics.draw_settings(body,obj)
    elif key=='POP':
        note(body,'New clones pop in and shove their neighbours. Grow them by count, or let a Field sweep through and grow them. Works best with Dynamics on.')
        row=body.row(align=True);row.scale_y=1.2
        row.operator('studio_fields.dyn_pop_preset',text='By Count',icon='KEYFRAME_HLT')
        row.operator('studio_fields.sim_grow_field',text='By Field',icon='FORCE_FORCE')
        _layer_row(body,obj,'GROW','Grow In','Add Grow In Layer (empty)')
        gi=_layer(obj,'GROW')
        if gi is not None and s.active_effect==gi:_stack(body,obj,gi,lambda b:None)
        if s.dyn_enabled:
            c=body.column(align=True);c.prop(s,'dyn_pop',text='Grow Time (s)');c.prop(s,'dyn_burst',slider=True);c.prop(s,'dyn_overshoot',slider=True)
        return
    elif key=='FORCES':
        body.prop(s,'dyn_forces',text='Dynamics reacts to Force Fields')
        row=body.row(align=True)
        for k,text,i in (('PUSH','Push','FORCE_FORCE'),('VORTEX','Vortex','FORCE_VORTEX')):
            row.operator('studio_fields.add_force',text=text,icon=i).force=k
        row=body.row(align=True)
        for k,text,i in (('WIND','Wind','FORCE_WIND'),('TURBULENCE','Turbulence','FORCE_TURBULENCE')):
            op=row.operator('studio_fields.add_force',text=text,icon=i);op.force=k;op.native=True
        note(body,'Push and Vortex move clones with Dynamics on. Wind and Turbulence also push Cloth.')
        return
    else:
        on=s.sim_native==key
        if not on:
            row=body.row(align=True);row.scale_y=1.2
            row.operator('studio_fields.sim_native',text='Turn On '+label,icon=ic).mode=key
            note(body,{'CLOTH':'The clones hang and drape like fabric. Fields pick which parts are free; the rest stay pinned to the clones.',
                       'SOFT_BODY':'The clones fall, land, squash and bulge like jelly or rubber, and squash against each other. Fields pick which clones are soft; the rest stay put.'}[key])
            return
        if key=='CLOTH':
            mod=next((m for m in obj.modifiers if m.type=='CLOTH'),None)
            if mod:
                st=mod.settings;c=body.column(align=True)
                c.prop(st,'quality',text='Quality');c.prop(st,'mass',text='Weight');c.prop(st,'tension_stiffness',text='Stiffness');c.prop(st,'pin_stiffness',text='Pin Strength')
                c=body.column(align=True);c.prop(st,'bending_stiffness',text='Bendiness');c.prop(st,'air_damping',text='Air Damping');c.prop(st.effector_weights,'gravity',text='Gravity',slider=True)
                c=body.column(align=True);r=c.row(align=True);r.prop(mod.point_cache,'frame_start',text='Start');r.prop(mod.point_cache,'frame_end',text='End')
                r=body.row(align=True);r.operator('studio_fields.paper_finish',text='Add Thickness & Smoothing',icon='MOD_SOLIDIFY')
                note(body,'Pin the sheet centres and free the edges: add a Sphere Field below, then an Invert adjustment (Blend Modes · Adjustments). The Fields are read per vertex.')
        else:
            c=body.column(align=True);c.prop(s,'sb_shape',text='Firmness (low = squishy)',slider=True);c.prop(s,'sb_inflate',text='Inflate',slider=True)
            c=body.column(align=True);c.prop(s,'sb_gravity',text='Gravity');c.prop(s,'sb_drag',text='Air Drag')
            c=body.column(align=True);c.prop(s,'sb_use_floor',text='Floor');r=c.row(align=True);r.active=s.sb_use_floor;r.prop(s,'sb_floor',text='Height');r.operator('studio_fields.sb_floor_here',text='',icon='TRIA_DOWN_BAR')
            c.prop(s,'sb_friction',text='Floor Friction',slider=True);c.prop(s,'sb_collide',text='Clones Squash Against Each Other');c.prop(s,'sb_substeps',text='Accuracy')
        draw_fields(body,obj,'Soft where the Field is (empty = everywhere)' if key=='SOFT_BODY' else 'Free where the Field is (empty = everywhere)',key)
        note(body,'Keep the clone count fixed while it runs.')
    row=layout.row(align=True);row.operator('studio_fields.emitter_bake',text='Bake',icon='FILE_CACHE');row.operator('studio_fields.emitter_bake',text='Free',icon='TRASH').free=True
    panel.sim_footer(layout)


def draw_mesh(layout,target):
    """Simulate section on the start screen for a plain mesh."""
    from .ui import section, note
    if target.sf.sim_native!='NONE':
        box=section(layout,'mesh_sim','Simulation on '+target.name)
        if box:draw_cloner(box,bpy.context,target,target.sf.sim_native)
        return
    box=section(layout,'create_sim','Simulate '+target.name)
    if not box:return
    grid=box.grid_flow(row_major=True,columns=2,even_columns=True,align=True)
    grid.operator('studio_fields.sim_native',text='Cloth',icon='MOD_CLOTH').mode='CLOTH'
    grid.operator('studio_fields.sim_native',text='Soft Body',icon='MOD_SOFT').mode='SOFT_BODY'
    grid.operator('studio_fields.add_emitter',text='Particles',icon='PARTICLES').preset='NONE'
    grid.operator('studio_fields.add_dissolve',text='Dissolve',icon='MOD_PARTICLE_INSTANCE')
    note(box,'Add Fields inside the simulation to choose which parts move.')


def _cloner(context):
    """The cloner being edited, or a plain mesh that carries a simulation."""
    from .ui import editor_object
    f=focus(context)
    if f is not None:return f
    obj=editor_object(context)
    if obj and obj.sf.kind=='CLONER':return obj
    o=context.object
    return o if o is not None and o.type=='MESH' and o.sf.kind=='NONE' else None


def focus(context):
    """A hidden object picked in the Stack (for example the source of a cloner), while the
    selection hasn't changed since."""
    wm=context.window_manager
    name=wm.get('sf_focus') or ''
    if not name:return None
    sel=context.object.name if context.object else ''
    if sel!=(wm.get('sf_focus_sel') or ''):return None
    o=bpy.data.objects.get(name)
    return o if o is not None and o.type=='MESH' and o.sf.kind=='NONE' else None


def _rb(obj):
    from . import engine
    if obj.sf.kind=='CLONER':engine.build_cloner(obj)
    else:build_mesh_sim(obj)


class SF_OT_sim_layer(bpy.types.Operator):
    bl_idname='studio_fields.sim_layer';bl_label='Simulation Field Layer'
    bl_description='Open (or add) the layer whose Fields control this simulation'
    bl_options={'REGISTER','UNDO'}
    kind:EnumProperty(items=[('SIM','Simulation',''),('GROW','Grow In','')])
    sim:EnumProperty(items=[('DYNAMICS','Clone Dynamics',''),('SOFT_BODY','Soft Body',''),('CLOTH','Cloth','')])
    def execute(self,context):
        from . import engine
        obj=_cloner(context)
        if not obj:return {'CANCELLED'}
        if self.kind=='SIM':
            i=_sim_layer(obj,self.sim)
            if i is None:_ensure_sim_layer(obj,self.sim);i=_sim_layer(obj,self.sim);engine.build_cloner(obj)
        else:
            i=_layer(obj,self.kind)
            if i is None:
                e=obj.sf.effects.add();e.layer_type=self.kind;e.translation=(0,0,0);e.name='Grow In'
                i=len(obj.sf.effects)-1;engine.build_cloner(obj)
        # Stay on this simulation's tab: its Field stack (blend modes, adjustments) opens right there.
        obj.sf.active_effect=i;obj.sf.ui_cloner_tab='DYNAMICS'
        obj.sf.ui_sim='POP' if self.kind=='GROW' else self.sim
        return {'FINISHED'}


class SF_OT_sim_grow_field(bpy.types.Operator):
    bl_idname='studio_fields.sim_grow_field';bl_label='Grow by Field'
    bl_description='Clones pop in where a Sphere Field reaches them. The Field is keyframed to sweep over the cloner; move or retime it'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        from . import engine
        obj=_cloner(context)
        if not obj:return {'CANCELLED'}
        s=obj.sf
        i=_layer(obj,'GROW')
        if i is None:
            e=s.effects.add();e.layer_type='GROW';e.name='Grow In';e.translation=(0,0,0);i=len(s.effects)-1
        e=s.effects[i]
        dims=[c*st*s.spacing for c,st in zip((s.count_x,s.count_y,s.count_z),s.grid_step)] if s.clone_mode in {'GRID','HONEYCOMB'} else [s.radial_radius*2]*3
        reach=max(1.0,max(dims))*1.8
        f0=context.scene.frame_current
        field=engine.make_field(context,'SPHERE',location=obj.matrix_world.translation.copy())
        field.name='SF Grow Field'
        field.scale=(0.05,)*3;field.keyframe_insert('scale',frame=f0)
        field.scale=(reach,)*3;field.keyframe_insert('scale',frame=f0+60)
        link=e.fields.add();link.field=field;e.active_field=len(e.fields)-1
        s.dyn_enabled=True;s.active_effect=i
        if context.scene.frame_end<f0+100:context.scene.frame_end=f0+100
        engine.build_field(field);engine.build_cloner(obj);context.scene.frame_set(f0)
        engine.activate(context,obj)
        self.report({'INFO'},'Clones grow as the Sphere Field expands. Move it, retime it or swap it for any Field')
        return {'FINISHED'}


class SF_OT_sim_native(bpy.types.Operator):
    bl_idname='studio_fields.sim_native';bl_label='Cloth / Soft Body on Clones'
    bl_description='Run Blender Cloth or Soft Body on the clones. Simulation Amount Fields choose what moves; the rest stays pinned'
    bl_options={'REGISTER','UNDO'}
    mode:EnumProperty(items=[('NONE','Off',''),('CLOTH','Cloth',''),('SOFT_BODY','Soft Body','')])
    def execute(self,context):
        from . import engine
        obj=_cloner(context)
        if not obj or obj.type!='MESH':return {'CANCELLED'}
        if obj.sf.kind!='CLONER':
            if self.mode=='SOFT_BODY' and obj.sf.sim_native!='SOFT_BODY':
                obj.sf.sim_native='NONE';build_mesh_sim(obj)
                try:place_floor(context,obj)
                except (AttributeError,RuntimeError):pass
            obj.sf.sim_native=self.mode;obj.sf.sim_mute=False;build_mesh_sim(obj)
            return {'FINISHED'}
        if self.mode=='SOFT_BODY' and obj.sf.sim_native!='SOFT_BODY':
            try:place_floor(context,obj)
            except Exception as exc:print('Studio Fields floor:',exc)
        # Only Studio Fields' own simulation modifiers: never delete or take over one the user added.
        ours=lambda m:m.type in {'CLOTH','SOFT_BODY'} and m.name.startswith('Studio Fields')
        theirs=next((m for m in obj.modifiers if m.type in {'CLOTH','SOFT_BODY'} and not ours(m)),None)
        if theirs is not None and self.mode!='NONE':
            # Blender allows one Cloth/Soft Body per object; never take over or delete the user's.
            self.report({'WARNING'},f'{obj.name} already has its own {theirs.type.title().replace("_"," ")} modifier "{theirs.name}". Remove it first to use Studio Fields {self.mode.title().replace("_"," ")}')
            return {'CANCELLED'}
        for m in [m for m in obj.modifiers if ours(m)]:
            if m.type!=self.mode or self.mode=='SOFT_BODY':obj.modifiers.remove(m)
        was_cloth=obj.sf.sim_native=='CLOTH'
        obj.sf.sim_native=self.mode
        if self.mode!='NONE':
            if obj.data.users>1:obj.data=obj.data.copy()
            if 'sf_pin' not in obj.vertex_groups:obj.vertex_groups.new(name='sf_pin')
            if self.mode=='CLOTH':engine.ensure_pin_carrier(obj)
        if was_cloth and self.mode!='CLOTH':engine.remove_pin_carrier(obj)
        if self.mode=='CLOTH':
            sim=next((m for m in obj.modifiers if ours(m) and m.type=='CLOTH'),None) or obj.modifiers.new('Studio Fields · Cloth','CLOTH')
            sim.settings.vertex_group_mass='sf_pin';sim.settings.pin_stiffness=max(sim.settings.pin_stiffness,1.0)
            # Must run after the cloner modifier, or it simulates an empty mesh.
            mods=list(obj.modifiers)
            if mods.index(sim)!=len(mods)-1:obj.modifiers.move(mods.index(sim),len(mods)-1)
            try:sim.point_cache.frame_start=context.scene.frame_start;sim.point_cache.frame_end=context.scene.frame_end
            except (AttributeError,RuntimeError):pass
        engine.build_cloner(obj)
        return {'FINISHED'}


class SF_OT_paper_finish(bpy.types.Operator):
    bl_idname='studio_fields.paper_finish';bl_label='Add Thickness & Smoothing'
    bl_description='After the cloth: Solidify for paper thickness, then Subdivision Surface to smooth it (like Cloth Surface + Subdivision Surface in Cinema 4D)'
    bl_options={'REGISTER','UNDO'}
    object_name:bpy.props.StringProperty(name='Object',description='Empty: the active cloner or mesh',options={'SKIP_SAVE'})
    thickness:bpy.props.FloatProperty(name='Thickness',default=0.005,min=0.0,subtype='DISTANCE')
    levels:bpy.props.IntProperty(name='Subdivisions',default=1,min=0,max=4)
    def execute(self,context):
        obj=bpy.data.objects.get(self.object_name) if self.object_name else context.object
        if obj is None or obj.type!='MESH':return {'CANCELLED'}
        sol=obj.modifiers.get('Studio Fields · Thickness') or obj.modifiers.new('Studio Fields · Thickness','SOLIDIFY')
        sol.thickness=self.thickness;sol.offset=0.0;sol.use_even_offset=True
        sub=obj.modifiers.get('Studio Fields · Smooth') or obj.modifiers.new('Studio Fields · Smooth','SUBSURF')
        sub.levels=self.levels;sub.render_levels=self.levels
        # Both must come after the cloth (and the cloner), in this order.
        for m in (sol,sub):obj.modifiers.move(list(obj.modifiers).index(m),len(obj.modifiers)-1)
        return {'FINISHED'}


class SF_OT_add_simulation(bpy.types.Operator):
    bl_idname='studio_fields.add_simulation';bl_label='Add Simulation'
    bl_description='Add Cloth or Soft Body to the selected mesh, controlled by a Field through a Weight Map'
    bl_options={'REGISTER','UNDO'}
    kind:EnumProperty(items=[('CLOTH','Cloth','Hangs from where the Field is'),('SOFT_BODY','Soft Body','Held in shape where the Field is, jiggles elsewhere')])
    @classmethod
    def poll(cls,context):
        o=context.object
        return o is not None and o.type=='MESH' and o.sf.kind=='NONE'
    def execute(self,context):
        from . import weightmap, engine
        target=context.object
        ctrl=weightmap.make(context,[target])
        lo=[target.matrix_world@__import__('mathutils').Vector(c) for c in target.bound_box]
        size=max(target.dimensions) or 1.0
        x=sum(v.x for v in lo)/8;y=sum(v.y for v in lo)/8
        z=max(v.z for v in lo) if self.kind=='CLOTH' else min(v.z for v in lo)
        field=engine.make_field(context,'SPHERE',location=(x,y,z));field.scale=(size*0.35,)*3
        field.name='SF Pin Field' if self.kind=='CLOTH' else 'SF Hold Field'
        e=ctrl.sf.effects[0];link=e.fields.add();link.field=field
        engine.build_field(field);weightmap.rebuild(ctrl)
        weightmap.drive(context,ctrl,'PIN' if self.kind=='CLOTH' else 'GOAL')
        ctrl.sf.ui_deformer_tab='DYNAMICS'
        engine.activate(context,ctrl)
        self.report({'INFO'},('Cloth hangs from the Field' if self.kind=='CLOTH' else 'Soft Body is held where the Field is')+'. Press play; move or animate the Field to change it')
        return {'FINISHED'}


class SF_OT_sb_floor_here(bpy.types.Operator):
    bl_idname='studio_fields.sb_floor_here';bl_label='Floor Under the Clones'
    bl_description='Put the floor a little below the lowest clone, so they drop onto it'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        obj=_cloner(context)
        if not obj:return {'CANCELLED'}
        place_floor(context,obj);return {'FINISHED'}


def place_floor(context,obj):
    from .dynamics import auto_radius
    from mathutils import Vector
    deps=context.evaluated_depsgraph_get()
    zs=[(inst.matrix_world@Vector(c)).z for inst in deps.object_instances if inst.is_instance and inst.parent and inst.parent.original==obj for c in inst.object.bound_box]
    if not zs:
        ev=obj.evaluated_get(deps)
        zs=[(obj.matrix_world@v.co).z for v in ev.data.vertices] if ev.type=='MESH' else []
    if zs:obj.sf.sb_floor=min(zs)-auto_radius(obj)*1.5


def _sub_ops():
    out=[]
    for sim in ('DYNAMICS','SOFT_BODY','CLOTH'):
        a=type('SF_OT_sim_add_field_'+sim.lower(),(SF_OT_sim_add_field,),{'bl_idname':'studio_fields.sim_add_field_'+sim.lower(),'sim':sim,'__annotations__':{'shape':SF_OT_sim_add_field.__annotations__['shape']}})
        b=type('SF_OT_sim_link_field_'+sim.lower(),(SF_OT_sim_link_field,),{'bl_idname':'studio_fields.sim_link_field_'+sim.lower(),'sim':sim,'__annotations__':{'name':SF_OT_sim_link_field.__annotations__['name']}})
        out+=[a,b]
    return tuple(out)


CLASSES=_sub_ops()+(SF_OT_sim_open,SF_OT_sim_close,SF_OT_sb_floor_here,SF_OT_sim_add_field,SF_OT_sim_link_field,SF_OT_sim_unlink_field,SF_OT_sim_layer,SF_OT_sim_grow_field,SF_OT_sim_native,SF_OT_paper_finish,SF_OT_add_simulation)


def register():
    for c in CLASSES:bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):bpy.utils.unregister_class(c)
