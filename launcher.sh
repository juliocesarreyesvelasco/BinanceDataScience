#!/usr/bin/env bash

BOT_DIR="/home/julioc/Documentos/BinanceDataScience"
VENV_DIR="$BOT_DIR/venv"
REQ_FILE="$BOT_DIR/requirements.txt"
HASH_FILE="$BOT_DIR/logs/.requirements.hash"
MAIN_SCRIPT="$BOT_DIR/orchestrator_01.py"
GUI_SCRIPT="$BOT_DIR/gui_countdown_00.py"
ORQUESTADOR_LOG="$BOT_DIR/logs/orquestador.log"

# Horas locales en las que el timer puede ingerir alts (el resto: solo BTC).
HORAS_ALTS="10 18"

# Modo no interactivo: fuerza solo descarga y omite la cuenta regresiva.
SIN_GUI=0
if [ "${1:-}" = "--sin-gui" ]; then
    SIN_GUI=1
elif [ $# -gt 0 ]; then
    echo "Uso: $0 [--sin-gui]" >&2
    exit 2
fi

mkdir -p "$BOT_DIR/logs"
exec >> "$ORQUESTADOR_LOG" 2>&1

# Lock compartido con el bot de Telegram: una sola ejecución del pipeline.
# Debe coincidir con PROJECT_ROOT / "logs" / "pipeline.lock" en
# telegram_control/control_orchestrator_01.py.
LOCK_FILE="$BOT_DIR/logs/pipeline.lock"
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
echo "[$(date '+%Y-%m-%d %H:%M:%S')] INICIO: systemd timer"

export DISPLAY=":0"

if [ -r "/home/julioc/.Xauthority" ]; then
    export XAUTHORITY="/home/julioc/.Xauthority"
else
    AUTH_TMP=$(find /tmp -maxdepth 2 -name "xauth_*" -user julioc 2>/dev/null | head -n 1)
    [ -n "$AUTH_TMP" ] && export XAUTHORITY="$AUTH_TMP"
fi

# 1. Entorno virtual
if [ ! -d "$VENV_DIR" ]; then
    python3 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/pip" install --upgrade pip
fi

source "$VENV_DIR/bin/activate"

# 2. Dependencias
if [ -f "$REQ_FILE" ]; then
    CURRENT_HASH=$(md5sum "$REQ_FILE" | awk '{print $1}')
    PREV_HASH=""
    [ -f "$HASH_FILE" ] && PREV_HASH=$(cat "$HASH_FILE")

    if [ "$CURRENT_HASH" != "$PREV_HASH" ]; then
        echo "[PIP] Actualizando dependencias..."
        "$VENV_DIR/bin/pip" install --upgrade pip
        if "$VENV_DIR/bin/pip" install -r "$REQ_FILE"; then
            echo "$CURRENT_HASH" > "$HASH_FILE"
            echo "[PIP] Dependencias sincronizadas correctamente."
        else
            echo "[ERROR] Falló la instalación de dependencias con pip."
            exit 1
        fi
    fi
fi

# 3. INTERFAZ GRÁFICA: cuenta regresiva con 3 opciones
#    0 = solo descarga, 2 = descarga + Gemini, 1 = cancelar (timeout = 2),
#    3 = error gráfico (fallback a solo descarga).
pantalla_bloqueada() {
    command -v loginctl >/dev/null 2>&1 || return 1
    for sesion in $(loginctl list-sessions --no-legend 2>/dev/null | awk '{print $1}'); do
        estado=$(loginctl show-session "$sesion" -p LockedHint --value 2>/dev/null)
        [ "$estado" = "yes" ] && return 0
    done
    return 1
}

echo "[GUI] Evaluando disponibilidad de pantalla para cuenta regresiva..."
GEMINI_FLAGS=""
FORZAR_BTC_GEMINI=0
if [ "$SIN_GUI" -eq 1 ]; then
    echo "[GUI] Modo --sin-gui: solo descarga, sin cuenta regresiva."
    GEMINI_FLAGS="--sin-gemini"
elif pantalla_bloqueada; then
    echo "[GUI] Pantalla bloqueada: se omite Gemini y solo se ejecuta la descarga."
    GEMINI_FLAGS="--sin-gemini"
elif [ -n "$DISPLAY" ] && xset q >/dev/null 2>&1; then
    "$VENV_DIR/bin/python3" "$GUI_SCRIPT"
    GUI_CODE=$?

    case "$GUI_CODE" in
        0)
            echo "[INFO] Modo elegido: solo descarga (sin Gemini)."
            GEMINI_FLAGS="--sin-gemini"
            ;;
        2)
            echo "[INFO] Modo elegido: descarga + Gemini (solo BTCUSDT)."
            GEMINI_FLAGS="--forzar-gemini"
            FORZAR_BTC_GEMINI=1
            ;;
        1)
            echo "[INFO] Proceso cancelado por el usuario desde la interfaz gráfica."
            exit 0
            ;;
        3)
            echo "[WARN] Falló la cuenta regresiva gráfica; se ejecuta solo la descarga."
            GEMINI_FLAGS="--sin-gemini"
            ;;
        *)
            echo "[WARN] Código de salida inesperado de la GUI ($GUI_CODE). Se ejecuta solo la descarga."
            GEMINI_FLAGS="--sin-gemini"
            ;;
    esac
