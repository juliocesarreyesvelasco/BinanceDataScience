"""adjunta_envia_prompt_06.py: Adjunta los snapshots 5m y 12h y envía el prompt.

Acción secuencial:
1. Resuelve el último par de snapshots generado por `motor_de_datos_api` en
   `outputs/btcusdt`: `snapshot_DDMM_HHMM_5.csv` y
   `snapshot_DDMM_HHMM_720.csv` de la misma corrida (solo metadatos; no lee los
   CSV).
2. En el diálogo `Abrir archivos`, enfoca la ventana GTK, localiza por OCR la
   fila de cada snapshot (ampliando la región de búsqueda si no aparece), hace
   clic en la primera, `Ctrl+clic` en la segunda y verifica que ambas quedaron
   seleccionadas.
3. Pulsa Enter para adjuntarlos y confirma ambas tarjetas en el composer; si el
   OCR no las ve en la región calibrada, amplía la zona de búsqueda.
4. Enfoca Chrome/Gemini, pega en el composer el prompt con los nombres reales
   de los archivos adjuntos (portapapeles + Ctrl+V), confirma por OCR que quedó
   escrito, pulsa Enter, confirma que el composer se vació y espera 30 s.

No valida el final de la respuesta: de eso se encarga
`valida_microfono_07.py` después de esta espera.

Uso:
    venv/bin/python gemini_screen_control_v2/adjunta_envia_prompt_06.py \
        [--debug] [--espera-dialogo SEGUNDOS] [--espera-inicial SEGUNDOS]

Códigos de salida:
- 0: archivos adjuntados, prompt enviado y espera inicial completada.
- 1: fallo de entorno, ventana, captura u OCR.
- 2: no hay par de snapshots 5m/12h válido en `outputs/btcusdt`.
- 3: fallo al seleccionar/adjuntar los archivos en el diálogo.
- 4: fallo al preparar o escribir el prompt.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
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
    geometria_ventana_gemini,
    leer_region,
    lineas_primer_nivel,
    normalizar,
    recortar as _recortar,
    resumen_busqueda,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.adjunta_envia_prompt"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

SNAPSHOT_DIR = PROJECT_ROOT / "outputs" / "btcusdt"
PATRON_SNAPSHOT = re.compile(r"^snapshot_(\d{4}_\d{4})_(5|720)\.csv$")
SUFIJO_SNAPSHOT_5M = "5"
SUFIJO_SNAPSHOT_12H = "720"

# Diálogo GTK "Abrir archivos".
REGION_LISTA_ARCHIVOS = (620, 175, 1450, 600)
COLOR_FILA_SELECCIONADA = (84, 153, 190)
TOLERANCIA_COLOR_SELECCION = 32
UMBRAL_PIXELES_SELECCION = 1500
MAX_INTENTOS_SELECCION_MULTIPLE = 2

# Composer de Gemini con las tarjetas de los adjuntos.
# Amplia a lo ancho para cubrir dos chips en la misma fila o apilados.
REGION_TARJETA_ADJUNTO = (690, 620, 1480, 960)
TOLERANCIA_X_TARJETA = 20
MAX_GAP_Y_TARJETA = 30
MAX_LINEAS_POR_TARJETA = 4
PATRON_FRAGMENTO_TARJETA = re.compile(r"^[A-Za-z0-9_.\-\u2026]+$")
PATRON_ELIPSIS_TARJETA = re.compile(r"(?:\.{2,}|\u2026)")
REGION_CAMPO_TEXTO = (730, 810, 1450, 930)
# Respaldo si no se dispone del bbox del campo; en uso normal la región de
# verificación se deriva del campo OCR localizado (ver
# `_region_verificacion_prompt`).
REGION_VERIFICACION_PROMPT = (730, 870, 1520, 990)
MARGEN_X_VERIFICACION_PROMPT = 40
MARGEN_Y_VERIFICACION_PROMPT = 45
MARGEN_DERECHO_VERIFICACION_PROMPT = 600

# Prompt solicitado; los nombres se sustituyen con los archivos adjuntos.
# La gráfica se genera localmente en CPU, por eso Gemini no debe devolver
# código ni imagen: solo los dos escenarios y la conclusión.
PLANTILLA_PROMPT = (
    "Anexo los archivos {archivo_5m} y {archivo_720} realiza tu analisis. "
    "No devuelvas codigo ni grafica. Usa exactamente estos 3 encabezados: "
    "## ESCENARIO ALCISTA, ## ESCENARIO BAJISTA y ## CONCLUSION. "
    "verbose=off"
)

ESPERA_DIALOGO_S = 10.0
ESPERA_CIERRE_DIALOGO_S = 10.0
ESPERA_ADJUNTO_S = 60.0
INTERVALO_SONDEO_S = 0.5
ESPERA_INICIAL_S = 30.0
ESPERA_UI_S = 0.4
PAUSA_PYAUTOGUI_S = 0.15

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_SNAPSHOT = 2
EXIT_ADJUNTO = 3
EXIT_PROMPT = 4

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


def _centro(bbox: list[int]) -> tuple[int, int]:
    return ((bbox[0] + bbox[2]) // 2, (bbox[1] + bbox[3]) // 2)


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


def _ventana_dialogo() -> tuple[int, str, str] | None:
    """Localiza la ventana GTK del diálogo 'Abrir archivos'."""
    for ventana in _ventanas():
        id_ventana, clase, titulo = ventana
        if "abrir archivos" in titulo.lower() and not clase.startswith(
            "google-chrome."
        ):
            return ventana
    return None


def _ventana_gemini() -> tuple[int, str, str] | None:
    for ventana in _ventanas():
        clase = ventana[1].lower()
        if (
            ("chrome" in clase or "chromium" in clase)
            and "gemini" in ventana[2].lower()
        ):
            return ventana
    return None


def _activar_por_id(
    id_ventana: int, clase: str, titulo: str, etiqueta: str
) -> int:
    activa = _id_ventana_activa()
    if activa == id_ventana:
        LOGGER.debug(
            "%s ya tiene el foco: id=%#x clase=%s titulo=%r.",
            etiqueta,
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
            f"({activa:#x}) en lugar de {etiqueta} ({id_ventana:#x})."
        )
    LOGGER.debug(
        "%s enfocado: id=%#x clase=%s titulo=%r.",
        etiqueta,
        id_ventana,
        clase,
        titulo,
    )
    return id_ventana


def _asegurar_dialogo(espera_s: float) -> tuple[int, str, str]:
    limite = time.monotonic() + max(espera_s, 0.0)
    while True:
        ventana = _ventana_dialogo()
        if ventana is not None:
            _activar_por_id(*ventana, "Diálogo Abrir archivos")
            return ventana
        if time.monotonic() >= limite:
            raise ErrorPaso(
                "No está abierto el diálogo 'Abrir archivos'.",
                EXIT_ADJUNTO,
            )
        time.sleep(0.3)


def _asegurar_ventana_gemini() -> int:
    ventana = _ventana_gemini()
    if ventana is None:
        raise ErrorPaso(
            "No hay una ventana de Chrome con Gemini abierta.",
            EXIT_ENTORNO,
        )
    return _activar_por_id(*ventana, "Chrome/Gemini")


def _validar_ruta_snapshot(ruta: Path, etiqueta: str) -> Path:
    if not ruta.is_file():
        raise ErrorPaso(
            f"No existe el snapshot {etiqueta}: {ruta}.", EXIT_SNAPSHOT
        )
    try:
        if ruta.stat().st_size <= 0:
            raise ErrorPaso(
                f"El snapshot {etiqueta} está vacío: {ruta}.", EXIT_SNAPSHOT
            )
    except OSError as exc:
        raise ErrorPaso(
            f"No se pudo consultar el snapshot {etiqueta} {ruta}: {exc}.",
            EXIT_SNAPSHOT,
        ) from exc
    return ruta


def resolver_snapshots(
    snapshot_5m: str | None = None,
    snapshot_12h: str | None = None,
) -> list[Path]:
    """Devuelve [snapshot 5m, snapshot 12h] de la misma corrida.

    Si se indican rutas explícitas (propagadas por el orquestador) se usan
    esas; si no, consulta metadatos de `outputs/btcusdt` y exige que ambos
    archivos existan, tengan tamaño > 0 y compartan `DDMM_HHMM`.
    """
    if bool(snapshot_5m) != bool(snapshot_12h):
        raise ErrorPaso(
            "Deben indicarse --snapshot-5m y --snapshot-12h juntos.",
            EXIT_SNAPSHOT,
        )
    if snapshot_5m and snapshot_12h:
        snapshots = [
            _validar_ruta_snapshot(Path(snapshot_5m).expanduser(), "5m"),
            _validar_ruta_snapshot(Path(snapshot_12h).expanduser(), "12h"),
        ]
        LOGGER.info(
            "Par de snapshots explícito: 5m=%s 12h=%s.",
            snapshots[0].name,
            snapshots[1].name,
        )
        return snapshots

    if not SNAPSHOT_DIR.is_dir():
        raise ErrorPaso(
            f"No existe el directorio de snapshots {SNAPSHOT_DIR}.",
            EXIT_SNAPSHOT,
        )

    por_base: dict[str, dict[str, tuple[Path, int]]] = {}
    for ruta in SNAPSHOT_DIR.iterdir():
        if not ruta.is_file():
            continue
        coincidencia = PATRON_SNAPSHOT.match(ruta.name)
        if coincidencia is None:
            continue
        try:
            stat = ruta.stat()
        except OSError:
            continue
        if stat.st_size <= 0:
            continue
        base, sufijo = coincidencia.groups()
        por_base.setdefault(base, {})[sufijo] = (ruta, stat.st_mtime_ns)

    pares = [
        (max(datos[SUFIJO_SNAPSHOT_5M][1], datos[SUFIJO_SNAPSHOT_12H][1]), base, datos)
        for base, datos in por_base.items()
        if SUFIJO_SNAPSHOT_5M in datos and SUFIJO_SNAPSHOT_12H in datos
    ]
    if not pares:
        con_5m = sorted(
            base for base, datos in por_base.items()
            if SUFIJO_SNAPSHOT_5M in datos
        )
        con_12h = sorted(
            base for base, datos in por_base.items()
            if SUFIJO_SNAPSHOT_12H in datos
        )
        detalle = (
            f"bases_5m={con_5m}, bases_12h={con_12h}, "
            f"patron={PATRON_SNAPSHOT.pattern!r}"
        )
        if con_5m and not con_12h:
            mensaje = (
                f"Falta el snapshot 12h emparejado ({SUFIJO_SNAPSHOT_12H}) "
                f"en {SNAPSHOT_DIR}."
            )
        elif con_12h and not con_5m:
            mensaje = (
                f"Falta el snapshot 5 min emparejado ({SUFIJO_SNAPSHOT_5M}) "
                f"en {SNAPSHOT_DIR}."
            )
        else:
            mensaje = (
                f"No hay un par de snapshots 5m/12h de la misma corrida en "
                f"{SNAPSHOT_DIR}."
            )
        raise ErrorPaso(f"{mensaje} ({detalle}).", EXIT_SNAPSHOT)

    _, _base, datos = max(pares, key=lambda item: (item[0], item[1]))
    snapshots = [
        datos[SUFIJO_SNAPSHOT_5M][0],
        datos[SUFIJO_SNAPSHOT_12H][0],
    ]
    LOGGER.debug(
        "Par de snapshots resuelto: 5m=%s 12h=%s.",
        snapshots[0].name,
        snapshots[1].name,
    )
    return snapshots


def _evaluar_fila_archivo(
    lineas: list[dict[str, object]], archivo: Path
) -> dict[str, object] | None:
    objetivo = normalizar(archivo.stem)
    for linea in lineas:
        if objetivo in normalizar(str(linea["texto"])):
            bbox = list(linea["bbox"])
            return {
                "bbox": bbox,
                "centro": _centro(bbox),
                "texto": linea["texto"],
                "confianza": linea["confianza"],
            }
    return None


def _buscar_fila_archivo(
    imagen: Image.Image,
    archivo: Path,
    debug: bool,
    ventana: tuple[int, int, int, int] | None = None,
) -> dict[str, object]:
    busqueda = buscar_con_expansion(
        imagen,
        REGION_LISTA_ARCHIVOS,
        lambda lineas: _evaluar_fila_archivo(lineas, archivo),
        ventana=ventana,
        descripcion=f"fila de archivo {archivo.name!r} en diálogo",
    )
    if debug:
        lineas = lineas_primer_nivel(busqueda)
        LOGGER.debug(
            "OCR lista de archivos (calibrada): %s",
            [linea["texto"] for linea in lineas],
        )
        LOGGER.debug(
            "Búsqueda fila archivo: %s", resumen_busqueda(busqueda)
        )
    return busqueda


def _contar_pixeles_color_cercano(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    color: tuple[int, int, int],
    tolerancia: int,
) -> int:
    x0, y0, x1, y1 = caja
    recorte = _recortar(imagen, caja)
    pixeles = recorte.load()
    total = 0
    for y in range(recorte.height):
        for x in range(recorte.width):
            r, g, b = pixeles[x, y][:3]
            if (
                abs(r - color[0]) <= tolerancia
                and abs(g - color[1]) <= tolerancia
                and abs(b - color[2]) <= tolerancia
            ):
                total += 1
    return total


def _fila_seleccionada(
    imagen: Image.Image,
    centro_y: int,
    ventana: tuple[int, int, int, int] | None = None,
) -> bool:
    x0 = ventana[0] if ventana is not None else REGION_LISTA_ARCHIVOS[0]
    x1 = ventana[2] if ventana is not None else REGION_LISTA_ARCHIVOS[2]
    caja = (x0, max(0, centro_y - 9), x1, centro_y + 10)
    pixeles = _contar_pixeles_color_cercano(
        imagen,
        caja,
        COLOR_FILA_SELECCIONADA,
        TOLERANCIA_COLOR_SELECCION,
    )
    LOGGER.debug(
        "Selección de fila y=%d: pixeles_azules=%d (umbral=%d).",
        centro_y,
        pixeles,
        UMBRAL_PIXELES_SELECCION,
    )
    return pixeles >= UMBRAL_PIXELES_SELECCION


def _localizar_filas_archivos(
    archivos: list[Path],
    debug: bool,
    ventana: tuple[int, int, int, int] | None = None,
) -> tuple[list[dict[str, object]], list[tuple[Path, dict[str, object]]]]:
    imagen = capturar_pantalla()
    resultados: list[tuple[Path, dict[str, object]]] = []
    for archivo in archivos:
        busqueda = _buscar_fila_archivo(imagen, archivo, debug, ventana)
        resultados.append((archivo, busqueda))
    # Devolver en el mismo orden que `archivos`; si falta alguno, lista parcial.
    completas = [
        busqueda["candidato"]
        for _archivo, busqueda in resultados
        if busqueda["candidato"] is not None
    ]
    return completas, resultados


def _buscar_filas_archivos(
    archivos: list[Path],
    debug: bool,
    ventana: tuple[int, int, int, int] | None = None,
) -> tuple[list[dict[str, object]], list[tuple[Path, dict[str, object]]]]:
    filas, resultados = _localizar_filas_archivos(archivos, debug, ventana)
    if len(filas) == len(archivos):
        return filas, resultados

    LOGGER.debug(
        "Uno o más archivos no están visibles; desplazando la lista al final."
    )
    _pyautogui().press("end")
    time.sleep(ESPERA_UI_S)
    filas, resultados = _localizar_filas_archivos(archivos, debug, ventana)
    if len(filas) == len(archivos):
        return filas, resultados

    detalle = "; ".join(
        f"{archivo.name}: {resumen_busqueda(busqueda)}"
        for archivo, busqueda in resultados
    )
    faltantes = ", ".join(
        archivo.name
        for archivo, busqueda in resultados
        if busqueda["candidato"] is None
    )
    raise ErrorPaso(
        f"No aparecen en el diálogo los archivos: {faltantes} "
        f"(busquedas: {detalle}).",
        EXIT_ADJUNTO,
    )


def _seleccionar_archivos(
    archivos: list[Path],
    debug: bool,
    ventana: tuple[int, int, int, int] | None = None,
) -> list[dict[str, object]]:
    """Selecciona todos los archivos en el diálogo (primero clic, resto Ctrl+clic)."""
    filas, _resultados = _buscar_filas_archivos(archivos, debug, ventana)
    pyautogui = _pyautogui()
    seleccionadas = False
    ultima_imagen: Image.Image | None = None

    for intento in range(1, MAX_INTENTOS_SELECCION_MULTIPLE + 1):
        for indice, (archivo, fila) in enumerate(zip(archivos, filas)):
            x, y = fila["centro"]
            if indice == 0:
                pyautogui.click(x, y)
            else:
                pyautogui.keyDown("ctrl")
                try:
                    pyautogui.click(x, y)
                finally:
                    try:
                        pyautogui.keyUp("ctrl")
                    except Exception:
                        LOGGER.exception(
                            "No se pudo liberar la tecla Ctrl tras seleccionar %s.",
                            archivo.name,
                        )
                        raise
            time.sleep(ESPERA_UI_S)

        ultima_imagen = capturar_pantalla()
        estados = [
            _fila_seleccionada(ultima_imagen, int(fila["centro"][1]), ventana)
            for fila in filas
        ]
        if all(estados):
            seleccionadas = True
            break
        LOGGER.warning(
            "Selección múltiple incompleta en el intento %d/%d "
            "(estados=%s); se reintenta.",
            intento,
            MAX_INTENTOS_SELECCION_MULTIPLE,
            estados,
        )

    if not seleccionadas:
        raise ErrorPaso(
            "Los archivos no quedaron seleccionados en el diálogo "
            f"(filas={[fila['centro'] for fila in filas]}, "
            f"estados={estados}).",
            EXIT_ADJUNTO,
        )

    for archivo, fila in zip(archivos, filas):
        LOGGER.info(
            "Archivo seleccionado en el diálogo: %s bbox=%s centro=(%d, %d) "
            "nivel_busqueda=%s region_busqueda=%s.",
            archivo.name,
            fila["bbox"],
            fila["centro"][0],
            fila["centro"][1],
            fila.get("nivel_nombre"),
            fila.get("region_busqueda"),
        )
    return filas


def _esperar_cierre_dialogo(espera_s: float) -> None:
    limite = time.monotonic() + max(espera_s, 0.0)
    while True:
        if _ventana_dialogo() is None:
            return
        if time.monotonic() >= limite:
            raise ErrorPaso(
                "El diálogo 'Abrir archivos' no se cerró tras pulsar Enter.",
                EXIT_ADJUNTO,
            )
        time.sleep(0.3)


def _es_fragmento_tarjeta(texto: str) -> bool:
    """True si la línea parece continuación de un nombre de archivo."""
    limpio = texto.strip()
    if not limpio or any(caracter.isspace() for caracter in limpio):
        return False
    return bool(PATRON_FRAGMENTO_TARJETA.fullmatch(limpio))


def _tarjetas_ocr(lineas: list[dict[str, object]]) -> list[dict[str, object]]:
    """Agrupa las líneas OCR por tarjeta/tarjeta-columna del composer.

    Gemini muestra los nombres partidos en dos líneas y, cuando hay dos
    adjuntos, las columnas quedan intercaladas en la salida del OCR. Cada
    línea de continuación se asigna al ancla ``snapshot`` más cercana en X,
    siempre que esté justo debajo y sea un fragmento válido de nombre.
    """
    anclas: list[dict[str, object]] = []
    for linea in lineas:
        texto = str(linea.get("texto", "")).strip()
        if "snapshot" not in normalizar(texto):
            continue
        bbox = [int(valor) for valor in linea["bbox"]]
        anclas.append(
            {
                "bbox": bbox,
                "partes": [(bbox[1], bbox[0], texto)],
            }
        )
    if not anclas:
        return []
    anclas.sort(key=lambda ancla: (ancla["bbox"][1], ancla["bbox"][0]))

    for linea in lineas:
        texto = str(linea.get("texto", "")).strip()
        if "snapshot" in normalizar(texto):
            continue
        if not _es_fragmento_tarjeta(texto):
            continue
        bbox = [int(valor) for valor in linea["bbox"]]
        candidatas: list[tuple[int, int, dict[str, object]]] = []
        for ancla in anclas:
            ax0, _ay0, ax1, ay1 = ancla["bbox"]
            x0, y0, x1, _y1 = bbox
            if y0 < ay1 - 2 or y0 - ay1 > MAX_GAP_Y_TARJETA:
                continue
            dx = abs(x0 - ax0)
            solape = min(x1, ax1) - max(x0, ax0)
            if dx > TOLERANCIA_X_TARJETA and solape <= 0:
                continue
            candidatas.append((dx, -solape, ancla))
        if not candidatas:
            continue
        _dx, _solape, mejor = min(candidatas, key=lambda item: (item[0], item[1]))
        if len(mejor["partes"]) < MAX_LINEAS_POR_TARJETA:
            mejor["partes"].append((bbox[1], bbox[0], texto))

    tarjetas: list[dict[str, object]] = []
    for ancla in anclas:
        partes = sorted(ancla["partes"], key=lambda parte: (parte[0], parte[1]))
        texto_ocr = "".join(parte[2] for parte in partes)
        normalizado = normalizar(texto_ocr)
        segmentos_elipsis = PATRON_ELIPSIS_TARJETA.split(texto_ocr)
        tiene_elipsis = len(segmentos_elipsis) > 1
        prefijo_elipsis = (
            normalizar(segmentos_elipsis[0]) if tiene_elipsis else ""
        )
        sufijo_elipsis = (
            normalizar("".join(segmentos_elipsis[1:])) if tiene_elipsis else ""
        )
        tarjetas.append(
            {
                "texto_ocr": texto_ocr,
                "normalizado": normalizado,
                "segmentos": [parte[2] for parte in partes],
                "tiene_elipsis": tiene_elipsis,
                "prefijo_elipsis": prefijo_elipsis,
                "sufijo_elipsis": sufijo_elipsis,
            }
        )
    return tarjetas


def _sufijo_distintivo_archivo(archivo: Path) -> str:
    """Normaliza la parte ``HHMM_timeframe`` que distingue 5m de 12h."""
    partes = archivo.stem.split("_")
    if len(partes) >= 2:
        return normalizar("_".join(partes[-2:]))
    return normalizar(archivo.stem)


def _tarjeta_coincide(
    tarjeta: dict[str, object], objetivo: str, sufijo_distintivo: str
) -> bool:
    normalizado = str(tarjeta["normalizado"])
    if objetivo and objetivo in normalizado:
        return True
    if not tarjeta["tiene_elipsis"]:
        return False
    prefijo = str(tarjeta["prefijo_elipsis"])
    sufijo = str(tarjeta["sufijo_elipsis"])
    if not prefijo or not sufijo:
        return False
    if len(prefijo) < len("snapshot"):
        return False
    if len(prefijo) + len(sufijo) > len(objetivo):
        return False
    if not objetivo.startswith(prefijo):
        return False
    if not objetivo.endswith(sufijo):
        return False
    return bool(sufijo_distintivo) and sufijo.endswith(sufijo_distintivo)


def _evaluador_tarjetas(archivos: list[Path]):
    objetivos = [
        (
            normalizar(archivo.stem),
            _sufijo_distintivo_archivo(archivo),
            archivo.name,
        )
        for archivo in archivos
    ]

    def evaluar(lineas: list[dict[str, object]]) -> dict[str, object] | None:
        tarjetas_ocr = _tarjetas_ocr(lineas)
        if len(tarjetas_ocr) != len(objetivos):
            return None
        usadas: set[int] = set()
        tarjetas: dict[str, dict[str, str]] = {}
        faltantes: list[str] = []
        for objetivo, sufijo_distintivo, nombre in objetivos:
            indice = next(
                (
                    i
                    for i, tarjeta in enumerate(tarjetas_ocr)
                    if i not in usadas
                    and _tarjeta_coincide(
                        tarjeta, objetivo, sufijo_distintivo
                    )
                ),
                None,
            )
            if indice is None:
                faltantes.append(nombre)
                continue
            usadas.add(indice)
            tarjeta = tarjetas_ocr[indice]
            tarjetas[nombre] = {
                "texto_ocr": str(tarjeta["texto_ocr"]),
                "texto_normalizado": str(tarjeta["normalizado"]),
            }
        if faltantes:
            return None
        return {
            "tarjetas": tarjetas,
            "faltantes": [],
            "textos_ocr": [
                str(tarjeta["texto_ocr"]) for tarjeta in tarjetas_ocr
            ],
            "lineas_ocr": [linea["texto"] for linea in lineas],
        }

    return evaluar


def _lineas_diagnostico_tarjeta(
    busqueda: dict[str, object], limite: int = 20
) -> list[str]:
    """Líneas OCR relacionadas con los adjuntos en todos los niveles."""
    relevantes: list[str] = []
    for nivel in busqueda.get("niveles") or []:
        if not isinstance(nivel, dict):
            continue
        for linea in nivel.get("lineas") or []:
            texto = normalizar(str(linea["texto"]))
            if any(
                marca in texto
                for marca in ("snapshot", "csv", "archivo", "adjunt", "cargando")
            ):
                relevantes.append(
                    f"{nivel.get('nombre')}:{linea['texto']}@{linea['bbox']}"
                )
    return relevantes[:limite]


def _esperar_tarjetas_adjunto(
    archivos: list[Path],
    debug: bool,
    ventana: tuple[int, int, int, int] | None = None,
) -> dict[str, object]:
    """Sondea las tarjetas de todos los adjuntos en el composer.

    Primero se consulta solo la región calibrada con capturas nuevas mientras
    Gemini termina de subir los archivos. Si agota la espera sin verlas todas,
    se hace una captura nueva y se amplía progresivamente por si el layout las
    desplazó.
    """
    nombres = ", ".join(archivo.name for archivo in archivos)
    evaluar = _evaluador_tarjetas(archivos)
    descripcion = f"tarjetas adjunto {nombres!r} en composer"
    inicio = time.monotonic()
    limite = inicio + ESPERA_ADJUNTO_S
    intentos = 0

    while True:
        intentos += 1
        imagen = capturar_pantalla()
        busqueda = buscar_con_expansion(
            imagen,
            REGION_TARJETA_ADJUNTO,
            evaluar,
            ventana=ventana,
            descripcion=descripcion,
            max_nivel=0,
        )
        candidato = busqueda["candidato"]
        if candidato is not None:
            LOGGER.info(
                "Adjuntos confirmados en el composer: %s (textos_ocr=%s "
                "intentos=%d duracion_s=%.1f nivel_busqueda=%s "
                "region_busqueda=%s).",
                nombres,
                {
                    nombre: datos["texto_ocr"]
                    for nombre, datos in candidato["tarjetas"].items()
                },
                intentos,
                time.monotonic() - inicio,
                candidato.get("nivel_nombre"),
                candidato.get("region_busqueda"),
            )
            return {
                **candidato,
                "busqueda": resumen_busqueda(busqueda),
                "intentos": intentos,
            }
        LOGGER.debug(
            "Tarjetas adjunto intento %d incompletas: calibrada OCR=%s",
            intentos,
            [linea["texto"] for linea in lineas_primer_nivel(busqueda)],
        )
        if time.monotonic() >= limite:
            break
        time.sleep(INTERVALO_SONDEO_S)

    intentos += 1
    imagen = capturar_pantalla()
    busqueda = buscar_con_expansion(
        imagen,
        REGION_TARJETA_ADJUNTO,
        evaluar,
        ventana=ventana,
        descripcion=descripcion,
    )
    candidato = busqueda["candidato"]
    if candidato is not None:
        LOGGER.info(
            "Adjuntos confirmados en el composer tras ampliar: %s "
            "(textos_ocr=%s intentos=%d duracion_s=%.1f nivel_busqueda=%s "
            "region_busqueda=%s).",
            nombres,
            {
                nombre: datos["texto_ocr"]
                for nombre, datos in candidato["tarjetas"].items()
            },
            intentos,
            time.monotonic() - inicio,
            candidato.get("nivel_nombre"),
            candidato.get("region_busqueda"),
        )
        return {
            **candidato,
            "busqueda": resumen_busqueda(busqueda),
            "intentos": intentos,
        }

    lineas = lineas_primer_nivel(busqueda)
    candidatas = _lineas_diagnostico_tarjeta(busqueda)
    if debug:
        LOGGER.debug(
            "OCR tarjetas al agotar espera: %s",
            [linea["texto"] for linea in lineas],
        )
    raise ErrorPaso(
        f"No se confirmaron las tarjetas de los adjuntos {nombres!r} "
        f"en el composer tras {ESPERA_ADJUNTO_S:.0f} s e {intentos} "
        f"intento(s) (OCR_calibrada={[l['texto'] for l in lineas]}, "
        f"candidatas={candidatas}, "
        f"busqueda={resumen_busqueda(busqueda)}).",
        EXIT_ADJUNTO,
    )


def _evaluar_campo_texto(
    lineas: list[dict[str, object]],
) -> dict[str, object] | None:
    for linea in lineas:
        texto = normalizar(str(linea["texto"]))
        if "pregunta" in texto and "gemini" in texto:
            bbox = list(linea["bbox"])
            return {
                "bbox": bbox,
                "centro": _centro(bbox),
                "texto": linea["texto"],
                "confianza": linea["confianza"],
            }
    return None


def _localizar_campo_texto(
    debug: bool,
    ventana: tuple[int, int, int, int] | None = None,
) -> dict[str, object]:
    imagen = capturar_pantalla()
    busqueda = buscar_con_expansion(
        imagen,
        REGION_CAMPO_TEXTO,
        _evaluar_campo_texto,
        ventana=ventana,
        descripcion="campo de texto 'Pregunta a Gemini'",
    )
    if debug:
        LOGGER.debug(
            "OCR campo de texto: %s", resumen_busqueda(busqueda)
        )
    return busqueda


def _region_verificacion_prompt(
    candidato: dict[str, object] | None,
    tamano: tuple[int, int],
) -> tuple[int, int, int, int]:
    """Caja alrededor del campo OCR, limitada a la zona de escritura.

    Se deriva del bbox del campo localizado porque el composer cambia de
    posición y altura al adjuntar archivos. Así se incluye la línea escrita
    sin abarcar mensajes anteriores de la conversación.
    """
    if candidato is None:
        return REGION_VERIFICACION_PROMPT
    ancho, alto = tamano
    x0, y0, x1, y1 = (int(valor) for valor in candidato["bbox"])
    region = (
        max(0, min(ancho, x0 - MARGEN_X_VERIFICACION_PROMPT)),
        max(0, min(alto, y0 - MARGEN_Y_VERIFICACION_PROMPT)),
        max(0, min(ancho, x1 + MARGEN_DERECHO_VERIFICACION_PROMPT)),
        max(0, min(alto, y1 + MARGEN_Y_VERIFICACION_PROMPT)),
    )
    if region[2] <= region[0] or region[3] <= region[1]:
        return REGION_VERIFICACION_PROMPT
    return region


def _prompt_visible_en_composer(
    debug: bool,
    candidato: dict[str, object] | None = None,
) -> bool:
    # La verificación se limita a la zona del composer derivada del campo
    # localizado; no se amplía a toda la ventana porque el prompt anterior
    # también contiene las mismas marcas en el historial.
    imagen = capturar_pantalla()
    region = _region_verificacion_prompt(candidato, imagen.size)
    lineas = leer_region(imagen, region)
    textos = [str(linea["texto"]) for linea in lineas]
    if debug:
        LOGGER.debug(
            "OCR verificación del prompt en composer region=%s: %s",
            region,
            textos,
        )
    texto = "".join(normalizar(item) for item in textos)
    return any(marca in texto for marca in ("anexo", "realiza", "verbose"))


def _preparar_portapapeles(texto: str):
    """Pone el prompt en el portapapeles; devuelve la raíz Tk viva."""
    try:
        import tkinter as tk
    except Exception as exc:
        raise RuntimeError(
            "Tkinter no está disponible para copiar el prompt al portapapeles."
        ) from exc
    raiz = tk.Tk()
    raiz.withdraw()
    try:
        raiz.clipboard_clear()
        raiz.clipboard_append(texto)
        raiz.update()
    except Exception:
        raiz.destroy()
        raise
    return raiz


def _bombear_portapapeles(raiz, duracion_s: float = 0.6) -> None:
    """Atiende eventos Tk para que Chrome reciba el portapapeles al pegar.

    Tk en X11 es dueño de la selección y solo responde la petición del
    portapapeles si su bucle de eventos corre; sin esto un `time.sleep`
    posterior deja el Ctrl+V sin contenido.
    """
    limite = time.monotonic() + max(duracion_s, 0.0)
    while True:
        try:
            raiz.update()
        except Exception:
            LOGGER.debug("La raíz Tk del portapapeles ya no responde.")
            return
        if time.monotonic() >= limite:
            return
        time.sleep(0.05)


def _construir_prompt(archivos: list[Path]) -> str:
    if len(archivos) != 2:
        raise ErrorPaso(
            f"Se esperaban 2 archivos para el prompt y se recibieron {len(archivos)}.",
            EXIT_PROMPT,
        )
    prompt = PLANTILLA_PROMPT.format(
        archivo_5m=archivos[0].name,
        archivo_720=archivos[1].name,
    )
    if not prompt.strip():
        raise ErrorPaso("El prompt está vacío; no se envía nada.", EXIT_PROMPT)
    return prompt


def _escribir_y_enviar_prompt(
    archivos: list[Path], debug: bool
) -> dict[str, object]:
    _asegurar_ventana_gemini()
    ventana = geometria_ventana_gemini()
    busqueda = _localizar_campo_texto(debug, ventana)
    candidato = busqueda["candidato"]
    if candidato is None:
        raise ErrorPaso(
            "No se localizó por OCR el campo de texto 'Pregunta a Gemini' "
            "incluso ampliando la búsqueda "
            f"({resumen_busqueda(busqueda)}).",
            EXIT_PROMPT,
        )
    x, y = candidato["centro"]
    prompt = _construir_prompt(archivos)
    nombres = ", ".join(archivo.name for archivo in archivos)

    pyautogui = _pyautogui()
    portapapeles = _preparar_portapapeles(prompt)
    escrito = False
    try:
        for numero in range(1, 3):
            pyautogui.click(x, y)
            time.sleep(ESPERA_UI_S)
            if numero > 1:
                pyautogui.hotkey("ctrl", "a")
                pyautogui.press("backspace")
                time.sleep(ESPERA_UI_S)
            pyautogui.hotkey("ctrl", "v")
            _bombear_portapapeles(portapapeles, 0.8)
            time.sleep(0.2)
            if _prompt_visible_en_composer(debug, candidato):
                escrito = True
                break
            LOGGER.warning(
                "El prompt no apareció en el composer tras intento %d "
                "(campo=(%d, %d) nivel=%s); se reintenta en el mismo campo.",
                numero,
                x,
                y,
                candidato.get("nivel_nombre"),
            )
        if not escrito:
            raise ErrorPaso(
                "El prompt no quedó escrito en el composer de Gemini.",
                EXIT_PROMPT,
            )

        LOGGER.info(
            "Prompt escrito en el composer: archivos=%s caracteres=%d "
            "campo=(%d, %d) metodo=%s nivel_busqueda=%s region_busqueda=%s.",
            nombres,
            len(prompt),
            x,
            y,
            f"ocr_{candidato.get('nivel_nombre')}",
            candidato.get("nivel_nombre"),
            candidato.get("region_busqueda"),
        )
        pyautogui.press("enter")
        time.sleep(0.8)
        if _prompt_visible_en_composer(debug, candidato):
            LOGGER.warning(
                "El prompt sigue en el composer tras Enter; reintentando envío."
            )
            pyautogui.press("enter")
            time.sleep(0.8)
            if _prompt_visible_en_composer(debug, candidato):
                raise ErrorPaso(
                    "El prompt permaneció en el composer tras pulsar Enter.",
                    EXIT_PROMPT,
                )
        LOGGER.info("Enter enviado; el composer quedó vacío.")
    finally:
        try:
            portapapeles.destroy()
        except Exception:
            pass
    return {
        "prompt": prompt,
        "caracteres_prompt": len(prompt),
        "campo_texto": [x, y],
        "campo_texto_ocr": candidato,
        "nivel_busqueda": candidato.get("nivel_nombre"),
        "region_busqueda": candidato.get("region_busqueda"),
        "busqueda_campo": resumen_busqueda(busqueda),
    }


def adjuntar_enviar_y_esperar(
    espera_dialogo_s: float,
    espera_inicial_s: float,
    debug: bool,
    snapshot_5m: str | None = None,
    snapshot_12h: str | None = None,
) -> dict[str, object]:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    inicio = time.perf_counter()
    archivos = resolver_snapshots(snapshot_5m, snapshot_12h)
    registros_archivos: list[dict[str, object]] = []
    for archivo in archivos:
        stat = archivo.stat()
        registros_archivos.append(
            {
                "archivo": archivo.name,
                "ruta": str(archivo),
                "bytes": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
            }
        )
    LOGGER.info(
        "Snapshots seleccionados: 5m=%s (bytes=%d) 12h=%s (bytes=%d).",
        archivos[0].name,
        registros_archivos[0]["bytes"],
        archivos[1].name,
        registros_archivos[1]["bytes"],
    )

    dialogo = _asegurar_dialogo(espera_dialogo_s)
    ventana_dialogo = geometria_ventana(dialogo[0])
    filas = _seleccionar_archivos(archivos, debug, ventana_dialogo)
    _pyautogui().press("enter")
    LOGGER.info(
        "Enter pulsado en el diálogo para adjuntar %s.",
        ", ".join(archivo.name for archivo in archivos),
    )
    _esperar_cierre_dialogo(ESPERA_CIERRE_DIALOGO_S)
    LOGGER.debug("Diálogo cerrado; esperando tarjetas de los adjuntos.")
    ventana_chrome = geometria_ventana_gemini()
    tarjetas = _esperar_tarjetas_adjunto(archivos, debug, ventana_chrome)

    datos_prompt = _escribir_y_enviar_prompt(archivos, debug)

    espera = max(espera_inicial_s, 0.0)
    LOGGER.info(
        "Prompt enviado; esperando %.1f s antes de validar el micrófono.",
        espera,
    )
    time.sleep(espera)
    LOGGER.info("Espera inicial de %.1f s completada.", espera)

    return {
        "codigo": EXIT_OK,
        "archivos": registros_archivos,
        "filas": filas,
        "tarjetas": tarjetas,
        **datos_prompt,
        "espera_inicial_s": round(espera, 2),
        "duracion_s": round(time.perf_counter() - inicio, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Adjunta los últimos snapshots 5 min y 12 h de la misma corrida, "
            "escribe el prompt con sus nombres, envía con Enter y espera 30 s."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y muestra OCR/ventanas de diagnóstico.",
    )
    parser.add_argument(
        "--snapshot-5m",
        default=None,
        help="Ruta explícita del snapshot 5m elegido por el orquestador.",
    )
    parser.add_argument(
        "--snapshot-12h",
        default=None,
        help="Ruta explícita del snapshot 12h emparejado.",
    )
    parser.add_argument(
        "--espera-dialogo",
        type=float,
        default=ESPERA_DIALOGO_S,
        help=f"Segundos de espera del diálogo (por defecto {ESPERA_DIALOGO_S:.0f}).",
    )
    parser.add_argument(
        "--espera-inicial",
        type=float,
        default=ESPERA_INICIAL_S,
        help=(
            "Segundos de espera tras enviar el prompt antes de validar el "
            f"micrófono (por defecto {ESPERA_INICIAL_S:.0f})."
        ),
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== adjunta_envia_prompt: pid=%s display=%s espera_inicial_s=%.1f "
        "=====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera_inicial,
    )
    try:
        resultado = adjuntar_enviar_y_esperar(
            args.espera_dialogo,
            args.espera_inicial,
            args.debug,
            snapshot_5m=args.snapshot_5m,
            snapshot_12h=args.snapshot_12h,
        )
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo adjuntar/enviar el prompt: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[ENVIA] Adjuntados "
        f"{', '.join(archivo['archivo'] for archivo in resultado['archivos'])} "
        f"y prompt enviado; espera inicial={resultado['espera_inicial_s']} s.",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
