"""log_00.py: Logger propio del control de pantalla de Gemini.

Escribe los hitos del flujo en `logs/gemini.log`; el detalle de ventana,
métricas, clics y esperas queda en DEBUG. Es independiente de los loggers del
pipeline y de Telegram.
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

    El archivo `logs/gemini.log` recibe INFO por defecto para conservar solo
    hitos. `consola=True` duplica también los mensajes DEBUG en stderr, útil
    para depuración manual.
    """
    LOG_DIR.mkdir(exist_ok=True)
    logger = logging.getLogger(BASE_LOGGER)
    logger.setLevel(nivel)
    logger.propagate = False

    ruta = str(GEMINI_LOG)
    for handler in logger.handlers:
        if getattr(handler, "baseFilename", None) == ruta:
            handler.setLevel(logging.INFO)
            break
    else:
        handler = logging.FileHandler(GEMINI_LOG, encoding="utf-8")
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter(FORMATO))
        logger.addHandler(handler)

    consola_handler = next(
        (
            handler
            for handler in logger.handlers
            if getattr(handler, "_gemini_consola", False)
        ),
        None,
    )
    if consola and consola_handler is None:
        consola_handler = logging.StreamHandler()
        consola_handler.setFormatter(logging.Formatter(FORMATO))
        consola_handler._gemini_consola = True  # type: ignore[attr-defined]
        logger.addHandler(consola_handler)
    if consola_handler is not None:
        # En consola sí se muestra el detalle si se invoca con --debug.
        consola_handler.setLevel(logging.DEBUG if consola else nivel)
    return logger


def logger_gemini(nombre: str = "") -> logging.Logger:
    """Logger hijo que hereda el handler del logger raíz de Gemini."""
    if not nombre:
        return logging.getLogger(BASE_LOGGER)
    return logging.getLogger(f"{BASE_LOGGER}.{nombre}")
