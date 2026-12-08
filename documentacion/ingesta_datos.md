# Ingesta de datos — visión de negocio

> Arquitectura: `proceso_arquitectura_binance.md`. Los marcos interpretativos están en `ideas/` (excluidos del contexto de agentes).

## 1. Qué produce

Datos públicos de futuros perpetuos de Binance listos para analizar microestructura, posicionamiento y apalancamiento.

- 6 activos: BNB, ETH, XRP, SOL, BTC y ZEC.
- Timeframes: 5m, 15m y 12h.
- Cadencia: BTC cada hora; alts a las 10, 16 y 21 (hora local). Los snapshots se exportan solo para BTC.
- Cobertura: 3 años de precio/funding; sentimiento histórico desde el inicio de cada dataset más la ventana de 28 días de API.
- Productos: historia completa para investigación y snapshots recientes de BTC para análisis externo. No se ejecuta ninguna acción automática sobre ellos.

## 2. Preguntas que responde

- ¿Dónde se acumula el apalancamiento?
- ¿Quién está posicionado: retail, cuentas top o posiciones grandes?
- ¿El funding castiga a un lado del mercado?
- ¿Quién agrede el mercado: compradores o vendedores?
- ¿Precio y posicionamiento convergen o divergen?
- ¿En qué fase del ciclo está el mercado?

## 3. Fuentes

| Fuente | Aporta | Límite |
|---|---|---|
| Klines | Precio, volumen y volatilidad | 3 años |
| Funding | Costo de mantener apalancamiento | 3 años; cada 8 h |
| Open Interest | Capital comprometido | 28 días de API; histórico vía Vision |
| Global Long/Short | Posicionamiento minorista | 28 días de API; histórico vía Vision |
| Top Accounts | Posicionamiento de cuentas top | 28 días de API; histórico vía Vision |
| Top Positions | Posicionamiento de posiciones grandes | 28 días de API; histórico vía Vision |
| Taker Volume | Agresión compradora/vendedora | 28 días de API; histórico reconstruido desde velas |

## 4. Lectura por familia

- **Precio/liquidez:** las Klines describen dirección, volumen y rango; base para retorno y volatilidad.
- **Apalancamiento:** OI mide capital comprometido; OI creciente con precio lateral sugiere acumulación, caída violenta sugiere purga.
- **Posicionamiento:** `global_ls_ratio`, `top_accounts_ratio` y `top_positions_ratio` separan retail, cuentas top y nocional top. La divergencia entre ellos informa más que un ratio aislado.
- **Flujo agresor:** el taker distingue compradores y vendedores que consumen liquidez; valida rupturas y absorción.
- **Funding:** costo periódico entre largos y cortos; alto castiga largos, negativo castiga cortos.

## 5. Transformaciones clave

| Transformación | Efecto |
|---|---|
| Upsert de Klines | Antepone historia, rellena huecos y refresca la vela reciente. |
| Cruce por timestamp | Une precio, sentimiento y funding. |
| Sentimiento exacto | Asigna cada observación a su vela; no inventa datos. |
| Funding heredado | Cada vela recibe la última tasa vigente. |
| Retorno/rango | Dirección y volatilidad de la vela. |
| Volumen vendedor y deltas | Flujo agresor comprador, vendedor y neto. |
| Log-odds | Escala simétrica para modelos; usa `log(ratio)` si faltan cuentas. |
| Backfill Vision | Antepone historia de sentimiento sin tocar la cola de API. |
| Taker desde velas | Reconstruye `buy`, `sell` y ratio con `taker_buy_base_asset_volume` y `volume`. |
| Concentración | Compara cuentas top contra nocional top. |
| Proyección de 18 columnas | Snapshot compacto sin muestreo. |

## 6. Productos

### Historia completa

En `outputs/data/<símbolo>/consolidado/`: 3 datasets, 3 maestros de sentimiento y 1 maestro de funding por símbolo.

