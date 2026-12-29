# Arquitectura — BinanceDataScience

> Documentos: `ingesta_datos.md` (negocio) y `diccionario_datos_snapshots.md` (esquema de snapshots). Los marcos interpretativos están en `ideas/` y están excluidos del contexto de agentes.

## 1. Alcance

ETL de futuros perpetuos USDⓈ-M de Binance con dos etapas posteriores opcionales: control de pantalla de Gemini para generar una respuesta analítica y/o envío de una gráfica local de Bollinger a Telegram.

- Símbolos: `BNBUSDT`, `ETHUSDT`, `XRPUSDT`, `SOLUSDT`, `BTCUSDT`, `ZECUSDT`.
- Timeframes: `5m`, `15m`, `12h`.
- Persistencia: **3 CSV por símbolo** en `outputs/data/<símbolo>/consolidado/` (`dataset_analisis_5m.csv`, `dataset_analisis_15m.csv`, `dataset_analisis_12h.csv`, 42 columnas cada uno).
- Exportación: snapshots de BTC (`Bitcoin_`) en `outputs/btcusdt/`; por defecto `5m` y `12h`.
- Artefactos auxiliares: `outputs/bitacora_gemini.md`, `outputs/imagenes/` (gráficas generadas localmente).
- Sin ejecución de órdenes, liquidaciones ni order book.

## 2. Topología

```text
launcher.sh
  ├── preparar_entorno.sh          (venv, dependencias por hash, py_compile)
  ├── gui_countdown_00.py          (10 s; en systemd solo si hay X11 y pantalla desbloqueada)
  └── orchestrator_01.py
        ├── ingestion_orchestrator_01.py
        │     ├── fetcher_02.py
        │     ├── data_consolidator_03.py
        │     ├── core_storage_04.py
        │     ├── gui_progress_banner_0.py
        │     └── export_outputs_05.py
        └── gemini_screen_control_v2/suborquestador_00.py
              ├── abre_chrome_01.py
              ├── validacion_chrome_gemini_02.py
              │     └── inicia_sesion_15.py / inicia_sesion_siguiente_16.py / inicia_sesion_contraseña_17.py (fallback de login)
              ├── abre_cuaderno_03.py
              ├── abre_conversacion_04.py
              ├── adjunta_archivo_05.py
              ├── adjunta_envia_prompt_06.py
              ├── valida_microfono_07.py
              ├── copia_respuesta_08.py
              ├── registra_envia_respuesta_09.py
              ├── envia_grafica_telegram_14.py
              ├── cierre_chrome_12.py
              └── notifica_telegram_13.py

telegram_control/  (venv y servicio propios; subproceso + logs/pipeline.lock)
data_ingestion/recovery_vision_06.py   (manual: diagnóstico/descarga de Klines Vision)
data_ingestion/metrics_vision_07.py    (manual: backfill de sentimiento sobre datasets)
```

| Módulo | Responsabilidad |
|---|---|
| `launcher.sh` | Prepara entorno, lock `flock`, `DISPLAY`/`XAUTHORITY`, decide interfaz (GUI/backend) y traduce códigos de salida. |
| `preparar_entorno.sh` | Crea/reutiliza `venv`, sincroniza `requirements.txt` por hash MD5 y verifica sintaxis de los scripts principales. |
| `gui_countdown_00.py` | Cuenta regresiva de 10 s con botones Solo descarga / Descarga + Gemini / Descarga + Gráfica / Cancelar; el timeout ejecuta Descarga + Gemini. |
| `orchestrator_01.py` | Orquesta ETL, exportación, etapa Gemini o gráfica local, avisos de ingesta parcial y códigos de salida. |
| `ingestion_orchestrator_01.py` | Descarga, consolidación, auditoría y exportación por símbolo/timeframe. |
| `fetcher_02.py` | Klines, funding y cinco métricas de sentimiento; reintentos y clasificación de errores. |
| `data_consolidator_03.py` | Normalización, derivadas, dataset de 42 columnas y persistencia incremental. |
| `core_storage_04.py` | Escritura atómica (`.tmp` + `os.replace`), reemplazo validado de cola y limpieza de temporales huérfanos. |
| `export_outputs_05.py` | Snapshot de BTC con esquema nuevo, BB 5m/30m/12h, métricas de apoyo y redondeo. |
| `gui_progress_banner_0.py` | Banner Tkinter de progreso de ingesta; se desactiva sin X11 accesible. |
| `entorno_grafico_00.py` | Helper para resolver `DISPLAY`/`XAUTHORITY` en procesos lanzados por systemd. |
| `log_config_00.py` | Configura los destinos de log del pipeline y orquestador. |
| `gemini_screen_control_v2/suborquestador_00.py` | Coordina la secuencia de pantalla de Gemini v2, bitácora, Telegram, gráfica y cierre de Chrome. |
| `envia_grafica_telegram_14.py` | Lee los snapshots 5m/12h, genera la gráfica local de Bollinger en CPU y la envía a Telegram. |
| `recovery_vision_06.py` | Utilidad manual: descarga Klines mensuales de Vision y cuenta filas en memoria; no escribe datasets. |
| `metrics_vision_07.py` | Backfill manual de sentimiento histórico de Vision directamente sobre los datasets. |
| `telegram_control/` | Bot de control con menú persistente; lanza el orquestador como subproceso con `logs/pipeline.lock`. |

