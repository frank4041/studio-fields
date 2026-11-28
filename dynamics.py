# SPDX-License-Identifier: GPL-3.0-or-later
"""Clone dynamics: springs back to each clone's layout spot, clone-to-clone collisions,
elastic pop-in for clones that appear when counts grow, and every Force field.

Runs in a Geometry Nodes simulation zone on the cloner's instances, after all layers,
so Transform/Morph layers, Field masks and animated counts all feed the targets.
"""
import math
import bpy
from .particles import store, read, delete, join, count, rand


def sample(g,geometry,value,index,kind='FLOAT_VECTOR'):
    n=g.node('GeometryNodeSampleIndex','Sample',data_type=kind,domain='POINT')
    g.feed(n.inputs['Geometry'],geometry);g.feed(n.inputs['Value'],value);g.feed(n.inputs['Index'],index)
    return n.outputs[0]


def key_field(g,obj):
    """Grid cell of each clone from its stable clone id and the current counts."""
    from .engine import choose_vector, combine
    i=read(g,'_sf_clone_id','INT')
    cx=g.scalar(obj,'sf.count_x','max(v,1)');cy=g.scalar(obj,'sf.count_y','max(v,1)')
    ix=g.math('FLOORED_MODULO',i,cx);iy=g.math('FLOORED_MODULO',g.math('FLOOR',g.math('DIVIDE',i,cx)),cy)
    iz=g.math('FLOOR',g.math('DIVIDE',i,g.math('MULTIPLY',cx,cy)))
    mode=g.scalar(obj,'sf.clone_mode_code')
    grid=g.math('MAXIMUM',g.math('LESS_THAN',mode,0.5),g.math('GREATER_THAN',mode,2.5))
    return choose_vector(g,grid,combine(g,(i,0.0,0.0)),combine(g,(ix,iy,iz)))


def at_keys(g,obj,points):
    n=g.node('GeometryNodeSetPosition','Points in cell space');g.feed(n.inputs['Geometry'],points);g.feed(n.inputs['Position'],key_field(g,obj))
    return n.outputs[0]


def at_attr(g,points,name):
    n=g.node('GeometryNodeSetPosition','Points in cell space');g.feed(n.inputs['Geometry'],points);g.feed(n.inputs['Position'],read(g,name,'FLOAT_VECTOR'))
    return n.outputs[0]


def nearest(g,geometry,where):
    n=g.node('GeometryNodeSampleNearest','Same cell',domain='POINT');g.feed(n.inputs['Geometry'],geometry);g.feed(n.inputs['Sample Position'],where)
    return n.outputs['Index']


def pop_scale(g,obj,age):
    P=lambda name:g.scalar(obj,'sf.'+name)
    x=g.clamp(g.math('DIVIDE',age,g.math('MAXIMUM',P('dyn_pop'),1e-4)))
    c=g.math('COSINE',g.math('MULTIPLY',x,math.pi*2.5))
    neg=g.math('LESS_THAN',c,0.0)
    c=g.math('MULTIPLY',c,g.math('ADD',1.0,g.math('MULTIPLY',neg,g.math('SUBTRACT',g.math('DIVIDE',P('dyn_overshoot'),0.36),1.0))))
    one_minus=g.math('SUBTRACT',1.0,x)
    s=g.math('SUBTRACT',1.0,g.math('MULTIPLY',g.math('MULTIPLY',one_minus,one_minus),c))
    instant=g.math('LESS_THAN',P('dyn_pop'),1e-4)
    return g.math('ADD',s,g.math('MULTIPLY',instant,g.math('SUBTRACT',1.0,s)))


