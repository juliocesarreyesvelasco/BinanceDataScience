"""configuracion_logs_00.py: Destinos de logging del proyecto (una carpeta, cuatro logs).

- pipeline.logs: hitos de ingesta y exportación; el detalle queda en DEBUG.
- orquestador.log: hitos de orquestadores y del launcher.
- telegram.log: bot y ejecución lanzada desde Telegram.
- gemini.log: control de pantalla de Gemini (gestionado por
  `gemini_screen_control_v2/`).
"""

from __future__ import annotations

import logging
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
PIPELINE_LOG = LOG_DIR / "pipeline.logs"
ORQUESTADOR_LOG = LOG_DIR / "orquestador.log"
TELEGRAM_LOG = LOG_DIR / "telegram.log"

FORMATO = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"


def _archivo(ruta: Path, nivel: int, formato: str = FORMATO) -> logging.FileHandler:
    LOG_DIR.mkdir(exist_ok=True)
    handler = logging.FileHandler(ruta, encoding="utf-8")
    handler.setLevel(nivel)
    handler.setFormatter(logging.Formatter(formato))
    return handler


def configurar_logger(nombre: str, ruta: Path, nivel: int = logging.DEBUG) -> logging.Logger:
    """Devuelve un logger con archivo propio, sin duplicar handlers ni propagar."""
    logger = logging.getLogger(nombre)
    logger.setLevel(nivel)
    logger.propagate = False
    if not any(getattr(h, "baseFilename", None) == str(ruta) for h in logger.handlers):
        logger.addHandler(_archivo(ruta, nivel))
    return logger


def logger_ingesta() -> logging.Logger:
    """Logger de hitos y detalle del ETL (independiente del de orquestación)."""
    return configurar_logger("binance_orquestador", PIPELINE_LOG, logging.DEBUG)


def logger_orquestador() -> logging.Logger:
    """Logger detallado del orquestador principal."""
    return configurar_logger("orquestador", ORQUESTADOR_LOG, logging.DEBUG)