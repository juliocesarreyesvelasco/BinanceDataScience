## 1. Inventario Completo de tus Requerimientos

* **Infraestructura, Costos y Conexiones (Base Operativa)**
* `[INF-01]` Configurar **OpenCode** apuntando a **Amazon Ergo 1.0** en AWS Bedrock como entorno de desarrollo para construir el sistema consumiendo los $100 USD de crédito.
* `[INF-02]` Implementar cliente Python hacia **AWS Bedrock** (ej. Claude Sonnet 5.5) restringido exclusivamente a eventos de alto valor (anomalías estructurales y auditoría post-trade en **Memoria**).
* `[INF-03]` Mantener el cálculo matemático, limpieza, deltas y analogías históricas en **Python local**, con calibración periódica (semanal/mensual) sin invocar al LLM cada 5 minutos.
* `[INF-04]` Centralizar toda la comunicación bidireccional (alertas, gráficos PNG, comandos *on-demand* y recepción de notas de voz) en un bot de **Telegram**.
* `[INF-05]` Conectar **API Key Read-Only** de Binance Futures para detectar apertura manual de posiciones, dar seguimiento en vivo y registrar el cierre exacto sin permisos de ejecución.


* **Motor de Datos y Panorama Visual (`Ingesta`)**
* `[DAT-01]` Delegar noticias macro discrecionales al criterio externo del trader; el sistema no consumirá feeds de prensa en vivo.
* `[DAT-02]` Habilitar ingesta de `klines` (precio/volumen) en `1m` y `5m` para *scalping*, `30m` para entradas estructurales y `12h` para panorama mayor.
* `[DAT-03]` Mantener ingesta de sentimiento/microestructura (18 columnas) en `15m` (estructura institucional) y `5m` (foco táctico).
* `[DAT-04]` Calcular en cada corte las derivadas obligatorias: `oi_btc = oi_value_usd / close`, `taker_sell_quote`, `delta_usd`, `taker_buy_pct`, `ticket_promedio_usd`, correlación $\rho(P, R_w)$ y clasificación en las 4 fases (*Acumulación, Markup, Distribución, Purga*).
* `[DAT-05]` Calcular **Bandas de Bollinger** en `30m` y `12h` como únicas zonas clave de referencia estructural y renderizar capturas PNG automáticas hacia Telegram.
* `[DAT-06]` Dejar fuera de este ciclo la profundidad de libro (*Order Book* L2), infiriendo liquidez mediante máximos/mínimos previos, OI y flujo *taker*.


* **Módulo 1: `Watcher` (Contextualizador e Historiador)**
* `[WAT-01]` Detectar automáticamente hora local, sesión activa (`Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde`, `Fin de Semana`) y proximidad a decisiones de **tasas de interés** (FOMC/Fed), descartando datos secundarios de empleo o industria.
* `[WAT-02]` Construir un **Motor de Analogías Históricas** que compare el vector del mercado actual contra los 3 años de historia local para encontrar los $N$ escenarios pasados más similares (4, 5 o hasta 100 casos) y extraer sus promedios reales de expansión, contracción y mechazos.
* `[WAT-03]` Ejecutar un estudio estadístico previo sobre el histórico de 3 años para verificar si los cortes de pago de *Funding Rate* (02:00, 10:00, 18:00 CDMX) realmente provocan sacudidas significativas; integrar la alerta solo si los datos lo demuestran.


* **Módulo 2: `Centinela Pasivo` (Estratega Macro/Estructura)**
* `[PAS-01]` Vigilar continuamente fases institucionales y ubicación del precio respecto a las Bandas de Bollinger en `15m`/`30m` y `12h`, pre-digiriendo toda la matemática antes de cualquier envío.
* `[PAS-02]` Evaluar tanto **compresión** como **expansión** de Bollinger contrastadas con los escenarios históricos entregados por el **Watcher**.
* `[PAS-03]` Encender o apagar automáticamente al **Centinela Activo**, conmutando la frecuencia de descarga del pipeline a cada `5m` mientras la ventana operativa esté abierta.
* `[PAS-04]` Enviar la postal visual "Anti-Túnel" (`12h` + `30m` con Bollinger y curva de Ballenas) advirtiendo prohibiciones de *short* en soporte o *long* en resistencia, y señalando excepciones por anomalía (ej. vela gigante hacia resistencia sin volumen con alta probabilidad de liquidación/reversión).


