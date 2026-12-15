"""alertas_07.py: Guarda capturas de error y las envía por Telegram.

La captura se escribe en `logs/gemini_error_<fecha_hora>.png` y se envía al
chat configurado con `sendPhoto`. El token nunca se registra ni se imprime:
solo se informa el código HTTP y el resultado de la API.
"""

from __future__ import annotations

import os
import re
import time
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv
from PIL import Image

import config_00 as cfg
from log_00 import logger_gemini

LOGGER = logger_gemini("alertas")

LOG_DIR = cfg.PROJECT_ROOT / "logs"
PASOS_DIR = LOG_DIR / "gemini_pasos"
TIMEOUT_TELEGRAM_S = 25.0


def _credenciales_telegram() -> tuple[str, str]:
    load_dotenv(cfg.PROJECT_ROOT / ".env")
    token = os.environ.get(cfg.VARIABLE_TELEGRAM_TOKEN, "").strip()
    chat = ""
    for variable in cfg.VARIABLES_TELEGRAM_CHAT:
        chat = os.environ.get(variable, "").strip()
        if chat:
            break
    return token, chat


def guardar_captura_error(imagen: Image.Image, etiqueta: str = "") -> Path:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    sufijo = f"_{etiqueta}" if etiqueta else ""
    ruta = LOG_DIR / f"gemini_error_{datetime.now():%Y%m%d_%H%M%S}{sufijo}.png"
    imagen.save(ruta)
    LOGGER.info("Captura de error guardada: %s", ruta)
    return ruta


def enviar_foto_telegram(
    ruta: Path, mensaje: str, timeout_s: float = TIMEOUT_TELEGRAM_S
) -> bool:
    token, chat = _credenciales_telegram()
    if not token or not chat:
        LOGGER.error(
            "Alerta Telegram no enviada: falta %s o un chat (%s).",
            cfg.VARIABLE_TELEGRAM_TOKEN,
            "/".join(cfg.VARIABLES_TELEGRAM_CHAT),
        )
        return False

    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    try:
        with ruta.open("rb") as archivo:
            respuesta = requests.post(
                url,
                data={"chat_id": chat, "caption": mensaje[:1000]},
                files={"photo": archivo},
                timeout=timeout_s,
            )
    except Exception as exc:
        # No se registra str(exc): puede incluir la URL con el token.
        LOGGER.error("Alerta Telegram falló por %s.", type(exc).__name__)
        return False

    ok = False
    try:
        ok = respuesta.status_code == 200 and bool(respuesta.json().get("ok"))
    except ValueError:
        ok = False
    LOGGER.info(
        "Foto Telegram %s (http=%d).",
        "enviada" if ok else "rechazada",
        respuesta.status_code,
    )
    return ok


def _slug(texto: str) -> str:
    limpio = re.sub(r"[^a-zA-Z0-9_-]+", "_", texto.lower()).strip("_")
    return limpio[:50] or "paso"


def notificar_paso(imagen: Image.Image, paso: str, detalle: str = "") -> bool:
    """Guarda una captura del hito y la envía a Telegram sin detener el flujo."""
    if not cfg.CAPTURAS_PASOS_ACTIVAS:
        return False
    try:
        PASOS_DIR.mkdir(parents=True, exist_ok=True)
        ruta = PASOS_DIR / (
            f"{datetime.now():%Y%m%d_%H%M%S_%f}_{_slug(paso)}.png"
        )
        imagen.save(ruta)
        caption = f"📷 {paso}"
        if detalle:
            caption += f"\n{detalle}"
        LOGGER.debug("Captura de paso guardada: %s", ruta)
        enviado = enviar_foto_telegram(
            ruta, caption, timeout_s=cfg.TIMEOUT_TELEGRAM_PASOS_S
        )
        time.sleep(cfg.PAUSA_ENTRE_CAPTURAS_S)
        return enviado
    except Exception:
        LOGGER.exception("No se pudo guardar o enviar la captura del paso.")
        return False


def _dividir_bloques(texto: str, limite: int = cfg.LIMITE_TELEGRAM) -> list[str]:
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


def _enviar_mensaje(chat: str, token: str, texto: str) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    try:
        respuesta = requests.post(
            url,
            data={"chat_id": chat, "text": texto, "disable_web_page_preview": True},
            timeout=TIMEOUT_TELEGRAM_S,
        )
    except Exception as exc:
        # No se registra str(exc): puede incluir la URL con el token.
        LOGGER.error("Envío de texto a Telegram falló por %s.", type(exc).__name__)
        return False
    ok = False
    try:
        ok = respuesta.status_code == 200 and bool(respuesta.json().get("ok"))
    except ValueError:
        ok = False
    LOGGER.info(
        "Mensaje Telegram %s (http=%d, caracteres=%d).",
        "enviado" if ok else "rechazado",
        respuesta.status_code,
        len(texto),
    )
    return ok


