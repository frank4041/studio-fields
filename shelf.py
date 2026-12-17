# SPDX-License-Identifier: GPL-3.0-or-later
"""Compact single-row launcher; native panels own all editable settings.
GPU drawing is read-only. Modal routing retains integer IDs, never RNA references.
"""
import math,time,bpy
from bpy.app.handlers import persistent
HANDLE=None
STATE=None
REGISTERED=False
MAIN=[('cloners','Cloner','GRID'),('effectors','Effectors','EFFECT'),('tools','Tools','EFFECT'),('fields','Fields','FIELDS'),('deformers','Deformers','BEND'),('effects','Effects','NOISE'),('particles','Particles','NOISE'),('physics','Physics','EFFECT'),('curves','Curves','EFFECT')]
FIELDS=[('BOX','Box','BOX'),('SPHERE','Sphere','SPHERE'),('LINEAR','Linear','LINEAR'),('PLANE','Plane','PLANE'),('NOISE','Noise','NOISE'),('RANDOM','Random','RANDOM')]
CHILDREN={'effectors':[('X_PLAIN','Plain','GRID'),('X_RANDOM','Random','RANDOM'),('X_STEP','Step','LINEAR'),('X_TARGET','Target','SPHERE'),('X_FORMULA','Formula','NOISE')],'tools':[('T_MORPH','Layout Morph','RADIAL'),('T_COLOR','Material','NOISE'),('T_GROW','Grow In','RANDOM'),('T_POSEMORPH','Pose Morph','BEND')],'fields':FIELDS,'cloners':[('C_LINEAR','Linear','LINEAR'),('C_RADIAL','Radial','RADIAL'),('C_GRID','Grid','GRID'),('C_HONEYCOMB','Honeycomb','GRID'),('C_CURVE','Curve','EFFECT'),('C_FRACTURE','Fracture','GRID')],'curves':[('DYNACURVE','DynaCurve','EFFECT')],'physics':[('P_DYNAMICS','Dynamics','GRID'),('P_SOFTBODY','Soft Body','SPHERE'),('P_CLOTH','Cloth','PLANE'),('P_POP','Pop Growth','RANDOM')],'effects':[('E_DISSOLVE','Dissolve','RANDOM'),('E_WEIGHTMAP','Weight Map','LINEAR'),('F_WIND','Wind','PLANE'),('F_PUSH','Push','SPHERE'),('F_TURBULENCE','Turbulence','NOISE')],'deformers':[('D_BEND','Bend','BEND'),('D_TWIST','Twist','TWIST'),('D_BULGE','Bulge','BULGE'),('D_TAPER','Taper','TAPER'),('D_SHEAR','Shear','SHEAR'),('CONFORM','Conform','SPHERE')]}
# Particles: emitters first, then modifiers grouped like X-Particles. '|' starts a column, '-' a heading.
CHILDREN['particles']=[('|EMIT','Emitters',''),('EM_OBJECT','From Object',''),('EM_DISC','Disc',''),('EM_SPHERE','Sphere',''),('EM_BOX','Box',''),('EM_POINT','Point',''),
    ('|MOTION','Motion',''),('PM_GRAVITY','Gravity',''),('PM_WIND','Wind',''),('PM_TURBULENCE','Turbulence',''),('PM_DRAG','Drag',''),('PM_LIMIT','Speed Limit',''),
    ('PM_VORTEX','Vortex',''),('PM_ATTRACT','Attract',''),('PM_CURVE','Follow Curve',''),('PM_FOLLOW','Follow Geometry',''),('PM_SEPARATE','Push Apart',''),('PM_FLOCK','Flock',''),
    ('|CONTACT','Contact',''),('PM_COLLIDE','Collide',''),('PM_KILL','Kill',''),('PM_FREEZE','Freeze',''),('PM_STICKY','Sticky',''),('PM_SPAWN','Spawn',''),
    ('-LOOK','Look',''),('PM_COLOR','Color',''),('PM_SCALE','Scale',''),('PM_SPIN','Spin','')]
