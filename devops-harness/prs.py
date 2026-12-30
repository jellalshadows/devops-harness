#!/usr/bin/env python3
"""Panel de PRs y revisor a ciegas del harness DevOps.

Sin web de GitHub: todo pasa por un cliente tipo `gh`. Aquí el cliente es
falso (fixtures en memoria, registra cada llamada) para poder probar la
política sin red, sin cuenta y sin PRs reales:

- Un visto bueno de Adrián cubre la cadena entera: aprobar y mergear sin
  segunda confirmación. Sin su OK explícito no hay approve ni merge.
- Acumulación local: los cambios se agrupan por tema, un PR un tema, y un
  microcambio por debajo del umbral configurable no sale como PR.
- Revisor a ciegas por PR: recibe solo diff, diff de render, checks y
  memoria (nunca la sesión creadora) y devuelve veredicto verde/ámbar/rojo
  con hallazgos y evidencia. Nunca aprueba ni mergea: Adrián decide si
  revisa a mano.

QUÉ FALTA PROBAR CON LA CUENTA REAL DE ADRIÁN (nada de esto está probado):
- `gh auth` en su Windows y permisos sobre el repo real.
- Que GitHub no deja aprobar tu propio PR: si el PR lo crea su cuenta,
  el approve puede venir rechazado y habrá que decidir el flujo real.
- Branch protection / checks requeridos / merge queue del repo real:
  el merge puede quedar bloqueado aunque aquí el falso lo permita.
- El diff de render real (helm template / terraform plan) y su formato.
- Rate limits y errores reales de la API de GitHub vía gh.
Solo stdlib, sin modelo, sin red, sin gh real.
"""
import copy, re, unicodedata
from dataclasses import dataclass, field, fields

class PRsError(ValueError):
    pass

class SinOKError(PRsError, PermissionError):
    """Sin OK explícito de Adrián no hay approve ni merge."""

class ChecksEnRojo(PRsError):
    pass

class TemasMezclados(PRsError):
    pass

class Microcambio(PRsError):
    pass

def _norm(texto) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in texto if not unicodedata.combining(c)).strip().lower()

# ---------------------------------------------------------------- modelo --
@dataclass
class Check:
    name: str
    status: str = "completed"        # queued/in_progress/completed
    conclusion: str = "success"      # success/failure/cancelled/skipped/...

    @property
    def state(self) -> str:
        if _norm(self.status) in ("queued", "in_progress", "pending", "waiting"):
            return "pending"
        conclusion = _norm(self.conclusion)
        if conclusion in ("success", "passed", "neutral", "skipped"):
            return "success"
        if conclusion in ("failure", "failed", "error", "cancelled",
                          "timed_out", "action_required"):
            return "failure"
        return "pending"

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, cls):
            return data
        return cls(name=data.get("name", "?"),
                   status=data.get("status", "completed"),
                   conclusion=data.get("conclusion", data.get("state", "success")))

@dataclass
class PullRequest:
    number: int
    repo: str
    title: str = ""
    tarea: str = ""
    proyecto: str = ""
    sesion: str = ""
    tema: str = ""
    branch: str = ""
    state: str = "open"              # open/merged/closed/changes_requested
    checks: list = field(default_factory=list)
    diff: str = ""
    render_diff: str = ""
    approved: bool = False
    merged: bool = False

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, cls):
            return copy.deepcopy(data)
        return cls(number=int(data["number"]), repo=data["repo"],
                   title=data.get("title", ""),
                   tarea=data.get("tarea", data.get("task", "")),
                   proyecto=data.get("proyecto", data.get("project", "")),
                   sesion=data.get("sesion", data.get("session", "")),
                   tema=data.get("tema", data.get("topic", "")),
                   branch=data.get("branch", ""), state=data.get("state", "open"),
                   checks=[Check.from_dict(c) for c in data.get("checks", [])],
                   diff=data.get("diff", ""),
                   render_diff=data.get("render_diff", data.get("render", "")),
                   approved=bool(data.get("approved", False)),
                   merged=bool(data.get("merged", False)))

    def to_dict(self) -> dict:
        data = {f.name: getattr(self, f.name) for f in fields(self)}
        data["checks"] = [{"name": c.name, "status": c.status,
                           "conclusion": c.conclusion} for c in self.checks]
        return data

PR = PullRequest

