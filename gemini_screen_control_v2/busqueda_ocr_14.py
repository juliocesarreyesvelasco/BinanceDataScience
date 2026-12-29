"""busqueda_ocr_14.py: Utilidades compartidas de captura, OCR y búsqueda.

Centraliza:
- Captura de pantalla y motor RapidOCR (una sola instancia por proceso).
- Normalización de texto OCR y lectura de una región con bbox absoluto.
- Búsqueda por OCR con expansión progresiva de la zona:
    0. Región calibrada del script.
    1. Región calibrada ampliada con margen (recortada a la ventana).
    2. Ventana activa/completa (Chrome, diálogo GTK, etc.).
    3. Pantalla completa como último recurso.
- Utilidades de geometría de ventanas mediante `wmctrl -lxG`.

El evaluador de cada script decide qué coincidencia es válida. Si la región
calibrada no produce candidato, se amplía la búsqueda en el orden anterior y
se devuelve el primer candidato válido junto con el nivel donde apareció.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable

from PIL import Image

TMP_DIR = Path("/tmp/opencode")
TIMEOUT_CAPTURA_S = 20.0
TIMEOUT_WMCTRL_S = 8.0
MARGEN_EXPANSION_PX = 120
MAX_TEXTOS_RESUMEN = 6
LONGITUD_MAX_TEXTO_RESUMEN = 45

LOGGER = logging.getLogger("gemini_screen_control_v2.busqueda_ocr")
_MOTOR_OCR = None


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos ni separadores; sirve para comparar OCR."""
    descompuesto = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return "".join(c for c in sin_acentos.lower() if c.isalnum())


def similitud_subcadena(texto: str, objetivo: str) -> float:
    """Similitud 0..1 tolerante a errores de OCR entre textos normalizados.

    Busca la ventana de `texto` más parecida a `objetivo`, de modo que una
    etiqueta con una letra confundida por el OCR siga siendo reconocible.
    """
    if not texto or not objetivo:
        return 0.0
    if objetivo in texto:
        return 1.0
    largo = len(objetivo)
    if len(texto) <= largo:
        return SequenceMatcher(None, texto, objetivo).ratio()
    mejor = 0.0
    for tamano in {largo, max(1, largo - 1), largo + 1}:
        if tamano > len(texto):
            continue
        for inicio in range(len(texto) - tamano + 1):
            ratio = SequenceMatcher(
                None, texto[inicio : inicio + tamano], objetivo
            ).ratio()
            if ratio > mejor:
                mejor = ratio
    return mejor


def _motor_ocr():
    """Carga RapidOCR una sola vez por proceso."""
    global _MOTOR_OCR
    if _MOTOR_OCR is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception as exc:
            raise RuntimeError(
                "RapidOCR no está instalado en el venv del proyecto."
            ) from exc
        _MOTOR_OCR = RapidOCR()
        LOGGER.debug("Motor RapidOCR inicializado.")
    return _MOTOR_OCR


