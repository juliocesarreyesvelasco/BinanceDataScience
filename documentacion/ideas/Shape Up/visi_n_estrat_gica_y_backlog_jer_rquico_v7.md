# Arquitectura Maestra y Backlog Jerárquico — Sistema Q-DSS (`TradingBitcoin`)

> **Jerarquía del documento:** `Actor / Módulo` $\rightarrow$ `Funcionalidad [ID]` $\rightarrow$ `Tarea Atomizada (ID-TX)`  
> **Activo Objetivo:** `BTCUSDT` (`1m` y `5m` ejecución táctica | `15m`/`30m` y `12h` contexto estructural)

---

## 1. Desglose Maestro por Actor, Funcionalidad y Tarea

### Actor 0.A: Infraestructura, Costos y Conexiones (`Base Operativa`)

* **`[INF-01]` Configurar OpenCode con Amazon Ergo 1.0 en AWS Bedrock como entorno local de desarrollo utilizando los $100 USD de crédito.**
  * `INF-01-T1:` Respalda cualquier configuración previa en `~/.config/opencode/opencode.json.bak` y elimina proveedores antiguos.
  * `INF-01-T2:` Genera una API Key de larga duración dentro del proyecto dedicado en AWS Bedrock y expórtala como `AWS_BEARER_TOKEN_BEDROCK` en `~/.bashrc`.
  * `INF-01-T3:` Configura `~/.config/opencode/opencode.json` apuntando exclusivamente a `bedrock-runtime/global.amazon.ergo-1.0` y valida respuesta en terminal.

* **`[INF-02]` Restringir las llamadas de Python hacia AWS Bedrock (Claude Sonnet 5.5) a eventos puntuales: anomalías estructurales, `Abogado del Diablo` y auditoría post-trade en `Memoria`.**
  * `INF-02-T1:` Crea el módulo `bedrock_client.py` utilizando la API unificada `Converse` de AWS Bedrock para invocar a Claude Sonnet 5.5.
  * `INF-02-T2:` Implementa un contador local de tokens de entrada/salida y costo estimado por llamada en `logs/bedrock_usage.csv` para vigilar el saldo de $100 USD.
  * `INF-02-T3:` Establece un *circuit breaker* de presupuesto diario de tokens para impedir bucles accidentales hacia el LLM.

* **`[INF-03]` Ejecutar limpieza, indicadores, deltas y analogías históricas en Python determinista local, sin llamadas recurrentes al LLM cada 5 minutos.**
  * `INF-03-T1:` Estructura el paquete local `quant_engine/` separando estrictamente cálculo numérico (`pandas`/`numpy`) de la capa de síntesis con IA.
  * `INF-03-T2:` Garantiza que todos los procesos de monitoreo periódico (`1m`, `5m`, `30m`, `12h`) corran 100% en CPU local sin dependencia de Bedrock.

* **`[INF-04]` Centralizar alertas, imágenes PNG, comandos bajo demanda y notas de voz en el bot de Telegram.**
  * `INF-04-T1:` Implementa el servicio asíncrono de Telegram con soporte para envío de tarjetas Markdown, imágenes PNG y documentos PDF.
  * `INF-04-T2:` Habilita comandos bajo demanda (`/estado`, `/panorama`, `/riesgo`, `/pausa`) y el receptor automático de notas de voz `.ogg`.

* **`[INF-05]` Conectar API Key Read-Only de Binance Futures para detectar apertura manual de posiciones, monitorear operaciones vivas y registrar cierres sin permisos de ejecución.**
  * `INF-05-T1:` Configura `BINANCE_READONLY_KEY` y `BINANCE_READONLY_SECRET` en `.env`.
  * `INF-05-T2:` Crea un validador de seguridad al arranque que consulte los permisos de la clave y aborte si detecta permisos de trading o retiro habilitados.

---

### Actor 0.B: Motor de Datos y Panorama Visual (`Ingesta`)

* **`[DAT-01]` Mantener el análisis de noticias macro discrecionales fuera del sistema bajo criterio directo del trader.**
  * `DAT-01-T1:` Excluye cualquier scraper de noticias, RSS o lectura de redes sociales del pipeline de datos.
  * `DAT-01-T2:` Habilita un campo opcional de texto/voz manual en Telegram por si el trader desea etiquetar una narrativa macro del día en la bitácora.

