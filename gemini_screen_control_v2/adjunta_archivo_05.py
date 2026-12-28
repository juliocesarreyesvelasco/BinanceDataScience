"""adjunta_archivo_05.py: Abre el menú del '+' y elige 'Subir archivos'.

Acción única y en dos pasos:
1. Localiza por forma el símbolo `+` del compositor, confirma que su centro
   es estable y hace clic en él. El OCR no se usa aquí porque confunde `+`
   con `十` o `X`.
2. Ya abierto el menú, localiza `Subir archivos` por OCR y hace clic en el
   centro de su bounding box real. Solo acepta candidatos cuya zona haya
   cambiado tras pulsar `+` (evita falsos positivos con texto de la
   conversación) y confirma que el clic abrió el diálogo del sistema; si no,
   cierra el menú y reintenta.

No selecciona ningún archivo: deja abierto el diálogo del sistema tras pulsar
`Subir archivos`.

Uso:
    venv/bin/python gemini_screen_control_v2/adjunta_archivo_05.py \
        [--debug] [--espera SEGUNDOS] [--solo-detectar]

Códigos de salida:
- 0: `+` pulsado y `Subir archivos` seleccionado.
- 1: fallo de entorno, ventana, captura u OCR.
- 2: símbolo `+` no localizado en el compositor.
- 3: el menú no mostró `Subir archivos`.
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
from collections import deque
from pathlib import Path

from PIL import Image, ImageChops

from busqueda_ocr_14 import (
    buscar_con_expansion,
    capturar_pantalla,
    geometria_ventana,
    lineas_primer_nivel,
    normalizar,
    recortar as _recortar,
    resumen_busqueda,
    similitud_subcadena,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.adjunta_archivo"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ANCHO_PANTALLA = 1920
ALTO_PANTALLA = 1080

# Región del compositor donde se dibuja el botón `+`. El layout es fijo.
REGION_COMPOSITOR = (680, 870, 1400, 1010)
# Región donde se despliega el menú del `+` (arriba/abajo del botón). Incluye
# margen superior suficiente: el menú puede empezar por encima de y=620.
REGION_MENU = (640, 420, 1320, 1020)

# Detección por forma del `+`: componente oscuro con brazos centrados.
UMBRAL_OSCURO = 160
LADO_MINIMO_PX = 14
LADO_MAXIMO_PX = 34
RELACION_ASPECTO_MIN = 0.75
RELACION_ASPECTO_MAX = 1.33
COBERTURA_BRAZO_MIN = 0.80
DESVIACION_BRAZO_MAX = 0.20
RELLENO_MIN = 0.10
RELLENO_MAX = 0.45

OBJETIVO_MENU = "Subir archivos"
UMBRAL_SIMILITUD_MENU = 0.78
TOLERANCIA_FILA_MENU_PX = 10
GAP_HORIZONTAL_MENU_PX = 120

INTERVALO_SONDEO_S = 1.0
INTERVALO_MENU_S = 0.5
ESPERA_UI_MENU_S = 0.4
ESPERA_MENU_S = 4.0
ESPERA_UI_S = 0.4
PAUSA_PYAUTOGUI_S = 0.15
PAUSA_POST_CLIC_S = 0.5

# Confirmación de que el clic en 'Subir archivos' abrió el diálogo GTK.
ESPERA_DIALOGO_ARCHIVOS_S = 5.0
INTERVALO_DIALOGO_S = 0.25

# Un candidato OCR solo es válido si su zona cambió tras pulsar `+`: así se
# descartan coincidencias con texto ya visible en la conversación.
UMBRAL_PIXEL_CAMBIO = 24
PROPORCION_CAMBIO_MIN = 0.03

# Tras abrir la conversación, el compositor puede asentarse durante ~2 s.
# Se exige una segunda lectura con el mismo centro antes de pulsar y, si el
# menú no aparece, se reintenta con una captura nueva.
ESPERA_ESTABILIDAD_S = 1.0
TOLERANCIA_ESTABILIDAD_PX = 2
MAX_INTENTOS_ADJUNTO = 3

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_MAS_NO_ENCONTRADO = 2
EXIT_MENU_NO_ENCONTRADO = 3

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


def _analizar_componentes_oscuros(
    imagen: Image.Image,
    caja: tuple[int, int, int, int] = REGION_COMPOSITOR,
    umbral: int = UMBRAL_OSCURO,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Devuelve (candidatos_con_forma_de_mas, todos_los_componentes)."""
    x0, y0, _, _ = caja
    recorte = _recortar(imagen, caja).convert("L")
    ancho, alto = recorte.size
    pixeles = recorte.load()
    oscuros = {
        (x, y)
        for y in range(alto)
        for x in range(ancho)
        if pixeles[x, y] <= umbral
    }

    vistos: set[tuple[int, int]] = set()
    componentes: list[dict[str, object]] = []
    for inicio in oscuros:
        if inicio in vistos:
            continue
        cola = deque([inicio])
        vistos.add(inicio)
        puntos: list[tuple[int, int]] = []
        while cola:
            ax, ay = cola.popleft()
            puntos.append((ax, ay))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    vecino = (ax + dx, ay + dy)
                    if vecino in oscuros and vecino not in vistos:
                        vistos.add(vecino)
                        cola.append(vecino)

        xs = [p[0] for p in puntos]
        ys = [p[1] for p in puntos]
        bx0, bx1 = min(xs), max(xs)
        by0, by1 = min(ys), max(ys)
        ancho_comp = bx1 - bx0 + 1
        alto_comp = by1 - by0 + 1

        filas = [0] * alto_comp
        columnas = [0] * ancho_comp
        for px, py in puntos:
            filas[py - by0] += 1
            columnas[px - bx0] += 1

        max_fila = max(filas)
        fila_brazo = max(range(alto_comp), key=lambda i: filas[i])
        max_columna = max(columnas)
        columna_brazo = max(range(ancho_comp), key=lambda i: columnas[i])
        # Los índices de brazo son relativos al componente; se comparan con su
        # centro local, no con el centro absoluto del bbox.
        centro_x_local = (ancho_comp - 1) / 2.0
        centro_y_local = (alto_comp - 1) / 2.0

        cobertura_h = max_fila / ancho_comp
        cobertura_v = max_columna / alto_comp
        desviacion_h = abs(fila_brazo - centro_y_local) / alto_comp
        desviacion_v = abs(columna_brazo - centro_x_local) / ancho_comp
        relleno = len(puntos) / (ancho_comp * alto_comp)
        relacion = ancho_comp / alto_comp

        bbox_abs = [bx0 + x0, by0 + y0, bx1 + x0, by1 + y0]
        componente = {
            "bbox": bbox_abs,
            "centro": _centro(bbox_abs),
            "ancho": ancho_comp,
            "alto": alto_comp,
            "pixeles": len(puntos),
            "relleno": round(relleno, 3),
            "cobertura_h": round(cobertura_h, 3),
            "cobertura_v": round(cobertura_v, 3),
            "desviacion_h": round(desviacion_h, 3),
            "desviacion_v": round(desviacion_v, 3),
            "relacion_aspecto": round(relacion, 3),
        }
        componentes.append(componente)

        if not (
            LADO_MINIMO_PX <= ancho_comp <= LADO_MAXIMO_PX
            and LADO_MINIMO_PX <= alto_comp <= LADO_MAXIMO_PX
            and RELACION_ASPECTO_MIN <= relacion <= RELACION_ASPECTO_MAX
            and cobertura_h >= COBERTURA_BRAZO_MIN
            and cobertura_v >= COBERTURA_BRAZO_MIN
            and desviacion_h <= DESVIACION_BRAZO_MAX
            and desviacion_v <= DESVIACION_BRAZO_MAX
            and RELLENO_MIN <= relleno <= RELLENO_MAX
        ):
            continue

        componente["puntuacion"] = round(
            cobertura_h + cobertura_v - desviacion_h - desviacion_v, 3
        )
        componente["forma"] = "cruz_centrada"

    candidatos = [
        componente
        for componente in componentes
        if componente.get("forma") == "cruz_centrada"
    ]
    return candidatos, componentes


