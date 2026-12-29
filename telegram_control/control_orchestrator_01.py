"""control_orchestrator_01.py: Coordina ejecuciones del pipeline para el bot de Telegram.

Este módulo es deliberadamente independiente del pipeline: no importa nada de
`motor_de_datos_api/`. Solo invoca el orquestador existente como subproceso y
comparte con él el lock `logs/pipeline.lock`.
"""

from __future__ import annotations

import asyncio
import fcntl
import logging
import os
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from logging.handlers import WatchedFileHandler
from pathlib import Path

CONTROL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CONTROL_DIR.parent
LOG_FILE = PROJECT_ROOT / "logs" / "telegram.log"

MODES = {
    # Telegram siempre opera solo con BTC. "ingest" no toca el escritorio;
    # "gemini" lanza además el flujo de pantalla con mouse y teclado.
    "ingest": {
        "label": "solo descarga BTC",
        "flags": ["--symbols", "BTCUSDT", "--sin-gemini"],
    },
    "gemini": {
        "label": "descarga + Gemini (BTC)",
        "flags": ["--symbols", "BTCUSDT", "--forzar-gemini"],
    },
    "grafica": {
        "label": "descarga + gráfica (BTC)",
        "flags": [
            "--symbols",
            "BTCUSDT",
            "--sin-gemini",
            "--enviar-grafica",
        ],
    },
}

# Códigos del orquestador maestro: permiten distinguir descarga de Gemini.
EXIT_DESCARGA_OK = 0
EXIT_GEMINI_OK = 20
EXIT_GEMINI_OMITIDO = 21
EXIT_GRAFICA_FALLO = 22

FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"


def configurar_logging_telegram() -> logging.Logger:
    """Logger único del bot: logs/telegram.log (raíz del proyecto).

    Usa WatchedFileHandler para reabrir el archivo si logs/ se rota o se
    limpia mientras el bot sigue en ejecución (el inodo cambia de lugar).
    """
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = WatchedFileHandler(LOG_FILE, encoding="utf-8")
    handler.setFormatter(logging.Formatter(FORMATO_LOG))
    logger = logging.getLogger("telegram_control")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(handler)
    return logger


LOGGER = logging.getLogger("telegram_control.orchestrator")


@dataclass
class StartResult:
    started: bool
    reason: str | None = None


@dataclass
class JobResult:
    returncode: int
    duration_s: float
    tail: str


