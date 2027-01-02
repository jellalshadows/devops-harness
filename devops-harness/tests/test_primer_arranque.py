#!/usr/bin/env python3
"""Tests de ci/primer_arranque.py y ci/rusty_v8_cache.sh, sin modelo ni red."""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # devops-harness/
SCRIPT = ROOT / "ci" / "primer_arranque.py"
CACHE_SH = ROOT / "ci" / "rusty_v8_cache.sh"


def hacer_zip(destino: Path, config: str = None, con_payload: bool = True) -> Path:
    sufijo = ".exe" if os.name == "nt" else ""
    with zipfile.ZipFile(destino, "w") as zf:
        zf.writestr(f"codex{sufijo}", b"binario-ficticio")
        zf.writestr(f"codex-code-mode-host{sufijo}", b"binario-ficticio")
        if not con_payload:
            return destino
        for rel in ("tools.py", "manifest.json", "routing.py",
                    "INSTRUCCIONES.md", "installer/install.ps1",
                    "ci/primer_arranque.py"):
            zf.write(ROOT / rel, f"devops-harness/{rel}")
        texto = config if config is not None else (
            ROOT / "config.toml").read_text(encoding="utf-8")
        zf.writestr("devops-harness/config.toml", texto)
    return destino


class PrimerArranqueTest(unittest.TestCase):
    def correr(self, zip_path: Path):
        with tempfile.TemporaryDirectory() as td:
            return subprocess.run(
                [sys.executable, str(SCRIPT), "--zip", str(zip_path),
                 "--work", td, "--skip-binary"],
                capture_output=True, text=True, timeout=120)

    def test_zip_bueno_pasa(self):
        with tempfile.TemporaryDirectory() as td:
            r = self.correr(hacer_zip(Path(td) / "h.zip"))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("Primer arranque OK", r.stdout)

    def test_modelo_astra_falla(self):
        config = (ROOT / "config.toml").read_text(encoding="utf-8").replace(
            "gpt-6-luna", "gpt-6.3-astra")
        with tempfile.TemporaryDirectory() as td:
            r = self.correr(hacer_zip(Path(td) / "h.zip", config=config))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("FAIL modelo", r.stdout)

    def test_sandbox_restringido_falla(self):
        config = (ROOT / "config.toml").read_text(encoding="utf-8").replace(
            "danger-full-access", "workspace-write")
        with tempfile.TemporaryDirectory() as td:
            r = self.correr(hacer_zip(Path(td) / "h.zip", config=config))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("FAIL sandbox_mode", r.stdout)

    def test_zip_sin_payload_falla(self):
        with tempfile.TemporaryDirectory() as td:
            r = self.correr(hacer_zip(Path(td) / "h.zip", con_payload=False))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("sin payload", r.stdout)


@unittest.skipUnless(shutil.which("bash"), "sin bash")
class RustyV8CacheTest(unittest.TestCase):
    TARGET = "aarch64-apple-darwin"
    PROFILE = "ptrcomp_sandbox_release"

    def fixture(self, td: Path):
        cache, trusted = td / "cache", td / "trusted"
        cache.mkdir(); trusted.mkdir()
        archive = f"librusty_v8_{self.PROFILE}_{self.TARGET}.a.gz"
        binding = f"src_binding_{self.PROFILE}_{self.TARGET}.rs"
        checksums = f"rusty_v8_{self.PROFILE}_{self.TARGET}.sha256"
        (cache / archive).write_bytes(b"archive")
        (cache / binding).write_bytes(b"binding")
        lineas = []
        for nombre in (archive, binding):
            digest = hashlib.sha256((cache / nombre).read_bytes()).hexdigest()
            lineas.append(f"{digest}  {nombre}")
        (cache / checksums).write_text("\n".join(lineas) + "\n")
        digest = hashlib.sha256((cache / checksums).read_bytes()).hexdigest()
        (trusted / "rusty_v8_0_0_0_release_manifests.sha256").write_text(
            f"{digest}  {checksums}\n")
        return cache, trusted

    def test_cache_verificada_exporta(self):
        with tempfile.TemporaryDirectory() as td:
            cache, trusted = self.fixture(Path(td))
            env_file = Path(td) / "github_env"
            r = subprocess.run(
                ["bash", str(CACHE_SH), "export-env", str(cache),
                 self.TARGET, str(trusted)],
                capture_output=True, text=True,
                env={**os.environ, "GITHUB_ENV": str(env_file)})
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("RUSTY_V8_ARCHIVE=", env_file.read_text())

    def test_cache_corrupta_no_exporta(self):
        with tempfile.TemporaryDirectory() as td:
            cache, trusted = self.fixture(Path(td))
            archive = next(cache.glob("*.a.gz"))
            archive.write_bytes(b"corrupto")
            r = subprocess.run(
                ["bash", str(CACHE_SH), "export-env", str(cache),
                 self.TARGET, str(trusted)],
                capture_output=True, text=True)
            self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
