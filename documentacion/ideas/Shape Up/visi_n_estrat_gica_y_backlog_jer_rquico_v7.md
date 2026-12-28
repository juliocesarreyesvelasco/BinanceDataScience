# Arquitectura Maestra y Backlog Jerárquico — Sistema Q-DSS (`TradingBitcoin`)


## 1. Desglose Maestro por Actor, Funcionalidad y Tarea


### Actor 0.A: Infraestructura, Costos y Conexiones (`Base Operativa`)

* **`[INF-01]` Configurar OpenCode con Amazon Ergo 1.0 en AWS Bedrock como entorno local de desarrollo utilizando los $100 USD de crédito.**

* **`[INF-04]` Centralizar alertas, imágenes PNG, comandos bajo demanda y notas de voz en el bot de Telegram.**

* **`[INF-05]` Conectar API Key Read-Only de Binance Futures para detectar apertura manual de posiciones, monitorear operaciones vivas y registrar cierres sin permisos de ejecución.**


### Actor 0.B: Motor de Datos y Panorama Visual (`Ingesta`)

* **`[DAT-03]` Conservar la ingesta de microestructura y sentimiento (18 columnas) en `15m` y `5m`.**

* **`[DAT-04]` Calcular en cada corte `oi_btc`, `taker_sell_quote`, `delta_usd`, `taker_buy_pct`, `ticket_promedio_usd`, correlación $\rho(P, R_w)$ y clasificación de las 4 fases (*Acumulación, Markup, Distribución, Purga*).**

* **`[DAT-05]` Utilizar Bandas de Bollinger en `30m` y `12h` como zonas clave de referencia estructural y enviar capturas PNG automáticas a Telegram.**


### Módulo 1: `Médico` (*Watchdog* de Integridad y Reloj)

* **`[MED-01]` Auditar en segundo plano sincronización de reloj NTP, continuidad de velas, ausencia de datos congelados, latencia de WebSockets y límites HTTP de Binance, pausando alertas si detecta corrupción de datos.**


### Módulo 2: `Calibrador` (Gestor de Deriva de Régimen)

* **`[CAL-01]` Recalcular de forma programada (semanal o mensual) los percentiles móviles de volatilidad, longitud de mechas y *Z-Scores* de actores para adaptar umbrales sin caer en sobreajuste diario.**


### Módulo 3: `Watcher` (Contextualizador e Historiador)

* **`[WAT-01]` Identificar hora local, sesión activa (`Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde`, `Fin de Semana`) y ventanas de anuncios de tasas de interés (FOMC/bancos centrales).**



### Módulo 4: `Centinela Pasivo` (Estratega Macro/Estructura)

* **`[PAS-03]` Evaluar compresión y expansión de Bollinger frente a los escenarios del `Watcher` para encender o apagar al `Centinela Activo` y conmutar la ingesta a `5m`.**

* **`[PAS-04]` Enviar la postal visual "Anti-Túnel" (`12h` + `30m`) bloqueando entradas contra soporte/resistencia mayor y señalando excepciones por anomalía esfuerzo/volumen (vela amplia sin volumen con riesgo de liquidación).**


### Módulo 5: `Centinela Activo` (Ejecutor Táctico y Monitor en Vivo)

* **`[ACT-01]` Buscar gatillos al cierre de vela en `5m` y `1m` solo cuando el `Centinela Pasivo` lo active, midiendo velocidad de cinta (*Tape Speed*) y Delta Acumulado (CVD) por WebSocket.**
  * `ACT-01-T1:` Abre conexión WebSocket a `BTCUSDT` (`aggTrade` y `kline_1m`) únicamente mientras `CENTINELA_ACTIVO_ON` esté vigente.
  * `ACT-01-T2:` Calcula en memoria el velocímetro de cinta (*Tape Speed* en trades/segundo) y la pendiente de CVD en `1m`.
  * `ACT-01-T3:` Evalúa condiciones de entrada estrictamente al cierre de vela (`5m`/`1m`), solicita validación al `Escudo de Riesgo` y envía la tarjeta Pre-Trade a Telegram.

* **`[ACT-02]` Enrutar notas de voz previas hacia `Memoria` y vigilar la API *Read-Only* para conmutar a monitoreo en tiempo real en cuanto se abra un `Real Trade`.**
  * `ACT-02-T1:` Captura cualquier nota de voz o mensaje enviado por el trader tras emitirse una alerta Pre-Trade y lo vincula como `tesis_pre_trade` del setup actual.
  * `ACT-02-T2:` Sondea `GET /fapi/v2/positionRisk` (*Read-Only*); en el instante en que detecta `positionAmt != 0`, registra la apertura oficial del **`Real Trade`** y conmuta el proceso a monitoreo continuo en tiempo real.

