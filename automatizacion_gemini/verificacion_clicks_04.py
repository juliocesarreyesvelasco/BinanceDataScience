"""verificacion_clicks_04.py: Captura y verificación del estado de la UI vía X11."""

import logging
import time

import numpy as np

LOGGER = logging.getLogger("binance_orquestador.gemini")

# Regiones relativas calibradas para 1920x1080, Chrome maximizado y zoom 100 %.
REGION_TOGGLE_SIDEBAR = (250, 100, 28, 28)
REGION_ETIQUETA_CUADERNOS = (14, 358, 90, 18)
REGION_FILA_CUADERNO = (180, 418, 90, 26)
REGION_TITULO_CUADERNO = (748, 468, 210, 36)
REGION_ETIQUETA_CONVERSACIONES = (765, 633, 195, 15)
REGION_CONTENIDO_PRINCIPAL = (700, 90, 1200, 570)

UMBRAL_OSCURO = 150
UMBRAL_FONDO_CLARO = 180
UMBRAL_TOGGLE = 8
UMBRAL_CUADERNOS = 40
UMBRAL_TITULO = 300
UMBRAL_ETIQUETA = 150
UMBRAL_CAMBIO = 0.01

_display = None


def _obtener_display():
    """Devuelve una conexión X11 reutilizable."""
    global _display
    if _display is None:
        from Xlib import display

        _display = display.Display()
    return _display


def capturar_region(
    region: tuple[int, int, int, int], offset_x: int = 0, offset_y: int = 0
) -> np.ndarray:
    """Captura una región (x, y, ancho, alto) y devuelve un array RGB."""
    from Xlib import X

    x, y, ancho, alto = region
    x += offset_x
    y += offset_y

    display = _obtener_display()
    root = display.screen().root
    geometria = root.get_geometry()
    if x < 0 or y < 0 or x + ancho > geometria.width or y + alto > geometria.height:
        raise ValueError(
            f"Región ({x}, {y}, {ancho}, {alto}) fuera de pantalla "
            f"{geometria.width}x{geometria.height}."
        )

    imagen = root.get_image(x, y, ancho, alto, X.ZPixmap, 0xffffffff)
    datos = np.frombuffer(imagen.data, dtype=np.uint8).reshape(alto, ancho, 4)
    # X11 depth 24 LSBFirst entrega los bytes en orden B, G, R, X.
    return datos[:, :, [2, 1, 0]].copy()


def _luminancia(region: np.ndarray) -> np.ndarray:
    return 0.299 * region[:, :, 0] + 0.587 * region[:, :, 1] + 0.114 * region[:, :, 2]


def _contar_oscuros(region: np.ndarray, umbral: int = UMBRAL_OSCURO) -> int:
    return int((_luminancia(region) < umbral).sum())


def _es_fondo_claro(region: np.ndarray) -> bool:
    """Descarta capturas de pantallas oscuras o de otra aplicación."""
    return float(_luminancia(region).mean()) > UMBRAL_FONDO_CLARO


def ventana_activa_es_navegador() -> bool:
    """Comprueba que la ventana activa sea Chrome/Chromium antes de simular clics."""
    try:
        from Xlib import X

        display = _obtener_display()
        root = display.screen().root
        atomo = display.intern_atom("_NET_ACTIVE_WINDOW")
        prop = root.get_full_property(atomo, X.AnyPropertyType)
        if not prop or not prop.value:
            return False
        ventana = display.create_resource_object("window", int(prop.value[0]))
        titulo = ventana.get_wm_name() or ""
        if not titulo:
            atomo_nombre = display.intern_atom("_NET_WM_NAME")
            prop_nombre = ventana.get_full_property(
                atomo_nombre, display.intern_atom("UTF8_STRING")
            )
            if prop_nombre and prop_nombre.value:
                valor = prop_nombre.value
                if isinstance(valor, bytes):
                    titulo = valor.decode("utf-8", errors="replace")
                else:
                    titulo = str(valor)
        titulo = titulo.lower()
        clase = tuple(str(c).lower() for c in (ventana.get_wm_class() or ()))
    except Exception as e:
        LOGGER.warning("No se pudo consultar la ventana activa: %s", e)
        return False

    if "google chrome" in titulo or "chromium" in titulo:
        return True
    return any("chrome" in c or "chromium" in c for c in clase)


