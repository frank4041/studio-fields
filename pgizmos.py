# SPDX-License-Identifier: GPL-3.0-or-later
"""Drag handles for particle sizes that are settings, not object scale:
emitter Disc/Sphere radius and hole, emitter Box size, Turbulence noise size and Follow Curve
tube radius. Native arrow gizmos bound to the properties, so drags are live and undoable."""
import bpy
from bpy.props import BoolProperty
from mathutils import Matrix,Vector

SHAPES={'DISC','SPHERE','BOX'}
PMOD_SIZES={'TURBULENCE':'p_scale','CURVE':'p_radius'}


def basis(x,y,z,origin):
    m=Matrix((x,y,z)).transposed().to_4x4();m.translation=origin;return m


def _wanted(obj):
    s=obj.sf
    if s.kind=='EMITTER':return s.emit_from in SHAPES
    if s.kind=='PMODIFIER':return bool(s.effects) and s.effects[0].pmod in PMOD_SIZES
    return False


def _key(obj):
    s=obj.sf;return (obj.session_uid,s.kind,s.effects[0].pmod if s.kind=='PMODIFIER' else '')


def _active():
    """The active object, whichever context the gizmo system calls us from."""
    ctx=bpy.context
    obj=getattr(ctx,'object',None)
    if obj is None and getattr(ctx,'view_layer',None) is not None:obj=ctx.view_layer.objects.active
    return obj


def _box_axis(i):
    """Get/set for one axis of the active emitter's Box size. An arrow's 'offset' target is a single
    float and target_set_prop only takes index 0 of a vector, so Y and Z need handlers. The object
    is looked up on every call: never hold Python RNA objects across undo."""
    def get():
        try:return _active().sf.emit_box[i]
        except (AttributeError,ReferenceError,IndexError,TypeError):return 0.0
    def put(value):
        try:_active().sf.emit_box[i]=value
        except (AttributeError,ReferenceError,IndexError,TypeError):pass
    return get,put


def _curve_frame(curve):
    """World position and a sideways direction at the first point of a curve, or None."""
    if curve is None or curve.type!='CURVE' or not curve.data.splines:return None
    sp=curve.data.splines[0]
    pts=[p.co for p in sp.bezier_points] if sp.type=='BEZIER' else [p.co.xyz for p in sp.points]
    if not pts:return None
    mw=curve.matrix_world;a=mw@Vector(pts[0])
    t=(mw@Vector(pts[1])-a) if len(pts)>1 else mw.to_3x3()@Vector((1,0,0))
    if t.length<1e-6:t=Vector((1,0,0))
    side=t.cross(Vector((0,0,1)))
    if side.length<1e-6:side=t.cross(Vector((0,1,0)))
    return a,t.normalized(),side.normalized()


class SF_GGT_particle_sizes(bpy.types.GizmoGroup):
    bl_idname='SF_GGT_particle_sizes'
    bl_label='Studio Fields · Particle Size Handles'
    bl_space_type='VIEW_3D'
    bl_region_type='WINDOW'
    bl_options={'3D','PERSISTENT'}

    @classmethod
    def poll(cls,context):
        obj=context.object
        return obj is not None and context.mode=='OBJECT' and obj.sf.kind in {'EMITTER','PMODIFIER'} and context.window_manager.sf_particle_handles and _wanted(obj)

    def setup(self,context):
        g=self.gizmos
        self.radius=g.new('GIZMO_GT_arrow_3d');self.inner=g.new('GIZMO_GT_arrow_3d')
        self.box=[g.new('GIZMO_GT_arrow_3d') for _ in range(3)]
        self.size=g.new('GIZMO_GT_arrow_3d')
        cols=[(1.0,.55,.15),(.3,.9,.55),(1,.3,.3),(.4,.9,.3),(.3,.55,1),(.2,.8,1.0)]
        for gz,col in zip([self.radius,self.inner,*self.box,self.size],cols):
            gz.color=col;gz.alpha=.8;gz.color_highlight=(1,1,1);gz.alpha_highlight=1
            gz.line_width=2;gz.scale_basis=.8;gz.use_tooltip=True;gz.use_draw_modal=True;gz.use_undo=True
            gz.draw_style='BOX';gz.length=.25
        self.refresh(context)

    def refresh(self,context):
        obj=context.object
        if not obj or not _wanted(obj):return
        s=obj.sf;self.bound=_key(obj)
        # Fresh native bindings each refresh; do not hold Python RNA objects.
        if s.kind=='EMITTER':
            self.radius.target_set_prop('offset',s,'emit_radius')
            self.inner.target_set_prop('offset',s,'emit_inner')
            for i,gz in enumerate(self.box):
                get,put=_box_axis(i);gz.target_set_handler('offset',get=get,set=put)
        else:
            e=s.effects[0];self.size.target_set_prop('offset',e,PMOD_SIZES[e.pmod])

    def draw_prepare(self,context):
        obj=context.object
        if not obj or not _wanted(obj):return
        # Selecting from Python sends no refresh: rebind when the active object or its kind changed.
        if getattr(self,'bound',None)!=_key(obj):self.refresh(context)
        s=obj.sf;mw=obj.matrix_world;o=mw.translation;m=mw.to_3x3()
        x,y,z=m.col[0],m.col[1],m.col[2]
        for gz in self.gizmos:gz.hide=True
        if s.kind=='EMITTER':
            if s.emit_from in {'DISC','SPHERE'}:
                # Shapes live in the emitter's local space, so the object's own scale applies.
                self.radius.hide=False;self.radius.matrix_basis=basis(y,z,x,o)
                # Hole is a share of the radius: scale the basis by it so the handle sits on the inner rim.
                r=max(s.emit_radius,1e-4);self.inner.hide=False;self.inner.matrix_basis=basis(-y*r,z*r,-x*r,o)
            else:
                # Box size is the full width: half-scale so each handle sits on a face.
                for gz,(a,b,c) in zip(self.box,((y,z,x),(z,x,y),(x,y,z))):
                    gz.hide=False;gz.matrix_basis=basis(a*.5,b*.5,c*.5,o)
        else:
            e=s.effects[0]
            if e.pmod=='TURBULENCE':
                self.size.hide=False;self.size.matrix_basis=basis(y,z,x,o)
            else:
                f=_curve_frame(e.p_object)
                if f is None:return
                a,t,side=f;self.size.hide=False;self.size.matrix_basis=basis(t,side.cross(t),side,a)


def register():
    bpy.types.WindowManager.sf_particle_handles=BoolProperty(name='Particle Handles',default=True,options=set(),
        description='Drag handles for emitter shape sizes and modifier radii on the active object')
    bpy.utils.register_class(SF_GGT_particle_sizes)


def unregister():
    bpy.utils.unregister_class(SF_GGT_particle_sizes)
    del bpy.types.WindowManager.sf_particle_handles
