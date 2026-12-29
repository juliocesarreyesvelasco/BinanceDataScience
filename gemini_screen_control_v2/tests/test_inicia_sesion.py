"""Tests unitarios de los scripts de inicio de sesión 15, 16 y 17."""

from __future__ import annotations

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

RAIZ_V2 = Path(__file__).resolve().parent.parent
if str(RAIZ_V2) not in sys.path:
    sys.path.insert(0, str(RAIZ_V2))

import busqueda_ocr_14 as ocr  # noqa: E402
import inicia_sesion_15 as s15  # noqa: E402
import inicia_sesion_contraseña_17 as s17  # noqa: E402
import inicia_sesion_siguiente_16 as s16  # noqa: E402
import validacion_chrome_gemini_02 as val  # noqa: E402


class _FakePyAutoGUI:
    def __init__(self) -> None:
        self.llamadas: list[tuple[object, ...]] = []

    def click(self, x: int, y: int) -> None:
        self.llamadas.append(("click", x, y))

    def hotkey(self, *teclas: str) -> None:
        self.llamadas.append(("hotkey", *teclas))

    def press(self, tecla: str) -> None:
        self.llamadas.append(("press", tecla))

    def write(self, texto: str, interval: float | None = None) -> None:
        self.llamadas.append(("write", texto, interval))


class TestIniciaSesion15(unittest.TestCase):
    def test_clic_fijo_en_iniciar_sesion(self) -> None:
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":99"}),
            mock.patch.object(
                s15, "_esperar_pantalla", return_value={"encontrado": True, "intentos": 2}
            ),
            mock.patch.object(s15, "_asegurar_ventana_login", return_value={"id": 0x2}),
            mock.patch.object(s15, "_clic") as clic,
            mock.patch.object(s15.time, "sleep"),
        ):
            resultado = s15.iniciar_sesion(0.0, False)
        clic.assert_called_once_with(1848, 120)
        self.assertEqual(resultado["codigo"], s15.EXIT_OK)
        self.assertEqual(resultado["clic"], [1848, 120])
        self.assertIsInstance(json.dumps(resultado), str)

    def test_sin_pantalla_falla_con_codigo_2(self) -> None:
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":99"}),
            mock.patch.object(
                s15,
                "_esperar_pantalla",
                return_value={"encontrado": False, "intentos": 3, "busqueda": ""},
            ),
            mock.patch.object(s15, "_clic") as clic,
        ):
            with self.assertRaises(s15.ErrorPaso) as ctx:
                s15.iniciar_sesion(0.0, False)
        self.assertEqual(ctx.exception.codigo, s15.EXIT_PANTALLA)
        clic.assert_not_called()


class TestIniciaSesionSiguiente16(unittest.TestCase):
    def test_clic_fijo_en_siguiente(self) -> None:
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":99"}),
            mock.patch.object(
                s16,
                "_esperar_pantalla",
                return_value={
                    "encontrado": True,
                    "pantalla": "verificacion",
                    "intentos": 1,
                },
            ),
            mock.patch.object(s16, "_asegurar_ventana_login", return_value={"id": 0x2}),
            mock.patch.object(s16, "_clic") as clic,
            mock.patch.object(s16.time, "sleep"),
        ):
            resultado = s16.pulsar_siguiente(0.0, False)
        clic.assert_called_once_with(1388, 685)
        self.assertEqual(resultado["codigo"], s16.EXIT_OK)
        self.assertEqual(resultado["clic"], [1388, 685])

    def test_clic_fijo_en_cuenta(self) -> None:
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":99"}),
            mock.patch.object(
                s16,
                "_esperar_pantalla",
                return_value={
                    "encontrado": True,
                    "pantalla": "seleccion_cuenta",
                    "intentos": 1,
                },
            ),
            mock.patch.object(s16, "_asegurar_ventana_login", return_value={"id": 0x2}),
            mock.patch.object(s16, "_clic") as clic,
            mock.patch.object(s16.time, "sleep"),
        ):
            resultado = s16.pulsar_siguiente(0.0, False)
        clic.assert_called_once_with(1210, 498)
        self.assertEqual(resultado["pantalla"], "seleccion_cuenta")
        self.assertEqual(resultado["clic"], [1210, 498])


