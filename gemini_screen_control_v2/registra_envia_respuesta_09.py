"""registra_envia_respuesta_09.py: Bitácora y envío de la respuesta de Gemini.

Se ejecuta después de `copia_respuesta_08.py`:
1. Lee el portapapeles sin liberarlo.
2. Escribe en una bitácora Markdown append-only solo el texto narrativo (sin
   bloques de código) y el timestamp ISO del proceso (solo en corridas reales;
   `--dry-run` no escribe).
3. Separa la respuesta en: Escenario alcista, Escenario bajista, código Python
   y Continuación/condiciones de invalidación. Si no se reconoce ningún
   encabezado narrativo, usa la narrativa completa como respaldo
   (`modo=narrativa_completa`) en lugar de perder la respuesta.
4. Genera la gráfica del código Python con el snapshot 5 min.
5. Envía a Telegram lo disponible en orden: alcista, bajista, imagen y
   continuación/invalidación (o narrativa de respaldo + imagen). La sección 3
   es solo la imagen: si la gráfica falla, no se envía texto de aviso.

Uso:
    venv/bin/python gemini_screen_control_v2/registra_envia_respuesta_09.py \
        [--debug] [--dry-run] [--snapshot RUTA] [--bitacora RUTA] \
        [--chat-id ID]

Códigos de salida:
- 0: bitácora escrita y al menos un envío correcto (o dry-run correcto).
- 1: fallo de entorno o inesperado.
- 2: portapapeles vacío o demasiado corto.
- 3: no se pudo escribir la bitácora.
- 4: la respuesta no contiene ninguna sección reconocible.
- 5: no se pudo enviar nada a Telegram.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sys
import time
import tkinter as tk
import unicodedata
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

import graficos_respuesta_10 as graficos

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.registra_envia"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

BITACORA_POR_DEFECTO = PROJECT_ROOT / "outputs" / "bitacora_gemini.md"
SNAPSHOT_DIR = PROJECT_ROOT / "outputs" / "btcusdt"
PATRON_NOMBRE_5M = re.compile(r"^Bitcoin_\d{4}_\d{4}_5\.csv$")

VARIABLE_TELEGRAM_TOKEN = "TELEGRAM_BOT_TOKEN"
VARIABLE_TELEGRAM_CHAT = "TELEGRAM_CONTROL_CHAT_ID"
LIMITE_TELEGRAM = 4000
TIMEOUT_TELEGRAM_S = 25.0
TIMEOUT_IMAGEN_S = 60.0
PAUSA_ENTRE_ENVIOS_S = 0.5

MIN_CARACTERES_RESPUESTA = 80
ZONA_HORARIA = ZoneInfo("America/Mexico_City")

ENCABEZADO_ALCISTA = "📈 ESCENARIO ALCISTA"
ENCABEZADO_BAJISTA = "📉 ESCENARIO BAJISTA"
ENCABEZADO_CONTINUACION = "🔁 CONTINUACIÓN Y CONDICIONES DE INVALIDACIÓN"
ENCABEZADO_ALTERNATIVO = "📝 RESPUESTA GEMINI (formato alternativo)"

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_PORTAPAPELES = 2
EXIT_BITACORA = 3
EXIT_SECCIONES = 4
EXIT_TELEGRAM = 5

LOGGER = logging.getLogger(LOGGER_BASE)


class ErrorPaso(RuntimeError):
    """Error con código de salida específico del paso que falló."""

    def __init__(self, mensaje: str, codigo: int) -> None:
        super().__init__(mensaje)
        self.codigo = codigo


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


def _reparar_mojibake(texto: str) -> str:
    """Corrige el texto si Chrome sirvió el portapapeles como STRING latin-1."""
    if "Ã" not in texto and "Â" not in texto:
        return texto
    try:
        return texto.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texto


def _leer_portapapeles() -> str:
    """Lee el portapapeles sin tomar posesión ni borrar su contenido."""
    try:
        raiz = tk.Tk()
    except tk.TclError:
        return ""
    texto = ""
    try:
        raiz.withdraw()
        for tipo in ("UTF8_STRING", None):
            try:
                if tipo is None:
                    texto = raiz.clipboard_get()
                else:
                    texto = raiz.clipboard_get(type=tipo)
            except tk.TclError:
                continue
            if texto:
                break
    finally:
        raiz.destroy()
    return _reparar_mojibake(texto)


def _hash_texto(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8", errors="replace")).hexdigest()


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos ni separadores; sirve para comparar encabezados."""
    descompuesto = unicodedata.normalize("NFKD", texto)
    sin_acentos = "".join(c for c in descompuesto if not unicodedata.combining(c))
    return "".join(c for c in sin_acentos.lower() if c.isalnum())


