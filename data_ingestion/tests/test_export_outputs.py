"""Pruebas de contrato del esquema y alineación de snapshots."""

from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import export_outputs_05 as export  # noqa: E402


def _klines(n: int, freq: str, fin_utc: pd.Timestamp) -> pd.DataFrame:
    idx = pd.date_range(end=fin_utc, periods=n, freq=freq)
    ms = np.array([int(t.timestamp() * 1000) for t in idx], dtype="int64")
    rng = np.random.default_rng(7)
    close = 90000.0 + np.arange(n) * 1.5 + rng.normal(0, 20, n)
    open_ = close - rng.normal(0, 10, n)
    high = np.maximum(open_, close) + 40
    low = np.minimum(open_, close) - 40
    volume = rng.uniform(10, 500, n)
    quote = volume * close
    buy_base = volume * rng.uniform(0.3, 0.7, n)
    return pd.DataFrame(
        {
            "open_time_ms": ms,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "close_time_ms": 0,
            "quote_asset_volume": quote,
            "number_of_trades": rng.integers(1000, 10000, n),
            "taker_buy_base_asset_volume": buy_base,
            "taker_buy_quote_asset_volume": buy_base * close,
            "fecha_procesamiento": "2026-12-28 20:05:00",
            "retorno_pct": (close / open_ - 1) * 100,
            "rango_hl_pct": (high / low - 1) * 100,
            "oi_value_usd": rng.uniform(5e9, 6e9, n),
            "global_ls_ratio": rng.uniform(0.8, 2.5, n),
            "top_accounts_ratio": rng.uniform(0.8, 2.5, n),
            "top_positions_ratio": rng.uniform(0.8, 2.5, n),
            "concentracion": rng.uniform(-0.3, 0.3, n),
            "taker_buy_sell_ratio": buy_base / (volume - buy_base),
            "fundingRate": rng.normal(0, 0.0001, n),
            "oi_sum_open_interest": rng.uniform(50000, 70000, n),
            "fecha_local": "",
        }
    )


