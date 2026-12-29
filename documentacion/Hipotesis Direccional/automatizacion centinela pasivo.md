Cero código por ahora. Si metes las 11 hipótesis de golpe en un solo script gigante de `if / else`, vas a tener tres problemas inmediatos: varias hipótesis se van a encender al mismo tiempo contradiciéndose entre sí, la fase de mercado va a estar saltando de una a otra cada 5 minutos por ruido (*flickering*), y el orquestador te va a inundar de alertas repetidas cuando nada relevante cambió.

Para que ese orquestador funcione limpio dentro de tu **Centinela Pasivo**, conviene diseñarlo como una **tubería de 4 micro-scripts con memoria de estado**, donde cada uno hace una sola cosa y se ejecuta solo cuando cierra vela.

### 1. Arquitectura de los 4 Scripts bajo el Orquestador

En lugar de evaluar `H1` a `H11` en plano, se dividen por jerarquía temporal y función:

* **Script 1 — `preparador_derivadas` (Normalización):** Lee la última fila cerrada del snapshot `5m` (descartando la vela en formación si está incompleta) y calcula al vuelo lo que falta para evaluar la matriz: `close_loc_5m`, variaciones reales sobre contratos `oi_btc_change_5m/30m/12h_pct`, y las medianas móviles de las últimas 24 velas (2 horas) de `volume_usd`, `rango_high_low_pct` y `bb_ancho_banda` para saber qué es "alto" o "bajo" hoy sin usar números fijos arbitrarios.


* **Script 2 — `evaluador_regimen` (Dirección Predominante y Fase):** Mira exclusivamente la estructura mayor (`12h` y `30m`), posicionamiento (`top_positions` vs `global/top_accounts`, signo de `concentracion_top_traders`) y ancho de bandas. Responde dos cosas independientes:


1. **Dirección predominante (Estructura):** `ALCISTA`, `BAJISTA` o `RANGO` (basado en pendientes `bb_pendiente_media_30m/12h`, posición respecto a `bb_media_30m/12h` y compresión `H7`).


2. **Fase institucional (Combustible/Actores):** `ACUMULACION` (`H11`), `MARKUP`, `DISTRIBUCION` (`H10`), `PURGA` o `NEUTRAL`.




* **Script 3 — `evaluador_hipotesis_5m` (Árbol de Arbitraje `H1`–`H11`):** Evalúa la acción táctica reciente, pero **subordinado al Script 2**. No elige por "cuántas condiciones se cumplen", sino por **orden de veto**:
1. *Nivel 1 (Bloqueo/Rango):* Si `H7` está activa y no hay ruptura de ancho/volumen, declara `RANGO_SIN_DIRECCION` y apaga gatillos de impulso.


2. *Nivel 2 (Agotamiento / Riesgo Contrario):* Verifica `H10`/`H11` (congestión) y `H8`/`H9` (*short squeeze* / liquidación de largos con caída de `OI_BTC`) para prohibir perseguir el precio en extremos.


3. *Nivel 3 (Giro en Extremo vs. Continuación):* Si el precio está en banda extrema (`30m`/`5m`), busca absorción `H5`/`H6`; si viene saliendo de compresión o cabalgando media con espacio libre hasta la banda de `30m`, evalúa ruptura `H3`/`H4` o impulso `H1`/`H2`.




* **Script 4 — `detector_transiciones` (Memoria de Estado y Anti-Ruido):** Compara la foto actual contra `estado_anterior.json`. Es la pieza clave del orquestador porque distingue entre **"seguir igual"** y **"cambio de estado"**.

---

### 2. El Reloj del Orquestador (Cuándo corre cada cosa)

No necesitas un bucle infinito consumiendo CPU ni consultando a la IA cada 5 minutos:

* **Cada 5 minutos (ej. `:00:05`, `:05:05`, `:10:05`... cinco segundos después del cierre de vela):** El orquestador despierta, verifica que el snapshot `5m` tenga la vela recién cerrada completa, y corre en milisegundos la cadena `Script 1 -> Script 2 -> Script 3 -> Script 4` en Python puro.


* **Regla de Hiséresis (Anti-Parpadeo):** Para declarar que la **Fase** o la **Dirección Predominante** cambió oficialmente (por ejemplo, de `RANGO` a `ALCISTA`, o de `MARKUP` a `DISTRIBUCION`), el `detector_transiciones` exige que la nueva condición se sostenga **al menos 2 cierres consecutivos de `5m`** (o 1 cierre contundente de `30m`), salvo eventos de absorción/ruptura violenta (`H3/H4/H5/H6` con volumen extremo).
* **Cuándo entra `cerebro_IA` y Telegram:** El orquestador **solo** despierta a `cerebro_IA` (y actualiza el contrato para el `Centinela Activo`) cuando el `Script 4` levanta una bandera de **Transición Real**:
* Cambió la dirección predominante (`RANGO -> ALCISTA/BAJISTA`).
* Cambió la fase institucional (ej. entró en `H8 Short Squeeze` o `H10 Distribución`).
* El precio entró a una zona de banda `30m`/`12h` y activó una hipótesis accionable (`H3`, `H4`, `H5`, `H6`).
* Si a las `13:05`, `13:10` y `13:15` todo sigue en `H7 (Rango)`, el orquestador solo guarda una línea en su log silencioso y vuelve a dormir.



---

### 3. Separación Clave: "Dirección Predominante" vs. "Fase"

Separar estas dos etiquetas en la salida del orquestador te va a dar muchísima claridad mental al operar:

* Puedes tener **Dirección Predominante: `ALCISTA`** y **Fase: `SHORT_SQUEEZE_AGOTABLE (H8)`** $\rightarrow$ Te dice: *"El mercado sigue subiendo, no te pongas en corto todavía, pero prohibido abrir largos nuevos; solo sube el stop"*.


* Puedes tener **Dirección Predominante: `BAJISTA`** y **Fase: `ACUMULACION_EN_PISO (H11 + H5)`** $\rightarrow$ Te dice: *"La tendencia venía bajista, pero las ballenas ya frenaron la caída absorbiendo ventas en banda inferior; vigila giro"*.



---

Para dejar esta arquitectura del orquestador amarrada antes de escribir cualquier especificación o código, hay dos decisiones de diseño que dependen de tu criterio operativo:

1. **Cadencia de evaluación:** ¿Quieres que el orquestador evalúe cambios de fase/dirección **en cada vela cerrada de `5m`**, o prefieres que la **Dirección/Fase** solo pueda cambiar en cierres de **`15m` / `30m`** y que el `5m` solo busque gatillos dentro de esa fase?
2. **Persistencia ante contradicción:** Cuando el mercado no encaje limpio en ninguna de las 11 hipótesis (datos mixtos o transición sucia), ¿prefieres que el sistema **mantenga la última fase válida conocida** o que caiga inmediatamente a un estado neutro **`INDEFINIDO / HOLD`**?
