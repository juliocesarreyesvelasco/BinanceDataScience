"""exportador_snapshots_05.py: Genera snapshots compactos por símbolo y timeframe.

Cada corrida toma las últimas N velas CERRADAS del dataset consolidado de su
propia temporalidad. Se excluye la vela en formación y se exige que la última
vela cerrada corresponda al piso esperado para `ahora_ms` (frescura real, no
solo mtime). Si algún timeframe falla o está desactualizado, no se publica
ningún snapshot de la corrida ni se borran los anteriores: el conjunto
completo (símbolo × timeframes) se valida y se escribe en temporales antes de
rotar los archivos definitivos de forma conjunta.
"""

from __future__ import annotations

import argparse
import io
import logging
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

import almacenamiento_csv_04 as storage
from configuracion_logs_00 import PIPELINE_LOG, configurar_logger
from configuracion_timeframes_00 import (
    CALENTAMIENTO_POR_TF,
    FILAS_POR_TF,
    INTERVALO_MS,
    MINUTOS_POR_TF,
    TIMEFRAMES,
    inicio_vela_actual_ms,
    minutos_timeframe,
    piso_ultima_vela_cerrada_ms,
    validar_timeframe,
)

LOGGER = logging.getLogger("binance_orquestador.export_outputs")
ZONA_HORARIA = ZoneInfo("America/Mexico_City")
FORMATO_FECHA_LOCAL = "%y%m%d_%H%M"

PREFIJO_SNAPSHOT = "snapshot"
SIMBOLOS_EXPORTACION = ["BTCUSDT"]
TIMEFRAMES_POR_DEFECTO = list(TIMEFRAMES)
TOLERANCIA_FRESCURA_INTERVALOS = 1


class ErrorSnapshot(RuntimeError):
    """No se pudo construir o validar un snapshot válido de la corrida."""

# Esquema de salida: nombres en snake_case con unidad (_usd/_btc/_pct).
COLUMNAS_COMPACTAS = [
    "fecha_local", "open_usd", "high_usd", "low_usd", "close_usd", "volume_btc",
    "volume_usd", "num_trades", "taker_buy_usd", "taker_buy_sell_ratio_{tf}_usd",
    "retorno_open_close_pct", "rango_high_low_pct",
    "oi_value_usd", "oi_sum_open_interest_btc",
    "long_short_ratio_global", "long_short_ratio_top_accounts", "long_short_ratio_top_positions",
    "concentracion_top_traders", "funding_rate_pct",
]

RENOMBRES_ENTRADA = {
    "open": "open_usd",
    "high": "high_usd",
    "low": "low_usd",
    "close": "close_usd",
    "volume": "volume_btc",
    "quote_asset_volume": "volume_usd",
    "number_of_trades": "num_trades",
    "taker_buy_quote_asset_volume": "taker_buy_usd",
    "retorno_pct": "retorno_open_close_pct",
    "rango_hl_pct": "rango_high_low_pct",
    "oi_value_usd": "oi_value_usd",
    "oi_sum_open_interest": "oi_sum_open_interest_btc",
    "global_ls_ratio": "long_short_ratio_global",
    "top_accounts_ratio": "long_short_ratio_top_accounts",
    "top_positions_ratio": "long_short_ratio_top_positions",
    "concentracion": "concentracion_top_traders",
}

# Columnas derivadas que se anexan al final del snapshot.
BB_WINDOW = 20
BB_STD = 2.0
METRICAS_BB = {
    "bb_superior": "bb_superior_{tf}_usd",
    "bb_media": "bb_media_{tf}_usd",
    "bb_inferior": "bb_inferior_{tf}_usd",
    "pct_b": "bb_pct_b_{tf}_pct",
    "pendiente_media_pct": "bb_pendiente_media_{tf}_pct",
    "ancho_banda_pct": "bb_ancho_banda_{tf}_pct",
}

# Redondeo final por columna (decimales). Los ceros se exportan como enteros.
REDONDEO_COLUMNAS = {
    "open_usd": 0,
    "high_usd": 0,
    "low_usd": 0,
    "close_usd": 0,
    "volume_btc": 2,
    "volume_usd": 0,
    "num_trades": 0,
    "taker_buy_usd": 0,
    "retorno_open_close_pct": 2,
    "rango_high_low_pct": 2,
    "oi_value_usd": 0,
    "oi_sum_open_interest_btc": 2,
    "long_short_ratio_global": 3,
    "long_short_ratio_top_accounts": 3,
    "long_short_ratio_top_positions": 3,
    "concentracion_top_traders": 3,
    "funding_rate_pct": 4,
}


