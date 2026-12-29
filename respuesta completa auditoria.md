Críticos (pueden producir análisis o alertas engañosas)
1. Los snapshots pueden ser "frescos" por mtime pero contener datos viejos
orquestador_motor_datos_01.py: _descargar_con_reintento() (L74–96) devuelve [] cuando la API responde vacío dos veces; no lanza error. El símbolo igual se agrega a simbolos_procesados y termina "completado".
exportador_snapshots_05.py: exportar_archivo() reescribe siempre el snapshot tomando las últimas filas del dataset, aunque no haya velas nuevas. El archivo nuevo tiene mtime nuevo.
orchestrator_01.py: _snapshot_5m_fresco() (L167–187) solo valida st_mtime >= inicio_corrida. No valida que la última vela corresponda al timeframe y a la hora actual.
Tampoco se excluyen velas en formación: el snapshot puede terminar con una vela 5m/30m/12h aún abierta.
Impacto: Gemini, la gráfica y Telegram pueden analizar datos de horas atrás como si fueran de esta corrida. Es el fallo más peligroso del conjunto.
Recomendación: validar frescura por open_time_ms de la última vela (p. ej. ahora_ms - ultimo_open_ms <= intervalo + tolerancia), marcar/excluir la vela en curso, y considerar vacío como fallo de ese timeframe (no como éxito silencioso).



R= Bien, si tienes que validar la frescura y cerrar este gap, cierralo con la logica mas sencilla y viable... de hecho este proceso se va a estar ejecutando recurrentemente cada 5 minutos, por lo que los datos de 30 min y 12h deberan ser correctamente manejados para que solo al cierre de su respectiva vela se impriman los nuevos datos



2. Exportación parcial no atómica y borrado destructivo por timeframe
Cada exportar_archivo() llama a _limpiar_snapshots_anteriores() (L166) inmediatamente después de escribir. Si 5m y 30m se escriben pero 12h falla, quedan 5m/30m nuevos y 12h viejo; los 5m anteriores ya se borraron.
ejecutar_exportacion() no falla si faltan datasets/snapshots esperados: devuelve la lista parcial y el orquestador marca exportacion_ok = True.
exportar_archivo() solo emite WARNING si faltan columnas y aun así escribe el snapshot incompleto.
Impacto: un par 5m/12h de distinta corrida o un snapshot incompleto puede llegar a Gemini/gráfica; además se pierde el último conjunto válido.
Recomendación: escribir todos los snapshots a temporales, validar el conjunto completo de la corrida (símbolo × timeframes, columnas esperadas, frescura) y recién entonces rotar/borrar los anteriores de forma conjunta.


R= Correcto, escribe los snapshots y valida el conjunto completo antes de borrar/rotar los anteriores


3. --data-dir personalizado escribe en los outputs/ de producción
orquestador_motor_datos_01.py (~L597–604) pasa out_dir=OUTPUTS_DIR fijo, sin derivarlo de base_data.
Impacto: una prueba con --data-dir /tmp/... sobrescribe outputs/btcusdt/snapshot_*.csv y borra los snapshots reales.
Recomendación: derivar out_dir de base_data cuando se use un data_dir alternativo, o exigir un --out-dir explícito.
🟠 Altos (errores funcionales o pérdida de datos)


R= derivar out_dir de base_data cuando se use un data_dir alternativo


4. Reconstrucción completa repetida en cada corrida
reconstruccion_completa = min_ms > inicio_historico_ms + 86400000 (L397–401) con ventana móvil de 3 años (ANOS_HISTORIA = 3).
Si el primer dato del símbolo es posterior al inicio de la ventana (listado reciente, histórico incompleto o fallo previo de backfill), la condición queda verdadera para siempre: cada hora se descargan 3 años completos y hubo_relleno queda en True.
Impacto: consumo masivo de rate limit/tiempo y logs de auditoría permanentemente ruidosos. Para 12h con DIAS_LOTE_KLINES["12h"] = 180 son ~7 lotes por corrida solo en histórico.
Recomendación: distinguir "primer dato real del exchange" de "inicio de ventana móvil"; usar el mínimo histórico recuperado y no reintentar la ventana anterior si el exchange no tiene datos ahí.


