# Operación con systemd

## Dependencias del sistema

```bash
sudo apt update
sudo apt install -y x11-xserver-utils python3-tk python3-venv util-linux
```

`wmctrl`, `xdotool` y las dependencias de automatización de navegador ya no se usan.

## Unidades

| Unidad | Origen | Función |
|---|---|---|
| `binance-pipeline.timer` | `linux_services/` | Dispara el pipeline cada hora con retardo aleatorio de 20 s. |
| `binance-pipeline.service` | `linux_services/` | Ejecuta `launcher.sh` como usuario `julioc` (`oneshot`). |
| `binance-telegram-bot.service` | `telegram_control/systemd/` | Bot de control; reinicia en fallo. |

## Instalación

```bash
chmod +x /home/julioc/Documentos/BinanceDataScience/launcher.sh
sudo cp linux_services/binance-pipeline.service linux_services/binance-pipeline.timer /etc/systemd/system/
sudo cp telegram_control/systemd/binance-telegram-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-pipeline.timer
sudo systemctl enable --now binance-telegram-bot.service
```

El bot requiere `telegram_control/.env` con `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CONTROL_CHAT_ID`.

## Logs (una carpeta, tres archivos)

| Archivo | Contenido |
|---|---|
| `logs/pipeline.logs` | Detalle de ingesta, sin importar si la lanzó el timer o Telegram. |
| `logs/orquestador.log` | Hitos de orquestador/suborquestadores y salida del launcher. |
| `logs/telegram.log` | Bot y salida del pipeline lanzado desde Telegram. |

```bash
tail -f logs/pipeline.logs logs/orquestador.log logs/telegram.log
```

En `logs/` también viven locks y hashes operativos: `pipeline.lock`, `telegram_bot.lock`, `.requirements.hash`, `.telegram_requirements.hash`.

## Verificación

```bash
systemctl status binance-pipeline.timer
systemctl list-timers binance-pipeline.timer
journalctl -u binance-pipeline.service -n 100 --no-pager
journalctl -u binance-telegram-bot.service -n 100 --no-pager
```

## Ejecución manual

```bash
sudo systemctl start binance-pipeline.service
```

El pipeline es `oneshot`: termina al completar la ingesta y la exportación.