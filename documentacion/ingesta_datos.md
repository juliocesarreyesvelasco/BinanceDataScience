# Ingesta de datos — visión de negocio

> Arquitectura: `proceso_arquitectura_binance.md`. Campos y linaje: `diccionario_datos.md`. Interpretación: `motor_cuantitativo_de_microestructura.md` y `ciclos_de_microestructura_y_fases_del_mercado.md`.

## 1. Qué produce

Datos públicos de futuros perpetuos de Binance listos para analizar microestructura, posicionamiento y presión de apalancamiento.

- 5 activos: BNB, ETH, XRP, SOL y BTC.
- 3 temporalidades: 5m, 15m y 12h.
- Cobertura: 3 años de precio y funding; 12h alineado desde 2023-05-20 en todos los activos; 28 días de sentimiento de API, acumulados en maestros propios.
- Dos productos: historia completa para investigación y snapshots recientes de BTC para análisis asistido por IA.

## 2. Preguntas que responde

- ¿Dónde se acumula el apalancamiento?
- ¿Quién está posicionado: retail, cuentas grandes o ballenas?
- ¿El funding castiga a un lado del mercado?
- ¿Quién agrede el mercado: compradores o vendedores?
- ¿Precio y posicionamiento están alineados o divergen?
- ¿En qué fase del ciclo está el mercado: acumulación, markup, distribución o purga?

## 3. Fuentes

| Fuente | Aporta | Límite |
|---|---|---|
| Klines | Precio, volumen, volatilidad y liquidez por vela | 3 años |
| Funding | Costo de mantener una posición apalancada | 3 años; cada 8 h |
| Open Interest | Valor del apalancamiento abierto | 28 días de API |
| Global Long/Short | Posicionamiento minorista | 28 días de API |
| Top Accounts | Posicionamiento de cuentas top | 28 días de API |
| Top Positions | Posicionamiento de posiciones grandes | 28 días de API |
| Taker Volume | Volumen agresor comprador y vendedor | 28 días de API |

## 4. Lectura por familia

- **Precio y liquidez:** las Klines describen qué hizo el precio, con cuánto volumen y en qué rango. Base para retorno, volatilidad y absorción.
- **Apalancamiento:** el Open Interest mide capital comprometido. OI creciente con precio lateral sugiere acumulación; caída violenta sugiere purga.
- **Posicionamiento:** los ratios long/short separan retail (`global_ls_ratio`), cuentas top (`top_accounts_ratio`) y posiciones top (`top_positions_ratio`). La divergencia entre ellos aporta más que un ratio aislado.
- **Flujo agresor:** el volumen taker distingue compradores y vendedores que consumen liquidez. Sirve para validar rupturas, absorción y trampas.
- **Costo de mantener:** el funding es el pago periódico entre largos y cortos. Funding alto castiga a los largos; negativo, a los cortos.

## 5. Transformaciones clave

| Transformación | Efecto |
|---|---|
| Fusión incremental de klines | Upsert por `open_time_ms`: antepone histórico, rellena huecos y refresca la vela más reciente. |
| Consolidación por timestamp | Une precio, sentimiento y funding en una línea temporal. |
| Alineación exacta de sentimiento | Asigna cada observación a su vela; no inventa datos. |
| Funding heredado | Cada vela recibe la última tasa vigente. |
| Retorno y rango | Resumen de dirección y volatilidad de la vela. |
| Volumen vendedor | Deriva la parte vendedora del volumen taker. |
| Deltas de volumen | Flujo agresor comprador, vendedor y neto de cada vela. |
| Ratios en log-odds | Escala simétrica y comparable para modelos. |
| Concentración | Compara cuentas top contra nocional top. |
| Hora local | Referencia de México para lectura operativa. |
| Proyección de 18 columnas | Reduce ruido sin alterar las velas del snapshot. |

## 6. Productos

### Historia completa

En `outputs/data/<símbolo>/consolidado/` se generan 7 archivos por símbolo:

- 3 datasets analíticos, uno por temporalidad.
- 3 maestros de sentimiento, uno por temporalidad.
- 1 maestro de funding, compartido por las tres temporalidades.

Conservan la historia completa y alimentan el estado incremental.

### Snapshots de BTC