R= De acuerdo, usar el minimo... no intentar reconstruir toda la historia en cada ejecucion


5. Fila frontera duplicada en concatenar_dataset
Si el dataset tiene más de DIAS_RECONSTRUCCION_COLA (5 días) sin actualizar, corte = len(prev): df_hist incluye toda la historia y la descarga reinicia en max_ms.
concatenar_dataset() (L509) concatena sin deduplicar, por lo que la última fila histórica y la nueva comparten open_time_ms.
Se autocorrige en la siguiente lectura (cargar_estado_klines deduplica), pero el CSV y el snapshot de esa corrida pueden quedar inconsistentes.
Recomendación: deduplicar con keep="last" también en concatenar_dataset o iniciar la descarga en max_ms + intervalo.


R= Aqui solo amplia DIAS_RECONSTRUCCION_COLA a 8 dias... es altamente improbable llegar a ese escenario, el maximo hasta ahora han sido 2


6. Huecos históricos antiguos y sentimiento no se reparan solos
La reparación de huecos solo aplica a la cola de 5 días (inicio_hueco >= inicio_reconstruccion_ms). Huecos anteriores quedan permanentes.
El sentimiento por API solo cubre 28 días (RETENCION_DIAS_SENTIMIENTO); el backfill de Vision es manual y no lo invoca timer ni orquestador.
Según el flujo de backfill_sentimiento_vision_07.py, si no hay sentimiento inicial y no se pasa --hasta, planificar() no tiene nada que rellenar.
backfill_sentimiento_vision_07.py y descarga_klines_vision_06.py no usan logs/pipeline.lock: pueden correr en paralelo con el pipeline. Si el pipeline ya cargó el dataset en memoria, al reescribir puede borrar lo que agregó el backfill.


R= Confio en no generar huecos historicos mayores al nuevo valor DIAS_RECONSTRUCCION_COLA=8 por lo tanto no necesitamos reparacion automatica para fechas mayores a 8 dias


7. 30m se produce pero nadie lo consume
adjunta_envia_prompt_06.py, envia_grafica_telegram_14.py y registra_envia_respuesta_09.py usan regex ^snapshot_..._(5|720)\.csv$. El snapshot_*_30.csv se genera, se limpia y nunca se lee.
La gráfica sigue remuestreando 30m desde 5m y recalculando BB localmente en vez de leer snapshot_*_30.csv y las BB ya exportadas.
Impacto: trabajo y almacenamiento desperdiciados; además la gráfica puede mostrar un 30m distinto al que generaría el motor (BB y última vela).


R= En un futuro se usara...


8. --forzar-gemini anula el control de frescura
orchestrator_01.py (L581–591) con --forzar-gemini usa _ultimo_snapshot_5m() sin validar mtime ni frescura.
El launcher GUI y telegram_control/control_orchestrator_01.py pasan --forzar-gemini en modos Gemini.
Impacto: combinado con el punto 1, Gemini puede analizar snapshots de corridas anteriores sin aviso.


R= que --forzar-gemini tambien tenga el control de frescura



9. Cambio de contrato externo del snapshot 5m
El snapshot 5m pasó de incluir columnas derivadas de 30m/12h a 27 columnas propias de su temporalidad.
Hay que confirmar que Gemini/TradingBitcoin y la bitácora no dependan de columnas cruzadas (bb_*_30m, bb_*_12h, taker_delta_30m, etc.). Si algún consumidor las espera, fallará o perderá contexto.


R= no hay proceso q dependa de columnas cruzadas


🟡 Medios (observabilidad, robustez y mantenimiento)