MOTION_KEYS={'PM_GRAVITY','PM_WIND','PM_TURBULENCE','PM_DRAG','PM_LIMIT','PM_VORTEX','PM_ATTRACT','PM_CURVE','PM_FOLLOW','PM_SEPARATE','PM_FLOCK'}
COLORS={'effects':(1,.45,.55,1),'cloners':(.4,.85,.63,1),'fields':(.38,.7,1,1),'deformers':(.85,.61,1,1),'curves':(1,.72,.38,1)}
_TEXTURES={}


def icon_texture(name,px,colour):
    """Cached GPU texture of a designed icon at exactly `px` pixels."""
    import gpu
    from . import icon_set, icons
    key=(name,px,tuple(round(v,3) for v in colour[:3]))
    tex=_TEXTURES.get(key)
    if tex is None:
        strokes,dots=icon_set.get(name)
        data=icons.rgba(strokes,colour[:3],px,width=1.75/24*px,dots=dots,dot_radius=icon_set.DOT_RADIUS)
        tex=gpu.types.GPUTexture((px,px),format='RGBA8',data=gpu.types.Buffer('FLOAT',len(data),data))
        _TEXTURES[key]=tex
    return tex


def _colour(key):
    """Shelf colours come from the one palette in icons.py."""
    from .icons import PALETTE
    group={'cloners':'CLONER','tools':'CLONER','effectors':'EFFECT','fields':'FIELD','deformers':'DEFORMER','effects':'EFFECT','particles':'EFFECT','curves':'CURVE','physics':'FORCE'}
    if key in group:return (*PALETTE[group[key]],1)
    if key in MOTION_KEYS:return (*PALETTE['FORCE'],1)
    if key.startswith(('EM_','PM_')):return (*PALETTE['EFFECT'],1)
    if key.startswith('F_') or key.startswith('P_'):return (*PALETTE['FORCE'],1)
    if key.startswith('X_'):return (*PALETTE['EFFECT'],1)
    return (*PALETTE[group.get(STATE['group'],'FIELD')],1)


def metrics(width,height,group='',ui_scale=1.,offset=0):
    """One row of group buttons; the open group drops its tools down in a vertical list."""
    scale=max(.75,min(ui_scale,1.6))
    x=max(58*scale,min(280*scale,width*.27));y=max(4,height-100*scale);h=46*scale
    available=max(100,width-x-12*scale)
    closew=28*scale
    mainw=min(72*scale,max(44*scale,(available-closew-12*scale)/len(MAIN)))
    w=len(MAIN)*mainw+closew+12*scale
    r={'panel':(x,y,w,h)};cursor=x+6*scale
    for key,label,ico in MAIN:r[key]=(cursor,y+3*scale,mainw,h-6*scale);cursor+=mainw
    r['close']=(cursor,y+3*scale,closew,h-6*scale)
    children=CHILDREN.get(group,[])
    if children and group in r:
        gx=r[group][0];rowh=28*scale;dw=max(mainw,150*scale)
        top=y-3*scale
        if any(k.startswith('|') for k,_,_ in children):
            # Several columns, each with headings: one tidy panel instead of a very long list.
            headh=22*scale;cols=[];col=None
            for entry in children:
                if entry[0].startswith('|') or col is None:col=[];cols.append(col)
                col.append(entry)
            total=len(cols)*dw
            gx=max(6*scale,min(gx,width-total-12*scale))
            deepest=0
            for c,entries in enumerate(cols):
                cy=top
                for key,label,ico in entries:
                    if key[:1] in '|-':
                        cy-=headh;r['#'+key]=(gx+c*dw,cy,dw,headh)
                    else:
                        cy-=rowh;r[key]=(gx+c*dw,cy,dw,rowh)
                deepest=max(deepest,top-cy)
            r['dropdown']=(gx-3*scale,top-deepest-4*scale,total+6*scale,deepest+4*scale)
        else:
            for i,(key,label,ico) in enumerate(children):r[key]=(gx,top-(i+1)*rowh,dw,rowh)
            r['dropdown']=(gx-3*scale,top-len(children)*rowh-4*scale,dw+6*scale,len(children)*rowh+4*scale)
    return r,scale

def inside(r,x,y):
    a,b,w,h=r;return a<=x<=a+w and b<=y<=b+h

