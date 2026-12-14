"""export_outputs_05.py: Genera snapshots compactos de BTC para análisis externo.

Los snapshots tienen nombre con fecha/hora de creación. Cada corrida reutiliza
el snapshot previo del timeframe, le agrega solo las filas nuevas y lo renombra
al nombre de la corrida actual.

El snapshot mantiene un límite fijo de filas por timeframe. Mientras haya
espacio bajo el límite se usa append puro; cuando el límite se supera, se
eliminan del inicio tantas filas como hagan falta y se reescribe el archivo
acotado antes de renombrarlo.
"""

from __future__ import annotations

import argparse
import io
import logging
import os
import re
import time
from collections import deque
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
# Se usan para el snapshot inicial; los siguientes crecen por append.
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


def minutos_timeframe(tf: str) -> int:
    if tf not in MINUTOS_POR_TF:
        raise ValueError(f"Timeframe sin equivalencia en minutos: {tf}")
    return MINUTOS_POR_TF[tf]


def _patron_snapshot(prefijo: str, tf: str) -> re.Pattern[str]:
    """Patrón de snapshots con fecha/hora para un timeframe."""
    minutos = minutos_timeframe(tf)
    return re.compile(
        rf"^(?:data_\d{{6}}|{re.escape(prefijo)}_\d{{4}}_\d{{4}})_{minutos}\.csv$"
    )


def _encontrar_ultimo_snapshot(salida_dir: Path, prefijo: str, tf: str) -> Path | None:
    """Devuelve el snapshot existente más reciente para el timeframe.

    Incluye el formato con fecha/hora y el nombre fijo que pudo quedar de la
    versión anterior. No borra snapshots antiguos.
    """
    if not salida_dir.is_dir():
        return None
    patron = _patron_snapshot(prefijo, tf)
    candidatos = [
        archivo
        for archivo in salida_dir.iterdir()
        if archivo.is_file() and patron.match(archivo.name)
    ]
    fijo = salida_dir / f"{prefijo}_{tf}.csv"
    if fijo.is_file() and fijo not in candidatos:
        candidatos.append(fijo)
    if not candidatos:
        return None

    candidatos.sort(key=lambda archivo: (archivo.stat().st_mtime_ns, archivo.name))
    elegido = candidatos[-1]
    if len(candidatos) > 1:
        LOGGER.warning(
            "Múltiples snapshots previos para %s %s: %s; se reutiliza el más reciente: %s",
            prefijo,
            tf,
            ", ".join(archivo.name for archivo in candidatos),
            elegido.name,
        )
    return elegido


def nombre_snapshot(tf: str, ahora_ms: int, prefijo: str = "Bitcoin") -> str:
    fecha = datetime.fromtimestamp(ahora_ms / 1000, tz=ZONA_HORARIA)
    return f"{prefijo}_{fecha:%d%m}_{fecha:%H%M}_{minutos_timeframe(tf)}.csv"


def _iso_mtime(timestamp: float) -> str:
    """Convierte un mtime a ISO UTC para comparar ejecuciones en el log."""
    return datetime.fromtimestamp(timestamp, tz=ZoneInfo("UTC")).isoformat(
        timespec="seconds"
    )


def _escribir_atomico(df: pd.DataFrame, archivo: Path) -> int:
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_name(f".{archivo.name}.tmp")
    df.to_csv(temporal, index=False)
    os.replace(temporal, archivo)
    return archivo.stat().st_size


def _asegurar_salto_final(archivo: Path) -> None:
    if archivo.stat().st_size == 0:
        return
    with archivo.open("rb") as fh:
        fh.seek(-1, os.SEEK_END)
        ultimo = fh.read(1)
    if ultimo != b"\n":
        with archivo.open("ab") as fh:
            fh.write(b"\n")


