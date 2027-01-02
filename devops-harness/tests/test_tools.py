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

    def test_setup_reuses_system_binary_without_reinstall(self):
        td = Path(self.td.name)
        bindir = Path(tempfile.mkdtemp()) / "sysbin"; bindir.mkdir()
        fake = bindir / "fake"; fake.write_text("#!/bin/sh\necho sys\n"); fake.chmod(0o755)
        os.environ["PATH"] = str(bindir) + os.pathsep + os.environ["PATH"]
        manifest = {"components": [COMP]}
        res = tools.setup(manifest, {"fake": True}, ask=lambda _: "", yes=False)
        self.assertEqual(res[0]["source"], "system")
        cur = json.loads((td / "tools/fake/current.json").read_text())
        self.assertEqual(cur["binary"], str(fake))
        self.assertTrue(tools.doctor(manifest, {"fake": True})[0]["ok"])

    def test_setup_asks_and_skips_unselected_missing(self):
        manifest = {"components": [dict(COMP, name="nope-tool-xyz",
                     assets={tools.platform_key(): {"url": "file:///none", "binary": "nope-tool-xyz", "sha256": {}}})]}
        res = tools.setup(manifest, {"nope-tool-xyz": True}, ask=lambda _: "1", yes=False)
        self.assertEqual(res, [])

    def test_checksums_url_verifies_and_fails_closed(self):
        td = Path(self.td.name)
        good = make_pkg(td, "fake", "#!/bin/sh\necho 1.0.0\n")
        checks = td / "checksums.txt"
        checks.write_text(f"{tools.sha256(good)}  {good.name}\n")
        comp = {"name": "fake", "version": "1.0.0", "smoke": ["--version"],
                "assets": {tools.platform_key(): {
                    "url": f"file://{good}", "binary": "fake", "sha256": {},
                    "checksums_url": f"file://{checks}"}}}
        r = tools.install_component(comp)
        self.assertTrue(r["ok"], r); self.assertTrue(r["hash_verified"])
        checks.write_text(f"{'0'*64}  {good.name}\n")
        r = tools.install_component(comp, version="1.1.0")
        self.assertFalse(r["ok"]); self.assertIn("hash", r["error"])
        comp["assets"][tools.platform_key()]["checksums_url"] = "file:///no-existe"
        r = tools.install_component(comp, version="1.2.0")
        self.assertFalse(r["ok"]); self.assertIn("checksums", r["error"])

    def test_download_failure_is_reported_not_raised(self):
        comp = {"name": "fake", "version": "9.9.9", "smoke": ["--version"],
                "assets": {tools.platform_key(): {
                    "url": "file:///no-existe.zip", "binary": "fake", "sha256": {}}}}
        r = tools.install_component(comp)
        self.assertFalse(r["ok"]); self.assertIn("descarga", r["error"])

if __name__ == "__main__":
    unittest.main()