def icon_paths(kind):
    """Normalized stroke paths, intentionally geometric toolkit icons."""
    if kind=='BULGE':return [[(.3-.15*math.sin(i*math.pi/24),.1+i*.8/24) for i in range(25)],[(.7+.15*math.sin(i*math.pi/24),.1+i*.8/24) for i in range(25)],[(.3,.1),(.7,.1)],[(.3,.9),(.7,.9)]]
    if kind=='TAPER':return [[(.15,.1),(.4,.9),(.6,.9),(.85,.1),(.15,.1)]]
    if kind=='SHEAR':return [[(.1,.1),(.4,.9),(.9,.9),(.6,.1),(.1,.1)]]
    if kind=='TWIST':return [[(.5+.25*math.sin(i*math.pi/12),.1+i*.8/24) for i in range(25)],[(.5-.25*math.sin(i*math.pi/12),.1+i*.8/24) for i in range(25)]]
    if kind=='RADIAL':return [[(.5+.32*math.cos(t*math.tau/8),.5+.32*math.sin(t*math.tau/8)) for t in range(9)]]
    if kind=='FIELDS':return [[(.18,.18),(.18,.65),(.58,.85),(.58,.38),(.18,.18)],[(.4,.13),(.4,.6),(.8,.8),(.8,.33),(.4,.13)]]
    if kind in {'GRID','NOISE','RANDOM'}:
        paths=[]
        for j in range(3):
            for i in range(3):
                if kind=='RANDOM' and (i,j) in {(1,0),(0,2)}:continue
                x=.13+i*.27;y=.13+j*.27;r=.15 if kind!='NOISE' else (.08+.035*((i+j)%3))
                paths.append([(x,y),(x+r,y),(x+r,y+r),(x,y+r),(x,y)])
        return paths
    if kind=='BOX':return [[(.15,.25),(.5,.08),(.85,.25),(.85,.7),(.5,.92),(.15,.7),(.15,.25),(.5,.45),(.85,.25)],[(.5,.45),(.5,.92)]]
    if kind=='SPHERE':
        return [[(.5+.4*math.cos(t*math.tau/48),.5+.4*math.sin(t*math.tau/48)) for t in range(49)],
                [(.5+.19*math.cos(t*math.tau/48),.5+.4*math.sin(t*math.tau/48)) for t in range(49)],[(.1,.5),(.9,.5)]]
    if kind=='LINEAR':return [[(.16,.2),(.16,.85)],[(.38,.2),(.38,.7)],[(.6,.2),(.6,.55)],[(.82,.2),(.82,.4)],[(.1,.16),(.9,.16),(.8,.26)]]
    if kind=='PLANE':return [[(.16,.27),(.63,.12),(.85,.72),(.38,.88),(.16,.27)],[(.12,.58),(.9,.36)],[(.46,.1),(.65,.9)]]
    if kind=='BEND':return [[(.18,.13),(.18,.38)]+[(.65-.47*math.cos(t*math.pi/2/24),.38+.47*math.sin(t*math.pi/2/24)) for t in range(25)]+[(.87,.85)],[(.4,.13),(.4,.38)]+[(.65-.25*math.cos(t*math.pi/2/24),.38+.25*math.sin(t*math.pi/2/24)) for t in range(25)]+[(.87,.63)]]
    if kind=='EFFECT':return [[(.15,.25),(.85,.25)],[(.15,.5),(.85,.5)],[(.15,.75),(.85,.75)],[(.35,.14),(.35,.36)],[(.65,.39),(.65,.61)],[(.45,.64),(.45,.86)]]
    return [[(.2,.15),(.2,.85)],[(.5,.15),(.5,.85)],[(.8,.15),(.8,.85)],[(.1,.4),(.3,.4)],[(.4,.65),(.6,.65)],[(.7,.3),(.9,.3)]]


def usable_width(context,area,region):
    width=region.width
    if area.spaces.active.show_region_ui and getattr(context.preferences.system,'use_region_overlap',True):
        sidebar=next((r for r in area.regions if r.type=='UI' and r.width>1),None)
        if sidebar and sidebar.x>=region.x:width=max(240,width-sidebar.width)
    return width