def _columnas_compactas(tf: str) -> list[str]:
    return [columna.format(tf=tf) for columna in COLUMNAS_COMPACTAS]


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


def _normalizar_fecha_local(df: pd.DataFrame, tf: str | None = None) -> pd.DataFrame:
    """Fija `fecha_local` en CDMX (America/Mexico_City) con formato YYMMDD_HHMM."""
    if "open_time_ms" not in df.columns:
        return df
    aperturas = pd.to_datetime(df["open_time_ms"], unit="ms", utc=True)
    df = df.copy()
    df["fecha_local"] = (
        aperturas.dt.tz_convert(ZONA_HORARIA).dt.strftime(FORMATO_FECHA_LOCAL)
    )
    return df


def _fecha_local_a_datetime(serie: pd.Series) -> pd.Series:
    return pd.to_datetime(serie, format=FORMATO_FECHA_LOCAL, errors="coerce")


def _nombre_zona(tf: str) -> str:
    return "America/Mexico_City"


def nombre_snapshot(tf: str, ahora_ms: int, prefijo: str = PREFIJO_SNAPSHOT) -> str:
    fecha = datetime.fromtimestamp(ahora_ms / 1000, tz=ZONA_HORARIA)
    return f"{prefijo}_{fecha:%d%m}_{fecha:%H%M}_{minutos_timeframe(tf)}.csv"


def columnas_esperadas(tf: str) -> list[str]:
    """Esquema exacto de 27 columnas para un snapshot de `tf`."""
    validar_timeframe(tf)
    base = _columnas_compactas(tf)
    bb = [nombre.format(tf=tf) for nombre in METRICAS_BB.values()]
    apoyo = [f"taker_delta_{tf}_usd", f"oi_btc_change_{tf}_pct"]
    return [*base, *bb, *apoyo]


def _limpiar_snapshots_anteriores(
    salida_dir: Path,
    prefijo: str,
    timeframes: list[str],
    actuales: set[str],
) -> int:
    """Elimina snapshots viejos de los timeframes dados excepto `actuales`.

    Se llama solo después de publicar TODOS los snapshots nuevos de la corrida
    de forma conjunta.
    """
    if not salida_dir.is_dir():
        return 0
    sufijos = {f"_{minutos_timeframe(tf)}.csv" for tf in timeframes}
    eliminados = 0
    for archivo in salida_dir.iterdir():
        if (
            archivo.is_file()
            and archivo.name not in actuales
            and archivo.name.startswith(f"{prefijo}_")
            and any(archivo.name.endswith(sufijo) for sufijo in sufijos)
        ):
            archivo.unlink(missing_ok=True)
            eliminados += 1
    return eliminados


def _open_time_desde_fecha_local(valor: object) -> int | None:
    try:
        momento = datetime.strptime(str(valor), FORMATO_FECHA_LOCAL)
    except (TypeError, ValueError):
        return None
    return int(momento.replace(tzinfo=ZONA_HORARIA).timestamp() * 1000)


def validar_frescura_snapshot(
    ruta: Path,
    tf: str,
    ahora_ms: int,
    tolerancia_intervalos: int = TOLERANCIA_FRESCURA_INTERVALOS,
) -> tuple[bool, str]:
    """Valida por contenido que la última vela del snapshot sea reciente.

    No depende del mtime: lee la última fila y compara su `fecha_local`
    (open time en CDMX) con la última vela cerrada esperada para `tf`.
    """
    texto = storage.leer_texto_ultima_fila_csv(Path(ruta))
    if not texto:
        return False, "archivo inexistente, vacío o ilegible"
    df = _leer_texto_csv(texto)
    if df.empty or "fecha_local" not in df.columns:
        return False, "sin columna fecha_local"
    ultimo = _open_time_desde_fecha_local(df["fecha_local"].iloc[-1])
    if ultimo is None:
        return False, f"fecha_local inválida: {df['fecha_local'].iloc[-1]!r}"
    intervalo = INTERVALO_MS[tf]
    inicio_actual = inicio_vela_actual_ms(tf, ahora_ms)
    piso = (
        piso_ultima_vela_cerrada_ms(tf, ahora_ms)
        - max(0, int(tolerancia_intervalos)) * intervalo
    )
    if ultimo < piso:
        return False, (
            f"última vela {datetime.fromtimestamp(ultimo / 1000, tz=ZONA_HORARIA):%y%m%d_%H%M} "
            f"anterior al piso esperado "
            f"{datetime.fromtimestamp(piso / 1000, tz=ZONA_HORARIA):%y%m%d_%H%M}"
        )
    if ultimo >= inicio_actual:
        return False, "la última vela todavía no ha cerrado"
    return True, "ok"


