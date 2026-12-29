"""Descarga manual de Klines históricas desde Binance Vision."""
import argparse
import io
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests
from dateutil.relativedelta import relativedelta

import almacenamiento_csv_04 as storage
from configuracion_logs_00 import PIPELINE_LOG, configurar_logger
from configuracion_timeframes_00 import ANOS_HISTORIA, TIMEFRAMES

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCK_FILE = PROJECT_ROOT / "logs" / "pipeline.lock"

COLUMNAS_KLINES = [
    "open_time_ms", "open", "high", "low", "close", "volume",
    "close_time_ms", "quote_asset_volume", "number_of_trades",
    "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume", "ignore"
]

TIMEOUT_S = 20
MAX_REINTENTOS = 1  # un solo reintento adicional
PAUSA_ENTRE_SOLICITUDES_S = 2.0
PAUSA_MAX_REINTENTO_S = 60.0


def _solicitar_zip(url: str, mes_str: str, logger):
    """Descarga un ZIP mensual con rate limit conservador y 1 reintento máximo."""
    for intento in range(MAX_REINTENTOS + 1):
        res = None
        try:
            res = requests.get(url, timeout=TIMEOUT_S)
        except requests.RequestException as exc:
            logger.warning(
                "[binance_vision] Error descargando %s (intento %d/%d): %s",
                mes_str,
                intento + 1,
                MAX_REINTENTOS + 1,
                exc,
            )
        if res is not None:
            if res.status_code == 200:
                time.sleep(PAUSA_ENTRE_SOLICITUDES_S)
                return res
            if res.status_code == 404:
                logger.warning(
                    "[binance_vision] No disponible %s (HTTP 404).", mes_str
                )
                time.sleep(PAUSA_ENTRE_SOLICITUDES_S)
                return None
            transitorio = res.status_code in (408, 418, 429) or (
                500 <= res.status_code <= 599
            )
            if not transitorio:
                logger.warning(
                    "[binance_vision] %s: HTTP %s no reintentable.",
                    mes_str,
                    res.status_code,
                )
                time.sleep(PAUSA_ENTRE_SOLICITUDES_S)
                return None
            logger.warning(
                "[binance_vision] %s: HTTP %s (intento %d/%d).",
                mes_str,
                res.status_code,
                intento + 1,
                MAX_REINTENTOS + 1,
            )
        if intento < MAX_REINTENTOS:
            pausa = PAUSA_ENTRE_SOLICITUDES_S
            if res is not None:
                try:
                    retry_after = float(res.headers.get("Retry-After", pausa))
                    pausa = max(pausa, min(PAUSA_MAX_REINTENTO_S, retry_after))
                except (TypeError, ValueError):
                    pass
            time.sleep(pausa)
        else:
            time.sleep(PAUSA_ENTRE_SOLICITUDES_S)
    return None


def descargar_zips_vision(symbol: str, tf: str, start_date: datetime, end_date: datetime, logger):
    current_date = start_date
    dataframes = []

    while current_date < end_date:
        mes_str = current_date.strftime("%Y-%m")
        url = f"https://data.binance.vision/data/futures/um/monthly/klines/{symbol}/{tf}/{symbol}-{tf}-{mes_str}.zip"

        res = _solicitar_zip(url, f"{symbol} {tf} {mes_str}", logger)
        if res is not None:
            logger.debug(f"[binance_vision] {symbol} {tf}: Descargando {mes_str}...")
            try:
                with zipfile.ZipFile(io.BytesIO(res.content)) as z:
                    for filename in z.namelist():
                        with z.open(filename) as f:
                            # OPTIMIZACIÓN: Motor pyarrow para carga masiva y veloz
                            try:
                                df = pd.read_csv(f, header=None, engine="pyarrow")
                            except ImportError:
                                df = pd.read_csv(f, header=None)
                            dataframes.append(df)
            except (zipfile.BadZipFile, OSError) as exc:
                logger.error(
                    "[binance_vision] ZIP inválido para %s %s %s: %s",
                    symbol,
                    tf,
                    mes_str,
                    exc,
                )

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
    parser.add_argument("--timeframes", nargs="+", default=list(TIMEFRAMES))
    parser.add_argument("--years", type=int, default=ANOS_HISTORIA)
    parser.add_argument("--pause", type=float, default=0.0, help="Segundos extra de pausa entre símbolos/timeframes")
    args = parser.parse_args()

    logger = configurar_logger("binance_vision_backfill", PIPELINE_LOG)
    try:
        lock_archivo = storage.adquirir_lock_pipeline(LOCK_FILE)
    except RuntimeError as exc:
        logger.error("[binance_vision] %s No se ejecuta la descarga.", exc)
        raise SystemExit(1) from exc

    try:
        ahora_utc = datetime.now(timezone.utc)
        fecha_inicio = ahora_utc - timedelta(days=365 * args.years)

        for symbol in args.symbols:
            for tf in args.timeframes:
                logger.info(f"=== {symbol} {tf}: {fecha_inicio.date()} -> {ahora_utc.date()} ===")
                descargar_zips_vision(symbol, tf, fecha_inicio, ahora_utc, logger)
                if args.pause:
                    time.sleep(args.pause)
    finally:
        lock_archivo.close()


if __name__ == "__main__":
    main()
