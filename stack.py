# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene Stack: what is happening in the scene, grouped by the object it happens to.

Order is only shown (and only editable) where it really changes the result:
modifiers on one object, and layers inside one cloner. Fields are shown as tags
under the step they feed, because they are inputs, not steps.
"""
import json
import bpy,time
from bpy.props import StringProperty, EnumProperty, IntProperty

CTRL_KEYS=('sf_dissolve_controller','sf_weightmap_controller','sf_bend_controller','sf_conform_controller','sf_posemorph_controller')


def live_ctrl(obj,tree,keys=CTRL_KEYS):
    """The tool controller a modifier's tree points at, or None once it was deleted.
    Blender's Delete only unlinks a controller: it lingers in bpy.data while its own node
    trees still point at it, and its modifier stays (inert) on the mesh until undo or Refresh."""
    if tree is None:return None
    from . import shared_scene
    for k in keys:
        c=tree.get(k)
        if c:
            try:return c if shared_scene(obj,c) else None
            except ReferenceError:return None
    return None


def _links(effect):
    """(field, enabled, link index) for every Field slot in a stack."""
    return [(l.field,l.enabled,j) for j,l in enumerate(effect.fields) if l.kind=='FIELD' and l.field] if effect else []


SIM_LABEL={'DYNAMICS':'Clone Dynamics','SOFT_BODY':'Soft Body','CLOTH':'Cloth'}


def steps_for(obj):
    """Ordered steps acting on `obj`: (kind, key, label, icon, controller, links, enabled)."""
    s=obj.sf
    if s.kind=='NONE' and s.sim_native=='NONE' and not obj.modifiers:return []  # most objects: nothing to list
    from .panel import KIND_ICON
    from .simulations import _sim_layer
    out=[]
    if s.kind=='CLONER':
        for i,e in enumerate(s.effects):
            if e.layer_type=='SIM':continue
            if e.layer_type=='EFFECTOR':
                eff=e.effector
                out.append(('LAYER',str(i),eff.name if eff else 'Missing effector','EFFECTS',eff or obj,_links(eff.sf.effects[0] if eff and eff.sf.effects else None),e.enabled))
                continue
            out.append(('LAYER',str(i),e.name,'LAYER',obj,_links(e),e.enabled))
    # Simulations are steps of their own, with the Fields that drive them underneath.
    def sim_links(k):
        i=_sim_layer(obj,k);return _links(s.effects[i]) if i is not None else []
    if s.kind=='CLONER' and (s.dyn_enabled or 'DYNAMICS' in (s.sim_tabs or '')):
        out.append(('SIM','DYNAMICS','Clone Dynamics (simulation)','DYNAMICS',obj,sim_links('DYNAMICS'),s.dyn_enabled))
    if s.sim_native in {'SOFT_BODY','CLOTH'} and (s.kind=='CLONER' or (s.kind=='NONE' and obj.type=='MESH')):
        k=s.sim_native
        out.append(('SIM',k,SIM_LABEL[k]+' (simulation)','DYNAMICS',obj,sim_links(k),not s.sim_mute))
    for mod in obj.modifiers:
        tree=mod.node_group if mod.type=='NODES' else None
        ctrl=live_ctrl(obj,tree)
        if ctrl:
            out.append(('MOD',mod.name,ctrl.name,KIND_ICON.get(ctrl.sf.kind,'MODIFIER'),ctrl,_links(ctrl.sf.effects[0] if ctrl.sf.effects else None),mod.show_viewport))
    if s.kind=='EFFECTOR':
        out.append(('EFF','0',{'PLAIN':'Plain','RANDOM':'Random','STEP':'Step','TARGET':'Target','FORMULA':'Formula'}.get(s.effector_type,'Effector'),'EFFECTS',obj,_links(s.effects[0] if s.effects else None),s.effects[0].enabled if s.effects else True))
    if s.kind=='EMITTER':
        mod=next((m for m in obj.modifiers if m.type=='NODES'),None)
        out.append(('EMIT',mod.name if mod else '','Particles','PARTICLES',obj,_links(s.effects[0] if s.effects else None),mod.show_viewport if mod else True))
        from .particles import links,pmod_icon
        for i,l,m,e in links(obj):
            out.append(('PMOD',str(i),m.name,pmod_icon(e.pmod),m,_links(e),l.enabled))
    if s.kind=='PMODIFIER' and s.effects:
        from .particles import pmod_icon,PMOD_LABEL
        e=s.effects[0]
        out.append(('EFF','0',PMOD_LABEL.get(e.pmod,'Modifier'),pmod_icon(e.pmod),obj,_links(e),e.enabled))
    return out


def groups(context):
    scope=getattr(context.window_manager,'sf_stack_scope','SCENE')
    from .ui import editor_object
    focus=editor_object(context);sel=context.object
    # Every object in the scene is listed, effects or not. Tool controllers show under the
    # object they act on, and Fields under the step they drive (unused Fields stay listed).
    all_steps={o:steps_for(o) for o in context.scene.objects}
    related=set()
    if focus is not None:
        related.add(focus)
        if sel is not None:related.add(sel)
        for o,st in all_steps.items():
            for kind,key,label,icon,ctrl,links,en in st:
                if ctrl in related or o in related:related.add(o)
    linked={f for st in all_steps.values() for step in st if step[0]!='MOD' for f,_,_ in step[5]}
    used_effectors={l.effector for o in context.scene.objects if o.sf.kind=='CLONER' for l in o.sf.effects if l.layer_type=='EFFECTOR' and l.effector}
    used_effectors|={l.p_modifier for o in context.scene.objects if o.sf.kind=='EMITTER' for l in o.sf.effects if l.layer_type=='PMOD' and l.p_modifier}
    # Big scenes: list only objects that carry or feed a Studio Fields effect, so the Stack
    # stays usable (and quick to refresh) in files with thousands of objects.
    big=len(all_steps)>BIG_SCENE
    if big:
        feeds=set()
        for o in all_steps:
            sf=o.sf
            if sf.kind=='NONE':continue
            for p in ('source','curve_object','dyna_mesh','track_target'):
                v=getattr(sf,p,None)
                if isinstance(v,bpy.types.Object):feeds.add(v)
    HIDDEN[0]=0
    result=[]
    for o,st in all_steps.items():
        if big and not st and o.sf.kind=='NONE' and o not in feeds and o not in related:
            HIDDEN[0]+=1;continue
        if o.sf.kind in {'WEIGHTMAP','DISSOLVE','BEND','TWIST','BULGE','TAPER','SHEAR','CONFORM','POSEMORPH'}:continue
        if o.type in {'LIGHT','CAMERA','LIGHT_PROBE','SPEAKER'}:continue  # scene furniture, never effects
        if o.sf.kind=='FIELD' and o in linked:continue
        if o.sf.kind in {'EFFECTOR','PMODIFIER'} and o in used_effectors:continue
        if scope=='OBJECT' and o not in related:continue
        result.append((o,st))
    return result


# ---- list data: runtime rows kept in sync by the update timer (never written while drawing) ----
SYNCING=False
SHOWN=[0.0]
BIG_SCENE=1500  # above this many objects the Stack lists only Studio Fields objects
HIDDEN=[0]
LAST_SCAN=[0.0]


class SF_StackItem(bpy.types.PropertyGroup):
    owner: bpy.props.PointerProperty(type=bpy.types.Object)
    ctrl: bpy.props.PointerProperty(type=bpy.types.Object)
    kind: StringProperty()
    key: StringProperty()
    label: StringProperty()
    icon: StringProperty()
    depth: IntProperty()
    enabled: bpy.props.BoolProperty(default=True)
    movable: bpy.props.BoolProperty(default=False)
    error: bpy.props.BoolProperty(default=False)
    node: StringProperty()
    children: bpy.props.BoolProperty(default=False)
    collapsed: bpy.props.BoolProperty(default=False)
    pkind: StringProperty()
    tags: StringProperty()
    gowner: bpy.props.PointerProperty(type=bpy.types.Object)
    link: IntProperty(default=-1)
    greyed: bpy.props.BoolProperty(default=False)  # a row above it is hidden or off; its own eye is `enabled`
    solo: bpy.props.BoolProperty(default=False)
    dim: bpy.props.BoolProperty(default=False)  # a Field in a stack where another Field is soloed
    baked: bpy.props.BoolProperty(default=False)


TYPE_ICON={'MESH':'MESH_DATA','CURVE':'CURVE_DATA','SURFACE':'SURFACE_DATA','FONT':'FONT_DATA','CAMERA':'CAMERA_DATA','LIGHT':'LIGHT','EMPTY':'EMPTY_DATA','GPENCIL':'OUTLINER_DATA_GREASEPENCIL','GREASEPENCIL':'OUTLINER_DATA_GREASEPENCIL','ARMATURE':'ARMATURE_DATA','LATTICE':'LATTICE_DATA','VOLUME':'VOLUME_DATA','POINTCLOUD':'POINTCLOUD_DATA','CURVES':'CURVES_DATA','META':'META_DATA','SPEAKER':'SPEAKER','LIGHT_PROBE':'LIGHTPROBE_SPHERE'}


def collapsed_set(wm):
    return set(x for x in (wm.get('_sf_collapsed') or '').split('|') if x)


def rows(context):
    """Tree rows, like an object manager: object > its own steps > cloners made from it >
    their steps > the Fields driving each step. Every level with children can be collapsed."""
    from .panel import KIND_ICON
    from . import identity
    shut=collapsed_set(context.window_manager)
    nodes={};order=[];kids={};up={};gp={}  # gp: rows shown under a source, greyed by their real home
    ids={};taken={}
    def sid(idb,tag):
        """Node key from the saved id, so renaming keeps a row open or closed."""
        k=ids.get(idb.session_uid)
        if k is None:
            u=identity.persistent(idb)
            # linked data, or a Shift+D copy that has no id of its own yet: use the name
            if not u or taken.setdefault(tag+u,idb.session_uid)!=idb.session_uid:u='~'+idb.name_full
            k=ids[idb.session_uid]=tag+u
        return k
    def add(node,parent,row,is_group=0):
        if node in nodes:return
        nodes[node]=row;order.append(node);up[node]=parent;kids.setdefault(parent,[]).append((is_group,node))
    scene_objs=context.scene.objects
    root=context.scene.collection
    parent_of={}
    def walk_cols(c):
        for ch in c.children:parent_of[ch]=c;walk_cols(ch)
    walk_cols(root)
    # Object -> its collection, built once. Object.users_collection searches every collection
    # in the file on each call, which made this scan grow with the square of the object count.
    home_of={}
    for c in parent_of:
        for o in c.objects:home_of.setdefault(o,c)
    def col_node(c):
        """Row for a Blender collection (and its parents), like the Outliner. '' = scene root."""
        if c is None or c==root:return ''
        node=sid(c,'c:')
        if node not in nodes:
            parent=col_node(parent_of.get(c))
            lc=layer_collection(context.view_layer,c)
            add(node,parent,dict(owner=None,ctrl=None,kind='COLLECTION',key=c.name,label=c.name,icon='OUTLINER_COLLECTION',
                enabled=not (lc and (lc.hide_viewport or lc.exclude)),gowner=None),1)
        return node
    def home(o):
        return home_of.get(o)
    sources={o.sf.source.name for o in scene_objs if o.sf.kind=='CLONER' and o.sf.source and o.sf.source.name in scene_objs}
    listed=groups(context)
    names={o.name for o,_ in listed}
    for obj,st in listed:
        src=obj.sf.source if obj.sf.kind=='CLONER' else None
        parent=col_node(home(obj))
        if src is not None and src.name in scene_objs:
            # Shown under its source for reading only: a hidden source (or the hidden Sources
            # collection) must not grey a live cloner. Its real parent or collection does.
            gp[sid(obj,'o:')]=sid(obj.parent,'o:') if obj.parent is not None and obj.parent.name in names else parent
            sp=col_node(home(src));parent=sid(src,'o:')
            add(parent,sp,dict(owner=src,ctrl=src,kind='GROUP',key='',label=src.name,icon=TYPE_ICON.get(src.type,'OBJECT_DATA'),enabled=not src.hide_get(),gowner=src),2)
        elif obj.parent is not None and obj.parent.name in names:
            parent=sid(obj.parent,'o:')  # children sit under their parent, like an object manager
        ok=sid(obj,'o:')
        add(ok,parent,dict(owner=obj,ctrl=obj,kind='GROUP',key='',label=obj.name,icon=KIND_ICON.get(obj.sf.kind) or TYPE_ICON.get(obj.type,'OBJECT_DATA'),enabled=not obj.hide_get(),gowner=obj),2)
        tags=[]
        for kind,key,label,icon,ctrl,links,enabled in st:
            if kind=='MOD':
                # Deformers and other modifier tools are tags on the object's row, not rows.
                m=obj.modifiers.get(key);inh=bool(m and m.node_group and m.node_group.get('sf_inherited'))
                tags.append([key,icon,bool(enabled),ctrl.name,inh,label]);continue
            sk=ok+'/'+kind+':'+key
            add(sk,ok,dict(owner=obj,ctrl=ctrl,kind=kind,key=key,label=label,icon=icon,enabled=enabled,gowner=obj,
                           error=bool(getattr(ctrl.sf,'sf_error','')),baked=bake_state(obj,kind,key)))
            solos=soloed(obj,ctrl,kind,key) if links else set()
            for f,en,j in links:
                add(sk+'/f:'+str(j),sk,dict(owner=f,ctrl=ctrl,kind='FIELD',key=key,pkind=kind,link=j,label=f.name,
                    icon='FORCE' if f.sf.force_type!='NONE' else (f.sf.shape or 'FIELDS'),enabled=en,gowner=obj,
                    solo=j in solos,dim=bool(solos) and j not in solos))
        if tags:nodes[ok]['tags']=json.dumps(tags)
    out=[]
    def chain_off(n):
        seen=set()
        while n and n in nodes and n not in seen:
            seen.add(n)
            if not nodes[n].get('enabled',True):return True
            n=gp.get(n,up.get(n))
        return False
    def walk(parent,depth,hidden,off=False):
        # an object's own steps come before the cloners made from it
        # steps first, then child collections, then objects (Outliner order)
        for is_group,node in sorted(kids.get(parent,[]),key=lambda t:int(t[0])):
            row=nodes[node];g=chain_off(gp[node]) if node in gp else off
            if not hidden:
                r=dict(row);r.update(depth=depth,node=node,children=bool(kids.get(node)),collapsed=node in shut,greyed=g)
                out.append(r)
            walk(node,depth+1,hidden or node in shut,g or not row.get('enabled',True))
    walk('',0,False)
    return out


def layer_collection(view_layer,collection):
    if view_layer is None:return None
    stack=[view_layer.layer_collection]
    while stack:
        lc=stack.pop()
        if lc.collection==collection:return lc
        stack.extend(lc.children)
    return None


class _Ctx:
    def __init__(self):
        c=bpy.context;self.window_manager=c.window_manager;self.scene=c.scene;self.view_layer=c.view_layer
        self.object=c.view_layer.objects.active if c.view_layer else None


LAST_SYNC=[None]


def sync():
    """Rebuild the list when the scene's stack changes, and follow the current selection."""
    global SYNCING
    wm=bpy.context.window_manager
    if wm is None or not hasattr(wm,'sf_stack'):return
    ctx=_Ctx()
    try:upgrade_collapsed(wm)
    except Exception as exc:print('Studio Fields stack:',exc)
    # Re-scan the scene only when something could have changed it: a depsgraph update,
    # a different active object / modifier / layer, a collapse, the scope, or a forced refresh.
    from . import updates
    act=ctx.object
    try:stamp=(updates.STAMP,act.name_full if act else '',act.modifiers.active.name if act and act.modifiers.active else '',act.sf.active_effect if act else -1,
                wm.get('_sf_collapsed'),wm.sf_stack_scope,ctx.scene.name if ctx.scene else '',bool(wm.get('_sf_stack_sig')))
    except Exception:stamp=None
    if stamp is not None and stamp==LAST_SYNC[0]:return
    # The scan walks the whole scene, so only do it while the Stack list is on screen, and
    # while the scene keeps changing (dragging, sliders) at most a few times a second.
    now=time.monotonic()
    if now-SHOWN[0]>3.0:return
    only_edit=stamp is not None and LAST_SYNC[0] is not None and stamp[1:]==LAST_SYNC[0][1:]
    if only_edit and now-LAST_SCAN[0]<0.3:return
    LAST_SCAN[0]=now
    LAST_SYNC[0]=stamp
    data=rows(ctx)
    sig=repr([(r['owner'].name if r.get('owner') else '',r['ctrl'].name if r.get('ctrl') else '',r['kind'],r['key'],r['label'],r['icon'],r['depth'],r['enabled'],r.get('error'),r['node'],r['children'],r['collapsed'],r.get('link',-1),r.get('tags',''),r.get('greyed'),r.get('solo'),r.get('dim'),r.get('baked')) for r in data])
    SYNCING=True
    try:
        if wm.get('_sf_stack_sig')!=sig:
            wm.sf_stack.clear()
            for r in data:
                it=wm.sf_stack.add()
                for k in ('owner','ctrl','kind','key','label','icon','depth','enabled','node','children','collapsed','pkind','gowner','link','tags','greyed','solo','dim','baked'):
                    if k in r and r[k] is not None:setattr(it,k,r[k])
                it.error=bool(r.get('error'));it.movable=r['kind'] not in {'GROUP','COLLECTION'}
            wm['_sf_stack_sig']=sig
            for win in wm.windows:
                for area in win.screen.areas:
                    if area.type in {'VIEW_3D','PROPERTIES'}:area.tag_redraw()
        from .ui import editor_object
        focus=editor_object(ctx)
        cur=wm.sf_stack[wm.sf_stack_index] if 0<=wm.sf_stack_index<len(wm.sf_stack) else None
        def shows(it):
            # The row already stands for the object you clicked.
            if it is None:return False
            if it.ctrl==focus:return True
            if it.kind=='FIELD':return it.owner==focus
            return it.owner==focus and (it.ctrl is None or it.ctrl.sf.kind not in {'EFFECTOR','FIELD'})
        if focus is not None and not shows(cur):
            pick=next((i for i,it in enumerate(wm.sf_stack) if it.kind=='GROUP' and it.owner==focus),None)
            if pick is None:
                pick=next((i for i,it in enumerate(wm.sf_stack) if it.kind not in {'GROUP','FIELD','COLLECTION'} and it.ctrl==focus
                           and (it.kind!='LAYER' or it.ctrl!=it.owner or focus.sf.active_effect==int(it.key))),None)
            if pick is None:
                pick=next((i for i,it in enumerate(wm.sf_stack) if it.kind=='FIELD' and it.owner==focus),None)
            if pick is not None:wm.sf_stack_index=pick
    finally:SYNCING=False