def tema_claro(offset_x: int = 0, offset_y: int = 0) -> bool:
    """La calibración de píxeles asume el tema claro de Gemini."""
    region = capturar_region(REGION_TOGGLE_SIDEBAR, offset_x, offset_y)
    return _es_fondo_claro(region)


def sidebar_expandido(offset_x: int = 0, offset_y: int = 0) -> bool:
    """El icono de colapsar solo existe cuando el sidebar está abierto."""
    region = capturar_region(REGION_TOGGLE_SIDEBAR, offset_x, offset_y)
    return _es_fondo_claro(region) and _contar_oscuros(region) > UMBRAL_TOGGLE


def cuadernos_visibles(offset_x: int = 0, offset_y: int = 0) -> bool:
    """La etiqueta 'Cuadernos' indica que la sección está a la vista."""
    region = capturar_region(REGION_ETIQUETA_CUADERNOS, offset_x, offset_y)
    return _es_fondo_claro(region) and _contar_oscuros(region) > UMBRAL_CUADERNOS


def cuaderno_seleccionado(offset_x: int = 0, offset_y: int = 0) -> bool:
    """La fila TradingBitcoin se pinta gris cuando está activa."""
    region = capturar_region(REGION_FILA_CUADERNO, offset_x, offset_y)
    media = region.reshape(-1, 3).mean(axis=0)
    return 230.0 <= media[0] <= 249.0 and float(media.max() - media.min()) < 8.0


def titulo_cuaderno_visible(offset_x: int = 0, offset_y: int = 0) -> bool:
    """El título grande 'TradingBitcoin' aparece en el panel principal."""
    region = capturar_region(REGION_TITULO_CUADERNO, offset_x, offset_y)
    return _es_fondo_claro(region) and _contar_oscuros(region) > UMBRAL_TITULO


def conversaciones_visibles(offset_x: int = 0, offset_y: int = 0) -> bool:
    """La etiqueta 'Conversaciones anteriores' aparece bajo el prompt."""
    region = capturar_region(REGION_ETIQUETA_CONVERSACIONES, offset_x, offset_y)
    return _es_fondo_claro(region) and _contar_oscuros(region) > UMBRAL_ETIQUETA


def cuaderno_cargado(offset_x: int = 0, offset_y: int = 0) -> bool:
    """El cuaderno TradingBitcoin está abierto y con la lista renderizada."""
    return (
        sidebar_expandido(offset_x, offset_y)
        and cuaderno_seleccionado(offset_x, offset_y)
        and titulo_cuaderno_visible(offset_x, offset_y)
        and conversaciones_visibles(offset_x, offset_y)
    )


def fraccion_cambiada(antes: np.ndarray, despues: np.ndarray, umbral: int = 25) -> float:
    """Proporción de píxeles cuya luminancia cambió más de `umbral`."""
    if antes.shape != despues.shape:
        raise ValueError("Las capturas deben tener la misma forma.")
    return float((np.abs(_luminancia(antes) - _luminancia(despues)) > umbral).mean())


def esperar_condicion(predicado, timeout: float = 8.0, intervalo: float = 0.35) -> bool:
    """Reintenta un predicado hasta que sea verdadero o venza el timeout."""
    inicio = time.time()
    while time.time() - inicio < timeout:
        try:
            if predicado():
                return True
        except Exception as e:
            LOGGER.debug("Error evaluando condición de pantalla: %s", e)
        time.sleep(intervalo)
    return False
