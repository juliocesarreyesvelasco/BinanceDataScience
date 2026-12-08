Aquí tienes **todos** tus requerimientos consolidados de punta a punta a partir de tus archivos y notas previas, seguidos por el refinamiento con ideas concretas en lista para cada uno de los cuatro módulos que pediste ampliar.

## 1. Inventario Completo de tus Requerimientos

* **Infraestructura y Costos**
* Eliminación definitiva de la automatización frágil por interfaz gráfica (`Chrome` / `X11` / `pyautogui`).
JULZ: ELIMINADO, ESTO YA NO LO MENCIONES MAS
* Integración con **AWS Bedrock** aprovechando los $100 USD de crédito: **Amazon Ergo 1.0** en OpenCode para programar el sistema, y un modelo analítico (ej. Claude Sonnet 5.5) invocado únicamente en eventos clave o auditorías post-trade para cuidar tokens.
* Procesamiento matemático, limpieza, deltas y porcentajes ejecutados localmente en **Python determinista** (con posibilidad futura de ajuste semanal/mensual, evitando llamadas constantes al LLM cada 5 minutos).
* Canal único de interacción, alertas, recepción de gráficos y notas de voz vía **Telegram** (tanto *on-demand* como automático).
* Conexión al exchange mediante **API Key Read-Only** de Binance Futures para detectar apertura, seguimiento y cierre de operaciones manuales sin riesgo de ejecución accidental.


* **Temporalidades, Datos y Panorama Visual**
* **Contexto macro externo:** Tú te encargas de las noticias macro por fuera; la plataforma no intentará leer titulares de prensa en vivo.
* **Datos de precio/acción (`klines`):** Enfoque operativo de *scalping* en `1m` y `5m`, entradas estructurales en `30m` y panorama general en `12h`.
* **Datos de sentimiento/microestructura (18 columnas actuales):** Uso de `15m` para estructura institucional y `5m` para poner foco táctico (dado que Binance no entrega ratios Long/Short ni OI de sentimiento en `1m`).
* **Cálculos obligatorios de microestructura:** Conversión de `oi_value_usd` a **OI implícito en BTC** (`oi_value_usd / close`), cálculo de `taker_sell_quote`, `delta_usd`, `taker_buy_pct`, `ticket_promedio_usd` (`quote_asset_volume / number_of_trades`), correlación $\rho(P, R_w)$ y clasificación en las 4 fases (*Acumulación, Markup, Distribución, Purga*).
* **Zonas clave y recuperación del panorama visual:** Uso exclusivo de **Bandas de Bollinger** en `30m` y `12h` como zonas clave de referencia, enviando **screenshots/gráficos generados automáticamente** a Telegram para que no pierdas de vista el panorama mayor mientras haces *scalping*.
* **Profundidad de libro (*Order Book*):** Pospuesto para una etapa futura; por ahora la liquidez se infiere con máximos/mínimos previos, OI y flujo *taker*.


* **Watcher (Contexto Operativo)**
* Identificación automática de la hora del día, aperturas/cierres de sesión (Asia, Londres, Nueva York) y régimen de volatilidad vigente según el día/narrativa para alimentar el contexto del Centinela Pasivo y del Escudo de Riesgo.


* **Centinela Pasivo**
* Vigilancia continua de estructura del mercado, fases institucionales y relación del precio con las **Bandas de Bollinger** (`15m`/`30m` y `12h`).
* Limpieza y pre-digestión matemática de los datos antes de cualquier consulta a la IA.
* Detección de compresión, expansión o movimientos extremos para **encender o apagar automáticamente al Centinela Activo** (modificando la cadencia del pipeline para descargar datos cada 5 minutos cuando entra en alerta).


* **Centinela Activo (En paralelo con Escudo de Riesgo)**
* Se activa solo bajo las condiciones dictadas por el Centinela Pasivo, descargando datos cada `5m` y vigilando velas de `1m`/`5m` en busca del gatillo (*trigger*) para avisarte que se acerca una entrada.
* Captura previa a la operación: recibe tu lectura personal por Telegram (qué ves en el gráfico, por qué sí o por qué no entrarás) y la guarda desde antes del clic.
* Monitoreo activo de Binance (*Read-Only*) esperando la operación que abrirás manualmente; en cuanto detecta la apertura, inicia seguimiento en tiempo real para alertar cierre, *Take Profit*, *Stop-Loss* o invalidación por cambio brusco en *Open Interest*.


* **Escudo de Riesgo**
* Ejecución estrictamente **al cierre de la vela**, justo antes de abrir una operación, operando en paralelo con el Centinela Activo.
* **Stop-Loss variable adaptado a la volatilidad del día:** Calculado midiendo la distribución histórica reciente de mechas (percentil 85–90) normalizada por la volatilidad actual (ancho de Bollinger / ATR).
* Cálculo integral de **tamaño de lote, apalancamiento sugerido, comisiones del exchange (*taker fees* + *slippage*) y respeto estricto a tu *Max Drawdown*** (más bloqueo si la distancia al SL hace inviable el trade).