def select_step(context,owner,kind,key):
    from .engine import activate
    obj=owner
    if obj is None:return
    if kind=='MOD' and key in obj.modifiers:
        activate(context,obj);obj.modifiers.active=obj.modifiers[key]
    elif kind=='LAYER' and obj.sf.effects[int(key)].layer_type=='EFFECTOR' and obj.sf.effects[int(key)].effector:
        obj.sf.active_effect=int(key);activate(context,obj.sf.effects[int(key)].effector)
    elif kind=='LAYER' and obj.sf.effects[int(key)].layer_type in {'SIM','GROW'}:
        from .simulations import focus_sim
        e=obj.sf.effects[int(key)];activate(context,obj);focus_sim(obj,'POP' if e.layer_type=='GROW' else e.sim_kind)
    elif kind=='LAYER':
        from .panel import base_index
        activate(context,obj);obj.sf.active_effect=int(key)
        obj.sf.ui_cloner_tab='FIELDS' if int(key)==base_index(obj) else 'LAYERS'
    elif kind in {'DYN','SIM'}:
        activate(context,obj);obj.sf.ui_cloner_tab='DYNAMICS'
        if kind=='SIM':
            from .simulations import focus_sim
            focus_sim(obj,key)
    elif kind=='PMOD':
        m=obj.sf.effects[int(key)].p_modifier if int(key)<len(obj.sf.effects) else None
        activate(context,m or obj)
    else:activate(context,obj)


LAST_PICK=[0.0,-1]


def on_pick(self,context):
    if SYNCING:return
    wm=context.window_manager
    import time
    LAST_PICK[0]=time.time();LAST_PICK[1]=wm.sf_stack_index
    if not 0<=wm.sf_stack_index<len(wm.sf_stack):return
    it=wm.sf_stack[wm.sf_stack_index]
    # Hidden objects (a cloner's source) can't be selected; edit them through the panel instead.
    g=it.gowner
    if g is not None and g.name not in context.view_layer.objects:
        wm['sf_focus']=g.name;wm['sf_focus_sel']=context.object.name if context.object else ''
        for a in context.screen.areas if context.screen else []:a.tag_redraw()
        return
    wm['sf_focus']=''
    try:select_step(context,it.owner,it.kind,it.key)
    except Exception as exc:print('Studio Fields stack:',exc)
    for a in context.screen.areas if context.screen else []:a.tag_redraw()


def _iv(name):
    from .ui import iv
    return iv(name)


class SF_UL_stack(bpy.types.UIList):
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        if item.owner is None and item.kind!='COLLECTION':return
        row=layout.row(align=True)
        if item.depth:row.separator(factor=1.6*item.depth)
        if item.children:
            row.operator('studio_fields.stack_collapse',text='',icon='DISCLOSURE_TRI_RIGHT' if item.collapsed else 'DISCLOSURE_TRI_DOWN',emboss=False).node=item.node
        else:row.label(text='',icon='BLANK1')
        body=row.row(align=True);body.active=item.enabled and not item.greyed and not item.dim
        named=name_target(item)
        # An emboss-less name: click still picks the row, double-click or Ctrl+click renames.
        if named is not None:body.prop(named,'name',text='',emboss=False,**_iv(item.icon))
        else:body.label(text=item.label,**_iv(item.icon))
        if item.solo:row.label(text='',icon='SOLO_ON')
        if item.baked:row.operator('studio_fields.stack_baked',text='',icon='FILE_CACHE',emboss=False).index=index
        if item.error:row.label(text='',icon='ERROR')
        if item.tags and item.owner is not None:
            # Tags, like Cinema 4D: click turns that deformer on/off here, Ctrl+click edits it.
            tags=row.row(align=True)
            for name,ticon,on,ctrl,inh,label in json.loads(item.tags):
                sub=tags.row(align=True);sub.active=on
                op=sub.operator('studio_fields.stack_tag',text='',emboss=False,**_iv(ticon));op.target=item.owner.name;op.modifier=name
        d=row.operator('studio_fields.stack_drag',text='',icon='VIEW_PAN',emboss=False);d.index=index
        t=row.operator('studio_fields.stack_toggle',text='',icon='HIDE_OFF' if item.enabled else 'HIDE_ON',emboss=False);t.index=index


class SF_OT_stack_collapse(bpy.types.Operator):
    bl_idname='studio_fields.stack_collapse';bl_label='Collapse / Expand'
    bl_description='Show or hide everything under this row'
    node:StringProperty()
    def execute(self,context):
        wm=context.window_manager;toggle_collapsed(wm,self.node)
        sync()
        for a in context.screen.areas if context.screen else []:a.tag_redraw()
        return {'FINISHED'}


