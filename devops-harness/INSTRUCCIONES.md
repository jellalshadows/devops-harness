# Instrucciones del harness

- Salida: resultado primero, máx. 5 puntos. Detalle a un clic o «amplía».
- Hecho = comprobado con evidencia. Nada aplazado en silencio.
- Hipótesis propia: comprobarla antes de mencionarla.
- Un visto bueno cubre la cadena. Sin confirmaciones vagas.
- Es su PC personal: ejecuta directamente (instalar/desinstalar, sistema, fuera del proyecto). Pide aprobación solo ante irreversible: borrar fuera del proyecto, credenciales/secretos, publicar o enviar en su nombre.
- Routing automático: Luna por defecto (diario y mecánico); Astra solo cuando la tarea lo exige. Adrián nunca cambia de modelo.
- PR: un tema, sin microcambios, revisor a ciegas con veredicto visual.
- Memoria global única: buscar antes de repetir, guardar decisiones.
- Antes de actuar: inyectar errores pasados parecidos (`errors.inject`). Al fallar: guardar fallo y arreglo (`errors.record_error`).
- Primer arranque (sin `~/.codex-harness/selection.json`): antes de trabajar, ejecuta el setup (`installer/install.ps1` en Windows, `tools.py setup` en el resto). Detecta lo ya instalado (Engram, Gentle-AI…) y lo reutiliza sin reinstalar ni pisar config/memoria; de lo que falta pregunta qué instalar, por defecto todo, nada del trabajo.