* **`[DAT-02]` Enfocar la operativa actual en `BTCUSDT`, descargando `klines` de `1m` y `5m` para entradas de *scalping*, y de `30m` y `12h` para contexto estructural.**
  * `DAT-02-T1:` Ajusta el orquestador para priorizar `BTCUSDT` sin romper la compatibilidad de almacenamiento existente.
  * `DAT-02-T2:` Adapta `fetcher_02.py` para descargar velas de `30m` (contexto) y `1m` (bajo demanda cuando el `Centinela Activo` esté despierto) sin alterar los maestros históricos de `5m`, `15m` y `12h`.

* **`[DAT-03]` Conservar la ingesta de microestructura y sentimiento (18 columnas) en `15m` y `5m`.**
  * `DAT-03-T1:` Mantiene intacta la proyección limpia de 18 columnas en `outputs/btcusdt/` excluyendo velas en formación o sin datos `taker`.

* **`[DAT-04]` Calcular en cada corte `oi_btc`, `taker_sell_quote`, `delta_usd`, `taker_buy_pct`, `ticket_promedio_usd`, correlación $\rho(P, R_w)$ y clasificación de las 4 fases (*Acumulación, Markup, Distribución, Purga*).**
  * `DAT-04-T1:` Implementa el cálculo vectorizado de `oi_btc = oi_value_usd / close`, `taker_sell_quote`, `delta_usd`, `taker_buy_pct` y `ticket_promedio_usd = quote_asset_volume / number_of_trades`.
  * `DAT-04-T2:` Calcula la correlación móvil de Pearson $\rho(P, R_w)$ entre precio y `top_positions_ratio` junto con las tasas de cambio $\Delta$.
  * `DAT-04-T3:` Programa el clasificador determinista de las 4 fases del ciclo institucional (*Fase 1 Acumulación, Fase 2 Markup, Fase 3 Distribución, Fase 4 Purga*).

* **`[DAT-05]` Utilizar Bandas de Bollinger en `30m` y `12h` como zonas clave de referencia estructural y enviar capturas PNG automáticas a Telegram.**
  * `DAT-05-T1:` Calcula Bandas de Bollinger estándar (`periodo=20, std=2`) extrayendo banda superior, media, inferior, ancho `BBW` y ubicación porcentual `%B` en `30m` y `12h`.
  * `DAT-05-T2:` Crea el generador gráfico base (`mplfinance`/`matplotlib`) para renderizar velas y Bandas de Bollinger en archivos PNG ligeros sin requerir entorno X11.

---

### Módulo 1: `Médico` (*Watchdog* de Integridad y Reloj)

* **`[MED-01]` Auditar en segundo plano sincronización de reloj NTP, continuidad de velas, ausencia de datos congelados, latencia de WebSockets y límites HTTP de Binance, pausando alertas si detecta corrupción de datos.**
  * `MED-01-T1:` Verifica al inicio y cada 15 minutos el desfase del reloj local contra `/fapi/v1/time` y lanza alerta si supera `500 ms`.
  * `MED-01-T2:` Escanea los snapshots entrantes buscando saltos de `timestamp`, valores `NaN` en volumen *taker* o precios `close` idénticos consecutivos por congelamiento.
  * `MED-01-T3:` Registra las cabeceras `X-MBX-USED-WEIGHT` de Binance y la latencia del WebSocket, activando enfriamiento preventivo antes de provocar un bloqueo HTTP `418`/`429`.
  * `MED-01-T4:` Congela automáticamente la emisión de tarjetas Pre-Trade y notifica a Telegram si falla cualquier control de integridad.

---

### Módulo 2: `Calibrador` (Gestor de Deriva de Régimen)

* **`[CAL-01]` Recalcular de forma programada (semanal o mensual) los percentiles móviles de volatilidad, longitud de mechas y *Z-Scores* de actores para adaptar umbrales sin caer en sobreajuste diario.**
  * `CAL-01-T1:` Programa una rutina semanal que lea las ventanas móviles de los últimos 28 y 90 días de `BTCUSDT` en `5m`, `15m`, `30m` y `12h`.
  * `CAL-01-T2:` Calcula medias y desviaciones estándar móviles de `top_positions_ratio`, `global_ls_ratio` y `top_accounts_ratio` para actualizar sus umbrales *Z-Score*.
  * `CAL-01-T3:` Recalcula tablas de percentiles (`P25`, `P50`, `P85`, `P90`) de ancho de Bollinger (`BBW`), `ATR(14)` y longitud porcentual de mechas segmentadas por sesión horaria.
  * `CAL-01-T4:` Exporta los parámetros vigentes en `config/parametros_calibrados.json` conservando copias versionadas por fecha para auditoría.

