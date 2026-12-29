"""Backfill de sentimiento histórico desde Binance Vision.

Los endpoints `/futures/data/*` solo conservan los últimos 30 días. Binance sí
publica archivos diarios de métricas (granularidad 5m) en data.binance.vision.
Este módulo los descarga en memoria, los mapea a las columnas de sentimiento del
dataset consolidado y rellena únicamente el hueco anterior al primer dato
acumulado por la API, reescribiendo el dataset de forma atómica.

Reparto de fuentes (importante):

- Open interest y ratios long/short: se toman de Vision. Son instantáneas
  (`snapshot`) en el timestamp de la fila y coinciden con la API (diferencias
  < 3e-4 por redondeo).
- Taker: NO se toma de Vision. El campo `sum_taker_long_short_vol_ratio` de
  Vision cambió de convención de timestamp varias veces (en 2023-2025 sella al
  cierre, en 2026 usa la apertura y en nov-2026 vuelve a sellar al cierre), así
  que alinearlo es frágil. En su lugar se reconstruye desde las velas ya
  consolidadas del timeframe:
      buy = taker_buy_base_asset_volume
      sell = volume - buy
      ratio = buy / sell
  Esto es exactamente lo que publica `takerlongshortRatio` (validado contra la
  API: error mediano ~5e-5, que es el redondeo de 4 decimales) y además deja el
  ratio consistente con las columnas de flujo del propio dataset.

Uso:
    venv/bin/python motor_de_datos_api/backfill_sentimiento_vision_07.py
    venv/bin/python motor_de_datos_api/backfill_sentimiento_vision_07.py --symbols BTCUSDT --timeframes 12h
    venv/bin/python motor_de_datos_api/backfill_sentimiento_vision_07.py --dry-run
"""

from __future__ import annotations

import argparse
import io
import logging
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

import almacenamiento_csv_04 as storage
import consolidador_datos_03 as consolidator
from configuracion_logs_00 import PIPELINE_LOG, configurar_logger
from configuracion_timeframes_00 import INTERVALO_MS, TIMEFRAMES

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR_POR_DEFECTO = PROJECT_ROOT / "outputs" / "data"
LOCK_FILE = PROJECT_ROOT / "logs" / "pipeline.lock"
SIMBOLOS_POR_DEFECTO = ["BNBUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT", "BTCUSDT", "ZECUSDT"]
TIMEFRAMES_POR_DEFECTO = list(TIMEFRAMES)

URL_METRICAS = (
    "https://data.binance.vision/data/futures/um/daily/metrics/"
    "{symbol}/{symbol}-metrics-{fecha}.zip"
)

# Columnas del CSV de Vision -> columnas del dataset consolidado.
# `sum_taker_long_short_vol_ratio` se ignora a propósito: el taker se
# reconstruye desde las velas del dataset (ver docstring).
RENOMBRES_VISION = {
    "sum_open_interest": "oi_sum_open_interest",
    "sum_open_interest_value": "oi_value_usd",
    "count_long_short_ratio": "global_ls_ratio",
    "count_toptrader_long_short_ratio": "top_accounts_ratio",
    "sum_toptrader_long_short_ratio": "top_positions_ratio",
}
COLUMNAS_BACKFILL = ["timestamp", *RENOMBRES_VISION.values()]

# Columnas del dataset que rellena el backfill histórico de sentimiento.
COLUMNAS_VISION_DATASET = [
    "oi_sum_open_interest",
    "oi_value_usd",
    "global_ls_ratio",
    "top_accounts_ratio",
    "top_positions_ratio",
]
COLUMNAS_TAKER_DATASET = [
    "taker_buy_sell_ratio",
    "taker_sell_vol",
    "taker_buy_vol",
]

LOGGER = logging.getLogger("binance_vision_metrics")


def url_dia(symbol: str, fecha: date) -> str:
    return URL_METRICAS.format(symbol=symbol.upper(), fecha=fecha.isoformat())