* **Módulo 3: `Centinela Activo` (Ejecutor Táctico y Monitor en Vivo)**
* `[ACT-01]` Operar únicamente cuando el **Centinela Pasivo** lo despierte, buscando gatillos (*triggers*) en `5m` y `1m` al cierre de vela para alertar que se acerca una operación.
* `[ACT-02]` Recibir y enrutar hacia **Memoria** tus notas de voz/texto previas al trade en Telegram (qué ves en el gráfico y por qué decides entrar o abstenerte).
* `[ACT-03]` Vigilar en bucle la API *Read-Only* de Binance esperando tu entrada manual y, en el instante en que detecte una posición abierta, **conmutar el proceso a monitoreo en tiempo real**.
* `[ACT-04]` Auditar en tiempo real la vigencia de la tesis mientras la operación esté abierta (alertando cierre anticipado, *Take Profit*, *Stop-Loss* o invalidación por caída súbita de OI / flujo *taker*).


* **Módulo 4: `Escudo de Riesgo` (Guardián Pre-Trade Dinámico)**
* `[ESC-01]` Correr en paralelo al **Centinela Activo** ejecutando sus cálculos estrictamente **al cierre de vela** antes de entrar al mercado.
* `[ESC-02]` Calcular un **Stop-Loss dinámico** adaptado a la volatilidad vigente combinando la distribución de mechas de los escenarios análogos del **Watcher** con el ancho actual de Bollinger/ATR.
* `[ESC-03]` Despejar tamaño exacto de lote, apalancamiento máximo seguro y costo de comisiones (*taker* + *slippage* variable según contexto) respetando tu *Max Drawdown*, bloqueando la señal si el rango disponible es insuficiente o si se activa el candado de pérdida máxima diaria.


* **Módulo 5: `Memoria` (Bitácora Viva, Psicotrading, Estadísticas y PDF)**
* `[MEM-01]` Descargar notas de voz de Telegram (`Pre-Trade` y `Post-Trade`) y transcribirlas localmente a texto con `faster-whisper` sin consumir tokens de AWS.
* `[MEM-02]` Persistir en base de datos local (SQLite) el ciclo completo de cada operación y recalcular estadísticas acumuladas de tu trading (*Win Rate*, *Profit Factor*, *Expectancy*, *Max Drawdown*, MAE/MFE, comisiones acumuladas y desempeño por sesión/estado mental).
* `[MEM-03]` Compilar al cierre de cada operación un **PDF imprimible** con tus estadísticas en portada, capturas gráficas duales anotadas, transcripción de voz y la **auditoría final de IA** vía Bedrock con *feedback* crítico de estudio.





---

## 2. Refinamiento de Ideas por Módulo (Propuestas para cerrar el *Shaping*)

Aquí tienes las ideas aprobadas ya ajustadas a tus correcciones, atomizadas en subtareas técnicas concretas para construir sin ambigüedad:

### A. Refinamiento y Atomización de **`Watcher` (Contexto e Historia)**

* **Semáforo de Liquidez por Sesión**
* `WAT-A1:` Mapear el timestamp actual a las 5 ventanas operativas (`Asia`, `Londres`, `Solape Londres-NY`, `NY Tarde`, `Fin de Semana`) en hora CDMX.
* `WAT-A2:` Adjuntar la etiqueta de sesión al vector de contexto para ponderar rupturas vs. falsos rompimientos (*fakeouts*).


* **Calendario Exclusivo de Tasas de Interés**
* `WAT-B1:` Crear archivo ligero `eventos_tasas.json` únicamente con fechas y horas de anuncios de tasas de interés (FOMC / Fed y bancos centrales mayores), ignorando NFP, empleo o industria.
* `WAT-B2:` Activar bandera `MODO_ESCUDO_TASAS` 15 minutos antes y hasta 30 minutos después del anuncio para advertir volatilidad errática de *spreads*.


