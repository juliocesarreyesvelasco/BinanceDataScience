# Diccionario de datos — snapshots de BTC

> Este documento describe los snapshots que genera `data_ingestion/export_outputs_05.py` en `outputs/btcusdt/`. La visión de negocio y la arquitectura están en `ingesta_datos.md` y `proceso_arquitectura_binance.md`.

## 1. Archivos y alcance

| Archivo | Timeframe | Filas | Cobertura | Columnas | Origen |
|---|---|---:|---|---:|---|
| `Bitcoin_DDMM_HHMM_5.csv` | `5m` | 288 | 24 h | 45 | `outputs/data/btcusdt/consolidado/dataset_analisis_5m.csv` + proyección BB desde `dataset_analisis_12h.csv` |
| `Bitcoin_DDMM_HHMM_720.csv` | `12h` | 56 | 28 días | 27 | `outputs/data/btcusdt/consolidado/dataset_analisis_12h.csv` |
| `Bitcoin_DDMM_HHMM_15.csv` (opcional) | `15m` | 1152 | 12 días | 27 | `dataset_analisis_15m.csv`; solo si se invoca manualmente `export_outputs_05.py --timeframes 15m` |

- `DDMM_HHMM` en el nombre del archivo es la fecha/hora local de México **del momento de exportación** (hora de la corrida), no la apertura de la última vela.
- La columna `fecha_local` dentro del CSV es la hora de apertura de cada vela en `America/Mexico_City`, sin offset y con formato `YYMMDD_HHMM` (sin segundos), por ejemplo `261228_2000`. Aplica igual a los snapshots `5m` y `12h`.
- Serie temporal nativa por timeframe: en `5m` cada fila representa una vela de 5 minutos; en `12h` una vela de 12 horas (aperturas binance en UTC 00:00/12:00 → 18:00/06:00 en CDMX). El snapshot no remuestrea las velas base de precios; calcula BB de 30m en el snapshot 5m usando cierres de 5m y métricas de apoyo alineadas a bins UTC de 30m y 12h.
- Se conservan las últimas N filas **sin muestreo**, incluyendo la vela en formación y filas finales con datos pendientes (`NaN`). La última fila se proyecta hacia adelante.
- Antes de recortar a las N filas exportadas se leen filas previas de calentamiento: `5m = 144`, `15m = 24`, `12h = 24` filas (es decir, 432 filas para `5m`, 1176 para `15m` y 80 para `12h`), de modo que los indicadores móviles tengan historia suficiente. El snapshot `5m` además lee las últimas 56 filas del dataset `12h` para la proyección BB `12h`.
- La limpieza de snapshots anteriores del mismo prefijo/timeframe ocurre **después** de escribir y verificar el archivo nuevo; un fallo de escritura conserva el archivo previo. Solo queda la última versión por timeframe.

### Convenciones de nombres y tipos

- Sufijo `_usd`: importe o precio en dólares estadounidenses/quote USDT del contrato USDⓈ-M.
- Sufijo `_btc`: cantidad en BTC (unidades base del par `BTCUSDT`).
- Sufijo `_pct`: porcentaje en puntos porcentuales (por ejemplo `1.25` significa 1.25 %).
- Sin sufijo de unidad: conteos (`num_trades`), ratios adimensionales, log-odds o fecha local.
- **Puro**: valor procedente de una fuente (Binance REST/Vision) que solo se renombra o se convierte de unidad.
- **Calculado**: valor derivado mediante una operación sobre uno o más campos.
- **Redondeo**: se aplica al final de la exportación, después de calcular todas las fórmulas; los datasets consolidados conservan mayor precisión. Los enteros se escriben sin decimales (`Int64`); si hay `NaN`, la celda del entero queda vacía. Los decimales se redondean a N decimales sin rellenar ceros a la derecha (por ejemplo `0.5`, no `0.500`). El valor `-0.0` se normaliza a `0.0` en columnas decimales.

## 2. Columnas base comunes (19 columnas)

Estas 19 columnas aparecen en los snapshots `5m`, `12h` y en el opcional `15m`.