def parsear_dia(contenido: bytes) -> pd.DataFrame:
    """Lee el ZIP diario y devuelve el esquema mínimo del backfill."""
    try:
        with zipfile.ZipFile(io.BytesIO(contenido)) as z:
            nombre = next(n for n in z.namelist() if n.endswith(".csv"))
            with z.open(nombre) as archivo:
                df = pd.read_csv(archivo)
    except (zipfile.BadZipFile, StopIteration, pd.errors.EmptyDataError, ValueError):
        return pd.DataFrame(columns=COLUMNAS_BACKFILL)

    if "create_time" not in df.columns:
        return pd.DataFrame(columns=COLUMNAS_BACKFILL)

    tiempos = pd.to_datetime(df["create_time"], utc=True, errors="coerce")
    valido = tiempos.notna()
    df = df.loc[valido].copy()
    if df.empty:
        return pd.DataFrame(columns=COLUMNAS_BACKFILL)

    # Conversión a ms independiente de la resolución de pandas (ns/us/s).
    epoch = pd.Timestamp("1970-01-01", tz="UTC")
    df["timestamp"] = ((tiempos.loc[valido] - epoch) // pd.Timedelta(milliseconds=1)).astype("int64")
    df = df.rename(columns=RENOMBRES_VISION)
    for columna in RENOMBRES_VISION.values():
        if columna not in df.columns:
            df[columna] = pd.NA
        df[columna] = pd.to_numeric(df[columna], errors="coerce")

    df = df[COLUMNAS_BACKFILL]
    df = df.dropna(subset=list(RENOMBRES_VISION.values()), how="all")
    df = df.drop_duplicates(subset=["timestamp"], keep="last")
    return df.sort_values("timestamp").reset_index(drop=True)


def filtrar_tf(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Deja solo los timestamps alineados a la rejilla del timeframe."""
    intervalo = INTERVALO_MS[tf]
    if df is None or df.empty:
        return pd.DataFrame(columns=COLUMNAS_BACKFILL)
    return df.loc[df["timestamp"] % intervalo == 0].reset_index(drop=True)


def _aplicar_backfill_dataset(
    df_dataset: pd.DataFrame,
    vision_tf: pd.DataFrame,
    symbol: str,
    tf: str,
    inicio_ms: int,
    fin_ms: int,
    logger: logging.Logger,
) -> int:
    """Actualiza en memoria las columnas de sentimiento del dataset."""
    if (
        df_dataset is None
        or df_dataset.empty
        or vision_tf is None
        or vision_tf.empty
        or "open_time_ms" not in df_dataset.columns
        or "timestamp" not in vision_tf.columns
    ):
        return 0

    ventana = vision_tf[
        ["timestamp", *[c for c in COLUMNAS_VISION_DATASET if c in vision_tf.columns]]
    ].copy()
    for columna in COLUMNAS_VISION_DATASET:
        if columna not in ventana.columns:
            ventana[columna] = pd.NA
        ventana[columna] = pd.to_numeric(ventana[columna], errors="coerce")
    ventana["timestamp"] = pd.to_numeric(ventana["timestamp"], errors="coerce")
    ventana = ventana.dropna(subset=["timestamp"])
    ventana["timestamp"] = ventana["timestamp"].astype("int64")
    ventana = ventana.drop_duplicates(subset=["timestamp"], keep="last")
    if ventana.empty:
        return 0

    tiempos_ds = pd.to_numeric(df_dataset["open_time_ms"], errors="coerce")
    mask_rango = (tiempos_ds >= int(inicio_ms)) & (tiempos_ds <= int(fin_ms))
    columnas_kline = [
        "open_time_ms",
        "volume",
        "taker_buy_base_asset_volume",
    ]
    klines = df_dataset.loc[mask_rango, [c for c in columnas_kline if c in df_dataset.columns]].copy()
    klines = klines.rename(columns={"open_time_ms": "timestamp"})
    for columna in ["volume", "taker_buy_base_asset_volume"]:
        if columna not in klines.columns:
            klines[columna] = pd.NA
        klines[columna] = pd.to_numeric(klines[columna], errors="coerce")
    klines["timestamp"] = pd.to_numeric(klines["timestamp"], errors="coerce")
    klines = klines.dropna(subset=["timestamp"])
    klines["timestamp"] = klines["timestamp"].astype("int64")

    combinado = ventana.merge(klines, on="timestamp", how="inner")
    if combinado.empty:
        return 0

    comprador = combinado["taker_buy_base_asset_volume"]
    total = combinado["volume"]
    vendedor = total - comprador
    valido = comprador.notna() & vendedor.notna() & (vendedor > 0)
    combinado["taker_buy_vol"] = comprador.where(valido)
    combinado["taker_sell_vol"] = vendedor.where(valido)
    combinado["taker_buy_sell_ratio"] = (comprador / vendedor).where(valido)

    validos_taker = int(valido.sum())
    if validos_taker < len(vision_tf):
        logger.warning(
            "[vision] %s %s %s -> %s: taker reconstruido en %d de %d filas "
            "(velas sin volumen o fuera de la rejilla de Vision).",
            symbol, tf, _fecha_utc(inicio_ms), _fecha_utc(fin_ms),
            validos_taker, len(vision_tf),
        )

    columnas_actualizar = [*COLUMNAS_VISION_DATASET, *COLUMNAS_TAKER_DATASET]
    for columna in columnas_actualizar:
        if columna not in df_dataset.columns:
            df_dataset[columna] = pd.NA

    parche = combinado.set_index("timestamp")[columnas_actualizar]
    tiempos_rango = tiempos_ds.loc[mask_rango]
    en_parche = tiempos_rango.isin(parche.index).to_numpy()
    idx_objetivo = df_dataset.index[mask_rango][en_parche]
    if len(idx_objetivo) == 0:
        return 0

    tiempos_objetivo = (
        pd.to_numeric(df_dataset.loc[idx_objetivo, "open_time_ms"], errors="coerce")
        .astype("int64")
        .to_numpy()
    )
    alineado = parche.reindex(tiempos_objetivo).reset_index(drop=True)
    for columna in columnas_actualizar:
        nuevos = pd.to_numeric(alineado[columna], errors="coerce").reset_index(drop=True)
        actuales = pd.to_numeric(
            df_dataset.loc[idx_objetivo, columna], errors="coerce"
        ).reset_index(drop=True)
        df_dataset.loc[idx_objetivo, columna] = nuevos.where(
            nuevos.notna(), actuales
        ).to_numpy()

    subset = df_dataset.loc[idx_objetivo].copy()
    subset = consolidator.recalcular_derivadas_sentimiento(subset)
    for columna in consolidator.COLUMNAS_DERIVADAS_SENTIMIENTO:
        if columna not in df_dataset.columns:
            df_dataset[columna] = pd.NA
        df_dataset.loc[idx_objetivo, columna] = subset[columna].to_numpy()
    return len(idx_objetivo)


def descargar_dia(
    symbol: str,
    fecha: date,
    logger: logging.Logger,
    reintentos: int = 3,
    timeout: int = 20,
) -> pd.DataFrame:
    espera = 1.0
    for intento in range(1, reintentos + 1):
        try:
            res = requests.get(url_dia(symbol, fecha), timeout=timeout)
            if res.status_code == 200:
                if not zipfile.is_zipfile(io.BytesIO(res.content)):
                    logger.warning(
                        "[vision] %s %s: respuesta no es un ZIP válido (intento %d/%d)",
                        symbol, fecha, intento, reintentos,
                    )
                else:
                    return parsear_dia(res.content)
            elif res.status_code == 404:
                logger.debug("[vision] %s %s: sin archivo (404)", symbol, fecha)
                return pd.DataFrame(columns=COLUMNAS_BACKFILL)
            else:
                logger.warning(
                    "[vision] %s %s: HTTP %s (intento %d/%d)",
                    symbol, fecha, res.status_code, intento, reintentos,
                )
        except requests.RequestException as error:
            logger.warning(
                "[vision] %s %s: %s (intento %d/%d)",
                symbol, fecha, error, intento, reintentos,
            )
        if intento < reintentos:
            time.sleep(espera)
            espera *= 2

    logger.error("[vision] %s %s: no se pudo descargar", symbol, fecha)
    return pd.DataFrame(columns=COLUMNAS_BACKFILL)


def _ms_utc(fecha: date) -> int:
    return int(datetime(fecha.year, fecha.month, fecha.day, tzinfo=timezone.utc).timestamp() * 1000)


def _fecha_utc(ms: int) -> date:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date()


def _dias_entre(desde: date, hasta: date) -> list[date]:
    return [desde + timedelta(days=i) for i in range((hasta - desde).days + 1)]


def _primer_open_time(archivo: Path):
    if not archivo.exists():
        return None
    try:
        fila = pd.read_csv(archivo, usecols=["open_time_ms"], nrows=1)
    except (pd.errors.EmptyDataError, ValueError):
        return None
    if fila.empty:
        return None
    return int(fila["open_time_ms"].iloc[0])


def _primer_sentimiento(archivo: Path):
    """Primer timestamp con algún dato de sentimiento en el dataset."""
    if not archivo.exists():
        return None
    try:
        df = pd.read_csv(
            archivo,
            usecols=lambda columna: (
                columna == "open_time_ms"
                or columna in consolidator.COLUMNAS_SENTIMIENTO_DATASET
            ),
        )
    except (pd.errors.EmptyDataError, ValueError):
        return None
    if df.empty or "open_time_ms" not in df.columns:
        return None
    columnas = [
        columna for columna in consolidator.COLUMNAS_SENTIMIENTO_DATASET
        if columna in df.columns
    ]
    if not columnas:
        return None
    presentes = df[columnas].notna().any(axis=1)
    if not presentes.any():
        return None
    tiempos = pd.to_numeric(
        df.loc[presentes, "open_time_ms"], errors="coerce"
    ).dropna()
    if tiempos.empty:
        return None
    return int(tiempos.min())


def planificar(
    symbol: str,
    timeframes: list[str],
    out_dir: Path,
    desde: date | None,
    hasta: date | None,
) -> dict[str, tuple[int, int]]:
    """Calcula, por timeframe, el hueco de sentimiento anterior al dataset."""
    planes: dict[str, tuple[int, int]] = {}
    for tf in timeframes:
        archivo = out_dir / f"dataset_analisis_{tf}.csv"
        inicio = _primer_open_time(archivo)
        if inicio is None:
            if desde is None:
                continue
            inicio = _ms_utc(desde)

        primer_sentimiento = _primer_sentimiento(archivo)
        if primer_sentimiento is not None:
            fin = primer_sentimiento - INTERVALO_MS[tf]
        elif hasta is not None:
            fin = _ms_utc(hasta + timedelta(days=1)) - 1
        else:
            continue

        if desde is not None:
            inicio = max(inicio, _ms_utc(desde))
        if hasta is not None:
            fin = min(fin, _ms_utc(hasta + timedelta(days=1)) - 1)
        if fin >= inicio:
            planes[tf] = (inicio, fin)
    return planes


def backfill_symbol(
    symbol: str,
    timeframes: list[str],
    data_dir: Path,
    logger: logging.Logger,
    desde: date | None = None,
    hasta: date | None = None,
    workers: int = 6,
    pausa: float = 0.0,
    dry_run: bool = False,
) -> dict[str, int]:
    symbol = symbol.upper()
    out_dir = Path(data_dir) / symbol.lower() / "consolidado"
    out_dir.mkdir(parents=True, exist_ok=True)
    planes = planificar(symbol, timeframes, out_dir, desde, hasta)

    if not planes:
        logger.info("[vision] %s: nada que rellenar; el dataset ya cubre el sentimiento.", symbol)
        return {}

    inicio_ms = min(inicio for inicio, _ in planes.values())
    fin_ms = max(fin for _, fin in planes.values())
    dias = _dias_entre(_fecha_utc(inicio_ms), _fecha_utc(fin_ms))
    detalle = ", ".join(
        f"{tf}: {_fecha_utc(inicio)} -> {_fecha_utc(fin)}" for tf, (inicio, fin) in planes.items()
    )
    logger.info(
        "[vision] %s: %d día(s) a descargar (%s -> %s) | %s",
        symbol, len(dias), dias[0], dias[-1], detalle,
    )
    if dry_run:
        return {tf: (fin - inicio) // INTERVALO_MS[tf] + 1 for tf, (inicio, fin) in planes.items()}

    resultados: dict[date, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futuros = {
            pool.submit(descargar_dia, symbol, dia, logger): dia
            for dia in dias
        }
        for completadas, futuro in enumerate(as_completed(futuros), 1):
            dia = futuros[futuro]
            try:
                frame = futuro.result()
            except Exception as error:  # noqa: BLE001 - un día no debe tumbar el backfill
                logger.error("[vision] %s %s: %s", symbol, dia, error)
                continue
            if not frame.empty:
                resultados[dia] = frame
            if completadas % 100 == 0 or completadas == len(dias):
                logger.debug("[vision] %s: %d/%d días", symbol, completadas, len(dias))
            if pausa:
                time.sleep(pausa)

    if not resultados:
        logger.warning("[vision] %s: no se obtuvo ningún dato.", symbol)
        return {}

    df_vision = pd.concat(resultados.values(), ignore_index=True)
    df_vision = df_vision.drop_duplicates(subset=["timestamp"], keep="last")
    logger.debug("[vision] %s: %d filas 5m únicas.", symbol, len(df_vision))

    resumen: dict[str, int] = {}
    for tf, (inicio, fin) in planes.items():
        columnas_tf = filtrar_tf(df_vision, tf)
        columnas_tf = columnas_tf.loc[
            (columnas_tf["timestamp"] >= inicio) & (columnas_tf["timestamp"] <= fin)
        ]
        if columnas_tf.empty:
            logger.debug("[vision] %s %s: sin filas en el hueco.", symbol, tf)
            continue

        archivo_dataset = out_dir / f"dataset_analisis_{tf}.csv"
        df_dataset = consolidator.cargar_estado_klines(archivo_dataset)
        if df_dataset.empty:
            logger.warning(
                "[vision] %s %s: el dataset no existe o está vacío; se omite.",
                symbol, tf,
            )
            continue

        aplicadas = _aplicar_backfill_dataset(
            df_dataset,
            columnas_tf,
            symbol,
            tf,
            inicio,
            fin,
            logger,
        )
        if aplicadas == 0:
            logger.debug("[vision] %s %s: ninguna fila del dataset coincidió.", symbol, tf)
            resumen[tf] = 0
            continue

        storage.escribir_csv(df_dataset, archivo_dataset)
        resumen[tf] = aplicadas
        logger.info(
            "[vision] %s %s: backfill aplicado en %d fila(s) | dataset actualizado: %d filas",
            symbol, tf, aplicadas, len(df_dataset),
        )
        del df_dataset

    return resumen


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill de sentimiento desde Binance Vision")
    parser.add_argument("--symbols", nargs="+", default=SIMBOLOS_POR_DEFECTO)
    parser.add_argument("--timeframes", nargs="+", default=TIMEFRAMES_POR_DEFECTO)
    parser.add_argument("--desde", type=date.fromisoformat, default=None,
                        help="Fecha mínima a descargar (YYYY-MM-DD). Por defecto, inicio del dataset.")
    parser.add_argument("--hasta", type=date.fromisoformat, default=None,
                        help="Fecha máxima a descargar (YYYY-MM-DD). Por defecto, inicio del sentimiento en el dataset.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR_POR_DEFECTO)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--pausa", type=float, default=0.0)
    parser.add_argument("--dry-run", action="store_true",
                        help="Solo muestra los rangos y el número de filas; no descarga ni escribe.")
    args = parser.parse_args()

    global LOGGER
    LOGGER = configurar_logger("binance_vision_metrics", PIPELINE_LOG)
    try:
        lock_archivo = storage.adquirir_lock_pipeline(LOCK_FILE)
    except RuntimeError as exc:
        LOGGER.error("[vision] %s No se ejecuta el backfill.", exc)
        raise SystemExit(1) from exc
    try:
        _ejecutar_backfill(args)
    finally:
        lock_archivo.close()


def _ejecutar_backfill(args) -> None:
    global LOGGER
    for symbol in args.symbols:
        resumen = backfill_symbol(
            symbol,
            args.timeframes,
            data_dir=args.data_dir,
            logger=LOGGER,
            desde=args.desde,
            hasta=args.hasta,
            workers=args.workers,
            pausa=args.pausa,
            dry_run=args.dry_run,
        )
        if args.dry_run and resumen:
            LOGGER.info(
                "[vision] %s: filas por timeframe -> %s",
                symbol.upper(), ", ".join(f"{tf}={n}" for tf, n in resumen.items()),
            )


if __name__ == "__main__":
    main()