### Flags de `orchestrator_01.py`

| Flag | Efecto |
|---|---|
| `--symbols S...` | Lista explícita de símbolos; se valida contra la whitelist y se respeta siempre. |
| `--data-dir RUTA` | Directorio base de datasets (por defecto `outputs/data`). |
| `--sin-export` | Desactiva la exportación de snapshots; sin snapshots nuevos se omiten Gemini y la gráfica. |
| `--sin-gemini` | Solo ingesta y snapshots (o gráfica si se combina con `--enviar-grafica`). |
| `--forzar-gemini` | Usa el último snapshot 5m disponible aunque no se haya actualizado en esta corrida. |
| `--enviar-grafica` | Tras la ingesta exitosa genera y envía la gráfica local de Bollinger por Telegram; exige `--sin-gemini`. |
| `--timeout-gemini SEGUNDOS` | Watchdog de la etapa Gemini (por defecto `2400` s). |
| `--timer` | Marca ejecución del timer: a las 10:00 y 18:00 procesa todos los pares; fuera de esas horas, solo BTC. |

### Códigos de salida del orquestador

| Código | Significado |
|---:|---|
| `0` | Descarga completada sin Gemini (`--sin-gemini`, o `--enviar-grafica` exitoso). |
| `2` | Argumentos inválidos (símbolos vacíos/fuera de whitelist, o `--enviar-grafica` sin `--sin-gemini`). |
| `20` | Descarga y flujo Gemini completados. |
| `21` | Descarga completada, pero Gemini se omitió (pantalla bloqueada, sin snapshot fresco, BTC no procesado o `--sin-export`). |
| `22` | Descarga completada, pero la gráfica local no se pudo generar/enviar. |
| `124` | La etapa Gemini excedió el watchdog; se mató su grupo y se cerró Chrome. |
| `125` | No se encontró el script de Gemini v2. |
| Otro | Fallo del pipeline ETL o de Gemini (se propaga el código). |

## 3. Flujo de ejecución

### 3.1 Launcher

1. Acepta `./launcher.sh`, `./launcher.sh --sin-gui` o `./launcher.sh --timer`; cualquier otro argumento sale con código 2.
2. Redirige stdout/stderr a `logs/orquestador.log` y toma `flock` no bloqueante sobre `logs/pipeline.lock` (compartido con Telegram). Si ya hay una ejecución, registra `[SKIP]` y sale con 0.
3. Ejecuta `preparar_entorno.sh` (venv, dependencias por hash, `py_compile` de `orchestrator_01.py` y `suborquestador_00.py`).
4. Fija `DISPLAY=:0` y resuelve `XAUTHORITY` (archivo del usuario o `xauth_*` en `/tmp`).
5. Decide cómo ejecutar Gemini:
   - `--sin-gui`: `--sin-gemini`.
   - Pantalla bloqueada (`loginctl LockedHint=yes`): `--sin-gemini`.
   - X11 accesible (`xset q`): lanza `gui_countdown_00.py`:
     - código 0 (Solo descarga) o 3/error gráfico → `--sin-gemini`;
     - código 1 (Cancelar) → no ejecuta nada y sale con 0;
     - código 2 (Descarga + Gemini o timeout de 10 s) → `--forzar-gemini`;
     - código 4 (Descarga + Gráfica) → `--sin-gemini --enviar-grafica`.
   - Sin X11 accesible: modo backend con `--sin-gemini`.