| Campo | Tipo | Unidad | Fuente / origen | Fórmula o mapeo | Redondeo | Notas importantes |
|---|---|---|---:|---|---:|---|
| `fecha_local` | Calculado (temporal) | Fecha/hora local | `open_time_ms` de Klines (`/fapi/v1/klines`, campo `k[0]`) | `open_time_ms` UTC → `America/Mexico_City` → `strftime("%y%m%d_%H%M")` | — | Sin segundos ni offset; ambos snapshots en CDMX. El `12h` ya no se exporta en UTC. |
| `open_usd` | Puro | USD | `open` de Klines (`k[1]`), dataset `open` | Renombre a `open_usd` | 0 | Vela en formación puede tener valor parcial. |
| `high_usd` | Puro | USD | `high` de Klines (`k[2]`), dataset `high` | Renombre a `high_usd` | 0 | — |
| `low_usd` | Puro | USD | `low` de Klines (`k[3]`), dataset `low` | Renombre a `low_usd` | 0 | — |
| `close_usd` | Puro | USD | `close` de Klines (`k[4]`), dataset `close` | Renombre a `close_usd` | 0 | Base para BB y retorno. |
| `volume_btc` | Puro | BTC | `volume` de Klines (`k[5]`), dataset `volume` | Renombre a `volume_btc` | 2 | Volumen base de la vela. |
| `volume_usd` | Puro | USD | `quote_asset_volume` de Klines (`k[7]`), dataset `quote_asset_volume` | Renombre a `volume_usd` | 0 | Volumen quote (USDT) de la vela; denominador del ratio taker y base del delta. |
| `num_trades` | Puro | Conteo | `number_of_trades` de Klines (`k[8]`), dataset `number_of_trades` | Renombre a `num_trades` | 0 | Número de operaciones de la vela. |
| `taker_buy_usd` | Puro | USD | `taker_buy_quote_asset_volume` de Klines (`k[10]`), dataset `taker_buy_quote_asset_volume` | Renombre a `taker_buy_usd` | 0 | Volumen quote de compras agresivas (taker buy). |
| `taker_buy_sell_ratio_{tf}_usd` | Calculado | Ratio (adimensional) | Klines: `taker_buy_usd`, `volume_usd` | `taker_buy_usd / (volume_usd - taker_buy_usd)` de la vela del snapshot (`5m`, `12h` o `15m`) | 3 | El denominador es el volumen vendedor (`volume_usd - taker_buy_usd`). `NaN` si el vendedor es 0 o faltan datos. No es el campo `taker_buy_sell_ratio` del dataset (ese es en unidades base). |
| `retorno_open_close_pct` | Calculado | % | Klines: `open_usd`, `close_usd` | `(close_usd / open_usd - 1) * 100` | 2 | `NaN` si `open_usd` es 0 o faltante. |
| `rango_high_low_pct` | Calculado | % | Klines: `high_usd`, `low_usd` | `(high_usd / low_usd - 1) * 100` | 2 | `NaN` si `low_usd` es 0 o faltante. |
| `oi_value_usd` | Puro | USD | API `/futures/data/openInterestHist` campo `sumOpenInterestValue`, o Vision `sum_open_interest_value`; dataset `oi_value_usd` | Renombre `oi_value_usd` | 0 | Valor nocional del interés abierto; no se rellena hacia adelante: si falta la observación queda `NaN`. |
| `oi_sum_open_interest_btc` | Puro | BTC | API `/futures/data/openInterestHist` campo `sumOpenInterest`, o Vision `sum_open_interest`; dataset `oi_sum_open_interest` | Renombre `oi_sum_open_interest` → `oi_sum_open_interest_btc` | 2 | **Campo nuevo del snapshot**; suma de interés abierto en unidades base BTC. El dataset conserva también `oi_cmc_circulating_supply`, que no se exporta. |
| `long_short_ratio_global` | Puro | Ratio | API `/futures/data/globalLongShortAccountRatio` campo `longShortRatio`, o Vision `count_long_short_ratio`; dataset `global_ls_ratio` | Renombre a `long_short_ratio_global` | 3 | Ratio de cuentas largas/cortas globales; no es porcentaje. |
| `long_short_ratio_top_accounts` | Puro | Ratio | API `/futures/data/topLongShortAccountRatio` campo `longShortRatio`, o Vision `count_toptrader_long_short_ratio`; dataset `top_accounts_ratio` | Renombre a `long_short_ratio_top_accounts` | 3 | Cuentas del top 20 % por margen; no identifica traders individuales. |
| `long_short_ratio_top_positions` | Puro | Ratio | API `/futures/data/topLongShortPositionRatio` campo `longShortRatio`, o Vision `sum_toptrader_long_short_ratio`; dataset `top_positions_ratio` | Renombre a `long_short_ratio_top_positions` | 3 | Posiciones nocionales del top 20 % por margen; no identifica traders individuales. |
| `concentracion_top_traders` | Calculado | Log-odds (adimensional) | Dataset `concentracion`, derivado en `data_consolidator_03.py` a partir de ratios/conteos top | `log_odds(top_accounts) - log_odds(top_positions)`, con `log_odds = ln(long/short)` si hay columnas de conteo; respaldo `ln(ratio)`; en símbolos: `top_accounts_log - top_positions_log` | 3 | Positivo cuando las cuentas top tienen sesgo largo mayor que las posiciones top (muchas cuentas largas con tickets chicos frente a capital pesado menos largo: lectura de distribución/congestión). Negativo cuando el capital pesado (`top_positions`) está más largo que el conteo de cuentas (respaldo/acumulación institucional). `NaN` si falta alguno de los dos log-odds. |
| `funding_rate_pct` | Puro con conversión de unidad | % | API `/fapi/v1/fundingRate` campo `fundingRate`; dataset `fundingRate` | `fundingRate * 100` | 4 | Se asigna con `merge_asof` retrospectivo por `open_time_ms` (última tasa con `fundingTime <= open_time_ms`). No se suman pagos dentro de una vela; en `12h` se hereda la última tasa vigente al abrir. Un único campo de funding (se eliminó el duplicado por timeframe). |