def toggle_collapsed(wm,node):
    shut=collapsed_set(wm);shut.symmetric_difference_update({node})
    wm['_sf_collapsed']='|'.join(sorted(shut));wm['_sf_stack_sig']=''


def upgrade_collapsed(wm):
    """Older files keyed collapsed rows by name ('obj:Cube/...'); switch them to saved ids,
    once. Rows whose object or collection is gone are dropped. Runs in sync(), never in draw."""
    old=collapsed_set(wm)
    if not any(k.startswith(('obj:','col:')) for k in old):return False
    from . import identity
    new=set()
    for k in old:
        if not k.startswith(('obj:','col:')):new.add(k);continue
        tag,pool='o:',bpy.data.objects
        if k.startswith('col:'):tag,pool='c:',bpy.data.collections
        rest=k[4:]
        # names may contain '/', so try the longest name first
        for cut in sorted([i for i,ch in enumerate(rest) if ch=='/']+[len(rest)],reverse=True):
            idb=pool.get(rest[:cut])
            if idb is not None:
                u=identity.persistent(idb)
                if u:new.add(tag+u+rest[cut:])
                break
    wm['_sf_collapsed']='|'.join(sorted(new));wm['_sf_stack_sig']=''
    return True


def current(context):
    wm=context.window_manager
    return wm.sf_stack[wm.sf_stack_index] if 0<=wm.sf_stack_index<len(wm.sf_stack) else None


def draw(layout,context):
    from .ui import section, note
    box=section(layout,'scene_stack','Stack')
    if box is None:return
    SHOWN[0]=time.monotonic()  # lets the timer keep the list current only while it is visible
    wm=context.window_manager
    box.row(align=True).prop(wm,'sf_stack_scope',expand=True)
    if not len(wm.sf_stack):
        box.menu('SF_MT_stack_add',text='Add',icon='ADD')
        note(box,'Nothing yet. Effects you add appear here, grouped by the object they change.');return
    if HIDDEN[0]:
        note(box,f'Big scene: {HIDDEN[0]} objects without Studio Fields effects are not listed.')
    row=box.row()
    row.template_list('SF_UL_stack','',wm,'sf_stack',wm,'sf_stack_index',rows=6)
    col=row.column(align=True)
    col.menu('SF_MT_stack_add',text='',icon='ADD')
    col.operator('studio_fields.stack_remove',text='',icon='REMOVE')
    col.separator()
    col.operator('studio_fields.stack_new_collection',text='',icon='COLLECTION_NEW')
    col.separator()
    col.operator('studio_fields.stack_move',text='',icon='TRIA_UP').direction=-1
    col.operator('studio_fields.stack_move',text='',icon='TRIA_DOWN').direction=1
    col.separator()
    col.operator('studio_fields.stack_duplicate',text='',icon='DUPLICATE')
    col.operator('studio_fields.stack_copy',text='',icon='COPYDOWN')
    col.operator('studio_fields.stack_paste',text='',icon='PASTEDOWN')


def _row_emitter(it):
    o=it.gowner if it is not None else None
    return o if o is not None and o.sf.kind=='EMITTER' else None


class SF_OT_stack_copy(bpy.types.Operator):
    bl_idname='studio_fields.stack_copy';bl_label='Copy Particle Modifiers'
    bl_description='Copy the selected particle modifier, or every modifier of the selected emitter, to paste onto other emitters'
    @classmethod
    def poll(cls,context):
        if _row_emitter(current(context)) is None:cls.poll_message_set('Select an emitter or one of its particle modifiers');return False
        return True
    def execute(self,context):
        from . import particles
        it=current(context);em=_row_emitter(it)
        n=particles.copy_modifiers(em,int(it.key) if it.kind=='PMOD' else -1)
        if not n:self.report({'WARNING'},'Nothing to copy');return {'CANCELLED'}
        self.report({'INFO'},f'Copied {n} modifier'+('s' if n>1 else ''));return {'FINISHED'}


class SF_OT_stack_paste(bpy.types.Operator):
    bl_idname='studio_fields.stack_paste';bl_label='Paste Particle Modifiers'
    bl_description='Paste copied particle modifiers onto the selected emitter as its own copies. Shift+click: paste linked (shared)'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,context):
        from . import particles
        if not particles.CLIPBOARD:cls.poll_message_set('Copy a particle modifier first');return False
        if _row_emitter(current(context)) is None:cls.poll_message_set('Select the emitter to paste onto');return False
        return True
    def invoke(self,context,event):
        self.linked=event.shift;return self.execute(context)
    linked:bpy.props.BoolProperty(default=False,options={'SKIP_SAVE'})
    def execute(self,context):
        from . import particles
        n=particles.paste_modifiers(context,[_row_emitter(current(context))],self.linked)
        if not n:self.report({'WARNING'},'The copied modifiers are gone or already there');return {'CANCELLED'}
        context.window_manager['_sf_stack_sig']='';sync()
        self.report({'INFO'},f'Pasted {n} modifier'+('s' if n>1 else ''));return {'FINISHED'}



class SF_OT_stack_move(bpy.types.Operator):
    bl_idname='studio_fields.stack_move';bl_label='Move Step'
    bl_description='Move the selected step up or down within its object. Top runs first'
    bl_options={'UNDO'}
    direction:IntProperty(default=-1)
    @classmethod
    def poll(cls,context):
        it=current(context);return it is not None and it.movable
    def execute(self,context):
        it=current(context);obj=it.owner
        keys=[x[1] for x in sf_steps(obj,it.kind)]
        if it.key not in keys:return {'CANCELLED'}
        new_key=move(obj,it.kind,it.key,keys.index(it.key)+self.direction,context)
        if it.kind=='LAYER':
            from . import engine;engine.build_cloner(obj)
        elif it.kind=='PMOD':
            from . import particles;particles.build(obj,force=True)
        select_step(context,obj,it.kind,new_key)
        return {'FINISHED'}


class SF_OT_stack_remove(bpy.types.Operator):
    bl_idname='studio_fields.stack_remove';bl_label='Remove Step'
    bl_description='Delete the selected row. Fields, effectors and objects are deleted; a layer is removed from its cloner'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,context):
        it=current(context);return it is not None
    def execute(self,context):
        it=current(context);obj=it.owner;ctrl=it.ctrl;kind=it.kind;key=it.key
        from . import engine
        def delete(o):
            if o is None:return
            data=o.data;bpy.data.objects.remove(o,do_unlink=True)
            if data is not None and getattr(data,'users',1)==0 and isinstance(data,bpy.types.Mesh):bpy.data.meshes.remove(data)
        # Deleting a guide in the Stack deletes the guide itself, like the Outliner.
        if kind=='FIELD' or (kind=='GROUP' and obj is not None) or kind=='EFF':
            victim=obj if kind!='EFF' else it.gowner
            if victim is not None and victim.sf.kind=='PMODIFIER':
                from . import particles;particles.delete_modifier(victim)
            else:delete(victim)
            engine.prune_missing()
            context.window_manager['_sf_stack_sig']='';return {'FINISHED'}
        if kind=='LAYER' and it.gowner and it.gowner.sf.effects[int(key)].layer_type=='EFFECTOR':
            delete(it.gowner.sf.effects[int(key)].effector);engine.prune_missing()
            context.window_manager['_sf_stack_sig']='';return {'FINISHED'}
        if kind=='COLLECTION':
            col=bpy.data.collections.get(key)
            if col:unpack_collection(context,col)
            context.window_manager['_sf_stack_sig']='';return {'FINISHED'}
        ov=lambda o:context.temp_override(object=o,active_object=o,selected_objects=[o])
        if kind=='LAYER':
            obj=it.gowner;obj.sf.active_effect=int(key)
            with ov(obj):bpy.ops.studio_fields.effect_remove()
        elif kind=='DYN' or (kind=='SIM' and key=='DYNAMICS'):obj.sf.dyn_enabled=False
        elif kind=='SIM':
            with ov(obj):bpy.ops.studio_fields.sim_native(mode='NONE')
        elif kind=='EMIT':bpy.data.objects.remove(obj,do_unlink=True)
        elif kind=='PMOD':
            # Like effectors: deleting the row deletes the modifier object (and its effect everywhere).
            from . import particles
            m=it.ctrl if it.ctrl is not None and it.ctrl.sf.kind=='PMODIFIER' else None
            if m is not None:
                try:particles.delete_modifier(m)
                except ValueError as exc:self.report({'WARNING'},str(exc));return {'CANCELLED'}
            for u in [o for o in bpy.data.objects if o.sf.kind=='EMITTER']:particles.build(u)
        elif kind=='MOD' and ctrl is not None:
            k=ctrl.sf.kind
            op={'DISSOLVE':'detach_dissolve','WEIGHTMAP':'detach_weight_map','CONFORM':'detach_conform','POSEMORPH':'detach_posemorph'}.get(k,'detach_bend')
            with ov(ctrl):getattr(bpy.ops.studio_fields,op)(controller_name=ctrl.name,target_name=obj.name)
        context.window_manager['_sf_stack_sig']=''
        return {'FINISHED'}


class SF_OT_stack_duplicate(bpy.types.Operator):
    bl_idname='studio_fields.stack_duplicate';bl_label='Duplicate'
    bl_description='Duplicate the selected row. Particle modifiers and Fields get their own copy right below the original; a cloner layer is copied to the bottom; objects and effectors are copied in place'
    bl_options={'UNDO'}
    @classmethod
    def poll(cls,context):
        why=duplicate_problem(context,current(context))
        if why:cls.poll_message_set(why)
        return why is None
    def execute(self,context):
        try:duplicate_row(context,current(context))
        except (RuntimeError,ValueError,ReferenceError) as exc:self.report({'WARNING'},'Could not duplicate: '+str(exc));return {'CANCELLED'}
        context.window_manager['_sf_stack_sig']='';sync()
        return {'FINISHED'}


DUP_KINDS={'FIELD','CLONER','DYNACURVE'}  # studio_fields.duplicate gives these their own managed nodes


def duplicate_problem(context,it):
    """Why this Stack row can't be duplicated (shown on the greyed-out button), or None."""
    if it is None:return 'Select a row in the Stack first'
    k=it.kind
    if k=='COLLECTION':return 'Collections can\'t be duplicated here. Duplicate the objects in it instead'
    if k=='SIM':return 'A simulation can\'t be duplicated: an object has one of each kind'
    if k=='MOD':return 'Deformers can\'t be duplicated here. Use the deformer on another object instead'
    if k=='EMIT':return 'This is the emitter itself. Duplicate the emitter object (the row above) instead'
    if k=='LAYER':return None if it.owner is not None else 'This layer is missing'
    if k=='PMOD':return None if it.ctrl is not None and it.ctrl.sf.kind=='PMODIFIER' else 'This modifier is missing'
    if k=='FIELD':
        try:ok=it.owner is not None and _effect_for(it.gowner,it.ctrl,it.pkind,it.key)[0] is not None
        except (IndexError,ValueError,AttributeError):ok=False
        return None if ok else 'This Field link is missing'
    if k in {'GROUP','EFF'}:
        o=it.gowner
        if o is None:return 'This object is missing'
        if o.sf.kind in DUP_KINDS or o.sf.kind=='PMODIFIER':return None
        if o.name not in context.view_layer.objects or not o.visible_get():return 'Show it first: hidden objects can\'t be duplicated'
        return None
    return 'This row can\'t be duplicated'


