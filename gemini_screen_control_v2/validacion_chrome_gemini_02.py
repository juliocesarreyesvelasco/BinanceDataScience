"""validacion_chrome_gemini_02.py: Valida que Chrome muestra Gemini con sesión.

Acción única: leer la pantalla y comprobar dos evidencias visuales.

1. La barra de direcciones contiene "gemini".
2. La zona superior derecha muestra "Probar" (sesión iniciada).

Se rechaza también la pantalla cuando en esa zona aparece "Iniciar sesión",
porque ese texto indica sesión cerrada y evita aceptar un estado ambiguo.

Las regiones iniciales están calibradas para la resolución y disposición
actuales. Si el texto no aparece en la región calibrada, la búsqueda se amplía
progresivamente (región ampliada, ventana de Chrome y pantalla completa) antes
de dar la validación por fallida. Usa `--debug` para volcar el OCR de la franja
superior con sus coordenadas y recalibrar si cambia la interfaz.

Uso:
    venv/bin/python gemini_screen_control_v2/validacion_chrome_gemini_02.py \
        [--debug] [--espera SEGUNDOS]

Códigos de salida:
- 0: Gemini visible y sesión iniciada.
- 1: fallo de entorno, captura u OCR.
- 2: la barra de direcciones no muestra Gemini.
- 3: Gemini visible, pero la sesión no está confirmada.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

from PIL import Image

from busqueda_ocr_14 import (
    buscar_con_expansion,
    capturar_pantalla,
    enfocar_ventana,
    geometria_ventana_activa,
    geometria_ventana_gemini,
    leer_region,
    normalizar,
    resumen_busqueda,
    ventana_chrome,
    ventana_gemini,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.validacion"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ANCHO_PANTALLA = 1920
ALTO_PANTALLA = 1080

# Regiones (x0, y0, x1, y1) sobre la captura completa, calibradas para Chrome
# maximizado en (0,0) a 1920x1080. La barra de direcciones arranca a la
# izquierda del icono de cuenta, sobre x≈150; el límite derecho excluye la zona
# de botones del navegador (~1800).
REGION_BARRA_DIRECCIONES = (100, 40, 1500, 95)
REGION_SUPERIOR_DERECHA = (1600, 90, 1915, 160)
# Franja amplia que solo se recorre con --debug para recalibrar.
REGION_DIAGNOSTICO = (0, 0, 1920, 200)

FRAGMENTO_PAGINA = "gemini"
FRAGMENTO_SESION_ACTIVA = "probar"
FRAGMENTO_SESION_CERRADA = "iniciarsesion"

INTERVALO_SONDEO_S = 1.5

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_PAGINA = 2
EXIT_SESION = 3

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


def _buscar(
    lineas: list[dict[str, object]], fragmento: str
) -> dict[str, object] | None:
    """Primera línea cuyo texto normalizado contiene `fragmento`."""
    objetivo = normalizar(fragmento)
    if not objetivo:
        return None
    for linea in lineas:
        if objetivo in normalizar(str(linea["texto"])):
            return linea
    return None


def _buscar_sesion_activa(
    lineas: list[dict[str, object]],
) -> dict[str, object] | None:
    """Localiza "Probar" sin aceptar palabras que solo lo contienen.

    La normalización convierte "Comprobar" en "comprobar", que contiene
    "probar". Se exige coincidencia exacta y, como respaldo, se descartan las
    líneas con ese falso positivo.
    """
    objetivo = normalizar(FRAGMENTO_SESION_ACTIVA)
    for linea in lineas:
        if normalizar(str(linea["texto"])) == objetivo:
            return linea
    for linea in lineas:
        texto = normalizar(str(linea["texto"]))
        if objetivo in texto and "comprobar" not in texto:
            return linea
    return None


def _diagnostico(imagen: Image.Image) -> None:
    """Vuelca el OCR de la franja superior para recalibrar regiones."""
    lineas = leer_region(imagen, REGION_DIAGNOSTICO)
    LOGGER.debug("Diagnóstico OCR de la franja superior (%d línea(s)).", len(lineas))
    for linea in lineas:
        LOGGER.debug(
            "  bbox=%s confianza=%s texto=%r",
            linea["bbox"],
            linea["confianza"],
            linea["texto"],
        )


def _validar_una_vez(imagen: Image.Image) -> dict[str, object]:
    ventana = geometria_ventana_gemini() or geometria_ventana_activa()
    busqueda_pagina = buscar_con_expansion(
        imagen,
        REGION_BARRA_DIRECCIONES,
        lambda lineas: _buscar(lineas, FRAGMENTO_PAGINA),
        ventana=ventana,
        descripcion="'gemini' en barra de direcciones",
    )
    busqueda_sesion = buscar_con_expansion(
        imagen,
        REGION_SUPERIOR_DERECHA,
        _buscar_sesion_activa,
        ventana=ventana,
        descripcion="'Probar' de sesión iniciada",
    )

    pagina = busqueda_pagina["candidato"]
    sesion_activa = busqueda_sesion["candidato"]
    lineas_sesion = []
    niveles_sesion = busqueda_sesion.get("niveles") or []
    if isinstance(niveles_sesion, list) and niveles_sesion:
        ultimo_sesion = niveles_sesion[-1]
        if isinstance(ultimo_sesion, dict):
            lineas_sesion = ultimo_sesion.get("lineas") or []
    sesion_cerrada = _buscar(lineas_sesion, FRAGMENTO_SESION_CERRADA)

    if pagina is None:
        codigo = EXIT_PAGINA
    elif sesion_activa is None or sesion_cerrada is not None:
        codigo = EXIT_SESION
    else:
        codigo = EXIT_OK

    lineas_barra = busqueda_pagina.get("niveles") or []
    textos_barra: list[str] = []
    if isinstance(lineas_barra, list) and lineas_barra:
        primero_barra = lineas_barra[0]
        if isinstance(primero_barra, dict):
            textos_barra = [
                str(linea["texto"])
                for linea in (primero_barra.get("lineas") or [])
            ]
    textos_sesion = [str(linea["texto"]) for linea in lineas_sesion]

    return {
        "codigo": codigo,
        "pagina": {
            "fragmento": FRAGMENTO_PAGINA,
            "encontrado": pagina is not None,
            "linea": pagina,
            "texto_ocr": textos_barra,
            "busqueda": resumen_busqueda(busqueda_pagina),
        },
        "sesion": {
            "fragmento_activa": FRAGMENTO_SESION_ACTIVA,
            "activa": sesion_activa is not None,
            "fragmento_cerrada": FRAGMENTO_SESION_CERRADA,
            "cerrada": sesion_cerrada is not None,
            "linea": sesion_activa,
            "texto_ocr": textos_sesion,
            "busqueda": resumen_busqueda(busqueda_sesion),
        },
    }


def _evidencia(imagen: Image.Image) -> None:
    """Resumen OCR de la franja superior cuando la validación falla.

    Se ejecuta una sola vez al final, no en cada sondeo, para conservar en
    `logs/gemini.log` la evidencia necesaria ante una deriva de calibración.
    """
    lineas = leer_region(imagen, REGION_DIAGNOSTICO)
    resumen = [
        f"{linea['texto']}@{linea['bbox']}" for linea in lineas
    ]
    LOGGER.warning("Evidencia OCR de la franja superior: %s", resumen)


def _enfocar_chrome_gemini() -> bool:
    """Trae al frente la ventana de Chrome/Gemini antes de capturar."""
    ventana = ventana_gemini() or ventana_chrome()
    if ventana is None:
        return False
    try:
        enfocar_ventana(int(ventana["id"]), "Chrome/Gemini")
    except Exception as exc:
        LOGGER.debug("No se pudo enfocar Chrome/Gemini: %s", exc)
    return True


def validar(espera_s: float, debug: bool) -> dict[str, object]:
    """Sondea la pantalla hasta validar o agotar `espera_s`."""
    inicio = time.perf_counter()
    limite = time.monotonic() + max(espera_s, 0.0)
    intentos = 0
    ultimo: dict[str, object] = {
        "codigo": EXIT_ENTORNO,
        "detalle": "sin lecturas",
    }
    hubo_captura = False
    ultima_imagen: Image.Image | None = None

    while True:
        intentos += 1
        if not _enfocar_chrome_gemini():
            if time.monotonic() >= limite:
                raise RuntimeError(
                    "No hay una ventana de Chrome/Gemini abierta para validar "
                    f"tras {espera_s:.1f} s."
                )
            time.sleep(0.5)
            intentos -= 1
            continue
        try:
            imagen = capturar_pantalla()
        except Exception as exc:
            LOGGER.error("Captura fallida en el intento %d: %s", intentos, exc)
            ultimo = {"codigo": EXIT_ENTORNO, "detalle": str(exc)}
            if time.monotonic() >= limite:
                raise
            time.sleep(INTERVALO_SONDEO_S)
            continue

        hubo_captura = True
        ultima_imagen = imagen
        tamano = imagen.size
        if tamano != (ANCHO_PANTALLA, ALTO_PANTALLA):
            LOGGER.error(
                "Pantalla %dx%d distinta de la calibrada %dx%d.",
                tamano[0],
                tamano[1],
                ANCHO_PANTALLA,
                ALTO_PANTALLA,
            )
            raise RuntimeError(
                f"Pantalla {tamano[0]}x{tamano[1]}; las regiones se calibraron "
                f"para {ANCHO_PANTALLA}x{ALTO_PANTALLA}."
            )

        if debug:
            _diagnostico(imagen)

        ultimo = _validar_una_vez(imagen)
        LOGGER.debug(
            "Intento %d: codigo=%d pagina=%s activa=%s cerrada=%s "
            "barra=%s derecha=%s",
            intentos,
            ultimo["codigo"],
            ultimo["pagina"]["encontrado"],
            ultimo["sesion"]["activa"],
            ultimo["sesion"]["cerrada"],
            ultimo["pagina"]["texto_ocr"],
            ultimo["sesion"]["texto_ocr"],
        )
        if ultimo["codigo"] == EXIT_OK:
            break
        # Si la pantalla ya muestra "Iniciar sesión" no tiene sentido seguir
        # sondeando: el suborquestador iniciará sesión de inmediato.
        if ultimo["codigo"] == EXIT_SESION and ultimo["sesion"]["cerrada"]:
            break
        if time.monotonic() >= limite:
            break
        time.sleep(INTERVALO_SONDEO_S)

    ultimo["intentos"] = intentos
    ultimo["duracion_s"] = round(time.perf_counter() - inicio, 2)
    if not hubo_captura:
        ultimo["codigo"] = EXIT_ENTORNO
    elif ultimo["codigo"] != EXIT_OK and ultima_imagen is not None:
        _evidencia(ultima_imagen)
    return ultimo


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Valida que Chrome muestra Gemini con la sesión iniciada."
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y vuelca el OCR de la franja superior.",
    )
    parser.add_argument(
        "--espera",
        type=float,
        default=0.0,
        help="Segundos de sondeo continuo antes de dar la validación por fallida.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== validacion_chrome_gemini: pid=%s display=%s espera_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera,
    )
    try:
        resultado = validar(args.espera, args.debug)
    except Exception as exc:
        LOGGER.exception("Validación abortada: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    codigo = int(resultado["codigo"])
    if codigo == EXIT_OK:
        LOGGER.info(
            "Validación correcta: Gemini visible y sesión iniciada "
            "(intentos=%s duracion_s=%s).",
            resultado["intentos"],
            resultado["duracion_s"],
        )
        print("[VALIDACION] Gemini visible y sesión iniciada.", flush=True)
    elif codigo == EXIT_PAGINA:
        LOGGER.error(
            "La barra de direcciones no muestra Gemini (intentos=%s): %s "
            "busqueda=%s",
            resultado["intentos"],
            resultado["pagina"]["texto_ocr"],
            resultado["pagina"]["busqueda"],
        )
        print(
            "[VALIDACION] La barra de direcciones no muestra 'gemini'.",
            file=sys.stderr,
            flush=True,
        )
    else:
        LOGGER.error(
            "Sesión no confirmada (intentos=%s): activa=%s cerrada=%s "
            "texto=%s busqueda=%s",
            resultado["intentos"],
            resultado["sesion"]["activa"],
            resultado["sesion"]["cerrada"],
            resultado["sesion"]["texto_ocr"],
            resultado["sesion"]["busqueda"],
        )
        print(
            "[VALIDACION] Gemini visible, pero la sesión no está confirmada.",
            file=sys.stderr,
            flush=True,
        )

    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
