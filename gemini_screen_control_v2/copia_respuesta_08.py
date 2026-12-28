"""copia_respuesta_08.py: Copia la respuesta terminada de Gemini.

Se ejecuta después de `valida_microfono_07.py`. Acción:
1. Enfoca Chrome/Gemini.
2. Desplaza la conversación hacia abajo hasta encontrar la fila de acciones.
3. Localiza el icono de copiar por forma (dos rectángulos superpuestos o un
   único componente con hueco interior rectangular).
4. Hace clic, espera el portapapeles y valida el texto contra el OCR visible;
   si la región calibrada no basta, amplía la búsqueda (región ampliada,
   ventana de Gemini y pantalla completa).
5. Deja el portapapeles intacto: nunca llama a `clipboard_clear` ni
   `clipboard_append`.

Uso:
    venv/bin/python gemini_screen_control_v2/copia_respuesta_08.py [--debug]

Códigos de salida:
- 0: respuesta copiada y validada.
- 1: fallo de entorno, ventana o captura.
- 2: no se localizó el icono de copiar.
- 3: el portapapeles no contiene una respuesta válida.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
import unicodedata
from pathlib import Path

from PIL import Image, ImageChops

from busqueda_ocr_14 import (
    buscar_con_expansion,
    capturar_pantalla,
    geometria_ventana_activa,
    geometria_ventana_gemini,
    normalizar,
    recortar as _recortar,
    resumen_busqueda,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.copia_respuesta"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

# Fila de acciones de la respuesta: pulgar arriba/abajo, rehacer, copiar, más.
# Se busca en una banda amplia y se elige el icono más abajo (respuesta última).
REGION_BUSQUEDA_ACCIONES = (690, 180, 1000, 1045)
UMBRAL_OSCURO_ICONO = 160

# Geografía del icono de copiar real en pantalla 1920x1080. Puede aparecer
# como dos rectángulos separados o como un único componente unido por
# antialias (bbox ~11x16 con un hueco interior rectangular ~6x11).
ANCHO_MIN_ICONO_UNIDO = 9
ANCHO_MAX_ICONO_UNIDO = 12
ALTO_MIN_ICONO_UNIDO = 14
ALTO_MAX_ICONO_UNIDO = 18
PIXELES_MIN_ICONO_UNIDO = 40
PIXELES_MAX_ICONO_UNIDO = 100
RELLENO_MAX_ICONO_UNIDO = 0.55
HUECO_ANCHO_MIN = 5
HUECO_ANCHO_MAX = 7
HUECO_ALTO_MIN = 9
HUECO_ALTO_MAX = 12
HUECO_AREA_MIN = 45
HUECO_RELLENO_MIN = 0.80

MAX_SCROLLS_RESPUESTA = 20
PASO_SCROLL_RESPUESTA = -600
PUNTO_SCROLL = (1100, 600)
ESPERA_SCROLL_S = 0.8

REGION_TEXTO_RESPUESTA = (650, 100, 1600, 900)
ESPERA_PORTAPAPELES_S = 8.0
INTERVALO_PORTAPAPELES_S = 0.4
MIN_CARACTERES_RESPUESTA = 80
LONGITUD_MINIMA_TOKEN = 7
TOKENS_VALIDACION_MINIMOS = 2

ESPERA_UI_S = 0.4
PAUSA_PYAUTOGUI_S = 0.15

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_COPIAR = 2
EXIT_PORTAPAPELES = 3

LOGGER = logging.getLogger(LOGGER_BASE)


class ErrorPaso(RuntimeError):
    """Error con código de salida específico del paso que falló."""

    def __init__(self, mensaje: str, codigo: int) -> None:
        super().__init__(mensaje)
        self.codigo = codigo


def _configurar_logging(nivel: int, consola: bool) -> None:
    """Escribe `logs/gemini.log`; con `consola` duplica el detalle en stderr."""
    LOG_DIR.mkdir(exist_ok=True)
    logger_raiz = logging.getLogger("gemini_screen_control_v2")
    logger_raiz.setLevel(logging.DEBUG)
    logger_raiz.propagate = False

    ruta = str(GEMINI_LOG)
    archivo = next(
        (
            handler
            for handler in logger_raiz.handlers
            if getattr(handler, "baseFilename", None) == ruta
        ),
        None,
    )
    if archivo is None:
        archivo = logging.FileHandler(GEMINI_LOG, encoding="utf-8")
        archivo.setFormatter(logging.Formatter(FORMATO_LOG))
        logger_raiz.addHandler(archivo)
    archivo.setLevel(logging.INFO)

    if consola and not any(
        getattr(handler, "_consola_v2", False) for handler in logger_raiz.handlers
    ):
        consola_handler = logging.StreamHandler()
        consola_handler.setFormatter(logging.Formatter(FORMATO_LOG))
        consola_handler._consola_v2 = True  # type: ignore[attr-defined]
        consola_handler.setLevel(logging.DEBUG)
        logger_raiz.addHandler(consola_handler)

    LOGGER.setLevel(nivel)


def _pyautogui():
    try:
        import pyautogui
    except Exception as exc:
        raise RuntimeError(
            "PyAutoGUI no pudo inicializarse. Verifica DISPLAY/XAUTHORITY y que "
            "la sesión gráfica X11 esté activa."
        ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = PAUSA_PYAUTOGUI_S
    return pyautogui


def _ventanas() -> list[tuple[int, str, str]]:
    """Ventanas actuales como (id, clase, título) según wmctrl."""
    if shutil.which("wmctrl") is None:
        raise RuntimeError("wmctrl no está instalado; no se pueden listar ventanas.")
    try:
        resultado = subprocess.run(
            ["wmctrl", "-lx"], capture_output=True, text=True, timeout=8
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"No se pudo listar ventanas: {exc}") from exc
    if resultado.returncode != 0:
        raise RuntimeError(
            "wmctrl -lx falló: "
            f"{resultado.stderr.strip() or 'sin salida'}"
        )
    ventanas: list[tuple[int, str, str]] = []
    for linea in resultado.stdout.splitlines():
        partes = linea.split(maxsplit=4)
        if len(partes) < 4:
            continue
        try:
            id_ventana = int(partes[0], 16)
        except ValueError:
            continue
        clase = partes[2]
        titulo = partes[4] if len(partes) > 4 else ""
        ventanas.append((id_ventana, clase, titulo))
    return ventanas


def _id_ventana_activa() -> int | None:
    if shutil.which("xdotool") is None:
        raise RuntimeError(
            "xdotool no está instalado; no se puede verificar el foco."
        )
    try:
        resultado = subprocess.run(
            ["xdotool", "getactivewindow"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    salida = resultado.stdout.strip()
    return int(salida) if salida.isdigit() else None


def _es_ventana_chrome(clase: str) -> bool:
    normalizada = clase.lower()
    return "chrome" in normalizada or "chromium" in normalizada


def _ventana_gemini() -> tuple[int, str, str] | None:
    ventanas = _ventanas()
    for ventana in ventanas:
        if _es_ventana_chrome(ventana[1]) and "gemini" in ventana[2].lower():
            return ventana
    for ventana in ventanas:
        if _es_ventana_chrome(ventana[1]):
            LOGGER.debug(
                "Ventana Chrome sin 'gemini' en el título; se usa igualmente: "
                "id=%#x titulo=%r.",
                ventana[0],
                ventana[2],
            )
            return ventana
    return None


def _asegurar_ventana_gemini() -> int:
    ventana = _ventana_gemini()
    if ventana is None:
        raise ErrorPaso(
            "No hay una ventana de Chrome con Gemini abierta.", EXIT_ENTORNO
        )
    id_ventana, clase, titulo = ventana
    activa = _id_ventana_activa()
    if activa == id_ventana:
        LOGGER.debug(
            "Chrome/Gemini ya tiene el foco: id=%#x clase=%s titulo=%r.",
            id_ventana,
            clase,
            titulo,
        )
        return id_ventana
    try:
        resultado = subprocess.run(
            ["wmctrl", "-i", "-a", f"0x{id_ventana:08x}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ErrorPaso(
            f"No se pudo enfocar Chrome/Gemini: {exc}", EXIT_ENTORNO
        ) from exc
    if resultado.returncode != 0:
        raise ErrorPaso(
            "wmctrl no pudo enfocar Chrome/Gemini: "
            f"{resultado.stderr.strip() or 'sin salida'}",
            EXIT_ENTORNO,
        )
    time.sleep(ESPERA_UI_S)
    activa = _id_ventana_activa()
    if activa is not None and activa != id_ventana:
        raise ErrorPaso(
            "El foco quedó en otra ventana "
            f"({activa:#x}) en lugar de Chrome/Gemini ({id_ventana:#x}).",
            EXIT_ENTORNO,
        )
    LOGGER.debug(
        "Chrome/Gemini enfocado: id=%#x clase=%s titulo=%r.",
        id_ventana,
        clase,
        titulo,
    )
    return id_ventana


def _componentes_oscuros(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    umbral: int,
) -> list[tuple[int, int, int, int, int]]:
    """Componentes conexos oscuros: (x0, y0, x1, y1, pixeles)."""
    region = _recortar(imagen, caja)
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


def _huecos_encerrados(
    imagen: Image.Image,
    bbox: tuple[int, int, int, int],
    umbral: int,
) -> list[tuple[int, int, int]]:
    """Huecos claros encerrados por el componente oscuro: (area, ancho, alto)."""
    x0, y0, x1, y1 = bbox
    px0, py0, px1, py1 = x0 - 1, y0 - 1, x1 + 1, y1 + 1
    pixeles = imagen.load()
    ancho_total, alto_total = imagen.size
    if px0 < 0 or py0 < 0 or px1 >= ancho_total or py1 >= alto_total:
        return []

    oscuro: set[tuple[int, int]] = set()
    for y in range(py0, py1 + 1):
        for x in range(px0, px1 + 1):
            r, g, b = pixeles[x, y][:3]
            if 0.299 * r + 0.587 * g + 0.114 * b <= umbral:
                oscuro.add((x, y))

    vistos: set[tuple[int, int]] = set()
    huecos: list[tuple[int, int, int]] = []
    for y in range(py0, py1 + 1):
        for x in range(px0, px1 + 1):
            if (x, y) in oscuro or (x, y) in vistos:
                continue
            pila = [(x, y)]
            vistos.add((x, y))
            propios: list[tuple[int, int]] = []
            toca_borde = False
            while pila:
                cx, cy = pila.pop()
                propios.append((cx, cy))
                if cx in (px0, px1) or cy in (py0, py1):
                    toca_borde = True
                    continue
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        vecino = (cx + dx, cy + dy)
                        if (
                            px0 <= vecino[0] <= px1
                            and py0 <= vecino[1] <= py1
                            and vecino not in oscuro
                            and vecino not in vistos
                        ):
                            vistos.add(vecino)
                            pila.append(vecino)
            if toca_borde:
                continue
            xs = [p[0] for p in propios]
            ys = [p[1] for p in propios]
            huecos.append(
                (
                    len(propios),
                    max(xs) - min(xs) + 1,
                    max(ys) - min(ys) + 1,
                )
            )
    return huecos


def _es_icono_copiar_unido(
    imagen: Image.Image,
    componente: tuple[int, int, int, int, int],
    umbral: int,
) -> bool:
    """Valida un componente único con el hueco rectangular del icono copiar."""
    x0, y0, x1, y1, pixeles = componente
    ancho = x1 - x0 + 1
    alto = y1 - y0 + 1
    if not (
        ANCHO_MIN_ICONO_UNIDO <= ancho <= ANCHO_MAX_ICONO_UNIDO
        and ALTO_MIN_ICONO_UNIDO <= alto <= ALTO_MAX_ICONO_UNIDO
        and PIXELES_MIN_ICONO_UNIDO <= pixeles <= PIXELES_MAX_ICONO_UNIDO
    ):
        return False
    if pixeles / (ancho * alto) > RELLENO_MAX_ICONO_UNIDO:
        return False
    for area, ancho_hueco, alto_hueco in _huecos_encerrados(
        imagen, (x0, y0, x1, y1), umbral
    ):
        if (
            HUECO_ANCHO_MIN <= ancho_hueco <= HUECO_ANCHO_MAX
            and HUECO_ALTO_MIN <= alto_hueco <= HUECO_ALTO_MAX
            and area >= HUECO_AREA_MIN
            and area / (ancho_hueco * alto_hueco) >= HUECO_RELLENO_MIN
        ):
            return True
    return False


def localizar_icono_copiar(imagen: Image.Image) -> tuple[int, int] | None:
    """Centro del icono de copiar (pareja superpuesta o componente unido)."""
    componentes = _componentes_oscuros(
        imagen, REGION_BUSQUEDA_ACCIONES, UMBRAL_OSCURO_ICONO
    )
    utiles = [
        c
        for c in componentes
        if 6 <= (c[2] - c[0] + 1) <= 12
        and 10 <= (c[3] - c[1] + 1) <= 16
        and c[4] >= 15
    ]

    candidatos: list[tuple[int, int, int]] = []
    for abajo in utiles:
        for arriba in utiles:
            dx = arriba[0] - abajo[0]
            dy = arriba[1] - abajo[1]
            if 3 <= dx <= 6 and -7 <= dy <= -3:
                x0 = min(abajo[0], arriba[0])
                y0 = min(abajo[1], arriba[1])
                x1 = max(abajo[2], arriba[2])
                y1 = max(abajo[3], arriba[3])
                candidatos.append(((x0 + x1) // 2, (y0 + y1) // 2, y1))

    for componente in componentes:
        if _es_icono_copiar_unido(
            imagen, componente, UMBRAL_OSCURO_ICONO
        ):
            x0, y0, x1, y1, _ = componente
            candidatos.append(
                ((x0 + x1) // 2, (y0 + y1) // 2, y1)
            )

    if candidatos:
        # La respuesta más reciente es la fila de acciones más abajo.
        return max(candidatos, key=lambda c: c[2])[:2]

    # Sin forma reconocible no se adivina por fila de iconos: un texto
    # normal produce falsos positivos. `_localizar_copiar` hará scroll.
    return None


def _reparar_mojibake(texto: str) -> str:
    """Corrige el texto si Chrome sirvió el portapapeles como STRING latin-1."""
    if "Ã" not in texto and "Â" not in texto:
        return texto
    try:
        return texto.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texto


def _leer_portapapeles() -> str:
    """Lee el portapapeles sin tomar posesión ni borrar su contenido."""
    try:
        raiz = tk.Tk()
    except tk.TclError:
        return ""
    texto = ""
    try:
        raiz.withdraw()
        for tipo in ("UTF8_STRING", None):
            try:
                if tipo is None:
                    texto = raiz.clipboard_get()
                else:
                    texto = raiz.clipboard_get(type=tipo)
            except tk.TclError:
                continue
            if texto:
                break
    finally:
        raiz.destroy()
    return _reparar_mojibake(texto)


def _tokens(texto: str) -> set[str]:
    normalizado = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(
        c for c in normalizado if not unicodedata.combining(c)
    ).lower()
    limpio = "".join(c if c.isalnum() else " " for c in sin_acentos)
    return {
        palabra
        for palabra in limpio.split()
        if len(palabra) >= LONGITUD_MINIMA_TOKEN
    }


def _hash_texto(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8", errors="replace")).hexdigest()


def _tiene_encabezados(texto: str) -> int:
    normalizado = normalizar(texto)
    marcas = ("escenarioalcista", "escenariobajista", "invalidacion")
    return sum(1 for marca in marcas if marca in normalizado)


def _validar_texto(texto: str) -> bool:
    """Compara el portapapeles con el OCR visible y con los encabezados."""
    if len(texto.strip()) < MIN_CARACTERES_RESPUESTA:
        return False
    encabezados = _tiene_encabezados(texto)
    imagen = capturar_pantalla()
    tokens_texto = _tokens(texto[-1800:])

    def evaluar(lineas: list[dict[str, object]]) -> dict[str, object] | None:
        tokens_ocr = _tokens(
            " ".join(str(linea["texto"]) for linea in lineas)
        )
        comunes = tokens_ocr & tokens_texto
        valido = len(comunes) >= TOKENS_VALIDACION_MINIMOS or (
            encabezados >= 2
            and len(tokens_texto) >= 5
            and len(comunes) >= 1
        )
        if not valido:
            return None
        return {
            "tokens_ocr": len(tokens_ocr),
            "comunes": sorted(comunes)[:8],
        }

    ventana = geometria_ventana_gemini() or geometria_ventana_activa()
    busqueda = buscar_con_expansion(
        imagen,
        REGION_TEXTO_RESPUESTA,
        evaluar,
        ventana=ventana,
        descripcion="texto de respuesta visible para validar portapapeles",
    )
    if busqueda["encontrado"]:
        detalle = busqueda["candidato"]
        LOGGER.debug(
            "Validación portapapeles: %s tokens OCR, %d comunes=%s, "
            "encabezados=%d, nivel_busqueda=%s.",
            detalle.get("tokens_ocr"),
            len(detalle.get("comunes") or []),
            detalle.get("comunes"),
            encabezados,
            detalle.get("nivel_nombre"),
        )
        return True
    LOGGER.debug(
        "Validación portapapeles fallida: busqueda=%s.",
        resumen_busqueda(busqueda),
    )
    return False


def _esperar_portapapeles(previo: str) -> str:
    """Espera un portapapeles distinto y suficientemente largo."""
    limite = time.monotonic() + ESPERA_PORTAPAPELES_S
    while time.monotonic() < limite:
        texto = _leer_portapapeles()
        if (
            texto
            and texto != previo
            and len(texto.strip()) >= MIN_CARACTERES_RESPUESTA
        ):
            return texto
        time.sleep(INTERVALO_PORTAPAPELES_S)
    return ""


def _capturas_equivalentes(anterior: Image.Image, actual: Image.Image) -> bool:
    """True si dos capturas solo difieren en detalles mínimos (cursor, etc.)."""
    if anterior.size != actual.size:
        return False
    diferencia = ImageChops.difference(
        anterior.convert("L"), actual.convert("L")
    )
    histograma = diferencia.histogram()
    # Ruido de redibujado/cursor: menos de ~0.03% de píxeles con cambio claro.
    return sum(histograma[25:]) < 600


def _desplazar_al_final(pyautogui) -> Image.Image:
    """Desplaza la conversación hasta abajo antes de buscar la fila de acciones."""
    anterior = capturar_pantalla()
    for intento in range(1, MAX_SCROLLS_RESPUESTA + 1):
        pyautogui.scroll(
            PASO_SCROLL_RESPUESTA, x=PUNTO_SCROLL[0], y=PUNTO_SCROLL[1]
        )
        time.sleep(ESPERA_SCROLL_S)
        actual = capturar_pantalla()
        if _capturas_equivalentes(anterior, actual):
            LOGGER.debug(
                "Conversación al final tras %d scroll(s).", intento
            )
            return actual
        anterior = actual
    LOGGER.warning(
        "No se confirmó el final tras %d scroll(s); se usa la última captura.",
        MAX_SCROLLS_RESPUESTA,
    )
    return anterior


def _localizar_copiar() -> tuple[int, int]:
    pyautogui = _pyautogui()
    imagen = _desplazar_al_final(pyautogui)
    icono = localizar_icono_copiar(imagen)
    if icono is not None:
        LOGGER.debug("Icono de copiar visible al final en %s.", icono)
        return icono

    for intento in range(1, 3):
        time.sleep(ESPERA_UI_S)
        imagen = capturar_pantalla()
        icono = localizar_icono_copiar(imagen)
        if icono is not None:
            LOGGER.debug(
                "Icono de copiar encontrado al final (reintento %d): %s.",
                intento,
                icono,
            )
            return icono
        LOGGER.debug(
            "Reintento %d al final sin fila de acciones visible.", intento
        )

    raise ErrorPaso(
        "No se encontró el icono de copiar tras desplazar la conversación.",
        EXIT_COPIAR,
    )


def _copiar_respuesta(debug: bool) -> tuple[str, dict[str, object]]:
    previo = _leer_portapapeles()
    LOGGER.debug("Portapapeles previo: caracteres=%d.", len(previo))
    pyautogui = _pyautogui()

    for intento in range(1, 3):
        icono = _localizar_copiar()
        pyautogui.click(*icono)
        LOGGER.info("Clic en copiar en %s (intento %d).", icono, intento)
        texto = _esperar_portapapeles(previo)
        if not texto:
            # Puede que el portapapeles ya tuviera la misma respuesta.
            actual = _leer_portapapeles()
            if actual and actual == previo:
                LOGGER.warning(
                    "El portapapeles no cambió; se valida el contenido actual."
                )
                texto = actual
        if texto and _validar_texto(texto):
            LOGGER.info(
                "Respuesta copiada y validada: caracteres=%d intento=%d "
                "hash=%s.",
                len(texto),
                intento,
                _hash_texto(texto)[:16],
            )
            if debug:
                LOGGER.debug("Inicio del texto copiado: %r", texto[:300])
            return texto, {
                "icono": list(icono),
                "intento": intento,
                "hash": _hash_texto(texto),
            }
        LOGGER.warning(
            "Copia no válida en el intento %d (caracteres=%d).",
            intento,
            len(texto),
        )

    raise ErrorPaso(
        "No se pudo copiar la respuesta de Gemini o el portapapeles no "
        "coincide con el texto visible.",
        EXIT_PORTAPAPELES,
    )


def copiar_respuesta(debug: bool) -> dict[str, object]:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )
    inicio = time.perf_counter()
    _asegurar_ventana_gemini()
    texto, detalle = _copiar_respuesta(debug)
    hash_final = _hash_texto(_leer_portapapeles())
    if hash_final != detalle["hash"]:
        LOGGER.warning(
            "El portapapeles cambió después de copiar (hash=%s).",
            hash_final[:16],
        )
    else:
        LOGGER.debug("Portapapeles conservado tras la copia (hash=%s).", hash_final[:16])
    return {
        "codigo": EXIT_OK,
        "caracteres": len(texto),
        "hash": detalle["hash"],
        "icono": detalle["icono"],
        "intento": detalle["intento"],
        "portapapeles_conservado": hash_final == detalle["hash"],
        "duracion_s": round(time.perf_counter() - inicio, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Desplaza la conversación, pulsa copiar y valida el portapapeles "
            "sin liberar su contenido."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y muestra el OCR de validación.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== copia_respuesta: pid=%s display=%s =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
    )
    try:
        resultado = copiar_respuesta(args.debug)
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo copiar la respuesta: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[COPIA] Respuesta copiada y validada "
        f"({resultado['caracteres']} caracteres).",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
