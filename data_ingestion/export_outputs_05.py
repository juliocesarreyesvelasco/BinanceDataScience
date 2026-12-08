"""export_outputs_05.py: Genera snapshots compactos de BTC para análisis externo."""

from __future__ import annotations

import argparse
import io
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from log_config_00 import PIPELINE_LOG, configurar_logger

LOGGER = logging.getLogger("binance_orquestador.export_outputs")
ZONA_HORARIA = ZoneInfo("America/Mexico_City")
ZONA_12H = ZoneInfo("UTC")

# Prefijo legible del archivo por símbolo. La carpeta destino es el símbolo en
# minúsculas (outputs/<símbolo>/).
PREFIJOS_SNAPSHOT = {
    "BTCUSDT": "Bitcoin",
}
SIMBOLOS_EXPORTACION = list(PREFIJOS_SNAPSHOT)
SIMBOLO_EXPORTACION = "BTCUSDT"
TIMEFRAMES_POR_DEFECTO = ["5m", "15m", "12h"]
MINUTOS_POR_TF = {"5m": 5, "15m": 15, "12h": 720}
# 5m: 64 h de cobertura; 15m: 12 días; 12h: 28 días.
LIMITE_FILAS_POR_TF = {"5m": 768, "15m": 1152, "12h": 56}
VENTANA_INICIAL_BYTES = 1 << 20

COLUMNAS_COMPACTAS = [
    "fecha_local", "open", "high", "low", "close", "volume", "quote_asset_volume",
    "number_of_trades", "taker_buy_quote_asset_volume", "retorno_pct", "rango_hl_pct",
    "oi_value_usd", "global_ls_ratio", "top_accounts_ratio", "top_positions_ratio", "concentracion",
    "taker_buy_sell_ratio", "fundingRate",
]