10. Logging DEBUG suprimido
configuracion_logs_00.py: configurar_logger() y logger_ingesta() fijan nivel INFO. La documentación dice que el detalle queda en DEBUG, pero todos los logger.debug(...) (auditoría de datasets, exportación, huecos, etc.) nunca se escriben.


R= q se escriban


11. Reintentos incompletos de sentimiento
_get_sentimiento_con_reintentos() (L147–181) solo reintenta 418/429 y excepciones. Un 5xx devuelve la respuesta y se registra fallo; el sentimiento incompleto se marca, pero el snapshot se exporta y Gemini corre igual.

R= q se reintente y se pueda reparar si parte del proceso fallo


12. El snapshot elegido no se propaga a Gemini
orchestrator_01._ejecutar_gemini() registra snapshot.name pero no lo pasa al suborquestador. suborquestador_00.py vuelve a resolver el par por nombre de archivo. Si hay otra corrida o más archivos, la bitácora/gráfica puede referenciar uno distinto al validado.


R= corrigelo


13. Códigos de salida tratados como éxito en el launcher
launcher.sh sale con 0 para códigos 21 (Gemini omitido) y 22 (gráfica fallida). Si BTC falla pero otro símbolo se procesa, el pipeline puede terminar en 21/22 y systemd no marcar el fallo.


R= que marque el fallo


14. Rendimiento y memoria
cargar_estado_klines() lee el dataset completo cada corrida por timeframe y símbolo; concatenar_dataset() arma el DataFrame completo aun cuando la escritura es incremental.
Funding se descarga completo (hasta 3.6 años) en cada corrida.
Con 3 años de 5m (~315k filas × ~40 columnas) y 6 símbolos, el costo crece de forma lineal y ya puede ser pesado.


R= ya no es necesario cargar 3 años de 5 min o 3 años de cualquier temporalidad, reduce las cargas... recuerda q las reparaciones de datos solo son de 8 dias hacia adelante, lo escrito y anterior a 8 dias ya no deberia sufrir modificacion o reparacion


15. Configuración de timeframes dispersa
TIMEFRAMES, INTERVALO_MS, FILAS_POR_TF, DIAS_LOTE_KLINES, MINUTOS_POR_TF, CALENTAMIENTO_POR_TF y defaults de CLI están duplicados en varios módulos.
Agregar o cambiar un timeframe exige tocar 5–7 archivos y es fácil dejar 30m a medias.


R= alinea toda la configuracion de timeframes, nombres de variables, funciones y demas... todo deberia ser sencillo, hay 3 temporalidades, las 3 generan su propio dataset y su propio snapshot, no hay cruces de datos entre datasets ni validaciones cruzadas...


16. Huecos intermedios no se auditan
detectar_huecos() solo se aplica a la cola reciente (df_old). No hay auditoría periódica de cobertura histórica completa por timeframe.


R=  huecos intermedios entre la historia o reparaciones en datos mayores a 8 dias no se requieren, lo escrito queda escrito en piedra

17. Cobertura de pruebas insuficiente
El motor solo tiene test_export_outputs.py (12 pruebas). No hay pruebas de consolidador_datos_03.py, almacenamiento_csv_04.py, orquestador_motor_datos_01.py, descargador_binance_02.py, backfill_sentimiento_vision_07.py, frescura de snapshots ni exportación parcial/atómica.

R= si los scripts de pruebas pueden ser eliminados, eliminalos


⚪ Bajos / deuda técnica
descarga_klines_vision_06.py descarga los ZIP y los descarta (script legacy/muerto), sin reintentos ni rate limit; puede confundir la operación.


R= implementa 1 reintento maximo y un rate limit conservador

La bitácora (registra_envia_respuesta_09.py) solo registra el snapshot 5m; si se integra 30m, habría que ampliar el registro.

R= manten sin cambios

OnCalendar=hourly con Persistent=true: a en punto la vela horaria actual está en formación; conviene documentar o reintentar tras una espera mínima.


R= mantener
