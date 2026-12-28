"""notifica_telegram_13.py: Envía un aviso corto del flujo a Telegram.

Acción única: enviar un mensaje de texto plano a `TELEGRAM_CONTROL_CHAT_ID`
(token `TELEGRAM_BOT_TOKEN` del `.env`). Se usa para avisos de error o de
envío parcial del suborquestador. El token nunca se registra ni se imprime.

Uso:
    venv/bin/python gemini_screen_control_v2/notifica_telegram_13.py \
        --mensaje "❌ Error flujo Gemini: ..." [--debug] [--chat-id ID]

Códigos de salida:
- 0: mensaje enviado.
- 1: fallo de entorno, argumentos o credenciales.
- 2: Telegram rechazó el mensaje o falló la red.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.notifica_telegram"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

VARIABLE_TELEGRAM_TOKEN = "TELEGRAM_BOT_TOKEN"
VARIABLE_TELEGRAM_CHAT = "TELEGRAM_CONTROL_CHAT_ID"
LIMITE_TELEGRAM = 4000
TIMEOUT_TELEGRAM_S = 25.0
PAUSA_ENTRE_ENVIOS_S = 0.4

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_TELEGRAM = 2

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
        # No se registra str(exc): puede incluir la URL con el token.
        LOGGER.error("Aviso Telegram falló por %s.", type(exc).__name__)
        return False
    ok = False
    try:
        ok = respuesta.status_code == 200 and bool(respuesta.json().get("ok"))
    except ValueError:
        ok = False
    LOGGER.debug(
        "Aviso Telegram %s (http=%d, caracteres=%d).",
        "enviado" if ok else "rechazado",
        respuesta.status_code,
        len(texto),
    )
    return ok


def enviar_aviso(mensaje: str, chat_id: str | None) -> dict[str, object]:
    mensaje = mensaje.strip()
    if not mensaje:
        raise ErrorPaso("El mensaje de aviso está vacío.", EXIT_ENTORNO)
    token, chat = _credenciales_telegram(chat_id)
    if not token or not chat:
        raise ErrorPaso(
            f"Faltan credenciales de Telegram ({VARIABLE_TELEGRAM_TOKEN} o "
            f"{VARIABLE_TELEGRAM_CHAT}).",
            EXIT_ENTORNO,
        )

    inicio = time.perf_counter()
    bloques = _dividir_bloques(mensaje)
    enviados = 0
    for indice, bloque in enumerate(bloques, 1):
        if not _enviar_mensaje(chat, token, bloque):
            raise ErrorPaso(
                f"Telegram rechazó el aviso en el bloque {indice}/{len(bloques)}.",
                EXIT_TELEGRAM,
            )
        enviados += 1
        if indice < len(bloques):
            time.sleep(PAUSA_ENTRE_ENVIOS_S)
    return {
        "codigo": EXIT_OK,
        "enviado": True,
        "bloques": len(bloques),
        "enviados": enviados,
        "caracteres": len(mensaje),
        "duracion_s": round(time.perf_counter() - inicio, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Envía un aviso corto de estado o error a Telegram."
    )
    parser.add_argument("--mensaje", required=True, help="Texto del aviso.")
    parser.add_argument(
        "--chat-id",
        help=(
            "Chat de Telegram; por defecto se usa "
            f"{VARIABLE_TELEGRAM_CHAT} del .env."
        ),
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== notifica_telegram: pid=%s caracteres=%d =====",
        os.getpid(),
        len(args.mensaje),
    )
    try:
        resultado = enviar_aviso(args.mensaje, args.chat_id)
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo enviar el aviso: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[AVISO] Mensaje enviado a Telegram ({resultado['caracteres']} caracteres).",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
