# Ingesta de datos — visión de negocio

> Arquitectura: `proceso_arquitectura_binance.md`. Campos y linaje: `diccionario_datos.md`. Interpretación: `motor_cuantitativo_de_microestructura.md` y `ciclos_de_microestructura_y_fases_del_mercado.md`.

## 1. Qué produce

Datos públicos de futuros perpetuos de Binance listos para analizar microestructura, posicionamiento y presión de apalancamiento.

- 6 activos: BNB, ETH, XRP, SOL, BTC y ZEC.
- 3 temporalidades: 5m, 15m y 12h.
- Cobertura: 3 años de precio y funding; 12h alineado desde 2023-05-20 en todos los activos; sentimiento histórico desde el inicio de cada dataset (12h desde 2023-05-20, 15m desde 2023-10-17/11-12, 5m desde 2023-11-01/11-12) más 28 días de API que se siguen acumulando.
- Dos productos: historia completa para investigación y snapshots recientes de BTC para análisis asistido por IA.

## 2. Preguntas que responde

- ¿Dónde se acumula el apalancamiento?
- ¿Quién está posicionado: retail, cuentas grandes o ballenas?
- ¿El funding castiga a un lado del mercado?
- ¿Quién agrede el mercado: compradores o vendedores?
- ¿Precio y posicionamiento están alineados o divergen?
- ¿En qué fase del ciclo está el mercado: acumulación, markup, distribución o purga?

## 3. Fuentes

| Fuente | Aporta | Límite |
|---|---|---|
| Klines | Precio, volumen, volatilidad y liquidez por vela | 3 años |
| Funding | Costo de mantener una posición apalancada | 3 años; cada 8 h |
| Open Interest | Valor del apalancamiento abierto | 28 días de API; histórico vía Binance Vision |
| Global Long/Short | Posicionamiento minorista | 28 días de API; histórico vía Binance Vision |
| Top Accounts | Posicionamiento de cuentas top | 28 días de API; histórico vía Binance Vision |
| Top Positions | Posicionamiento de posiciones grandes | 28 días de API; histórico vía Binance Vision |
| Taker Volume | Volumen agresor comprador y vendedor | 28 días de API; histórico reconstruido desde velas |
| Binance Vision | Métricas diarias 5m (OI, ratios, taker) selladas | Solo diario; sin conteos long/short ni supply |

## 4. Lectura por familia

- **Precio y liquidez:** las Klines describen qué hizo el precio, con cuánto volumen y en qué rango. Base para retorno, volatilidad y absorción.
- **Apalancamiento:** el Open Interest mide capital comprometido. OI creciente con precio lateral sugiere acumulación; caída violenta sugiere purga.
- **Posicionamiento:** los ratios long/short separan retail (`global_ls_ratio`), cuentas top (`top_accounts_ratio`) y posiciones top (`top_positions_ratio`). La divergencia entre ellos aporta más que un ratio aislado.
- **Flujo agresor:** el volumen taker distingue compradores y vendedores que consumen liquidez. Sirve para validar rupturas, absorción y trampas.
- **Costo de mantener:** el funding es el pago periódico entre largos y cortos. Funding alto castiga a los largos; negativo, a los cortos.

## 5. Transformaciones clave

| Transformación | Efecto |
|---|---|
| Fusión incremental de klines | Upsert por `open_time_ms`: antepone histórico, rellena huecos y refresca la vela más reciente. |
| Consolidación por timestamp | Une precio, sentimiento y funding en una línea temporal. |
| Alineación exacta de sentimiento | Asigna cada observación a su vela; no inventa datos. |
| Funding heredado | Cada vela recibe la última tasa vigente. |
| Retorno y rango | Resumen de dirección y volatilidad de la vela. |
| Volumen vendedor | Deriva la parte vendedora del volumen taker. |
| Deltas de volumen | Flujo agresor comprador, vendedor y neto de cada vela. |
| Ratios en log-odds | Escala simétrica y comparable para modelos. |
| Fallback de log-odds | Si faltan cuentas long/short, usa `log(ratio)`; matemáticamente equivalente. |
| Backfill de sentimiento | Antepone historia desde Binance Vision sin tocar la cola que administra la API. |
| Taker desde velas | Reconstruye `buyVol`, `sellVol` y ratio con `taker_buy_base_asset_volume` y `volume`. |
| Concentración | Compara cuentas top contra nocional top. |
| Hora local | Referencia de México para lectura operativa. |
| Proyección de 18 columnas | Reduce ruido sin alterar las velas del snapshot. |