def _detectar_mas(
    imagen: Image.Image,
) -> tuple[dict[str, object] | None, list[dict[str, object]]]:
    """Localiza el componente con forma de `+` en el compositor."""
    candidatos, componentes = _analizar_componentes_oscuros(imagen)
    if not candidatos:
        return None, componentes
    mejor = max(
        candidatos,
        key=lambda candidato: (
            candidato["puntuacion"],
            -candidato["bbox"][0],
            -candidato["bbox"][1],
        ),
    )
    return mejor, componentes


def _resumen_componentes(
    componentes: list[dict[str, object]], limite: int = 12
) -> list[str]:
    resumen: list[str] = []
    ordenados = sorted(
        componentes,
        key=lambda c: (c["ancho"] * c["alto"], c["pixeles"]),
        reverse=True,
    )
    for componente in ordenados[:limite]:
        resumen.append(
            f"bbox={componente['bbox']} {componente['ancho']}x"
            f"{componente['alto']} px={componente['pixeles']} "
            f"relleno={componente['relleno']} "
            f"cobH={componente['cobertura_h']} "
            f"cobV={componente['cobertura_v']} "
            f"desvH={componente['desviacion_h']} "
            f"desvV={componente['desviacion_v']}"
        )
    return resumen


def _candidato_menu(
    bbox: list[int],
    texto: str,
    confianza: float,
    similitud: float,
    exacto: bool,
    combinada: bool = False,
) -> dict[str, object]:
    return {
        "bbox": bbox,
        "centro": _centro(bbox),
        "confianza": round(float(confianza), 3),
        "texto": texto,
        "exacto": exacto,
        "similitud": round(similitud, 3),
        "combinada": combinada,
    }


