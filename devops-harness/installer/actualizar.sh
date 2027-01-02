#!/bin/sh
# Auto-actualizacion del harness DevOps en macOS (selfupdate.py).
# --check solo avisa (seguro en mitad de sesion); sin argumentos actualiza
# entre sesiones: descarga el zip de la release, verifica sha256, backup,
# humo y rollback si falla. Salto mayor: pide tu decision (--yes la da).
# Uso: ./actualizar.sh [--check|--yes]
set -eu
SRC=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
command -v python3 >/dev/null 2>&1 || {
  echo "Error: falta python3 (xcode-select --install)." >&2; exit 2
}
case "${1:-}" in
  --check) exec python3 "$SRC/devops-harness/selfupdate.py" check ;;
  --yes)   python3 "$SRC/devops-harness/selfupdate.py" update --yes ;;
  "")      python3 "$SRC/devops-harness/selfupdate.py" update ;;
  *) echo "Uso: $0 [--check|--yes]" >&2; exit 2 ;;
esac
# Tras actualizar la app, repasa componentes respetando selection.json.
APP=$(python3 "$SRC/devops-harness/selfupdate.py" current |
      python3 -c 'import json,sys; print((json.load(sys.stdin) or {}).get("path",""))')
if [ -n "$APP" ] && [ -f "$APP/devops-harness/tools.py" ]; then
  python3 "$APP/devops-harness/tools.py" setup --yes
fi