def _nivel_encabezado(linea: str) -> int:
    """Nivel Markdown (1-6) o 99 si la línea no es un encabezado."""
    limpia = linea.lstrip()
    if not limpia.startswith("#"):
        return 99
    nivel = len(limpia) - len(limpia.lstrip("#"))
    return nivel if 1 <= nivel <= 6 else 99


def _es_alcista(linea: str) -> bool:
    texto = normalizar(linea)
    return texto.startswith("escenarioalcista") and len(texto) <= 90


def _es_bajista(linea: str) -> bool:
    texto = normalizar(linea)
    return texto.startswith("escenariobajista") and len(texto) <= 90


def _es_continuacion(linea: str) -> bool:
    texto = normalizar(linea)
    return (
        "continuacion" in texto
        and "invalidacion" in texto
        and len(texto) <= 140
    )


def _es_regla(linea: str) -> bool:
    limpia = linea.strip()
    return limpia in {"---", "***", "___"} or limpia.startswith("---")


def _lineas_narrativas(texto: str) -> tuple[list[str], list[str]]:
    """Devuelve las líneas originales y una copia sin bloques de código."""
    lineas = texto.splitlines()
    narrativas: list[str] = []
    en_bloque = False
    for linea in lineas:
        if linea.strip().startswith("```"):
            en_bloque = not en_bloque
            narrativas.append("")
            continue
        narrativas.append("" if en_bloque else linea)
    return lineas, narrativas


def extraer_narrativa(texto: str) -> str:
    """Texto narrativo sin bloques de código ni salida de consola."""
    _, narrativas = _lineas_narrativas(texto)
    return limpiar_markdown("\n".join(narrativas))


def _extraer_bloque(
    lineas: list[str], inicio: int, fin: int
) -> str:
    return "\n".join(lineas[inicio:fin]).strip()


def _fin_bloque_continuacion(
    lineas: list[str], inicio: int, nivel: int
) -> int:
    """Fin del bloque: siguiente regla horizontal o encabezado de nivel <=."""
    for indice in range(inicio + 1, len(lineas)):
        if _es_regla(lineas[indice]):
            return indice
        nivel_linea = _nivel_encabezado(lineas[indice])
        if nivel_linea <= nivel:
            return indice
    return len(lineas)


