## 1. Nuevas Ideas de Expansión por Actor (Una línea por idea)

### `Watcher` (Contextualizador e Historiador)

* **Divergencia Inter-Mercado (SMT):** Contrastar BTC contra ETH y SOL para detectar debilidad oculta cuando BTC marca un nuevo extremo y las altcoins líderes no lo acompañan.
* **Prima Spot vs. Perpetuo (*Basis*):** Medir el diferencial entre el precio Spot y el Futuro Perpetuo para distinguir subidas impulsadas por compras reales al contado frente a puro apalancamiento especulativo.
* **Mapa de Liquidez de Sesiones (*PDH/PDL*):** Marcar automáticamente los máximos y mínimos de Asia, Londres y el día previo como imanes probables de barrido de *stops*.
* **Detector de Brechas CME (*CME Gaps*):** Registrar los huecos de fin de semana del futuro de Bitcoin en CME como zonas magnéticas de reversión o desaceleración intradía.
* **Índice de Eficiencia Direccional (Hurst / Kaufman):** Clasificar matemáticamente si el mercado actual está en régimen de tendencia limpia o de serrucho lateral antes de habilitar rupturas.

### `Centinela Pasivo` (Estratega Macro/Estructura)

* **Z-Score Móvil de Actores:** Reemplazar umbrales estáticos por desviaciones estándar móviles de 28 días sobre ballenas y retail para adaptarse a cambios graduales de liquidez.
* **VWAP Anclado a Eventos Clímax:** Trazar automáticamente el VWAP desde la última vela de capitulación o techo estructural en `12h`/`30m` para ubicar el precio promedio defendido por manos fuertes.
* **Perfil de Volumen Sintético (VPVR):** Agrupar el volumen histórico por niveles de precio para distinguir nodos de congestión (freno probable) frente a vacíos de liquidez (desplazamiento rápido).
* **Índice Compuesto de Confluencia (0–100):** Condensar ubicación `%B`, divergencia institucional, régimen del `Watcher` y cercanía a nodos de volumen en un puntaje único de calidad estructural.

### `Centinela Activo` (Ejecutor Táctico y Monitor en Vivo)

* **Velocímetro de Cinta (*Tape Speed*):** Medir por WebSocket la aceleración de ejecuciones por segundo y el Delta Acumulado (CVD) en `1m` para confirmar absorción viva sobre la banda.
* **Detector de Esfuerzo sin Avance en Vivo:** Alertar durante un trade abierto cuando entran millones en volumen *taker* a tu favor pero el precio deja de avanzar, revelando una pared límite institucional contraria.
* **Asistente Dinámico de *Trailing Stop*:** Sugerir por Telegram niveles objetivos para proteger en *breakeven* o detrás del último *swing* validado cuando el precio alcanza múltiplos `1R` y `2R`.
* **Rastreador de *Shadow Trades* (Operaciones Fantasma):** Registrar y seguir automáticamente qué habría pasado con las señales válidas que decidiste ignorar para medir el valor real de tu intuición.

### `Escudo de Riesgo` (Guardián Pre-Trade Dinámico)

* **Dimensionamiento Fraccional Adaptativo (Kelly Parcial):** Escalar el riesgo sugerido (por ejemplo, entre `0.25%` y `1.0%`) según la tasa de acierto histórica de los $K$ escenarios gemelos hallados por el `Watcher`.
* **Amortiguador Automático de Racha (*Drawdown Damper*):** Reducir temporalmente a la mitad el riesgo permitido por operación tras dos pérdidas seguidas para frenar caídas de capital en días difíciles.
* **Calculadora de Costo de Fondeo Inminente:** Restar del beneficio esperado el pago o cobro de *Funding Rate* si la operación se abre a pocos minutos del corte de liquidación de las 8 horas.
* **Monitor de Exposición Correlacionada:** Advertir o recortar el lote sugerido si la API *Read-Only* detecta que ya tienes otra posición abierta en criptoactivos altamente correlacionados.

