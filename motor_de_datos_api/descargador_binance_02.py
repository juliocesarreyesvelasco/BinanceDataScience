import random
import time

import requests


class ErrorDescarga(RuntimeError):
    """Fallo técnico de una descarga, distinto de una respuesta vacía válida."""


MAX_INTENTOS_TRANSITORIOS = 3
ESPERA_BASE_REINTENTO_S = 2.0
ESPERA_MAX_REINTENTO_S = 60.0


def _estado_http(exc: Exception) -> int | None:
    """Extrae un código HTTP de excepciones de requests o python-binance."""
    valor = getattr(exc, "status_code", None)
    if isinstance(valor, int):
        return valor
    respuesta = getattr(exc, "response", None)
    valor = getattr(respuesta, "status_code", None)
    if isinstance(valor, int):
        return valor
    return None


def _es_error_transitorio(exc: Exception) -> bool:
    """True si conviene reintentar (red, timeout, 429/418 o 5xx)."""
    if isinstance(
        exc,
        (
            requests.exceptions.Timeout,
            requests.exceptions.ConnectionError,
            requests.exceptions.ChunkedEncodingError,
            ConnectionError,
            TimeoutError,
        ),
    ):
        return True
    if _estado_http(exc) in (418, 429, 500, 502, 503, 504):
        return True
    texto = str(exc).lower()
    return any(
        token in texto
        for token in (
            "429",
            "418",
            "502",
            "503",
            "504",
            "timed out",
            "timeout",
            "connection reset",
            "connection aborted",
            "temporarily unavailable",
        )
    )


def _pausa_reintento(intento: int, exc: Exception) -> float:
    """Backoff exponencial con jitter; respeta Retry-After si viene en la respuesta."""
    pausa = None
    respuesta = getattr(exc, "response", None)
    headers = getattr(respuesta, "headers", None) or {}
    retry_after = headers.get("Retry-After") or headers.get("retry-after")
    if retry_after is not None:
        try:
            pausa = float(retry_after)
        except (TypeError, ValueError):
            pausa = None
    if pausa is None:
        pausa = ESPERA_BASE_REINTENTO_S * (2 ** (intento - 1))
    pausa = max(0.0, min(ESPERA_MAX_REINTENTO_S, pausa))
    return pausa + random.uniform(0.0, min(1.0, max(0.2, pausa * 0.1)))


def _con_reintentos(descripcion: str, funcion, logger):
    """Ejecuta `funcion` reintentando solo errores transitorios."""
    for intento in range(1, MAX_INTENTOS_TRANSITORIOS + 1):
        try:
            return funcion()
        except Exception as exc:  # noqa: BLE001 - se clasifica abajo
            if not _es_error_transitorio(exc) or intento >= MAX_INTENTOS_TRANSITORIOS:
                raise
            pausa = _pausa_reintento(intento, exc)
            logger.warning(
                "[fetcher] %s: error transitorio (%s); reintento %d/%d en %.1f s.",
                descripcion,
                exc,
                intento,
                MAX_INTENTOS_TRANSITORIOS,
                pausa,
            )
            time.sleep(pausa)


def obtener_klines_api(client, symbol: str, tf: str, start_ms: int, end_ms: int, logger) -> list:
    try:
        klines = _con_reintentos(
            f"klines {symbol.upper()} {tf} {start_ms}-{end_ms}",
            lambda: client.futures_historical_klines(
                symbol=symbol,
                interval=tf,
                start_str=start_ms,
                end_str=end_ms,
            ),
            logger,
        )
        return [{
            "open_time_ms": k[0],
            "open": k[1],
            "high": k[2],
            "low": k[3],
            "close": k[4],
            "volume": k[5],
            "close_time_ms": k[6],
            "quote_asset_volume": k[7],
            "number_of_trades": k[8],
            "taker_buy_base_asset_volume": k[9],
            "taker_buy_quote_asset_volume": k[10],
        } for k in klines]
    except ErrorDescarga:
        raise
    except Exception as e:
        raise ErrorDescarga(f"klines {symbol.upper()} {tf} {start_ms}-{end_ms}: {e}") from e


