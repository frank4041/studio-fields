# SPDX-License-Identifier: GPL-3.0-or-later
"""One colour-coded icon system for the whole addon.

Icons are drawn from the same vector strokes as the shelf and rendered with anti-aliasing at
exactly Blender's icon resolution, so they are never resampled into blur or pixel steps.
They are regenerated whenever the drawing code changes, so they cannot drift.

Colour = category, everywhere (icons, guides, shelf, viewport colours):
    Cloners green · Fields blue · Deformers purple · Effects pink · Curves orange · Forces/Dynamics amber
"""
import math, os, struct, zlib, hashlib
import bpy

PALETTE={
    'CLONER':(0.40,0.85,0.63),
    'FIELD':(0.38,0.70,1.00),
    'DEFORMER':(0.85,0.61,1.00),
    'EFFECT':(1.00,0.45,0.55),
    'CURVE':(1.00,0.72,0.38),
    'FORCE':(1.00,0.82,0.30),
}
CATEGORY={'CLONER':'CLONER','GRID':'CLONER','RADIAL':'CLONER','LAYER':'CLONER',
    'FIELDS':'FIELD','FIELD':'FIELD','BOX':'FIELD','SPHERE':'FIELD','LINEAR':'FIELD','PLANE':'FIELD','NOISE':'FIELD','RANDOM':'FIELD','ATTRIBUTE':'FIELD',
    'BEND':'DEFORMER','TWIST':'DEFORMER','BULGE':'DEFORMER','TAPER':'DEFORMER','SHEAR':'DEFORMER','CONFORM':'DEFORMER','POSEMORPH':'DEFORMER','SHAPEKEY_DATA':'DEFORMER','EFFECTOR':'EFFECT',
    'DISSOLVE':'EFFECT','EMITTER':'EFFECT','PARTICLES':'EFFECT','WEIGHTMAP':'EFFECT',
    'DYNACURVE':'CURVE','FORCE':'FORCE','DYNAMICS':'FORCE'}
# Object kind -> icon name
KIND_ICON={'CLONER':'GRID','FIELD':'FIELDS','BEND':'BEND','TWIST':'TWIST','BULGE':'BULGE','TAPER':'TAPER','SHEAR':'SHEAR',
    'CONFORM':'CONFORM','POSEMORPH':'SHAPEKEY_DATA','EFFECTOR':'EFFECTS','DYNACURVE':'DYNACURVE','WEIGHTMAP':'WEIGHTMAP','EMITTER':'PARTICLES','DISSOLVE':'DISSOLVE',
    'PMODIFIER':'PMODIFIER'}
# Particles: emitters and contact/look modifiers are Effects (pink); motion modifiers are forces (amber).
PARTICLE_MOTION=('GRAVITY','WIND','TURBULENCE','DRAG','LIMIT','VORTEX','ATTRACT','CURVE','FOLLOW','SEPARATE','FLOCK')
PARTICLE_ICONS=('EM_OBJECT','EM_POINT','EM_DISC','EM_SPHERE','EM_BOX','PMODIFIER')+tuple('PM_'+k for k in PARTICLE_MOTION+('COLLIDE','KILL','FREEZE','STICKY','SPAWN','COLOR','SCALE','SPIN'))
CATEGORY.update({n:('FORCE' if n[3:] in PARTICLE_MOTION else 'EFFECT') for n in PARTICLE_ICONS})
PREVIEWS=None
VERSION='v4-design'


def colour(category):
    return PALETTE.get(CATEGORY.get(category,category),(0.8,0.8,0.8))


def kind_colour(obj):
    """Category colour for an object, used for guides and viewport colours."""
    s=obj.sf
    if s.kind=='FIELD' and s.force_type!='NONE':return PALETTE['FORCE']
    if s.kind=='PMODIFIER':return PALETTE['FORCE' if s.effects and s.effects[0].pmod in PARTICLE_MOTION else 'EFFECT']
    return colour(KIND_ICON.get(s.kind,s.kind))


def _circle(cx,cy,r,n=40,a0=0.0,a1=math.tau):
    return [(cx+r*math.cos(a0+(a1-a0)*t/n),cy+r*math.sin(a0+(a1-a0)*t/n)) for t in range(n+1)]


