"""Mei first-fit rig, Blender 4.3. See BIND.md for inputs and limitations."""
import sys, struct, json, re
from pathlib import Path
from collections import defaultdict
import bpy
from mathutils import Vector as V, Matrix, Quaternion
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rig_audit import scan

root, psk, out = map(Path, sys.argv[sys.argv.index('--')+1:])
if out.exists() or out.suffix != '.blend':
    raise ValueError('Choose a fresh .blend destination')
chunks = {}
with psk.open('rb') as f:
    while h := f.read(32):
        n, _, size, count = struct.unpack('<20s3i',h)
        if not 0 <= size*count <= 128*1024**2:
            raise ValueError('Bad chunk size')
        buf = f.read(size*count)
        if len(buf) != size*count:
            raise ValueError('Short PSK chunk')
        chunks[n.rstrip(b'\0')] = buf


def records(name, fmt):
    return struct.iter_unpack('<'+fmt, chunks[name.encode()])


names, mats, parents, joint = [], [], [], {}
for i,(raw,_,_,p,x,y,z,w,a,b,c) in enumerate(records('REFSKELT','64siii4f3f16x')):
    name = raw.split(b'\0')[0].decode()
    if name in joint or (i and not 0 <= p < i):
        raise ValueError('Unexpected hierarchy')
    # The supplied PSK stores inverse local rotations for child bones.
    q = Quaternion((w,x,y,z)).normalized()
    m = Matrix.LocRotScale(V((a,b,c)), q.conjugated() if i else q, None)
    if i:
        m = mats[p] @ m
    names.append(name)
    parents.append(p)
    mats.append(m)
    joint[name] = m.translation.copy()
if len(names) != 268 or names[0] != 'root' or joint['hand_l'].x < 30:
    raise ValueError('Unexpected reference rig or coordinate convention')

scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 0.01
rig = bpy.data.objects.new('Armature', bpy.data.armatures.new('Mei_PSK'))
scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
rig.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
for i,n in enumerate(names):
    bone = rig.data.edit_bones.new(n)
    if i:
        bone.parent = rig.data.edit_bones[names[parents[i]]]
    bone.head = mats[i].translation
    bone.tail = bone.head + V((0,1,0))
    bone.matrix = mats[i]
    bone.length = 2.0
bpy.ops.object.mode_set(mode='OBJECT')
rig.data.display_type = 'STICK'
rig.hide_set(True)
points = [V(t) for t in records('PNTS0000','3f')]
wedges = [i for i, in records('VTXW0000','I12x')]
faces = [(wedges[a],wedges[b],wedges[c]) for a,b,c in records('FACE0000','HHH6x')]
skin = [dict() for _ in points]
for w,i,b in records('RAWWEIGHTS','fii'):
    if w > 0:
        skin[i][names[b]] = w
if any(abs(sum(s.values())-1)>1e-4 for s in skin):
    raise ValueError('Reference weight error')
ref = bpy.data.objects.new('Reference_W',bpy.data.meshes.new('Reference_W'))
scene.collection.objects.link(ref)
ref.data.from_pydata(points,[],faces)
ref.data.update()
ref.hide_render = True
ref.hide_set(True)
ref.display_type = 'WIRE'
for n in names:
    ref.vertex_groups.new(name=n)
for i,s in enumerate(skin):
    for n,w in s.items():
        ref.vertex_groups[n].add([i],w,'REPLACE')
ref.modifiers.new('PSK','ARMATURE').object = rig

# Partition reference weights by anatomical region to avoid transferring
# the nearby skirt or hair when sampling a limb.
trees = {}
limb = ('upperarm','lowerarm','thigh','calf')
for part in limb:
    for side in ('l','r'):
        valid = [i for i,s in enumerate(skin) if any(
            n.startswith(part+'_twist_') and n.endswith('_'+side) for n in s)]
        tree = KDTree(len(valid))
        for i in valid:
            tree.insert(points[i],i)
        tree.balance()
        trees[part,side] = tree

source = {n:V((x,z,y))*100 for n,_,(x,y,z) in scan(root/'model.pmx')[1]}
colors = {r['materialName']:r['colorInfo'] for r in
          json.loads((root/'KK_CharacterColors.json').read_text('utf-8-sig'))}
segments = {}
for side in ('l','r'):
    def src(n):
        return source['cf_j_'+n+'_'+side.upper()]
    for part,a,b,t in [('upperarm','arm00','forearm01','lowerarm'),
                       ('lowerarm','forearm01','hand','hand'),
                       ('thigh','thigh00','leg01','calf'),
                       ('calf','leg01','leg03','foot')]:
        v = src(b)-src(a)
        anchor = joint[part+'_'+side]
        u = joint[t+'_'+side]-anchor
        segments[part,side] = (src(a),anchor,v.rotation_difference(u),u.length/v.length)


def fit_segment(p,part,side):
    a,b,q,scale = segments[part,side]
    return b + (q @ (p-a))*scale


def mix(a,b,value,lo,hi):
    t = max(0,min(1,(value-lo)/(hi-lo)))
    return a.lerp(b,t*t*(3-2*t))


def twist(result, part, side, point, amount):
    # Blend four nearest PSK vertices, restricted to the matching segment.
    weights = defaultdict(float)
    for _,i,d in trees[part,side].find_n(point,4):
        for n,w in skin[i].items():
            if n.startswith(part+'_twist_') and n.endswith('_'+side):
                weights[n] += w/(0.1+d*d)
    total = sum(weights.values())
    for n,w in weights.items():
        result[n] += amount*w/total