## 6. Productos

### Historia completa

En `outputs/data/<símbolo>/consolidado/` se generan 7 archivos por símbolo:

- 3 datasets analíticos, uno por temporalidad.
- 3 maestros de sentimiento, uno por temporalidad.
- 1 maestro de funding, compartido por las tres temporalidades.

Conservan la historia completa y alimentan el estado incremental.

#### Actualización incremental

Cada corrida no reconstruye los 3 años de historia:

- **Dataset:** conserva tal cual las filas anteriores a los últimos 5 días y solo reconstruye la cola (klines + sentimiento + derivadas + funding) de esos 5 días. Si el dataset está vacío o no cubre el inicio histórico, se reconstruye completo (primera carga o backfill). Al guardar, reemplaza solo la cola del CSV (truncado + append) cuando el archivo conserva exactamente la historia; si la cabecera, el número de filas o la primera vela no coinciden, reescribe completo.
- **Sentimiento:** cuando las filas nuevas son estrictamente posteriores al último `timestamp` y el solape re-consultado no cambia valores, se hace `append` al maestro; si hay actualizaciones o huecos en medio, se reescribe completo.
- Esto mantiene acotado el costo por corrida aunque la historia siga creciendo.

#### Backfill histórico de sentimiento

`data_ingestion/metrics_vision_07.py` antepone la historia de sentimiento que la
API ya no sirve (solo conserva 30 días). Es un proceso manual, independiente del
ETL programado:

```bash
venv/bin/python data_ingestion/metrics_vision_07.py --dry-run   # plan sin descargar
venv/bin/python data_ingestion/metrics_vision_07.py              # 5 símbolos
venv/bin/python data_ingestion/metrics_vision_07.py --symbols BTCUSDT --timeframes 12h
```

- Fuente: ZIP diarios de `data.binance.vision/data/futures/um/daily/metrics/` con granularidad 5m.
- Rango: desde el inicio del `dataset_analisis_<tf>` hasta la vela anterior al primer dato de API.
- Open interest y ratios salen de Vision (coinciden con la API; diferencias < 3e-4).
- Taker se reconstruye desde las velas consolidadas: `buy = taker_buy_base_asset_volume`, `sell = volume - buy`. No se usa el taker de Vision porque su convención de timestamp cambió varias veces entre 2023 y 2026; la reconstrucción reproduce la API con error mediano ~5e-5.
- Las filas nuevas quedan con `origen_datos = binance_vision`.
- Es idempotente: una segunda corrida no descarga ni reescribe nada.
- Los ZIP se cachean en `outputs/data/<símbolo>/raw/binance_vision/metrics/`.
- Si Vision no publicó un timestamp (p. ej. el hueco del 2024-02-16), el maestro conserva el hueco: no se inventan filas.
- Cuando el backfill cambia el maestro, deja un marcador `.reconstruir_dataset_<tf>` en `consolidado/`. La siguiente corrida del ETL reconstruye el dataset completo de ese timeframe (no solo la cola), propaga los datos históricos y elimina el marcador. Las corridas normales no pagan ese costo.
- No ejecutarlo mientras corre el pipeline programado: ambos reescriben los maestros y el backfill podría pisar la cola recién capturada.

### Snapshots de BTC

En `outputs/btcusdt/` se generan snapshots de BTC (`Bitcoin_`).

| Archivo | Timeframe | Filas | Cobertura |
|---|---|---:|---|
| `Bitcoin_DDMM_HHMM_5.csv` | 5m | 768 | 64 h |
| `Bitcoin_DDMM_HHMM_15.csv` | 15m | 1152 | 12 días |
| `Bitcoin_DDMM_HHMM_720.csv` | 12h | 56 | 28 días |

- ZEC conserva su dataset completo en `outputs/data/zecusdt/`, pero ya no genera snapshots.
- `DDMM_HHMM` es la fecha y hora local de México del momento de exportación.
- `fecha_local` usa `America/Mexico_City` en 5m/15m y UTC en 12h.
- La fecha se escribe sin offset para que los visores no reconviertan la hora. El dataset completo sí conserva el offset.
- Son 18 columnas: proyección directa del dataset, sin muestreo.
- Se excluye la vela en formación y las filas finales sin taker.
- Se lee solo la cola del dataset.
- La limpieza inicial elimina los snapshots previos de los tres timeframes de BTC.

### Paso opcional de Gemini

