"""graficos_respuesta_10.py: Regenera la gráfica de Gemini en un sandbox.

Módulo autocontenido de `gemini_screen_control_v2`.

El texto copiado incluye uno o más bloques ```python```. Ese código se ejecuta
con bubblewrap en una carpeta temporal, sin red y sin acceso al proyecto, con
el snapshot CSV de la corrida. La imagen resultante se guarda en
`outputs/imagenes/` con la fecha y hora del proceso y se envía por Telegram.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TMP_DIR = Path("/tmp/opencode")
IMAGENES_DIR = PROJECT_ROOT / "outputs" / "imagenes"
FORMATO_FECHA_TITULO = "%Y-%m-%d %H:%M:%S"
FORMATO_NOMBRE_IMAGEN = "%Y-%m-%d_%H-%M-%S"

EJECUTABLE_BWRAP = "bwrap"
TIMEOUT_GRAFICOS_S = 90.0
CPU_GRAFICOS_S = 75
MEMORIA_MAXIMA_GRAFICOS_MB = 4096
TAMANO_MAXIMO_ARCHIVO_GRAFICO_MB = 200
MAX_PROCESOS_GRAFICOS = 4096
MAX_ARCHIVOS_ABIERTOS_GRAFICOS = 128
MAX_PIXELES_GRAFICA = 40_000_000
MIN_ANCHO_GRAFICA = 320
MIN_ALTO_GRAFICA = 200

PATRON_BLOQUE_PYTHON = re.compile(
    r"```[ \t]*(?:python|py)[ \t]*\r?\n(.*?)```",
    re.IGNORECASE | re.DOTALL,
)
PATRON_BLOQUE_CERRADO = re.compile(r"```[^\n]*\n.*?```", re.DOTALL)


@dataclass(frozen=True)
class ResultadoGrafico:
    imagen: Path | None
    bloques: int
    detalle: str


def extraer_codigo_python(texto: str) -> str:
    """Une los bloques ```python```/```py``` de la respuesta."""
    bloques = [
        coincidencia.group(1).strip()
        for coincidencia in PATRON_BLOQUE_PYTHON.finditer(texto)
    ]
    if bloques:
        return "\n\n".join(bloque for bloque in bloques if bloque)

    # Respaldo: bloques sin lenguaje que claramente son matplotlib.
    for coincidencia in PATRON_BLOQUE_CERRADO.finditer(texto):
        bloque = coincidencia.group(0)
        if "matplotlib" in bloque or "plt." in bloque:
            lineas = bloque.splitlines()
            if lineas and lineas[0].strip().startswith("```"):
                lineas = lineas[1:]
            if lineas and lineas[-1].strip().startswith("```"):
                lineas = lineas[:-1]
            return "\n".join(lineas).strip()
    return ""


def _normalizar_codigo(codigo: str) -> str:
    """Adapta rutas y retira magics que no existen fuera del notebook."""
    codigo = codigo.replace("\r\n", "\n").replace("\r", "\n")
    codigo = codigo.replace("/mnt/data", "/work")
    lineas: list[str] = []
    for linea in codigo.splitlines():
        if re.match(r"^\s*[%!]", linea):
            continue
        if re.match(r"^\s*(?:from|import)\s+IPython(?:\.|\s|$)", linea):
            continue
        lineas.append(linea)
    return "\n".join(lineas) + "\n"


def _limitar_recursos() -> None:
    """Límites del proceso hijo (se aplican además del aislamiento bwrap)."""
    import resource

    cpu = int(CPU_GRAFICOS_S)
    memoria = int(MEMORIA_MAXIMA_GRAFICOS_MB) * 1024 * 1024
    archivo = int(TAMANO_MAXIMO_ARCHIVO_GRAFICO_MB) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (memoria, memoria))
    resource.setrlimit(resource.RLIMIT_FSIZE, (archivo, archivo))
    resource.setrlimit(
        resource.RLIMIT_NPROC,
        (MAX_PROCESOS_GRAFICOS, MAX_PROCESOS_GRAFICOS),
    )
    resource.setrlimit(
        resource.RLIMIT_NOFILE,
        (MAX_ARCHIVOS_ABIERTOS_GRAFICOS, MAX_ARCHIVOS_ABIERTOS_GRAFICOS),
    )


def _comando_bwrap(trabajo: Path) -> list[str]:
    """Comando del sandbox: sistema de solo lectura y /work como única salida."""
    venv = PROJECT_ROOT / "venv"
    comando = [
        EJECUTABLE_BWRAP,
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
    ]
    for base in ("/usr", "/lib", "/lib64", "/etc"):
        if Path(base).exists():
            comando += ["--ro-bind", base, base]
    comando += [
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--ro-bind",
        str(venv),
        str(venv),
        "--bind",
        str(trabajo),
        "/work",
        "--chdir",
        "/work",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/usr/bin:/bin",
        "--setenv",
        "MPLBACKEND",
        "Agg",
        "--setenv",
        "MPLCONFIGDIR",
        "/tmp/mplconfig",
        "--setenv",
        "PYTHONDONTWRITEBYTECODE",
        "1",
        "--",
        str(venv / "bin" / "python"),
        "-I",
        "/work/sandbox_ejecutor_11.py",
    ]
    return comando


def _directorio_temporal() -> Path:
    try:
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="gemini_grafico_v2_", dir=TMP_DIR))
    except OSError:
        return Path(tempfile.mkdtemp(prefix="gemini_grafico_v2_"))


def _imagenes_validas(trabajo: Path) -> list[Path]:
    validas: list[Path] = []
    for ruta in trabajo.rglob("*.png"):
        if not ruta.is_file():
            continue
        try:
            with Image.open(ruta) as imagen:
                ancho, alto = imagen.size
                if (
                    ancho < MIN_ANCHO_GRAFICA
                    or alto < MIN_ALTO_GRAFICA
                    or ancho * alto > MAX_PIXELES_GRAFICA
                ):
                    continue
                imagen.verify()
        except Exception:
            continue
        validas.append(ruta)
    return validas


def _parsear_timestamp(timestamp_proceso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(timestamp_proceso)
    except (TypeError, ValueError):
        return None


def fecha_hora_proceso(timestamp_proceso: str) -> str:
    """Fecha y hora local del proceso para mostrar en la gráfica."""
    momento = _parsear_timestamp(timestamp_proceso)
    if momento is None:
        return str(timestamp_proceso).strip() or "proceso"
    return momento.strftime(FORMATO_FECHA_TITULO)


def nombre_imagen_proceso(timestamp_proceso: str) -> str:
    """Nombre de archivo seguro con la fecha y hora del proceso."""
    momento = _parsear_timestamp(timestamp_proceso)
    if momento is not None:
        return f"{momento.strftime(FORMATO_NOMBRE_IMAGEN)}.png"
    limpio = re.sub(r"[^0-9A-Za-z_-]+", "-", str(timestamp_proceso or ""))
    limpio = limpio.strip("-") or "proceso"
    return f"{limpio}.png"


def _guardar_como_imagen_png(origen: Path, destino: Path) -> None:
    """Reescribe la imagen como PNG real con el nombre del proceso."""
    with Image.open(origen) as imagen:
        if imagen.mode not in ("RGB", "RGBA"):
            imagen = imagen.convert("RGBA" if "A" in imagen.getbands() else "RGB")
        else:
            imagen.load()
        imagen.save(destino, format="PNG")


def generar_imagen(
    texto: str, snapshot: Path, timestamp_proceso: str
) -> ResultadoGrafico:
    """Ejecuta el código de Gemini y guarda la imagen generada, si la hay."""
    codigo = extraer_codigo_python(texto)
    bloques = len(PATRON_BLOQUE_PYTHON.findall(texto))
    if not codigo:
        return ResultadoGrafico(None, 0, "sin bloque de código Python")
    if not snapshot.is_file():
        return ResultadoGrafico(None, bloques, f"no existe {snapshot.name}")

    ejecutable = shutil.which(EJECUTABLE_BWRAP)
    if not ejecutable:
        return ResultadoGrafico(None, bloques, f"no se encontró {EJECUTABLE_BWRAP}")

    runner = Path(__file__).resolve().with_name("sandbox_ejecutor_11.py")
    if not runner.is_file():
        return ResultadoGrafico(None, bloques, "falta el ejecutor del sandbox")

    trabajo = _directorio_temporal()
    try:
        (trabajo / "codigo_gemini.py").write_text(
            _normalizar_codigo(codigo), encoding="utf-8"
        )
        shutil.copy2(runner, trabajo / "sandbox_ejecutor_11.py")
        shutil.copy2(snapshot, trabajo / snapshot.name)
        (trabajo / "titulo_grafica.txt").write_text(
            fecha_hora_proceso(timestamp_proceso), encoding="utf-8"
        )

        proceso = subprocess.Popen(
            _comando_bwrap(trabajo),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
            preexec_fn=_limitar_recursos,
        )
        try:
            salida, _ = proceso.communicate(timeout=TIMEOUT_GRAFICOS_S)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proceso.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                proceso.kill()
            except ProcessLookupError:
                pass
            try:
                salida, _ = proceso.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                salida = ""
            return ResultadoGrafico(
                None,
                bloques,
                f"tiempo de ejecución agotado ({TIMEOUT_GRAFICOS_S:.0f} s)",
            )

        if proceso.returncode != 0:
            return ResultadoGrafico(
                None,
                bloques,
                f"el código terminó con código {proceso.returncode}: "
                f"{(salida or '')[-500:].strip()}",
            )

        candidatas = _imagenes_validas(trabajo)
        if not candidatas:
            return ResultadoGrafico(None, bloques, "el código no generó una imagen")

        origen = max(candidatas, key=lambda ruta: ruta.stat().st_mtime)
        IMAGENES_DIR.mkdir(parents=True, exist_ok=True)
        destino = IMAGENES_DIR / nombre_imagen_proceso(timestamp_proceso)
        _guardar_como_imagen_png(origen, destino)
        return ResultadoGrafico(destino, bloques, "imagen generada")
    except Exception as exc:
        return ResultadoGrafico(None, bloques, f"fallo: {type(exc).__name__}: {exc}")
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)
