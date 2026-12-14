"""orquestador_00.py: Control de pantalla de Gemini (primer incremento).

Flujo:
1. Abre o enfoca Google Chrome.
2. Espera a que la página de Gemini esté visible.
3. Si la sesión de Google está cerrada, la inicia con clics fijos.
4. Verifica el panel izquierdo; si está colapsado, lo expande con un clic fijo.
5. Abre el cuaderno TradingBitcoin y adjunta el snapshot 5m más reciente,
   localizándolo por OCR y verificando la tarjeta del composer.

El detalle de ventana, capturas, clics y métricas se escribe en
`logs/gemini.log`. No se conecta con orchestrator_01.py ni escribe en los logs
del pipeline.
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys
import time
import traceback
from datetime import datetime

import alertas_07 as alertas
import config_00 as cfg
import cuaderno_08 as cuaderno
import entrada_03 as entrada
import navegador_01 as navegador
import ocr_06 as ocr
import panel_03 as panel
import pantalla_02 as pantalla
import prompt_09 as prompt
import respuesta_10 as respuesta
import sesion_05 as sesion
from log_00 import configurar_logging_gemini, logger_gemini

LOGGER = logger_gemini("orquestador")


def _parsear_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Verifica Chrome, Gemini y el panel izquierdo."
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica los mensajes DEBUG del módulo en stderr.",
    )
    return parser.parse_args()


def _log(mensaje: str) -> None:
    linea = f"[{datetime.now():%H:%M:%S}] {mensaje}"
    print(linea, flush=True)
    LOGGER.info(mensaje)


def _snapshot_5m_mas_reciente():
    carpetas = [cfg.SNAPSHOT_DIR]
    for carpeta in carpetas:
        if not carpeta.is_dir():
            continue
        candidatos = [
            ruta
            for ruta in carpeta.glob(cfg.PATRON_SNAPSHOT_5M)
            if ruta.is_file()
        ]
        if candidatos:
            candidatos.sort(key=lambda ruta: ruta.stat().st_mtime)
            return candidatos[-1]
    raise cuaderno.ErrorCuaderno(
        f"No hay snapshots 5m en {cfg.SNAPSHOT_DIR} "
        f"(patrón {cfg.PATRON_SNAPSHOT_5M!r}). Ejecuta data_ingestion primero."
    )


def _alertar_error(mensaje: str) -> None:
    try:
        captura = pantalla.capturar_pantalla()
        ruta = alertas.notificar_error(captura, mensaje)
        _log(f"Captura de error guardada en {ruta.relative_to(cfg.PROJECT_ROOT)}.")
    except Exception:
        LOGGER.exception("No se pudo guardar o enviar la alerta de error.")


def _cerrar_chrome(motivo: str) -> None:
    """Cierra la ventana de Chrome para no dejar el escritorio a medias."""
    try:
        cerradas = navegador.cerrar_chrome()
        _log(f"Chrome cerrado tras el fallo ({motivo}): {cerradas} ventana(s).")
    except Exception:
        LOGGER.exception("No se pudo cerrar Chrome tras el fallo: %s", motivo)


MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)

PLANTILLA_PROMPT = (
    "{etiqueta} te comparto el archivo CSV en microestructura de 5 minutos, "
    "analiza los datos presentados, haz tu enfasis en la microestructura "
    "actual y proyecta el siguiente movimiento mas probable en base a las "
    "posiciones actuales de los actores del mercado, se breve y directo."
)

PATRON_NOMBRE_SNAPSHOT = re.compile(
    r"Bitcoin_(?P<dia>\d{2})(?P<mes>\d{2})_(?P<hora>\d{2})(?P<minuto>\d{2})_\d+\.csv$"
)


def _etiqueta_snapshot(archivo) -> str:
    """Convierte Bitcoin_DDMM_HHMM_TF.csv en 'D <mes> HH:MM'."""
    coincidencia = PATRON_NOMBRE_SNAPSHOT.match(archivo.name)
    if not coincidencia:
        raise cuaderno.ErrorCuaderno(
            f"No se pudo interpretar la fecha/hora de '{archivo.name}'."
        )
    dia = int(coincidencia["dia"])
    mes = int(coincidencia["mes"])
    if not 1 <= mes <= 12:
        raise cuaderno.ErrorCuaderno(
            f"Mes inválido en '{archivo.name}': {coincidencia['mes']}."
        )
    return (
        f"{dia} {MESES[mes - 1]} "
        f"{coincidencia['hora']}:{coincidencia['minuto']}"
    )


def main() -> int:
    args = _parsear_args()
    configurar_logging_gemini(logging.DEBUG, consola=args.debug)
    inicio = time.perf_counter()
    codigo = cfg.EXIT_INESPERADO

    LOGGER.info(
        "===== Inicio del orquestador Gemini: pid=%s display=%s debug=%s =====",
        os.getpid(),
        os.environ.get("DISPLAY", "(sin definir)"),
        args.debug,
    )

    try:
        if not os.environ.get("DISPLAY"):
            mensaje = (
                "DISPLAY no está definido. Este flujo requiere una sesión X11."
            )
            LOGGER.error(mensaje)
            print(f"[ERROR] {mensaje}", file=sys.stderr, flush=True)
            codigo = cfg.EXIT_ENTORNO
            return codigo

        _log("Abriendo o enfocando Google Chrome...")
        ventana = navegador.abrir_o_enfocar_chrome()
        _log(f"Ventana lista: {ventana.id_hex} — {ventana.titulo or '(sin título)'}")

        _log("Esperando la interfaz de Gemini...")
        navegador.esperar_pagina_gemini(ventana)

        _log("Interfaz detectada. Verificando la sesión de Google...")
        resultado_sesion = sesion.asegurar_sesion_iniciada(ventana)
        if resultado_sesion.ya_activa:
            _log("La sesión de Google ya estaba iniciada.")
        else:
            _log(
                f"Sesión iniciada con {resultado_sesion.clics} clics "
                f"(contraseña: {resultado_sesion.password_caracteres} caracteres)."
            )

        _log("Verificando el panel izquierdo...")
        resultado = panel.asegurar_panel_expandido(ventana)
    except (
        entrada.ErrorEntrada,
        navegador.ErrorNavegador,
        panel.ErrorPanel,
        pantalla.ErrorCaptura,
        sesion.ErrorSesion,
    ) as exc:
        LOGGER.error("Flujo abortado: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        _cerrar_chrome("etapa inicial")
        codigo = getattr(exc, "codigo", cfg.EXIT_INESPERADO)
        return codigo
    except Exception as exc:  # Red de seguridad para no dejar el flujo a medias.
        LOGGER.exception("Fallo inesperado en el orquestador Gemini: %s", exc)
        print(f"[ERROR] Fallo inesperado: {exc}", file=sys.stderr, flush=True)
        traceback.print_exc()
        _cerrar_chrome("etapa inicial")
        codigo = cfg.EXIT_INESPERADO
        return codigo
    else:
        if resultado.clics:
            _log("Panel colapsado detectado; expandido con un clic.")
        else:
            _log("El panel izquierdo ya estaba expandido.")

        _log(f"Estado final: {resultado.estado_final.value}.")

        try:
            archivo = _snapshot_5m_mas_reciente()
            _log(f"Snapshot 5m más reciente: {archivo.name}")
            _log("Abriendo TradingBitcoin y adjuntando el snapshot...")
            adjunto = cuaderno.adjuntar_snapshot_5m(ventana, archivo.name)

            etiqueta = _etiqueta_snapshot(archivo)
            texto_prompt = PLANTILLA_PROMPT.format(etiqueta=etiqueta)
            LOGGER.info("Prompt completo: %s", texto_prompt)
            _log("Escribiendo el prompt y enviándolo con Enter...")
            envio = prompt.escribir_y_enviar(ventana, texto_prompt)
        except (
            cuaderno.ErrorCuaderno,
            ocr.ErrorOCR,
            pantalla.ErrorCaptura,
            prompt.ErrorPrompt,
        ) as exc:
            LOGGER.error("Fallo en el flujo de adjunto/prompt: %s", exc)
            print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
            _alertar_error(str(exc))
            _cerrar_chrome("adjunto/prompt")
            codigo = getattr(exc, "codigo", cfg.EXIT_INESPERADO)
            return codigo
        except Exception as exc:  # Red de seguridad del flujo de adjunto.
            LOGGER.exception("Fallo inesperado en adjunto/prompt: %s", exc)
            print(f"[ERROR] Fallo inesperado: {exc}", file=sys.stderr, flush=True)
            _alertar_error(f"Fallo inesperado: {exc}")
            _cerrar_chrome("adjunto/prompt")
            codigo = cfg.EXIT_INESPERADO
            return codigo

        _log(
            f"Adjunto verificado: {adjunto.archivo} "
            f"(fila OCR y={adjunto.fila_y}, clics={adjunto.clics}, "
            f"verificaciones={adjunto.intentos_verificacion})."
        )
        _log(
            f"Prompt enviado ({envio.caracteres} caracteres, "
            f"verificaciones={envio.intentos_verificacion})."
        )

        _log(
            "Esperando a que Gemini termine la respuesta "
            f"(máximo {cfg.ESPERA_RESPUESTA_S / 60:.0f} min)..."
        )
        try:
            texto = respuesta.esperar_respuesta(ventana)
        except (
            entrada.ErrorEntrada,
            pantalla.ErrorCaptura,
            respuesta.ErrorRespuesta,
        ) as exc:
            LOGGER.error("Fallo al esperar/copiar la respuesta: %s", exc)
            print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
            _alertar_error(str(exc))
            _cerrar_chrome("respuesta")
            codigo = getattr(exc, "codigo", cfg.EXIT_RESPUESTA)
            return codigo
        except Exception as exc:  # Red de seguridad de la etapa de respuesta.
            LOGGER.exception("Fallo inesperado al copiar la respuesta: %s", exc)
            print(f"[ERROR] Fallo inesperado: {exc}", file=sys.stderr, flush=True)
            _alertar_error(f"Fallo inesperado al copiar la respuesta: {exc}")
            _cerrar_chrome("respuesta")
            codigo = cfg.EXIT_INESPERADO
            return codigo

        _log(
            f"Respuesta copiada ({len(texto)} caracteres). "
            "Enviando a Telegram..."
        )
        enviado = alertas.enviar_texto_telegram(texto)
        if enviado:
            estado = (
                f"✅ Gemini OK · snapshot {archivo.name} · "
                f"respuesta {len(texto)} caracteres"
            )
        else:
            estado = (
                f"⚠️ Gemini respondió pero el envío a Telegram falló · "
                f"snapshot {archivo.name} · respuesta {len(texto)} caracteres"
            )
        alertas.notificar_resultado(estado)
        _log(estado)
        codigo = cfg.EXIT_OK
        return codigo
    finally:
        LOGGER.info(
            "===== Fin del orquestador Gemini: codigo=%d duracion_s=%.2f =====",
            codigo,
            time.perf_counter() - inicio,
        )


if __name__ == "__main__":
    raise SystemExit(main())
