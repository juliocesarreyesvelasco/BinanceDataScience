import io
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

import almacenamiento_csv_04 as storage
from configuracion_timeframes_00 import INTERVALO_MS

ZONA_HORARIA = ZoneInfo("America/Mexico_City")

COLUMNAS_KLINES = [
    "open_time_ms", "open", "high", "low", "close", "volume",
    "close_time_ms", "quote_asset_volume", "number_of_trades",
    "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume",
]
COLUMNAS_KLINES_ESTADO = COLUMNAS_KLINES + ["fecha_procesamiento"]

RENOMBRES_SENTIMIENTO = {
    "open_interest": {"sumOpenInterest": "oi_sum_open_interest", "sumOpenInterestValue": "oi_value_usd", "CMCCirculatingSupply": "oi_cmc_circulating_supply"},
    "global_ls": {"longAccount": "global_ls_long_account", "shortAccount": "global_ls_short_account", "longShortRatio": "global_ls_ratio"},
    "top_ls_accounts": {"longAccount": "top_accounts_long_account", "shortAccount": "top_accounts_short_account", "longShortRatio": "top_accounts_ratio"},
    "top_ls_positions": {"longAccount": "top_positions_long_account", "shortAccount": "top_positions_short_account", "longShortRatio": "top_positions_ratio"},
    "taker_vol": {"buySellRatio": "taker_buy_sell_ratio", "sellVol": "taker_sell_vol", "buyVol": "taker_buy_vol"},
}

COLUMNAS_SENTIMIENTO_DATASET = [
    "oi_sum_open_interest", "oi_value_usd", "oi_cmc_circulating_supply",
    "global_ls_long_account", "global_ls_ratio", "global_ls_short_account",
    "top_accounts_long_account", "top_accounts_ratio", "top_accounts_short_account",
    "top_positions_long_account", "top_positions_ratio", "top_positions_short_account",
    "taker_buy_sell_ratio", "taker_sell_vol", "taker_buy_vol",
]

# Columnas sin las cuales la fila de sentimiento se considera incompleta.
# Se usan para detectar huecos de columna (fila presente, dato vacío).
COLUMNAS_SENTIMIENTO_OBLIGATORIAS = [
    "oi_sum_open_interest", "oi_value_usd",
    "global_ls_ratio", "top_accounts_ratio", "top_positions_ratio",
    "taker_buy_sell_ratio", "taker_sell_vol", "taker_buy_vol",
]

# Derivadas de los ratios: log-odds (simétrico) y concentración de posicionamiento.
COLUMNAS_DERIVADAS_SENTIMIENTO = [
    "global_ls_log", "top_accounts_log", "top_positions_log", "concentracion",
]

COLUMNAS_SENTIMIENTO_ESTADO = [
    "symbol", "fecha_utc", "fecha_local", "oi_sum_open_interest", "oi_value_usd", "oi_cmc_circulating_supply",
    "timestamp", "global_ls_long_account", "global_ls_ratio", "global_ls_short_account",
    "top_accounts_long_account", "top_accounts_ratio", "top_accounts_short_account",
    "top_positions_long_account", "top_positions_ratio", "top_positions_short_account",
    "taker_buy_sell_ratio", "taker_sell_vol", "taker_buy_vol", "origen_datos", "fecha_procesamiento",
]

COLUMNAS_FUNDING = [
    "symbol", "fecha_utc", "fecha_local", "fundingTime", "fundingRate",
    "markPrice", "rateType", "origen_datos", "fecha_procesamiento",
]

COLUMNAS_DATASET = [
    "symbol", "fecha_utc", "fecha_local", "open_time_ms", "open", "high", "low", "close", "volume",
    "close_time_ms", "quote_asset_volume", "number_of_trades", "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume",
    "origen_datos", "fecha_procesamiento", "retorno_pct", "rango_hl_pct", "taker_sell_quote_asset_volume",
    "delta_vol_total_usd", "delta_vol_comprador_usd", "delta_vol_vendedor_usd",
    *COLUMNAS_SENTIMIENTO_DATASET, *COLUMNAS_DERIVADAS_SENTIMIENTO, "fundingRate",
]

def _fecha_local_desde_ms(serie_ms: pd.Series) -> pd.Series:
    return pd.to_datetime(serie_ms, unit="ms", utc=True).dt.tz_convert(ZONA_HORARIA)

