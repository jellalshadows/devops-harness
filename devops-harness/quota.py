#!/usr/bin/env python3
"""Guardián de cuota del harness DevOps: plan restante y aviso pre-Astra.

Qué expone Codex de verdad (verificado en el clon, no inventado):
- app-server `account/rateLimits/read` -> GetAccountRateLimitsResponse
  {rateLimits: RateLimitSnapshot, rateLimitsByLimitId} y notificación
  `account/rateLimits/updated` (codex-rs/app-server-protocol/src/protocol/
  v2/account.rs). RateLimitSnapshot: planType, primary/secondary
  {usedPercent, windowDurationMins, resetsAt}, credits,
  rateLimitReachedType. La TUI ya lo muestra (statusline y /status) y
  avisa al cruzar umbrales (chatwidget/rate_limits.rs).
- Este módulo NO lee la sesión ni la red: parsea ese snapshot JSON cuando
  se le pasa (archivo o stdin) y muestra el restante. Sin snapshot no hay
  cuota legible desde Python: entra el contador local persistente de uso
  Astra (llamadas + tokens estimados) con umbral configurable.

Uso:
  quota.py estado [--snapshot F|-]        plan restante o contador local
  quota.py antes --modelo astra [--snapshot F|-]
      aviso antes de gastar Astra; exit 2 si el aviso es fuerte
      (restante <= umbral, límite alcanzado o contador sobre umbral)
  quota.py registrar [--tokens N] [--effort E]   suma 1 llamada Astra
  quota.py reiniciar                      pone el contador a cero

Config (env): CODEX_HARNESS_HOME (def. ~/.codex-harness),
CODEX_HARNESS_ASTRA_MAX_LLAMADAS (def. 20),
CODEX_HARNESS_ASTRA_MAX_TOKENS (def. 200000),
CODEX_HARNESS_CUOTA_MIN_RESTANTE_PCT (def. 20).
Solo stdlib, sin modelo, sin red.
"""
import argparse, json, math, os, sys, tempfile
from datetime import datetime, timezone
from pathlib import Path

UMBRAL_RESTANTE_PCT = 20
MAX_LLAMADAS = 20
MAX_TOKENS = 200_000


def _get(d, *keys):
    for k in keys:
        if isinstance(d, dict) and d.get(k) is not None:
            return d[k]
    return None


def _etiqueta_ventana(minutos, pos):
    if minutos == 300:
        return "5 h"
    if minutos == 10080:
        return "semanal"
    if minutos:
        return f"{minutos} min"
    return pos


def _ventana(raw, pos):
    if not isinstance(raw, dict):
        return None
    usado = _get(raw, "usedPercent", "used_percent")
    if usado is None:
        return None
    usado = max(0.0, min(100.0, float(usado)))
    minutos = _get(raw, "windowDurationMins", "window_duration_mins",
                   "windowMinutes", "window_minutes")
    return {
        "nombre": _etiqueta_ventana(minutos, pos),
        "usado_pct": usado,
        "restante_pct": 100.0 - usado,
        "ventana_min": minutos,
        "resetea_en": _get(raw, "resetsAt", "resets_at"),
    }


def parse_snapshot(data):
    """Normaliza un snapshot real de rateLimits (camelCase o snake_case).

    Acepta la respuesta completa de account/rateLimits/read, la
    notificación account/rateLimits/updated o el RateLimitSnapshot suelto.
    Devuelve None si no hay ninguna ventana legible (cuota no disponible).
    """
    if not isinstance(data, dict):
        return None
    snap = _get(data, "rateLimits", "rate_limits") or data
    if not isinstance(snap, dict):
        return None
    ventanas = [v for v in (_ventana(snap.get("primary"), "primaria"),
                            _ventana(snap.get("secondary"), "secundaria")) if v]
    if not ventanas:
        return None
    creditos = snap.get("credits") if isinstance(snap.get("credits"), dict) else None
    return {
        "plan": _get(snap, "planType", "plan_type"),
        "ventanas": ventanas,
        "restante_min_pct": min(v["restante_pct"] for v in ventanas),
        "creditos": creditos,
        "limite_alcanzado": _get(snap, "rateLimitReachedType",
                                 "rate_limit_reached_type"),
    }


def _fmt_reseteo(ts):
    if not ts:
        return ""
    try:
        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc).astimezone()
    except (ValueError, OverflowError, OSError):
        return ""
    return f", resetea {dt:%d/%m %H:%M}"


def format_estado(snap):
    """Líneas mínimas: plan y restante por ventana."""
    lineas = [f"Plan: {snap['plan']}" if snap.get("plan") else "Plan: (sin dato)"]
    for v in snap["ventanas"]:
        lineas.append(f"Cuota {v['nombre']}: queda {v['restante_pct']:.0f}% "
                      f"(usado {v['usado_pct']:.0f}%{_fmt_reseteo(v['resetea_en'])})")
    c = snap.get("creditos")
    if c:
        if c.get("unlimited"):
            lineas.append("Créditos: ilimitados")
        elif c.get("balance") is not None:
            lineas.append(f"Créditos: {c['balance']}")
    if snap.get("limite_alcanzado"):
        lineas.append(f"LÍMITE ALCANZADO: {snap['limite_alcanzado']}")
    return lineas


def estimar_tokens(texto):
    """Estimación grosera sin tokenizer: ~4 caracteres por token."""
    return math.ceil(len(str(texto or "")) / 4)


def ruta_contador(path=None):
    if path:
        return Path(path)
    home = os.environ.get("CODEX_HARNESS_HOME") or str(Path.home() / ".codex-harness")
    return Path(home) / "astra-usage.json"


