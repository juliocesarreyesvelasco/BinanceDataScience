"""Descarga manual de Klines históricas desde Binance Vision."""
import argparse
import io
import zipfile
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
from dateutil.relativedelta import relativedelta

from log_config_00 import PIPELINE_LOG, configurar_logger

COLUMNAS_KLINES = [
    "open_time_ms", "open", "high", "low", "close", "volume",
    "close_time_ms", "quote_asset_volume", "number_of_trades",
    "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume", "ignore"
]


def descargar_zips_vision(symbol: str, tf: str, start_date: datetime, end_date: datetime, logger):
    current_date = start_date
    dataframes = []

    while current_date < end_date:
        mes_str = current_date.strftime("%Y-%m")
        url = f"https://data.binance.vision/data/futures/um/monthly/klines/{symbol}/{tf}/{symbol}-{tf}-{mes_str}.zip"

        try:
            res = requests.get(url, timeout=20)
            if res.status_code == 200:
                logger.debug(f"[binance_vision] {symbol} {tf}: Descargando {mes_str}...")
                with zipfile.ZipFile(io.BytesIO(res.content)) as z:
                    for filename in z.namelist():
                        with z.open(filename) as f:
                            # OPTIMIZACIÓN: Motor pyarrow para carga masiva y veloz
                            try:
                                df = pd.read_csv(f, header=None, engine="pyarrow")
                            except ImportError:
                                df = pd.read_csv(f, header=None)
                            dataframes.append(df)
            else:
                logger.warning(f"[binance_vision] {symbol} {tf}: No disponible {mes_str} (HTTP {res.status_code})")
        except Exception as e:
            logger.error(f"[binance_vision] Error descargando {mes_str}: {e}")

        current_date += relativedelta(months=1)

    if not dataframes:
        return 0

    df_klines = pd.concat(dataframes, ignore_index=True)
    if df_klines.shape[1] == 12:
        df_klines.columns = COLUMNAS_KLINES

    df_klines["open_time_ms"] = pd.to_numeric(df_klines["open_time_ms"], errors="coerce")
    df_klines.dropna(subset=["open_time_ms"], inplace=True)
    df_klines["open_time_ms"] = df_klines["open_time_ms"].astype("int64")
    df_klines.drop_duplicates(subset=["open_time_ms"], keep="last", inplace=True)
    df_klines.sort_values("open_time_ms", inplace=True)

    logger.info(
        "[binance_vision] %s %s: %d filas procesadas solo en memoria (sin archivos intermedios).",
        symbol, tf, len(df_klines),
    )
    return len(df_klines)


def main():
    parser = argparse.ArgumentParser(description="Descarga manual de Klines desde Binance Vision")
    parser.add_argument("--symbols", nargs="+", default=["BNBUSDT", "BTCUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT", "ZECUSDT"])
    parser.add_argument("--timeframes", nargs="+", default=["15m", "12h"])
    parser.add_argument("--years", type=int, default=3)
    parser.add_argument("--pause", type=float, default=0.0, help="Segundos de pausa entre símbolos/timeframes")
    args = parser.parse_args()

    logger = configurar_logger("binance_vision_backfill", PIPELINE_LOG)

    ahora_utc = datetime.now(timezone.utc)
    fecha_inicio = ahora_utc - timedelta(days=365 * args.years)

    for symbol in args.symbols:
        for tf in args.timeframes:
            logger.info(f"=== {symbol} {tf}: {fecha_inicio.date()} -> {ahora_utc.date()} ===")
            descargar_zips_vision(symbol, tf, fecha_inicio, ahora_utc, logger)
            if args.pause:
                import time
                time.sleep(args.pause)


if __name__ == "__main__":
    main()
