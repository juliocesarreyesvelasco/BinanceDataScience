import os
import re
import time
import uuid
from pathlib import Path

import pandas as pd

_PATRON_TEMPORAL = re.compile(r"^\..+\.(\d+)\.[0-9a-f]{32}\.tmp$")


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