### Origen y precedencia temporal de las columnas de sentimiento

- **Klines** (`open_usd`…`taker_buy_usd`): se descargan de `/fapi/v1/klines` para los 3 años de historia (con el inicio fijo de `12h` indicado en la arquitectura) y se refresca la cola en cada corrida.
- **Open Interest y ratios long/short** (`oi_value_usd`, `oi_sum_open_interest_btc`, `long_short_ratio_*`): la API REST cubre aproximadamente los últimos 28-30 días; el histórico anterior se rellena con `metrics_vision_07.py` desde ZIP diarios de métricas de Binance Vision. El ETL hace `merge` exacto por `open_time_ms` (no `merge_asof`) con el sentimiento disponible; si no hay fila de sentimiento para una vela, esas columnas quedan `NaN` y no se inventan datos.
- **Funding** (`funding_rate_pct`): se descarga de `/fapi/v1/fundingRate` y se alinea con `merge_asof` retrospectivo; normalmente hay un pago cada 8 h, por lo que varias velas comparten la misma tasa. El pago se trunca al segundo al normalizar (`fundingTime`) para evitar desfases por milisegundos.
- El taker de sentimiento (`/futures/data/takerlongshortRatio` y su reconstrucción histórica) se conserva en el dataset consolidado para otras columnas, pero **el snapshot no lo usa**: `taker_buy_usd`, los ratios `taker_buy_sell_ratio_*_usd` y los deltas se calculan en USD desde Klines.
- `oi_sum_open_interest_btc` y `oi_value_usd` son observaciones instantáneas del endpoint/Vision; no se rellenan hacia adelante.

## 3. Bandas de Bollinger (6 métricas por timeframe)

### Constantes y fórmulas generales

Para cada timeframe `tf`, se usa la serie de cierres `close_usd` de ese timeframe:

- Ventana: `BB_WINDOW = 20` (mínimo 20 observaciones para producir valor).
- Desviación estándar poblacional: `std = rolling(20, min_periods=20).std(ddof=0)`.
- Multiplicador: `BB_STD = 2.0`.
- `media_t = rolling_mean_20(close)`; `superior_t = media_t + 2 * std_t`; `inferior_t = media_t - 2 * std_t`.
- `pendiente_media` usa la media de la observación anterior: `(media_t / media_{t-1} - 1) * 100` (si `media_{t-1} = 0` o falta, `NaN`).
- `ancho_banda` usa la media actual en el denominador (si `media_t = 0` o falta, `NaN`).
- `bb_pct_b` usa `precio_ref` (ver nota de proyección): `(precio_ref - inferior) / (superior - inferior) * 100`; si el ancho es 0 o falta, `NaN`.

| Campo (patrón) | Timeframes en que aparece | Tipo | Unidad | Fórmula | Redondeo | Notas |
|---|---|---|---:|---|---:|---|
| `bb_superior_{tf}_usd` | `5m` snapshot: `5m`, `30m`, `12h`; `12h` snapshot: `12h` | Calculado | USD | `media_t + 2 * std_t` | 0 | Banda superior. |
| `bb_media_{tf}_usd` | los mismos | Calculado | USD | `rolling(20).mean()` de `close_usd` | 0 | Media móvil simple de 20 cierres. |
| `bb_inferior_{tf}_usd` | los mismos | Calculado | USD | `media_t - 2 * std_t` | 0 | Banda inferior. |
| `bb_pct_b_{tf}_pct` | los mismos | Calculado | % | `(precio_ref - inferior) / (superior - inferior) * 100` | 2 | En BB nativas `precio_ref` es el cierre de la vela del timeframe; en BB proyectadas de 30m/12h dentro del snapshot 5m se usa el `close_usd` de la fila 5m actual contra las bandas de la última vela superior cerrada. Puede quedar fuera de 0-100 si el precio 5m supera bandas superiores de otro timeframe. |
| `bb_pendiente_media_{tf}_pct` | los mismos | Calculado | % | `(media_t / media_{t-1} - 1) * 100` | 4 | Cambio porcentual de la media entre observaciones consecutivas del timeframe; `NaN` en la primera observación de la ventana (o si la anterior es 0). |
| `bb_ancho_banda_{tf}_pct` | los mismos | Calculado | % | `(superior - inferior) / media_t * 100` | 3 | Ancho relativo de la banda; `NaN` si la media es 0/faltante. |

### Disponibilidad y proyección por snapshot

| Snapshot | Timeframes BB | Cálculo |
|---|---|---|
| `5m` | `5m`, `30m`, `12h` | **5m:** BB nativas sobre `close_usd` de 5m (con 144 filas previas de calentamiento). **30m:** se resamplean los cierres 5m a bins de 30 min (`label="left"`, `closed="left"`, último cierre de cada bin), se calcula BB sobre esos cierres y se desplaza la marca al cierre del bin (`+30 min`). **12h:** se leen las últimas 56 filas de `dataset_analisis_12h.csv`, se calcula BB sobre sus cierres y se desplaza la marca al cierre (`+12 h`). En 30m y 12h, cada fila 5m recibe las bandas de la última vela superior **cerrada** con `merge_asof(direction="backward")`; no se usan velas superiores en formación para proyectar. |
| `12h` | `12h` | BB nativas sobre `close_usd` del snapshot 12h (con 24 filas previas de calentamiento). La última fila puede corresponder a la vela 12h en formación, por lo que su cierre y sus BB pueden variar hasta que cierre la vela. |
| `15m` (opcional, no predeterminado) | `15m` | BB nativas sobre `close_usd` de 15m; no incluye BB 30m/12h. |

Notas sobre las BB del snapshot 5m:

- Las columnas `bb_*_30m_*` y `bb_*_12h_*` del snapshot 5m son proyecciones de bandas de una temporalidad superior sobre el eje de 5 minutos; **no** convierten las velas 5m en 30m/12h.
- `bb_pct_b_30m_pct` y `bb_pct_b_12h_pct` se recalculan en cada fila 5m con el cierre 5m actual y las bandas de la última vela superior cerrada. En cambio, `bb_pendiente_media_*` y `bb_ancho_banda_*` provienen de la serie de velas superiores y se mantienen constantes mientras no cierra una nueva vela superior.
- Si no hay suficientes cierres (menos de 20) o no existe la vela superior cerrada anterior, las columnas correspondientes quedan `NaN`. Si no existe el dataset 12h o está vacío, las columnas BB 12h del snapshot 5m quedan `NaN`.
- Como los snapshots incluyen la vela en formación, las BB nativas de la última fila pueden incluir un cierre parcial; las BB proyectadas 30m/12h del snapshot 5m usan solo velas cerradas y por eso pueden quedar rezagadas respecto al precio 5m actual.

## 4. Métricas de apoyo (deltas taker, ratios y cambios de OI)

Todas las métricas de apoyo se alinean a bloques UTC de 5m, 30m y 12h. En el snapshot `5m`, las métricas de 30m y 12h se obtienen resampleando las filas de 5m por bin alineado (`floor(open_time_ms / intervalo)`) e **incluyen la vela/bin en formación**: cada fila recibe la suma acumulada desde el inicio del bin actual hasta la fila actual. Al cambiar de bin, la suma se reinicia.

| Campo | Snapshot / timeframes | Tipo | Unidad | Fórmula | Redondeo | Notas |
|---|---|---|---|---:|---|---|
| `taker_delta_5m_usd` | `5m` | Calculado | USD | `2 * taker_buy_usd - volume_usd` (equivalente a `compras_taker - ventas_taker` de la vela) | 0 | Delta neto agresor de la vela 5m. |
| `taker_delta_30m_usd` | `5m` | Calculado | USD | `2 * sum(taker_buy_usd del bin 30m actual hasta la fila) - sum(volume_usd del bin 30m actual hasta la fila)` | 0 | Resamplea 5m a bins UTC alineados de 30m; incluye el bin en formación. |
| `taker_delta_12h_usd` | `5m` y `12h` | Calculado | USD | En `5m`: igual que 30m con bins UTC de 12h. En `12h`: `2 * taker_buy_usd - volume_usd` de la vela 12h | 0 | En `5m` incluye el bin 12h en formación; en `12h` es la vela nativa (también puede estar en formación). |
| `taker_buy_sell_ratio_5m_usd` | `5m` | Calculado | Ratio | `taker_buy_usd / (volume_usd - taker_buy_usd)` de la vela 5m | 3 | Ratio de compras/vendas agresivas en USD de la vela individual. |
| `taker_buy_sell_ratio_30m_usd` | `5m` | Calculado | Ratio | `sum(taker_buy_usd del bin 30m actual hasta la fila) / sum(volume_usd - taker_buy_usd del bin 30m actual hasta la fila)` | 3 | Incluye el bin en formación; `NaN` si la venta acumulada es 0. |
| `taker_buy_sell_ratio_12h_usd` | `5m` y `12h` | Calculado | Ratio | En `5m`: igual que 30m con bins UTC de 12h. En `12h`: `taker_buy_usd / (volume_usd - taker_buy_usd)` de la vela 12h | 3 | En `5m` incluye el bin 12h en formación; en `12h` es el ratio de la vela nativa. |
| `oi_btc_change_5m_pct` | `5m` | Calculado | % | `(oi_sum_open_interest_btc_t / oi_sum_open_interest_btc_{t-1} - 1) * 100` | 2 | Variación del OI en contratos BTC (no nocional USD) contra la fila 5m anterior; elimina el efecto precio. `NaN` si el valor previo falta o es 0. |
| `oi_btc_change_30m_pct` | `5m` | Calculado | % | `(oi_sum_open_interest_btc_t / oi_ref - 1) * 100`, donde `oi_ref` es la última observación válida de OI en BTC estrictamente anterior al inicio del bin 30m actual | 2 | Variación acumulada dentro del bin 30m en formación contra el cierre del bin anterior; `NaN` si no hay referencia o es 0. |
| `oi_btc_change_12h_pct` | `5m` y `12h` | Calculado | % | En `5m`: igual que 30m con bins UTC de 12h sobre OI en BTC. En `12h`: `(oi_sum_open_interest_btc_t / oi_sum_open_interest_btc_{t-1} - 1) * 100` entre filas 12h consecutivas | 2 | En `5m` la referencia es la última observación válida anterior al bin 12h actual; en `12h` es la fila 12h previa. |
| `taker_delta_15m_usd` | `15m` opcional | Calculado | USD | `2 * taker_buy_usd - volume_usd` de la vela 15m | 0 | Solo si se exporta manualmente `15m`. |
| `oi_btc_change_15m_pct` | `15m` opcional | Calculado | % | `(oi_sum_open_interest_btc_t / oi_sum_open_interest_btc_{t-1} - 1) * 100` | 2 | Solo si se exporta manualmente `15m`. |

