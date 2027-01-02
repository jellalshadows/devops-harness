# Instalación y auto-actualización

## El zip trae el instalador dentro

Cada release publica `harness-devops-windows-x64.zip` y
`harness-devops-macos-arm64.zip`, cada uno con su `.sha256`. Dentro, un solo
punto de entrada por plataforma, sin piezas sueltas:

- Windows: descomprimir y `powershell -ExecutionPolicy Bypass -File instalar.ps1`
- macOS arm64: descomprimir y `./instalar.sh` (necesita `python3` de las
  Command Line Tools)

El zip lleva los binarios, `VERSION`, el entrada de su plataforma
(`instalar` + `actualizar`) y el payload `devops-harness/` (manifiesto,
gestor, config, instrucciones, skills). Lo empaqueta
`devops-harness/package_zip.py` desde el workflow de release.

## Qué instala

1. La app en `~/.codex-harness/app/<version>` con puntero
   `app/current.json`: backup previo de la versión anterior en
   `backups/app-<fecha>-<version>`, prueba de humo (`codex --version`) en
   staging antes de activar y rollback si el humo tras activar falla.
2. `~/.codex/config.toml` solo si no existe (Luna por defecto, acceso
   completo). Nunca pisa tu config ni toca `auth.json`.
3. Los componentes del manifiesto preguntando qué instalar (por defecto
   todo, nada del trabajo): lo ya instalado en el sistema —Engram,
   Gentle-AI…— se detecta y se reutiliza sin reinstalar ni pisar su
   config/memoria; la selección queda en `selection.json`. En Windows lo
   hace `installer/install.ps1` (sin asumir Python); en macOS,
   `tools.py setup`. Los assets `darwin-arm64` se verifican contra el
   fichero de checksums oficial de cada herramienta (`checksums_url` en el
   manifiesto; Helm además con hash fijado); si no se puede verificar, ese
   componente no se instala y se dice.

Sin admin y sin tocar el PATH global: el binario se invoca por su ruta
(`app/current.json` la guarda).

## Auto-actualización

- `actualizar.ps1 -Check` / `actualizar.sh --check`: solo avisa si hay
  release nueva en GitHub. Seguro en mitad de sesión; las instrucciones del
  harness lo ejecutan al arrancar y te avisan, sin aplicar nada.
- `actualizar.ps1` / `actualizar.sh`: entre sesiones, descarga el zip de tu
  plataforma y su `.sha256`, verifica el hash, backup, humo, rollback si
  falla, y repasa los componentes respetando `selection.json`.
- Nunca en mitad de sesión/tarea: se niega si hay un proceso `codex` en
  marcha o un `~/.codex-harness/session.lock` fresco (<12 h).
- Salto de versión mayor: avisa de que puede romper y pide tu decisión
  (`-Yes`/`--yes` la da por adelantado).
- Núcleo: `selfupdate.py` (macOS y tests); en Windows, gemelo PowerShell
  `installer/actualizar.ps1` con la misma política y layout.

## Límites honestos

- Las releases anteriores a este cambio (≤0.3.0) no traen instalador ni
  `.sha256`: la primera actualización a una versión con instalador es
  manual (descargar el zip y ejecutar `instalar.*`); desde ahí, automática.
- Los nombres de asset `darwin-arm64` del manifiesto siguen el patrón
  oficial de cada proyecto pero no se han ejercitado contra las releases
  reales desde esta máquina: si alguno diera 404, ese componente se reporta
  fallido y el resto se instala; se corrige el manifiesto y se repite.
- El gemelo PowerShell no se ha ejecutado en Windows real todavía (misma
  situación que `install.ps1`): primera pasada mirando la salida.
