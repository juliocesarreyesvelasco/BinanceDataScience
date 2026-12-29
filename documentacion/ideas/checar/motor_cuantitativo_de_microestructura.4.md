# Motor cuantitativo de microestructura

> Marco de lectura para los snapshots de 5m y 15m. No ejecuta órdenes ni sustituye validación estadística. Variables: `../proceso_arquitectura_binance.md`.

## 1. Variables

| Métrica | Columna | Símbolo | Interpretación |
|---|---|---|---|
| Retail | `global_ls_ratio` | $R_m$ | Posicionamiento de la masa minorista. |
| Cuentas top | `top_accounts_ratio` | $R_{vip}$ | Top 20 % por margen, medido por cuentas. |
| Posiciones top | `top_positions_ratio` | $R_w$ | Top 20 % por margen, medido por nocional. |
| Concentración | `concentracion` | $C$ | Amplitud de cuentas menos tamaño de posiciones. |
| Open Interest | `oi_value_usd` | $OI$ | Capital abierto; combustible direccional. |
| Funding | `fundingRate` | $F_r$ | Costo de mantener la posición. |
| Compra taker | `taker_buy_quote_asset_volume` | $V_{buy}$ | Agresión compradora a mercado. |
| Venta taker | derivada de `quote_asset_volume` y `taker_buy_quote_asset_volume` | $V_{sell}$ | Agresión vendedora. |
| Flujo neto | derivado de $V_{buy}$ y $V_{sell}$ | $\Delta V_{net}$ | $V_{buy} - V_{sell}$. |

> El snapshot solo incluye `quote_asset_volume` y `taker_buy_quote_asset_volume`; $V_{sell}$ y $\Delta V_{net}$ se calculan al leer. Los log-odds y `delta_vol_*` están en el dataset completo, no en el snapshot.

## 2. Escalas

- Los ratios son odds, no porcentajes: `3.00` = 75 % long / 25 % short.
- Para modelos conviene `log(R)` (`global_ls_log`, `top_accounts_log`, `top_positions_log`), simétrico alrededor de 0.
- `fundingRate` es decimal: `0.0001` = `0.01 %`.
- Los umbrales de $R_m$, $R_{vip}$ y $R_w$ se expresan como odds; los de $F_r$, en porcentaje. En el CSV, el funding se usa en su equivalente decimal.
- `C` se calcula con cuentas: `log(long_cuentas / short_cuentas) - log(long_nocional / short_nocional)`.

## 3. Umbrales de referencia

Calibración manual; requieren validación con datos históricos.

| Métrica | Sano | Tensión | Tóxico |
|---|---|---|---|
| $R_m$ | $< 1.80$ | $2.50 - 2.90$ | $> 3.00$ |
| $R_{vip}$ | $< 2.20$ | $2.90 - 3.20$ | $> 3.30$ |
| $R_w$ | $> 2.20$ (comprando) | $1.90 - 2.10$ (inerte) | $< 1.85$ (distribuyendo) |
| $F_r$ | $< 0.003\%$ | $0.006\% - 0.009\%$ | $\geq 0.0100\%$ |

## 4. Fórmulas

Ventana de referencia: 3 a 5 velas en 5m/15m.

### Cambio relativo

$$ \Delta X = \left( \frac{X_t - X_{t-n}}{X_{t-n}} \right) \times 100 $$

Un $\Delta OI > +2\%$ junto con $\Delta R_m > +2\%$ en menos de 15 minutos indica acumulación de apalancamiento y riesgo de trampa de liquidez.

### Volumen vendedor y flujo neto

$$ V_{sell} = V_{total} - V_{buy} $$

$$ \Delta V_{net} = V_{buy} - V_{sell} $$

donde $V_{total}$ es `quote_asset_volume`.

### Divergencia precio-ballenas

$$ \rho(P, R_w) = \frac{\text{cov}(P, R_w)}{\sigma_P \sigma_{R_w}} $$

- $\rho \approx 1$: las ballenas acompañan el precio.
- $\rho < -0.5$: divergencia; pueden vender mientras el precio sube o comprar mientras cae.

## 5. Setups

### A. Long squeeze (sesgo corto)

1. Precio en resistencia o consolidando en máximos.
2. $R_m$ creciente y $R_{vip} \geq 3.20$.
3. $R_w$ decreciente o $< 2.00$: ballenas distribuyendo o inertes.
4. $OI$ en expansión y $F_r$ cerca de $0.0100\%$.
5. Gatillo: $V_{sell} > V_{buy}$ en 5m.

### B. Markup o rebote (sesgo largo)

1. Caída violenta hacia un soporte.
2. $R_m$ decreciente: cierre de posiciones minoristas con pérdidas.
3. $R_w$ con salto al alza y $\geq 2.20$: ballenas absorbiendo.
4. $OI$ en caída brusca: purga de apalancamiento.
5. Gatillo: $V_{buy} \gg V_{sell}$ en la mecha de 5m.

## 6. Protocolo de uso

1. Usar los snapshots de 15m y 5m.
2. Pedir la aplicación de la matriz sobre los últimos 10 registros.
3. Cruzar $\Delta$, umbrales y flujo neto; emitir un veredicto direccional con los datos usados.

El resultado es una hipótesis operativa, no una señal ejecutable.