def _draw():
    if not REGISTERED or STATE is None:return
    context=bpy.context
    if not context.area or context.area.as_pointer()!=STATE['area'] or not context.region or context.region.type!='WINDOW':return
    import gpu,blf
    from gpu_extras.batch import batch_for_shader
    blend=gpu.state.blend_get();lw=gpu.state.line_width_get()
    try:
        gpu.state.blend_set('ALPHA');gpu.state.line_width_set(1.4)
        shader=gpu.shader.from_builtin('UNIFORM_COLOR')
        rects,s=metrics(usable_width(context,context.area,context.region),context.region.height,STATE['group'],context.preferences.system.ui_scale,STATE['offset'])
        def rect(r,c):
            x,y,w,h=r;batch=batch_for_shader(shader,'TRIS',{'pos':[(x,y),(x+w,y),(x+w,y+h),(x,y),(x+w,y+h),(x,y+h)]});shader.bind();shader.uniform_float('color',c);batch.draw(shader)
        def lines(paths,r,c):
            x,y,w,h=r;coords=[]
            for path in paths:
                for a,b in zip(path,path[1:]):coords.extend([(x+a[0]*w,y+a[1]*h),(x+b[0]*w,y+b[1]*h)])
            if coords:
                batch=batch_for_shader(shader,'LINES',{'pos':coords});shader.bind();shader.uniform_float('color',c);batch.draw(shader)
        def glyph(key,ico,r,c):
            """Sharp icons: each designed icon is rasterised once at its exact on-screen pixel size
            (anti-aliased, same renderer as the panel icons), cached as a texture and drawn on whole
            pixels. Never draw icons as GPU lines; that is what looked pixelated."""
            from . import icon_set
            name={'effectors':'EFFECTORS','tools':'TOOLS','cloners':'CLONER','fields':'FIELDS','deformers':'DEFORMERS','effects':'EFFECTS','particles':'PARTICLES','curves':'CURVES','physics':'PHYSICS','D_CONFORM':'CONFORM'}.get(key,key)
            if name not in icon_set.ICONS:
                lines(icon_paths(ico),r,c);return
            x,y,w,h=r;px=max(8,int(round(w)))
            tex=icon_texture(name,px,c)
            gpu.state.blend_set('ALPHA')  # blf.draw switches blending off after every label
            x0=float(round(x));y0=float(round(y))
            img=gpu.shader.from_builtin('IMAGE')
            batch=batch_for_shader(img,'TRI_FAN',{'pos':[(x0,y0),(x0+px,y0),(x0+px,y0+px),(x0,y0+px)],'texCoord':[(0,0),(1,0),(1,1),(0,1)]})
            img.bind();img.uniform_sampler('image',tex);batch.draw(img)
        def text(label,r):
            x,y,w,h=r;blf.size(0,int(10*s))
            while label and blf.dimensions(0,label)[0]>w-6*s:label=label[:-1]
            tw=blf.dimensions(0,label)[0];blf.color(0,.88,.91,.95,1);blf.position(0,x+(w-tw)/2,y+5*s,0);blf.draw(0,label)
        rect(rects['panel'],(.065,.075,.095,.97))
        x,y,w,h=rects['panel'];rect((x,y,w,1*s),(.23,.28,.35,1))
        for key,label,ico in MAIN:
            if key not in rects:continue
            r=rects[key];bx,by,bw,bh=r
            selected=key==STATE['group'];hover=key==STATE['hover'];color=_colour(key)
            if selected or hover:rect(r,(.15,.18,.23,1) if hover else (.115,.14,.18,1))
            if selected:rect((bx+8*s,by,bw-16*s,2*s),color)
            size=round(20*s);glyph(key,ico,(bx+(bw-size)/2,by+16*s,size,size),color);text(label,r)
        if 'dropdown' in rects:
            rect(rects['dropdown'],(.065,.075,.095,.97))
            dx,dy,dw,dh=rects['dropdown'];rect((dx,dy+dh-1*s,dw,1*s),(.23,.28,.35,1))
            for key,label,ico in CHILDREN.get(STATE['group'],[]):
                if '#'+key in rects:
                    hx,hy,hw,hh=rects['#'+key]
                    blf.size(0,int(9*s));blf.color(0,.55,.6,.68,1);blf.position(0,hx+10*s,hy+6*s,0);blf.draw(0,label.upper())
                    gpu.state.blend_set('ALPHA');continue
                if key not in rects:continue
                r=rects[key];bx,by,bw,bh=r;color=_colour(key)
                if key==STATE['hover']:rect(r,(.15,.18,.23,1))
                size=round(18*s);glyph(key,ico,(bx+8*s,by+(bh-size)/2,size,size),color)
                blf.size(0,int(11*s));blf.color(0,.88,.91,.95,1);blf.position(0,bx+size+16*s,by+(bh-8*s)/2,0);blf.draw(0,label)
        for key,paths in [('close',[[ (.3,.3),(.7,.7)],[(.3,.7),(.7,.3)]]),('prev',[[ (.65,.3),(.35,.5),(.65,.7)]]),('next',[[ (.35,.3),(.65,.5),(.35,.7)]])]:
            if key in rects:
                r=rects[key]
                if STATE['hover']==key:rect(r,(.16,.19,.24,1))
                lines(paths,r,(.7,.75,.83,1))
    finally:gpu.state.blend_set(blend);gpu.state.line_width_set(lw)

