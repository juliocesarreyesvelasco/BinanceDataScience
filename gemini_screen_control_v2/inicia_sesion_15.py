"""inicia_sesion_15.py: Clic fijo en "Iniciar sesión" de Gemini.

Acción única: espera a que Gemini muestre el botón "Iniciar sesión" y hace
clic en la coordenada fija `CLICK_INICIAR_SESION`. El clic está hardcodeado
para Chrome maximizado en 1920x1080. No escribe credenciales ni navega: eso
lo hacen los scripts siguientes del flujo de inicio de sesión.

Uso:
    venv/bin/python gemini_screen_control_v2/inicia_sesion_15.py \
        [--debug] [--espera SEGUNDOS]

Códigos de salida:
- 0: pantalla detectada y clic ejecutado.
- 1: fallo de entorno, ventana, captura u OCR.
- 2: "Iniciar sesión" no apareció dentro del tiempo de espera.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

from busqueda_ocr_14 import (
    buscar_con_expansion,
    capturar_pantalla,
    enfocar_ventana,
    geometria_ventana,
    normalizar,
    resumen_busqueda,
    ventana_chrome_login,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.inicia_sesion"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ANCHO_PANTALLA = 1920
ALTO_PANTALLA = 1080
REGION_BOTON_INICIAR_SESION = (1600, 90, 1915, 160)
FRAGMENTO_PANTALLA = "Iniciar sesión"
CLICK_INICIAR_SESION = (1848, 120)

INTERVALO_SONDEO_S = 0.8
ESPERA_UI_S = 0.4
PAUSA_PYAUTOGUI_S = 0.15

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_PANTALLA = 2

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


def _buscar_pantalla(
    lineas: list[dict[str, object]],
) -> dict[str, object] | None:
    objetivo = normalizar(FRAGMENTO_PANTALLA)
    for linea in lineas:
        if objetivo in normalizar(str(linea["texto"])):
            return linea
    return None


def _asegurar_ventana_login() -> dict[str, object]:
    ventana = ventana_chrome_login()
    if ventana is None:
        raise RuntimeError(
            "No hay una ventana de Chrome abierta para el inicio de sesión."
        )
    enfocar_ventana(int(ventana["id"]), "Chrome (login)")
    return ventana


def _esperar_pantalla(espera_s: float, debug: bool) -> dict[str, object]:
    inicio = time.perf_counter()
    limite = time.monotonic() + max(espera_s, 0.0)
    intentos = 0
    ultimo: dict[str, object] = {
        "encontrado": False,
        "detalle": "sin lecturas",
    }
    while True:
        intentos += 1
        ventana = _asegurar_ventana_login()
        ventana_bbox = geometria_ventana(int(ventana["id"]))
        imagen = capturar_pantalla()
        if imagen.size != (ANCHO_PANTALLA, ALTO_PANTALLA):
            raise RuntimeError(
                f"Pantalla {imagen.size[0]}x{imagen.size[1]}; las regiones se "
                f"calibraron para {ANCHO_PANTALLA}x{ALTO_PANTALLA}."
            )
        busqueda = buscar_con_expansion(
            imagen,
            REGION_BOTON_INICIAR_SESION,
            _buscar_pantalla,
            ventana=ventana_bbox,
            descripcion=f"'{FRAGMENTO_PANTALLA}' de sesión cerrada",
        )
        candidato = busqueda["candidato"]
        LOGGER.debug(
            "Intento %d: candidato=%s busqueda=%s",
            intentos,
            candidato,
            resumen_busqueda(busqueda),
        )
        if candidato is not None:
            return {
                "encontrado": True,
                "candidato": candidato,
                "intentos": intentos,
                "ventana_id": int(ventana["id"]),
                "duracion_s": round(time.perf_counter() - inicio, 2),
            }
        ultimo = {
            "encontrado": False,
            "intentos": intentos,
            "busqueda": resumen_busqueda(busqueda),
            "duracion_s": round(time.perf_counter() - inicio, 2),
        }
        if debug:
            for nivel in busqueda.get("niveles") or []:
                if isinstance(nivel, dict):
                    LOGGER.debug(
                        "  nivel=%s region=%s textos=%s",
                        nivel.get("nombre"),
                        nivel.get("region"),
                        [
                            linea.get("texto")
                            for linea in (nivel.get("lineas") or [])
                        ],
                    )
        if time.monotonic() >= limite:
            return ultimo
        time.sleep(INTERVALO_SONDEO_S)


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


def iniciar_sesion(espera_s: float, debug: bool) -> dict[str, object]:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    inicio = time.perf_counter()
    espera = _esperar_pantalla(espera_s, debug)
    if not espera.get("encontrado"):
        raise ErrorPaso(
            f"No apareció '{FRAGMENTO_PANTALLA}' en la pantalla de Gemini "
            f"(intentos={espera.get('intentos')}, "
            f"busqueda={espera.get('busqueda')}).",
            EXIT_PANTALLA,
        )

    ventana = _asegurar_ventana_login()
    x, y = CLICK_INICIAR_SESION
    LOGGER.info(
        "Pantalla de sesión cerrada detectada; clic fijo en 'Iniciar sesión': "
        "(%d, %d).",
        x,
        y,
    )
    _clic(x, y)
    time.sleep(ESPERA_UI_S)
    resultado: dict[str, object] = {
        "codigo": EXIT_OK,
        "pantalla": FRAGMENTO_PANTALLA,
        "ventana": f"{int(ventana['id']):#x}",
        "clic": [x, y],
        "intentos": espera.get("intentos"),
        "duracion_s": round(time.perf_counter() - inicio, 2),
    }
    LOGGER.info(
        "Clic de inicio de sesión ejecutado: (%d, %d) duracion_s=%.2f.",
        x,
        y,
        resultado["duracion_s"],
    )
    return resultado


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Espera 'Iniciar sesión' en Gemini y hace clic fijo en el botón."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y muestra el detalle del OCR.",
    )
    parser.add_argument(
        "--espera",
        type=float,
        default=20.0,
        help="Segundos máximos de espera para que aparezca la pantalla.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== inicia_sesion: pid=%s display=%s espera_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera,
    )
    try:
        resultado = iniciar_sesion(args.espera, args.debug)
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo pulsar 'Iniciar sesión': %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[LOGIN] Clic en 'Iniciar sesión' ejecutado en {resultado['clic']}.",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
