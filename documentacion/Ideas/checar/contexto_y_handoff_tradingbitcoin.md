# Contexto Maestro y Handoff — Proyecto `TradingBitcoin`

**Último corte con datos verificados:** 5 de diciembre de 2026, 13:30 (hora local CDMX, `-06:00`).  
**Siguiente corte pendiente de ingerir por la nueva IA:** `Bitcoin_0712_1500_15.csv` (TF 15m) y `Bitcoin_0712_1500_720.csv` (TF 12h / 720m), correspondientes al **7 de diciembre de 2026, 15:00**.

---

## 1. Reglas Operativas Estrictas para la Próxima IA

1. **Cero alucinaciones / Cero verborrea si falla la lectura:** Si no puedes leer o procesar un archivo CSV adjunto, **dilo directa y brevemente en 1–2 líneas**. Nunca inventes precios, deltas, volúmenes ni escenarios genéricos para rellenar.
2. **Enfoque neutral y adaptativo a la tendencia:** No mantengas un sesgo comprador o de "cazar suelos" por defecto. Si la estructura imprime máximos y mínimos decrecientes con descarga institucional, prioriza el análisis bajista (puntos óptimos de *short* en *Lower Highs* y zonas de *S/R Flip*).
3. **Ajuste obligatorio de Open Interest (OI):** Los archivos exportan `oi_value_usd` (valor nocional en dólares). En caídas fuertes de precio, `oi_value_usd` puede bajar solo por efecto precio. **Calcula siempre el OI implícito en BTC** (`oi_value_usd / close`) para distinguir si realmente se están cerrando contratos (liquidación) o abriendo contratos nuevos (cortos agresivos).
4. **Cálculo de Delta y Volumen Vendedor:** `quote_asset_volume` es el volumen total en USD y `taker_buy_quote_asset_volume` son las compras agresivas a mercado.
   * `taker_sell_quote = quote_asset_volume - taker_buy_quote_asset_volume`
   * `delta_usd = taker_buy_quote_asset_volume - taker_sell_quote`
   * `taker_buy_pct = (taker_buy_quote_asset_volume / quote_asset_volume) * 100`
   * `ticket_promedio_usd = quote_asset_volume / number_of_trades` (clave para detectar entrada institucional vs. ruido minorista).
   * Si `taker_buy_sell_ratio` trae valores `NaN`, recálculalo como `taker_buy_quote_asset_volume / taker_sell_quote`.
5. **Validación de temporalidad:** Verifica siempre el intervalo real entre filas (`fecha_local`) antes de analizar, ya que ocasionalmente el nombre del archivo o el mensaje puede indicar 5m cuando el muestreo real es 15m (o contener muestreo híbrido 1h/5m en archivos antiguos).

---

## 2. Diccionario Operativo de Datos y Lectura de Actores

| Columna | Significado Operativo | Cómo Interpretarla en Microestructura |
| :--- | :--- | :--- |
| `fecha_local` | Timestamp en hora CDMX (`-06:00`). | Verificar continuidad temporal antes de calcular deltas o indicadores. |
| `open`, `high`, `low`, `close` | Estructura OHLC en USDT. | Identificar mechas de absorción, *S/R Flips*, *Higher Lows* y *Lower Highs*. |
| `volume`, `quote_asset_volume` | Volumen en BTC y en USD. | Picos de volumen en mínimos con mecha inferior indican capitulación/absorción. |
| `number_of_trades` | Total de ejecuciones en la vela. | `quote_asset_volume / number_of_trades` revela el tamaño promedio por orden (ballenas vs. retail). |
| `taker_buy_quote_asset_volume` | Compras agresivas a mercado (USD). | Base para calcular Delta neto y CVD (Cumulative Volume Delta). |
| `oi_value_usd` | Open Interest nocional en USD. | Dividir entre `close` para obtener el OI real en BTC. |
| `top_positions_ratio` | **Capital de Ballenas** (ratio L/S ponderado por tamaño de posición). | **Indicador líder más valioso.** Si sube mientras el precio cae/consolida, hay acumulación institucional; si cae en rebotes, es distribución. |
| `global_ls_ratio` | **Público Minorista (Retail)** (ratio L/S por número de cuentas). | **Indicador contrarian.** Valores $> 3.0 - 4.5$ en caídas indican retail promediando a la baja (combustible para *Long Squeeze*). |
| `top_accounts_ratio` | Ratio L/S de cuentas top (sin ponderar por tamaño). | Complementa al `global_ls_ratio`; suele moverse más cerca del sentimiento que del capital neto. |
| `concentracion` | Nivel de concentración de posiciones en grandes operadores. | Valores altos ($0.60 - 1.00$) señalan dominio concentrado de manos fuertes; caídas bruscas señalan normalización o redistribución. |
| `fundingRate` | Tasa de fondeo vigente. | Negativo o cercano a `0.0000%` tras caídas indica entrada de cortos tardíos (riesgo de *Short Squeeze*). |