- Los bins de 30m y 12h se alinean en UTC a partir de `open_time_ms` (30m: :00/:30; 12h: 00:00/12:00 UTC). No son ventanas móviles de 12/24 filas.
- Las métricas de 30m y 12h del snapshot `5m` se calculan antes de recortar a las 288 filas exportadas, usando las filas de calentamiento leídas (`144` filas de 5m = 12 h).
- En el snapshot `5m`, `taker_buy_sell_ratio_5m_usd` y los deltas usan Klines en USD; no usan los campos `delta_vol_*` del dataset consolidado.
- Los cambios de OI usan **siempre contratos BTC** (`oi_sum_open_interest_btc`), no `oi_value_usd`, para no contaminar la lectura de posiciones nuevas/cerradas con el efecto precio/mark price. `oi_value_usd` se conserva como observación de valor nocional, pero no se usa para calcular variaciones.
- `oi_btc_change_30m_pct`/`12h_pct` del snapshot `5m` usan la última observación de OI en BTC válida antes del bin actual; no rellenan hacia adelante valores faltantes dentro del bin actual.

## 5. Inventario exacto de columnas y orden

### `Bitcoin_DDMM_HHMM_5.csv` — 45 columnas (en orden)

1. `fecha_local`
2. `open_usd`
3. `high_usd`
4. `low_usd`
5. `close_usd`
6. `volume_btc`
7. `volume_usd`
8. `num_trades`
9. `taker_buy_usd`
10. `taker_buy_sell_ratio_5m_usd`
11. `retorno_open_close_pct`
12. `rango_high_low_pct`
13. `oi_value_usd`
14. `oi_sum_open_interest_btc`
15. `long_short_ratio_global`
16. `long_short_ratio_top_accounts`
17. `long_short_ratio_top_positions`
18. `concentracion_top_traders`
19. `funding_rate_pct`
20. `bb_superior_5m_usd`
21. `bb_media_5m_usd`
22. `bb_inferior_5m_usd`
23. `bb_pct_b_5m_pct`
24. `bb_pendiente_media_5m_pct`
25. `bb_ancho_banda_5m_pct`
26. `bb_superior_30m_usd`
27. `bb_media_30m_usd`
28. `bb_inferior_30m_usd`
29. `bb_pct_b_30m_pct`
30. `bb_pendiente_media_30m_pct`
31. `bb_ancho_banda_30m_pct`
32. `bb_superior_12h_usd`
33. `bb_media_12h_usd`
34. `bb_inferior_12h_usd`
35. `bb_pct_b_12h_pct`
36. `bb_pendiente_media_12h_pct`
37. `bb_ancho_banda_12h_pct`
38. `taker_delta_5m_usd`
39. `taker_delta_30m_usd`
40. `taker_delta_12h_usd`
41. `taker_buy_sell_ratio_30m_usd`
42. `taker_buy_sell_ratio_12h_usd`
43. `oi_btc_change_5m_pct`
44. `oi_btc_change_30m_pct`
45. `oi_btc_change_12h_pct`

### `Bitcoin_DDMM_HHMM_720.csv` — 27 columnas (en orden)

