"""orchestrator_01.py: Orquestador maestro del pipeline de datos."""

import argparse
import logging
import os
import sys
from pathlib import Path

BASE_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(BASE_DIR, "data_ingestion"))

import ingestion_orchestrator_01 as etl_pipeline

LOG_DIR = BASE_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)


def setup_master_logger():
    """Configura el logger raíz una sola vez; los módulos solo se cuelgan de él."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - [%(name)s] - %(message)s",
        stream=sys.stdout,
        force=True,
    )
    return logging.getLogger("master_orchestrator")


def main():
    parser = argparse.ArgumentParser(description="Orquestador maestro del pipeline Binance")
    parser.add_argument("--symbols", nargs="+", default=None, help="Símbolos a procesar")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directorio base de datos (por defecto outputs/data)",
    )
    parser.add_argument(
        "--sin-export",
        dest="exportar",
        action="store_false",
        help="Desactivar exportación",
    )
    args = parser.parse_args()

    logger = setup_master_logger()
    logger.info("=== INICIANDO ORQUESTADOR MAESTRO ===")

    try:
        exito_ingesta = etl_pipeline.ejecutar_pipeline(
            symbols=args.symbols,
            data_dir=args.data_dir,
            exportar=args.exportar,
            logger=logger,
        )
    except Exception as e:
        logger.exception(f"Error crítico en el pipeline de datos: {e}")
        exito_ingesta = False

    if not exito_ingesta:
        logger.error("La ingesta falló o no procesó datos. Abortando.")
        sys.exit(1)

    logger.info("=== FLUJO MAESTRO COMPLETADO CON ÉXITO ===")


if __name__ == "__main__":
    main()
