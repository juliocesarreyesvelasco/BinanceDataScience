"""ingestion_orchestrator_01.py: Sub-orquestador del pipeline de datos ETL."""

import gc
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from binance.client import Client
from dotenv import load_dotenv

import data_consolidator_03 as consolidator
import export_outputs_05 as export_outputs
import fetcher_02 as fetcher
from gui_progress_banner_0 import IngestionProgressBanner
from log_config_00 import logger_ingesta

# --- CONFIGURACIÓN GLOBAL ETL ---
PROJECT_ROOT = Path(os.path.dirname(os.path.abspath(__file__))).parent
DATA_DIR_DEFAULT = PROJECT_ROOT / "outputs" / "data"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"

PARES = ["BNBUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT", "BTCUSDT", "ZECUSDT"]
#PARES = ["BTCUSDT"]
TIMEFRAMES = ["5m", "15m", "12h"]
DIAS_LOTE_KLINES = {"5m": 30, "15m": 30, "12h": 180}
RETENCION_DIAS_SENTIMIENTO = 28
PUNTOS_POR_LOTE_SENTIMIENTO = 480
SOLAPE_PERIODOS_SENTIMIENTO = 2
UMBRAL_REPARACION_COMPLETA = 24
PAUSA_ENTRE_LOTES = 0.25
PAUSA_SEGUNDOS = 1
ANOS_HISTORIA = 3
# La historia ya consolidada no se recalcula: cada corrida reconstruye solo la
# cola reciente (klines + sentimiento + derivadas) y conserva el resto tal cual.
DIAS_RECONSTRUCCION_COLA = 5
# Inicio histórico fijo por timeframe (ISO 8601 UTC). Sustituye el cálculo de
# ANOS_HISTORIA para ese tf. Alinea la profundidad entre símbolos cuando un
# dataset nació con otra ventana: los maestros de 12h arrancan en 2023-05-20.
INICIO_HISTORICO = {"12h": "2023-05-20T12:00:00+00:00"}


def _obtener_klines_rango(client, symbol: str, tf: str, start_ms: int, end_ms: int, logger) -> list:
    todos = []
    paso = DIAS_LOTE_KLINES.get(tf, 30) * 86400000
    cursor = int(start_ms)
    while cursor < end_ms:
        fin = min(cursor + paso, int(end_ms))
        todos.extend(fetcher.obtener_klines_api(client, symbol, tf, cursor, fin, logger))
        if fin <= cursor:
            break
        cursor = fin
        time.sleep(PAUSA_SEGUNDOS)
    return todos


def _obtener_funding_rango(client, symbol: str, start_ms: int, end_ms: int, logger) -> list:
    todos = []
    paso = 300 * 86400000
    cursor = int(start_ms)
    while cursor < end_ms:
        fin = min(cursor + paso, int(end_ms))
        todos.extend(fetcher.obtener_funding_rates(client, symbol, cursor, fin, logger))
        if fin <= cursor:
            break
        cursor = fin
        time.sleep(PAUSA_SEGUNDOS)
    return todos


def _fusionar_rangos(rangos: list) -> list:
    if not rangos:
        return []
    ordenados = sorted((int(inicio), int(fin)) for inicio, fin in rangos)
    fusionados = [list(ordenados[0])]
    for inicio, fin in ordenados[1:]:
        if inicio <= fusionados[-1][1]:
            fusionados[-1][1] = max(fusionados[-1][1], fin)
        else:
            fusionados.append([inicio, fin])
    return [(int(inicio), int(fin)) for inicio, fin in fusionados]


def _inicio_dia_ms(ahora_utc: datetime) -> int:
    fecha_local = ahora_utc.astimezone(consolidator.ZONA_HORARIA).date()
    inicio_local = datetime(fecha_local.year, fecha_local.month, fecha_local.day, tzinfo=consolidator.ZONA_HORARIA)
    return int(inicio_local.timestamp() * 1000)


