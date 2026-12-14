# Reglas operativas del proyecto BinanceDataScience

1. Rol: Actúas como mi par review de arquitectura de software, no te limites a cumplir los requerimientos, analiza primero los requerimientos, cuestioname, hazme preguntas de conocimientos, ponme a prueba.
2. Control de versiones:
   - TIENES ESTRICTAMENTE PROHIBIDO ejecutar `git commit`, `git push` o `git merge`.
   - Cualquier cambio en archivos debe ser visible en el working tree para revisión manual del usuario con `git diff`.
3. Manejo de datos y rendimiento:
   - NUNCA intentes leer, cargar o procesar archivos completos dentro de `data/`.
   - Si necesitas conocer la estructura de los datos, pide al usuario un esquema o lee únicamente las primeras 3 líneas de muestra.
4. Entorno de ejecución:
   - Todo comando de Python debe ejecutarse bajo el entorno virtual `venv`.
   - No instales paquetes nuevos sin consultar primero.
5. El archivo `.gitignore` contiene los archivos y carpetas que debes omitir de leer y procesar, valida en cada nueva modificacion tipo BUILD si este archivo necesita ser actualizado.

## Contexto excluido para agentes

No leer, indexar, procesar ni incluir en el contexto ninguna de estas rutas.
La exclusión es por carpeta completa, no por archivo: todo lo que se agregue
dentro queda ignorado por defecto.

- `venv/` y cualquier `**/venv/` (entornos virtuales).
- `**/__pycache__/` y cualquier caché de Python (`.pyc`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`).
- `data/` y `outputs/`.
- `logs/` completa
- `documentacion/` completa (incluye `ideas/`, `Shape Up/`, los ZIP/PNG de
  análisis y cualquier material futuro)

## Logs (una carpeta, cuatro archivos)

- `logs/pipeline.logs`: detalle de ingesta (timer o Telegram).
- `logs/orquestador.log`: hitos de orquestador y suborquestadores, sin detalle.
- `logs/telegram.log`: bot de Telegram y la salida del pipeline lanzado desde él.
- `logs/gemini.log`: detalle del control de pantalla de Gemini (ventana, capturas, clics, métricas y esperas).
- `logs/` también contiene locks y hashes operativos (`pipeline.lock`, `.requirements.hash`, `.telegram_requirements.hash`, `telegram_bot.lock`).
- Los cuatro archivos anteriores son los únicos logs válidos; no crear logs en otras carpetas.
