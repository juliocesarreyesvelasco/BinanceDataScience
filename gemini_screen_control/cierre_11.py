"""cierre_11.py: Cierra la ventana de Gemini tras un fallo del flujo.

Lo usa `orchestrator_01.py` cuando el subproceso de `orquestador_00.py` no
termina por sí mismo (timeout del watchdog) y, por tanto, no pudo cerrar
Chrome desde dentro. También sirve para limpiar el escritorio a mano:

    venv/bin/python gemini_screen_control/cierre_11.py
"""

from __future__ import annotations

import logging
import sys

import navegador_01 as navegador
from log_00 import configurar_logging_gemini, logger_gemini

LOGGER = logger_gemini("cierre")


def cerrar() -> int:
    """Cierra las ventanas de Chrome y devuelve 0 si no queda ninguna abierta."""
    cerradas = navegador.cerrar_chrome()
    pendientes = navegador.ventanas_chrome()
    if pendientes:
        LOGGER.error(
            "Quedan %d ventana(s) de Chrome abiertas tras el cierre.",
            len(pendientes),
        )
        return 1
    print(f"[GEMINI] Ventanas de Chrome cerradas: {cerradas}", flush=True)
    return 0


def main() -> int:
    configurar_logging_gemini(logging.INFO)
    try:
        return cerrar()
    except Exception as exc:  # Red de seguridad: nunca deja el flujo sin log.
        LOGGER.exception("No se pudo cerrar Chrome: %s", exc)
        print(f"[ERROR] No se pudo cerrar Chrome: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