def obtener_funding_rates(client, symbol: str, start_ms: int, end_ms: int, logger) -> list:
    try:
        data = _con_reintentos(
            f"funding {symbol.upper()} {start_ms}-{end_ms}",
            lambda: client.futures_funding_rate(
                symbol=symbol, startTime=start_ms, endTime=end_ms, limit=1000
            ),
            logger,
        )
        return data or []
    except ErrorDescarga:
        raise
    except Exception as e:
        raise ErrorDescarga(
            f"funding {symbol.upper()} {start_ms}-{end_ms}: {e}"
        ) from e


def _get_sentimiento_con_reintentos(
    session: requests.Session,
    url: str,
    params: dict,
    headers: dict,
    logger,
    max_intentos: int = 3,
) -> requests.Response | None:
    espera = 1
    ultima_respuesta = None
    for intento in range(1, max_intentos + 1):
        try:
            res = session.get(url, params=params, headers=headers, timeout=10)
            ultima_respuesta = res
            if res.status_code == 200:
                return res
            # 418/429 por rate limit y 5xx transitorios se reintentan.
            transitorio = res.status_code in (408, 418, 429) or (
                500 <= res.status_code <= 599
            )
            if transitorio:
                try:
                    pausa = float(res.headers.get("Retry-After", espera))
                except (TypeError, ValueError):
                    pausa = espera
                pausa = max(0.0, min(ESPERA_MAX_REINTENTO_S, pausa))
                logger.warning(
                    f"[api_rest_sentimiento] HTTP {res.status_code}. "
                    f"Reintento {intento}/{max_intentos} en {pausa}s"
                )
                if intento < max_intentos:
                    time.sleep(pausa)
                espera *= 2
                continue
            return res
        except Exception as e:
            logger.error(
                f"[api_rest_sentimiento] Error: {e}. "
                f"Reintento {intento}/{max_intentos}"
            )
            if intento < max_intentos:
                time.sleep(espera)
                espera *= 2
    return ultima_respuesta


def obtener_metricas_sentimiento_detallado(
    session: requests.Session,
    api_key: str,
    symbol: str,
    tf: str,
    start_ms: int,
    end_ms: int,
    logger,
) -> tuple[dict, dict[str, str]]:
    """Descarga las métricas de sentimiento y reporta las que fallaron."""
    metricas = {
        "open_interest": [],
        "global_ls": [],
        "top_ls_accounts": [],
        "top_ls_positions": [],
        "taker_vol": [],
    }
    fallos: dict[str, str] = {}
    headers = {"X-MBX-APIKEY": api_key} if api_key else {}
    endpoints = {
        "open_interest": "https://fapi.binance.com/futures/data/openInterestHist",
        "global_ls": "https://fapi.binance.com/futures/data/globalLongShortAccountRatio",
        "top_ls_accounts": "https://fapi.binance.com/futures/data/topLongShortAccountRatio",
        "top_ls_positions": "https://fapi.binance.com/futures/data/topLongShortPositionRatio",
        "taker_vol": "https://fapi.binance.com/futures/data/takerlongshortRatio",
    }
    params = {
        "symbol": symbol.upper(),
        "period": tf,
        "startTime": start_ms,
        "endTime": end_ms,
        "limit": 500,
    }
    for clave, url in endpoints.items():
        res = _get_sentimiento_con_reintentos(session, url, params, headers, logger)
        if res is None:
            fallos[clave] = "sin respuesta tras reintentos"
            continue
        if res.status_code == 200:
            try:
                data = res.json()
            except ValueError:
                fallos[clave] = "respuesta no JSON"
                logger.error(f"[api_rest_sentimiento] {clave} respuesta no JSON")
                continue
            if isinstance(data, list):
                metricas[clave] = data
            else:
                fallos[clave] = "respuesta no es lista"
                logger.warning(
                    f"[api_rest_sentimiento] {clave} respuesta inesperada "
                    f"({type(data).__name__})"
                )
        else:
            fallos[clave] = f"HTTP {res.status_code}"
            # Un 400 suele significar rango inválido o fuera de retención: debe quedar en el log.
            logger.warning(
                f"[api_rest_sentimiento] {clave} HTTP {res.status_code} "
                f"({url.split('/')[-1]} {symbol.upper()} {tf} {start_ms}-{end_ms}): "
                f"{res.text[:300]}"
            )

    return metricas, fallos
