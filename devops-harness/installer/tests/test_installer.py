#!/usr/bin/env python3
"""Pruebas del instalador Windows ejecutadas con pwsh (Linux) y fixtures.

No descargan componentes reales: el manifiesto de prueba apunta a zips
locales file:// con binarios falsos (script sh). Eso prueba la mecanica
(seleccion, backup, dry-run, idempotencia, hash, rollback de politica,
auth.json intacto), no los binarios Windows reales ni PowerShell 5.1.

Uso: PWSH=~/.local/pwsh-7.7.1/pwsh python3 -m unittest test_installer -v
Sin pwsh en PATH ni PWSH, las pruebas se saltan.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
INSTALLER = HERE.parent / "install.ps1"
REAL_MANIFEST = HERE.parent.parent / "manifest.json"
PWSH = os.environ.get("PWSH") or shutil.which("pwsh")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def snapshot(root: Path) -> dict:
    """Mapa ruta relativa -> sha256 de todo el arbol (vacio si no existe)."""
    out = {}
    if not root.exists():
        return out
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = sha256_bytes(p.read_bytes())
    return out


@unittest.skipUnless(PWSH, "sin pwsh (PWSH o PATH): no se prueba el instalador")
@unittest.skipIf(sys.platform.startswith("win"),
                 "fixtures con binario sh: solo para pwsh en Linux")
class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="harness-installer-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.fixtures = self.tmp / "fixtures"
        self.fixtures.mkdir()
        self.zips = {}
        for name in ("fakea", "fakeb"):
            self.zips[name] = self.make_zip(name)
        self.manifest = self.write_manifest(self.tmp / "manifest.json")

    def make_zip(self, name, version_tag=""):
        zpath = self.fixtures / f"{name}{version_tag}.zip"
        script = f"#!/bin/sh\necho {name} ok\n"
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr(f"{name}.exe", script)
        return zpath

    def component(self, name, version, zpath, default=True, work=False,
                  sha=None):
        comp = {
            "name": name,
            "version": version,
            "description": f"fixture {name}",
            "default": default,
            "smoke": ["--help"],
            "assets": {
                "windows-amd64": {
                    "url": zpath.as_uri(),
                    "binary": f"{name}.exe",
                    "sha256": {version: sha or (
                        sha256_bytes(zpath.read_bytes())
                        if zpath.exists() else "0" * 64)},
                }
            },
        }
        if work:
            comp["work"] = True
        return comp

    def write_manifest(self, path, fakea_version="v1.2.3", fakea_zip=None,
                       fakeb_zip=None, fakea_sha=None):
        comps = [
            self.component("fakea", fakea_version,
                           fakea_zip or self.zips["fakea"], sha=fakea_sha),
            self.component("fakeb", "v2.0.0", fakeb_zip or self.zips["fakeb"]),
            {  # como gentle-ai: sin asset windows-amd64
                "name": "fake-gentle",
                "version": "v5.4.0",
                "description": "sin binario Windows oficial aun",
                "default": True,
                "smoke": ["--help"],
                "assets": {"linux-amd64": {
                    "url": "https://github.com/example/fake/releases/fake.tar.gz",
                    "binary": "fake-gentle",
                    "sha256": {},
                }},
            },
            # De trabajo: marcado default en el manifiesto a proposito;
            # el instalador no debe marcarlo nunca por defecto. Su url no
            # existe: si intentara descargarlo, la prueba fallaria.
            self.component("worktool", "v1.0.0",
                           self.fixtures / "no-existe-worktool.zip",
                           work=True, sha="0" * 64),
        ]
        path.write_text(json.dumps({"components": comps}, indent=2),
                        encoding="utf-8")
        return path

    def new_profile(self, seed=False):
        profile = Path(tempfile.mkdtemp(dir=self.tmp, prefix="profile-"))
        # Centinela: donde vive el auth.json real de Codex.
        codex = profile / ".codex"
        codex.mkdir()
        (codex / "auth.json").write_text('{"centinela": "no tocar"}\n')
        if seed:
            root = profile / ".codex-harness"
            root.mkdir()
            (root / "old-note.txt").write_text("existente antes\n")
            # Trampa: un auth.json dentro de la carpeta del harness
            # tampoco debe copiarse al backup ni tocarse.
            (root / "auth.json").write_text('{"centinela": "tampoco"}\n')
        return profile

    def run_installer(self, profile, manifest=None, *args, stdin=""):
        env = dict(os.environ)
        env["USERPROFILE"] = str(profile)
        env["HOME"] = str(profile)
        # La cache/telemetria de pwsh no es escritura del instalador:
        # fuera del perfil para que el snapshot mida solo al instalador.
        env["XDG_CACHE_HOME"] = str(self.tmp / "pwsh-cache")
        env["POWERSHELL_TELEMETRY_OPTOUT"] = "1"
        env["POWERSHELL_UPDATECHECK"] = "Off"
        cmd = [PWSH, "-NoProfile", "-File", str(INSTALLER),
               "-ManifestPath", str(manifest or self.manifest),
               "-AllowLocalSources", *args]
        return subprocess.run(cmd, capture_output=True, text=True,
                              input=stdin, env=env, timeout=120)

    def assert_sentinel(self, profile):
        auth = profile / ".codex" / "auth.json"
        self.assertEqual(auth.read_text(), '{"centinela": "no tocar"}\n')

    def test_dry_run_no_escribe_y_real_con_backup_e_idempotente(self):
        profile = self.new_profile(seed=True)
        before = snapshot(profile)

        dry = self.run_installer(profile, None, "-DryRun")
        self.assertEqual(dry.returncode, 0, dry.stdout + dry.stderr)
        self.assertIn("Simulacion: no se ha escrito nada", dry.stdout)
        self.assertIn("fakea", dry.stdout)
        self.assertIn("sin binario Windows oficial", dry.stdout)
        self.assertIn("go install", dry.stdout)
        self.assertIn("worktool", dry.stdout)
        self.assertEqual(snapshot(profile), before, "dry-run escribio algo")

        real = self.run_installer(profile)
        self.assertEqual(real.returncode, 0, real.stdout + real.stderr)
        root = profile / ".codex-harness"
        for name, version in (("fakea", "v1.2.3"), ("fakeb", "v2.0.0")):
            current = json.loads(
                (root / "tools" / name / "current.json").read_text())
            self.assertEqual(current["version"], version)
            self.assertTrue(current["hash_verified"])
            self.assertTrue(Path(current["binary"]).is_file())
        self.assertFalse((root / "tools" / "fake-gentle").exists())
        self.assertFalse((root / "tools" / "worktool").exists(),
                         "componente de trabajo instalado por defecto")
        selection = json.loads((root / "selection.json").read_text())
        self.assertEqual(selection, {"fakea": True, "fakeb": True,
                                     "fake-gentle": True, "worktool": False})
        backups = sorted((root / "backups").glob("install-*"))
        self.assertEqual(len(backups), 1, "sin backup fechado")
        self.assertEqual((backups[0] / "old-note.txt").read_text(),
                         "existente antes\n")
        self.assertFalse(any(p.name == "auth.json"
                             for p in backups[0].rglob("*")),
                         "auth.json copiado al backup")
        self.assert_sentinel(profile)
        self.assertEqual((root / "auth.json").read_text(),
                         '{"centinela": "tampoco"}\n')

        after_first = snapshot(profile)
        second = self.run_installer(profile)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertIn("Nada que hacer", second.stdout)
        self.assertEqual(snapshot(profile), after_first,
                         "segunda pasada no idempotente")
        self.assert_sentinel(profile)

    def test_exclude_no_descarga_ni_instala(self):
        profile = self.new_profile()
        # fakeb apunta a un fichero inexistente: si el instalador lo
        # descargara pese a estar excluido, fallaria.
        manifest = self.write_manifest(
            self.tmp / "manifest-exclude.json",
            fakeb_zip=self.fixtures / "no-existe-fakeb.zip")
        # write_manifest calcula el hash del zip; para el inexistente hay
        # que fijarlo a mano.
        data = json.loads(manifest.read_text())
        data["components"][1]["assets"]["windows-amd64"]["sha256"] = {
            "v2.0.0": "0" * 64}
        manifest.write_text(json.dumps(data), encoding="utf-8")

        res = self.run_installer(profile, manifest, "-Exclude", "fakeb")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        root = profile / ".codex-harness"
        self.assertTrue((root / "tools" / "fakea" / "current.json").exists())
        self.assertFalse((root / "tools" / "fakeb").exists())
        selection = json.loads((root / "selection.json").read_text())
        self.assertFalse(selection["fakeb"])
        self.assert_sentinel(profile)

    def test_interactivo_desmarca(self):
        profile = self.new_profile()
        # Cambia el 2 (fakeb) y acepta con Enter.
        res = self.run_installer(profile, None, "-Interactive",
                                 stdin="2\n\n")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        root = profile / ".codex-harness"
        self.assertTrue((root / "tools" / "fakea").exists())
        self.assertFalse((root / "tools" / "fakeb").exists())
        self.assert_sentinel(profile)

    def test_hash_malo_no_activa_nada(self):
        profile = self.new_profile(seed=True)
        manifest = self.write_manifest(self.tmp / "manifest-hash.json",
                                       fakea_sha="f" * 64)
        res = self.run_installer(profile, manifest)
        self.assertNotEqual(res.returncode, 0, res.stdout)
        self.assertIn("hash no cuadra", res.stdout)
        root = profile / ".codex-harness"
        self.assertFalse((root / "tools" / "fakea" / "current.json").exists())
        self.assert_sentinel(profile)

    def test_salto_mayor_exige_yes_y_luego_actualiza_con_backup(self):
        profile = self.new_profile()
        first = self.run_installer(profile)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        root = profile / ".codex-harness"

        zip_v2 = self.make_zip("fakea", "-v2")
        manifest_v2 = self.write_manifest(self.tmp / "manifest-v2.json",
                                          fakea_version="v2.0.0",
                                          fakea_zip=zip_v2)
        before = snapshot(profile)
        refused = self.run_installer(profile, manifest_v2)
        self.assertEqual(refused.returncode, 2, refused.stdout)
        self.assertIn("puede romper", refused.stdout)
        self.assertEqual(snapshot(profile), before,
                         "el aviso de ruptura escribio algo")

        accepted = self.run_installer(profile, manifest_v2, "-Yes")
        self.assertEqual(accepted.returncode, 0,
                         accepted.stdout + accepted.stderr)
        current = json.loads(
            (root / "tools" / "fakea" / "current.json").read_text())
        self.assertEqual(current["version"], "v2.0.0")
        backups = sorted((root / "backups").glob("install-*"))
        self.assertTrue(backups, "actualizacion sin backup")
        saved = json.loads(
            (backups[-1] / "tools" / "fakea" / "current.json").read_text())
        self.assertEqual(saved["version"], "v1.2.3")
        self.assert_sentinel(profile)

    def test_preflight_rechaza_fuente_no_oficial_y_local_sin_permiso(self):
        profile = self.new_profile()
        before = snapshot(profile)
        # file:// sin -AllowLocalSources: run_installer lo anade siempre,
        # asi que esta pasada va a mano sin el interruptor.
        env = dict(os.environ, USERPROFILE=str(profile), HOME=str(profile),
                   XDG_CACHE_HOME=str(self.tmp / "pwsh-cache"),
                   POWERSHELL_TELEMETRY_OPTOUT="1",
                   POWERSHELL_UPDATECHECK="Off")
        res = subprocess.run(
            [PWSH, "-NoProfile", "-File", str(INSTALLER),
             "-ManifestPath", str(self.manifest)],
            capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(res.returncode, 2, res.stdout)
        self.assertIn("fuente local no permitida", res.stdout)

        data = json.loads(self.manifest.read_text())
        data["components"][0]["assets"]["windows-amd64"]["url"] = \
            "https://ejemplo-no-oficial.invalid/fakea.zip"
        bad = self.tmp / "manifest-host.json"
        bad.write_text(json.dumps(data), encoding="utf-8")
        res = self.run_installer(profile, bad)
        self.assertEqual(res.returncode, 2, res.stdout)
        self.assertIn("fuente no oficial", res.stdout)
        self.assertEqual(snapshot(profile), before,
                         "un rechazo de preflight escribio algo")
        self.assert_sentinel(profile)

    def test_manifiesto_real_solo_dry_run(self):
        profile = self.new_profile()
        env = dict(os.environ)
        env["USERPROFILE"] = str(profile)
        env["HOME"] = str(profile)
        # La cache/telemetria de pwsh no es escritura del instalador:
        # fuera del perfil para que el snapshot mida solo al instalador.
        env["XDG_CACHE_HOME"] = str(self.tmp / "pwsh-cache")
        env["POWERSHELL_TELEMETRY_OPTOUT"] = "1"
        env["POWERSHELL_UPDATECHECK"] = "Off"
        cmd = [PWSH, "-NoProfile", "-File", str(INSTALLER),
               "-ManifestPath", str(REAL_MANIFEST),
               "-Exclude", "trivy,gitleaks", "-DryRun"]
        res = subprocess.run(cmd, capture_output=True, text=True,
                             env=env, timeout=120)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        for name in ("engram", "helm", "kubectl", "terraform",
                     "terraform-mcp", "gh", "kubeconform", "actionlint"):
            self.assertIn(f"[x] {name}", res.stdout)
            self.assertIn("instalar", res.stdout)
        self.assertIn("[ ] trivy", res.stdout)
        self.assertIn("[ ] gitleaks", res.stdout)
        self.assertIn("gentle-ai", res.stdout)
        self.assertIn("sin binario Windows oficial", res.stdout)
        self.assertIn("go install", res.stdout)
        self.assertEqual(snapshot(profile),
                         {".codex/auth.json": sha256_bytes(
                             b'{"centinela": "no tocar"}\n')},
                         "dry-run con manifiesto real escribio algo")
        self.assert_sentinel(profile)


if __name__ == "__main__":
    unittest.main()
