"""orchestrator_01.py: Orquestador maestro del pipeline de datos.

Flujo:
1. Ejecuta la ingesta y exportación de snapshots (sub-orquestador ETL).
2. Si la ingesta fue exitosa y esta corrida generó un snapshot 5m nuevo de BTC,
   lanza `gemini_screen_control_v2/suborquestador_00.py` (adjunto + prompt +
   espera + copia + bitácora + gráfica + Telegram).
3. Si la etapa de Gemini falla, propaga su código de salida y lo registra. El
   suborquestador v2 es el único dueño del cierre normal de la pestaña de
   Chrome/Gemini (solo si abrió Chrome); este orquestador solo cierra Chrome
   tras agotar el watchdog, después de matar el grupo de procesos de Gemini.
4. Si la ingesta fue parcial (algún símbolo falló o el sentimiento quedó
   incompleto) pero BTC se procesó, continúa con Gemini y envía un aviso
   best-effort a Telegram.

Códigos de salida:
- 0: descarga completada sin Gemini (o con `--sin-gemini`).
- 2: argumentos inválidos (símbolos vacíos o fuera de whitelist).
- 20: descarga y flujo Gemini completados.
- 21: descarga completada, pero Gemini se omitió (pantalla bloqueada, sin
  snapshot o sin BTC en la corrida).
- 124: la etapa Gemini excedió el watchdog y se mató su grupo.
- Cualquier otro: fallo del pipeline o de Gemini.
"""

import argparse
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(BASE_DIR, "motor_de_datos_api"))

import orquestador_motor_datos_01 as etl_pipeline
import exportador_snapshots_05 as export_outputs
from entorno_grafico_00 import preparar_entorno_grafico
from configuracion_logs_00 import logger_ingesta, logger_orquestador

GEMINI_DIR = BASE_DIR / "gemini_screen_control_v2"
GEMINI_SCRIPT = GEMINI_DIR / "suborquestador_00.py"
GEMINI_CIERRE = GEMINI_DIR / "cierre_chrome_12.py"
NOTIFICA_TELEGRAM = GEMINI_DIR / "notifica_telegram_13.py"
GRAFICA_SCRIPT = GEMINI_DIR / "envia_grafica_telegram_14.py"
GEMINI_PYTHON = BASE_DIR / "venv" / "bin" / "python"
SNAPSHOT_DIR_BTC = BASE_DIR / "outputs" / "btcusdt"
PATRON_SNAPSHOT_5M = "snapshot_*_5.csv"
SIMBOLO_SNAPSHOT = "BTCUSDT"
# El timer procesa todos los pares únicamente en estas horas locales.
HORAS_ALTS = frozenset({10, 18})
# Watchdog de Gemini v2: la suma de timeouts internos de la secuencia
# principal es ~1850 s; con cierre y avisos ronda ~1970 s. v2 además impone un
# deadline global de 2100 s; 2400 s deja margen para matar su grupo y cerrar.
ESPERA_GEMINI_S = 2400.0
TIMEOUT_CIERRE_S = 60.0
TIMEOUT_NOTIFICA_S = 40.0
TIMEOUT_GRAFICA_S = 180.0
GRACIA_TERMINACION_GRUPO_S = 10.0
EXIT_DESCARGA_OK = 0
EXIT_GEMINI_OK = 20
EXIT_GEMINI_OMITIDO = 21
EXIT_GRAFICA_FALLO = 22
EXIT_TIMEOUT_GEMINI = 124
EXIT_GEMINI_NO_DISPONIBLE = 125


def _python_pipeline() -> Path:
    """Intérprete del pipeline, con fallback al Python actual."""
    return GEMINI_PYTHON if GEMINI_PYTHON.exists() else Path(sys.executable)


def _normalizar_y_validar_simbolos(simbolos: list[str]) -> list[str]:
    """Normaliza a mayúsculas, elimina duplicados y exige la whitelist."""
    permitidos = set(etl_pipeline.PARES)
    normalizados: list[str] = []
    for simbolo in simbolos:
        if not isinstance(simbolo, str) or not simbolo.strip():
            raise ValueError("Símbolo vacío o inválido en --symbols.")
        normalizado = simbolo.strip().upper()
        if normalizado not in permitidos:
            raise ValueError(
                f"Símbolo no permitido: {simbolo!r}. "
                f"Permitidos: {', '.join(etl_pipeline.PARES)}."
            )
        if normalizado not in normalizados:
            normalizados.append(normalizado)
    if not normalizados:
        raise ValueError("--symbols requiere al menos un símbolo.")
    return normalizados