* **Bitácora Viva, Psicotrading y Auditoría PDF**
* Recepción de **notas de voz en Telegram** (antes, durante y al cerrar el trade), descargadas y transcritas localmente a texto sin gastar tokens de AWS.
* Almacenamiento de capturas de pantalla/gráficos del momento de entrada y salida, texto transcrito, estado mental (*psicotrading*) y ciclo completo de la operación.
* Inclusión obligatoria de **estadísticas acumuladas de tu trading** (*win rate*, *profit factor*, *drawdown*, MAE/MFE, comisiones pagadas, rendimiento por sesión/estado emocional).
* Generación al cierre de un **documento PDF imprimible** con toda la evidencia y una **auditoría final por IA** que critique tu operación y te dé *feedback* (ej. qué omitiste del panorama mayor o qué patrón debes estudiar).





---

## 2. Refinamiento de Ideas por Módulo (Propuestas para cerrar el *Shaping*)

Para responder a tus notas de *"refina aún más, di varias ideas en forma de lista"* en cada una de las piezas de la solución conceptual:

### A. Ideas para el **Watcher (Contexto)**

* **Semáforo de Liquidez por Sesión:** Etiquetar cada alerta con la sesión activa (`Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde`, `Fin de Semana`) porque un rompimiento de Bollinger en el solape Londres-NY suele tener continuidad, mientras que en domingo tarde suele ser barrida de liquidez (*fakeout*).

JULZ: IDEA APROBADA

* **Calendario Macro Estático en JSON/CSV:** Un archivo local simple con fechas/horas de FOMC, CPI y NFP del mes que active un "Modo Escudo" automático 15 minutos antes y después del anuncio.

JULZ: YO HE VISTO Q CADA SUBEN O BAJAN LAS TASAS DE INTERES HAY MUCHO MOVIMIENTO, OTROS EVENTOS COMO DATOS DE EMPLEO O INDUSTRIA O ETC ETC ETC NO IMPORTAN, IDEA APROBADA

* **Termómetro de Régimen del Día (Percentil de Volatilidad):** Clasificar el día actual comparando el rango en dólares de las últimas 24h contra los últimos 30 días (`Día Comprimido < P25`, `Día Normal P25-P75`, `Día Explosivo > P75`) para que el Escudo de Riesgo sepa si hoy toca SL corto o ancho.

JULZ: NO, EL WATCHER DEBE BUSCAR EL CONTEXTO ACTUAL CON ALGUN CONTEXTO PASADO Y DEFINIR EL TERMOMETRO... SE REFINARA LA IDEA, ESTA APROBADA


* **Alerta de Ventana de Funding:** Avisar 15 minutos antes de los cortes de pago de *Funding Rate* (02:00, 10:00 y 18:00 hora CDMX), cuando suelen ocurrir sacudidas rápidas si la tasa está muy negativa o positiva.

JULZ: VERIFICAR ESTADISTICAMENTE SI ESTE ESCENARIO SI SE DA Y ANALIZAR SI SE INTEGRA O DESCARTA

### B. Ideas para el **Centinela Pasivo (`15m`/`30m` y `12h` + Bollinger)**

* **Detector de "Squeeze" de Bollinger (`BBW Percentile`):** Medir el ancho de las bandas `(Banda Superior - Banda Inferior) / Media 20`; cuando caiga a su mínimo de las últimas 48–72 velas en `30m`, despertar automáticamente al Centinela Activo porque se avecina expansión violenta.

JULZ: APROBADO, SIN EMBARGO NUEVAMENTE, WATCHER CONTEXTUALIZA EL PRESENTE, UBICA EN EL PASADO 4 O 5 O QUIZA 100 ESCENARIOS SIMILARES Y EN BASE A PROMEDIOS O ALGO ASI, DEFINE EL CONTEXTO ACTUAL. APROBADO. EXPANSION O CONTRACCION HE.


* **Mapa de Ubicación `%B` Multi-Timeframe:** Calcular exactamente en qué porcentaje dentro de las Bandas de Bollinger está el precio en `12h` y `30m` (`0%` = banda inferior, `50%` = media, `100%` = banda superior). Si `12h` está pegado al `98%` con ballenas distribuyendo, le prohíbe al Centinela Activo buscar largos en `1m`/`5m`.

JULZ: ES CORRECTO, APROBADO

* **Postal Visual Automática ("Anti-Túnel"):** Enviar a Telegram una sola imagen compuesta con 2 paneles limpios (`12h` a la izquierda y `30m` a la derecha con sus Bandas de Bollinger + curva de Ballenas abajo) cada vez que despierta al Activo, para forzarte a ver el bosque antes de mirar el árbol de `1m`.

