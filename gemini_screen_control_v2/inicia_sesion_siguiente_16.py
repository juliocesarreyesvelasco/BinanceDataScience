"""inicia_sesion_siguiente_16.py: Avanza la pantalla de cuenta de Google.

Acción única: espera una de las dos pantallas intermedias de Google y hace
clic en una coordenada fija, según corresponda:
- "Selecciona una cuenta": clic en la cuenta `CLICK_CUENTA`.
- "Demuestra que eres tú": clic en "Siguiente" `CLICK_SIGUIENTE`.

Los clics están hardcodeados para Chrome maximizado en 1920x1080. No escribe
credenciales.

Uso:
    venv/bin/python gemini_screen_control_v2/inicia_sesion_siguiente_16.py \
        [--debug] [--espera SEGUNDOS]

Códigos de salida:
- 0: pantalla detectada y clic ejecutado.
- 1: fallo de entorno, ventana, captura u OCR.
- 2: la pantalla de verificación no apareció dentro del tiempo de espera.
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
LOGGER_BASE = "gemini_screen_control_v2.inicia_sesion_siguiente"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ANCHO_PANTALLA = 1920
ALTO_PANTALLA = 1080
REGION_PANTALLA = (400, 360, 1500, 760)
FRAGMENTO_SELECCION_CUENTA = "Selecciona una cuenta"
FRAGMENTO_VERIFICACION = "Demuestra que eres"
CLICK_CUENTA = (1210, 498)
CLICK_SIGUIENTE = (1388, 685)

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
    objetivo_cuenta = normalizar(FRAGMENTO_SELECCION_CUENTA)
    objetivo_verificacion = normalizar(FRAGMENTO_VERIFICACION)
    for linea in lineas:
        texto = normalizar(str(linea["texto"]))
        if objetivo_verificacion in texto:
            return {**linea, "tipo_pantalla": "verificacion"}
        if objetivo_cuenta in texto:
            return {**linea, "tipo_pantalla": "seleccion_cuenta"}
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
            REGION_PANTALLA,
            _buscar_pantalla,
            ventana=ventana_bbox,
            descripcion="pantalla de cuenta/verificación de Google",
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
                "pantalla": candidato.get("tipo_pantalla"),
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


def pulsar_siguiente(espera_s: float, debug: bool) -> dict[str, object]:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    inicio = time.perf_counter()
    espera = _esperar_pantalla(espera_s, debug)
    if not espera.get("encontrado"):
        raise ErrorPaso(
            "No apareció la pantalla de selección de cuenta ni la de "
            f"verificación de Google (intentos={espera.get('intentos')}, "
            f"busqueda={espera.get('busqueda')}).",
            EXIT_PANTALLA,
        )

    ventana = _asegurar_ventana_login()
    pantalla = str(espera.get("pantalla") or "")
    if pantalla == "seleccion_cuenta":
        x, y = CLICK_CUENTA
        accion = "cuenta"
    else:
        x, y = CLICK_SIGUIENTE
        accion = "Siguiente"
    LOGGER.info(
        "Pantalla '%s' detectada; clic fijo en %s: (%d, %d).",
        pantalla,
        accion,
        x,
        y,
    )
    _clic(x, y)
    time.sleep(ESPERA_UI_S)
    resultado: dict[str, object] = {
        "codigo": EXIT_OK,
        "pantalla": pantalla,
        "ventana": f"{int(ventana['id']):#x}",
        "clic": [x, y],
        "intentos": espera.get("intentos"),
        "duracion_s": round(time.perf_counter() - inicio, 2),
    }
    LOGGER.info(
        "Clic de '%s' ejecutado: (%d, %d) duracion_s=%.2f.",
        accion,
        x,
        y,
        resultado["duracion_s"],
    )
    return resultado


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Espera la pantalla de selección de cuenta o verificación de "
            "Google y hace el clic fijo correspondiente."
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
        "===== inicia_sesion_siguiente: pid=%s display=%s espera_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera,
    )
    try:
        resultado = pulsar_siguiente(args.espera, args.debug)
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo pulsar 'Siguiente': %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[LOGIN] Clic en pantalla '{resultado['pantalla']}' ejecutado en "
        f"{resultado['clic']}.",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