def _resolver_simbolos(args, hora: int | None = None) -> list[str] | None:
    """Resuelve el alcance de la descarga, independiente de Gemini.

    - `--symbols` explícito: se valida contra la whitelist y se respeta
      siempre (Telegram, pruebas, manual).
    - Timer (`--timer`) a las 10 u 18: `None`, que el ETL interpreta como
      todos sus pares.
    - Resto de ejecuciones: solo BTC.

    `hora` permite probar la cadencia sin depender del reloj del sistema.
    """
    if args.symbols is not None:
        return _normalizar_y_validar_simbolos(args.symbols)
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


def _validar_snapshot_fresco(
    ruta: Path | None, tf: str, logger, etiqueta: str
) -> bool:
    """Valida por contenido (no por mtime) que el snapshot sea de la corrida."""
    if ruta is None or not ruta.is_file():
        logger.warning("[MAIN] %s no disponible: %s", etiqueta, ruta)
        return False
    ok, motivo = export_outputs.validar_frescura_snapshot(
        ruta, tf, int(time.time() * 1000)
    )
    if not ok:
        logger.warning(
            "[MAIN] %s no es fresco (%s): %s", etiqueta, ruta.name, motivo
        )
        return False
    return True


def _snapshot_5m_fresco(desde: float, logger) -> Path | None:
    """Último snapshot 5m generado en esta corrida y fresco por contenido."""
    if not SNAPSHOT_DIR_BTC.is_dir():
        logger.warning(
            "[MAIN] No existe el directorio de snapshots de BTC: %s", SNAPSHOT_DIR_BTC
        )
        return None
    reciente = _ultimo_snapshot_5m(logger)
    if reciente is None:
        return None
    if reciente.stat().st_mtime < desde:
        logger.info(
            "[MAIN] El snapshot más reciente (%s) no se actualizó en esta corrida.",
            reciente.name,
        )
        return None
    if not _validar_snapshot_fresco(reciente, "5m", logger, "Snapshot 5m"):
        return None
    logger.info(
        "[MAIN] Snapshot 5m fresco de esta corrida detectado: %s.", reciente.name
    )
    return reciente


def _par_snapshots_valido(
    snapshot_5m: Path | None, logger, contexto: str
) -> tuple[Path, Path] | None:
    """Valida 5m y su 12h emparejado por contenido antes de usarlos."""
    if snapshot_5m is None:
        return None
    if not _validar_snapshot_fresco(
        snapshot_5m, "5m", logger, f"Snapshot 5m ({contexto})"
    ):
        return None
    snapshot_12h = _snapshot_12h_emparejado(snapshot_5m)
    if snapshot_12h is None:
        logger.warning(
            "[MAIN] %s: falta el snapshot 12h emparejado de %s.",
            contexto,
            snapshot_5m.name,
        )
        return None
    if not _validar_snapshot_fresco(
        snapshot_12h, "12h", logger, f"Snapshot 12h ({contexto})"
    ):
        return None
    return snapshot_5m, snapshot_12h


def _cerrar_pipes(proceso: subprocess.Popen) -> None:
    """Cierra los pipes de un proceso para no dejar descriptores abiertos."""
    for flujo in (proceso.stdin, proceso.stdout, proceso.stderr):
        if flujo is not None:
            try:
                flujo.close()
            except OSError:
                pass


