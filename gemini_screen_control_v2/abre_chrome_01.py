"""abre_chrome_01.py: Abre Google Chrome desde el menú de aplicaciones.

Acción única: pulsar la tecla Windows, escribir "chrome" y pulsar Enter.

No valida si Chrome llegó a abrirse ni qué página muestra; de eso se encarga
`validacion_chrome_gemini_02.py`. Un código 0 significa solo que la secuencia
de teclas se pudo ejecutar.

Uso:
    venv/bin/python gemini_screen_control_v2/abre_chrome_01.py [--debug]

Códigos de salida:
- 0: la secuencia de apertura se ejecutó.
- 1: el entorno gráfico no está disponible (DISPLAY/PyAutoGUI).
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.abre_chrome"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

TECLA_MENU_INICIO = "win"
BUSQUEDA_CHROME = "chrome"
ESPERA_MENU_INICIO_S = 1.0
ESPERA_BUSQUEDA_S = 1.0
INTERVALO_TECLADO_S = 0.05
PAUSA_PYAUTOGUI_S = 0.15

EXIT_OK = 0
EXIT_ENTORNO = 1

LOGGER = logging.getLogger(LOGGER_BASE)


def _configurar_logging(nivel: int, consola: bool) -> None:
    """Escribe `logs/gemini.log`; con `consola` duplica el detalle en stderr."""
    LOG_DIR.mkdir(exist_ok=True)
    logger_raiz = logging.getLogger("gemini_screen_control_v2")
    logger_raiz.setLevel(logging.DEBUG)
    logger_raiz.propagate = False

    ruta = str(GEMINI_LOG)
    archivo = next(
        (
            handler
            for handler in logger_raiz.handlers
            if getattr(handler, "baseFilename", None) == ruta
        ),
        None,
    )
    if archivo is None:
        archivo = logging.FileHandler(GEMINI_LOG, encoding="utf-8")
        archivo.setFormatter(logging.Formatter(FORMATO_LOG))
        logger_raiz.addHandler(archivo)
    archivo.setLevel(logging.INFO)

    if consola and not any(
        getattr(handler, "_consola_v2", False) for handler in logger_raiz.handlers
    ):
        consola_handler = logging.StreamHandler()
        consola_handler.setFormatter(logging.Formatter(FORMATO_LOG))
        consola_handler._consola_v2 = True  # type: ignore[attr-defined]
        consola_handler.setLevel(logging.DEBUG)
        logger_raiz.addHandler(consola_handler)

    LOGGER.setLevel(nivel)


def _pyautogui():
    """Importa PyAutoGUI con un mensaje claro si no hay sesión gráfica."""
    try:
        import pyautogui
    except Exception as exc:  # PyAutoGUI falla con KeyError si no hay DISPLAY.
        raise RuntimeError(
            "PyAutoGUI no pudo inicializarse. Verifica DISPLAY/XAUTHORITY y que "
            "la sesión gráfica X11 esté activa."
        ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = PAUSA_PYAUTOGUI_S
    return pyautogui


def abrir_chrome() -> int:
    """Pulsa la tecla Windows, escribe "chrome" y confirma con Enter."""
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    pyautogui = _pyautogui()
    inicio = time.perf_counter()

    LOGGER.debug("Pulsando la tecla Windows (%s).", TECLA_MENU_INICIO)
    pyautogui.press(TECLA_MENU_INICIO)
    time.sleep(ESPERA_MENU_INICIO_S)

    LOGGER.debug("Escribiendo la búsqueda: %r.", BUSQUEDA_CHROME)
    pyautogui.write(BUSQUEDA_CHROME, interval=INTERVALO_TECLADO_S)
    time.sleep(ESPERA_BUSQUEDA_S)

    LOGGER.debug("Pulsando Enter para abrir Chrome.")
    pyautogui.press("enter")

    LOGGER.info(
        "Secuencia de apertura enviada: tecla=%s busqueda=%r enter=si duracion_s=%.2f.",
        TECLA_MENU_INICIO,
        BUSQUEDA_CHROME,
        time.perf_counter() - inicio,
    )
    print(
        f"[ABRE_CHROME] Secuencia enviada: {TECLA_MENU_INICIO} -> "
        f"{BUSQUEDA_CHROME} -> enter",
        flush=True,
    )
    return EXIT_OK


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Abre Chrome con la tecla Windows, la búsqueda y Enter."
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica los mensajes DEBUG del módulo en stderr.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== abre_chrome: pid=%s display=%s =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
    )
    try:
        return abrir_chrome()
    except Exception as exc:
        LOGGER.exception("No se pudo abrir Chrome: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO


if __name__ == "__main__":
    raise SystemExit(main())