* **`[ACT-03]` Auditar la posición viva detectando absorción contraria (esfuerzo sin avance), invalidación de OI/Taker y niveles dinámicos de *Trailing Stop* en `1R` y `2R`.**
  * `ACT-03-T1:` Dispara alerta inmediata de `ESFUERZO_SIN_AVANCE` si durante el `Real Trade` entra un pico de volumen *taker* a favor pero el precio no avanza por pared límite institucional contraria.
  * `ACT-03-T2:` Evalúa cada cierre de `5m` mientras dura el trade y envía alerta `TESIS_DEBILITADA` si `oi_btc` cae abruptamente o el flujo *taker* se voltea contra la posición.
  * `ACT-03-T3:` Calcula en vivo la excursión en múltiplos `R` y sugiere por Telegram mover el *Trailing Stop* a *breakeven* (+comisiones) al tocar `+1R` y detrás del último *swing* validado al alcanzar `+2R`.

* **`[ACT-04]` Registrar y dar seguimiento automático como `Paper Trades` a las señales válidas que decidas no ejecutar para comparar sistema vs. criterio discrecional.**
  * `ACT-04-T1:` Si pasan $N$ velas desde una tarjeta Pre-Trade aprobada sin apertura en Binance, reclasifica el evento como **`Paper Trade`**.
  * `ACT-04-T2:` Monitorea en segundo plano el recorrido del precio hasta que toque el `TP` o `SL` teórico de la tarjeta y guarda el resultado simulado en `Memoria`.

---

### Módulo 6: `Escudo de Riesgo` (Guardián Pre-Trade Dinámico)

* **`[ESC-01]` Calcular al cierre de vela el Stop-Loss dinámico según mechazos de los $K$ escenarios gemelos y la volatilidad vigente (Bollinger/ATR).**
  * `ESC-01-T1:` Toma al cierre de vela el nivel estructural de invalidación y le suma el percentil 85 de mechazos extraído de los $K$ escenarios gemelos del `Watcher`, escalado por el `ATR(14)` / `BBW` actual.

* **`[ESC-02]` Ajustar el riesgo por operación mediante Kelly Parcial según la tasa histórica del escenario y aplicar el Amortiguador de Racha (*Drawdown Damper*) recortando el riesgo a la mitad tras dos pérdidas seguidas.**
  * `ESC-02-T1:` Calcula la fracción de riesgo sugerida (acotada entre un piso y tu riesgo máximo por trade, ej. `0.25%` a `1.0%`) usando **Kelly Parcial** alimentado por el *win rate* y *payoff* de los $K$ escenarios gemelos.
  * `ESC-02-T2:` Consulta en SQLite el resultado de los últimos `Real Trades` y aplica automáticamente un recorte del `50%` al riesgo permitido si registra 2 pérdidas consecutivas (*Drawdown Damper*).

* **`[ESC-03]` Despejar lote, apalancamiento y expectativa neta descontando comisiones *taker*, *slippage* dinámico y costo de fondeo inminente (corte de 8h), verificando exposición correlacionada en la cuenta y respetando el candado de pérdida máxima diaria.**
  * `ESC-03-T1:` Consulta vía API *Read-Only* si existen posiciones abiertas en otros pares cripto correlacionados y reduce o veta el nuevo lote para no duplicar riesgo direccional.
  * `ESC-03-T2:` Calcula `Costo_Real = (2 * Fee_Taker) + Slippage_Esperado(Volatilidad) + Impacto_Funding_8h` (si faltan menos de 30 minutos para el cobro/pago de *funding*).
  * `ESC-03-T3:` Despeja tamaño exacto de posición en BTC/USDT y apalancamiento máximo seguro; veta la entrada (`VETADO_EV_NEGATIVO`) si el recorrido esperado hasta el próximo nodo de Volumen/Tiempo menos `Costo_Real` arroja esperanza matemática negativa.
  * `ESC-03-T4:` Verifica el PnL realizado del día en Binance y activa el **Candado Diario (*Circuit Breaker*)**, apagando las señales de entrada hasta el día siguiente si se alcanza la pérdida máxima diaria permitida.

---

### Módulo 7: `Abogado del Diablo` (Agente Contrarian — Prioridad Baja)

* **`[ABD-01]` Atacar cualquier setup Pre-Trade aprobado entregando en dos líneas los mayores riesgos presentes en los datos actuales contra tu entrada.**
  * `ABD-01-T1:` Intercepta el JSON compacto de las tarjetas Pre-Trade aprobadas en `5m` cuando el interruptor contrarian esté activo.
  * `ABD-01-T2:` Identifica las 2 métricas más débiles o peligrosas contra la operación (ej. cercanía a nodo de congestión en `12h`, *funding* adverso, pérdida de velocidad en cinta) y añade una advertencia directa de 2 líneas debajo de la tarjeta en Telegram.

---

### Módulo 8: `Memoria` (Bitácora Viva, Psicotrading, Estadísticas y PDF)

