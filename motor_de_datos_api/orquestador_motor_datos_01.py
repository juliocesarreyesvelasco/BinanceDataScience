"""orquestador_motor_datos_01.py: Sub-orquestador del pipeline de datos ETL."""

import gc
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from binance.client import Client
from dotenv import load_dotenv

import almacenamiento_csv_04 as storage
import consolidador_datos_03 as consolidator
import exportador_snapshots_05 as export_outputs
import descargador_binance_02 as fetcher
from banner_progreso_gui_00 import IngestionProgressBanner
from configuracion_logs_00 import logger_ingesta
from configuracion_timeframes_00 import (
    ANOS_HISTORIA,
    DIAS_LOTE_KLINES,
    DIAS_RECONSTRUCCION_COLA,
    INICIO_HISTORICO,
    INTERVALO_MS,
    RETENCION_DIAS_SENTIMIENTO,
    TIMEFRAMES,
)

# --- CONFIGURACIÓN GLOBAL ETL ---
PROJECT_ROOT = Path(os.path.dirname(os.path.abspath(__file__))).parent
DATA_DIR_DEFAULT = PROJECT_ROOT / "outputs" / "data"
OUTPUTS_DIR = PROJECT_ROOT / "outputs"

# BTC primero: es el símbolo que necesita Gemini y no debe quedar al final si
# otro par falla o se omite.
PARES = ["BTCUSDT", "BNBUSDT", "ETHUSDT", "XRPUSDT", "SOLUSDT", "ZECUSDT"]
PUNTOS_POR_LOTE_SENTIMIENTO = 480
SOLAPE_PERIODOS_SENTIMIENTO = 2
UMBRAL_REPARACION_COMPLETA = 24
PAUSA_ENTRE_LOTES = 0.25
PAUSA_SEGUNDOS = 1
ESPERA_REINTENTO_VACIO = 60
# Días extra de funding para que `merge_asof` tenga el pago previo al inicio
# de la cola reconstruida.
DIAS_MARGEN_FUNDING = 2


def _resolver_out_dir(base_data: Path) -> Path:
    """Directorio de salida de snapshots derivado de `base_data`.

    Con el data_dir por defecto (`outputs/data`) los snapshots van a
    `outputs/` (su padre). Con un `--data-dir` alternativo se usa el padre del
    mismo, de modo que nunca se sobrescriben los snapshots de producción.
    """
    base_resuelta = Path(base_data).resolve()
    if base_resuelta == DATA_DIR_DEFAULT.resolve():
        return OUTPUTS_DIR
    return base_resuelta.parent


@dataclass
class ResultadoIngesta:
    """Resultado estructurado de una corrida del suborquestador ETL."""

    simbolos_procesados: list[str] = field(default_factory=list)
    fallos: dict[str, str] = field(default_factory=dict)
    sentimiento_incompleto: list[str] = field(default_factory=list)
    exportacion_solicitada: bool = False
    exportacion_ok: bool = False

    @property
    def exito(self) -> bool:
        if not self.simbolos_procesados:
            return False
        if self.exportacion_solicitada and not self.exportacion_ok:
            return False
        return True

    @property
    def completo(self) -> bool:
        return self.exito and not self.fallos and not self.sentimiento_incompleto

    def __bool__(self) -> bool:
        return self.exito


def _descargar_con_reintento(
    descripcion: str,
    descarga,
    logger,
    *,
    permitir_vacio: bool = False,
    reintentar_vacio: bool = True,
) -> list:
    """Ejecuta `descarga`; una respuesta vacía es fallo salvo excepción explícita.

    Reintenta una vez tras 60 s (por defecto). Si ambos intentos responden
    vacíos, lanza `ErrorDescarga` para que el símbolo no se marque como
    procesado. `permitir_vacio=True` se usa solo para tramos históricos previos
    al inicio real del exchange (p. ej. antes del listado del símbolo).
    """
    datos = descarga()
    if datos:
        return datos
    if permitir_vacio and not reintentar_vacio:
        logger.debug("%s: respuesta vacía permitida en tramo histórico.", descripcion)
        return []

    logger.warning(
        "%s: respuesta vacía; reintento en %d s.",
        descripcion,
        ESPERA_REINTENTO_VACIO,
    )
    time.sleep(ESPERA_REINTENTO_VACIO)
    datos = descarga()
    if datos:
        return datos
    if permitir_vacio:
        logger.debug("%s: sigue vacío en tramo histórico permitido.", descripcion)
        return []
    raise fetcher.ErrorDescarga(
        f"{descripcion}: la API respondió vacío tras el reintento."
    )


