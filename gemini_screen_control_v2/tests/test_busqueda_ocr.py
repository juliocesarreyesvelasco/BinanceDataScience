"""Tests unitarios de la búsqueda OCR con expansión progresiva."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

RAIZ_V2 = Path(__file__).resolve().parent.parent
if str(RAIZ_V2) not in sys.path:
    sys.path.insert(0, str(RAIZ_V2))

import adjunta_archivo_05 as adjunto  # noqa: E402
import adjunta_envia_prompt_06 as prompt  # noqa: E402
import busqueda_ocr_14 as ocr  # noqa: E402
import copia_respuesta_08 as copia  # noqa: E402


class FakePyAutoGUI:
    def __init__(self) -> None:
        self.clicks: list[tuple[int, int]] = []
        self.hotkeys: list[tuple[str, ...]] = []
        self.presses: list[str] = []
        self.keys_down: list[str] = []
        self.keys_up: list[str] = []

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def hotkey(self, *keys: str) -> None:
        self.hotkeys.append(keys)

    def press(self, key: str) -> None:
        self.presses.append(key)

    def keyDown(self, key: str) -> None:
        self.keys_down.append(key)

    def keyUp(self, key: str) -> None:
        self.keys_up.append(key)


class TestNiveles(unittest.TestCase):
    def test_orden_y_ampliacion_con_ventana(self) -> None:
        imagen = Image.new("RGB", (1920, 1080))
        region = (730, 810, 1450, 930)
        ventana = (0, 72, 1920, 1080)
        niveles = ocr.construir_niveles(imagen, region, ventana=ventana)
        self.assertEqual(
            [(n["nivel"], n["nombre"], n["caja"]) for n in niveles],
            [
                (0, "calibrada", (730, 810, 1450, 930)),
                (1, "ampliada", (610, 690, 1570, 1050)),
                (2, "ventana", (0, 72, 1920, 1080)),
                (3, "pantalla", (0, 0, 1920, 1080)),
            ],
        )

    def test_ampliada_se_recorta_a_ventana(self) -> None:
        imagen = Image.new("RGB", (1920, 1080))
        region = (100, 40, 1500, 95)
        ventana = (0, 72, 1600, 1000)
        niveles = ocr.construir_niveles(imagen, region, ventana=ventana)
        self.assertEqual(niveles[1]["caja"], (0, 72, 1600, 215))

    def test_dedup_de_niveles_iguales(self) -> None:
        imagen = Image.new("RGB", (1920, 1080))
        niveles = ocr.construir_niveles(
            imagen,
            (0, 0, 1920, 1080),
            ventana=(0, 0, 1920, 1080),
        )
        self.assertEqual(len(niveles), 1)
        self.assertEqual(niveles[0]["nombre"], "calibrada")


class TestBusquedaExpansion(unittest.TestCase):
    def test_encuentra_en_ventana_sin_llegar_a_pantalla(self) -> None:
        imagen = Image.new("RGB", (1920, 1080))
        region = (100, 100, 200, 150)
        ventana = (0, 72, 1920, 1080)
        llamadas: list[tuple[int, int, int, int]] = []

        def fake_leer(_imagen, caja):
            llamadas.append(caja)
            if caja == ventana:
                return [
                    {
                        "texto": "TradingBitcoin",
                        "confianza": 0.99,
                        "bbox": [10, 100, 120, 130],
                    }
                ]
            return []

        evaluar = lambda lineas: (
            {"bbox": lineas[0]["bbox"]}
            if lineas and "TradingBitcoin" in str(lineas[0]["texto"])
            else None
        )
        with mock.patch.object(ocr, "leer_region", side_effect=fake_leer):
            resultado = ocr.buscar_con_expansion(
                imagen,
                region,
                evaluar,
                ventana=ventana,
                descripcion="objetivo de prueba",
            )
        self.assertTrue(resultado["encontrado"])
        self.assertEqual(resultado["nivel"], 2)
        self.assertEqual(resultado["nivel_nombre"], "ventana")
        self.assertEqual(resultado["candidato"]["nivel_nombre"], "ventana")
        self.assertEqual(resultado["candidato"]["region_busqueda"], list(ventana))
        self.assertEqual(len(llamadas), 3)

    def test_max_nivel_limita_a_calibrada(self) -> None:
        imagen = Image.new("RGB", (1920, 1080))
        region = (100, 100, 200, 150)
        with mock.patch.object(ocr, "leer_region", return_value=[]) as leer:
            resultado = ocr.buscar_con_expansion(
                imagen,
                region,
                lambda lineas: None,
                ventana=(0, 72, 1920, 1080),
                descripcion="solo calibrada",
                max_nivel=0,
            )
        self.assertFalse(resultado["encontrado"])
        self.assertEqual(leer.call_count, 1)

    def test_falla_tras_agotar_todos_los_niveles(self) -> None:
        imagen = Image.new("RGB", (1920, 1080))
        region = (100, 100, 200, 150)
        ventana = (0, 72, 1920, 1080)
        with mock.patch.object(ocr, "leer_region", return_value=[]) as leer:
            resultado = ocr.buscar_con_expansion(
                imagen,
                region,
                lambda lineas: None,
                ventana=ventana,
                descripcion="objetivo ausente",
            )
        self.assertFalse(resultado["encontrado"])
        self.assertIsNone(resultado["candidato"])
        self.assertEqual(leer.call_count, 4)
        self.assertIn("ventana", ocr.resumen_busqueda(resultado))
        self.assertIn("pantalla", ocr.resumen_busqueda(resultado))


class TestMenuSubirArchivos(unittest.TestCase):
    def _linea(self, texto: str, bbox: list[int], confianza: float = 0.95):
        return {"texto": texto, "confianza": confianza, "bbox": bbox}

    def test_similitud_tolera_letra_confundida(self) -> None:
        self.assertGreaterEqual(
            ocr.similitud_subcadena("subirarchlvos", "subirarchivos"), 0.9
        )
        self.assertLess(
            ocr.similitud_subcadena("continuacionbajista", "subirarchivos"),
            0.5,
        )

    def test_localiza_texto_con_error_ocr(self) -> None:
        lineas = [
            self._linea("Crear imagen", [800, 880, 900, 900]),
            self._linea("Subir archlvos", [800, 920, 930, 940]),
        ]
        candidato = adjunto._localizar_subir_archivos(lineas)
        self.assertIsNotNone(candidato)
        self.assertEqual(candidato["texto"], "Subir archlvos")
        self.assertFalse(candidato["exacto"])
        self.assertTrue(candidato["combinada"] is False)
        self.assertGreaterEqual(candidato["similitud"], 0.78)

    def test_localiza_etiqueta_exacta_con_clip_delante(self) -> None:
        for texto in ("Subir archivos", "📎 Subir archivos", "d Subir archivos"):
            with self.subTest(texto=texto):
                lineas = [self._linea(texto, [820, 920, 950, 940])]
                candidato = adjunto._localizar_subir_archivos(lineas)
                self.assertIsNotNone(candidato)
                self.assertEqual(candidato["centro"], (885, 930))

    def test_localiza_etiqueta_partida_en_dos_lineas(self) -> None:
        lineas = [
            self._linea("Subir", [800, 920, 850, 940]),
            self._linea("archivos", [858, 920, 930, 940]),
        ]
        candidato = adjunto._localizar_subir_archivos(lineas)
        self.assertIsNotNone(candidato)
        self.assertTrue(candidato["combinada"])
        self.assertEqual(candidato["bbox"], [800, 920, 930, 940])

    def test_no_confunde_texto_del_grafico(self) -> None:
        lineas = [
            self._linea(
                "Continuacion Bajista Ireyectada (Predominante)",
                [812, 756, 1045, 765],
            ),
            self._linea("Taker Delta (M U50)", [812, 789, 869, 798]),
        ]
        self.assertIsNone(adjunto._localizar_subir_archivos(lineas))

    def test_espera_reintenta_calibrada_antes_de_expandir(self) -> None:
        imagen_previa = Image.new("RGB", (1920, 1080), "white")
        imagen = imagen_previa.copy()
        ImageDraw.Draw(imagen).rectangle(
            [800, 920, 930, 940], fill=(0, 0, 0)
        )
        llamadas: list[int | None] = []

        def fake_buscar(_imagen, _region, evaluar, **kwargs):
            max_nivel = kwargs.get("max_nivel")
            llamadas.append(max_nivel)
            if max_nivel == 0:
                return {
                    "encontrado": False,
                    "candidato": None,
                    "nivel": None,
                    "nivel_nombre": None,
                    "region": None,
                    "niveles": [],
                }
            candidato = evaluar(
                [self._linea("Subir archlvos", [800, 920, 930, 940])]
            )
            return {
                "encontrado": True,
                "candidato": candidato,
                "nivel": 1,
                "nivel_nombre": "ampliada",
                "region": (580, 500, 1320, 1080),
                "niveles": [],
            }

        with (
            mock.patch.object(adjunto, "ESPERA_MENU_S", 0.0),
            mock.patch.object(adjunto, "capturar_pantalla", return_value=imagen),
            mock.patch.object(
                adjunto, "buscar_con_expansion", side_effect=fake_buscar
            ),
            mock.patch.object(adjunto.time, "sleep"),
        ):
            candidato, _lineas, intentos, _busqueda = adjunto._esperar_menu_subir(
                debug=False,
                imagen_previa=imagen_previa,
                ventana=(0, 72, 1920, 1080),
            )
        self.assertIsNotNone(candidato)
        self.assertEqual(llamadas, [0, None])
        self.assertEqual(intentos, 2)


class TestTarjetaAdjunto(unittest.TestCase):
    def _linea(self, texto: str, bbox: list[int]):
        return {"texto": texto, "confianza": 0.99, "bbox": bbox}

    def test_une_nombre_partido_en_dos_lineas(self) -> None:
        lineas = [
            self._linea("CSV", [797, 777, 825, 790]),
            self._linea("snapshot_2212_1", [798, 831, 885, 844]),
            self._linea("812_5", [796, 847, 834, 862]),
            self._linea("Pregunta a Gemini", [817, 890, 956, 907]),
        ]
        tarjetas = prompt._tarjetas_ocr(lineas)
        self.assertEqual(
            [tarjeta["normalizado"] for tarjeta in tarjetas],
            ["snapshot221218125"],
        )

    def test_sondea_calibrada_y_luego_amplia(self) -> None:
        imagen = Image.new("RGB", (1920, 1080))
        llamadas: list[int | None] = []

        def fake_buscar(_imagen, _region, evaluar, **kwargs):
            max_nivel = kwargs.get("max_nivel")
            llamadas.append(max_nivel)
            if max_nivel == 0:
                return {
                    "encontrado": False,
                    "candidato": None,
                    "nivel": None,
                    "nivel_nombre": None,
                    "region": None,
                    "niveles": [],
                }
            candidato = evaluar(
                [
                    self._linea("snapshot_2212_1", [798, 831, 885, 844]),
                    self._linea("812_5", [796, 847, 834, 862]),
                ]
            )
            return {
                "encontrado": True,
                "candidato": candidato,
                "nivel": 1,
                "nivel_nombre": "ampliada",
                "region": [600, 560, 1160, 1030],
                "niveles": [],
            }

        with (
            mock.patch.object(prompt, "ESPERA_ADJUNTO_S", 0.0),
            mock.patch.object(prompt, "capturar_pantalla", return_value=imagen),
            mock.patch.object(
                prompt, "buscar_con_expansion", side_effect=fake_buscar
            ),
            mock.patch.object(prompt.time, "sleep"),
        ):
            resultado = prompt._esperar_tarjetas_adjunto(
                [Path("snapshot_2212_1812_5.csv")],
                debug=False,
                ventana=(0, 72, 1920, 1080),
            )
        self.assertEqual(
            resultado["tarjetas"]["snapshot_2212_1812_5.csv"]["texto_ocr"],
            "snapshot_2212_1812_5",
        )
        self.assertEqual(llamadas, [0, None])


class TestPromptSinFallback(unittest.TestCase):
    def test_sin_placeholder_no_hace_clic(self) -> None:
        fake = FakePyAutoGUI()
        busqueda = {
            "encontrado": False,
            "candidato": None,
            "nivel": None,
            "nivel_nombre": None,
            "region": None,
            "niveles": [],
        }
        with (
            mock.patch.object(prompt, "_asegurar_ventana_gemini"),
            mock.patch.object(prompt, "geometria_ventana_gemini", return_value=None),
            mock.patch.object(
                prompt, "_localizar_campo_texto", return_value=busqueda
            ),
            mock.patch.object(prompt, "_pyautogui", return_value=fake),
        ):
            with self.assertRaises(prompt.ErrorPaso) as ctx:
                prompt._escribir_y_enviar_prompt(
                    [
                        Path("snapshot_2212_1616_5.csv"),
                        Path("snapshot_2212_1616_720.csv"),
                    ],
                    debug=False,
                )
        self.assertEqual(ctx.exception.codigo, prompt.EXIT_PROMPT)
        self.assertEqual(fake.clicks, [])

    def test_reintenta_mismo_campo_y_envia(self) -> None:
        fake = FakePyAutoGUI()
        busqueda = {
            "encontrado": True,
            "candidato": {
                "bbox": [800, 840, 1000, 870],
                "centro": (900, 855),
                "texto": "Pregunta a Gemini",
                "confianza": 0.98,
                "nivel_busqueda": 1,
                "nivel_nombre": "ampliada",
                "region_busqueda": [610, 690, 1570, 1050],
            },
            "nivel": 1,
            "nivel_nombre": "ampliada",
            "region": (610, 690, 1570, 1050),
            "niveles": [],
        }
        visibles = iter([False, True, False])
        with (
            mock.patch.object(prompt, "_asegurar_ventana_gemini"),
            mock.patch.object(prompt, "geometria_ventana_gemini", return_value=None),
            mock.patch.object(
                prompt, "_localizar_campo_texto", return_value=busqueda
            ),
            mock.patch.object(prompt, "_pyautogui", return_value=fake),
            mock.patch.object(prompt, "_preparar_portapapeles", return_value=mock.Mock()),
            mock.patch.object(prompt, "_bombear_portapapeles") as bombear,
            mock.patch.object(
                prompt,
                "_prompt_visible_en_composer",
                side_effect=lambda _debug, _candidato=None: next(visibles),
            ),
            mock.patch.object(prompt.time, "sleep"),
        ):
            datos = prompt._escribir_y_enviar_prompt(
                [
                    Path("snapshot_2212_1616_5.csv"),
                    Path("snapshot_2212_1616_720.csv"),
                ],
                debug=False,
            )
        self.assertEqual(fake.clicks, [(900, 855), (900, 855)])
        self.assertEqual(fake.hotkeys.count(("ctrl", "v")), 2)
        self.assertEqual(bombear.call_count, 2)
        self.assertEqual(fake.presses.count("enter"), 1)
        self.assertEqual(datos["campo_texto"], [900, 855])
        self.assertEqual(datos["nivel_busqueda"], "ampliada")
        self.assertIn("verbose=off", datos["prompt"])
        self.assertIn("snapshot_2212_1616_5.csv", datos["prompt"])
        self.assertIn("snapshot_2212_1616_720.csv", datos["prompt"])
        self.assertIn("Anexo los archivos", datos["prompt"])
        self.assertIn("No devuelvas codigo ni grafica", datos["prompt"])
        self.assertIn("ESCENARIO ALCISTA", datos["prompt"])
        self.assertIn("ESCENARIO BAJISTA", datos["prompt"])
        self.assertIn("CONCLUSION", datos["prompt"])


class TestAdjuntoDoble(unittest.TestCase):
    def _crear_snapshot(self, tmp: Path, nombre: str, contenido: str = "x") -> Path:
        ruta = tmp / nombre
        ruta.write_text(contenido, encoding="utf-8")
        return ruta

    def test_resuelve_par_mas_reciente_de_la_misma_corrida(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            for nombre in (
                "snapshot_2412_1700_5.csv",
                "snapshot_2412_1700_720.csv",
                "snapshot_2412_1730_5.csv",
                "snapshot_2412_1730_720.csv",
            ):
                self._crear_snapshot(tmp, nombre)
            with mock.patch.object(prompt, "SNAPSHOT_DIR", tmp):
                archivos = prompt.resolver_snapshots()
        self.assertEqual(
            [a.name for a in archivos],
            ["snapshot_2412_1730_5.csv", "snapshot_2412_1730_720.csv"],
        )

    def test_falla_si_falta_el_12h(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            self._crear_snapshot(tmp, "snapshot_2412_1730_5.csv")
            with mock.patch.object(prompt, "SNAPSHOT_DIR", tmp):
                with self.assertRaises(prompt.ErrorPaso) as ctx:
                    prompt.resolver_snapshots()
        self.assertEqual(ctx.exception.codigo, prompt.EXIT_SNAPSHOT)
        self.assertIn("12h", str(ctx.exception))

    def test_falla_si_no_coinciden_las_corridas(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp_str:
            tmp = Path(tmp_str)
            self._crear_snapshot(tmp, "snapshot_2412_1730_5.csv")
            self._crear_snapshot(tmp, "snapshot_2412_1700_720.csv")
            with mock.patch.object(prompt, "SNAPSHOT_DIR", tmp):
                with self.assertRaises(prompt.ErrorPaso) as ctx:
                    prompt.resolver_snapshots()
        self.assertEqual(ctx.exception.codigo, prompt.EXIT_SNAPSHOT)

    def test_textos_tarjeta_recoge_dos_adjuntos(self) -> None:
        lineas = [
            {
                "texto": "snapshot_2412_1730_5.csv",
                "bbox": [730, 850, 900, 868],
                "confianza": 0.99,
            },
            {
                "texto": "snapshot_2412_1730_720.csv",
                "bbox": [910, 850, 1100, 868],
                "confianza": 0.99,
            },
        ]
        textos = [
            tarjeta["normalizado"] for tarjeta in prompt._tarjetas_ocr(lineas)
        ]
        self.assertEqual(
            textos,
            ["snapshot241217305csv", "snapshot24121730720csv"],
        )
        evaluar = prompt._evaluador_tarjetas(
            [
                Path("snapshot_2412_1730_5.csv"),
                Path("snapshot_2412_1730_720.csv"),
            ]
        )
        resultado = evaluar(lineas)
        self.assertIsNotNone(resultado)
        self.assertEqual(set(resultado["tarjetas"]), {
            "snapshot_2412_1730_5.csv",
            "snapshot_2412_1730_720.csv",
        })

    def test_evaluador_exige_ambas_tarjetas(self) -> None:
        lineas = [
            {
                "texto": "snapshot_2412_1730_5.csv",
                "bbox": [730, 850, 900, 868],
                "confianza": 0.99,
            },
        ]
        evaluar = prompt._evaluador_tarjetas(
            [
                Path("snapshot_2412_1730_5.csv"),
                Path("snapshot_2412_1730_720.csv"),
            ]
        )
        self.assertIsNone(evaluar(lineas))

    def test_construir_prompt_incluye_ambos_nombres(self) -> None:
        texto = prompt._construir_prompt(
            [
                Path("snapshot_2412_1730_5.csv"),
                Path("snapshot_2412_1730_720.csv"),
            ]
        )
        self.assertEqual(
            texto,
            "Anexo los archivos snapshot_2412_1730_5.csv y "
            "snapshot_2412_1730_720.csv realiza tu analisis. "
            "No devuelvas codigo ni grafica. Usa exactamente estos 3 "
            "encabezados: ## ESCENARIO ALCISTA, ## ESCENARIO BAJISTA y "
            "## CONCLUSION. verbose=off",
        )

    def test_ocr_real_reconoce_dos_tarjetas_con_nombre_truncado(self) -> None:
        lineas = [
            {
                "texto": "CSV",
                "bbox": [797, 809, 825, 824],
                "confianza": 0.97,
            },
            {
                "texto": "snapshot_2812_1",
                "bbox": [917, 863, 1007, 878],
                "confianza": 0.99,
            },
            {
                "texto": "snapshot_28...2",
                "bbox": [798, 864, 880, 878],
                "confianza": 0.97,
            },
            {
                "texto": "518_5",
                "bbox": [916, 880, 955, 896],
                "confianza": 1.0,
            },
            {
                "texto": "_1518_720",
                "bbox": [798, 881, 860, 895],
                "confianza": 0.95,
            },
            {
                "texto": "Pregunta a Gemini",
                "bbox": [817, 924, 956, 941],
                "confianza": 0.98,
            },
        ]
        evaluar = prompt._evaluador_tarjetas(
            [
                Path("snapshot_2812_1518_5.csv"),
                Path("snapshot_2812_1518_720.csv"),
            ]
        )
        resultado = evaluar(lineas)
        self.assertIsNotNone(resultado)
        self.assertEqual(
            set(resultado["tarjetas"]),
            {
                "snapshot_2812_1518_5.csv",
                "snapshot_2812_1518_720.csv",
            },
        )
        self.assertEqual(
            resultado["tarjetas"]["snapshot_2812_1518_5.csv"]["texto_ocr"],
            "snapshot_2812_1518_5",
        )
        self.assertEqual(
            resultado["tarjetas"]["snapshot_2812_1518_720.csv"]["texto_ocr"],
            "snapshot_28...2_1518_720",
        )
        self.assertNotIn(
            "Pregunta a Gemini",
            " ".join(str(t) for t in resultado["textos_ocr"]),
        )

    def test_ocr_real_funciona_con_anclas_en_orden_invertido(self) -> None:
        lineas = [
            {
                "texto": "snapshot_28...2",
                "bbox": [798, 864, 880, 878],
                "confianza": 0.97,
            },
            {
                "texto": "snapshot_2812_1",
                "bbox": [917, 863, 1007, 878],
                "confianza": 0.99,
            },
            {
                "texto": "_1518_720",
                "bbox": [798, 881, 860, 895],
                "confianza": 0.95,
            },
            {
                "texto": "518_5",
                "bbox": [916, 880, 955, 896],
                "confianza": 1.0,
            },
        ]
        evaluar = prompt._evaluador_tarjetas(
            [
                Path("snapshot_2812_1518_5.csv"),
                Path("snapshot_2812_1518_720.csv"),
            ]
        )
        resultado = evaluar(lineas)
        self.assertIsNotNone(resultado)
        self.assertEqual(set(resultado["tarjetas"]), {
            "snapshot_2812_1518_5.csv",
            "snapshot_2812_1518_720.csv",
        })

    def test_ocr_con_solo_una_tarjeta_no_confirma_ambas(self) -> None:
        lineas = [
            {
                "texto": "snapshot_2812_1",
                "bbox": [917, 863, 1007, 878],
                "confianza": 0.99,
            },
            {
                "texto": "518_5",
                "bbox": [916, 880, 955, 896],
                "confianza": 1.0,
            },
        ]
        evaluar = prompt._evaluador_tarjetas(
            [
                Path("snapshot_2812_1518_5.csv"),
                Path("snapshot_2812_1518_720.csv"),
            ]
        )
        self.assertIsNone(evaluar(lineas))

    def test_ocr_con_hora_distinta_no_confirma(self) -> None:
        lineas = [
            {
                "texto": "snapshot_2812_1",
                "bbox": [917, 863, 1007, 878],
                "confianza": 0.99,
            },
            {
                "texto": "snapshot_28...2",
                "bbox": [798, 864, 880, 878],
                "confianza": 0.97,
            },
            {
                "texto": "518_5",
                "bbox": [916, 880, 955, 896],
                "confianza": 1.0,
            },
            {
                "texto": "_1518_720",
                "bbox": [798, 881, 860, 895],
                "confianza": 0.95,
            },
        ]
        evaluar = prompt._evaluador_tarjetas(
            [
                Path("snapshot_2812_1515_5.csv"),
                Path("snapshot_2812_1515_720.csv"),
            ]
        )
        self.assertIsNone(evaluar(lineas))

    def test_ocr_con_tres_tarjetas_no_confunde_el_par(self) -> None:
        lineas = [
            {
                "texto": "snapshot_2812_1",
                "bbox": [917, 863, 1007, 878],
                "confianza": 0.99,
            },
            {
                "texto": "snapshot_28...2",
                "bbox": [798, 864, 880, 878],
                "confianza": 0.97,
            },
            {
                "texto": "518_5",
                "bbox": [916, 880, 955, 896],
                "confianza": 1.0,
            },
            {
                "texto": "_1518_720",
                "bbox": [798, 881, 860, 895],
                "confianza": 0.95,
            },
            {
                "texto": "snapshot_2812_1518_5.csv",
                "bbox": [1050, 863, 1200, 878],
                "confianza": 0.99,
            },
        ]
        evaluar = prompt._evaluador_tarjetas(
            [
                Path("snapshot_2812_1518_5.csv"),
                Path("snapshot_2812_1518_720.csv"),
            ]
        )
        self.assertIsNone(evaluar(lineas))

    def test_seleccion_multiple_usa_ctrl_y_verifica_ambas_filas(self) -> None:
        fake = FakePyAutoGUI()
        archivos = [
            Path("snapshot_2412_1730_5.csv"),
            Path("snapshot_2412_1730_720.csv"),
        ]
        filas = [
            {"bbox": [700, 200, 1000, 220], "centro": (850, 210)},
            {"bbox": [700, 230, 1050, 250], "centro": (875, 240)},
        ]
        imagen = Image.new("RGB", (1920, 1080), "white")
        with (
            mock.patch.object(
                prompt, "_buscar_filas_archivos", return_value=(filas, [])
            ),
            mock.patch.object(prompt, "_pyautogui", return_value=fake),
            mock.patch.object(prompt, "capturar_pantalla", return_value=imagen),
            mock.patch.object(prompt, "_fila_seleccionada", return_value=True),
            mock.patch.object(prompt.time, "sleep"),
        ):
            resultado = prompt._seleccionar_archivos(archivos, debug=False)
        self.assertEqual(resultado, filas)
        self.assertEqual(fake.clicks, [(850, 210), (875, 240)])
        self.assertEqual(fake.keys_down, ["ctrl"])
        self.assertEqual(fake.keys_up, ["ctrl"])


class TestValidacionCopia(unittest.TestCase):
    TEXTO = (
        "Escenario alcista: consolidacion semanal del mercado con impulso "
        "claramente definido. Escenario bajista: invalidacion estructural "
        "completa del soporte relevante observado."
    )

    def test_ocr_agotado_no_valida_solo_por_encabezados(self) -> None:
        busqueda = {
            "encontrado": False,
            "candidato": None,
            "nivel": None,
            "nivel_nombre": None,
            "region": None,
            "niveles": [],
        }
        with (
            mock.patch.object(copia, "capturar_pantalla"),
            mock.patch.object(copia, "geometria_ventana_gemini", return_value=None),
            mock.patch.object(copia, "geometria_ventana_activa", return_value=None),
            mock.patch.object(
                copia, "buscar_con_expansion", return_value=busqueda
            ) as buscar,
        ):
            self.assertFalse(copia._validar_texto(self.TEXTO))
        self.assertEqual(buscar.call_count, 1)

    def test_valida_cuando_ocr_comparte_tokens(self) -> None:
        def fake_buscar(_imagen, _region, evaluar, **_kwargs):
            candidato = evaluar(
                [{"texto": "consolidacion semanal del mercado"}]
            )
            return {
                "encontrado": candidato is not None,
                "candidato": candidato,
                "nivel": 1 if candidato is not None else None,
                "nivel_nombre": "ampliada" if candidato is not None else None,
                "region": None,
                "niveles": [],
            }

        with (
            mock.patch.object(copia, "capturar_pantalla"),
            mock.patch.object(copia, "geometria_ventana_gemini", return_value=None),
            mock.patch.object(copia, "geometria_ventana_activa", return_value=None),
            mock.patch.object(
                copia, "buscar_con_expansion", side_effect=fake_buscar
            ),
        ):
            self.assertTrue(copia._validar_texto(self.TEXTO))


if __name__ == "__main__":
    unittest.main()