def fit(p,links,slot,body):
    x,y,z = p
    side = 'l' if x>=0 else 'r'
    suffix = '_'+side
    head = joint['head'] + (p-source['cf_j_head'])*1.28
    torso = V((1.30*x,1.26*y+1,1.28*z))
    torso = mix(torso, V((1.30*x,1.26*y+1,141.3+(z-114)*1.12)),z,80,112)
    torso = mix(torso,head,z,114,122)
    if (body and slot not in (20,21)) or (not body and (slot<=12 or 23<=slot<=25)):
        return head, {'head':1.0}
    if not body and slot in (13,15,17) and z<87:
        # Soft approximation only. A cloth pass is still needed for kicks.
        k = min(0.68,max(0,(83-z)/43)) * (1 - 0.65*min(1,max(0,(y-5)/12)))
        left = min(1,max(0,0.5+x/35))
        return torso, {'pelvis':1-k,'thigh_twist_01_l':k*left,'thigh_twist_01_r':k*(1-left)}
    arm = sum(w for n,w in links if re.search('arm|wrist|hand|elbo|thumb|little|index|middle|ring',n))
    leg = sum(w for n,w in links if re.search('thigh|leg|knee|foot|toes',n))
    result = defaultdict(float)
    pos = torso
    if arm>0 or (not body and slot==20):
        a = mix(fit_segment(p,'upperarm',side),fit_segment(p,'lowerarm',side),abs(x),26,32)
        pos = torso.lerp(a,min(1,arm))
    elif leg>0 or (not body and slot in (21,22)):
        a = mix(fit_segment(p,'calf',side),fit_segment(p,'thigh',side),z,37,47)
        foot = joint['foot'+suffix]+(p-source['cf_j_leg03_'+side.upper()])*1.28
        a = mix(foot,a,z,6,13)
        pos = torso.lerp(a,min(1,leg))
    for n,w in links:
        finger = re.search(r'(thumb|little|index|middle|ring)(\d\d)',n)
        if finger:
            dst = finger[1].replace('little','pinky')+'_'+finger[2]+suffix
        elif 'hand' in n:
            dst = 'hand'+suffix
        elif 'elbo' in n or 'knee' in n:
            a,b = ('upperarm','lowerarm') if 'elbo' in n else ('thigh','calf')
            twist(result,a,side,pos,w*.5)
            twist(result,b,side,pos,w*.5)
            continue
        elif re.search('arm|wrist|leg|thigh',n):
            part = ('lowerarm' if 'forearm' in n or 'wrist' in n else
                    'upperarm' if 'arm' in n else 'thigh' if 'thigh' in n or n.startswith('cf_s_leg_') else 'calf')
            twist(result,part,side,pos,w)
            continue
        elif 'foot' in n or 'toes' in n:
            dst = ('ball' if 'toes' in n else 'foot')+suffix
        elif 'shoulder' in n:
            dst = 'clavicle'+suffix
        elif 'neck' in n:
            dst = 'neck_02' if z>119 else 'neck_01'
        elif 'head' in n or z>121:
            dst = 'head'
        elif 'spine' in n or z>91:
            dst = 'spine_03' if z>101 else 'spine_02' if z>93 else 'spine_01'
        else:
            dst = 'pelvis'
        result[dst] += w
    return pos,result


for label in ('Body','Outfit'):
    obj = bpy.data.objects[label]
    mesh = obj.data
    slots = [None]*len(mesh.vertices)
    for poly in mesh.polygons:
        for i in poly.vertices:
            if slots[i] is None:
                slots[i] = poly.material_index
    groups = [g.name for g in obj.vertex_groups]
    data = []
    for v,slot in zip(mesh.vertices,slots):
        links = [(groups[g.group],g.weight) for g in v.groups]
        pos,ws = fit(v.co*100,links,slot,label=='Body')
        v.co = pos
        items = sorted(((w,n) for n,w in ws.items() if w>1e-6),reverse=True)[:4]
        total = sum(w for w,n in items)
        if not total:
            raise ValueError('Unbound point')
        data.append([(n,w/total) for w,n in items])
    obj.vertex_groups.clear()
    del obj['source_bone_groups']
    for n in names:
        obj.vertex_groups.new(name=n)
    for i,items in enumerate(data):
        for n,w in items:
            obj.vertex_groups[n].add([i],w,'REPLACE')
    obj.modifiers.new('PSK','ARMATURE').object = rig
    mesh.update()
    for k,mat in enumerate(mesh.materials):
        n = mat['source_name']
        mat.use_nodes = True
        nodes = mat.node_tree.nodes
        shader = next(t for t in nodes if t.type=='BSDF_PRINCIPLED')
        if n in colors and colors[n] and mat.get('needs_review'):
            c = colors[n][0]
            rgba = tuple((c[key]/255)**2.2 for key in 'rgb')+(1.0,)
            shader.inputs['Base Color'].default_value = rgba
            mat.diffuse_color = rgba
        if label=='Body' and k in (2,9,10,11,16,17,18,21):
            shader.inputs['Alpha'].default_value = 0
            mat.diffuse_color = (0,0,0,0)
        elif label=='Body' and k in (3,4,6,7,8):
            image = next((t for t in nodes if t.type=='TEX_IMAGE'),None)
            if image:
                mat.node_tree.links.new(image.outputs['Alpha'],shader.inputs['Alpha'])
for area in bpy.context.screen.areas:
    if area.type=='VIEW_3D':
        space = area.spaces.active
        space.region_3d.view_location = (0,0,95)
        space.region_3d.view_distance = 300
        space.region_3d.view_rotation = Quaternion((1,0,0),1.57079633)
        space.region_3d.view_perspective = 'ORTHO'
        space.overlay.show_overlays = False
        space.shading.color_type = 'TEXTURE'
bpy.ops.wm.save_as_mainfile(filepath=str(out.resolve()))
