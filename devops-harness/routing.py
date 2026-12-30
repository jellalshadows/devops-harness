#!/usr/bin/env python3
"""Routing automático de modelos del harness DevOps.

Adrián nunca elige modelo: la API no acepta un modelo, lo decide la tarea.
- Sin modelo: validación (lint, tests, comprobaciones deterministas).
- Luna (bajo): mecánico y resúmenes.
- Terra (medio): trabajo diario.
- Sol (alto): diseño, Terraform complejo, incidentes, verificador.
- Astra (máximo): solo atasco o arquitectura, y con marca manual.
- Escalado automático: cada 2 fallos de verificación, un nivel más.
  Llegar a Astra escalando vale sin marca: 2 fallos comprobados son el
  atasco. La marca manual es para pedir Astra de entrada.

Config reutilizable: Router(config) sobrescribe kinds/escalate_after/default
sin tocar el código. Solo stdlib, sin modelo, sin red.
"""
import copy, unicodedata
from dataclasses import dataclass

NIVELES = ["sin_modelo", "luna", "terra", "sol", "astra"]
ESFUERZO = {"sin_modelo": "ninguno", "luna": "bajo", "terra": "medio",
            "sol": "alto", "astra": "máximo"}

DEFAULT_CONFIG = {
    "escalate_after": 2,
    "default": "terra",
    "astra_kinds": ["atasco", "arquitectura"],
    "kinds": {
        "validacion": "sin_modelo", "lint": "sin_modelo",
        "tests": "sin_modelo", "comprobacion": "sin_modelo",
        "mecanico": "luna", "resumen": "luna", "formato": "luna",
        "diario": "terra", "codigo": "terra", "terraform": "terra",
        "helm": "terra", "documentacion": "terra",
        "diseno": "sol", "terraform_complejo": "sol", "incidente": "sol",
        "verificador": "sol", "revision": "sol",
        "atasco": "astra", "arquitectura": "astra",
    },
}

# Alias en lenguaje de Adrián -> kind canónico de la config.
_ALIAS = {
    "validar": "validacion", "verificacion_determinista": "validacion",
    "mecanica": "mecanico", "resumenes": "resumen", "resumir": "resumen",
    "trabajo_diario": "diario", "desarrollo": "codigo",
    "diseno_de_sistema": "diseno", "terraform_dificil": "terraform_complejo",
    "incidentes": "incidente", "verificar": "verificador",
    "revisor": "verificador", "atascado": "atasco",
    "arquitectura_de_sistema": "arquitectura",
}

def _norm(texto) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return texto.strip().lower().replace(" ", "_").replace("-", "_")

@dataclass
class Decision:
    model: str
    effort: str
    reason: str
    base_model: str
    kind: str
    verification_failures: int = 0
    escalated: bool = False
    needs_manual_mark: bool = False

    @property
    def modelo(self) -> str:
        return self.model

    @property
    def esfuerzo(self) -> str:
        return self.effort

class Router:
    def __init__(self, config: dict = None):
        self.config = copy.deepcopy(DEFAULT_CONFIG)
        if config:
            for key, value in config.items():
                if key == "kinds":
                    self.config["kinds"].update({_norm(k): _norm(v)
                                                  for k, v in value.items()})
                else:
                    self.config[key] = value
        for nivel in list(self.config["kinds"].values()) + [self.config["default"]]:
            if nivel not in NIVELES:
                raise ValueError(f"nivel desconocido en config: {nivel}")
        if int(self.config["escalate_after"]) < 1:
            raise ValueError("escalate_after tiene que ser >= 1")

    def decide(self, task=None, *, kind: str = None,
               verification_failures: int = 0, manual_mark: bool = False,
               complexity: str = None) -> Decision:
        """Decide modelo por la tarea. No hay parámetro de modelo a propósito."""
        if isinstance(task, dict):
            if "model" in task or "modelo" in task:
                raise ValueError("Adrián no elige modelo: lo decide la tarea")
            kind = kind or task.get("kind") or task.get("tipo") or task.get("tarea")
            verification_failures = task.get(
                "verification_failures", task.get("fallos_verificacion",
                                                  verification_failures))
            manual_mark = manual_mark or bool(
                task.get("manual_mark") or task.get("marca_manual"))
            complexity = complexity or task.get("complexity") or task.get("complejidad")
        elif isinstance(task, str):
            kind = kind or task
        kind = _ALIAS.get(_norm(kind), _norm(kind)) or "diario"
        failures = max(0, int(verification_failures or 0))

        base = self.config["kinds"].get(kind, self.config["default"])
        reason = f"{kind} -> {base}"
        needs_mark = False
        if _norm(complexity) in ("alta", "compleja", "complejo") and base == "terra":
            base, reason = "sol", f"{kind} complejo -> sol"
        if base == "astra" and kind in self.config["astra_kinds"] and not manual_mark:
            base, needs_mark = "sol", True
            reason = f"{kind} sin marca manual: tope en sol, Astra exige marca"
        elif base == "astra" and kind not in self.config["astra_kinds"]:
            base, needs_mark = "sol", True
            reason = f"{kind} no es atasco/arquitectura: Astra no, tope en sol"
        elif manual_mark and base != "astra":
            reason += "; marca manual ignorada (Astra solo atasco/arquitectura)"

        nivel, escalated = base, False
        steps = failures // int(self.config["escalate_after"])
        if steps:
            idx = min(NIVELES.index(base) + steps, len(NIVELES) - 1)
            escalated = NIVELES[idx] != base
            nivel = NIVELES[idx]
            if escalated:
                reason += (f"; {failures} fallos de verificación: "
                           f"escala {base} -> {nivel}")
                needs_mark = False
        return Decision(model=nivel, effort=ESFUERZO[nivel], reason=reason,
                        base_model=base, kind=kind,
                        verification_failures=failures, escalated=escalated,
                        needs_manual_mark=needs_mark)

def decide(task=None, **kwargs) -> Decision:
    """Atajo con la config por defecto."""
    return Router().decide(task, **kwargs)