def _capturar_con(comando: list[str], ruta: Path, timeout: float) -> bool:
    if shutil.which(comando[0]) is None:
        return False
    try:
        resultado = subprocess.run(
            comando, capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return (
        resultado.returncode == 0
        and ruta.is_file()
        and ruta.stat().st_size > 0
    )


def capturar_pantalla(prefix: str = "gemini_v2_") -> Image.Image:
    """Devuelve una copia RGB de la pantalla completa."""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    descriptor, nombre = tempfile.mkstemp(
        prefix=prefix, suffix=".png", dir=str(TMP_DIR)
    )
    os.close(descriptor)
    ruta = Path(nombre)

    candidatos = [
        ["xfce4-screenshooter", "-f", "-s", str(ruta)],
        ["gnome-screenshot", "-f", str(ruta)],
        ["scrot", str(ruta)],
        ["import", "-window", "root", str(ruta)],
    ]
    try:
        for comando in candidatos:
            if _capturar_con(comando, ruta, TIMEOUT_CAPTURA_S):
                with Image.open(ruta) as imagen:
                    return imagen.convert("RGB").copy()
    finally:
        ruta.unlink(missing_ok=True)

    raise RuntimeError(
        "No hay un capturador de pantalla disponible. Instala "
        "xfce4-screenshooter, gnome-screenshot o scrot."
    )


def recortar(
    imagen: Image.Image, caja: tuple[int, int, int, int]
) -> Image.Image:
    x0, y0, x1, y1 = caja
    ancho, alto = imagen.size
    if x0 < 0 or y0 < 0 or x1 > ancho or y1 > alto or x1 <= x0 or y1 <= y0:
        raise RuntimeError(
            f"Región fuera de la captura {ancho}x{alto}: {caja}. "
            "Revisa las coordenadas de este script."
        )
    return imagen.crop(caja)


def leer_region(
    imagen: Image.Image, caja: tuple[int, int, int, int]
) -> list[dict[str, object]]:
    """OCR de una región; devuelve texto, confianza y bbox absoluto."""
    import numpy as np

    recorte = recortar(imagen, caja)
    resultado, _ = _motor_ocr()(np.array(recorte))
    x0, y0, _, _ = caja
    lineas: list[dict[str, object]] = []
    for puntos, texto, confianza in resultado or []:
        xs = [int(p[0]) + x0 for p in puntos]
        ys = [int(p[1]) + y0 for p in puntos]
        lineas.append(
            {
                "texto": str(texto),
                "confianza": round(float(confianza), 3),
                "bbox": [min(xs), min(ys), max(xs), max(ys)],
            }
        )
    lineas.sort(key=lambda linea: (linea["bbox"][1], linea["bbox"][0]))
    return lineas


def _id_ventana_activa() -> int | None:
    if shutil.which("xdotool") is None:
        return None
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


def listar_ventanas() -> list[dict[str, object]]:
    """Ventanas actuales con id, geometría, clase y título (`wmctrl -lxG`)."""
    if shutil.which("wmctrl") is None:
        raise RuntimeError("wmctrl no está instalado; no se pueden listar ventanas.")
    try:
        resultado = subprocess.run(
            ["wmctrl", "-lxG"],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_WMCTRL_S,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"No se pudo listar ventanas: {exc}") from exc
    if resultado.returncode != 0:
        raise RuntimeError(
            "wmctrl -lxG falló: "
            f"{resultado.stderr.strip() or 'sin salida'}"
        )

    ventanas: list[dict[str, object]] = []
    for linea in resultado.stdout.splitlines():
        partes = linea.split(maxsplit=8)
        if len(partes) < 8:
            continue
        try:
            id_ventana = int(partes[0], 16)
            x = int(partes[2])
            y = int(partes[3])
            ancho = int(partes[4])
            alto = int(partes[5])
        except ValueError:
            continue
        clase = partes[6]
        titulo = partes[8] if len(partes) > 8 else ""
        ventanas.append(
            {
                "id": id_ventana,
                "escritorio": partes[1],
                "x": x,
                "y": y,
                "ancho": ancho,
                "alto": alto,
                "bbox": (x, y, x + ancho, y + alto),
                "clase": clase,
                "titulo": titulo,
            }
        )
    return ventanas


def es_ventana_chrome(clase: str) -> bool:
    normalizada = clase.lower()
    return "chrome" in normalizada or "chromium" in normalizada


def ventana_por_id(id_ventana: int) -> dict[str, object] | None:
    for ventana in listar_ventanas():
        if ventana["id"] == id_ventana:
            return ventana
    return None


def ventana_activa() -> dict[str, object] | None:
    id_ventana = _id_ventana_activa()
    if id_ventana is None:
        return None
    return ventana_por_id(id_ventana)


def enfocar_ventana(
    id_ventana: int,
    etiqueta: str = "ventana",
    espera_s: float = 0.4,
) -> None:
    """Trae una ventana al frente con wmctrl y comprueba el foco si es posible."""
    if shutil.which("wmctrl") is None:
        raise RuntimeError("wmctrl no está instalado; no se puede enfocar la ventana.")
    if _id_ventana_activa() == id_ventana:
        return
    try:
        resultado = subprocess.run(
            ["wmctrl", "-i", "-a", f"0x{id_ventana:08x}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(
            f"No se pudo enfocar {etiqueta} ({id_ventana:#x}): {exc}"
        ) from exc
    if resultado.returncode != 0:
        raise RuntimeError(
            f"wmctrl no pudo enfocar {etiqueta} ({id_ventana:#x}): "
            f"{resultado.stderr.strip() or 'sin salida'}"
        )
    time.sleep(espera_s)
    activa = _id_ventana_activa()
    if activa is not None and activa != id_ventana:
        raise RuntimeError(
            f"El foco quedó en {activa:#x} en lugar de {etiqueta} ({id_ventana:#x})."
        )
    LOGGER.debug("%s enfocada: id=%#x.", etiqueta, id_ventana)


def ventana_gemini() -> dict[str, object] | None:
    for ventana in listar_ventanas():
        if es_ventana_chrome(str(ventana["clase"])) and "gemini" in str(
            ventana["titulo"]
        ).lower():
            return ventana
    return None


def ventana_chrome() -> dict[str, object] | None:
    for ventana in listar_ventanas():
        if es_ventana_chrome(str(ventana["clase"])):
            return ventana
    return None


def ventana_chrome_login() -> dict[str, object] | None:
    """Ventana de Chrome para el login (su título ya no contiene Gemini).

    Prefiere la ventana activa si es Chrome; si no, la primera ventana de
    Chrome disponible. Durante `accounts.google.com` el título cambia a
    "Inicia sesión..." o al nombre de la cuenta.
    """
    activa = ventana_activa()
    if activa is not None and es_ventana_chrome(str(activa["clase"])):
        return activa
    return ventana_chrome()


def geometria_ventana(id_ventana: int) -> tuple[int, int, int, int] | None:
    ventana = ventana_por_id(id_ventana)
    return ventana["bbox"] if ventana is not None else None


def geometria_ventana_activa() -> tuple[int, int, int, int] | None:
    ventana = ventana_activa()
    return ventana["bbox"] if ventana is not None else None


def geometria_ventana_gemini() -> tuple[int, int, int, int] | None:
    ventana = ventana_gemini()
    if ventana is not None:
        return ventana["bbox"]
    ventana = ventana_chrome()
    return ventana["bbox"] if ventana is not None else None


def _limitar_caja(
    caja: tuple[int, int, int, int], ancho: int, alto: int
) -> tuple[int, int, int, int] | None:
    x0, y0, x1, y1 = caja
    x0 = max(0, min(ancho, int(x0)))
    y0 = max(0, min(alto, int(y0)))
    x1 = max(0, min(ancho, int(x1)))
    y1 = max(0, min(alto, int(y1)))
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def _interseccion(
    a: tuple[int, int, int, int], b: tuple[int, int, int, int]
) -> tuple[int, int, int, int] | None:
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1, y1)


def construir_niveles(
    imagen: Image.Image,
    region_calibrada: tuple[int, int, int, int],
    ventana: tuple[int, int, int, int] | None = None,
    margen_px: int = MARGEN_EXPANSION_PX,
) -> list[dict[str, object]]:
    """Construye niveles ordenados: calibrada, ampliada, ventana, pantalla."""
    ancho, alto = imagen.size
    x0, y0, x1, y1 = region_calibrada
    margen = max(0, int(margen_px))
    ampliada = (x0 - margen, y0 - margen, x1 + margen, y1 + margen)
    if ventana is not None:
        interseccion = _interseccion(ampliada, ventana)
        if interseccion is not None:
            ampliada = interseccion

    candidatas: list[tuple[int, str, tuple[int, int, int, int] | None]] = [
        (0, "calibrada", region_calibrada),
        (1, "ampliada", ampliada),
        (2, "ventana", ventana),
        (3, "pantalla", (0, 0, ancho, alto)),
    ]
    niveles: list[dict[str, object]] = []
    vistas: set[tuple[int, int, int, int]] = set()
    for nivel, nombre, caja in candidatas:
        if caja is None:
            continue
        limitada = _limitar_caja(caja, ancho, alto)
        if limitada is None or limitada in vistas:
            continue
        vistas.add(limitada)
        niveles.append(
            {"nivel": nivel, "nombre": nombre, "caja": limitada}
        )
    return niveles


def lineas_primer_nivel(resultado: dict[str, object]) -> list[dict[str, object]]:
    """Líneas OCR de la región calibrada (o del primer nivel disponible)."""
    niveles = resultado.get("niveles") or []
    if isinstance(niveles, list) and niveles:
        primero = niveles[0]
        if isinstance(primero, dict):
            lineas = primero.get("lineas") or []
            if isinstance(lineas, list):
                return lineas
    return []


def resumen_busqueda(
    resultado: dict[str, object],
    max_textos: int = MAX_TEXTOS_RESUMEN,
) -> str:
    """Resumen compacto por nivel para logs y mensajes de error."""
    partes: list[str] = []
    niveles = resultado.get("niveles") or []
    if not isinstance(niveles, list):
        return ""
    for dato in niveles:
        if not isinstance(dato, dict):
            continue
        textos = [
            str(linea["texto"])[:LONGITUD_MAX_TEXTO_RESUMEN]
            for linea in (dato.get("lineas") or [])[:max_textos]
        ]
        partes.append(
            f"{dato.get('nombre')}:{len(dato.get('lineas') or [])}{textos}"
        )
    return "; ".join(partes)


def buscar_con_expansion(
    imagen: Image.Image,
    region_calibrada: tuple[int, int, int, int],
    evaluar: Callable[[list[dict[str, object]]], dict[str, object] | None],
    *,
    ventana: tuple[int, int, int, int] | None = None,
    descripcion: str = "objetivo",
    margen_px: int = MARGEN_EXPANSION_PX,
    incluir_pantalla: bool = True,
    max_nivel: int | None = None,
) -> dict[str, object]:
    """Busca un objetivo por OCR ampliando la región de forma progresiva.

    `evaluar(lineas)` devuelve un candidato (dict) o None. La búsqueda se
    detiene en el primer nivel con candidato. El resultado incluye el nivel y
    las líneas OCR escaneadas en cada nivel para diagnóstico.
    """
    niveles = construir_niveles(
        imagen, region_calibrada, ventana=ventana, margen_px=margen_px
    )
    if not incluir_pantalla:
        niveles = [n for n in niveles if n["nivel"] != 3]
    if max_nivel is not None:
        niveles = [n for n in niveles if int(n["nivel"]) <= max_nivel]

    datos_niveles: list[dict[str, object]] = []
    for nivel in niveles:
        caja = nivel["caja"]
        assert isinstance(caja, tuple)
        lineas = leer_region(imagen, caja)
        candidato = evaluar(lineas)
        datos_niveles.append(
            {
                "nivel": nivel["nivel"],
                "nombre": nivel["nombre"],
                "region": list(caja),
                "lineas": lineas,
            }
        )
        LOGGER.debug(
            "OCR %s: nivel %d (%s) region=%s lineas=%d textos=%s",
            descripcion,
            nivel["nivel"],
            nivel["nombre"],
            caja,
            len(lineas),
            [linea["texto"] for linea in lineas][:12],
        )
        if candidato is not None:
            candidato = dict(candidato)
            candidato["nivel_busqueda"] = nivel["nivel"]
            candidato["nivel_nombre"] = nivel["nombre"]
            candidato["region_busqueda"] = list(caja)
            LOGGER.info(
                "OCR %s localizado en nivel %d (%s) region=%s bbox=%s.",
                descripcion,
                nivel["nivel"],
                nivel["nombre"],
                caja,
                candidato.get("bbox"),
            )
            return {
                "encontrado": True,
                "candidato": candidato,
                "nivel": nivel["nivel"],
                "nivel_nombre": nivel["nombre"],
                "region": caja,
                "niveles": datos_niveles,
            }

    resultado = {
        "encontrado": False,
        "candidato": None,
        "nivel": None,
        "nivel_nombre": None,
        "region": None,
        "niveles": datos_niveles,
    }
    LOGGER.debug(
        "OCR %s no localizado en ningún nivel. Evidencia: %s",
        descripcion,
        resumen_busqueda(resultado),
    )
    return resultado
