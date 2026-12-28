#!/usr/bin/env bash
# =============================================================================
# preparar_entorno.sh — Prepara venv, dependencias y sintaxis del pipeline.
#
# Uso: source preparar_entorno.sh
# Exporta PROJECT_ROOT y PYTHON_PIPELINE. No ejecuta el pipeline.
# =============================================================================
set -Eeuo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$PROJECT_ROOT/venv"
REQ_FILE="$PROJECT_ROOT/requirements.txt"
HASH_FILE="$PROJECT_ROOT/logs/.requirements.hash"
MAIN_SCRIPT="$PROJECT_ROOT/orchestrator_01.py"
GEMINI_SCRIPT="$PROJECT_ROOT/gemini_screen_control_v2/suborquestador_00.py"

mkdir -p "$PROJECT_ROOT/logs"

if [ ! -d "$VENV_DIR" ]; then
    echo "[ENV] Creando venv del pipeline en $VENV_DIR"
    python3 -m venv "$VENV_DIR"
    "$VENV_DIR/bin/pip" install --upgrade pip
fi

if [ -f "$REQ_FILE" ]; then
    CURRENT_HASH="$(md5sum "$REQ_FILE" | awk '{print $1}')"
    PREV_HASH=""
    [ -f "$HASH_FILE" ] && PREV_HASH="$(cat "$HASH_FILE")"

    if [ "$CURRENT_HASH" != "$PREV_HASH" ]; then
        echo "[PIP] Actualizando dependencias..."
        "$VENV_DIR/bin/pip" install --upgrade pip
        if "$VENV_DIR/bin/pip" install -r "$REQ_FILE"; then
            echo "$CURRENT_HASH" > "$HASH_FILE"
            echo "[PIP] Dependencias sincronizadas correctamente."
        else
            echo "[ERROR] Falló la instalación de dependencias con pip."
            return 1
        fi
    fi
fi

PYTHON_PIPELINE="$VENV_DIR/bin/python3"
echo "[CHECK] Verificando sintaxis de $(basename "$MAIN_SCRIPT") y $(basename "$GEMINI_SCRIPT")..."
if ! "$PYTHON_PIPELINE" -m py_compile "$MAIN_SCRIPT" "$GEMINI_SCRIPT"; then
    echo "[ERROR] Fallo de sintaxis. Abortando."
    return 1
fi

export PROJECT_ROOT PYTHON_PIPELINE