def duplicate_row(context,it):
    """Duplicate what a Stack row stands for. Returns the new object (a layer: its index)."""
    k=it.kind
    if k=='LAYER':
        obj=it.owner;obj.sf.active_effect=int(it.key)
        with context.temp_override(object=obj,active_object=obj,selected_objects=[obj]):bpy.ops.studio_fields.effect_duplicate()
        return obj.sf.active_effect
    if k=='PMOD':return duplicate_pmod(context,it.gowner,int(it.key))
    if k=='FIELD':return duplicate_field(context,it.gowner,it.ctrl,it.pkind,it.key,it.link)
    return duplicate_object(context,it.gowner)


def duplicate_object(context,o):
    """An independent copy of an object: Studio Fields' own duplicate where it has one,
    else Blender's. Selected and active afterwards, like Shift+D."""
    from . import identity
    from .engine import activate
    if o.sf.kind=='PMODIFIER':new=copy_pmod(o);activate(context,new)
    else:
        if o.sf.kind in DUP_KINDS:
            col=next(iter(o.users_collection),None) or context.scene.collection
            with context.temp_override(object=o,active_object=o,selected_objects=[o],collection=col):bpy.ops.studio_fields.duplicate()
        else:
            activate(context,o);bpy.ops.object.duplicate()
        new=context.view_layer.objects.active
        if new is None or new==o:raise RuntimeError('no copy was made')
    identity.repair([o,new])  # the copy gets its own saved id
    _drop_memory(new)
    return new


def _drop_memory(copy):
    """Cascade memory and bake marks describe the original: a copy starts without them."""
    from .identity import STALE
    for k in STALE:
        if k in copy:del copy[k]


def copy_pmod(m):
    """Independent copy of a particle modifier object: its own p_uid, and its own copies of the
    colour ramp and scale curve groups, so editing one never changes the other."""
    from . import particles, identity
    m2=m.copy()
    if m.data is not None:m2.data=m.data.copy()
    ad=m2.animation_data
    if ad is not None and ad.action is not None:
        try:ad.action=ad.action.copy()
        except (AttributeError,RuntimeError):pass
    for c in m.users_collection:c.objects.link(m2)
    identity.repair([m,m2]);_drop_memory(m2)
    if m2.sf.effects:
        e,e2=m.sf.effects[0],m2.sf.effects[0]
        e2.p_uid='';particles._uid(e2);e2.name=m2.name
        for get in (particles.ramp_group,particles.curve_group):
            ng=get(e,False)
            if ng is not None and e.p_uid:
                ng2=ng.copy();ng2.name=ng.name.replace(e.p_uid,e2.p_uid);ng2.use_fake_user=True
        for l in e2.fields:
            if l.curve:l.curve=l.curve.copy()
    return m2


def duplicate_pmod(context,em,index):
    """Copy the particle modifier in slot `index` of emitter `em` and put the copy right below
    it in this emitter's stack. Other emitters and the original are left alone."""
    from . import particles
    from .engine import activate
    l=em.sf.effects[index];m=l.p_modifier;on=l.enabled
    if m is None:raise ValueError('this modifier is missing')
    m2=copy_pmod(m)
    i=particles.link_modifier(em,m2,index+1)
    em.sf.effects[i].enabled=on
    particles.build(em,force=True);activate(context,m2)
    return m2


def duplicate_field(context,owner,ctrl,pkind,key,link):
    """Copy a Field (with its own managed nodes) and link the copy right below the original
    in the same stack, with the same blend settings."""
    from . import layers
    eff,o=_effect_for(owner,ctrl,pkind,key)
    if eff is None or not 0<=link<len(eff.fields) or eff.fields[link].field is None:raise ValueError('this Field link is missing')
    new=duplicate_object(context,eff.fields[link].field)
    n=len(eff.fields);slot=eff.fields.add();_copy_link(eff.fields[link],slot);slot.field=new
    slot.solo=False  # one soloed Field, not two
    try:
        if link+1!=n:layers.remap_fields(eff,layers.move_mapping(n+1,n,link+1));eff.fields.move(n,link+1)
        eff.active_field=link+1
    except ValueError as exc:print('Studio Fields:',exc)  # animation in the way: the copy stays at the bottom
    _rebuild(o)
    return new


def sf_steps(obj,kind):
    return [s for s in steps_for(obj) if s[0]==kind]


def move(obj,kind,key,to_index,context):
    """Move a step to position `to_index` among steps of the same kind. Returns new key."""
    if kind=='LAYER':
        s=obj.sf;old=int(key);new=max(0,min(to_index,len(s.effects)-1))
        if old==new:return key
        order=list(range(len(s.effects)));item=order.pop(old);order.insert(new,item)
        mapping={o:i for i,o in enumerate(order)}
        from . import layers
        layers.remap(obj,mapping)
        s.effects.move(old,new);s.active_effect=new
        return str(new)
    if kind=='PMOD':
        from . import particles
        keys=[s[1] for s in sf_steps(obj,'PMOD')]
        if key not in keys:return key
        new=max(0,min(to_index,len(keys)-1))
        return str(particles.move_modifier(obj,int(key),int(keys[new])))
    if kind=='MOD':
        mods=[s[1] for s in sf_steps(obj,'MOD')]
        if key not in mods:return key
        new=max(0,min(to_index,len(mods)-1))
        if mods.index(key)==new:return key
        target=obj.modifiers.find(mods[new])
        with context.temp_override(object=obj,active_object=obj):
            bpy.ops.object.modifier_move_to_index(modifier=key,index=target)
        return key
    return key


# ---------------------------------------------------------------- drag & drop
def _effect_for(item_owner,ctrl,kind,key,create=False):
    """The Field stack behind a step, and the object to rebuild after changing it."""
    from .simulations import _sim_layer,_ensure_sim_layer
    if kind=='LAYER':
        e=item_owner.sf.effects[int(key)]
        # An effector layer's Fields live on the effector itself.
        if e.layer_type=='EFFECTOR' and e.effector and e.effector.sf.effects:return e.effector.sf.effects[0],e.effector
        return e,item_owner
    if kind=='SIM':
        i=_sim_layer(item_owner,key)
        if i is None:
            if not create:return None,item_owner
            return _ensure_sim_layer(item_owner,key),item_owner
        return item_owner.sf.effects[i],item_owner
    if kind=='MOD' and ctrl is not None and ctrl.sf.effects:return ctrl.sf.effects[0],ctrl
    if kind=='EMIT' and item_owner.sf.effects:return item_owner.sf.effects[0],item_owner
    if kind=='PMOD' and ctrl is not None and ctrl.sf.kind=='PMODIFIER' and ctrl.sf.effects:return ctrl.sf.effects[0],ctrl
    if kind=='EFF' and item_owner.sf.effects:return item_owner.sf.effects[0],item_owner
    if kind=='LAYER' and item_owner.sf.effects[int(key)].layer_type=='EFFECTOR':
        eff=item_owner.sf.effects[int(key)].effector
        if eff and eff.sf.effects:return eff.sf.effects[0],eff
    return None,None


def _rebuild(obj):
    from . import panel
    if obj is None:return
    if obj.sf.kind=='NONE' and obj.sf.sim_native!='NONE':
        from . import simulations;simulations.build_mesh_sim(obj)
    else:panel.apply_object(obj)


def _copy_link(src,dst):
    for prop in src.bl_rna.properties:
        k=prop.identifier
        if k in {'rna_type','name','curve'} or prop.is_readonly:continue
        try:setattr(dst,k,getattr(src,k))
        except (AttributeError,TypeError,ValueError):pass
    if src.curve:dst.curve=src.curve.copy()


def move_field(it,target_effect,target_owner,position=None):
    eff,owner=_effect_for(it.gowner,it.ctrl,it.pkind,it.key)
    if eff is None or not (0<=it.link<len(eff.fields)):return
    from . import layers
    if eff==target_effect:
        if position is None:position=len(eff.fields)-1
        position=max(0,min(position,len(eff.fields)-1))
        if position==it.link:return
        try:layers.remap_fields(eff,layers.move_mapping(len(eff.fields),it.link,position))
        except ValueError as exc:print('Studio Fields:',exc);return
        eff.fields.move(it.link,position);eff.active_field=position;_rebuild(owner);return
    try:
        # Keyframes travel with the Field: copy them to the new slot, then drop the old ones.
        new=target_effect.fields.add();_copy_link(eff.fields[it.link],new)
        last=len(target_effect.fields)-1
        dest=last if position is None else max(0,min(position,last))
        if dest!=last:
            layers.remap_fields(target_effect,layers.move_mapping(len(target_effect.fields),last,dest))
            target_effect.fields.move(last,dest)
        layers.copy_field_anim(eff,it.link,target_effect,dest)
        layers.remap_fields(eff,layers.remove_mapping(len(eff.fields),it.link))
    except ValueError as exc:print('Studio Fields:',exc);return
    eff.fields.remove(it.link)
    eff.active_field=max(0,min(eff.active_field,len(eff.fields)-1))
    target_effect.active_field=dest
    _rebuild(owner);_rebuild(target_owner)


SIM_PROPS=('sb_','dyn_')


def move_sim(context,src,key,dst):
    """Move a simulation, with its settings and Fields, from one object to another."""
    from . import simulations, engine
    from .layers import copy_settings
    ss,ds=src.sf,dst.sf
    for prop in ss.bl_rna.properties:
        k=prop.identifier
        if k.startswith(SIM_PROPS) and not prop.is_readonly and k!='dyn_enabled':
            v=getattr(ss,k)
            if getattr(prop,'is_array',False):v=tuple(v)
            try:setattr(ds,k,v)
            except (AttributeError,TypeError,ValueError):pass
    i=simulations._sim_layer(src,key)
    if i is not None:
        j=simulations._sim_layer(dst,key)
        if j is not None:ds.effects.remove(j)
        new=ds.effects.add();copy_settings(ss.effects[i],new)
    # turn it off where it was
    if key=='DYNAMICS':ss.dyn_enabled=False
    elif src.sf.kind=='CLONER':
        with context.temp_override(object=src,active_object=src):bpy.ops.studio_fields.sim_native(mode='NONE')
    else:
        ss.sim_native='NONE';simulations.build_mesh_sim(src)
    if i is not None:
        i=simulations._sim_layer(src,key)
        if i is not None:
            if src.sf.kind=='CLONER':
                ss.active_effect=i
                with context.temp_override(object=src,active_object=src,selected_objects=[src]):bpy.ops.studio_fields.effect_remove()
            else:ss.effects.remove(i)
    simulations.remove_tab(src,key)
    # and on where it lands
    if key=='DYNAMICS':ds.dyn_enabled=True;engine.build_cloner(dst)
    elif dst.sf.kind=='CLONER':
        with context.temp_override(object=dst,active_object=dst):bpy.ops.studio_fields.sim_native(mode=key)
    else:
        ds.sim_native=key;ds.sim_mute=False;simulations.build_mesh_sim(dst)
    if dst.sf.kind=='CLONER':simulations.add_tab(dst,key)
    if src.sf.kind=='CLONER':engine.build_cloner(src)


def move_layer(context,src,key,dst,position):
    from .layers import copy_settings
    from . import engine
    new=dst.sf.effects.add();copy_settings(src.sf.effects[int(key)],new)
    if position is not None:move(dst,'LAYER',str(len(dst.sf.effects)-1),position,context)
    src.sf.active_effect=int(key)
    with context.temp_override(object=src,active_object=src,selected_objects=[src]):bpy.ops.studio_fields.effect_remove()
    engine.build_cloner(dst)


MOD_MODULES={'DISSOLVE':'dissolve','WEIGHTMAP':'weightmap','CONFORM':'conform','POSEMORPH':'posemorph','BEND':'bend','TWIST':'bend','BULGE':'bend','TAPER':'bend','SHEAR':'bend'}


