#!/usr/bin/env python3
"""Gestor de herramientas del harness DevOps.

Instala binarios oficiales en carpeta propia, verifica hash, actualiza con
backup previo, prueba de humo y rollback automatico si algo falla.
Sin admin, sin tocar el PATH global. Solo stdlib.
"""
import argparse, hashlib, json, os, platform, re, shutil, subprocess, sys, tarfile, tempfile, urllib.request, zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "manifest.json"

def home() -> Path:
    return Path(os.environ.get("DEVOPS_HARNESS_HOME", Path.home() / ".codex-harness"))

def load_manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))

def selection_path() -> Path:
    return home() / "selection.json"

def load_selection(manifest: dict) -> dict:
    defaults = {c["name"]: bool(c.get("default", True)) for c in manifest["components"]}
    p = selection_path()
    if p.exists():
        defaults.update(json.loads(p.read_text(encoding="utf-8")))
    return defaults

def save_selection(sel: dict) -> None:
    selection_path().parent.mkdir(parents=True, exist_ok=True)
    selection_path().write_text(json.dumps(sel, indent=2) + "\n", encoding="utf-8")

def platform_key() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = "amd64" if machine in ("x86_64", "amd64") else machine
    return f"{system}-{arch}"

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def is_major_bump(old: str, new: str) -> bool:
    def major(v):
        v = v.lstrip("v").split("-")[0].split(".")
        return int(v[0]) if v and v[0].isdigit() else 0
    return major(new) > major(old)

