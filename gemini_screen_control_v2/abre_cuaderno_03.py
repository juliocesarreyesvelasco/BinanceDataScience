"""abre_cuaderno.py: Abre el cuaderno TradingBitcoin con un clic localizado.

Acción única: localizar el texto "TradingBitcoin" en el panel izquierdo y
hacer clic en su centro. No escribe, no adjunta y no valida el cuaderno
abierto.

La búsqueda parte de una región probable (panel izquierdo, altura media) y, si
el texto no aparece, amplía progresivamente a una región mayor, a la ventana de
Gemini y a la pantalla completa. El clic se calcula con el bounding box real
que devuelve el OCR, nunca con una coordenada fija. El panel se supone
expandido; ese caso no se gestiona.

Uso:
    venv/bin/python gemini_screen_control_v2/abre_cuaderno.py \
        [--debug] [--espera SEGUNDOS]

Códigos de salida:
- 0: objetivo localizado y clic ejecutado.
- 1: fallo de entorno, captura u OCR.
- 2: "TradingBitcoin" no aparece en el panel izquierdo.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

from busqueda_ocr_14 import (
    buscar_con_expansion,
    capturar_pantalla,
    geometria_ventana,
    leer_region,
    lineas_primer_nivel,
    normalizar,
    resumen_busqueda,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.abre_cuaderno"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ANCHO_PANTALLA = 1920
ALTO_PANTALLA = 1080

# Región probable: panel izquierdo desde debajo de "Nueva conversación" hasta
# por encima de la cuenta. Las coordenadas parten del panel expandido.
REGION_PANEL_IZQUIERDO = (0, 220, 420, 960)
# Franja amplia que solo se recorre con --debug para recalibrar.
REGION_DIAGNOSTICO = (0, 150, 500, 1040)

OBJETIVO = "TradingBitcoin"
# El OCR puede partir el objetivo en dos líneas ("Trading" / "Bitcoin").
DISTANCIA_MAXIMA_PARTES_PX = 60
TOLERANCIA_VERTICAL_PARTES_PX = 25

INTERVALO_SONDEO_S = 1.0
ESPERA_UI_S = 0.4
PAUSA_PYAUTOGUI_S = 0.15

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_NO_ENCONTRADO = 2

LOGGER = logging.getLogger(LOGGER_BASE)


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


def _centro(bbox: list[int]) -> tuple[int, int]:
    return ((bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2)


def _unir(bbox_a: list[int], bbox_b: list[int]) -> list[int]:
    return [
        min(bbox_a[0], bbox_b[0]),
        min(bbox_a[1], bbox_b[1]),
        max(bbox_a[2], bbox_b[2]),
        max(bbox_a[3], bbox_b[3]),
    ]


def _localizar_objetivo(
    lineas: list[dict[str, object]],
) -> dict[str, object] | None:
    """Devuelve el candidato con mejor bbox y confianza para el objetivo.

    Acepta el texto completo en una línea o partido en dos ("Trading" /
    "Bitcoin") cuando ambas partes están alineadas.
    """
    objetivo = normalizar(OBJETIVO)
    candidatos: list[dict[str, object]] = []

    for linea in lineas:
        texto = normalizar(str(linea["texto"]))
        if objetivo in texto:
            bbox = list(linea["bbox"])
            candidatos.append(
                {
                    "bbox": bbox,
                    "centro": _centro(bbox),
                    "confianza": float(linea["confianza"]),
                    "texto": linea["texto"],
                    "metodo": "linea_unica",
                    "exacto": texto == objetivo,
                }
            )

    for indice, primera in enumerate(lineas):
        texto_primera = normalizar(str(primera["texto"]))
        if "trading" not in texto_primera:
            continue
        for segunda in lineas[indice + 1 :]:
            if "bitcoin" not in normalizar(str(segunda["texto"])):
                continue
            bbox_primera = list(primera["bbox"])
            bbox_segunda = list(segunda["bbox"])
            centro_primera = _centro(bbox_primera)
            centro_segunda = _centro(bbox_segunda)
            if (
                abs(centro_primera[1] - centro_segunda[1])
                > TOLERANCIA_VERTICAL_PARTES_PX
            ):
                continue
            hueco = bbox_segunda[0] - bbox_primera[2]
            if hueco > DISTANCIA_MAXIMA_PARTES_PX:
                continue
            bbox = _unir(bbox_primera, bbox_segunda)
            candidatos.append(
                {
                    "bbox": bbox,
                    "centro": _centro(bbox),
                    "confianza": min(
                        float(primera["confianza"]),
                        float(segunda["confianza"]),
                    ),
                    "texto": f"{primera['texto']} {segunda['texto']}",
                    "metodo": "dos_lineas",
                    # Dos líneas sueltas no se consideran coincidencia exacta:
                    # "Trading" y "Bitcoin" pueden pertenecer a otra frase.
                    "exacto": False,
                }
            )

    if not candidatos:
        return None

    # Se prefiere la coincidencia exacta; después la confianza y, en empate, la
    # cercanía al centro vertical de la región de búsqueda.
    _, y0, _, y1 = REGION_PANEL_IZQUIERDO
    centro_region_y = (y0 + y1) // 2
    return max(
        candidatos,
        key=lambda candidato: (
            candidato["exacto"],
            candidato["confianza"],
            -abs(candidato["centro"][1] - centro_region_y),
        ),
    )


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
        if len(partes) < 3:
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
    """Id de la ventana con foco, o None si xdotool no responde."""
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


def _activar_ventana_gemini() -> int:
    """Enfoca la ventana de Chrome con Gemini y confirma que tiene el foco.

    Busca por clase `google-chrome.*` y título con "gemini". No se usa
    `wmctrl -a Gemini` porque coincide también con títulos de terminal que
    contienen la palabra, y el OCR leería la ventana equivocada.
    """
    objetivo = next(
        (
            ventana
            for ventana in _ventanas()
            if ventana[1].startswith("google-chrome.")
            and "gemini" in ventana[2].lower()
        ),
        None,
    )
    if objetivo is None:
        raise RuntimeError(
            "No hay una ventana de Chrome con Gemini abierta para enfocar."
        )

    id_ventana, clase, titulo = objetivo
    try:
        resultado = subprocess.run(
            ["wmctrl", "-i", "-a", f"0x{id_ventana:08x}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(
            f"No se pudo enfocar la ventana {id_ventana:#x}: {exc}"
        ) from exc
    if resultado.returncode != 0:
        raise RuntimeError(
            f"wmctrl no pudo enfocar {id_ventana:#x}: "
            f"{resultado.stderr.strip() or 'sin salida'}"
        )

    time.sleep(ESPERA_UI_S)
    activa = _id_ventana_activa()
    if activa is not None and activa != id_ventana:
        raise RuntimeError(
            "El foco quedó en otra ventana "
            f"({activa:#x}) en lugar de Gemini ({id_ventana:#x})."
        )
    LOGGER.debug(
        "Ventana de Gemini enfocada: id=%#x clase=%s titulo=%r.",
        id_ventana,
        clase,
        titulo,
    )
    return id_ventana


def _clic(x: int, y: int) -> None:
    """Hace clic en coordenadas absolutas con PyAutoGUI."""
    try:
        import pyautogui
    except Exception as exc:
        raise RuntimeError(
            "PyAutoGUI no pudo inicializarse. Verifica DISPLAY/XAUTHORITY y que "
            "la sesión gráfica X11 esté activa."
        ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = PAUSA_PYAUTOGUI_S
    pyautogui.click(x, y)


def _diagnostico(imagen: Image.Image) -> None:
    """Vuelca el OCR del panel izquierdo para recalibrar la región."""
    lineas = leer_region(imagen, REGION_DIAGNOSTICO)
    LOGGER.debug(
        "Diagnóstico OCR del panel izquierdo (%d línea(s)).", len(lineas)
    )
    for linea in lineas:
        LOGGER.debug(
            "  bbox=%s confianza=%s texto=%r",
            linea["bbox"],
            linea["confianza"],
            linea["texto"],
        )


def abrir_cuaderno(
    espera_s: float, debug: bool, solo_detectar: bool = False
) -> dict[str, object]:
    """Sondea el panel hasta localizar el cuaderno y hace clic en su centro."""
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    inicio = time.perf_counter()
    limite = time.monotonic() + max(espera_s, 0.0)
    intentos = 0
    ultima_imagen: Image.Image | None = None
    ultimo: dict[str, object] = {
        "codigo": EXIT_NO_ENCONTRADO,
        "detalle": "sin lecturas",
    }

    # El OCR debe leer la ventana de Gemini, no la ventana que esté al frente.
    id_ventana_gemini = _activar_ventana_gemini()
    ventana_gemini = geometria_ventana(id_ventana_gemini)

    while True:
        intentos += 1
        imagen = capturar_pantalla()
        ultima_imagen = imagen
        tamano = imagen.size
        if tamano != (ANCHO_PANTALLA, ALTO_PANTALLA):
            raise RuntimeError(
                f"Pantalla {tamano[0]}x{tamano[1]}; las regiones se calibraron "
                f"para {ANCHO_PANTALLA}x{ALTO_PANTALLA}."
            )

        if debug:
            _diagnostico(imagen)

        busqueda = buscar_con_expansion(
            imagen,
            REGION_PANEL_IZQUIERDO,
            _localizar_objetivo,
            ventana=ventana_gemini,
            descripcion=f"'{OBJETIVO}' en panel izquierdo",
        )
        candidato = busqueda["candidato"]
        lineas = lineas_primer_nivel(busqueda)
        LOGGER.debug(
            "Intento %d: lineas_calibradas=%d candidato=%s busqueda=%s",
            intentos,
            len(lineas),
            candidato,
            resumen_busqueda(busqueda),
        )
        if candidato is not None:
            ultimo = {
                "codigo": EXIT_OK,
                "candidato": candidato,
                "nivel_busqueda": busqueda["nivel"],
                "niveles": resumen_busqueda(busqueda),
            }
            break
        if time.monotonic() >= limite:
            ultimo = {
                "codigo": EXIT_NO_ENCONTRADO,
                "detalle": "objetivo ausente en el panel izquierdo",
                "texto_ocr": [linea["texto"] for linea in lineas],
                "niveles": resumen_busqueda(busqueda),
            }
            break
        time.sleep(INTERVALO_SONDEO_S)

    ultimo["intentos"] = intentos
    ultimo["duracion_s"] = round(time.perf_counter() - inicio, 2)

    if ultimo["codigo"] != EXIT_OK:
        if ultima_imagen is not None:
            evidencia = [
                f"{linea['texto']}@{linea['bbox']}"
                for linea in leer_region(ultima_imagen, REGION_DIAGNOSTICO)
            ]
            LOGGER.warning(
                "Evidencia OCR del panel izquierdo: %s", evidencia
            )
        return ultimo

    candidato = ultimo["candidato"]
    x, y = candidato["centro"]
    if solo_detectar:
        LOGGER.info(
            "Objetivo localizado sin clic: texto=%r bbox=%s centro=(%d, %d) "
            "confianza=%s metodo=%s intentos=%d.",
            candidato["texto"],
            candidato["bbox"],
            x,
            y,
            candidato["confianza"],
            candidato["metodo"],
            intentos,
        )
        ultimo["clic"] = None
        return ultimo

    # El clic debe caer sobre la misma ventana que se leyó: se reconfirma el
    # foco justo antes de pulsar y se aborta si cambió.
    id_ventana = _activar_ventana_gemini()
    ultimo["ventana"] = f"{id_ventana:#x}"
    LOGGER.info(
        "Objetivo localizado: texto=%r bbox=%s centro=(%d, %d) confianza=%s "
        "metodo=%s intentos=%d.",
        candidato["texto"],
        candidato["bbox"],
        x,
        y,
        candidato["confianza"],
        candidato["metodo"],
        intentos,
    )
    _clic(x, y)
    LOGGER.info("Clic ejecutado en el cuaderno: (%d, %d).", x, y)
    ultimo["clic"] = [x, y]
    return ultimo


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Localiza 'TradingBitcoin' en el panel izquierdo y hace clic en él."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y vuelca el OCR del panel izquierdo.",
    )
    parser.add_argument(
        "--espera",
        type=float,
        default=0.0,
        help="Segundos de sondeo antes de dar el objetivo por ausente.",
    )
    parser.add_argument(
        "--solo-detectar",
        action="store_true",
        help="Localiza el objetivo y calcula el clic, pero no pulsa el ratón.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== abre_cuaderno: pid=%s display=%s espera_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera,
    )
    try:
        resultado = abrir_cuaderno(args.espera, args.debug, args.solo_detectar)
    except Exception as exc:
        LOGGER.exception("No se pudo abrir el cuaderno: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    codigo = int(resultado["codigo"])
    if codigo == EXIT_OK:
        accion = "Clic" if resultado.get("clic") else "Detección sin clic"
        print(
            f"[CUADERNO] {accion} en {resultado['candidato']['texto']!r}: "
            f"centro={resultado['candidato']['centro']} "
            f"bbox={resultado['candidato']['bbox']}.",
            flush=True,
        )
    else:
        print(
            f"[CUADERNO] '{OBJETIVO}' no encontrado en el panel izquierdo "
            f"(intentos={resultado['intentos']}, "
            f"niveles={resultado.get('niveles', '')}).",
            file=sys.stderr,
            flush=True,
        )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
