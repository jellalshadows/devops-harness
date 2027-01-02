#!/usr/bin/env python3
"""Auto-actualizacion e instalacion de la app del harness DevOps.

Politica (ESPECIFICACION.md): detectar release nueva en GitHub, descargar el
zip de la plataforma, copia de seguridad previa, prueba de humo y rollback
si falla. Nunca en mitad de sesion/tarea: `check` solo avisa (seguro en
cualquier momento); `update`/`install-app` se niegan si hay un proceso
`codex` en marcha o un lock de sesion fresco. Salto de version mayor: avisa
y exige decision del usuario (--yes o confirmacion interactiva).

Layout en ~/.codex-harness (DEVOPS_HARNESS_HOME lo cambia, para tests):
  app/<version>/     binarios + payload devops-harness/ de esa version
  app/current.json   {"version": ..., "path": ..., "binary": ...}
  backups/app-<fecha>-<version>/  copia de la app anterior antes de tocar
  selection.json, tools/          componentes (tools.py / install.ps1)

Solo stdlib. En Windows no se asume Python: alli manda el gemelo
PowerShell (installer/actualizar.ps1 + instalar.ps1) con la misma politica
y el mismo layout. En macOS lo invocan installer/*.sh.
"""
import argparse, hashlib, json, os, platform, re, shutil, subprocess, sys
import tempfile, time, urllib.request, zipfile
from pathlib import Path

REPO = os.environ.get("DEVOPS_HARNESS_REPO", "jellalshadows/devops-harness")
API = os.environ.get("DEVOPS_HARNESS_API", "https://api.github.com")
SESSION_LOCK = "session.lock"
LOCK_FRESH_SECONDS = 12 * 3600


def home() -> Path:
    return Path(os.environ.get("DEVOPS_HARNESS_HOME", Path.home() / ".codex-harness"))


def platform_asset() -> str | None:
    forced = os.environ.get("DEVOPS_HARNESS_ASSET")
    if forced:
        return forced
    system, machine = platform.system().lower(), platform.machine().lower()
    if system == "windows" and machine in ("amd64", "x86_64"):
        return "harness-devops-windows-x64.zip"
    if system == "darwin" and machine in ("arm64", "aarch64"):
        return "harness-devops-macos-arm64.zip"
    return None


def parse_version(v: str) -> tuple:
    parts = re.findall(r"\d+", (v or "").lstrip("v").split("-")[0])
    return tuple(int(p) for p in (parts + ["0", "0", "0"])[:3])


def is_major_bump(old: str, new: str) -> bool:
    return parse_version(new)[0] > parse_version(old)[0]


def is_newer(new: str, old: str | None) -> bool:
    return old is None or parse_version(new) > parse_version(old)


def current() -> dict | None:
    p = home() / "app" / "current.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def session_active(processes: list | None = None) -> str | None:
    """Motivo si hay sesion/tarea en marcha; None si se puede actualizar."""
    lock = home() / SESSION_LOCK
    if lock.exists() and time.time() - lock.stat().st_mtime < LOCK_FRESH_SECONDS:
        return f"lock de sesion fresco: {lock}"
    if processes is None:
        processes = _process_names()
    me = os.getpid()
    for pid, name in processes:
        base = Path(name).name.lower()
        if base in ("codex", "codex.exe") and pid != me:
            return f"proceso codex en marcha (pid {pid}): no se actualiza en mitad de sesion"
    return None


def _process_names() -> list:
    out = []
    try:
        if platform.system().lower() == "windows":
            r = subprocess.run(["tasklist", "/fo", "csv", "/nh"],
                               capture_output=True, text=True, timeout=15)
            for line in r.stdout.splitlines():
                cols = [c.strip('"') for c in line.split('","')]
                if len(cols) >= 2 and cols[1].isdigit():
                    out.append((int(cols[1]), cols[0]))
        else:
            r = subprocess.run(["ps", "-axo", "pid=,comm="],
                               capture_output=True, text=True, timeout=15)
            for line in r.stdout.splitlines():
                m = re.match(r"\s*(\d+)\s+(.+)", line)
                if m:
                    out.append((int(m.group(1)), m.group(2).strip()))
    except Exception:
        pass  # sin lista de procesos manda el lock; no se inventa un bloqueo
    return out


