"""Tests unitarios de copia_respuesta_08.py."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

RAIZ_V2 = Path(__file__).resolve().parent.parent
if str(RAIZ_V2) not in sys.path:
    sys.path.insert(0, str(RAIZ_V2))

import copia_respuesta_08 as c  # noqa: E402


class TestIconoCopiar(unittest.TestCase):
    def test_detecta_pareja_de_rectangulos(self) -> None:
        # Componentes con la geometría del icono real de copiar (medida en
        # pantalla 1920x1080): dos rectángulos desplazados.
        componentes = [
            (850, 888, 857, 899, 29),
            (853, 884, 861, 896, 59),
        ]
        with mock.patch.object(
            c, "_componentes_oscuros", return_value=componentes
        ):
            icono = c.localizar_icono_copiar(Image.new("RGB", (1920, 1080)))
        self.assertEqual(icono, (855, 891))

    def test_no_adivina_por_fila_de_texto_sin_pareja(self) -> None:
        # Cuatro glifos en fila pueden parecer iconos; no deben devolverse.
        componentes = [
            (790, 200, 797, 212, 30),
            (820, 200, 827, 212, 30),
            (850, 200, 857, 212, 30),
            (880, 200, 887, 212, 30),
        ]
        with (
            mock.patch.object(
                c, "_componentes_oscuros", return_value=componentes
            ),
            mock.patch.object(c, "_huecos_encerrados", return_value=[]),
        ):
            icono = c.localizar_icono_copiar(Image.new("RGB", (1920, 1080)))
        self.assertIsNone(icono)

    def test_detecta_icono_unido_con_hueco_rectangular(self) -> None:
        # Icono real unido por antialias en pantalla 1920x1080:
        # bbox 11x16, 64 px oscuros y hueco interior 6x11 (63 px).
        componentes = [(850, 917, 860, 932, 64)]
        with (
            mock.patch.object(
                c, "_componentes_oscuros", return_value=componentes
            ),
            mock.patch.object(
                c, "_huecos_encerrados", return_value=[(63, 6, 11)]
            ),
        ):
            icono = c.localizar_icono_copiar(
                Image.new("RGB", (1920, 1080), (255, 255, 255))
            )
        self.assertEqual(icono, (855, 924))

    def test_rechaza_pulgar_con_hueco_grande(self) -> None:
        # Pulgar arriba/abajo: mismo alto pero hueco 10x15, no es copiar.
        componentes = [(753, 917, 765, 933, 71)]
        with (
            mock.patch.object(
                c, "_componentes_oscuros", return_value=componentes
            ),
            mock.patch.object(
                c, "_huecos_encerrados", return_value=[(82, 10, 15)]
            ),
        ):
            icono = c.localizar_icono_copiar(
                Image.new("RGB", (1920, 1080), (255, 255, 255))
            )
        self.assertIsNone(icono)

    def test_es_icono_unido_rechaza_relleno_alto(self) -> None:
        componente = (850, 917, 860, 932, 150)
        with mock.patch.object(
            c, "_huecos_encerrados", return_value=[(63, 6, 11)]
        ):
            self.assertFalse(
                c._es_icono_copiar_unido(
                    Image.new("RGB", (1920, 1080)), componente, 160
                )
            )


class TestVentanaGemini(unittest.TestCase):
    def test_usa_chrome_aunque_el_titulo_cambie(self) -> None:
        ventanas = [
            (0x1, "xfce4-terminal.Xfce4-terminal", "Terminal"),
            (0x2, "google-chrome.Google-chrome", "Otra conversación"),
        ]
        with mock.patch.object(c, "_ventanas", return_value=ventanas):
            ventana = c._ventana_gemini()
        self.assertIsNotNone(ventana)
        self.assertEqual(ventana[0], 0x2)


if __name__ == "__main__":
    unittest.main()