def paths(name):
    from .shelf import icon_paths
    if name=='GRID' or name=='CLONER':return icon_paths('GRID')
    if name in {'BOX','SPHERE','LINEAR','PLANE','NOISE','RANDOM','BEND','TWIST','BULGE','TAPER','SHEAR','RADIAL','FIELDS'}:return icon_paths(name)
    if name=='DYNACURVE':return [[(.12+.76*t/30,.5+.3*math.sin(t/30*math.tau)) for t in range(31)]]
    if name=='ATTRIBUTE':return [[(.15,.5),(.4,.82),(.85,.82),(.85,.18),(.4,.18),(.15,.5)],_circle(.38,.5,.07,16)]
    if name=='LAYER':return [[(.15,.32),(.5,.15),(.85,.32),(.5,.49),(.15,.32)],[(.15,.5),(.5,.67),(.85,.5)],[(.15,.68),(.5,.85),(.85,.68)]]
    if name=='CONFORM':return [_circle(.5,.64,.2,32),_circle(.5,-.55,.95,30,math.radians(62),math.radians(118))]
    if name=='DISSOLVE':
        out=[[(.15,.12),(.85,.12),(.85,.45),(.15,.45),(.15,.12)]]
        for i,(x,y,r) in enumerate([(.25,.6,.06),(.5,.58,.07),(.75,.62,.05),(.35,.78,.05),(.62,.8,.06),(.48,.93,.035)]):out.append(_circle(x,y,r,12))
        return out
    if name in {'PARTICLES','EMITTER'}:
        out=[[(.12,.15),(.12,.85)]]
        for x,y,r in [(.35,.5,.07),(.58,.72,.06),(.6,.32,.065),(.82,.55,.055),(.8,.18,.04),(.82,.88,.04)]:out.append(_circle(x,y,r,12))
        return out
    if name=='WEIGHTMAP':return [[(.15,.15),(.85,.15),(.85,.85),(.15,.85),(.15,.15)],[(.3,.15),(.3,.85)],[(.5,.15),(.5,.6)],[(.7,.15),(.7,.35)]]
    if name=='FORCE':return [[(.1,.7),(.62,.7)]+_circle(.62,.8,.1,10,-math.pi/2,math.pi/2)[::-1][:6],[(.1,.48),(.82,.48)]+_circle(.82,.38,.1,10,math.pi/2,-math.pi/2)[:6],[(.1,.26),(.55,.26)]]
    if name=='DYNAMICS':return [_circle(.5,.5,.36,40,0,math.tau*.82),_circle(.86,.5-.0,.07,12),[(.5,.5),(.5,.5)]]
    return icon_paths(name)


def _segments(strokes,size):
    segs=[]
    for path in strokes:
        pts=[(x*(size-1)+0.5,(1.0-y)*(size-1)+0.5) for x,y in path]
        segs.extend(zip(pts,pts[1:]))
    return segs


def _rows(strokes,rgb,size,width,dots=(),dot_radius=0.0):
    """Anti-aliased stroke rendering: coverage from exact distance to each segment."""
    segs=_segments(strokes,size);half=width*0.5
    rows=[]
    for py in range(size):
        row=bytearray([0])
        cy=py+0.5
        for px in range(size):
            cx=px+0.5;best=9e9
            for (ax,ay),(bx,by) in segs:
                dx=bx-ax;dy=by-ay;l=dx*dx+dy*dy
                t=0.0 if l<1e-9 else max(0.0,min(1.0,((cx-ax)*dx+(cy-ay)*dy)/l))
                ex=ax+t*dx-cx;ey=ay+t*dy-cy;d=ex*ex+ey*ey
                if d<best:best=d
            a=max(0.0,min(1.0,half+0.5-math.sqrt(best)))
            for dx_,dy_ in dots:
                d=math.hypot(cx-(dx_*(size-1)+0.5),cy-((1.0-dy_)*(size-1)+0.5))
                a=max(a,max(0.0,min(1.0,dot_radius*size+0.5-d)))
            row+=bytes((int(rgb[0]*255),int(rgb[1]*255),int(rgb[2]*255),int(a*255)))
        rows.append(bytes(row))
    return rows


def render(strokes,rgb,size=32,width=2.33,dots=(),dot_radius=0.0):
    """PNG bytes for the panel icon set."""
    raw=b''.join(_rows(strokes,rgb,size,width,dots,dot_radius))
    def chunk(tag,data):return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',size,size,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw,9))+chunk(b'IEND',b'')


def rgba(strokes,rgb,size,width,dots=(),dot_radius=0.0):
    """Flat RGBA floats, bottom row first (GPU texture order); same renderer as the PNG icons."""
    out=[]
    for row in reversed(_rows(strokes,rgb,size,width,dots,dot_radius)):
        out.extend(v/255.0 for v in row[1:])
    return out


