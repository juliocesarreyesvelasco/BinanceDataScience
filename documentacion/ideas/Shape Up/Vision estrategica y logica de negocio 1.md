## 1. Definición del Problema

Tienes un motor de extracción (`BinanceDataScience`) que produce snapshots limpios de 18 columnas (`fecha_local`, OHLCV, volumen agresor, `oi_value_usd`, `global_ls_ratio`, `top_accounts_ratio`, `top_positions_ratio`, `concentracion`, `taker_buy_sell_ratio`, `fundingRate`), pero **el valor operativo se rompe después de exportar el CSV** por tres causas:

* **Ceguera táctica en *scalping*:** El pipeline actual corre cada hora y depende de automatización frágil por pantalla (Chrome/X11) para entregar análisis a una IA externa, perdiendo velocidad y continuidad cuando el mercado exige vigilancia en `5m` o en tiempo real.

JULZ: Listo, el pipeline actual fragil ha sido eliminado


* **Ausencia de traducción riesgo $\rightarrow$ tamaño de posición:** Saber que hay "absorción de ballenas" no sirve si entras con un Stop-Loss arbitrario donde un mechazo normal te saca antes del movimiento, o si arriesgas más de tu *Max Drawdown* permitido.

JULZ: Estoy de acuerdo

* **Desconexión entre ejecución y aprendizaje (*Psicotrading*):** Al delegar la lectura sin un registro estructurado de por qué entraste, qué invalidó la tesis y cómo estabas emocionalmente, repites errores sin retroalimentación objetiva.

JULZ: Estoy de acuerdo

---

## 2. Solución Conceptual (Arquitectura de 4 Actores)

En lugar de un script monolítico, el sistema se moldea como una cadena de relevos donde **cada actor despierta al siguiente solo cuando se cumplen condiciones matemáticas**:

```text
[Datos Crudos 18 cols] ──▶ 1. JULZ: CENTINELA PASIVO (15m / 12h + Bollinger + Liquidez) -- Actualmente descarga datos del mercado tf 5min, 15min y 12h, necesitamos q tambien traiga datos de velas en t real, profundidad de libro y otras cosas q actualmente no traemos y al mismo tiempo ejecute la logica de limpieza de datos, calculo de porcentajes y todo lo necesario para q cuando le envie los datos a la IA ella tenga los datos lo mejor posibles digeridos, tambien, ciertamente, en t real detectara datos como compresion, alertas de movimientos super extremos, etc etc etc 

creo q aqui hay q definir varias cosas, basicamente trabajare tf 1 min para oportunidades de scalping estadisticamente favorables en el entorno actual, entradas en tf 5 min, entradas en tf 30 min y panorama completo en tf 12 horas 

CENTINELA PASIVO TAMBIEN PASA CONTEXTO, SI HAY ALGUNA NOTICIA DE IMPACTO EN LOS MERCADOS, LA HORA DEL DIA Q ESTAMOS TRADEANDO, LA APERTURA O CIERRE DEL MERCADO, SI DONALD TRUMP SE ALOCO, SI SACARON UNA NOTICIA DE Q EL FOMC SUBIRA TASAS DE INTERES O QUIZA Q EL ALGORITMO DE ENCRIPTADO FUE VIOLADO... TODO ESO ES IMPACTO Q AFECTA Y DEBE SER TOMADO EN CUENTA, QUIZA ESTE ES OTRO ACTOR, QUIZA ESTE ES UN WATCHER, Q ASI COMO CENTINELA ACTIVO TRABAJA CON SU EQUIPO, QUIZA CENTINELA PASIVO TAMBIEN TIENE SU EQUIPO

                                    │ (Detecta ventana operativa / compresión)
                                    ▼
                           2. CENTINELA ACTIVO (5m / Tiempo Real + Gatillos) 
                                    │ (Confirma setup de scalping)

JULZ: CENTINELA PASIVO LO ACTIVA BAJO CIERTAS CONDICIONES, quiza disparadas por una serie de condiciones en python, o quiza disparadas por condiciones de python + IA + un autoajuste que se hizo al vuelo, asi que aqui, el centinela se prende o se apaga bajo ciertas condiciones y es este momento cuando descarga los datos del mercado cada 5 min buscando ese posible trigger q alerte al usuario de q una operacion se acerca

de igual forma centinela activo llama a escudo de riesgo y entre los dos van ajustando y calculando el tamaño de los lotes, apalancamiento y posible SL, tambien comienza a recibir mi feedback a travez de telegram, que veo en los graficos, q sentido le doy YO a la accion del precio, por q si voy a entrar o por q no... todo eso lo comienza a capturar en mi bitacora

                                    ▼
                           3. ESCUDO DE RIESGO (Cálculo Pre-Trade: SL + Lote)
                                    │ (Trader ejecuta operación)
                                    ▼
                           2. CENTINELA ACTIVO (Monitoreo vivo de posición)
                                    │ (Cierre por TP, SL o invalidación de OI)

julz: centinela activo monitorea activamente el broker buscando la operacion q yo abrire manualmente y en cuanto este abierta una nueva operacion tambien la captura en la bitacora

el centinela activo y el escudo de riesgo siempre iran paralelos
                                    ▼
                           4. BITÁCORA Y PSICOTRADING (Auditoría post-trade)

julz: bitacora cierra el trade, guarda capturas de pantalla, texto y todo en un documento pdf imprimible

```

