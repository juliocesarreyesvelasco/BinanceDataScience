"""pantalla_02.py: Captura de pantalla y análisis de regiones fijas.

PyAutoGUI no se usa para capturar: en Linux depende de gnome-screenshot.
Este módulo prueba capturadores del sistema y analiza la imagen con Pillow.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageStat

import config_00 as cfg
from log_00 import logger_gemini

LOGGER = logger_gemini("pantalla")
TMP_DIR = Path("/tmp/opencode")


class ErrorCaptura(RuntimeError):
    """No se pudo obtener o analizar una captura de pantalla."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_ENTORNO):
        super().__init__(mensaje)
        self.codigo = codigo


def _capturar_con(comando: list[str], ruta: Path, timeout: float = 20.0) -> bool:
    if shutil.which(comando[0]) is None:
        return False
    try:
        resultado = subprocess.run(
            comando,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return resultado.returncode == 0 and ruta.is_file() and ruta.stat().st_size > 0


def capturar_pantalla() -> Image.Image:
    """Devuelve una copia RGB de la pantalla completa."""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    descriptor, nombre = tempfile.mkstemp(
        prefix="gemini_pantalla_",
        suffix=".png",
        dir=str(TMP_DIR),
    )
    os.close(descriptor)
    ruta = Path(nombre)

    candidatos = [
        ["xfce4-screenshooter", "-f", "-s", str(ruta)],
        ["gnome-screenshot", "-f", str(ruta)],
        ["scrot", str(ruta)],
        ["import", "-window", "root", str(ruta)],
    ]

    inicio = time.perf_counter()
    try:
        for comando in candidatos:
            if _capturar_con(comando, ruta):
                with Image.open(ruta) as imagen:
                    copia = imagen.convert("RGB").copy()
                duracion_ms = (time.perf_counter() - inicio) * 1000
                LOGGER.debug(
                    "Captura OK con %s: %dx%d en %.1f ms",
                    Path(comando[0]).name,
                    copia.width,
                    copia.height,
                    duracion_ms,
                )
                return copia
        error = ErrorCaptura(
            "No hay un capturador de pantalla disponible. "
            "Instala xfce4-screenshooter, gnome-screenshot o scrot."
        )
        LOGGER.error("%s", error)
        raise error
    finally:
        ruta.unlink(missing_ok=True)


def _region(imagen: Image.Image, caja: tuple[int, int, int, int]) -> Image.Image:
    x0, y0, x1, y1 = caja
    ancho, alto = imagen.size
    if x0 < 0 or y0 < 0 or x1 > ancho or y1 > alto or x1 <= x0 or y1 <= y0:
        raise ErrorCaptura(
            f"Región fuera de la captura {ancho}x{alto}: {caja}. "
            "Revisa las coordenadas de config_00.py."
        )
    return imagen.crop(caja)


def desviacion_gris(imagen: Image.Image, caja: tuple[int, int, int, int]) -> float:
    """Desviación estándar en escala de grises de una región."""
    return ImageStat.Stat(_region(imagen, caja).convert("L")).stddev[0]


def _analizar_color(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    saturacion_minima: int = 40,
) -> tuple[int, tuple[int, int, int, int] | None]:
    """Devuelve (cantidad de píxeles con color, bbox absoluto)."""
    region = _region(imagen, caja)
    x0, y0, _, _ = caja
    pixeles = region.load()
    total = 0
    min_x = min_y = max_x = max_y = None

    for y in range(region.height):
        for x in range(region.width):
            r, g, b = pixeles[x, y][:3]
            if max(r, g, b) - min(r, g, b) < saturacion_minima:
                continue
            total += 1
            absoluto_x, absoluto_y = x + x0, y + y0
            if min_x is None:
                min_x = max_x = absoluto_x
                min_y = max_y = absoluto_y
            else:
                min_x = min(min_x, absoluto_x)
                max_x = max(max_x, absoluto_x)
                min_y = min(min_y, absoluto_y)
                max_y = max(max_y, absoluto_y)

    if min_x is None:
        return 0, None
    return total, (min_x, min_y, max_x, max_y)


def contar_pixeles_color(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    saturacion_minima: int = 40,
) -> int:
    """Cuenta píxeles con diferencia entre canales RGB (icono multicolor)."""
    total, _ = _analizar_color(imagen, caja, saturacion_minima)
    return total


def bbox_pixeles_color(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    saturacion_minima: int = 40,
) -> tuple[int, int, int, int] | None:
    _, bbox = _analizar_color(imagen, caja, saturacion_minima)
    return bbox


def _bbox_alineado(bbox: tuple[int, int, int, int] | None) -> bool:
    if bbox is None:
        return False
    return all(
        abs(actual - esperado) <= cfg.TOLERANCIA_BBOX_ICONO
        for actual, esperado in zip(bbox, cfg.BBOX_ICONO_GEMINI)
    )


def _analizar_color_cercano(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    objetivo: tuple[int, int, int],
    tolerancia: int,
) -> tuple[int, tuple[int, int, int, int] | None]:
    """Cuenta píxeles cercanos a un color RGB y devuelve su bbox absoluto."""
    region = _region(imagen, caja)
    x0, y0, _, _ = caja
    pixeles = region.load()
    total = 0
    min_x = min_y = max_x = max_y = None
    for y in range(region.height):
        for x in range(region.width):
            r, g, b = pixeles[x, y][:3]
            if (
                abs(r - objetivo[0]) > tolerancia
                or abs(g - objetivo[1]) > tolerancia
                or abs(b - objetivo[2]) > tolerancia
            ):
                continue
            total += 1
            absoluto_x, absoluto_y = x + x0, y + y0
            if min_x is None:
                min_x = max_x = absoluto_x
                min_y = max_y = absoluto_y
            else:
                min_x = min(min_x, absoluto_x)
                max_x = max(max_x, absoluto_x)
                min_y = min(min_y, absoluto_y)
                max_y = max(max_y, absoluto_y)
    if min_x is None:
        return 0, None
    return total, (min_x, min_y, max_x, max_y)


def contar_pixeles_color_cercano(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    objetivo: tuple[int, int, int],
    tolerancia: int,
) -> int:
    """Cuenta píxeles cercanos a un color RGB dentro de una región fija."""
    total, _ = _analizar_color_cercano(imagen, caja, objetivo, tolerancia)
    return total


def pixeles_boton_enviar(imagen: Image.Image) -> int:
    """Cuenta píxeles del azul claro del botón de envío con adjunto.

    El tono cambia entre corridas, por eso se usa un rango con dominancia del
    canal azul en lugar de un color exacto.
    """
    region = _region(imagen, cfg.REGION_BOTON_ENVIAR)
    pixeles = region.load()
    total = 0
    for y in range(region.height):
        for x in range(region.width):
            r, g, b = pixeles[x, y][:3]
            if (
                cfg.ENVIAR_R_MINIMO <= r <= cfg.ENVIAR_R_MAXIMO
                and cfg.ENVIAR_G_MINIMO <= g <= cfg.ENVIAR_G_MAXIMO
                and b >= cfg.ENVIAR_B_MINIMO
                and (b - r) >= cfg.ENVIAR_DIFERENCIA_BR_MINIMA
                and (g - r) >= cfg.ENVIAR_DIFERENCIA_GR_MINIMA
            ):
                total += 1
    return total


def _contar_color(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    objetivo: tuple[int, int, int],
    tolerancia: int,
) -> int:
    return contar_pixeles_color_cercano(imagen, caja, objetivo, tolerancia)


def pixeles_boton_login(imagen: Image.Image) -> int:
    return _contar_color(
        imagen,
        cfg.REGION_BOTON_LOGIN,
        cfg.COLOR_BOTON_LOGIN,
        cfg.TOLERANCIA_COLOR_LOGIN,
    )


def bbox_boton_login(imagen: Image.Image) -> tuple[int, int, int, int] | None:
    _, bbox = _analizar_color_cercano(
        imagen,
        cfg.REGION_BOTON_LOGIN,
        cfg.COLOR_BOTON_LOGIN,
        cfg.TOLERANCIA_COLOR_LOGIN,
    )
    return bbox


def _es_boton_login(
    total: int, bbox: tuple[int, int, int, int] | None
) -> bool:
    if total < cfg.UMBRAL_PIXELES_LOGIN or bbox is None:
        return False
    x0, _, x1, _ = bbox
    return (
        x1 >= cfg.BORDE_DERECHO_MIN_LOGIN
        and (x1 - x0) >= cfg.ANCHO_MINIMO_LOGIN
    )


def boton_login_visible(imagen: Image.Image) -> bool:
    """El botón superior derecho "Iniciar sesión" indica sesión cerrada.

    No basta con el color: con la sesión iniciada hay otro botón azul
    ("Probar") en la misma franja. "Iniciar sesión" es más ancho y llega casi
    al borde derecho de la ventana.
    """
    total, bbox = _analizar_color_cercano(
        imagen,
        cfg.REGION_BOTON_LOGIN,
        cfg.COLOR_BOTON_LOGIN,
        cfg.TOLERANCIA_COLOR_LOGIN,
    )
    return _es_boton_login(total, bbox)


def pixeles_campo_password(imagen: Image.Image) -> int:
    return _contar_color(
        imagen,
        cfg.REGION_CAMPO_PASSWORD,
        cfg.COLOR_AZUL_GOOGLE,
        cfg.TOLERANCIA_COLOR_AZUL,
    )


def campo_password_visible(imagen: Image.Image) -> bool:
    """La pantalla de contraseña de Google muestra el campo con borde azul."""
    return pixeles_campo_password(imagen) >= cfg.UMBRAL_PIXELES_PASSWORD


def pagina_gemini_visible(imagen: Image.Image) -> bool:
    """El icono de Gemini aparece y está en la posición/escala calibradas."""
    total, bbox = _analizar_color(imagen, cfg.REGION_ICONO_GEMINI)
    return total >= cfg.UMBRAL_PIXELES_ICONO and _bbox_alineado(bbox)


def panel_expandido(imagen: Image.Image) -> bool:
    """El panel está expandido si muestra el wordmark y el texto de nuevo chat."""
    return (
        desviacion_gris(imagen, cfg.REGION_WORDMARK) >= cfg.UMBRAL_STDDEV_PANEL
        and desviacion_gris(imagen, cfg.REGION_TEXTO_PANEL) >= cfg.UMBRAL_STDDEV_PANEL
    )


def _analizar_oscuro(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    umbral: int,
) -> tuple[int, tuple[int, int, int, int] | None]:
    """Cuenta píxeles oscuros y devuelve su bbox absoluto."""
    region = _region(imagen, caja)
    x0, y0, _, _ = caja
    pixeles = region.load()
    total = 0
    min_x = min_y = max_x = max_y = None
    for y in range(region.height):
        for x in range(region.width):
            r, g, b = pixeles[x, y][:3]
            if 0.299 * r + 0.587 * g + 0.114 * b > umbral:
                continue
            total += 1
            absoluto_x, absoluto_y = x + x0, y + y0
            if min_x is None:
                min_x = max_x = absoluto_x
                min_y = max_y = absoluto_y
            else:
                min_x = min(min_x, absoluto_x)
                max_x = max(max_x, absoluto_x)
                min_y = min(min_y, absoluto_y)
                max_y = max(max_y, absoluto_y)
    if min_x is None:
        return 0, None
    return total, (min_x, min_y, max_x, max_y)


def estado_composer(imagen: Image.Image) -> str:
    """Clasifica el botón del composer: procesando, listo o desconocido.

    Mientras Gemini responde hay un cuadrado relleno (stop). Al terminar, el
    mismo sitio muestra un micrófono de contorno alto. La diferencia se mide
    por relleno y proporción, no por color.
    """
    total, bbox = _analizar_oscuro(
        imagen, cfg.REGION_BOTON_COMPOSER, cfg.UMBRAL_OSCURO_COMPOSER
    )
    if total == 0 or bbox is None:
        return "desconocido"
    ancho = bbox[2] - bbox[0] + 1
    alto = bbox[3] - bbox[1] + 1
    relleno = total / (ancho * alto)
    if (
        relleno >= cfg.RELLENO_MINIMO_STOP
        and ancho <= cfg.ANCHO_MAXIMO_STOP
        and alto <= cfg.ALTO_MAXIMO_STOP
    ):
        return "procesando"
    if relleno <= cfg.RELLENO_MAXIMO_MIC and alto >= cfg.ALTO_MINIMO_MIC:
        return "listo"
    return "desconocido"


def _componentes_oscuros(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    umbral: int,
) -> list[tuple[int, int, int, int, int]]:
    """Componentes conexos oscuros: (x0, y0, x1, y1, pixeles)."""
    region = _region(imagen, caja)
    x0, y0, _, _ = caja
    pixeles = region.load()
    mascara: set[tuple[int, int]] = set()
    for y in range(region.height):
        for x in range(region.width):
            r, g, b = pixeles[x, y][:3]
            if 0.299 * r + 0.587 * g + 0.114 * b <= umbral:
                mascara.add((x, y))

    vistos: set[tuple[int, int]] = set()
    componentes: list[tuple[int, int, int, int, int]] = []
    for punto in mascara:
        if punto in vistos:
            continue
        pila = [punto]
        vistos.add(punto)
        propios: list[tuple[int, int]] = []
        while pila:
            actual = pila.pop()
            propios.append(actual)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    vecino = (actual[0] + dx, actual[1] + dy)
                    if vecino in mascara and vecino not in vistos:
                        vistos.add(vecino)
                        pila.append(vecino)
        xs = [p[0] for p in propios]
        ys = [p[1] for p in propios]
        componentes.append(
            (
                min(xs) + x0,
                min(ys) + y0,
                max(xs) + x0,
                max(ys) + y0,
                len(propios),
            )
        )
    return componentes


def localizar_icono_copiar(
    imagen: Image.Image,
) -> tuple[int, int] | None:
    """Centro del icono de copiar (dos rectángulos superpuestos)."""
    componentes = _componentes_oscuros(
        imagen, cfg.REGION_FILA_ACCIONES, cfg.UMBRAL_OSCURO_ICONO
    )
    utiles = [
        c
        for c in componentes
        if 6 <= (c[2] - c[0] + 1) <= 12
        and 10 <= (c[3] - c[1] + 1) <= 16
        and c[4] >= 15
    ]

    # El icono de copiar son dos rectángulos: uno abajo-izquierda y otro
    # arriba-derecha, desplazados unos pocos píxeles.
    for abajo in utiles:
        for arriba in utiles:
            dx = arriba[0] - abajo[0]
            dy = arriba[1] - abajo[1]
            if 3 <= dx <= 6 and -7 <= dy <= -3:
                x0 = min(abajo[0], arriba[0])
                y0 = min(abajo[1], arriba[1])
                x1 = max(abajo[2], arriba[2])
                y1 = max(abajo[3], arriba[3])
                return ((x0 + x1) // 2, (y0 + y1) // 2)

    # Respaldo: fila de iconos equiespaciados; copiar es el cuarto.
    clusters: list[list[int]] = []
    for comp in sorted(utiles, key=lambda c: c[0]):
        for cluster in clusters:
            if comp[0] - cluster[2] <= 6 and not (
                comp[3] < cluster[1] or comp[1] > cluster[3]
            ):
                cluster[0] = min(cluster[0], comp[0])
                cluster[1] = min(cluster[1], comp[1])
                cluster[2] = max(cluster[2], comp[2])
                cluster[3] = max(cluster[3], comp[3])
                break
        else:
            clusters.append([comp[0], comp[1], comp[2], comp[3]])
    fila = [c for c in clusters if 6 <= (c[2] - c[0] + 1) <= 22]
    if len(fila) >= 4:
        fila.sort(key=lambda c: c[0])
        cuarto = fila[3]
        return ((cuarto[0] + cuarto[2]) // 2, (cuarto[1] + cuarto[3]) // 2)
    return None


def medidas(imagen: Image.Image) -> dict[str, object]:
    """Métricas de diagnóstico para recalibrar las regiones fijas."""
    icono_total, icono_bbox = _analizar_color(imagen, cfg.REGION_ICONO_GEMINI)
    login_total, login_bbox = _analizar_color_cercano(
        imagen,
        cfg.REGION_BOTON_LOGIN,
        cfg.COLOR_BOTON_LOGIN,
        cfg.TOLERANCIA_COLOR_LOGIN,
    )
    password_total, _ = _analizar_color_cercano(
        imagen,
        cfg.REGION_CAMPO_PASSWORD,
        cfg.COLOR_AZUL_GOOGLE,
        cfg.TOLERANCIA_COLOR_AZUL,
    )
    return {
        "tamano_captura": imagen.size,
        "icono_gemini_pixeles": icono_total,
        "icono_gemini_bbox": list(icono_bbox) if icono_bbox else None,
        "icono_gemini_bbox_esperado": list(cfg.BBOX_ICONO_GEMINI),
        "icono_gemini_alineado": _bbox_alineado(icono_bbox),
        "pagina_gemini_visible": pagina_gemini_visible(imagen),
        "wordmark_stddev": round(desviacion_gris(imagen, cfg.REGION_WORDMARK), 2),
        "panel_texto_stddev": round(
            desviacion_gris(imagen, cfg.REGION_TEXTO_PANEL), 2
        ),
        "panel_expandido": panel_expandido(imagen),
        "boton_login_pixeles": login_total,
        "boton_login_bbox": list(login_bbox) if login_bbox else None,
        "boton_login_visible": _es_boton_login(login_total, login_bbox),
        "campo_password_pixeles": password_total,
        "campo_password_visible": password_total >= cfg.UMBRAL_PIXELES_PASSWORD,
    }