6. Añade `--timer` si corresponde y ejecuta `orchestrator_01.py`. Traduce los códigos de salida: `0`, `20`, `21` y `22` salen con 0 del launcher; cualquier otro se propaga como error (registrando el caso en el log).

### 3.2 Orquestador

1. Resuelve símbolos (`--symbols` explícito > timer a las 10/18 con todos los pares > BTC por defecto) y llama a `ingestion_orchestrator_01.ejecutar_pipeline`.
2. Si la ingesta no procesó ningún símbolo o falló la exportación solicitada, sale con código 1.
3. Si la ingesta fue parcial (fallos de algún símbolo o sentimiento incompleto) pero BTC se procesó correctamente, registra el aviso y envía un mensaje best-effort a Telegram con `notifica_telegram_13.py`.
4. Si `--enviar-grafica`: verifica que BTC se procesó y haya snapshot 5m fresco; ejecuta `envia_grafica_telegram_14.py` con el par 5m/12h emparejado y timeout de 180 s.
5. En caso contrario, etapa Gemini:
   - se omite si `--sin-gemini`, `--sin-export`, BTC no se procesó, la lista explícita no incluye BTC, la pantalla está bloqueada o no hay snapshot 5m fresco (código `21`);
   - con `--forzar-gemini` usa el snapshot 5m más reciente aunque no sea de esta corrida;
   - lanza `suborquestador_00.py` en su propio grupo de procesos con watchdog `ESPERA_GEMINI_S` (2400 s). Si expira, mata el grupo (SIGTERM + gracia + SIGKILL), ejecuta `cierre_chrome_12.py` y devuelve `124`.
6. Si la etapa Gemini falla, propaga su código; si termina bien, devuelve `20` y registra el cierre de pipeline.

### 3.3 Gemini v2 (`suborquestador_00.py`)

Secuencia principal (se detiene en el primer fallo y propaga código distinto de cero):

1. `abre_chrome_01.py`: tecla Windows → "chrome" → Enter.
2. `validacion_chrome_gemini_02.py`: confirma por OCR página de Gemini y sesión iniciada ("Probar"). Si no confirma sesión, ejecuta `inicia_sesion_15.py`, `inicia_sesion_siguiente_16.py` e `inicia_sesion_contraseña_17.py`, y revalida.
3. `abre_cuaderno_03.py`: localiza `TradingBitcoin` por OCR y hace clic.
4. `abre_conversacion_04.py`: clic fijo en la primera conversación.
5. `adjunta_archivo_05.py`: pulsa `+`, elige `Subir archivos` por OCR y deja abierto el diálogo.
6. `adjunta_envia_prompt_06.py`: resuelve el último par de snapshots 5m/12h, los adjunta, escribe el prompt con los nombres reales (pide solo `## ESCENARIO ALCISTA`, `## ESCENARIO BAJISTA` y `## CONCLUSION`, sin código ni gráfica), lo envía y espera 30 s.
7. `valida_microfono_07.py`: sondea cada 5 s la aparición del micrófono; si a los 2 minutos no aparece, busca por OCR `Pregunta a Gemini` y `Automático`; máximo 5 min incluyendo la espera inicial.
8. `copia_respuesta_08.py`: desplaza la conversación, pulsa copiar y valida el portapapeles sin liberarlo.
9. `registra_envia_respuesta_09.py`: escribe la respuesta narrativa en `outputs/bitacora_gemini.md` (append-only, con timestamp ISO y nombre de snapshot), separa alcista/bajista/conclusión y envía las secciones a Telegram (o narrativa completa como respaldo).
10. `envia_grafica_telegram_14.py`: lee ambos snapshots en CPU, genera la gráfica local de Bollinger 5m/30m/12h, la guarda en `outputs/imagenes/dd_mm_yyyy_hh_mm.png` y envía sus bytes a Telegram.

Al terminar (éxito, fallo o timeout) el suborquestador cierra la pestaña/ventana de Chrome con `cierre_chrome_12.py` si él abrió Chrome; en fallos duros o envíos parciales envía un aviso corto con `notifica_telegram_13.py`. Tiene un deadline global de 2100 s; el watchdog del orquestador es de 2400 s.

`envia_grafica_telegram_14.py` también se puede ejecutar de forma independiente o mediante `--enviar-grafica` del orquestador, sin abrir Chrome ni Gemini. Resuelve el último par de snapshots emparejados por nombre base `Bitcoin_DDMM_HHMM` (`_5.csv` y `_720.csv`) o acepta rutas explícitas `--snapshot-5m` / `--snapshot-12h`.

