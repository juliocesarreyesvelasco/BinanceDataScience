"""valida_microfono_07.py: Espera a que Gemini termine de generar.

Se ejecuta después de `adjunta_envia_prompt_06.py`, que ya envió el prompt y
esperó 30 s. Durante los primeros 120 s comprueba cada 5 s el botón derecho
del composer en un área ampliada y detecta el micrófono por forma (no por color
ni OCR). Si a los 2 minutos no lo ha encontrado, busca por OCR en el composer
las leyendas `Pregunta a Gemini` y `Automático` como respaldo.

Detección por forma:
- Mientras Gemini genera hay un cuadrado oscuro relleno (stop).
- Al terminar, el mismo sitio muestra un micrófono de contorno alto y relleno
  bajo. Se exige una segunda lectura de confirmación separada ~1 s para evitar
  falsos positivos por un redibujado transitorio.

El tiempo máximo de este script es 270 s; junto con los 30 s que espera el
paso 6 suma 300 s (5 minutos) desde el envío del prompt.

Uso:
    venv/bin/python gemini_screen_control_v2/valida_microfono_07.py \
        [--debug] [--espera-inicial SEGUNDOS] [--intervalo SEGUNDOS] \
        [--timeout SEGUNDOS]

Códigos de salida:
- 0: micrófono detectado (Gemini terminó de generar).
- 1: fallo de entorno, ventana o captura.
- 2: se agotó el tiempo máximo sin detectar el micrófono.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image

from busqueda_ocr_14 import leer_region, normalizar, similitud_subcadena

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.valida_microfono"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

TMP_DIR = Path("/tmp/opencode")
TIMEOUT_CAPTURA_S = 20.0

# Zona del botón derecho del composer, a la derecha del campo de texto.
# Calibrada en pantalla 1920x1080: el micrófono queda en x≈1395-1407,
# y≈973-989; la caja es amplia en alto para capturarlo completo (antes
# terminaba en y=975 y cortaba el icono).
REGION_BOTON_DERECHO = (1365, 940, 1450, 1025)
UMBRAL_OSCURO_COMPOSER = 120

# Respaldo OCR cuando el micrófono no aparece tras 2 minutos de sondeo.
# Incluye las etiquetas del composer sin invadir el texto del pie de página.
UMBRAL_FALLBACK_OCR_S = 120.0
REGION_OCR_COMPOSITOR = (680, 940, 1500, 1028)
OBJETIVO_PREGUNTA = "preguntaagemini"
OBJETIVO_AUTOMATICO = "automatico"
SIMILITUD_MINIMA_TEXTO = 0.85

# Clasificación por forma.
RELLENO_MINIMO_STOP = 0.70
ANCHO_MAXIMO_STOP = 16
ALTO_MAXIMO_STOP = 16
RELLENO_MAXIMO_MIC = 0.45
ALTO_MINIMO_MIC = 16

ESPERA_INICIAL_S = 0.0
INTERVALO_SONDEO_S = 5.0
TIMEOUT_MAXIMO_S = 270.0
ESPERA_CONFIRMACION_S = 1.0

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_TIMEOUT = 2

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


def capturar_pantalla() -> Image.Image:
    """Devuelve una copia RGB de la pantalla completa."""
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    descriptor, nombre = tempfile.mkstemp(
        prefix="gemini_v2_mic_", suffix=".png", dir=str(TMP_DIR)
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


def _recortar(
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


def _analizar_oscuro(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    umbral: int,
) -> tuple[int, tuple[int, int, int, int] | None]:
    """Cuenta píxeles oscuros y devuelve su bbox absoluto."""
    region = _recortar(imagen, caja)
    x0, y0, _, _ = caja
    pixeles = region.load()
    total = 0
    min_x = min_y = max_x = max_y = None
    for y in range(region.height):
        for x in range(region.width):
            r, g, b = pixeles[x, y][:3]
            if 0.299 * r + 0.587 * g + 0.114 * b > umbral:
                continue
            total += 1
            absoluto_x, absoluto_y = x + x0, y + y0
            if min_x is None:
                min_x = max_x = absoluto_x
                min_y = max_y = absoluto_y
            else:
                min_x = min(min_x, absoluto_x)
                max_x = max(max_x, absoluto_x)
                min_y = min(min_y, absoluto_y)
                max_y = max(max_y, absoluto_y)
    if min_x is None:
        return 0, None
    return total, (min_x, min_y, max_x, max_y)


def clasificar_boton(imagen: Image.Image) -> dict[str, object]:
    """Clasifica el botón derecho: procesando, listo o desconocido."""
    total, bbox = _analizar_oscuro(
        imagen, REGION_BOTON_DERECHO, UMBRAL_OSCURO_COMPOSER
    )
    if total == 0 or bbox is None:
        return {
            "estado": "desconocido",
            "bbox": None,
            "ancho": 0,
            "alto": 0,
            "pixeles": 0,
            "relleno": 0.0,
        }

    ancho = bbox[2] - bbox[0] + 1
    alto = bbox[3] - bbox[1] + 1
    relleno = total / (ancho * alto)
    if (
        relleno >= RELLENO_MINIMO_STOP
        and ancho <= ANCHO_MAXIMO_STOP
        and alto <= ALTO_MAXIMO_STOP
    ):
        estado = "procesando"
    elif relleno <= RELLENO_MAXIMO_MIC and alto >= ALTO_MINIMO_MIC:
        estado = "listo"
    else:
        estado = "desconocido"

    return {
        "estado": estado,
        "bbox": list(bbox),
        "ancho": ancho,
        "alto": alto,
        "pixeles": total,
        "relleno": round(relleno, 3),
    }


def _pyautogui():
    try:
        import pyautogui
    except Exception as exc:
        raise RuntimeError(
            "PyAutoGUI no pudo inicializarse. Verifica DISPLAY/XAUTHORITY y que "
            "la sesión gráfica X11 esté activa."
        ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.15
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


def _es_ventana_chrome(clase: str) -> bool:
    normalizada = clase.lower()
    return "chrome" in normalizada or "chromium" in normalizada


def _ventana_gemini() -> tuple[int, str, str] | None:
    ventanas = _ventanas()
    for ventana in ventanas:
        if _es_ventana_chrome(ventana[1]) and "gemini" in ventana[2].lower():
            return ventana
    # El título de la pestaña puede cambiar (p. ej. al cambiar de pestaña o
    # renombrar la conversación); la ventana de Chrome sigue siendo válida.
    for ventana in ventanas:
        if _es_ventana_chrome(ventana[1]):
            LOGGER.debug(
                "Ventana Chrome sin 'gemini' en el título; se usa igualmente: "
                "id=%#x titulo=%r.",
                ventana[0],
                ventana[2],
            )
            return ventana
    return None


def _asegurar_ventana_gemini() -> int:
    """Trae Chrome/Gemini al frente para que el composer sea visible."""
    ventana = _ventana_gemini()
    if ventana is None:
        raise ErrorPaso(
            "No hay una ventana de Chrome con Gemini abierta.", EXIT_ENTORNO
        )
    id_ventana, clase, titulo = ventana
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
        raise ErrorPaso(
            f"No se pudo enfocar Chrome/Gemini: {exc}", EXIT_ENTORNO
        ) from exc
    if resultado.returncode != 0:
        raise ErrorPaso(
            "wmctrl no pudo enfocar Chrome/Gemini: "
            f"{resultado.stderr.strip() or 'sin salida'}",
            EXIT_ENTORNO,
        )
    time.sleep(0.4)
    activa = _id_ventana_activa()
    if activa is not None and activa != id_ventana:
        raise ErrorPaso(
            "El foco quedó en otra ventana "
            f"({activa:#x}) en lugar de Chrome/Gemini ({id_ventana:#x}).",
            EXIT_ENTORNO,
        )
    LOGGER.debug(
        "Chrome/Gemini enfocado: id=%#x clase=%s titulo=%r.",
        id_ventana,
        clase,
        titulo,
    )
    return id_ventana


def _detectar_leyendas_listo(imagen: Image.Image) -> dict[str, object]:
    """Busca por OCR 'Pregunta a Gemini' y 'Automático' en el composer."""
    lineas = leer_region(imagen, REGION_OCR_COMPOSITOR)
    texto = " ".join(str(linea["texto"]) for linea in lineas)
    normalizado = normalizar(texto)
    similitud_pregunta = similitud_subcadena(normalizado, OBJETIVO_PREGUNTA)
    similitud_automatico = similitud_subcadena(
        normalizado, OBJETIVO_AUTOMATICO
    )
    listo = (
        similitud_pregunta >= SIMILITUD_MINIMA_TEXTO
        and similitud_automatico >= SIMILITUD_MINIMA_TEXTO
    )
    return {
        "listo": listo,
        "similitud_pregunta": round(similitud_pregunta, 3),
        "similitud_automatico": round(similitud_automatico, 3),
        "textos": [str(linea["texto"]) for linea in lineas],
    }


def _capturar_estado() -> tuple[Image.Image, dict[str, object]]:
    if _ventana_gemini() is None:
        raise ErrorPaso(
            "No hay ninguna ventana de Chrome abierta durante la espera.",
            EXIT_ENTORNO,
        )
    imagen = capturar_pantalla()
    return imagen, clasificar_boton(imagen)


def _leer_estado() -> dict[str, object]:
    _, estado = _capturar_estado()
    return estado


def esperar_microfono(
    espera_inicial_s: float,
    intervalo_s: float,
    timeout_s: float,
    debug: bool,
) -> dict[str, object]:
    if not os.environ.get("DISPLAY"):
        raise RuntimeError(
            "DISPLAY no está definido. Esta acción requiere una sesión X11."
        )

    inicio = time.perf_counter()
    _asegurar_ventana_gemini()

    espera = max(espera_inicial_s, 0.0)
    limite = time.monotonic() + espera + max(timeout_s, 0.0)
    if espera > 0:
        LOGGER.info(
            "Espera inicial de %.1f s antes de sondear el micrófono.", espera
        )
        time.sleep(espera)
    inicio_busqueda_mic = time.monotonic()

    intentos = 0
    fallback_ocr = False
    ultimo: dict[str, object] = {}
    ultimas_leyendas: dict[str, object] | None = None
    while True:
        inicio_intento = time.monotonic()
        intentos += 1
        transcurrido = time.perf_counter() - inicio
        if (
            not fallback_ocr
            and time.monotonic() - inicio_busqueda_mic
            >= UMBRAL_FALLBACK_OCR_S
        ):
            fallback_ocr = True
            LOGGER.warning(
                "Micrófono no detectado tras %.0f s; se buscará por OCR "
                "'Pregunta a Gemini' y 'Automático' en el composer.",
                UMBRAL_FALLBACK_OCR_S,
            )

        imagen, ultimo = _capturar_estado()
        ultimas_leyendas = (
            _detectar_leyendas_listo(imagen) if fallback_ocr else None
        )
        detalle_ocr = ""
        if ultimas_leyendas is not None:
            detalle_ocr = (
                f" ocr_listo={ultimas_leyendas['listo']} "
                f"sim_pregunta={ultimas_leyendas['similitud_pregunta']} "
                f"sim_automatico={ultimas_leyendas['similitud_automatico']}"
            )
        if debug:
            LOGGER.debug(
                "Sondeo %d (t=%.1fs): estado=%s bbox=%s ancho=%s alto=%s "
                "pixeles=%s relleno=%s%s.",
                intentos,
                transcurrido,
                ultimo["estado"],
                ultimo["bbox"],
                ultimo["ancho"],
                ultimo["alto"],
                ultimo["pixeles"],
                ultimo["relleno"],
                detalle_ocr,
            )
        else:
            LOGGER.info(
                "Sondeo %d (t=%.1fs): estado=%s bbox=%s relleno=%s%s.",
                intentos,
                transcurrido,
                ultimo["estado"],
                ultimo["bbox"],
                ultimo["relleno"],
                detalle_ocr,
            )

        listo_forma = ultimo["estado"] == "listo"
        listo_ocr = bool(ultimas_leyendas and ultimas_leyendas["listo"])
        if listo_forma or listo_ocr:
            LOGGER.debug(
                "Fin de generación detectado en el sondeo %d (forma=%s ocr=%s); "
                "confirmando en %.1f s.",
                intentos,
                listo_forma,
                listo_ocr,
                ESPERA_CONFIRMACION_S,
            )
            time.sleep(ESPERA_CONFIRMACION_S)
            imagen_confirmacion, confirmacion = _capturar_estado()
            leyendas_confirmacion = (
                _detectar_leyendas_listo(imagen_confirmacion)
                if fallback_ocr
                else None
            )
            if debug:
                LOGGER.debug(
                    "Confirmación: estado=%s bbox=%s relleno=%s leyendas=%s.",
                    confirmacion["estado"],
                    confirmacion["bbox"],
                    confirmacion["relleno"],
                    leyendas_confirmacion,
                )
            confirmado = confirmacion["estado"] == "listo" or bool(
                leyendas_confirmacion and leyendas_confirmacion["listo"]
            )
            if confirmado:
                metodo = (
                    "microfono"
                    if confirmacion["estado"] == "listo"
                    else "ocr"
                )
                LOGGER.info(
                    "Fin de generación detectado por %s: Gemini terminó de "
                    "generar (intentos=%d bbox=%s relleno=%s leyendas=%s "
                    "duracion_s=%.2f).",
                    metodo,
                    intentos,
                    confirmacion["bbox"],
                    confirmacion["relleno"],
                    (
                        leyendas_confirmacion
                        if leyendas_confirmacion is not None
                        else "no_aplicado"
                    ),
                    time.perf_counter() - inicio,
                )
                return {
                    "codigo": EXIT_OK,
                    "estado": "listo",
                    "metodo": metodo,
                    "intentos": intentos,
                    "ultimo_sondeo": ultimo,
                    "confirmacion": confirmacion,
                    "leyendas": leyendas_confirmacion,
                    "fallback_ocr": fallback_ocr,
                    "espera_inicial_s": round(espera, 2),
                    "intervalo_s": round(intervalo_s, 2),
                    "timeout_s": round(timeout_s, 2),
                    "duracion_s": round(time.perf_counter() - inicio, 2),
                }
            LOGGER.warning(
                "La detección no se confirmó (estado=%s, leyendas=%s); "
                "continúo sondeando.",
                confirmacion["estado"],
                leyendas_confirmacion,
            )

        ahora = time.monotonic()
        restante = limite - ahora
        if restante <= 0:
            raise ErrorPaso(
                "No se detectó el micrófono ni las leyendas de fin "
                "('Pregunta a Gemini'/'Automático') dentro del tiempo máximo "
                f"({timeout_s:.0f} s, intentos={intentos}, "
                f"ultimo_estado={ultimo.get('estado')!r}, "
                f"ultimo_bbox={ultimo.get('bbox')!r}, "
                f"ultimo_relleno={ultimo.get('relleno')!r}, "
                f"fallback_ocr={fallback_ocr}, "
                f"ultimas_leyendas={ultimas_leyendas!r}).",
                EXIT_TIMEOUT,
            )
        espera_siguiente = max(
            intervalo_s - (ahora - inicio_intento), 0.0
        )
        time.sleep(min(espera_siguiente, restante))


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Comprueba cada 5 s si aparece el micrófono en el lado derecho "
            "del composer; tras 2 minutos sin micrófono busca por OCR "
            "'Pregunta a Gemini' y 'Automático'."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y muestra cada sondeo de diagnóstico.",
    )
    parser.add_argument(
        "--espera-inicial",
        type=float,
        default=ESPERA_INICIAL_S,
        help=(
            "Espera antes del primer sondeo. Por defecto 0 porque el script 06 "
            f"ya esperó 30 s (actual {ESPERA_INICIAL_S:.0f})."
        ),
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=INTERVALO_SONDEO_S,
        help=f"Segundos entre sondeos (por defecto {INTERVALO_SONDEO_S:.0f}).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=TIMEOUT_MAXIMO_S,
        help=(
            "Tiempo máximo total de espera en segundos, incluyendo la espera "
            f"inicial (por defecto {TIMEOUT_MAXIMO_S:.0f}; con los 30 s del "
            "paso 6 suma 300 s)."
        ),
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== valida_microfono: pid=%s display=%s espera_inicial_s=%.1f "
        "intervalo_s=%.1f timeout_s=%.1f =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.espera_inicial,
        args.intervalo,
        args.timeout,
    )
    try:
        resultado = esperar_microfono(
            args.espera_inicial, args.intervalo, args.timeout, args.debug
        )
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo validar el micrófono: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[MICROFONO] Detectado tras {resultado['duracion_s']} s "
        f"(intentos={resultado['intentos']}).",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
