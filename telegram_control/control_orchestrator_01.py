"""control_orchestrator_01.py: Coordina ejecuciones del pipeline para el bot de Telegram.

Este módulo es deliberadamente independiente del pipeline: no importa nada de
`data_ingestion/`. Solo invoca el orquestador existente como subproceso y
comparte con él el lock `logs/pipeline.lock`.
"""

from __future__ import annotations

import argparse
import asyncio
import fcntl
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

CONTROL_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = CONTROL_DIR.parent
PIPELINE_PYTHON = PROJECT_ROOT / "venv" / "bin" / "python"
PIPELINE_SCRIPT = PROJECT_ROOT / "orchestrator_01.py"
LOCK_FILE = PROJECT_ROOT / "logs" / "pipeline.lock"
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
}

# Códigos del orquestador maestro: permiten distinguir descarga de Gemini.
EXIT_DESCARGA_OK = 0
EXIT_GEMINI_OK = 20
EXIT_GEMINI_OMITIDO = 21

FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"


def configurar_logging_telegram(nombre: str = "telegram_control") -> logging.Logger:
    """Logger único del bot: logs/telegram.log (raíz del proyecto)."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    handler.setFormatter(logging.Formatter(FORMATO_LOG))
    logger = logging.getLogger("telegram_control")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    if not logger.handlers:
        logger.addHandler(handler)
    return logger


configurar_logging_telegram()
LOGGER = logging.getLogger("telegram_control.orchestrator")


@dataclass
class StartResult:
    started: bool
    reason: str | None = None
    mode: str | None = None


@dataclass
class JobResult:
    mode: str
    returncode: int
    duration_s: float
    tail: str
    error: str | None = None


class JobManager:
    """Ejecuta como máximo un pipeline a la vez y comparte el lock con el timer."""

    def __init__(self, project_root: Path = PROJECT_ROOT):
        self.project_root = project_root
        self.pipeline_python = project_root / "venv" / "bin" / "python"
        self.pipeline_script = project_root / "orchestrator_01.py"
        self.lock_file = project_root / "logs" / "pipeline.lock"
        self.log_file = PROJECT_ROOT / "logs" / "telegram.log"

        self._start_lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._lock_fd: int | None = None
        self._log_fh = None
        self._offset = 0
        self._mode: str | None = None
        self._started_monotonic: float | None = None
        self._started_wall: datetime | None = None

    def is_busy(self) -> bool:
        if self._proc is not None and self._proc.returncode is None:
            return True
        return self._lock_is_held()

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
        try:
            with open(self.log_file, "rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                block = min(size, 4096)
                fh.seek(size - block)
                contenido = fh.read().decode("utf-8", errors="replace")
        except OSError:
            return "(sin log)"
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
            if self._lock_is_held():
                reason = "Ya hay una ejecución en curso (timer, manual o bot)."
                LOGGER.warning("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
                return StartResult(False, reason)

            if not self.pipeline_python.exists():
                reason = (
                    f"No existe el intérprete del pipeline: {self.pipeline_python}. "
                    "Ejecuta launcher.sh una vez para crear el venv."
                )
                LOGGER.error("[CONTROL] Inicio rechazado (modo=%s): %s", mode, reason)
                return StartResult(False, reason)
            if not self.pipeline_script.exists():
                reason = f"No existe el orquestador del pipeline: {self.pipeline_script}"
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
            cmd = [str(self.pipeline_python), str(self.pipeline_script), *MODES[mode]["flags"]]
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
            self._mode = mode
            self._started_monotonic = time.monotonic()
            self._started_wall = datetime.now(timezone.utc)
            LOGGER.info(
                "[CONTROL] Pipeline lanzado: pid=%s modo=%s inicio_utc=%s offset_log=%d",
                proc.pid,
                mode,
                self._started_wall.isoformat(timespec="seconds"),
                offset,
            )
            return StartResult(True, None, mode)

    async def wait(self) -> JobResult:
        if self._proc is None:
            return JobResult("", -1, 0.0, "", "No hay ejecución en curso.")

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
        return JobResult(mode, returncode, duration, tail)

    def _tail(self, offset: int, lines: int = 20) -> str:
        try:
            with open(self.log_file, "r", encoding="utf-8", errors="replace") as fh:
                fh.seek(offset)
                contenido = fh.read()
        except OSError:
            return ""
        return "\n".join(contenido.splitlines()[-lines:])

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
        self._mode = None
        self._started_monotonic = None
        self._started_wall = None


async def _run_standalone(mode: str, dry_run: bool) -> int:
    manager = JobManager()
    LOGGER.info(
        "[CONTROL] Ejecución standalone: mode=%s dry_run=%s cwd=%s.",
        mode,
        dry_run,
        manager.project_root,
    )
    if dry_run:
        cmd = [str(manager.pipeline_python), str(manager.pipeline_script), *MODES[mode]["flags"]]
        print("Comando:", " ".join(cmd))
        print("cwd:", manager.project_root)
        print("lock:", manager.lock_file)
        print("log:", manager.log_file)
        return 0

    start = await manager.try_start(mode)
    if not start.started:
        LOGGER.error("[CONTROL] Standalone no pudo iniciar: %s", start.reason)
        print(f"[ERROR] {start.reason}", file=sys.stderr)
        return 1

    result = await manager.wait()
    LOGGER.info(
        "[CONTROL] Standalone finalizado: modo=%s código=%s duracion_s=%.2f.",
        result.mode,
        result.returncode,
        result.duration_s,
    )
    print(f"Modo: {result.mode}")
    print(f"Código: {result.returncode}")
    print(f"Duración: {result.duration_s:.1f}s")
    if result.tail:
        print("--- últimas líneas ---")
        print(result.tail)
    return (
        0
        if result.returncode in (EXIT_DESCARGA_OK, EXIT_GEMINI_OK)
        else result.returncode
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Orquestador de ejecuciones del pipeline para el bot de Telegram."
    )
    parser.add_argument("--mode", choices=sorted(MODES), default="ingest", help="Modo de ejecución.")
    parser.add_argument("--dry-run", action="store_true", help="Solo imprime el comando que se ejecutaría.")
    args = parser.parse_args()
    LOGGER.info(
        "[CONTROL] Inicio de control_orchestrator_01: pid=%s argv=%s.",
        os.getpid(),
        sys.argv,
    )

    return asyncio.run(_run_standalone(args.mode, args.dry_run))


if __name__ == "__main__":
    raise SystemExit(main())