---

### Módulo 3: `Watcher` (Contextualizador e Historiador)

* **`[WAT-01]` Identificar hora local, sesión activa (`Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde`, `Fin de Semana`) y ventanas de anuncios de tasas de interés (FOMC/bancos centrales).**
  * `WAT-01-T1:` Clasifica el timestamp actual (`America/Mexico_City`) en una de las 5 ventanas de liquidez (`Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde`, `Fin de Semana`).
  * `WAT-01-T2:` Lee el catálogo estático `config/eventos_tasas.json` (exclusivamente decisiones de tasas de interés FOMC/Fed) y activa `MODO_ESCUDO_TASAS` desde 15 minutos antes hasta 30 minutos después del anuncio.

* **`[WAT-02]` Ejecutar el Motor de Analogías Históricas sobre 3 años de datos para hallar los $K$ escenarios pasados más similares y extraer promedios reales de expansión, contracción y mechazos.**
  * `WAT-02-T1:` Construye el vector normalizado del estado presente (`BBW`, `%B`, `ΔOI_BTC`, diferencial *Z-Score* Ballenas-Retail, Hurst y Sesión activa).
  * `WAT-02-T2:` Busca por distancia estadística sobre el dataset histórico de 3 años los $K$ episodios pasados más similares (ej. top 25 a 100 escenarios gemelos).
  * `WAT-02-T3:` Calcula qué sucedió en las siguientes 4 a 12 velas de esos $K$ escenarios gemelos: probabilidad de expansión vs. contracción, rango medio en `%`, tasa de continuación y percentil 85 de mechazos.

