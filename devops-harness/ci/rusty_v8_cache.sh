#!/usr/bin/env bash
# Caché de la descarga rusty_v8 de CI (falló por red 4 veces en macOS).
#
# La acción upstream setup-rusty-v8 descarga archive+binding+checksums a
# $RUNNER_TEMP/rusty_v8 y exporta RUSTY_V8_ARCHIVE/RUSTY_V8_SRC_BINDING_PATH.
# Este script permite cachear esa descarga con actions/cache:
#   export-env <dir-cache> <target> <dir-sha256-confiables>
#       Verifica la caché igual que upstream (hash del manifest contra
#       third_party/v8/*.sha256 del repo fijado + sha256sum -c) y solo
#       entonces exporta las variables a $GITHUB_ENV. Si algo no cuadra
#       sale != 0 y el workflow cae a la descarga upstream.
#   stage <dir-descarga> <dir-cache> <target>
#       Copia lo descargado por upstream al dir que guarda actions/cache.
# Sin red y sin modelo: solo verificación de hashes.
set -euo pipefail

profile="ptrcomp_sandbox_release"

nombres() { # $1=target; deja archive/binding/checksums en variables
  if [[ "$1" == *-pc-windows-msvc ]]; then
    archive_name="rusty_v8_${profile}_$1.lib.gz"
  else
    archive_name="librusty_v8_${profile}_$1.a.gz"
  fi
  binding_name="src_binding_${profile}_$1.rs"
  checksums_name="rusty_v8_${profile}_$1.sha256"
}

sha256_de() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | cut -d ' ' -f 1
  else
    shasum -a 256 "$1" | cut -d ' ' -f 1
  fi
}

export_env() {
  local dir="$1" target="$2" trusted_dir="$3"
  nombres "$target"
  local f
  for f in "$archive_name" "$binding_name" "$checksums_name"; do
    if [[ ! -s "$dir/$f" ]]; then
      echo "caché rusty_v8 incompleta: falta $dir/$f" >&2
      return 1
    fi
  done
  # Hash del manifest contra los .sha256 confiables del upstream fijado,
  # igual que setup-rusty-v8: la caché nunca se cree sin verificar.
  local esperado
  esperado="$(grep -h -F "  ${checksums_name}" "$trusted_dir"/*_release_manifests.sha256 | cut -d ' ' -f 1)"
  if [[ -z "$esperado" || "$(printf '%s\n' "$esperado" | wc -l)" -ne 1 ]]; then
    echo "sin hash confiable único para $checksums_name en $trusted_dir" >&2
    return 1
  fi
  local actual
  actual="$(sha256_de "$dir/$checksums_name")"
  if [[ "$actual" != "$esperado" ]]; then
    echo "manifest rusty_v8 no cuadra: esperado $esperado, caché $actual" >&2
    return 1
  fi
  if [[ "$(wc -l < "$dir/$checksums_name")" -ne 2 ]]; then
    echo "manifest rusty_v8 sin exactamente 2 checksums" >&2
    return 1
  fi
  if command -v sha256sum >/dev/null 2>&1; then
    (cd "$dir" && tr -d '\r' < "$checksums_name" | sha256sum --check -)
  else
    (cd "$dir" && tr -d '\r' < "$checksums_name" | shasum -a 256 --check -)
  fi
  local dir_abs
  dir_abs="$(cd "$dir" && pwd)"
  if [[ -n "${GITHUB_ENV:-}" ]]; then
    echo "RUSTY_V8_ARCHIVE=$dir_abs/$archive_name" >> "$GITHUB_ENV"
    echo "RUSTY_V8_SRC_BINDING_PATH=$dir_abs/$binding_name" >> "$GITHUB_ENV"
  else
    echo "RUSTY_V8_ARCHIVE=$dir_abs/$archive_name"
    echo "RUSTY_V8_SRC_BINDING_PATH=$dir_abs/$binding_name"
  fi
  echo "rusty_v8 desde caché verificada ($target), sin descarga"
}

stage() {
  local src="$1" dest="$2" target="$3"
  nombres "$target"
  mkdir -p "$dest"
  local f
  for f in "$archive_name" "$binding_name" "$checksums_name"; do
    cp "$src/$f" "$dest/$f"
  done
  echo "rusty_v8 preparado para caché en $dest ($target)"
}

case "${1:-}" in
  export-env) export_env "$2" "$3" "$4" ;;
  stage) stage "$2" "$3" "$4" ;;
  *) echo "uso: $0 export-env <dir> <target> <trusted-dir> | stage <src> <dest> <target>" >&2; exit 2 ;;
esac
