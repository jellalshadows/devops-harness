import hashlib, json, os, sys, tempfile, unittest, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import selfupdate

def make_app_zip(td: Path, version: str, ok: bool = True) -> Path:
    src = td / f"src-{version}"; src.mkdir()
    codex = src / "codex"
    codex.write_text("#!/bin/sh\necho codex %s\n" % version if ok else "#!/bin/sh\nexit 1\n")
    codex.chmod(0o755)
    (src / "VERSION").write_text(version + "\n")
    (src / "instalar.sh").write_text("#!/bin/sh\n")
    zpath = td / f"app-{version}.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        for f in src.iterdir():
            zf.write(f, f.name)
    return zpath

def fake_release(tag, zip_path=None, with_sha=True):
    assets = []
    if zip_path:
        name = selfupdate.platform_asset() or "harness-devops-macos-arm64.zip"
        assets.append({"name": name, "browser_download_url": f"file://{zip_path}"})
        if with_sha:
            sha = Path(str(zip_path) + ".sha256")
            digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
            sha.write_text(f"{digest}  {name}\n")
            assets.append({"name": name + ".sha256",
                           "browser_download_url": f"file://{sha}"})
    return {"tag_name": tag, "assets": assets, "html_url": "https://example.invalid"}

class TestSelfUpdate(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        os.environ["DEVOPS_HARNESS_HOME"] = self.td.name
        os.environ["DEVOPS_HARNESS_ASSET"] = "harness-devops-macos-arm64.zip"
        self.root = Path(self.td.name)
    def tearDown(self):
        self.td.cleanup()

    def install(self, version, ok=True):
        z = make_app_zip(self.root, version, ok)
        return selfupdate.install_zip(z, version, processes=[])

    def test_install_backup_and_current(self):
        r = self.install("0.3.0"); self.assertTrue(r["ok"], r)
        r = self.install("0.4.0"); self.assertTrue(r["ok"], r)
        self.assertEqual(r["previous"], "0.3.0")
        self.assertTrue(Path(r["backup"]).exists())
        self.assertEqual(selfupdate.current()["version"], "0.4.0")

    def test_bad_smoke_rolls_back(self):
        self.assertTrue(self.install("0.3.0")["ok"])
        r = self.install("0.4.0", ok=False)
        self.assertFalse(r["ok"]); self.assertTrue(r["rolled_back"])
        self.assertEqual(selfupdate.current()["version"], "0.3.0")

    def test_hash_mismatch_rejected(self):
        z = make_app_zip(self.root, "0.4.0")
        r = selfupdate.install_zip(z, "0.4.0", expected_sha="0" * 64, processes=[])
        self.assertFalse(r["ok"]); self.assertIn("hash", r["error"])

    def test_never_mid_session(self):
        z = make_app_zip(self.root, "0.4.0")
        r = selfupdate.install_zip(z, "0.4.0", processes=[(123, "/usr/local/bin/codex")])
        self.assertFalse(r["ok"]); self.assertIn("sesion", r["error"])
        (self.root / "session.lock").write_text("x")
        r = selfupdate.install_zip(z, "0.4.0", processes=[])
        self.assertFalse(r["ok"]); self.assertIn("lock", r["error"])

    def test_check_and_update_with_sha(self):
        self.assertTrue(self.install("0.3.0")["ok"])
        z = make_app_zip(self.root, "0.4.0")
        rel = fake_release("v0.4.0", z)
        info = selfupdate.check(rel)
        self.assertTrue(info["update_available"]); self.assertFalse(info["major_bump"])
        r = selfupdate.update(release=rel, processes=[])
        self.assertTrue(r["ok"], r); self.assertTrue(r["updated"])
        self.assertEqual(selfupdate.current()["version"], "0.4.0")

    def test_major_bump_needs_user_decision(self):
        self.assertTrue(self.install("0.3.0")["ok"])
        z = make_app_zip(self.root, "1.0.0")
        rel = fake_release("v1.0.0", z)
        r = selfupdate.update(release=rel, processes=[], ask=lambda _: "n")
        self.assertTrue(r["ok"]); self.assertFalse(r["updated"]); self.assertTrue(r["declined"])
        self.assertEqual(selfupdate.current()["version"], "0.3.0")
        r = selfupdate.update(release=rel, processes=[], ask=lambda _: "s")
        self.assertTrue(r["updated"])
        self.assertEqual(selfupdate.current()["version"], "1.0.0")

    def test_no_update_when_current(self):
        self.assertTrue(self.install("0.4.0")["ok"])
        r = selfupdate.update(release=fake_release("v0.4.0"), processes=[])
        self.assertTrue(r["ok"]); self.assertFalse(r["updated"])

    def test_entry_scripts_exist_and_are_ascii_ps(self):
        base = Path(__file__).resolve().parent.parent / "installer"
        for name in ("instalar.ps1", "actualizar.ps1", "instalar.sh", "actualizar.sh"):
            self.assertTrue((base / name).exists(), name)
        for name in ("instalar.ps1", "actualizar.ps1"):
            (base / name).read_bytes().decode("ascii")  # PS 5.1 sin sorpresas

if __name__ == "__main__":
    unittest.main()
