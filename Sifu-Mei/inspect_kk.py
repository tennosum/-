"""Read a KK export up to the PMX morph count. Python 3.10+, no dependencies."""
from pathlib import Path
import argparse
import json
import struct


def inspect_pmx(path):
    with path.open("rb") as stream:
        def read(size):
            if size < 0 or size > 128 * 1024**2:
                raise ValueError("Invalid PMX field size")
            data = stream.read(size)
            if len(data) != size:
                raise ValueError("Truncated PMX")
            return data

        def number(size=4):
            return int.from_bytes(read(size), "little")

        if read(4) != b"PMX " or struct.unpack("<f", read(4))[0] != 2.0 or number(1) != 8:
            raise ValueError("Expected PMX 2.0")
        enc, uv, vertex, texture, material, bone, morph, rigid = read(8)
        if enc > 1 or uv > 4 or not {vertex, texture, material, bone, morph, rigid} <= {1, 2, 4}:
            raise ValueError("Invalid PMX header")

        def string():
            return read(number()).decode(("utf-16le", "utf-8")[enc])

        for _ in range(4):
            string()
        vertices = number()
        for _ in range(vertices):
            read(32 + 16 * uv)
            mode = number(1)
            if mode > 3:
                raise ValueError("Unknown skinning method")
            read((bone, bone * 2 + 4, bone * 4 + 16, bone * 2 + 40)[mode] + 4)
        indices = number()
        if not vertices or not indices or indices % 3:
            raise ValueError("Invalid triangle count")
        read(indices * vertex)
        textures = number()
        for _ in range(textures):
            string()
        slots = number()
        covered = 0
        for _ in range(slots):
            string()
            string()
            read(65 + 2 * texture + 1)
            read(1 if number(1) else texture)
            string()
            covered += number()
        if covered != indices:
            raise ValueError("Material index totals differ")
        bones = []
        for _ in range(number()):
            bones.append(string())
            string()
            read(16 + bone)
            flags = number(2)
            read(bone if flags & 1 else 12)
            for mask, size in [(0x300, bone + 4), (0x400, 12), (0x800, 24), (0x2000, 4)]:
                if flags & mask:
                    read(size)
            if flags & 32:
                read(bone + 8)
                for _ in range(number()):
                    read(bone)
                    if number(1):
                        read(24)
        return dict(vertices=vertices, triangles=indices // 3, materials=slots,
                    textures=textures, bones=len(bones), morphs=number()), bones


def audit(root):
    body, a = inspect_pmx(root / "model.pmx")
    outfit, b = inspect_pmx(root / "Outfit 00" / "model.pmx")
    configs = list(root.glob("KK_*.json"))
    empty = []
    for path in configs:
        if path.stat().st_size:
            json.loads(path.read_text(encoding="utf-8-sig"))
        else:
            empty.append(path.name)
    for name in ["KK_MaterialData.json", "KK_TextureData.json"]:
        if not (root / name).stat().st_size:
            raise ValueError(f"Missing data in {name}")
    images = list(root.rglob("*.png"))
    if not images:
        raise ValueError("No PNG textures")
    for path in images:
        with path.open("rb") as image:
            if image.read(8) != bytes.fromhex("89504e470d0a1a0a"):
                raise ValueError(f"Invalid PNG signature in {path.name}")
    return dict(body=body, outfit=outfit, same_bone_names_in_order=a == b,
                png=len(images), configs=len(configs), empty_configs=sorted(empty))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    try:
        print(json.dumps(audit(parser.parse_args().root), indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
