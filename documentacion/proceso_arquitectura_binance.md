# Arquitectura — BinanceDataScience

> Documentos relacionados: `ingesta_datos.md` (negocio), `diccionario_datos.md` (campos y linaje), `motor_cuantitativo_de_microestructura.md` y `ciclos_de_microestructura_y_fases_del_mercado.md` (interpretación).

## 1. Alcance

ETL de futuros perpetuos USDⓈ-M de Binance.

- Símbolos: `BNBUSDT`, `ETHUSDT`, `XRPUSDT`, `SOLUSDT`, `BTCUSDT`, `ZECUSDT`.
- Timeframes: `5m`, `15m`, `12h`.
- Fuente: API REST de Binance Futures.
- Persistencia: 7 CSV por símbolo en `outputs/data/<símbolo>/consolidado/`.
- Exportación: snapshots de BTC en `outputs/btcusdt/`.
- UI opcional: Chrome/Gemini con `--con-ui`.
- Fuera de alcance: Binance Vision automático, liquidaciones forzadas, order book y ejecución de órdenes.

## 2. Capas

| Capa | Módulos | Salida |
|---|---|---|
| Presentación | `launcher.sh`, `gui_countdown_00.py`, `data_ingestion/gui_progress_banner_0.py` | Selección de modo y progreso |
| Orquestación | `orchestrator_01.py`, `ingestion_orchestrator_01.py` | Coordinación y deltas |
| Extracción | `fetcher_02.py` | Datos en memoria |
| Consolidación | `data_consolidator_03.py` | Datasets y maestros |
| Persistencia | `core_storage_04.py` | CSV atómicos |
| Exportación | `export_outputs_05.py` | Snapshots por símbolo |
| Automatización | `automatizacion_gemini/` | Chrome/Gemini; no transforma datos |
| Respaldo manual | `recovery_vision_06.py` | Klines históricas desde Binance Vision |

## 3. Topología

```text
launcher.sh
  ├── gui_countdown_00.py
  ├── valida entorno y dependencias
  └── orchestrator_01.py
        ├── ingestion_orchestrator_01.py
        │     ├── fetcher_02.py
        │     ├── data_consolidator_03.py
        │     └── core_storage_04.py
        ├── export_outputs_05.py
        └── automatizacion_gemini/   (opcional)
```

## 4. Orquestadores

### 4.1 `orchestrator_01.py`

Ejecuta dos fases:

1. **ETL:** delega en `ingestion_orchestrator_01.ejecutar_pipeline()`.
2. **UI opcional:** solo con `--con-ui`, X11 alcanzable y exportación activa, ejecuta `browser_orchestrator_01.ejecutar_flujo_browser()`.

| Flag | Efecto |
|---|---|
| `--symbols` | Limita los símbolos. |
| `--data-dir` | Cambia la base de datos de ingesta; la exportación sigue escribiendo en `outputs/`. |
| `--sin-export` | Omite exportación y UI. |
| `--con-ui` | Ejecuta Chrome/Gemini al terminar la ingesta. |
| `--sin-ui` | Oculto; compatibilidad. |

- Si no se procesa ningún símbolo, termina con código 1.
- La comprobación X11 usa `xset q` con `DISPLAY` y `XAUTHORITY`.
- `--con-ui` sin exportación no lanza Chrome.

### 4.2 `ingestion_orchestrator_01.py`

- Historia: 3 años. Sentimiento: ventana de retención de 28 días.
- Reconstrucción incremental: conserva la historia anterior a los últimos 5 días y solo recalcula la cola de cada dataset. El maestro de sentimiento usa `append` cuando las filas nuevas van al final y el solape no cambia valores; si no, se reescribe completo.
- Cadencia: BTC cada hora; `BNB`, `ETH`, `XRP`, `SOL` y `ZEC` a las 10, 16 y 23 (hora local). El timer sigue siendo horario y `launcher.sh` decide los símbolos.
- Lotes: Klines de 30 días (`5m`/`15m`) o 180 días (`12h`); funding de 300 días; sentimiento de 480 puntos.
- Pausas: 1 s entre lotes de Klines/funding; 0.25 s entre lotes de sentimiento.
- Omite un símbolo si hay locks `.~lock.*#` en su carpeta `consolidado/`.
- Por símbolo: actualiza funding y, por timeframe, Klines, sentimiento, dataset y auditoría.
- Al final exporta snapshots de BTC aunque BTC no se haya procesado en esa corrida.
- Libera DataFrames con `del` y `gc.collect()`.