* **`[MEM-01]` Transcribir localmente con `faster-whisper` tus notas de voz (`Pre` y `Post`) y extraer biometría acústica local (`librosa`) para detectar velocidad, pausas y tensión vocal.**
  * `MEM-01-T1:` Descarga automáticamente las notas de voz `.ogg` de Telegram y las transcribe en local con `faster-whisper` sin consumir créditos de AWS Bedrock, clasificándolas en `Pre-Trade` o `Post-Trade`.
  * `MEM-01-T2:` Procesa el archivo de audio con `librosa` midiendo palabras por minuto, proporción de pausas, energía RMS y variabilidad tonal (*pitch*) para inferir marcadores objetivos de calma, duda, prisa o ansiedad.

* **`[MEM-02]` Consultar antes de operar la Memoria Episódica (RAG Local) para enviarte una línea con la lección de autopsias pasadas en contextos similares.**
  * `MEM-02-T1:` Busca en `memoria_trading.db` las operaciones pasadas cuyo vector de estado (`Watcher` + sesión + fase) sea más cercano al setup actual.
  * `MEM-02-T2:` Extrae la conclusión o error registrado en aquella ocasión y envía un recordatorio preventivo de 1 línea a Telegram junto a la tarjeta Pre-Trade.

* **`[MEM-03]` Guardar `Real Trades` y `Paper Trades` en SQLite, graficar la Curva de Equidad Doble/Triple (Real vs. Disciplinada vs. Paper) y ejecutar cada domingo el Cazador Semanal de Fugas (*Leak Finder*).**
  * `MEM-03-T1:` Diseña el esquema SQLite (`memoria_trading.db`) almacenando precios reales de Binance, SL calculado, lote, comisiones, `MAE`, `MFE`, sesión, transcripciones, biometría de voz y etiquetas emocionales.
  * `MEM-03-T2:` Calcula las métricas maestras (*Win Rate*, *Profit Factor*, *Expectancy en R*, *Max Drawdown*, *Eficiencia PnL/MFE*) y genera el gráfico de **Curva de Equidad Triple** (`Real` vs. `Disciplinada sin FOMO/vetos` vs. `Paper Trades`).
  * `MEM-03-T3:` Programa para cada domingo el reporte automático **Cazador Semanal de Fugas (*Leak Finder*)**, identificando tu peor sesión horaria, sesgo recurrente y porcentaje de ganancias devueltas al mercado.

* **`[MEM-04]` Compilar al cierre de cada operación un PDF imprimible con estadísticas acumuladas, capturas duales anotadas (con recorrido post-cierre, MAE y MFE), transcripción/biometría de voz y auditoría final por IA en Bedrock.**
  * `MEM-04-T1:` Congela al abrir el `Real Trade` la imagen macro (`12h` y `30m` con Bollinger y nodos Volumen/Tiempo).
  * `MEM-04-T2:` Espera 20 minutos tras el cierre de la operación para generar la gráfica de autopsia micro (`5m`/`1m`) marcando entrada exacta, línea de SL del Escudo, sombras `MAE`/`MFE`, punto de salida y qué hizo el precio después de cerrar.
  * `MEM-04-T3:` Envía un único payload JSON compacto (~2K–3K tokens) a Claude Sonnet 5.5 en Bedrock ("Entrenador Implacable") solicitando 3 puntos: *(1) Cumplimiento estructural/riesgo, (2) Diagnóstico cognitivo/acústico de tus notas de voz, y (3) Un concepto puntual a estudiar*.
  * `MEM-04-T4:` Maqueta y exporta el documento **PDF imprimible** completo (WeasyPrint / ReportLab) y lo envía automáticamente a tu chat de Telegram y carpeta local de archivo.

---

### Módulo 9: `Simulador` (Laboratorio de Backtesting Acotado a BTC)

* **`[SIM-01]` Validar reglas de los Centinelas y parámetros del `Calibrador` fuera de muestra (*out-of-sample*) exclusivamente sobre `BTCUSDT` (`1m`/`5m` entradas, `30m`/`12h` contexto) incluyendo simulaciones Monte Carlo de *drawdown*.**
  * `SIM-01-T1:` Construye el arnés de backtesting exclusivo para `BTCUSDT` reutilizando exactamente las mismas funciones deterministas de Python de `Watcher`, `Centinelas` y `Escudo de Riesgo` (cero duplicación de lógica).
  * `SIM-01-T2:` Ejecuta validación *Walk-Forward* fuera de muestra descontando comisiones *taker*, *funding* histórico y *slippage* variable.
  * `SIM-01-T3:` Corre 1,000 permutaciones Monte Carlo sobre la curva de trades simulados para verificar que el *Max Drawdown* del percentil 95 respete tus límites antes de aprobar cambios del `Calibrador`.


## 3. Backlog de Exploración Futura (Post-Fase 5)

* **Microestructura Extendida:** Divergencia Inter-Mercado (`SMT` BTC vs. ETH/SOL), Prima Spot vs. Perpetuo (*Basis*) y Profundidad de Libro (*Order Book* L2).
* **Ecosistema Open-Source Avanzado:** Evaluación de motor *event-driven* con **NautilusTrader**, optimización ML inspirada en **FreqAI / Optuna**, debate multi-agente estilo **TradingAgents** y validadores numéricos tipo **Scout CLI**.
