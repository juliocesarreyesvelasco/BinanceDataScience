## 1. Inventario Completo de Requerimientos (Consolidado v6)

* **Infraestructura, Costos y Conexiones (`Base Operativa`)**
* `[INF-01]` Configurar **OpenCode** con **Amazon Ergo 1.0** en AWS Bedrock como entorno local de desarrollo utilizando los $100 USD de crédito.
* `[INF-02]` Restringir las llamadas de Python hacia **AWS Bedrock** (Claude Sonnet 5.5) a eventos puntuales: anomalías estructurales, `Abogado del Diablo` y auditoría post-trade en `Memoria`.
* `[INF-03]` Ejecutar limpieza, indicadores, deltas y analogías históricas en **Python determinista local**, sin llamadas recurrentes al LLM cada 5 minutos.
* `[INF-04]` Centralizar alertas, imágenes PNG, comandos bajo demanda y notas de voz en el bot de **Telegram**.
* `[INF-05]` Conectar **API Key Read-Only** de Binance Futures para detectar apertura manual de posiciones, monitorear operaciones vivas y registrar cierres sin permisos de ejecución.


* **Motor de Datos y Panorama Visual (`Ingesta`)**
* `[DAT-01]` Mantener el análisis de noticias macro discrecionales fuera del sistema bajo criterio directo del trader.
* `[DAT-02]` Enfocar la operativa actual en **`BTCUSDT`**, descargando `klines` de `1m` y `5m` para entradas de *scalping*, y de `30m` y `12h` para contexto estructural.
* `[DAT-03]` Conservar la ingesta de microestructura y sentimiento (18 columnas) en `15m` y `5m`.
* `[DAT-04]` Calcular en cada corte `oi_btc` (`oi_value_usd / close`), `taker_sell_quote`, `delta_usd`, `taker_buy_pct`, `ticket_promedio_usd`, correlación $\rho(P, R_w)$ y clasificación de las 4 fases (*Acumulación, Markup, Distribución, Purga*).
* `[DAT-05]` Utilizar **Bandas de Bollinger** en `30m` y `12h` como zonas clave de referencia estructural y enviar capturas PNG automáticas a Telegram.


* **Módulo 1: `Médico` (*Watchdog* de Integridad y Reloj)**
* `[MED-01]` Auditar en segundo plano sincronización de reloj NTP, continuidad de velas, ausencia de datos congelados, latencia de WebSockets y límites HTTP de Binance, pausando alertas si detecta corrupción de datos.


* **Módulo 2: `Calibrador` (Gestor de Deriva de Régimen)**
* `[CAL-01]` Recalcular de forma programada (semanal o mensual) los percentiles móviles de volatilidad, longitud de mechas y *Z-Scores* de actores para adaptar umbrales sin caer en sobreajuste diario.


* **Módulo 3: `Watcher` (Contextualizador e Historiador)**
* `[WAT-01]` Identificar hora local, sesión activa (`Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde`, `Fin de Semana`) y ventanas de anuncios de **tasas de interés** (FOMC/bancos centrales).
* `[WAT-02]` Ejecutar el **Motor de Analogías Históricas** sobre 3 años de datos para hallar los $K$ escenarios pasados más similares y extraer promedios reales de expansión, contracción y mechazos.
* `[WAT-03]` Calcular el **Índice de Eficiencia Direccional (Hurst / Kaufman)** para clasificar si el mercado opera en tendencia limpia o en rango lateral antes de habilitar rupturas.
* `[WAT-04]` Validar estadísticamente en el histórico el impacto de los cortes de *Funding Rate* y el barrido de máximos/mínimos de sesión (`PDH/PDL`, Asia, Londres) antes de activar sus alertas en producción.


* **Módulo 4: `Centinela Pasivo` (Estratega Macro/Estructura)**
* `[PAS-01]` Vigilar fases institucionales con **Z-Score móvil de 28 días** sobre ballenas y retail, junto con la ubicación `%B` de Bollinger en `15m`/`30m` y `12h`.
* `[PAS-02]` Construir el **Perfil Cuadridimensional (Precio, Volumen, Liquidez y Tiempo)** agrupando volumen (VPVR) y tiempo de permanencia (conteo de velas/TPO) por nivel de precio para ubicar nodos de congestión y vacíos de desplazamiento rápido.
* `[PAS-03]` Evaluar compresión y expansión de Bollinger frente a los escenarios del `Watcher` para encender o apagar al `Centinela Activo` y conmutar la ingesta a `5m`.
* `[PAS-04]` Enviar la postal visual "Anti-Túnel" (`12h` + `30m`) bloqueando entradas contra soporte/resistencia mayor y señalando excepciones por anomalía esfuerzo/volumen (vela amplia sin volumen con riesgo de liquidación).


