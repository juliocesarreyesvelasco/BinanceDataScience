# Ingesta de datos — visión de negocio

> Arquitectura: `proceso_arquitectura_binance.md`. Diccionario de campos de los snapshots: `diccionario_datos_snapshots.md`. Los marcos interpretativos están en `ideas/` (excluidos del contexto de agentes).

## 1. Qué produce

Datos públicos de futuros perpetuos de Binance listos para analizar microestructura, posicionamiento y apalancamiento.

- 6 activos: `BNBUSDT`, `ETHUSDT`, `XRPUSDT`, `SOLUSDT`, `BTCUSDT` y `ZECUSDT`.
- Timeframes nativos: `5m`, `15m` y `12h`.
- Snapshots: solo para BTC. Por defecto se exportan `5m` y `12h`; `15m` está soportado si se solicita manualmente al exportador, pero no forma parte de la corrida estándar.
- Cadencia programada (timer de systemd): BTC cada hora; alts (`BNB`, `ETH`, `XRP`, `SOL`, `ZEC`) a las **10:00 y 18:00** hora local de México. Las ejecuciones manuales sin `--timer` procesan solo BTC salvo que se indique `--symbols` explícitamente.
- Cobertura: 3 años de precio/funding; sentimiento histórico desde el inicio de cada dataset (el `12h` arranca en un inicio fijo común) más la ventana de 28 días de la API.
- Productos: historia completa por símbolo para investigación, snapshots recientes de BTC para análisis externo, y —cuando se elige el flujo correspondiente— respuesta de Gemini en bitácora y gráfica local de Bollinger enviada a Telegram. No se ejecuta ninguna acción automática de trading sobre estos datos.

## 2. Preguntas que responde

- ¿Dónde se acumula el apalancamiento?
- ¿Quién está posicionado: retail, cuentas top o posiciones grandes?
- ¿El funding castiga a un lado del mercado?
- ¿Quién agrede el mercado: compradores o vendedores?
- ¿Precio y posicionamiento convergen o divergen?
- ¿En qué fase del ciclo está el mercado?

## 3. Fuentes

| Fuente | Aporta | Límite |
|---|---|---|
| Klines | Precio, volumen, trades y flujo taker | 3 años; el `12h` usa inicio común `2023-05-20T12:00:00Z` |
| Funding | Costo de mantener apalancamiento | 3 años; normalmente cada 8 h |
| Open Interest | Capital comprometido en contratos y en USD | 28 días de API; histórico vía Vision |
| Global Long/Short | Posicionamiento minorista | 28 días de API; histórico vía Vision |
| Top Accounts | Posicionamiento de cuentas top (top 20 % por margen) | 28 días de API; histórico vía Vision |
| Top Positions | Posicionamiento nocional de posiciones grandes | 28 días de API; histórico vía Vision |
| Taker Volume | Agresión compradora/vendedora publicada por Binance | 28 días de API; histórico reconstruido desde velas |

## 4. Lectura por familia

- **Precio/liquidez:** las Klines describen dirección, volumen, rango y operaciones; base para retorno, volatilidad y métricas de flujo.
- **Apalancamiento:** `oi_value_usd` mide capital nocional comprometido y `oi_sum_open_interest_btc` la suma de interés abierto en unidades base; OI creciente con precio lateral sugiere acumulación, caída violenta sugiere purga.
- **Posicionamiento:** `long_short_ratio_global`, `long_short_ratio_top_accounts` y `long_short_ratio_top_positions` separan retail, cuentas top y posiciones top. `concentracion_top_traders` resume la divergencia entre cuentas y tamaño de posiciones.
- **Flujo agresor:** `taker_buy_usd`, `taker_buy_sell_ratio_*_usd` y `taker_delta_*_usd` distinguen compradores y vendedores que consumen liquidez; validan rupturas y absorción. En el snapshot `5m` los deltas y ratios se alinean a bloques UTC de 5m, 30m y 12h (incluyendo el bloque en formación).
- **Funding:** costo periódico entre largos y cortos; alto castiga largos, negativo castiga cortos. En los snapshots se expresa como `funding_rate_pct`.
- **Volatilidad y referencia:** las Bandas de Bollinger (`bb_*`) aportan media, bandas, posición relativa (`pct_b`), pendiente y ancho en 5m/30m/12h.

## 5. Transformaciones clave