* **`[WAT-03]` Calcular el Índice de Eficiencia Direccional (Hurst / Kaufman) para clasificar si el mercado opera en tendencia limpia o en rango lateral antes de habilitar rupturas.**
  * `WAT-03-T1:` Implementa el cálculo del exponente de Hurst y del *Efficiency Ratio* (Kaufman) sobre `30m` y `15m`.
  * `WAT-03-T2:` Etiqueta el régimen presente como `TENDENCIA_LIMPIA` (favorece rupturas/*Walking the Bands*) o `RANGO_CHOP` (favorece reversión a la media en extremos de Bollinger).

* **`[WAT-04]` Validar estadísticamente en el histórico el impacto de los cortes de *Funding Rate* y el barrido de máximos/mínimos de sesión (`PDH/PDL`, Asia, Londres) antes de activar sus alertas en producción.**
  * `WAT-04-T1:` Ejecuta un script de prueba estadística sobre 3 años de `5m` midiendo volatilidad y mechazos en `[-15m, +15m]` alrededor de los pagos de *Funding* (02:00, 10:00, 18:00 CDMX); integra la alerta solo si $p < 0.05$.
  * `WAT-04-T2:` Ejecuta un script estadístico sobre máximos y mínimos de sesiones previas (`PDH/PDL`, Asia y Londres) midiendo frecuencia de barrido (*stop-hunt*) y reversión; activa su trazado operativo solo si demuestra ventaja estadística.

---

### Módulo 4: `Centinela Pasivo` (Estratega Macro/Estructura)

* **`[PAS-01]` Vigilar fases institucionales con Z-Score móvil de 28 días sobre ballenas y retail, junto con la ubicación `%B` de Bollinger en `15m`/`30m` y `12h`.**
  * `PAS-01-T1:` Evalúa `top_positions_ratio` y `global_ls_ratio` contra los *Z-Scores* móviles del `Calibrador` para determinar acumulación o distribución institucional adaptada al régimen actual.
  * `PAS-01-T2:` Cruza la fase institucional con la posición `%B` en `12h` y `30m` para definir la dirección permitida (`SOLO_LONG`, `SOLO_SHORT`, `NEUTRAL_ESPERA`).

* **`[PAS-02]` Construir el Perfil Cuadridimensional (Precio, Volumen, Liquidez y Tiempo) agrupando volumen (VPVR) y tiempo de permanencia (conteo de velas/TPO) por nivel de precio para ubicar nodos de congestión y vacíos de desplazamiento rápido.**
  * `PAS-02-T1:` Discretiza el rango de precios de `30m` y `12h` en *bins* para acumular volumen transado (VPVR) y número de velas estacionadas por nivel (dimensión Tiempo / TPO).
  * `PAS-02-T2:` Cruza los nodos de Volumen+Tiempo con variaciones de `oi_btc` para etiquetar zonas como `NODO_CONGESTION` (freno/soporte/resistencia) o `VACIO_LIQUIDEZ` (desplazamiento rápido).

* **`[PAS-03]` Evaluar compresión y expansión de Bollinger frente a los escenarios del `Watcher` para encender o apagar al `Centinela Activo` y conmutar la ingesta a `5m`.**
  * `PAS-03-T1:` Mide `BBW` y su pendiente `ΔBBW` en `30m` y `12h` para detectar compresión extrema (*Squeeze*) o inicio/agotamiento de expansión, contrastándolos con los $K$ escenarios del `Watcher` y el régimen de Hurst.
  * `PAS-03-T2:` Cambia el estado operativo a `CENTINELA_ACTIVO_ON` y acelera el ciclo de ingesta a cada `5m` cuando se abre una ventana estadísticamente favorable; lo apaga cuando la estructura vuelve a zona muerta.

* **`[PAS-04]` Enviar la postal visual "Anti-Túnel" (`12h` + `30m`) bloqueando entradas contra soporte/resistencia mayor y señalando excepciones por anomalía esfuerzo/volumen (vela amplia sin volumen con riesgo de liquidación).**
  * `PAS-04-T1:` Bloquea por regla general compras con `%B > 0.90` y ventas en corto con `%B < 0.10` en `30m`/`12h`.
  * `PAS-04-T2:` Programa el detector Wyckoff de anomalía Esfuerzo vs. Resultado: si el precio ataca una banda exterior con vela de gran rango pero bajo volumen relativo y divergencia de ballenas ($\rho(P, R_w) < -0.5$), activa la etiqueta `EXCEPCION_TRAMPA_LIQUIDACION`.
  * `PAS-04-T3:` Renderiza y envía a Telegram la postal PNG dual (`12h` izquierda, `30m` derecha) con Bandas de Bollinger, perfil Volumen/Tiempo lateral, curva *Z-Score* de Ballenas y cintillo superior con el veredicto estructural.

---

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

---

## 2. Mapa de Asignación por Fases de Construcción (Pitch Incremental)

Ordenado de **menor a mayor carga cognitiva y supervisión humana**:

1. **Fase 1 — MVP Cimientos y Circuito Visual (Automatización Base):**
   * `[INF-01]`, `[INF-03]`, `[INF-04]` (texto/PNG base), `[DAT-01..05]`, `[MED-01]`, `[PAS-04]` (versión inicial con Bollinger `12h`/`30m` y derivadas clave).
2. **Fase 2 — Ejecución Táctica y Conexión en Vivo (Loop Read-Only):**
   * `[INF-05]`, `[ACT-01]`, `[ACT-02]` (detección Read-Only), `[ACT-03]`, `[ESC-01]` (SL base + lote por *Max Drawdown*).
3. **Fase 3 — Escudo Dinámico, Historia y Perfil 4D (Calibración Estadística):**
   * `[WAT-01..04]`, `[PAS-01..03]`, `[ESC-03]` (costos dinámicos, fondeo, candado diario).
4. **Fase 4 — Memoria, Psicotrading por Voz y Auditoría PDF (Interacción Humana):**
   * `[INF-02]`, `[MEM-01..04]` (notas de voz locales, RAG episódico, autopsia diferida MAE/MFE, entrenador Bedrock y PDF imprimible).
5. **Fase 5 — Madurez Cuantitativa y Laboratorio (Supervisión Estratégica):**
   * `[CAL-01]`, `[ESC-02]` (Kelly parcial + *Drawdown Damper*), `[ACT-04]` (`Paper Trades`), `[ABD-01]` (`Abogado del Diablo`), `[MEM-01-T2]` (biometría con `librosa`) y `[SIM-01]` (`Simulador` Walk-Forward + Monte Carlo).

---

## 3. Backlog de Exploración Futura (Post-Fase 5)

* **Microestructura Extendida:** Divergencia Inter-Mercado (`SMT` BTC vs. ETH/SOL), Prima Spot vs. Perpetuo (*Basis*) y Profundidad de Libro (*Order Book* L2).
* **Ecosistema Open-Source Avanzado:** Evaluación de motor *event-driven* con **NautilusTrader**, optimización ML inspirada en **FreqAI / Optuna**, debate multi-agente estilo **TradingAgents** y validadores numéricos tipo **Scout CLI**.