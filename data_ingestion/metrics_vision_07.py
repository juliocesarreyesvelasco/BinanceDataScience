"""Backfill de sentimiento histórico desde Binance Vision.

Los endpoints `/futures/data/*` solo conservan los últimos 30 días. Binance sí
publica archivos diarios de métricas (granularidad 5m) en data.binance.vision.
Este módulo los descarga, los mapea al esquema de `sentimiento_<tf>_master.csv`
y rellena únicamente el hueco anterior al primer dato acumulado por la API.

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
    venv/bin/python data_ingestion/metrics_vision_07.py
    venv/bin/python data_ingestion/metrics_vision_07.py --symbols BTCUSDT --timeframes 12h
    venv/bin/python data_ingestion/metrics_vision_07.py --dry-run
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

import data_consolidator_03 as consolidator
from log_config_00 import PIPELINE_LOG, configurar_logger

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR_POR_DEFECTO = PROJECT_ROOT / "outputs" / "data"
SIMBOLOS_POR_DEFECTO = ["BNBUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT", "BTCUSDT", "ZECUSDT"]
TIMEFRAMES_POR_DEFECTO = ["5m", "15m", "12h"]

URL_METRICAS = (
    "https://data.binance.vision/data/futures/um/daily/metrics/"
    "{symbol}/{symbol}-metrics-{fecha}.zip"
)

# Columnas del CSV de Vision -> columnas del maestro de sentimiento.
# `sum_taker_long_short_vol_ratio` se parsea pero NO se usa para el maestro:
# su alineación temporal no es estable entre periodos (ver docstring).
RENOMBRES_VISION = {
    "sum_open_interest": "oi_sum_open_interest",
    "sum_open_interest_value": "oi_value_usd",
    "count_long_short_ratio": "global_ls_ratio",
    "count_toptrader_long_short_ratio": "top_accounts_ratio",
    "sum_toptrader_long_short_ratio": "top_positions_ratio",
    "sum_taker_long_short_vol_ratio": "taker_buy_sell_ratio",
}
COLUMNAS_VISION = ["create_time", *RENOMBRES_VISION]
COLUMNAS_BACKFILL = ["timestamp", *RENOMBRES_VISION.values()]

# Columnas de la vela necesarias para reconstruir el taker.
COLUMNAS_KLINES_TAKER = ["open_time_ms", "volume", "taker_buy_base_asset_volume"]

# El backfill de 5m produce ~300k filas por símbolo. Se procesa por lotes para
# acotar el pico de memoria (los diccionarios de métricas son costosos).
DIAS_POR_LOTE_BACKFILL = 180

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
    intervalo = consolidator.INTERVALO_MS[tf]
    if df is None or df.empty:
        return pd.DataFrame(columns=COLUMNAS_BACKFILL)
    return df.loc[df["timestamp"] % intervalo == 0].reset_index(drop=True)


def a_metricas_vision(df: pd.DataFrame) -> dict:
    """Convierte las filas de Vision al esquema que consume el consolidador.

    Solo open interest y los tres ratios: el taker se calcula aparte desde las
    velas con `taker_desde_klines`.
    """
    if df is None or df.empty:
        return {metrica: [] for metrica in consolidator.RENOMBRES_SENTIMIENTO}

    def _registros(columna: str, campo: str) -> list[dict]:
        sub = df[["timestamp", columna]].dropna(subset=[columna])
        return sub.rename(columns={columna: campo}).to_dict("records")

    oi = df[["timestamp", "oi_sum_open_interest", "oi_value_usd"]].dropna(
        subset=["oi_sum_open_interest"]
    )
    return {
        "open_interest": oi.rename(
            columns={
                "oi_sum_open_interest": "sumOpenInterest",
                "oi_value_usd": "sumOpenInterestValue",
            }
        ).to_dict("records"),
        "global_ls": _registros("global_ls_ratio", "longShortRatio"),
        "top_ls_accounts": _registros("top_accounts_ratio", "longShortRatio"),
        "top_ls_positions": _registros("top_positions_ratio", "longShortRatio"),
        "taker_vol": [],
    }


def taker_desde_klines(archivo: Path, inicio_ms: int, fin_ms: int) -> list[dict]:
    """Reconstruye el taker de la API a partir de las velas consolidadas.

    `buy` y `sell` son volumen base, igual que `buyVol`/`sellVol` de
    `takerlongshortRatio`. La suma directa de las velas de un bucket reproduce
    el agregado de la API para 15m y 12h.
    """
    archivo = Path(archivo)
    if not archivo.exists():
        return []
    try:
        df = pd.read_csv(archivo, usecols=COLUMNAS_KLINES_TAKER)
    except (pd.errors.EmptyDataError, ValueError):
        return []
    if df.empty:
        return []

    df = df.rename(columns={"open_time_ms": "timestamp"})
    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
    df = df.dropna(subset=["timestamp"])
    df["timestamp"] = df["timestamp"].astype("int64")
    df = df.loc[(df["timestamp"] >= int(inicio_ms)) & (df["timestamp"] <= int(fin_ms))]
    if df.empty:
        return []

    comprador = pd.to_numeric(df["taker_buy_base_asset_volume"], errors="coerce")
    total = pd.to_numeric(df["volume"], errors="coerce")
    vendedor = total - comprador
    valido = comprador.notna() & vendedor.notna() & (vendedor > 0)
    salida = pd.DataFrame({
        "timestamp": df.loc[valido, "timestamp"],
        "buyVol": comprador.loc[valido],
        "sellVol": vendedor.loc[valido],
    })
    salida["buySellRatio"] = salida["buyVol"] / salida["sellVol"]
    return salida.to_dict("records")


def descargar_dia(
    symbol: str,
    fecha: date,
    cache_dir: Path,
    logger: logging.Logger,
    reintentos: int = 3,
    timeout: int = 20,
) -> pd.DataFrame:
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    archivo = cache_dir / f"{symbol.upper()}-metrics-{fecha.isoformat()}.zip"

    if archivo.exists():
        if zipfile.is_zipfile(archivo):
            return parsear_dia(archivo.read_bytes())
        logger.warning("[vision] %s %s: caché corrupta, se re-descarga", symbol, fecha)
        archivo.unlink(missing_ok=True)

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
                    # Escritura atómica: evita dejar un ZIP truncado en caché.
                    temporal = archivo.with_name(f".{archivo.name}.tmp")
                    temporal.write_bytes(res.content)
                    temporal.replace(archivo)
                    return parsear_dia(res.content)
            elif res.status_code == 404:
                logger.info("[vision] %s %s: sin archivo (404)", symbol, fecha)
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


def _lotes(inicio_ms: int, fin_ms: int, dias: int = DIAS_POR_LOTE_BACKFILL):
    """Parte [inicio, fin] en tramos contiguos de `dias` (el último, recortado)."""
    paso = dias * 86_400_000
    cursor = int(inicio_ms)
    while cursor <= int(fin_ms):
        fin = min(cursor + paso - 1, int(fin_ms))
        yield cursor, fin
        cursor = fin + 1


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


def planificar(
    symbol: str,
    timeframes: list[str],
    out_dir: Path,
    desde: date | None,
    hasta: date | None,
) -> dict[str, tuple[int, int]]:
    """Calcula, por timeframe, el hueco [inicio, fin] que falta en el maestro."""
    planes: dict[str, tuple[int, int]] = {}
    for tf in timeframes:
        master = consolidator.cargar_master_sentimiento(out_dir, tf)
        inicio = _primer_open_time(out_dir / f"dataset_analisis_{tf}.csv")
        if inicio is None:
            if desde is None:
                continue
            inicio = _ms_utc(desde)

        if not master.empty:
            fin = int(master["timestamp"].min()) - consolidator.INTERVALO_MS[tf]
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
    cache_dir: Path,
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
    cache_dir = Path(cache_dir)
    planes = planificar(symbol, timeframes, out_dir, desde, hasta)

    if not planes:
        logger.info("[vision] %s: nada que rellenar; el maestro ya cubre el dataset.", symbol)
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
        return {tf: (fin - inicio) // consolidator.INTERVALO_MS[tf] + 1 for tf, (inicio, fin) in planes.items()}

    resultados: dict[date, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futuros = {
            pool.submit(descargar_dia, symbol, dia, cache_dir, logger): dia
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
                logger.info("[vision] %s: %d/%d días", symbol, completadas, len(dias))
            if pausa:
                time.sleep(pausa)

    if not resultados:
        logger.warning("[vision] %s: no se obtuvo ningún dato.", symbol)
        return {}

    df_vision = pd.concat(resultados.values(), ignore_index=True)
    df_vision = df_vision.drop_duplicates(subset=["timestamp"], keep="last")
    logger.info("[vision] %s: %d filas 5m únicas.", symbol, len(df_vision))

    fecha_procesamiento = datetime.now(consolidator.ZONA_HORARIA).isoformat(timespec="seconds")
    resumen: dict[str, int] = {}
    for tf, (inicio, fin) in planes.items():
        columnas_tf = filtrar_tf(df_vision, tf)
        columnas_tf = columnas_tf.loc[
            (columnas_tf["timestamp"] >= inicio) & (columnas_tf["timestamp"] <= fin)
        ]
        if columnas_tf.empty:
            logger.info("[vision] %s %s: sin filas en el hueco.", symbol, tf)
            continue

        archivo_klines = out_dir / f"dataset_analisis_{tf}.csv"
        df_old = consolidator.cargar_master_sentimiento(out_dir, tf)
        total = 0
        for lote_inicio, lote_fin in _lotes(inicio, fin):
            sub = columnas_tf.loc[
                (columnas_tf["timestamp"] >= lote_inicio)
                & (columnas_tf["timestamp"] <= lote_fin)
            ]
            if sub.empty:
                continue

            metricas = a_metricas_vision(sub)
            taker = taker_desde_klines(archivo_klines, lote_inicio, lote_fin)
            # Vision puede tener huecos (p. ej. 2024-02-16). El taker no debe
            # crear filas nuevas: solo rellena timestamps que Vision sí publicó.
            timestamps_vision = set(int(x) for x in sub["timestamp"])
            metricas["taker_vol"] = [
                fila for fila in taker if int(fila["timestamp"]) in timestamps_vision
            ]
            if len(metricas["taker_vol"]) < len(sub):
                logger.warning(
                    "[vision] %s %s %s: taker reconstruido en %d de %d filas "
                    "(velas sin volumen o fuera de la rejilla de Vision).",
                    symbol, tf, _fecha_utc(lote_inicio),
                    len(metricas["taker_vol"]), len(sub),
                )
            df_old, stats = consolidator.actualizar_master_sentimiento(
                symbol, tf, metricas, out_dir, logger, fecha_procesamiento,
                df_old=df_old, origen="binance_vision",
            )
            if stats.get("written"):
                # Se crea en cuanto cambia el maestro (no al final del bucle):
                # si el proceso muere después, la próxima corrida del ETL aún
                # reconstruye el dataset y propaga estos datos históricos.
                marcador = out_dir / f".reconstruir_dataset_{tf}"
                if not marcador.exists():
                    marcador.touch()
                    logger.info(
                        "[vision] %s %s: marcador %s creado; la próxima corrida del ETL "
                        "reconstruirá el dataset completo.",
                        symbol, tf, marcador.name,
                    )
            total += len(sub)
            logger.info(
                "[vision] %s %s %s -> %s: +%d filas (incorporadas=%d actualizadas=%d) | total maestro: %d",
                symbol, tf, _fecha_utc(lote_inicio), _fecha_utc(lote_fin),
                len(sub), stats.get("nuevos_reales", 0), stats.get("actualizados", 0),
                len(df_old),
            )

        resumen[tf] = total
        logger.info(
            "[vision] %s %s: backfill completo (%d filas) | maestro final: %d filas",
            symbol, tf, total, len(df_old),
        )

    return resumen


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill de sentimiento desde Binance Vision")
    parser.add_argument("--symbols", nargs="+", default=SIMBOLOS_POR_DEFECTO)
    parser.add_argument("--timeframes", nargs="+", default=TIMEFRAMES_POR_DEFECTO)
    parser.add_argument("--desde", type=date.fromisoformat, default=None,
                        help="Fecha mínima a descargar (YYYY-MM-DD). Por defecto, inicio del dataset.")
    parser.add_argument("--hasta", type=date.fromisoformat, default=None,
                        help="Fecha máxima a descargar (YYYY-MM-DD). Por defecto, inicio del maestro.")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR_POR_DEFECTO)
    parser.add_argument("--cache-dir", type=Path, default=None,
                        help="Caché de ZIPs. Por defecto: outputs/data/<símbolo>/raw/binance_vision/metrics")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--pausa", type=float, default=0.0)
    parser.add_argument("--dry-run", action="store_true",
                        help="Solo muestra los rangos y el número de filas; no descarga ni escribe.")
    args = parser.parse_args()

    global LOGGER
    LOGGER = configurar_logger("binance_vision_metrics", PIPELINE_LOG)
    for symbol in args.symbols:
        cache = args.cache_dir or (Path(args.data_dir) / symbol.lower() / "raw" / "binance_vision" / "metrics")
        resumen = backfill_symbol(
            symbol,
            args.timeframes,
            data_dir=args.data_dir,
            cache_dir=cache,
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
