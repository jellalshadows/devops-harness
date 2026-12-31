"""Memoria de errores del harness: guardar cada fallo y recordarlo antes
de una tarea parecida, para no repetirlo.

Backend: Engram (memoria global única) si el binario está disponible;
si no, JSONL local junto a la base de Engram. Sin modelo: la similitud
es solape de tokens, suficiente para inyectar 3 avisos cortos.
"""
import json
import os
import re
import subprocess
import time

STOP = {"de", "la", "el", "en", "y", "a", "los", "del", "se", "las",
        "por", "un", "para", "con", "no", "una", "su", "al", "es",
        "lo", "como", "más", "pero", "sus", "le", "ya", "o", "este",
        "the", "and", "for", "with", "error", "failed", "failure"}


def _tokens(text):
    return {t for t in re.findall(r"[a-záéíóúñ0-9_./-]{3,}", text.lower())
            if t not in STOP}


def _store_path():
    base = os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex-harness")
    return os.path.join(base, "engram", "errores.jsonl")


def record_error(task, error, fix, tags=()):
    """Guarda un fallo con su arreglo. Devuelve la entrada guardada."""
    entry = {"ts": int(time.time()), "task": task, "error": error,
             "fix": fix, "tags": list(tags)}
    path = _store_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    _engram_save(entry)
    return entry


def _engram_save(entry):
    exe = _engram_exe()
    if not exe:
        return False
    text = (f"ERROR harness | tarea: {entry['task']} | fallo: "
            f"{entry['error']} | arreglo: {entry['fix']}")
    try:
        subprocess.run([exe, "save", text], capture_output=True,
                       timeout=10, check=False)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


def _engram_exe():
    for cand in (os.environ.get("ENGRAM_BIN"), "engram"):
        if cand and _which(cand):
            return cand
    return None


def _which(name):
    from shutil import which
    return which(name)


def load_errors():
    path = _store_path()
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def recall(task, limit=3):
    """Errores pasados parecidos a la tarea, más parecidos primero."""
    want = _tokens(task)
    if not want:
        return []
    scored = []
    for entry in load_errors():
        have = _tokens(entry.get("task", "") + " " + entry.get("error", "")
                       + " " + " ".join(entry.get("tags", [])))
        score = len(want & have)
        if score:
            scored.append((score, entry.get("ts", 0), entry))
    scored.sort(key=lambda s: (s[0], s[1]), reverse=True)
    return [e for _, _, e in scored[:limit]]


def inject(task, limit=3):
    """Bloque corto para anteponer a la tarea; vacío si no hay nada."""
    hits = recall(task, limit)
    if not hits:
        return ""
    lines = ["Errores pasados en tareas parecidas (no repetir):"]
    for e in hits:
        lines.append(f"- {e['error']} → arreglo: {e['fix']}")
    return "\n".join(lines)
