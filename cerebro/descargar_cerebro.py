"""cerebro/descargar_cerebro.py

Descarga cruda de cada fuente que usa el ETL, sin transformar nada: guarda el
JSON tal como lo devuelve Binance. Cada fuente tiene su carpeta y, dentro, un
archivo por timeframe.

    ./venv/bin/python cerebro/descargar_cerebro.py
    ./venv/bin/python cerebro/descargar_cerebro.py --desde "2026-11-23 07:00" --hasta "2026-11-23 09:00"
    ./venv/bin/python cerebro/descargar_cerebro.py --salida "cerebro 2" --desde ...

La ventana se interpreta en `--tz` (por defecto America/Mexico_City, la misma
zona que usa el snapshot de 5m/15m).
"""

from __future__ import annotations

import argparse
import json
import os
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

CEREBRO_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CEREBRO_DIR.parent
SALIDA_DEFAULT = CEREBRO_DIR

BASE_FAPI = "https://fapi.binance.com"
SIMBOLO = "BTCUSDT"
TIMEFRAMES = ["5m", "15m", "12h"]

# Las claves son las mismas que espera data_consolidator_03 (RENOMBRES_SENTIMIENTO),
# así el nombre de la carpeta sirve de identificador sin tabla de traducción.
ENDPOINTS_SENTIMIENTO = {
    "open_interest": "/futures/data/openInterestHist",
    "global_ls": "/futures/data/globalLongShortAccountRatio",
    "top_ls_accounts": "/futures/data/topLongShortAccountRatio",
    "top_ls_positions": "/futures/data/topLongShortPositionRatio",
    "taker_vol": "/futures/data/takerlongshortRatio",
}


def _get_con_reintentos(session: requests.Session, url: str, params: dict, headers: dict, intentos: int = 3):
    """GET con reintentos solo para errores transitorios (red, 429, 5xx)."""
    ultimo_error = None
    for intento in range(intentos):
        try:
            res = session.get(url, params=params, headers=headers, timeout=20)
        except requests.RequestException as e:
            ultimo_error = f"{type(e).__name__}: {e}"
            time.sleep(2 ** intento)
            continue
        if res.status_code in (418, 429) or res.status_code >= 500:
            ultimo_error = f"HTTP {res.status_code}: {res.text[:200]}"
            time.sleep(2 ** intento)
            continue
        return res
    print(f"  [fallo] {url} -> {ultimo_error}")
    return None


def _guardar(destino: Path, payload) -> int:
    destino.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(payload, indent=2, ensure_ascii=False)
    destino.write_text(texto + "\n", encoding="utf-8")
    return len(texto.encode("utf-8"))


def _resumen(payload) -> tuple[int, int | None, int | None]:
    """Cuenta de registros y rango de timestamps del payload crudo."""
    if not isinstance(payload, list) or not payload:
        return 0, None, None
    primero = payload[0]
    ultimo = payload[-1]
    if isinstance(primero, list):
        return len(payload), int(primero[0]), int(ultimo[0])
    for clave in ("timestamp", "fundingTime"):
        if clave in primero:
            return len(payload), int(primero[clave]), int(ultimo[clave])
    return len(payload), None, None


def _registrar(manifiesto: list, base: Path, fuente: str, tf: str | None, url: str, params: dict, res, payload, archivo: Path, bytes_: int):
    n, primero, ultimo = _resumen(payload)
    manifiesto.append({
        "fuente": fuente,
        "timeframe": tf,
        "url": url,
        "params": params,
        "http_status": None if res is None else res.status_code,
        "filas": n,
        "primer_timestamp_ms": primero,
        "ultimo_timestamp_ms": ultimo,
        "archivo": str(archivo.relative_to(base)),
        "bytes": bytes_,
    })


