#!/usr/bin/env bash
# =============================================================================
# run.sh — Arranca el bot de control de Telegram con su propio venv.
#
# Aislado del pipeline: no usa el venv ni las dependencias de la raíz. Solo
# comparte con el pipeline el lock `../logs/pipeline.lock`, que administra el
# orquestador del bot.
#
# Uso:
#   ./run.sh            # crea/actualiza el venv y arranca el bot
#   ./run.sh --check    # solo prepara el venv y valida sintaxis
# =============================================================================
set -Eeuo pipefail

CONTROL_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname -- "$CONTROL_DIR")"
LOG_DIR="$PROJECT_ROOT/logs"
VENV_DIR="$CONTROL_DIR/venv"
REQ_FILE="$CONTROL_DIR/requirements.txt"
HASH_FILE="$LOG_DIR/.telegram_requirements.hash"
LOG_FILE="$LOG_DIR/telegram.log"
ENV_FILE="$CONTROL_DIR/.env"
BOT_SCRIPT="$CONTROL_DIR/telegram_bot_01.py"
ORCH_SCRIPT="$CONTROL_DIR/control_orchestrator_01.py"
INSTANCE_LOCK="$LOG_DIR/telegram_bot.lock"

CHECK_ONLY=0
if [[ "${1:-}" == "--check" ]]; then
    CHECK_ONLY=1
elif [[ $# -gt 0 ]]; then
    echo "Uso: $0 [--check]" >&2
    exit 2
fi

mkdir -p "$LOG_DIR"

command -v flock >/dev/null 2>&1 || {
    echo "[ERROR] Falta flock (util-linux). Instala con: sudo apt-get install -y util-linux" >&2
    exit 1
}

if (( ! CHECK_ONLY )); then
    # Todo el ciclo de vida del bot va al log único.
    exec >> "$LOG_FILE" 2>&1

    # Instancia única: evita dos pollers del mismo token.
    exec 8>"$INSTANCE_LOCK"
    if ! flock -n 8; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [SKIP] Otra instancia del bot está activa."
        exit 0
    fi
fi

if [[ ! -f "$ENV_FILE" ]]; then
    echo "[ERROR] No existe $ENV_FILE. Copia .env.example y completa los tokens." >&2
    exit 1
fi

for key in TELEGRAM_BOT_TOKEN TELEGRAM_CONTROL_CHAT_ID; do
    if ! grep -Eq "^[[:space:]]*${key}[[:space:]]*=[[:space:]]*[^[:space:]#]" "$ENV_FILE"; then
        echo "[ERROR] $key ausente o vacío en $ENV_FILE" >&2
        exit 1
    fi
done

ENV_MODE="$(stat -c '%a' "$ENV_FILE")"
if (( (8#$ENV_MODE & 8#077) != 0 )); then
    echo "[WARN] $ENV_FILE tiene modo $ENV_MODE; recomendado: chmod 600 $ENV_FILE" >&2
fi

command -v python3 >/dev/null 2>&1 || { echo "[ERROR] python3 no está instalado." >&2; exit 1; }
python3 -c 'import venv' >/dev/null 2>&1 || {
    echo "[ERROR] Falta python3-venv. Instala con: sudo apt-get install -y python3-venv" >&2
    exit 1
}

if [[ ! -d "$VENV_DIR" ]]; then
    echo "[INFO] Creando venv del bot en $VENV_DIR"
    python3 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/python" -m pip install --upgrade pip
fi

CURRENT_HASH="$(md5sum "$REQ_FILE" | awk '{print $1}')"
PREV_HASH=""
if [[ -f "$HASH_FILE" ]]; then
    PREV_HASH="$(cat "$HASH_FILE")"
fi
if [[ "$CURRENT_HASH" != "$PREV_HASH" ]]; then
    echo "[INFO] Instalando dependencias del bot..."
    "$VENV_DIR/bin/python" -m pip install --upgrade pip
    "$VENV_DIR/bin/python" -m pip install -r "$REQ_FILE"
    echo "$CURRENT_HASH" > "$HASH_FILE"
fi

"$VENV_DIR/bin/python" -m py_compile "$BOT_SCRIPT" "$ORCH_SCRIPT"

if (( CHECK_ONLY )); then
    echo "[OK] Entorno del bot listo."
    exit 0
fi

echo "================================================="
echo "[$(date '+%Y-%m-%d %H:%M:%S')] INICIO: bot de control Telegram"
exec "$VENV_DIR/bin/python" "$BOT_SCRIPT"
