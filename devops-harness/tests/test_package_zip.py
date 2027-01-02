import hashlib, sys, tempfile, unittest, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import package_zip

class TestPackageZip(unittest.TestCase):
    def fake_binaries(self, td, names):
        out = []
        for n in names:
            p = Path(td) / n; p.write_bytes(b"fake-binary"); out.append(p)
        return out

    def test_windows_zip_has_single_entry_and_payload(self):
        with tempfile.TemporaryDirectory() as td:
            bins = self.fake_binaries(td, ["codex.exe", "codex-code-mode-host.exe",
                                           "codex-windows-sandbox-setup.exe"])
            out = Path(td) / "harness-devops-windows-x64.zip"
            r = package_zip.build("windows", "v0.4.0", bins, out)
            names = zipfile.ZipFile(out).namelist()
            for expected in ("codex.exe", "instalar.ps1", "actualizar.ps1", "VERSION",
                             "devops-harness/manifest.json",
                             "devops-harness/installer/install.ps1",
                             "devops-harness/selfupdate.py",
                             "devops-harness/config.toml"):
                self.assertIn(expected, names)
            self.assertNotIn("instalar.sh", names)
            self.assertEqual(zipfile.ZipFile(out).read("VERSION"), b"0.4.0\n")
            sha_text = Path(r["sha256_file"]).read_text()
            self.assertIn(hashlib.sha256(out.read_bytes()).hexdigest(), sha_text)
            self.assertIn(out.name, sha_text)

    def test_macos_zip_has_sh_entry(self):
        with tempfile.TemporaryDirectory() as td:
            bins = self.fake_binaries(td, ["codex", "codex-code-mode-host"])
            out = Path(td) / "harness-devops-macos-arm64.zip"
            package_zip.build("macos", "0.4.0", bins, out)
            names = zipfile.ZipFile(out).namelist()
            self.assertIn("instalar.sh", names); self.assertIn("actualizar.sh", names)
            self.assertNotIn("instalar.ps1", names)

    def test_missing_piece_fails_loudly(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(FileNotFoundError):
                package_zip.build("macos", "0.4.0", [Path(td) / "nope"], Path(td) / "x.zip")

    def test_manifest_darwin_assets_have_official_checksums(self):
        import json
        manifest = json.loads((package_zip.ROOT / "manifest.json").read_text())
        for comp in manifest["components"]:
            asset = comp["assets"].get("darwin-arm64")
            self.assertIsNotNone(asset, comp["name"])
            self.assertTrue(asset["url"].startswith("https://"), comp["name"])
            self.assertIn("checksums_url", asset, comp["name"])

if __name__ == "__main__":
    unittest.main()