def _leer_snapshot_crudo(
    archivo: Path, max_lineas: int
) -> tuple[bytes, list[bytes], int]:
    """Lee el encabezado y las últimas `max_lineas` filas crudas del snapshot.

    Devuelve `(encabezado, ultimas_lineas, total_filas)`. Las líneas conservan
    su formato original y terminan en `\\n`, para poder reescribir el snapshot
    acotado sin reformatear las filas ya existentes. El conteo de filas se hace
    por bloques para no cargar el archivo completo en memoria.
    """
    max_lineas = max(1, max_lineas)
    with archivo.open("rb") as fh:
        encabezado = fh.readline()
        if not encabezado:
            return b"", [], 0
        if not encabezado.endswith(b"\n"):
            encabezado += b"\n"

        total = 0
        cola: deque[bytes] = deque(maxlen=max_lineas)
        resto = b""
        while True:
            bloque = fh.read(1 << 20)
            if not bloque:
                break
            partes = (resto + bloque).split(b"\n")
            resto = partes.pop()
            for parte in partes:
                if not parte.strip():
                    continue
                total += 1
                cola.append(parte + b"\n")
        if resto.strip():
            total += 1
            cola.append(resto + b"\n")
    return encabezado, list(cola), total


def _leer_origen_para_exportar(
    archivo_origen: Path,
    tf: str,
    limite: int,
    incluir_vela_en_formacion: bool,
    ahora_ms: int | None,
    ultima_fecha: str | None,
) -> tuple[pd.DataFrame, list[str]] | None:
    """Lee la cola del origen, ampliándola hasta cubrir el último snapshot."""
    filas_lectura = limite + 2
    while True:
        df = _leer_cola(archivo_origen, filas_lectura)
        if df.empty:
            LOGGER.warning("Dataset vacío: %s", archivo_origen)
            return None

        if "open_time_ms" in df.columns:
            df = df.sort_values("open_time_ms")
        df = _normalizar_fecha_local(df, tf)

        if ultima_fecha is not None and "fecha_local" in df.columns and len(df):
            primera_fecha = str(df["fecha_local"].iloc[0])
            if len(df) >= filas_lectura and primera_fecha > ultima_fecha:
                filas_lectura *= 2
                continue
        break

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
        LOGGER.warning(
            "Sin filas completas que exportar para %s: %s",
            tf,
            archivo_origen.name,
        )
        return None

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
    return df, columnas


