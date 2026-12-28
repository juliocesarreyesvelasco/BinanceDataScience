"""export_outputs_05.py: Genera snapshots compactos por símbolo y timeframe.

Cada corrida toma siempre las últimas N filas del dataset consolidado y
reescribe el snapshot con nombre de la corrida actual. No se excluyen velas
en formación ni filas con datos pendientes.
"""

from __future__ import annotations

import argparse
import io
import logging
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import core_storage_04 as storage
from log_config_00 import PIPELINE_LOG, configurar_logger

LOGGER = logging.getLogger("binance_orquestador.export_outputs")
ZONA_HORARIA = ZoneInfo("America/Mexico_City")
ZONA_12H = ZoneInfo("UTC")

PREFIJOS_SNAPSHOT = {
    "BTCUSDT": "Bitcoin",
}
SIMBOLOS_EXPORTACION = list(PREFIJOS_SNAPSHOT)
TIMEFRAMES_POR_DEFECTO = ["5m", "12h"]
MINUTOS_POR_TF = {"5m": 5, "15m": 15, "12h": 720}
# 5m: 288 filas (24 horas); 15m: 1152 filas; 12h: 56 filas.
FILAS_POR_TF = {"5m": 288, "15m": 1152, "12h": 56}

COLUMNAS_COMPACTAS = [
    "fecha_local", "open", "high", "low", "close", "volume", "quote_asset_volume",
    "number_of_trades", "taker_buy_quote_asset_volume", "retorno_pct", "rango_hl_pct",
    "oi_value_usd", "global_ls_ratio", "top_accounts_ratio", "top_positions_ratio", "concentracion",
    "taker_buy_sell_ratio", "fundingRate",
]

# Columnas derivadas que se anexan al final del snapshot sin quitar las 18 base.
BB_WINDOW = 20
BB_STD = 2.0
METRICAS_BB = (
    "bb_superior",
    "bb_media",
    "bb_inferior",
    "pct_b",
    "pendiente_media_pct",
    "ancho_banda_pct",
)
VENTANAS_APOYO_5M = {"1h": 12, "2h": 24, "4h": 48}
# Filas previas que se leen para calcular indicadores sin NaN en la ventana exportada.
CALENTAMIENTO_POR_TF = {"5m": 144, "15m": 24, "12h": 24}
FILAS_12H_PARA_5M = FILAS_POR_TF["12h"]


