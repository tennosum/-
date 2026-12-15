"""Run in background on a copy of the bound blend. Leaves no changes on disk."""
import bpy
import numpy as np
from mathutils import Quaternion, Vector
from math import radians

rig = bpy.data.objects['Armature']
bones = rig.data.bones
assert len(bones)==268 and sum(not b.parent for b in bones)==1
assert abs(bones['head'].head_local.z-162.7)<0.1
assert abs(bones['hand_l'].head_local.x-39.35)<0.1
rig.hide_set(False)
objects = [bpy.data.objects[n] for n in ('Body','Outfit')]
base = {}


def coords(o):
    pts = np.empty((len(o.data.vertices),3),dtype=np.float32)
    o.data.vertices.foreach_get('co',pts.ravel())
    assert np.isfinite(pts).all()
    return pts


for obj in objects:
    mesh = obj.data
    assert not mesh.validate()
    assert obj.modifiers[0].object==rig
    assert all(g.name in bones for g in obj.vertex_groups)
    assert all(1<=len(v.groups)<=4 and abs(sum(g.weight for g in v.groups)-1)<1e-5
               for v in mesh.vertices)
    if obj.name=='Outfit':
        pins = {v for p in mesh.polygons if p.material_index==0 for v in p.vertices}
        assert len(pins)==440 and all(obj.vertex_groups['head'].weight(i)==1 for i in pins)
    edges = np.array([e.vertices[:] for e in mesh.edges])
    pts = coords(obj)
    base[obj.name] = pts,edges,np.linalg.norm(pts[edges[:,0]]-pts[edges[:,1]],axis=1)
    print(obj.name,len(pts),len(mesh.polygons),'skin OK')

for name,axis,angle in [('head',(0,0,1),35),('lowerarm_l',(0,1,0),75),
                        ('thigh_r',(1,0,0),-50),('calf_l',(1,0,0),70)]:
    pb = rig.pose.bones[name]
    pb.rotation_mode = 'QUATERNION'
    pb.rotation_quaternion = Quaternion(pb.bone.matrix_local.to_3x3().inverted() @ Vector(axis),radians(angle))
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    for o in objects:
        pts,e,old = base[o.name]
        co = coords(o.evaluated_get(graph))
        moved = np.linalg.norm(co-pts,axis=1)
        assert moved.max()>1
        change = np.linalg.norm(co[e[:,0]]-co[e[:,1]],axis=1)-old
        print(name,o.name,'moved',sum(moved>.1),'peak edge growth cm',round(float(change.max()),2),
              'edge',e[change.argmax()], 'start',pts[e[change.argmax()][0]].round(2))
    pb.rotation_quaternion.identity()
    bpy.context.view_layer.update()
for o in objects:
    assert np.max(np.abs(coords(o.evaluated_get(bpy.context.evaluated_depsgraph_get()))-base[o.name][0]))<0.002
print('Returned to rest pose')