def exportar_archivo(
    archivo_origen: Path,
    archivo_salida: Path,
    tf: str,
    simbolo: str = SIMBOLO_EXPORTACION,
    incluir_vela_en_formacion: bool = False,
    ahora_ms: int | None = None,
    forzar: bool = False,
) -> dict | None:
    if not archivo_origen.exists():
        LOGGER.warning("No existe el dataset de origen: %s", archivo_origen)
        return None

    limite = LIMITE_FILAS_POR_TF.get(tf)
    if limite is None:
        LOGGER.warning("Timeframe sin límite de filas definido: %s", tf)
        return None

    inicio = time.perf_counter()
    origen_stat = archivo_origen.stat()
    prefijo = PREFIJOS_SNAPSHOT.get(simbolo, "Bitcoin")
    previo_encontrado = _encontrar_ultimo_snapshot(archivo_salida.parent, prefijo, tf)
    previo_original = previo_encontrado

    ultima_fecha: str | None = None
    columnas_previas: list[str] | None = None
    previo: Path | None = previo_encontrado

    if forzar and previo is not None:
        LOGGER.warning(
            "forzar=True para %s %s: se reconstruirá el snapshot desde el origen.",
            simbolo,
            tf,
        )
        previo = None
    elif previo is not None:
        try:
            cola = _leer_cola(previo, 1)
        except OSError as exc:
            LOGGER.warning("No se pudo leer el snapshot previo %s: %s", previo, exc)
            cola = pd.DataFrame()
        if not cola.empty and "fecha_local" in cola.columns:
            ultima_fecha = str(cola["fecha_local"].iloc[-1]).strip()
            columnas_previas = list(cola.columns)
        else:
            LOGGER.warning(
                "Snapshot previo %s sin filas o sin fecha_local; se reconstruirá.",
                previo,
            )
            previo = None

    leido = _leer_origen_para_exportar(
        archivo_origen,
        tf,
        limite,
        incluir_vela_en_formacion,
        ahora_ms,
        ultima_fecha if previo is not None else None,
    )
    if leido is None:
        return None
    df, columnas_origen = leido

    encabezado_previo = b""
    lineas_previas: list[bytes] = []
    filas_previas = 0

    if previo is not None:
        if ultima_fecha is None or "fecha_local" not in df.columns:
            LOGGER.warning(
                "No se puede calcular el delta para %s %s; se reconstruirá el snapshot.",
                simbolo,
                tf,
            )
            previo = None
        else:
            try:
                encabezado_previo, lineas_previas, filas_previas = _leer_snapshot_crudo(
                    previo, limite
                )
            except OSError as exc:
                LOGGER.warning("No se pudo releer el snapshot previo %s: %s", previo, exc)
                encabezado_previo = b""
            if not encabezado_previo:
                LOGGER.warning(
                    "Snapshot previo %s ilegible; se reconstruirá.",
                    previo,
                )
                previo = None

    if previo is not None:
        columnas_salida = columnas_previas or columnas_origen
        nuevas = df[df["fecha_local"].astype(str) > ultima_fecha].copy()
        faltantes_en_previo = [
            columna for columna in columnas_origen if columna not in columnas_salida
        ]
        if faltantes_en_previo:
            LOGGER.warning(
                "Columnas nuevas ignoradas al hacer append en %s: %s",
                previo.name,
                ", ".join(faltantes_en_previo),
            )
        for columna in columnas_salida:
            if columna not in nuevas.columns:
                nuevas[columna] = ""
        nuevas = nuevas[columnas_salida]

        filas_nuevas = len(nuevas)
        if filas_nuevas > limite:
            nuevas = nuevas.tail(limite)
        filas_agregadas = len(nuevas)
        filas_eliminadas = max(0, filas_previas + filas_agregadas - limite)
        filas_resultado = filas_previas + filas_agregadas - filas_eliminadas
        con_recorte = filas_eliminadas > 0

        bytes_agregados = 0
        bytes_reescritos = 0
        renombrado = previo.resolve() != archivo_salida.resolve()

        if filas_agregadas == 0 and not con_recorte:
            # Sin filas nuevas: no se escribe, solo se renombra si hace falta.
            if renombrado:
                archivo_salida.parent.mkdir(parents=True, exist_ok=True)
                os.replace(previo, archivo_salida)
            motivo = "renombrado_sin_cambios" if renombrado else "sin_cambios"
        elif not con_recorte:
            # Hay espacio bajo el límite: append puro y renombrado.
            _asegurar_salto_final(previo)
            tamano_antes = previo.stat().st_size
            with previo.open("a", newline="", encoding="utf-8") as fh:
                nuevas.to_csv(fh, index=False, header=False)
            bytes_agregados = previo.stat().st_size - tamano_antes
            if renombrado:
                archivo_salida.parent.mkdir(parents=True, exist_ok=True)
                os.replace(previo, archivo_salida)
            motivo = "append_y_renombrado" if renombrado else "append"
        else:
            # Se supera el límite: descartar las filas más antiguas del inicio
            # y reescribir el archivo acotado, conservando el formato previo.
            conservar = limite - filas_agregadas
            lineas_conservadas = lineas_previas[-conservar:] if conservar > 0 else []
            texto_nuevas = (
                nuevas.to_csv(index=False, header=False) if filas_agregadas else ""
            )
            datos_nuevos = texto_nuevas.encode("utf-8")
            temporal = previo.with_name(f".{previo.name}.tmp")
            with temporal.open("wb") as fh:
                fh.write(encabezado_previo)
                fh.writelines(lineas_conservadas)
                fh.write(datos_nuevos)
            os.replace(temporal, previo)
            bytes_reescritos = previo.stat().st_size
            bytes_agregados = len(datos_nuevos)
            if renombrado:
                archivo_salida.parent.mkdir(parents=True, exist_ok=True)
                os.replace(previo, archivo_salida)
            motivo = "recorte_y_renombrado" if renombrado else "recorte"

        salida_stat = archivo_salida.stat()
        duracion_ms = (time.perf_counter() - inicio) * 1000
        LOGGER.info(
            "Snapshot %s %s %s: filas_previas=%d filas_nuevas=%d "
            "filas_agregadas=%d filas_eliminadas=%d filas_resultado=%d limite=%d "
            "con_recorte=%s bytes_agregados=%d bytes_reescritos=%d "
            "bytes_archivo=%d columnas=%d previo=%s salida=%s renombrado=%s "
            "duracion_ms=%.1f zona=%s origen_mtime=%s salida_mtime=%s "
            "archivo_previo=%s",
            simbolo,
            tf,
            motivo,
            filas_previas,
            filas_nuevas,
            filas_agregadas,
            filas_eliminadas,
            filas_resultado,
            limite,
            con_recorte,
            bytes_agregados,
            bytes_reescritos,
            salida_stat.st_size,
            len(columnas_salida),
            previo.name,
            archivo_salida.name,
            renombrado,
            duracion_ms,
            _nombre_zona(tf),
            _iso_mtime(origen_stat.st_mtime),
            _iso_mtime(salida_stat.st_mtime),
            previo_original,
        )
        return {
            "symbol": simbolo,
            "timeframe": tf,
            "filas": filas_resultado,
            "filas_previas": filas_previas,
            "filas_nuevas": filas_nuevas,
            "filas_agregadas": filas_agregadas,
            "filas_eliminadas": filas_eliminadas,
            "filas_resultado": filas_resultado,
            "limite": limite,
            "con_recorte": con_recorte,
            "columnas": len(columnas_salida),
            "caracteres": bytes_agregados,
            "bytes": bytes_agregados,
            "bytes_agregados": bytes_agregados,
            "bytes_reescritos": bytes_reescritos,
            "bytes_archivo": salida_stat.st_size,
            "archivo_previo": str(previo_original) if previo_original else None,
            "archivo_salida": str(archivo_salida),
            "escrito": bool(filas_agregadas) or con_recorte,
            "renombrado": renombrado,
            "creado_desde_cero": False,
            "motivo": motivo,
            "duracion_ms": round(duracion_ms, 2),
            "origen_mtime": _iso_mtime(origen_stat.st_mtime),
            "salida_mtime": _iso_mtime(salida_stat.st_mtime),
            "zona": _nombre_zona(tf),
        }

    # Primer snapshot (o reconstrucción forzada/corrupta): se escribe desde el
    # origen. Si existía un snapshot previo se reutiliza su ruta para no dejar
    # dos archivos del mismo timeframe y luego se renombra al nombre actual.
    df_nuevo = df.tail(limite)
    df_nuevo = df_nuevo[columnas_origen]
    destino_inicial = archivo_salida
    if previo_original is not None and previo_original.exists():
        destino_inicial = previo_original
    bytes_escritos = _escribir_atomico(df_nuevo, destino_inicial)
    renombrado = destino_inicial.resolve() != archivo_salida.resolve()
    if renombrado:
        archivo_salida.parent.mkdir(parents=True, exist_ok=True)
        os.replace(destino_inicial, archivo_salida)
    salida_stat = archivo_salida.stat()
    duracion_ms = (time.perf_counter() - inicio) * 1000
    motivo = "forzado" if forzar and previo_original is not None else "creado"
    LOGGER.info(
        "Snapshot %s %s %s: filas=%d filas_resultado=%d limite=%d columnas=%d "
        "bytes_reescritos=%d previo=%s salida=%s renombrado=%s duracion_ms=%.1f "
        "zona=%s origen_mtime=%s salida_mtime=%s",
        simbolo,
        tf,
        motivo,
        len(df_nuevo),
        len(df_nuevo),
        limite,
        len(columnas_origen),
        bytes_escritos,
        previo_original.name if previo_original else "(ninguno)",
        archivo_salida.name,
        renombrado,
        duracion_ms,
        _nombre_zona(tf),
        _iso_mtime(origen_stat.st_mtime),
        _iso_mtime(salida_stat.st_mtime),
    )
    return {
        "symbol": simbolo,
        "timeframe": tf,
        "filas": len(df_nuevo),
        "filas_previas": 0,
        "filas_nuevas": len(df_nuevo),
        "filas_agregadas": len(df_nuevo),
        "filas_eliminadas": 0,
        "filas_resultado": len(df_nuevo),
        "limite": limite,
        "con_recorte": False,
        "columnas": len(columnas_origen),
        "caracteres": bytes_escritos,
        "bytes": bytes_escritos,
        "bytes_agregados": bytes_escritos,
        "bytes_reescritos": bytes_escritos,
        "bytes_archivo": salida_stat.st_size,
        "archivo_previo": str(previo_original) if previo_original else None,
        "archivo_salida": str(archivo_salida),
        "escrito": True,
        "renombrado": renombrado,
        "creado_desde_cero": True,
        "motivo": motivo,
        "duracion_ms": round(duracion_ms, 2),
        "origen_mtime": _iso_mtime(origen_stat.st_mtime),
        "salida_mtime": _iso_mtime(salida_stat.st_mtime),
        "zona": _nombre_zona(tf),
    }


