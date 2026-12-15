import tempfile
import unittest
from pathlib import Path
from inspect_kk import inspect_pmx
from pack import manifest, MESH


class Tests(unittest.TestCase):
    def test_truncated(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "model.pmx"
            file.write_bytes(b"PMX ")
            with self.assertRaises(ValueError):
                inspect_pmx(file)

    def test_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mesh = root / MESH
            mesh.parent.mkdir(parents=True)
            mesh.with_suffix(".uasset").write_bytes(b"a")
            with self.assertRaises(ValueError):
                manifest(root)
            mesh.with_suffix(".uexp").write_bytes(b"b")
            self.assertIn("../../../Sifu/Content/" + MESH + ".uexp", manifest(root))
            (root / "Base_skeleton.uasset").write_bytes(b"c")
            with self.assertRaises(ValueError):
                manifest(root)