## 5. Extracción: `fetcher_02.py`

| Fuente | Función | Endpoint | Parámetros |
|---|---|---|---|
| Klines | `obtener_klines_api` | `/fapi/v1/klines` | `symbol`, `interval`, `start_str`, `end_str` |
| Funding | `obtener_funding_rates` | `/fapi/v1/fundingRate` | `symbol`, `startTime`, `endTime`, `limit=1000` |
| Sentimiento | `obtener_metricas_sentimiento` | 5 endpoints `/futures/data/*` | `symbol`, `period`, `startTime`, `endTime`, `limit=500` |

- Klines y funding usan el cliente autenticado de python-binance.
- Sentimiento usa HTTP directo con `X-MBX-APIKEY`, timeout de 10 s y hasta 3 intentos con backoff ante HTTP 418/429.
- Klines y funding delegan los reintentos al cliente.
- Un error persistente se registra y el pipeline continúa con los datos disponibles.
- Klines se normalizan a nombres internos; `k[11]` se descarta.

## 6. Consolidación: `data_consolidator_03.py`

### Klines

- `normalizar_klines()`: convierte tipos, deduplica por `open_time_ms` y ordena.
- `cargar_estado_klines(conservar_todas=False)`: lee el dataset operativo. Con `conservar_todas=True` mantiene las columnas de sentimiento/funding para reconstruir solo la cola sin perder la historia.
- `combinar_klines()`: upsert por `open_time_ms`; la fila nueva manda, rellena huecos y refresca velas ya escritas.
- No existe maestro de Klines.

### Funding

- `_normalizar_funding()`: `int64`, truncación de `fundingTime` al segundo, deduplicación y orden.
- `actualizar_master_funding()`: agrega solo `fundingTime > max`.

### Sentimiento

- `_normalizar_metricas_sentimiento()`: renombra las cinco métricas y las une por `timestamp` con `outer merge`.
- `_preparar_master_sentimiento()`: metadatos, tipos y esquema de 21 columnas.
- `actualizar_master_sentimiento()`: upsert por `timestamp`; el dato nuevo rellena nulos y no borra valores previos. Si todo lo nuevo va después del último `timestamp` y el solape no cambia valores, hace `append`; en caso contrario reescribe el maestro completo.
- Reparación de huecos: por timestamps faltantes y por filas con columnas obligatorias vacías. Si hay más de 24 huecos dispersos, se re-barre la ventana de 28 días.
- Backfill de Vision: si `metrics_vision_07.py` cambia el maestro, deja `.reconstruir_dataset_<tf>`; la siguiente corrida reconstruye el dataset completo de ese timeframe y elimina el marcador.

### Dataset

`construir_dataset()`:

1. Metadatos y fechas.
2. Derivadas de precio y flujo agresor.
3. `merge` exacto de sentimiento por `open_time_ms = timestamp`.
4. `merge_asof` retrospectivo de funding.
5. Reindexado a 42 columnas.

`concatenar_dataset()` une la historia inmutable (anterior a 5 días) con la cola recalculada. El orquestador corta en `fecha_fin - 5 días`; solo reconstruye todo si el dataset está vacío, no cubre el inicio histórico o hay un marcador de backfill pendiente.

`guardar_dataset_incremental()` trunca el CSV en el borde de la historia y añade solo la cola. Antes valida cabecera, número de filas y primera vela de la cola; si algo no coincide, cae a `guardar_dataset()` (reescritura completa). Evita reescribir ~160 MB por corrida.

### Lectura

`pandas.read_csv(engine="pyarrow")`; si PyArrow no está disponible, usa `low_memory=False`.

## 7. Persistencia y estado

```text
outputs/data/<símbolo>/consolidado/
├── funding_rates_master.csv          9 columnas
├── sentimiento_5m_master.csv        21 columnas
├── sentimiento_15m_master.csv       21 columnas
├── sentimiento_12h_master.csv       21 columnas
├── dataset_analisis_5m.csv          42 columnas
├── dataset_analisis_15m.csv         42 columnas
└── dataset_analisis_12h.csv         42 columnas
```

