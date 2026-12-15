"""respuesta_10.py: Espera el fin de la respuesta de Gemini, la copia y la valida.

Flujo:
1. Sondea cada 2 s el botón del composer: cuadrado relleno = procesando,
   micrófono = respuesta terminada (dos lecturas consecutivas).
2. Desplaza la conversación hasta encontrar la fila de acciones y el icono de
   copiar.
3. Hace clic en copiar, lee el portapapeles con tkinter y valida que el texto
   corresponda a la respuesta visible (OCR).
"""

from __future__ import annotations

import re
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import tkinter as tk

import config_00 as cfg
import entrada_03 as entrada
import navegador_01 as navegador
import ocr_06 as ocr
import pantalla_02 as pantalla
import alertas_07 as alertas
from log_00 import logger_gemini

LOGGER = logger_gemini("respuesta")


class ErrorRespuesta(RuntimeError):
    """La respuesta no terminó, no se copió o no se pudo validar."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_RESPUESTA):
        super().__init__(mensaje)
        self.codigo = codigo


def _reparar_mojibake(texto: str) -> str:
    """Corrige el texto si Chrome sirvió el portapapeles como STRING latin-1."""
    if "Ã" not in texto and "Â" not in texto:
        return texto
    try:
        return texto.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texto


def _leer_portapapeles() -> str:
    try:
        raiz = tk.Tk()
    except tk.TclError:
        return ""
    texto = ""
    try:
        raiz.withdraw()
        # Se pide UTF8_STRING explícitamente: el tipo STRING de X11 degrada
        # los acentos a latin-1 (mojibake).
        for tipo in ("UTF8_STRING", None):
            try:
                if tipo is None:
                    texto = raiz.clipboard_get()
                else:
                    texto = raiz.clipboard_get(type=tipo)
            except tk.TclError:
                continue
            if texto:
                break
    finally:
        raiz.destroy()
    return _reparar_mojibake(texto)


def _tokens(texto: str) -> set[str]:
    normalizado = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(
        c for c in normalizado if not unicodedata.combining(c)
    ).lower()
    limpio = "".join(c if c.isalnum() else " " for c in sin_acentos)
    return {
        palabra
        for palabra in limpio.split()
        if len(palabra) >= cfg.LONGITUD_MINIMA_TOKEN
    }


PATRON_BLOQUE_CERRADO = re.compile(r"```[^\n]*\n.*?```", re.DOTALL)
PATRON_VINETAS = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")


def _limpiar_markdown(texto: str) -> str:
    """Quita marcas básicas de markdown para que Telegram lo muestre limpio."""
    limpio = texto.replace("**", "").replace("__", "").replace("`", "")
    limpio = re.sub(r"^#{1,6}\s*", "", limpio)
    limpio = PATRON_VINETAS.sub("", limpio)
    return " ".join(limpio.split()).strip()


def extraer_bullets(texto: str) -> list[str]:
    """Convierte la parte narrativa de la respuesta en bullets para Telegram.

    Los bloques de código y su salida de consola no se envían como texto: el
    código se procesa aparte para generar la imagen. Las líneas de continuación
    se unen al bullet anterior; una línea que empieza con viñeta inicia otro.
    """
    narrativa = PATRON_BLOQUE_CERRADO.sub("", texto)
    bullets: list[str] = []
    actual: list[str] = []

    def cerrar() -> None:
        if not actual:
            return
        limpio = _limpiar_markdown(" ".join(actual))
        if limpio:
            bullets.append(limpio)
        actual.clear()

    for linea in narrativa.splitlines():
        limpia = linea.strip()
        if not limpia:
            cerrar()
            continue
        normalizada = ocr.normalizar(limpia)
        es_alerta = "notimportante" in normalizada
        if PATRON_VINETAS.match(limpia) or es_alerta:
            cerrar()
        actual.append(limpia)
    cerrar()
    return bullets


def contiene_alerta_completitud(texto: str) -> bool:
    """True si Gemini marcó que el prompt limita el análisis."""
    objetivo = ocr.normalizar(cfg.ALERTA_COMPLETITUD)
    return objetivo in ocr.normalizar(texto)


def _validar_texto(texto: str) -> bool:
    """Compara el final del portapapeles con el OCR de la respuesta visible."""
    imagen = pantalla.capturar_pantalla()
    lineas = ocr.reconocer(imagen, cfg.REGION_TEXTO_RESPUESTA)
    tokens_ocr = _tokens(" ".join(linea.texto for linea in lineas))
    if len(tokens_ocr) < 5:
        LOGGER.warning(
            "Validación OCR omitida: solo %d tokens visibles.", len(tokens_ocr)
        )
        return True
    tokens_texto = _tokens(texto[-1500:])
    comunes = tokens_ocr & tokens_texto
    LOGGER.debug(
        "Validación portapapeles: %d tokens OCR, %d comunes=%s",
        len(tokens_ocr),
        len(comunes),
        sorted(comunes)[:8],
    )
    return len(comunes) >= cfg.TOKENS_VALIDACION_MINIMOS


def _esperar_portapapeles(previo: str) -> str:
    limite = time.monotonic() + cfg.ESPERA_PORTAPAPELES_S
    while time.monotonic() < limite:
        texto = _leer_portapapeles()
        if (
            texto
            and texto != previo
            and len(texto.strip()) >= cfg.MIN_CARACTERES_RESPUESTA
        ):
            return texto
        time.sleep(cfg.INTERVALO_PORTAPAPELES_S)
    return ""


def _localizar_copiar() -> tuple[int, int]:
    imagen = pantalla.capturar_pantalla()
    icono = pantalla.localizar_icono_copiar(imagen)
    if icono is not None:
        LOGGER.info("Icono de copiar visible en %s.", icono)
        return icono

    for intento in range(1, cfg.MAX_SCROLLS_RESPUESTA + 1):
        entrada.desplazar(
            cfg.PASO_SCROLL_RESPUESTA, *cfg.PUNTO_SCROLL
        )
        time.sleep(cfg.ESPERA_SCROLL_S)
        imagen = pantalla.capturar_pantalla()
        icono = pantalla.localizar_icono_copiar(imagen)
        if icono is not None:
            LOGGER.info(
                "Icono de copiar encontrado tras %d scroll(s): %s.",
                intento,
                icono,
            )
            return icono
        LOGGER.debug("Scroll %d sin fila de acciones visible.", intento)

    # Último recurso: coordenada fija, solo si hay un glifo oscuro en el sitio.
    total, bbox = pantalla._analizar_oscuro(
        imagen,
        (
            cfg.CLICK_COPIAR_FALLBACK[0] - 10,
            cfg.CLICK_COPIAR_FALLBACK[1] - 10,
            cfg.CLICK_COPIAR_FALLBACK[0] + 10,
            cfg.CLICK_COPIAR_FALLBACK[1] + 10,
        ),
        cfg.UMBRAL_OSCURO_ICONO,
    )
    if total >= 15 and bbox is not None:
        LOGGER.warning(
            "Se usa la coordenada fija de copiar %s (glifos=%d).",
            cfg.CLICK_COPIAR_FALLBACK,
            total,
        )
        return cfg.CLICK_COPIAR_FALLBACK
    raise ErrorRespuesta(
        "No se encontró el icono de copiar tras desplazar la conversación."
    )


def _copiar_respuesta() -> str:
    previo = _leer_portapapeles()
    for intento in range(1, 3):
        icono = _localizar_copiar()
        entrada.clic(*icono)
        texto = _esperar_portapapeles(previo)
        if texto and _validar_texto(texto):
            LOGGER.info(
                "Respuesta copiada y validada: caracteres=%d intento=%d.",
                len(texto),
                intento,
            )
            return texto
        LOGGER.warning(
            "Copia no válida en el intento %d (caracteres=%d).",
            intento,
            len(texto),
        )
    raise ErrorRespuesta(
        "No se pudo copiar la respuesta de Gemini o el portapapeles no "
        "coincide con el texto visible."
    )


def guardar_respuesta_txt(texto: str) -> Path:
    """Guarda el texto copiado en hola_deepseek/respuesta_gemini_DDMM_HHMM.txt."""
    directorio = cfg.RESPUESTAS_DIR
    directorio.mkdir(parents=True, exist_ok=True)
    ruta = directorio / f"respuesta_gemini_{datetime.now():%d%m_%H%M}.txt"
    ruta.write_text(texto, encoding="utf-8")
    LOGGER.info(
        "Respuesta de Gemini guardada: %s (caracteres=%d).",
        ruta,
        len(texto),
    )
    return ruta


def esperar_respuesta(ventana: navegador.Ventana) -> str:
    """Espera el micrófono, localiza copiar y devuelve el texto copiado."""
    inicio = time.perf_counter()
    navegador.activar_ventana(ventana)

    mic_consecutivos = 0
    desconocidos = 0
    limite = time.monotonic() + cfg.ESPERA_RESPUESTA_S
    while time.monotonic() < limite:
        imagen = pantalla.capturar_pantalla()
        estado = pantalla.estado_composer(imagen)
        LOGGER.debug("Estado del composer: %s", estado)
        if estado == "listo":
            mic_consecutivos += 1
            desconocidos = 0
            if mic_consecutivos >= cfg.LECTURAS_MIC_CONSECUTIVAS:
                LOGGER.info(
                    "Respuesta terminada tras %.1f s.",
                    time.perf_counter() - inicio,
                )
                alertas.notificar_paso(
                    imagen,
                    "Respuesta terminada",
                    f"Espera: {time.perf_counter() - inicio:.0f}s",
                )
                break
        else:
            mic_consecutivos = 0
            if estado == "desconocido":
                desconocidos += 1
                if desconocidos >= cfg.MAX_LECTURAS_DESCONOCIDAS:
                    raise ErrorRespuesta(
                        "No se pudo clasificar el botón del composer durante "
                        f"{desconocidos} lecturas consecutivas."
                    )
            else:
                desconocidos = 0
        time.sleep(cfg.INTERVALO_PROCESO_S)
    else:
        raise ErrorRespuesta(
            "Gemini no terminó la respuesta en "
            f"{cfg.ESPERA_RESPUESTA_S:.0f} s."
        )

    texto = _copiar_respuesta()
    LOGGER.info(
        "Respuesta lista: caracteres=%d duracion_s=%.2f.",
        len(texto),
        time.perf_counter() - inicio,
    )
    return texto
