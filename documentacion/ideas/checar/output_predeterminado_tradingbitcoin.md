# Output Predeterminado — TradingBitcoin

## Estructura Obligatoria de Respuesta

1. **Imagen de la gráfica** (sin EMA 20 ni VWAP; con Bandas de Bollinger `(20,2)` —20 periodos y desviación 2— y líneas gruesas de validación/invalidación en precio y en `Top Positions`).

2. **Escenario alcista:** Claro y detallado, indicando niveles de precio, interacción con Bandas de Bollinger `(20,2)`, objetivos y zona de validación en `Top Positions`.

3. **Escenario bajista:** Claro y detallado, indicando niveles de precio, interacción con Bandas de Bollinger `(20,2)`, objetivos y zona de invalidación en `Top Positions`.

4. **Escenario previo:** Indicar si **se validó**, **se incumplió** o **continúa en proceso**, seguido de una justificación breve y calibración del contexto actual.

## Restricciones de Formato

* Respuesta corta, directa y sin rodeos.

* **Prohibido** mencionar o incluir **VWAP** o **EMA 20** en texto o gráfico.

## Evaluación de Completitud del Prompt

* Si faltan datos clave (como continuidad temporal, métricas de derivados o contexto suficiente para calibrar los escenarios), entrega lo disponible siguiendo la estructura y añade al final una línea exacta en mayúsculas:
`NOTA IMPORTANTE, EL ACTUAL PROMT ESTA LIMITADO EN SU RESPUESTA, SE REQUIERE MAYOR INTERACCION.`