def _inicio_historico_ms(tf: str, ahora_utc: datetime) -> int:
    """Inicio de la ventana histórica de klines para un timeframe.

    Si el tf tiene fecha fija en INICIO_HISTORICO se usa esa; si no, se calcula
    con ANOS_HISTORIA. Así todos los símbolos comparten el mismo punto de
    partida y el backfill puede anteponer historia sin depender de la fecha
    en que se creó cada archivo.
    """
    fecha = INICIO_HISTORICO.get(tf)
    if fecha:
        return int(datetime.fromisoformat(fecha).timestamp() * 1000)
    return int((ahora_utc - timedelta(days=365 * ANOS_HISTORIA)).timestamp() * 1000)


def _requiere_reconciliacion(df_master, inicio_dia_ms: int) -> bool:
    if df_master is None or df_master.empty or "timestamp" not in df_master.columns:
        return True
    return int(df_master["timestamp"].max()) < inicio_dia_ms


def _planificar_rangos_sentimiento(symbol: str, tf: str, df_master, ahora_utc: datetime, inicio_dia_ms: int, logger):
    intervalo = consolidator.INTERVALO_MS[tf]
    ahora_ms = int(ahora_utc.timestamp() * 1000)
    piso = ahora_ms - RETENCION_DIAS_SENTIMIENTO * 86400000
    solape = SOLAPE_PERIODOS_SENTIMIENTO * intervalo

    if df_master is None or df_master.empty or "timestamp" not in df_master.columns:
        return [(piso, ahora_ms)], True

    ultimo = int(df_master["timestamp"].max())
    if ultimo < piso:
        logger.warning(f"[{symbol.upper()}] {tf}: maestro desactualizado (último {ultimo} < piso {piso}).")

    if _requiere_reconciliacion(df_master, inicio_dia_ms):
        return [(piso, ahora_ms)], True

    rangos = [(max(ultimo - solape, piso), ahora_ms)]
    for inicio_hueco, fin_hueco in consolidator.detectar_huecos_timestamps(df_master, tf, desde_ms=piso, hasta_ms=ahora_ms):
        if fin_hueco - inicio_hueco >= intervalo:
            rangos.append((inicio_hueco, fin_hueco))

    # Huecos parciales: la fila existe pero alguna columna quedó vacía.
    # `ultimo` es exclusivo para no re-pedir la vela en curso en cada corrida.
    parciales = consolidator.detectar_huecos_sentimiento(df_master, tf, desde_ms=piso, hasta_ms=ultimo)
    if len(parciales) > UMBRAL_REPARACION_COMPLETA:
        # Muchos huecos dispersos: sale más barato re-barrer la ventana completa
        # que pedir un lote por hueco.
        logger.info(
            f"[{symbol.upper()}] {tf}: {len(parciales)} huecos dispersos; "
            "reparación completa de la ventana de retención."
        )
        rangos.append((piso, ahora_ms))
    elif parciales:
        logger.info(f"[{symbol.upper()}] {tf}: {len(parciales)} rango(s) con columnas vacías a reparar.")
        rangos.extend(parciales)

    return _fusionar_rangos(rangos), False


# CORRECCIÓN: Ahora recibe api_key como argumento en vez de llamar a os.getenv
def _obtener_sentimiento(session: requests.Session, api_key: str, symbol: str, tf: str, rangos: list, logger):
    acumulado = {metrica: [] for metrica in consolidator.RENOMBRES_SENTIMIENTO}
    intervalo = consolidator.INTERVALO_MS[tf]
    lote_ms = PUNTOS_POR_LOTE_SENTIMIENTO * intervalo
    peticiones = 0
    for inicio_ms, fin_ms in rangos:
        cursor = int(inicio_ms)
        while cursor < int(fin_ms):
            fin = min(cursor + lote_ms, int(fin_ms))
            datos, intentos = fetcher.obtener_metricas_sentimiento(session, api_key, symbol, tf, cursor, fin, logger)
            peticiones += intentos
            for metrica, lista in datos.items():
                if metrica in acumulado:
                    acumulado[metrica].extend(lista)
            if fin <= cursor:
                break
            cursor = fin
            time.sleep(PAUSA_ENTRE_LOTES)
    return acumulado, peticiones


