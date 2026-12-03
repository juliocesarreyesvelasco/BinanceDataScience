"""chat_selector_03.py: Navegación por la UI de Gemini con verificación de pantalla."""

from __future__ import annotations

import logging
import os
import time

import verificacion_clicks_04 as verificacion

LOGGER = logging.getLogger("binance_orquestador.gemini")

# Coordenadas relativas por defecto, calibradas para 1920x1080 maximizado.
COORD_CUADERNO_X = 143
COORD_CUADERNO_Y = 430
COORD_CONVERSACION_X = 1000
COORD_CONVERSACION_Y = 688
COORD_EXPANDIR_X = 30
COORD_EXPANDIR_Y = 115
COORD_EXPANDIR_ALTERNATIVA = (264, 115)
PUNTO_NEUTRO = (1880, 60)

CUADERNO_OBJETIVO = "TradingBitcoin"
CONVERSACION_OBJETIVO = (
    "Análisis Integral de Estructura de Liquidación (Long Squeeze) "
    "y Microestructura de Reversión..."
)

INTENTOS_CLICK = 2


def _coord_env(nombre: str, defecto: int) -> int:
    valor = os.getenv(nombre)
    if valor is None:
        return defecto
    try:
        return max(0, int(valor))
    except ValueError:
        LOGGER.warning("Valor inválido en %s=%r; se usa %s.", nombre, valor, defecto)
        return defecto


def obtener_coordenadas_cuaderno() -> tuple[int, int]:
    """Devuelve la posición relativa del cuaderno TradingBitcoin."""
    return (
        _coord_env("GEMINI_CUADERNO_X", COORD_CUADERNO_X),
        _coord_env("GEMINI_CUADERNO_Y", COORD_CUADERNO_Y),
    )


def obtener_coordenadas_conversacion() -> tuple[int, int]:
    """Devuelve la posición relativa de la conversación objetivo."""
    return (
        _coord_env("GEMINI_CONVERSACION_X", COORD_CONVERSACION_X),
        _coord_env("GEMINI_CONVERSACION_Y", COORD_CONVERSACION_Y),
    )


def obtener_posiciones_expandir() -> list[tuple[int, int]]:
    """Posiciones candidatas del botón que expande el sidebar."""
    principal = (
        _coord_env("GEMINI_EXPANDIR_X", COORD_EXPANDIR_X),
        _coord_env("GEMINI_EXPANDIR_Y", COORD_EXPANDIR_Y),
    )
    posiciones = [principal]
    if COORD_EXPANDIR_ALTERNATIVA != principal:
        posiciones.append(COORD_EXPANDIR_ALTERNATIVA)
    return posiciones


def _click_en(
    coordenadas: tuple[int, int],
    offset_x: int,
    offset_y: int,
    delay_espera: float,
    descripcion: str,
) -> None:
    """Espera a que la UI se estabilice y hace click en una coordenada relativa."""
    import pyautogui

    if not verificacion.ventana_activa_es_navegador():
        raise RuntimeError(
            "La ventana activa no es Chrome/Chromium; se aborta el clic "
            "para no pulsar otra aplicación."
        )

    rel_x, rel_y = coordenadas
    destino_x = offset_x + rel_x
    destino_y = offset_y + rel_y

    ancho, alto = pyautogui.size()
    if not (0 <= destino_x < ancho and 0 <= destino_y < alto):
        raise ValueError(
            f"Coordenada ({destino_x}, {destino_y}) fuera de pantalla {ancho}x{alto}."
        )
    if (ancho, alto) != (1920, 1080):
        LOGGER.warning(
            "Resolución %sx%s distinta de 1920x1080; recalibra las coordenadas.", ancho, alto
        )

    LOGGER.info("Esperando %.1f s antes de pulsar: %s", delay_espera, descripcion)
    time.sleep(delay_espera)
    LOGGER.info("Desplazando cursor a (%s, %s) para pulsar: %s", destino_x, destino_y, descripcion)
    pyautogui.moveTo(destino_x, destino_y, duration=0.8)
    time.sleep(0.2)
    pyautogui.click()
    LOGGER.info("Click ejecutado: %s", descripcion)


def _alejar_cursor(offset_x: int = 0, offset_y: int = 0) -> None:
    """Aleja el mouse para que el hover no contamine la verificación por píxeles."""
    import pyautogui

    ancho, alto = pyautogui.size()
    destino_x = min(max(offset_x + PUNTO_NEUTRO[0], 0), ancho - 1)
    destino_y = min(max(offset_y + PUNTO_NEUTRO[1], 0), alto - 1)
    pyautogui.moveTo(destino_x, destino_y, duration=0.2)