def _obtener_klines_rango(
    client,
    symbol: str,
    tf: str,
    start_ms: int,
    end_ms: int,
    logger,
    *,
    permitir_vacios_iniciales: bool = False,
) -> list:
    todos = []
    paso = DIAS_LOTE_KLINES[tf] * 86400000
    cursor = int(start_ms)
    while cursor < int(end_ms):
        fin = min(cursor + paso, int(end_ms))
        descripcion = f"klines {symbol.upper()} {tf} {cursor}-{fin}"
        # Antes de encontrar la primera vela real de un símbolo listado más
        # tarde, los lotes vacíos son válidos y no se reintentan 60 s.
        permitir = permitir_vacios_iniciales and not todos
        todos.extend(
            _descargar_con_reintento(
                descripcion,
                lambda cursor=cursor, fin=fin: fetcher.obtener_klines_api(
                    client, symbol, tf, cursor, fin, logger
                ),
                logger,
                permitir_vacio=permitir,
                reintentar_vacio=not permitir,
            )
        )
        cursor = fin
        if cursor < int(end_ms):
            time.sleep(PAUSA_SEGUNDOS)
    if permitir_vacios_iniciales and not todos:
        raise fetcher.ErrorDescarga(
            f"klines {symbol.upper()} {tf} {start_ms}-{end_ms}: sin datos en el rango."
        )
    return todos


def _obtener_funding_rango(
    client,
    symbol: str,
    start_ms: int,
    end_ms: int,
    logger,
    *,
    permitir_vacios_iniciales: bool = False,
) -> list:
    todos = []
    paso = 300 * 86400000
    cursor = int(start_ms)
    while cursor < int(end_ms):
        fin = min(cursor + paso, int(end_ms))
        descripcion = f"funding {symbol.upper()} {cursor}-{fin}"
        permitir = permitir_vacios_iniciales and not todos
        todos.extend(
            _descargar_con_reintento(
                descripcion,
                lambda cursor=cursor, fin=fin: fetcher.obtener_funding_rates(
                    client, symbol, cursor, fin, logger
                ),
                logger,
                permitir_vacio=permitir,
                reintentar_vacio=not permitir,
            )
        )
        cursor = fin
        if cursor < int(end_ms):
            time.sleep(PAUSA_SEGUNDOS)
    if not todos:
        raise fetcher.ErrorDescarga(
            f"funding {symbol.upper()} {start_ms}-{end_ms}: sin datos en el rango."
        )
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


def _requiere_reconciliacion(df_sentimiento, inicio_dia_ms: int) -> bool:
    if df_sentimiento is None or df_sentimiento.empty or "timestamp" not in df_sentimiento.columns:
        return True
    return int(df_sentimiento["timestamp"].max()) < inicio_dia_ms