def ejecutar_pipeline(symbols: list = None, data_dir: Path = None, exportar: bool = True, logger=None) -> bool:
    load_dotenv()
    if logger is None:
        logger = logger_ingesta()
    API_KEY = os.getenv("BINANCE_API_KEY")
    API_SECRET = os.getenv("BINANCE_API_SECRET")

    if not API_KEY or not API_SECRET:
        logger.error("[ETL] Faltan credenciales BINANCE_API_KEY o BINANCE_API_SECRET en .env")
        return False

    inicio_pipeline = time.perf_counter()
    symbols = symbols or PARES
    base_data = Path(data_dir) if data_dir else DATA_DIR_DEFAULT
    base_data.mkdir(parents=True, exist_ok=True)
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

    # CÁLCULO DINÁMICO DE PASOS TOTALES (Parametrizable por símbolos y timeframes)
    # 1 paso funding + N pasos por timeframes + 1 paso final exportación
    total_steps = (len(symbols) * (1 + len(TIMEFRAMES))) + (1 if exportar else 0)
    progress_banner = IngestionProgressBanner(total_steps=total_steps)

    ahora_utc = datetime.now(timezone.utc)
    fecha_fin_ms = int(ahora_utc.timestamp() * 1000)
    fecha_inicio_global_ms = int((ahora_utc - timedelta(days=365 * ANOS_HISTORIA)).timestamp() * 1000)
    inicio_dia_ms = _inicio_dia_ms(ahora_utc)

    simbolos_procesados = []
    logger.info(
        "[ETL] Inicio de ingesta: pid=%s symbols=%s timeframes=%s data_dir=%s "
        "out_dir=%s exportar=%s ahora_utc=%s pasos=%d.",
        os.getpid(),
        symbols,
        TIMEFRAMES,
        base_data,
        OUTPUTS_DIR,
        exportar,
        ahora_utc.isoformat(timespec="seconds"),
        total_steps,
    )
    logger.info(
        "[ETL] Parámetros: pausa_lotes_s=%.2f pausa_segundos_s=%.2f "
        "dias_reconstruccion_cola=%d retencion_sentimiento_dias=%d "
        "umbral_reparacion_completa=%d.",
        PAUSA_ENTRE_LOTES,
        PAUSA_SEGUNDOS,
        DIAS_RECONSTRUCCION_COLA,
        RETENCION_DIAS_SENTIMIENTO,
        UMBRAL_REPARACION_COMPLETA,
    )

    try:
        client = Client(API_KEY, API_SECRET)
        with requests.Session() as session:
            for symbol in symbols:
                inicio_symbol = time.perf_counter()
                symbol_dir = base_data / symbol.lower()
                out_dir = symbol_dir / "consolidado"
                out_dir.mkdir(parents=True, exist_ok=True)

                bloqueos = sorted(out_dir.glob(".~lock.*#"))
                if bloqueos:
                    nombres = ", ".join(p.name for p in bloqueos)
                    logger.warning(
                        "[ETL] [%s] Omitido: archivos abiertos (%s).",
                        symbol.upper(),
                        nombres,
                    )
                    # Avanzamos los pasos de este símbolo omitido
                    progress_banner.update(f"Omitido {symbol.upper()} (bloqueado)", increment=1 + len(TIMEFRAMES))
                    continue

                fecha_procesamiento = datetime.now(consolidator.ZONA_HORARIA).isoformat(timespec="seconds")
                logger.info("=======================================================================")
                logger.info(f"CONSTRUYENDO DATASETS PARA: {symbol.upper()}")
                logger.info("=======================================================================")
                logger.info(
                    "[ETL] [%s] Inicio de ingesta: fecha_procesamiento=%s data_dir=%s.",
                    symbol.upper(),
                    fecha_procesamiento,
                    out_dir,
                )

                # Paso: Funding Rates
                progress_banner.update(f"[{symbol.upper()}] Actualizando Funding Rates...", increment=0)
                inicio_funding = time.perf_counter()
                df_fund_old = consolidator.cargar_funding_master(out_dir)
                desde_fund = int(df_fund_old["fundingTime"].max()) if not df_fund_old.empty else fecha_inicio_global_ms
                nuevos_fund = _obtener_funding_rango(client, symbol, desde_fund, fecha_fin_ms, logger)
                df_fund = consolidator.actualizar_master_funding(symbol, nuevos_fund, out_dir, logger, fecha_procesamiento)
                logger.info(
                    "[ETL] [%s] Funding completado: descargados=%d duracion_s=%.2f.",
                    symbol.upper(),
                    len(nuevos_fund),
                    time.perf_counter() - inicio_funding,
                )
                progress_banner.update(f"[{symbol.upper()}] Funding Rates completado.", increment=1)

                for tf in TIMEFRAMES:
                    inicio_tf = time.perf_counter()
                    progress_banner.update(f"[{symbol.upper()}] Procesando velas y sentimiento {tf}...", increment=0)
                    archivo_dataset = out_dir / f"dataset_analisis_{tf}.csv"
                    marcador_backfill = out_dir / f".reconstruir_dataset_{tf}"
                    df_dataset_prev = consolidator.cargar_estado_klines(archivo_dataset, conservar_todas=True)
                    filas_previas = len(df_dataset_prev)
                    inicio_historico_ms = _inicio_historico_ms(tf, ahora_utc)

                    # La historia ya consolidada no se toca: solo se recalcula la
                    # cola reciente. Si el dataset está vacío, no cubre el inicio
                    # histórico o hay un backfill de sentimiento pendiente, se
                    # reconstruye completo.
                    if df_dataset_prev.empty:
                        reconstruccion_completa = True
                        min_ms = None
                    else:
                        min_ms = int(df_dataset_prev["open_time_ms"].min())
                        reconstruccion_completa = min_ms > inicio_historico_ms + 86400000

                    reconstruir_por_backfill = marcador_backfill.exists()
                    reconstruir_dataset_completo = reconstruccion_completa or reconstruir_por_backfill

                    if reconstruir_dataset_completo:
                        df_hist = df_dataset_prev.iloc[0:0]
                        df_old_tail = df_dataset_prev
                        df_old = df_dataset_prev
                    else:
                        corte = int(
                            df_dataset_prev["open_time_ms"].to_numpy().searchsorted(
                                fecha_fin_ms - DIAS_RECONSTRUCCION_COLA * 86400000, side="left"
                            )
                        )
                        df_hist = df_dataset_prev.iloc[:corte]
                        df_old_tail = df_dataset_prev.iloc[corte:]
                        # Una vela previa para no perder un hueco justo en el borde.
                        df_old = df_dataset_prev.iloc[max(0, corte - 1):]

                    # La descarga de klines se limita a la cola salvo en la
                    # primera carga o cuando falta historia por cubrir.
                    inicio_reconstruccion_ms = (
                        inicio_historico_ms
                        if reconstruccion_completa
                        else fecha_fin_ms - DIAS_RECONSTRUCCION_COLA * 86400000
                    )

                    rangos_relleno = []
                    if df_dataset_prev.empty:
                        rangos = [(inicio_historico_ms, fecha_fin_ms)]
                    else:
                        max_ms = int(df_dataset_prev["open_time_ms"].max())
                        if reconstruccion_completa and min_ms > inicio_historico_ms + 86400000:
                            rangos_relleno.append((inicio_historico_ms, min_ms))
                        huecos = [
                            (inicio_hueco, fin_hueco)
                            for inicio_hueco, fin_hueco in consolidator.detectar_huecos(df_old, tf)
                            if inicio_hueco >= inicio_reconstruccion_ms and fin_hueco <= fecha_fin_ms
                        ]
                        rangos_relleno.extend(huecos)
                        rangos = list(rangos_relleno)
                        if fecha_fin_ms - max_ms > 60000:
                            rangos.append((max_ms, fecha_fin_ms))
                    hubo_relleno = bool(rangos_relleno)

                    nuevos = []
                    for inicio_ms, fin_ms in rangos:
                        nuevos.extend(_obtener_klines_rango(client, symbol, tf, inicio_ms, fin_ms, logger))

                    df_nuevos = consolidator.normalizar_klines(nuevos)
                    filas_nuevas = len(df_nuevos)
                    df_klines_tail = consolidator.combinar_klines(df_old_tail, df_nuevos)

                    df_sent_old = consolidator.cargar_master_sentimiento(out_dir, tf)
                    rangos_sent, recuperacion_sent = _planificar_rangos_sentimiento(symbol, tf, df_sent_old, ahora_utc, inicio_dia_ms, logger)
                    metricas, peticiones_sent = _obtener_sentimiento(session, API_KEY, symbol, tf, rangos_sent, logger)

                    df_sent, stats_sent = consolidator.actualizar_master_sentimiento(
                        symbol, tf, metricas, out_dir, logger, fecha_procesamiento, df_old=df_sent_old
                    )

                    if reconstruir_dataset_completo or df_sent.empty:
                        df_sent_tail = df_sent
                    else:
                        pos_sent = int(
                            df_sent["timestamp"].to_numpy().searchsorted(
                                inicio_reconstruccion_ms, side="left"
                            )
                        )
                        df_sent_tail = df_sent.iloc[pos_sent:]

                    df_dataset_tail = consolidator.construir_dataset(
                        symbol, df_klines_tail, df_sent_tail, df_fund, fecha_procesamiento
                    )

                    if df_dataset_tail.empty:
                        # Sin cola nueva: conservar el dataset anterior sin reescribirlo.
                        df_dataset = df_dataset_prev
                        escribio_dataset = False
                    else:
                        df_dataset = consolidator.concatenar_dataset(df_hist, df_dataset_tail)
                        escribio_dataset = True

                    if escribio_dataset and not df_dataset.empty:
                        _, uso_truncado = consolidator.guardar_dataset_incremental(
                            df_dataset, df_dataset_tail, out_dir, tf,
                            len(df_hist), filas_previas, logger=logger,
                        )
                        if uso_truncado:
                            logger.info(
                                f"[DATASET] {symbol} {tf}: cola reemplazada "
                                "con truncado+append (historia intacta)."
                            )
                        if reconstruir_por_backfill:
                            marcador_backfill.unlink(missing_ok=True)
                            logger.info(
                                f"[{symbol.upper()}] {tf}: backfill de sentimiento "
                                "propagado al dataset."
                            )
                        filas_incorporadas = max(0, len(df_dataset) - filas_previas)
                        filas_actualizadas = max(0, filas_nuevas - filas_incorporadas)
                        consolidator.auditar_dataset(
                            logger, symbol, tf, filas_previas, filas_nuevas, df_dataset,
                            incorporadas=filas_incorporadas,
                            actualizadas=filas_actualizadas,
                            hubo_relleno=hubo_relleno,
                        )

                    logger.info(
                        "[ETL] [%s] %s completado: filas_previas=%d filas_nuevas=%d "
                        "filas_dataset=%d escribio=%s reconstruccion_completa=%s "
                        "relleno=%s duracion_s=%.2f.",
                        symbol.upper(),
                        tf,
                        filas_previas,
                        filas_nuevas,
                        len(df_dataset),
                        escribio_dataset,
                        reconstruir_dataset_completo,
                        hubo_relleno,
                        time.perf_counter() - inicio_tf,
                    )

                    del (
                        df_dataset_prev, df_hist, df_old_tail, df_old, df_nuevos,
                        df_klines_tail, df_sent_old, df_sent, df_sent_tail,
                        df_dataset_tail, df_dataset,
                    )
                    gc.collect()

                    progress_banner.update(f"[{symbol.upper()}] Finalizado {tf}.", increment=1)

                if symbol not in simbolos_procesados:
                    simbolos_procesados.append(symbol)
                logger.info(
                    "[ETL] [%s] Ingesta finalizada: duracion_s=%.2f.",
                    symbol.upper(),
                    time.perf_counter() - inicio_symbol,
                )

                del df_fund_old, df_fund
                gc.collect()

        if exportar:
            progress_banner.update("Exportando snapshots compactos...", increment=0)
            try:
                logger.info(
                    "[ETL] Iniciando exportación de snapshots: out_dir=%s timeframes=%s.",
                    OUTPUTS_DIR,
                    TIMEFRAMES,
                )
                inicio_export = time.perf_counter()
                resultados = export_outputs.ejecutar_exportacion(
                    data_dir=base_data,
                    out_dir=OUTPUTS_DIR,
                    timeframes=TIMEFRAMES,
                    ahora_ms=int(datetime.now(timezone.utc).timestamp() * 1000),
                )
                duracion_export = time.perf_counter() - inicio_export
                creados = sum(1 for r in resultados if r.get("creado_desde_cero"))
                con_append = sum(
                    1
                    for r in resultados
                    if not r.get("creado_desde_cero")
                    and int(r.get("filas_agregadas", 0)) > 0
                )
                sin_filas_nuevas = sum(
                    1
                    for r in resultados
                    if not r.get("creado_desde_cero")
                    and int(r.get("filas_agregadas", 0)) == 0
                )
                con_recorte = sum(1 for r in resultados if r.get("con_recorte"))
                renombrados = sum(1 for r in resultados if r.get("renombrado"))
                filas_agregadas = sum(
                    int(r.get("filas_agregadas", 0)) for r in resultados
                )
                filas_eliminadas = sum(
                    int(r.get("filas_eliminadas", 0)) for r in resultados
                )
                filas_resultado = sum(
                    int(r.get("filas_resultado", 0)) for r in resultados
                )
                bytes_agregados = sum(
                    int(r.get("bytes_agregados", 0)) for r in resultados
                )
                bytes_reescritos = sum(
                    int(r.get("bytes_reescritos", 0)) for r in resultados
                )
                logger.info(
                    "[ETL] Exportación de snapshots finalizada: archivos=%d "
                    "creados=%d con_append=%d sin_filas_nuevas=%d con_recorte=%d "
                    "renombrados=%d filas_agregadas=%d filas_eliminadas=%d "
                    "filas_resultado=%d bytes_agregados=%d bytes_reescritos=%d "
                    "duracion_s=%.2f -> %s",
                    len(resultados),
                    creados,
                    con_append,
                    sin_filas_nuevas,
                    con_recorte,
                    renombrados,
                    filas_agregadas,
                    filas_eliminadas,
                    filas_resultado,
                    bytes_agregados,
                    bytes_reescritos,
                    duracion_export,
                    OUTPUTS_DIR,
                )
                progress_banner.update("Exportación finalizada.", increment=1)
            except Exception:
                logger.exception("[ETL] La exportación de snapshots falló.")
                return False

    except requests.exceptions.ConnectionError as e:
        # Sin red no se reintenta: se aborta la corrida con un mensaje legible
        # en lugar del traceback de urllib3/requests.
        logger.exception("[ETL] Sin conectividad con Binance; se aborta la corrida: %s", e)
        return False
    except Exception:
        logger.exception("[ETL] Error inesperado en el sub-orquestador de ingesta.")
        return False

    finally:
        # Cerrar siempre el banner gráfico al concluir la ingesta
        progress_banner.close()

    exito = len(simbolos_procesados) > 0
    logger.info(
        "[ETL] Fin de ingesta: procesados=%d/%d exito=%s duracion_s=%.2f.",
        len(simbolos_procesados),
        len(symbols),
        exito,
        time.perf_counter() - inicio_pipeline,
    )
    return exito