DESIGN={'GRID':'C_GRID','CLONER':'CLONER','RADIAL':'C_RADIAL','LINEAR_CLONER':'C_LINEAR','HONEYCOMB':'C_HONEYCOMB','FIELDS':'FIELDS',
    'BOX':'BOX','SPHERE':'SPHERE','LINEAR':'LINEAR','PLANE':'PLANE','NOISE':'NOISE','RANDOM':'RANDOM','ATTRIBUTE':'ATTRIBUTE',
    'BEND':'D_BEND','TWIST':'D_TWIST','BULGE':'D_BULGE','TAPER':'D_TAPER','SHEAR':'D_SHEAR','CONFORM':'CONFORM','DEFORMERS':'DEFORMERS',
    'DISSOLVE':'E_DISSOLVE','PARTICLES':'E_PARTICLES','WEIGHTMAP':'E_WEIGHTMAP','EFFECTS':'EFFECTS','DYNACURVE':'DYNACURVE','CURVES':'CURVES',
    'FORCE':'F_WIND','WIND':'F_WIND','PUSH':'F_PUSH','TURBULENCE':'F_TURBULENCE','DYNAMICS':'F_TURBULENCE'}
DESIGN.update({n:n for n in PARTICLE_ICONS})
CATEGORY.update({'LINEAR_CLONER':'CLONER','HONEYCOMB':'CLONER','DEFORMERS':'DEFORMER','EFFECTS':'EFFECT','CURVES':'CURVE','WIND':'FORCE','PUSH':'FORCE','TURBULENCE':'FORCE'})


def design(name):
    """(strokes, dots) from the designed icon set, or None when it has no drawing for this name."""
    from . import icon_set
    key=DESIGN.get(name)
    if not key or key not in icon_set.ICONS:return None
    return icon_set.get(key)


NAMES=('GRID','CLONER','RADIAL','LINEAR_CLONER','HONEYCOMB','LAYER','DEFORMERS','EFFECTS','CURVES','WIND','PUSH','TURBULENCE','FIELDS','BOX','SPHERE','LINEAR','PLANE','NOISE','RANDOM','ATTRIBUTE','BEND','TWIST','BULGE','TAPER','SHEAR',
       'CONFORM','DISSOLVE','PARTICLES','WEIGHTMAP','DYNACURVE','FORCE','DYNAMICS')+PARTICLE_ICONS


def folder():
    try:return bpy.utils.extension_path_user(__package__,path='icons_generated',create=True)
    except Exception:
        d=os.path.join(bpy.utils.user_resource('CONFIG'),'studio_fields_icons');os.makedirs(d,exist_ok=True);return d


def build():
    global PREVIEWS
    import bpy.utils.previews
    if PREVIEWS is not None:
        bpy.utils.previews.remove(PREVIEWS)
        PREVIEWS=None
    pcoll=bpy.utils.previews.new()
    try:
        d=folder()
        for name in NAMES:
            rgb=colour(name);found=design(name)
            if found:
                from .icon_set import DOT_RADIUS
                strokes,dots=found;args=dict(dots=dots,dot_radius=DOT_RADIUS)
            else:strokes,dots,args=paths(name),[],{}
            key=hashlib.md5((VERSION+repr(strokes)+repr(dots)+repr(rgb)).encode()).hexdigest()[:10]
            path=os.path.join(d,f'{name.lower()}_{key}.png')
            if not os.path.exists(path):
                with open(path,'wb') as f:f.write(render(strokes,rgb,**args))
            pcoll.load(name,path,'IMAGE')
    except Exception:
        bpy.utils.previews.remove(pcoll)
        raise
    PREVIEWS=pcoll


def get(name):
    """icon_value for an addon icon name, or 0."""
    if PREVIEWS is None:return 0
    item=PREVIEWS.get(name) if name else None
    return item.icon_id if item else 0


def kind(k):
    return get(KIND_ICON.get(k,''))


RECOLOURED=False


def recolour_once():
    """Bring objects made by older versions onto the palette. Runs once per session, from the timer."""
    global RECOLOURED
    if RECOLOURED:return
    RECOLOURED=True
    for obj in bpy.data.objects:
        if obj.library or obj.sf.kind in {'NONE','EMITTER'}:continue
        if obj.sf.kind=='CLONER' and obj.sf.source:continue
        try:obj.color=(*kind_colour(obj),1.0)
        except (AttributeError,ReferenceError,TypeError):pass


def register():
    try:build()
    except Exception as exc:print('Studio Fields icons:',exc)


def unregister():
    global PREVIEWS
    if PREVIEWS is not None:
        import bpy.utils.previews
        bpy.utils.previews.remove(PREVIEWS);PREVIEWS=None