Cada corrida reconstruye solo los últimos 5 días; la historia anterior se conserva. El dataset se guarda con truncado + append; si la validación falla, se reescribe completo. El sentimiento hace append cuando no cambia el solape.

### Backfill histórico de sentimiento

```bash
venv/bin/python data_ingestion/metrics_vision_07.py --dry-run
venv/bin/python data_ingestion/metrics_vision_07.py
venv/bin/python data_ingestion/metrics_vision_07.py --symbols BTCUSDT --timeframes 12h
```

- Manual e independiente del ETL programado.
- Fuente: ZIP diarios de `data.binance.vision/.../daily/metrics/` con granularidad 5m.
- Rango: desde el inicio del dataset hasta la vela anterior al primer dato de API.
- OI y ratios salen de Vision; el taker se reconstruye desde velas porque el campo de Vision cambió de convención temporal varias veces.
- Idempotente; no se ejecuta mientras corre el pipeline programado.
- Deja `.reconstruir_dataset_<tf>` si cambia el maestro.

### Snapshots de BTC

| Archivo | Timeframe | Filas | Cobertura |
|---|---|---:|---|
| `Bitcoin_DDMM_HHMM_5.csv` | 5m | 768 | 64 h |
| `Bitcoin_DDMM_HHMM_15.csv` | 15m | 1152 | 12 días |
| `Bitcoin_DDMM_HHMM_720.csv` | 12h | 56 | 28 días |

- `DDMM_HHMM` es hora local de México al exportar.
- `fecha_local` sin offset: CDMX en 5m/15m y UTC en 12h.
- 18 columnas, sin muestreo; se excluye la vela en formación y las filas finales sin taker.
- Solo se lee la cola del dataset.
- La limpieza elimina los snapshots previos; no hay histórico de snapshots.

## 7. Cobertura y límites

| Dato | Cobertura | Implicación |
|---|---|---|
| Klines/funding | 3 años | Contexto y modelos. |
| Sentimiento | Inicio del dataset + 28 días de API | La cola la captura la API; la historia, Vision. |
| Snapshot 5m / 15m / 12h | 64 h / 12 días / 28 días | Ventana reciente; no sirve para backtesting largo. |
| Liquidaciones | No disponible | No se mide purga por liquidación directa. |
| Order book / trades | No disponible | No se reconstruye intención por orden. |

- El sentimiento arranca en el inicio de cada dataset; antes no hay velas que alinear.
- Vision tiene huecos propios (2024-02-16, 2024-10-28, 2025-08-29) que se conservan sin inventar filas.
- El taker reconstruido queda `NaN` cuando la vela no tuvo operaciones.
- El funding se hereda; no se suman los pagos dentro de una vela de 12 h.
- Los ratios son snapshots del top 20 % por margen; no identifican traders individuales.
- La limpieza de snapshots es destructiva; si la exportación falla después, la carpeta puede quedar vacía.
- El proyecto no ejecuta órdenes.

## 8. Casos de uso

- Detectar acumulación de apalancamiento y riesgo de purga.
- Comparar posicionamiento retail contra ballenas.
- Identificar acumulación, markup, distribución y markdown.
- Validar rupturas con flujo taker.
- Medir estrés de funding.
- Analizar el contexto reciente de BTC con un archivo acotado.
- Construir variables para modelos predictivos con la historia completa.

## 9. Glosario

| Término | Definición |
|---|---|
| Kline | Vela de precio con apertura, máximo, mínimo, cierre y volumen. |
| Funding | Pago periódico entre largos y cortos. |
| Open Interest | Capital abierto en futuros. |
| Long/Short Ratio | Odds entre largo y corto; no es porcentaje. |
| Top Trader | Cuenta o posición del top 20 % por margen. |
| Taker | Orden que consume liquidez. |
| Mark Price | Referencia para funding y liquidaciones. |
| Snapshot | Últimas N velas nativas de un timeframe. |
| Microestructura | Estudio de liquidez, flujo y posicionamiento de corto plazo. |

## 10. Referencias

- `documentacion/proceso_arquitectura_binance.md`
- `documentacion/ideas/`