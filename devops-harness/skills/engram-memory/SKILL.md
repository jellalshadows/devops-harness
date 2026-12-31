---
name: engram-memory
description: Memoria global única del harness DevOps con Engram. Usar antes de repetir trabajo y al cerrar decisiones.
---

# Memoria global (Engram)

Una sola base para todo. Sin memoria por proyecto.
- Antes de trabajar: buscar en memoria lo relacionado.
- Al decidir o fallar: guardar decisión/error con etiquetas (chart, herramienta, entorno).
- Búsqueda global por defecto; filtrar por etiqueta solo si sobra ruido.
- Nunca guardar secretos ni datos del trabajo sin marca explícita.
- Memoria de errores (`errors.py`): al fallar algo, `record_error(tarea, fallo, arreglo)`; antes de una tarea, `inject(tarea)` y anteponer el bloque si no está vacío. Sin excepciones: fallo no guardado = fallo que se repite.