### Patrones Mecánicos Recurrentes en este Mercado
* **Absorción pasiva:** Vela con volumen extremo, Delta fuertemente vendedor (`taker_buy_pct < 35%`), pero mecha inferior larga y rebote inmediato. Significa que los *stops* de largos a mercado chocaron contra un muro de órdenes límite de compra institucionales.
* **Rebote por *Short Covering* (no orgánico):** El precio sube con Delta positivo, pero el OI cae (`ΔOI < 0`) y `top_positions_ratio` no sube. Suele agotarse en la primera resistencia (*Breaker* / EMA 20 / VWAP).
* **Recarga de combustible bajista:** En tendencia bajista, los rebotes a la EMA 20 / VWAP donde el OI vuelve a subir (`ΔOI > 0`) y `global_ls_ratio` repunta suelen marcar *Lower Highs* antes de una nueva ola de liquidaciones.

---

## 3. Cronología Estructural del Mercado (10 de Noviembre – 5 de Diciembre 2026)

### Fase A: Techo Local y Gran *Long Squeeze* Escalonado (10 – 19 Nov)
* **10 – 12 Nov (Distribución en techo):** BTC cotizó en **$73,000 – $74,600** con OI superior a **$7.41B**. Las ballenas (`top_positions_ratio`) marcaron techo en **2.34** (11 Nov) y comenzaron a descargar antes de que cayera el precio.
* **12 – 14 Nov (Cascada y capitulación inicial):** El precio cayó desde **$73,655** hasta **$62,194** (14 Nov, 19:50), evaporando más de **$1,000M** de OI. Durante todo el descenso, el retail promedió a la baja (`global_ls_ratio` entre **3.00 y 3.47**), mientras las ballenas bajaron su ratio a **1.73 – 1.80**.
* **14 – 15 Nov (Recuperación en V):** Tras absorción en **$62,194** (Delta positivo **+$6.9M** en la vela de clímax), el retail abrió cortos en el fondo (`OI` subió a **$6.38B**), detonando un *Short Squeeze* el 15 Nov (02:40 – 03:00) hasta **$65,888** (-$180M de OI).
* **16 – 19 Nov (Sangría lenta):** Sin interés institucional (`top_positions_ratio` en **1.75 – 1.79**), el precio descendió en canal bajista hasta **$61,421 – $62,190**, con el OI secándose en **$5.98B – $6.01B**.

### Fase B: *Flash Crash* de Noviembre y *Bull Trap* (20 – 25 Nov)
* **20 – 21 Nov (Capitulación en $55.7k):** Desplome desde **$62,250** hasta **$55,712.7** (21 Nov, 00:00) con volumen diario récord de **418,475 BTC**. El OI tocó piso en **$5.309B**, el *Funding Rate* pasó a negativo (**-0.0061%**) y el `global_ls_ratio` colapsó a **1.9560**.
* **21 – 23 Nov (*Bull Trap* en $64.2k):** Con el libro limpio, un rebote de baja fricción llevó el precio hasta **$64,238.6** (23 Nov). Sin embargo, las ballenas aprovecharon para vender (`top_positions_ratio` en mínimo de **1.5246**), provocando un rechazo violento hacia **$59,000** el 24 Nov.
* **25 Nov (Validación de *Higher Low* y giro institucional):** Barrido hasta **$57,256.5** (25 Nov, 08:45) con fuerte absorción (**+$84.6M** de Delta). Por primera vez desde mediados de mes, las ballenas acumularon largos llevando el `top_positions_ratio` de **1.52** a **2.00**.

### Fase C: Rango Lateral de Fin de Mes y Récord Institucional (26 Nov – 2 Dic)
* **26 Nov – 2 Dic (Rango $57,831 – $62,207):** BTC consolidó durante una semana. Tras un *stop-hunt* de cierre de mes el 30 Nov hasta **$57,831.0** (con retail en **3.7348**), el precio rebotó a **$61,479.0** (1 Dic) y luego retrocedió a defender **$58,758.0** (2 Dic, 17:15).
* **Posicionamiento previo a la ruptura (2 Dic, 18:30):** Las ballenas alcanzaron su máximo histórico del periodo en `top_positions_ratio` (**2.3379**, cerrando en **2.3238**) defendiendo los **$59,000**, con OI en **$6.246B** (~105,466 BTC) y `global_ls_ratio` en **3.3215**.