| Transformación | Efecto |
|---|---|
| Upsert de Klines | Antepone historia, rellena huecos y refresca la vela reciente por `open_time_ms`. |
| Reconstrucción por cola | Cada corrida recalcula solo los últimos 5 días del dataset y conserva la historia anterior. Si el dataset está vacío o no cubre el inicio histórico, reconstruye completo. |
| Cruce por timestamp | Une klines, sentimiento y funding por `open_time_ms`. |
| Sentimiento exacto | Asigna cada observación de sentimiento a su vela; no inventa filas ni rellena hacia adelante. |
| Funding heredado | Cada vela recibe la última tasa vigente al abrir; no se suman pagos dentro de una vela. |
| Retorno/rango | Dirección y volatilidad de la vela: `retorno_open_close_pct` y `rango_high_low_pct`. |
| Volumen vendedor y deltas | El flujo agresor se calcula en USD a partir de `quote_asset_volume` y `taker_buy_quote_asset_volume`, alineado a bloques UTC de 5m/30m/12h (resampleando 5m en el snapshot `5m`, con el bloque en formación incluido). |
| Log-odds | Escala simétrica para modelos; usa `log(long/short)` si hay cuentas y `log(ratio)` como respaldo. |
| Concentración | Diferencia de log-odds entre cuentas top y posiciones top. |
| Backfill Vision | Rellena el hueco anterior al primer dato de sentimiento de la API dentro del dataset consolidado. |
| Taker histórico | Se reconstruye desde velas consolidadas (`buy = taker_buy_base_asset_volume`, `sell = volume - buy`) porque la convención temporal del ratio de Vision cambió entre versiones. |
| Bandas de Bollinger | Se calculan 6 métricas por timeframe con ventana 20 y 2 desviaciones estándar; el snapshot `5m` incluye BB de 5m, 30m y 12h, y el de `12h` incluye solo las de 12h. |
| Proyección de snapshots | El snapshot conserva las últimas N filas sin muestreo, incluye la vela en formación y proyecta hacia adelante la última fila. |

## 6. Productos

### Historia completa

En `outputs/data/<símbolo>/consolidado/` se persisten **3 CSV por símbolo**:

- `dataset_analisis_5m.csv` (42 columnas)
- `dataset_analisis_15m.csv` (42 columnas)
- `dataset_analisis_12h.csv` (42 columnas)

No se persisten maestros separados de sentimiento ni de funding: el dataset consolidado es la única persistencia. El sentimiento y el funding se descargan/consolidan en memoria y se incorporan a la cola reconstruida.

Cada corrida reconstruye solo los últimos 5 días (klines + sentimiento + derivadas) y conserva la historia anterior mediante truncado + append atómico de la cola; si la validación falla o no se puede reemplazar solo la cola, se reescribe completo. El estado se infiere de `max(open_time_ms)` y de la cobertura del dataset; no hay checkpoints JSON ni marcadores de reconstrucción.

### Backfill histórico de sentimiento

```bash
venv/bin/python data_ingestion/metrics_vision_07.py --dry-run
venv/bin/python data_ingestion/metrics_vision_07.py
venv/bin/python data_ingestion/metrics_vision_07.py --symbols BTCUSDT --timeframes 12h
```

- Manual e independiente del ETL programado.
- Fuente: ZIP diarios de `data.binance.vision/.../daily/metrics/` con granularidad 5m.
- Rango: desde el inicio de cada dataset hasta la fila anterior al primer dato de sentimiento de la API.
- OI y ratios salen de Vision; el taker se reconstruye desde las velas del dataset porque el campo de Vision cambió de convención temporal varias veces.
- Escribe directamente sobre `dataset_analisis_<tf>.csv` de forma atómica; es idempotente y no usa marcadores `.reconstruir_dataset_<tf>`.
- No se ejecuta mientras corre el pipeline programado.

`data_ingestion/recovery_vision_06.py` es una utilidad manual de descarga de Klines mensuales desde Binance Vision; actualmente descarga y cuenta filas en memoria, sin escribir ni fusionar datasets.

### Snapshots de BTC

| Archivo | Timeframe | Filas | Cobertura | Columnas |
|---|---|---:|---|---:|
| `Bitcoin_DDMM_HHMM_5.csv` | 5m | 288 | 24 h | 45 |
| `Bitcoin_DDMM_HHMM_720.csv` | 12h | 56 | 28 días | 27 |

