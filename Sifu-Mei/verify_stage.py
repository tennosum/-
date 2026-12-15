"""Regression checks for the first Mei input. Run via Blender -b FILE --python-exit-code 1 -P verify_stage.py."""
import bpy

for name, faces, source_size, fixed in [('Body', 46720, 26642, 0), ('Outfit', 60738, 40056, 440)]:
    obj = bpy.data.objects[name]
    mesh = obj.data
    assert not mesh.validate()
    assert len(mesh.polygons) == faces
    assert len(mesh.uv_layers.active.data) == faces * 3
    assert {v.value for v in mesh.attributes['pmx_vertex'].data} == set(range(source_size))
    assert obj['rigid_head_vertices'] == fixed
    assert all(abs(sum(g.weight for g in v.groups) - 1) < 1e-5 for v in mesh.vertices)
    if fixed:
        indices = {i for p in mesh.polygons if p.material_index == 0 for i in p.vertices}
        assert len(indices) == fixed
        assert all(obj.vertex_groups['cf_j_head'].weight(i) == 1 for i in indices)
    print(name, 'OK', len(mesh.vertices), faces, fixed)
images = list(bpy.data.images)
assert len(images) == 27 and all(i.packed_file and i.size[0] > 0 for i in images)
print("Packed textures OK")