def auto_radius(obj):
    s=obj.sf
    if s.dyn_radius>0:return s.dyn_radius
    # Sphere between the clone's inner size and its outermost point (tumbling corners), measured
    # from the real mesh, so rotated clones never poke into each other.
    src=s.source if s.kind=='CLONER' else (obj if obj.type=='MESH' else None)
    if src and src.type=='MESH' and len(src.data.vertices):
        sc=src.matrix_world.to_scale()
        far=max((v.co*sc).length for v in src.data.vertices)
        inner=min(src.dimensions)*0.5
        size=inner*0.3+far*0.7
    elif src:size=max(src.dimensions)*0.5
    else:size=s.cube_size*0.5*1.5
    return max(0.02,size)


def apply(g,obj,instances):
    """Simulate each clone's OFFSET from its own spot. Re-centring and layout changes move the
    whole cluster smoothly as one piece; only local bumps (pop-ins, collisions, forces) wobble."""
    s=obj.sf
    P=lambda name,expr='v':g.scalar(obj,'sf.'+name,expr)
    radius=g.scalar(obj,'sf.dyn_radius',expression=f'v if v>0 else {auto_radius(obj):.6f}')
    time=g.node('GeometryNodeInputSceneTime');seconds=time.outputs['Seconds']
    to_pts=g.node('GeometryNodeInstancesToPoints','Layout targets');g.feed(to_pts.inputs['Instances'],instances)
    targets=to_pts.outputs['Points'];n_targets=count(g,targets)
    sim_in=g.node('GeometryNodeSimulationInput','Dynamics · previous frame');sim_out=g.node('GeometryNodeSimulationOutput','Dynamics · next frame')
    sim_in.pair_with_output(sim_out)
    sim_out.state_items.new('VECTOR','Glide');sim_out.state_items.new('FLOAT','Count')
    g.feed(sim_in.inputs['Count'],n_targets)
    dt=sim_in.outputs['Delta Time'];prev=sim_in.outputs['Geometry']
    # Stable identity = grid cell (x, y, z): existing clones keep their cell when counts grow.
    Tk=at_keys(g,obj,targets)
    prev_key=read(g,'sf_key','FLOAT_VECTOR')
    ti=nearest(g,Tk,prev_key)
    tkey=sample(g,Tk,g.node('GeometryNodeInputPosition').outputs[0],ti)
    valid=g.math('MULTIPLY',g.math('LESS_THAN',g.vector('DISTANCE',prev_key,tkey),0.25),g.math('GREATER_THAN',n_targets,0.5))
    keep=store(g,prev,'sf_tidx',ti,'INT')
    keep=delete(g,keep,g.math('SUBTRACT',1.0,valid))
    # When the count changes, a centred layout shifts every existing spot by the same amount.
    # Absorb that shift so nothing jumps, then ease it out so the cluster re-centres as one piece.
    raw_now=sample(g,targets,g.node('GeometryNodeInputPosition').outputs[0],read(g,'sf_tidx','INT'))
    jump=g.node('GeometryNodeAttributeStatistic','Layout shift',data_type='FLOAT_VECTOR',domain='POINT')
    g.feed(jump.inputs['Geometry'],keep);g.feed(jump.inputs['Attribute'],g.vector('SUBTRACT',read(g,'sf_traw','FLOAT_VECTOR'),raw_now))
    changed=g.math('GREATER_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',n_targets,sim_in.outputs['Count'])),0.5)
    k=P('dyn_glide')
    decay=g.math('EXPONENT',g.math('MULTIPLY',g.math('MULTIPLY',k,dt),-1.0))
    decay=g.math('MULTIPLY',decay,g.math('GREATER_THAN',k,1e-4))
    glide=g.vector('SCALE',g.vector('ADD',sim_in.outputs['Glide'],g.vector('SCALE',jump.outputs['Mean'],changed)),decay)
    g.feed(sim_out.inputs['Glide'],glide);g.feed(sim_out.inputs['Count'],n_targets)
    shift=glide
    Sk=at_attr(g,keep,'sf_key')
    my_key=key_field(g,obj)
    sj=nearest(g,Sk,my_key)
    skey=sample(g,Sk,g.node('GeometryNodeInputPosition').outputs[0],sj)
    is_new=g.math('MAXIMUM',g.math('GREATER_THAN',g.vector('DISTANCE',my_key,skey),0.25),g.math('LESS_THAN',count(g,keep),0.5))
    fresh=store(g,targets,'sf_key',my_key,'FLOAT_VECTOR')
    fresh=store(g,fresh,'sf_tidx',g.node('GeometryNodeInputIndex').outputs[0],'INT')
    fresh=delete(g,fresh,g.math('SUBTRACT',1.0,is_new))
    for name,kind,value in (('velocity','FLOAT_VECTOR',(0,0,0)),('sf_off','FLOAT_VECTOR',(0,0,0)),('sf_age','FLOAT',0.0),('sf_rot','FLOAT_VECTOR',(0,0,0)),('sf_rotvel','FLOAT_VECTOR',(0,0,0))):
        fresh=store(g,fresh,name,value,kind)
    fresh=store(g,fresh,'sf_traw',g.node('GeometryNodeInputPosition').outputs[0],'FLOAT_VECTOR')
    # New clones start partly inside the cluster and burst out into their spot, shoving neighbours.
    mid=g.node('GeometryNodeAttributeStatistic','Cluster middle',data_type='FLOAT_VECTOR',domain='POINT')
    g.feed(mid.inputs['Geometry'],targets);g.feed(mid.inputs['Attribute'],g.node('GeometryNodeInputPosition').outputs[0])
    inward=g.vector('SCALE',g.vector('SUBTRACT',mid.outputs['Mean'],g.node('GeometryNodeInputPosition').outputs[0]),P('dyn_burst'))
    first=g.math('LESS_THAN',count(g,keep),0.5)  # the very first clone just appears
    fresh=store(g,fresh,'sf_off',g.vector('SCALE',inward,g.math('SUBTRACT',1.0,first)),'FLOAT_VECTOR')
    fresh=store(g,fresh,'sf_rotvel',g.vector('SCALE',rand(g,'FLOAT_VECTOR',(-1,-1,-1),(1,1,1),g.node('GeometryNodeInputIndex').outputs[0],None,'Arrival spin'),g.math('MULTIPLY',P('dyn_spin'),4.0)),'FLOAT_VECTOR')
    state=join(g,keep,fresh)
    # ---- substeps ------------------------------------------------------------------------
    rep_in=g.node('GeometryNodeRepeatInput','Substeps');rep_out=g.node('GeometryNodeRepeatOutput')
    rep_in.pair_with_output(rep_out)
    g.feed(rep_in.inputs['Iterations'],P('dyn_substeps'));g.feed(rep_in.inputs['Geometry'],state)
    h=g.math('DIVIDE',dt,g.math('MAXIMUM',P('dyn_substeps'),1.0))
    cid=read(g,'sf_tidx','INT');off=read(g,'sf_off','FLOAT_VECTOR')
    jumble=P('dyn_jumble')
    # Simulation Amount layers: 1 = free, 0 = held at its spot (it still blocks others).
    w=sample(g,targets,read(g,'_sf_simw'),cid,'FLOAT')
    lock=g.math('SUBTRACT',1.0,w)
    # Jumble: every clone rests a little off its spot and at its own tilt, so the pile looks random.
    nudge=g.vector('SCALE',rand(g,'FLOAT_VECTOR',(-1,-1,-1),(1,1,1),41,cid,'Rest nudge'),g.math('MULTIPLY',g.math('MULTIPLY',jumble,w),g.math('MULTIPLY',radius,2.4)))
    home=g.vector('ADD',g.vector('ADD',sample(g,targets,g.node('GeometryNodeInputPosition').outputs[0],cid),shift),nudge)
    rest_rot=g.vector('SCALE',rand(g,'FLOAT_VECTOR',(-1,-1,-1),(1,1,1),43,cid,'Rest tilt'),g.math('MULTIPLY',g.math('MULTIPLY',jumble,w),2.2))
    placed=g.node('GeometryNodeSetPosition','Home + offset');g.feed(placed.inputs['Geometry'],rep_in.outputs['Geometry']);g.feed(placed.inputs['Position'],g.vector('ADD',home,off))
    G=placed.outputs[0]
    pos=g.node('GeometryNodeInputPosition').outputs[0]
    vel=read(g,'velocity','FLOAT_VECTOR')
    r_field=g.math('MULTIPLY',radius,pop_scale(g,obj,read(g,'sf_age')))
    # 1) Integrate: spring to the spot, damping, forces.
    spring=g.vector('SCALE',off,g.math('MULTIPLY',g.math('ADD',P('dyn_follow'),g.math('MULTIPLY',lock,3000.0)),-1.0))
    damp=g.vector('SCALE',vel,g.math('MULTIPLY',g.math('ADD',P('dyn_damping'),g.math('MULTIPLY',lock,110.0)),-1.0))
    acc=g.vector('ADD',spring,damp)
    if s.dyn_forces:
        from . import forces
        f=forces.force_vector(g,obj,pos,vel,seconds)
        if f is not None:acc=g.vector('ADD',acc,f)
    new_vel=g.vector('ADD',vel,g.vector('SCALE',acc,h))
    stepped=store(g,G,'velocity',new_vel,'FLOAT_VECTOR')
    stepped=store(g,stepped,'sf_off',g.vector('ADD',off,g.vector('SCALE',read(g,'velocity','FLOAT_VECTOR'),h)),'FLOAT_VECTOR')
    pred=g.node('GeometryNodeSetPosition','Predicted');g.feed(pred.inputs['Geometry'],stepped);g.feed(pred.inputs['Position'],g.vector('ADD',home,read(g,'sf_off','FLOAT_VECTOR')))
    Q=pred.outputs[0]
    # 2) Solid collisions (position based): every clone is tested against EVERY other clone, so
    #    nothing can slip through no matter how scattered the pile is. Two passes per substep.
    solid=g.math('MULTIPLY',P('dyn_solid'),0.5)
    idx=g.node('GeometryNodeInputIndex').outputs[0]
    def solve(Q):
        Q=store(g,Q,'_sf_corr',(0,0,0),'FLOAT_VECTOR');Q=store(g,Q,'_sf_touch',0.0)
        ri=g.node('GeometryNodeRepeatInput','Every other clone');ro=g.node('GeometryNodeRepeatOutput')
        ri.pair_with_output(ro)
        ro.repeat_items.new('GEOMETRY','Others');ro.repeat_items.new('INT','J')
        g.feed(ri.inputs['Iterations'],count(g,Q));g.feed(ri.inputs['Geometry'],Q);g.feed(ri.inputs['Others'],Q)
        O=ri.outputs['Others'];J=ri.outputs['J']
        other=sample(g,O,pos,J)
        d=g.vector('ADD',g.vector('SUBTRACT',pos,other),g.vector('SCALE',rand(g,'FLOAT_VECTOR',(-1,-1,-1),(1,1,1),17,cid,'Break ties'),1e-5))
        ov=g.math('MAXIMUM',g.math('SUBTRACT',g.math('ADD',r_field,sample(g,O,r_field,J,'FLOAT')),g.vector('LENGTH',d)),0.0)
        ov=g.math('MULTIPLY',ov,g.math('GREATER_THAN',g.math('ABSOLUTE',g.math('SUBTRACT',idx,J)),0.5))
        # Held clones do not move; the free one takes the whole push.
        share=g.math('DIVIDE',g.math('ADD',w,1e-4),g.math('ADD',g.math('ADD',w,sample(g,O,w,J,'FLOAT')),2e-4))
        ov=g.math('MULTIPLY',ov,g.math('MULTIPLY',share,2.0))
        acc_c=store(g,ri.outputs['Geometry'],'_sf_corr',g.vector('ADD',read(g,'_sf_corr','FLOAT_VECTOR'),g.vector('SCALE',g.vector('NORMALIZE',d),g.math('MULTIPLY',ov,solid))),'FLOAT_VECTOR')
        acc_c=store(g,acc_c,'_sf_touch',g.math('MAXIMUM',read(g,'_sf_touch'),g.math('GREATER_THAN',ov,0.0)))
        g.feed(ro.inputs['Geometry'],acc_c);g.feed(ro.inputs['Others'],O);g.feed(ro.inputs['J'],g.math('ADD',J,1.0))
        R=ro.outputs['Geometry']
        c=read(g,'_sf_corr','FLOAT_VECTOR')
        # Never move more than half a radius per pass: stable even when a clone bursts in deep.
        cl=g.vector('LENGTH',c)
        c=g.vector('SCALE',c,g.math('DIVIDE',g.math('MINIMUM',cl,g.math('MULTIPLY',r_field,0.5)),g.math('MAXIMUM',cl,1e-6)))
        R=store(g,R,'_sf_corr',c,'FLOAT_VECTOR')
        R=store(g,R,'sf_off',g.vector('ADD',read(g,'sf_off','FLOAT_VECTOR'),read(g,'_sf_corr','FLOAT_VECTOR')),'FLOAT_VECTOR')
        R=store(g,R,'_sf_moved',g.vector('ADD',read(g,'_sf_moved','FLOAT_VECTOR'),read(g,'_sf_corr','FLOAT_VECTOR')),'FLOAT_VECTOR')
        R=store(g,R,'_sf_hit',g.math('MAXIMUM',read(g,'_sf_hit'),read(g,'_sf_touch')))
        sp=g.node('GeometryNodeSetPosition','Resolved');g.feed(sp.inputs['Geometry'],R);g.feed(sp.inputs['Position'],g.vector('ADD',home,read(g,'sf_off','FLOAT_VECTOR')))
        return sp.outputs[0]
    Q=store(g,Q,'_sf_moved',(0,0,0),'FLOAT_VECTOR');Q=store(g,Q,'_sf_hit',0.0)
    Qc=solve(solve(Q))
    corr=read(g,'_sf_moved','FLOAT_VECTOR');touch=read(g,'_sf_hit')
    clen=g.vector('LENGTH',corr)
    near=g.node('GeometryNodeIndexOfNearest','Nearest clone');g.feed(near.inputs['Position'],pos)
    hh=g.math('MAXIMUM',h,1e-5)
    solved=store(g,Qc,'velocity',g.vector('ADD',read(g,'velocity','FLOAT_VECTOR'),g.vector('SCALE',corr,g.math('DIVIDE',P('dyn_bounce'),hh))),'FLOAT_VECTOR')
    stepped=solved
    # 3) Tumble: a shove turns a clone about its own off-centre axis; clones sliding past each
    #    other roll on each other like friction. Rotation is loose, position is tight.
    rot=read(g,'sf_rot','FLOAT_VECTOR');rv=read(g,'sf_rotvel','FLOAT_VECTOR')
    spin=P('dyn_spin')
    cdir=g.vector('NORMALIZE',corr)
    axis=g.vector('NORMALIZE',g.vector('CROSS_PRODUCT',cdir,rand(g,'FLOAT_VECTOR',(-1,-1,-1),(1,1,1),29,cid,'Contact axis')))
    shove=g.vector('SCALE',axis,g.math('MULTIPLY',g.math('DIVIDE',g.math('DIVIDE',clen,hh),g.math('MAXIMUM',radius,1e-3)),g.math('MULTIPLY',spin,0.6)))
    other_vel=sample(g,Q,vel,near.outputs['Index'])
    nrm=g.vector('NORMALIZE',g.vector('SUBTRACT',pos,sample(g,Q,pos,near.outputs['Index'])))
    rub=g.vector('SCALE',g.vector('CROSS_PRODUCT',nrm,g.vector('SUBTRACT',vel,other_vel)),g.math('DIVIDE',g.math('MULTIPLY',touch,spin),g.math('MAXIMUM',radius,1e-3)))
    torque=g.vector('SCALE',g.vector('ADD',shove,rub),w)
    rot_damp=g.math('ADD',g.math('MULTIPLY',2.0,g.math('SQRT',P('dyn_follow_rot'))),0.5)
    rot_acc=g.vector('ADD',g.vector('ADD',g.vector('SCALE',g.vector('SUBTRACT',rot,rest_rot),g.math('MULTIPLY',g.math('ADD',P('dyn_follow_rot'),g.math('MULTIPLY',lock,400.0)),-1.0)),g.vector('SCALE',rv,g.math('MULTIPLY',rot_damp,-1.0))),torque)
    new_rv=g.vector('ADD',rv,g.vector('SCALE',rot_acc,h))
    stepped=store(g,stepped,'sf_rotvel',new_rv,'FLOAT_VECTOR')
    stepped=store(g,stepped,'sf_rot',g.vector('ADD',rot,g.vector('SCALE',read(g,'sf_rotvel','FLOAT_VECTOR'),h)),'FLOAT_VECTOR')
    g.feed(rep_out.inputs['Geometry'],stepped)
    aged=store(g,rep_out.outputs['Geometry'],'sf_age',g.math('ADD',read(g,'sf_age'),dt))
    aged=store(g,aged,'sf_traw',sample(g,targets,g.node('GeometryNodeInputPosition').outputs[0],read(g,'sf_tidx','INT')),'FLOAT_VECTOR')
    aged=store(g,aged,'sf_nudge',nudge,'FLOAT_VECTOR')
    g.feed(sim_out.inputs['Geometry'],aged)
    S=sim_out.outputs['Geometry'];final_shift=sim_out.outputs['Glide']
    # ---- drive the real instances --------------------------------------------------------
    i=nearest(g,at_attr(g,S,'sf_key'),key_field(g,obj))
    sim_off=sample(g,S,read(g,'sf_off','FLOAT_VECTOR'),i)
    sim_rot=sample(g,S,read(g,'sf_rot','FLOAT_VECTOR'),i)
    sim_age=sample(g,S,read(g,'sf_age'),i,'FLOAT')
    t=g.node('GeometryNodeTranslateInstances','Simulated position');t.inputs['Local Space'].default_value=False
    g.feed(t.inputs['Instances'],instances);g.feed(t.inputs['Translation'],g.vector('ADD',g.vector('ADD',final_shift,sim_off),sample(g,S,read(g,'sf_nudge','FLOAT_VECTOR'),i)))
    r=g.node('GeometryNodeRotateInstances','Simulated wobble');g.feed(r.inputs['Instances'],t.outputs[0]);g.feed(r.inputs['Rotation'],sim_rot)
    sc=g.node('GeometryNodeScaleInstances','Pop in');g.feed(sc.inputs['Instances'],r.outputs[0]);g.feed(sc.inputs['Scale'],pop_scale(g,obj,sim_age))
    return sc.outputs[0]