def move_mod(src,modname,ctrl,dst):
    import importlib
    mod=src.modifiers.get(modname)
    if mod:src.modifiers.remove(mod)
    importlib.import_module(__package__+'.'+MOD_MODULES[ctrl.sf.kind]).build(dst,ctrl)


def _plain_mesh(o):return o is not None and o.type=='MESH' and o.sf.kind=='NONE'


def plan(context,src_i,dst_i,where):
    """What dropping row src_i on row dst_i ('ABOVE','ONTO','BELOW') would do: (message, action or None)."""
    wm=context.window_manager
    if not (0<=src_i<len(wm.sf_stack) and 0<=dst_i<len(wm.sf_stack)):return 'Drop on a row',None
    a=wm.sf_stack[src_i];b=wm.sf_stack[dst_i]
    if src_i==dst_i:return 'Release to cancel',None
    if a.kind=='FIELD':
        if b.kind in {'LAYER','SIM','MOD','EMIT','PMOD'}:
            def act():
                eff,owner=_effect_for(b.gowner,b.ctrl,b.kind,b.key,create=True)
                move_field(a,eff,owner,0 if where=='ABOVE' else None)
            return f'{a.label} → drives {b.label}',act
        if b.kind=='FIELD':
            def act():
                eff,owner=_effect_for(b.gowner,b.ctrl,b.pkind,b.key)
                pos=b.link+(1 if where=='BELOW' else 0)
                same=(a.gowner,a.pkind,a.key)==(b.gowner,b.pkind,b.key)
                if same and a.link<pos:pos-=1
                move_field(a,eff,owner,pos)
            return f'{a.label} → {"before" if where!="BELOW" else "after"} {b.label}',act
        return 'Fields go under a step (layer, simulation or tool)',None
    if a.kind in {'GROUP','EFF'} and a.gowner is not None and a.gowner.sf.kind=='PMODIFIER':
        dst=b.gowner
        if dst is not None and dst.sf.kind=='EMITTER':
            def act():
                from . import particles
                particles.link_modifier(dst,a.gowner);particles.build(dst,force=True)
            return f'{a.label} → used by {dst.name}',act
        if a.kind=='EFF':return 'Drop it on a particle emitter',None
    if a.kind=='GROUP' and b.kind=='GROUP' and where=='ONTO' and a.gowner is not None and b.gowner is not None:
        child,new_parent=a.gowner,b.gowner
        if child==new_parent or new_parent in child.children_recursive:return 'Can\'t put an object inside itself',None
        if child.parent==new_parent:return 'Already under '+new_parent.name,None
        deform=any(m.type=='NODES' and m.node_group and m.node_group.get('sf_bend_controller') and m.node_group.get('sf_bend_controller').sf.deform_children for m in new_parent.modifiers)
        return f'{child.name} → child of {new_parent.name}'+(' (gets its deformers)' if deform and child.type=='MESH' else ''),(lambda:set_parent(child,new_parent))
    if a.kind=='GROUP' and a.gowner is not None and a.gowner.parent is not None and where!='ONTO':
        o=a.gowner;dest=bpy.data.collections.get(b.key) if b.kind=='COLLECTION' else next(iter(b.gowner.users_collection),None) if b.gowner else None
        newp=b.gowner.parent if b.kind=='GROUP' and b.gowner is not None else None
        def act():
            set_parent(o,newp)
            if dest is not None and dest not in o.users_collection:move_to_collection(o,dest)
        return f'{o.name} → out of {o.parent.name}',act
    if a.kind=='GROUP' or a.kind=='COLLECTION':
        dest=bpy.data.collections.get(b.key) if b.kind=='COLLECTION' else None
        if dest is None and b.kind=='GROUP' and b.gowner is not None:
            dest=next(iter(b.gowner.users_collection),None)
        if dest is None:return 'Drop onto a collection',None
        if a.kind=='GROUP':
            o=a.gowner
            if o is None or dest in o.users_collection:return 'Already in '+dest.name,None
            return f'{a.label} → {dest.name}',(lambda:move_to_collection(o,dest))
        src=bpy.data.collections.get(a.key)
        if src is None or src==dest or dest in src.children_recursive:return 'Can\'t put a collection inside itself',None
        return f'{a.label} → inside {dest.name}',(lambda:nest_collection(context,src,dest))
    target=b.gowner
    if a.kind=='SIM':
        if target==a.gowner:return 'Already here',None
        if a.key=='DYNAMICS' and (target is None or target.sf.kind!='CLONER'):return 'Clone Dynamics only works on a cloner',None
        if target is not None and (target.sf.kind=='CLONER' or _plain_mesh(target)):
            note=' (and every clone made from it)' if any(o.sf.kind=='CLONER' and o.sf.source==target for o in context.scene.objects) else ''
            return f'{a.label} → {target.name}{note}',(lambda:move_sim(context,a.gowner,a.key,target))
        return f'{a.label} can\'t go on {target.name if target else "this"}',None
    if a.kind=='LAYER':
        if target is None or target.sf.kind!='CLONER':return 'Layers belong to cloners',None
        if b.kind=='LAYER':pos=int(b.key)+(1 if where=='BELOW' else 0)
        else:pos=None
        if target==a.gowner:
            if pos is None:return 'Drop on another layer to reorder',None
            if int(a.key)<pos:pos-=1
            return f'Move {a.label} {"below" if where=="BELOW" else "above"} {b.label}',(lambda:(move(target,'LAYER',a.key,pos,context),_rebuild(target)))
        return f'{a.label} → {target.name}',(lambda:move_layer(context,a.gowner,a.key,target,pos))
    if a.kind=='PMOD':
        if target is None or target.sf.kind!='EMITTER':return 'Particle modifiers go on emitters',None
        keys=[x[1] for x in sf_steps(target,'PMOD')]
        pos=keys.index(b.key)+(1 if where=='BELOW' else 0) if b.kind=='PMOD' else (0 if b.kind=='EMIT' and where=='ABOVE' else len(keys))
        if target==a.gowner:
            if b.kind not in {'PMOD','EMIT'}:return 'Drop on another modifier to reorder',None
            if keys.index(a.key)<pos:pos-=1
            return f'Move {a.label} {"below" if where=="BELOW" else "above"} {b.label}',(lambda:(move(target,'PMOD',a.key,pos,context),_rebuild(target)))
        return f'{a.label} → {target.name}',(lambda:move_pmod(a.gowner,a.key,a.ctrl,target,pos))
    if a.kind=='MOD':
        if target==a.gowner and b.kind=='MOD':
            keys=[x[1] for x in sf_steps(target,'MOD')]
            pos=keys.index(b.key)
            return f'Move {a.label} {"below" if where=="BELOW" else "above"} {b.label}',(lambda:move(target,'MOD',a.key,pos,context))
        if _plain_mesh(target) and target!=a.gowner and a.ctrl.sf.kind in MOD_MODULES:
            return f'{a.label} → {target.name}',(lambda:move_mod(a.gowner,a.key,a.ctrl,target))
        return f'{a.label} can\'t go there',None
    return 'This row can\'t be moved',None


def move_pmod(src,key,m,dst,pos):
    """Move a modifier from one emitter's stack to another's, at stack position `pos`."""
    from . import particles
    if m is None:return
    particles.unlink_modifier(src,int(key))
    idx=particles.link_modifier(dst,m)
    keys=[i for i,_,_,_ in particles.links(dst)]
    if 0<=pos<len(keys) and keys[pos]!=idx:particles.move_modifier(dst,idx,keys[pos])
    particles.build(src,force=True);particles.build(dst,force=True)


def set_parent(obj,parent):
    """Parent or unparent without moving the object in the world."""
    world=obj.matrix_world.copy()
    obj.parent=parent
    if parent is not None:obj.matrix_parent_inverse=parent.matrix_world.inverted()
    obj.matrix_world=world
    from . import hierarchy
    hierarchy.sync(force=True)


def move_to_collection(obj,dest):
    for c in list(obj.users_collection):c.objects.unlink(obj)
    dest.objects.link(obj)


def collection_parents(context,col):
    root=context.scene.collection
    return [c for c in [root,*root.children_recursive] if col.name in c.children]


def nest_collection(context,col,dest):
    for p in collection_parents(context,col):p.children.unlink(col)
    dest.children.link(col)


def unpack_collection(context,col):
    """Remove a collection but keep everything in it: contents move to its parent."""
    parents=collection_parents(context,col)
    parent=parents[0] if parents else context.scene.collection
    for o in list(col.objects):
        col.objects.unlink(o)
        if o.name not in parent.objects:parent.objects.link(o)
    for ch in list(col.children):
        col.children.unlink(ch)
        if ch.name not in parent.children:parent.children.link(ch)
    bpy.data.collections.remove(col)


DRAG=None  # live drag state for the overlay


def _draw_drag():
    """Drop indicator drawn over the sidebar. Calm by design: a blue line between rows (reorder)
    or a soft outline around a row (put under it) only where the drop works. Where it doesn't,
    nothing is drawn on the rows; the small label by the cursor greys out and says why."""
    d=DRAG
    if d is None:return
    ctx=bpy.context
    if ctx.region is None or ctx.region.as_pointer()!=d['region']:return
    import gpu,blf
    from gpu_extras.batch import batch_for_shader
    sh=gpu.shader.from_builtin('UNIFORM_COLOR');s=d['scale']
    ok=d['ok']
    try:accent=tuple(bpy.context.preferences.themes[0].user_interface.wcol_regular.inner_sel[:3])+(1.0,)
    except Exception:accent=(.28,.55,.95,1)
    def rect(x,y,w,h,c):
        b=batch_for_shader(sh,'TRIS',{'pos':[(x,y),(x+w,y),(x+w,y+h),(x,y),(x+w,y+h),(x,y+h)]});sh.bind();sh.uniform_float('color',c);b.draw(sh)
    def dot(cx,cy,r,c,seg=12):
        import math
        pts=[(cx+r*math.cos(2*math.pi*k/seg),cy+r*math.sin(2*math.pi*k/seg)) for k in range(seg)]
        tris=[p for k in range(seg) for p in ((cx,cy),pts[k],pts[(k+1)%seg])]
        b=batch_for_shader(sh,'TRIS',{'pos':tris});sh.bind();sh.uniform_float('color',c);b.draw(sh)
    gpu.state.blend_set('ALPHA')
    W=ctx.region.width;x0=6*s;x1=W-30*s;rh=d['row_h']
    # the row being dragged: dimmed, so it reads as "lifted"
    ys=d['y0']-rh/2;rect(x0,ys,x1-x0,rh,(0,0,0,.22))
    if ok:
        yc=d['y0']-(d['target']-d['index'])*rh
        if d['where']=='ONTO':
            y=yc-rh/2;t=1.5*s
            rect(x0,y,x1-x0,rh,accent[:3]+(.16,))
            for (x,yy,w,h) in ((x0,y,x1-x0,t),(x0,y+rh-t,x1-x0,t),(x0,y,t,rh),(x1-t,y,t,rh)):rect(x,yy,w,h,accent[:3]+(.9,))
        else:
            y=yc+(rh/2 if d['where']=='ABOVE' else -rh/2)
            indent=x0+(1.6*d['depth']+2.2)*10*s
            rect(indent,y-1*s,x1-indent,2*s,accent);dot(indent,y,3.5*s,accent)
    # small label next to the cursor: what will happen, or why not
    mx,my=d['mouse'];blf.size(0,int(11*s))
    text=d['msg'] if ok else d['msg']
    tw=blf.dimensions(0,text)[0]+(22 if ok else 14)*s;th=20*s
    bx=min(mx+16*s,W-tw-4*s);by=my-th-8*s
    rect(bx,by,tw,th,(.1,.1,.11,.92) if ok else (.1,.1,.11,.75))
    if ok:dot(bx+9*s,by+th/2,3*s,accent)
    blf.color(0,*((.93,.94,.96) if ok else (.62,.62,.64)),1)
    blf.position(0,bx+(17 if ok else 7)*s,by+6*s,0);blf.draw(0,text)
    gpu.state.blend_set('NONE')