def fetch_latest(opener=None) -> dict:
    url = f"{API}/repos/{REPO}/releases/latest"
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "devops-harness-selfupdate"})
    open_fn = opener or urllib.request.urlopen
    with open_fn(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def pick_assets(release: dict, asset_name: str) -> tuple:
    """(asset zip, asset sha256|None) de la release para esta plataforma."""
    assets = {a.get("name"): a for a in release.get("assets", [])}
    return assets.get(asset_name), assets.get(asset_name + ".sha256")


def check(release: dict | None = None) -> dict:
    cur = current()
    installed = cur.get("version") if cur else None
    release = release if release is not None else fetch_latest()
    tag = release.get("tag_name", "")
    asset_name = platform_asset()
    asset, sha_asset = (pick_assets(release, asset_name)
                        if asset_name else (None, None))
    return {
        "installed": installed,
        "latest": tag or None,
        "update_available": bool(tag) and is_newer(tag, installed),
        "major_bump": bool(installed and tag and is_major_bump(installed, tag)),
        "asset": asset_name,
        "asset_found": bool(asset),
        "sha256_asset_found": bool(sha_asset),
        "session_active": session_active(),
        "url": release.get("html_url"),
    }


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest: Path) -> None:
    if url.startswith("file://"):
        shutil.copy2(url[7:], dest)
        return
    req = urllib.request.Request(url, headers={"User-Agent": "devops-harness-selfupdate"})
    with urllib.request.urlopen(req, timeout=300) as resp, dest.open("wb") as f:
        shutil.copyfileobj(resp, f)


def parse_sha256_file(text: str, filename: str) -> str | None:
    for line in text.splitlines():
        m = re.search(r"\b([0-9a-fA-F]{64})\b", line)
        if m and filename in line:
            return m.group(1).lower()
    m = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    return m.group(1).lower() if m and len(text.strip().splitlines()) == 1 else None


def smoke(binary: Path) -> bool:
    try:
        r = subprocess.run([str(binary), "--version"],
                           capture_output=True, text=True, timeout=30)
        return r.returncode == 0
    except Exception:
        return False


def _backup_app(cur: dict | None) -> Path | None:
    if not cur:
        return None
    src = Path(cur.get("path", ""))
    if not src.exists():
        return None
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = home() / "backups" / f"app-{stamp}-{cur.get('version', 'sin-version')}"
    suffix = 2
    while dest.exists():
        dest = home() / "backups" / f"app-{stamp}-{cur.get('version')}-{suffix}"
        suffix += 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)
    return dest


def _write_current(version: str, app_dir: Path, binary: Path) -> None:
    p = home() / "app" / "current.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"version": version, "path": str(app_dir),
                             "binary": str(binary)}, indent=2) + "\n",
                 encoding="utf-8")


def install_zip(zip_path: Path, version: str, expected_sha: str | None = None,
                processes: list | None = None) -> dict:
    """Instala/actualiza la app desde un zip ya descargado.

    Backup previo, humo en staging antes de activar, rollback a la version
    anterior si el humo tras activar falla. No toca selection.json, tools/
    ni auth.json (no vive aqui)."""
    active = session_active(processes)
    if active:
        return {"ok": False, "error": active}
    if expected_sha and sha256(zip_path) != expected_sha:
        return {"ok": False, "error": "hash del zip no cuadra con el .sha256 publicado"}
    cur = current()
    backup = _backup_app(cur)
    version = version.lstrip("v")
    app_dir = home() / "app" / version
    with tempfile.TemporaryDirectory() as td:
        stage = Path(td) / "stage"
        stage.mkdir()
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if Path(name).name == "auth.json" or name.startswith(("/", "..")):
                    return {"ok": False, "error": f"entrada prohibida en el zip: {name}"}
            zf.extractall(stage)
        binary_name = "codex.exe" if platform.system().lower() == "windows" else "codex"
        staged = stage / binary_name
        if not staged.exists():  # zip antiguo sin instalador: binarios sueltos
            found = list(stage.rglob(binary_name))
            if not found:
                return {"ok": False, "error": f"{binary_name} no encontrado en el zip",
                        "backup": str(backup) if backup else None}
            staged = found[0]
        staged.chmod(0o755)
        if not smoke(staged):
            return {"ok": False, "rolled_back": bool(cur),
                    "version": cur.get("version") if cur else None,
                    "error": "prueba de humo fallida en staging; no se activa nada",
                    "backup": str(backup) if backup else None}
        # Activacion: arbol verificado a app/<version> y puntero current.
        app_dir.parent.mkdir(parents=True, exist_ok=True)
        if app_dir.exists():
            shutil.rmtree(app_dir)
        shutil.move(str(stage), str(app_dir))
    binary = app_dir / binary_name
    if not binary.exists():
        binary = next(app_dir.rglob(binary_name))
    binary.chmod(0o755)
    _write_current(version, app_dir, binary)
    if not smoke(binary):
        # Rollback: restaurar puntero y arbol anterior desde el backup.
        if cur and backup and backup.exists():
            prev_dir = Path(cur["path"])
            if prev_dir.exists():
                shutil.rmtree(prev_dir)
            shutil.copytree(backup, prev_dir)
            _write_current(cur["version"], prev_dir, Path(cur["binary"]))
            return {"ok": False, "rolled_back": True, "version": cur["version"],
                    "error": "prueba de humo fallida tras activar; rollback hecho",
                    "backup": str(backup)}
        return {"ok": False, "rolled_back": False,
                "error": "prueba de humo fallida tras activar y sin backup",
                "backup": str(backup) if backup else None}
    return {"ok": True, "version": version, "binary": str(binary),
            "previous": cur.get("version") if cur else None,
            "backup": str(backup) if backup else None}