En `outputs/btcusdt/` se generan solo snapshots de BTC.

| Archivo | Timeframe | Filas | Cobertura |
|---|---|---:|---|
| `Bitcoin_DDMM_HHMM_5.csv` | 5m | 768 | 64 h |
| `Bitcoin_DDMM_HHMM_15.csv` | 15m | 1152 | 12 días |
| `Bitcoin_DDMM_HHMM_720.csv` | 12h | 56 | 28 días |

- `DDMM_HHMM` es la fecha y hora local de México del momento de exportación.
- `fecha_local` usa `America/Mexico_City` en 5m/15m y UTC en 12h.
- La fecha se escribe sin offset para que los visores no reconviertan la hora. El dataset completo sí conserva el offset.
- Son 18 columnas: proyección directa del dataset, sin muestreo.
- Se excluye la vela en formación y las filas finales sin taker.
- Se lee solo la cola del dataset.
- La limpieza inicial elimina los snapshots previos de los tres timeframes.

### Paso opcional de Gemini

Con `--con-ui`, abre Chrome, entra al cuaderno `TradingBitcoin`, selecciona la conversación de análisis y adjunta el snapshot de 5m más reciente. No lee ni transforma datos; su fallo no invalida la ingesta. Detalle: `proceso_arquitectura_binance.md`, sección 9.

## 7. Cobertura

| Dato | Cobertura | Implicación |
|---|---|---|
| Klines | 3 años | Contexto y modelos. |
| Funding | 3 años | Reconstruye el costo de posiciones. |
| Sentimiento | 28 días de API + acumulado | Sin histórico previo al inicio de la plataforma. |
| Snapshot 5m | 768 velas | 64 h recientes. |
| Snapshot 15m | 1152 velas | 12 días recientes. |
| Snapshot 12h | 56 velas | 28 días recientes. |
| Liquidaciones | No disponible | No se puede medir purga por liquidación directa. |
| Order book / trades individuales | No disponible | No se puede reconstruir intención por orden. |

## 8. Límites

- El sentimiento histórico depende de la retención de 28 días de la API; los maestros acumulan desde la primera corrida.
- Las columnas de sentimiento pueden quedar vacías en velas antiguas.
- El funding se hereda; no se suman todos los pagos dentro de una vela de 12 h.
- Los ratios son snapshots puntuales del top 20 % por margen; no identifican traders individuales.
- La última vela del dataset puede estar en formación; el snapshot la excluye.
- El snapshot es una ventana reciente: no sirve para backtesting de largo plazo.
- La limpieza elimina los snapshots previos; no hay histórico de snapshots.
- Si la exportación falla tras la limpieza, la carpeta puede quedar vacía o incompleta.
- El funding indica costo, no dirección futura del precio.
- El proyecto no ejecuta órdenes.

## 9. Casos de uso

- Detectar acumulación de apalancamiento y riesgo de purga.
- Comparar posicionamiento retail contra ballenas.
- Identificar fases de acumulación, markup, distribución y markdown.
- Validar rupturas con flujo taker.
- Medir estrés de funding en posiciones largas o cortas.
- Analizar el contexto reciente de BTC con un archivo acotado.
- Construir variables de entrada para modelos predictivos con la historia completa.

## 10. Glosario

| Término | Definición |
|---|---|
| Kline | Vela de precio con apertura, máximo, mínimo, cierre y volumen. |
| Funding | Pago periódico entre largos y cortos para acercar el perpetuo al spot. |
| Open Interest | Capital abierto en posiciones de futuros. |
| Long/Short Ratio | Relación entre posicionamiento largo y corto; es un odds, no un porcentaje. |
| Top Trader | Cuenta o posición del top 20 % por margen según Binance. |
| Taker | Orden que consume liquidez del libro. |
| Mark Price | Precio de referencia para funding y liquidaciones. |
| Snapshot | Archivo con las últimas N velas nativas de un timeframe. |
| Microestructura | Estudio de liquidez, flujo y posicionamiento en el corto plazo. |

## 11. Referencias

- `documentacion/proceso_arquitectura_binance.md`
- `documentacion/diccionario_datos.md`
- `motor_cuantitativo_de_microestructura.md`
- `ciclos_de_microestructura_y_fases_del_mercado.md`
