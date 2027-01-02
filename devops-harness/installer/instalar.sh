#!/bin/sh
# Punto de entrada unico del zip macOS arm64: instala todo el harness.
# App en ~/.codex-harness/app/<version> (backup, humo, rollback, nunca con
# sesion codex en marcha) y componentes con tools.py setup: detecta
# Engram/Gentle-AI ya instalados y los reutiliza sin pisar, pregunta que
# instalar de lo que falta (por defecto todo). Sin admin ni PATH global.
# Uso: ./instalar.sh [--yes]
set -eu
SRC=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
YES=""
[ "${1:-}" = "--yes" ] && YES="--yes"
if [ ! -f "$SRC/VERSION" ]; then
  echo "Error: falta VERSION junto a instalar.sh (zip incompleto)." >&2; exit 2
fi
VERSION=$(tr -d ' \n' < "$SRC/VERSION")
command -v python3 >/dev/null 2>&1 || {
  echo "Error: falta python3 (instala las Command Line Tools: xcode-select --install)." >&2
  exit 2
}
python3 "$SRC/devops-harness/selfupdate.py" install-dir "$SRC" "$VERSION"
APP="$HOME/.codex-harness/app/${VERSION#v}"
[ -n "${DEVOPS_HARNESS_HOME:-}" ] && APP="$DEVOPS_HARNESS_HOME/app/${VERSION#v}"
# Config por defecto solo si no existe (nunca pisa la tuya ni auth.json).
if [ -f "$APP/devops-harness/config.toml" ] && [ ! -f "$HOME/.codex/config.toml" ]; then
  mkdir -p "$HOME/.codex"
  cp "$APP/devops-harness/config.toml" "$HOME/.codex/config.toml"
  echo "Config inicial creada: $HOME/.codex/config.toml (Luna por defecto, acceso completo)"
fi
# Componentes: reutiliza lo del sistema, pregunta lo que falta.
python3 "$APP/devops-harness/tools.py" setup $YES
echo "Listo. Binario: $APP/codex"
echo "Actualizaciones: $APP/actualizar.sh (entre sesiones; avisa si hay salto mayor)."
