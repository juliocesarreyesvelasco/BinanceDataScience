"""cerebro/construir_malla.py

Toma los JSON crudos de `cerebro/raw/` y les aplica los módulos reales del ETL
(`data_consolidator_03`) para reconstruir la malla final de cada timeframe:

    raw JSON -> normalizador -> maestros -> construir_dataset -> malla

No reimplementa la lógica: solo adapta el JSON original al formato que ya
esperan las funciones del pipeline. Al final compara la malla contra el dataset
que produjo el ETL real, para que se vea si el camino crudo reproduce el mismo
resultado.

    ./venv/bin/python cerebro/construir_malla.py
    ./venv/bin/python cerebro/construir_malla.py --salida "cerebro 2"
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

CEREBRO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CEREBRO_DIR.parent
SALIDA_DEFAULT = CEREBRO_DIR

sys.path.insert(0, str(PROJECT_ROOT / "data_ingestion"))

import data_consolidator_03 as consolidator  # noqa: E402
import export_outputs_05 as export_outputs  # noqa: E402

LOGGER = logging.getLogger("cerebro.malla")
SIMBOLO = "BTCUSDT"
TIMEFRAMES = ["5m", "15m", "12h"]

# Los 11 campos que usa el ETL. Binance devuelve 12; el último es de relleno.
CAMPOS_KLINES = [
    "open_time_ms", "open", "high", "low", "close", "volume",
    "close_time_ms", "quote_asset_volume", "number_of_trades",
    "taker_buy_base_asset_volume", "taker_buy_quote_asset_volume",
]

COLUMNAS_COMPARACION = [
    "close", "quote_asset_volume", "taker_buy_quote_asset_volume",
    "delta_vol_total_usd", "oi_value_usd", "global_ls_ratio",
    "top_accounts_ratio", "top_positions_ratio", "concentracion",
    "taker_buy_sell_ratio", "fundingRate",
]


def _leer_json(raw_dir: Path, fuente: str, archivo: str) -> list:
    ruta = raw_dir / fuente / archivo
    if not ruta.exists():
        LOGGER.warning("Falta el JSON crudo: %s", ruta)
        return []
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    return datos if isinstance(datos, list) else []


def _klines_crudos_a_dicts(filas: list) -> list:
    """Adapta la lista de listas de Binance al dict que usa `normalizar_klines`."""
    return [dict(zip(CAMPOS_KLINES, fila[:11])) for fila in filas]


def _metricas_crudas(raw_dir: Path, tf: str) -> dict:
    return {clave: _leer_json(raw_dir, clave, f"{tf}.json") for clave in consolidator.RENOMBRES_SENTIMIENTO}


def _funding_crudo(raw_dir: Path) -> list:
    pagos = _leer_json(raw_dir, "funding", "funding_contexto.json") + _leer_json(raw_dir, "funding", "funding.json")
    vistos, unicos = set(), []
    for pago in pagos:
        clave = pago.get("fundingTime")
        if clave in vistos:
            continue
        vistos.add(clave)
        unicos.append(pago)
    return sorted(unicos, key=lambda p: int(p["fundingTime"]))


def _nulos(df: pd.DataFrame) -> dict:
    return {c: int(df[c].isna().sum()) for c in df.columns if df[c].isna().any()}


def _comparar_con_etl(df_malla: pd.DataFrame, tf: str, filas: int) -> dict:
    """Contrasta la malla cruda contra el dataset que generó el ETL real."""
    archivo = PROJECT_ROOT / "outputs" / "data" / "btcusdt" / "consolidado" / f"dataset_analisis_{tf}.csv"
    if not archivo.exists():
        return {"disponible": False}
    etl = export_outputs._leer_cola(archivo, filas=filas)
    if etl.empty or "open_time_ms" not in etl.columns:
        return {"disponible": False}

    columnas = ["open_time_ms"] + [c for c in COLUMNAS_COMPARACION if c in etl.columns and c in df_malla.columns]
    comun = pd.merge(
        df_malla[columnas], etl[columnas],
        on="open_time_ms", suffixes=("_cerebro", "_etl"), how="inner",
    )
    resultado = {"disponible": True, "velas_en_comun": len(comun), "columnas": {}}
    for col in columnas[1:]:
        a, b = comun[f"{col}_cerebro"], comun[f"{col}_etl"]
        ambas = a.notna() & b.notna()
        if not ambas.any():
            resultado["columnas"][col] = {"comparables": 0}
            continue
        diferencia = (a[ambas] - b[ambas]).abs()
        resultado["columnas"][col] = {
            "comparables": int(ambas.sum()),
            "max_abs_diff": float(diferencia.max()),
        }
    return resultado


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description="Reconstruye la malla desde los JSON crudos.")
    parser.add_argument("--salida", default=None, help="Carpeta sandbox con raw/. Por defecto, la del script.")
    args = parser.parse_args()

    salida = Path(args.salida).expanduser().resolve() if args.salida else SALIDA_DEFAULT
    raw_dir = salida / "raw"
    mallas_dir = salida / "mallas"
    consolidado_dir = mallas_dir / "consolidado"

    if not raw_dir.is_dir():
        LOGGER.error("No existe %s. Ejecuta primero descargar_cerebro.py", raw_dir)
        return 1

    manifiesto = {}
    ruta_manifiesto = raw_dir / "manifiesto.json"
    if ruta_manifiesto.exists():
        manifiesto = json.loads(ruta_manifiesto.read_text(encoding="utf-8"))

    if mallas_dir.exists():
        shutil.rmtree(mallas_dir)
    consolidado_dir.mkdir(parents=True, exist_ok=True)

    fecha_procesamiento = datetime.now(consolidator.ZONA_HORARIA).isoformat(timespec="seconds")

    # El funding no depende del timeframe: se construye una sola vez.
    df_fund = consolidator.actualizar_master_funding(
        SIMBOLO, _funding_crudo(raw_dir), consolidado_dir, LOGGER, fecha_procesamiento
    )
    LOGGER.info("[funding] maestro con %d pagos", len(df_fund))

    informe = {
        "generado_en": fecha_procesamiento,
        "ventana": manifiesto.get("ventana", {}),
        "fuentes_crudas": manifiesto.get("fuentes", []),
        "funding_pagos": int(len(df_fund)),
        "timeframes": {},
    }

    for tf in TIMEFRAMES:
        klines_crudos = _leer_json(raw_dir, "klines", f"{tf}.json")
        df_klines = consolidator.normalizar_klines(_klines_crudos_a_dicts(klines_crudos))
        if df_klines.empty:
            LOGGER.warning("[%s] sin klines: la ventana no contiene el inicio de ninguna vela", tf)
            informe["timeframes"][tf] = {
                "klines_crudas": len(klines_crudos),
                "klines_normalizadas": 0,
                "motivo": "la ventana no contiene la apertura de ninguna vela de este timeframe",
            }
            continue

        df_sent, stats_sent = consolidator.actualizar_master_sentimiento(
            SIMBOLO, tf, _metricas_crudas(raw_dir, tf), consolidado_dir, LOGGER, fecha_procesamiento
        )

        df_dataset = consolidator.construir_dataset(
            SIMBOLO, df_klines, df_sent, df_fund, fecha_procesamiento
        )
        ruta_dataset = consolidator.guardar_dataset(df_dataset, mallas_dir, tf)

        # Misma proyección de 18 columnas y misma zona horaria que el snapshot.
        columnas = [c for c in export_outputs.COLUMNAS_COMPACTAS if c in df_dataset.columns]
        df_malla = export_outputs._normalizar_fecha_local(df_dataset, tf)[columnas].copy()
        ruta_malla = mallas_dir / f"malla_{tf}.csv"
        df_malla.to_csv(ruta_malla, index=False)

        LOGGER.info(
            "[%s] klines=%d sentimiento=%d dataset=%d -> %s",
            tf, len(df_klines), len(df_sent), len(df_dataset), ruta_malla.relative_to(PROJECT_ROOT),
        )
        LOGGER.info(
            "[%s] vacios relevantes: %s", tf, _nulos(df_malla) or "ninguno",
        )

        informe["timeframes"][tf] = {
            "klines_crudas": len(klines_crudos),
            "klines_normalizadas": len(df_klines),
            "sentimiento_filas": len(df_sent),
            "sentimiento_nuevas": stats_sent.get("nuevos_reales"),
            "sentimiento_actualizadas": stats_sent.get("actualizados"),
            "dataset_filas": len(df_dataset),
            "dataset_columnas": len(df_dataset.columns),
            "malla_archivo": str(ruta_malla.relative_to(PROJECT_ROOT)),
            "dataset_archivo": str(ruta_dataset.relative_to(PROJECT_ROOT)),
            "vacios_en_malla": _nulos(df_malla),
            "comparacion_etl": _comparar_con_etl(df_dataset, tf, filas=400),
        }

    ruta_informe = mallas_dir / "informe.json"
    ruta_informe.write_text(json.dumps(informe, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    LOGGER.info("Informe: %s", ruta_informe.relative_to(PROJECT_ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