class SF_OT_stack_drag(bpy.types.Operator):
    bl_idname='studio_fields.stack_drag';bl_label='Drag'
    bl_description='Click, move to another row, click again to drop. Objects can go into collections. A line = place it between rows. A box = put it under that row, so it affects that. Release to drop, Esc or right-click to cancel'
    bl_options={'UNDO'}
    index:IntProperty()
    start_y:IntProperty(default=-1,options={'SKIP_SAVE'})
    def invoke(self,context,event):
        global DRAG
        wm=context.window_manager
        if not 0<=self.index<len(wm.sf_stack) or context.region is None:return {'CANCELLED'}
        it=wm.sf_stack[self.index]
        s=context.preferences.system.ui_scale
        self.region=context.region;self.area=context.area
        self.y0=(self.start_y if self.start_y>=0 else event.mouse_y)-self.region.y
        self.row_h=20.0*s
        DRAG={'region':self.region.as_pointer(),'scale':s,'row_h':self.row_h,'y0':self.y0,'index':self.index,'target':self.index,
              'where':'ONTO','depth':it.depth,'label':it.label,'msg':'Moving '+it.label,'ok':False,'mouse':(event.mouse_x-self.region.x,self.y0)}
        self._space=bpy.types.SpaceProperties if self.area.type=='PROPERTIES' else bpy.types.SpaceView3D
        self._h=self._space.draw_handler_add(_draw_drag,(),'WINDOW' if self.area.type=='PROPERTIES' else 'UI','POST_PIXEL')
        self.action=None
        wm.modal_handler_add(self);context.window.cursor_modal_set('HAND')
        self.area.tag_redraw();return {'RUNNING_MODAL'}
    def _update(self,context,event):
        wm=context.window_manager;n=len(wm.sf_stack)
        my=event.mouse_y-self.region.y
        rows=(self.y0-my)/self.row_h
        t=max(0,min(n-1,self.index+int(round(rows))));frac=rows-round(rows)
        where='ABOVE' if frac<-0.25 else ('BELOW' if frac>0.25 else 'ONTO')
        msg,self.action=plan(context,self.index,t,where)
        if t==self.index:msg,self.action='Drag onto another row',None
        DRAG.update(target=t,where=where,msg=msg,ok=self.action is not None,mouse=(event.mouse_x-self.region.x,my),depth=wm.sf_stack[t].depth)
        self.area.tag_redraw()
    def _end(self,context):
        global DRAG
        DRAG=None
        try:self._space.draw_handler_remove(self._h,'WINDOW' if self.area.type=='PROPERTIES' else 'UI')
        except (AttributeError,ValueError,RuntimeError):pass
        context.window.cursor_modal_restore();self.area.tag_redraw()
        context.window_manager['_sf_stack_sig']=''
    def modal(self,context,event):
        if event.type=='MOUSEMOVE':self._update(context,event);return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE','RET'} and event.value=='RELEASE':
            act=self.action;self._end(context)
            if act:
                try:act()
                except Exception as exc:self.report({'WARNING'},'Could not move: '+str(exc));return {'CANCELLED'}
                sync()
                # Started from the drag helper, so Blender records no step by itself.
                if self.start_y>=0:
                    try:bpy.ops.ed.undo_push(message='Studio Fields: Move in Stack')
                    except RuntimeError:pass
                return {'FINISHED'}
            return {'CANCELLED'}
        if event.type in {'ESC','RIGHTMOUSE'}:self._end(context);return {'CANCELLED'}
        return {'RUNNING_MODAL'}
    def cancel(self,context):self._end(context)


class SF_OT_stack_select(bpy.types.Operator):
    bl_idname='studio_fields.stack_select';bl_label='Edit'
    bl_description='Show this step\'s settings below'
    owner:StringProperty();kind:StringProperty();key:StringProperty()
    def execute(self,context):
        from .engine import activate
        obj=bpy.data.objects.get(self.owner)
        if obj is None:return {'CANCELLED'}
        if self.kind=='MOD' and self.key in obj.modifiers:
            activate(context,obj);obj.modifiers.active=obj.modifiers[self.key]
        elif self.kind=='LAYER' and obj.sf.effects[int(self.key)].layer_type in {'SIM','GROW'}:
            from .simulations import focus_sim
            e=obj.sf.effects[int(self.key)];activate(context,obj);focus_sim(obj,'POP' if e.layer_type=='GROW' else e.sim_kind)
        elif self.kind=='LAYER':
            activate(context,obj);obj.sf.active_effect=int(self.key);obj.sf.ui_cloner_tab='LAYERS'
        elif self.kind in {'DYN','SIM'}:
            activate(context,obj);obj.sf.ui_cloner_tab='DYNAMICS'
            if self.kind=='SIM':
                from .simulations import focus_sim
                focus_sim(obj,self.key)
        elif self.kind=='PMOD':
            m=obj.sf.effects[int(self.key)].p_modifier if int(self.key)<len(obj.sf.effects) else None
            activate(context,m or obj)
        else:activate(context,obj)
        for a in context.screen.areas:a.tag_redraw()
        return {'FINISHED'}


class SF_OT_stack_tag(bpy.types.Operator):
    bl_idname='studio_fields.stack_tag';bl_label='Deformer Tag'
    bl_options={'UNDO'}
    target:StringProperty();modifier:StringProperty()
    @classmethod
    def description(cls,context,props):
        obj=bpy.data.objects.get(props.target);m=obj.modifiers.get(props.modifier) if obj else None
        tree=m.node_group if m and m.type=='NODES' else None
        ctrl=next((tree.get(k) for k in CTRL_KEYS if tree and tree.get(k)),None)
        name=ctrl.name if ctrl else props.modifier
        state='On' if m and m.show_viewport else 'Off'
        extra=' (from parent)' if tree and tree.get('sf_inherited') else ''
        return f'{name}{extra}: {state}\nClick: turn on / off for this object\nCtrl+click: select it to edit'
    def invoke(self,context,event):
        obj=bpy.data.objects.get(self.target);m=obj.modifiers.get(self.modifier) if obj else None
        if m is None:return {'CANCELLED'}
        tree=m.node_group if m.type=='NODES' else None
        ctrl=next((tree.get(k) for k in CTRL_KEYS if tree and tree.get(k)),None)
        if event.ctrl or event.oskey:
            from .engine import activate
            if ctrl is not None and ctrl.name in context.view_layer.objects:activate(context,ctrl)
            else:activate(context,obj);obj.modifiers.active=m
        elif tree is not None and tree.get('sf_inherited') and obj.parent is not None:
            # Inherited from a parent: switch the parent's, so the whole hierarchy follows.
            chain=[];p=obj.parent
            while p is not None:chain.append(p);p=p.parent
            src=next((pm for p in chain for pm in p.modifiers
                      if pm.type=='NODES' and pm.node_group and not pm.node_group.get('sf_inherited')
                      and ctrl is not None and pm.node_group.get('sf_bend_controller')==ctrl),None)
            target=src or m
            target.show_viewport=not target.show_viewport;target.show_render=target.show_viewport
        else:
            m.show_viewport=not m.show_viewport;m.show_render=m.show_viewport
        context.window_manager['_sf_stack_sig']=''
        for a in context.screen.areas:a.tag_redraw()
        return {'FINISHED'}


class SF_OT_stack_toggle(bpy.types.Operator):
    bl_idname='studio_fields.stack_toggle';bl_label='Turn On / Off'
    bl_description='Turn this off or on without deleting it'
    bl_options={'UNDO'}
    index:IntProperty()
    @classmethod
    def description(cls,context,props):
        wm=context.window_manager
        it=wm.sf_stack[props.index] if 0<=props.index<len(wm.sf_stack) else None
        tip=['Click: turn this off or on without deleting it']
        if it is not None and it.children:
            tip.append('Alt+click: turn off everything under it. Alt+click again turns back on only what it turned off')
        if it is not None and it.kind=='FIELD':
            tip.append('Ctrl+click: solo this Field. Only soloed Fields in its stack count'+(' (soloed now)' if it.solo else ''))
        return '\n'.join(tip)
    def invoke(self,context,event):
        wm=context.window_manager
        if not 0<=self.index<len(wm.sf_stack):return {'CANCELLED'}
        it=wm.sf_stack[self.index]
        if event.alt and it.children:
            if cascade_row(context,it) is None:return {'CANCELLED'}
        elif (event.ctrl or event.oskey) and it.kind=='FIELD':
            if toggle_solo(it.gowner,it.ctrl,it.pkind,it.key,it.link) is None:return {'CANCELLED'}
        else:return self.execute(context)
        wm['_sf_stack_sig']=''
        for a in context.screen.areas if context.screen else []:a.tag_redraw()
        return {'FINISHED'}
    def execute(self,context):
        wm=context.window_manager
        if not 0<=self.index<len(wm.sf_stack):return {'CANCELLED'}
        it=wm.sf_stack[self.index];obj=it.gowner
        if it.kind=='COLLECTION':
            lc=layer_collection(context.view_layer,bpy.data.collections.get(it.key))
            if lc:lc.hide_viewport=not lc.hide_viewport
            wm['_sf_stack_sig']='';return {'FINISHED'}
        if obj is None:return {'CANCELLED'}
        if it.kind=='GROUP':
            # A cloner's source lives in the hidden Sources collection, outside the view layer.
            if obj.name in context.view_layer.objects:obj.hide_set(not obj.hide_get())
            else:obj.hide_viewport=not obj.hide_viewport
        elif it.kind=='FIELD':
            eff,owner=_effect_for(obj,it.ctrl,it.pkind,it.key)
            if eff and 0<=it.link<len(eff.fields):
                l=eff.fields[it.link];l.enabled=not l.enabled;_rebuild(owner)
        elif it.kind=='EFF':
            if obj.sf.effects:obj.sf.effects[0].enabled=not obj.sf.effects[0].enabled
        elif it.kind in {'LAYER','PMOD'}:
            e=obj.sf.effects[int(it.key)];e.enabled=not e.enabled
        elif it.kind=='SIM' and it.key=='DYNAMICS':
            obj.sf.dyn_enabled=not obj.sf.dyn_enabled
            from . import simulations;simulations.add_tab(obj,'DYNAMICS')
        elif it.kind=='SIM':
            obj.sf.sim_mute=not obj.sf.sim_mute
            for m in obj.modifiers:
                if m.type=='CLOTH':m.show_viewport=m.show_render=not obj.sf.sim_mute
            _rebuild(obj)
        elif it.key in obj.modifiers:
            m=obj.modifiers[it.key];m.show_viewport=not m.show_viewport;m.show_render=m.show_viewport
        wm['_sf_stack_sig']=''
        return {'FINISHED'}


# ---------------------------------------------------------------- cascade on / off, solo, rename, bake state
CASCADE='_sf_cascade'  # hidden ID property on the row's object or collection: {root: [[object id, step key], ...]}


def _uid_of(e):
    """Saved id of a layer slot: slots move and get renamed, so neither index nor name will do."""
    v=e.get('_sf_uid')
    if not v:
        import uuid;v=e['_sf_uid']=uuid.uuid4().hex[:12]
    return v