1. `fecha_local`
2. `open_usd`
3. `high_usd`
4. `low_usd`
5. `close_usd`
6. `volume_btc`
7. `volume_usd`
8. `num_trades`
9. `taker_buy_usd`
10. `taker_buy_sell_ratio_12h_usd`
11. `retorno_open_close_pct`
12. `rango_high_low_pct`
13. `oi_value_usd`
14. `oi_sum_open_interest_btc`
15. `long_short_ratio_global`
16. `long_short_ratio_top_accounts`
17. `long_short_ratio_top_positions`
18. `concentracion_top_traders`
19. `funding_rate_pct`
20. `bb_superior_12h_usd`
21. `bb_media_12h_usd`
22. `bb_inferior_12h_usd`
23. `bb_pct_b_12h_pct`
24. `bb_pendiente_media_12h_pct`
25. `bb_ancho_banda_12h_pct`
26. `taker_delta_12h_usd`
27. `oi_btc_change_12h_pct`

### `Bitcoin_DDMM_HHMM_15.csv` opcional — 27 columnas

Mismo esquema base de 19 columnas (con `taker_buy_sell_ratio_15m_usd`) + `bb_superior_15m_usd`, `bb_media_15m_usd`, `bb_inferior_15m_usd`, `bb_pct_b_15m_pct`, `bb_pendiente_media_15m_pct`, `bb_ancho_banda_15m_pct` + `taker_delta_15m_usd` + `oi_btc_change_15m_pct`. No se genera en la corrida estándar (`TIMEFRAMES_POR_DEFECTO = ["5m", "12h"]`).

### Resumen de grupos y conteo

| Grupo | 5m | 12h | 15m opcional |
|---|---:|---:|---:|
| Base (precio, volumen, taker, OI, ratios, funding) | 19 | 19 | 19 |
| BB 5m | 6 | — | — |
| BB 30m | 6 | — | — |
| BB 12h | 6 | 6 | — |
| BB 15m | — | — | 6 |
| Apoyo taker/OI | 8 (`delta 5m/30m/12h`, ratio 30m/12h, OI 5m/30m/12h) | 2 (`delta 12h`, OI 12h) | 2 (`delta 15m`, OI 15m) |
| **Total** | **45** | **27** | **27** |

Nota: el ratio `5m`/`12h`/`15m` de la vela nativa se cuenta en la fila Base; los ratios `30m` y `12h` proyectados sobre el snapshot `5m` se cuentan en Apoyo.

## 6. Resumen de redondeo

| Grupo de campos | Decimales | Representación en CSV |
|---|---:|---|
| `open_usd`, `high_usd`, `low_usd`, `close_usd` | 0 | Entero sin decimales (`Int64`). |
| `volume_usd`, `num_trades`, `taker_buy_usd`, `oi_value_usd` | 0 | Entero sin decimales. |
| `bb_superior_*_usd`, `bb_media_*_usd`, `bb_inferior_*_usd` | 0 | Entero sin decimales. |
| `taker_delta_*_usd` (todos los timeframes y bins) | 0 | Entero sin decimales. |
| `volume_btc`, `oi_sum_open_interest_btc` | 2 | Decimal redondeado a 2 posiciones. |
| `taker_buy_sell_ratio_*_usd` (`5m`, `30m`, `12h`, `15m`) | 3 | Ratio redondeado a 3 posiciones. |
| `long_short_ratio_global`, `long_short_ratio_top_accounts`, `long_short_ratio_top_positions`, `concentracion_top_traders` | 3 | Decimal redondeado a 3 posiciones. |
| `retorno_open_close_pct`, `rango_high_low_pct`, `oi_btc_change_5m_pct`, `oi_btc_change_30m_pct`, `oi_btc_change_12h_pct`, `oi_btc_change_15m_pct`, `bb_pct_b_*_pct` | 2 | Decimal redondeado a 2 posiciones. |
| `bb_ancho_banda_*_pct` | 3 | Decimal redondeado a 3 posiciones. |
| `funding_rate_pct`, `bb_pendiente_media_*_pct` | 4 | Decimal redondeado a 4 posiciones. |
| `fecha_local` | — | Texto `YYMMDD_HHMM`. |

Los campos enteros son `Int64` con soporte de nulos: un `NaN` se serializa como celda vacía en el CSV y al releerlo con pandas suele volver como `float64` con `NaN`. Los campos decimales redondeados no se rellenan con ceros a la derecha; la precisión exacta de análisis está en el dataset consolidado, no en el snapshot redondeado.

