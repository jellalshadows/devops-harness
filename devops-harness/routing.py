#!/usr/bin/env python3
"""Routing automático Luna/Astra + effort del harness DevOps.

Adrián nunca elige modelo ni effort: lo decide la tarea. Su cuenta solo
ofrece Luna y Astra, cada una con effort low/medium/high/xhigh/max
(catálogo codex-rs/models-manager/models.json: gpt-6-luna y gpt-6.3-astra).

Matriz (barato -> caro):
- sin modelo: validación determinista (lint, tests, comprobaciones).
- Luna bajo: mecánico, resúmenes, formato.
- Luna medio: diario, código, Helm, Terraform, documentación. Default.
- Luna alto: código complejo, revisión normal.
- Astra bajo: Terraform complejo.
- Astra medio: diseño, incidentes.
- Astra alto: verificador independiente, complejidad alta.
- Astra máximo: solo atasco/arquitectura con marca manual.

Escalado: un nivel de effort por fallo de verificación; el cambio de
modelo (Luna -> Astra) solo tras 2 fallos. Astra de diario quemaría el
plan Plus: por eso Luna manda y Astra entra por exigencia o por fallos.

Config reutilizable: Router(config) sobrescribe kinds/default sin tocar
el código. Solo stdlib, sin modelo, sin red.
"""
import copy, unicodedata
from dataclasses import dataclass

NIVELES = ["sin_modelo", "luna_bajo", "luna_medio", "luna_alto",
           "astra_bajo", "astra_medio", "astra_alto", "astra_maximo"]
MODELO = {"sin_modelo": "sin_modelo", "luna_bajo": "luna",
          "luna_medio": "luna", "luna_alto": "luna",
          "astra_bajo": "astra", "astra_medio": "astra",
          "astra_alto": "astra", "astra_maximo": "astra"}
ESFUERZO = {"sin_modelo": "ninguno", "luna_bajo": "bajo",
            "luna_medio": "medio", "luna_alto": "alto",
            "astra_bajo": "bajo", "astra_medio": "medio",
            "astra_alto": "alto", "astra_maximo": "máximo"}
# Effort real del catálogo Codex para cada nivel.
EFFORT_CODEX = {"sin_modelo": None, "luna_bajo": "low", "luna_medio": "medium",
                "luna_alto": "high", "astra_bajo": "low",
                "astra_medio": "medium", "astra_alto": "high",
                "astra_maximo": "max"}

DEFAULT_CONFIG = {
    "default": "luna_medio",
    "astra_kinds": ["atasco", "arquitectura"],
    "kinds": {
        "validacion": "sin_modelo", "lint": "sin_modelo",
        "tests": "sin_modelo", "comprobacion": "sin_modelo",
        "mecanico": "luna_bajo", "resumen": "luna_bajo",
        "formato": "luna_bajo",
        "diario": "luna_medio", "codigo": "luna_medio",
        "terraform": "luna_medio", "helm": "luna_medio",
        "documentacion": "luna_medio",
        "codigo_complejo": "luna_alto", "revision": "luna_alto",
        "terraform_complejo": "astra_bajo",
        "diseno": "astra_medio", "incidente": "astra_medio",
        "verificador": "astra_alto",
        "atasco": "astra_maximo", "arquitectura": "astra_maximo",
    },
}

_ALIAS = {
    "validar": "validacion", "verificacion_determinista": "validacion",
    "mecanica": "mecanico", "resumenes": "resumen", "resumir": "resumen",
    "trabajo_diario": "diario", "desarrollo": "codigo",
    "codigo_dificil": "codigo_complejo",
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

    def decide(self, task=None, *, kind: str = None,
               verification_failures: int = 0, manual_mark: bool = False,
               complexity: str = None) -> Decision:
        """Decide modelo+effort por la tarea. Sin parámetro de modelo."""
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
        if _norm(complexity) in ("alta", "compleja", "complejo") \
                and base not in ("sin_modelo", "astra_alto", "astra_maximo"):
            base = NIVELES[NIVELES.index(base) + 1]
            reason = f"{kind} complejo -> {base} (un nivel más)"
        if base == "astra_maximo" and not manual_mark:
            base, needs_mark = "astra_alto", True
            reason = f"{kind} sin marca manual: tope en astra alto, máximo exige marca"
        elif manual_mark and base != "astra_maximo":
            reason += "; marca manual ignorada (máximo solo atasco/arquitectura)"

        # Un nivel por fallo; cruzar de Luna a Astra exige 2 fallos.
        nivel, escalated = base, False
        if failures and base != "sin_modelo":
            idx = min(NIVELES.index(base) + failures, len(NIVELES) - 1)
            if MODELO[base] == "luna" and failures < 2:
                idx = min(idx, NIVELES.index("luna_alto"))
            escalated = NIVELES[idx] != base
            nivel = NIVELES[idx]
            if escalated:
                reason += (f"; {failures} fallo(s) de verificación: "
                           f"escala {base} -> {nivel}")
                needs_mark = False
        return Decision(model=MODELO[nivel], effort=ESFUERZO[nivel], reason=reason,
                        base_model=MODELO[base], kind=kind,
                        verification_failures=failures, escalated=escalated,
                        needs_manual_mark=needs_mark)

def decide(task=None, **kwargs) -> Decision:
    """Atajo con la config por defecto."""
    return Router().decide(task, **kwargs)
