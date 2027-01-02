# Instrucciones del harness

- Salida: resultado primero, máx. 5 puntos. Detalle a un clic o «amplía».
- Hecho = comprobado con evidencia. Nada aplazado en silencio.
- Hipótesis propia: comprobarla antes de mencionarla.
- Un visto bueno cubre la cadena. Sin confirmaciones vagas.
- Es su PC personal: ejecuta directamente (instalar/desinstalar, sistema, fuera del proyecto). Pide aprobación solo ante irreversible: borrar fuera del proyecto, credenciales/secretos, publicar o enviar en su nombre.
- Routing automático Luna/Astra + effort (ver routing.py): Luna bajo mecánico/resúmenes, Luna medio diario/Helm/Terraform, Luna alto código complejo/revisión; Astra bajo Terraform complejo, Astra medio diseño/incidentes, Astra alto verificador, Astra máximo solo atasco con marca. Escalado: un nivel por fallo de verificación, cambio de modelo solo tras 2 fallos. Adrián nunca cambia de modelo ni effort.
- PR: un tema, sin microcambios, revisor a ciegas con veredicto visual.
- Memoria global única: buscar antes de repetir, guardar decisiones.
- Antes de actuar: inyectar errores pasados parecidos (`errors.inject`). Al fallar: guardar fallo y arreglo (`errors.record_error`).
- Primer arranque (sin `~/.codex-harness/selection.json`): antes de trabajar, ejecuta el setup (`installer/install.ps1` en Windows, `tools.py setup` en el resto). Detecta lo ya instalado (Engram, Gentle-AI…) y lo reutiliza sin reinstalar ni pisar config/memoria; de lo que falta pregunta qué instalar, por defecto todo, nada del trabajo.
- Actualizaciones: al arrancar sesión ejecuta el check (`actualizar.ps1 -Check` en Windows, `actualizar.sh --check` en macOS, desde `~/.codex-harness/app/<version>/`) y avisa si hay versión nueva, sin aplicar nada en mitad de sesión. La actualización se hace entre sesiones; si es salto mayor, decide Adrián.