def switches(o):
    """Every step of `o` that can be turned on or off: {stable key: (kind, data, property, inverted)}.
    Keys come from saved ids, never list positions or names, so reordering and renaming keep them.
    Fields under an effector layer or a particle modifier are skipped: those are shared objects,
    and turning their step off already removes them here."""
    from . import identity
    from .simulations import _sim_layer
    s=o.sf;out={};seen=set()
    def fields(prefix,eff):
        if eff is None:return
        for l in eff.fields:
            u=identity.persistent(l.field) if l.kind=='FIELD' and l.field else None
            if u:out[prefix+'/f:'+u]=('FIELD',l,'enabled',False)
    for kind,key,label,icon,ctrl,links,en in steps_for(o):
        if kind=='LAYER':
            e=s.effects[int(key)];u=_uid_of(e)
            if u in seen:del e['_sf_uid'];u=_uid_of(e)  # a copied slot shares the id: give it its own
            seen.add(u);out['layer:'+u]=('LAYER',e,'enabled',False)
            if e.layer_type!='EFFECTOR':fields('layer:'+u,e)
        elif kind=='SIM':
            out['sim:'+key]=('SIM',s,'dyn_enabled',False) if key=='DYNAMICS' else ('SIM',s,'sim_mute',True)
            i=_sim_layer(o,key);fields('sim:'+key,s.effects[i] if i is not None else None)
        elif kind=='MOD':
            m=o.modifiers.get(key);u=identity.persistent(ctrl)
            if m is not None and u:out['mod:'+u]=('MOD',m,'show_viewport',False)
        elif kind=='EFF' and s.effects:
            out['eff']=('EFF',s.effects[0],'enabled',False);fields('eff',s.effects[0])
        elif kind=='EMIT':
            m=o.modifiers.get(key)
            if m is not None:out['emit']=('EMIT',m,'show_viewport',False)
            fields('emit',s.effects[0] if s.effects else None)
        elif kind=='PMOD':
            u=identity.persistent(ctrl)
            if u:out['pmod:'+u]=('PMOD',s.effects[int(key)],'enabled',False)
    return out


def _is_on(sw):
    kind,data,prop,inv=sw;return bool(getattr(data,prop))!=inv


def _turn(o,sw,on,touched):
    """Same effect as clicking that step's eye, but setting a state instead of flipping it."""
    kind,data,prop,inv=sw
    setattr(data,prop,on!=inv)
    if prop=='show_viewport':data.show_render=on
    if kind=='SIM' and prop=='dyn_enabled':
        from . import simulations;simulations.add_tab(o,'DYNAMICS')
    elif kind=='SIM':
        for m in o.modifiers:
            if m.type=='CLOTH':m.show_viewport=m.show_render=on
        touched.add(o)
    elif kind=='FIELD':touched.add(o)


def step_key(o,kind,key):
    """Stable key of one step row (see switches), or None."""
    from . import identity
    s=o.sf
    try:
        if kind=='LAYER':return 'layer:'+_uid_of(s.effects[int(key)])
        if kind=='SIM':return 'sim:'+key
        if kind=='EMIT':return 'emit'
        if kind=='EFF':return 'eff'
        if kind=='PMOD':
            u=identity.persistent(s.effects[int(key)].p_modifier);return 'pmod:'+u if u else None
    except (IndexError,ValueError,AttributeError):pass
    return None


def objects_under(context,root):
    """Objects listed under an object or collection row: itself (or everything in the collection),
    child objects and the cloners made from them, all the way down, like the Stack tree."""
    scene=context.scene.objects;made={}
    for c in scene:
        if c.sf.kind=='CLONER' and c.sf.source is not None:made.setdefault(c.sf.source.session_uid,[]).append(c)
    todo=list(root.all_objects) if isinstance(root,bpy.types.Collection) else [root]
    out=[];seen=set()
    while todo:
        o=todo.pop()
        if o.session_uid in seen or o.name not in scene:continue
        seen.add(o.session_uid);out.append(o)
        todo+=list(o.children)+made.get(o.session_uid,[])
    return out


def cascade(context,kind,owner,key=''):
    """Turn off every step under a row, remembering which were already off; the next call turns
    back on only the steps it turned off (ones deleted since are ignored). Returns 'OFF' or 'ON'.
    kind 'COLLECTION' (owner = collection), 'GROUP' (owner = object), or a step kind of `owner`
    such as 'EMIT' or 'LAYER' (that step and its Fields). The memory is kept on `owner`."""
    from . import identity
    if kind in {'COLLECTION','GROUP'}:objs,root=objects_under(context,owner),'all'
    else:
        objs,root=[owner],step_key(owner,kind,key)
        if root is None:return None
    try:memory=json.loads(owner.get(CASCADE) or '{}')
    except (TypeError,ValueError):memory={}
    touched=set()
    if root in memory:
        byid={identity.persistent(o,create=False):o for o in context.scene.objects};cache={}
        for ok,sk in memory.pop(root):
            o=byid.get(ok)
            if o is None:continue
            if ok not in cache:cache[ok]=switches(o)
            sw=cache[ok].get(sk)
            if sw is not None and not _is_on(sw):_turn(o,sw,True,touched)
        state='ON'
    else:
        done=[]
        for o in objs:
            ok=identity.persistent(o)
            if not ok:continue
            for sk,sw in switches(o).items():
                if root!='all' and sk!=root and not sk.startswith(root+'/'):continue
                if _is_on(sw):_turn(o,sw,False,touched);done.append([ok,sk])
        memory[root]=done;state='OFF'
    if memory:owner[CASCADE]=json.dumps(memory)
    elif CASCADE in owner:del owner[CASCADE]
    for o in touched:_rebuild(o)
    return state


def cascade_row(context,it):
    """Alt+click on the eye of a Stack row that has rows under it."""
    if it.kind=='COLLECTION':
        col=bpy.data.collections.get(it.key);return cascade(context,'COLLECTION',col) if col else None
    if it.gowner is None:return None
    if it.kind=='GROUP':return cascade(context,'GROUP',it.gowner)
    return cascade(context,it.kind,it.gowner,it.key)


def soloed(obj,ctrl,kind,key):
    """Link indices soloed in the Field stack behind a step."""
    try:eff=_effect_for(obj,ctrl,kind,key)[0]
    except (IndexError,ValueError,AttributeError):return set()
    return {j for j,l in enumerate(eff.fields) if l.solo and l.enabled and l.kind=='FIELD'} if eff is not None else set()  # as engine.solo_sync


def toggle_solo(owner,ctrl,pkind,key,link):
    """Ctrl+click on a Field row's eye: solo that Field in its stack, or un-solo it. Returns the new state."""
    eff,o=_effect_for(owner,ctrl,pkind,key)
    if eff is None or not 0<=link<len(eff.fields):return None
    l=eff.fields[link];l.solo=not l.solo;_rebuild(o)
    return l.solo


def name_target(item):
    """What a row stands for when it shows that thing's name (object, collection, particle
    modifier, Field, cloner layer), so the row can rename it. None for other rows."""
    k=item.kind
    if k=='COLLECTION':return bpy.data.collections.get(item.key)
    if k in {'GROUP','FIELD'}:return item.owner
    if k=='PMOD':return item.ctrl if item.ctrl is not None and item.ctrl.name==item.label else None
    if k=='LAYER' and item.owner is not None:
        try:e=item.owner.sf.effects[int(item.key)]
        except (IndexError,ValueError):return None
        if e.layer_type=='EFFECTOR':return item.ctrl if item.ctrl is not None and item.ctrl.name==item.label else None
        return e if e.name==item.label else None
    return None


def note_bake(context,obj,baked):
    """Called by the Bake / Free buttons. Blender has no flag for a packed node bake, so remember
    which simulations were baked, by bake id (a rebuilt node tree gets new ones). Disk bakes are read from disk."""
    ids=[b.bake_id for m in obj.modifiers if m.type=='NODES' for b in m.bakes]
    if baked and ids:obj['_sf_baked']=ids
    elif '_sf_baked' in obj:del obj['_sf_baked']
    BAKES.clear()
    context.window_manager['_sf_stack_sig']=''


BAKES={}  # (meta folder, bake id) -> baked on disk; cleared by note_bake (Bake / Free) and every ~2 s
_BAKES_AT=[0.0]


def _on_disk(meta,bake_id):
    import os,time
    now=time.monotonic()
    if now-_BAKES_AT[0]>2.0:BAKES.clear();_BAKES_AT[0]=now
    k=(meta,bake_id);hit=BAKES.get(k)
    if hit is None:
        hit=False
        try:
            with os.scandir(meta) as it:hit=any(e.name.endswith('.json') for e in it)  # stops at the first
        except OSError:pass
        BAKES[k]=hit
    return hit


def is_baked(obj,cloth=False):
    """True when this object's simulation plays from a bake: Cloth from its point cache, node
    simulations from bake files on disk or a packed bake made with our Bake button."""
    if cloth:
        m=next((m for m in obj.modifiers if m.type=='CLOTH'),None)
        return bool(m and m.point_cache.is_baked)
    import os
    marks=set(obj.get('_sf_baked') or ())
    for m in obj.modifiers:
        if m.type!='NODES':continue
        for b in m.bakes:
            target=m.bake_target if b.bake_target=='INHERIT' else b.bake_target
            if target=='DISK':
                d=b.directory if b.use_custom_path else m.bake_directory
                meta=os.path.join(bpy.path.abspath(d),str(b.bake_id),'meta') if d else ''
                if meta and _on_disk(meta,b.bake_id):return True
            elif b.bake_id in marks:return True
    return False


def bake_state(obj,kind,key):
    """Bake icon for emitter and simulation step rows (read in sync, never while drawing)."""
    try:
        if kind=='EMIT' or (kind=='SIM' and key in {'SOFT_BODY','DYNAMICS'}):return is_baked(obj)
        if kind=='SIM' and key=='CLOTH':return is_baked(obj,cloth=True)
    except (AttributeError,ReferenceError):pass
    return False


class SF_OT_stack_baked(bpy.types.Operator):
    bl_idname='studio_fields.stack_baked';bl_label='Baked'
    bl_description='Baked: playback uses the cache. Free it to see changes. Click to show its settings'
    index:IntProperty()
    def execute(self,context):
        wm=context.window_manager
        if not 0<=self.index<len(wm.sf_stack):return {'CANCELLED'}
        wm.sf_stack_index=self.index  # picking the row shows its settings, where Free is
        return {'FINISHED'}


LAYER_TYPES=[('MORPH','Layout Morph','MOD_ARRAY'),('COLOR','Material Transition','MATERIAL'),('GROW','Grow In','KEYFRAME_HLT'),('STICKY','Sticky','MOD_SHRINKWRAP'),('FOLLOW','Follow Geo','MOD_SHRINKWRAP'),None,
    ('BEND','Bend','MOD_SIMPLEDEFORM'),('TWIST','Twist','MOD_SIMPLEDEFORM'),('BULGE','Bulge','MOD_SIMPLEDEFORM'),('TAPER','Taper','MOD_SIMPLEDEFORM'),('SHEAR','Shear','MOD_SIMPLEDEFORM')]


def target_cloner(context):
    it=current(context)
    if it is not None and it.gowner is not None and it.gowner.sf.kind=='CLONER':return it.gowner
    from .ui import cloner
    return cloner(context)