# ------------------------------------------------------------ gh falso --
class FakeGhClient:
    """Simula `gh pr list/view/checks/diff/review/merge` con fixtures.

    Registra cada llamada en .calls para que los tests comprueben la
    política (p. ej. que sin OK no se llamó ni a approve ni a merge).
    """
    def __init__(self, fixtures=()):
        self._prs = {}
        for fixture in fixtures:
            pr = PullRequest.from_dict(fixture)
            self._prs[(pr.repo, pr.number)] = pr
        self.calls = []

    def _find(self, repo, number):
        try:
            return self._prs[(repo, int(number))]
        except KeyError:
            raise PRsError(f"PR no encontrado: {repo}#{number}")

    def _record(self, op, repo=None, number=None, **extra):
        self.calls.append({"op": op, "repo": repo, "number": number, **extra})

    def list_prs(self, repo=None):
        self._record("list", repo)
        return [copy.deepcopy(pr) for (r, _), pr in sorted(self._prs.items())
                if repo is None or r == repo]

    def view_pr(self, repo, number):
        self._record("view", repo, int(number))
        return copy.deepcopy(self._find(repo, number))

    def checks(self, repo, number):
        self._record("checks", repo, int(number))
        return copy.deepcopy(self._find(repo, number).checks)

    def diff(self, repo, number):
        self._record("diff", repo, int(number))
        return self._find(repo, number).diff

    def render_diff(self, repo, number):
        self._record("render_diff", repo, int(number))
        return self._find(repo, number).render_diff

    def approve(self, repo, number):
        self._record("approve", repo, int(number))
        pr = self._find(repo, number)
        pr.approved = True
        if pr.state == "changes_requested":
            pr.state = "open"
        return copy.deepcopy(pr)

    def request_changes(self, repo, number, body=""):
        self._record("request_changes", repo, int(number), body=body)
        pr = self._find(repo, number)
        pr.approved = False
        pr.state = "changes_requested"
        return copy.deepcopy(pr)

    def merge(self, repo, number):
        self._record("merge", repo, int(number))
        pr = self._find(repo, number)
        pr.merged = True
        pr.state = "merged"
        return copy.deepcopy(pr)

    def run(self, args):
        """Despacho estilo CLI: ['pr', 'list'|'view'|'checks'|'diff'|...]."""
        if not args or args[0] != "pr" or len(args) < 2:
            raise PRsError(f"comando gh no simulado: {args}")
        op, rest = args[1], args[2:]
        if op == "list":
            return self.list_prs(rest[0] if rest else None)
        repo, number = rest[0], int(rest[1])
        if op == "view":
            return self.view_pr(repo, number)
        if op == "checks":
            return self.checks(repo, number)
        if op == "diff":
            return self.diff(repo, number)
        if op == "approve":
            return self.approve(repo, number)
        if op == "request-changes":
            return self.request_changes(repo, number, rest[2] if len(rest) > 2 else "")
        if op == "merge":
            return self.merge(repo, number)
        raise PRsError(f"comando gh no simulado: {args}")

# --------------------------------------------------------------- panel --
@dataclass
class Approval:
    by: str
    at: str = ""

def _validate_ok(ok_adrian) -> dict:
    """OK explícito de Adrián: True, Approval o {'by': 'Adrián', 'at': ...}."""
    if ok_adrian is True:
        return {"by": "Adrián", "at": ""}
    if isinstance(ok_adrian, Approval):
        ok_adrian = {"by": ok_adrian.by, "at": ok_adrian.at}
    if isinstance(ok_adrian, dict) and _norm(ok_adrian.get("by")) == "adrian":
        return {"by": "Adrián", "at": ok_adrian.get("at", "")}
    raise SinOKError("sin OK explícito de Adrián: no hay approve ni merge")