def _localizar_subir_archivos(
    lineas: list[dict[str, object]],
) -> dict[str, object] | None:
    """Localiza la opción 'Subir archivos' (clip a la izquierda).

    La etiqueta visible es exactamente `Subir archivos`; el clip puede
    aparecer como prefijo ruidoso del OCR. Se normaliza el texto (sin
    mayúsculas/acentos) y se toleran errores leves o cortes en dos líneas.
    """
    objetivo = normalizar(OBJETIVO_MENU)
    candidatos: list[dict[str, object]] = []
    lineas_normalizadas: list[tuple[dict[str, object], str]] = []

    for linea in lineas:
        texto = normalizar(str(linea["texto"]))
        lineas_normalizadas.append((linea, texto))
        similitud = similitud_subcadena(texto, objetivo)
        if similitud < UMBRAL_SIMILITUD_MENU:
            continue
        exacto = objetivo in texto
        candidatos.append(
            _candidato_menu(
                list(linea["bbox"]),
                str(linea["texto"]),
                float(linea["confianza"]),
                similitud,
                exacto,
            )
        )

    # El OCR puede partir la etiqueta en dos cuadros contiguos ("Subir" y
    # "archivos"); se prueban pares en la misma fila visual.
    ordenadas = sorted(
        lineas_normalizadas,
        key=lambda item: (item[0]["bbox"][1], item[0]["bbox"][0]),
    )
    for indice, (primera, texto_primera) in enumerate(ordenadas):
        bbox_primera = primera["bbox"]
        for segunda, texto_segunda in ordenadas[indice + 1 :]:
            bbox_segunda = segunda["bbox"]
            centro_y_primera = (bbox_primera[1] + bbox_primera[3]) / 2.0
            centro_y_segunda = (bbox_segunda[1] + bbox_segunda[3]) / 2.0
            if abs(centro_y_primera - centro_y_segunda) > TOLERANCIA_FILA_MENU_PX:
                continue
            gap = max(
                bbox_segunda[0] - bbox_primera[2],
                bbox_primera[0] - bbox_segunda[2],
                0,
            )
            if gap > GAP_HORIZONTAL_MENU_PX:
                continue
            if bbox_primera[0] <= bbox_segunda[0]:
                texto_combinado = texto_primera + texto_segunda
                texto_visible = f"{primera['texto']} {segunda['texto']}"
            else:
                texto_combinado = texto_segunda + texto_primera
                texto_visible = f"{segunda['texto']} {primera['texto']}"
            similitud = similitud_subcadena(texto_combinado, objetivo)
            if similitud < UMBRAL_SIMILITUD_MENU:
                continue
            bbox_union = [
                min(bbox_primera[0], bbox_segunda[0]),
                min(bbox_primera[1], bbox_segunda[1]),
                max(bbox_primera[2], bbox_segunda[2]),
                max(bbox_primera[3], bbox_segunda[3]),
            ]
            candidatos.append(
                _candidato_menu(
                    bbox_union,
                    texto_visible,
                    min(
                        float(primera["confianza"]),
                        float(segunda["confianza"]),
                    ),
                    similitud,
                    objetivo in texto_combinado,
                    combinada=True,
                )
            )

    if not candidatos:
        return None
    return max(
        candidatos,
        key=lambda candidato: (
            candidato["exacto"],
            candidato["similitud"],
            candidato["confianza"],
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

    Si ya tiene el foco no se vuelve a activar, para no cerrar el menú
    desplegado antes de pulsar `Subir archivos`.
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


def _centros_cercanos(
    primero: dict[str, object],
    segundo: dict[str, object],
    tolerancia_px: int = TOLERANCIA_ESTABILIDAD_PX,
) -> bool:
    """Indica si dos candidatos ocupan aproximadamente el mismo centro."""
    x1, y1 = primero["centro"]
    x2, y2 = segundo["centro"]
    return abs(x1 - x2) <= tolerancia_px and abs(y1 - y2) <= tolerancia_px


def _esperar_mas(
    espera_s: float, debug: bool
) -> tuple[dict[str, object] | None, list[dict[str, object]], int]:
    """Sondea el compositor hasta encontrar un `+` estable o agotar la espera."""
    limite = time.monotonic() + max(espera_s, 0.0)
    intentos = 0
    ultimos_componentes: list[dict[str, object]] = []
    candidato_previo: dict[str, object] | None = None

    while True:
        intentos += 1
        imagen = capturar_pantalla()
        if imagen.size != (ANCHO_PANTALLA, ALTO_PANTALLA):
            raise RuntimeError(
                f"Pantalla {imagen.size[0]}x{imagen.size[1]}; las regiones se "
                f"calibraron para {ANCHO_PANTALLA}x{ALTO_PANTALLA}."
            )
        candidato, componentes = _detectar_mas(imagen)
        ultimos_componentes = componentes
        LOGGER.debug(
            "Intento %d: componentes_oscuros=%d candidato_mas=%s",
            intentos,
            len(componentes),
            candidato,
        )
        if debug:
            LOGGER.debug(
                "Componentes del compositor: %s",
                _resumen_componentes(componentes),
            )
        if candidato is not None:
            if candidato_previo is not None and _centros_cercanos(
                candidato_previo, candidato
            ):
                LOGGER.debug(
                    "Símbolo '+' estable en %s (confirmado en %d intentos).",
                    candidato["centro"],
                    intentos,
                )
                return candidato, componentes, intentos
            if candidato_previo is not None and time.monotonic() >= limite:
                LOGGER.debug(
                    "Símbolo '+' aún inestable al agotar la espera: %s -> %s.",
                    candidato_previo["centro"],
                    candidato["centro"],
                )
                return None, componentes, intentos
            if candidato_previo is not None:
                LOGGER.debug(
                    "Símbolo '+' se movió de %s a %s; se confirma de nuevo.",
                    candidato_previo["centro"],
                    candidato["centro"],
                )
            else:
                LOGGER.debug(
                    "Símbolo '+' localizado en %s; confirmando estabilidad.",
                    candidato["centro"],
                )
            candidato_previo = candidato
            time.sleep(ESPERA_ESTABILIDAD_S)
            continue
        candidato_previo = None
        if time.monotonic() >= limite:
            return None, componentes, intentos
        time.sleep(INTERVALO_SONDEO_S)


def _capturar_pantalla_validada() -> Image.Image:
    imagen = capturar_pantalla()
    if imagen.size != (ANCHO_PANTALLA, ALTO_PANTALLA):
        raise RuntimeError(
            f"Pantalla {imagen.size[0]}x{imagen.size[1]}; las regiones se "
            f"calibraron para {ANCHO_PANTALLA}x{ALTO_PANTALLA}."
        )
    return imagen


def _candidato_nuevo(
    imagen_previa: Image.Image,
    imagen_actual: Image.Image,
    bbox: list[int],
) -> bool:
    """Indica si la zona del candidato cambió tras pulsar `+`.

    Si el texto OCR ya estaba antes del clic, está en la conversación y no en
    el menú desplegable; se descarta aunque el OCR lo considere coincidente.
    """
    ancho, alto = imagen_actual.size
    x0 = max(0, int(bbox[0]) - 4)
    y0 = max(0, int(bbox[1]) - 4)
    x1 = min(ancho, int(bbox[2]) + 4)
    y1 = min(alto, int(bbox[3]) + 4)
    if x1 <= x0 or y1 <= y0:
        return False
    previa = imagen_previa.crop((x0, y0, x1, y1)).convert("L")
    actual = imagen_actual.crop((x0, y0, x1, y1)).convert("L")
    diferencia = ImageChops.difference(previa, actual)
    histograma = diferencia.histogram()
    cambiados = sum(histograma[UMBRAL_PIXEL_CAMBIO + 1 :])
    total = max(1, (x1 - x0) * (y1 - y0))
    return cambiados / total >= PROPORCION_CAMBIO_MIN


def _dialogo_archivos_abierto() -> bool:
    try:
        ventanas = _ventanas()
    except Exception as exc:
        LOGGER.debug("No se pudo listar ventanas para confirmar el diálogo: %s", exc)
        return False
    return any(
        "abrir archivos" in titulo.lower()
        and not clase.startswith("google-chrome.")
        for _, clase, titulo in ventanas
    )


def _esperar_dialogo_archivos(espera_s: float) -> bool:
    limite = time.monotonic() + max(espera_s, 0.0)
    while True:
        if _dialogo_archivos_abierto():
            return True
        if time.monotonic() >= limite:
            return False
        time.sleep(INTERVALO_DIALOGO_S)


def _registrar_busqueda_menu(
    debug: bool, busqueda: dict[str, object], contexto: str
) -> None:
    candidato = busqueda.get("candidato")
    lineas = lineas_primer_nivel(busqueda)
    LOGGER.debug(
        "Menú %s: lineas_calibradas=%d candidato_subir=%s busqueda=%s",
        contexto,
        len(lineas),
        candidato,
        resumen_busqueda(busqueda),
    )
    if debug:
        for nivel in busqueda.get("niveles") or []:
            for linea in nivel.get("lineas") or []:
                LOGGER.debug(
                    "  OCR menú nivel=%s region=%s bbox=%s confianza=%s "
                    "texto=%r",
                    nivel.get("nombre"),
                    nivel.get("region"),
                    linea["bbox"],
                    linea["confianza"],
                    linea["texto"],
                )


def _esperar_menu_subir(
    debug: bool,
    imagen_previa: Image.Image,
    ventana: tuple[int, int, int, int] | None = None,
) -> tuple[
    dict[str, object] | None,
    list[dict[str, object]],
    int,
    dict[str, object],
]:
    """Sondea el menú y escala la búsqueda solo si no aparece.

    Primero se hacen capturas nuevas de la región calibrada durante la espera
    (el menú puede tardar en pintarse). Solo si ahí no aparece se toma una
    captura nueva y se expande progresivamente hasta pantalla completa.
    """
    limite = time.monotonic() + ESPERA_MENU_S
    intentos = 0

    while True:
        intentos += 1
        time.sleep(ESPERA_UI_MENU_S)
        imagen = _capturar_pantalla_validada()
        busqueda = buscar_con_expansion(
            imagen,
            REGION_MENU,
            _localizar_subir_archivos,
            ventana=ventana,
            descripcion=f"'{OBJETIVO_MENU}' en menú",
            max_nivel=0,
        )
        _registrar_busqueda_menu(debug, busqueda, f"intento {intentos} calibrada")
        candidato = busqueda["candidato"]
        if candidato is not None:
            if _candidato_nuevo(imagen_previa, imagen, candidato["bbox"]):
                return (
                    candidato,
                    lineas_primer_nivel(busqueda),
                    intentos,
                    busqueda,
                )
            LOGGER.debug(
                "Candidato %r descartado: su zona ya existía antes del clic "
                "(bbox=%s).",
                candidato.get("texto"),
                candidato.get("bbox"),
            )
        if time.monotonic() >= limite:
            break
        time.sleep(INTERVALO_MENU_S)

    intentos += 1
    time.sleep(ESPERA_UI_MENU_S)
    imagen = _capturar_pantalla_validada()
    busqueda = buscar_con_expansion(
        imagen,
        REGION_MENU,
        _localizar_subir_archivos,
        ventana=ventana,
        descripcion=f"'{OBJETIVO_MENU}' en menú",
    )
    _registrar_busqueda_menu(debug, busqueda, f"intento {intentos} expandido")
    candidato = busqueda["candidato"]
    if candidato is not None and not _candidato_nuevo(
        imagen_previa, imagen, candidato["bbox"]
    ):
        LOGGER.debug(
            "Candidato %r descartado en búsqueda expandida: su zona ya "
            "existía antes del clic (bbox=%s).",
            candidato.get("texto"),
            candidato.get("bbox"),
        )
        candidato = None
    return (
        candidato,
        lineas_primer_nivel(busqueda),
        intentos,
        busqueda,
    )


def _lineas_cercanas_menu(
    busqueda: dict[str, object], minimo: float = 0.45, limite: int = 10
) -> list[str]:
    objetivo = normalizar(OBJETIVO_MENU)
    cercanas: list[str] = []
    for nivel in busqueda.get("niveles") or []:
        if not isinstance(nivel, dict):
            continue
        for linea in nivel.get("lineas") or []:
            texto = normalizar(str(linea["texto"]))
            similitud = similitud_subcadena(texto, objetivo)
            if similitud >= minimo:
                cercanas.append(
                    f"{nivel.get('nombre')}:{linea['texto']}@{linea['bbox']}"
                    f"(sim={similitud:.2f})"
                )
    return cercanas[:limite]


def _pulsar_esc() -> None:
    try:
        import pyautogui
    except Exception as exc:
        raise RuntimeError(
            "PyAutoGUI no pudo inicializarse para cerrar el menú."
        ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = PAUSA_PYAUTOGUI_S
    pyautogui.press("esc")


def adjuntar_archivo(
    espera_s: float, debug: bool, solo_detectar: bool = False
) -> dict[str, object]:
    """Localiza y pulsa `+`, luego localiza por OCR y pulsa `Subir archivos`."""
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    inicio = time.perf_counter()
    ventana = _asegurar_ventana_gemini()
    ventana_geom = geometria_ventana(ventana)

    ultimo_candidato_mas: dict[str, object] | None = None
    ultimos_componentes: list[dict[str, object]] = []
    ultimos_intentos_mas = 0
    ultimo_clic_mas: list[int] = []
    ultimo_candidato_subir: dict[str, object] | None = None
    ultimos_intentos_menu = 0

    for intento_adjunto in range(1, MAX_INTENTOS_ADJUNTO + 1):
        candidato_mas, componentes, intentos_mas = _esperar_mas(
            espera_s, debug
        )
        ultimo_candidato_mas = candidato_mas
        ultimos_componentes = componentes
        ultimos_intentos_mas = intentos_mas
        if candidato_mas is None:
            LOGGER.warning(
                "No se localizó el símbolo '+' en el compositor tras %d "
                "intento(s). Componentes analizados: %s",
                intentos_mas,
                _resumen_componentes(componentes),
            )
            return {
                "codigo": EXIT_MAS_NO_ENCONTRADO,
                "detalle": "símbolo '+' ausente en la región del compositor",
                "intentos": intentos_mas,
                "duracion_s": round(time.perf_counter() - inicio, 2),
            }

        x_mas, y_mas = candidato_mas["centro"]
        ultimo_clic_mas = [x_mas, y_mas]
        if solo_detectar:
            LOGGER.info(
                "Símbolo '+' localizado sin clic: bbox=%s centro=(%d, %d) "
                "puntuacion=%s intentos=%d.",
                candidato_mas["bbox"],
                x_mas,
                y_mas,
                candidato_mas["puntuacion"],
                intentos_mas,
            )
            return {
                "codigo": EXIT_OK,
                "candidato_mas": candidato_mas,
                "clic_mas": None,
                "intentos_mas": intentos_mas,
                "duracion_s": round(time.perf_counter() - inicio, 2),
            }

        # El clic debe caer sobre la misma ventana que se capturó.
        ventana = _asegurar_ventana_gemini()
        LOGGER.info(
            "Símbolo '+' localizado: bbox=%s centro=(%d, %d) forma=%s "
            "puntuacion=%s intentos=%d.",
            candidato_mas["bbox"],
            x_mas,
            y_mas,
            candidato_mas["forma"],
            candidato_mas["puntuacion"],
            intentos_mas,
        )
        imagen_previa = _capturar_pantalla_validada()
        _clic(x_mas, y_mas)
        LOGGER.info("Clic ejecutado en el símbolo '+': (%d, %d).", x_mas, y_mas)

        candidato_subir, lineas, intentos_menu, busqueda_menu = (
            _esperar_menu_subir(debug, imagen_previa, ventana_geom)
        )
        ultimo_candidato_subir = candidato_subir
        ultimos_intentos_menu = intentos_menu
        if candidato_subir is not None:
            x_subir, y_subir = candidato_subir["centro"]
            ventana = _asegurar_ventana_gemini()
            activa = _id_ventana_activa()
            if activa is not None and activa != ventana:
                LOGGER.warning(
                    "Chrome perdió el foco con el menú abierto (activa=%#x, "
                    "Gemini=%#x); se reintentará (intento %d/%d).",
                    activa,
                    ventana,
                    intento_adjunto,
                    MAX_INTENTOS_ADJUNTO,
                )
                try:
                    _pulsar_esc()
                except Exception as exc:
                    LOGGER.debug("No se pudo pulsar Esc: %s", exc)
                time.sleep(ESPERA_UI_S)
                continue

            LOGGER.info(
                "Opción %r localizada por OCR: bbox=%s centro=(%d, %d) "
                "confianza=%s exacto=%s intentos=%d.",
                candidato_subir["texto"],
                candidato_subir["bbox"],
                x_subir,
                y_subir,
                candidato_subir["confianza"],
                candidato_subir["exacto"],
                intentos_menu,
            )
            _clic(x_subir, y_subir)
            LOGGER.info(
                "Clic ejecutado en 'Subir archivos': (%d, %d).", x_subir, y_subir
            )
            if _esperar_dialogo_archivos(ESPERA_DIALOGO_ARCHIVOS_S):
                LOGGER.info("Diálogo 'Abrir archivos' abierto tras el clic.")
                time.sleep(PAUSA_POST_CLIC_S)
                return {
                    "codigo": EXIT_OK,
                    "ventana": f"{ventana:#x}",
                    "candidato_mas": ultimo_candidato_mas,
                    "clic_mas": ultimo_clic_mas,
                    "candidato_subir": candidato_subir,
                    "clic_subir": [x_subir, y_subir],
                    "intentos_mas": ultimos_intentos_mas,
                    "intentos_menu": ultimos_intentos_menu,
                    "intentos_adjunto": intento_adjunto,
                    "duracion_s": round(time.perf_counter() - inicio, 2),
                }

            LOGGER.warning(
                "El clic en 'Subir archivos' en (%d, %d) no abrió el diálogo "
                "'Abrir archivos' (intento %d/%d); se cerrará el menú y se "
                "reintentará.",
                x_subir,
                y_subir,
                intento_adjunto,
                MAX_INTENTOS_ADJUNTO,
            )
            try:
                _pulsar_esc()
            except Exception as exc:
                LOGGER.debug("No se pudo pulsar Esc tras clic fallido: %s", exc)
            time.sleep(ESPERA_UI_S)
            if intento_adjunto >= MAX_INTENTOS_ADJUNTO:
                return {
                    "codigo": EXIT_MENU_NO_ENCONTRADO,
                    "detalle": (
                        "el clic en 'Subir archivos' no abrió el diálogo "
                        "de archivos"
                    ),
                    "candidato_mas": candidato_mas,
                    "clic_mas": [x_mas, y_mas],
                    "candidato_subir": candidato_subir,
                    "clic_subir": [x_subir, y_subir],
                    "intentos_mas": ultimos_intentos_mas,
                    "intentos_menu": ultimos_intentos_menu,
                    "intentos_adjunto": intento_adjunto,
                    "duracion_s": round(time.perf_counter() - inicio, 2),
                }
            continue

        if intento_adjunto < MAX_INTENTOS_ADJUNTO:
            LOGGER.warning(
                "No se localizó %r en el menú tras pulsar '+' en (%d, %d) "
                "(intento %d/%d); se cerrará el menú y se reintentará con una "
                "captura nueva.",
                OBJETIVO_MENU,
                x_mas,
                y_mas,
                intento_adjunto,
                MAX_INTENTOS_ADJUNTO,
            )
            try:
                _pulsar_esc()
            except Exception as exc:
                LOGGER.debug("No se pudo pulsar Esc antes de reintentar: %s", exc)
            time.sleep(ESPERA_UI_S)
            continue

        evidencia = [
            f"{linea['texto']}@{linea['bbox']}" for linea in lineas
        ]
        cercanas = _lineas_cercanas_menu(busqueda_menu)
        LOGGER.warning(
            "No se localizó %r en el menú tras %d intento(s). Evidencia OCR: "
            "%s; cercanas=%s; busqueda=%s",
            OBJETIVO_MENU,
            intentos_menu,
            evidencia,
            cercanas,
            resumen_busqueda(busqueda_menu),
        )
        return {
            "codigo": EXIT_MENU_NO_ENCONTRADO,
            "detalle": "menú sin la opción 'Subir archivos'",
            "candidato_mas": candidato_mas,
            "clic_mas": [x_mas, y_mas],
            "intentos_mas": intentos_mas,
            "intentos_menu": intentos_menu,
            "intentos_adjunto": intento_adjunto,
            "texto_ocr": [linea["texto"] for linea in lineas],
            "busqueda": resumen_busqueda(busqueda_menu),
            "duracion_s": round(time.perf_counter() - inicio, 2),
        }

    raise RuntimeError("No se localizó 'Subir archivos' tras los reintentos.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Localiza el '+' por forma, lo pulsa y elige 'Subir archivos' "
            "por OCR."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y vuelca componentes/OCR de diagnóstico.",
    )
    parser.add_argument(
        "--espera",
        type=float,
        default=0.0,
        help="Segundos de sondeo antes de dar el '+' por ausente.",
    )
    parser.add_argument(
        "--solo-detectar",
        action="store_true",
        help="Localiza el '+' y calcula el clic, pero no pulsa el ratón.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== adjunta_archivo: pid=%s display=%s espera_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera,
    )
    try:
        resultado = adjuntar_archivo(
            args.espera, args.debug, args.solo_detectar
        )
    except Exception as exc:
        LOGGER.exception("No se pudo adjuntar el archivo: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    codigo = int(resultado["codigo"])
    if codigo == EXIT_OK:
        if resultado.get("clic_mas") is None:
            print(
                "[ADJUNTA] '+' detectado sin clic en "
                f"{resultado['candidato_mas']['centro']}.",
                flush=True,
            )
        else:
            print(
                "[ADJUNTA] '+' pulsado en "
                f"{resultado['clic_mas']} y 'Subir archivos' pulsado en "
                f"{resultado['clic_subir']}.",
                flush=True,
            )
    elif codigo == EXIT_MAS_NO_ENCONTRADO:
        print(
            "[ADJUNTA] Símbolo '+' no localizado en el compositor "
            f"(intentos={resultado['intentos']}).",
            file=sys.stderr,
            flush=True,
        )
    else:
        print(
            "[ADJUNTA] 'Subir archivos' no localizado en el menú "
            f"(intentos={resultado.get('intentos_menu')}).",
            file=sys.stderr,
            flush=True,
        )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