* **Termómetro por Analogía Histórica (*Pattern Matching* de 3 años)**
* `WAT-C1:` Definir el "Vector de Estado Presente" en `30m`/`15m` con 5 variables normalizadas: *(1) Ancho de Bollinger (`BBW`), (2) Ubicación `%B`, (3) Cambio de OI en BTC (`ΔOI`), (4) Divergencia Ballenas vs. Retail (`R_w - R_m`), y (5) Sesión horaria*.
* `WAT-C2:` Buscar en el dataset histórico consolidado los $K$ episodios pasados más cercanos (ej. top 25 a 100 vecinos por distancia estadística) y calcular qué ocurrió en las siguientes 4 a 12 velas: **rango promedio en %, probabilidad de expansión vs. contracción y percentil 85 de mechazos en esos episodios gemelos**.


* **Experimento Estadístico de Ventana de Funding (Validación previa)**
* `WAT-D1:` Correr un script único de validación sobre tus 3 años de `dataset_analisis_5m.csv` comparando la volatilidad y mechazos en la ventana `[-15m, +15m]` alrededor de las 02:00, 10:00 y 18:00 CDMX frente al resto del día (segmentado por funding extremo vs. neutro).
* `WAT-D2:` Regla de corte: si la diferencia estadística no es significativa ($p \ge 0.05$ o diferencia de rango despreciable), **se descarta la alerta** del código productivo; si sí existe sacudida demostrable, se integra solo para esos umbrales de funding.





### B. Refinamiento y Atomización de **`Centinela Pasivo` (`15m`/`30m` y `12h` + Bollinger)**

* **Detector Dinámico de Contracción y Expansión de Bollinger**
* `PAS-A1:` Medir `BBW` (ancho de banda) y su pendiente (`ΔBBW`) en `30m` y `12h` para detectar tanto **compresión extrema (*Squeeze*)** previa al disparo como **expansión activa (*Walking the Bands*)** o agotamiento de expansión.
* `PAS-A2:` Cruzar la lectura actual con los $K$ escenarios gemelos del **Watcher**: despertar al **Centinela Activo** cuando la probabilidad histórica de movimiento direccional supere el umbral operativo y cambiar el timer de ingesta a `5m`.


* **Mapa `%B` Multi-Timeframe y Regla de Excepción por Anomalía Volumen/Vela**
* `PAS-B1:` Bloquear por defecto señales *Long* cuando `%B` en `12h` o `30m` esté en techo (`> 0.90`) y bloquear *Short* cuando esté en piso (`< 0.10`).
* `PAS-B2:` Programar el **Detector de Anomalía Esfuerzo vs. Resultado (Ley de Wyckoff)**: si el precio se acerca a banda/resistencia con una **vela de cuerpo grande (`rango_hl_pct` alto), pero volumen relativo bajo y divergencia de OI/Ballenas**, marcar explícitamente `EXCEPCIÓN DE AGOTAMIENTO / TRAMPA DE LIQUIDACIÓN` (autorizando buscar giro/reversión o bloqueando compras por FOMO).


* **Postal Visual "Anti-Túnel" Refinada**
* `PAS-C1:` Generar un PNG dual (`12h` izquierda, `30m` derecha) con velas, Bandas de Bollinger sombreadas, sub-panel de `top_positions_ratio` vs `global_ls_ratio` y un cintillo superior de diagnóstico rápido: `SESGO PERMITIDO | ZONA %B | ALERTA DE ESFUERZO/VOLUMEN`.


* **Detector de Divergencia Institucional en Banda Exterior**
* `PAS-D1:` Disparar alerta prioritaria cuando `high >= BB_upper` o `low <= BB_lower` en `15m`/`30m` coincida con correlación negativa $\rho(P, R_w) < -0.5$.





### C. Refinamiento y Atomización de **`Centinela Activo` + `Escudo de Riesgo` (`1m`/`5m`)**

* **Tarjeta Pre-Trade al Cierre de Vela**
* `ACT-A1:` Evaluar condiciones únicamente al cierre confirmado de vela (`5m`/`1m`) y enviar tarjeta accionable a Telegram con: `Dirección | Precio Cierre | SL Dinámico (Basado en K escenarios gemelos) | Lote BTC/USDT | Apalancamiento Sugerido | Costo Total Estimado | TP Mínimo Dinámico`.


* **Filtro Anti-Comisiones Contextual (*Dynamic Cost Blocker*)**
* `ESC-B1:` Sustituir el multiplicador fijo ("3x fees") por una ecuación variable según el contexto del **Watcher**: estimar `Costo_Real = 2 * Fee_Taker + Slippage_Esperado(Volatilidad_Actual)` y exigir que la **ganancia esperada promedio de los $K$ escenarios históricos similares** hasta la banda opuesta/objetivo cubra holgadamente el `Costo_Real` y mantenga una esperanza matemática positiva ($EV > 0$). Si no da, etiquetar `VETADO POR EXPECTATIVA NETA NEGATIVA`.