JULZ: APROBADO, ASI EVITAMOS SHORT EN SOPORTE O LONG EN RESISTENCIA, AUNQUE EN TF MENOR SI LO TENGAMOS AUTORIZADO Y SI ESTA AUTORIZADO POR Q, SUPONIENDO ESTAMOS CERCA DE UNA RESISTENCIA Y SUBIENDO CON TREMENDA VELA, PERO SIN VOLUMEN Y ALTA PROBABILIDAD DE LIQUIDACION TAMBIEN SE INDICA. APROBADO, REFINAR


* **Detector de Divergencia en Banda Extrema:** Alertar únicamente cuando el precio toque o perfore una banda exterior de Bollinger en `15m`/`30m` **y al mismo tiempo** `top_positions_ratio` haga lo opuesto a `global_ls_ratio` (trampa institucional confirmada).

JULZ APROBADO

### C. Ideas para **Centinela Activo + Escudo de Riesgo (`1m`/`5m` al cierre de vela)**

* **Tarjeta Pre-Trade Lista para Copiar al Cierre de Vela `5m`/`1m`:** En cuanto cierra una vela con gatillo válido, te manda a Telegram el bloque exacto: `Dirección | Entrada ref | SL por Mechazo P85 | Distancia % | Lote exacto en BTC/USDT | Apalancamiento máx seguro | Fee estimado ida y vuelta | TP mínimo (3x fees + 1.5R)`.

JULZ: APROBADO

* **Filtro Anti-Comisiones (*Fee Trap Blocker*):** Si las Bandas de Bollinger en `5m` están tan estrechas que el recorrido hasta la banda opuesta no cubre al menos 3 veces las comisiones *taker* de Binance, marca la señal como `BLOQUEADA POR RANGO INSUFICIENTE`.

JULZ: APROBADO Y REFINAR, NO MANEJAREMOS PARAMETROS FIJOS, SINO VARIABLES EN BASE AL CONTEXTO


* **Vigilante de Tesis Viva (Read-Only):** Una vez que detecta en Binance que abriste la posición, compara cada cierre de vela de `5m` contra tu tesis inicial: si entraste en largo por absorción de ballenas pero el OI implícito en BTC cae de golpe o `taker_buy_pct` se hunde bajo `35%`, te manda alerta de `TESIS DEBILITADA: Considerar cierre anticipado o Breakeven`.

JULZ: ES CORRECTO, Y ES AQUI CUANDO EL PROCESO CAMBIA DE A TIEMPO REAL.

* **Candado Diario (*Circuit Breaker*):** Si la API *Read-Only* registra que alcanzaste tu pérdida máxima diaria (ej. `-2%` del capital o 2 SLs consecutivos), apaga las alertas de entrada del Centinela Activo hasta el día siguiente y solo deja activa la bitácora.

JULZ: CORRECTO

### D. Ideas para la **Bitácora Viva, Estadísticas y PDF con Auditoría IA**
JULZ: ESTE ELEMENTO SE LLAMARA MEMORIA

* **Flujo de Voz en 2 Tiempos (`Pre` y `Post`):** Cualquier nota de voz que mandes a Telegram mientras el Centinela Activo está encendido se etiqueta como *Tesis Pre-Trade* ("veo rechazo en banda inferior de 30m, entro ligero"); la nota de voz tras cerrar en Binance se etiqueta como *Autopsia Post-Trade* ("cerré antes por nervios"). Ambas se transcriben localmente con `faster-whisper`.

JULZ: CORRECTO

* **Captura Dual Automática en el PDF:** El PDF imprimible de cada operación incluye lado a lado el gráfico de contexto (`12h`/`30m` con Bollinger al momento de entrar) y el gráfico micro (`5m`/`1m` marcando con una flecha exacta tu precio real de entrada, tu SL calculado, tu salida real y hasta dónde llegó el precio después).

JULZ: CORRECTO, REFINAR MAS

* **Panel Estadístico Acumulado en la Portada del PDF:** Tabla actualizada automáticamente desde SQLite con: *Win Rate*, *Profit Factor*, *Expectancy (R promedio)*, *Max Drawdown histórico*, *MAE vs. MFE* (cuánto dinero dejaste en la mesa o cuánto sufriste de más), *Comisiones totales pagadas* y *Rendimiento cruzado por etiqueta emocional / sesión horaria*.

JULZ: CORRECTO

* **Prompt de "Entrenador Implacable" en Bedrock al Cerrar:** La única llamada obligatoria al LLM por operación recibe tus números reales + tu voz transcrita + el estado de `12h`/`30m` y responde 3 puntos fijos en el PDF: *(1) ¿Respetaste el Escudo de Riesgo y las Bandas de 30m/12h?, (2) Sesgo cognitivo detectado en tu nota de voz, (3) Una sola regla o concepto concreto a estudiar antes del próximo trade*.

JULZ: CORRECTO

---

Revisa este inventario y las listas de ideas: **¿qué ideas de los incisos A, B, C y D apruebas para dejarlas dentro del alcance definitivo, cuáles descartas y si falta algún último requerimiento tuyo antes de pasar al Pitch?**