def main() -> int:
    parser = argparse.ArgumentParser(description="Descarga cruda JSON de todas las fuentes del ETL.")
    parser.add_argument("--desde", default="2026-11-17 05:00", help="Inicio de la ventana (hora local de --tz).")
    parser.add_argument("--hasta", default="2026-11-17 10:00", help="Fin de la ventana (hora local de --tz).")
    parser.add_argument("--tz", default="America/Mexico_City", help="Zona horaria de la ventana.")
    parser.add_argument("--symbol", default=SIMBOLO)
    parser.add_argument("--salida", default=None, help="Carpeta sandbox donde escribir raw/. Por defecto, la del script.")
    args = parser.parse_args()

    salida = Path(args.salida).expanduser().resolve() if args.salida else SALIDA_DEFAULT
    raw_dir = salida / "raw"

    zona = ZoneInfo(args.tz)
    desde = datetime.strptime(args.desde, "%Y-%m-%d %H:%M").replace(tzinfo=zona)
    hasta = datetime.strptime(args.hasta, "%Y-%m-%d %H:%M").replace(tzinfo=zona)
    desde_ms = int(desde.timestamp() * 1000)
    hasta_ms = int(hasta.timestamp() * 1000)

    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.getenv("BINANCE_API_KEY", "")
    headers = {"X-MBX-APIKEY": api_key} if api_key else {}
    session = requests.Session()

    manifiesto: list = []
    print(f"Ventana: {desde.isoformat()} -> {hasta.isoformat()}")
    print(f"UTC    : {desde.astimezone(ZoneInfo('UTC')).isoformat()} -> {hasta.astimezone(ZoneInfo('UTC')).isoformat()}")

    # --- Klines: formato original de Binance (lista de listas de 12 campos) ---
    for tf in TIMEFRAMES:
        params = {
            "symbol": args.symbol.upper(), "interval": tf,
            "startTime": desde_ms, "endTime": hasta_ms, "limit": 1500,
        }
        res = _get_con_reintentos(session, f"{BASE_FAPI}/fapi/v1/klines", params, headers)
        archivo = raw_dir / "klines" / f"{tf}.json"
        if res is None or res.status_code != 200:
            if res is not None:
                _guardar(archivo.with_suffix(".error.json"), res.text)
            print(f"  klines {tf}: sin datos (HTTP {None if res is None else res.status_code})")
            continue
        payload = res.json()
        bytes_ = _guardar(archivo, payload)
        _registrar(manifiesto, salida, "klines", tf, f"{BASE_FAPI}/fapi/v1/klines", params, res, payload, archivo, bytes_)
        print(f"  klines {tf}: {len(payload)} velas")
        time.sleep(0.2)

    # --- Funding: no depende del timeframe, se guarda una sola vez ---
    params = {"symbol": args.symbol.upper(), "startTime": desde_ms, "endTime": hasta_ms, "limit": 1000}
    res = _get_con_reintentos(session, f"{BASE_FAPI}/fapi/v1/fundingRate", params, headers)
    archivo = raw_dir / "funding" / "funding.json"
    if res is not None and res.status_code == 200:
        payload = res.json()
        bytes_ = _guardar(archivo, payload)
        _registrar(manifiesto, salida, "funding", None, f"{BASE_FAPI}/fapi/v1/fundingRate", params, res, payload, archivo, bytes_)
        print(f"  funding   : {len(payload)} pagos")
    else:
        if res is not None:
            _guardar(archivo.with_suffix(".error.json"), res.text)
        print(f"  funding   : sin datos (HTTP {None if res is None else res.status_code})")
    time.sleep(0.2)

    # --- Contexto de funding: pagos inmediatamente anteriores a la ventana ---
    # Sin esto la herencia (`merge_asof` backward) no tiene de dónde tomar la
    # tasa vigente al inicio y toda la columna quedaría vacía.
    params_contexto = {
        "symbol": args.symbol.upper(), "startTime": desde_ms - 86_400_000,
        "endTime": desde_ms, "limit": 1000,
    }
    res = _get_con_reintentos(session, f"{BASE_FAPI}/fapi/v1/fundingRate", params_contexto, headers)
    archivo = raw_dir / "funding" / "funding_contexto.json"
    if res is not None and res.status_code == 200:
        payload = res.json()
        bytes_ = _guardar(archivo, payload)
        _registrar(manifiesto, salida, "funding_contexto", None, f"{BASE_FAPI}/fapi/v1/fundingRate", params_contexto, res, payload, archivo, bytes_)
        print(f"  funding ctx: {len(payload)} pagos previos")
    else:
        if res is not None:
            _guardar(archivo.with_suffix(".error.json"), res.text)
        print(f"  funding ctx: sin datos (HTTP {None if res is None else res.status_code})")
    time.sleep(0.2)

    # --- Sentimiento: un archivo por fuente y timeframe ---
    for clave, ruta in ENDPOINTS_SENTIMIENTO.items():
        for tf in TIMEFRAMES:
            params = {
                "symbol": args.symbol.upper(), "period": tf,
                "startTime": desde_ms, "endTime": hasta_ms, "limit": 500,
            }
            res = _get_con_reintentos(session, f"{BASE_FAPI}{ruta}", params, headers)
            archivo = raw_dir / clave / f"{tf}.json"
            if res is not None and res.status_code == 200:
                payload = res.json()
                bytes_ = _guardar(archivo, payload)
                _registrar(manifiesto, salida, clave, tf, f"{BASE_FAPI}{ruta}", params, res, payload, archivo, bytes_)
                print(f"  {clave:16s} {tf:3s}: {len(payload)} registros")
            else:
                if res is not None:
                    _guardar(archivo.with_suffix(".error.json"), res.text)
                print(f"  {clave:16s} {tf:3s}: sin datos (HTTP {None if res is None else res.status_code})")
            time.sleep(0.2)

    resumen = {
        "symbol": args.symbol.upper(),
        "descargado_en": datetime.now(zona).isoformat(timespec="seconds"),
        "ventana": {
            "desde_local": desde.isoformat(),
            "hasta_local": hasta.isoformat(),
            "desde_utc": desde.astimezone(ZoneInfo("UTC")).isoformat(),
            "hasta_utc": hasta.astimezone(ZoneInfo("UTC")).isoformat(),
            "tz": args.tz,
            "desde_ms": desde_ms,
            "hasta_ms": hasta_ms,
        },
        "fuentes": sorted(manifiesto, key=lambda r: (r["fuente"], r["timeframe"] or "")),
    }
    ruta_manifiesto = raw_dir / "manifiesto.json"
    _guardar(ruta_manifiesto, resumen)
    print(f"\nManifiesto: {ruta_manifiesto.relative_to(PROJECT_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