def install_dir(src: Path, version: str, processes: list | None = None) -> dict:
    """Instala la app desde la carpeta ya extraida del zip (instalar.sh)."""
    active = session_active(processes)
    if active:
        return {"ok": False, "error": active}
    with tempfile.TemporaryDirectory() as td:
        zip_path = Path(td) / "app.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(src.rglob("*")):
                if f.is_file() and f.name != "auth.json":
                    zf.write(f, f.relative_to(src))
        return install_zip(zip_path, version, None, processes)


def update(yes: bool = False, ask=input, release: dict | None = None,
           processes: list | None = None) -> dict:
    info = check(release)
    if not info["update_available"]:
        return {"ok": True, "updated": False, **info}
    if not info["asset_found"]:
        return {"ok": False, "updated": False,
                "error": f"la release {info['latest']} no trae {info['asset']}", **info}
    active = session_active(processes)
    if active:
        return {"ok": False, "updated": False, "error": active, **info}
    if info["major_bump"] and not yes:
        print(f"Aviso: salto mayor {info['installed']} -> {info['latest']}; puede romper.")
        answer = ask("Actualizar de todas formas? [s/N] ").strip().lower()
        if answer not in ("s", "si", "sí", "y", "yes"):
            return {"ok": True, "updated": False, "declined": True, **info}
    release = release if release is not None else fetch_latest()
    asset, sha_asset = pick_assets(release, info["asset"])
    with tempfile.TemporaryDirectory() as td:
        zip_path = Path(td) / info["asset"]
        download(asset["browser_download_url"], zip_path)
        expected = None
        if sha_asset:
            sha_path = Path(td) / (info["asset"] + ".sha256")
            download(sha_asset["browser_download_url"], sha_path)
            expected = parse_sha256_file(sha_path.read_text(encoding="utf-8"),
                                         info["asset"])
            if not expected:
                return {"ok": False, "updated": False,
                        "error": "no se pudo leer el sha256 publicado; no se actualiza"}
        else:
            print("Aviso: la release no publica .sha256; se instala sin verificar hash.")
        result = install_zip(zip_path, info["latest"], expected, processes)
    return {"updated": bool(result.get("ok")), **result, "latest": info["latest"]}


def main() -> int:
    ap = argparse.ArgumentParser(description="Auto-actualizacion del harness DevOps")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="solo avisa; seguro en mitad de sesion")
    p = sub.add_parser("update"); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("install-zip"); p.add_argument("zip"); p.add_argument("version")
    p.add_argument("--sha256", default=None)
    p = sub.add_parser("install-dir"); p.add_argument("dir"); p.add_argument("version")
    sub.add_parser("current")
    args = ap.parse_args()
    if args.cmd == "current":
        print(json.dumps(current(), ensure_ascii=False))
        return 0
    if args.cmd == "check":
        info = check()
        print(json.dumps(info, ensure_ascii=False))
        if info["update_available"]:
            print(f"Hay version nueva: {info['installed']} -> {info['latest']}"
                  + (" (salto mayor: tu decision)" if info["major_bump"] else "")
                  + ". Actualiza entre sesiones con actualizar.ps1/.sh")
        return 0
    if args.cmd == "update":
        result = update(yes=args.yes)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    if args.cmd == "install-dir":
        result = install_dir(Path(args.dir), args.version)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    if args.cmd == "install-zip":
        result = install_zip(Path(args.zip), args.version, args.sha256)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