- `core_storage_04.escribir_csv()` escribe `.tmp` y reemplaza con `os.replace()`.
- `core_storage_04.agregar_csv()` añade filas al final validando la cabecera; si no coincide, el llamador cae a una reescritura completa.
- `core_storage_04.reemplazar_cola_csv()` trunca en el borde de la historia y añade la cola; valida cabecera, total de filas y primera vela. Si algo no encaja, el llamador reescribe completo.
- El estado se infiere del máximo de `open_time_ms`, `fundingTime` y `timestamp`.
- No hay checkpoints JSON ni maestros de Klines.

## 8. Exportación: `export_outputs_05.py`

- Exporta `BTCUSDT` (prefijo `Bitcoin_`) en `outputs/btcusdt/`.
- Origen: `outputs/data/<símbolo>/consolidado/dataset_analisis_<tf>.csv`.
- Lee encabezado y cola del CSV: ventana inicial de 1 MiB ampliada hasta reunir las filas necesarias.
- Ordena por `open_time_ms`, excluye la vela en formación y las filas finales sin `taker_buy_sell_ratio`.
- Conserva las últimas N filas:

| Timeframe | Minutos | Filas | Cobertura |
|---|---:|---:|---|
| `5m` | 5 | 768 | 64 h |
| `15m` | 15 | 1152 | 12 días |
| `12h` | 720 | 56 | 28 días |

- Proyecta las 18 columnas de `COLUMNAS_COMPACTAS` y registra las ausentes en el log.
- Escribe con `.tmp` + `os.replace()`.
- Nombre: `<Prefijo>_<DDMM>_<HHMM>_<minutos>.csv` (`Bitcoin_`); `DDMM_HHMM` en `America/Mexico_City` al exportar.
- `fecha_local` se recalcula desde `open_time_ms`: CDMX en 5m/15m y UTC en 12h, sin sufijo de offset. El dataset completo sí conserva el offset.
- Antes de exportar elimina snapshots previos que cumplen `^(data_\d{6}|<Prefijo>_\d{4}_\d{4})_(5|15|720)\.csv$`. Si falta el dataset de BTC, su carpeta queda vacía.
- Sin muestreo: el recorte es por número de filas.
- CLI: `--data-dir`, `--out-dir`, `--timeframes`, `--symbols` y `--incluir-vela-en-formacion`.

## 9. Automatización Gemini: `automatizacion_gemini/`

Solo se ejecuta con `--con-ui`, exportación activa y X11 alcanzable. No transforma datos.

| Archivo | Función |
|---|---|
| `browser_orchestrator_01.py` | Ejecuta los cuatro pasos y devuelve éxito o fallo. |
| `chrome_launcher_02.py` | Detecta la pantalla principal, lanza Chrome y maximiza la ventana. |
| `chat_selector_03.py` | Abre el cuaderno `TradingBitcoin` y la primera conversación; verifica y reintenta. |
| `verificacion_clicks_04.py` | Captura regiones por X11 y verifica sidebar, cuaderno y navegación por píxeles. |
| `adjuntar_archivo_05.py` | Localiza el snapshot `Bitcoin_*_5.csv` más reciente y lo adjunta. |
| `test_process.py` | Prueba manual: `--diagnostico` y `--adjuntar`; sin flags solo valida configuración. |

Flujo:

1. `xrandr` obtiene resolución y offset del monitor primario.
2. Lanza Chrome con `CHROME_BIN` o, si falla, con la tecla Super.
3. `wmctrl` localiza la ventana (`Gemini` o `Google Chrome`) y la maximiza.
4. Verifica que la ventana activa sea Chrome/Chromium; si no, aborta.
5. Expande el sidebar si está colapsado y confirma el cambio por píxeles.
6. Hace clic en el cuaderno `TradingBitcoin` y espera cuatro señales: sidebar expandido, fila resaltada, título visible y `Conversaciones anteriores` visible.
7. Hace clic en la primera conversación y confirma el cambio del panel principal.
8. Busca el snapshot más reciente (`^Bitcoin_\d{4}_\d{4}_5\.csv$` por `mtime`).
9. Pulsa `+` → `Subir archivos`, espera el diálogo y entra en `Recientes`.
10. Busca el nombre con `Ctrl+F` y `xdotool`; si el diálogo sigue abierto, usa `Ctrl+L` con la ruta completa.
11. Considera exitoso el adjuntado solo si el diálogo se cerró.

