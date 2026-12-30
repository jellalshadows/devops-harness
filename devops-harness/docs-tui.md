# TUI — consola de operaciones DevOps

- Módulo: `codex-rs/tui/src/devops_console.rs` (aislado, datos puros, sin red ni `gh`).
- Enganchado en la app con `/ops` (ver abajo), con datos de ejemplo locales.
- Muestra: entorno (local gris / staging ámbar / pro rojo), diff de render,
  semáforo de validación, árbol umbrella/alias, PRs con veredicto del revisor
  a ciegas (● VERDE/ÁMBAR/ROJO), aprobaciones y memoria.
- Ratón: rueda = scroll del panel bajo el puntero; clic selecciona,
  segundo clic actúa. Teclado siempre: Tab/Shift-Tab, ↑↓, Enter, q/Esc.
- Entrada: `OpsData` (structs). Salida: `OpsAction` (inspeccionar check/alias,
  aprobar, abrir PR, cerrar). La consola no ejecuta nada.

## Enganche (hecho, mismo patrón que analytics `/usage`)

1. `tui/src/slash_command.rs`: variante `Ops` en `SlashCommand`, descripción
   en `description()` y `DuringTask::Run` (disponible durante tarea).
2. `tui/src/chatwidget/slash_dispatch.rs`: `SlashCommand::Ops` →
   `AppEvent::OpenDevopsConsole` (en `tui/src/app_event.rs`); en la cola de
   comandos cuenta como `QueueDrain::Continue`, igual que `/usage`.
3. `tui/src/pager_overlay.rs`: variante
   `Overlay::DevopsConsole(Box<DevopsConsoleOverlay>)`; el wrapper guarda la
   `OpsConsole`, `MouseCapture::Enabled`, delega tecla/ratón a
   `handle_key`/`handle_mouse`, se dibuja en `Draw`/`Resize` llamando a
   `OpsConsole::render(area, buf)` y `is_done` cuando llega
   `OpsAction::Close` (el cierre genérico sale de alt-screen). Las demás
   `OpsAction` quedan registradas en `last_action`: aún no hay ejecutor.
4. `tui/src/app/event_dispatch.rs`: al recibir `OpenDevopsConsole`,
   `tui.enter_alt_screen()?` y `self.overlay = Some(...)`, como
   `AppEvent::OpenAnalytics`.
5. Datos: `OpsData::sample_local()` — ejemplo local etiquetado como tal en
   pantalla, sin red ni clúster. Datos reales (helm template/diff, checks
   locales, Engram, `gh` para PRs) y ejecución de `OpsAction`: fase
   posterior acordada. Nada de eso vive en el módulo.

## Verificación (sin modelo)

Tests del módulo: snapshot textual a buffer ratatui, color de cabecera por
entorno, clic selecciona PR/alias y segundo clic actúa, rueda mueve solo el
panel bajo el puntero, teclado equivale al ratón. Más el test del overlay en
`pager_overlay.rs` (render de ejemplo, acción registrada, cierre con Esc) y
el de parseo de `/ops` en `slash_command.rs`.

La compilación y los tests se ejecutan en GitHub Actions, no en la VM de
Nerea (allí `codex-tui` agota la memoria: OOM incluso en `cargo check
--tests` con un solo job). Comando que debe correr CI:

```sh
cd codex-rs && cargo test -p codex-tui devops_console
```

## Workaround de compilación local (solo VM de Nerea)

Sin tocar upstream, `cargo test -p codex-tui` se queda descargando/procesando
el fork git de rusty_v8 (`[patch.crates-io]` en `codex-rs/Cargo.toml`): en
esta VM, 17 min sin crear `target/` y atascado en el pack de rusty_v8. Por
eso existe un commit separado y etiquetado SOLO para compilar aquí:

- Mensaje exacto: `Local build workaround: use crates.io v8 on Nerea VM (drop before Windows build)`
- Contenido: línea `v8 = { git = ... }` comentada en `[patch.crates-io]` de
  `codex-rs/Cargo.toml` + `Cargo.lock` actualizado (`cargo update -p v8`,
  v8 152.2.0 de crates.io). Nada más.

Reversión exacta antes de compilar en Windows (por mensaje de commit, sin
depender del hash):

```sh
git revert "$(git log --format=%H --grep='^Local build workaround: use crates.io v8 on Nerea VM' -1)"
```

Eso restaura el patch git de v8 y el `Cargo.lock` original. No llevar este
commit a Windows ni a upstream.