### Fase D: Ruptura Bajista del Rango y Doble Capitulación (2 Dic Noche – 5 Dic)
* **2 Dic 23:15 – 3 Dic 06:45 (Quiebre de $58.6k y $55.7k):** La oferta institucional desbordó el soporte de $58,600, rompiendo todos los mínimos de noviembre hasta **$50,818.9** (3 Dic, 06:45) con un volumen diario de **950,573 BTC**. Las ballenas cedieron su defensa (`top_positions_ratio` cayó de **2.32** a **1.91**), mientras el OI real en BTC explotó a **~120,000 – 124,126 BTC** por apertura masiva de cortos nuevos (*Funding* cayó a **+0.0002%**).
* **4 Dic 02:30 – 17:05 (Ruptura de $50,000 y Clímax en $41.7k):** Tras un rebote fallido a **$54,561.6** y un doble toque en **$50,078.3** (4 Dic, 02:30), la barrera psicológica de los **$50,000** cedió al mediodía del 4 Dic. Entre las 16:45 y 17:05 se ejecutó una cascada vertical (vela clímax de **39,585 BTC**, Delta **-$491.7M**) hasta **$41,689.5**. Esto destruyó **-$1,294M** de OI ($6.37B $\rightarrow$ $5.08B) y forzó la rendición del retail (`global_ls_ratio` bajó de **4.68** a **3.07**).
* **5 Dic 07:00 – 13:30 (Segundo barrido en $40.8k y Rango Post-Capitulación):**
  * **Suelo secundario:** A las 07:00 del 5 Dic, el precio barrió el mínimo previo hasta **$40,797.1**, llevando el OI a su piso absoluto del ciclo (**$4.883B**) y el *Funding Rate* a terreno negativo (**-0.0022%**).
  * **Techo de rebote:** Un *Short Covering* llevó el precio exactamente a **$44,999.3** (11:45), donde fue rechazado al chocar con la barrera de los $45,000.
  * **Foto exacta del último corte (5 Dic, 13:30):**
    * **Precio Close:** **$42,902.9**
    * **Open Interest:** **$5.093B** (~118,712 BTC implícitos)
    * **Top Positions Ratio (Ballenas):** **2.0742** (estabilizado en banda 2.01 – 2.25)
    * **Global L/S Ratio (Retail):** **2.8956** (mínimo en **2.8820**; primera vez debajo de 3.00 desde el 27 Nov)
    * **Concentración:** **0.5153** (normalizada desde 0.96 el 3 Dic)
    * **Funding Rate:** **+0.0066%**

---

## 4. Niveles Clave de Referencia para el Análisis del 7 de Diciembre

Al ingerir `Bitcoin_0712_1500_15.csv` (15m) y `Bitcoin_0712_1500_720.csv` (12h), evalúa cómo reaccionó el precio y los actores respecto a esta estructura heredada del 5 de diciembre:

* **Soporte estructural post-capitulación:** **$40,800 – $41,700** (bloque de doble barrido del 4 y 5 de diciembre). Perder este nivel invalida la base de acumulación y abre nueva búsqueda de liquidez debajo de $40,000.
* **Resistencia inmediata / Techo del rango:** **$45,000 – $45,400** (doble rechazo del 5 de diciembre en $45,399.9 y $44,999.3).
* **Zonas de oferta superior (*S/R Flips*):** **$47,500 – $48,600** (bloque de ruptura previo al clímax del 4 Dic) y **$50,000 – $50,800** (umbral psicológico roto).
* **Preguntas clave a responder con los archivos del 7 Dic:**
  1. ¿Se sostuvo el rango **$40,800 – $45,000** o hubo resolución direccional?
  2. ¿Qué muestra la estructura macro de 12h (`720m`) sobre el volumen de capitulación y el sesgo de tendencia mayor?
  3. ¿Las ballenas (`top_positions_ratio`) mantuvieron su exposición sobre **2.05 – 2.10** o volvieron a distribuir?
  4. ¿El retail (`global_ls_ratio`) se mantuvo limpio debajo de **3.00** o volvió a sobreapalancarse en largo/corto?