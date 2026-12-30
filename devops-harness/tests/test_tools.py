import json, os, sys, tarfile, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tools

def make_pkg(td: Path, name: str, script: str) -> Path:
    src = td / name
    src.write_text(script)
    src.chmod(0o755)
    arc = td / f"{name}.tar.gz"
    with tarfile.open(arc, "w:gz") as tf:
        tf.add(src, arcname=name)
    return arc

COMP = {"name": "fake", "version": "1.0.0", "smoke": ["--version"],
        "assets": {tools.platform_key(): {"url": "file:///none", "binary": "fake", "sha256": {}}}}

class TestTools(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        os.environ["DEVOPS_HARNESS_HOME"] = self.td.name
    def tearDown(self):
        self.td.cleanup()

    def test_install_and_rollback_on_bad_smoke(self):
        td = Path(self.td.name)
        good = make_pkg(td, "fake", "#!/bin/sh\necho 1.0.0\n")
        r = tools.install_component(COMP, url=f"file://{good}", expected_sha=tools.sha256(good))
        self.assertTrue(r["ok"], r)
        bad = make_pkg(td, "fake", "#!/bin/sh\nexit 1\n")
        r = tools.install_component(COMP, version="1.1.0", url=f"file://{bad}",
                                    expected_sha=tools.sha256(bad))
        self.assertFalse(r["ok"])
        self.assertTrue(r["rolled_back"])
        self.assertEqual(r["version"], "1.0.0")

    def test_hash_mismatch_rejected(self):
        td = Path(self.td.name)
        pkg = make_pkg(td, "fake", "#!/bin/sh\necho x\n")
        r = tools.install_component(COMP, url=f"file://{pkg}", expected_sha="0" * 64)
        self.assertFalse(r["ok"])
        self.assertIn("hash", r["error"])

    def test_major_bump_warns(self):
        td = Path(self.td.name)
        good = make_pkg(td, "fake", "#!/bin/sh\necho 1\n")
        tools.install_component(COMP, url=f"file://{good}", expected_sha=tools.sha256(good))
        r = tools.install_component(COMP, version="2.0.0", url=f"file://{good}",
                                    expected_sha=tools.sha256(good))
        self.assertFalse(r["ok"])
        self.assertTrue(r["breaking"])

if __name__ == "__main__":
    unittest.main()