def parsear_secciones(texto: str) -> dict[str, object]:
    """Separa la respuesta en las cuatro secciones operativas.

    La respuesta real puede traer la continuación/invalidación como subsección
    dentro de cada escenario. En ese caso se extraen ambas subsecciones y se
    envían juntas como cuarta sección, con su escenario de origen.
    """
    lineas, narrativas = _lineas_narrativas(texto)

    idx_alcista = next(
        (i for i, linea in enumerate(narrativas) if _es_alcista(linea)), None
    )
    idx_bajista = next(
        (i for i, linea in enumerate(narrativas) if _es_bajista(linea)), None
    )
    continuaciones = [
        i for i, linea in enumerate(narrativas) if _es_continuacion(linea)
    ]

    # Si Gemini cambia el formato y no se reconoce ningún encabezado narrativo,
    # se usa la narrativa completa como respaldo en lugar de perder la
    # respuesta. Si se reconoce al menos uno, se mantiene el modo estructurado.
    if idx_alcista is None and idx_bajista is None and not continuaciones:
        narrativa = extraer_narrativa(texto)
        codigo = graficos.extraer_codigo_python(texto)
        bloques_codigo = len(graficos.PATRON_BLOQUE_PYTHON.findall(texto))
        faltantes: list[str] = []
        if not narrativa:
            faltantes.append("narrativa")
        if not codigo:
            faltantes.append("codigo")
        return {
            "modo": "narrativa_completa",
            "alcista": "",
            "bajista": "",
            "codigo": codigo,
            "continuacion": "",
            "narrativa": narrativa,
            "bloques_codigo": bloques_codigo,
            "faltantes": faltantes,
            "indices": {"alcista": None, "bajista": None, "continuacion": []},
        }

    def _siguiente(indices: list[int], desde: int) -> int:
        validos = [i for i in indices if i > desde]
        return min(validos) if validos else len(lineas)

    alcista = ""
    if idx_alcista is not None:
        fin = min(
            _siguiente([i for i in (idx_bajista,) if i is not None], idx_alcista),
            _siguiente(continuaciones, idx_alcista),
        )
        alcista = _extraer_bloque(lineas, idx_alcista + 1, fin)

    bajista = ""
    if idx_bajista is not None:
        fin = _siguiente(continuaciones, idx_bajista)
        bajista = _extraer_bloque(lineas, idx_bajista + 1, fin)

    bloques_continuacion: list[tuple[str, str]] = []
    ultimo_fin = 0
    for idx in continuaciones:
        nivel = _nivel_encabezado(lineas[idx])
        if nivel == 99:
            nivel = 3
        fin = _fin_bloque_continuacion(lineas, idx, nivel)
        ultimo_fin = max(ultimo_fin, fin)
        bloque = _extraer_bloque(lineas, idx + 1, fin)
        if not bloque:
            continue
        if idx_alcista is not None and idx > idx_alcista and (
            idx_bajista is None or idx < idx_bajista
        ):
            padre = "alcista"
        elif idx_bajista is not None and idx > idx_bajista:
            padre = "bajista"
        else:
            padre = ""
        bloques_continuacion.append((padre, bloque))

    continuacion = ""
    if bloques_continuacion:
        partes: list[str] = []
        for padre, bloque in bloques_continuacion:
            if len(bloques_continuacion) > 1 and padre:
                partes.append(f"**Escenario {padre}**\n\n{bloque}")
            else:
                partes.append(bloque)
        # Texto final después de la última regla (p. ej. selección interna).
        if ultimo_fin < len(lineas):
            cierre = _extraer_bloque(lineas, ultimo_fin, len(lineas))
            cierre = "\n".join(
                linea for linea in cierre.splitlines() if not _es_regla(linea)
            ).strip()
            if cierre:
                partes.append(cierre)
        continuacion = "\n\n".join(partes).strip()

    codigo = graficos.extraer_codigo_python(texto)
    bloques_codigo = len(graficos.PATRON_BLOQUE_PYTHON.findall(texto))

    faltantes: list[str] = []
    if not alcista:
        faltantes.append("alcista")
    if not bajista:
        faltantes.append("bajista")
    if not codigo:
        faltantes.append("codigo")
    if not continuacion:
        faltantes.append("continuacion")

    return {
        "modo": "estructurado",
        "alcista": alcista,
        "bajista": bajista,
        "codigo": codigo,
        "continuacion": continuacion,
        "narrativa": "",
        "bloques_codigo": bloques_codigo,
        "faltantes": faltantes,
        "indices": {
            "alcista": idx_alcista,
            "bajista": idx_bajista,
            "continuacion": continuaciones,
        },
    }


def limpiar_markdown(texto: str) -> str:
    """Quita marcas de Markdown sin perder saltos de línea ni viñetas."""
    lineas_limpias: list[str] = []
    for linea in texto.splitlines():
        limpia = linea.rstrip()
        if _es_regla(limpia):
            continue
        limpia = limpia.replace("**", "").replace("__", "").replace("`", "")
        limpia = re.sub(r"^\s{0,3}#{1,6}\s*", "", limpia)
        limpia = re.sub(r"^\s*>\s?", "", limpia)
        limpia = re.sub(r"^\s*[-*•]\s+", "• ", limpia)
        lineas_limpias.append(limpia)

    resultado: list[str] = []
    vacias = 0
    for linea in lineas_limpias:
        if linea.strip():
            vacias = 0
            resultado.append(linea)
        else:
            vacias += 1
            if vacias <= 1:
                resultado.append("")
    return "\n".join(resultado).strip()


