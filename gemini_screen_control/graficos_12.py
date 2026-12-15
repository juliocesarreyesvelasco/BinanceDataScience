"""graficos_12.py: Regenera la gráfica de Gemini a partir del código copiado.

El texto del portapapeles incluye el bloque Python que generó la gráfica. Ese
código se ejecuta con bubblewrap en una carpeta temporal, sin red y sin acceso
al proyecto, con el CSV de la corrida. La imagen resultante se normaliza como
`imagen.png` para enviarla por Telegram.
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

import config_00 as cfg
from log_00 import logger_gemini

LOGGER = logger_gemini("graficos")

PATRON_BLOQUE_PYTHON = re.compile(
    r"```[ \t]*(?:python|py)[ \t]*\r?\n(.*?)```",
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class ResultadoGrafico:
    imagen: Path | None
    bloques: int
    detalle: str


def extraer_codigo_python(texto: str) -> str:
    """Une los bloques ```python``` de la respuesta, ignorando ```text```."""
    bloques = [
        coincidencia.group(1).strip()
        for coincidencia in PATRON_BLOQUE_PYTHON.finditer(texto)
    ]
    return "\n\n".join(bloque for bloque in bloques if bloque)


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

    cpu = int(cfg.CPU_GRAFICOS_S)
    memoria = int(cfg.MEMORIA_MAXIMA_GRAFICOS_MB) * 1024 * 1024
    archivo = int(cfg.TAMANO_MAXIMO_ARCHIVO_GRAFICO_MB) * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    resource.setrlimit(resource.RLIMIT_AS, (memoria, memoria))
    resource.setrlimit(resource.RLIMIT_FSIZE, (archivo, archivo))
    resource.setrlimit(
        resource.RLIMIT_NPROC,
        (cfg.MAX_PROCESOS_GRAFICOS, cfg.MAX_PROCESOS_GRAFICOS),
    )
    resource.setrlimit(
        resource.RLIMIT_NOFILE,
        (cfg.MAX_ARCHIVOS_ABIERTOS_GRAFICOS, cfg.MAX_ARCHIVOS_ABIERTOS_GRAFICOS),
    )


def _comando_bwrap(trabajo: Path) -> list[str]:
    """Comando del sandbox: sistema de solo lectura y /work como única salida."""
    venv = cfg.PROJECT_ROOT / "venv"
    comando = [
        cfg.EJECUTABLE_BWRAP,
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
        "/work/sandbox_ejecutor_13.py",
    ]
    return comando


def _directorio_temporal() -> Path:
    base = cfg.DIRECTORIO_TEMPORAL
    try:
        base.mkdir(parents=True, exist_ok=True)
        return Path(tempfile.mkdtemp(prefix="gemini_grafico_", dir=base))
    except OSError:
        return Path(tempfile.mkdtemp(prefix="gemini_grafico_"))


def _imagenes_validas(trabajo: Path) -> list[Path]:
    validas: list[Path] = []
    for ruta in trabajo.rglob("*.png"):
        if not ruta.is_file():
            continue
        try:
            with Image.open(ruta) as imagen:
                ancho, alto = imagen.size
                if (
                    ancho < cfg.MIN_ANCHO_GRAFICA
                    or alto < cfg.MIN_ALTO_GRAFICA
                    or ancho * alto > cfg.MAX_PIXELES_GRAFICA
                ):
                    continue
                imagen.verify()
        except Exception as exc:
            LOGGER.warning(
                "Imagen descartada (%s): %s", ruta.name, type(exc).__name__
            )
            continue
        validas.append(ruta)
    return validas


def _guardar_como_imagen_png(origen: Path, destino: Path) -> None:
    """Reescribe la imagen como PNG real con el nombre que espera Telegram."""
    with Image.open(origen) as imagen:
        if imagen.mode not in ("RGB", "RGBA"):
            imagen = imagen.convert("RGBA" if "A" in imagen.getbands() else "RGB")
        else:
            imagen.load()
        imagen.save(destino, format="PNG")


def generar_imagen(texto: str, snapshot: Path) -> ResultadoGrafico:
    """Ejecuta el código de Gemini y devuelve la imagen generada, si la hay."""
    inicio = time.perf_counter()
    codigo = extraer_codigo_python(texto)
    if not codigo:
        return ResultadoGrafico(None, 0, "sin bloque de código Python")

    bloques = len(PATRON_BLOQUE_PYTHON.findall(texto))
    ejecutable = shutil.which(cfg.EJECUTABLE_BWRAP)
    if not ejecutable:
        return ResultadoGrafico(
            None, bloques, f"no se encontró {cfg.EJECUTABLE_BWRAP}"
        )
    if not snapshot.is_file():
        return ResultadoGrafico(None, bloques, f"no existe {snapshot.name}")

    runner = Path(__file__).resolve().with_name("sandbox_ejecutor_13.py")
    if not runner.is_file():
        return ResultadoGrafico(None, bloques, "falta el ejecutor del sandbox")

    trabajo = _directorio_temporal()
    try:
        (trabajo / "codigo_gemini.py").write_text(
            _normalizar_codigo(codigo), encoding="utf-8"
        )
        shutil.copy2(runner, trabajo / "sandbox_ejecutor_13.py")
        shutil.copy2(snapshot, trabajo / snapshot.name)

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
            salida, _ = proceso.communicate(timeout=cfg.TIMEOUT_GRAFICOS_S)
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
            LOGGER.error(
                "La ejecución del código de Gemini excedió %.0f s.",
                cfg.TIMEOUT_GRAFICOS_S,
            )
            return ResultadoGrafico(None, bloques, "tiempo de ejecución agotado")

        LOGGER.debug("Salida del sandbox: %s", (salida or "")[-4000:])
        if proceso.returncode != 0:
            LOGGER.warning(
                "El código de Gemini falló (código=%s): %s",
                proceso.returncode,
                (salida or "")[-1000:],
            )
            return ResultadoGrafico(
                None, bloques, f"el código terminó con código {proceso.returncode}"
            )

        candidatas = _imagenes_validas(trabajo)
        if not candidatas:
            return ResultadoGrafico(None, bloques, "el código no generó una imagen")

        # El nombre solicitado para Telegram es imagen.png. Si el código guardó
        # varios archivos se toma el más reciente y se normaliza ese nombre.
        origen = max(candidatas, key=lambda ruta: ruta.stat().st_mtime)
        destino_dir = cfg.GRAFICOS_DIR / f"gemini_{datetime.now():%Y%m%d_%H%M%S}"
        destino_dir.mkdir(parents=True, exist_ok=True)
        destino = destino_dir / cfg.NOMBRE_IMAGEN_GRAFICA
        _guardar_como_imagen_png(origen, destino)
        LOGGER.info(
            "Gráfica generada: %s (bloques=%d duracion_s=%.2f).",
            destino,
            bloques,
            time.perf_counter() - inicio,
        )
        return ResultadoGrafico(destino, bloques, "imagen generada")
    except Exception as exc:
        LOGGER.exception("No se pudo generar la gráfica de Gemini: %s", exc)
        return ResultadoGrafico(None, bloques, f"fallo: {type(exc).__name__}")
    finally:
        shutil.rmtree(trabajo, ignore_errors=True)