def asegurar_sidebar_expandido(offset_x: int = 0, offset_y: int = 0) -> bool:
    """Verifica el sidebar y, si está colapsado, intenta expandirlo."""
    if verificacion.sidebar_expandido(offset_x, offset_y):
        LOGGER.info("Sidebar ya expandido.")
        return True

    LOGGER.warning("Sidebar colapsado; se intentará expandir.")
    for rel_x, rel_y in obtener_posiciones_expandir():
        _click_en(
            (rel_x, rel_y),
            offset_x,
            offset_y,
            0.4,
            "el botón de expandir sidebar",
        )
        _alejar_cursor(offset_x, offset_y)
        if verificacion.esperar_condicion(
            lambda: verificacion.sidebar_expandido(offset_x, offset_y),
            timeout=2.5,
            intervalo=0.25,
        ):
            LOGGER.info("Sidebar expandido con (%s, %s).", offset_x + rel_x, offset_y + rel_y)
            return True
        LOGGER.warning(
            "El clic en (%s, %s) no expandió el sidebar.", offset_x + rel_x, offset_y + rel_y
        )
    return False


def click_cuaderno_trading_bitcoin(
    offset_x: int = 0, offset_y: int = 0, timeout: float = 10.0
) -> bool:
    """Abre el cuaderno TradingBitcoin y verifica que la página haya cargado."""
    if not verificacion.tema_claro(offset_x, offset_y):
        LOGGER.error(
            "La UI de Gemini no parece estar en tema claro; "
            "la verificación por píxeles requiere recalibrar los umbrales."
        )
        return False

    if not asegurar_sidebar_expandido(offset_x, offset_y):
        LOGGER.error("No se pudo expandir el sidebar; se aborta el clic del cuaderno.")
        return False

    if not verificacion.cuadernos_visibles(offset_x, offset_y):
        LOGGER.warning(
            "La sección 'Cuadernos' no está a la vista; el sidebar podría estar desplazado."
        )

    for intento in range(1, INTENTOS_CLICK + 1):
        LOGGER.info("Intento %d: clic en el cuaderno %s.", intento, CUADERNO_OBJETIVO)
        _click_en(
            obtener_coordenadas_cuaderno(),
            offset_x,
            offset_y,
            0.8,
            f"el cuaderno {CUADERNO_OBJETIVO}",
        )
        _alejar_cursor(offset_x, offset_y)

        if verificacion.esperar_condicion(
            lambda: verificacion.cuaderno_cargado(offset_x, offset_y), timeout=timeout
        ):
            LOGGER.info("Cuaderno %s cargado y verificado.", CUADERNO_OBJETIVO)
            return True

        LOGGER.warning("No se confirmó la carga del cuaderno (intento %d).", intento)
        if not verificacion.sidebar_expandido(offset_x, offset_y):
            LOGGER.warning("El sidebar se colapsó; se reintenta expandirlo.")
            if not asegurar_sidebar_expandido(offset_x, offset_y):
                return False

    LOGGER.error("El clic en el cuaderno no acertó tras %d intentos.", INTENTOS_CLICK)
    return False


def _esperar_navegacion(antes, offset_x: int, offset_y: int, timeout: float) -> bool:
    """Espera un cambio persistente en el panel principal tras el clic."""
    inicio = time.time()
    while time.time() - inicio < timeout:
        time.sleep(0.4)
        actual = verificacion.capturar_region(verificacion.REGION_CONTENIDO_PRINCIPAL, offset_x, offset_y)
        if verificacion.fraccion_cambiada(antes, actual) > verificacion.UMBRAL_CAMBIO:
            # Confirmar que el cambio persiste y no es solo un ripple del clic.
            time.sleep(0.8)
            confirmacion = verificacion.capturar_region(
                verificacion.REGION_CONTENIDO_PRINCIPAL, offset_x, offset_y
            )
            if verificacion.fraccion_cambiada(antes, confirmacion) > verificacion.UMBRAL_CAMBIO:
                return True
    return False


def click_conversacion_objetivo(
    offset_x: int = 0, offset_y: int = 0, timeout: float = 10.0
) -> bool:
    """Abre la conversación objetivo y verifica que el panel haya cambiado."""
    for intento in range(1, INTENTOS_CLICK + 1):
        time.sleep(0.8)
        antes = verificacion.capturar_region(
            verificacion.REGION_CONTENIDO_PRINCIPAL, offset_x, offset_y
        )
        LOGGER.info("Intento %d: clic en la conversación objetivo.", intento)
        _click_en(
            obtener_coordenadas_conversacion(),
            offset_x,
            offset_y,
            0.6,
            f"la conversación {CONVERSACION_OBJETIVO}",
        )
        _alejar_cursor(offset_x, offset_y)

        if _esperar_navegacion(antes, offset_x, offset_y, timeout):
            LOGGER.info("Conversación abierta y verificada.")
            return True

        LOGGER.warning("No se detectó navegación tras el clic (intento %d).", intento)

    LOGGER.error("El clic en la conversación no acertó tras %d intentos.", INTENTOS_CLICK)
    return False
