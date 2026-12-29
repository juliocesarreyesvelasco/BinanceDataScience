En el snapshot 5m actual hay 45 columnas. Cada fila es una vela de 5m de BTCUSDT; el archivo trae las últimas 288 filas = 24 h y la última fila puede ser la vela 5m en formación.
1. Tiempo e identificación — ¿cuándo es esta fila?
Campo	Qué responde
fecha_local	Apertura de la vela en hora local CDMX (America/Mexico_City), formato YYMMDD_HHMM. Es el eje temporal para alinear todo lo demás.
2. Precio y comportamiento de la vela — ¿qué hizo el precio en este bloque de 5m?
Campo	Qué responde
open_usd	Precio de apertura de la vela 5m.
high_usd	Máximo de la vela 5m.
low_usd	Mínimo de la vela 5m.
close_usd	Cierre de la vela 5m; precio de referencia para BB y retorno.
retorno_open_close_pct	Dirección e intensidad del movimiento dentro de la vela: (close/open - 1) * 100.
rango_high_low_pct	Amplitud relativa de la vela: (high/low - 1) * 100; proxy de volatilidad/ruido intradía.
Uso para dirección: retorno_open_close_pct es la señal direccional más directa de la vela; high/low y rango ayudan a distinguir movimiento limpio de ruido o barrido de liquidez.
3. Actividad y liquidez — ¿cuánto se movió y cuánta actividad hubo?
Campo	Qué responde
volume_btc	Volumen operado en BTC durante la vela.
volume_usd	Volumen nocional en USD de la vela; base del flujo taker y del ratio.
num_trades	Número de operaciones de la vela; actividad/participación, no tamaño.
Uso para dirección: por sí solos no dan dirección. Sirven para validar rupturas o movimientos: un retorno grande con volumen alto pesa más que uno con volumen bajo; num_trades ayuda a ver si el movimiento fue muchas operaciones pequeñas o pocas grandes.
4. Flujo agresor / presión de órdenes — ¿quién está agrediendo, compradores o vendedores?
Campo	Qué responde
taker_buy_usd	Nocional comprado por agresores en la vela 5m. No es neto: es la pata compradora bruta.
taker_buy_sell_ratio_5m_usd	Ratio de compras agresivas / ventas agresivas de la vela 5m. > 1 dominio comprador; < 1 dominio vendedor.
taker_delta_5m_usd	Delta neto agresor de la vela 5m: compras_taker - ventas_taker. Positivo = presión compradora neta.
taker_delta_30m_usd	Delta neto acumulado del bin UTC de 30m actual, incluyendo el bin en formación. Se reinicia al cambiar de bin.
taker_delta_12h_usd	Delta neto acumulado del bin UTC de 12h actual, incluyendo el bin en formación. Se reinicia al cambiar de bin.
taker_buy_sell_ratio_30m_usd	Ratio compras/ventas agresivas acumulado del bin UTC de 30m actual, incluyendo el bin en formación.
taker_buy_sell_ratio_12h_usd	Ratio compras/ventas agresivas acumulado del bin UTC de 12h actual, incluyendo el bin en formación.
Uso para dirección: es el bloque más directo para medir presión de flujo junto con el precio.  
- Precio sube + delta positivo + ratio > 1: subida con agresión compradora.  
- Precio sube + delta negativo o ratio < 1: subida con poca convicción o absorción vendedora.  
- Precio baja + delta negativo: caída con agresión vendedora.  
- Precio baja + delta positivo: caída con absorción compradora.
Cuidado: los valores 30m y 12h son acumulados del bin actual, no velas cerradas; al inicio del bin valen poco y van creciendo hasta el cierre. No comparar directamente un taker_delta_30m_usd de las 14:05 con uno de las 14:25 sin normalizar por tiempo transcurrido del bin.
5. Volatilidad y referencia estadística — ¿dónde está el precio respecto a su rango y qué tan volátil es?
Hay 18 campos: 6 métricas para cada timeframe 5m, 30m y 12h.
Campo (patrón)	Qué responde
bb_superior_{tf}_usd	Banda superior de Bollinger (ventana 20, 2 desviaciones estándar).
bb_media_{tf}_usd	Media móvil simple de 20 cierres; referencia de tendencia/intermedio.
bb_inferior_{tf}_usd	Banda inferior de Bollinger.
bb_pct_b_{tf}_pct	Posición del precio dentro de las bandas: 0 = banda inferior, 100 = banda superior; puede salirse de 0–100.
bb_pendiente_media_{tf}_pct	Cambio porcentual de la media entre observaciones consecutivas del timeframe; proxy de momentum/tendencia.
bb_ancho_banda_{tf}_pct	Ancho relativo de la banda (superior - inferior) / media * 100; proxy de volatilidad/compresión.
Campos concretos:
- 5m: bb_superior_5m_usd, bb_media_5m_usd, bb_inferior_5m_usd, bb_pct_b_5m_pct, bb_pendiente_media_5m_pct, bb_ancho_banda_5m_pct.
- 30m: bb_superior_30m_usd, bb_media_30m_usd, bb_inferior_30m_usd, bb_pct_b_30m_pct, bb_pendiente_media_30m_pct, bb_ancho_banda_30m_pct.
- 12h: bb_superior_12h_usd, bb_media_12h_usd, bb_inferior_12h_usd, bb_pct_b_12h_pct, bb_pendiente_media_12h_pct, bb_ancho_banda_12h_pct.
Uso para dirección:  
- close arriba/debajo de bb_media y bb_pendiente_media indican sesgo y fuerza de tendencia en ese timeframe.  
- bb_pct_b muestra si el precio está en zona alta/baja o extremo.  
- bb_ancho_banda ayuda a detectar compresión (posible expansión) o expansión ya agotada.
Cuidado importante de alineación: las BB 5m se calculan con la vela 5m actual, pero las BB 30m y 12h se proyectan desde la última vela superior cerrada. Es decir, pueden quedar rezagadas respecto al precio 5m actual y no incorporan la vela superior en formación. Esto es distinto de los deltas/ratios 30m/12h, que sí incluyen el bin en formación. No mezclar ambas semánticas sin tenerlo presente.
6. Apalancamiento y cambios de Open Interest — ¿se están abriendo o cerrando posiciones?
Campo	Qué responde
oi_value_usd	Interés abierto nocional en USD en la observación actual.
oi_sum_open_interest_btc	Interés abierto en BTC (contratos en unidades base).
oi_change_5m_pct	Variación porcentual del OI contra la fila 5m anterior.
oi_change_30m_pct	Variación porcentual del OI actual contra la última observación válida anterior al inicio del bin UTC de 30m actual (cierre del bin anterior).
oi_change_12h_pct	Variación porcentual del OI actual contra la última observación válida anterior al inicio del bin UTC de 12h actual (cierre del bin anterior).
Uso para dirección: el OI por sí solo no dice si el mercado irá arriba o abajo; hay que cruzarlo con el retorno del precio:
- precio ↑ + OI ↑: entran posiciones nuevas, normalmente largos; tendencia con combustible.
- precio ↓ + OI ↑: entran nuevos cortos; tendencia bajista con combustible.
- precio ↑ + OI ↓: cierre de cortos / reducción de apalancamiento; subida menos sostenible.
- precio ↓ + OI ↓: cierre de largos / desapalancamiento; caída por liquidación o salida.
oi_value_usd y oi_sum_open_interest_btc miden stock, no flujo; los cambios porcentuales son los que aportan señal temporal.
7. Posicionamiento de participantes — ¿cómo están posicionados y hay divergencia?
Campo	Qué responde
long_short_ratio_global	Relación cuentas largas/cortas globales. No es porcentaje.
long_short_ratio_top_accounts	Relación largos/cortos de cuentas top por margen (top 20 %).
long_short_ratio_top_positions	Relación nocional de posiciones largas/cortas del top 20 %.
concentracion_top_traders	Diferencia de log-odds entre cuentas top y posiciones top; mide divergencia entre cómo se posicionan las cuentas y el tamaño de sus posiciones.
Uso para dirección: son señales de contexto/posicionamiento, no de dirección inmediata. Útiles para detectar euforia, crowded trades o divergencias entre retail y top traders:
- global muy alto y top accounts bajando: posible congestión de largos minoristas.
- top_accounts y top_positions divergentes: concentracion_top_traders cuantifica esa fractura.
- Ratios extremos pueden actuar como señal contraria, pero requieren contexto de tendencia y flujo; no usarlos aislados.
8. Costo de mantener posiciones — ¿cuánto cuesta estar largo o corto?
Campo	Qué responde
funding_rate_pct	Tasa de funding vigente expresada en porcentaje. Positivo: largos pagan a cortos; negativo: cortos pagan a largos.
Uso para dirección: mide presión/costo de posicionamiento, no dirección. Funding positivo alto indica muchos largos dispuestos a pagar; puede confirmar tendencia alcista o marcar congestión/riesgo de corrección. Funding negativo extremo, lo equivalente para cortos.
Mapa rápido para determinar dirección con este snapshot
Pregunta de trading	Campos principales
¿Hacia dónde se movió el precio ahora?	retorno_open_close_pct, close_usd, bb_pct_b_5m_pct
¿El movimiento tiene presión real?	taker_delta_5m_usd, taker_buy_sell_ratio_5m_usd, taker_delta_30m_usd, taker_buy_sell_ratio_30m_usd
¿Hay convicción de mediano plazo en el flujo?	taker_delta_12h_usd, taker_buy_sell_ratio_12h_usd
¿El movimiento está acompañado de posiciones nuevas?	oi_change_5m_pct, oi_change_30m_pct, oi_change_12h_pct cruzado con retorno
¿Cuál es el contexto de tendencia/volatilidad?	bb_media_*, bb_pendiente_media_*, bb_ancho_banda_*, bb_pct_b_*
¿Hay riesgo de posicionamiento congestionado?	long_short_ratio_global, long_short_ratio_top_accounts, long_short_ratio_top_positions, concentracion_top_traders, funding_rate_pct
¿Fue un movimiento con participación?	volume_usd, volume_btc, num_trades, rango_high_low_pct