class PRPanel:
    """Política sobre el cliente gh: el OK cubre la cadena hasta el merge."""

    def __init__(self, client):
        self.client = client

    @staticmethod
    def _ref(ref):
        if isinstance(ref, PullRequest):
            return ref.repo, ref.number
        if isinstance(ref, dict):
            return ref["repo"], int(ref["number"])
        repo, number = ref
        return repo, int(number)

    def list(self, repo=None):
        return self.client.list_prs(repo)

    def detail(self, ref):
        return self.client.view_pr(*self._ref(ref))

    def _checks_gate(self, repo, number):
        checks = self.client.checks(repo, number)
        malos = [c.name for c in checks if c.state == "failure"]
        pendientes = [c.name for c in checks if c.state == "pending"]
        if malos:
            raise ChecksEnRojo(f"checks en rojo: {', '.join(malos)}")
        if pendientes:
            raise ChecksEnRojo(f"checks pendientes: {', '.join(pendientes)}")
        return checks

    def approve(self, ref, ok_adrian=None):
        _validate_ok(ok_adrian)
        repo, number = self._ref(ref)
        self._checks_gate(repo, number)
        return self.client.approve(repo, number)

    def request_changes(self, ref, body=""):
        return self.client.request_changes(*self._ref(ref), body=body)

    def merge(self, ref, ok_adrian=None):
        """Con el OK de Adrián mergea sin segunda confirmación.

        Si aún no estaba aprobado, el mismo OK cubre approve + merge.
        """
        ok = _validate_ok(ok_adrian)
        repo, number = self._ref(ref)
        checks = self._checks_gate(repo, number)
        pr = self.client.view_pr(repo, number)
        if not pr.approved:
            self.client.approve(repo, number)
        merged = self.client.merge(repo, number)
        return {"pr": merged, "approved": True, "merged": True, "ok": ok,
                "sin_checks": not checks}

    def approve_and_merge(self, ref, ok_adrian=None):
        """La cadena entera con un solo OK. Sin OK no se toca nada."""
        return self.merge(ref, ok_adrian=ok_adrian)

# --------------------------------------------------- acumulación local --
@dataclass
class Change:
    tema: str
    description: str = ""
    files: list = field(default_factory=list)
    added: int = 0
    deleted: int = 0

    @property
    def lines(self) -> int:
        return int(self.added) + int(self.deleted)

    @classmethod
    def from_dict(cls, data):
        if isinstance(data, cls):
            return data
        return cls(tema=data.get("tema", data.get("topic", "")),
                   description=data.get("description", data.get("descripcion", "")),
                   files=list(data.get("files", [])),
                   added=int(data.get("added", 0)),
                   deleted=int(data.get("deleted", 0)))

@dataclass
class PRDraft:
    tema: str
    changes: list
    title: str = ""

    @property
    def lines(self) -> int:
        return sum(c.lines for c in self.changes)

    @property
    def files(self) -> list:
        return sorted({f for c in self.changes for f in c.files})

class ChangeAccumulator:
    """Agrupa cambios locales por tema hasta que merecen un PR.

    Un PR, un tema: mezclar temas se rechaza. Microcambio por debajo del
    umbral (min_lines, configurable) se rechaza: se sigue acumulando.
    """
    def __init__(self, min_lines: int = 20):
        if int(min_lines) < 0:
            raise PRsError("min_lines no puede ser negativo")
        self.min_lines = int(min_lines)
        self._changes = []

    def add(self, change):
        change = Change.from_dict(change)
        if not str(change.tema or "").strip():
            raise PRsError("cambio sin tema: no se puede agrupar")
        self._changes.append(change)
        return change

    def pending_by_topic(self) -> dict:
        grupos = {}
        for change in self._changes:
            grupos.setdefault(change.tema, []).append(change)
        return grupos

    def ready_topics(self) -> list:
        return [tema for tema, cambios in self.pending_by_topic().items()
                if sum(c.lines for c in cambios) >= self.min_lines]

    def propose(self, changes, title: str = "") -> PRDraft:
        """Valida un conjunto suelto: un tema y por encima del umbral."""
        changes = [Change.from_dict(c) for c in changes]
        if not changes:
            raise PRsError("PR sin cambios")
        temas = sorted({c.tema for c in changes})
        if len(temas) > 1:
            raise TemasMezclados(f"un PR, un tema; vienen mezclados: {temas}")
        draft = PRDraft(tema=temas[0], changes=changes,
                        title=title or changes[0].description or temas[0])
        if draft.lines < self.min_lines:
            raise Microcambio(
                f"microcambio: {draft.lines} líneas < umbral {self.min_lines}; "
                "se acumula hasta que merezca PR")
        return draft

    def create_draft(self, tema: str, title: str = "") -> PRDraft:
        cambios = self.pending_by_topic().get(tema)
        if not cambios:
            raise PRsError(f"sin cambios acumulados para el tema {tema}")
        draft = self.propose(cambios, title=title)
        self._changes = [c for c in self._changes if c.tema != tema]
        return draft

