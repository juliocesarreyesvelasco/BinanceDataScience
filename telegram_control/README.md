# Bot de control Telegram

Proceso **independiente** del pipeline. Tiene su propio venv, dependencias,
log y servicio systemd. No importa código de `data_ingestion/` ni de
`automatizacion_gemini/`.

```
telegram_control/
├── run.sh
├── requirements.txt
├── .env.example
├── control_orchestrator_01.py
├── telegram_bot_01.py
├── systemd/binance-telegram-bot.service
└── logs/telegram.log
```

## Único punto compartido

`../logs/pipeline.lock` (flock). Lo usan:

- `launcher.sh` (timer horario y ejecuciones manuales);
- `control_orchestrator_01.py` (botones del bot).

Así nunca hay dos ETL escribiendo los mismos maestros. El bot no toca el venv
del pipeline: lo invoca como subproceso con `../venv/bin/python`.

## Configuración

El bot usa su propio `.env` (no el de la raíz):

```bash
# Solo si aún no existe (no sobrescribas uno ya configurado):
[ -f .env ] || cp .env.example .env
chmod 600 .env
# Edita .env y pega TELEGRAM_BOT_TOKEN y TELEGRAM_CONTROL_CHAT_ID
```

## Validación

```bash
./run.sh --check
```

Crea `telegram_control/venv`, instala `requirements.txt` y compila ambos
scripts. No arranca el bot.

## Ejecución manual

```bash
./run.sh
tail -f logs/telegram.log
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

- `/menu` o `/start`: muestra los dos botones persistentes.
- `📥 Solo ingesta`: ejecuta `orchestrator_01.py` (sin Gemini).
- `🤖 Ingesta + Gemini`: ejecuta `orchestrator_01.py --con-ui`.
- `/estado`: indica si hay una ejecución y la última línea del log.

Solo responde a `TELEGRAM_CONTROL_CHAT_ID`. Cualquier otro chat se ignora.

## Notas

- Un solo poller por token. `run.sh` toma `logs/bot.lock` para evitar dos
  instancias; si ya hay una, sale sin arrancar.
- Log único: `telegram_control/logs/telegram.log`. No se crean logs por corrida.
- `.env` del bot es independiente del `.env` raíz. Si rotas el token, actualiza
  también `telegram_control/.env`.
- `--con-ui` requiere sesión X11 activa y Chrome con la sesión de Gemini ya
  iniciada. Si el servicio arranca antes del login, el bot sigue escuchando pero
  la fase Gemini se omitirá hasta que haya pantalla.
- El service fija `DISPLAY=:0` y `XAUTHORITY=/home/julioc/.Xauthority`. Si tu
  sesión usa otro display (por ejemplo XWayland en `:1`), ajusta esas dos
  variables en `systemd/binance-telegram-bot.service`.
- Por `KillMode=process`, si detienes o reinicias el servicio mientras corre un
  pipeline, el pipeline continúa. El bot nuevo detectará el lock ocupado.
- El orquestador se puede probar sin Telegram:

```bash
venv/bin/python control_orchestrator_01.py --dry-run --mode ingest
venv/bin/python control_orchestrator_01.py --dry-run --mode full
```

## Desinstalación

```bash
sudo systemctl disable --now binance-telegram-bot.service
sudo rm /etc/systemd/system/binance-telegram-bot.service
sudo systemctl daemon-reload
```
