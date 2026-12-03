"""test_process.py: Verificación manual del flujo de automatización Gemini."""

import argparse
import logging
import sys

import adjuntar_archivo_05 as adjuntar
import browser_orchestrator_01 as orchestrator
import chat_selector_03 as chat_selector
import chrome_launcher_02 as launcher
import verificacion_clicks_04 as verificacion

LOGGER = logging.getLogger("binance_orquestador.gemini")


def _imprimir_diagnostico() -> None:
    geometria = launcher.obtener_geometria_pantalla_principal()
    ox, oy = geometria["offset_x"], geometria["offset_y"]
    LOGGER.info(
        "Pantalla principal: %sx%s en offset (+%s+%s).",
        geometria["width"], geometria["height"], ox, oy,
    )
    LOGGER.info("Ventana activa es Chrome/Chromium: %s", verificacion.ventana_activa_es_navegador())
    LOGGER.info("Tema claro detectado: %s", verificacion.tema_claro(ox, oy))
    LOGGER.info("Sidebar expandido: %s", verificacion.sidebar_expandido(ox, oy))
    LOGGER.info("Sección 'Cuadernos' visible: %s", verificacion.cuadernos_visibles(ox, oy))
    LOGGER.info("Cuaderno seleccionado: %s", verificacion.cuaderno_seleccionado(ox, oy))
    LOGGER.info("Título del cuaderno visible: %s", verificacion.titulo_cuaderno_visible(ox, oy))
    LOGGER.info("Conversaciones visibles: %s", verificacion.conversaciones_visibles(ox, oy))
    LOGGER.info("Cuaderno cargado: %s", verificacion.cuaderno_cargado(ox, oy))

    snapshot = adjuntar.buscar_snapshot_bitcoin()
    if snapshot:
        LOGGER.info("Snapshot Bitcoin_*_5.csv detectado: %s", snapshot)
    else:
        LOGGER.info("Snapshot Bitcoin_*_5.csv detectado: ninguno")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - [%(name)s] - %(message)s",
        stream=sys.stdout,
        force=True,
    )

    parser = argparse.ArgumentParser(description="Prueba manual de la automatización de Chrome/Gemini.")
    parser.add_argument("--en-vivo", action="store_true", help="Ejecuta la automatización real (mueve el mouse y hace click).")
    parser.add_argument("--diagnostico", action="store_true", help="Muestra el estado detectado de la UI y termina; ejecútalo con Chrome/Gemini visible.")
    parser.add_argument("--adjuntar", action="store_true", help="Adjunta el snapshot Bitcoin_*_5.csv a la conversación ya abierta, sin relanzar Chrome.")
    args = parser.parse_args()

    cuaderno_x, cuaderno_y = chat_selector.obtener_coordenadas_cuaderno()
    conversacion_x, conversacion_y = chat_selector.obtener_coordenadas_conversacion()
    LOGGER.info(
        "Coordenadas del cuaderno %s: (%s, %s).",
        chat_selector.CUADERNO_OBJETIVO, cuaderno_x, cuaderno_y,
    )
    LOGGER.info(
        "Coordenadas de la conversación: (%s, %s).",
        conversacion_x, conversacion_y,
    )

    if args.diagnostico:
        _imprimir_diagnostico()
        return 0

    if args.adjuntar:
        geometria = launcher.obtener_geometria_pantalla_principal()
        if not adjuntar.adjuntar_archivo_bitcoin(
            offset_x=geometria["offset_x"],
            offset_y=geometria["offset_y"],
        ):
            LOGGER.error("No se pudo adjuntar el snapshot.")
            return 1
        LOGGER.info("Snapshot adjuntado correctamente.")
        return 0

    if not args.en_vivo:
        LOGGER.info("Modo seguro: no se mueve el mouse ni se abre Chrome. Usa --en-vivo para ejecutar.")
        return 0

    if not orchestrator.ejecutar_flujo_browser():
        LOGGER.error("El orquestador de navegador falló en uno de sus pasos.")
        return 1
    LOGGER.info("Flujo completo ejecutado satisfactoriamente.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