def _dividir_bloques(texto: str, limite: int = LIMITE_TELEGRAM) -> list[str]:
    """Parte el texto en bloques <= limite respetando saltos de línea."""
    bloques: list[str] = []
    restante = texto.strip()
    while len(restante) > limite:
        corte = restante.rfind("\n", 0, limite)
        if corte <= 0:
            corte = restante.rfind(" ", 0, limite)
        if corte <= 0:
            corte = limite
        bloques.append(restante[:corte].rstrip())
        restante = restante[corte:].lstrip("\n")
    if restante:
        bloques.append(restante)
    return bloques


def _credenciales_telegram(chat_id: str | None) -> tuple[str, str]:
    load_dotenv(PROJECT_ROOT / ".env")
    token = os.environ.get(VARIABLE_TELEGRAM_TOKEN, "").strip()
    chat = (chat_id or os.environ.get(VARIABLE_TELEGRAM_CHAT, "")).strip()
    return token, chat


def _enviar_mensaje(chat: str, token: str, texto: str) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        respuesta = requests.post(
            url,
            data={
                "chat_id": chat,
                "text": texto,
                "disable_web_page_preview": True,
            },
            timeout=TIMEOUT_TELEGRAM_S,
        )
    except Exception as exc:
        LOGGER.error("Envío de texto a Telegram falló por %s.", type(exc).__name__)
        return False
    ok = False
    try:
        ok = respuesta.status_code == 200 and bool(respuesta.json().get("ok"))
    except ValueError:
        ok = False
    LOGGER.debug(
        "Mensaje Telegram %s (http=%d, caracteres=%d).",
        "enviado" if ok else "rechazado",
        respuesta.status_code,
        len(texto),
    )
    return ok


def enviar_texto(
    texto: str, token: str, chat: str
) -> tuple[bool, int, int]:
    """Envía el texto en bloques; devuelve (ok, enviados, total)."""
    bloques = _dividir_bloques(texto)
    if not bloques:
        return False, 0, 0
    enviados = 0
    for indice, bloque in enumerate(bloques, 1):
        if not _enviar_mensaje(chat, token, bloque):
            LOGGER.error(
                "Envío a Telegram interrumpido en el bloque %d/%d.",
                indice,
                len(bloques),
            )
            return False, enviados, len(bloques)
        enviados += 1
        if indice < len(bloques):
            time.sleep(PAUSA_ENTRE_ENVIOS_S)
    return True, enviados, len(bloques)


def enviar_imagen(ruta: Path, token: str, chat: str) -> bool:
    if not ruta.is_file():
        LOGGER.error("Imagen Telegram no enviada: no existe el archivo.")
        return False
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    try:
        with ruta.open("rb") as archivo:
            respuesta = requests.post(
                url,
                data={"chat_id": chat},
                files={"photo": (ruta.name, archivo, "image/png")},
                timeout=TIMEOUT_IMAGEN_S,
            )
    except Exception as exc:
        LOGGER.error("Imagen Telegram falló por %s.", type(exc).__name__)
        return False
    ok = False
    try:
        ok = respuesta.status_code == 200 and bool(respuesta.json().get("ok"))
    except ValueError:
        ok = False
    LOGGER.debug(
        "Imagen Telegram %s (http=%d, archivo=%s).",
        "enviada" if ok else "rechazada",
        respuesta.status_code,
        ruta.name,
    )
    return ok