def draw(layout,obj):
    """Kept for older callers; the Simulations hub draws the settings now."""
    draw_settings(layout,obj)


def draw_settings(layout,obj):
    from .ui import section
    s=obj.sf
    row=layout.row(align=True);row.scale_y=1.2
    row.operator('studio_fields.dyn_look',text='Scattered',depress=s.dyn_jumble>0.5).look='SCATTER'
    row.operator('studio_fields.dyn_look',text='Keep Shape',depress=s.dyn_jumble<=0.5).look='SHAPE'
    box=section(layout,'dyn_feel','Feel')
    if box:
        col=box.column(align=True);col.prop(s,'dyn_follow',text='Snap Back');col.prop(s,'dyn_damping',text='Damping (less = bouncier)')
        col=box.column(align=True);col.prop(s,'dyn_jumble',text='Jumble (random pile)',slider=True);col.prop(s,'dyn_spin',text='Spin (tumble)',slider=True);col.prop(s,'dyn_follow_rot',text='Rotation Snap Back');col.prop(s,'dyn_glide',text='Re-centre Glide')
    box=section(layout,'dyn_pop','Pop In',True)
    if box:
        col=box.column(align=True);col.prop(s,'dyn_pop',text='Grow Time (s)');col.prop(s,'dyn_burst',slider=True);col.prop(s,'dyn_overshoot',slider=True)
    box=section(layout,'dyn_collide','Collisions',True)
    if box:
        col=box.column(align=True);col.prop(s,'dyn_radius',text='Size (0 = auto)');col.prop(s,'dyn_solid',text='Solidity',slider=True);col.prop(s,'dyn_bounce',text='Bounce',slider=True)
        box.prop(s,'dyn_substeps',text='Accuracy (substeps)')