Con `--con-ui`, abre Chrome, entra al cuaderno `TradingBitcoin`, selecciona la conversación de análisis y adjunta el snapshot de 5m más reciente. No lee ni transforma datos; su fallo no invalida la ingesta. Detalle: `proceso_arquitectura_binance.md`, sección 9.

## 7. Cobertura

| Dato | Cobertura | Implicación |
|---|---|---|
| Klines | 3 años | Contexto y modelos. |
| Funding | 3 años | Reconstruye el costo de posiciones. |
| Sentimiento | Inicio del dataset + 28 días de API | Historia desde 2023; la cola reciente la sigue capturando la API. |
| Ventana de reconstrucción | 5 días por corrida | La historia anterior se conserva sin recalcular. |
| Snapshot 5m | 768 velas | 64 h recientes. |
| Snapshot 15m | 1152 velas | 12 días recientes. |
| Snapshot 12h | 56 velas | 28 días recientes. |
| Liquidaciones | No disponible | No se puede medir purga por liquidación directa. |
| Order book / trades individuales | No disponible | No se puede reconstruir intención por orden. |

## 8. Límites

- La API de sentimiento solo conserva 28 días; la historia anterior se rellena una vez desde Binance Vision y la cola reciente la sigue capturando la API.
- El sentimiento arranca en el inicio de cada dataset (12h desde 2023-05-20; 15m desde 2023-10-17/11-12; 5m desde 2023-11-01/11-12). Antes de esa fecha no hay velas que alinear.
- Vision publica en granularidad 5m y tiene huecos propios que se conservan tal cual: 2024-02-16 (desde 13:35 UTC hasta el 17), 2024-10-28 y 2025-08-29 (velas sin volumen); SOL además tiene 7 huecos en 5m y 2 en 12h. No se inventan filas para taparlos.
- El taker histórico es una reconstrucción desde las velas (`buy = taker_buy_base_asset_volume`, `sell = volume - buy`). Coincide con la API al redondeo (~5e-5) y queda `NaN` cuando la vela no tuvo operaciones (volumen 0); el OI de esas filas sí existe.
- Hay 1 fila con OI `NaN` en el empalme entre backfill y API (primer dato de la API) y 1 al final (vela en formación con taker `NaN`). Son preexistentes y quedan fuera de la ventana útil de 28 días.
- Las velas recientes que quedaron parcializadas por el antiguo comportamiento append-only ya se repararon con klines sellados de Vision (12h desde 2026-10-31 y 5m desde 2026-11-09/11). Con el upsert actual de `combinar_klines` el ETL refresca cada vela y el problema no se repite.
- El funding se hereda; no se suman todos los pagos dentro de una vela de 12 h.
- Los ratios son snapshots puntuales del top 20 % por margen; no identifican traders individuales.
- La última vela del dataset puede estar en formación; el snapshot la excluye.
- El snapshot es una ventana reciente: no sirve para backtesting de largo plazo.
- La limpieza elimina los snapshots previos; no hay histórico de snapshots.
- Si la exportación falla tras la limpieza, la carpeta puede quedar vacía o incompleta.
- El funding indica costo, no dirección futura del precio.
- El proyecto no ejecuta órdenes.

## 9. Casos de uso

- Detectar acumulación de apalancamiento y riesgo de purga.
- Comparar posicionamiento retail contra ballenas.
- Identificar fases de acumulación, markup, distribución y markdown.
- Validar rupturas con flujo taker.
- Medir estrés de funding en posiciones largas o cortas.
- Analizar el contexto reciente de BTC con un archivo acotado.
- Construir variables de entrada para modelos predictivos con la historia completa.

## 10. Glosario

| Término | Definición |
|---|---|
| Kline | Vela de precio con apertura, máximo, mínimo, cierre y volumen. |
| Funding | Pago periódico entre largos y cortos para acercar el perpetuo al spot. |
| Open Interest | Capital abierto en posiciones de futuros. |
| Long/Short Ratio | Relación entre posicionamiento largo y corto; es un odds, no un porcentaje. |
| Top Trader | Cuenta o posición del top 20 % por margen según Binance. |
| Taker | Orden que consume liquidez del libro. |
| Mark Price | Precio de referencia para funding y liquidaciones. |
| Snapshot | Archivo con las últimas N velas nativas de un timeframe. |
| Microestructura | Estudio de liquidez, flujo y posicionamiento en el corto plazo. |

## 11. Referencias

- `documentacion/proceso_arquitectura_binance.md`
- `documentacion/diccionario_datos.md`
- `motor_cuantitativo_de_microestructura.md`
- `ciclos_de_microestructura_y_fases_del_mercado.md`
