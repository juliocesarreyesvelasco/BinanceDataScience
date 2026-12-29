"""inicia_sesion_contraseña_17.py: Teclea la contraseña y pulsa "Siguiente".

Acción única: espera la pantalla de contraseña de Google, hace clic en el
campo fijo, teclea el valor de `GEMINI_PASSWORD` del `.env` y hace clic en el
botón fijo "Siguiente". Los clics están hardcodeados para Chrome maximizado en
1920x1080. La contraseña nunca se registra en logs ni en la salida JSON.

Uso:
    venv/bin/python gemini_screen_control_v2/inicia_sesion_contraseña_17.py \
        [--debug] [--espera SEGUNDOS]

Códigos de salida:
- 0: contraseña tecleada y clic en "Siguiente" ejecutado.
- 1: fallo de entorno, ventana, captura, OCR o PyAutoGUI.
- 2: la pantalla de contraseña no apareció dentro del tiempo de espera.
- 3: falta la variable `GEMINI_PASSWORD` en `.env`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv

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
LOGGER_BASE = "gemini_screen_control_v2.inicia_sesion_contrasena"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ANCHO_PANTALLA = 1920
ALTO_PANTALLA = 1080
REGION_PANTALLA = (400, 360, 1500, 760)
FRAGMENTOS_PANTALLA = ("Introduce tu contraseña", "Julio Cesar Reyes")
CLICK_CAMPO_PASSWORD = (1215, 540)
CLICK_SIGUIENTE = (1388, 685)

VARIABLE_PASSWORD = "GEMINI_PASSWORD"

INTERVALO_SONDEO_S = 0.8
ESPERA_UI_S = 0.4
INTERVALO_TECLADO_S = 0.05
PAUSA_PYAUTOGUI_S = 0.15

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_PANTALLA = 2
EXIT_PASSWORD = 3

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


def _leer_password() -> str:
    """Lee `GEMINI_PASSWORD` del `.env`; falla si no está definida."""
    load_dotenv(PROJECT_ROOT / ".env")
    password = os.environ.get(VARIABLE_PASSWORD, "")
    if not password:
        raise ErrorPaso(
            f"Falta la variable {VARIABLE_PASSWORD} en el archivo .env.",
            EXIT_PASSWORD,
        )
    return password


def _buscar_pantalla(
    lineas: list[dict[str, object]],
) -> dict[str, object] | None:
    objetivos = [normalizar(texto) for texto in FRAGMENTOS_PANTALLA]
    for linea in lineas:
        texto = normalizar(str(linea["texto"]))
        if any(objetivo in texto for objetivo in objetivos):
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
            REGION_PANTALLA,
            _buscar_pantalla,
            ventana=ventana_bbox,
            descripcion="pantalla de contraseña de Google",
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


def _pyautogui():
    """Importa PyAutoGUI con un mensaje claro si no hay sesión gráfica."""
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


def _teclear_password(password: str) -> None:
    """Enfoca el campo, limpia restos y teclea la contraseña."""
    pyautogui = _pyautogui()
    campo_x, campo_y = CLICK_CAMPO_PASSWORD
    boton_x, boton_y = CLICK_SIGUIENTE
    pyautogui.click(campo_x, campo_y)
    time.sleep(ESPERA_UI_S)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.press("backspace")
    time.sleep(ESPERA_UI_S)
    pyautogui.write(password, interval=INTERVALO_TECLADO_S)
    time.sleep(ESPERA_UI_S)
    pyautogui.click(boton_x, boton_y)
    time.sleep(ESPERA_UI_S)


def ingresar_password(espera_s: float, debug: bool) -> dict[str, object]:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    password = _leer_password()
    inicio = time.perf_counter()
    espera = _esperar_pantalla(espera_s, debug)
    if not espera.get("encontrado"):
        raise ErrorPaso(
            "No apareció la pantalla de contraseña de Google "
            f"(intentos={espera.get('intentos')}, "
            f"busqueda={espera.get('busqueda')}).",
            EXIT_PANTALLA,
        )

    ventana = _asegurar_ventana_login()
    campo_x, campo_y = CLICK_CAMPO_PASSWORD
    boton_x, boton_y = CLICK_SIGUIENTE
    LOGGER.info(
        "Pantalla de contraseña detectada; tecleando %s y pulsando 'Siguiente'.",
        VARIABLE_PASSWORD,
    )
    _teclear_password(password)
    resultado: dict[str, object] = {
        "codigo": EXIT_OK,
        "pantalla": "contraseña",
        "ventana": f"{int(ventana['id']):#x}",
        "clics": [[campo_x, campo_y], [boton_x, boton_y]],
        "password_variable": VARIABLE_PASSWORD,
        "password_tecleada": True,
        "intentos": espera.get("intentos"),
        "duracion_s": round(time.perf_counter() - inicio, 2),
    }
    LOGGER.info(
        "Contraseña tecleada y clic en 'Siguiente': (%d, %d) duracion_s=%.2f.",
        boton_x,
        boton_y,
        resultado["duracion_s"],
    )
    return resultado


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Espera la pantalla de contraseña de Google, teclea "
            f"{VARIABLE_PASSWORD} y pulsa 'Siguiente'."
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
        "===== inicia_sesion_contraseña: pid=%s display=%s espera_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera,
    )
    try:
        resultado = ingresar_password(args.espera, args.debug)
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo ingresar la contraseña: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[LOGIN] Contraseña tecleada desde {VARIABLE_PASSWORD}; clic en "
        f"'Siguiente' en {resultado['clics'][-1]}.",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
