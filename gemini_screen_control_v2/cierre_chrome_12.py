"""cierre_chrome_12.py: Cierra la pestaña o ventana actual de Chrome/Gemini.

Primero intenta cerrar la pestaña de Gemini con Ctrl+W. Si la pestaña no se
cierra, o si no se encuentra por título pero queda una ventana de Chrome
abierta, escala hasta cerrar la ventana completa: Alt+F4, Ctrl+Shift+W,
`wmctrl -ic` y, como último recurso, terminar el proceso dueño de la ventana.

En el caso normal solo cierra la pestaña de Gemini: si había más pestañas, la
ventana permanece pero deja de mostrar Gemini.

Uso:
    venv/bin/python gemini_screen_control_v2/cierre_chrome_12.py [--debug]
        [--espera SEGUNDOS]

Códigos de salida:
- 0: pestaña/ventana cerrada o no había Chrome abierto.
- 1: fallo de entorno o la ventana siguió visible tras los fallbacks.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.cierre_chrome"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ESPERA_CIERRE_S = 8.0
INTERVALO_SONDEO_S = 0.25
PAUSA_PYAUTOGUI_S = 0.15
ESPERA_UI_S = 0.4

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


def _es_ventana_chrome(clase: str, titulo: str) -> bool:
    normalizada = clase.lower()
    return "chrome" in normalizada or "chromium" in normalizada


def _ventana_gemini() -> tuple[int, str, str] | None:
    for ventana in _ventanas():
        if _es_ventana_chrome(ventana[1], ventana[2]) and "gemini" in ventana[2].lower():
            return ventana
    return None


def _ventana_chrome() -> tuple[int, str, str] | None:
    for ventana in _ventanas():
        if _es_ventana_chrome(ventana[1], ventana[2]):
            return ventana
    return None


def _ventana_por_id(id_ventana: int) -> tuple[int, str, str] | None:
    for ventana in _ventanas():
        if ventana[0] == id_ventana:
            return ventana
    return None


def _enfocar(id_ventana: int) -> None:
    try:
        resultado = subprocess.run(
            ["wmctrl", "-i", "-a", f"0x{id_ventana:08x}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"No se pudo enfocar Chrome/Gemini: {exc}") from exc
    if resultado.returncode != 0:
        raise RuntimeError(
            "wmctrl no pudo enfocar Chrome/Gemini: "
            f"{resultado.stderr.strip() or 'sin salida'}"
        )
    time.sleep(ESPERA_UI_S)
    activa = _id_ventana_activa()
    if activa is not None and activa != id_ventana:
        raise RuntimeError(
            "El foco quedó en otra ventana "
            f"({activa:#x}) en lugar de Chrome/Gemini ({id_ventana:#x})."
        )


def _esperar(condicion, espera_s: float) -> bool:
    limite = time.monotonic() + max(espera_s, 0.0)
    while True:
        if condicion():
            return True
        if time.monotonic() >= limite:
            return False
        time.sleep(INTERVALO_SONDEO_S)


def _enviar_atajo(
    id_ventana: int, teclas: tuple[str, ...], etiqueta: str
) -> bool:
    try:
        _enfocar(id_ventana)
        pyautogui = _pyautogui()
        pyautogui.hotkey(*teclas)
        LOGGER.info("%s enviado a Chrome/Gemini (%#x).", etiqueta, id_ventana)
        return True
    except Exception as exc:
        LOGGER.warning(
            "No se pudo enviar %s a la ventana %#x: %s",
            etiqueta,
            id_ventana,
            exc,
        )
        return False


def _cerrar_con_wmctrl(id_ventana: int) -> bool:
    try:
        resultado = subprocess.run(
            ["wmctrl", "-i", "-c", f"0x{id_ventana:08x}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        LOGGER.warning("No se pudo ejecutar wmctrl -ic: %s", exc)
        return False
    if resultado.returncode != 0:
        LOGGER.warning(
            "wmctrl -ic falló para %#x: %s",
            id_ventana,
            resultado.stderr.strip() or "sin salida",
        )
        return False
    LOGGER.info("wmctrl -ic enviado a Chrome/Gemini (%#x).", id_ventana)
    return True


def _pid_de_ventana(id_ventana: int) -> int | None:
    if shutil.which("xdotool") is None:
        return None
    try:
        resultado = subprocess.run(
            ["xdotool", "getwindowpid", str(id_ventana)],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    salida = resultado.stdout.strip()
    if resultado.returncode == 0 and salida.isdigit():
        return int(salida)
    return None


def _matar_proceso_ventana(id_ventana: int, espera_s: float) -> bool:
    pid = _pid_de_ventana(id_ventana)
    if pid is None:
        LOGGER.warning(
            "No se obtuvo el PID de la ventana Chrome %#x para el fallback final.",
            id_ventana,
        )
        return False
    try:
        os.kill(pid, signal.SIGTERM)
        LOGGER.warning(
            "Fallback final: SIGTERM enviado al proceso de Chrome pid=%d.", pid
        )
    except OSError as exc:
        LOGGER.warning("No se pudo enviar SIGTERM a pid=%d: %s", pid, exc)
        return False
    if _esperar(lambda: _ventana_por_id(id_ventana) is None, min(espera_s, 5.0)):
        LOGGER.info("Ventana Chrome %#x cerrada tras SIGTERM a pid=%d.", id_ventana, pid)
        return True
    try:
        os.kill(pid, signal.SIGKILL)
        LOGGER.warning(
            "Fallback final: SIGKILL enviado al proceso de Chrome pid=%d.", pid
        )
    except OSError as exc:
        LOGGER.warning("No se pudo enviar SIGKILL a pid=%d: %s", pid, exc)
        return False
    return _esperar(lambda: _ventana_por_id(id_ventana) is None, espera_s)


def _resultado(
    inicio: float, motivo: str, metodo: str, id_ventana: int
) -> dict[str, object]:
    duracion = round(time.perf_counter() - inicio, 2)
    LOGGER.info(
        "Chrome/Gemini cerrado (%s, ventana=%#x) en %.2f s.",
        metodo,
        id_ventana,
        duracion,
    )
    return {
        "codigo": EXIT_OK,
        "cerrada": True,
        "motivo": motivo,
        "metodo": metodo,
        "ventana": f"0x{id_ventana:08x}",
        "duracion_s": duracion,
    }


def cerrar_pestana(espera_s: float) -> dict[str, object]:
    """Cierra la pestaña de Gemini o, como fallback, la ventana completa."""
    inicio = time.perf_counter()
    # Espera breve por si la ventana acaba de perder el foco o abrirse.
    fin_busqueda = time.monotonic() + min(2.0, max(0.5, espera_s))
    ventana = _ventana_gemini()
    while ventana is None and time.monotonic() < fin_busqueda:
        time.sleep(INTERVALO_SONDEO_S)
        ventana = _ventana_gemini()

    es_gemini = ventana is not None
    if ventana is None:
        ventana = _ventana_chrome()
    if ventana is None:
        LOGGER.info("No hay ventana de Chrome abierta; nada que cerrar.")
        return {
            "codigo": EXIT_OK,
            "cerrada": False,
            "motivo": "ventana de Chrome no encontrada",
            "duracion_s": round(time.perf_counter() - inicio, 2),
        }

    id_ventana, clase, titulo = ventana
    LOGGER.debug(
        "Ventana Chrome a cerrar: id=%#x clase=%s titulo=%r es_gemini=%s.",
        id_ventana,
        clase,
        titulo,
        es_gemini,
    )

    if es_gemini:
        if _enviar_atajo(id_ventana, ("ctrl", "w"), "Ctrl+W"):
            if _esperar(lambda: _ventana_gemini() is None, espera_s):
                return _resultado(
                    inicio,
                    "pestaña de Gemini cerrada",
                    "Ctrl+W",
                    id_ventana,
                )
        LOGGER.warning(
            "Ctrl+W no cerró la pestaña de Gemini; se cierra la ventana completa."
        )

    for teclas, etiqueta, motivo in (
        (("alt", "f4"), "Alt+F4", "ventana de Chrome cerrada con Alt+F4"),
        (
            ("ctrl", "shift", "w"),
            "Ctrl+Shift+W",
            "ventana de Chrome cerrada con Ctrl+Shift+W",
        ),
    ):
        if _enviar_atajo(id_ventana, teclas, etiqueta):
            if _esperar(
                lambda: _ventana_por_id(id_ventana) is None, espera_s
            ):
                return _resultado(inicio, motivo, etiqueta, id_ventana)

    if _cerrar_con_wmctrl(id_ventana):
        if _esperar(lambda: _ventana_por_id(id_ventana) is None, espera_s):
            return _resultado(
                inicio,
                "ventana de Chrome cerrada con wmctrl",
                "wmctrl -ic",
                id_ventana,
            )

    if _matar_proceso_ventana(id_ventana, espera_s):
        return _resultado(
            inicio,
            "proceso de Chrome terminado como fallback final",
            "SIGTERM/SIGKILL",
            id_ventana,
        )

    raise RuntimeError(
        "La ventana de Chrome siguió visible tras Ctrl+W, Alt+F4, "
        f"Ctrl+Shift+W, wmctrl y terminación del proceso (ventana={id_ventana:#x})."
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Cierra la pestaña actual de Chrome/Gemini con Ctrl+W y, si no "
            "responde, la ventana completa mediante fallbacks."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y muestra el detalle de ventanas.",
    )
    parser.add_argument(
        "--espera",
        type=float,
        default=ESPERA_CIERRE_S,
        help=f"Segundos de espera para confirmar el cierre (por defecto {ESPERA_CIERRE_S:.0f}).",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== cierre_chrome: pid=%s display=%s espera_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera,
    )
    if not os.environ.get("DISPLAY"):
        print(
            "[ERROR] DISPLAY no está definido. Esta acción requiere X11.",
            file=sys.stderr,
            flush=True,
        )
        return EXIT_ENTORNO

    try:
        resultado = cerrar_pestana(args.espera)
    except Exception as exc:
        LOGGER.exception("No se pudo cerrar Chrome/Gemini: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[CIERRE] {resultado['motivo']} (cerrada={resultado['cerrada']}).",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return int(resultado["codigo"])


if __name__ == "__main__":
    raise SystemExit(main())
