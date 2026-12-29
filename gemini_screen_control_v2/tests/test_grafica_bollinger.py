"""Tests unitarios de envia_grafica_telegram_14.py con snapshots sintéticos."""

from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

RAIZ_V2 = Path(__file__).resolve().parent.parent
if str(RAIZ_V2) not in sys.path:
    sys.path.insert(0, str(RAIZ_V2))

import envia_grafica_telegram_14 as g  # noqa: E402


FIN_LOCAL = pd.Timestamp("2026-12-28 20:00:00")


def _crear_csv_5m(ruta: Path) -> pd.DataFrame:
    """200 velas de 5m (16h40m) que terminan en FIN_LOCAL (hora CDMX)."""
    fechas = [FIN_LOCAL - pd.Timedelta(minutes=5 * i) for i in range(199, -1, -1)]
    filas = []
    for i, fecha in enumerate(fechas):
        base = 90000.0 + 250.0 * math.sin(i / 11.0) + i * 1.5
        open_ = base
        close = base + 30.0 * math.sin(i / 5.0)
        high = max(open_, close) + 40.0
        low = min(open_, close) - 40.0
        filas.append(
            {
                "fecha_local": fecha.strftime("%y%m%d_%H%M"),
                "open_usd": round(open_, 2),
                "high_usd": round(high, 2),
                "low_usd": round(low, 2),
                "close_usd": round(close, 2),
                "volume_btc": 10.0 + i,
            }
        )
    df = pd.DataFrame(filas)
    df.to_csv(ruta, index=False)
    return df


def _crear_csv_12h(ruta: Path) -> pd.DataFrame:
    """30 velas de 12h con `fecha_local` en CDMX (formato YYMMDD_HHMM)."""
    # Última fila: abre 2026-12-28 06:00 CDMX; cierra 18:00.
    fin_cdmx = pd.Timestamp("2026-12-28 06:00:00")
    fechas = [fin_cdmx - pd.Timedelta(hours=12 * i) for i in range(29, -1, -1)]
    filas = []
    for i, fecha in enumerate(fechas):
        base = 85000.0 + 600.0 * math.cos(i / 6.0) + i * 120.0
        open_ = base
        close = base + 150.0 * math.sin(i / 4.0)
        high = max(open_, close) + 220.0
        low = min(open_, close) - 220.0
        filas.append(
            {
                "fecha_local": fecha.strftime("%y%m%d_%H%M"),
                "open_usd": round(open_, 2),
                "high_usd": round(high, 2),
                "low_usd": round(low, 2),
                "close_usd": round(close, 2),
                "volume_btc": 100.0 + i,
            }
        )
    df = pd.DataFrame(filas)
    df.to_csv(ruta, index=False)
    return df


class TestConversionHoraria(unittest.TestCase):
    def test_5m_se_conserva_como_cdmx(self) -> None:
        serie = pd.Series(["261228_2000"])
        resultado = g._convertir_a_cdmx_naive(serie)
        self.assertEqual(resultado.iloc[0], pd.Timestamp("2026-12-28 20:00:00"))

    def test_12h_cdmx_se_conserva(self) -> None:
        serie = pd.Series(["261228_0600"])
        resultado = g._convertir_a_cdmx_naive(serie)
        self.assertEqual(resultado.iloc[0], pd.Timestamp("2026-12-28 06:00:00"))

    def test_serie_legacy_utc_se_convierte_a_cdmx(self) -> None:
        serie = pd.Series(["2026-12-28 12:00:00"])
        resultado = g._convertir_a_cdmx_naive(serie, origen_utc=True)
        self.assertEqual(resultado.iloc[0], pd.Timestamp("2026-12-28 06:00:00"))

    def test_serie_con_tz_se_normaliza_a_cdmx_naive(self) -> None:
        serie = pd.Series(["2026-12-28 12:00:00+00:00"])
        resultado = g._convertir_a_cdmx_naive(serie)
        self.assertEqual(resultado.iloc[0], pd.Timestamp("2026-12-28 06:00:00"))