class SF_MT_stack_add(bpy.types.Menu):
    bl_label='Add';bl_idname='SF_MT_stack_add';bl_options={'SEARCH_ON_KEY_PRESS'}
    def draw(self,context):
        from .ui import iv
        L=self.layout
        cl=target_cloner(context)
        from .particles import target_emitters,PMODS,pmod_icon
        ems=target_emitters(context) if cl is None else []
        if ems:
            em=ems[0]
            L.label(text='Particle modifier on '+em.name,**iv('PARTICLES'))
            for k,l,_,_,_ in PMODS:
                op=L.operator('studio_fields.pmod_add',text=l,**iv(pmod_icon(k)));op.kind=k;op.emitter_name=em.name
            L.separator()
        if cl is not None:
            L.label(text='Effector on '+cl.name,icon='FORCE_FORCE')
            from .ui import EFFECTOR_TYPES,EFFECTOR_ICON
            for k,n in EFFECTOR_TYPES:
                op=L.operator('studio_fields.add_effector',text=n,icon=EFFECTOR_ICON[k]);op.kind=k;op.cloner_name=cl.name
            L.separator()
            L.label(text='Tool on '+cl.name,icon='RENDERLAYERS')
            for entry in LAYER_TYPES:
                if entry is None:L.separator();continue
                kind,label,ic=entry
                op=L.operator('studio_fields.stack_add_layer',text=label,icon=ic);op.layer_type=kind;op.object_name=cl.name
            L.separator()
        sel=context.object
        if sel is not None and sel.type in {'MESH','CURVE','FONT'} and sel.sf.kind=='NONE':
            L.label(text='On '+sel.name,icon='OBJECT_DATA')
            L.operator('studio_fields.add_grid',text='Clone It',**iv('GRID')).layout='GRID'
            L.menu('SF_MT_deformers',text='Deform',**iv('BEND'))
            if sel.type=='MESH':
                L.operator('studio_fields.add_posemorph',text='Pose Morph',icon='SHAPEKEY_DATA')
                L.operator('studio_fields.add_emitter',text='Emit Particles',**iv('PARTICLES')).preset='NONE'
            L.separator()
        L.label(text='Scene',icon='SCENE_DATA')
        L.menu('SF_MT_effectors_new',text='Effector',icon='FORCE_FORCE')
        L.menu('SF_MT_fields',text='Field',**iv('FIELDS'))
        L.menu('SF_MT_forces',text='Force',**iv('FORCE'))
        L.menu('SF_MT_cloners',text='Cloner',**iv('GRID'))
        L.operator('studio_fields.add_dynacurve',text='DynaCurve',**iv('DYNACURVE'))
        L.separator()
        L.operator('studio_fields.stack_new_collection',text='New Collection',icon='COLLECTION_NEW')


class SF_OT_stack_add_layer(bpy.types.Operator):
    bl_idname='studio_fields.stack_add_layer';bl_label='Add Layer'
    bl_description='Add this layer to the cloner. Layers run top to bottom'
    bl_options={'UNDO'}
    layer_type:StringProperty();object_name:StringProperty()
    def execute(self,context):
        obj=bpy.data.objects.get(self.object_name)
        if obj is None or obj.sf.kind!='CLONER':return {'CANCELLED'}
        # Keep the current selection so Track Object can pick up a selected target.
        with context.temp_override(object=obj,active_object=obj):
            bpy.ops.studio_fields.effect_add(layer_type=self.layer_type)
        from .engine import activate
        activate(context,obj);obj.sf.ui_cloner_tab='LAYERS'
        context.window_manager['_sf_stack_sig']='';sync()
        return {'FINISHED'}


class SF_OT_stack_new_collection(bpy.types.Operator):
    bl_idname='studio_fields.stack_new_collection';bl_label='New Collection'
    bl_description='Put the selected objects (or the selected row) into a new collection, like M > New Collection'
    bl_options={'UNDO'}
    def execute(self,context):
        objs=list(context.selected_objects)
        it=current(context)
        if not objs and it is not None and it.gowner is not None:objs=[it.gowner]
        parent=context.scene.collection
        if it is not None and it.kind=='COLLECTION' and bpy.data.collections.get(it.key):parent=bpy.data.collections[it.key]
        elif objs:
            first=next((c for c in objs[0].users_collection if c!=context.scene.collection),None)
            if first:parent=first
        col=bpy.data.collections.new('Collection');parent.children.link(col)
        for o in objs:move_to_collection(o,col)
        context.window_manager['_sf_stack_sig']='';sync()
        return {'FINISHED'}


class SF_OT_stack_drag_start(bpy.types.Operator):
    """Press on a Stack row and drag: moves it, like Cinema 4D. The grip still works too."""
    bl_idname='studio_fields.stack_drag_start';bl_label='Drag Stack Row'
    def invoke(self,context,event):
        import time
        a=context.area;r=context.region;wm=context.window_manager
        here=a is not None and r is not None and ((a.type=='VIEW_3D' and r.type=='UI') or (a.type=='PROPERTIES' and r.type=='WINDOW' and getattr(context.space_data,'context','')=='MODIFIER'))
        # Only when this press just picked a Stack row: dragging anything else stays untouched.
        fresh=time.time()-LAST_PICK[0]<1.5 and LAST_PICK[1]==wm.sf_stack_index
        if not here or not fresh or not 0<=wm.sf_stack_index<len(wm.sf_stack):return {'PASS_THROUGH'}
        LAST_PICK[0]=0.0
        bpy.ops.studio_fields.stack_drag('INVOKE_DEFAULT',index=wm.sf_stack_index,start_y=event.mouse_prev_press_y)
        return {'FINISHED'}


WATCH={'running':False}


def _stack_region_at(window,x,y):
    for a in window.screen.areas:
        if a.type not in {'VIEW_3D','PROPERTIES'}:continue
        for r in a.regions:
            if r.x<=x<r.x+r.width and r.y<=y<r.y+r.height:
                ok=(a.type=='VIEW_3D' and r.type=='UI') or (a.type=='PROPERTIES' and r.type=='WINDOW' and getattr(a.spaces.active,'context','')=='MODIFIER')
                return (a,r) if ok else (None,None)
    return None,None


class SF_OT_stack_watch(bpy.types.Operator):
    """Background helper. Blender's lists swallow press-and-drag before add-ons see it, so this
    watches the mouse (always passing every event on) and starts the Stack drag when a press
    on a Stack row turns into a drag."""
    bl_idname='studio_fields.stack_watch';bl_label='Stack Drag Helper';bl_options={'INTERNAL'}
    def invoke(self,context,event):
        if WATCH['running']:return {'CANCELLED'}
        WATCH['running']=True;self.press=None
        # Blender never autosaves while a modal operator runs, so step aside every 30 s
        # (TIMER event), let autosave in, and restart a second later.
        import time;self._t0=time.time()
        self._timer=context.window_manager.event_timer_add(30.0,window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL','PASS_THROUGH'}
    def _stop(self,context):
        try:context.window_manager.event_timer_remove(self._timer)
        except (AttributeError,ValueError,RuntimeError):pass
    def modal(self,context,event):
        if not WATCH['running']:
            self._stop(context);return {'CANCELLED','PASS_THROUGH'}
        import time
        if event.type=='TIMER' and time.time()-getattr(self,'_t0',0)>=29.5:
            if self.press is None and DRAG is None:
                self._stop(context);WATCH['running']=False
                bpy.app.timers.register(start_watch,first_interval=1.0)
                return {'FINISHED','PASS_THROUGH'}
            return {'PASS_THROUGH'}
        try:
            if event.type=='LEFTMOUSE' and event.value=='PRESS':
                import time;self.press=(event.mouse_x,event.mouse_y,time.time())
            elif event.type=='LEFTMOUSE' and event.value=='RELEASE':
                self.press=None
            elif event.type=='MOUSEMOVE' and self.press is not None and DRAG is None:
                px,py,pt=self.press
                if abs(event.mouse_y-py)>6 or abs(event.mouse_x-px)>10:
                    self.press=None
                    wm=context.window_manager
                    # The press must have just picked a Stack row (the list selects on press).
                    if LAST_PICK[0]>=pt-0.05 and 0<=wm.sf_stack_index<len(wm.sf_stack):
                        area,region=_stack_region_at(context.window,px,py)
                        if area is not None:
                            LAST_PICK[0]=0.0
                            with context.temp_override(window=context.window,area=area,region=region):
                                bpy.ops.studio_fields.stack_drag('INVOKE_DEFAULT',index=wm.sf_stack_index,start_y=py)
        except Exception as exc:
            print('Studio Fields stack drag:',exc)
        return {'PASS_THROUGH'}


def start_watch():
    if WATCH['running']:return None
    try:
        wm=bpy.context.window_manager
        win=wm.windows[0] if wm and wm.windows else None
        if win is None:return 1.0
        with bpy.context.temp_override(window=win):bpy.ops.studio_fields.stack_watch('INVOKE_DEFAULT')
    except Exception as exc:
        print('Studio Fields stack drag helper:',exc);return 2.0
    return None


from bpy.app.handlers import persistent


@persistent
def _restart_watch(*args):
    WATCH['running']=False  # modal handlers do not survive loading a file
    bpy.app.timers.register(start_watch,first_interval=0.5)


class SF_OT_stack_delete_key(bpy.types.Operator):
    bl_idname='studio_fields.stack_delete_key';bl_label='Delete Stack Row'
    bl_description='Delete the selected Stack row with the Delete key'
    bl_options={'UNDO'}
    def invoke(self,context,event):
        a=context.area;r=context.region
        here=a is not None and r is not None and ((a.type=='VIEW_3D' and r.type=='UI') or (a.type=='PROPERTIES' and r.type=='WINDOW' and getattr(context.space_data,'context','')=='MODIFIER'))
        if not here or current(context) is None:return {'PASS_THROUGH'}
        bpy.ops.studio_fields.stack_remove()
        for ar in context.screen.areas:ar.tag_redraw()
        return {'FINISHED'}


KEYMAPS=[]


CLASSES=(SF_OT_stack_tag,SF_OT_stack_watch,SF_OT_stack_drag_start,SF_OT_stack_delete_key,SF_MT_stack_add,SF_OT_stack_add_layer,SF_OT_stack_new_collection,SF_StackItem,SF_UL_stack,SF_OT_stack_collapse,SF_OT_stack_move,SF_OT_stack_remove,SF_OT_stack_duplicate,SF_OT_stack_copy,SF_OT_stack_paste,SF_OT_stack_drag,SF_OT_stack_select,SF_OT_stack_toggle,SF_OT_stack_baked)


def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    bpy.types.WindowManager.sf_stack=bpy.props.CollectionProperty(type=SF_StackItem)
    bpy.types.WindowManager.sf_stack_index=IntProperty(default=-1,update=on_pick)
    kc=bpy.context.window_manager.keyconfigs.addon
    if kc:
        km=kc.keymaps.new(name='Window',space_type='EMPTY')
        for key in ('DEL','BACK_SPACE'):KEYMAPS.append((km,km.keymap_items.new('studio_fields.stack_delete_key',key,'PRESS')))
        KEYMAPS.append((km,km.keymap_items.new('studio_fields.stack_drag_start','LEFTMOUSE','CLICK_DRAG')))
    if not bpy.app.background:
        if _restart_watch not in bpy.app.handlers.load_post:bpy.app.handlers.load_post.append(_restart_watch)
        WATCH['running']=False;bpy.app.timers.register(start_watch,first_interval=0.5)
    bpy.types.WindowManager.sf_stack_scope=EnumProperty(name='Show',items=[('SCENE','Whole Scene','Every object with Studio Fields effects'),('OBJECT','This Object','Only what touches the selection')],default='SCENE')


def unregister():
    if bpy.app.timers.is_registered(start_watch):bpy.app.timers.unregister(start_watch)
    WATCH['running']=False
    if _restart_watch in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(_restart_watch)
    for km,kmi in KEYMAPS:
        try:km.keymap_items.remove(kmi)
        except (AttributeError,RuntimeError,ReferenceError):pass
    KEYMAPS.clear()
    for name in ('sf_stack_scope','sf_stack_index','sf_stack'):
        try:delattr(bpy.types.WindowManager,name)
        except AttributeError:pass
    for cls in reversed(CLASSES):
        try:bpy.utils.unregister_class(cls)
        except RuntimeError:pass
