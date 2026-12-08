# Bot de control Telegram

Proceso independiente del pipeline. Tiene venv, dependencias y servicio
systemd propios. No importa código de `data_ingestion/`.

```
telegram_control/
├── run.sh
├── requirements.txt
├── .env.example
├── control_orchestrator_01.py
├── telegram_bot_01.py
└── systemd/binance-telegram-bot.service
```

## Puntos compartidos

- `logs/pipeline.lock`: un solo ETL a la vez (bot, timer o ejecución manual).
- `logs/telegram.log`: bot y salida del pipeline lanzado desde Telegram.
- `logs/telegram_bot.lock`: una sola instancia del poller.
- `logs/.telegram_requirements.hash`: sincronización de dependencias del bot.
- El bot no toca el venv del pipeline: invoca `../venv/bin/python orchestrator_01.py`.

## Configuración

```bash
[ -f .env ] || cp .env.example .env
chmod 600 .env
# Completa TELEGRAM_BOT_TOKEN y TELEGRAM_CONTROL_CHAT_ID
```

## Validación y ejecución

```bash
./run.sh --check   # crea venv, instala dependencias y compila; no arranca
./run.sh           # arranca el bot
tail -f ../logs/telegram.log
```

## Servicio de sistema

```bash
sudo cp systemd/binance-telegram-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-telegram-bot.service
systemctl status binance-telegram-bot.service
journalctl -u binance-telegram-bot.service -n 100 --no-pager
```

## Uso en Telegram

- `/menu` o `/start`: muestra el botón persistente `📥 Ejecutar ingesta`.
- `/estado`: indica si hay una ejecución y la última línea del log.
- Solo responde a `TELEGRAM_CONTROL_CHAT_ID`; cualquier otro chat se ignora.

## Notas

- `run.sh` toma `logs/telegram_bot.lock`; si ya hay una instancia, sale sin arrancar.
- `.env` del bot es independiente del `.env` raíz.
- Por `KillMode=process`, detener o reiniciar el servicio no mata un pipeline en curso.
- Prueba sin Telegram:

```bash
venv/bin/python control_orchestrator_01.py --dry-run --mode ingest
```

## Desinstalación

```bash
sudo systemctl disable --now binance-telegram-bot.service
sudo rm /etc/systemd/system/binance-telegram-bot.service
sudo systemctl daemon-reload
```