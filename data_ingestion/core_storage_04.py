import os
from pathlib import Path

import pandas as pd


def _ruta_temporal(archivo: Path) -> Path:
    return archivo.with_name(f".{archivo.name}.tmp")


def escribir_csv(df: pd.DataFrame, archivo: Path) -> int:
    """Escribe un CSV de forma atómica y devuelve su tamaño en bytes."""
    archivo = Path(archivo)
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = _ruta_temporal(archivo)
    df.to_csv(temporal, index=False)
    os.replace(temporal, archivo)
    return archivo.stat().st_size


def agregar_csv(df: pd.DataFrame, archivo: Path):
    """Añade filas al final de un CSV sin reescribir el archivo completo.

    Solo es seguro cuando las filas nuevas son posteriores a la última fila
    existente; el llamador debe garantizarlo. Si el archivo no existe, escribe
    completo; si la cabecera no coincide, lanza `ValueError` para que el
    llamador decida (normalmente, reescribir).
    """
    archivo = Path(archivo)
    if df.empty:
        return
    if not archivo.exists() or archivo.stat().st_size == 0:
        escribir_csv(df, archivo)
        return
    with open(archivo, "r", encoding="utf-8", newline="") as fh:
        cabecera = fh.readline().rstrip("\r\n").split(",")
    if cabecera != [str(c) for c in df.columns]:
        raise ValueError(f"cabecera incompatible en {archivo.name}")
    # Si el archivo no termina en salto de línea, la primera fila nueva se
    # pegaría a la última existente.
    with open(archivo, "rb") as fh:
        fh.seek(-1, os.SEEK_END)
        ultimo = fh.read(1)
    if ultimo not in (b"\n", b"\r"):
        with open(archivo, "a", encoding="utf-8", newline="") as fh:
            fh.write("\n")
    df.to_csv(archivo, mode="a", header=False, index=False)


def reemplazar_cola_csv(
    df: pd.DataFrame, archivo: Path, filas_historia: int, filas_previas: int
) -> bool:
    """Reemplaza la cola de un CSV conservando intactas las primeras filas.

    `filas_historia` son las filas de datos que se conservan y `filas_previas`
    el total de filas de datos que tenía el archivo. Devuelve True si pudo
    truncar y añadir; False si no pudo (el llamador debe reescribir completo).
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

    with open(archivo, "r+b") as fh:
        fh.truncate(offset)
    df.to_csv(archivo, mode="a", header=False, index=False)
    return True
