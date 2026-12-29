#!/usr/bin/env bash
# =============================================================================
# launcher.sh — Prepara el entorno y ejecuta el orquestador del pipeline.
#
# Uso:
#   ./launcher.sh             # Cuenta regresiva; ejecución manual solo BTC.
#   ./launcher.sh --sin-gui   # Sin GUI; solo descarga BTC (pruebas/manual).
#   ./launcher.sh --timer     # Invocado por systemd: aplica cadencia de alts.
# =============================================================================
set -Eeuo pipefail

BOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
MAIN_SCRIPT="$BOT_DIR/orchestrator_01.py"
GUI_SCRIPT="$BOT_DIR/gui_countdown_00.py"
ORQUESTADOR_LOG="$BOT_DIR/logs/orquestador.log"
LOCK_FILE="$BOT_DIR/logs/pipeline.lock"

SIN_GUI=0
MODO_TIMER=0
case "${1:-}" in
    "")
        ;;
    --sin-gui)
        SIN_GUI=1
        ;;
    --timer)
        MODO_TIMER=1
        ;;
    *)
        echo "Uso: $0 [--sin-gui|--timer]" >&2
        exit 2
        ;;
esac

mkdir -p "$BOT_DIR/logs"
exec >> "$ORQUESTADOR_LOG" 2>&1

# Lock compartido con el bot de Telegram: una sola ejecución del pipeline.
# Debe coincidir con PROJECT_ROOT / "logs" / "pipeline.lock" en
# telegram_control/control_orchestrator_01.py.
if ! command -v flock >/dev/null 2>&1; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [ERROR] Falta flock; no se ejecuta sin exclusión mutua."
    exit 1
fi
if ! exec 9>>"$LOCK_FILE"; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [ERROR] No se pudo abrir $LOCK_FILE; no se ejecuta sin lock."
    exit 1
fi
if ! flock -n 9; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [SKIP] Ya hay una ejecución del pipeline en curso."
    exit 0
fi

echo "================================================="
printf '[%s] INICIO: %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" \
    "$([ "$MODO_TIMER" -eq 1 ] && echo 'systemd timer' || echo 'ejecución manual')"

# shellcheck source=preparar_entorno.sh
source "$BOT_DIR/preparar_entorno.sh"

export DISPLAY=":0"
if [ -r "/home/julioc/.Xauthority" ]; then
    export XAUTHORITY="/home/julioc/.Xauthority"
else
    AUTH_TMP=$(find /tmp -maxdepth 2 -name "xauth_" -user julioc 2>/dev/null | head -n 1)
    [ -n "$AUTH_TMP" ] && export XAUTHORITY="$AUTH_TMP"
fi

pantalla_bloqueada() {
    command -v loginctl >/dev/null 2>&1 || return 1
    local sesion estado
    while read -r sesion _; do
        [ -n "$sesion" ] || continue
        estado=$(loginctl show-session "$sesion" -p LockedHint --value 2>/dev/null)
        [ "$estado" = "yes" ] && return 0
    done < <(loginctl list-sessions --no-legend 2>/dev/null)
    return 1
}

# La decisión de SÍMBOLOS pertenece al orquestador (--timer). Aquí solo se
# decide si se ejecuta Gemini.
GEMINI_FLAGS=()
if [ "$SIN_GUI" -eq 1 ]; then
    echo "[GUI] Modo --sin-gui: solo descarga, sin cuenta regresiva."
    GEMINI_FLAGS=(--sin-gemini)
elif pantalla_bloqueada; then
    echo "[GUI] Pantalla bloqueada: se omite Gemini y solo se ejecuta la descarga."
    GEMINI_FLAGS=(--sin-gemini)
elif [ -n "$DISPLAY" ] && xset q >/dev/null 2>&1; then
    if "$PYTHON_PIPELINE" "$GUI_SCRIPT"; then
        GUI_CODE=0
    else
        GUI_CODE=$?
    fi

    case "$GUI_CODE" in
        0)
            echo "[INFO] Modo elegido: solo descarga (sin Gemini)."
            GEMINI_FLAGS=(--sin-gemini)
            ;;
        2)
            echo "[INFO] Modo elegido: descarga + Gemini (solo BTCUSDT)."
            GEMINI_FLAGS=(--forzar-gemini)
            ;;
        4)
            echo "[INFO] Modo elegido: descarga + gráfica (solo BTCUSDT, sin Gemini)."
            GEMINI_FLAGS=(--sin-gemini --enviar-grafica)
            ;;
        1)
            echo "[INFO] Proceso cancelado por el usuario desde la interfaz gráfica."
            exit 0
            ;;
        3)
            echo "[WARN] Falló la cuenta regresiva gráfica; se ejecuta solo la descarga."
            GEMINI_FLAGS=(--sin-gemini)
            ;;
        *)
            echo "[WARN] Código de salida inesperado de la GUI ($GUI_CODE). Se ejecuta solo la descarga."
            GEMINI_FLAGS=(--sin-gemini)
            ;;
    esac
else
    echo "[GUI] Servidor X11 no accesible. Continuando en modo backend (sin Gemini)."
    GEMINI_FLAGS=(--sin-gemini)
fi

TIMER_FLAGS=()
if [ "$MODO_TIMER" -eq 1 ]; then
    TIMER_FLAGS=(--timer)
fi

echo "[RUN] Ejecutando orquestador maestro con flags:${TIMER_FLAGS:+ ${TIMER_FLAGS[*]}}${GEMINI_FLAGS:+ ${GEMINI_FLAGS[*]}}..."
if "$PYTHON_PIPELINE" "$MAIN_SCRIPT" "${TIMER_FLAGS[@]}" "${GEMINI_FLAGS[@]}"; then
    EXIT_CODE=0
else
    EXIT_CODE=$?
fi

case "$EXIT_CODE" in
    0)
        echo "[FIN] Descarga completada (sin Gemini)."
        exit 0
        ;;
    20)
        echo "[FIN] Descarga + Gemini completados."
        exit 0
        ;;
    21)
        echo "[ERROR] Descarga completada; Gemini no se ejecutó (fallo)."
        exit 21
        ;;
    22)
        echo "[ERROR] Descarga completada; la gráfica no se pudo generar o enviar (fallo)."
        exit 22
        ;;
    *)
        echo "[ERROR] Falló con código $EXIT_CODE."
        exit "$EXIT_CODE"
        ;;
esac