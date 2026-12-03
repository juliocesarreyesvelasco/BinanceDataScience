# cerebro 2 — ventana 10:30 → 11:30 CDMX

Segunda ventana del 23/11/2026: **10:30 → 11:30 America/Mexico_City**
(16:30 → 17:30 UTC, extremos incluidos). `BTCUSDT`. Los scripts no se copiaron:
se reutilizan los de `cerebro/` con `--salida`.

```bash
./venv/bin/python cerebro/descargar_cerebro.py --salida "cerebro 2" --desde "2026-11-23 10:30" --hasta "2026-11-23 11:30"
./venv/bin/python cerebro/construir_malla.py --salida "cerebro 2"
```

## Contenido

```
cerebro 2/
  raw/manifiesto.json
  raw/{klines,funding,open_interest,global_ls,top_ls_accounts,top_ls_positions,taker_vol}/…
  mallas/malla_{5m,15m}.csv      # no hay malla_12h
  mallas/dataset_analisis_{5m,15m}.csv
  mallas/consolidado/…
  mallas/informe.json
```

| Fuente | 5m | 15m | 12h |
|---|---:|---:|---:|
| klines | 13 | 5 | **0** |
| open_interest / global_ls / top_accounts / top_positions | 13 | 5 | **0** |
| taker_vol | 13 | 5 | **0** |
| funding | 0 en ventana + 3 de contexto | | |

`malla_5m.csv` 13×18 y `malla_15m.csv` 5×18. El único vacío de cada malla es el
`taker_buy_sell_ratio` del último renglón.

> **Borde de ventana:** la API incluye la vela cuya apertura coincide con
> `endTime`. Por eso la última fila es la vela de **11:30**, que se extiende
> hasta 11:35. La ventana estrictamente interior termina en la vela de 11:25.

## Hallazgos

### 1. El congelamiento de velas reaparece: 1 de 13 en 5m, 2 de 5 en 15m

Contra el dataset del ETL, estas velas están truncadas:

| TF | Vela UTC | `close` ETL | `close` real | Volumen guardado |
|---|---|---:|---:|---:|
| 5m | 17:00 | 62 168.0 | 62 029.9 | **49.1 %** |
| 15m | 17:00 | 62 139.9 | 62 014.4 | **11.4 %** |
| 15m | 17:30 | 61 485.9 | 61 394.0 | **66.9 %** |

Son velas que se escribieron mientras se formaban: hubo corridas del ETL cerca
de las 11:00 y de las 11:30. La de 15m de 17:30 guardó solo dos tercios del
volumen porque la corrida la tomó antes de cerrar.

Contraste con la ventana 07:00–09:00 del mismo día (`cerebro/`): allí las 25
velas coincidieron al bit. La diferencia no es el código, es **si una corrida
del ETL cayó dentro de la vela**. Esto confirma que el bug es dependiente del
momento de ejecución, no del timeframe.

### 2. Taker repite el corrimiento del filtro

Petición `[16:30, 17:30]` → respuesta `[16:25 … 17:25]`: sobra `16:25` y falta
`17:30`. Por eso el último renglón queda sin `taker_buy_sell_ratio`. Las otras
cuatro fuentes sí devolvieron `[16:30 … 17:30]`.

### 3. Funding: el pago de las 10:00 CDMX manda en toda la ventana

No hay pagos dentro de la ventana. El vigente es el de **16:00 UTC = 10:00
CDMX** (`0.000042`), que entra en el contexto de 24 h. Toda la columna vale lo
mismo y coincide exacto con el ETL (`max_abs_diff = 0.0`).

### 4. Precio abajo, cuentas top más largas

En la ventana estricta (cierre 10:30 → cierre 11:25):

| Métrica | 10:30 | 11:25 | Cambio |
|---|---:|---:|---|
| `close` | 62 698.0 | 61 715.7 | **−1.57 %** |
| `global_ls_ratio` | 2.4060 | 2.5474 | +0.14 |
| `top_accounts_ratio` (cuentas) | 2.7133 | 2.8865 | +0.17 |
| `top_positions_ratio` (nocional) | 1.7076 | 1.6702 | **−0.04** |
| `concentracion` | 0.4630 | 0.5471 | +0.08 |
| `oi_value_usd` | 5.858 B | 5.755 B | −1.8 % |

Las **cuentas** del top 20 % se hicieron más largas mientras el **nocional** se
hizo menos largo y el OI bajó. Es la divergencia que mide `concentracion`: la
multitud de cuentas y el tamaño del dinero grande no están del mismo lado. Ojo:
los ratios cuentan cuentas, no tamaño; no alcanza para concluir dirección, pero
es el tipo de señal que el snapshot conserva.

El volumen total de la ventana fue 1 406 M USD, con mediana de 80 M por vela;
no hubo una vela anómala como la de las 07:55 del sandbox anterior.

## Reglas

- `raw/` y `mallas/` están ignorados (`cerebro*/raw/`, `cerebro*/mallas/`).
- La ventana es inclusiva en ambos extremos.
- Este sandbox solo guarda datos y este README; los scripts viven en `cerebro/`.
