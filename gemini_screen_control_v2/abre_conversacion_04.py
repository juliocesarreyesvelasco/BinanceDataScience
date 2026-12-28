"""abre_conversacion_04.py: Clic fijo en la primera conversación del cuaderno.

Acción única: enfoca Chrome/Gemini, verifica que tiene el foco real y hace
clic en la coordenada fija `CLICK_PRIMERA_CONVERSACION`. No usa OCR ni
comprueba que la conversación quedó abierta; el siguiente script
(`adjunta_archivo_05.py`) sondea el compositor antes de pulsar el `+`.

El clic está hardcodeado por decisión explícita para la primera conversación.
La espera previa da tiempo a que termine de cargarse la vista del cuaderno
tras el clic de `abre_cuaderno_03.py`.

Uso:
    venv/bin/python gemini_screen_control_v2/abre_conversacion_04.py \
        [--debug] [--pausa-previa SEGUNDOS]

Códigos de salida:
- 0: clic ejecutado.
- 1: fallo de entorno, ventana o foco.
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

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.abre_conversacion"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

# Coordenada fija de la primera conversación dentro del cuaderno abierto.
CLICK_PRIMERA_CONVERSACION = (1000, 698)

ESPERA_CARGA_CUADERNO_S = 2.0
ESPERA_UI_S = 0.4
PAUSA_PYAUTOGUI_S = 0.15

EXIT_OK = 0
EXIT_ENTORNO = 1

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


def _ventana_gemini() -> tuple[int, str, str]:
    """Localiza la ventana de Chrome cuyo título contiene Gemini."""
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
    return objetivo


def _asegurar_ventana_gemini(forzar: bool = False) -> int:
    """Confirma el foco en Chrome/Gemini y lo recupera si se perdió.

    No se usa `wmctrl -a Gemini` porque coincide también con títulos de
    terminal que contienen la palabra, y el clic caería en la ventana
    equivocada. Se identifica por clase `google-chrome.*` y título.
    """
    id_ventana, clase, titulo = _ventana_gemini()
    if not forzar:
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


def abrir_conversacion(pausa_previa_s: float) -> dict[str, object]:
    """Espera la carga del cuaderno y pulsa la coordenada fija."""
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    inicio = time.perf_counter()
    ventana = _asegurar_ventana_gemini()

    pausa = max(pausa_previa_s, 0.0)
    if pausa > 0:
        LOGGER.debug(
            "Esperando %.1f s a que cargue la vista del cuaderno.", pausa
        )
        time.sleep(pausa)
        # El foco pudo cambiar durante la espera; se confirma antes de pulsar.
        ventana = _asegurar_ventana_gemini()

    x, y = CLICK_PRIMERA_CONVERSACION
    LOGGER.info(
        "Clic fijo en la primera conversación (sin OCR): coordenada=(%d, %d).",
        x,
        y,
    )
    _clic(x, y)
    LOGGER.info(
        "Clic ejecutado en la primera conversación: (%d, %d).", x, y
    )
    time.sleep(ESPERA_UI_S)

    return {
        "codigo": EXIT_OK,
        "ventana": f"{ventana:#x}",
        "clic": [x, y],
        "pausa_previa_s": round(pausa, 2),
        "duracion_s": round(time.perf_counter() - inicio, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Hace clic fijo en la primera conversación del cuaderno abierto."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y muestra el detalle de ventana/foco.",
    )
    parser.add_argument(
        "--pausa-previa",
        type=float,
        default=ESPERA_CARGA_CUADERNO_S,
        help=(
            "Segundos de espera antes del clic para que cargue el cuaderno "
            f"(por defecto {ESPERA_CARGA_CUADERNO_S:.1f})."
        ),
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== abre_conversacion: pid=%s display=%s pausa_previa_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.pausa_previa,
    )
    try:
        resultado = abrir_conversacion(args.pausa_previa)
    except Exception as exc:
        LOGGER.exception("No se pudo abrir la primera conversación: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[CONVERSACION] Clic fijo ejecutado en {resultado['clic']} "
        "(sin OCR).",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
