# Arquitectura — BinanceDataScience

> Documentos: `ingesta_datos.md` (negocio). Los marcos interpretativos están en `ideas/` y están excluidos del contexto de agentes.

## 1. Alcance

ETL de futuros perpetuos USDⓈ-M de Binance.

- Símbolos: `BNBUSDT`, `ETHUSDT`, `XRPUSDT`, `SOLUSDT`, `BTCUSDT`, `ZECUSDT`.
- Timeframes: `5m`, `15m`, `12h`.
- Persistencia: 7 CSV por símbolo en `outputs/data/<símbolo>/consolidado/`.
- Exportación: snapshots de BTC (`Bitcoin_`) en `outputs/btcusdt/`.
- Sin ejecución de órdenes, liquidaciones ni order book.

## 2. Topología

```text
launcher.sh
  ├── gui_countdown_00.py          (10 s; cancelar detiene el proceso)
  ├── venv y dependencias por hash
  └── orchestrator_01.py
        └── ingestion_orchestrator_01.py
              ├── fetcher_02.py
              ├── data_consolidator_03.py
              ├── core_storage_04.py
              └── export_outputs_05.py

telegram_control/  (venv y servicio propios; subproceso + logs/pipeline.lock)
data_ingestion/recovery_vision_06.py   (manual: Klines históricas)
data_ingestion/metrics_vision_07.py    (manual: backfill de sentimiento)
```

| Módulo | Responsabilidad |
|---|---|
| `orchestrator_01.py` | Configura loggers y delega en el ETL. Flags: `--symbols`, `--data-dir`, `--sin-export`. |
| `ingestion_orchestrator_01.py` | Ingesta, consolidación, auditoría y exportación. |
| `fetcher_02.py` | Klines, funding y cinco métricas de sentimiento. |
| `data_consolidator_03.py` | Normalización, maestros, dataset de 42 columnas e incremental. |
| `core_storage_04.py` | Escritura atómica, append y reemplazo de cola. |
| `export_outputs_05.py` | Snapshots compactos de BTC. |
| `recovery_vision_06.py` | Klines históricas de Binance Vision. |
| `metrics_vision_07.py` | Backfill de sentimiento histórico. |

## 3. Extracción

| Fuente | Función | Endpoint | Parámetros |
|---|---|---|---|
| Klines | `obtener_klines_api` | `/fapi/v1/klines` | `symbol`, `interval`, `start_str`, `end_str` |
| Funding | `obtener_funding_rates` | `/fapi/v1/fundingRate` | `symbol`, `startTime`, `endTime`, `limit=1000` |
| Sentimiento | `obtener_metricas_sentimiento` | 5 endpoints `/futures/data/*` | `symbol`, `period`, `startTime`, `endTime`, `limit=500` |

- Klines/funding: cliente autenticado python-binance; reintentos delegados al cliente.
- Sentimiento: HTTP directo con `X-MBX-APIKEY`, timeout de 10 s y hasta 3 intentos con backoff ante HTTP 418/429.
- Un error persistente se registra y la corrida continúa con lo disponible.

## 4. Consolidación

- Klines: `normalizar_klines()` deduplica por `open_time_ms`; `combinar_klines()` hace upsert; `cargar_estado_klines(conservar_todas=True)` permite reconstruir solo la cola. No hay maestro de Klines.
- Funding: `fundingTime` se trunca al segundo y se agregan solo valores > máximo.
- Sentimiento: cinco métricas unidas por `timestamp`; maestro de 21 columnas con upsert que rellena nulos sin borrar datos previos. Append si todo lo nuevo va al final y el solape no cambia.
- Huecos de sentimiento: se reparan timestamps faltantes y filas parciales; si hay más de 24 huecos dispersos se re-barre la ventana de 28 días.
- Dataset: metadatos/fechas → derivadas de precio y flujo → `merge` exacto de sentimiento → `merge_asof` retrospectivo de funding → 42 columnas.
- Backfill Vision: si `metrics_vision_07.py` cambia un maestro, deja `.reconstruir_dataset_<tf>`; la siguiente corrida reconstruye ese dataset y elimina el marcador.

## 5. Incremental y persistencia

