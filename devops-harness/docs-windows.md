# Harness DevOps en Windows: instalador

Instalador: `installer/install.ps1`. Compatible con Windows PowerShell 5.1
(el que trae Windows) y PowerShell 7. Sin admin, sin tocar el PATH global y
sin leer ni escribir nunca `auth.json`.

## Uso

Desde la carpeta `devops-harness` del repo:

```powershell
# Ver el plan sin escribir nada
powershell -ExecutionPolicy Bypass -File installer\install.ps1 -DryRun

# Instalar todo lo marcado por defecto
powershell -ExecutionPolicy Bypass -File installer\install.ps1

# Desmarcar componentes (no se descargan ni se configuran)
powershell -ExecutionPolicy Bypass -File installer\install.ps1 -Exclude trivy,gitleaks

# Elegir a mano antes de instalar
powershell -ExecutionPolicy Bypass -File installer\install.ps1 -Interactive

# Solo listar la selección efectiva
powershell -ExecutionPolicy Bypass -File installer\install.ps1 -List
```

`-ExecutionPolicy Bypass` vale solo para ese proceso; no cambia la política
del sistema.

## Selección

- Por defecto: todo lo del manifiesto (`manifest.json`) salvo componentes
  de trabajo (`work`/`trabajo: true`), que nunca vienen marcados. Hoy el
  manifiesto no tiene ninguno de trabajo: vienen marcados los 11.
- `-Exclude a,b` desmarca; `-Include a` vuelve a marcar; `-Interactive`
  muestra la lista numerada y deja cambiar marcas con Enter para aceptar.
- La selección efectiva queda en `%USERPROFILE%\.codex-harness\selection.json`
  y las pasadas siguientes la respetan (mismo fichero que usa `tools.py`).
- Lo desmarcado no se descarga ni se configura.

## Qué hace al instalar

- Destino propio: `%USERPROFILE%\.codex-harness\tools\<nombre>\<versión>`,
  con `current.json` por componente (mismo estado que gestiona `tools.py`).
  Como no toca el PATH, los binarios se invocan por ruta completa; la ruta
  exacta de cada uno está en su `current.json`.
- Preflight completo antes de escribir: manifiesto válido, nombres de
  selección válidos, fuentes https de hosts oficiales conocidos
  (`github.com`, `get.helm.sh`, `dl.k8s.io`, `releases.hashicorp.com`),
  hash con formato válido y estado previo legible. Si algo falla ahí, no
  se ha tocado el disco (salida 2).
- Descarga solo de las URLs del manifiesto. Si el manifiesto da `sha256`
  para la versión fijada en Windows (hoy lo da para los 10 con binario),
  se verifica antes de activar nada; si no cuadrara, ese componente no se
  toca. Sin hash en el manifiesto avisa y marca `hash_verified: false`.
- Antes de escribir, copia fechada de lo existente en
  `.codex-harness\backups\install-AAAAMMDD-HHMMSS` (nunca incluye
  `auth.json`, esté donde esté). Si no hay nada previo o no hay cambios,
  no crea copia.
- Idempotente: lo ya instalado en la versión fijada se salta sin descargar
  ni reescribir; una segunda pasada sin cambios no escribe nada.
- `-DryRun` imprime el plan y no escribe nada.

## Actualización (misma política que `tools.py`)

El instalador implementa la política del gestor en PowerShell porque en el
PC Windows no se asume Python; el estado en disco es compartido con
`tools.py`, así que no hay dos instalaciones distintas.

- Salto de versión mayor: avisa de que puede romper y para antes de
  escribir; exige repetir con `-Yes`.
- Copia fechada previa (arriba).
- Prueba de humo del binario nuevo (args `smoke` del manifiesto, 30 s de
  límite) en zona temporal, antes de activarlo.
- Si algo falla tras tocar el destino, rollback de ese componente desde la
  copia fechada; lo ya instalado y verificado se queda y el instalador
  para con salida 1 para reintentar el resto repitiendo el comando.
- Nunca actualiza en mitad de sesión: solo corre cuando se lanza a mano.

## Gentle-AI en Windows

El manifiesto no tiene asset `windows-amd64` para `gentle-ai` (sin binario
Windows oficial todavía; vía oficial marcada: `go install`). El instalador
lo dice en cada pasada, no descarga nada de terceros y no inventa binario.
El comando `go install` exacto no está en el manifiesto, así que tampoco se
inventa aquí: queda pendiente fijarlo desde la fuente oficial antes de
automatizarlo. Ojo: mientras tanto, `tools.py doctor` marcará `gentle-ai`
como FALTA aunque esté seleccionado, porque no hay binario que instalar.

## Límites honestos

- Probado con PowerShell 7.7.1 oficial en Linux contra un `USERPROFILE`
  temporal y fixtures locales (`installer/tests/test_installer.py`):
  dry-run sin escribir, instalación con backup, segunda pasada
  idempotente, `auth.json` centinela intacto, `-Exclude` e interactivo sin
  descargar lo desmarcado, hash malo rechazado, salto mayor sin `-Yes`
  rechazado sin escribir y con `-Yes` actualizado con backup, y dry-run
  contra el manifiesto real.
- No probado todavía en Windows real ni con Windows PowerShell 5.1 real:
  el script evita sintaxis solo-pwsh7 (ASCII + CRLF, sin ternario ni
  operadores de pwsh 7), pero la primera pasada en el PC de Adrián debería
  ser `-DryRun` y luego la real mirando la salida.
- En las pruebas no se descargó ningún componente real: la mecánica está
  probada con fixtures; las URLs y hashes Windows del manifiesto solo se
  han ejercitado en dry-run.
