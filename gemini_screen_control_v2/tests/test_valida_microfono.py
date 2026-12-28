"""Tests unitarios de valida_microfono_07.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

RAIZ_V2 = Path(__file__).resolve().parent.parent
if str(RAIZ_V2) not in sys.path:
    sys.path.insert(0, str(RAIZ_V2))

import valida_microfono_07 as v  # noqa: E402


class TestClasificarBoton(unittest.TestCase):
    def test_sin_pixeles_oscuros_es_desconocido(self) -> None:
        imagen = Image.new("RGB", (1920, 1080), (255, 255, 255))
        self.assertEqual(v.clasificar_boton(imagen)["estado"], "desconocido")

    def test_cuadrado_relleno_es_procesando(self) -> None:
        imagen = Image.new("RGB", (1920, 1080), (255, 255, 255))
        dibujo = ImageDraw.Draw(imagen)
        # Cuadrado dentro de la región calibrada del botón derecho.
        dibujo.rectangle((1396, 945, 1407, 956), fill=(0, 12, 33))
        estado = v.clasificar_boton(imagen)
        self.assertEqual(estado["estado"], "procesando")

    def test_contorno_alto_es_listo(self) -> None:
        imagen = Image.new("RGB", (1920, 1080), (255, 255, 255))
        dibujo = ImageDraw.Draw(imagen)
        # Contorno tipo micrófono en la posición real del composer:
        # x≈1395-1407, y≈973-989; alto >= 16 y relleno bajo.
        dibujo.rounded_rectangle(
            (1395, 973, 1407, 989),
            radius=5,
            outline=(0, 12, 33),
            width=2,
        )
        estado = v.clasificar_boton(imagen)
        self.assertEqual(estado["estado"], "listo")

    def test_region_calibrada_cubre_el_microfono(self) -> None:
        x0, y0, x1, y1 = v.REGION_BOTON_DERECHO
        self.assertTrue(x0 <= 1395 and y0 <= 973)
        self.assertTrue(x1 >= 1407 and y1 >= 989)


class TestLeyendasListo(unittest.TestCase):
    def test_ambas_leyendas_activan_listo(self) -> None:
        lineas = [
            {"texto": "十@ Preguntaa Gemini"},
            {"texto": "Automatico"},
        ]
        with mock.patch.object(v, "leer_region", return_value=lineas):
            resultado = v._detectar_leyendas_listo(
                Image.new("RGB", (1920, 1080), "white")
            )
        self.assertTrue(resultado["listo"])

    def test_falta_una_leyenda_no_activa_listo(self) -> None:
        lineas = [{"texto": "Pregunta a Gemini"}]
        with mock.patch.object(v, "leer_region", return_value=lineas):
            resultado = v._detectar_leyendas_listo(
                Image.new("RGB", (1920, 1080), "white")
            )
        self.assertFalse(resultado["listo"])


class TestVentanaGemini(unittest.TestCase):
    def test_usa_chrome_aunque_el_titulo_cambie(self) -> None:
        ventanas = [
            (0x1, "xfce4-terminal.Xfce4-terminal", "Terminal"),
            (0x2, "google-chrome.Google-chrome", "Otra conversación"),
        ]
        with mock.patch.object(v, "_ventanas", return_value=ventanas):
            ventana = v._ventana_gemini()
        self.assertIsNotNone(ventana)
        self.assertEqual(ventana[0], 0x2)

    def test_prefiere_titulo_gemini(self) -> None:
        ventanas = [
            (0x2, "google-chrome.Google-chrome", "Otra pestaña"),
            (0x3, "google-chrome.Google-chrome", "Análisis - Google Gemini"),
        ]
        with mock.patch.object(v, "_ventanas", return_value=ventanas):
            ventana = v._ventana_gemini()
        self.assertIsNotNone(ventana)
        self.assertEqual(ventana[0], 0x3)

    def test_sin_chrome_devuelve_none(self) -> None:
        ventanas = [(0x1, "xfce4-terminal.Xfce4-terminal", "Terminal")]
        with mock.patch.object(v, "_ventanas", return_value=ventanas):
            self.assertIsNone(v._ventana_gemini())


if __name__ == "__main__":
    unittest.main()
