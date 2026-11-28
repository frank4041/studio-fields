# SPDX-License-Identifier: GPL-3.0-or-later
"""Native Blender gizmos: amount, direction and length. No custom GPU callbacks."""
import math
import bpy
from mathutils import Matrix,Vector


def basis(x,y,z,origin):
    m=Matrix((x,y,z)).transposed().to_4x4();m.translation=origin;return m


class SF_GGT_bend(bpy.types.GizmoGroup):
    bl_idname='SF_GGT_bend'
    bl_label='Studio Fields · Deformer Handles'
    bl_space_type='VIEW_3D'
    bl_region_type='WINDOW'
    bl_options={'3D','PERSISTENT'}

    @classmethod
    def poll(cls,context):
        obj=context.object
        return obj is not None and obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'} and obj.sf.show_handles and context.mode=='OBJECT'

    def setup(self,context):
        self.amount=self.gizmos.new('GIZMO_GT_dial_3d')
        self.direction=self.gizmos.new('GIZMO_GT_dial_3d')
        self.length=self.gizmos.new('GIZMO_GT_arrow_3d')
        self.strength=self.gizmos.new('GIZMO_GT_arrow_3d')
        for gizmo,color,size in [(self.amount,(1.0,.55,.15),1.4),
                                 (self.direction,(.2,.62,1.0),1.05),
                                 (self.length,(.3,.9,.55),1.0),(self.strength,(1.0,.55,.15),1.25)]:
            gizmo.color=color;gizmo.alpha=.8;gizmo.color_highlight=(1,1,1);gizmo.alpha_highlight=1
            gizmo.line_width=2;gizmo.scale_basis=size;gizmo.use_tooltip=True;gizmo.use_draw_modal=True
            gizmo.use_undo=True
        self.length.draw_style='BOX'
        self.strength.draw_style='NORMAL'
        self.refresh(context)

    def refresh(self,context):
        ctrl=context.object
        if not ctrl or ctrl.sf.kind not in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:return
        # Fresh native bindings each refresh; do not hold Python RNA objects.
        self.amount.target_set_prop('offset',ctrl.sf,'bend_angle')
        self.strength.target_set_prop('offset',ctrl.sf,'deform_strength')
        self.direction.target_set_prop('offset',ctrl.sf,'bend_direction')
        self.length.target_set_prop('offset',ctrl.sf,'bend_length')

    def draw_prepare(self,context):
        ctrl=context.object
        if not ctrl or ctrl.sf.kind not in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:return
        s=ctrl.sf;order={'Z':(0,1,2),'X':(1,2,0),'Y':(2,0,1)}[s.bend_axis]
        sign=-1.0 if s.bend_reverse else 1.0
        m=ctrl.matrix_world.to_3x3()
        x=m.col[order[0]].normalized()*sign
        y=m.col[order[1]].normalized()
        z=m.col[order[2]].normalized()*sign
        direction=s.bend_direction
        bx=x*math.cos(direction)+y*math.sin(direction)
        by=y*math.cos(direction)-x*math.sin(direction)
        origin=ctrl.matrix_world.translation
        self.amount.matrix_basis=basis(x,y,z,origin) if s.kind=='TWIST' else basis(bx,-z,by,origin)
        self.direction.hide=s.kind not in {'BEND','SHEAR'}
        self.amount.hide=s.kind not in {'BEND','TWIST'}
        self.strength.hide=s.kind not in {'BULGE','TAPER','SHEAR'}
        self.strength.matrix_basis=basis(by,z,bx,origin+z*s.bend_length*.5)
        self.direction.matrix_basis=basis(x,y,z,origin)
        # Arrow offset is in world units: compensate controller's axial scale.
        axial_scale=m.col[order[2]].length
        self.length.matrix_basis=basis(x*axial_scale,y*axial_scale,z*axial_scale,origin)


def register():bpy.utils.register_class(SF_GGT_bend)
def unregister():bpy.utils.unregister_class(SF_GGT_bend)