def _planificar_rangos_sentimiento(
    symbol: str,
    tf: str,
    df_sentimiento,
    ahora_utc: datetime,
    inicio_dia_ms: int,
    logger,
    *,
    dias_ventana: int = DIAS_RECONSTRUCCION_COLA,
):
    intervalo = INTERVALO_MS[tf]
    ahora_ms = int(ahora_utc.timestamp() * 1000)
    piso = ahora_ms - int(dias_ventana) * 86400000
    solape = SOLAPE_PERIODOS_SENTIMIENTO * intervalo
    # Solo se consideran velas cerradas para detectar/reparar huecos parciales.
    limite_cerrado_ms = (ahora_ms // intervalo) * intervalo

    if df_sentimiento is None or df_sentimiento.empty or "timestamp" not in df_sentimiento.columns:
        return [(piso, ahora_ms)]

    ultimo = int(df_sentimiento["timestamp"].max())
    if ultimo < piso:
        logger.warning(f"[{symbol.upper()}] {tf}: sentimiento desactualizado (último {ultimo} < piso {piso}).")

    if _requiere_reconciliacion(df_sentimiento, inicio_dia_ms):
        return [(piso, ahora_ms)]

    rangos = [(max(ultimo - solape, piso), ahora_ms)]
    for inicio_hueco, fin_hueco in consolidator.detectar_huecos_timestamps(df_sentimiento, tf, desde_ms=piso, hasta_ms=ahora_ms):
        if fin_hueco - inicio_hueco >= intervalo:
            rangos.append((inicio_hueco, fin_hueco))

    # Huecos parciales en velas ya cerradas (incluye la última cerrada): si
    # una métrica falló, se reintenta y repara en la siguiente corrida.
    parciales = consolidator.detectar_huecos_sentimiento(
        df_sentimiento, tf, desde_ms=piso, hasta_ms=limite_cerrado_ms
    )
    if len(parciales) > UMBRAL_REPARACION_COMPLETA:
        logger.debug(
            f"[{symbol.upper()}] {tf}: {len(parciales)} huecos dispersos; "
            "reparación completa de la ventana reciente."
        )
        rangos.append((piso, ahora_ms))
    elif parciales:
        logger.debug(f"[{symbol.upper()}] {tf}: {len(parciales)} rango(s) con columnas vacías a reparar.")
        rangos.extend(parciales)

    return _fusionar_rangos(rangos)


# CORRECCIÓN: Ahora recibe api_key como argumento en vez de llamar a os.getenv
def _obtener_sentimiento(
    session: requests.Session,
    api_key: str,
    symbol: str,
    tf: str,
    rangos: list,
    logger,
) -> tuple[dict, dict[str, str]]:
    acumulado = {metrica: [] for metrica in consolidator.RENOMBRES_SENTIMIENTO}
    fallos: dict[str, str] = {}
    lote_ms = PUNTOS_POR_LOTE_SENTIMIENTO * INTERVALO_MS[tf]
    for inicio_ms, fin_ms in rangos:
        cursor = int(inicio_ms)
        while cursor < int(fin_ms):
            fin = min(cursor + lote_ms, int(fin_ms))
            datos, fallos_lote = fetcher.obtener_metricas_sentimiento_detallado(
                session, api_key, symbol, tf, cursor, fin, logger
            )
            for metrica, lista in datos.items():
                if metrica in acumulado:
                    acumulado[metrica].extend(lista)
            for metrica, motivo in (fallos_lote or {}).items():
                fallos.setdefault(metrica, motivo)
            cursor = fin
            if cursor < int(fin_ms):
                time.sleep(PAUSA_ENTRE_LOTES)
    return acumulado, fallos


def ejecutar_pipeline(symbols: list = None, data_dir: Path = None, exportar: bool = True, logger=None) -> ResultadoIngesta:
    load_dotenv(PROJECT_ROOT / ".env")
    if logger is None:
        logger = logger_ingesta()
    resultado = ResultadoIngesta(exportacion_solicitada=bool(exportar))
    API_KEY = os.getenv("BINANCE_API_KEY")
    API_SECRET = os.getenv("BINANCE_API_SECRET")

    if not API_KEY or not API_SECRET:
        logger.error("[ETL] Faltan credenciales BINANCE_API_KEY o BINANCE_API_SECRET en .env")
        resultado.fallos["__credenciales__"] = "faltan credenciales de Binance"
        return resultado

    if symbols is None:
        symbols = list(PARES)
    else:
        if not isinstance(symbols, (list, tuple)) or not symbols:
            logger.error("[ETL] Lista de símbolos vacía o inválida; no se procesa nada.")
            resultado.fallos["__simbolos__"] = "lista de símbolos vacía o inválida"
            return resultado
        permitidos = set(PARES)
        normalizados: list[str] = []
        for simbolo in symbols:
            if not isinstance(simbolo, str) or not simbolo.strip():
                logger.error("[ETL] Símbolo inválido en la lista: %r", simbolo)
                resultado.fallos["__simbolos__"] = f"símbolo inválido: {simbolo!r}"
                return resultado
            normalizado = simbolo.strip().upper()
            if normalizado not in permitidos:
                logger.error(
                    "[ETL] Símbolo no permitido: %r. Permitidos: %s.",
                    simbolo,
                    ", ".join(PARES),
                )
                resultado.fallos["__simbolos__"] = f"símbolo no permitido: {simbolo!r}"
                return resultado
            if normalizado not in normalizados:
                normalizados.append(normalizado)
        symbols = normalizados

    inicio_pipeline = time.perf_counter()
    base_data = Path(data_dir) if data_dir else DATA_DIR_DEFAULT
    base_data.mkdir(parents=True, exist_ok=True)
    out_dir_snapshots = _resolver_out_dir(base_data)
    out_dir_snapshots.mkdir(parents=True, exist_ok=True)

    try:
        eliminados = storage.limpiar_temporales_huerfanos(out_dir_snapshots)
        if base_data.resolve() != out_dir_snapshots.resolve():
            eliminados += storage.limpiar_temporales_huerfanos(base_data)
        if eliminados:
            logger.info("[ETL] Temporales huérfanos eliminados: %d.", eliminados)
    except Exception:
        logger.debug("[ETL] No se pudieron limpiar temporales huérfanos.", exc_info=True)

    # CÁLCULO DINÁMICO DE PASOS TOTALES (Parametrizable por símbolos y timeframes)
    # 1 paso funding + N pasos por timeframes + 1 paso final exportación
    total_steps = (len(symbols) * (1 + len(TIMEFRAMES))) + (1 if exportar else 0)
    progress_banner = IngestionProgressBanner(total_steps=total_steps)

    ahora_utc = datetime.now(timezone.utc)
    fecha_fin_ms = int(ahora_utc.timestamp() * 1000)
    fecha_inicio_global_ms = int((ahora_utc - timedelta(days=365 * ANOS_HISTORIA)).timestamp() * 1000)
    inicio_dia_ms = _inicio_dia_ms(ahora_utc)

    simbolos_procesados = resultado.simbolos_procesados
    logger.info(
        "[ETL] Inicio de ingesta: symbols=%s timeframes=%s exportar=%s.",
        symbols,
        TIMEFRAMES,
        exportar,
    )
    logger.debug(
        "[ETL] Parámetros: pausa_lotes_s=%.2f pausa_segundos_s=%.2f "
        "reintento_vacio_s=%d dias_reconstruccion_cola=%d "
        "retencion_sentimiento_dias=%d umbral_reparacion_completa=%d.",
        PAUSA_ENTRE_LOTES,
        PAUSA_SEGUNDOS,
        ESPERA_REINTENTO_VACIO,
        DIAS_RECONSTRUCCION_COLA,
        RETENCION_DIAS_SENTIMIENTO,
        UMBRAL_REPARACION_COMPLETA,
    )

    try:
        client = Client(API_KEY, API_SECRET)
        with requests.Session() as session:
            for symbol in symbols:
                try:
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
                        resultado.fallos[symbol.upper()] = (
                            f"omitido: archivos abiertos ({nombres})"
                        )
                        # Avanzamos los pasos de este símbolo omitido
                        progress_banner.update(f"Omitido {symbol.upper()} (bloqueado)", increment=1 + len(TIMEFRAMES))
                        continue

                    fecha_procesamiento = datetime.now(consolidator.ZONA_HORARIA).isoformat(timespec="seconds")
                    logger.debug(
                        "[ETL] [%s] Inicio: fecha_procesamiento=%s data_dir=%s.",
                        symbol.upper(),
                        fecha_procesamiento,
                        out_dir,
                    )

                    # Paso: Funding Rates. Solo se descarga historia completa si
                    # algún timeframe se va a reconstruir desde cero; en marcha
                    # normal basta la cola reciente (historia inmutable).
                    progress_banner.update(f"[{symbol.upper()}] Actualizando Funding Rates...", increment=0)
                    inicio_funding = time.perf_counter()
                    archivos_tf = {
                        tf: out_dir / f"dataset_analisis_{tf}.csv" for tf in TIMEFRAMES
                    }
                    necesita_historia_funding = any(
                        not consolidator.dataset_tiene_datos(archivo)
                        for archivo in archivos_tf.values()
                    )
                    if necesita_historia_funding:
                        inicio_funding_ms = min(
                            [fecha_inicio_global_ms]
                            + [_inicio_historico_ms(tf, ahora_utc) for tf in TIMEFRAMES]
                        )
                    else:
                        inicio_funding_ms = max(
                            0,
                            fecha_fin_ms
                            - (DIAS_RECONSTRUCCION_COLA + DIAS_MARGEN_FUNDING)
                            * 86400000,
                        )
                    nuevos_fund = _obtener_funding_rango(
                        client,
                        symbol,
                        inicio_funding_ms,
                        fecha_fin_ms,
                        logger,
                        permitir_vacios_iniciales=necesita_historia_funding,
                    )
                    df_fund = consolidator.normalizar_funding(
                        symbol, nuevos_fund, fecha_procesamiento
                    )
                    logger.debug(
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
                        intervalo_tf = INTERVALO_MS[tf]
                        inicio_historico_ms = _inicio_historico_ms(tf, ahora_utc)
                        ultima = None
                        df_old_tail = None

                        # La historia anterior a la cola es inmutable. Solo se
                        # reconstruye completa la primera vez (dataset inexistente
                        # o sin filas); nunca por no cubrir la ventana móvil.
                        reconstruccion_completa = not consolidator.dataset_tiene_datos(
                            archivo_dataset
                        )
                        filas_previas_cola = 0

                        if reconstruccion_completa:
                            inicio_reconstruccion_ms = inicio_historico_ms
                            rangos = [(inicio_historico_ms, fecha_fin_ms)]
                            rangos_relleno = []
                            hubo_relleno = False
                        else:
                            ultima = consolidator.cargar_ultima_fila_dataset(archivo_dataset)
                            if (
                                ultima.empty
                                or "open_time_ms" not in ultima.columns
                            ):
                                # Archivo ilegible/corrupto: se trata como vacío.
                                reconstruccion_completa = True
                                inicio_reconstruccion_ms = inicio_historico_ms
                                rangos = [(inicio_historico_ms, fecha_fin_ms)]
                                rangos_relleno = []
                                hubo_relleno = False
                            else:
                                max_ms = int(ultima["open_time_ms"].iloc[-1])
                                inicio_reconstruccion_ms = (
                                    fecha_fin_ms
                                    - DIAS_RECONSTRUCCION_COLA * 86400000
                                )
                                # Solo se carga la cola reciente (más una vela
                                # previa para detectar huecos en el borde).
                                df_old_tail = consolidator.cargar_cola_dataset(
                                    archivo_dataset,
                                    inicio_reconstruccion_ms - intervalo_tf,
                                )
                                filas_previas_cola = len(df_old_tail)
                                huecos = [
                                    (inicio_hueco, fin_hueco)
                                    for inicio_hueco, fin_hueco in consolidator.detectar_huecos(
                                        df_old_tail, tf
                                    )
                                    if (
                                        inicio_hueco >= inicio_reconstruccion_ms
                                        and fin_hueco <= fecha_fin_ms
                                    )
                                ]
                                rangos_relleno = list(huecos)
                                rangos = list(rangos_relleno)
                                # Nunca se descarga ni repara nada anterior a la
                                # ventana de 8 días (lo escrito es inmutable).
                                inicio_descarga_ms = max(
                                    int(max_ms), int(inicio_reconstruccion_ms)
                                )
                                if fecha_fin_ms - inicio_descarga_ms > 60000:
                                    rangos.append(
                                        (inicio_descarga_ms, fecha_fin_ms)
                                    )
                                hubo_relleno = bool(rangos_relleno)

                        nuevos = []
                        for inicio_ms, fin_ms in rangos:
                            nuevos.extend(
                                _obtener_klines_rango(
                                    client,
                                    symbol,
                                    tf,
                                    inicio_ms,
                                    fin_ms,
                                    logger,
                                    permitir_vacios_iniciales=reconstruccion_completa,
                                )
                            )

                        df_nuevos = consolidator.normalizar_klines(nuevos)
                        filas_nuevas = len(df_nuevos)
                        df_klines_tail = consolidator.combinar_klines(
                            df_old_tail, df_nuevos
                        )

                        df_sent_old = consolidator.sentimiento_desde_dataset(df_old_tail)
                        dias_ventana_sent = (
                            RETENCION_DIAS_SENTIMIENTO
                            if reconstruccion_completa
                            else DIAS_RECONSTRUCCION_COLA
                        )
                        rangos_sent = _planificar_rangos_sentimiento(
                            symbol,
                            tf,
                            df_sent_old,
                            ahora_utc,
                            inicio_dia_ms,
                            logger,
                            dias_ventana=dias_ventana_sent,
                        )
                        metricas, fallos_sent = _obtener_sentimiento(
                            session, API_KEY, symbol, tf, rangos_sent, logger
                        )
                        if fallos_sent:
                            detalle_sent = "; ".join(
                                f"{metrica}: {motivo}"
                                for metrica, motivo in sorted(fallos_sent.items())
                            )
                            resultado.sentimiento_incompleto.append(
                                f"{symbol.upper()} {tf} ({detalle_sent})"
                            )
                            logger.warning(
                                "[ETL] [%s] %s: sentimiento incompleto: %s.",
                                symbol.upper(),
                                tf,
                                detalle_sent,
                            )

                        df_sent, stats_sent = consolidator.fusionar_sentimiento_en_memoria(
                            symbol, metricas, df_sent_old, fecha_procesamiento
                        )
                        if stats_sent.get("cambios"):
                            logger.debug(
                                "[ETL] [%s] %s sentimiento en memoria: +%d nuevos, "
                                "%d actualizados, %d filas.",
                                symbol.upper(),
                                tf,
                                stats_sent.get("nuevos_reales", 0),
                                stats_sent.get("actualizados", 0),
                                len(df_sent),
                            )

                        if reconstruccion_completa or df_sent.empty:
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
                        if (
                            not df_dataset_tail.empty
                            and not reconstruccion_completa
                            and "open_time_ms" in df_dataset_tail.columns
                        ):
                            # La vela previa usada para detectar el borde no se
                            # reescribe: la historia anterior queda intacta.
                            df_dataset_tail = df_dataset_tail.loc[
                                df_dataset_tail["open_time_ms"]
                                >= inicio_reconstruccion_ms
                            ].reset_index(drop=True)

                        if df_dataset_tail.empty:
                            escribio_dataset = False
                            uso_incremental = False
                        else:
                            uso_incremental = consolidator.guardar_cola_dataset(
                                df_dataset_tail,
                                archivo_dataset,
                                logger=logger,
                            )
                            escribio_dataset = True
                            filas_incorporadas = max(
                                0, len(df_dataset_tail) - filas_previas_cola
                            )
                            filas_actualizadas = max(
                                0, filas_nuevas - filas_incorporadas
                            )
                            consolidator.auditar_dataset(
                                logger,
                                symbol,
                                tf,
                                filas_previas_cola,
                                filas_nuevas,
                                df_dataset_tail,
                                incorporadas=filas_incorporadas,
                                actualizadas=filas_actualizadas,
                                hubo_relleno=hubo_relleno,
                            )

                        logger.debug(
                            "[ETL] [%s] %s completado: filas_cola_previas=%d "
                            "filas_nuevas=%d filas_cola=%d escribio=%s "
                            "reemplazo_incremental=%s reconstruccion_completa=%s "
                            "relleno=%s duracion_s=%.2f.",
                            symbol.upper(),
                            tf,
                            filas_previas_cola,
                            filas_nuevas,
                            len(df_dataset_tail),
                            escribio_dataset,
                            uso_incremental,
                            reconstruccion_completa,
                            hubo_relleno,
                            time.perf_counter() - inicio_tf,
                        )

                        del (
                            ultima, df_old_tail, df_nuevos, df_klines_tail,
                            df_sent_old, df_sent, df_sent_tail,
                            df_dataset_tail,
                        )
                        gc.collect()

                        progress_banner.update(f"[{symbol.upper()}] Finalizado {tf}.", increment=1)

                    if symbol not in simbolos_procesados:
                        simbolos_procesados.append(symbol)
                    logger.info(
                        "[ETL] [%s] Completado: duracion_s=%.2f.",
                        symbol.upper(),
                        time.perf_counter() - inicio_symbol,
                    )

                    del df_fund
                    gc.collect()
                except requests.exceptions.ConnectionError as e:
                    logger.exception(
                        "[ETL] [%s] Sin conectividad con Binance: %s",
                        symbol.upper(),
                        e,
                    )
                    resultado.fallos[symbol.upper()] = f"sin conectividad: {e}"
                    progress_banner.update(
                        f"[{symbol.upper()}] falló (sin conectividad)", increment=0
                    )
                except fetcher.ErrorDescarga as e:
                    logger.error(
                        "[ETL] [%s] Descarga fallida: %s. Se continúa con el resto.",
                        symbol.upper(),
                        e,
                    )
                    resultado.fallos[symbol.upper()] = str(e)
                    progress_banner.update(
                        f"[{symbol.upper()}] falló (descarga)", increment=0
                    )
                except Exception as e:
                    logger.exception(
                        "[ETL] [%s] Error inesperado: %s. Se continúa con el resto.",
                        symbol.upper(),
                        e,
                    )
                    resultado.fallos[symbol.upper()] = (
                        f"error inesperado: {type(e).__name__}: {e}"
                    )
                    progress_banner.update(
                        f"[{symbol.upper()}] falló (error)", increment=0
                    )

        # Si todos los símbolos se omitieron (p. ej. archivos abiertos en
        # LibreOffice), no se generan snapshots a partir de datos no
        # actualizados ni se registra una exportación engañosa.
        if exportar and simbolos_procesados:
            progress_banner.update("Exportando snapshots compactos...", increment=0)
            try:
                inicio_export = time.perf_counter()
                resultados = export_outputs.ejecutar_exportacion(
                    data_dir=base_data,
                    out_dir=out_dir_snapshots,
                    timeframes=export_outputs.TIMEFRAMES_POR_DEFECTO,
                    ahora_ms=int(datetime.now(timezone.utc).timestamp() * 1000),
                )
                resumen = export_outputs.resumir_resultados_exportacion(resultados)
                logger.info(
                    "[ETL] Snapshots exportados: archivos=%d filas=%d duracion_s=%.2f.",
                    resumen["archivos"],
                    resumen["filas_agregadas"],
                    time.perf_counter() - inicio_export,
                )
                logger.debug(
                    "[ETL] Exportación: bytes_agregados=%d bytes_reescritos=%d out_dir=%s.",
                    resumen["bytes_agregados"],
                    resumen["bytes_reescritos"],
                    out_dir_snapshots,
                )
                resultado.exportacion_ok = True
                progress_banner.update("Exportación finalizada.", increment=1)
            except Exception as e:
                logger.exception("[ETL] La exportación de snapshots falló.")
                resultado.exportacion_ok = False
                resultado.fallos["__exportacion__"] = (
                    f"falló la exportación de snapshots: {e}"
                )
                return resultado

    except requests.exceptions.ConnectionError as e:
        # Sin red no se reintenta: se aborta la corrida con un mensaje legible
        # en lugar del traceback de urllib3/requests.
        logger.exception("[ETL] Sin conectividad con Binance; se aborta la corrida: %s", e)
        resultado.fallos["__pipeline__"] = f"sin conectividad con Binance: {e}"
        return resultado
    except fetcher.ErrorDescarga as e:
        # Fallo técnico conocido de una descarga; el mensaje ya incluye el
        # endpoint/rango y la causa original, no hace falta traceback.
        logger.error("[ETL] Descarga de Binance fallida: %s. Se aborta la corrida.", e)
        resultado.fallos["__pipeline__"] = str(e)
        return resultado
    except Exception as e:
        logger.exception("[ETL] Error inesperado en el sub-orquestador de ingesta.")
        resultado.fallos["__pipeline__"] = f"error inesperado: {type(e).__name__}: {e}"
        return resultado

    finally:
        # Cerrar siempre el banner gráfico al concluir la ingesta
        progress_banner.close()

    logger.info(
        "[ETL] Fin de ingesta: procesados=%d/%d exito=%s completo=%s fallos=%d "
        "sentimiento_incompleto=%d duracion_s=%.2f.",
        len(simbolos_procesados),
        len(symbols),
        resultado.exito,
        resultado.completo,
        len(resultado.fallos),
        len(resultado.sentimiento_incompleto),
        time.perf_counter() - inicio_pipeline,
    )
    return resultado