def draw():
    try:_draw()
    except (ReferenceError,RuntimeError):pass

def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type=='VIEW_3D':area.tag_redraw()

@persistent
def stop(*args):
    global STATE
    STATE=None

def dispatch(action,context):
    if action in CHILDREN:
        STATE['group']='' if STATE['group']==action else action;STATE['offset']=0
    elif action in {'prev','next'}:STATE['offset']=max(0,STATE['offset']+(-1 if action=='prev' else 1))
    elif action=='CONFORM':
        if bpy.ops.studio_fields.add_conform.poll():bpy.ops.studio_fields.add_conform()
        else:return 'Select a mesh to conform first.'
    elif action=='DYNACURVE':bpy.ops.studio_fields.add_dynacurve()
    elif action.startswith('X_'):bpy.ops.studio_fields.add_effector(kind=action[2:])
    elif action=='T_POSEMORPH':
        if bpy.ops.studio_fields.add_posemorph.poll():bpy.ops.studio_fields.add_posemorph()
        else:return 'Select a mesh with shape keys first.'
    elif action.startswith('T_'):
        from .ui import cloner
        from .stack import target_cloner
        cl=target_cloner(context) or cloner(context)
        if cl is None:return 'Select a cloner first, then pick a tool.'
        bpy.ops.studio_fields.stack_add_layer(layer_type=action[2:],object_name=cl.name)
    elif action.startswith('P_'):
        from . import simulations
        return simulations.from_shelf(context,action[2:])
    elif action=='E_DISSOLVE':
        if bpy.ops.studio_fields.add_dissolve.poll():bpy.ops.studio_fields.add_dissolve()
        else:return 'Select the mesh to dissolve first.'
    elif action=='E_PARTICLES':bpy.ops.studio_fields.add_emitter(preset='NONE')
    elif action.startswith('EM_'):
        if action=='EM_OBJECT':
            ob=context.object
            if ob is None or not ob.select_get() or ob.type not in {'MESH','CURVE','CURVES'} or ob.sf.kind not in {'NONE','CLONER'}:return 'Select the mesh or curve to emit from first.'
        bpy.ops.studio_fields.add_emitter(preset='NONE',shape=action[3:])
    elif action.startswith('PM_'):
        from . import particles
        targets=particles.target_emitters(context)
        bpy.ops.studio_fields.pmod_add(kind=action[3:])
        if not targets:return 'Added. Select emitters and click Add to Selected Emitters to use it.'
    elif action=='E_WEIGHTMAP':
        if bpy.ops.studio_fields.add_weight_map.poll():bpy.ops.studio_fields.add_weight_map()
        else:return 'Select a mesh first.'
    elif action.startswith('F_'):bpy.ops.studio_fields.add_force(force=action[2:])
    elif action.startswith('C_'):bpy.ops.studio_fields.add_grid(layout=action[2:])
    elif action in {s[0] for s in FIELDS}:bpy.ops.studio_fields.add_field(shape=action)
    elif action.startswith('D_'):
        from . import engine,bend
        obj=context.object
        if obj and obj.sf.kind in {'BEND','TWIST','BULGE','TAPER','SHEAR'}:
            pairs=list(bend.targets(obj))
            if pairs:engine.activate(context,pairs[0][0])
        if bpy.ops.studio_fields.add_bend.poll():bpy.ops.studio_fields.add_bend(kind=action[2:])
        else:return 'Select a mesh target before adding a deformer.'

