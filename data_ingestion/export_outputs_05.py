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


def exportar_archivo(
    archivo_origen: Path,
    archivo_salida: Path,
    tf: str,
    simbolo: str = "BTCUSDT",
) -> dict | None:
    """Escribe el snapshot con las últimas filas configuradas del dataset."""
    if not archivo_origen.exists():
        LOGGER.warning("No existe el dataset de origen: %s", archivo_origen)
        return None

    limite = FILAS_POR_TF.get(tf)
    if limite is None:
        LOGGER.warning("Timeframe sin límite de filas definido: %s", tf)
        return None

    inicio = time.perf_counter()
    df = _leer_cola(archivo_origen, limite)
    if df.empty:
        LOGGER.warning("Dataset vacío: %s", archivo_origen)
        return None

    if "open_time_ms" in df.columns:
        df = df.sort_values("open_time_ms")
    df = _normalizar_fecha_local(df, tf)
    df = df.tail(limite)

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