class TestIniciaSesionContrasena17(unittest.TestCase):
    def test_teclea_password_sin_filtrarla_en_resultado(self) -> None:
        fake = _FakePyAutoGUI()
        password = "Juli0pdh.2026"
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":99"}),
            mock.patch.object(s17, "_leer_password", return_value=password),
            mock.patch.object(
                s17, "_esperar_pantalla", return_value={"encontrado": True, "intentos": 1}
            ),
            mock.patch.object(s17, "_asegurar_ventana_login", return_value={"id": 0x2}),
            mock.patch.object(s17, "_pyautogui", return_value=fake),
            mock.patch.object(s17.time, "sleep"),
        ):
            resultado = s17.ingresar_password(0.0, False)

        self.assertEqual(
            fake.llamadas,
            [
                ("click", 1215, 540),
                ("hotkey", "ctrl", "a"),
                ("press", "backspace"),
                ("write", password, s17.INTERVALO_TECLADO_S),
                ("click", 1388, 685),
            ],
        )
        serializado = json.dumps(resultado, ensure_ascii=False)
        self.assertNotIn(password, serializado)
        self.assertTrue(resultado["password_tecleada"])
        self.assertEqual(resultado["clics"], [[1215, 540], [1388, 685]])

    def test_lee_password_desde_entorno(self) -> None:
        with (
            mock.patch.object(s17, "load_dotenv"),
            mock.patch.dict(os.environ, {"GEMINI_PASSWORD": "clave-secreta"}),
        ):
            self.assertEqual(s17._leer_password(), "clave-secreta")

    def test_sin_variable_password_falla_con_codigo_3(self) -> None:
        with (
            mock.patch.object(s17, "load_dotenv"),
            mock.patch.dict(os.environ, {}, clear=True),
        ):
            with self.assertRaises(s17.ErrorPaso) as ctx:
                s17._leer_password()
        self.assertEqual(ctx.exception.codigo, s17.EXIT_PASSWORD)

    def test_sin_pantalla_no_teclea_password(self) -> None:
        with (
            mock.patch.dict(os.environ, {"DISPLAY": ":99"}),
            mock.patch.object(s17, "_leer_password", return_value="secreto"),
            mock.patch.object(
                s17,
                "_esperar_pantalla",
                return_value={"encontrado": False, "intentos": 2, "busqueda": ""},
            ),
            mock.patch.object(s17, "_teclear_password") as teclear,
        ):
            with self.assertRaises(s17.ErrorPaso) as ctx:
                s17.ingresar_password(0.0, False)
        self.assertEqual(ctx.exception.codigo, s17.EXIT_PANTALLA)
        teclear.assert_not_called()


class TestVentanaChromeLogin(unittest.TestCase):
    def test_prefiere_ventana_activa_de_chrome(self) -> None:
        activa = {
            "id": 0x2,
            "clase": "google-chrome.Google-chrome",
            "titulo": "Inicia sesión: Cuentas de Google",
        }
        with mock.patch.object(ocr, "ventana_activa", return_value=activa):
            self.assertEqual(ocr.ventana_chrome_login(), activa)

    def test_si_activa_no_es_chrome_usa_cualquier_chrome(self) -> None:
        terminal = {"id": 0x1, "clase": "xfce4-terminal.Xfce4-terminal"}
        chrome = {
            "id": 0x2,
            "clase": "google-chrome.Google-chrome",
            "titulo": "Julio Cesar Reyes",
        }
        with (
            mock.patch.object(ocr, "ventana_activa", return_value=terminal),
            mock.patch.object(ocr, "ventana_chrome", return_value=chrome),
        ):
            self.assertEqual(ocr.ventana_chrome_login(), chrome)


class TestValidacionFastFail(unittest.TestCase):
    def test_sesion_cerrada_conocida_devuelve_3_sin_esperar(self) -> None:
        imagen = Image.new("RGB", (1920, 1080), "white")
        estado = {
            "codigo": val.EXIT_SESION,
            "pagina": {"encontrado": True, "texto_ocr": []},
            "sesion": {
                "activa": False,
                "cerrada": True,
                "texto_ocr": ["Iniciar sesión"],
            },
        }
        with (
            mock.patch.object(val, "_enfocar_chrome_gemini", return_value=True),
            mock.patch.object(val, "capturar_pantalla", return_value=imagen),
            mock.patch.object(val, "_validar_una_vez", return_value=estado) as una,
            mock.patch.object(val, "_evidencia"),
        ):
            resultado = val.validar(45.0, False)
        self.assertEqual(resultado["codigo"], val.EXIT_SESION)
        self.assertEqual(una.call_count, 1)


if __name__ == "__main__":
    unittest.main()