## 7. Advertencias y casos `NaN`

- **Vela en formación:** el snapshot no excluye la vela actual. En `5m` la última fila puede ser una vela de 5m en curso; en `12h` la última fila puede ser una vela de 12h en curso. Sus precios, volumen, trades, taker, deltas/ratios de los bins 30m y 12h y cambios de OI pueden ser parciales y las métricas de sentimiento pueden estar pendientes. En el snapshot `5m`, las métricas alineadas de 30m/12h suman el bin actual hasta la fila actual (no esperan a que cierre el bin).
- **Filas pendientes:** tampoco se eliminan filas finales sin sentimiento o sin taker. Pueden aparecer `NaN` en `oi_*`, `long_short_ratio_*`, `concentracion_top_traders`, `funding_rate_pct` (si aún no hay funding aplicable) y en los ratios calculados.
- **Proyección hacia adelante:** la última fila del snapshot 5m usa el cierre 5m actual y proyecta las bandas 30m/12h de la última vela superior cerrada; la última fila del snapshot 12h se calcula con la serie 12h que incluye su vela en formación. No se debe interpretar que las bandas superiores del snapshot 5m contienen información futura: solo repiten la última banda cerrada hasta el siguiente cierre superior.
- **Calentamiento:** las BB requieren 20 observaciones y `bb_pendiente_media` requiere además la observación anterior; `oi_btc_change_5m_pct` requiere la fila previa y `oi_btc_change_30m_pct`/`oi_btc_change_12h_pct` requieren una observación válida de OI en BTC en un bin anterior. Si el dataset tiene menos historia que el calentamiento, las primeras filas (o todas) pueden quedar `NaN`.
- **Denominadores cero:** `taker_buy_sell_ratio_*_usd` es `NaN` si la venta agresiva del periodo es 0 (`taker_buy_sell_ratio_5m_usd` por vela; `30m`/`12h` por suma acumulada del bin); `retorno_*`/`rango_*`/BB pueden ser `NaN` ante denominadores 0 o faltantes.
- **Sentimiento faltante:** los campos de OI y ratios no se rellenan hacia adelante; un hueco de la API/Vision deja `NaN` en esa vela. Vision tiene huecos históricos propios (2024-02-16, 2024-10-28, 2025-08-29) que se conservan.
- **Funding:** `funding_rate_pct` se hereda por `merge_asof` retrospectivo; en una vela 12h no se suman las tasas de los pagos intermedios. El funding puede variar su intervalo en algunos símbolos/periodos, pero el snapshot solo muestra la última tasa vigente.
- **Unidades y comparabilidad:** `oi_sum_open_interest_btc` está en BTC y `oi_value_usd` en USD; no son intercambiables. Los cambios `oi_btc_change_*_pct` usan contratos BTC para evitar el efecto precio del nocional USD. Los ratios long/short no son porcentajes. El ratio taker del snapshot está en USD y no debe mezclarse con `taker_buy_sell_ratio` del dataset consolidado, que se expresa en unidades base.
- **Fechas:** `fecha_local` es naive (sin offset) en `America/Mexico_City`; no tiene segundos. El nombre del archivo `Bitcoin_DDMM_HHMM_*.csv` usa la hora de la corrida, que puede ser distinta de la apertura de la última vela incluida (por ejemplo, el snapshot 12h conserva las últimas 56 velas y su última apertura puede ser anterior a la hora de exportación).
- **Campos no incluidos:** el snapshot no exporta mark price, liquidaciones, order book, trades individuales, `oi_cmc_circulating_supply`, ni las columnas intermedias de sentimiento `taker_buy_vol`, `taker_sell_vol`, conteos long/short o log-odds de cada ratio; esas columnas sí pueden existir en el dataset consolidado de 42 columnas.
- **Limpieza destructiva controlada:** después de escribir correctamente un snapshot nuevo se eliminan los anteriores del mismo prefijo/timeframe; no hay histórico de snapshots. Si se necesita conservar una versión, debe copiarse fuera de `outputs/btcusdt/` antes de la siguiente corrida.
