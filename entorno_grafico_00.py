"""entorno_grafico_00.py: Prepara DISPLAY/XAUTHORITY para scripts gráficos.

Helper de solo biblioteca estándar para que el orquestador, el wrapper de
Telegram y el suborquestador Gemini resuelvan la sesión X11 de la misma forma,
incluso cuando se ejecutan desde systemd sin variables gráficas heredadas.
"""

from __future__ import annotations

import os
from pathlib import Path

DISPLAY_POR_DEFECTO = ":0"


def _xauthority_legible(ruta: str | Path) -> bool:
    """True si la ruta apunta a un archivo de autorización X11 legible."""
    try:
        archivo = Path(ruta)
        return archivo.is_file() and os.access(archivo, os.R_OK)
    except OSError:
        return False


def preparar_entorno_grafico() -> None:
    """Define DISPLAY/XAUTHORITY si faltan o la ruta actual no es legible."""
    if not os.environ.get("DISPLAY"):
        os.environ["DISPLAY"] = DISPLAY_POR_DEFECTO
    actual = os.environ.get("XAUTHORITY")
    if actual and _xauthority_legible(actual):
        return

    xauthority = Path.home() / ".Xauthority"
    if _xauthority_legible(xauthority):
        os.environ["XAUTHORITY"] = str(xauthority)
        return

    try:
        candidatos = sorted(Path("/tmp").glob("xauth_*"))
    except OSError:
        candidatos = []
    for candidato in candidatos:
        try:
            if candidato.is_file() and candidato.stat().st_uid == os.getuid():
                os.environ["XAUTHORITY"] = str(candidato)
                return
        except OSError:
            continue