| Variable | Defecto | Efecto |
|---|---|---|
| `CHROME_BIN` | `google-chrome` | Binario de Chrome. |
| `GEMINI_CUADERNO_X/Y` | `143` / `430` | Coordenada del cuaderno. |
| `GEMINI_CONVERSACION_X/Y` | `1000` / `688` | Coordenada de la conversación. |
| `GEMINI_EXPANDIR_X/Y` | `30` / `115` | Coordenada del botón para expandir el sidebar. |
| `GEMINI_MAS_X/Y` | `806` / `951` | Coordenada del botón `+`. |
| `GEMINI_SUBIR_X/Y` | `840` / `584` | Coordenada de `Subir archivos`. |
| `GEMINI_RECIENTES_X/Y` | `480` / `127` | Coordenada de `Recientes`. |

- Coordenadas calibradas para 1920x1080, Chrome maximizado, zoom 100 % y tema claro.
- Un fallo de UI se registra como advertencia y no invalida el ETL.
- El logging se configura una vez en `orchestrator_01.py` o en el `__main__` de los scripts standalone; los módulos usan `binance_orquestador.gemini`.

## 10. Operación

- `launcher.sh`: crea/reutiliza `venv`, sincroniza dependencias por hash, configura X11, ejecuta la cuenta regresiva y lanza el orquestador.
- `gui_countdown_00.py`: 10 s. Códigos: `0` completo, `1` cancelar, `2` solo ingesta, `3` timeout (solo ingesta). El launcher solo traduce `0` a `--con-ui`.
- `gui_progress_banner_0.py`: Tkinter con `multiprocessing.Queue`, actualización cada 100 ms y ventana topmost.
- Logs: `logs/pipeline.log`; `launcher.sh` redirige stdout y stderr.
- Timer de systemd: unidades en `linux_services/`; se dispara cada hora con retardo aleatorio de 20 s. `launcher.sh` decide los símbolos: BTC en todas las horas y el resto de pares a las 10, 16 y 23.

## 11. Límites y deuda técnica

| Tema | Estado |
|---|---|
| Ruta de datos | Toda la persistencia usa `outputs/data/`, incluido `recovery_vision_06.py`. |
| Huecos de Klines | Se solicitan y `combinar_klines()` los rellena con upsert; ya no se descartan. |
| Última vela | Puede persistir parcial por el rezago del taker; se repara en la corrida siguiente. |
| Costo por corrida | Se acota reconstruyendo solo la cola de 5 días y con `append` del maestro de sentimiento. |
| Snapshot | La limpieza inicial es destructiva: si la exportación falla después, no quedan snapshots. |
| Snapshots históricos | Solo se conserva la última corrida; dos corridas en el mismo minuto se sobrescriben. |
| Símbolos del snapshot | Solo BTC. |
| `fecha_procesamiento` | Las filas históricas conservan la marca de la corrida en que se escribieron. |
| UI Gemini | Coordenadas y títulos de ventana dependen de calibración manual. |
| `DISPLAY` | `launcher.sh` fija `DISPLAY=:0`. |
| Órdenes | El proyecto no ejecuta órdenes; solo ingesta datos y prepara el análisis. |

## 12. Dependencias

| Librería | Uso |
|---|---|
| `python-binance` | Cliente de Klines y funding. |
| `pandas` | DataFrames, merges y CSV. |
| `numpy` | Soporte numérico. |
| `pyarrow` | Lectura rápida de CSV. |
| `requests` | Endpoints de sentimiento y Vision. |
| `python-dotenv` | Credenciales desde `.env`. |
| `tkinter` | Cuenta regresiva y banner. |
| `zoneinfo` | Hora de `America/Mexico_City`. |
| `dateutil` | Paginación mensual en Binance Vision. |
| `pyautogui` | Automatización de Chrome. |
| `python-xlib` | Captura y verificación X11. |

Herramientas de sistema: `xrandr`, `wmctrl`, `xdotool`, `x11-xserver-utils` y `python3-tk`.

## 13. Referencias

- `documentacion/ingesta_datos.md`
- `documentacion/diccionario_datos.md`
- `data_ingestion/`
- `automatizacion_gemini/`
