# Cuota y firma de binarios

## Guardián de cuota (`quota.py`)
- La cuota real la expone Codex: app-server `account/rateLimits/read`
  (plan, ventanas 5 h/semanal con % usado y reseteo, créditos) y la TUI
  la muestra en statusline/`/status` con avisos por umbral. Verificado en
  `codex-rs/app-server-protocol/src/protocol/v2/account.rs` y
  `codex-rs/tui/src/chatwidget/rate_limits.rs`.
- `quota.py estado --snapshot <json>`: plan restante desde ese snapshot.
  Sin snapshot, Python no puede leer la sesión: muestra el contador local.
- Antes de Astra: `quota.py antes --modelo astra [--snapshot <json>]`
  (exit 2 = aviso fuerte: restante ≤20% configurable, límite alcanzado o
  contador sobre umbral). Luna nunca avisa.
- Tras cada llamada Astra sin cuota legible:
  `quota.py registrar --tokens <estimados>` — contador persistente en
  `~/.codex-harness/astra-usage.json`, umbrales por env
  `CODEX_HARNESS_ASTRA_MAX_LLAMADAS` (20) y
  `CODEX_HARNESS_ASTRA_MAX_TOKENS` (200000). `quota.py reiniciar` lo pone
  a cero.

## Firma
- macOS: firma ad-hoc `codesign --force --sign -` + `--verify --strict`
  en CI antes de artefacto/zip. No es Developer ID ni notarización: un
  zip descargado puede quedar en cuarentena de Gatekeeper
  (`xattr -dr com.apple.quarantine <binario>` si pasa).
- Windows: sin certificado de pago no hay firma que quite SmartScreen
  (un autofirmado no sirve). El paso de CI firma con `signtool` solo si
  existen los secrets `WINDOWS_CERT_PFX_BASE64` y
  `WINDOWS_CERT_PASSWORD`; sin ellos el binario va SIN FIRMAR y el log
  lo dice.