---

## 3. Análisis de Viabilidad: ¿Es viable el Escudo de Riesgo por Mechazos + Max Drawdown?

**Veredicto: Sí es viable y matemáticamente sólido, pero necesita dos ajustes para que no te saque del mercado ni te deje fuera de operaciones.**

### Cómo funciona la fórmula base

1. **Distancia de Invalidación ($D_{SL}$):** En lugar de poner el SL justo en el mínimo/máximo estructural ($P_{nivel}$), mides la distribución de mechas (`lower_wick` o `upper_wick` en porcentaje) de las últimas $N$ velas en condiciones similares de volatilidad (`rango_hl_pct` / ancho de Bandas de Bollinger) y tomas el **Percentil 85–90** ($W_{p85}$) más un *buffer* mínimo:

$$SL_{long} = P_{nivel} \times (1 - W_{p85} - \text{buffer})$$

JULZ: ES CORRECTO, HAY Q MEDIR LA DISTRIBUCION DE VELAS, Y CALCULAR EL SL CONFORME EL TAMAÑO DEL LOTE, APALANCAMIENTO, COMISIONES DEL EXCHANGE, MAX DRAWNDOWN, ETC ETC


2. **Tamaño de Posición ($Q_{usd}$) gobernado por Max Drawdown:** Una vez fijado el $SL$ por la estructura del mercado, el tamaño de tu orden deja de ser fijo y se calcula para que, si te barren el SL, pierdas exactamente tu riesgo máximo permitido por operación ($R_{max}$, ej. `1%` de tu cuenta):

$$Q_{usd} = \frac{\text{Capital} \times R_{max}}{\vert{}P_{entrada} - SL\vert{} / P_{entrada}}$$

JULZ: ES CORRECTO



### Dónde falla si usas *solo* mechazos históricos (y cómo corregirlo)

* **Fallo 1 — Regímenes de volatilidad cambiantes:** El percentil de mechas de un domingo lateral no sirve cuando abre Nueva York o sale un dato macro; un SL basado en mechas pasadas de baja volatilidad será barrido al instante. **Corrección:** Normalizar el mechazo usando el **ATR(14)** o el **ancho de las Bandas de Bollinger (`BB_width`)** vigente en ese momento.

JULZ: ES CORRECTO, POR ESO EL BACKGROUND ACTUAL LO DA EL WATCHER, CONFORME EL DIA, LA NARRATIVA O LA HORA DEL DIA

* **Fallo 2 — Posiciones ridículamente pequeñas en volatilidad extrema:** Si tras una purga (Fase 4) los mechazos miden `2.5%`, la fórmula te obligará a entrar con un lote diminuto donde las comisiones *taker* de Binance se comen el beneficio del *scalping*. **Corrección:** Establecer un **filtro de veto (*No-Trade*)**: si $D_{SL}$ supera un umbral máximo (ej. `1.2%` en *scalping* de 5m), el Escudo de Riesgo **prohíbe la entrada** por asimetría desfavorable.

---

## 4. Riesgos y Agujeros (*Rabbit Holes* a tapar antes del Pitch)

En *Shape Up*, estos son los 5 puntos donde el proyecto puede empantanarse si no los acotamos ahora:

1. **Agujero de latencia REST vs. Tiempo Real (Centinela Activo):**
* *El riesgo:* Consultar los endpoints REST de sentimiento de Binance cada pocos segundos dispara bloqueos HTTP `418/429`, y las métricas de `top_positions_ratio` / `global_ls_ratio` en Binance Futures tienen granularidad mínima de **5 minutos** (no existen en `1m` ni por tick).


* *Cómo acotarlo:* El Centinela Activo debe usar **WebSockets** únicamente para precio/velas/volumen *taker* en vivo (`aggTrade` / `kline_5m`), y leer los ratios de actores cada 5 minutos cerrados sin forzar llamadas REST innecesarias.

JULZ: SE DEFINIRA DESPUES... YA DEFINI Q TRABAJARE TRADING DE 1MIN 5MIN 30 MIN Y EL CONTEXTO EN 12H


2. **Agujero de costos en AWS Bedrock si el Centinela Activo llama al LLM cada 5 minutos:**
* *El riesgo:* Llamar a Claude Sonnet 5.5 cada 5 minutos (288 veces al día) con 70K tokens agotaría tus $100 USD en menos de dos días.
* *Cómo acotarlo:* El Centinela Activo **no usa IA generativa en cada vela**; corre reglas deterministas puras en Python (cruce de Bollinger, delta de volumen *taker*, distancia al SL) y solo invoca a Bedrock (o te envía alerta a Telegram) cuando salta un gatillo real.

JULZ, ES CORRECTO, ACOTEMOS EL USO, CORRAMOS REGLAS DE PYTHON, QUIZA AHORA DETERMINISTAS Y QUIZA DESPUES AUTO AJUSTATIVAS, O QUIZA AJUSTARLAS UNA VEZ A LA SEMANA O AL MES.. PENSEMOS


3. **Agujero de captura de estado mental (*Psicotrading*):**
* *El riesgo:* Si registrar tu estado emocional y motivo de entrada requiere llenar un formulario largo mientras haces *scalping*, lo vas a abandonar al tercer día.
* *Cómo acotarlo:* Captura de fricción cero mediante **botones rápidos en Telegram** al abrir/cerrar la operación (ej. 1 toque para estado: `Calma / FOMO / Revancha / Duda` + nota de voz o línea corta).

JULZ, BUENA IDEA, PODRIA SER UNA NOTA DE VOZ Q EL SISTEMA PROCESE, TRANSFORME A TEXTO Y SEA INTEGRADA A LA BITACORA, ASI NO GASTO TOKENS


4. **Agujero de ausencia de libro de órdenes y liquidaciones:**
* *El riesgo:* Tu plantilla actual de 18 columnas no incluye mapa de liquidaciones ni profundidad de *order book*.

JULZ: INTEGRAREMOS, SI ES NECESARIO, MAS INFORMACION


* *Cómo acotarlo:* Asumir explícitamente en el *Shaping* que las zonas de liquidez se infieren por **clusters de máximos/mínimos previos + divergencia de OI + picos de volumen taker**, sin intentar construir un reconstruidor de *order book* en este ciclo.

JULZ: ES CORRECTO, PODRIA DEJARSE MUCHO MAS ADELANTE


5. **Agujero de sincronización de posición abierta:**
* *El riesgo:* Si el Centinela Activo debe dar seguimiento en tiempo real a una posición abierta y alertar cierre/SL, necesita saber que entraste al mercado.
* *Cómo acotarlo:* Definir si la apertura se notifica manualmente vía comando en Telegram (`/entrada long 47650`) o mediante lectura de **API de solo lectura (*Read-Only*)** de posiciones abiertas en tu cuenta de Binance Futures (mucho más exacto y sin riesgo de ejecución automática no deseada).

JULZ: ES CORRECTO, UN READ ONLY

---

## 5. Objetivos Fijados por Actor (Criterios de Éxito del Ciclo)


JULZ: DEMASIADO CHORO... TENEMOS Q DEFINIR EL OBJETIVO, LOS PROBLEMAS, LAS SOLUCIONES CONCEPTUALES Y SU VIABILIDAD Y RIESGOS

TAMBIEN AQUI DEBEMOS PREGUNTARNOS, LO Q BUSCO CONSTRUIR, ME AYUDARA A MEJORAR MI TRADING? Q LE SOBRA? Q LE FALTA? Q HACEN OTROS?