def _leer_texto_csv(texto: str) -> pd.DataFrame:
    try:
        return pd.read_csv(io.StringIO(texto), low_memory=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    except (ValueError, TypeError):
        return pd.DataFrame()


def _serie_numerica(df: pd.DataFrame, columna: str) -> pd.Series:
    if columna not in df.columns:
        return pd.Series(float("nan"), index=df.index, dtype="float64")
    return pd.to_numeric(df[columna], errors="coerce")


def _preparar_columnas_salida(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Renombra las columnas del consolidado al esquema de salida y deriva ratios."""
    df = df.copy()
    for origen, destino in RENOMBRES_ENTRADA.items():
        if origen in df.columns:
            df[destino] = df[origen]

    # El ratio taker se calcula en USD para ser consistente con el resto del flujo.
    volume_usd = _serie_numerica(df, "volume_usd")
    taker_buy_usd = _serie_numerica(df, "taker_buy_usd")
    taker_sell_usd = volume_usd - taker_buy_usd
    df[f"taker_buy_sell_ratio_{tf}_usd"] = taker_buy_usd.div(
        taker_sell_usd.where(taker_sell_usd != 0)
    )

    # Un único campo de funding, expresado en porcentaje.
    if "funding_rate_pct" not in df.columns:
        funding = _serie_numerica(df, "fundingRate")
        df["funding_rate_pct"] = funding * 100
    return df


def _redondear_salida(df: pd.DataFrame) -> pd.DataFrame:
    """Aplica el redondeo final y exporta los campos enteros sin decimales."""
    df = df.copy()
    for columna in df.columns:
        if columna in ("fecha_local",):
            continue
        if columna in REDONDEO_COLUMNAS:
            decimales = REDONDEO_COLUMNAS[columna]
        elif columna.startswith(("bb_superior_", "bb_media_", "bb_inferior_")) and columna.endswith("_usd"):
            decimales = 0
        elif columna.startswith("bb_pct_b_") and columna.endswith("_pct"):
            decimales = 2
        elif columna.startswith("bb_pendiente_media_") and columna.endswith("_pct"):
            decimales = 4
        elif columna.startswith("bb_ancho_banda_") and columna.endswith("_pct"):
            decimales = 3
        elif columna.startswith("taker_delta_") and columna.endswith("_usd"):
            decimales = 0
        elif columna.startswith("taker_buy_sell_ratio_") and columna.endswith("_usd"):
            decimales = 3
        elif columna.startswith("oi_btc_change_") and columna.endswith("_pct"):
            decimales = 2
        else:
            continue
        valores = pd.to_numeric(df[columna], errors="coerce").round(decimales)
        if decimales == 0:
            df[columna] = valores.astype("Int64")
        else:
            df[columna] = valores.where(valores != 0, 0.0)
    return df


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
    close = _serie_numerica(df, "close_usd")
    bb = _metricas_bollinger(close)
    for clave, nombre in METRICAS_BB.items():
        df[nombre.format(tf=tf)] = bb[clave].to_numpy()


def _variacion_pct(serie: pd.Series, periodos: int) -> pd.Series:
    previa = serie.shift(periodos)
    return (serie.div(previa.where(previa != 0)) - 1).mul(100)


def _agregar_metricas_apoyo(df: pd.DataFrame, tf: str) -> None:
    """Métricas derivadas exclusivamente de la temporalidad del snapshot."""
    quote = _serie_numerica(df, "volume_usd")
    buy = _serie_numerica(df, "taker_buy_usd")
    oi_btc = _serie_numerica(df, "oi_sum_open_interest_btc")
    df[f"taker_delta_{tf}_usd"] = 2 * buy - quote
    df[f"oi_btc_change_{tf}_pct"] = _variacion_pct(oi_btc, 1)


def _agregar_metricas_snapshot(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Anexa BB del timeframe y métricas de apoyo del propio timeframe."""
    df = df.copy()
    _agregar_bb_timeframe(df, tf)
    _agregar_metricas_apoyo(df, tf)
    return df


def _construir_snapshot(
    archivo_origen: Path,
    tf: str,
    simbolo: str,
    ahora_ms: int,
) -> tuple[pd.DataFrame, dict]:
    """Construye y valida el DataFrame del snapshot (sin escribirlo)."""
    validar_timeframe(tf)
    if not archivo_origen.exists():
        raise ErrorSnapshot(f"No existe el dataset de origen: {archivo_origen}")

    limite = FILAS_POR_TF[tf]
    calentamiento = CALENTAMIENTO_POR_TF.get(tf, BB_WINDOW + 1)
    inicio = time.perf_counter()

    # +1 por la vela en formación que se excluye antes de recortar la ventana.
    df = _leer_cola(archivo_origen, limite + calentamiento + 1)
    if df.empty:
        raise ErrorSnapshot(f"Dataset vacío: {archivo_origen}")
    if "open_time_ms" not in df.columns:
        raise ErrorSnapshot(f"Dataset sin open_time_ms: {archivo_origen}")

    df = df.copy()
    df["open_time_ms"] = pd.to_numeric(df["open_time_ms"], errors="coerce")
    df = df.dropna(subset=["open_time_ms"])
    df["open_time_ms"] = df["open_time_ms"].astype("int64")
    df = df.sort_values("open_time_ms").drop_duplicates(
        subset=["open_time_ms"], keep="last"
    )

    # Excluir la vela en formación: solo se exportan velas cerradas.
    inicio_actual = inicio_vela_actual_ms(tf, ahora_ms)
    piso = piso_ultima_vela_cerrada_ms(tf, ahora_ms)
    df = df.loc[df["open_time_ms"] < inicio_actual].reset_index(drop=True)
    if df.empty:
        raise ErrorSnapshot(
            f"No hay velas cerradas para {simbolo} {tf} en {archivo_origen.name}."
        )
    ultima_open = int(df["open_time_ms"].iloc[-1])
    if ultima_open < piso:
        raise ErrorSnapshot(
            f"Snapshot {simbolo} {tf} desactualizado: última vela cerrada "
            f"{datetime.fromtimestamp(ultima_open / 1000, tz=ZONA_HORARIA):%y%m%d_%H%M} "
            f"< esperada "
            f"{datetime.fromtimestamp(piso / 1000, tz=ZONA_HORARIA):%y%m%d_%H%M}."
        )

    df = _normalizar_fecha_local(df, tf)
    df = _preparar_columnas_salida(df, tf).reset_index(drop=True)

    base = _columnas_compactas(tf)
    faltantes = [columna for columna in base if columna not in df.columns]
    if faltantes:
        raise ErrorSnapshot(
            f"Columnas ausentes en {archivo_origen.name} para {tf}: "
            + ", ".join(faltantes)
        )
    df = df[base]

    df = _agregar_metricas_snapshot(df, tf)
    df = df.tail(limite).reset_index(drop=True)
    esperadas = columnas_esperadas(tf)
    if list(df.columns) != esperadas or len(df.columns) != 27:
        raise ErrorSnapshot(
            f"Esquema inesperado en snapshot {simbolo} {tf}: "
            f"{len(df.columns)} columnas."
        )
    df = _redondear_salida(df)
    duracion_ms = (time.perf_counter() - inicio) * 1000
    meta = {
        "symbol": simbolo,
        "timeframe": tf,
        "filas": len(df),
        "filas_agregadas": len(df),
        "filas_resultado": len(df),
        "limite": limite,
        "columnas": len(df.columns),
        "duracion_ms": round(duracion_ms, 2),
        "zona": _nombre_zona(tf),
    }
    return df, meta


def exportar_archivo(
    archivo_origen: Path,
    archivo_salida: Path,
    tf: str,
    simbolo: str = "BTCUSDT",
    ahora_ms: int | None = None,
) -> dict:
    """Construye, valida y escribe un snapshot individual (sin rotar otros)."""
    ahora_ms = int(time.time() * 1000) if ahora_ms is None else int(ahora_ms)
    df, meta = _construir_snapshot(archivo_origen, tf, simbolo, ahora_ms)
    inicio = time.perf_counter()
    bytes_escritos = storage.escribir_csv(df, archivo_salida)
    salida_stat = archivo_salida.stat()
    duracion_ms = meta["duracion_ms"] + (time.perf_counter() - inicio) * 1000
    LOGGER.debug(
        "Snapshot %s %s: filas=%d limite=%d columnas=%d bytes=%d "
        "duracion_ms=%.1f zona=%s archivo=%s",
        simbolo,
        tf,
        len(df),
        meta["limite"],
        len(df.columns),
        salida_stat.st_size,
        duracion_ms,
        _nombre_zona(tf),
        archivo_salida.name,
    )
    return {
        **meta,
        "bytes_agregados": bytes_escritos,
        "bytes_reescritos": bytes_escritos,
        "bytes_archivo": salida_stat.st_size,
        "archivo_salida": str(archivo_salida),
        "eliminados": 0,
        "duracion_ms": round(duracion_ms, 2),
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
    """Exporta y valida el conjunto completo antes de rotar snapshots.

    1. Construye y valida todos los snapshots (símbolo × timeframe).
    2. Los escribe en temporales ocultos.
    3. Publica todos los definitivos de forma conjunta.
    4. Solo entonces elimina los snapshots anteriores.
    Cualquier fallo antes del paso 3 deja intactos los snapshots previos.
    """
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    timeframes = list(TIMEFRAMES_POR_DEFECTO if timeframes is None else timeframes)
    simbolos = list(SIMBOLOS_EXPORTACION if simbolos is None else simbolos)
    for tf in timeframes:
        validar_timeframe(tf)
    ahora_ms = int(time.time() * 1000) if ahora_ms is None else int(ahora_ms)
    inicio_total = time.perf_counter()

    # Fase 1: construir y validar TODO en memoria antes de tocar disco.
    pendientes: list[dict] = []
    actuales_por_dir: dict[str, set[str]] = {}
    timeframes_por_dir: dict[str, list[str]] = {}

    simbolos_validos: list[str] = []
    for simbolo in simbolos:
        simbolo_norm = str(simbolo).upper()
        if simbolo_norm not in SIMBOLOS_EXPORTACION:
            LOGGER.warning(
                "Símbolo sin exportación de snapshot configurada; se omite: %s",
                simbolo,
            )
            continue
        if simbolo_norm not in simbolos_validos:
            simbolos_validos.append(simbolo_norm)
    if not simbolos_validos:
        raise ErrorSnapshot("No hay símbolos válidos para exportar snapshots.")

    for simbolo in simbolos_validos:
        origen_dir = data_dir / simbolo.lower() / "consolidado"
        salida_dir = out_dir / simbolo.lower()
        if not origen_dir.is_dir():
            raise ErrorSnapshot(f"No hay datos de {simbolo} en {origen_dir}.")
        for tf in timeframes:
            origen = origen_dir / f"dataset_analisis_{tf}.csv"
            df, meta = _construir_snapshot(origen, tf, simbolo, ahora_ms)
            final = salida_dir / nombre_snapshot(tf, ahora_ms, PREFIJO_SNAPSHOT)
            pendientes.append(
                {
                    "df": df,
                    "meta": meta,
                    "salida_dir": salida_dir,
                    "final": final,
                    "tmp": None,
                }
            )
            clave = str(salida_dir)
            actuales_por_dir.setdefault(clave, set()).add(final.name)
            timeframes_por_dir.setdefault(clave, []).extend([tf])

    # Fase 2: escribir todos los temporales pendientes.
    try:
        for item in pendientes:
            salida_dir: Path = item["salida_dir"]
            final: Path = item["final"]
            salida_dir.mkdir(parents=True, exist_ok=True)
            tmp = salida_dir / (
                f".{final.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
            )
            item["tmp"] = tmp
            bytes_escritos = storage.escribir_csv(item["df"], tmp)
            item["meta"].update(
                {
                    "bytes_agregados": bytes_escritos,
                    "bytes_reescritos": bytes_escritos,
                    "bytes_archivo": tmp.stat().st_size,
                    "archivo_salida": str(final),
                    "eliminados": 0,
                }
            )

        # Fase 3: publicar todos los definitivos de forma conjunta.
        for item in pendientes:
            os.replace(item["tmp"], item["final"])
            item["tmp"] = None
            storage._fsync_directorio(item["salida_dir"])

        # Fase 4: rotar/borrar los snapshots anteriores solo tras publicar todo.
        for clave, actuales in actuales_por_dir.items():
            salida_dir = Path(clave)
            eliminados = _limpiar_snapshots_anteriores(
                salida_dir, PREFIJO_SNAPSHOT, timeframes_por_dir[clave], actuales
            )
            if eliminados:
                for item in pendientes:
                    if str(item["salida_dir"]) == clave:
                        item["meta"]["eliminados"] = eliminados
                        break
    except BaseException:
        for item in pendientes:
            tmp = item.get("tmp")
            if tmp is not None:
                try:
                    Path(tmp).unlink(missing_ok=True)
                except OSError:
                    pass
        raise

    resultados = [item["meta"] for item in pendientes]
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
