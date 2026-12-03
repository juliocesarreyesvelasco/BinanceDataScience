"""adjuntar_archivo_05.py: Adjunta el snapshot Bitcoin_*_5.csv al chat de Gemini."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from pathlib import Path

import verificacion_clicks_04 as verificacion

LOGGER = logging.getLogger("binance_orquestador.gemini")

DIRECTORIO_SNAPSHOTS = Path(__file__).resolve().parent.parent / "outputs" / "btcusdt"
PATRON_SNAPSHOT = re.compile(r"^Bitcoin_\d{4}_\d{4}_5\.csv$")

# Coordenadas relativas calibradas para 1920x1080 con Chrome maximizado.
COORD_BOTON_MAS_X = 806
COORD_BOTON_MAS_Y = 951
COORD_SUBIR_X = 840
COORD_SUBIR_Y = 584
COORD_RECIENTES_X = 480
COORD_RECIENTES_Y = 127

TITULOS_DIALOGO = ("abrir archivo", "open file", "seleccionar archivo")
TIMEOUT_DIALOGO = 10.0
TIMEOUT_CIERRE = 4.0


def _env_gui() -> dict:
    """Entorno con DISPLAY/XAUTHORITY para invocar herramientas X11."""
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    env.setdefault("XAUTHORITY", f"{Path.home()}/.Xauthority")
    return env


def _coord_env(nombre: str, defecto: int) -> int:
    valor = os.getenv(nombre)
    if valor is None:
        return defecto
    try:
        return max(0, int(valor))
    except ValueError:
        LOGGER.warning("Valor inválido en %s=%r; se usa %s.", nombre, valor, defecto)
        return defecto


def buscar_snapshot_bitcoin(directorio: Path = DIRECTORIO_SNAPSHOTS) -> Path | None:
    """Devuelve el snapshot Bitcoin_DDMM_HHMM_5.csv más reciente o None."""
    try:
        candidatos = [
            ruta
            for ruta in directorio.iterdir()
            if ruta.is_file() and PATRON_SNAPSHOT.match(ruta.name)
        ]
    except OSError as e:
        LOGGER.error("No se pudo leer %s: %s", directorio, e)
        return None

    if not candidatos:
        LOGGER.error("No hay ningún snapshot %s en %s.", PATRON_SNAPSHOT.pattern, directorio)
        return None

    def _mtime(ruta: Path) -> float:
        try:
            return ruta.stat().st_mtime
        except OSError:
            return 0.0

    return max(candidatos, key=_mtime)


def _listar_ventanas() -> list[dict]:
    """Lista ventanas con geometría vía wmctrl -lG."""
    try:
        salida = subprocess.check_output(
            ["wmctrl", "-lG"], env=_env_gui(), text=True, stderr=subprocess.DEVNULL
        )
    except Exception as e:
        LOGGER.warning("No se pudo listar ventanas con wmctrl: %s", e)
        return []

    ventanas = []
    for linea in salida.splitlines():
        partes = linea.split(None, 7)
        if len(partes) < 8:
            continue
        win_id, escritorio, x, y, ancho, alto, _host, titulo = partes
        try:
            geometria = (int(x), int(y), int(ancho), int(alto))
        except ValueError:
            continue
        ventanas.append(
            {"id": win_id, "escritorio": escritorio, "geometria": geometria, "titulo": titulo}
        )
    return ventanas


def _buscar_dialogo() -> dict | None:
    """Devuelve la ventana del diálogo de archivos si está abierta."""
    for ventana in _listar_ventanas():
        titulo = ventana["titulo"].lower()
        if "google chrome" in titulo or "gemini" in titulo:
            continue
        if any(patron in titulo for patron in TITULOS_DIALOGO):
            return ventana
    return None


def _esperar_dialogo(timeout: float = TIMEOUT_DIALOGO) -> dict | None:
    """Espera a que aparezca el diálogo 'Abrir archivos'."""
    inicio = time.time()
    while time.time() - inicio < timeout:
        ventana = _buscar_dialogo()
        if ventana:
            return ventana
        time.sleep(0.3)
    return None


def _esperar_cierre_dialogo(timeout: float = TIMEOUT_CIERRE) -> bool:
    """Espera a que el diálogo desaparezca tras elegir el archivo."""
    inicio = time.time()
    while time.time() - inicio < timeout:
        if not _buscar_dialogo():
            return True
        time.sleep(0.3)
    return False


def _activar_dialogo() -> bool:
    """Trae el diálogo al frente para que reciba las pulsaciones."""
    ventana = _buscar_dialogo()
    if not ventana:
        return False
    subprocess.run(
        ["wmctrl", "-ia", ventana["id"]], env=_env_gui(), check=False, stderr=subprocess.DEVNULL
    )
    time.sleep(0.3)
    return True


def _clic(x: int, y: int, descripcion: str) -> None:
    """Mueve el cursor y pulsa una coordenada absoluta de pantalla."""
    import pyautogui

    ancho, alto = pyautogui.size()
    if not (0 <= x < ancho and 0 <= y < alto):
        raise ValueError(f"Coordenada ({x}, {y}) fuera de pantalla {ancho}x{alto}.")
    if (ancho, alto) != (1920, 1080):
        LOGGER.warning(
            "Resolución %sx%s distinta de 1920x1080; recalibra las coordenadas.", ancho, alto
        )

    LOGGER.info("Clic en (%s, %s): %s", x, y, descripcion)
    pyautogui.moveTo(x, y, duration=0.6)
    time.sleep(0.2)
    pyautogui.click()


def _xdotool(*argumentos: str) -> bool:
    """Ejecuta xdotool y devuelve si el comando terminó correctamente."""
    try:
        resultado = subprocess.run(
            ["xdotool", *argumentos],
            env=_env_gui(),
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
    except FileNotFoundError:
        LOGGER.error("xdotool no está instalado; no se puede escribir la ruta del archivo.")
        return False
    except OSError as e:
        LOGGER.error("No se pudo ejecutar xdotool: %s", e)
        return False

    if resultado.returncode != 0:
        LOGGER.warning("xdotool %s falló: %s", " ".join(argumentos), resultado.stderr.strip())
        return False
    return True


def _escribir(texto: str) -> bool:
    return _xdotool("type", "--clearmodifiers", "--delay", "20", texto)


def _pulsar(tecla: str) -> bool:
    return _xdotool("key", "--clearmodifiers", tecla)


def _adjuntar_por_recientes(archivo: Path, offset_x: int, offset_y: int) -> bool:
    """Intenta adjuntar el archivo desde la vista 'Recientes' del diálogo."""
    _clic(
        offset_x + _coord_env("GEMINI_RECIENTES_X", COORD_RECIENTES_X),
        offset_y + _coord_env("GEMINI_RECIENTES_Y", COORD_RECIENTES_Y),
        "la vista 'Recientes' del diálogo",
    )
    time.sleep(0.8)

    # Ctrl+F enfoca el buscador del diálogo; si el gestor no lo soporta, el
    # texto igualmente activa la búsqueda por escritura y el fallback cubre el resto.
    if not _pulsar("ctrl+f"):
        return False
    time.sleep(0.3)
    if not _escribir(archivo.name):
        return False
    time.sleep(1.0)
    _pulsar("Return")
    return _esperar_cierre_dialogo()


def _adjuntar_por_ruta(archivo: Path) -> bool:
    """Fallback: escribe la ruta completa con Ctrl+L y confirma con Enter."""
    if not _buscar_dialogo():
        # El diálogo se cerró entre el timeout y el fallback: el archivo sí se abrió.
        return True
    if not _activar_dialogo():
        return False
    if not _pulsar("ctrl+l"):
        return False
    time.sleep(0.4)
    _pulsar("ctrl+a")
    if not _escribir(str(archivo)):
        return False
    time.sleep(0.5)
    _pulsar("Return")
    return _esperar_cierre_dialogo()


def adjuntar_archivo_bitcoin(
    offset_x: int = 0,
    offset_y: int = 0,
    ruta: Path | None = None,
    timeout_dialogo: float = TIMEOUT_DIALOGO,
) -> bool:
    """Adjunta el snapshot Bitcoin_*_5.csv al chat abierto en Chrome/Gemini.

    Primero intenta localizarlo en 'Recientes' del diálogo de archivos; si no
    aparece, escribe la ruta completa como respaldo.
    """
    archivo = Path(ruta) if ruta is not None else buscar_snapshot_bitcoin()
    if archivo is None:
        return False
    if not archivo.is_file():
        LOGGER.error("El snapshot indicado no existe: %s", archivo)
        return False

    if not verificacion.ventana_activa_es_navegador():
        LOGGER.error(
            "La ventana activa no es Chrome/Chromium; se aborta el adjuntado "
            "para no pulsar otra aplicación."
        )
        return False

    LOGGER.info(">> [PASO 4] Adjuntando el snapshot %s.", archivo.name)
    try:
        _clic(
            offset_x + _coord_env("GEMINI_MAS_X", COORD_BOTON_MAS_X),
            offset_y + _coord_env("GEMINI_MAS_Y", COORD_BOTON_MAS_Y),
            "el botón '+' del cuadro de mensaje",
        )
        time.sleep(1.0)
        _clic(
            offset_x + _coord_env("GEMINI_SUBIR_X", COORD_SUBIR_X),
            offset_y + _coord_env("GEMINI_SUBIR_Y", COORD_SUBIR_Y),
            "la opción 'Subir archivos'",
        )

        if not _esperar_dialogo(timeout_dialogo):
            LOGGER.error("No apareció el diálogo de archivos tras 'Subir archivos'.")
            return False

        if _adjuntar_por_recientes(archivo, offset_x, offset_y):
            LOGGER.info("Snapshot %s adjuntado desde 'Recientes'.", archivo.name)
            return True

        LOGGER.warning(
            "El archivo no se abrió desde 'Recientes'; se reintenta con la ruta completa."
        )
        if _adjuntar_por_ruta(archivo):
            LOGGER.info("Snapshot %s adjuntado mediante la ruta completa.", archivo.name)
            return True

        LOGGER.error("No se pudo adjuntar %s: el diálogo sigue abierto.", archivo.name)
        return False
    except Exception as e:
        LOGGER.error("Fallo al adjuntar el snapshot: %s", e)
        return False
