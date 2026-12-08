"""orchestrator_01.py: Orquestador maestro del pipeline de datos."""

import argparse
import os
import sys
from pathlib import Path

BASE_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(BASE_DIR, "data_ingestion"))

import ingestion_orchestrator_01 as etl_pipeline
from log_config_00 import logger_ingesta, logger_orquestador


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

    hitos = logger_orquestador()
    etl_logger = logger_ingesta()

    hitos.info("=== INICIO DE PIPELINE: símbolos=%s ===", args.symbols or "todos")

    try:
        exito_ingesta = etl_pipeline.ejecutar_pipeline(
            symbols=args.symbols,
            data_dir=args.data_dir,
            exportar=args.exportar,
            logger=etl_logger,
        )
    except Exception as e:
        hitos.exception(f"Error crítico en el pipeline de datos: {e}")
        etl_logger.exception(f"Error crítico en el pipeline de datos: {e}")
        exito_ingesta = False

    if not exito_ingesta:
        hitos.error("La ingesta falló o no procesó datos. Abortando.")
        sys.exit(1)

    hitos.info("=== FIN DE PIPELINE: éxito ===")


if __name__ == "__main__":
    main()