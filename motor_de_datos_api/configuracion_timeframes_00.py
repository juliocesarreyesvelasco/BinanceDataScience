"""configuracion_timeframes_00.py: Fuente única de temporalidades del motor.

Las tres temporalidades (5m, 30m y 12h) son independientes: cada una tiene su
propio dataset y su propio snapshot. No hay remuestreo ni columnas cruzadas.
Cualquier cambio de timeframes, ventanas o filas debe hacerse aquí.
"""

from __future__ import annotations

TIEMPOS = ["5m", "30m", "12h"]
TIMEFRAMES = TIEMPOS
TIMEFRAMES_POR_DEFECTO = list(TIMEFRAMES)

INTERVALO_MS = {
    "5m": 300_000,
    "30m": 1_800_000,
    "12h": 43_200_000,
}

MINUTOS_POR_TF = {
    "5m": 5,
    "30m": 30,
    "12h": 720,
}

# Filas que exporta cada snapshot.
FILAS_POR_TF = {
    "5m": 288,   # 24 h
    "30m": 576,  # 12 días
    "12h": 56,   # 28 días
}

# Filas previas a la ventana exportada para calcular indicadores sin NaN.
CALENTAMIENTO_POR_TF = {
    "5m": 144,
    "30m": 24,
    "12h": 24,
}

# Tamaño de lote para descargar klines históricas desde la API.
DIAS_LOTE_KLINES = {
    "5m": 30,
    "30m": 30,
    "12h": 180,
}

ANOS_HISTORIA = 3
# Solo la cola reciente se recalcula; lo anterior es historia inmutable.
DIAS_RECONSTRUCCION_COLA = 8
RETENCION_DIAS_SENTIMIENTO = 28

# Inicio histórico fijo por timeframe (ISO 8601 UTC).
INICIO_HISTORICO = {
    "12h": "2023-05-20T12:00:00+00:00",
}


def validar_timeframe(tf: str) -> str:
    if tf not in INTERVALO_MS:
        raise ValueError(f"Timeframe no soportado: {tf!r}. Válidos: {TIMEFRAMES}")
    return tf


def intervalo_ms(tf: str) -> int:
    return INTERVALO_MS[validar_timeframe(tf)]


def minutos_timeframe(tf: str) -> int:
    return MINUTOS_POR_TF[validar_timeframe(tf)]


def inicio_vela_actual_ms(tf: str, ahora_ms: int) -> int:
    """Inicio (open_time) de la vela que aún se está formando en `ahora_ms`."""
    intervalo = intervalo_ms(tf)
    return (int(ahora_ms) // intervalo) * intervalo


def piso_ultima_vela_cerrada_ms(tf: str, ahora_ms: int) -> int:
    """open_time de la última vela cerrada en `ahora_ms`."""
    return inicio_vela_actual_ms(tf, ahora_ms) - intervalo_ms(tf)
