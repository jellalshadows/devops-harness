#!/usr/bin/env python3
"""Empaqueta el zip de release: binarios + instalador + payload.

Un solo punto de entrada por plataforma dentro del zip:
  Windows: instalar.ps1  (+ actualizar.ps1)
  macOS:   instalar.sh   (+ actualizar.sh)
mas VERSION, los binarios y devops-harness/ (manifiesto, gestor, config,
instrucciones, skills). Genera tambien <zip>.sha256 para que la
auto-actualizacion verifique la descarga. Lo llama el workflow de release;
probado en local sin modelo (tests/test_package_zip.py). Solo stdlib.
"""
import argparse, hashlib, sys, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent  # devops-harness/

# Payload que viaja en el zip (relativo a devops-harness/). Sin tests ni
# __pycache__: el zip es para instalar, no para desarrollar.
PAYLOAD = [
    "manifest.json", "tools.py", "selfupdate.py", "config.toml",
    "routing.py", "errors.py", "tasks.py", "prs.py",
    "ci/primer_arranque.py",
    "INSTRUCCIONES.md", "docs-actualizacion.md", "docs-windows.md",
    "installer/install.ps1", "installer/instalar.ps1",
    "installer/actualizar.ps1", "installer/instalar.sh",
    "installer/actualizar.sh",
    "skills/engram-memory/SKILL.md", "skills/terraform-docs/SKILL.md",
]
ENTRY = {"windows": ["instalar.ps1", "actualizar.ps1"],
         "macos": ["instalar.sh", "actualizar.sh"]}


def build(platform_name: str, version: str, binaries: list, out: Path) -> dict:
    if platform_name not in ENTRY:
        raise ValueError(f"plataforma desconocida: {platform_name}")
    missing = [b for b in binaries if not Path(b).exists()]
    missing += [p for p in PAYLOAD if not (ROOT / p).exists()]
    if missing:
        raise FileNotFoundError(f"faltan piezas para el zip: {missing}")
    version = version.lstrip("v")
    names = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for b in binaries:
            zf.write(b, Path(b).name)
            names.append(Path(b).name)
        for entry in ENTRY[platform_name]:
            src = ROOT / "installer" / entry
            info = zipfile.ZipInfo(entry)
            info.external_attr = 0o755 << 16
            zf.writestr(info, src.read_bytes())
            names.append(entry)
        zf.writestr("VERSION", version + "\n")
        names.append("VERSION")
        for rel in PAYLOAD:
            zf.write(ROOT / rel, f"devops-harness/{rel}")
            names.append(f"devops-harness/{rel}")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    sha_path = Path(str(out) + ".sha256")
    sha_path.write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    return {"zip": str(out), "sha256_file": str(sha_path), "sha256": digest,
            "version": version, "files": names}


def main() -> int:
    ap = argparse.ArgumentParser(description="Zip de release con instalador dentro")
    ap.add_argument("--platform", required=True, choices=sorted(ENTRY))
    ap.add_argument("--version", required=True, help="tag o version, p. ej. v0.4.0")
    ap.add_argument("--out", required=True)
    ap.add_argument("binaries", nargs="+")
    args = ap.parse_args()
    result = build(args.platform, args.version,
                   [Path(b) for b in args.binaries], Path(args.out))
    print(f"{result['zip']} ({len(result['files'])} ficheros) sha256={result['sha256']}")
    print(result["sha256_file"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