def _leer_cola(archivo: Path, filas: int) -> pd.DataFrame:
    """Lee solo el encabezado y las últimas `filas` líneas del CSV."""
    tamano = archivo.stat().st_size
    if tamano == 0:
        return pd.DataFrame()

    with archivo.open("rb") as f:
        encabezado = f.readline()
        if not encabezado:
            return pd.DataFrame()

        ventana = VENTANA_INICIAL_BYTES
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

    if not lineas:
        return pd.DataFrame()

    texto = (encabezado + b"".join(lineas[-filas:])).decode("utf-8", errors="replace")
    try:
        # Sin pyarrow: convierte los timestamps con offset a UTC y pierde la hora local.
        return pd.read_csv(io.StringIO(texto), low_memory=False)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def _normalizar_fecha_local(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Fija la zona del snapshot: CDMX para 5m/15m y UTC para 12h.

    Se escribe sin sufijo de offset (`-06:00`/`+00:00`) a propósito: visores como
    Google Sheets o algunos parsers reconocen el offset y convierten el
    instante a su propia zona, mostrando una hora que no es la del archivo.
    Sin offset, la cadena se lee tal cual.
    """
    if "open_time_ms" not in df.columns:
        return df
    zona = ZONA_12H if tf == "12h" else ZONA_HORARIA
    aperturas = pd.to_datetime(df["open_time_ms"], unit="ms", utc=True)
    df = df.copy()
    df["fecha_local"] = aperturas.dt.tz_convert(zona).dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def _nombre_zona(tf: str) -> str:
    return "UTC" if tf == "12h" else "America/Mexico_City"


def _patron_snapshot(prefijo: str) -> re.Pattern[str]:
    """Patrón de snapshots de un símbolo (incluye el formato legado `data_`)."""
    return re.compile(
        rf"^(?:data_\d{{6}}|{re.escape(prefijo)}_\d{{4}}_\d{{4}})_(?:5|15|720)\.csv$"
    )


def _limpiar_snapshots(salida_dir: Path, prefijo: str) -> list[str]:
    """Elimina los snapshots previos de los tres timeframes."""
    if not salida_dir.is_dir():
        return []
    patron = _patron_snapshot(prefijo)
    eliminados: list[str] = []
    for archivo in sorted(salida_dir.iterdir()):
        if not archivo.is_file() or not patron.match(archivo.name):
            continue
        try:
            archivo.unlink()
            eliminados.append(archivo.name)
            LOGGER.info("Snapshot previo eliminado: %s", archivo)
        except OSError as e:
            LOGGER.warning("No se pudo eliminar %s: %s", archivo, e)
    return eliminados


def minutos_timeframe(tf: str) -> int:
    if tf not in MINUTOS_POR_TF:
        raise ValueError(f"Timeframe sin equivalencia en minutos: {tf}")
    return MINUTOS_POR_TF[tf]


def nombre_snapshot(tf: str, ahora_ms: int, prefijo: str = "Bitcoin") -> str:
    fecha = datetime.fromtimestamp(ahora_ms / 1000, tz=ZONA_HORARIA)
    return f"{prefijo}_{fecha:%d%m}_{fecha:%H%M}_{minutos_timeframe(tf)}.csv"


def _escribir_atomico(df: pd.DataFrame, archivo: Path) -> int:
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_name(f".{archivo.name}.tmp")
    df.to_csv(temporal, index=False)
    os.replace(temporal, archivo)
    return archivo.stat().st_size


def exportar_archivo(
    archivo_origen: Path,
    archivo_salida: Path,
    tf: str,
    simbolo: str = SIMBOLO_EXPORTACION,
    incluir_vela_en_formacion: bool = False,
    ahora_ms: int | None = None,
) -> dict | None:
    if not archivo_origen.exists():
        LOGGER.warning("No existe el dataset de origen: %s", archivo_origen)
        return None

    limite = LIMITE_FILAS_POR_TF.get(tf)
    if limite is None:
        LOGGER.warning("Timeframe sin límite de filas definido: %s", tf)
        return None

    # Se piden dos filas extra para poder descartar la vela en formación.
    df = _leer_cola(archivo_origen, limite + 2)
    if df.empty:
        LOGGER.warning("Dataset vacío: %s", archivo_origen)
        return None

    if "open_time_ms" in df.columns:
        df = df.sort_values("open_time_ms")

    if not incluir_vela_en_formacion and "close_time_ms" in df.columns and ahora_ms is not None:
        ultimo_cierre = pd.to_numeric(df["close_time_ms"], errors="coerce").iloc[-1]
        if pd.notna(ultimo_cierre) and int(ultimo_cierre) > ahora_ms:
            df = df.iloc[:-1]

    # El endpoint de taker publica con un periodo de rezago: la última vela
    # cerrada puede no traerlo todavía. Se descartan solo las filas FINALES
    # incompletas; un hueco interior se conserva para que sea visible.
    if "taker_buy_sell_ratio" in df.columns and len(df):
        pendientes = df["taker_buy_sell_ratio"].isna().to_numpy()
        corte = len(pendientes)
        while corte > 0 and pendientes[corte - 1]:
            corte -= 1
        df = df.iloc[:corte]

    if df.empty:
        LOGGER.warning("Sin filas completas que exportar para %s: %s", tf, archivo_origen.name)
        return None

    df = df.tail(limite)
    df = _normalizar_fecha_local(df, tf)

    columnas = [c for c in COLUMNAS_COMPACTAS if c in df.columns]
    faltantes = [c for c in COLUMNAS_COMPACTAS if c not in df.columns]
    if faltantes:
        LOGGER.warning("Columnas ausentes en %s: %s", archivo_origen.name, ", ".join(faltantes))
    if not columnas:
        return None

    df = df[columnas]
    caracteres = _escribir_atomico(df, archivo_salida)
    LOGGER.info(
        "Snapshot %s %s: %s filas en %s -> %s",
        simbolo, tf, len(df), _nombre_zona(tf), archivo_salida,
    )
    return {
        "symbol": simbolo,
        "timeframe": tf,
        "filas": len(df),
        "columnas": len(columnas),
        "caracteres": caracteres,
        "archivo_salida": str(archivo_salida),
    }


def ejecutar_exportacion(
    data_dir: Path = Path("outputs/data"),
    out_dir: Path = Path("outputs"),
    timeframes: list[str] | None = None,
    simbolos: list[str] | None = None,
    incluir_vela_en_formacion: bool = False,
    ahora_ms: int | None = None,
) -> list[dict]:
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    timeframes = TIMEFRAMES_POR_DEFECTO if timeframes is None else timeframes
    simbolos = SIMBOLOS_EXPORTACION if simbolos is None else simbolos
    ahora_ms = int(time.time() * 1000) if ahora_ms is None else int(ahora_ms)

    resultados: list[dict] = []
    for simbolo in simbolos:
        prefijo = PREFIJOS_SNAPSHOT.get(simbolo)
        if prefijo is None:
            LOGGER.warning("Símbolo sin prefijo de snapshot configurado; se omite: %s", simbolo)
            continue
        origen_dir = data_dir / simbolo.lower() / "consolidado"
        salida_dir = out_dir / simbolo.lower()

        eliminados = _limpiar_snapshots(salida_dir, prefijo)
        LOGGER.info(
            "Limpieza de snapshots de %s: %s archivo(s) eliminado(s).",
            simbolo, len(eliminados),
        )

        if not origen_dir.is_dir():
            LOGGER.warning("No hay datos de %s en %s; no se genera snapshot.", simbolo, origen_dir)
            continue

        for tf in timeframes:
            archivo_origen = origen_dir / f"dataset_analisis_{tf}.csv"
            archivo_salida = salida_dir / nombre_snapshot(tf, ahora_ms, prefijo)
            stats = exportar_archivo(
                archivo_origen,
                archivo_salida,
                tf,
                simbolo=simbolo,
                incluir_vela_en_formacion=incluir_vela_en_formacion,
                ahora_ms=ahora_ms,
            )
            if stats is not None:
                resultados.append(stats)
    return resultados


def main() -> None:
    configurar_logger("binance_orquestador", PIPELINE_LOG)
    parser = argparse.ArgumentParser(description="Genera snapshots compactos por símbolo.")
    parser.add_argument("--data-dir", type=Path, default=Path("outputs/data"))
    parser.add_argument("--out-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--timeframes", nargs="+", default=TIMEFRAMES_POR_DEFECTO)
    parser.add_argument("--symbols", nargs="+", default=SIMBOLOS_EXPORTACION)
    parser.add_argument("--incluir-vela-en-formacion", action="store_true")
    args = parser.parse_args()
    ejecutar_exportacion(
        data_dir=args.data_dir,
        out_dir=args.out_dir,
        timeframes=args.timeframes,
        simbolos=args.symbols,
        incluir_vela_en_formacion=args.incluir_vela_en_formacion,
    )


if __name__ == "__main__":
    main()
