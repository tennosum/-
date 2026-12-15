"""Run from the original bound .blend, in a disposable background process."""
import bpy,sys
from pathlib import Path
fbx = Path(sys.argv[sys.argv.index('--')+1]).resolve()


def hierarchy(rig):
    return {b.name:(b.parent.name if b.parent else None) for b in rig.data.bones}


orig = bpy.data.objects['Armature']
expected = hierarchy(orig)
joints = {b.name:b.head_local.copy() for b in orig.data.bones}
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.unit_settings.scale_length = 0.01
bpy.ops.import_scene.fbx(filepath=str(fbx),use_anim=False)
rig, = [o for o in bpy.data.objects if o.type=='ARMATURE']
assert hierarchy(rig)==expected and len(expected)==268
err = max((rig.matrix_world @ b.head_local-joints[b.name]).length for b in rig.data.bones)
print('max joint error cm',err)
assert err < 0.01
meshes = [o for o in bpy.data.objects if o.type=='MESH']
assert {o.name for o in meshes}=={'Body','Outfit'}
for obj in meshes:
    print(obj.name, len(obj.data.vertices), len(obj.data.polygons),obj.dimensions[:])
    assert obj.find_armature()==rig
    assert all(1<=len(v.groups)<=4 and abs(sum(g.weight for g in v.groups)-1)<1e-4 for v in obj.data.vertices)
assert sum(len(o.data.polygons) for o in meshes)==107458
print('Roundtrip OK')
