"""log_00.py: Logger propio del control de pantalla de Gemini.

Escribe detalle de ventana, capturas, métricas de panel, clics y esperas en
`logs/gemini.log`. Es independiente de los loggers del pipeline y de Telegram.
"""

from __future__ import annotations

import logging
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"

FORMATO = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"
BASE_LOGGER = "gemini_screen_control"


def configurar_logging_gemini(
    nivel: int = logging.DEBUG, consola: bool = False
) -> logging.Logger:
    """Configura el logger raíz de Gemini.

    El archivo `logs/gemini.log` recibe DEBUG por defecto para conservar el
    detalle de capturas, clics y sondeos. `consola=True` duplica esos mensajes
    en stderr, útil para depuración manual.
    """
    LOG_DIR.mkdir(exist_ok=True)
    logger = logging.getLogger(BASE_LOGGER)
    logger.setLevel(nivel)
    logger.propagate = False

    ruta = str(GEMINI_LOG)
    if not any(getattr(handler, "baseFilename", None) == ruta for handler in logger.handlers):
        handler = logging.FileHandler(GEMINI_LOG, encoding="utf-8")
        handler.setLevel(logging.DEBUG)
        handler.setFormatter(logging.Formatter(FORMATO))
        logger.addHandler(handler)

    if consola and not any(
        getattr(handler, "_gemini_consola", False) for handler in logger.handlers
    ):
        consola_handler = logging.StreamHandler()
        consola_handler.setLevel(nivel)
        consola_handler.setFormatter(logging.Formatter(FORMATO))
        consola_handler._gemini_consola = True  # type: ignore[attr-defined]
        logger.addHandler(consola_handler)
    return logger


def logger_gemini(nombre: str = "") -> logging.Logger:
    """Logger hijo que hereda el handler del logger raíz de Gemini."""
    if not nombre:
        return logging.getLogger(BASE_LOGGER)
    return logging.getLogger(f"{BASE_LOGGER}.{nombre}")
