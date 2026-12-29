import fcntl
import os
import re
import time
import uuid
from pathlib import Path

import pandas as pd

_PATRON_TEMPORAL = re.compile(r"^\..+\.(\d+)\.[0-9a-f]{32}\.tmp$")


def adquirir_lock_pipeline(ruta_lock: Path | str):
    """Adquiere el lock exclusivo del pipeline (no bloqueante).

    Devuelve el archivo abierto que conserva el lock; el llamador debe
    mantenerlo vivo mientras ejecuta. Lanza RuntimeError si otro proceso ya
    tiene el pipeline en curso.
    """
    ruta_lock = Path(ruta_lock)
    ruta_lock.parent.mkdir(parents=True, exist_ok=True)
    archivo = open(ruta_lock, "a+", encoding="utf-8")
    try:
        fcntl.flock(archivo.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        archivo.close()
        raise RuntimeError(
            f"El pipeline ya está en ejecución (lock ocupado: {ruta_lock})."
        ) from exc
    return archivo


def _parse_open_time(linea: bytes, indice: int) -> int | None:
    try:
        texto = linea.decode("utf-8", errors="replace").rstrip("\r\n")
        campos = texto.split(",")
        if indice >= len(campos):
            return None
        return int(float(campos[indice]))
    except (TypeError, ValueError, UnicodeDecodeError):
        return None


def _localizar_inicio_cola(
    archivo: Path, desde_ms: int, columna: str = "open_time_ms"
) -> tuple[bytes, int, int, int | None] | None:
    """Localiza el byte donde empieza la primera fila con `columna` >= desde_ms.

    Devuelve ``(encabezado, offset, tamano, open_time_en_offset)`` o ``None``
    si el archivo no es un CSV utilizable. `open_time_en_offset` es None cuando
    no hay filas en la cola (offset == tamano).
    """
    with open(archivo, "rb") as f:
        encabezado = f.readline()
        if not encabezado:
            return None
        columnas = encabezado.decode("utf-8", errors="replace").rstrip("\r\n").split(",")
        if columna not in columnas:
            return None
        indice = columnas.index(columna)
        header_len = len(encabezado)
        f.seek(0, 2)
        tamano = f.tell()
        if tamano <= header_len:
            return encabezado, tamano, tamano, None
        ventana = 64 * 1024
        lineas: list[bytes] = []
        base = header_len
        while True:
            inicio = max(header_len, tamano - ventana)
            f.seek(inicio)
            bloque = f.read(tamano - inicio)
            if inicio > header_len:
                salto = bloque.find(b"\n")
                if salto == -1:
                    if inicio == header_len:
                        lineas = bloque.splitlines(keepends=True)
                        base = header_len
                        break
                    ventana *= 2
                    continue
                lineas = bloque[salto + 1:].splitlines(keepends=True)
                base = inicio + salto + 1
            else:
                lineas = bloque.splitlines(keepends=True)
                base = header_len
            if not lineas:
                if inicio == header_len:
                    return encabezado, tamano, tamano, None
                ventana *= 2
                continue
            primera = _parse_open_time(lineas[0], indice)
            if primera is None:
                if inicio == header_len:
                    return None
                ventana *= 2
                continue
            if primera < int(desde_ms) or inicio == header_len:
                break
            ventana *= 2

        acumulado = base
        for linea in lineas:
            valor = _parse_open_time(linea, indice)
            if valor is not None and valor >= int(desde_ms):
                return encabezado, acumulado, tamano, valor
            acumulado += len(linea)
        return encabezado, tamano, tamano, None


def leer_texto_cola_csv(
    archivo: Path, desde_ms: int, columna: str = "open_time_ms"
) -> str | None:
    """Devuelve encabezado + filas con `columna` >= desde_ms sin leer todo el CSV."""
    archivo = Path(archivo)
    if not archivo.exists() or archivo.stat().st_size == 0:
        return None
    localizacion = _localizar_inicio_cola(archivo, desde_ms, columna)
    if localizacion is None:
        return None
    encabezado, offset, _tamano, _primera = localizacion
    with open(archivo, "rb") as f:
        f.seek(offset)
        cola = f.read()
    return (encabezado + cola).decode("utf-8", errors="replace")


def leer_texto_ultima_fila_csv(archivo: Path) -> str | None:
    """Devuelve encabezado + última fila del CSV."""
    archivo = Path(archivo)
    if not archivo.exists() or archivo.stat().st_size == 0:
        return None
    with open(archivo, "rb") as f:
        encabezado = f.readline()
        if not encabezado:
            return None
        f.seek(0, 2)
        tamano = f.tell()
        header_len = len(encabezado)
        if tamano <= header_len:
            return None
        ventana = 8 * 1024
        while True:
            inicio = max(header_len, tamano - ventana)
            f.seek(inicio)
            bloque = f.read(tamano - inicio)
            lineas = bloque.splitlines(keepends=True)
            if inicio > header_len:
                lineas = lineas[1:]
            validas = [linea for linea in lineas if linea.strip()]
            if validas:
                return (encabezado + validas[-1]).decode("utf-8", errors="replace")
            if inicio == header_len:
                return None
            ventana *= 2


def _crear_temporal(archivo: Path) -> Path:
    """Reserva un temporal único en el mismo directorio que `archivo`."""
    nombre = f".{archivo.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
    ruta = archivo.with_name(nombre)
    fd = os.open(ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    os.close(fd)
    return ruta


def _fsync_directorio(directorio: Path) -> None:
    """Fuerza la persistencia del reemplazo en el directorio (best effort)."""
    try:
        fd = os.open(directorio, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _pid_vivo(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def limpiar_temporales_huerfanos(directorio: Path) -> int:
    """Elimina temporales `.*.tmp` abandonados por procesos muertos o antiguos."""
    directorio = Path(directorio)
    if not directorio.is_dir():
        return 0
    try:
        rutas = list(directorio.rglob(".*.tmp"))
    except OSError:
        return 0
    eliminados = 0
    ahora = time.time()
    for ruta in rutas:
        try:
            if not ruta.is_file():
                continue
            coincidencia = _PATRON_TEMPORAL.match(ruta.name)
            if coincidencia:
                pid = int(coincidencia.group(1))
                if _pid_vivo(pid):
                    continue
            elif ahora - ruta.stat().st_mtime < 3600:
                # Nombres antiguos sin PID: solo limpiar si llevan tiempo huérfanos.
                continue
            ruta.unlink()
            eliminados += 1
        except (OSError, ValueError):
            continue
    return eliminados


def escribir_csv(df: pd.DataFrame, archivo: Path) -> int:
    """Escribe un CSV de forma atómica y devuelve su tamaño en bytes."""
    archivo = Path(archivo)
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = _crear_temporal(archivo)
    try:
        with open(temporal, "w", encoding="utf-8", newline="") as fh:
            df.to_csv(fh, index=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporal, archivo)
        _fsync_directorio(archivo.parent)
    except BaseException:
        temporal.unlink(missing_ok=True)
        raise
    return archivo.stat().st_size


def reemplazar_cola_csv(
    df: pd.DataFrame, archivo: Path, filas_historia: int, filas_previas: int
) -> bool:
    """Reemplaza la cola de un CSV conservando intactas las primeras filas.

    `filas_historia` son las filas de datos que se conservan y `filas_previas`
    el total de filas de datos que tenía el archivo. Devuelve True si pudo
    reemplazar la cola de forma atómica; False si no pudo (el llamador debe
    reescribir completo). Nunca trunca el archivo original en sitio.
    """
    archivo = Path(archivo)
    if df.empty or filas_historia <= 0 or filas_previas < filas_historia:
        return False
    if not archivo.exists() or archivo.stat().st_size == 0:
        return False
    with open(archivo, "r", encoding="utf-8", newline="") as fh:
        cabecera = fh.readline().rstrip("\r\n").split(",")
    if cabecera != [str(c) for c in df.columns]:
        return False
    try:
        columna = cabecera.index("open_time_ms")
    except ValueError:
        return False

    with open(archivo, "rb") as fh:
        fh.readline()  # cabecera
        for _ in range(filas_historia):
            if not fh.readline():
                return False
        offset = fh.tell()
        primera = fh.readline()
        restantes = (1 + sum(1 for _ in fh)) if primera else 0

    # Si el archivo no tiene exactamente las filas esperadas (p. ej. duplicados
    # o una edición manual), no se toca: el llamador reescribe completo.
    if filas_historia + restantes != filas_previas:
        return False
    if restantes:
        campos = primera.decode("utf-8").rstrip("\r\n").split(",")
        if len(campos) <= columna:
            return False
        try:
            open_time_archivo = int(float(campos[columna]))
        except ValueError:
            return False
        if open_time_archivo != int(df["open_time_ms"].iloc[0]):
            return False

    temporal = _crear_temporal(archivo)
    try:
        with open(archivo, "rb") as origen, open(temporal, "wb") as destino:
            restante = offset
            while restante > 0:
                bloque = origen.read(min(1024 * 1024, restante))
                if not bloque:
                    raise OSError(
                        f"{archivo.name} terminó antes del offset esperado"
                    )
                destino.write(bloque)
                restante -= len(bloque)
            # Garantizar salto antes de añadir la cola si la historia no lo trae.
            if offset > 0:
                destino.flush()
                with open(temporal, "rb") as verificacion:
                    verificacion.seek(-1, os.SEEK_END)
                    ultimo = verificacion.read(1)
                if ultimo not in (b"\n", b"\r"):
                    destino.write(b"\n")
            destino.flush()
            os.fsync(destino.fileno())
        with open(temporal, "a", encoding="utf-8", newline="") as fh:
            df.to_csv(fh, header=False, index=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporal, archivo)
        _fsync_directorio(archivo.parent)
        return True
    except BaseException:
        temporal.unlink(missing_ok=True)
        raise


def reemplazar_cola_csv_por_tiempo(
    df: pd.DataFrame, archivo: Path
) -> bool:
    """Reemplaza desde la primera fila de la cola (`df`) en adelante.

    Conserva intacto (copia en streaming) el prefijo histórico anterior a la
    primera fila de `df` y añade la cola de forma atómica. No carga la
    historia en memoria. Devuelve False si el archivo no existe, no coincide
    la cabecera o `df` no es utilizable (el llamador debe reescribir completo).
    """
    archivo = Path(archivo)
    if df is None or df.empty:
        return False
    if not archivo.exists() or archivo.stat().st_size == 0:
        return False
    with open(archivo, "rb") as fh:
        encabezado = fh.readline()
    if not encabezado:
        return False
    cabecera = encabezado.decode("utf-8", errors="replace").rstrip("\r\n").split(",")
    if cabecera != [str(c) for c in df.columns]:
        return False
    if "open_time_ms" not in df.columns:
        return False
    # Se conserva todo lo anterior a la primera fila de la cola nueva; si esa
    # vela es más antigua que la primera fila existente dentro de la ventana
    # (hueco recién rellenado) se inserta sin reescribir la historia.
    primer_open = int(pd.to_numeric(df["open_time_ms"].iloc[0], errors="raise"))
    localizacion = _localizar_inicio_cola(archivo, primer_open)
    if localizacion is None:
        return False
    _encabezado, offset, _tamano, _primera_open = localizacion

    temporal = _crear_temporal(archivo)
    try:
        with open(archivo, "rb") as origen, open(temporal, "wb") as destino:
            restante = offset
            while restante > 0:
                bloque = origen.read(min(1024 * 1024, restante))
                if not bloque:
                    raise OSError(
                        f"{archivo.name} terminó antes del offset esperado"
                    )
                destino.write(bloque)
                restante -= len(bloque)
            if offset > 0:
                destino.flush()
                with open(temporal, "rb") as verificacion:
                    verificacion.seek(-1, os.SEEK_END)
                    ultimo = verificacion.read(1)
                if ultimo not in (b"\n", b"\r"):
                    destino.write(b"\n")
            destino.flush()
            os.fsync(destino.fileno())
        with open(temporal, "a", encoding="utf-8", newline="") as fh:
            df.to_csv(fh, header=False, index=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temporal, archivo)
        _fsync_directorio(archivo.parent)
        return True
    except BaseException:
        temporal.unlink(missing_ok=True)
        raise
