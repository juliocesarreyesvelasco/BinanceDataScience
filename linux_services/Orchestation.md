# Operación con systemd

## Dependencias del sistema

```bash
sudo apt update
sudo apt install -y x11-xserver-utils wmctrl xdotool xfce4-screenshooter python3-tk python3-venv util-linux
```

- `x11-xserver-utils` aporta `xset` y `xrandr`: el launcher comprueba el servidor X11 con `xset q` y la cuenta regresiva detecta la pantalla con `xrandr`.
- `wmctrl` y `xdotool` los usa `gemini_screen_control_v2` para listar/enfocar/cerrar ventanas de Chrome y validar el foco de la ventana activa.
- `xfce4-screenshooter` es el capturador de pantalla principal; los scripts de OCR aceptan `gnome-screenshot` o `scrot` como alternativas.
- `util-linux` aporta `flock` para el lock del pipeline; `loginctl` (de systemd) se usa para detectar la pantalla bloqueada.
- `python3-tk` y `python3-venv` son necesarios para la GUI, el banner de progreso y los entornos virtuales.

Las dependencias Python del pipeline se sincronizan desde `requirements.txt` en el venv raíz; el bot de Telegram usa su propio venv y `telegram_control/requirements.txt`.

## Unidades

| Unidad | Origen | Función |
|---|---|---|
| `binance-pipeline.timer` | `linux_services/` | Dispara el pipeline cada hora con retardo aleatorio de 20 s (`Persistent=true`). |
| `binance-pipeline.service` | `linux_services/` | Ejecuta `launcher.sh --timer` como usuario `julioc` (`oneshot`): a las 10:00 y 18:00 descarga todos los pares; el resto, solo BTC. |
| `binance-telegram-bot.service` | `telegram_control/systemd/` | Bot de control con modos de solo descarga BTC, descarga + Gemini y descarga + gráfica; reinicia en fallo. |

El servicio del pipeline es `oneshot`: termina cuando concluye la ingesta y la etapa configurada (exportación, flujo Gemini o gráfica local, según los flags que arme el launcher). Si el servicio se ejecuta con una sesión X11 accesible y desbloqueada, `launcher.sh --timer` muestra la cuenta regresiva de 10 s (por timeout elige Descarga + Gemini; también permite Solo descarga, Descarga + Gráfica o Cancelar). Si la pantalla está bloqueada o no hay X11, se ejecuta solo descarga con `--sin-gemini`.

El bot de Telegram usa su propio venv y comparte con el pipeline `logs/pipeline.lock` para impedir ejecuciones simultáneas.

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

El bot requiere `telegram_control/.env` con `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CONTROL_CHAT_ID` (y el pipeline usa el `.env` de la raíz para Binance y para los envíos de Telegram). El bot registra su salida en `logs/telegram.log`.

## Logs (una carpeta, cuatro archivos)

| Archivo | Contenido |
|---|---|
| `logs/pipeline.logs` | Detalle de ingesta, sin importar si la lanzó el timer o Telegram. |
| `logs/orquestador.log` | Hitos de orquestador/suborquestadores y salida del launcher. |
| `logs/telegram.log` | Bot y salida del pipeline lanzado desde Telegram. |
| `logs/gemini.log` | Detalle del control de pantalla de Gemini: ventana, capturas, clics, OCR, métricas, esperas, gráfica y cierre. |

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
# Pipeline completo con cuenta regresiva (solo BTC por defecto)
/home/julioc/Documentos/BinanceDataScience/launcher.sh

# Sin GUI: solo descarga BTC
/home/julioc/Documentos/BinanceDataScience/launcher.sh --sin-gui

# Directamente el orquestador: forzar símbolos, gráfica o Gemini
venv/bin/python orchestrator_01.py --symbols BTCUSDT --sin-gemini --enviar-grafica
venv/bin/python orchestrator_01.py --symbols BTCUSDT --forzar-gemini

# Forzar la unidad del timer una vez
sudo systemctl start binance-pipeline.service
```

Las ejecuciones manuales del launcher sin `--timer` procesan solo BTC; para incluir otros símbolos hay que pasar `--symbols` explícitamente al orquestador (o ejecutar con `--timer` dentro de las 10:00/18:00). Los códigos `0` y `20` del orquestador se consideran finalizaciones normales para el launcher (sale con 0); `21` (Gemini omitido), `22` (gráfica fallida) y los fallos reales se propagan como código distinto de cero.

El pipeline es `oneshot`: termina al completar la ingesta y la etapa configurada (Gemini o gráfica local), no queda como servicio residente.