# ---------------------------------------------------- revisor a ciegas --
@dataclass
class ReviewBundle:
    """Lo único que ve el revisor: sin sesión creadora, sin autor, sin tarea."""
    diff: str = ""
    render_diff: str = ""
    checks: list = field(default_factory=list)
    memoria: list = field(default_factory=list)

    @classmethod
    def from_pr(cls, pr, memoria=()):
        return cls(diff=pr.diff, render_diff=pr.render_diff,
                   checks=copy.deepcopy(pr.checks), memoria=list(memoria))

@dataclass
class Finding:
    severity: str      # rojo/ámbar
    message: str
    evidence: str = ""

@dataclass
class Verdict:
    color: str         # verde/ámbar/rojo
    findings: list = field(default_factory=list)
    evidence: list = field(default_factory=list)

    @property
    def hallazgos(self):
        return self.findings

_SECRETO = re.compile(
    r"(password|passwd|api[_-]?key|secret|token)\s*[:=]\s*\S+"
    r"|BEGIN [A-Z ]*PRIVATE KEY", re.IGNORECASE)

class BlindReviewer:
    """Veredicto determinista sin modelo. No aprueba ni mergea: no tiene
    cliente gh ni métodos para hacerlo. Adrián decide si revisa a mano."""
    def __init__(self, max_lines: int = 500):
        self.max_lines = int(max_lines)

    def review(self, bundle, memoria=()) -> Verdict:
        if isinstance(bundle, PullRequest):
            bundle = ReviewBundle.from_pr(bundle, memoria=memoria)
        findings, evidence = [], []
        checks = [Check.from_dict(c) for c in bundle.checks]
        for check in checks:
            if check.state == "failure":
                findings.append(Finding("rojo", f"check en rojo: {check.name}",
                                        f"{check.name}: {check.conclusion}"))
            elif check.state == "pending":
                findings.append(Finding("ámbar", f"check pendiente: {check.name}",
                                        f"{check.name}: {check.status}"))
            else:
                evidence.append(f"check verde: {check.name}")
        if not checks:
            findings.append(Finding("ámbar", "sin checks que respalden el PR",
                                    "checks: []"))

        added = [l[1:] for l in bundle.diff.splitlines()
                 if l.startswith("+") and not l.startswith("+++")]
        if not bundle.diff.strip():
            findings.append(Finding("rojo", "sin diff que revisar", "diff vacío"))
        for line in added:
            if _SECRETO.search(line):
                findings.append(Finding("rojo", "posible secreto en el diff",
                                        line.strip()[:120]))
            if re.search(r"\b(TODO|FIXME)\b", line):
                findings.append(Finding("ámbar", "TODO/FIXME nuevo en el diff",
                                        line.strip()[:120]))
        if len(bundle.diff.splitlines()) > self.max_lines:
            findings.append(Finding(
                "ámbar", f"diff grande ({len(bundle.diff.splitlines())} líneas): "
                         "revisar a mano por trozos",
                f"max_lines={self.max_lines}"))

        render = bundle.render_diff or ""
        if re.search(r"\bto destroy\b|will be destroyed", render, re.IGNORECASE):
            findings.append(Finding("ámbar", "el render destruye recursos",
                                    next(l.strip() for l in render.splitlines()
                                         if "destroy" in l.lower())))
        borradas = [l for l in render.splitlines() if l.startswith("- ")]
        if borradas:
            findings.append(Finding("ámbar",
                                    f"el render borra {len(borradas)} línea(s)",
                                    borradas[0].strip()[:120]))

        for nota in bundle.memoria:
            texto = nota.get("text", "") if isinstance(nota, dict) else str(nota)
            m = re.match(r"\s*prohibido:\s*(\S+)", texto, re.IGNORECASE)
            if m and m.group(1) in bundle.diff:
                findings.append(Finding("rojo",
                                        f"la memoria prohíbe tocar {m.group(1)}",
                                        texto.strip()[:120]))

        if any(f.severity == "rojo" for f in findings):
            color = "rojo"
        elif findings:
            color = "ámbar"
        else:
            color = "verde"
        evidence += [f.evidence for f in findings if f.evidence]
        return Verdict(color=color, findings=findings, evidence=evidence)