def ejecutar_exportacion(
    data_dir: Path = Path("outputs/data"),
    out_dir: Path = Path("outputs"),
    timeframes: list[str] | None = None,
    simbolos: list[str] | None = None,
    incluir_vela_en_formacion: bool = False,
    ahora_ms: int | None = None,
    forzar: bool = False,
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
            archivo_origen = origen_dir / f"dataset_analisis_{tf}.csv"
            archivo_salida = salida_dir / nombre_snapshot(tf, ahora_ms, prefijo)
            stats = exportar_archivo(
                archivo_origen,
                archivo_salida,
                tf,
                simbolo=simbolo,
                incluir_vela_en_formacion=incluir_vela_en_formacion,
                ahora_ms=ahora_ms,
                forzar=forzar,
            )
            if stats is not None:
                resultados.append(stats)

    duracion_total_ms = (time.perf_counter() - inicio_total) * 1000
    creados = sum(1 for r in resultados if r.get("creado_desde_cero"))
    con_append = sum(
        1
        for r in resultados
        if not r.get("creado_desde_cero") and int(r.get("filas_agregadas", 0)) > 0
    )
    sin_filas_nuevas = sum(
        1
        for r in resultados
        if not r.get("creado_desde_cero") and int(r.get("filas_agregadas", 0)) == 0
    )
    con_recorte = sum(1 for r in resultados if r.get("con_recorte"))
    renombrados = sum(1 for r in resultados if r.get("renombrado"))
    filas = sum(int(r.get("filas_agregadas", 0)) for r in resultados)
    filas_eliminadas = sum(int(r.get("filas_eliminadas", 0)) for r in resultados)
    filas_resultado = sum(int(r.get("filas_resultado", 0)) for r in resultados)
    bytes_total = sum(int(r.get("bytes_agregados", 0)) for r in resultados)
    bytes_reescritos = sum(int(r.get("bytes_reescritos", 0)) for r in resultados)
    LOGGER.info(
        "Exportación de snapshots: %d archivos, %d creados, %d con append, "
        "%d sin filas nuevas, %d con recorte, %d renombrados, %d filas agregadas, "
        "%d filas eliminadas, %d filas resultado, %d bytes agregados, "
        "%d bytes reescritos, duracion_ms=%.1f, forzar=%s.",
        len(resultados),
        creados,
        con_append,
        sin_filas_nuevas,
        con_recorte,
        renombrados,
        filas,
        filas_eliminadas,
        filas_resultado,
        bytes_total,
        bytes_reescritos,
        duracion_total_ms,
        forzar,
    )
    return resultados


def main() -> None:
    configurar_logger("binance_orquestador", PIPELINE_LOG)
    parser = argparse.ArgumentParser(description="Genera snapshots compactos por símbolo.")
    parser.add_argument("--data-dir", type=Path, default=Path("outputs/data"))
    parser.add_argument("--out-dir", type=Path, default=Path("outputs"))
    parser.add_argument("--timeframes", nargs="+", default=TIMEFRAMES_POR_DEFECTO)
    parser.add_argument("--symbols", nargs="+", default=SIMBOLOS_EXPORTACION)
    parser.add_argument("--incluir-vela-en-formacion", action="store_true")
    parser.add_argument(
        "--forzar",
        action="store_true",
        help="Reconstruye los snapshots desde el origen en lugar de hacer append.",
    )
    args = parser.parse_args()
    ejecutar_exportacion(
        data_dir=args.data_dir,
        out_dir=args.out_dir,
        timeframes=args.timeframes,
        simbolos=args.symbols,
        incluir_vela_en_formacion=args.incluir_vela_en_formacion,
        forzar=args.forzar,
    )


if __name__ == "__main__":
    main()