class TestSnapshotContrato(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(dir="/tmp/opencode")
        self.tmp = Path(self._tmp.name)
        self.consolidado = self.tmp / "data" / "btcusdt" / "consolidado"
        self.consolidado.mkdir(parents=True)
        self.salida = self.tmp / "outputs" / "btcusdt"
        self.salida.mkdir(parents=True)

        ruta_5m = self.consolidado / "dataset_analisis_5m.csv"
        ruta_12h = self.consolidado / "dataset_analisis_12h.csv"
        _klines(500, "5min", pd.Timestamp("2026-12-29 02:00:00", tz="UTC")).to_csv(
            ruta_5m, index=False
        )
        _klines(120, "12h", pd.Timestamp("2026-12-28 12:00:00", tz="UTC")).to_csv(
            ruta_12h, index=False
        )
        self.ruta_5m = ruta_5m
        self.ruta_12h = ruta_12h
        self.stats_5m = export.exportar_archivo(
            ruta_5m,
            self.salida / "b5.csv",
            "5m",
            archivo_12h=ruta_12h,
        )
        self.stats_12h = export.exportar_archivo(
            ruta_12h,
            self.salida / "b12.csv",
            "12h",
        )
        self.df_5m = pd.read_csv(self.salida / "b5.csv")
        self.df_12h = pd.read_csv(self.salida / "b12.csv")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_alineacion_local_cdmx_y_formato_sin_segundos(self) -> None:
        patron = re.compile(r"^\d{6}_\d{4}$")
        self.assertTrue(self.df_5m["fecha_local"].astype(str).str.match(patron).all())
        self.assertTrue(self.df_12h["fecha_local"].astype(str).str.match(patron).all())
        self.assertEqual(self.df_5m["fecha_local"].iloc[-1], "261228_2000")
        self.assertEqual(self.df_12h["fecha_local"].iloc[-1], "261228_0600")
        self.assertEqual(self.stats_5m["zona"], "America/Mexico_City")
        self.assertEqual(self.stats_12h["zona"], "America/Mexico_City")

    def test_columnas_nuevas_y_sin_duplicados(self) -> None:
        esperadas_5m = {
            "fecha_local",
            "open_usd",
            "high_usd",
            "low_usd",
            "close_usd",
            "volume_btc",
            "volume_usd",
            "num_trades",
            "taker_buy_usd",
            "taker_buy_sell_ratio_usd",
            "retorno_open_close_pct",
            "rango_high_low_pct",
            "oi_value_usd",
            "oi_sum_open_interest_btc",
            "long_short_ratio_global",
            "long_short_ratio_top_accounts",
            "long_short_ratio_top_positions",
            "concentracion_top_traders",
            "funding_rate_pct",
            "taker_delta_5m_usd",
            "taker_delta_1h_usd",
            "taker_delta_2h_usd",
            "taker_buy_sell_ratio_1h_usd",
            "oi_change_1h_pct",
            "oi_change_4h_pct",
        }
        self.assertTrue(esperadas_5m.issubset(self.df_5m.columns))
        self.assertEqual(list(self.df_5m.columns).count("funding_rate_pct"), 1)
        for vieja in (
            "quote_asset_volume",
            "number_of_trades",
            "taker_buy_quote_asset_volume",
            "oi_sum_open_interest",
            "global_ls_ratio",
            "fundingRate",
            "funding_rate_pct_5m",
            "delta_taker_usd_5m",
        ):
            self.assertNotIn(vieja, self.df_5m.columns)
        self.assertIn("oi_sum_open_interest_btc", self.df_12h.columns)
        self.assertIn("taker_delta_12h_usd", self.df_12h.columns)

    def test_bb_completas_en_todos_los_timeframes(self) -> None:
        for tf in ("5m", "30m", "12h"):
            for metrica in (
                "bb_superior",
                "bb_media",
                "bb_inferior",
                "bb_pct_b",
                "bb_pendiente_media",
                "bb_ancho_banda",
            ):
                self.assertIn(f"{metrica}_{tf}_{'usd' if 'bb_superior' in metrica or 'bb_media' in metrica or 'bb_inferior' in metrica else 'pct'}", self.df_5m.columns)
        self.assertIn("bb_superior_12h_usd", self.df_12h.columns)
        self.assertFalse(self.df_5m.tail(1).isna().any().any())

    def test_redondeo_sin_decimales_en_precios_y_bb_usd(self) -> None:
        encabezado = (self.salida / "b5.csv").read_text(encoding="utf-8").splitlines()[0].split(",")
        ultima = (self.salida / "b5.csv").read_text(encoding="utf-8").splitlines()[-1].split(",")
        fila = dict(zip(encabezado, ultima))
        sin_decimales = [
            "open_usd",
            "high_usd",
            "low_usd",
            "close_usd",
            "volume_usd",
            "num_trades",
            "taker_buy_usd",
            "oi_value_usd",
            "bb_superior_5m_usd",
            "bb_media_5m_usd",
            "bb_inferior_5m_usd",
            "bb_superior_30m_usd",
            "bb_media_30m_usd",
            "bb_inferior_30m_usd",
            "bb_superior_12h_usd",
            "bb_media_12h_usd",
            "bb_inferior_12h_usd",
            "taker_delta_5m_usd",
            "taker_delta_1h_usd",
            "taker_delta_2h_usd",
        ]
        for columna in sin_decimales:
            self.assertNotIn(".", fila[columna], columna)

    def test_ratio_taker_en_usd_es_consistente(self) -> None:
        ultima = self.df_5m.iloc[-1]
        esperado = ultima["taker_buy_usd"] / (ultima["volume_usd"] - ultima["taker_buy_usd"])
        self.assertAlmostEqual(float(ultima["taker_buy_sell_ratio_usd"]), float(esperado), places=2)


if __name__ == "__main__":
    unittest.main()