def resolver_snapshot_5m(ruta: str | None) -> Path:
    if ruta:
        candidato = Path(ruta).expanduser()
        if not candidato.is_file():
            raise ErrorPaso(
                f"No existe el snapshot indicado: {candidato}", EXIT_ENTORNO
            )
        return candidato
    if not SNAPSHOT_DIR.is_dir():
        raise ErrorPaso(
            f"No existe el directorio de snapshots {SNAPSHOT_DIR}.",
            EXIT_ENTORNO,
        )
    candidatos = [
        archivo
        for archivo in SNAPSHOT_DIR.glob("Bitcoin_*_5.csv")
        if archivo.is_file()
        and PATRON_NOMBRE_5M.match(archivo.name)
        and archivo.stat().st_size > 0
    ]
    if not candidatos:
        raise ErrorPaso(
            f"No hay snapshots 5 min válidos en {SNAPSHOT_DIR}.",
            EXIT_ENTORNO,
        )
    return max(
        candidatos,
        key=lambda archivo: (archivo.stat().st_mtime_ns, archivo.name),
    )


def _timestamp_proceso() -> str:
    return datetime.now(ZONA_HORARIA).isoformat(timespec="seconds")


def escribir_bitacora(
    ruta: Path,
    texto: str,
    snapshot: Path,
    secciones: dict[str, object],
    hash_texto: str,
    timestamp_proceso: str,
) -> None:
    """Añade una entrada legible con el texto (sin código) y sus metadatos."""
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        nuevo = not ruta.exists() or ruta.stat().st_size == 0
        with ruta.open("a", encoding="utf-8") as archivo:
            if nuevo:
                archivo.write("# Bitácora de respuestas Gemini\n\n")
            archivo.write(f"## {timestamp_proceso} — {snapshot.name}\n\n")
            archivo.write(f"- timestamp: {timestamp_proceso}\n")
            archivo.write(f"- caracteres: {len(texto)}\n")
            archivo.write(f"- hash: `{hash_texto}`\n")
            archivo.write(f"- modo: {secciones.get('modo', 'estructurado')}\n")
            archivo.write(
                "- secciones: "
                + ", ".join(
                    nombre
                    for nombre in (
                        "alcista",
                        "bajista",
                        "codigo",
                        "continuacion",
                        "narrativa",
                    )
                    if secciones.get(nombre)
                )
                + "\n"
            )
            faltantes = secciones.get("faltantes") or []
            archivo.write(
                "- faltantes: "
                + (", ".join(faltantes) if faltantes else "ninguna")
                + "\n\n"
            )
            archivo.write("### Texto\n\n")
            archivo.write(extraer_narrativa(texto))
            archivo.write("\n\n---\n\n")
            archivo.flush()
            os.fsync(archivo.fileno())
    except OSError as exc:
        raise ErrorPaso(
            f"No se pudo escribir la bitácora {ruta}: {exc}", EXIT_BITACORA
        ) from exc


def anotar_envio_telegram(
    ruta: Path,
    run_id: str,
    envios: dict[str, object],
    grafica_detalle: str,
) -> None:
    """Añade el resultado del envío a Telegram al final de la entrada."""
    try:
        with ruta.open("a", encoding="utf-8") as archivo:
            archivo.write(f"### Resultado Telegram — {run_id}\n\n")
            if not envios:
                archivo.write("- sin envíos\n")
            for nombre, estado in envios.items():
                if isinstance(estado, dict):
                    ok = bool(estado.get("ok"))
                    detalle = estado.get("detalle", "")
                else:
                    ok = bool(estado)
                    detalle = ""
                linea = f"- {nombre}: {'ok' if ok else 'falló'}"
                if detalle:
                    linea += f" ({detalle})"
                archivo.write(linea + "\n")
            if grafica_detalle:
                archivo.write(f"- gráfica: {grafica_detalle}\n")
            archivo.write("\n---\n\n")
            archivo.flush()
            os.fsync(archivo.fileno())
    except OSError as exc:
        LOGGER.warning("No se pudo anotar el resultado de Telegram: %s", exc)


def _resumen_secciones(secciones: dict[str, object]) -> str:
    return (
        f"modo={secciones.get('modo', 'estructurado')} "
        f"alcista={len(str(secciones['alcista']))} "
        f"bajista={len(str(secciones['bajista']))} "
        f"codigo={len(str(secciones['codigo']))} "
        f"continuacion={len(str(secciones['continuacion']))} "
        f"narrativa={len(str(secciones.get('narrativa', '')))} "
        f"faltantes={secciones['faltantes']}"
    )


