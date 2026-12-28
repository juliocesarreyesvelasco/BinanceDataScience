# Operación con systemd

## Dependencias del sistema

```bash
sudo apt update
sudo apt install -y x11-xserver-utils wmctrl xdotool xfce4-screenshooter python3-tk python3-venv util-linux
```

`wmctrl` y `xdotool` los usa `gemini_screen_control_v2` para localizar, activar y validar la geometría de Chrome. `xfce4-screenshooter` es el capturador de pantalla principal; también se aceptan `gnome-screenshot`, `scrot` o ImageMagick `import`.

## Unidades

| Unidad | Origen | Función |
|---|---|---|
| `binance-pipeline.timer` | `linux_services/` | Dispara el pipeline cada hora con retardo aleatorio de 20 s. |
| `binance-pipeline.service` | `linux_services/` | Ejecuta `launcher.sh --timer` como usuario `julioc` (`oneshot`): a las 10:00 y 18:00 descarga alts; el resto, BTC. |
| `binance-telegram-bot.service` | `telegram_control/systemd/` | Bot de control; reinicia en fallo. |

## Instalación

```bash
chmod +x /home/julioc/Documentos/BinanceDataScience/launcher.sh
sudo cp linux_services/binance-pipeline.service linux_services/binance-pipeline.timer /etc/systemd/system/
sudo cp telegram_control/systemd/binance-telegram-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-pipeline.timer
sudo systemctl enable --now binance-telegram-bot.service

# Si las unidades ya estaban instaladas, recargar y reiniciar el timer para
# que tome el ExecStart actualizado (`launcher.sh --timer`).
sudo systemctl restart binance-pipeline.timer
```

El bot requiere `telegram_control/.env` con `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CONTROL_CHAT_ID`.

## Logs (una carpeta, cuatro archivos)

| Archivo | Contenido |
|---|---|
| `logs/pipeline.logs` | Detalle de ingesta, sin importar si la lanzó el timer o Telegram. |
| `logs/orquestador.log` | Hitos de orquestador/suborquestadores y salida del launcher. |
| `logs/telegram.log` | Bot y salida del pipeline lanzado desde Telegram. |
| `logs/gemini.log` | Detalle del control de pantalla de Gemini: ventana, capturas, clics, métricas y esperas. |

```bash
tail -f logs/pipeline.logs logs/orquestador.log logs/telegram.log logs/gemini.log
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