class JobManager:
    """Ejecuta como máximo un pipeline a la vez y comparte el lock con el timer."""

    # (archivo, últimas líneas a incluir en el tail de error)
    LOGS_PIPELINE = (
        ("orquestador.log", 8),
        ("gemini.log", 6),
        ("pipeline.logs", 3),
    )

    def __init__(self, project_root: Path = PROJECT_ROOT):
        self.project_root = project_root
        self.pipeline_python = project_root / "venv" / "bin" / "python"
        self.pipeline_script = project_root / "orchestrator_01.py"
        self.lock_file = project_root / "logs" / "pipeline.lock"
        self.log_file = project_root / "logs" / "telegram.log"

        self._start_lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._lock_fd: int | None = None
        self._log_fh = None
        self._offset = 0
        self._pipeline_offsets: dict[str, int] = {}
        self._mode: str | None = None
        self._started_monotonic: float | None = None

    @staticmethod
    def _tamano_archivo(ruta: Path) -> int:
        try:
            return ruta.stat().st_size
        except OSError:
            return 0

    @staticmethod
    def _leer_append(ruta: Path, offset: int) -> str:
        """Lee en binario lo añadido tras `offset` y lo decodifica."""
        try:
            with open(ruta, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                tamano = fh.tell()
                inicio = offset if 0 <= offset <= tamano else 0
                fh.seek(inicio)
                return fh.read().decode("utf-8", errors="replace")
        except OSError:
            return ""

    def _lock_is_held(self) -> bool:
        """True si otro proceso (timer, manual u orfandad) tiene el lock."""
        try:
            fd = os.open(self.lock_file, os.O_CREAT | os.O_RDWR, 0o644)
        except OSError:
            return False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        except BlockingIOError:
            return True
        finally:
            os.close(fd)

    def status_text(self) -> str:
        if self._proc is not None and self._proc.returncode is None:
            elapsed = int(time.monotonic() - (self._started_monotonic or time.monotonic()))
            label = MODES.get(self._mode or "", {}).get("label", self._mode or "desconocido")
            return f"⏳ Ejecutando {label} desde hace {elapsed}s. Última línea: {self._last_line()}"
        if self._lock_is_held():
            return f"⏳ Ejecución en curso (timer, manual u otro bot). Última línea: {self._last_line()}"
        return "Sin ejecución en curso."

    def _last_line(self) -> str:
        candidatos = [
            self.log_file,
            *(self.log_file.parent / nombre for nombre, _ in self.LOGS_PIPELINE),
        ]
        existentes: list[tuple[float, Path]] = []
        for ruta in candidatos:
            try:
                existentes.append((ruta.stat().st_mtime, ruta))
            except OSError:
                continue
        existentes.sort(key=lambda item: item[0], reverse=True)
        for _, ruta in existentes:
            contenido = self._leer_append(ruta, 0)[-4096:]
            for linea in reversed(contenido.splitlines()):
                linea = linea.strip()
                if linea:
                    return linea[:200]
        return "(sin log)"

    async def try_start(self, mode: str) -> StartResult:
        LOGGER.info("[CONTROL] Solicitud de inicio: modo=%s", mode)
        if mode not in MODES:
            reason = f"Modo desconocido: {mode}"
            LOGGER.warning("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
            return StartResult(False, reason)

        async with self._start_lock:
            if self._proc is not None and self._proc.returncode is None:
                reason = "Ya hay una ejecución en curso en este bot."
                LOGGER.warning("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
                return StartResult(False, reason)

            if not self.pipeline_python.exists():
                reason = (
                    f"No existe el intérprete del pipeline: {self.pipeline_python}. "
                    "Ejecuta launcher.sh una vez para crear el venv."
                )
                LOGGER.error("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
                return StartResult(False, reason)
            script = self.pipeline_script
            if not script.exists():
                reason = f"No existe el script del pipeline para '{mode}': {script}"
                LOGGER.error("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
                return StartResult(False, reason)

            self.lock_file.parent.mkdir(parents=True, exist_ok=True)
            self.log_file.parent.mkdir(parents=True, exist_ok=True)

            lock_fd = os.open(self.lock_file, os.O_CREAT | os.O_RDWR, 0o644)
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(lock_fd)
                reason = "Ya hay una ejecución en curso (timer, manual o bot)."
                LOGGER.warning("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
                return StartResult(False, reason)

            try:
                log_fh = open(self.log_file, "ab", buffering=0)
            except OSError as exc:
                os.close(lock_fd)
                reason = f"No se pudo abrir el log: {exc}"
                LOGGER.error("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
                return StartResult(False, reason)

            offset = os.fstat(log_fh.fileno()).st_size
            offsets_pipeline = {
                nombre: self._tamano_archivo(self.log_file.parent / nombre)
                for nombre, _ in self.LOGS_PIPELINE
            }
            cmd = [str(self.pipeline_python), str(script), *MODES[mode]["flags"]]
            LOGGER.info(
                "[CONTROL] Lanzando pipeline: %s (cwd=%s, lock=%s, log=%s)",
                " ".join(cmd),
                self.project_root,
                self.lock_file,
                self.log_file,
            )

            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    cwd=str(self.project_root),
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    pass_fds=(lock_fd,),
                )
            except Exception as exc:
                log_fh.close()
                os.close(lock_fd)
                LOGGER.exception("[CONTROL] No se pudo lanzar el pipeline (modo=%s)", mode)
                return StartResult(False, f"No se pudo lanzar el pipeline: {exc}")

            self._proc = proc
            self._lock_fd = lock_fd
            self._log_fh = log_fh
            self._offset = offset
            self._pipeline_offsets = offsets_pipeline
            self._mode = mode
            self._started_monotonic = time.monotonic()
            LOGGER.info(
                "[CONTROL] Pipeline lanzado: pid=%s modo=%s inicio_utc=%s offset_log=%d",
                proc.pid,
                mode,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                offset,
            )
            return StartResult(True)

    async def wait(self) -> JobResult:
        if self._proc is None:
            return JobResult(-1, 0.0, "")

        proc = self._proc
        mode = self._mode or ""
        started = self._started_monotonic or time.monotonic()
        try:
            returncode = await proc.wait()
        finally:
            duration = time.monotonic() - started
            tail = self._tail(self._offset)
            self._cleanup()

        LOGGER.info(
            "[CONTROL] Pipeline terminó: modo=%s código=%s duracion_s=%.2f "
            "lineas_tail=%d.",
            mode,
            returncode,
            duration,
            len(tail.splitlines()),
        )
        return JobResult(returncode, duration, tail)

    def _tail(self, offset: int, lines: int = 20) -> str:
        bloques: list[str] = []
        salida = self._leer_append(self.log_file, offset)
        lineas_salida = [
            linea.strip()
            for linea in salida.splitlines()
            if linea.strip() and "[CONTROL]" not in linea
        ]
        if lineas_salida:
            bloques.extend(lineas_salida[-max(lines // 5, 1):])
        for nombre, cuota in self.LOGS_PIPELINE:
            ruta = self.log_file.parent / nombre
            contenido = self._leer_append(
                ruta, self._pipeline_offsets.get(nombre, 0)
            )
            lineas_log = [
                linea.strip() for linea in contenido.splitlines() if linea.strip()
            ]
            if lineas_log:
                bloques.append(f"--- {nombre} ---")
                bloques.extend(lineas_log[-cuota:])
        return "\n".join(bloques)

    def _cleanup(self) -> None:
        # No se hace LOCK_UN: si el hijo sigue vivo conserva el fd heredado y,
        # con él, el lock. Al cerrar el fd del padre, el lock se libera solo
        # cuando el último duplicado se cierra.
        if self._log_fh is not None:
            try:
                self._log_fh.close()
            except OSError:
                pass
        if self._lock_fd is not None:
            try:
                os.close(self._lock_fd)
            except OSError:
                pass

        self._proc = None
        self._lock_fd = None
        self._log_fh = None
        self._offset = 0
        self._pipeline_offsets = {}
        self._mode = None
        self._started_monotonic = None