## 4. Extracción

| Fuente | Función | Endpoint | Parámetros |
|---|---|---|---|
| Klines | `obtener_klines_api` | `/fapi/v1/klines` (vía `futures_historical_klines`) | `symbol`, `interval`, `start_str`, `end_str` |
| Funding | `obtener_funding_rates` | `/fapi/v1/fundingRate` (vía `futures_funding_rate`) | `symbol`, `startTime`, `endTime`, `limit=1000` |
| Open Interest | `obtener_metricas_sentimiento_detallado` | `/futures/data/openInterestHist` | `symbol`, `period`, `startTime`, `endTime`, `limit=500` |
| Global Long/Short | idem | `/futures/data/globalLongShortAccountRatio` | idem |
| Top Accounts | idem | `/futures/data/topLongShortAccountRatio` | idem |
| Top Positions | idem | `/futures/data/topLongShortPositionRatio` | idem |
| Taker Volume | idem | `/futures/data/takerlongshortRatio` | idem |

- Klines/funding: cliente autenticado `python-binance`; `fetcher_02.py` reintenta errores transitorios (timeout, conexión, HTTP 418/429/5xx) hasta 3 intentos con backoff exponencial base 2 s, tope 60 s y jitter; respeta `Retry-After`.
- Sentimiento: HTTP directo a `fapi.binance.com` con `X-MBX-APIKEY`, timeout 10 s y hasta 3 intentos con backoff ante errores/HTTP 418/429/5xx.
- Rangos vacíos: el suborquestador ETL reintenta una vez tras 60 s; si sigue vacío registra warning y continúa.
- Un error persistente se registra y la corrida continúa con lo disponible; los fallos por símbolo se aíslan y se reportan como ingesta parcial.

## 5. Consolidación

- **Klines:** `normalizar_klines()` deduplica por `open_time_ms`; `combinar_klines()` hace upsert (la fila nueva manda sobre la vieja); se conserva la historia previa y solo se reconstruye la cola. No hay maestro de Klines.
- **Ventana histórica:** por defecto 3 años móviles; `12h` usa inicio fijo `2023-05-20T12:00:00+00:00` para alinear profundidad entre símbolos (`INICIO_HISTORICO`). Cada corrida reconstruye solo los últimos 5 días (`DIAS_RECONSTRUCCION_COLA=5`) y conserva la historia anterior; si el dataset está vacío o no cubre el inicio histórico, reconstruye completo.
- **Funding:** `fundingTime` se trunca al segundo (Binance a veces entrega +1/+2 ms) y se deduplica; no se persiste maestro. Se descarga el rango desde el inicio histórico mínimo hasta la fecha actual y se incorpora con `merge_asof` retrospectivo (`backward`) por `open_time_ms`, por lo que cada vela recibe la última tasa vigente y no se suman pagos.
- **Sentimiento:** se descargan cinco métricas y se unen por `timestamp` en memoria. El estado previo se reconstruye desde el dataset (`sentimiento_desde_dataset`); `fusionar_sentimiento_en_memoria` hace upsert por timestamp (lo nuevo no nulo rellena/actualiza, lo viejo rellena huecos) y no persiste maestros separados.
- **Huecos de sentimiento:** se detectan timestamps faltantes y filas con columnas obligatorias vacías dentro de la ventana de retención de 28 días; si hay más de 24 huecos dispersos se re-barre la ventana completa; la última vela en curso se excluye de la reparación de filas parciales.
- **Dataset:** metadatos/fechas → derivadas de precio (`retorno_pct`, `rango_hl_pct`) y flujo (`taker_sell_quote_asset_volume`, deltas) → `merge` exacto de sentimiento por `open_time_ms` → `recalcular_derivadas_sentimiento` (log-odds y `concentracion`) → `merge_asof` retrospectivo de funding → 42 columnas.
- **Backfill Vision:** `metrics_vision_07.py` calcula el hueco anterior al primer sentimiento de la API, descarga ZIP diarios de métricas (5m), mapea OI/ratios a las columnas del dataset, reconstruye el taker desde las velas consolidadas y reescribe directamente el dataset de forma atómica. No deja marcadores; la siguiente corrida del ETL trabaja sobre el dataset ya cubierto.

## 6. Incremental y persistencia