* **Módulo 5: `Centinela Activo` (Ejecutor Táctico y Monitor en Vivo)**
* `[ACT-01]` Buscar gatillos al cierre de vela en `5m` y `1m` solo cuando el `Centinela Pasivo` lo active, midiendo velocidad de cinta (*Tape Speed*) y Delta Acumulado (CVD) por WebSocket.
* `[ACT-02]` Enrutar notas de voz previas hacia `Memoria` y vigilar la API *Read-Only* para conmutar a monitoreo en tiempo real en cuanto se abra un **`Real Trade`**.
* `[ACT-03]` Auditar la posición viva detectando absorción contraria (**esfuerzo sin avance**), invalidación de OI/Taker y niveles dinámicos de ***Trailing Stop*** en `1R` y `2R`.
* `[ACT-04]` Registrar y dar seguimiento automático como **`Paper Trades`** a las señales válidas que decidas no ejecutar para comparar sistema vs. criterio discrecional.


* **Módulo 6: `Escudo de Riesgo` (Guardián Pre-Trade Dinámico)**
* `[ESC-01]` Calcular al cierre de vela el **Stop-Loss dinámico** según mechazos de los $K$ escenarios gemelos y la volatilidad vigente (Bollinger/ATR).
* `[ESC-02]` Ajustar el riesgo por operación mediante **Kelly Parcial** según la tasa histórica del escenario y aplicar el **Amortiguador de Racha (*Drawdown Damper*)** recortando el riesgo a la mitad tras dos pérdidas seguidas.
* `[ESC-03]` Despejar lote, apalancamiento y expectativa neta descontando comisiones *taker*, *slippage* dinámico y **costo de fondeo inminente** (corte de 8h), verificando exposición correlacionada en la cuenta y respetando el candado de pérdida máxima diaria.


* **Módulo 7: `Abogado del Diablo` (Agente Contrarian — Prioridad Baja)**
* `[ABD-01]` Atacar cualquier setup Pre-Trade aprobado entregando en dos líneas los mayores riesgos presentes en los datos actuales contra tu entrada.


* **Módulo 8: `Memoria` (Bitácora Viva, Psicotrading, Estadísticas y PDF)**
* `[MEM-01]` Transcribir localmente con `faster-whisper` tus notas de voz (`Pre` y `Post`) y extraer **biometría acústica local** (`librosa`) para detectar velocidad, pausas y tensión vocal.
* `[MEM-02]` Consultar antes de operar la **Memoria Episódica (RAG Local)** para enviarte una línea con la lección de autopsias pasadas en contextos similares.
* `[MEM-03]` Guardar `Real Trades` y `Paper Trades` en SQLite, graficar la **Curva de Equidad Doble/Triple** (Real vs. Disciplinada vs. Paper) y ejecutar cada domingo el **Cazador Semanal de Fugas (*Leak Finder*)**.
* `[MEM-04]` Compilar al cierre de cada operación un **PDF imprimible** con estadísticas acumuladas, capturas duales anotadas (con recorrido post-cierre, MAE y MFE), transcripción/biometría de voz y auditoría final por IA en Bedrock.


* **Módulo 9: `Simulador` (Laboratorio de Backtesting Acotado a BTC)**
* `[SIM-01]` Validar reglas de los Centinelas y parámetros del `Calibrador` fuera de muestra (*out-of-sample*) exclusivamente sobre **`BTCUSDT`** (`1m`/`5m` entradas, `30m`/`12h` contexto) incluyendo simulaciones Monte Carlo de *drawdown*.





---

## 2. Tareas Atomizadas por Actor (Sentencias Directas)

### A. `Base Operativa` e `Ingesta`

* `INF-T1:` Configura `opencode.json` con `global.amazon.ergo-1.0` y la variable `AWS_BEARER_TOKEN_BEDROCK` del proyecto activo en AWS.
* `INF-T2:` Crea el módulo `bedrock_client.py` usando la API `Converse` para llamadas puntuales a Claude Sonnet 5.5 con registro local de tokens consumidos.
* `INF-T3:` Configura en `.env` las credenciales `BINANCE_READONLY_KEY` y `BINANCE_READONLY_SECRET` verificando que carezcan de permisos de trading o retiro.
* `DAT-T1:` Adapta el extractor de `BTCUSDT` para consultar velas de `1m` y `30m` bajo demanda sin alterar los maestros históricos de `5m`, `15m` y `12h`.
* `DAT-T2:` Implementa el cálculo vectorizado de `oi_btc`, `delta_usd`, `taker_buy_pct`, `ticket_promedio_usd`, Bandas de Bollinger (`20, 2`) y correlación móvil $\rho(P, R_w)$.