def _leer_cola(archivo: Path, filas: int) -> pd.DataFrame:
    """Lee solo el encabezado y las últimas `filas` líneas del CSV."""
    if not archivo.exists() or archivo.stat().st_size == 0:
        return pd.DataFrame()
    with archivo.open("rb") as f:
        encabezado = f.readline()
        if not encabezado:
            return pd.DataFrame()
        f.seek(0, 2)
        tamano = f.tell()
        ventana = 1 << 20
        while True:
            inicio = max(0, tamano - ventana)
            if inicio == 0:
                f.seek(len(encabezado))
                lineas = f.read().splitlines(keepends=True)
            else:
                f.seek(inicio - 1)
                lineas = f.read().splitlines(keepends=True)[1:]
            if len(lineas) >= filas or inicio == 0:
                break
            ventana *= 2

    texto = (encabezado + b"".join(lineas[-filas:])).decode("utf-8", errors="replace")
    try:
        return pd.read_csv(io.StringIO(texto), low_memory=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _normalizar_fecha_local(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Fija la zona del snapshot: CDMX para 5m/15m y UTC para 12h."""
    if "open_time_ms" not in df.columns:
        return df
    zona = ZONA_12H if tf == "12h" else ZONA_HORARIA
    aperturas = pd.to_datetime(df["open_time_ms"], unit="ms", utc=True)
    df = df.copy()
    df["fecha_local"] = aperturas.dt.tz_convert(zona).dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def _nombre_zona(tf: str) -> str:
    return "UTC" if tf == "12h" else "America/Mexico_City"


def minutos_timeframe(tf: str) -> int:
    if tf not in MINUTOS_POR_TF:
        raise ValueError(f"Timeframe sin equivalencia en minutos: {tf}")
    return MINUTOS_POR_TF[tf]


def nombre_snapshot(tf: str, ahora_ms: int, prefijo: str = "Bitcoin") -> str:
    fecha = datetime.fromtimestamp(ahora_ms / 1000, tz=ZONA_HORARIA)
    return f"{prefijo}_{fecha:%d%m}_{fecha:%H%M}_{minutos_timeframe(tf)}.csv"


def _limpiar_snapshots_anteriores(
    salida_dir: Path, prefijo: str, tf: str, actual: Path
) -> int:
    """Elimina snapshots del mismo símbolo/timeframe excepto `actual`.

    Solo se llama después de escribir y verificar el snapshot nuevo, de modo
    que un fallo de escritura nunca elimina el último archivo válido.
    Devuelve cuántos archivos eliminó.
    """
    if not salida_dir.is_dir():
        return 0
    sufijo = f"_{minutos_timeframe(tf)}.csv"
    eliminados = 0
    for archivo in salida_dir.iterdir():
        if (
            archivo.is_file()
            and archivo != actual
            and archivo.name.startswith(f"{prefijo}_")
            and archivo.name.endswith(sufijo)
        ):
            archivo.unlink(missing_ok=True)
            eliminados += 1
    return eliminados


def _serie_numerica(df: pd.DataFrame, columna: str) -> pd.Series:
    if columna not in df.columns:
        return pd.Series(float("nan"), index=df.index, dtype="float64")
    return pd.to_numeric(df[columna], errors="coerce")


def _metricas_bollinger(close: pd.Series, precio: pd.Series | None = None) -> pd.DataFrame:
    mid = close.rolling(BB_WINDOW, min_periods=BB_WINDOW).mean()
    std = close.rolling(BB_WINDOW, min_periods=BB_WINDOW).std(ddof=0)
    superior = mid + BB_STD * std
    inferior = mid - BB_STD * std
    rango = (superior - inferior).where((superior - inferior) != 0)
    precio_ref = close if precio is None else precio
    mid_prev = mid.shift(1)
    return pd.DataFrame(
        {
            "bb_superior": superior,
            "bb_media": mid,
            "bb_inferior": inferior,
            "pct_b": (precio_ref - inferior).div(rango).mul(100),
            "pendiente_media_pct": mid.diff()
            .div(mid_prev.where(mid_prev != 0))
            .mul(100),
            "ancho_banda_pct": (superior - inferior)
            .div(mid.where(mid != 0))
            .mul(100),
        },
        index=close.index,
    )


def _agregar_bb_timeframe(df: pd.DataFrame, tf: str) -> None:
    close = _serie_numerica(df, "close")
    bb = _metricas_bollinger(close)
    for metrica in METRICAS_BB:
        df[f"{metrica}_{tf}"] = bb[metrica].round(6).to_numpy()


def _proyectar_bb_5m(
    df: pd.DataFrame, bb_cierre: pd.DataFrame, etiqueta: str
) -> None:
    """Alinea bandas de una TF superior sobre 5m usando solo velas cerradas."""
    close = _serie_numerica(df, "close")
    dt = (
        pd.to_datetime(df["fecha_local"], errors="coerce")
        if "fecha_local" in df.columns
        else pd.Series(pd.NaT, index=df.index)
    )
    trabajo = pd.DataFrame(
        {
            "_orden": range(len(df)),
            "_dt": dt.to_numpy(),
            "close": close.to_numpy(dtype="float64"),
        }
    )
    validos = trabajo.dropna(subset=["_dt"]).sort_values("_dt")
    if validos.empty:
        for metrica in METRICAS_BB:
            df[f"{metrica}_{etiqueta}"] = float("nan")
        return

    bb = bb_cierre.rename_axis("_dt_cierre").reset_index()
    fusion = pd.merge_asof(
        validos,
        bb.sort_values("_dt_cierre"),
        left_on="_dt",
        right_on="_dt_cierre",
        direction="backward",
    )
    rango = (fusion["bb_superior"] - fusion["bb_inferior"]).where(
        (fusion["bb_superior"] - fusion["bb_inferior"]) != 0
    )
    fusion["pct_b"] = (fusion["close"] - fusion["bb_inferior"]).div(rango).mul(100)
    fusion = fusion.sort_values("_orden")
    for metrica in METRICAS_BB:
        serie = pd.Series(
            fusion[metrica].round(6).to_numpy(dtype="float64"),
            index=fusion["_orden"].to_numpy(),
        )
        df[f"{metrica}_{etiqueta}"] = serie.reindex(range(len(df))).to_numpy()


def _agregar_bb_30m(df: pd.DataFrame) -> None:
    """Resamplea 5m a 30m y alinea la última vela 30m cerrada a cada fila 5m."""
    close = _serie_numerica(df, "close")
    dt = (
        pd.to_datetime(df["fecha_local"], errors="coerce")
        if "fecha_local" in df.columns
        else pd.Series(pd.NaT, index=df.index)
    )
    trabajo = pd.DataFrame({"_dt": dt.to_numpy(), "close": close.to_numpy(dtype="float64")})
    validos = trabajo.dropna(subset=["_dt"]).sort_values("_dt")
    if validos.empty:
        for metrica in METRICAS_BB:
            df[f"{metrica}_30m"] = float("nan")
        return
    cierre_30m = (
        validos.set_index("_dt")["close"]
        .resample("30min", label="left", closed="left")
        .last()
        .dropna()
    )
    bb30 = _metricas_bollinger(cierre_30m)
    bb30.index = cierre_30m.index + pd.Timedelta(minutes=30)
    _proyectar_bb_5m(df, bb30, "30m")


def _agregar_bb_12h_a_5m(df: pd.DataFrame, df_12h: pd.DataFrame | None) -> None:
    """Calcula BB 12h desde su CSV y las proyecta cerradas sobre el eje 5m."""
    if df_12h is None or df_12h.empty:
        for metrica in METRICAS_BB:
            df[f"{metrica}_12h"] = float("nan")
        return
    if "open_time_ms" in df_12h.columns:
        dt_12h = (
            pd.to_datetime(df_12h["open_time_ms"], unit="ms", utc=True)
            .dt.tz_convert(ZONA_HORARIA)
            .dt.tz_localize(None)
        )
    else:
        dt_12h = pd.to_datetime(df_12h["fecha_local"], errors="coerce")
    close_12h = pd.to_numeric(df_12h["close"], errors="coerce")
    series_12h = pd.DataFrame({"close": close_12h.to_numpy()}, index=pd.DatetimeIndex(dt_12h))
    series_12h = series_12h.sort_index()
    bb12 = _metricas_bollinger(series_12h["close"])
    bb12.index = series_12h.index + pd.Timedelta(hours=12)
    _proyectar_bb_5m(df, bb12, "12h")


def _variacion_pct(serie: pd.Series, periodos: int) -> pd.Series:
    previa = serie.shift(periodos)
    return (serie.div(previa.where(previa != 0)) - 1).mul(100)


def _agregar_metricas_apoyo(df: pd.DataFrame, tf: str) -> None:
    quote = _serie_numerica(df, "quote_asset_volume")
    buy = _serie_numerica(df, "taker_buy_quote_asset_volume")
    delta = 2 * buy - quote
    df[f"delta_taker_usd_{tf}"] = delta.round(2)
    funding = _serie_numerica(df, "fundingRate")
    df[f"funding_rate_pct_{tf}"] = (funding * 100).round(6)

    if tf != "5m":
        return
    v1h = VENTANAS_APOYO_5M["1h"]
    v2h = VENTANAS_APOYO_5M["2h"]
    v4h = VENTANAS_APOYO_5M["4h"]
    df["delta_taker_usd_m_1h_5m"] = (
        delta.rolling(v1h, min_periods=v1h).sum() / 1e6
    ).round(4)
    df["delta_taker_usd_m_2h_5m"] = (
        delta.rolling(v2h, min_periods=v2h).sum() / 1e6
    ).round(4)
    compra_1h = buy.rolling(v1h, min_periods=v1h).sum()
    venta_1h = (quote - buy).rolling(v1h, min_periods=v1h).sum()
    df["taker_buy_sell_ratio_1h_5m"] = (
        compra_1h.div(venta_1h.where(venta_1h != 0)).round(4)
    )
    oi = _serie_numerica(df, "oi_value_usd")
    df["oi_var_pct_1h_5m"] = _variacion_pct(oi, v1h).round(6)
    df["oi_var_pct_4h_5m"] = _variacion_pct(oi, v4h).round(6)


def _agregar_metricas_snapshot(
    df: pd.DataFrame, tf: str, df_12h: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Anexa BB del timeframe, BB 30m/12h proyectadas y métricas de apoyo."""
    df = df.copy()
    _agregar_bb_timeframe(df, tf)
    if tf == "5m":
        _agregar_bb_30m(df)
        _agregar_bb_12h_a_5m(df, df_12h)
    _agregar_metricas_apoyo(df, tf)
    return df


def exportar_archivo(
    archivo_origen: Path,
    archivo_salida: Path,
    tf: str,
    simbolo: str = "BTCUSDT",
    archivo_12h: Path | None = None,
) -> dict | None:
    """Escribe el snapshot con las últimas filas configuradas del dataset."""
    if not archivo_origen.exists():
        LOGGER.warning("No existe el dataset de origen: %s", archivo_origen)
        return None

    limite = FILAS_POR_TF.get(tf)
    if limite is None:
        LOGGER.warning("Timeframe sin límite de filas definido: %s", tf)
        return None
    calentamiento = CALENTAMIENTO_POR_TF.get(tf, BB_WINDOW + 1)

    inicio = time.perf_counter()
    df = _leer_cola(archivo_origen, limite + calentamiento)
    if df.empty:
        LOGGER.warning("Dataset vacío: %s", archivo_origen)
        return None

    if "open_time_ms" in df.columns:
        df = df.sort_values("open_time_ms")
    df = _normalizar_fecha_local(df, tf)
    df = df.reset_index(drop=True)

    columnas = [columna for columna in COLUMNAS_COMPACTAS if columna in df.columns]
    faltantes = [columna for columna in COLUMNAS_COMPACTAS if columna not in df.columns]
    if faltantes:
        LOGGER.warning(
            "Columnas ausentes en %s: %s",
            archivo_origen.name,
            ", ".join(faltantes),
        )
    if not columnas:
        return None
    df = df[columnas]

    df_12h = None
    if tf == "5m":
        ruta_12h = archivo_12h or archivo_origen.with_name("dataset_analisis_12h.csv")
        if ruta_12h.exists():
            df_12h = _leer_cola(ruta_12h, FILAS_12H_PARA_5M)
            if not df_12h.empty:
                if "open_time_ms" in df_12h.columns:
                    df_12h = df_12h.sort_values("open_time_ms")
                df_12h = df_12h.reset_index(drop=True)
        else:
            LOGGER.warning("No existe dataset 12h para proyectar BB: %s", ruta_12h)

    df = _agregar_metricas_snapshot(df, tf, df_12h=df_12h)
    df = df.tail(limite).reset_index(drop=True)
    columnas = list(df.columns)

    bytes_escritos = storage.escribir_csv(df, archivo_salida)
    salida_stat = archivo_salida.stat()
    prefijo = PREFIJOS_SNAPSHOT.get(simbolo, "Bitcoin")
    eliminados = _limpiar_snapshots_anteriores(
        archivo_salida.parent, prefijo, tf, archivo_salida
    )
    duracion_ms = (time.perf_counter() - inicio) * 1000
    LOGGER.debug(
        "Snapshot %s %s: filas=%d limite=%d columnas=%d bytes=%d "
        "eliminados=%d duracion_ms=%.1f zona=%s archivo=%s",
        simbolo,
        tf,
        len(df),
        limite,
        len(columnas),
        salida_stat.st_size,
        eliminados,
        duracion_ms,
        _nombre_zona(tf),
        archivo_salida.name,
    )
    return {
        "symbol": simbolo,
        "timeframe": tf,
        "filas": len(df),
        "filas_agregadas": len(df),
        "filas_resultado": len(df),
        "limite": limite,
        "columnas": len(columnas),
        "bytes_agregados": bytes_escritos,
        "bytes_reescritos": bytes_escritos,
        "bytes_archivo": salida_stat.st_size,
        "archivo_salida": str(archivo_salida),
        "eliminados": eliminados,
        "duracion_ms": round(duracion_ms, 2),
        "zona": _nombre_zona(tf),
    }


def resumir_resultados_exportacion(resultados: list[dict]) -> dict:
    """Consolida las métricas de snapshots para logging y orquestación."""
    return {
        "archivos": len(resultados),
        "filas_agregadas": sum(int(r.get("filas_agregadas", 0)) for r in resultados),
        "bytes_agregados": sum(int(r.get("bytes_agregados", 0)) for r in resultados),
        "bytes_reescritos": sum(int(r.get("bytes_reescritos", 0)) for r in resultados),
    }


def ejecutar_exportacion(
    data_dir: Path = Path("outputs/data"),
    out_dir: Path = Path("outputs"),
    timeframes: list[str] | None = None,
    simbolos: list[str] | None = None,
    ahora_ms: int | None = None,
) -> list[dict]:
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    timeframes = TIMEFRAMES_POR_DEFECTO if timeframes is None else timeframes
    simbolos = SIMBOLOS_EXPORTACION if simbolos is None else simbolos
    ahora_ms = int(time.time() * 1000) if ahora_ms is None else int(ahora_ms)
    inicio_total = time.perf_counter()

    resultados: list[dict] = []
    for simbolo in simbolos:
        prefijo = PREFIJOS_SNAPSHOT.get(simbolo)
        if prefijo is None:
            LOGGER.warning("Símbolo sin prefijo de snapshot configurado; se omite: %s", simbolo)
            continue
        origen_dir = data_dir / simbolo.lower() / "consolidado"
        salida_dir = out_dir / simbolo.lower()

        if not origen_dir.is_dir():
            LOGGER.warning("No hay datos de %s en %s; no se genera snapshot.", simbolo, origen_dir)
            continue

        for tf in timeframes:
            stats = exportar_archivo(
                origen_dir / f"dataset_analisis_{tf}.csv",
                salida_dir / nombre_snapshot(tf, ahora_ms, prefijo),
                tf,
                simbolo=simbolo,
                archivo_12h=(
                    origen_dir / "dataset_analisis_12h.csv" if tf == "5m" else None
                ),
            )
            if stats is not None:
                resultados.append(stats)

    resumen = resumir_resultados_exportacion(resultados)
    LOGGER.debug(
        "Exportación de snapshots: archivos=%d filas=%d bytes_escritos=%d duracion_ms=%.1f.",
        resumen["archivos"],
        resumen["filas_agregadas"],
        resumen["bytes_reescritos"],
        (time.perf_counter() - inicio_total) * 1000,
    )
    return resultados


def main() -> None:
    configurar_logger("binance_orquestador", PIPELINE_LOG)
    parser = argparse.ArgumentParser(description="Genera snapshots compactos por símbolo.")
    parser.add_argument("--data-dir", type=Path, default=Path("outputs/data"))
    parser.add_argument("--out-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--timeframes", nargs="+", default=TIMEFRAMES_POR_DEFECTO)
    parser.add_argument("--symbols", nargs="+", default=SIMBOLOS_EXPORTACION)
    args = parser.parse_args()
    ejecutar_exportacion(
        data_dir=args.data_dir,
        out_dir=args.out_dir,
        timeframes=args.timeframes,
        simbolos=args.symbols,
    )


if __name__ == "__main__":
    main()