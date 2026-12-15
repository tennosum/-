"""Blender 4.3 static staging for a KK PMX 2.0 export. Run in background.
blender -b --factory-startup --python-exit-code 1 -P stage_kk.py -- INPUT NEW.blend
Imports BDEF4 groups, primary UVs and material boundaries. No rig, morph or KK shader import.
"""
from pathlib import Path
import json
import struct
import sys
import bpy


def build(path, label):
    from inspect_kk import inspect_pmx
    _, bones = inspect_pmx(path)
    weights = []
    with path.open('rb') as stream:
        def take(n):
            if not 0 <= n <= 128 * 1024**2:
                raise ValueError("Invalid field size")
            data = stream.read(n)
            if len(data) != n:
                raise ValueError("Truncated input")
            return data

        def num(size=4):
            return int.from_bytes(take(size), 'little')

        if take(9) != b'PMX ' + struct.pack('<fB', 2.0, 8):
            raise ValueError("Expected PMX 2.0")
        enc, extra, vi, ti, _, bi, _, _ = take(8)

        def string():
            return take(num()).decode(('utf-16le', 'utf-8')[enc])

        for _ in range(4):
            string()
        points, uv = [], []
        for _ in range(num()):
            x, y, z, nx, ny, nz, u, v = struct.unpack('<8f', take(32))
            points.append((x, z, y))
            uv.append((u, 1 - v))
            take(16 * extra)
            if num(1) != 2:
                raise ValueError("This staging script expects BDEF4")
            ids = struct.unpack('<4' + {1:'b', 2:'h', 4:'i'}[bi], take(4*bi))
            ws = struct.unpack('<4f', take(16))
            weights.append([(i, w) for i, w in zip(ids, ws) if w > 0])
            take(4)
        count = num()
        fmt = '<3' + {1:'B', 2:'H', 4:'I'}[vi]
        faces = [(i, k, j) for i, j, k in struct.iter_unpack(fmt, take(vi*count))]
        if any(max(f) >= len(points) for f in faces):
            raise ValueError("Invalid vertex reference")
        for _ in range(num()):
            string()
        # Overlapping eyeliner and shadow layers can share all three indices.
        # Give repeated triangles independent indices and retain source IDs.
        source = list(range(len(points)))
        seen, copies = set(), {}
        for ix, face in enumerate(faces):
            key = tuple(sorted(face))
            if key in seen:
                for v in face:
                    if v not in copies:
                        copies[v] = len(points)
                        points.append(points[v])
                        uv.append(uv[v])
                        source.append(v)
                faces[ix] = tuple(copies[v] for v in face)
            seen.add(key)
        mesh = bpy.data.meshes.new(label)
        mesh.from_pydata(points, [], faces)
        obj = bpy.data.objects.new(label, mesh)
        bpy.context.scene.collection.objects.link(obj)
        attr = mesh.attributes.new("pmx_vertex", 'INT', 'POINT')
        attr.data.foreach_set("value", source)
        layer = mesh.uv_layers.new()
        layer.data.foreach_set('uv', [a for loop in mesh.loops for a in uv[loop.vertex_index]])
        slots, matched = [], 0
        for index in range(num()):
            name = string()
            string()
            take(65 + 2*ti + 1)
            take(1 if num(1) else ti)
            string()
            length = num()
            if length % 3 or len(slots) + length//3 > len(faces):
                raise ValueError("Invalid group length")
            slots.extend([index] * (length//3))
            mat = bpy.data.materials.new(name)
            mesh.materials.append(mat)
            mat['source_name'] = name
            if '/' in name or chr(92) in name:
                raise ValueError("Unexpected material name")
            texture = path.parent / (name + '_MT_CT.png')
            if texture.is_file() and texture.resolve().parent == path.parent.resolve():
                mat.use_nodes = True
                nodes = mat.node_tree.nodes
                tex = nodes.new('ShaderNodeTexImage')
                tex.location = (-450, 300)
                tex.image = bpy.data.images.load(str(texture), check_existing=True)
                if not tex.image.size[0]:
                    raise ValueError("Unreadable image")
                bsdf = next(n for n in nodes if n.type == 'BSDF_PRINCIPLED')
                mat.node_tree.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
                matched += 1
            else:
                mat['needs_review'] = True
        if len(slots) != len(faces):
            raise ValueError("Incomplete material groups")
        mesh.polygons.foreach_set('material_index', slots)
        mesh.update()
        if mesh.validate():
            raise ValueError("Unexpected topology changes")
        # Only rigidly attach unweighted vertices with a verified head parent.
        records = json.loads((root / 'KK_SMRData.json').read_text('utf-8-sig'))
        rigid = {n for row in records if not row["SMRBoneNames"]
                 and "cf_j_head" in row["SMRPath"].split("/")
                 for n in row["SMRMaterialNames"]}
        candidates, excluded = set(), set()
        for poly in mesh.polygons:
            dest = candidates if mesh.materials[poly.material_index]["source_name"] in rigid else excluded
            dest.update(poly.vertices)
        groups = {}
        fixed = 0
        for i, original in enumerate(source):
            links = weights[original]
            if not links and i in candidates and i not in excluded and bones.count("cf_j_head") == 1:
                links = [(bones.index("cf_j_head"), 1.0)]
                fixed += 1
            if not links or abs(sum(w for _, w in links)-1) > 1e-5:
                raise ValueError("Unresolved weights")
            for bone, weight in links:
                if not 0 <= bone < len(bones):
                    raise ValueError("Invalid weighted joint")
                if bone not in groups:
                    groups[bone] = obj.vertex_groups.new(name=bones[bone])
                groups[bone].add([i], weight, 'ADD')
        obj["rigid_head_vertices"] = fixed
        obj["source_bone_groups"] = json.dumps({i:g.name for i,g in groups.items()})
        print(label, len(points), len(faces), matched, 'of', len(mesh.materials), 'base maps')


if __name__ == '__main__':
    if not bpy.app.background:
        raise RuntimeError("Use a separate background Blender process")
    root, dst = [Path(x).resolve() for x in sys.argv[sys.argv.index('--')+1:]]
    if dst.exists() or dst.suffix != '.blend':
        raise ValueError("Choose a new .blend output")
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from inspect_kk import audit
    print(audit(root))
    refs = {row['textureName'] for row in json.loads((root/'KK_TextureData.json').read_text('utf-8-sig'))}
    missing = refs - {p.name for p in root.rglob('*.png')}
    print(len(refs), 'texture names;', len(missing), 'missing')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build(root/'model.pmx', 'Body')
    build(root/'Outfit 00'/'model.pmx', 'Outfit')
    bpy.ops.file.pack_all()
    for image in bpy.data.images:
        image.filepath_raw = "//textures/" + image.name
    bpy.ops.wm.save_as_mainfile(filepath=str(dst))
