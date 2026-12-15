"""Prepare a UE4 response file from an isolated cooked Sifu/Content tree."""
import argparse
from pathlib import Path
import shutil
import subprocess

MESH = "Characters/MainChar/W/Meshes/SK_W_MainChar_01"
CUSTOM = "Mods/SifuMei/"


def manifest(root):
    rows = []
    for p in sorted(root.rglob("*")):
        if p.is_symlink() or not p.resolve().is_relative_to(root.resolve()):
            raise ValueError("Unexpected link")
        if p.is_dir():
            continue
        name = p.relative_to(root).as_posix()
        if (p.suffix not in {".uasset", ".uexp", ".ubulk"} or
                not (name == MESH + p.suffix or name.startswith(CUSTOM)) or
                not p.stat().st_size or not p.with_suffix(".uasset").is_file()):
            raise ValueError(f"Unexpected or incomplete asset: {name}")
        rows.append(f'"{p.resolve().as_posix()}" "../../../Sifu/Content/{name}"')
    for ext in [".uasset", ".uexp"]:
        if not (root / (MESH + ext)).is_file():
            raise ValueError(f"Missing cooked mesh {ext}")
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("content", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--unrealpak", type=Path)
    parser.add_argument("--sig", type=Path)
    args = parser.parse_args()
    if bool(args.unrealpak) != bool(args.sig):
        parser.error("Supply both --unrealpak and --sig for a real build")
    rows = manifest(args.content)
    args.output.mkdir(parents=True, exist_ok=True)
    pak = args.output / "pakchunk99-SifuMei_P.pak"
    sig = pak.with_suffix(".sig")
    response = args.output / "response.txt"
    if pak.exists() or sig.exists() or response.exists():
        parser.error("Use a fresh output directory")
    response.write_text(rows, encoding="utf-8")
    if args.unrealpak:
        if not args.sig.is_file() or not args.sig.stat().st_size:
            parser.error("Missing original game signature")
        exe = str(args.unrealpak.resolve())
        subprocess.run([exe, str(pak), f"-Create={response}"], check=True)
        subprocess.run([exe, str(pak), "-Test"], check=True)
        shutil.copyfile(args.sig, sig)
    else:
        print("Manifest only. No pak generated.")