def procesar(
    ruta_bitacora: Path,
    snapshot_arg: str | None,
    chat_id: str | None,
    dry_run: bool,
    debug: bool,
) -> dict[str, object]:
    inicio = time.perf_counter()
    timestamp_proceso = _timestamp_proceso()
    texto = _leer_portapapeles()
    if len(texto.strip()) < MIN_CARACTERES_RESPUESTA:
        raise ErrorPaso(
            f"El portapapeles no contiene una respuesta válida "
            f"({len(texto)} caracteres).",
            EXIT_PORTAPAPELES,
        )

    hash_inicial = _hash_texto(texto)
    snapshot = resolver_snapshot_5m(snapshot_arg)
    secciones = parsear_secciones(texto)
    LOGGER.info(
        "Respuesta leída: caracteres=%d snapshot=%s %s.",
        len(texto),
        snapshot.name,
        _resumen_secciones(secciones),
    )

    if dry_run:
        LOGGER.info("Dry-run: no se escribe la bitácora.")
        run_id = ""
    else:
        escribir_bitacora(
            ruta_bitacora,
            texto,
            snapshot,
            secciones,
            hash_inicial,
            timestamp_proceso,
        )
        LOGGER.info("Bitácora actualizada: %s.", ruta_bitacora)
        run_id = f"{timestamp_proceso} — {snapshot.name}"

    resultado: dict[str, object] = {
        "codigo": EXIT_OK,
        "timestamp_proceso": timestamp_proceso,
        "snapshot": snapshot.name,
        "ruta_snapshot": str(snapshot),
        "caracteres": len(texto),
        "hash": hash_inicial,
        "modo": secciones.get("modo", "estructurado"),
        "secciones": {
            nombre: bool(secciones.get(nombre))
            for nombre in (
                "alcista",
                "bajista",
                "codigo",
                "continuacion",
                "narrativa",
            )
        },
        "faltantes": secciones["faltantes"],
        "bloques_codigo": secciones["bloques_codigo"],
        "bitacora": str(ruta_bitacora),
        "bitacora_escrita": not dry_run,
        "dry_run": dry_run,
    }

    if dry_run:
        grafica_detalle = ""
        if secciones["codigo"]:
            grafico = graficos.generar_imagen(
                texto, snapshot, timestamp_proceso
            )
            grafica_detalle = grafico.detalle
            if grafico.imagen is not None:
                grafica_detalle += f" ({grafico.imagen})"
        resultado["grafica"] = grafica_detalle
        resultado["envios"] = {"dry_run": True}
        resultado["duracion_s"] = round(time.perf_counter() - inicio, 2)
        return resultado

    token, chat = _credenciales_telegram(chat_id)
    if not token or not chat:
        raise ErrorPaso(
            f"Faltan credenciales de Telegram ({VARIABLE_TELEGRAM_TOKEN} o "
            f"{VARIABLE_TELEGRAM_CHAT}).",
            EXIT_TELEGRAM,
        )

    envios: dict[str, object] = {}
    grafica_detalle = ""

    if secciones.get("narrativa"):
        contenido = limpiar_markdown(str(secciones["narrativa"]))
        ok, enviados, total = enviar_texto(
            f"{ENCABEZADO_ALTERNATIVO}\n\n{contenido}", token, chat
        )
        envios["narrativa"] = {
            "ok": ok,
            "detalle": f"{enviados}/{total} bloques",
        }
        time.sleep(PAUSA_ENTRE_ENVIOS_S)

    if secciones["alcista"]:
        contenido = limpiar_markdown(str(secciones["alcista"]))
        ok, enviados, total = enviar_texto(
            f"{ENCABEZADO_ALCISTA}\n\n{contenido}", token, chat
        )
        envios["alcista"] = {
            "ok": ok,
            "detalle": f"{enviados}/{total} bloques",
        }
        time.sleep(PAUSA_ENTRE_ENVIOS_S)

    if secciones["bajista"]:
        contenido = limpiar_markdown(str(secciones["bajista"]))
        ok, enviados, total = enviar_texto(
            f"{ENCABEZADO_BAJISTA}\n\n{contenido}", token, chat
        )
        envios["bajista"] = {
            "ok": ok,
            "detalle": f"{enviados}/{total} bloques",
        }
        time.sleep(PAUSA_ENTRE_ENVIOS_S)

    if secciones["codigo"]:
        grafico = graficos.generar_imagen(texto, snapshot, timestamp_proceso)
        grafica_detalle = grafico.detalle
        if grafico.imagen is None:
            LOGGER.warning(
                "Sección 3 (solo imagen): no se generó la gráfica: %s",
                grafico.detalle,
            )
            envios["imagen"] = {
                "ok": False,
                "detalle": f"sin imagen: {grafico.detalle}",
            }
        else:
            ok = enviar_imagen(grafico.imagen, token, chat)
            envios["imagen"] = {
                "ok": ok,
                "detalle": f"imagen {grafico.imagen.name}",
            }
        time.sleep(PAUSA_ENTRE_ENVIOS_S)

    if secciones["continuacion"]:
        contenido = limpiar_markdown(str(secciones["continuacion"]))
        ok, enviados, total = enviar_texto(
            f"{ENCABEZADO_CONTINUACION}\n\n{contenido}", token, chat
        )
        envios["continuacion"] = {
            "ok": ok,
            "detalle": f"{enviados}/{total} bloques",
        }

    anotar_envio_telegram(ruta_bitacora, run_id, envios, grafica_detalle)

    hash_final = _hash_texto(_leer_portapapeles())
    conservado = hash_final == hash_inicial
    if not conservado:
        LOGGER.warning(
            "El portapapeles cambió durante el envío (hash=%s).",
            hash_final[:16],
        )
    else:
        LOGGER.debug("Portapapeles conservado tras el envío (hash=%s).", hash_final[:16])

    resultado["envios"] = envios
    resultado["grafica"] = grafica_detalle
    resultado["portapapeles_conservado"] = conservado
    resultado["duracion_s"] = round(time.perf_counter() - inicio, 2)

    if not envios:
        raise ErrorPaso(
            "La respuesta no contiene ninguna sección reconocible para enviar.",
            EXIT_SECCIONES,
        )
    if not any(
        bool(estado.get("ok")) if isinstance(estado, dict) else bool(estado)
        for estado in envios.values()
    ):
        raise ErrorPaso(
            "No se pudo enviar ninguna sección a Telegram.", EXIT_TELEGRAM
        )
    return resultado


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Guarda la respuesta copiada en una bitácora Markdown y envía a "
            "Telegram las secciones disponibles."
        )
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr y muestra el detalle del envío.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "No escribe la bitácora ni envía a Telegram; valida parser y "
            "generación de la gráfica."
        ),
    )
    parser.add_argument(
        "--snapshot",
        help="Ruta del snapshot 5 min usado en la corrida.",
    )
    parser.add_argument(
        "--bitacora",
        type=Path,
        default=BITACORA_POR_DEFECTO,
        help=f"Archivo de bitácora (por defecto {BITACORA_POR_DEFECTO}).",
    )
    parser.add_argument(
        "--chat-id",
        help=(
            "Chat de Telegram; por defecto se usa "
            f"{VARIABLE_TELEGRAM_CHAT} del .env."
        ),
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== registra_envia_respuesta: pid=%s dry_run=%s bitacora=%s =====",
        os.getpid(),
        args.dry_run,
        args.bitacora,
    )
    try:
        resultado = procesar(
            args.bitacora,
            args.snapshot,
            args.chat_id,
            args.dry_run,
            args.debug,
        )
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo registrar/enviar la respuesta: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[REGISTRA] Bitácora={resultado['bitacora']} "
        f"snapshot={resultado['snapshot']} "
        f"faltantes={resultado['faltantes']}.",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