* **Conmutador a Tiempo Real y Vigilante de Tesis Viva (*Read-Only*)**
* `ACT-C1:` Mantener sondeo ligero sobre `GET /fapi/v2/positionRisk` (Read-Only) mientras el Centinela Activo está despierto; al detectar `positionAmt != 0`, cambiar automáticamente el estado del sistema a **`MODO_POSICION_ABIERTA` (Tiempo Real)** y conectar stream WebSocket de precio/volumen agresor (`aggTrade` / `kline_1m`).
* `ACT-C2:` Monitorear en tiempo real excursión del precio (MAE/MFE), proximidad a zonas de Bollinger y cierres de `5m` de OI/Taker, emitiendo alerta inmediata a Telegram si el flujo institucional se voltea en contra de tu posición abierta.


* **Candado Diario (*Circuit Breaker*)**
* `ESC-D1:` Consultar el PnL realizado del día vía Read-Only y, al tocar el límite diario de pérdida o racha máxima de SLs, hibernar al **Centinela Activo** hasta el corte del día siguiente.





### D. Refinamiento y Atomización de **`Memoria` (Bitácora, Estadísticas y PDF)**

* **Pipeline Local de Voz en 2 Tiempos (`Pre` y `Post`)**
* `MEM-A1:` Capturar notas de voz `.ogg` desde Telegram, convertirlas localmente con `faster-whisper` y vincularlas por ID de operación (`tesis_pre_trade` antes/durante la apertura; `autopsia_post_trade` al detectar `positionAmt == 0`).


* **Captura Dual Avanzada y Reconstrucción Visual Post-Trade en el PDF**
* `MEM-B1:` **Panel Izquierdo (El Bosque al Entrar):** Foto congelada de `12h` y `30m` con Bandas de Bollinger y ratio de Ballenas en el minuto exacto en que abriste la operación (para auditar si entraste contra resistencia/soporte mayor).
* `MEM-B2:` **Panel Derecho (La Autopsia Micro en `5m`/`1m`):** Gráfico que abarca desde 20 velas antes de tu entrada hasta **15–30 minutos después de tu cierre** (captura diferida o actualización rápida), dibujando: marcador exacto de entrada, línea punteada de tu SL calculado por el Escudo, sombra de **MAE** (peor dolor sufrido), sombra de **MFE** (máxima ganancia alcanzada), marcador de salida real y qué hizo el precio justo después de que saliste (para evidenciar salidas prematuras por miedo o SLs bien ejecutados).


* **Motor Estadístico Acumulado en SQLite**
* `MEM-C1:` Guardar cada trade cerrado en `memoria_trading.db` y generar la tabla de portada del PDF con: *Win Rate*, *Profit Factor*, *Expectancy en R*, *Drawdown actual vs. Máximo*, *Eficiencia de Captura (PnL Real / MFE)*, *Comisiones acumuladas* y matriz de rendimiento por sesión horaria y estado mental.


* **Auditoría de "Entrenador Implacable" en Bedrock y Renderizado PDF**
* `MEM-D1:` Enviar un único payload JSON compacto (~2K–3K tokens) a Bedrock al cerrar el trade (métricas de entrada/salida, contexto `12h`/`30m`, MAE/MFE y tus transcripciones de voz) para obtener las 3 secciones críticas *(Disciplina estructural, Sesgo psicológico detectado, Tema puntual a estudiar)* y maquetar todo en un PDF limpio listo para imprimir o archivar (WeasyPrint / ReportLab).





---

Con esta atomización, el **Shaping** está completo, cerrado y libre de cabos sueltos. El siguiente paso natural en *Shape Up* es redactar el **Pitch de Construcción (Fases / Rebanadas Verticales)**: definir en qué orden exacto conectamos estos bloques (`[WAT]` $\rightarrow$ `[PAS]` $\rightarrow$ `[ACT/ESC]` $\rightarrow$ `[MEM]`) para que tengas valor funcionando desde la primera semana con **OpenCode + Ergo 1.0**. ¿Pasamos a armar ese plan de construcción por etapas (Pitch)?