class SF_OT_dyn_pop_preset(bpy.types.Operator):
    bl_idname='studio_fields.dyn_pop_preset';bl_label='Pop Growth'
    bl_description='Keyframe the grid so it grows every 20 frames, up to 3 wide × 4 tall × 3 deep, with dynamics on: the "pop" effect'
    bl_options={'REGISTER','UNDO'}
    step:bpy.props.IntProperty(default=20,min=1)
    def execute(self,context):
        from .ui import editor_object
        from . import engine
        obj=editor_object(context)
        if not obj or obj.sf.kind!='CLONER':return {'CANCELLED'}
        s=obj.sf;s.clone_mode='GRID';s.dyn_enabled=True
        f0=context.scene.frame_current
        # Blender is Z-up: the cluster grows wide (X), tall (Z), then deep (Y).
        for k,(x,y,z) in enumerate([(1,1,1),(2,1,2),(2,1,3),(2,2,4),(3,2,4),(3,3,4)]):
            s.count_x,s.count_y,s.count_z=x,y,z
            for a in 'xyz':obj.keyframe_insert(f'sf.count_{a}',frame=f0+k*self.step)
        anim=obj.animation_data
        from .layers import curves
        for _,fc in curves(anim):
            if fc.data_path.startswith('sf.count_'):
                for kp in fc.keyframe_points:kp.interpolation='CONSTANT'
        if context.scene.frame_end<f0+6*self.step+40:context.scene.frame_end=f0+6*self.step+40
        engine.build_cloner(obj);context.scene.frame_set(f0)
        return {'FINISHED'}


LOOKS={'SCATTER':dict(dyn_jumble=1.0,dyn_follow=18,dyn_follow_rot=3,dyn_damping=7),
       'SHAPE':dict(dyn_jumble=0.0,dyn_follow=220,dyn_follow_rot=3,dyn_damping=18)}


class SF_OT_dyn_look(bpy.types.Operator):
    bl_idname='studio_fields.dyn_look';bl_label='Dynamics Look'
    bl_description='Scattered: clones settle into a random, jumbled pile. Keep Shape: they hold the neat layout and only wobble'
    bl_options={'REGISTER','UNDO'}
    look:bpy.props.EnumProperty(items=[('SCATTER','Scattered',''),('SHAPE','Keep Shape','')])
    def execute(self,context):
        from .ui import editor_object
        obj=editor_object(context)
        if not obj or obj.sf.kind!='CLONER':return {'CANCELLED'}
        for k,v in LOOKS[self.look].items():setattr(obj.sf,k,v)
        return {'FINISHED'}


CLASSES=(SF_OT_dyn_pop_preset,SF_OT_dyn_look)


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)
