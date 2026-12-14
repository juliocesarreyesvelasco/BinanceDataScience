"""ocr_06.py: Reconocimiento de texto sobre capturas con RapidOCR (ONNX).

Se usa para localizar el archivo 5m en el diálogo de "Abrir archivos" y para
confirmar que el adjunto apareció en el composer de Gemini. El motor se carga
una sola vez por proceso y no requiere binarios externos.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

import numpy as np
from PIL import Image

import config_00 as cfg
from log_00 import logger_gemini

LOGGER = logger_gemini("ocr")

_MOTOR = None


class ErrorOCR(RuntimeError):
    """El motor OCR no pudo inicializarse o procesar la imagen."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_OCR):
        super().__init__(mensaje)
        self.codigo = codigo


@dataclass(frozen=True)
class LineaOCR:
    texto: str
    confianza: float
    bbox: tuple[int, int, int, int]  # (x0, y0, x1, y1) absoluto

    @property
    def centro(self) -> tuple[int, int]:
        x0, y0, x1, y1 = self.bbox
        return ((x0 + x1) // 2, (y0 + y1) // 2)


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos ni separadores. Sirve para comparar OCR."""
    descompuesto = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return "".join(c for c in sin_acentos.lower() if c.isalnum())


def _motor():
    global _MOTOR
    if _MOTOR is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception as exc:
            raise ErrorOCR(
                "RapidOCR no está instalado. Ejecuta "
                "`venv/bin/pip install rapidocr-onnxruntime`."
            ) from exc
        try:
            _MOTOR = RapidOCR()
        except Exception as exc:
            raise ErrorOCR(f"RapidOCR no pudo inicializarse: {exc}") from exc
        LOGGER.debug("Motor RapidOCR inicializado")
    return _MOTOR


def reconocer(
    imagen: Image.Image, caja: tuple[int, int, int, int] | None = None
) -> list[LineaOCR]:
    """Devuelve las líneas detectadas, ordenadas de arriba hacia abajo."""
    if caja is not None:
        x0, y0, x1, y1 = caja
        if x0 < 0 or y0 < 0 or x1 > imagen.width or y1 > imagen.height or x1 <= x0 or y1 <= y0:
            raise ErrorOCR(f"Región OCR fuera de la captura {imagen.size}: {caja}")
        recorte = imagen.crop(caja)
        desfase_x, desfase_y = x0, y0
    else:
        recorte = imagen
        desfase_x = desfase_y = 0

    try:
        resultado, _ = _motor()(np.array(recorte.convert("RGB")))
    except ErrorOCR:
        raise
    except Exception as exc:
        raise ErrorOCR(f"Fallo al ejecutar OCR: {exc}") from exc

    lineas: list[LineaOCR] = []
    for item in resultado or []:
        puntos, texto, confianza = item
        xs = [int(p[0]) + desfase_x for p in puntos]
        ys = [int(p[1]) + desfase_y for p in puntos]
        lineas.append(
            LineaOCR(
                texto=str(texto),
                confianza=float(confianza),
                bbox=(min(xs), min(ys), max(xs), max(ys)),
            )
        )
    lineas.sort(key=lambda linea: (linea.bbox[1], linea.bbox[0]))
    return lineas


def contiene(
    imagen: Image.Image,
    caja: tuple[int, int, int, int],
    fragmentos: tuple[str, ...],
) -> tuple[bool, list[LineaOCR]]:
    """True si alguna línea OCR contiene alguno de los fragmentos dados."""
    lineas = reconocer(imagen, caja)
    objetivos = [normalizar(fragmento) for fragmento in fragmentos]
    for linea in lineas:
        texto = normalizar(linea.texto)
        if any(objetivo and objetivo in texto for objetivo in objetivos):
            return True, lineas
    return False, lineas