### B. `Médico` (*Watchdog* de Integridad)

* `MED-T1:` Verifica al inicio y cada 15 minutos el desfase de reloj local contra `/fapi/v1/time` y alerta si supera 500 ms.
* `MED-T2:` Escanea los snapshots entrantes buscando saltos de `timestamp`, valores `NaN` en volumen *taker* o precios `close` idénticos consecutivos por congelamiento.
* `MED-T3:` Registra cabeceras `X-MBX-USED-WEIGHT` de Binance y latencia del WebSocket, activando enfriamiento preventivo antes de provocar un bloqueo HTTP `418`/`429`.
* `MED-T4:` Congela la emisión de tarjetas Pre-Trade y notifica a Telegram si falla cualquier control de integridad de datos.



### C. `Calibrador` (Gestor de Deriva de Régimen)

* `CAL-T1:` Programa una tarea semanal que lea los últimos 28 y 90 días de `BTCUSDT` en `5m`, `15m`, `30m` y `12h`.
* `CAL-T2:` Calcula medias y desviaciones estándar móviles de `top_positions_ratio`, `global_ls_ratio` y `top_accounts_ratio` para actualizar sus umbrales *Z-Score*.
* `CAL-T3:` Recalcula tablas de percentiles (`P25`, `P50`, `P85`, `P90`) de ancho de Bollinger (`BBW`), `ATR` y longitud porcentual de mechas segmentadas por sesión horaria.
* `CAL-T4:` Exporta los parámetros vigentes en `config/parametros_calibrados.json` guardando historial versionado por fecha.



### D. `Watcher` (Contextualizador e Historiador)

* `WAT-T1:` Clasifica el timestamp actual (hora CDMX) en `Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde` o `Fin de Semana`.
* `WAT-T2:` Lee `config/eventos_tasas.json` y activa `MODO_ESCUDO_TASAS` desde 15 minutos antes hasta 30 minutos después de anuncios de tasas de la Fed/FOMC.
* `WAT-T3:` Calcula el exponente de Hurst y el *Efficiency Ratio* de Kaufman sobre `30m` y `15m` para etiquetar el entorno actual como `TENDENCIA_LIMPIA` o `RANGO_CHOP`.
* `WAT-T4:` Construye el vector normalizado del estado presente (`BBW`, `%B`, `ΔOI_BTC`, *Z-Score* Ballenas-Retail, Hurst y Sesión) y busca por distancia estadística los $K$ episodios históricos más cercanos en los 3 años de datos.
* `WAT-T5:` Extrae de los $K$ escenarios gemelos la probabilidad histórica de expansión vs. contracción, recorrido medio en `%` y percentil 85 de mechazos en las siguientes 4 a 12 velas.
* `WAT-T6:` Ejecuta el script estadístico sobre 3 años de `5m` para medir si los cortes de *Funding Rate* (02:00, 10:00, 18:00 CDMX) alteran significativamente el rango y los mechazos; integra la alerta solo si $p < 0.05$.
* `WAT-T7:` Ejecuta el script estadístico sobre máximos y mínimos de sesiones previas (`PDH/PDL`, Asia y Londres) para medir su tasa real de barrido y reversión antes de activarlos como niveles operativos.



### E. `Centinela Pasivo` (Estratega Macro/Estructura)

* `PAS-T1:` Evalúa `top_positions_ratio` y `global_ls_ratio` usando los *Z-Scores* de 28 días del `Calibrador` para clasificar la fase institucional vigente (*Acumulación, Markup, Distribución, Purga*).
* `PAS-T2:` Construye la matriz de **Precio + Volumen + Liquidez + Tiempo** en `30m` y `12h`, calculando volumen acumulado y tiempo de permanencia (número de velas estacionadas por rango de precio) para etiquetar `NODOS_DE_CONGESTION` y `VACIOS_RAPIDOS`.
* `PAS-T3:` Mide `BBW`, pendiente `ΔBBW` y ubicación `%B` en `30m` y `12h`, cruzándolos con el régimen de Hurst y los $K$ escenarios del `Watcher`.
* `PAS-T4:` Bloquea señales *Long* con `%B > 0.90` y *Short* con `%B < 0.10` en `30m`/`12h`, habilitando la etiqueta `EXCEPCION_TRAMPA_WYCKOFF` cuando una vela amplia llegue a banda sin volumen y con divergencia institucional ($\rho(P, R_w) < -0.5$).
* `PAS-T5:` Enciende al `Centinela Activo` y ajusta el intervalo de descarga a `5m` cuando detecte compresión lista para expandir o toque de banda extrema con divergencia validada.
* `PAS-T6:` Renderiza y envía a Telegram la postal PNG "Anti-Túnel" (`12h` izquierda, `30m` derecha) con Bandas de Bollinger, nodos de Volumen/Tiempo, *Z-Score* de Ballenas y cintillo de sesgo autorizado.



