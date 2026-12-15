"""orchestrator_01.py: Orquestador maestro del pipeline de datos.

Flujo:
1. Ejecuta la ingesta y exportación de snapshots (sub-orquestador ETL).
2. Si la ingesta fue exitosa y esta corrida generó un snapshot 5m nuevo de BTC,
   lanza `gemini_screen_control/orquestador_00.py` (adjunto + prompt + espera +
   copia + Telegram).
3. Si la etapa de Gemini falla, propaga su código de salida, lo registra y
   cierra la ventana de Chrome para no dejar el escritorio a medias.

Códigos de salida:
- 0: descarga completada sin Gemini (o con `--sin-gemini`).
- 20: descarga y flujo Gemini completados.
- 21: descarga completada, pero Gemini se omitió (pantalla bloqueada, sin
  snapshot o sin BTC en la corrida).
- Cualquier otro: fallo del pipeline o de Gemini.
"""

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(BASE_DIR, "data_ingestion"))

import ingestion_orchestrator_01 as etl_pipeline
from log_config_00 import logger_ingesta, logger_orquestador

GEMINI_DIR = BASE_DIR / "gemini_screen_control"
GEMINI_SCRIPT = GEMINI_DIR / "orquestador_00.py"
GEMINI_CIERRE = GEMINI_DIR / "cierre_11.py"
GEMINI_PYTHON = BASE_DIR / "venv" / "bin" / "python"
SNAPSHOT_DIR_BTC = BASE_DIR / "outputs" / "btcusdt"
PATRON_SNAPSHOT_5M = "Bitcoin_*_5.csv"
SIMBOLO_SNAPSHOT = "BTCUSDT"
# El timer procesa todos los pares únicamente en estas horas locales.
HORAS_ALTS = frozenset({10, 18})
# 9 min de espera interna de la respuesta + margen de adjunto/copia/Telegram.
ESPERA_GEMINI_S = 660.0
TIMEOUT_CIERRE_S = 60.0
EXIT_DESCARGA_OK = 0
EXIT_GEMINI_OK = 20
EXIT_GEMINI_OMITIDO = 21
EXIT_TIMEOUT_GEMINI = 124
EXIT_GEMINI_NO_DISPONIBLE = 125


def _python_pipeline() -> Path:
    """Intérprete del pipeline, con fallback al Python actual."""
    return GEMINI_PYTHON if GEMINI_PYTHON.exists() else Path(sys.executable)


def _resolver_simbolos(args, hora: int | None = None) -> list[str] | None:
    """Resuelve el alcance de la descarga, independiente de Gemini.

    - `--symbols` explícito: se respeta siempre (Telegram, pruebas, manual).
    - Timer (`--timer`) a las 10 u 18: `None`, que el ETL interpreta como
      todos sus pares.
    - Resto de ejecuciones: solo BTC.

    `hora` permite probar la cadencia sin depender del reloj del sistema.
    """
    if args.symbols is not None:
        return args.symbols
    hora_actual = datetime.now().hour if hora is None else hora
    if args.timer and hora_actual in HORAS_ALTS:
        return None
    return [SIMBOLO_SNAPSHOT]