def extract(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffixes[-2:] == [".tar", ".gz"] or archive.name.endswith(".tgz"):
        with tarfile.open(archive) as tf:
            tf.extractall(dest, filter="data")
    elif archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zf:
            zf.extractall(dest)
    else:  # binario suelto
        target = dest / archive.name
        shutil.copy2(archive, target)

def find_binary(dest: Path, binary: str) -> Path | None:
    for p in dest.rglob(binary):
        if p.is_file():
            return p
    return None

def smoke(binary_path: Path, args: list) -> bool:
    try:
        r = subprocess.run([str(binary_path), *args], capture_output=True, text=True, timeout=30)
        return r.returncode == 0
    except Exception:
        return False

def fetch_expected_sha(asset: dict, version: str, filename: str) -> str | None:
    """Hash del fichero de checksums oficial del asset (checksums_url),
    cuando el manifiesto no fija sha256 para esa version/plataforma."""
    template = asset.get("checksums_url")
    if not template:
        return None
    url = template.replace("{version}", version).replace("{version_nov}", version.lstrip("v"))
    try:
        if url.startswith("file://"):
            text = Path(url[7:]).read_text(encoding="utf-8")
        else:
            req = urllib.request.Request(url, headers={"User-Agent": "devops-harness"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                text = resp.read().decode("utf-8")
    except Exception:
        return None
    for line in text.splitlines():
        m = re.search(r"\b([0-9a-fA-F]{64})\b", line)
        if m and filename in line:
            return m.group(1).lower()
    lines = [l for l in text.strip().splitlines() if l.strip()]
    if len(lines) == 1:
        m = re.search(r"\b([0-9a-fA-F]{64})\b", lines[0])
        if m:
            return m.group(1).lower()
    return None


def install_component(comp: dict, version: str | None = None, url: str | None = None,
                      expected_sha: str | None = None, yes: bool = False) -> dict:
    """Instala o actualiza un componente. Devuelve resultado con evidencia."""
    key = platform_key()
    asset = comp["assets"].get(key)
    if not asset:
        return {"name": comp["name"], "ok": False, "error": f"sin asset para {key}"}
    version = version or comp["version"]
    url = url or asset["url"].replace("{version}", version).replace("{version_nov}", version.lstrip("v"))
    expected_sha = expected_sha if expected_sha is not None else asset.get("sha256", {}).get(version)
    binary = asset["binary"]
    dest = home() / "tools" / comp["name"] / version
    current_link = home() / "tools" / comp["name"] / "current.json"
    previous = None
    if current_link.exists():
        previous = json.loads(current_link.read_text(encoding="utf-8"))

    if previous and is_major_bump(previous["version"], version) and not yes:
        return {"name": comp["name"], "ok": False, "breaking": True,
                "error": f"salto mayor {previous['version']} -> {version}: puede romper, requiere --yes"}

    backup = None
    if previous:
        backup = home() / "backups" / comp["name"] / previous["version"]
        if not backup.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(home() / "tools" / comp["name"] / previous["version"], backup)
        # backup de memoria/config si existe
        for extra in ("engram.db", "selection.json"):
            src = home() / extra
            if src.exists():
                shutil.copy2(src, home() / "backups" / f"{extra}.bak")

    with tempfile.TemporaryDirectory() as td:
        archive = Path(td) / Path(url.split("?")[0]).name
        try:
            if url.startswith("file://"):
                shutil.copy2(url[7:], archive)
            else:
                urllib.request.urlretrieve(url, archive)
        except Exception as e:
            return {"name": comp["name"], "ok": False,
                    "error": f"descarga fallida de {url}: {e}"}
        if not expected_sha:
            expected_sha = fetch_expected_sha(asset, version, archive.name)
            if not expected_sha and asset.get("checksums_url"):
                return {"name": comp["name"], "ok": False,
                        "error": "no se pudo verificar contra el checksums oficial; no se instala"}
        digest = sha256(archive)
        if expected_sha and digest != expected_sha:
            return {"name": comp["name"], "ok": False,
                    "error": f"hash no cuadra: {digest} != {expected_sha}"}
        if dest.exists():
            shutil.rmtree(dest)
        extract(archive, dest)

    bin_path = find_binary(dest, binary)
    if not bin_path:
        return rollback(comp, previous, backup, f"binario {binary} no encontrado en el paquete")
    bin_path.chmod(0o755)
    if not smoke(bin_path, comp.get("smoke", ["--version"])):
        return rollback(comp, previous, backup, "prueba de humo fallida")

    current_link.parent.mkdir(parents=True, exist_ok=True)
    current_link.write_text(json.dumps(
        {"version": version, "binary": str(bin_path), "sha256": digest}, indent=2) + "\n",
        encoding="utf-8")
    return {"name": comp["name"], "ok": True, "version": version,
            "binary": str(bin_path), "sha256": digest,
            "hash_verified": bool(expected_sha), "backup": str(backup) if backup else None}

def rollback(comp: dict, previous: dict | None, backup: Path | None, reason: str) -> dict:
    if previous and backup and backup.exists():
        dest = home() / "tools" / comp["name"] / previous["version"]
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(backup, dest)
        link = home() / "tools" / comp["name"] / "current.json"
        link.write_text(json.dumps(previous, indent=2) + "\n", encoding="utf-8")
        return {"name": comp["name"], "ok": False, "rolled_back": True,
                "version": previous["version"], "error": reason}
    return {"name": comp["name"], "ok": False, "rolled_back": False, "error": reason}

def detect_system(comp: dict) -> str | None:
    """Binario ya instalado en el sistema (PATH), si existe. Se reutiliza
    tal cual: no se reinstala ni se toca su config/memoria."""
    names = {comp["name"]}
    for asset in comp.get("assets", {}).values():
        b = asset.get("binary", "")
        names.add(b[:-4] if b.endswith(".exe") else b)
    for n in sorted(names):
        found = shutil.which(n)
        if found and Path(found).resolve() != Path(sys.argv[0]).resolve():
            # No contar como "del sistema" lo instalado por el harness.
            try:
                Path(found).resolve().relative_to(home().resolve())
                continue
            except ValueError:
                return found
    return None

def adopt_system(comp: dict, binary: str) -> dict:
    """Registra el binario del sistema como el del harness, sin copiarlo."""
    link = home() / "tools" / comp["name"] / "current.json"
    link.parent.mkdir(parents=True, exist_ok=True)
    data = {"version": "system", "binary": binary, "source": "system"}
    link.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return {"name": comp["name"], "ok": True, "source": "system", "binary": binary}

def setup(manifest: dict, sel: dict, ask=input, yes: bool = False) -> list:
    """Primer arranque: detecta lo ya instalado y lo reutiliza; de lo que
    falta pregunta qué instalar (por defecto todo, nada de trabajo)."""
    results, missing = [], []
    for comp in manifest["components"]:
        if not sel.get(comp["name"], False):
            continue
        link = home() / "tools" / comp["name"] / "current.json"
        if link.exists():
            results.append({"name": comp["name"], "ok": True, "source": "harness"})
            continue
        found = detect_system(comp)
        if found:
            results.append(adopt_system(comp, found))
        else:
            missing.append(comp)
    if missing and not yes:
        print("Faltan por instalar (Enter = todo):")
        for i, c in enumerate(missing, 1):
            print(f"  {i}. [x] {c['name']} {c['version']} - {c.get('description','')}")
        answer = ask("Numeros a NO instalar, separados por comas: ").strip()
        skip = {int(x) for x in answer.replace(",", " ").split() if x.isdigit()}
        missing = [c for i, c in enumerate(missing, 1) if i not in skip]
    for comp in missing:
        results.append(install_component(comp, yes=yes))
    save_selection(sel)
    return results

def doctor(manifest: dict, sel: dict) -> list:
    rows = []
    for comp in manifest["components"]:
        link = home() / "tools" / comp["name"] / "current.json"
        cur = json.loads(link.read_text(encoding="utf-8")) if link.exists() else {}
        installed = cur.get("version")
        system = detect_system(comp) if not installed else None
        rows.append({"name": comp["name"], "selected": sel.get(comp["name"], False),
                     "pinned": comp["version"], "installed": installed,
                     "source": cur.get("source", "harness" if installed else None),
                     "system": system,
                     "ok": installed in (comp["version"], "system") or bool(system)})
    return rows

def main() -> int:
    ap = argparse.ArgumentParser(description="Gestor de herramientas DevOps")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("doctor")
    p = sub.add_parser("setup"); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("install"); p.add_argument("names", nargs="*"); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("select"); p.add_argument("name"); p.add_argument("state", choices=["on", "off"])
    args = ap.parse_args()
    manifest = load_manifest()
    sel = load_selection(manifest)
    if args.cmd == "list":
        for c in manifest["components"]:
            print(f"{'[x]' if sel[c['name']] else '[ ]'} {c['name']} {c['version']} - {c.get('description','')}")
        return 0
    if args.cmd == "doctor":
        bad = 0
        for r in doctor(manifest, sel):
            mark = "OK " if r["ok"] else ("-- " if not r["selected"] else "FALTA")
            extra = f" sistema={r['system']}" if r.get("system") else ""
            print(f"{mark} {r['name']}: instalado={r['installed']} fijado={r['pinned']}{extra}")
            bad += 0 if (r["ok"] or not r["selected"]) else 1
        return 1 if bad else 0
    if args.cmd == "setup":
        rc = 0
        for res in setup(manifest, sel, yes=args.yes):
            print(json.dumps(res, ensure_ascii=False))
            rc = rc or (0 if res["ok"] else 1)
        return rc
    if args.cmd == "select":
        sel[args.name] = args.state == "on"
        save_selection(sel)
        print(f"{args.name}: {'on' if sel[args.name] else 'off'}")
        return 0
    if args.cmd == "install":
        names = args.names or [c["name"] for c in manifest["components"] if sel[c["name"]]]
        rc = 0
        for comp in manifest["components"]:
            if comp["name"] in names:
                res = install_component(comp, yes=args.yes)
                print(json.dumps(res, ensure_ascii=False))
                rc = rc or (0 if res["ok"] else 1)
        return rc
    return 0

if __name__ == "__main__":
    sys.exit(main())