def _terminar_grupo(
    proceso: subprocess.Popen,
    logger,
    etiqueta: str,
    gracia_s: float = GRACIA_TERMINACION_GRUPO_S,
) -> None:
    """Termina el grupo del proceso: SIGTERM al pgid, gracia y SIGKILL."""
    pgid = proceso.pid
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        proceso.wait()
        return
    except OSError:
        logger.exception(
            "[MAIN] %s: no se pudo enviar SIGTERM al grupo %s.", etiqueta, pgid
        )
        return
    logger.warning(
        "[MAIN] %s: timeout; SIGTERM al grupo %s (gracia %.0f s).",
        etiqueta,
        pgid,
        gracia_s,
    )
    try:
        proceso.wait(timeout=gracia_s)
    except subprocess.TimeoutExpired:
        pass

    # Aunque el hijo directo haya salido, puede quedar algún nieto en el grupo.
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        logger.exception(
            "[MAIN] %s: no se pudo enviar SIGKILL al grupo %s.", etiqueta, pgid
        )
    else:
        logger.error(
            "[MAIN] %s: quedaban procesos del grupo %s tras SIGTERM; SIGKILL enviado.",
            etiqueta,
            pgid,
        )

    if proceso.poll() is None:
        try:
            proceso.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            logger.error(
                "[MAIN] %s: el proceso %s no fue recolectado tras SIGKILL.",
                etiqueta,
                pgid,
            )


