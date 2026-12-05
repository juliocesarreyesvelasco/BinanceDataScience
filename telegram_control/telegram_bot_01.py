"""telegram_bot_01.py: Bot de control con menú persistente de dos botones.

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

from control_orchestrator_01 import MODES, JobManager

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

BTN_INGEST = "📥 Solo ingesta"
BTN_FULL = "🤖 Ingesta + Gemini"

MENU = ReplyKeyboardMarkup(
    [[KeyboardButton(BTN_INGEST), KeyboardButton(BTN_FULL)]],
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
    if JOB.is_busy():
        await update.effective_message.reply_text("Ya hay una ejecución en curso.")
        return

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

    if result.returncode == 0:
        texto = f"✅ {label.capitalize()} terminó correctamente en {_fmt_duration(result.duration_s)}."
    else:
        texto = (
            f"❌ {label.capitalize()} falló con código {result.returncode} "
            f"tras {_fmt_duration(result.duration_s)}."
        )
        if result.tail:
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


async def on_full(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _start_job(update, context, "full")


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
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - [%(name)s] - %(message)s",
        stream=sys.stdout,
        force=True,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)

    application = Application.builder().token(TOKEN).post_init(_post_init).build()
    chat_filter = filters.Chat(chat_id=CHAT_ID)

    application.add_handler(CommandHandler(["start", "menu"], cmd_menu, filters=chat_filter))
    application.add_handler(CommandHandler("estado", cmd_estado, filters=chat_filter))
    application.add_handler(MessageHandler(filters.Text([BTN_INGEST]) & chat_filter, on_ingest))
    application.add_handler(MessageHandler(filters.Text([BTN_FULL]) & chat_filter, on_full))

    LOGGER.info("Bot de control iniciado; escuchando en long polling.")
    application.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
