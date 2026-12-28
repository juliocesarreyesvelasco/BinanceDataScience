"""telegram_bot_01.py: Bot de control con menú persistente.

Se ejecuta en su propio venv (`telegram_control/venv`) y no importa código del
pipeline. Solo usa `control_orchestrator_01` para lanzarlo como subproceso.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from telegram import KeyboardButton, ReplyKeyboardMarkup, Update
from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

from control_orchestrator_01 import (
    EXIT_DESCARGA_OK,
    EXIT_GEMINI_OK,
    EXIT_GEMINI_OMITIDO,
    EXIT_GRAFICA_FALLO,
    MODES,
    JobManager,
    configurar_logging_telegram,
)

CONTROL_DIR = Path(__file__).resolve().parent
load_dotenv(CONTROL_DIR / ".env")


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"[ERROR] {name} vacío en {CONTROL_DIR / '.env'}")
    return value


TOKEN = _require_env("TELEGRAM_BOT_TOKEN")
try:
    CHAT_ID = int(_require_env("TELEGRAM_CONTROL_CHAT_ID"))
except ValueError as exc:
    raise SystemExit(f"[ERROR] TELEGRAM_CONTROL_CHAT_ID no es numérico: {exc}") from exc

BTN_INGEST = "📥 Solo descarga BTC"
BTN_GEMINI = "🚀 Descarga + Gemini"
BTN_GRAFICA = "📊 Descarga + Gráfica"

MENU = ReplyKeyboardMarkup(
    [
        [KeyboardButton(BTN_INGEST)],
        [KeyboardButton(BTN_GEMINI)],
        [KeyboardButton(BTN_GRAFICA)],
    ],
    resize_keyboard=True,
    is_persistent=True,
    input_field_placeholder="Elige una opción",
)

LOGGER = logging.getLogger("telegram_control.bot")
JOB = JobManager()


def _fmt_duration(seconds: float) -> str:
    total = int(round(seconds))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


async def cmd_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text("Elige qué ejecutar:", reply_markup=MENU)


async def cmd_estado(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(JOB.status_text())


async def _start_job(update: Update, context: ContextTypes.DEFAULT_TYPE, mode: str) -> None:
    start = await JOB.try_start(mode)
    if not start.started:
        await update.effective_message.reply_text(f"⚠️ {start.reason}")
        return

    label = MODES[mode]["label"]
    mensaje = await update.effective_message.reply_text(f"⏳ Ejecutando {label}…")
    context.application.create_task(_watch_job(mensaje, mode))


async def _watch_job(mensaje, mode: str) -> None:
    try:
        result = await JOB.wait()
    except Exception as exc:
        LOGGER.exception("Error esperando el pipeline")
        try:
            await mensaje.edit_text(f"❌ Error interno esperando el pipeline: {exc}"[:3900])
        except Exception:
            LOGGER.exception("No se pudo editar el mensaje de error.")
        return

    label = MODES[mode]["label"]
    duracion = _fmt_duration(result.duration_s)

    if result.returncode == EXIT_GEMINI_OK:
        texto = f"✅ Descarga + Gemini completados en {duracion}."
    elif result.returncode == EXIT_DESCARGA_OK:
        if mode == "gemini":
            texto = (
                f"⚠️ Descarga completada en {duracion}, pero Gemini no se "
                "ejecutó."
            )
        elif mode == "grafica":
            texto = f"✅ Descarga + gráfica completada en {duracion}."
        else:
            texto = f"✅ Solo descarga BTC completada en {duracion}."
    elif result.returncode == EXIT_GEMINI_OMITIDO:
        texto = (
            f"⚠️ Descarga completada en {duracion}; Gemini no se ejecutó "
            "(pantalla bloqueada o sin snapshot disponible)."
        )
    elif result.returncode == EXIT_GRAFICA_FALLO:
        texto = (
            f"⚠️ Descarga completada en {duracion}, pero la gráfica no se "
            "pudo generar o enviar."
        )
    else:
        texto = (
            f"❌ {label.capitalize()} falló con código {result.returncode} "
            f"tras {duracion}."
        )

    if (
        result.returncode not in (EXIT_DESCARGA_OK, EXIT_GEMINI_OK)
        and result.tail
    ):
        texto += "\n\nÚltimas líneas:\n" + result.tail

    texto = texto[:3900]
    try:
        await mensaje.edit_text(texto)
    except Exception:
        LOGGER.exception("No se pudo editar el mensaje de resultado; se envía uno nuevo.")
        try:
            await mensaje.reply_text(texto)
        except Exception:
            LOGGER.exception("No se pudo enviar el mensaje de resultado.")


async def on_ingest(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _start_job(update, context, "ingest")


async def on_gemini(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _start_job(update, context, "gemini")


async def on_grafica(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _start_job(update, context, "grafica")


async def _post_init(application: Application) -> None:
    try:
        await application.bot.send_message(
            chat_id=CHAT_ID,
            text="Bot de control iniciado. Elige una opción:",
            reply_markup=MENU,
        )
    except Exception:
        LOGGER.exception("No se pudo enviar el menú inicial; usa /menu cuando el chat esté disponible.")


def main() -> int:
    configurar_logging_telegram()
    logging.getLogger("httpx").setLevel(logging.WARNING)

    application = Application.builder().token(TOKEN).post_init(_post_init).build()
    chat_filter = filters.Chat(chat_id=CHAT_ID)

    application.add_handler(CommandHandler(["start", "menu"], cmd_menu, filters=chat_filter))
    application.add_handler(CommandHandler("estado", cmd_estado, filters=chat_filter))
    application.add_handler(MessageHandler(filters.Text([BTN_INGEST]) & chat_filter, on_ingest))
    application.add_handler(MessageHandler(filters.Text([BTN_GEMINI]) & chat_filter, on_gemini))
    application.add_handler(MessageHandler(filters.Text([BTN_GRAFICA]) & chat_filter, on_grafica))

    LOGGER.info("Bot de control iniciado; escuchando en long polling.")
    application.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
