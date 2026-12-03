"""Regresión de la fusión incremental de klines.

Cubre el bug que descartaba el backfill histórico y la reparación de huecos:
`combinar_klines` solo aceptaba velas más nuevas que `max(open_time_ms)`.
"""

import logging
import sys
import unittest
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "data_ingestion"))

import data_consolidator_03 as consolidator  # noqa: E402

INTERVALO = consolidator.INTERVALO_MS["12h"]
T0 = 1_700_000_000_000


def _vela(ts: int, close: float = 100.0, volumen: float = 1.0) -> dict:
    return {
        "open_time_ms": ts,
        "open": close,
        "high": close + 1.0,
        "low": close - 1.0,
        "close": close,
        "volume": volumen,
        "close_time_ms": ts + INTERVALO - 1,
        "quote_asset_volume": volumen * close,
        "number_of_trades": 10,
        "taker_buy_base_asset_volume": volumen / 2,
        "taker_buy_quote_asset_volume": volumen * close / 2,
    }


def _df(tiempos: list[int], **kwargs) -> pd.DataFrame:
    return consolidator.normalizar_klines([_vela(ts, **kwargs) for ts in tiempos])


class CombinarKlinesTest(unittest.TestCase):
    def test_antepone_backfill_historico(self):
        """El histórico descargado antes del inicio del archivo no se descarta."""
        previas = _df([T0, T0 + INTERVALO, T0 + 2 * INTERVALO])
        relleno = _df([T0 - 3 * INTERVALO, T0 - 2 * INTERVALO, T0 - INTERVALO])

        final = consolidator.combinar_klines(previas, relleno)

        self.assertEqual(len(final), 6)
        self.assertEqual(int(final["open_time_ms"].iloc[0]), T0 - 3 * INTERVALO)
        self.assertTrue(final["open_time_ms"].is_monotonic_increasing)

    def test_rellena_hueco_interno(self):
        previas = _df([T0, T0 + 2 * INTERVALO])
        relleno = _df([T0 + INTERVALO])

        final = consolidator.combinar_klines(previas, relleno)

        self.assertEqual(len(final), 3)
        pasos = final["open_time_ms"].diff().dropna().unique().tolist()
        self.assertEqual(pasos, [INTERVALO])

    def test_no_duplica_y_la_fila_nueva_gana(self):
        previas = _df([T0, T0 + INTERVALO, T0 + 2 * INTERVALO], close=100.0)
        frescas = _df([T0 + 2 * INTERVALO, T0 + 3 * INTERVALO], close=200.0)

        final = consolidator.combinar_klines(previas, frescas)

        self.assertEqual(len(final), 4)
        self.assertTrue(final["open_time_ms"].is_unique)
        actualizado = final.loc[final["open_time_ms"] == T0 + 2 * INTERVALO, "close"].iloc[0]
        self.assertEqual(actualizado, 200.0)

    def test_refresca_vela_en_formacion(self):
        """La última vela se sobrescribe con la versión más fresca de la API."""
        previas = _df([T0, T0 + INTERVALO], volumen=5.0)
        frescas = _df([T0 + INTERVALO], volumen=9.0)

        final = consolidator.combinar_klines(previas, frescas)

        self.assertEqual(len(final), 2)
        self.assertEqual(final["volume"].iloc[-1], 9.0)

    def test_conserva_todas_las_filas_previas(self):
        previas = _df([T0 + i * INTERVALO for i in range(10)])
        frescas = _df([T0 + 40 * INTERVALO] + [T0 + i * INTERVALO for i in range(3)])

        final = consolidator.combinar_klines(previas, frescas)

        self.assertEqual(len(final), 11)  # 10 previas + 1 realmente nueva
        self.assertTrue(set(previas["open_time_ms"]).issubset(set(final["open_time_ms"])))

    def test_maneja_frames_vacios(self):
        vacio = pd.DataFrame()

        self.assertTrue(consolidator.combinar_klines(vacio, vacio).empty)
        self.assertEqual(len(consolidator.combinar_klines(_df([T0]), vacio)), 1)
        combinado = consolidator.combinar_klines(vacio, _df([T0]))
        self.assertEqual(len(combinado), 1)
        self.assertIn("fecha_procesamiento", combinado.columns)


class AuditarDatasetTest(unittest.TestCase):
    def setUp(self):
        self.logger = logging.getLogger("test_auditoria_klines")

    def test_avisa_si_el_relleno_no_incorpora_filas(self):
        with self.assertLogs(self.logger, level="WARNING") as capturado:
            consolidator.auditar_dataset(
                self.logger, "BTCUSDT", "12h", 123, 2069,
                pd.DataFrame(), incorporadas=0, actualizadas=2, hubo_relleno=True,
            )

        self.assertTrue(any("relleno" in linea for linea in capturado.output))

    def test_sin_aviso_en_corrida_normal(self):
        with self.assertNoLogs(self.logger, level="WARNING"):
            consolidator.auditar_dataset(
                self.logger, "BTCUSDT", "5m", 1000, 1,
                pd.DataFrame(), incorporadas=0, actualizadas=1, hubo_relleno=False,
            )

    def test_avisa_si_no_se_persiste_nada(self):
        with self.assertLogs(self.logger, level="WARNING") as capturado:
            consolidator.auditar_dataset(
                self.logger, "BTCUSDT", "5m", 1000, 5,
                pd.DataFrame(), incorporadas=0, actualizadas=0, hubo_relleno=False,
            )

        self.assertTrue(any("no se persistió" in linea for linea in capturado.output))


if __name__ == "__main__":
    unittest.main()