- Cada corrida reconstruye solo los últimos 5 días; la historia anterior se conserva.
- Dataset: truncado + append (~0,2 s). Si cabecera, filas o primera vela no validan, reescritura completa.
- Sentimiento: append si el solape no cambia; si no, reescritura del maestro.
- Reconstrucción completa si el dataset está vacío, no cubre el inicio histórico o hay marcador de backfill.
- `core_storage_04`: `.tmp` + `os.replace()`, append validado y reemplazo de cola validado.
- El estado se infiere de `max(open_time_ms)`, `max(fundingTime)` y `max(timestamp)`. No hay checkpoints JSON.

```
outputs/data/<símbolo>/consolidado/
├── funding_rates_master.csv          9 columnas
├── sentimiento_5m_master.csv        21 columnas
├── sentimiento_15m_master.csv       21 columnas
├── sentimiento_12h_master.csv       21 columnas
├── dataset_analisis_5m.csv          42 columnas
├── dataset_analisis_15m.csv         42 columnas
├── dataset_analisis_12h.csv         42 columnas
└── .reconstruir_dataset_<tf>        marcador temporal de backfill
```

## 6. Exportación

- Solo BTC; no depende de qué símbolos se ingirieron en la corrida.
- Lee encabezado y cola del CSV (ventana inicial de 1 MiB) y excluye la vela en formación y las filas finales sin `taker_buy_sell_ratio`.
- Proyecta 18 columnas (`COLUMNAS_COMPACTAS`) sin muestreo.
- Nombre: `Bitcoin_<DDMM>_<HHMM>_<minutos>.csv`; `DDMM_HHMM` en `America/Mexico_City`.
- `fecha_local` sin offset: CDMX en 5m/15m y UTC en 12h. El dataset completo conserva el offset.
- Limpia snapshots previos antes de exportar; si falla después, la carpeta puede quedar vacía.

| Timeframe | Filas | Cobertura |
|---|---:|---|
| 5m | 768 | 64 h |
| 15m | 1152 | 12 días |
| 12h | 56 | 28 días |

## 7. Operación

- `launcher.sh`: venv, dependencias por hash, X11 para la GUI, cuenta regresiva y lock `flock`. Stdout/stderr → `logs/orquestador.log`.
- Cadencia (solo bajo systemd): BTC cada hora; alts (`BNB`, `ETH`, `XRP`, `SOL`, `ZEC`) a las 10, 16 y 21. Las corridas manuales procesan todos los símbolos.
- Timer horario con retardo aleatorio de 20 s (`linux_services/`).
- `gui_countdown_00.py`: timeout o botón inicia; cancelar/cerrar detiene.
- `gui_progress_banner_0.py`: Tkinter + `multiprocessing.Queue`, actualización cada 100 ms, topmost.
- `telegram_control/`: bot con venv, service y log propios; invoca el pipeline como subproceso y comparte `logs/pipeline.lock`.

### Logs (una carpeta, tres archivos)

| Archivo | Contenido |
|---|---|
| `logs/pipeline.logs` | Detalle de ingesta: Klines, funding, sentimiento, consolidación y exportación. |
| `logs/orquestador.log` | Hitos: inicio/fin, símbolos, omisiones, errores y resultado. |
| `logs/telegram.log` | Bot y salida del pipeline lanzado desde Telegram. |

`logs/` también contiene locks y hashes operativos.

## 8. Límites y deuda

| Tema | Estado |
|---|---|
| Última vela | Puede persistir parcial por rezago del taker; se repara en la corrida siguiente. |
| Sentimiento histórico | La API sirve 28 días; la historia anterior se rellena una vez con `metrics_vision_07.py`. |
| Taker histórico | Reconstruido desde velas (`buy = taker_buy_base_asset_volume`, `sell = volume - buy`); `NaN` si no hubo operaciones. |
| Costo por corrida | Dataset con truncado+append (~0,2 s); el maestro de sentimiento puede reescribirse completo si cambia la vela en curso (~8,7 s en 5m). |
| Símbolo nuevo | Si su historia empieza después de la ventana móvil de 3 años, la reconstrucción completa puede repetirse. |
| Snapshots | Solo última corrida; la limpieza inicial es destructiva. |
| Funding en 12h | Se hereda la última tasa; no se suman los pagos de la vela. |
| `DISPLAY` | `launcher.sh` fija `DISPLAY=:0` para GUI. |

## 9. Dependencias

`python-binance`, `pandas`, `numpy`, `pyarrow`, `requests`, `python-dotenv`, `tkinter`, `zoneinfo`, `dateutil`.

Sistema: `xrandr`, `python3-tk`, `flock`. `wmctrl` y `xdotool` ya no se usan.