def enviar_texto_telegram(texto: str) -> bool:
    """Envía `texto` en bloques de ~4000 caracteres, sin parse_mode."""
    token, chat = _credenciales_telegram()
    if not token or not chat:
        LOGGER.error(
            "Texto Telegram no enviado: falta %s o un chat (%s).",
            cfg.VARIABLE_TELEGRAM_TOKEN,
            "/".join(cfg.VARIABLES_TELEGRAM_CHAT),
        )
        return False

    bloques = _dividir_bloques(texto)
    if not bloques:
        LOGGER.error("Texto Telegram no enviado: el contenido está vacío.")
        return False

    LOGGER.info("Enviando respuesta a Telegram: bloques=%d.", len(bloques))
    enviados = 0
    for indice, bloque in enumerate(bloques, 1):
        if not _enviar_mensaje(chat, token, bloque):
            LOGGER.error(
                "Envío a Telegram interrumpido en el bloque %d/%d.",
                indice,
                len(bloques),
            )
            return False
        enviados += 1
    return enviados == len(bloques)


def enviar_bullets_telegram(bullets: list[str]) -> bool:
    """Envía cada bullet como un mensaje independiente y legible."""
    token, chat = _credenciales_telegram()
    if not token or not chat:
        LOGGER.error(
            "Bullets Telegram no enviados: falta %s o un chat (%s).",
            cfg.VARIABLE_TELEGRAM_TOKEN,
            "/".join(cfg.VARIABLES_TELEGRAM_CHAT),
        )
        return False

    limpios = [bullet.strip() for bullet in bullets if bullet.strip()]
    if not limpios:
        LOGGER.error("Bullets Telegram no enviados: la respuesta no tiene texto.")
        return False

    LOGGER.info("Enviando respuesta a Telegram: bullets=%d.", len(limpios))
    enviados = 0
    for indice, bullet in enumerate(limpios, 1):
        bloques = _dividir_bloques(bullet, cfg.LIMITE_TELEGRAM - 4)
        for bloque in bloques:
            if not _enviar_mensaje(chat, token, f"• {bloque}"):
                LOGGER.error(
                    "Envío de bullets interrumpido en %d/%d.",
                    indice,
                    len(limpios),
                )
                return False
            enviados += 1
    return enviados > 0


def enviar_documento_telegram(ruta: Path, caption: str = "") -> bool:
    """Envía un archivo por sendDocument, sin comprimir (p. ej. imagen.png)."""
    token, chat = _credenciales_telegram()
    if not token or not chat:
        LOGGER.error(
            "Documento Telegram no enviado: falta %s o un chat (%s).",
            cfg.VARIABLE_TELEGRAM_TOKEN,
            "/".join(cfg.VARIABLES_TELEGRAM_CHAT),
        )
        return False
    if not ruta.is_file():
        LOGGER.error("Documento Telegram no enviado: no existe el archivo.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendDocument"
    try:
        with ruta.open("rb") as archivo:
            respuesta = requests.post(
                url,
                data={"chat_id": chat, "caption": caption[:1024]},
                files={"document": (ruta.name, archivo, "application/octet-stream")},
                timeout=60.0,
            )
    except Exception as exc:
        # No se registra str(exc): puede incluir la URL con el token.
        LOGGER.error("Documento Telegram falló por %s.", type(exc).__name__)
        return False

    ok = False
    try:
        ok = respuesta.status_code == 200 and bool(respuesta.json().get("ok"))
    except ValueError:
        ok = False
    LOGGER.info(
        "Documento Telegram %s (http=%d, archivo=%s).",
        "enviado" if ok else "rechazado",
        respuesta.status_code,
        ruta.name,
    )
    return ok


def notificar_resultado(mensaje: str) -> bool:
    """Envía un mensaje corto de estado del flujo."""
    token, chat = _credenciales_telegram()
    if not token or not chat:
        LOGGER.error(
            "Estado Telegram no enviado: falta %s o un chat (%s).",
            cfg.VARIABLE_TELEGRAM_TOKEN,
            "/".join(cfg.VARIABLES_TELEGRAM_CHAT),
        )
        return False
    return _enviar_mensaje(chat, token, mensaje[:cfg.LIMITE_TELEGRAM])


def notificar_error(imagen: Image.Image, mensaje: str) -> Path:
    """Guarda la captura en logs/ y la envía por Telegram."""
    ruta = guardar_captura_error(imagen)
    enviar_foto_telegram(ruta, f"Error flujo Gemini: {mensaje}")
    return ruta