### F. `Centinela Activo` (Ejecutor Táctico y Monitor en Vivo)

* `ACT-T1:` Conecta WebSocket de `BTCUSDT` (`aggTrade` y `kline_1m`) únicamente mientras esté encendido por el `Centinela Pasivo`.
* `ACT-T2:` Calcula en vivo el **Velocímetro de Cinta (*Tape Speed*)** en órdenes/segundo y la pendiente de CVD en `1m` para confirmar absorción real al cierre de vela en `5m` o `1m`.
* `ACT-T3:` Solicita cálculo inmediato al `Escudo de Riesgo` cuando confirme un gatillo válido y envía la tarjeta Pre-Trade completa a Telegram.
* `ACT-T4:` Sondea `GET /fapi/v2/positionRisk` (*Read-Only*); si detecta apertura manual (`positionAmt != 0`), etiqueta la operación como **`Real Trade`** y conmuta a monitoreo continuo en tiempo real.
* `ACT-T5:` Si transcurren $N$ velas tras una tarjeta Pre-Trade sin apertura en Binance, registra automáticamente la señal como **`Paper Trade`** y simula su recorrido hasta tocar TP o SL teórico.
* `ACT-T6:` Dispara alerta de **`ESFUERZO_SIN_AVANCE`** durante un `Real Trade` si entra un pico de volumen *taker* a favor pero el precio no logra desplazar el rango por absorción límite contraria.
* `ACT-T7:` Emite alerta de **`TESIS_DEBILITADA`** si al cierre de `5m` cae bruscamente `oi_btc` o el flujo *taker* se invierte contra la posición abierta.
* `ACT-T8:` Envía sugerencias automáticas de ***Trailing Stop*** por Telegram cuando el `Real Trade` alcance `+1R` (*breakeven* + comisiones) y `+2R` (último *swing* microestructural).



### G. `Escudo de Riesgo` (Guardián Pre-Trade Dinámico)

* `ESC-T1:` Calcula al cierre de vela el nivel de `SL_Dinamico` combinando el percentil 85 de mechazos de los $K$ escenarios gemelos del `Watcher` con el `ATR` / ancho de Bollinger actual.
* `ESC-T2:` Determina el porcentaje de riesgo sugerido para el trade aplicando **Kelly Parcial** acotado (ej. entre `0.25%` y `1.0%` del capital) según la tasa de acierto histórica de esos $K$ escenarios.
* `ESC-T3:` Verifica la racha reciente en SQLite y activa el **Amortiguador de Racha (*Drawdown Damper*)**, reduciendo el riesgo permitido un `50%` tras 2 pérdidas consecutivas.
* `ESC-T4:` Consulta posiciones abiertas en otros símbolos vía API *Read-Only* y recorta o bloquea el lote si detecta exposición correlacionada activa en la cuenta.
* `ESC-T5:` Calcula `Costo_Total = (2 * Fee_Taker) + Slippage_Dinamico + Impacto_Funding_Inminente` (si faltan menos de 30 minutos para el corte de 8h).
* `ESC-T6:` Despeja lote exacto en BTC/USDT y apalancamiento seguro; veta la operación si la esperanza matemática neta de los escenarios gemelos menos `Costo_Total` resulta negativa o si el recorrido hasta el próximo nodo de Volumen/Tiempo es insuficiente.
* `ESC-T7:` Bloquea nuevas señales por el resto de la jornada si el PnL diario realizado en Binance alcanza el límite máximo de pérdida diaria (*Circuit Breaker*).



### H. `Abogado del Diablo` (Agente Contrarian — Prioridad Baja)

