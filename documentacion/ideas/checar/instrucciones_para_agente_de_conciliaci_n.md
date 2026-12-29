# Instrucciones para agente de conciliación de reportes

## Objetivo
Conciliar `report.csv` contra el reporte de referencia en Excel (`Productividad.xlsx` hoja `Ordenes con unidades rechazad_4`) hasta identificar la regla de negocio exacta que logre **match al 100%** en registros y la informacion contenida

## Regla de ahorro de tokens y parada obligatoria (STOP)
- **Detente y reporta** al cumplirse **cualquiera** de estas condiciones:
  1. Se logra **match al 100%** en el corte evaluado (y valida contra el total completo).
  2. Se completan **máximo 7 iteraciones** de hipótesis sin reducir la diferencia neta.
  3. Falta un archivo fuente, columna clave o esquema necesario para comprobar la hipótesis.
- **No** imprimas filas completas ni dumps grandes; muestra solo conteos, sumas y un top de diferencias (máx. 10 filas).
- **No** reescribas todo el SQL completo en cada turno; entrega solo el parche/predicado modificado.

## Ejercicios realizados y diferencias encontradas


### 2. Corte 1 día, 1 tienda, 1 usuario (`2026-12-20`, Centro, `bgonzalezmo@ph.com.mx`)
- **Resultado:** 5 de 6 registros coinciden (1 ud. c/u).
- **Diferencia:** Sobra `Orden 4015992010`, `SKU 39423431` (`10` uds., `Sin motivo especificado`) en CSV (`15` vs `5` uds.).

### 3. Corte 1 día, 1 tienda, todos los usuarios, sin `Sin motivo especificado` (`2026-12-20`, Centro)
- **Resultado:** 12 de 17 llaves coinciden; CSV `18.0` uds. vs XLSX `20` uds. (dif. `-2`).
- **Diferencias clave:**
  - `Mercancía exhibición`, `Mercancía vendida` y `Proceso de tienda` ya cuadran exactos.
  - Desfase concentrado en `Sin mercancía física`: faltan en CSV `2016150621` (`45548456`, 1 ud.) y `5016157337` (`31702130`, 4 uds.) de `ISRAEL DIAZ MENDEZ`; sobran en CSV `3016057509` (1 ud.), `5016136411` (1 ud.) y `5016140448` (1 ud.).

## Protocolo de ejecución (máx. 7 ciclos)
1. **Aislar `Sin motivo especificado`:** confirma si el Excel excluye nulos/vacíos o filtra un tipo de evento/estatus específico.
2. **Auditar las 5 órdenes discrepantes del 2026-12-20:** revisa timestamps de short/actualización, deduplicación por línea y homologación de usuario (`correo` vs `nombre`).
3. **Formalizar regla de negocio:** resume en 3–5 viñetas el filtro exacto (`WHERE` / `QUALIFY` / mapeo) y **detente** para aprobación humana.
