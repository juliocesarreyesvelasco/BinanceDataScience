"""suborquestador_00.py: Control de pantalla de Gemini v2.

Flujo:
1. Ejecuta `abre_chrome_01.py` (tecla Windows, "chrome", Enter).
2. Ejecuta `validacion_chrome_gemini_02.py` con una espera acotada, que
   confirma la página de Gemini por OCR y la sesión iniciada ("Probar").
   Si detecta sesión no confirmada, ejecuta `inicia_sesion_15.py`,
   `inicia_sesion_siguiente_16.py` e `inicia_sesion_contraseña_17.py`, y
   revalida antes de continuar.
3. Ejecuta `abre_cuaderno_03.py`, que localiza `TradingBitcoin` por OCR y
   hace clic en su centro.
4. Ejecuta `abre_conversacion_04.py`, que hace el clic fijo en la primera
   conversación del cuaderno.
5. Ejecuta `adjunta_archivo_05.py`, que localiza el `+` por forma, lo pulsa
   y elige `Subir archivos` por OCR. Deja abierto el diálogo del archivo.
6. Ejecuta `adjunta_envia_prompt_06.py`, que resuelve el último par de
   snapshots 5 min y 12 h de `outputs/btcusdt`, los adjunta con Enter,
   escribe el prompt con sus nombres reales, lo envía y espera 30 s.
7. Ejecuta `valida_microfono_07.py`, que sondea cada 5 s la aparición del
   micrófono en el composer; si a los 2 minutos no aparece, busca por OCR
   `Pregunta a Gemini` y `Automático`. Entre ambos pasos el máximo es 5 min
   (30 s de espera del paso 6 + 270 s de sondeo).
8. Ejecuta `copia_respuesta_08.py`, que desplaza la conversación, pulsa el
   icono de copiar y valida el portapapeles sin liberarlo.
9. Ejecuta `registra_envia_respuesta_09.py`, que guarda la respuesta en
   `outputs/bitacora_gemini.md`, separa alcista, bajista y conclusión, y envía
   los textos a Telegram.
10. Ejecuta `envia_grafica_telegram_14.py`, que lee ambos snapshots en CPU, genera
    la gráfica local de Bandas de Bollinger 5m/30m/12h, la guarda en
    `outputs/imagenes` y envía sus bytes a Telegram.
11. Se detiene en el primer fallo y propaga un código distinto de cero.
12. Al terminar (éxito, fallo o timeout) cierra la pestaña actual de
    Chrome/Gemini mediante `cierre_chrome_12.py`; si Ctrl+W no basta, fuerza
    el cierre de la ventana y del proceso de Chrome.
13. Ante un fallo duro o un envío parcial, envía un aviso corto a Telegram con
    `notifica_telegram_13.py`.
14. Impone un deadline global (`DEADLINE_GLOBAL_S`); si se agota, mata el
    grupo del paso en curso y termina con `EXIT_TIEMPO_AGOTADO`.

El suborquestador no ejecuta clics, OCR ni capturas: solo coordina y decide.

Uso:
    venv/bin/python gemini_screen_control_v2/suborquestador_00.py [--debug]

Códigos de salida:
- 0: flujo completado; prompt enviado, respuesta copiada y enviada.
- 1: fallo de entorno o de ejecución (timeout, proceso no disponible).
- 2: no se pudo ejecutar la secuencia de apertura de Chrome.
- 3: la barra de direcciones no muestra Gemini.
- 4: Gemini visible, pero la sesión no está confirmada.
- 5: no se pudo localizar/abrir el cuaderno `TradingBitcoin`.
- 6: fallo al hacer el clic fijo en la primera conversación.
- 7: no se localizó el símbolo `+` en el compositor.
- 8: no se localizó `Subir archivos` en el menú del `+`.
- 9: no hay un par de snapshots 5m/12h válido en `outputs/btcusdt`.
- 10: fallo al seleccionar o adjuntar los snapshots en el diálogo.
- 11: fallo al escribir o enviar el prompt en el composer.
- 12: no se detectó el micrófono ni las leyendas de fin dentro del plazo.
- 13: no se localizó el icono de copiar en la respuesta.
- 14: el portapapeles no contiene una respuesta válida.
- 15: no se pudo escribir la bitácora de la respuesta.
- 16: la respuesta no contiene secciones reconocibles para enviar.
- 17: no se pudo enviar nada a Telegram.
- 18: el flujo terminó bien pero no se pudo cerrar la pestaña de Chrome/Gemini.
- 19: se agotó el deadline global del flujo.
- 20: no se pudo generar o enviar la gráfica local de Bollinger.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from entorno_grafico_00 import preparar_entorno_grafico  # noqa: E402

LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.suborquestador"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

ABRE_CHROME = BASE_DIR / "abre_chrome_01.py"
VALIDACION = BASE_DIR / "validacion_chrome_gemini_02.py"
INICIA_SESION = BASE_DIR / "inicia_sesion_15.py"
INICIA_SESION_SIGUIENTE = BASE_DIR / "inicia_sesion_siguiente_16.py"
INICIA_SESION_CONTRASENA = BASE_DIR / "inicia_sesion_contraseña_17.py"
ABRE_CUADERNO = BASE_DIR / "abre_cuaderno_03.py"
ABRE_CONVERSACION = BASE_DIR / "abre_conversacion_04.py"
ADJUNTA_ARCHIVO = BASE_DIR / "adjunta_archivo_05.py"
ADJUNTA_ENVIA_PROMPT = BASE_DIR / "adjunta_envia_prompt_06.py"
VALIDA_MICROFONO = BASE_DIR / "valida_microfono_07.py"
COPIA_RESPUESTA = BASE_DIR / "copia_respuesta_08.py"
REGISTRA_ENVIA = BASE_DIR / "registra_envia_respuesta_09.py"
GRAFICA_BOLLINGER = BASE_DIR / "envia_grafica_telegram_14.py"
CIERRE_CHROME = BASE_DIR / "cierre_chrome_12.py"
NOTIFICA_TELEGRAM = BASE_DIR / "notifica_telegram_13.py"
PYTHON_VENV = PROJECT_ROOT / "venv" / "bin" / "python"

# Chrome puede tardar en abrir y cargar la página; la validación sondea dentro
# de esta ventana sin relanzar el OCR en cada intento.
ESPERA_VALIDACION_S = 45.0
ESPERA_CUADERNO_S = 8.0
ESPERA_COMER_S = 15.0
# 5 min (300 s) desde el envío del prompt: 30 s de espera en el paso 6 y
# 270 s máximos de sondeo del micrófono/respaldo OCR en el paso 7.
ESPERA_RESPUESTA_MAX_S = 270.0
TIMEOUT_APERTURA_S = 40.0
TIMEOUT_VALIDACION_S = 120.0
TIMEOUT_LOGIN_S = 45.0
TIMEOUT_CUADERNO_S = 90.0
TIMEOUT_CONVERSACION_S = 40.0
TIMEOUT_ADJUNTA_S = 120.0
TIMEOUT_ENVIA_S = 210.0
TIMEOUT_MICROFONO_S = ESPERA_RESPUESTA_MAX_S + 60.0
TIMEOUT_COPIA_S = 240.0
TIMEOUT_REGISTRA_S = 360.0
TIMEOUT_GRAFICA_S = 120.0
TIMEOUT_CIERRE_S = 80.0
TIMEOUT_NOTIFICA_S = 40.0
# Stretch total del flujo: suma de timeouts internos ~1850 s + limpieza/avisos
# ~1970 s; el watchdog del orquestador espera 2400 s.
DEADLINE_GLOBAL_S = 2100.0
GRACIA_TERMINACION_GRUPO_S = 10.0

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_APERTURA = 2
EXIT_PAGINA = 3
EXIT_SESION = 4
EXIT_CUADERNO = 5
EXIT_CONVERSACION = 6
EXIT_MAS = 7
EXIT_SUBIR = 8
EXIT_SNAPSHOT = 9
EXIT_ADJUNTO = 10
EXIT_PROMPT = 11
EXIT_MICROFONO = 12
EXIT_COPIAR = 13
EXIT_PORTAPAPELES = 14
EXIT_BITACORA = 15
EXIT_SECCIONES = 16
EXIT_TELEGRAM = 17
EXIT_CIERRE_CHROME = 18
EXIT_TIEMPO_AGOTADO = 19
EXIT_GRAFICA = 20

MENSAJES_ERROR = {
    EXIT_ENTORNO: "fallo de entorno o de ejecución",
    EXIT_APERTURA: "no se pudo ejecutar la secuencia de apertura de Chrome",
    EXIT_PAGINA: "la barra de direcciones no muestra Gemini",
    EXIT_SESION: (
        "Gemini visible, pero la sesión no está confirmada "
        "(falló el inicio de sesión automático)"
    ),
    EXIT_CUADERNO: "no se pudo localizar/abrir el cuaderno TradingBitcoin",
    EXIT_CONVERSACION: "fallo al hacer el clic fijo en la primera conversación",
    EXIT_MAS: "no se localizó el símbolo '+' en el compositor",
    EXIT_SUBIR: "no se localizó 'Subir archivos' en el menú del '+'",
    EXIT_SNAPSHOT: "no hay un par de snapshots 5m/12h válido en outputs/btcusdt",
    EXIT_ADJUNTO: "fallo al seleccionar o adjuntar los snapshots en el diálogo",
    EXIT_PROMPT: "fallo al escribir o enviar el prompt en el composer",
    EXIT_MICROFONO: "no se detectó el micrófono ni las leyendas de fin dentro del tiempo máximo de espera",
    EXIT_COPIAR: "no se localizó el icono de copiar en la respuesta",
    EXIT_PORTAPAPELES: "el portapapeles no contiene una respuesta válida",
    EXIT_BITACORA: "no se pudo escribir la bitácora de la respuesta",
    EXIT_SECCIONES: "la respuesta no contiene secciones reconocibles para enviar",
    EXIT_TELEGRAM: "no se pudo enviar nada a Telegram",
    EXIT_TIEMPO_AGOTADO: "se agotó el deadline global del flujo",
    EXIT_GRAFICA: "no se pudo generar o enviar la gráfica local de Bollinger",
}

LOGGER = logging.getLogger(LOGGER_BASE)


class TiempoAgotadoFlujo(RuntimeError):
    """El flujo completo superó `DEADLINE_GLOBAL_S`."""


def _configurar_logging(nivel: int, consola: bool) -> None:
    """Escribe `logs/gemini.log`; con `consola` duplica el detalle en stderr."""
    LOG_DIR.mkdir(exist_ok=True)
    logger_raiz = logging.getLogger("gemini_screen_control_v2")
    logger_raiz.setLevel(logging.DEBUG)
    logger_raiz.propagate = False

    ruta = str(GEMINI_LOG)
    archivo = next(
        (
            handler
            for handler in logger_raiz.handlers
            if getattr(handler, "baseFilename", None) == ruta
        ),
        None,
    )
    if archivo is None:
        archivo = logging.FileHandler(GEMINI_LOG, encoding="utf-8")
        archivo.setFormatter(logging.Formatter(FORMATO_LOG))
        logger_raiz.addHandler(archivo)
    archivo.setLevel(logging.INFO)

    if consola and not any(
        getattr(handler, "_consola_v2", False) for handler in logger_raiz.handlers
    ):
        consola_handler = logging.StreamHandler()
        consola_handler.setFormatter(logging.Formatter(FORMATO_LOG))
        consola_handler._consola_v2 = True  # type: ignore[attr-defined]
        consola_handler.setLevel(logging.DEBUG)
        logger_raiz.addHandler(consola_handler)

    LOGGER.setLevel(nivel)


def _python_pipeline() -> Path:
    """Intérprete del proyecto, con fallback al Python actual."""
    return PYTHON_VENV if PYTHON_VENV.exists() else Path(sys.executable)


def _terminar_grupo(
    proceso: subprocess.Popen,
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
        LOGGER.exception(
            "%s: no se pudo enviar SIGTERM al grupo %s.", etiqueta, pgid
        )
        return
    LOGGER.warning(
        "%s: timeout; SIGTERM al grupo %s (gracia %.0f s).",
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
        LOGGER.exception(
            "%s: no se pudo enviar SIGKILL al grupo %s.", etiqueta, pgid
        )
    else:
        LOGGER.error(
            "%s: quedaban procesos del grupo %s tras SIGTERM; SIGKILL enviado.",
            etiqueta,
            pgid,
        )

    if proceso.poll() is None:
        try:
            proceso.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            LOGGER.error(
                "%s: el proceso %s no fue recolectado tras SIGKILL.",
                etiqueta,
                pgid,
            )


def _ejecutar(
    script: Path,
    argumentos: list[str],
    timeout_s: float,
    etiqueta: str,
    deadline: float | None = None,
) -> subprocess.CompletedProcess:
    """Lanza un script hijo en su propia sesión y normaliza el resultado."""
    if not script.exists():
        raise RuntimeError(f"No existe el script de {etiqueta}: {script}")

    timeout_efectivo = float(timeout_s)
    vence_por_deadline = False
    if deadline is not None:
        restante = deadline - time.monotonic()
        if restante <= 0:
            raise TiempoAgotadoFlujo(
                f"{etiqueta}: deadline global de {DEADLINE_GLOBAL_S:.0f} s "
                "agotado antes de iniciar."
            )
        if restante <= timeout_efectivo:
            timeout_efectivo = restante
            vence_por_deadline = True

    comando = [str(_python_pipeline()), str(script), *argumentos]
    LOGGER.debug("Ejecutando %s: %s", etiqueta, " ".join(comando))
    inicio = time.perf_counter()
    try:
        proceso = subprocess.Popen(
            comando,
            cwd=str(PROJECT_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        raise RuntimeError(f"No se pudo lanzar {etiqueta}: {exc}") from exc

    try:
        stdout, stderr = proceso.communicate(timeout=timeout_efectivo)
    except subprocess.TimeoutExpired:
        _terminar_grupo(proceso, etiqueta)
        try:
            proceso.communicate(timeout=5.0)
        except (subprocess.TimeoutExpired, ValueError, OSError):
            for flujo in (proceso.stdout, proceso.stderr):
                if flujo is not None:
                    flujo.close()
        if vence_por_deadline:
            raise TiempoAgotadoFlujo(
                f"{etiqueta} excedió el deadline global de "
                f"{DEADLINE_GLOBAL_S:.0f} s."
            ) from None
        raise RuntimeError(
            f"{etiqueta} excedió {timeout_s:.0f} s sin terminar."
        ) from None

    resultado = subprocess.CompletedProcess(
        comando, proceso.returncode, stdout, stderr
    )
    duracion = time.perf_counter() - inicio
    salida = (resultado.stdout or "").strip()
    error = (resultado.stderr or "").strip()
    if salida:
        LOGGER.debug("Salida de %s: %s", etiqueta, salida)
    if error:
        LOGGER.debug("stderr de %s: %s", etiqueta, error)
    LOGGER.info(
        "%s terminó: codigo=%s duracion_s=%.2f.",
        etiqueta,
        resultado.returncode,
        duracion,
    )
    return resultado


def _ultimo_json(salida: str) -> dict[str, object]:
    """Recupera el último objeto JSON impreso por un script hijo."""
    for linea in reversed((salida or "").strip().splitlines()):
        linea = linea.strip()
        if not linea.startswith("{"):
            continue
        try:
            datos = json.loads(linea)
        except ValueError:
            continue
        if isinstance(datos, dict):
            return datos
    return {}


def _notificar(mensaje: str) -> bool:
    """Envía un aviso corto a Telegram; un fallo aquí nunca aborta el flujo."""
    try:
        resultado = _ejecutar(
            NOTIFICA_TELEGRAM,
            ["--mensaje", mensaje],
            TIMEOUT_NOTIFICA_S,
            "notifica_telegram_13",
        )
    except Exception as exc:
        LOGGER.warning("No se pudo enviar aviso a Telegram: %s", exc)
        return False
    if resultado.returncode != 0:
        LOGGER.warning(
            "Aviso a Telegram falló (codigo=%s).", resultado.returncode
        )
        return False
    return True


def _resumen_parcial(datos: dict[str, object]) -> str:
    """Construye un aviso si algún envío o sección quedó incompleto."""
    partes: list[str] = []
    envios = datos.get("envios") or {}
    if isinstance(envios, dict):
        for nombre, estado in envios.items():
            if isinstance(estado, dict):
                ok = bool(estado.get("ok"))
                detalle = str(estado.get("detalle") or "")
            else:
                ok = bool(estado)
                detalle = ""
            if not ok:
                partes.append(
                    f"{nombre}: falló ({detalle})" if detalle else f"{nombre}: falló"
                )
    faltantes = datos.get("faltantes") or []
    if isinstance(faltantes, list) and faltantes:
        partes.append("faltantes: " + ", ".join(str(x) for x in faltantes))
    if not partes:
        return ""
    return "⚠️ Gemini respondió parcialmente: " + "; ".join(partes)


def _cerrar_pestana_chrome(argumentos_hijos: list[str]) -> bool:
    """Cierra Chrome/Gemini (pestaña o ventana completa como fallback)."""
    try:
        resultado = _ejecutar(
            CIERRE_CHROME,
            argumentos_hijos,
            TIMEOUT_CIERRE_S,
            "cierre_chrome_12",
        )
    except Exception as exc:
        LOGGER.exception("No se pudo cerrar la pestaña de Chrome: %s", exc)
        return False
    return resultado.returncode == 0


def ejecutar(
    argumentos_hijos: list[str],
    snapshot_5m: str | None = None,
    snapshot_12h: str | None = None,
) -> int:
    """Ejecuta el flujo, cierra Chrome y avisa fallos o envíos parciales."""
    inicio = time.perf_counter()
    deadline = time.monotonic() + DEADLINE_GLOBAL_S
    estado = {"chrome_abierto": False}
    codigo = EXIT_ENTORNO
    try:
        codigo = _ejecutar_flujo(
            argumentos_hijos, deadline, estado, snapshot_5m, snapshot_12h
        )
    except TiempoAgotadoFlujo as exc:
        LOGGER.error("Deadline global agotado: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        _notificar(f"❌ Error flujo Gemini: {exc}")
        codigo = EXIT_TIEMPO_AGOTADO
    except Exception as exc:
        LOGGER.exception("Suborquestador abortado en el flujo: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        _notificar(f"❌ Error flujo Gemini: {exc}")
        codigo = EXIT_ENTORNO
    else:
        if codigo != EXIT_OK:
            mensaje = MENSAJES_ERROR.get(
                codigo, f"código de salida {codigo}"
            )
            LOGGER.error("Flujo fallido (codigo=%d): %s.", codigo, mensaje)
            _notificar(f"❌ Error flujo Gemini: {mensaje}")
    finally:
        if estado["chrome_abierto"]:
            if not _cerrar_pestana_chrome(argumentos_hijos):
                _notificar(
                    "⚠️ No se pudo cerrar Chrome/Gemini al finalizar el flujo "
                    f"(fallbacks agotados). Código de salida: {codigo}."
                )
                if codigo == EXIT_OK:
                    codigo = EXIT_CIERRE_CHROME
        else:
            LOGGER.info(
                "Chrome no fue abierto por este flujo; se omite el cierre "
                "de la pestaña."
            )

    LOGGER.info(
        "Flujo terminado: codigo=%d duracion_s=%.2f.",
        codigo,
        time.perf_counter() - inicio,
    )
    return codigo


def _ejecutar_flujo(
    argumentos_hijos: list[str],
    deadline: float,
    estado: dict[str, bool],
    snapshot_5m: str | None = None,
    snapshot_12h: str | None = None,
) -> int:
    """Ejecuta apertura, validación, adjunto, prompt, copia, textos y gráfica."""
    inicio = time.perf_counter()
    argumentos_snapshot: list[str] = []
    if snapshot_5m and snapshot_12h:
        argumentos_snapshot = [
            "--snapshot-5m",
            snapshot_5m,
            "--snapshot-12h",
            snapshot_12h,
        ]

    LOGGER.info("Paso 1/10: abriendo Chrome.")
    # Se marca antes de lanzar el paso: si el proceso se queda colgado o el
    # suborquestador se interrumpe, el finally debe intentar cerrar Chrome.
    estado["chrome_abierto"] = True
    apertura = _ejecutar(
        ABRE_CHROME,
        argumentos_hijos,
        TIMEOUT_APERTURA_S,
        "abre_chrome_01",
        deadline=deadline,
    )
    if apertura.returncode != 0:
        estado["chrome_abierto"] = False
        LOGGER.error(
            "La apertura de Chrome falló (codigo=%s); no se valida nada.",
            apertura.returncode,
        )
        return EXIT_APERTURA

    LOGGER.info(
        "Paso 2/10: validando Gemini con sesión iniciada (espera máxima %.0f s).",
        ESPERA_VALIDACION_S,
    )
    validacion = _ejecutar(
        VALIDACION,
        [*argumentos_hijos, "--espera", f"{ESPERA_VALIDACION_S:.1f}"],
        TIMEOUT_VALIDACION_S,
        "validacion_chrome_gemini_02",
        deadline=deadline,
    )
    codigo = validacion.returncode
    if codigo == 2:
        return EXIT_PAGINA
    if codigo == 3:
        LOGGER.info(
            "Sesión no confirmada; ejecutando inicio de sesión automático "
            "(3 pantallas)."
        )
        pasos_login = (
            (INICIA_SESION, "inicia_sesion_15"),
            (INICIA_SESION_SIGUIENTE, "inicia_sesion_siguiente_16"),
            (INICIA_SESION_CONTRASENA, "inicia_sesion_contraseña_17"),
        )
        for script_login, etiqueta in pasos_login:
            resultado_login = _ejecutar(
                script_login,
                argumentos_hijos,
                TIMEOUT_LOGIN_S,
                etiqueta,
                deadline=deadline,
            )
            if resultado_login.returncode != 0:
                LOGGER.error(
                    "Falló el inicio de sesión en %s (codigo=%s).",
                    etiqueta,
                    resultado_login.returncode,
                )
                return EXIT_SESION

        LOGGER.info(
            "Inicio de sesión ejecutado; revalidando Gemini con sesión "
            "iniciada."
        )
        validacion = _ejecutar(
            VALIDACION,
            [*argumentos_hijos, "--espera", f"{ESPERA_VALIDACION_S:.1f}"],
            TIMEOUT_VALIDACION_S,
            "validacion_chrome_gemini_02",
            deadline=deadline,
        )
        codigo = validacion.returncode
        if codigo == 2:
            return EXIT_PAGINA
        if codigo == 3:
            return EXIT_SESION
        if codigo != 0:
            return EXIT_ENTORNO
    elif codigo != 0:
        return EXIT_ENTORNO

    LOGGER.info("Paso 3/10: abriendo el cuaderno TradingBitcoin por OCR.")
    cuaderno = _ejecutar(
        ABRE_CUADERNO,
        [*argumentos_hijos, "--espera", f"{ESPERA_CUADERNO_S:.1f}"],
        TIMEOUT_CUADERNO_S,
        "abre_cuaderno_03",
        deadline=deadline,
    )
    if cuaderno.returncode != 0:
        LOGGER.error(
            "No se pudo abrir el cuaderno TradingBitcoin (codigo=%s).",
            cuaderno.returncode,
        )
        if cuaderno.returncode == 2:
            return EXIT_CUADERNO
        return EXIT_ENTORNO

    LOGGER.info("Paso 4/10: clic fijo en la primera conversación.")
    conversacion = _ejecutar(
        ABRE_CONVERSACION,
        argumentos_hijos,
        TIMEOUT_CONVERSACION_S,
        "abre_conversacion_04",
        deadline=deadline,
    )
    if conversacion.returncode != 0:
        LOGGER.error(
            "Falló el clic fijo en la primera conversación (codigo=%s).",
            conversacion.returncode,
        )
        return EXIT_CONVERSACION

    LOGGER.info(
        "Paso 5/10: pulsando '+' y 'Subir archivos' (espera máxima del '+' %.0f s).",
        ESPERA_COMER_S,
    )
    adjunto = _ejecutar(
        ADJUNTA_ARCHIVO,
        [*argumentos_hijos, "--espera", f"{ESPERA_COMER_S:.1f}"],
        TIMEOUT_ADJUNTA_S,
        "adjunta_archivo_05",
        deadline=deadline,
    )
    codigo = adjunto.returncode
    if codigo == 2:
        return EXIT_MAS
    if codigo == 3:
        return EXIT_SUBIR
    if codigo != 0:
        return EXIT_ENTORNO

    LOGGER.info(
        "Paso 6/10: adjuntando snapshots 5m/12h, enviando prompt y esperando 30 s."
    )
    envio = _ejecutar(
        ADJUNTA_ENVIA_PROMPT,
        [*argumentos_hijos, *argumentos_snapshot],
        TIMEOUT_ENVIA_S,
        "adjunta_envia_prompt_06",
        deadline=deadline,
    )
    codigo = envio.returncode
    if codigo == 2:
        return EXIT_SNAPSHOT
    if codigo == 3:
        return EXIT_ADJUNTO
    if codigo == 4:
        return EXIT_PROMPT
    if codigo != 0:
        return EXIT_ENTORNO

    datos_envio = _ultimo_json(envio.stdout)
    rutas_snapshots: list[str] = []
    archivos_envio = datos_envio.get("archivos")
    if isinstance(archivos_envio, list):
        for registro in archivos_envio:
            if isinstance(registro, dict):
                ruta = str(registro.get("ruta") or "").strip()
                if ruta:
                    rutas_snapshots.append(ruta)
    if len(rutas_snapshots) < 2 and snapshot_5m and snapshot_12h:
        rutas_snapshots = [snapshot_5m, snapshot_12h]
    if len(rutas_snapshots) >= 2:
        LOGGER.info(
            "Snapshots de la corrida para la gráfica: 5m=%s 12h=%s.",
            rutas_snapshots[0],
            rutas_snapshots[1],
        )
    else:
        LOGGER.warning(
            "El paso 6 no informó el par de snapshots; la gráfica resolverá "
            "el último par disponible."
        )

    LOGGER.info(
        "Paso 7/10: validando cada 5 s la aparición del micrófono "
        "(espera máxima %.0f s; respaldo OCR tras 2 min; 5 min totales "
        "con los 30 s del paso 6).",
        ESPERA_RESPUESTA_MAX_S,
    )
    microfono = _ejecutar(
        VALIDA_MICROFONO,
        [
            *argumentos_hijos,
            "--timeout",
            f"{ESPERA_RESPUESTA_MAX_S:.1f}",
        ],
        TIMEOUT_MICROFONO_S,
        "valida_microfono_07",
        deadline=deadline,
    )
    codigo = microfono.returncode
    if codigo == 2:
        return EXIT_MICROFONO
    if codigo != 0:
        return EXIT_ENTORNO

    snapshot = rutas_snapshots[0] if rutas_snapshots else ""
    if snapshot:
        LOGGER.info("Snapshot de la corrida para la bitácora: %s.", snapshot)
    else:
        LOGGER.warning(
            "El paso 6 no informó la ruta del snapshot 5m; el paso 9 usará "
            "el último 5 min disponible."
        )

    LOGGER.info("Paso 8/10: copiando la respuesta desde la fila de acciones.")
    copia = _ejecutar(
        COPIA_RESPUESTA,
        argumentos_hijos,
        TIMEOUT_COPIA_S,
        "copia_respuesta_08",
        deadline=deadline,
    )
    codigo = copia.returncode
    if codigo == 2:
        return EXIT_COPIAR
    if codigo == 3:
        return EXIT_PORTAPAPELES
    if codigo != 0:
        return EXIT_ENTORNO

    LOGGER.info(
        "Paso 9/10: registrando la respuesta y enviando las secciones a Telegram."
    )
    argumentos_registro = list(argumentos_hijos)
    if snapshot:
        argumentos_registro += ["--snapshot", snapshot]
    registro = _ejecutar(
        REGISTRA_ENVIA,
        argumentos_registro,
        TIMEOUT_REGISTRA_S,
        "registra_envia_respuesta_09",
        deadline=deadline,
    )
    codigo = registro.returncode
    if codigo == 2:
        return EXIT_PORTAPAPELES
    if codigo == 3:
        return EXIT_BITACORA
    if codigo == 4:
        return EXIT_SECCIONES
    if codigo == 5:
        return EXIT_TELEGRAM
    if codigo != 0:
        return EXIT_ENTORNO

    datos_registro = _ultimo_json(registro.stdout)
    aviso_parcial = _resumen_parcial(datos_registro)
    if aviso_parcial:
        LOGGER.warning(aviso_parcial)
        _notificar(aviso_parcial)

    LOGGER.info(
        "Paso 10/10: generando, guardando en outputs/imagenes y enviando la "
        "gráfica local de Bollinger."
    )
    argumentos_grafica = list(argumentos_hijos)
    if len(rutas_snapshots) >= 2:
        argumentos_grafica += [
            "--snapshot-5m",
            rutas_snapshots[0],
            "--snapshot-12h",
            rutas_snapshots[1],
        ]
    timestamp_proceso = str(datos_registro.get("timestamp_proceso") or "")
    if timestamp_proceso:
        argumentos_grafica += ["--timestamp", timestamp_proceso]
    grafica = _ejecutar(
        GRAFICA_BOLLINGER,
        argumentos_grafica,
        TIMEOUT_GRAFICA_S,
        "envia_grafica_telegram_14",
        deadline=deadline,
    )
    if grafica.returncode != 0:
        LOGGER.error(
            "La gráfica local falló (codigo=%s).", grafica.returncode
        )
        return EXIT_GRAFICA
    LOGGER.info(
        "Gráfica local generada, guardada en outputs/imagenes y enviada a "
        "Telegram."
    )

    LOGGER.info(
        "Fase completada: prompt enviado, respuesta copiada, bitácora escrita, "
        "secciones y gráfica enviadas a Telegram (duracion_s=%.2f).",
        time.perf_counter() - inicio,
    )
    return EXIT_OK


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Abre Chrome, valida Gemini, abre TradingBitcoin, entra a la "
            "primera conversación, adjunta los snapshots 5m y 12h, envía el "
            "prompt, espera a que Gemini termine (micrófono visible), copia "
            "la respuesta, envía los textos y la gráfica local a Telegram."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Muestra el detalle y la salida de los scripts hijos.",
    )
    parser.add_argument(
        "--snapshot-5m",
        default=None,
        help="Ruta explícita del snapshot 5m elegido por el orquestador.",
    )
    parser.add_argument(
        "--snapshot-12h",
        default=None,
        help="Ruta explícita del snapshot 12h emparejado.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)
    preparar_entorno_grafico()

    if bool(args.snapshot_5m) != bool(args.snapshot_12h):
        LOGGER.error(
            "Deben indicarse --snapshot-5m y --snapshot-12h juntos."
        )
        print(
            "[ERROR] Deben indicarse --snapshot-5m y --snapshot-12h juntos.",
            file=sys.stderr,
            flush=True,
        )
        return EXIT_SNAPSHOT

    argumentos_hijos = ["--debug"] if args.debug else []

    LOGGER.info(
        "===== Inicio del suborquestador v2: pid=%s display=%s debug=%s "
        "snapshot_5m=%s snapshot_12h=%s =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.debug,
        args.snapshot_5m or "(auto)",
        args.snapshot_12h or "(auto)",
    )
    try:
        codigo = ejecutar(
            argumentos_hijos, args.snapshot_5m, args.snapshot_12h
        )
    except Exception as exc:
        LOGGER.exception("Suborquestador abortado: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        codigo = EXIT_ENTORNO

    LOGGER.info("===== Fin del suborquestador v2: codigo=%d =====", codigo)
    return codigo


if __name__ == "__main__":
    raise SystemExit(main())
