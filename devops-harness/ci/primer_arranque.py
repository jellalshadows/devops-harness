#!/usr/bin/env python3
"""Prueba de primer arranque del zip publicado, sin modelo y sin red.

Descomprime el zip tal cual se publica, arranca en estado limpio
(HOME/USERPROFILE temporal) y verifica los defaults de Adrián:

- Luna por defecto (config.toml del payload + routing.py).
- Acceso completo: sandbox_mode = "danger-full-access".
- Flujo de pregunta de instalación presente (tools.py setup pregunta
  qué instalar, todo marcado por defecto; se responde "no instalar
  nada" para no descargar nada en CI).

Falla (exit 1) si un default se rompe o si el zip no lleva el payload
(config/tools/manifest): sin payload los defaults no viajan en el zip.
El binario se ejecuta solo con --version y doctor --json (sin modelo,
sin login). Doctor es orientativo: si no produce salida utilizable se
avisa y no se falla; si produce un modelo/sandbox distinto, se falla.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

MODELO_ESPERADO = "gpt-6-luna"
SANDBOX_ESPERADO = "danger-full-access"
PAYLOAD = [
    "devops-harness/config.toml",
    "devops-harness/tools.py",
    "devops-harness/manifest.json",
    "devops-harness/routing.py",
    "devops-harness/INSTRUCCIONES.md",
    "devops-harness/installer/install.ps1",
    "devops-harness/ci/primer_arranque.py",
]

fallos = []


def ok(msg):
    print(f"OK   {msg}")


def fail(msg):
    fallos.append(msg)
    print(f"FAIL {msg}")


def descomprimir(zip_path: Path, dest: Path) -> list:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        nombres = zf.namelist()
        for nombre in nombres:
            destino = (dest / nombre).resolve()
            if not str(destino).startswith(str(dest.resolve())):
                raise ValueError(f"ruta fuera del destino en el zip: {nombre}")
        zf.extractall(dest)
    return nombres


def entorno_limpio(home: Path) -> dict:
    env = dict(os.environ)
    for clave in list(env):
        if clave in ("OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_API_KEY"):
            del env[clave]
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["APPDATA"] = str(home / "AppData" / "Roaming")
    env["LOCALAPPDATA"] = str(home / "AppData" / "Local")
    env["CODEX_HOME"] = str(home / ".codex")
    env["DEVOPS_HARNESS_HOME"] = str(home / ".codex-harness")
    env["NO_COLOR"] = "1"
    # PATH mínimo: que el setup no "detecte" herramientas del runner y
    # la pregunta de instalación salga siempre igual en CI.
    if os.name == "nt":
        env["PATH"] = r"C:\Windows\System32;C:\Windows"
    else:
        env["PATH"] = "/usr/bin:/bin"
    return env


def verificar_config(payload: Path, home: Path) -> None:
    origen = payload / "config.toml"
    destino = home / ".codex" / "config.toml"
    destino.parent.mkdir(parents=True, exist_ok=True)
    if not destino.exists():  # primer arranque documentado en config.toml
        shutil.copy2(origen, destino)
    datos = tomllib.loads(destino.read_text(encoding="utf-8"))
    if datos.get("model") == MODELO_ESPERADO:
        ok(f"modelo por defecto Luna ({MODELO_ESPERADO})")
    else:
        fail(f"modelo por defecto {datos.get('model')!r}, esperado {MODELO_ESPERADO!r}")
    if datos.get("sandbox_mode") == SANDBOX_ESPERADO:
        ok(f"acceso completo ({SANDBOX_ESPERADO})")
    else:
        fail(f"sandbox_mode {datos.get('sandbox_mode')!r}, esperado {SANDBOX_ESPERADO!r}")
    if datos.get("approval_policy") == "on-request":
        ok("aprobación solo ante irreversible (on-request)")
    else:
        fail(f"approval_policy {datos.get('approval_policy')!r}, esperado 'on-request'")


def verificar_routing(payload: Path) -> None:
    spec = importlib.util.spec_from_file_location("routing_harness", payload / "routing.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    decision = modulo.decide()
    if decision.model == "luna":
        ok("routing por defecto Luna")
    else:
        fail(f"routing por defecto {decision.model!r}, esperado 'luna'")


def verificar_pregunta_instalacion(payload: Path, home: Path, env: dict) -> None:
    manifest = json.loads((payload / "manifest.json").read_text(encoding="utf-8"))
    componentes = manifest["components"]
    # Responder todos los números = no instalar nada (sin red en CI).
    respuesta = ",".join(str(i) for i in range(1, len(componentes) + 1)) + "\n"
    proc = subprocess.run(
        [sys.executable, str(payload / "tools.py"), "setup"],
        input=respuesta, capture_output=True, text=True, timeout=120, env=env,
    )
    salida = proc.stdout + proc.stderr
    if "Faltan por instalar" in salida and "Numeros a NO instalar" in salida:
        ok("pregunta de instalación presente en primer arranque")
    else:
        fail(f"sin pregunta de instalación; salida: {salida[:400]!r}")
        return
    # Lo ya instalado en el sistema se adopta sin preguntar (p. ej. gh):
    # la pregunta lista solo lo que falta, todo marcado por defecto.
    adoptados = []
    for trozo in re.findall(r"\{[^{}]*\}", salida):  # el prompt no lleva \n
        try:
            res = json.loads(trozo)
        except ValueError:
            continue
        if res.get("source") == "system":
            adoptados.append(res["name"])
    marcados = [c["name"] for c in componentes if f"[x] {c['name']}" in salida]
    esperados = [c["name"] for c in componentes
                 if c.get("default", True) and c["name"] not in adoptados]
    if marcados == esperados:
        extra = f", adoptados del sistema: {adoptados}" if adoptados else ""
        ok(f"todo marcado por defecto ({len(marcados)} en la pregunta{extra})")
    else:
        fail(f"marcados por defecto {marcados}, esperados {esperados}")
    seleccion = home / ".codex-harness" / "selection.json"
    if seleccion.exists():
        datos = json.loads(seleccion.read_text(encoding="utf-8"))
        if all(datos.get(c["name"]) == bool(c.get("default", True)) for c in componentes):
            ok("selection.json guardada con los defaults")
        else:
            fail(f"selection.json no respeta defaults: {datos}")
    else:
        fail("setup no guardó selection.json")
    instalados = []
    for current in (home / ".codex-harness" / "tools").glob("*/current.json"):
        datos = json.loads(current.read_text(encoding="utf-8"))
        if datos.get("source") != "system":  # adoptar del sistema sí vale
            instalados.append(str(current))
    if instalados:
        fail(f"se instaló algo pese a responder no instalar nada: {instalados}")
    if proc.returncode != 0:
        fail(f"tools.py setup salió con {proc.returncode}: {salida[:400]!r}")


def verificar_binario(binario: Path, env: dict, doctor_timeout: int) -> None:
    if os.name != "nt":
        # zipfile.extractall no restaura el bit de ejecución del zip.
        binario.chmod(0o755)
    try:
        proc = subprocess.run([str(binario), "--version"], capture_output=True,
                              text=True, timeout=60, env=env)
    except OSError as exc:
        fail(f"binario no ejecutable: {exc}")
        return
    if proc.returncode == 0 and proc.stdout.strip():
        ok(f"binario arranca: {proc.stdout.strip().splitlines()[0]}")
    else:
        fail(f"--version salió con {proc.returncode}: {proc.stderr[:200]!r}")
        return
    if doctor_timeout <= 0:
        return
    try:
        proc = subprocess.run([str(binario), "doctor", "--json", "--no-color"],
                              capture_output=True, text=True,
                              timeout=doctor_timeout, env=env)
        salida = proc.stdout + proc.stderr
    except (subprocess.TimeoutExpired, OSError):
        print("WARN doctor no respondió; no se falla por eso")
        return
    if f"model: {MODELO_ESPERADO}" in salida:
        ok("doctor confirma modelo Luna")
    elif "model:" in salida:
        linea = next(l.strip() for l in salida.splitlines() if "model:" in l)
        fail(f"doctor ve otro modelo: {linea!r}")
    else:
        print("WARN doctor sin línea de modelo; no se falla por eso")
    if f"filesystem sandbox: {SANDBOX_ESPERADO}" in salida:
        ok("doctor confirma acceso completo")
    elif "filesystem sandbox:" in salida:
        linea = next(l.strip() for l in salida.splitlines()
                     if "filesystem sandbox:" in l)
        fail(f"doctor ve otro sandbox: {linea!r}")
    else:
        print("WARN doctor sin línea de sandbox; no se falla por eso")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--zip", required=True, help="zip tal cual se publica")
    ap.add_argument("--work", help="directorio de trabajo (defecto: temporal)")
    ap.add_argument("--doctor-timeout", type=int, default=45)
    ap.add_argument("--skip-binary", action="store_true",
                    help="solo para tests unitarios con binarios ficticios")
    args = ap.parse_args()

    zip_path = Path(args.zip).resolve()
    if not zip_path.exists():
        print(f"FAIL no existe el zip: {zip_path}")
        return 1
    work = Path(args.work).resolve() if args.work else Path(
        tempfile.mkdtemp(prefix="primer-arranque-"))
    install, home = work / "install", work / "home"
    home.mkdir(parents=True, exist_ok=True)
    print(f"zip={zip_path} work={work}")

    nombres = descomprimir(zip_path, install)
    sufijo = ".exe" if os.name == "nt" else ""
    for binario in (f"codex{sufijo}", f"codex-code-mode-host{sufijo}"):
        ruta = install / binario
        if ruta.exists() and ruta.stat().st_size > 0:
            ok(f"zip trae {binario}")
        else:
            fail(f"zip sin {binario}")
    faltan = [p for p in PAYLOAD if p not in nombres]
    if faltan:
        fail(f"zip sin payload, los defaults no viajan: {faltan}")
        print(f"\n{len(fallos)} fallo(s)")
        return 1
    ok("zip trae payload devops-harness (config, setup, manifest)")

    payload = install / "devops-harness"
    env = entorno_limpio(home)
    verificar_config(payload, home)
    verificar_routing(payload)
    verificar_pregunta_instalacion(payload, home, env)
    if not args.skip_binary:
        verificar_binario(install / f"codex{sufijo}", env, args.doctor_timeout)

    if fallos:
        print(f"\n{len(fallos)} fallo(s) de primer arranque")
        return 1
    print("\nPrimer arranque OK: Luna, acceso completo, pregunta de instalación")
    return 0


if __name__ == "__main__":
    sys.exit(main())