def _leer_csv(archivo: Path) -> pd.DataFrame:
    try:
        # OPTIMIZACIÓN: Usa pyarrow si está disponible para lectura hiper-rápida y menos RAM
        try:
            return pd.read_csv(archivo, engine="pyarrow")
        except ImportError:
            return pd.read_csv(archivo, low_memory=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()

def _coerce_klines(df: pd.DataFrame) -> pd.DataFrame:
    df["open_time_ms"] = pd.to_numeric(df["open_time_ms"], errors="coerce")
    df = df.dropna(subset=["open_time_ms"])
    df["open_time_ms"] = df["open_time_ms"].astype("int64")
    
    # OPTIMIZACIÓN: Coerción vectorizada
    float_cols = [c for c in ["open", "high", "low", "close", "volume", "quote_asset_volume", "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume"] if c in df.columns]
    if float_cols:
        for c in float_cols:
            df[c] = pd.to_numeric(df[c], errors="coerce")
            
    int_cols = [c for c in ["close_time_ms", "number_of_trades"] if c in df.columns]
    if int_cols:
        for c in int_cols:
            df[c] = pd.to_numeric(df[c], errors="coerce")
            if df[c].notna().all():
                df[c] = df[c].astype("int64")
    return df

def normalizar_klines(datos: list) -> pd.DataFrame:
    if not datos:
        return pd.DataFrame(columns=COLUMNAS_KLINES)
    df = pd.DataFrame(datos)
    if "open_time_ms" not in df.columns:
        return pd.DataFrame(columns=COLUMNAS_KLINES)
    df = _coerce_klines(df)
    df = df.drop_duplicates(subset=["open_time_ms"], keep="last")
    df = df.sort_values("open_time_ms").reset_index(drop=True)
    return df.reindex(columns=COLUMNAS_KLINES)

def _normalizar_dataset_leido(df: pd.DataFrame, columnas_vacias) -> pd.DataFrame:
    if df is None or df.empty or "open_time_ms" not in df.columns:
        return pd.DataFrame(columns=columnas_vacias)
    df = _coerce_klines(df)
    df = df.drop_duplicates(subset=["open_time_ms"], keep="last")
    df = df.sort_values("open_time_ms").reset_index(drop=True)
    # PyArrow interpreta `fecha_local` con offset como UTC; se restaura la
    # zona local para que al reescribir no se pierda el offset original.
    if "fecha_local" in df.columns:
        df["fecha_local"] = (
            pd.to_datetime(df["fecha_local"], utc=True, errors="coerce")
            .dt.tz_convert(ZONA_HORARIA)
        )
    return df


def cargar_estado_klines(archivo: Path) -> pd.DataFrame:
    if not archivo.exists():
        return pd.DataFrame(columns=COLUMNAS_KLINES_ESTADO)
    try:
        df = _leer_csv(archivo)
    except (ValueError, OSError):
        return pd.DataFrame(columns=COLUMNAS_KLINES_ESTADO)
    return _normalizar_dataset_leido(df, COLUMNAS_KLINES_ESTADO)


def _leer_texto_dataset(texto: str | None) -> pd.DataFrame:
    if not texto:
        return pd.DataFrame()
    try:
        return pd.read_csv(io.StringIO(texto), low_memory=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    except (ValueError, TypeError):
        return pd.DataFrame()


def cargar_cola_dataset(archivo: Path, desde_ms: int) -> pd.DataFrame:
    """Carga solo las filas del dataset con `open_time_ms` >= desde_ms."""
    if not archivo.exists():
        return pd.DataFrame(columns=COLUMNAS_DATASET)
    texto = storage.leer_texto_cola_csv(archivo, desde_ms)
    df = _leer_texto_dataset(texto)
    return _normalizar_dataset_leido(df, COLUMNAS_DATASET)


def cargar_ultima_fila_dataset(archivo: Path) -> pd.DataFrame:
    """Carga solo la última fila del dataset (sin leer la historia completa)."""
    if not archivo.exists():
        return pd.DataFrame(columns=COLUMNAS_DATASET)
    texto = storage.leer_texto_ultima_fila_csv(archivo)
    df = _leer_texto_dataset(texto)
    return _normalizar_dataset_leido(df, COLUMNAS_DATASET)


def dataset_tiene_datos(archivo: Path) -> bool:
    """True si el dataset existe y tiene al menos una fila de datos."""
    archivo = Path(archivo)
    try:
        if not archivo.exists() or archivo.stat().st_size == 0:
            return False
    except OSError:
        return False
    return storage.leer_texto_ultima_fila_csv(archivo) is not None

def detectar_huecos(df: pd.DataFrame, tf: str) -> list[tuple[int, int]]:
    intervalo = INTERVALO_MS.get(tf)
    if intervalo is None or df is None or len(df) < 2:
        return []
    tiempos = df["open_time_ms"].astype("int64").sort_values().reset_index(drop=True)
    diferencias = tiempos.diff()
    huecos = []
    for indice in diferencias[diferencias > intervalo].index:
        anterior = int(tiempos.iloc[indice - 1])
        actual = int(tiempos.iloc[indice])
        inicio = anterior + intervalo
        if inicio < actual:
            huecos.append((inicio, actual))
    return huecos

def detectar_huecos_timestamps(df: pd.DataFrame, tf: str, desde_ms=None, hasta_ms=None) -> list[tuple[int, int]]:
    intervalo = INTERVALO_MS.get(tf)
    if intervalo is None or df is None or len(df) == 0 or "timestamp" not in df.columns:
        return []
    tiempos = df["timestamp"].astype("int64").sort_values().reset_index(drop=True)
    huecos = []
    if len(tiempos) >= 2:
        diferencias = tiempos.diff()
        for indice in diferencias[diferencias > intervalo].index:
            anterior = int(tiempos.iloc[indice - 1])
            actual = int(tiempos.iloc[indice])
            inicio = anterior + intervalo
            if inicio >= actual: continue
            inicio_recortado = max(inicio, int(desde_ms)) if desde_ms is not None else inicio
            fin_recortado = min(actual, int(hasta_ms)) if hasta_ms is not None else actual
            if inicio_recortado < fin_recortado:
                huecos.append((inicio_recortado, fin_recortado))
    if desde_ms is not None:
        primero = int(tiempos.iloc[0])
        if primero > int(desde_ms) + intervalo:
            fin = min(primero, int(hasta_ms)) if hasta_ms is not None else primero
            if int(desde_ms) < fin:
                huecos.append((int(desde_ms), fin))
    return huecos

def detectar_huecos_sentimiento(df: pd.DataFrame, tf: str, desde_ms=None, hasta_ms=None) -> list[tuple[int, int]]:
    """Detecta filas presentes con columnas de sentimiento vacías.

    A diferencia de `detectar_huecos_timestamps`, que solo ve filas faltantes,
    este detector encuentra huecos parciales: el timestamp existe pero una o
    más columnas quedaron en NaN (p. ej. taker tras un HTTP 400 silencioso).

    `hasta_ms` es exclusivo: la última vela puede estar legítimamente incompleta
    por el rezago del endpoint de taker y se repara en la corrida siguiente.
    """
    intervalo = INTERVALO_MS.get(tf)
    if intervalo is None or df is None or df.empty or "timestamp" not in df.columns:
        return []
    columnas = [c for c in COLUMNAS_SENTIMIENTO_OBLIGATORIAS if c in df.columns]
    if not columnas:
        return []

    datos = df[["timestamp"] + columnas].copy()
    datos["timestamp"] = pd.to_numeric(datos["timestamp"], errors="coerce")
    datos = datos.dropna(subset=["timestamp"])
    if datos.empty:
        return []
    datos["timestamp"] = datos["timestamp"].astype("int64")
    if desde_ms is not None:
        datos = datos[datos["timestamp"] >= int(desde_ms)]
    if hasta_ms is not None:
        datos = datos[datos["timestamp"] < int(hasta_ms)]
    if datos.empty:
        return []

    incompletos = sorted(
        int(ts) for ts in datos.loc[datos[columnas].isna().any(axis=1), "timestamp"].unique()
    )
    rangos: list[list[int]] = []
    for ts in incompletos:
        inicio, fin = ts, ts + intervalo
        if rangos and inicio <= rangos[-1][1]:
            rangos[-1][1] = max(rangos[-1][1], fin)
        else:
            rangos.append([inicio, fin])
    return [(inicio, fin) for inicio, fin in rangos]


def combinar_klines(df_old: pd.DataFrame, df_nuevos: pd.DataFrame) -> pd.DataFrame:
    """Fusiona klines por `open_time_ms`: la fila nueva manda sobre la vieja.

    Antes solo se aceptaban velas con `open_time_ms > max_ts`, lo que descartaba
    en silencio el histórico de backfill y la reparación de huecos que el
    orquestador sí descarga. Ahora es un upsert: antepone histórico, rellena
    huecos y refresca velas ya escritas (`keep="last"`).
    """
    if df_old is None:
        df_old = pd.DataFrame(columns=COLUMNAS_KLINES_ESTADO)
    if df_nuevos is None:
        df_nuevos = pd.DataFrame(columns=COLUMNAS_KLINES)
    if df_old.empty and df_nuevos.empty:
        return pd.DataFrame(columns=COLUMNAS_KLINES_ESTADO)
    if df_nuevos.empty:
        return df_old.reindex(columns=COLUMNAS_KLINES_ESTADO).reset_index(drop=True)
    if df_old.empty:
        return df_nuevos.reindex(columns=COLUMNAS_KLINES_ESTADO).reset_index(drop=True)

    df = pd.concat(
        [df_old.reindex(columns=COLUMNAS_KLINES_ESTADO),
         df_nuevos.reindex(columns=COLUMNAS_KLINES_ESTADO)],
        ignore_index=True,
        sort=False,
    )
    df = df.drop_duplicates(subset=["open_time_ms"], keep="last")
    df = df.sort_values("open_time_ms", kind="stable").reset_index(drop=True)
    return df

def _truncar_a_segundo(serie_ms: pd.Series) -> pd.Series:
    """Binance entrega algunos pagos con +1/+2 ms (08:00:00.002).

    Sin truncar, ese pago deja de coincidir con la vela que abre a las 08:00:00.000
    y `merge_asof` lo aplica una vela más tarde.
    """
    return (pd.to_numeric(serie_ms, errors="coerce").astype("int64") // 1000) * 1000


def normalizar_funding(symbol: str, datos: list, fecha_procesamiento: str) -> pd.DataFrame:
    if not datos:
        return pd.DataFrame(columns=COLUMNAS_FUNDING)
    df = pd.DataFrame(datos)
    if "fundingTime" not in df.columns:
        return pd.DataFrame(columns=COLUMNAS_FUNDING)
    df["fundingTime"] = pd.to_numeric(df["fundingTime"], errors="coerce")
    df = df.dropna(subset=["fundingTime"])
    df["fundingTime"] = _truncar_a_segundo(df["fundingTime"])
    df = df.drop_duplicates(subset=["fundingTime"], keep="last")
    df = df.sort_values("fundingTime").reset_index(drop=True)
    df["symbol"] = symbol.upper()
    df["fecha_utc"] = pd.to_datetime(df["fundingTime"], unit="ms")
    df["fecha_local"] = _fecha_local_desde_ms(df["fundingTime"])
    for columna in ["fundingRate", "markPrice"]:
        if columna in df.columns:
            df[columna] = pd.to_numeric(df[columna], errors="coerce")
    if "rateType" not in df.columns:
        df["rateType"] = None
    df["origen_datos"] = "api_funding"
    df["fecha_procesamiento"] = fecha_procesamiento
    return df.reindex(columns=COLUMNAS_FUNDING)

def sentimiento_desde_dataset(df_dataset: pd.DataFrame) -> pd.DataFrame:
    """Reconstruye el estado de sentimiento usando solo el dataset en memoria."""
    columnas = ["timestamp", *COLUMNAS_SENTIMIENTO_DATASET]
    if (
        df_dataset is None
        or df_dataset.empty
        or "open_time_ms" not in df_dataset.columns
    ):
        return pd.DataFrame(columns=columnas)

    disponibles = [
        columna for columna in COLUMNAS_SENTIMIENTO_DATASET
        if columna in df_dataset.columns
    ]
    df = df_dataset[["open_time_ms", *disponibles]].copy()
    df = df.rename(columns={"open_time_ms": "timestamp"})
    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
    df = df.dropna(subset=["timestamp"])
    df["timestamp"] = df["timestamp"].astype("int64")
    for columna in COLUMNAS_SENTIMIENTO_DATASET:
        if columna not in df.columns:
            df[columna] = pd.NA
        df[columna] = pd.to_numeric(df[columna], errors="coerce")
    df = df.drop_duplicates(subset=["timestamp"], keep="last")
    df = df.sort_values("timestamp").reset_index(drop=True)
    return df.reindex(columns=columnas)

def _normalizar_metricas_sentimiento(metricas: dict) -> pd.DataFrame:
    df_sent = pd.DataFrame()
    for metrica, renombres in RENOMBRES_SENTIMIENTO.items():
        datos = metricas.get(metrica) or []
        if not datos: continue
        df_temp = pd.DataFrame(datos)
        if "timestamp" not in df_temp.columns: continue
        df_temp["timestamp"] = pd.to_numeric(df_temp["timestamp"], errors="coerce")
        df_temp = df_temp.dropna(subset=["timestamp"])
        df_temp["timestamp"] = df_temp["timestamp"].astype("int64")
        df_temp = df_temp.drop_duplicates(subset=["timestamp"], keep="last")
        df_temp = df_temp.rename(columns={v: n for v, n in renombres.items() if v in df_temp.columns})
        columnas = ["timestamp"] + [n for n in renombres.values() if n in df_temp.columns]
        df_temp = df_temp.reindex(columns=columnas)
        for columna in columnas[1:]:
            df_temp[columna] = pd.to_numeric(df_temp[columna], errors="coerce")
        if df_sent.empty:
            df_sent = df_temp
        else:
            df_sent = pd.merge(df_sent, df_temp, on=["timestamp"], how="outer")
    if df_sent.empty: return df_sent
    df_sent = df_sent.drop_duplicates(subset=["timestamp"], keep="last")
    return df_sent.sort_values("timestamp").reset_index(drop=True)

def _preparar_sentimiento_estado(df: pd.DataFrame, symbol: str, fecha_procesamiento: str) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=COLUMNAS_SENTIMIENTO_ESTADO)
    df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
    df = df.dropna(subset=["timestamp"])
    df["timestamp"] = df["timestamp"].astype("int64")
    df = df.drop_duplicates(subset=["timestamp"], keep="last")
    df = df.sort_values("timestamp").reset_index(drop=True)
    df["symbol"] = symbol.upper()
    df["fecha_utc"] = pd.to_datetime(df["timestamp"], unit="ms")
    df["fecha_local"] = _fecha_local_desde_ms(df["timestamp"])
    for columna in COLUMNAS_SENTIMIENTO_DATASET:
        if columna in df.columns:
            df[columna] = pd.to_numeric(df[columna], errors="coerce")
    if "origen_datos" not in df.columns:
        df["origen_datos"] = "api_sentimiento"
    if "fecha_procesamiento" not in df.columns:
        df["fecha_procesamiento"] = fecha_procesamiento
    return df.reindex(columns=COLUMNAS_SENTIMIENTO_ESTADO)

def fusionar_sentimiento_en_memoria(
    symbol: str,
    metricas: dict,
    df_old: pd.DataFrame,
    fecha_procesamiento: str,
):
    """Fusiona sentimiento en memoria y devuelve el estado y estadísticas.

    No escribe archivos: el dataset consolidado es la única persistencia.
    """
    df_new = _normalizar_metricas_sentimiento(metricas)

    if df_new.empty:
        df_final = (
            _preparar_sentimiento_estado(df_old.copy(), symbol, fecha_procesamiento)
            if df_old is not None and not df_old.empty
            else pd.DataFrame(columns=COLUMNAS_SENTIMIENTO_ESTADO)
        )
        return df_final, {
            "nuevos_reales": 0,
            "actualizados": 0,
            "total": len(df_final),
            "cambios": False,
        }

    df_new["symbol"] = symbol.upper()
    df_new["fecha_utc"] = pd.to_datetime(df_new["timestamp"], unit="ms")
    df_new["fecha_local"] = _fecha_local_desde_ms(df_new["timestamp"])
    df_new["origen_datos"] = "api_sentimiento"
    df_new["fecha_procesamiento"] = fecha_procesamiento
    df_new = df_new.reindex(columns=COLUMNAS_SENTIMIENTO_ESTADO)

    if df_old is None or df_old.empty:
        df_final = df_new
        nuevos_reales = len(df_new)
        actualizados = 0
    else:
        df_old = _preparar_sentimiento_estado(
            df_old.copy(), symbol, fecha_procesamiento
        )
        previos = set(int(x) for x in df_old["timestamp"].unique())
        llegada = set(int(x) for x in df_new["timestamp"].unique())
        nuevos_reales = len(llegada - previos)

        columnas_datos = [c for c in COLUMNAS_SENTIMIENTO_DATASET if c in df_new.columns]
        en_previos = df_new["timestamp"].isin(previos)
        actualizados = 0
        if columnas_datos and en_previos.any():
            # Solo cuenta como actualización si el dato nuevo aporta un valor
            # distinto. Re-pedir el solape con los mismos valores (lo normal en
            # cada corrida) no debe forzar la reescritura de años de historia.
            columnas_comunes = [c for c in columnas_datos if c in df_old.columns]
            if columnas_comunes:
                viejo = df_old.set_index("timestamp")[columnas_comunes]
                nuevo = df_new.loc[en_previos].set_index("timestamp")[columnas_comunes]
                comunes = nuevo.index.intersection(viejo.index)
                if len(comunes):
                    a = viejo.loc[comunes]
                    b = nuevo.loc[comunes]
                    actualizados = int((b.notna() & (b != a)).any(axis=1).sum())

        if nuevos_reales == 0 and actualizados == 0:
            df_final = df_old
        else:
            # Upsert por timestamp: el dato nuevo manda donde no es nulo y el
            # viejo rellena huecos. Así se reparan filas ya escritas.
            df_new = df_new.copy()
            if en_previos.any():
                df_new.loc[en_previos, "fecha_procesamiento"] = pd.NA
                df_new.loc[en_previos, "origen_datos"] = pd.NA
            df_final = pd.concat([df_old, df_new], ignore_index=True, sort=False)
            df_final = df_final.sort_values("timestamp", kind="stable")
            df_final = df_final.groupby("timestamp", as_index=False, sort=True).last()
            df_final = df_final.reindex(columns=COLUMNAS_SENTIMIENTO_ESTADO)

    stats = {
        "nuevos_reales": nuevos_reales,
        "actualizados": actualizados,
        "total": len(df_final),
        "cambios": bool(nuevos_reales > 0 or actualizados > 0),
    }
    return df_final, stats

def _log_odds(largo, corto) -> pd.Series:
    """log(long/short) simétrico. Devuelve NaN si falta un lado o el corto es 0."""
    l = pd.to_numeric(largo, errors="coerce")
    c = pd.to_numeric(corto, errors="coerce")
    with np.errstate(divide="ignore", invalid="ignore"):
        valores = np.log(l / c)
    return pd.Series(valores, index=l.index).replace([np.inf, -np.inf], np.nan)


def recalcular_derivadas_sentimiento(df: pd.DataFrame) -> pd.DataFrame:
    """Recalcula log-odds y concentración a partir de las columnas de sentimiento."""
    ratios_log = {
        "global_ls": "global_ls_ratio",
        "top_accounts": "top_accounts_ratio",
        "top_positions": "top_positions_ratio",
    }
    for prefijo, columna_ratio in ratios_log.items():
        largo, corto = f"{prefijo}_long_account", f"{prefijo}_short_account"
        log = pd.Series(np.nan, index=df.index)
        if largo in df.columns and corto in df.columns:
            log = _log_odds(df[largo], df[corto])
        if columna_ratio in df.columns:
            ratios = pd.to_numeric(df[columna_ratio], errors="coerce")
            log = log.fillna(np.log(ratios.where(ratios > 0)))
        df[f"{prefijo}_log"] = log
    # Concentración: amplitud (cuentas) menos tamaño (nocional).
    if "top_accounts_log" in df.columns and "top_positions_log" in df.columns:
        df["concentracion"] = df["top_accounts_log"] - df["top_positions_log"]
    return df


def construir_dataset(symbol: str, df_klines: pd.DataFrame, df_sent: pd.DataFrame, df_fund: pd.DataFrame, fecha_procesamiento: str) -> pd.DataFrame:
    if df_klines is None or df_klines.empty:
        return pd.DataFrame(columns=COLUMNAS_DATASET)

    df = df_klines.copy()
    df = df.sort_values("open_time_ms").reset_index(drop=True)
    df["symbol"] = symbol.upper()
    df["fecha_utc"] = pd.to_datetime(df["open_time_ms"], unit="ms")
    df["fecha_local"] = _fecha_local_desde_ms(df["open_time_ms"])
    df["origen_datos"] = "api_rest"
    if "fecha_procesamiento" not in df.columns:
        df["fecha_procesamiento"] = None
    df["fecha_procesamiento"] = df["fecha_procesamiento"].fillna(fecha_procesamiento)

    df["retorno_pct"] = (df["close"] / df["open"] - 1) * 100
    df["rango_hl_pct"] = (df["high"] / df["low"] - 1) * 100
    if "quote_asset_volume" in df.columns and "taker_buy_quote_asset_volume" in df.columns:
        df["taker_sell_quote_asset_volume"] = df["quote_asset_volume"] - df["taker_buy_quote_asset_volume"]
        # Flujo agresor de la vela (no diferencia entre velas):
        # comprador = volumen taker buy, vendedor = taker sell, total = neto.
        df["delta_vol_comprador_usd"] = df["taker_buy_quote_asset_volume"]
        df["delta_vol_vendedor_usd"] = df["taker_sell_quote_asset_volume"]
        df["delta_vol_total_usd"] = df["delta_vol_comprador_usd"] - df["delta_vol_vendedor_usd"]

    if df_sent is not None and not df_sent.empty and "timestamp" in df_sent.columns:
        columnas = ["timestamp"] + [c for c in COLUMNAS_SENTIMIENTO_DATASET if c in df_sent.columns]
        df = pd.merge(df, df_sent[columnas], left_on="open_time_ms", right_on="timestamp", how="left")
        df = df.drop(columns=["timestamp"], errors="ignore")

    # Ratios en log-odds: simétricos y comparables entre activos.
    # El backfill de Binance Vision solo trae el ratio (sin conteos long/short),
    # así que si faltan las cuentas se usa log(ratio), que es matemáticamente
    # equivalente a log(long/short).
    df = recalcular_derivadas_sentimiento(df)

    if df_fund is not None and not df_fund.empty and "fundingTime" in df_fund.columns:
        df_f = df_fund[["fundingTime", "fundingRate"]].dropna().sort_values("fundingTime")
        df = pd.merge_asof(
            df.sort_values("open_time_ms"),
            df_f,
            left_on="open_time_ms",
            right_on="fundingTime",
            direction="backward",
        )
        df = df.drop(columns=["fundingTime"], errors="ignore")

    return df.reindex(columns=COLUMNAS_DATASET)

def concatenar_dataset(df_hist: pd.DataFrame, df_tail: pd.DataFrame) -> pd.DataFrame:
    """Une la historia inmutable con la cola recalculada.

    La historia se conserva tal cual (sus columnas de sentimiento y derivadas ya
    estaban calculadas); solo la cola se reconstruye desde klines + sentimiento.
    """
    if df_hist is None or df_hist.empty:
        base = df_tail if df_tail is not None else pd.DataFrame()
        return base.reindex(columns=COLUMNAS_DATASET).reset_index(drop=True)
    if df_tail is None or df_tail.empty:
        return df_hist.reindex(columns=COLUMNAS_DATASET).reset_index(drop=True)
    df = pd.concat([df_hist, df_tail], ignore_index=True, sort=False)
    return df.reindex(columns=COLUMNAS_DATASET)


def guardar_dataset_incremental(
    df: pd.DataFrame,
    df_tail: pd.DataFrame,
    out_dir: Path,
    tf: str,
    filas_historia: int,
    filas_previas: int,
    logger=None,
) -> tuple[Path, bool]:
    """Guarda el dataset reemplazando solo la cola cuando es seguro.

    `df` es el dataset completo (historia + cola) y `df_tail` solo la cola
    recalculada. Si el archivo existente conserva exactamente las primeras
    `filas_historia` filas y la cola empieza en la misma vela, se trunca y se
    añade la cola sin reescribir la historia (mucho más rápido con CSVs de
    cientos de MB). En cualquier otro caso se reescribe completo.

    Devuelve `(ruta, uso_truncado)`.
    """
    archivo = out_dir / f"dataset_analisis_{tf}.csv"
    if filas_historia > 0 and not df_tail.empty:
        try:
            if storage.reemplazar_cola_csv(df_tail, archivo, filas_historia, filas_previas):
                return archivo, True
        except Exception as error:  # noqa: BLE001 - nunca dejar el dataset a medias
            if logger is not None:
                logger.warning(
                    "[DATASET] %s %s: truncado+append falló (%s); se reescribe completo.",
                    out_dir.name, tf, error,
                )
    storage.escribir_csv(df, archivo)
    return archivo, False

def guardar_cola_dataset(
    df_tail: pd.DataFrame,
    archivo: Path,
    logger=None,
) -> bool:
    """Guarda la cola recalculada conservando la historia anterior.

    Usa reemplazo por byte offset localizando la primera fila de `df_tail`
    (sin cargar la historia en memoria). Si no puede, reescribe completo
    conservando las filas anteriores a esa primera fila. Devuelve True si usó
    el reemplazo incremental.
    """
    archivo = Path(archivo)
    if df_tail is None or df_tail.empty:
        return False
    if archivo.exists() and archivo.stat().st_size > 0:
        try:
            if storage.reemplazar_cola_csv_por_tiempo(df_tail, archivo):
                return True
        except Exception as error:  # noqa: BLE001 - nunca dejar el dataset a medias
            if logger is not None:
                logger.warning(
                    "[DATASET] %s: reemplazo incremental falló (%s); se reescribe completo.",
                    archivo.name, error,
                )
        try:
            previo = cargar_estado_klines(archivo)
            if not previo.empty and "open_time_ms" in previo.columns:
                primero = int(df_tail["open_time_ms"].iloc[0])
                historia = previo.loc[previo["open_time_ms"] < primero]
                columnas = list(df_tail.columns)
                combinado = pd.concat(
                    [historia.reindex(columns=columnas), df_tail],
                    ignore_index=True,
                    sort=False,
                )
                combinado = combinado.drop_duplicates(
                    subset=["open_time_ms"], keep="last"
                )
                combinado = combinado.sort_values("open_time_ms").reset_index(drop=True)
                storage.escribir_csv(combinado, archivo)
                return False
            if logger is not None:
                logger.warning(
                    "[DATASET] %s: historia previa ilegible; se escribe solo la cola.",
                    archivo.name,
                )
        except Exception as error:  # noqa: BLE001
            if logger is not None:
                logger.warning(
                    "[DATASET] %s: reescritura completa falló (%s); se escribe solo la cola.",
                    archivo.name, error,
                )
    storage.escribir_csv(df_tail, archivo)
    return False


def auditar_dataset(logger, symbol: str, tf: str, filas_previas: int, filas_nuevas: int,
                    df_dataset: pd.DataFrame, incorporadas: int = None,
                    actualizadas: int = None, hubo_relleno: bool = False):
    """Resume una corrida y avisa si una descarga no dejó rastro en el dataset.

    `incorporadas` son velas nuevas (claves que no existían); `actualizadas`,
    velas que ya estaban y se refrescaron. Si se pidió backfill/huecos y no se
    incorporó ninguna fila, hay un bloqueo real que debe quedar en el log.
    """
    filas = len(df_dataset)
    if incorporadas is None:
        incorporadas = max(0, filas - filas_previas)
    if actualizadas is None:
        actualizadas = max(0, filas_nuevas - incorporadas)
    cobertura_sent = int(df_dataset["oi_sum_open_interest"].notna().sum()) if "oi_sum_open_interest" in df_dataset.columns else 0
    cobertura_fund = int(df_dataset["fundingRate"].notna().sum()) if "fundingRate" in df_dataset.columns else 0
    logger.debug(
        f"[DATASET] {symbol} {tf} | Previas: {filas_previas} | Nuevas: {filas_nuevas} "
        f"| Incorporadas: {incorporadas} | Actualizadas: {actualizadas} "
        f"| Finales: {filas} | Sent: {cobertura_sent} | Fund: {cobertura_fund}"
    )
    if hubo_relleno and incorporadas == 0:
        logger.warning(
            f"[DATASET] {symbol} {tf}: se pidió relleno (backfill/huecos) y no se incorporó ninguna fila."
        )
    elif filas_nuevas > 0 and incorporadas == 0 and actualizadas == 0:
        logger.warning(
            f"[DATASET] {symbol} {tf}: se descargaron {filas_nuevas} velas y no se persistió ninguna."
        )