- Cada corrida reconstruye solo la cola de 5 días; el dataset completo se arma en memoria como historia + cola y se persiste truncando y añadiendo la cola si las filas históricas y la primera vela de la cola coinciden exactamente; en caso contrario se reescribe completo de forma atómica.
- `core_storage_04`: escritura `.tmp` única + `fsync` + `os.replace()`; `reemplazar_cola_csv()` valida cabecera, número de filas y primera vela antes de reemplazar; limpieza de temporales huérfanos al inicio de la corrida.
- El estado se infiere de `max(open_time_ms)` y de la cobertura del dataset; no hay checkpoints JSON ni archivos maestros de sentimiento/funding.

```text
outputs/data/<símbolo>/consolidado/
├── dataset_analisis_5m.csv     42 columnas
├── dataset_analisis_15m.csv    42 columnas
└── dataset_analisis_12h.csv    42 columnas

outputs/btcusdt/
├── Bitcoin_DDMM_HHMM_5.csv     5m · 288 filas · 45 columnas
└── Bitcoin_DDMM_HHMM_720.csv   12h · 56 filas · 27 columnas

outputs/imagenes/
└── dd_mm_yyyy_hh_mm.png        gráfica local de Bollinger

outputs/bitacora_gemini.md      bitácora append-only de respuestas Gemini
```

## 7. Exportación

- Exportador: `export_outputs_05.py`; solo símbolo `BTCUSDT` con prefijo `Bitcoin`. La exportación se invoca si se procesó al menos un símbolo y `exportar=True`; lee los datasets consolidados de BTC aunque la corrida haya sido de otros símbolos.
- Para cada timeframe se lee solo el encabezado y la cola del CSV: `límite + calentamiento` filas (`5m`: 288 + 144; `15m`: 1152 + 24; `12h`: 56 + 24) con ventana inicial de 1 MiB que crece si hace falta. El snapshot 5m además lee la cola de 56 filas del dataset 12h para proyectar BB 12h.
- Se ordena por `open_time_ms`, se normaliza `fecha_local` a hora local de México con formato `YYMMDD_HHMM` (ambos timeframes), se renombran columnas al esquema con unidades y se calculan ratios/métricas antes de recortar a las últimas N filas.
- **No se excluyen** la vela en formación ni filas con datos pendientes. La última fila se proyecta hacia adelante; las BB de timeframes superiores en el snapshot 5m usan solo velas cerradas y se alinean con `merge_asof` retrospectivo.
- Esquema: 19 columnas base + 18 BB (5m/30m/12h, 6 métricas cada una) + 8 métricas de apoyo en el snapshot 5m = **45 columnas**; 19 base + 6 BB 12h + `taker_delta_12h_usd` + `oi_btc_change_12h_pct` = **27 columnas** en el snapshot 12h. Las métricas de apoyo de 5m se alinean a bins UTC de 5m/30m/12h e incluyen el bin en formación; en el snapshot 5m los ratios/deltas de 30m y 12h se resamplean desde filas de 5m.
- Redondeo final en el exportador: precios, bandas BB USD, montos USD, OI USD y trades como enteros (`Int64`, sin `.0`); `volume_btc`/`oi_sum_open_interest_btc` 2 decimales; ratios 3; porcentajes 2 (pendiente BB 4, ancho BB 3, `pct_b` 2, funding 4). El detalle por campo está en `diccionario_datos_snapshots.md`.
- Nombre: `Bitcoin_<DDMM>_<HHMM>_<minutos>.csv`; `DDMM_HHMM` corresponde al momento de exportación en `America/Mexico_City`.
- Después de escribir y verificar el snapshot nuevo, limpia snapshots previos del mismo prefijo/timeframe; si la escritura falla, el archivo anterior se conserva. No hay histórico de snapshots por timeframe.

| Timeframe | Filas | Cobertura | Columnas | Notas |
|---|---:|---|---:|---|
| `5m` | 288 | 24 h | 45 | Incluye BB 5m/30m/12h y métricas de apoyo alineadas 5m/30m/12h (deltas, ratios taker y cambios de OI). |
| `12h` | 56 | 28 días | 27 | Incluye BB 12h, delta taker 12h y cambio de OI 12h. |
| `15m` | 1152 | 12 días | 27 | Solo si se solicita manualmente al exportador; no es predeterminado. |

## 8. Operación