def _env_int(nombre, defecto):
    try:
        return max(1, int(os.environ.get(nombre) or defecto))
    except ValueError:
        return defecto


class ContadorAstra:
    """Contador local persistente de uso Astra (fallback sin cuota legible)."""

    def __init__(self, path=None, max_llamadas=None, max_tokens=None):
        self.path = ruta_contador(path)
        self.max_llamadas = max_llamadas or _env_int(
            "CODEX_HARNESS_ASTRA_MAX_LLAMADAS", MAX_LLAMADAS)
        self.max_tokens = max_tokens or _env_int(
            "CODEX_HARNESS_ASTRA_MAX_TOKENS", MAX_TOKENS)

    def _leer(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {"llamadas": int(data["llamadas"]),
                    "tokens_est": int(data["tokens_est"]),
                    "desde": data.get("desde"), "corrupto": False}
        except FileNotFoundError:
            return {"llamadas": 0, "tokens_est": 0, "desde": None, "corrupto": False}
        except (ValueError, KeyError, TypeError, OSError):
            # No romper el trabajo por un contador ilegible: se parte de
            # cero y se avisa; el archivo se sobrescribe al registrar.
            return {"llamadas": 0, "tokens_est": 0, "desde": None, "corrupto": True}

    def _guardar(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def estado(self):
        e = self._leer()
        e["max_llamadas"], e["max_tokens"] = self.max_llamadas, self.max_tokens
        e["sobre_umbral"] = (e["llamadas"] >= self.max_llamadas
                             or e["tokens_est"] >= self.max_tokens)
        return e

    def registrar(self, tokens_est=0, effort=None):
        e = self._leer()
        ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
        data = {"llamadas": e["llamadas"] + 1,
                "tokens_est": e["tokens_est"] + max(0, int(tokens_est or 0)),
                "desde": e["desde"] or ahora,
                "ultima": ahora, "ultimo_effort": effort}
        self._guardar(data)
        return self.estado()

    def reiniciar(self):
        self._guardar({"llamadas": 0, "tokens_est": 0,
                       "desde": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        return self.estado()


def format_contador(e):
    linea = (f"Astra (contador local): {e['llamadas']}/{e['max_llamadas']} llamadas, "
             f"~{e['tokens_est']}/{e['max_tokens']} tokens est.")
    if e.get("corrupto"):
        linea += " (contador ilegible: se parte de cero)"
    if e.get("sobre_umbral"):
        linea += " — UMBRAL SUPERADO"
    return linea


def aviso_antes_de_astra(modelo, snapshot=None, contador=None,
                         umbral_restante_pct=None):
    """(aviso, fuerte) antes de gastar; (None, False) si no es Astra.

    Con snapshot real manda el restante del plan; sin él, el contador
    local. Fuerte = conviene parar/confirmar antes de llamar a Astra.
    """
    if str(modelo or "").strip().lower() != "astra":
        return None, False
    umbral = umbral_restante_pct
    if umbral is None:
        umbral = _env_int("CODEX_HARNESS_CUOTA_MIN_RESTANTE_PCT", UMBRAL_RESTANTE_PCT)
    if snapshot:
        restante = snapshot["restante_min_pct"]
        if snapshot.get("limite_alcanzado"):
            return (f"AVISO: límite del plan alcanzado "
                    f"({snapshot['limite_alcanzado']}); Astra puede fallar.", True)
        if restante <= umbral:
            return (f"AVISO: queda {restante:.0f}% del plan (umbral {umbral}%) "
                    f"y Astra es el modelo caro: confirma o baja a Luna.", True)
        return f"Astra: queda {restante:.0f}% del plan.", False
    e = (contador or ContadorAstra()).estado()
    if e["sobre_umbral"]:
        return (f"AVISO: {format_contador(e)}. Sin cuota legible: confirma "
                f"antes de seguir gastando Astra o reinicia el contador.", True)
    return f"{format_contador(e)} (cuota del plan no legible aquí).", False


def _cargar_snapshot(origen):
    if not origen:
        return None
    texto = sys.stdin.read() if origen == "-" else Path(origen).read_text(encoding="utf-8")
    return parse_snapshot(json.loads(texto))


def main(argv=None):
    p = argparse.ArgumentParser(description="Guardián de cuota (plan/Astra).")
    sub = p.add_subparsers(dest="cmd", required=True)
    for nombre in ("estado", "antes"):
        s = sub.add_parser(nombre)
        s.add_argument("--snapshot", help="JSON de account/rateLimits/read (o -)")
        if nombre == "antes":
            s.add_argument("--modelo", required=True)
    s = sub.add_parser("registrar")
    s.add_argument("--tokens", type=int, default=0)
    s.add_argument("--effort")
    sub.add_parser("reiniciar")
    args = p.parse_args(argv)

    if args.cmd == "registrar":
        e = ContadorAstra().registrar(tokens_est=args.tokens, effort=args.effort)
        print(format_contador(e))
        return 2 if e["sobre_umbral"] else 0
    if args.cmd == "reiniciar":
        print(format_contador(ContadorAstra().reiniciar()))
        return 0
    snap = _cargar_snapshot(args.snapshot)
    if args.cmd == "estado":
        if snap:
            print("\n".join(format_estado(snap)))
        else:
            print("Cuota del plan no legible desde aquí (la muestra la TUI: /status).")
            print(format_contador(ContadorAstra().estado()))
        return 0
    aviso, fuerte = aviso_antes_de_astra(args.modelo, snapshot=snap)
    if aviso:
        print(aviso)
    return 2 if fuerte else 0


if __name__ == "__main__":
    raise SystemExit(main())