class SF_OT_toggle_shelf(bpy.types.Operator):
    bl_idname='studio_fields.toggle_shelf'
    bl_label='Studio Fields · Compact Toolbar'
    bl_description='Toggle the single-row launcher. Choose a group to reveal tools inline; edit settings in N or Modifier Properties'
    @classmethod
    def poll(cls,context):return context.area is not None and context.area.type=='VIEW_3D'
    def invoke(self,context,event):
        global STATE
        if STATE is not None:stop();redraw();return {'FINISHED'}
        self._token=time.monotonic_ns();STATE={'token':self._token,'area':context.area.as_pointer(),'window':context.window.as_pointer(),'group':'','offset':0,'hover':''}
        context.window_manager.modal_handler_add(self);context.area.tag_redraw();return {'RUNNING_MODAL'}
    def modal(self,context,event):
        if not REGISTERED or STATE is None or STATE.get('token')!=self._token:return {'CANCELLED'}
        match=next((a for w in context.window_manager.windows if w.as_pointer()==STATE['window'] for a in w.screen.areas if a.as_pointer()==STATE['area'] and a.type=='VIEW_3D'),None)
        if match is None:stop();return {'CANCELLED'}
        region=next((r for r in match.regions if r.type=='WINDOW'),None)
        if not region:stop();return {'CANCELLED'}
        x=event.mouse_x-region.x;y=event.mouse_y-region.y
        rects,_=metrics(usable_width(context,match,region),region.height,STATE['group'],context.preferences.system.ui_scale,STATE['offset'])
        hovered=next((k for k,r in rects.items() if k not in {'panel','dropdown'} and not k.startswith('#') and inside(r,x,y)),'')
        over=inside(rects['panel'],x,y) or ('dropdown' in rects and inside(rects['dropdown'],x,y))
        if event.type=='MOUSEMOVE' and STATE['hover']!=hovered:STATE['hover']=hovered;match.tag_redraw()
        if over:
            if event.type=='ESC' and event.value=='PRESS':stop();match.tag_redraw();return {'CANCELLED'}
            if event.type in {'WHEELUPMOUSE','WHEELDOWNMOUSE'} and event.value=='PRESS':
                dispatch('prev' if event.type=='WHEELUPMOUSE' else 'next',context);match.tag_redraw();return {'RUNNING_MODAL'}
            if event.type=='LEFTMOUSE' and event.value=='PRESS':
                if hovered=='close':stop();match.tag_redraw();return {'CANCELLED'}
                if hovered:
                    with context.temp_override(area=match,region=region):message=dispatch(hovered,context)
                    if message:self.report({'INFO'},message)
                    if hovered not in CHILDREN and hovered not in {'prev','next'}:
                        STATE['group']=''
                        # Actions run from this bar are nested inside it, so Blender records no
                        # undo step on its own: record one, or Ctrl+Z skips straight past them.
                        if not message:
                            label=next((l for k,l,_ in sum(CHILDREN.values(),[]) if k==hovered),hovered)
                            try:bpy.ops.ed.undo_push(message='Studio Fields: '+label)
                            except RuntimeError:pass
                match.tag_redraw();return {'RUNNING_MODAL'}
            if event.type in {'LEFTMOUSE','RIGHTMOUSE'}:return {'RUNNING_MODAL'}
        if STATE['group'] and event.type=='LEFTMOUSE' and event.value=='PRESS':STATE['group']='';match.tag_redraw()
        return {'PASS_THROUGH'}
    def cancel(self,context):stop();redraw()

def register():
    global HANDLE,REGISTERED
    bpy.utils.register_class(SF_OT_toggle_shelf);REGISTERED=True
    if stop not in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.append(stop)
    if not bpy.app.background:HANDLE=bpy.types.SpaceView3D.draw_handler_add(draw,(),'WINDOW','POST_PIXEL')

def unregister():
    global HANDLE,REGISTERED
    REGISTERED=False;stop()
    if HANDLE is not None:bpy.types.SpaceView3D.draw_handler_remove(HANDLE,'WINDOW');HANDLE=None
    if stop in bpy.app.handlers.load_pre:bpy.app.handlers.load_pre.remove(stop)
    bpy.utils.unregister_class(SF_OT_toggle_shelf)