- `launcher.sh` es el punto de entrada operativo; `preparar_entorno.sh` sincroniza el venv de la raíz.
- Cadencia bajo systemd: timer horario con retardo aleatorio de 20 s; `launcher.sh --timer` procesa BTC cada hora y todos los pares a las 10:00 y 18:00 local. Las corridas manuales sin `--symbols` ni `--timer` procesan solo BTC; para incluir otros pares hay que pasar `--symbols` explícitamente al orquestador o usar `--timer` dentro de las 10:00/18:00.
- `gui_countdown_00.py`: timeout o botón inicia; cancelar/cerrar detiene. En systemd solo se muestra si hay X11 accesible y la sesión no está bloqueada; si no, se ejecuta solo descarga.
- `gui_progress_banner_0.py`: Tkinter + `multiprocessing.Queue`, actualización cada 100 ms, topmost; se omite sin X11.
- `telegram_control/`: bot con venv, service y log propios. Modos: `ingest` (`--symbols BTCUSDT --sin-gemini`), `gemini` (`--symbols BTCUSDT --forzar-gemini`), `grafica` (`--symbols BTCUSDT --sin-gemini --enviar-grafica`). Invoca `orchestrator_01.py` como subproceso, hereda el lock `logs/pipeline.lock` y reporta el resultado con tail de logs.

### Logs (una carpeta, cuatro archivos)

| Archivo | Contenido |
|---|---|
| `logs/pipeline.logs` | Detalle de ingesta: Klines, funding, sentimiento, consolidación, backfill y exportación. |
| `logs/orquestador.log` | Hitos de orquestador/suborquestadores, errores, salida del launcher y del proceso lanzado por systemd. |
| `logs/telegram.log` | Bot de control y salida del pipeline lanzado desde Telegram. |
| `logs/gemini.log` | Detalle del control de pantalla de Gemini: ventana, capturas, clics, OCR, métricas, esperas, gráfica y cierre. |

`logs/` también contiene locks y hashes operativos (`pipeline.lock`, `telegram_bot.lock`, `.requirements.hash`, `.telegram_requirements.hash`).

## 9. Límites y deuda

| Tema | Estado |
|---|---|
| Última vela | Puede persistir parcial por rezago de taker/sentimiento; se repara en la corrida siguiente. El snapshot la incluye tal cual. |
| Sentimiento histórico | La API sirve ~28 días; la historia anterior se rellena manualmente con `metrics_vision_07.py`. |
| Taker histórico | Reconstruido desde velas (`buy = taker_buy_base_asset_volume`, `sell = volume - buy`); `NaN` si no hubo operaciones. |
| Fuentes de taker en snapshot | El ratio y los deltas del snapshot se calculan en USD desde Klines; no usan directamente los campos `taker_*` del sentimiento. |
| Costo por corrida | Dataset con truncado+append; el sentimiento se mantiene en memoria a partir del dataset. El funding se vuelve a descargar en el rango histórico. |
| Símbolo nuevo | Si su historia empieza después de la ventana móvil de 3 años, la reconstrucción completa puede repetirse. |
| Snapshots | Solo última versión por timeframe; la limpieza ocurre después de una escritura exitosa. |
| Funding en 12h | Se hereda la última tasa; no se suman los pagos de la vela. |
| Gemini/Gráfica | Requieren X11, sesión de Chrome con Gemini disponible y credenciales de Telegram; el watchdog y el deadline acotan la ejecución. |
| `DISPLAY` | `launcher.sh` fija `DISPLAY=:0` para GUI y Gemini; `entorno_grafico_00.py` resuelve `XAUTHORITY`. |

## 10. Dependencias

Python (venv raíz, `requirements.txt`): `python-binance`, `pandas`, `numpy`, `requests`, `python-dotenv`, `pyarrow`, `pyautogui`, `pyperclip`, `Pillow`, `rapidocr-onnxruntime`, `matplotlib`. Además se usan bibliotecas estándar como `tkinter`, `zoneinfo` y utilidades de `dateutil`.

Bot de Telegram (venv propio, `telegram_control/requirements.txt`): `python-telegram-bot`, `python-dotenv`.

Sistema: `xrandr`/`xset` (`x11-xserver-utils`), `wmctrl`, `xdotool`, `xfce4-screenshooter` (o `gnome-screenshot`/`scrot` como fallback), `python3-tk`, `python3-venv`, `flock` (`util-linux`), `loginctl`/systemd.