def _ejecutar_en_grupo(
    comando: list[str],
    logger,
    timeout_s: float,
    etiqueta: str,
    *,
    capturar: bool = True,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    """Ejecuta un comando en su propia sesión y mata su grupo si expira."""
    kwargs: dict = {
        "cwd": str(cwd) if cwd is not None else None,
        "start_new_session": True,
    }
    if capturar:
        kwargs.update(
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    proceso = subprocess.Popen(comando, **kwargs)
    try:
        stdout, stderr = proceso.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _terminar_grupo(proceso, logger, etiqueta)
        if capturar:
            try:
                stdout, stderr = proceso.communicate(timeout=5.0)
            except (subprocess.TimeoutExpired, ValueError, OSError):
                stdout, stderr = None, None
                _cerrar_pipes(proceso)
        else:
            stdout, stderr = None, None
        raise
    return subprocess.CompletedProcess(
        comando, proceso.returncode, stdout, stderr
    )


def _cerrar_chrome(logger) -> None:
    """Cierra la pestaña actual de Gemini tras un timeout del watchdog.

    En terminaciones normales el cierre lo hace el suborquestador v2, que es
    el único dueño del ciclo de vida de la pestaña que abrió.
    """
    preparar_entorno_grafico()
    if not GEMINI_CIERRE.exists():
        logger.warning("[MAIN] No existe %s; Chrome no se cierra.", GEMINI_CIERRE)
        return
    try:
        resultado = _ejecutar_en_grupo(
            [str(_python_pipeline()), str(GEMINI_CIERRE)],
            logger,
            TIMEOUT_CIERRE_S,
            "cierre_chrome_12",
            capturar=True,
            cwd=BASE_DIR,
        )
    except subprocess.TimeoutExpired:
        logger.error(
            "[MAIN] El cierre de Chrome excedió %.0f s; se omite.", TIMEOUT_CIERRE_S
        )
        return
    except Exception:
        logger.exception("[MAIN] No se pudo ejecutar el cierre de Chrome.")
        return
    salida = (resultado.stdout or resultado.stderr or "").strip()
    if resultado.returncode == 0:
        logger.info(
            "[MAIN] Chrome cerrado tras el timeout de Gemini: %s",
            salida or "(sin salida)",
        )
    else:
        logger.error(
            "[MAIN] El cierre de Chrome devolvió código %s: %s",
            resultado.returncode,
            salida or "(sin salida)",
        )


def _ejecutar_gemini(
    logger, snapshot: Path, snapshot_12h: Path, timeout_s: float
) -> int:
    """Lanza el flujo de Gemini en su propio grupo y devuelve su código."""
    if not GEMINI_SCRIPT.exists():
        logger.error("[MAIN] No existe el flujo de Gemini: %s", GEMINI_SCRIPT)
        return EXIT_GEMINI_NO_DISPONIBLE

    preparar_entorno_grafico()
    comando = [
        str(_python_pipeline()),
        str(GEMINI_SCRIPT),
        "--snapshot-5m",
        str(snapshot),
        "--snapshot-12h",
        str(snapshot_12h),
    ]
    logger.info(
        "[MAIN] Etapa Gemini: snapshot_5m=%s snapshot_12h=%s timeout_s=%.0f "
        "comando=%s",
        snapshot.name,
        snapshot_12h.name,
        timeout_s,
        " ".join(comando),
    )
    inicio = time.perf_counter()
    try:
        proceso = subprocess.Popen(
            comando,
            cwd=str(BASE_DIR),
            start_new_session=True,
        )
    except Exception:
        logger.exception("[MAIN] No se pudo lanzar la etapa Gemini.")
        return 1

    try:
        proceso.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        logger.error(
            "[MAIN] La etapa Gemini excedió %.0f s; se mata su grupo y se cierra "
            "Chrome antes de abortar el pipeline.",
            timeout_s,
        )
        _terminar_grupo(proceso, logger, "etapa Gemini")
        _cerrar_chrome(logger)
        return EXIT_TIMEOUT_GEMINI

    duracion = time.perf_counter() - inicio
    if proceso.returncode != 0:
        logger.error(
            "[MAIN] La etapa Gemini falló: código=%s duracion_s=%.2f. El cierre "
            "de Chrome quedó a cargo del suborquestador v2.",
            proceso.returncode,
            duracion,
        )
        return proceso.returncode

    logger.info(
        "[MAIN] Etapa Gemini completada: duracion_s=%.2f.", duracion
    )
    return 0


def _snapshot_12h_emparejado(snapshot_5m: Path) -> Path | None:
    """Devuelve el snapshot 12h de la misma corrida que `snapshot_5m`."""
    sufijo = "_5.csv"
    if not snapshot_5m.name.endswith(sufijo):
        return None
    candidato = snapshot_5m.with_name(
        snapshot_5m.name[: -len(sufijo)] + "_720.csv"
    )
    return candidato if candidato.is_file() else None


def _ejecutar_grafica(
    logger, snapshot: Path, snapshot_12h: Path
) -> int:
    """Genera y envía la gráfica local de Bollinger sin abrir Gemini/Chrome."""
    if not GRAFICA_SCRIPT.exists():
        logger.error(
            "[MAIN] No existe el generador de gráfica: %s", GRAFICA_SCRIPT
        )
        return EXIT_GRAFICA_FALLO

    comando = [
        str(_python_pipeline()),
        str(GRAFICA_SCRIPT),
        "--snapshot-5m",
        str(snapshot),
        "--snapshot-12h",
        str(snapshot_12h),
    ]
    logger.info(
        "[MAIN] Etapa gráfica: snapshot_5m=%s snapshot_12h=%s comando=%s",
        snapshot.name,
        snapshot_12h.name,
        " ".join(comando),
    )
    inicio = time.perf_counter()
    try:
        resultado = _ejecutar_en_grupo(
            comando,
            logger,
            TIMEOUT_GRAFICA_S,
            "envia_grafica_telegram_14",
            capturar=True,
            cwd=BASE_DIR,
        )
    except subprocess.TimeoutExpired:
        logger.error(
            "[MAIN] La gráfica local excedió %.0f s; se aborta.",
            TIMEOUT_GRAFICA_S,
        )
        return EXIT_GRAFICA_FALLO
    except Exception:
        logger.exception("[MAIN] No se pudo ejecutar la gráfica local.")
        return EXIT_GRAFICA_FALLO
    duracion = time.perf_counter() - inicio
    if resultado.returncode != 0:
        salida = (resultado.stderr or resultado.stdout or "").strip()
        logger.error(
            "[MAIN] La gráfica local falló: código=%s duracion_s=%.2f salida=%s",
            resultado.returncode,
            duracion,
            salida or "(sin salida)",
        )
        return EXIT_GRAFICA_FALLO
    logger.info(
        "[MAIN] Gráfica local generada y enviada a Telegram: duracion_s=%.2f.",
        duracion,
    )
    return 0


def _ejecutar_etapa_grafica(
    logger,
    inicio_wall: float,
    btc_procesado: bool,
    exportar: bool,
) -> int:
    """Descarga + gráfica local; no envía nada si la descarga no sirvió."""
    if not exportar:
        logger.warning(
            "[MAIN] Gráfica omitida: --sin-export no genera snapshots nuevos."
        )
        return EXIT_GRAFICA_FALLO
    if not btc_procesado:
        logger.warning(
            "[MAIN] Gráfica omitida: %s no se procesó correctamente en esta corrida.",
            SIMBOLO_SNAPSHOT,
        )
        return EXIT_GRAFICA_FALLO
    snapshot = _snapshot_5m_fresco(inicio_wall, logger)
    par = _par_snapshots_valido(snapshot, logger, "gráfica")
    if par is None:
        logger.warning(
            "[MAIN] Gráfica omitida: no hay par 5m/12h fresco de BTC en %s.",
            SNAPSHOT_DIR_BTC,
        )
        return EXIT_GRAFICA_FALLO
    snapshot, snapshot_12h = par
    return _ejecutar_grafica(logger, snapshot, snapshot_12h)


def _resumen_ingesta_parcial(resultado) -> str:
    """Resume fallos de símbolos o sentimiento incompleto para Telegram."""
    partes: list[str] = []
    fallos = getattr(resultado, "fallos", None) or {}
    if fallos:
        detalle = "; ".join(
            f"{simbolo}: {motivo}" for simbolo, motivo in sorted(fallos.items())
        )
        partes.append("fallos: " + detalle)
    sentimiento = getattr(resultado, "sentimiento_incompleto", None) or []
    if sentimiento:
        partes.append("sentimiento incompleto: " + "; ".join(sentimiento))
    if not partes:
        return ""
    procesados = getattr(resultado, "simbolos_procesados", None) or []
    lista = ", ".join(procesados) if procesados else "(ninguno)"
    return f"⚠️ Ingesta parcial (procesados: {lista}): " + " | ".join(partes)


def _notificar_telegram(logger, mensaje: str) -> None:
    """Envía un aviso best-effort sin abortar el pipeline si falla."""
    if not NOTIFICA_TELEGRAM.exists():
        logger.warning(
            "[MAIN] No existe %s; no se envía aviso a Telegram.", NOTIFICA_TELEGRAM
        )
        return
    try:
        resultado = _ejecutar_en_grupo(
            [str(_python_pipeline()), str(NOTIFICA_TELEGRAM), "--mensaje", mensaje],
            logger,
            TIMEOUT_NOTIFICA_S,
            "notifica_telegram_13",
            capturar=True,
            cwd=BASE_DIR,
        )
    except Exception as exc:
        logger.warning("[MAIN] No se pudo enviar aviso a Telegram: %s", exc)
        return
    if resultado.returncode != 0:
        salida = (resultado.stderr or resultado.stdout or "").strip()
        logger.warning(
            "[MAIN] Aviso a Telegram falló (código=%s): %s",
            resultado.returncode,
            salida or "(sin salida)",
        )
    else:
        logger.info("[MAIN] Aviso de ingesta parcial enviado a Telegram.")


def _ejecutar_etapa_gemini(
    args,
    logger,
    inicio_wall: float,
    inicio_pipeline: float,
    simbolos: list[str] | None,
    btc_procesado: bool = True,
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
    if not btc_procesado:
        logger.warning(
            "[MAIN] Etapa Gemini omitida: %s no se procesó correctamente en "
            "esta corrida.",
            SIMBOLO_SNAPSHOT,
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

    contexto = "forzar-gemini" if args.forzar_gemini else "corrida"
    if args.forzar_gemini:
        snapshot = _ultimo_snapshot_5m(logger)
        if snapshot is not None:
            logger.info(
                "[MAIN] --forzar-gemini: candidato %s (se valida frescura).",
                snapshot.name,
            )
    else:
        snapshot = _snapshot_5m_fresco(inicio_wall, logger)

    par = _par_snapshots_valido(snapshot, logger, contexto)
    if par is None:
        logger.warning(
            "[MAIN] Etapa Gemini omitida: no hay par de snapshots 5m/12h "
            "fresco de BTC en %s (patrón %s).",
            SNAPSHOT_DIR_BTC,
            PATRON_SNAPSHOT_5M,
        )
        return EXIT_GEMINI_OMITIDO
    snapshot, snapshot_12h = par

    codigo_gemini = _ejecutar_gemini(
        logger, snapshot, snapshot_12h, args.timeout_gemini
    )
    if codigo_gemini != 0:
        logger.error(
            "[MAIN] Pipeline abortado por fallo de la etapa Gemini: "
            "código_salida=%s duracion_s=%.2f.",
            codigo_gemini,
            time.perf_counter() - inicio_pipeline,
        )
        return codigo_gemini
    return EXIT_GEMINI_OK


def _registrar_fin(
    logger,
    codigo_salida: int,
    inicio_pipeline: float,
    con_grafica: bool = False,
) -> None:
    if codigo_salida == EXIT_GEMINI_OK:
        mensaje_fin = "=== FIN DE PIPELINE: descarga + Gemini completados ==="
    elif codigo_salida == EXIT_GEMINI_OMITIDO:
        mensaje_fin = (
            "=== FIN DE PIPELINE: descarga completada; Gemini no se ejecutó ==="
        )
    elif con_grafica:
        mensaje_fin = "=== FIN DE PIPELINE: descarga + gráfica completadas ==="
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
        "--enviar-grafica",
        dest="enviar_grafica",
        action="store_true",
        help=(
            "Tras la ingesta exitosa, genera y envía la gráfica local de "
            "Bollinger por Telegram (usar junto con --sin-gemini)"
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
    if args.enviar_grafica and args.gemini:
        logger.error(
            "[MAIN] Argumentos inválidos: --enviar-grafica requiere --sin-gemini."
        )
        print(
            "[ERROR] --enviar-grafica requiere --sin-gemini.",
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(2)
    try:
        simbolos = _resolver_simbolos(args)
    except ValueError as exc:
        logger.error("[MAIN] Argumentos inválidos: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        raise SystemExit(2)
    inicio = time.perf_counter()
    inicio_wall = time.time()

    logger.info("=== INICIO DE PIPELINE ===")
    logger.info(
        "[MAIN] Configuración: pid=%s cwd=%s argv=%s symbols=%s data_dir=%s "
        "exportar=%s gemini=%s forzar_gemini=%s enviar_grafica=%s "
        "timeout_gemini_s=%.0f python=%s.",
        os.getpid(),
        Path.cwd(),
        sys.argv,
        simbolos if simbolos is not None else "todos los pares",
        args.data_dir or "outputs/data (por defecto)",
        args.exportar,
        args.gemini,
        args.forzar_gemini,
        args.enviar_grafica,
        args.timeout_gemini,
        sys.executable,
    )
    logger.info(
        "[MAIN] Alcance resuelto: timer=%s symbols=%s.",
        args.timer,
        simbolos if simbolos is not None else "todos los pares",
    )
    logger.info(
        "[MAIN] Delegando en sub-orquestador ETL: orquestador_motor_datos_01.ejecutar_pipeline."
    )

    resultado = None
    try:
        resultado = etl_pipeline.ejecutar_pipeline(
            symbols=simbolos,
            data_dir=args.data_dir,
            exportar=args.exportar,
            logger=etl_logger,
        )
    except Exception as e:
        logger.exception("[MAIN] Error crítico en el pipeline de datos: %s", e)

    if resultado is None or not resultado:
        fallos = getattr(resultado, "fallos", None) or {}
        logger.error(
            "[MAIN] La ingesta falló o no procesó datos%s. Abortando: "
            "duracion_s=%.2f, código_salida=1.",
            f" (fallos={fallos})" if fallos else "",
            time.perf_counter() - inicio,
        )
        sys.exit(1)

    if not resultado.completo:
        aviso = _resumen_ingesta_parcial(resultado)
        if aviso:
            logger.warning("[MAIN] %s", aviso)
            _notificar_telegram(logger, aviso)

    btc_procesado = SIMBOLO_SNAPSHOT in resultado.simbolos_procesados
    if args.enviar_grafica:
        codigo_salida = _ejecutar_etapa_grafica(
            logger,
            inicio_wall,
            btc_procesado=btc_procesado,
            exportar=args.exportar,
        )
    else:
        codigo_salida = _ejecutar_etapa_gemini(
            args,
            logger,
            inicio_wall,
            inicio,
            simbolos,
            btc_procesado=btc_procesado,
        )
    # Un fallo de Gemini o de la gráfica ya fue registrado; no se emite el cierre de éxito.
    if codigo_salida not in (EXIT_DESCARGA_OK, EXIT_GEMINI_OK, EXIT_GEMINI_OMITIDO):
        raise SystemExit(codigo_salida)

    _registrar_fin(
        logger, codigo_salida, inicio, con_grafica=args.enviar_grafica
    )
    raise SystemExit(codigo_salida)


if __name__ == "__main__":
    main()