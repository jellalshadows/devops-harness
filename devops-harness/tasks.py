#!/usr/bin/env python3
"""Libro de tareas del harness DevOps.

Reglas de Adrián en código, no en buenas intenciones:
- Hecho = comprobado: exige evidencia con comando y salida no vacíos.
- Aplazar solo por fases acordadas: exige OK explícito registrado (quién/cuándo).
- Hipótesis: se registra y se comprueba con evidencia antes de poder
  mencionarla como confirmada o descartada.
- Cierre de sesión: devuelve los flecos (abiertas/bloqueadas/hipótesis sin
  comprobar) y no permite cerrar limpio si hay flecos sin enseñar.

Persistencia JSON en la carpeta del harness (DEVOPS_HARNESS_HOME o
~/.codex-harness/tasks.json). Solo stdlib, sin modelo, sin red.
"""
import json, os, unicodedata
from datetime import datetime, timezone
from pathlib import Path

ESTADOS = ("pendiente", "en_curso", "hecho_comprobado", "bloqueado", "aplazado_acordado")
ABIERTAS = ("pendiente", "en_curso")
VEREDICTOS = ("confirmada", "descartada")

class LibroError(ValueError):
    pass

class FlecosSinEnsenar(LibroError):
    """Cierre limpio denegado: hay flecos que aún no se han enseñado."""
    def __init__(self, flecos):
        super().__init__("hay flecos sin enseñar: no se puede cerrar limpio")
        self.flecos = flecos

def home() -> Path:
    return Path(os.environ.get("DEVOPS_HARNESS_HOME", Path.home() / ".codex-harness"))

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def _norm(texto) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in texto if not unicodedata.combining(c)).strip().lower()

def evidencia(comando: str, salida: str) -> dict:
    """Evidencia válida: comando ejecutado y salida real, ambos no vacíos."""
    if not str(comando or "").strip():
        raise LibroError("evidencia sin comando: no prueba nada")
    if not str(salida or "").strip():
        raise LibroError("evidencia sin salida: no prueba nada")
    return {"comando": str(comando).strip(), "salida": str(salida).strip()}

def _evidencia(ev) -> dict:
    if isinstance(ev, dict):
        return evidencia(ev.get("comando") or ev.get("command"),
                         ev.get("salida") or ev.get("output"))
    if isinstance(ev, (list, tuple)) and len(ev) == 2:
        return evidencia(ev[0], ev[1])
    raise LibroError("evidencia obligatoria: comando + salida no vacíos")

