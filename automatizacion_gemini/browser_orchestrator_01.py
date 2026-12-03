"""browser_orchestrator_01.py: Orquestador UI general para Gemini."""

import logging
import sys

import adjuntar_archivo_05 as adjuntar
import chat_selector_03 as chat_selector
import chrome_launcher_02 as launcher

LOGGER = logging.getLogger("binance_orquestador.gemini")


def ejecutar_flujo_browser() -> bool:
    """Ejecuta los pasos de automatización UI en orden secuencial."""
    LOGGER.info("=== INICIANDO FLUJO DE NAVEGADOR ===")

    LOGGER.info(">> [PASO 1] Lanzando y maximizando Google Chrome...")
    win_id, pantalla = launcher.abrir_y_maximizar_chrome()
    if not win_id:
        LOGGER.error("Fallo en Paso 1: no se pudo preparar la ventana.")
        return False

    LOGGER.info(">> [PASO 2] Abriendo el cuaderno %s...", chat_selector.CUADERNO_OBJETIVO)
    try:
        if not chat_selector.click_cuaderno_trading_bitcoin(
            offset_x=pantalla["offset_x"],
            offset_y=pantalla["offset_y"],
        ):
            LOGGER.error("Fallo en Paso 2: el clic no se confirmó en pantalla.")
            return False
    except Exception as e:
        LOGGER.error("Fallo en Paso 2: %s", e)
        return False

    LOGGER.info(">> [PASO 3] Abriendo la conversación de análisis...")
    try:
        if not chat_selector.click_conversacion_objetivo(
            offset_x=pantalla["offset_x"],
            offset_y=pantalla["offset_y"],
        ):
            LOGGER.error("Fallo en Paso 3: el clic no se confirmó en pantalla.")
            return False
    except Exception as e:
        LOGGER.error("Fallo en Paso 3: %s", e)
        return False

    LOGGER.info(">> [PASO 4] Adjuntando el snapshot Bitcoin_*_5.csv...")
    try:
        if not adjuntar.adjuntar_archivo_bitcoin(
            offset_x=pantalla["offset_x"],
            offset_y=pantalla["offset_y"],
        ):
            LOGGER.error("Fallo en Paso 4: no se pudo adjuntar el snapshot.")
            return False
    except Exception as e:
        LOGGER.error("Fallo en Paso 4: %s", e)
        return False

    LOGGER.info("=== FLUJO DE NAVEGADOR COMPLETADO CON ÉXITO ===")
    return True


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - [%(name)s] - %(message)s",
        stream=sys.stdout,
        force=True,
    )
    sys.exit(0 if ejecutar_flujo_browser() else 1)