class TestConstruirGrafica(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.ruta_5m = self.tmp / "snapshot_2812_2000_5.csv"
        self.ruta_12h = self.tmp / "snapshot_2812_2000_720.csv"
        self.df_5m = _crear_csv_5m(self.ruta_5m)
        self.df_12h = _crear_csv_12h(self.ruta_12h)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_genera_png_en_memoria_y_resumen(self) -> None:
        antes = set(self.tmp.iterdir())
        resultado = g.construir_grafica(self.ruta_5m, self.ruta_12h)
        imagen = resultado["imagen_bytes"]
        self.assertIsInstance(imagen, bytes)
        self.assertTrue(imagen.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertGreater(len(imagen), 10_000)
        self.assertEqual(set(self.tmp.iterdir()), antes)
        self.assertEqual(
            resultado["fecha_ultima_local"], "2026-12-28 20:00:00"
        )
        self.assertEqual(set(resultado["resumen"]), {"5m", "30m", "12h"})
        for banda in resultado["resumen"].values():
            self.assertEqual(set(banda), {"Lower", "Mid", "Upper"})
            self.assertLess(banda["Lower"], banda["Mid"])
            self.assertLess(banda["Mid"], banda["Upper"])

    def test_no_usa_velas_futuras_en_bb_12h(self) -> None:
        # Última vela 12h: abre 06:00 CDMX y cierra 18:00 CDMX.
        df_5m = g._cargar_snapshot(self.ruta_5m, es_12h=False)
        df_12h = g._cargar_snapshot(self.ruta_12h, es_12h=True)
        df_plot, _ohlc_30m = g._preparar_datos(df_5m, df_12h)
        ultimo = df_plot.iloc[-1]
        self.assertEqual(ultimo["dt"], FIN_LOCAL)
        self.assertEqual(ultimo["dt_close_12h"], pd.Timestamp("2026-12-28 18:00:00"))
        self.assertLessEqual(ultimo["dt_close_12h"], ultimo["dt"])

    def test_ventana_de_cuatro_horas(self) -> None:
        df_5m = g._cargar_snapshot(self.ruta_5m, es_12h=False)
        df_12h = g._cargar_snapshot(self.ruta_12h, es_12h=True)
        df_plot, _ohlc_30m = g._preparar_datos(df_5m, df_12h)
        self.assertEqual(
            df_plot["dt"].min(), FIN_LOCAL - pd.Timedelta(hours=4)
        )
        self.assertEqual(df_plot["dt"].max(), FIN_LOCAL)
        self.assertEqual(len(df_plot), 49)

    def test_csv_sin_columna_requerida_falla_con_codigo_3(self) -> None:
        ruta_mala = self.tmp / "malo.csv"
        self.df_5m.drop(columns=["close_usd"]).to_csv(ruta_mala, index=False)
        with self.assertRaises(g.ErrorPaso) as ctx:
            g.construir_grafica(ruta_mala, self.ruta_12h)
        self.assertEqual(ctx.exception.codigo, g.EXIT_GRAFICA)


class TestProcesarYResolver(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.ruta_5m = self.tmp / "snapshot_2812_2000_5.csv"
        self.ruta_12h = self.tmp / "snapshot_2812_2000_720.csv"
        _crear_csv_5m(self.ruta_5m)
        _crear_csv_12h(self.ruta_12h)
        self.imagenes_dir = self.tmp / "imagenes"
        self._patch_imagenes = mock.patch.object(
            g, "IMAGENES_DIR", self.imagenes_dir
        )
        self._patch_imagenes.start()

    def tearDown(self) -> None:
        self._patch_imagenes.stop()
        self._tmp.cleanup()

    def test_no_enviar_guarda_en_disco_sin_telegram(self) -> None:
        resultado = g.procesar(
            str(self.ruta_5m),
            str(self.ruta_12h),
            "2026-12-28T20:05:00-06:00",
            None,
            no_enviar=True,
        )
        self.assertFalse(resultado["enviado"])
        self.assertEqual(resultado["telegram"], "omitido")
        self.assertEqual(resultado["timestamp_proceso"], "2026-12-28T20:05:00-06:00")
        self.assertEqual(resultado["nombre_imagen"], "28_12_2026_20_05.png")
        ruta_guardada = Path(resultado["ruta_imagen"])
        self.assertEqual(ruta_guardada, self.imagenes_dir / "28_12_2026_20_05.png")
        self.assertTrue(ruta_guardada.is_file())
        contenido = ruta_guardada.read_bytes()
        self.assertTrue(contenido.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(len(contenido), resultado["bytes_imagen"])
        self.assertGreater(resultado["bytes_imagen"], 10_000)
        self.assertNotIn("imagen_bytes", resultado)

    def test_resultado_json_serializable_sin_bytes_crudos(self) -> None:
        resultado = g.procesar(
            str(self.ruta_5m),
            str(self.ruta_12h),
            "2026-12-28T20:05:00-06:00",
            None,
            no_enviar=True,
        )
        serializado = json.dumps(resultado, ensure_ascii=False)
        self.assertIn("28_12_2026_20_05.png", serializado)
        self.assertIn(str(self.imagenes_dir), serializado)
        self.assertNotIn("imagen_bytes", serializado)

    def test_solo_un_snapshot_falla_con_codigo_2(self) -> None:
        with self.assertRaises(g.ErrorPaso) as ctx:
            g.resolver_rutas(str(self.ruta_5m), None)
        self.assertEqual(ctx.exception.codigo, g.EXIT_SNAPSHOTS)

    def test_ruta_inexistente_falla_con_codigo_2(self) -> None:
        with self.assertRaises(g.ErrorPaso) as ctx:
            g.resolver_rutas(
                str(self.tmp / "no_existe_5.csv"), str(self.ruta_12h)
            )
        self.assertEqual(ctx.exception.codigo, g.EXIT_SNAPSHOTS)

    def test_timestamp_invalido_falla_con_codigo_1(self) -> None:
        with self.assertRaises(g.ErrorPaso) as ctx:
            g.procesar(
                str(self.ruta_5m),
                str(self.ruta_12h),
                "no-es-fecha",
                None,
                no_enviar=True,
            )
        self.assertEqual(ctx.exception.codigo, g.EXIT_ENTORNO)

    def test_falta_credenciales_telegram_falla_con_codigo_4(self) -> None:
        with mock.patch.object(g, "_credenciales_telegram", return_value=("", "")):
            with self.assertRaises(g.ErrorPaso) as ctx:
                g.procesar(
                    str(self.ruta_5m),
                    str(self.ruta_12h),
                    "2026-12-28T20:05:00-06:00",
                    None,
                    no_enviar=False,
                )
        self.assertEqual(ctx.exception.codigo, g.EXIT_TELEGRAM)

    def test_envio_telegram_ok_y_guarda_imagen(self) -> None:
        with (
            mock.patch.object(g, "_credenciales_telegram", return_value=("tok", "chat")),
            mock.patch.object(g, "enviar_imagen", return_value=True) as enviar,
        ):
            resultado = g.procesar(
                str(self.ruta_5m),
                str(self.ruta_12h),
                "2026-12-28T20:05:00-06:00",
                None,
                no_enviar=False,
            )
        self.assertTrue(resultado["enviado"])
        self.assertEqual(resultado["telegram"], "enviado")
        enviar.assert_called_once()
        args = enviar.call_args.args
        self.assertIsInstance(args[0], bytes)
        self.assertTrue(args[0].startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(args[1], "28_12_2026_20_05.png")
        self.assertEqual(args[2:], ("tok", "chat"))
        ruta_guardada = Path(resultado["ruta_imagen"])
        self.assertEqual(ruta_guardada, self.imagenes_dir / args[1])
        self.assertEqual(ruta_guardada.read_bytes(), args[0])

    def test_fallo_guardado_no_envia_a_telegram(self) -> None:
        self.imagenes_dir.write_text("bloquea mkdir", encoding="utf-8")
        with (
            mock.patch.object(g, "_credenciales_telegram", return_value=("tok", "chat")),
            mock.patch.object(g, "enviar_imagen", return_value=True) as enviar,
        ):
            with self.assertRaises(g.ErrorPaso) as ctx:
                g.procesar(
                    str(self.ruta_5m),
                    str(self.ruta_12h),
                    "2026-12-28T20:05:00-06:00",
                    None,
                    no_enviar=False,
                )
        self.assertEqual(ctx.exception.codigo, g.EXIT_GRAFICA)
        enviar.assert_not_called()

    def test_enviar_imagen_manda_bytes_en_memoria(self) -> None:
        respuesta = mock.Mock(status_code=200)
        respuesta.json.return_value = {"ok": True}
        datos = b"\x89PNG\r\n\x1a\ncontenido"
        with mock.patch.object(g.requests, "post", return_value=respuesta) as post:
            ok = g.enviar_imagen(
                datos, "28_12_2026_20_05.png", "tok", "chat"
            )
        self.assertTrue(ok)
        post.assert_called_once()
        self.assertTrue(post.call_args.args[0].endswith("/bottok/sendPhoto"))
        self.assertEqual(post.call_args.kwargs["data"], {"chat_id": "chat"})
        self.assertEqual(
            post.call_args.kwargs["files"],
            {
                "photo": (
                    "28_12_2026_20_05.png",
                    datos,
                    "image/png",
                )
            },
        )
        self.assertEqual(post.call_args.kwargs["timeout"], g.TIMEOUT_TELEGRAM_S)

    def test_enviar_imagen_vacia_no_llama_requests(self) -> None:
        with mock.patch.object(g.requests, "post") as post:
            self.assertFalse(g.enviar_imagen(b"", "x.png", "tok", "chat"))
        post.assert_not_called()

    def test_resolver_snapshots_elige_el_par_mas_reciente(self) -> None:
        directorio = self.tmp / "snapshots"
        directorio.mkdir()
        viejo_5m = directorio / "snapshot_2712_1000_5.csv"
        viejo_12h = directorio / "snapshot_2712_1000_720.csv"
        nuevo_5m = directorio / "snapshot_2812_2000_5.csv"
        nuevo_12h = directorio / "snapshot_2812_2000_720.csv"
        for ruta in (viejo_5m, viejo_12h, nuevo_5m, nuevo_12h):
            ruta.write_text("x", encoding="utf-8")
        with mock.patch.object(g, "SNAPSHOT_DIR", directorio):
            par = g.resolver_snapshots()
        self.assertEqual(par, (nuevo_5m, nuevo_12h))

    def test_resolver_snapshots_sin_par_falla_con_codigo_2(self) -> None:
        directorio = self.tmp / "vacio"
        directorio.mkdir()
        (directorio / "snapshot_2812_2000_5.csv").write_text("x", encoding="utf-8")
        with mock.patch.object(g, "SNAPSHOT_DIR", directorio):
            with self.assertRaises(g.ErrorPaso) as ctx:
                g.resolver_snapshots()
        self.assertEqual(ctx.exception.codigo, g.EXIT_SNAPSHOTS)


if __name__ == "__main__":
    unittest.main()