else
    echo "[GUI] Servidor X11 no accesible. Continuando en modo backend (sin Gemini)."
    GEMINI_FLAGS="--sin-gemini"
fi

# 3.b Cadencia por símbolo.
#     - Telegram y las ejecuciones manuales del launcher: siempre BTCUSDT.
#     - Timer: BTCUSDT salvo a las 10:00 y 18:00, cuando puede incluir alts.
#     - "Descarga + Gemini": siempre BTCUSDT (se fuerza más abajo).
SCHEDULE_FLAGS="--symbols BTCUSDT"
if [ -n "${INVOCATION_ID:-}" ]; then
    HOUR=$(date +%H)
    case " $HORAS_ALTS " in
        *" $HOUR "*)
            SCHEDULE_FLAGS=""
            echo "[SCHEDULE] Ventana de alts ($HOUR): se procesan todos los pares."
            ;;
        *)
            echo "[SCHEDULE] Fuera de ventana de alts ($HOUR): solo BTCUSDT."
            ;;
    esac
else
    echo "[SCHEDULE] Ejecución manual: solo BTCUSDT."
fi

# Descarga + Gemini siempre limita la ingesta a BTCUSDT, incluso en horas de
# alts o en ejecuciones manuales (sin INVOCATION_ID).
if [ "$FORZAR_BTC_GEMINI" -eq 1 ]; then
    SCHEDULE_FLAGS="--symbols BTCUSDT"
    echo "[SCHEDULE] Descarga + Gemini: se fuerza solo BTCUSDT (sin alts)."
fi

# 4. Verificación de sintaxis
echo "[CHECK] Verificando sintaxis de $(basename "$MAIN_SCRIPT")..."
if ! "$VENV_DIR/bin/python3" -m py_compile "$MAIN_SCRIPT"; then
    echo "[ERROR] Fallo de sintaxis. Abortando."
    exit 1
fi

# 5. Ejecución del orquestador maestro
echo "[RUN] Ejecutando orquestador maestro${SCHEDULE_FLAGS:+ con flags: $SCHEDULE_FLAGS}${GEMINI_FLAGS:+ $GEMINI_FLAGS}..."
"$VENV_DIR/bin/python3" "$MAIN_SCRIPT" $SCHEDULE_FLAGS $GEMINI_FLAGS

EXIT_CODE=$?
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
        echo "[WARN] Descarga completada; Gemini no se ejecutó."
        exit 0
        ;;
    *)
        echo "[ERROR] Falló con código $EXIT_CODE."
        exit $EXIT_CODE
        ;;
esac
