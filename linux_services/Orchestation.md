# Operación con systemd

## Dependencias del sistema

```bash
sudo apt update
sudo apt install -y wmctrl xdotool x11-xserver-utils python3-tk
```

## Unidades

- `binance-pipeline.service`: ejecuta `launcher.sh` como usuario `julioc`.
- `binance-pipeline.timer`: ejecución horaria con retardo aleatorio de 20 s.

## Instalación

```bash
chmod +x /home/julioc/Documentos/BinanceDataScience/launcher.sh
sudo cp binance-pipeline.service binance-pipeline.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now binance-pipeline.timer
```

## Verificación

```bash
systemctl status binance-pipeline.timer
systemctl list-timers binance-pipeline.timer
journalctl -u binance-pipeline.service -n 100 --no-pager
tail -f /home/julioc/Documentos/BinanceDataScience/logs/pipeline.log
```

## Ejecución manual

```bash
sudo systemctl start binance-pipeline.service
```

El servicio es `oneshot`: termina al finalizar la ingesta y la UI opcional.