### `Memoria` (Bitácora, Estadísticas y Auditoría)

* **Biometría Acústica Local de tu Voz:** Medir con Python (`librosa`) la velocidad del habla, pausas y tensión tonal en tus notas de voz para detectar ansiedad o euforia aunque tu discurso suene racional.
* **Curva de Equidad Doble (Real vs. Disciplinada):** Graficar en el PDF tu curva de capital real junto a la curva simulada excluyendo operaciones marcadas con `FOMO`, `Revancha` o veto del `Escudo`.
* **Cazador Semanal de Fugas (*Leak Finder*):** Emitir cada domingo una radiografía automática identificando tu peor sesión horaria, tu error recurrente y el porcentaje de ganancia devuelto al mercado (MFE vs. cierre).
* **Memoria Episódica Pre-Trade (RAG Local):** Buscar en tus autopsias pasadas operaciones en contextos casi idénticos al actual y enviarte un recordatorio de una línea con la lección que anotaste aquella vez.

---

## 2. ¿Qué Falta? 4 Nuevos Actores para Completar la Mesa Cuantitativa

Si ampliamos la arquitectura al estándar de una mesa propietaria (*prop desk*), hoy existen cuatro vacíos funcionales que justifican nuevos actores especializados:

* **`Simulador` (Laboratorio de Backtesting y *Walk-Forward*):** Tu pipeline ya conserva años de historia consolidada en 6 pares (`BTC`, `ETH`, `SOL`, `BNB`, `XRP`, `ZEC`), pero actualmente ningún módulo valida si una regla nueva realmente tiene ventaja estadística antes de usarla con dinero real. Este actor prueba hipótesis sobre datos históricos fuera de muestra (*out-of-sample*) y simula escenarios Monte Carlo antes de promover cualquier ajuste a los Centinelas.


* **`Abogado del Diablo` (Agente *Red Team* / Contrarian):** Antes de que entres al mercado, los humanos tendemos a buscar solo datos que confirmen nuestra idea; en frameworks multi-agente financieros modernos existe un rol dedicado exclusivamente a atacar la tesis alcista o bajista antes de aprobarla. Su único trabajo es entregarte en dos líneas los mayores riesgos presentes en los datos actuales contra tu entrada.
* **`Calibrador` (Gestor de Deriva de Régimen / *Concept Drift*):** Tus documentos iniciales fijaban umbrales estáticos como ballenas acumulando por encima de `2.20`, cuando en regímenes bajistas recientes pueden acumular alrededor de `1.52`. Este actor se ejecuta de forma programada (semanal o mensual) para recalcular percentiles de volatilidad, mechas y ratios sin caer en el sobreajuste diario.


* **`Médico` (*Watchdog* de Integridad de Datos y Reloj):** En tus diagnósticos previos ya sufriste velas parcializadas o congeladas y desajustes de ventana en el volumen *taker*. Este actor audita en silencio la sincronización de reloj (NTP), huecos de velas, latencia de WebSockets y límites HTTP de Binance, poniendo el sistema en pausa segura si detecta datos incompletos o congelados.



---

## 3. Clasificación de tu Sistema y Comparativa con lo que ya Existe en la Red

En la taxonomía actual de ingeniería financiera (*Quant 2.0*), lo que estás diseñando se clasifica formalmente como un **Q-DSS (*Quantitative Decision Support System*) Híbrido *Human-in-the-Loop***: un sistema multi-agente de soporte a decisiones discrecionales donde el cálculo de microestructura y riesgo es determinista, la IA actúa como sintetizador/auditor y el humano conserva la ejecución final.

Al buscar en el ecosistema global actual (tanto comercial como *open-source*), **sí existen herramientas mucho más maduras en piezas individuales**, aunque están fragmentadas en mundos distintos:

| Plataforma / Proyecto | Categoría | Qué hace hoy mejor o de forma más robusta que tu diseño | Qué le falta frente a tu arquitectura |
| --- | --- | --- | --- |
| **Hyblock Capital** | Terminal institucional cripto (SaaS) | Calcula de fábrica *Whale vs Retail Delta*, *Anchored OI*, mapas reales de niveles de liquidación multi-exchange e incluye servidor MCP para conectar agentes de IA. | Es de pago mensual elevado, no vigila tu cuenta para calcular lotes por *Max Drawdown* ni audita tu psicotrading por voz. |
| **Exocharts / MarketTrace / CoinGlass** | *Orderflow* y derivados (SaaS) | Reconstruyen *footprints* tick por tick, mapas térmicos de liquidaciones, absorción en el libro de órdenes y hasta 6 años de datos granulares. | Son plataformas visuales pasivas: exigen que tú interpretes la pantalla y no integran bitácora automatizada ni escudo pre-trade. |
| **NautilusTrader** | Motor cuantitativo *open-source* (Rust + Python) | Arquitectura *event-driven* de grado institucional (~31k estrellas en GitHub) donde el mismo código corre en backtest determinista y en tiempo real a altísima velocidad. | Está orientado a ejecución algorítmica pura; no está pensado como copiloto visual por Telegram ni incluye auditoría psicológica en PDF. |
| **Freqtrade (+ FreqAI) / Jesse** | Bots y frameworks *open-source* en Python | Tienen resueltos los conectores a Binance, gestión vía Telegram, optimización con *machine learning* (Optuna/FreqAI), Monte Carlo y conexión MCP para asistentes IA. | Están diseñados para que el bot dispare órdenes solo, no para acompañar entradas manuales de *scalping* con notas de voz. |
| **TradingAgents (TauricResearch)** | Framework multi-agente con LLMs (*open-source*) | Modela una firma completa donde agentes analistas, alcistas, bajistas y un equipo de gestión de riesgo debaten una tesis antes de emitir veredicto. | Enfocado en investigación financiera general y lento/costoso en tokens para *scalping* de `1m`/`5m` si se usa sin filtro determinista previo. |
| **Scout CLI (Polarline Markets)** | Terminal de investigación cuantitativa con IA | Construido directamente sobre la base de **OpenCode**, convierte ideas en lenguaje natural en estrategias Python auditables y valida contra sesgos (*lookahead*) y errores aritméticos del LLM. | Orientado a investigación y backtesting de estrategias en terminal, no a monitoreo vivo de sesiones con bitácora emocional. |
| **VEXA / RizeTrade** | Bitácoras de trading con Coach IA (SaaS) | Importan tus operaciones reales, calculan estadísticas avanzadas, ofrecen un coach de voz con IA y correlacionan disciplina o biometría de estrés contra tu PnL. | Analizan la operación cuando el dinero ya se ganó o se perdió; desconocen por completo tu microestructura previa de ballenas, OI y Bollinger. |

### Lectura estratégica: ¿Construir desde cero o apoyarse en lo existente?

Ningún producto comercial une en un solo circuito **tus métricas de microestructura + el cálculo pre-trade de SL por escenarios gemelos + vigilancia *Read-Only* + notas de voz locales + PDF de auditoría** (armarlo con SaaS comerciales suele requerir combinar tres suscripciones distintas). Sin embargo, no necesitas reinventar la plomería pesada: puedes estudiar cómo **Freqtrade** o **Jesse** estructuran sus conectores de Binance y su bot de Telegram, adoptar el patrón de debate contrario de **TradingAgents** para tu `Abogado del Diablo`, y aplicar los chequeos anti-alucinación numérica que promueve **Scout CLI** sobre tus propios scripts en Python.

De estos cuatro nuevos actores (`Simulador`, `Abogado del Diablo`, `Calibrador` y `Médico`) y las nuevas líneas por módulo, ¿cuáles quieres incorporar oficialmente a tu arquitectura maestra antes de trazar el orden de construcción?
