"""calibracion_04.py: Diagnóstico de las regiones fijas. No hace clics.

Captura la pantalla, guarda una copia en /tmp/opencode y muestra las métricas
que usa el orquestador. Sirve para recalibrar config_00.py si cambia la UI.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

import navegador_01 as navegador
import pantalla_02 as pantalla
from log_00 import configurar_logging_gemini, logger_gemini

LOGGER = logger_gemini("calibracion")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Captura y mide las regiones fijas de Gemini sin hacer clics."
    )
    parser.add_argument(
        "--guardar",
        type=Path,
        default=Path("/tmp/opencode/gemini_calibracion.png"),
        help="Ruta donde guardar la captura de diagnóstico.",
    )
    args = parser.parse_args()
    configurar_logging_gemini(logging.DEBUG)
    inicio = time.perf_counter()
    LOGGER.info("===== Inicio de calibración: guardar=%s =====", args.guardar)

    try:
        ventana = navegador.abrir_o_enfocar_chrome()
        navegador.esperar_pagina_gemini(ventana)
        imagen = pantalla.capturar_pantalla()
    except (
        navegador.ErrorNavegador,
        pantalla.ErrorCaptura,
    ) as exc:
        codigo = getattr(exc, "codigo", 1)
        LOGGER.error("Calibración fallida: %s (codigo=%d)", exc, codigo)
        print(f"[ERROR] {exc}")
        return codigo

    args.guardar.parent.mkdir(parents=True, exist_ok=True)
    imagen.save(args.guardar)

    datos = pantalla.medidas(imagen)
    datos["ventana"] = ventana.id_hex
    datos["titulo"] = ventana.titulo
    datos["captura"] = str(args.guardar)
    LOGGER.info(
        "Calibración completada: ventana=%s titulo=%r captura=%s "
        "tamano=%s pagina_visible=%s expandido=%s wordmark_stddev=%s "
        "panel_texto_stddev=%s icono_bbox=%s duracion_s=%.2f",
        ventana.id_hex,
        ventana.titulo,
        args.guardar,
        datos.get("tamano_captura"),
        datos.get("pagina_gemini_visible"),
        datos.get("panel_expandido"),
        datos.get("wordmark_stddev"),
        datos.get("panel_texto_stddev"),
        datos.get("icono_gemini_bbox"),
        time.perf_counter() - inicio,
    )
    print(json.dumps(datos, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