class TaskBook:
    """Libro persistente de tareas e hipótesis de una sesión o proyecto."""

    def __init__(self, path=None):
        self.path = Path(path) if path else home() / "tasks.json"
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"tasks": [], "hypotheses": [],
                         "next_task": 1, "next_hypothesis": 1}

    # -- persistencia -----------------------------------------------------
    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        tmp.replace(self.path)

    # -- tareas -----------------------------------------------------------
    def add(self, title: str, detail: str = "", session: str = "") -> dict:
        if not str(title or "").strip():
            raise LibroError("tarea sin título")
        task = {"id": f"t{self.data['next_task']}", "title": str(title).strip(),
                "detail": detail, "session": session, "state": "pendiente",
                "created_at": _now(), "evidence": None, "block_reason": "",
                "deferral": None}
        self.data["next_task"] += 1
        self.data["tasks"].append(task)
        self.save()
        return dict(task)

    def get(self, task_id: str) -> dict:
        for task in self.data["tasks"]:
            if task["id"] == task_id:
                return task
        raise LibroError(f"tarea desconocida: {task_id}")

    def list(self, state: str = None) -> list:
        if state is not None and state not in ESTADOS:
            raise LibroError(f"estado desconocido: {state}")
        return [dict(t) for t in self.data["tasks"]
                if state is None or t["state"] == state]

    def _transition(self, task_id, desde, estado):
        task = self.get(task_id)
        if task["state"] not in desde:
            raise LibroError(
                f"{task_id} está {task['state']}: no puede pasar a {estado}")
        task["state"] = estado
        return task

    def start(self, task_id: str) -> dict:
        task = self._transition(task_id, ("pendiente", "bloqueado", "aplazado_acordado"),
                                "en_curso")
        task["block_reason"] = ""
        self.save()
        return dict(task)

    def block(self, task_id: str, reason: str) -> dict:
        if not str(reason or "").strip():
            raise LibroError("bloqueo sin motivo: el fleco tiene que decir por qué")
        task = self._transition(task_id, ABIERTAS, "bloqueado")
        task["block_reason"] = str(reason).strip()
        self.save()
        return dict(task)

    def complete(self, task_id: str, evidence) -> dict:
        """Hecho solo con evidencia comando+salida. Sin evidencia no hay hecho."""
        ev = _evidencia(evidence)  # valida antes de tocar el estado
        task = self._transition(task_id, ABIERTAS + ("bloqueado",), "hecho_comprobado")
        task["evidence"] = ev
        task["completed_at"] = _now()
        self.save()
        return dict(task)

    def defer(self, task_id: str, ok_by: str = None, ok_at: str = None,
              reason: str = "", phase: str = "") -> dict:
        """Aplazar exige OK explícito registrado: quién lo acordó y cuándo.

        Sin OK no hay aplazado: la tarea se queda abierta y sale como fleco.
        """
        if not str(ok_by or "").strip():
            raise LibroError("aplazar exige OK explícito registrado (quién lo acordó)")
        task = self._transition(task_id, ABIERTAS + ("bloqueado",), "aplazado_acordado")
        task["deferral"] = {"ok_by": str(ok_by).strip(),
                            "ok_at": ok_at or _now(),
                            "reason": reason, "phase": phase}
        self.save()
        return dict(task)

    # -- hipótesis ----------------------------------------------------------
    def register_hypothesis(self, text: str, task_id: str = None) -> dict:
        if not str(text or "").strip():
            raise LibroError("hipótesis vacía")
        if task_id:
            self.get(task_id)  # tiene que colgar de una tarea real
        hyp = {"id": f"h{self.data['next_hypothesis']}", "text": str(text).strip(),
               "task_id": task_id, "state": "sin_comprobar", "evidence": None,
               "created_at": _now()}
        self.data["next_hypothesis"] += 1
        self.data["hypotheses"].append(hyp)
        self.save()
        return dict(hyp)

    def get_hypothesis(self, hyp_id: str) -> dict:
        for hyp in self.data["hypotheses"]:
            if hyp["id"] == hyp_id:
                return hyp
        raise LibroError(f"hipótesis desconocida: {hyp_id}")

    def check_hypothesis(self, hyp_id: str, verdict: str, evidence) -> dict:
        """Comprobar = veredicto confirmada/descartada + evidencia real."""
        verdict = _norm(verdict)
        if verdict not in VEREDICTOS:
            raise LibroError(f"veredicto no válido: {verdict} (confirmada/descartada)")
        ev = _evidencia(evidence)
        hyp = self.get_hypothesis(hyp_id)
        if hyp["state"] != "sin_comprobar":
            raise LibroError(f"{hyp_id} ya está {hyp['state']}: no se reescribe")
        hyp["state"] = verdict
        hyp["evidence"] = ev
        hyp["checked_at"] = _now()
        self.save()
        return dict(hyp)

    def mention_hypothesis(self, hyp_id: str, as_verdict: str = None) -> str:
        """Texto mencionable. Como confirmada/descartada solo si se comprobó así."""
        hyp = self.get_hypothesis(hyp_id)
        if as_verdict is not None:
            as_verdict = _norm(as_verdict)
            if hyp["state"] != as_verdict:
                raise LibroError(
                    f"{hyp_id} está {hyp['state']}: no se puede mencionar "
                    f"como {as_verdict} sin comprobarla antes")
            return f"Hipótesis {as_verdict}: {hyp['text']}"
        if hyp["state"] == "sin_comprobar":
            return f"Hipótesis sin comprobar: {hyp['text']}"
        return f"Hipótesis {hyp['state']}: {hyp['text']}"

    # -- cierre de sesión ---------------------------------------------------
    def flecos(self) -> dict:
        """Lo que queda colgando. Las aplazadas acordadas se enseñan, no bloquean."""
        return {
            "abiertas": [dict(t) for t in self.data["tasks"] if t["state"] in ABIERTAS],
            "bloqueadas": [dict(t) for t in self.data["tasks"] if t["state"] == "bloqueado"],
            "hipotesis_sin_comprobar": [dict(h) for h in self.data["hypotheses"]
                                        if h["state"] == "sin_comprobar"],
            "aplazadas_acordadas": [dict(t) for t in self.data["tasks"]
                                    if t["state"] == "aplazado_acordado"],
        }

    def close_session(self, flecos_ensenados: bool = False) -> dict:
        """Cierra la sesión enseñando los flecos.

        Si hay abiertas/bloqueadas/hipótesis sin comprobar y no se han
        enseñado, deniega el cierre limpio (FlecosSinEnsenar con .flecos).
        Enseñados, cierra pero limpio=False: nadie finge que no queda nada.
        """
        flecos = self.flecos()
        quedan = (flecos["abiertas"] or flecos["bloqueadas"]
                  or flecos["hipotesis_sin_comprobar"])
        if quedan and not flecos_ensenados:
            raise FlecosSinEnsenar(flecos)
        return {"cerrada": True, "limpio": not quedan, "flecos": flecos}

LibroTareas = TaskBook
