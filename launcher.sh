#!/usr/bin/env bash

BOT_DIR="/home/julioc/Documentos/BinanceDataScience"
VENV_DIR="$BOT_DIR/venv"
REQ_FILE="$BOT_DIR/requirements.txt"
HASH_FILE="$BOT_DIR/logs/.requirements.hash"
MAIN_SCRIPT="$BOT_DIR/orchestrator_01.py"
GUI_SCRIPT="$BOT_DIR/gui_countdown_00.py"
ORQUESTADOR_LOG="$BOT_DIR/logs/orquestador.log"

# Horas locales en las que se ingieren las alts (el resto: solo BTC).
HORAS_ALTS="10 16 21"

mkdir -p "$BOT_DIR/logs"
exec >> "$ORQUESTADOR_LOG" 2>&1

# Lock compartido con el bot de Telegram: una sola ejecución del pipeline.
LOCK_FILE="$BOT_DIR/logs/pipeline.lock"
if command -v flock >/dev/null 2>&1; then
    if exec 9>>"$LOCK_FILE"; then
        if ! flock -n 9; then
            echo "[$(date '+%Y-%m-%d %H:%M:%S')] [SKIP] Ya hay una ejecución del pipeline en curso."
            exit 0
        fi
    else
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [WARN] No se pudo abrir el lock; se ejecuta sin lock."
    fi
else
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [WARN] flock no disponible; sin lock de concurrencia."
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
#    0 = solo descarga, 2 = descarga + Gemini, 1 = cancelar (timeout = 2).
echo "[GUI] Evaluando disponibilidad de pantalla para cuenta regresiva..."
GEMINI_FLAGS=""
if [ -n "$DISPLAY" ] && xset q >/dev/null 2>&1; then
    "$VENV_DIR/bin/python3" "$GUI_SCRIPT"
    GUI_CODE=$?

    case "$GUI_CODE" in
        0)
            echo "[INFO] Modo elegido: solo descarga (sin Gemini)."
            GEMINI_FLAGS="--sin-gemini"
            ;;
        2)
            echo "[INFO] Modo elegido: descarga + Gemini."
            ;;
        1)
            echo "[INFO] Proceso cancelado por el usuario desde la interfaz gráfica."
            exit 0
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

# 3.b Cadencia por símbolo (solo bajo systemd).
#     BTC se ingiere cada hora; las alts, solo en HORAS_ALTS. Las ejecuciones
#     manuales (sin INVOCATION_ID) procesan todos los pares.
SCHEDULE_FLAGS=""
if [ -n "${INVOCATION_ID:-}" ]; then
    HOUR=$(date +%H)
    case " $HORAS_ALTS " in
        *" $HOUR "*)
            echo "[SCHEDULE] Ventana de alts ($HOUR): se procesan todos los pares."
            ;;
        *)
            SCHEDULE_FLAGS="--symbols BTCUSDT"
            echo "[SCHEDULE] Fuera de ventana de alts ($HOUR): solo BTCUSDT."
            ;;
    esac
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
if [ $EXIT_CODE -eq 0 ]; then
    echo "[FIN] Proceso terminado con éxito."
else
    echo "[ERROR] Falló con código $EXIT_CODE."
    exit $EXIT_CODE
fi