* `ABD-T1:` Recibe el JSON resumido de cualquier tarjeta Pre-Trade aprobada en `5m` cuando el modo contrarian esté habilitado.
* `ABD-T2:` Identifica las 2 variables más desfavorables del contexto actual (ej. bajo tiempo de aceptación, cercanía a resistencia de `12h`, *funding* en contra o desaceleración de cinta) y envía una advertencia de 2 líneas a Telegram.



### I. `Memoria` (Bitácora, Voz, Estadísticas y PDF)

* `MEM-T1:` Descarga audios `.ogg` enviados al bot de Telegram y ejecuta transcripción local a texto con `faster-whisper` asociándolos al trade activo (`Pre-Trade` o `Post-Trade`).
* `MEM-T2:` Analiza cada audio localmente con `librosa` extrayendo palabras por minuto, ratio de silencios, energía RMS y variación de tono (*pitch*) para etiquetar tensión acústica o euforia.
* `MEM-T3:` Ejecuta búsqueda en la **Memoria Episódica (RAG Local sobre SQLite)** antes de abrir un trade y envía a Telegram una línea con la lección registrada en la operación pasada más parecida a la actual.
* `MEM-T4:` Persiste en `memoria_trading.db` todos los `Real Trades` y `Paper Trades` con sus precios reales, comisiones, `MAE`, `MFE`, sesión horaria, transcripciones y métricas vocales.
* `MEM-T5:` Congela al momento de apertura el gráfico macro (`12h`/`30m`) y genera 20 minutos después del cierre el gráfico micro (`5m`/`1m`) marcando entrada, SL del Escudo, sombras `MAE`/`MFE`, salida real y movimiento posterior del precio.
* `MEM-T6:` Calcula estadísticas acumuladas y traza la **Curva de Equidad Comparativa** (`Real Trades` vs. `Curva Disciplinada` sin trades vetados/emocionales vs. `Paper Trades`).
* `MEM-T7:` Envía al cierre de cada `Real Trade` un JSON compacto (~2K–3K tokens) a Bedrock ("Entrenador Implacable") para evaluar disciplina estructural, sesgo cognitivo/vocal y un tema técnico concreto a estudiar.
* `MEM-T8:` Compila automáticamente el reporte **PDF imprimible** de la operación integrando portada estadística, curva de equidad, gráficos duales, autopsia de voz y feedback de Bedrock.
* `MEM-T9:` Programa para cada domingo el **Cazador Semanal de Fugas (*Leak Finder*)**, enviando un resumen PDF/Telegram con la peor sesión horaria, error emocional repetido y porcentaje de ganancia devuelta (`MFE` vs. PnL cerrado).



### J. `Simulador` (Backtesting Acotado a BTC)

* `SIM-T1:` Restringe el motor de simulación exclusivamente a **`BTCUSDT`** combinando series históricas de `1m` y `5m` (ejecución) con `30m` y `12h` (contexto).
* `SIM-T2:` Ejecuta pruebas *Walk-Forward* fuera de muestra aplicando las mismas funciones de Python de los Centinelas y del `Escudo de Riesgo`, descontando comisiones *taker*, *funding* histórico y *slippage*.
* `SIM-T3:` Corre 1,000 permutaciones Monte Carlo sobre los resultados simulados para verificar que el *Max Drawdown* esperado cumpla tus límites antes de promover nuevos parámetros del `Calibrador` a producción.



---

## 3. Backlog de Exploración y Fase Posterior (Fuera del Ciclo Actual)

* **Nuevas Variables de Microestructura (`Watcher` / `Ingesta`):**
* Explorar y medir **Divergencia Inter-Mercado (SMT)** comparando extremos de `BTCUSDT` frente a `ETHUSDT` y `SOLUSDT`.
* Explorar e integrar la **Prima Spot vs. Perpetuo (*Basis*)** para separar compras reales al contado de apalancamiento especulativo.
* Evaluar incorporación futura de **Profundidad de Libro (*Order Book* L2)** si los nodos de Volumen/Tiempo requieren confirmación de liquidez pasiva en vivo.


* **Adopción de Frameworks Cuantitativos Externos:**
* Evaluar migración futura del motor de eventos hacia **NautilusTrader** para ejecución y backtesting de alta velocidad.
* Analizar técnicas de optimización adaptativa con *Machine Learning* inspiradas en **Freqtrade (`FreqAI`) / Jesse (`Optuna`)**.
* Revisar patrones de arquitectura de conectores Binance/Telegram de **Freqtrade/Jesse**, debate multi-agente de **TradingAgents** para evolucionar al `Abogado del Diablo`, y validadores anti-alucinación aritmética estilo **Scout CLI**.