- `DDMM_HHMM` es la hora local de México del momento de exportación.
- `fecha_local` en el contenido es **hora local de México (`America/Mexico_City`) para ambos snapshots**, sin offset y con formato `YYMMDD_HHMM` (sin segundos), por ejemplo `261228_2000`.
- Esquema con unidades explícitas en el nombre (`_usd`, `_btc`, `_pct`). Incluye el nuevo campo `oi_sum_open_interest_btc` además de los campos base, las 6 métricas BB por timeframe y las métricas de apoyo (deltas taker y cambios de OI).
- El snapshot de `5m` contiene BB de 5m, 30m (resampleada desde 5m) y 12h (proyectada desde el dataset de 12h), además de métricas de apoyo alineadas a 5m/30m/12h (deltas, ratios taker y cambios de OI); el de `12h` contiene solo BB 12h y métricas de apoyo de la vela 12h.
- Se conservan la vela en formación y las filas finales con datos pendientes; la última fila se proyecta hacia adelante. No se excluyen filas por `NaN`.
- Los valores se redondean al final de la exportación: precios, bandas BB en USD, montos USD y trades como enteros; volúmenes en BTC a 2 decimales; ratios a 3; porcentajes a 2 (con excepciones documentadas); funding a 4.
- Solo se lee la cola del dataset consolidado (con filas de calentamiento para indicadores).
- La limpieza elimina los snapshots anteriores del mismo símbolo/timeframe **después** de escribir y verificar el nuevo; si la escritura falla, se conserva el último snapshot válido. No hay histórico de snapshots por timeframe.
- `15m` no es un timeframe de snapshot por defecto; si se ejecuta manualmente el exportador con `--timeframes 15m`, genera 1152 filas (12 días) y 27 columnas con el mismo patrón base + BB 15m + delta taker 15m + cambio de OI 15m.

El detalle de cada campo, su origen, fórmula, unidades y redondeo está en `diccionario_datos_snapshots.md`.

## 7. Cobertura y límites

| Dato | Cobertura | Implicación |
|---|---|---|
| Klines/funding | 3 años (`12h` desde 2023-05-20) | Contexto y modelos. |
| Sentimiento | Inicio del dataset + 28 días de API | La cola la captura la API; la historia anterior, Vision. |
| Snapshot 5m / 12h | 24 h / 28 días | Ventana reciente; no sirve para backtesting largo. |
| Snapshot 15m (opcional) | 12 días | Solo si se solicita manualmente al exportador. |
| Liquidaciones | No disponible | No se mide purga por liquidación directa. |
| Order book / trades individuales | No disponible | No se reconstruye intención por orden. |
| Mark Price / suministro circulante | No incluidos en snapshots | El dataset conserva `oi_cmc_circulating_supply` y otros campos, pero el snapshot no los exporta. |

- El sentimiento arranca en el inicio de cada dataset; antes no hay velas que alinear.
- Vision tiene huecos propios (2024-02-16, 2024-10-28, 2025-08-29) que se conservan sin inventar filas.
- El taker reconstruido para backfill queda `NaN` cuando la vela no tuvo operaciones; el ratio taker en USD del snapshot queda `NaN` si el volumen vendedor es cero.
- El funding se hereda; no se suman los pagos dentro de una vela de 12 h.
- Los ratios son snapshots del top 20 % por margen; no identifican traders individuales.
- La vela en formación puede tener OHLC/volumen parciales y sentimiento pendiente; se repara en corridas siguientes.
- La limpieza de snapshots es destructiva en el sentido de que solo conserva la última versión por timeframe; se ejecuta tras una escritura exitosa.
- El proyecto no ejecuta órdenes.

## 8. Casos de uso

- Detectar acumulación de apalancamiento y riesgo de purga.
- Comparar posicionamiento retail contra ballenas.
- Identificar acumulación, markup, distribución y markdown.
- Validar rupturas con flujo taker.
- Medir estrés de funding.
- Analizar el contexto reciente de BTC con archivos acotados y esquema explícito.
- Construir variables para modelos predictivos con la historia completa.

## 9. Glosario

| Término | Definición |
|---|---|
| Kline | Vela de precio con apertura, máximo, mínimo, cierre y volumen. |
| Funding | Pago periódico entre largos y cortos. |
| Open Interest | Interés abierto en futuros; se reporta en BTC y en valor USD. |
| Long/Short Ratio | Odds entre largo y corto; no es porcentaje. |
| Top Trader | Cuenta o posición del top 20 % por margen. |
| Taker | Orden que consume liquidez. |
| Mark Price | Referencia para funding y liquidaciones; no se exporta en snapshots. |
| Snapshot | Últimas N velas nativas de un timeframe, con indicadores derivados y redondeo final. |
| Bollinger (`bb_*`) | Banda media y bandas a ±2 desviaciones estándar de una ventana móvil de 20 cierres. |
| Microestructura | Estudio de liquidez, flujo y posicionamiento de corto plazo. |

## 10. Referencias

- `documentacion/proceso_arquitectura_binance.md`
- `documentacion/diccionario_datos_snapshots.md`
- `documentacion/ideas/`