def _pantalla_bloqueada() -> bool:
    """True si loginctl reporta una sesión gráfica bloqueada."""
    try:
        sesiones = subprocess.run(
            ["loginctl", "list-sessions", "--no-legend"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    for linea in sesiones.stdout.splitlines():
        partes = linea.split()
        if not partes:
            continue
        try:
            bloqueada = subprocess.run(
                [
                    "loginctl",
                    "show-session",
                    partes[0],
                    "-p",
                    "LockedHint",
                    "--value",
                ],
                capture_output=True,
                text=True,
                timeout=5,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if bloqueada.stdout.strip().lower() == "yes":
            return True
    return False


def _ultimo_snapshot_5m(logger) -> Path | None:
    """Devuelve el snapshot 5m más reciente, o None si no hay disponible."""
    if not SNAPSHOT_DIR_BTC.is_dir():
        return None
    try:
        candidatos = [
            ruta
            for ruta in SNAPSHOT_DIR_BTC.glob(PATRON_SNAPSHOT_5M)
            if ruta.is_file()
        ]
    except OSError as exc:
        logger.error("[MAIN] No se pudo listar %s: %s", SNAPSHOT_DIR_BTC, exc)
        return None
    if not candidatos:
        return None
    return max(candidatos, key=lambda ruta: ruta.stat().st_mtime)


def _snapshot_5m_fresco(desde: float, logger) -> Path | None:
    """Último snapshot 5m generado durante esta corrida."""
    if not SNAPSHOT_DIR_BTC.is_dir():
        logger.warning(
            "[MAIN] No existe el directorio de snapshots de BTC: %s", SNAPSHOT_DIR_BTC
        )
        return None
    reciente = _ultimo_snapshot_5m(logger)
    if reciente is None:
        return None
    if reciente.stat().st_mtime >= desde:
        logger.info(
            "[MAIN] Snapshot de esta corrida detectado: %s.", reciente.name
        )
        return reciente
    logger.info(
        "[MAIN] El snapshot más reciente (%s) no se actualizó en esta corrida.",
        reciente.name,
    )
    return None


def _cerrar_chrome(logger) -> None:
    """Cierra la ventana de Gemini desde el proceso auxiliar cierre_11.py."""
    if not GEMINI_CIERRE.exists():
        logger.warning("[MAIN] No existe %s; Chrome no se cierra.", GEMINI_CIERRE)
        return
    try:
        resultado = subprocess.run(
            [str(_python_pipeline()), str(GEMINI_CIERRE)],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=TIMEOUT_CIERRE_S,
        )
    except Exception:
        logger.exception("[MAIN] No se pudo ejecutar el cierre de Chrome.")
        return
    salida = (resultado.stdout or resultado.stderr).strip()
    if resultado.returncode == 0:
        logger.info("[MAIN] Chrome cerrado tras el fallo: %s", salida)
    else:
        logger.error(
            "[MAIN] El cierre de Chrome devolvió código %s: %s",
            resultado.returncode,
            salida or "(sin salida)",
        )


def _ejecutar_gemini(logger, snapshot: Path, timeout_s: float) -> int:
    """Lanza el flujo de Gemini y devuelve su código de salida."""
    if not GEMINI_SCRIPT.exists():
        logger.error("[MAIN] No existe el flujo de Gemini: %s", GEMINI_SCRIPT)
        return EXIT_GEMINI_NO_DISPONIBLE

    comando = [str(_python_pipeline()), str(GEMINI_SCRIPT)]
    logger.info(
        "[MAIN] Etapa Gemini: snapshot=%s timeout_s=%.0f comando=%s",
        snapshot.name,
        timeout_s,
        " ".join(comando),
    )
    inicio = time.perf_counter()
    try:
        resultado = subprocess.run(
            comando, cwd=str(BASE_DIR), timeout=timeout_s
        )
    except subprocess.TimeoutExpired:
        logger.error(
            "[MAIN] La etapa Gemini excedió %.0f s; se cierra Chrome y se aborta "
            "el pipeline.",
            timeout_s,
        )
        _cerrar_chrome(logger)
        return EXIT_TIMEOUT_GEMINI
    except Exception:
        logger.exception("[MAIN] No se pudo lanzar la etapa Gemini.")
        _cerrar_chrome(logger)
        return 1

    duracion = time.perf_counter() - inicio
    if resultado.returncode != 0:
        logger.error(
            "[MAIN] La etapa Gemini falló: código=%s duracion_s=%.2f. Se cierra "
            "Chrome.",
            resultado.returncode,
            duracion,
        )
        _cerrar_chrome(logger)
        return resultado.returncode

    logger.info(
        "[MAIN] Etapa Gemini completada: duracion_s=%.2f.", duracion
    )
    return 0


def _ejecutar_etapa_gemini(
    args,
    logger,
    inicio_wall: float,
    inicio_pipeline: float,
    simbolos: list[str] | None,
) -> int:
    """Decide y ejecuta la etapa Gemini tras una ingesta exitosa.

    Devuelve los códigos de salida del orquestador: 0 (sin Gemini), 20
    (Gemini completado), 21 (Gemini omitido) o el código de fallo de Gemini.
    """
    if not args.gemini:
        logger.info("[MAIN] Etapa Gemini omitida por --sin-gemini.")
        return EXIT_DESCARGA_OK
    if not args.exportar:
        logger.warning(
            "[MAIN] Etapa Gemini omitida: --sin-export no genera snapshots nuevos."
        )
        return EXIT_GEMINI_OMITIDO

    # `None` significa "todos los pares" y por tanto incluye BTC. Si hay una
    # lista explícita, debe contener BTC para que Gemini tenga snapshot.
    if simbolos is not None and SIMBOLO_SNAPSHOT not in {
        simbolo.upper() for simbolo in simbolos
    }:
        logger.warning(
            "[MAIN] Etapa Gemini omitida: esta corrida no incluye %s (%s).",
            SIMBOLO_SNAPSHOT,
            ", ".join(sorted(simbolos)),
        )
        return EXIT_GEMINI_OMITIDO
    if _pantalla_bloqueada():
        logger.warning(
            "[MAIN] Pantalla bloqueada: la descarga terminó, pero no se "
            "lanzará Gemini."
        )
        return EXIT_GEMINI_OMITIDO

    if args.forzar_gemini:
        snapshot = _ultimo_snapshot_5m(logger)
        if snapshot is not None:
            logger.info(
                "[MAIN] --forzar-gemini: se usa el snapshot disponible %s "
                "aunque no sea nuevo.",
                snapshot.name,
            )
    else:
        snapshot = _snapshot_5m_fresco(inicio_wall, logger)

    if snapshot is None:
        logger.warning(
            "[MAIN] Etapa Gemini omitida: no hay snapshot 5m de BTC "
            "disponible en %s (patrón %s).",
            SNAPSHOT_DIR_BTC,
            PATRON_SNAPSHOT_5M,
        )
        return EXIT_GEMINI_OMITIDO

    codigo_gemini = _ejecutar_gemini(logger, snapshot, args.timeout_gemini)
    if codigo_gemini != 0:
        logger.error(
            "[MAIN] Pipeline abortado por fallo de la etapa Gemini: "
            "código_salida=%s duracion_s=%.2f.",
            codigo_gemini,
            time.perf_counter() - inicio_pipeline,
        )
        return codigo_gemini
    return EXIT_GEMINI_OK


def _registrar_fin(logger, codigo_salida: int, inicio_pipeline: float) -> None:
    if codigo_salida == EXIT_GEMINI_OK:
        mensaje_fin = "=== FIN DE PIPELINE: descarga + Gemini completados ==="
    elif codigo_salida == EXIT_GEMINI_OMITIDO:
        mensaje_fin = (
            "=== FIN DE PIPELINE: descarga completada; Gemini no se ejecutó ==="
        )
    else:
        mensaje_fin = "=== FIN DE PIPELINE: descarga completada (sin Gemini) ==="
    logger.info(
        "%s duracion_s=%.2f código_salida=%d.",
        mensaje_fin,
        time.perf_counter() - inicio_pipeline,
        codigo_salida,
    )


def main():
    parser = argparse.ArgumentParser(description="Orquestador maestro del pipeline Binance")
    parser.add_argument("--symbols", nargs="+", default=None, help="Símbolos a procesar")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directorio base de datos (por defecto outputs/data)",
    )
    parser.add_argument(
        "--sin-export",
        dest="exportar",
        action="store_false",
        help="Desactivar exportación",
    )
    parser.add_argument(
        "--sin-gemini",
        dest="gemini",
        action="store_false",
        help="Omitir la etapa de Gemini (solo ingesta y snapshots)",
    )
    parser.add_argument(
        "--timeout-gemini",
        type=float,
        default=ESPERA_GEMINI_S,
        help=(
            "Segundos máximos de la etapa Gemini antes de matarla y cerrar "
            f"Chrome (por defecto {ESPERA_GEMINI_S:.0f})"
        ),
    )
    parser.add_argument(
        "--forzar-gemini",
        dest="forzar_gemini",
        action="store_true",
        help=(
            "Ejecuta Gemini con el último snapshot disponible aunque no "
            "se haya actualizado en esta corrida"
        ),
    )
    parser.add_argument(
        "--timer",
        action="store_true",
        help=(
            "Marca una ejecución del timer: a las 10:00 y 18:00 se descargan "
            "todos los pares; fuera de esas horas, solo BTC."
        ),
    )
    args = parser.parse_args()

    logger = logger_orquestador()
    etl_logger = logger_ingesta()
    inicio = time.perf_counter()
    inicio_wall = time.time()
    simbolos = _resolver_simbolos(args)

    logger.info("=== INICIO DE PIPELINE ===")
    logger.info(
        "[MAIN] Configuración: pid=%s cwd=%s argv=%s symbols=%s data_dir=%s "
        "exportar=%s gemini=%s forzar_gemini=%s timeout_gemini_s=%.0f "
        "python=%s.",
        os.getpid(),
        Path.cwd(),
        sys.argv,
        simbolos if simbolos is not None else "todos los pares",
        args.data_dir or "outputs/data (por defecto)",
        args.exportar,
        args.gemini,
        args.forzar_gemini,
        args.timeout_gemini,
        sys.executable,
    )
    logger.info(
        "[MAIN] Alcance resuelto: timer=%s symbols=%s.",
        args.timer,
        simbolos if simbolos is not None else "todos los pares",
    )
    logger.info(
        "[MAIN] Delegando en sub-orquestador ETL: ingestion_orchestrator_01.ejecutar_pipeline."
    )

    try:
        exito_ingesta = etl_pipeline.ejecutar_pipeline(
            symbols=simbolos,
            data_dir=args.data_dir,
            exportar=args.exportar,
            logger=etl_logger,
        )
    except Exception as e:
        logger.exception("[MAIN] Error crítico en el pipeline de datos: %s", e)
        exito_ingesta = False

    if not exito_ingesta:
        logger.error(
            "[MAIN] La ingesta falló o no procesó datos. Abortando: duracion_s=%.2f, "
            "código_salida=1.",
            time.perf_counter() - inicio,
        )
        sys.exit(1)

    codigo_salida = _ejecutar_etapa_gemini(
        args, logger, inicio_wall, inicio, simbolos
    )
    # Un fallo de Gemini ya fue registrado; no se emite el cierre de éxito.
    if codigo_salida not in (EXIT_DESCARGA_OK, EXIT_GEMINI_OK, EXIT_GEMINI_OMITIDO):
        raise SystemExit(codigo_salida)

    _registrar_fin(logger, codigo_salida, inicio)
    raise SystemExit(codigo_salida)


if __name__ == "__main__":
    main()