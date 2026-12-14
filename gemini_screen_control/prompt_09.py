"""prompt_09.py: Escribe el prompt en el composer de Gemini y lo envía.

Se ejecuta después de adjuntar el snapshot 5m:
1. Clic en el campo de texto del composer.
2. Escritura simulada del prompt.
3. Verificación por OCR de que el texto quedó escrito.
4. Enter para enviar.
5. Confirmación: el composer queda vacío y sin adjunto.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import config_00 as cfg
import entrada_03 as entrada
import navegador_01 as navegador
import ocr_06 as ocr
import pantalla_02 as pantalla
from log_00 import logger_gemini

LOGGER = logger_gemini("prompt")


class ErrorPrompt(RuntimeError):
    """El prompt no se escribió o no se envió como se esperaba."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_PROMPT):
        super().__init__(mensaje)
        self.codigo = codigo


@dataclass(frozen=True)
class ResultadoEnvio:
    caracteres: int
    intentos_verificacion: int


def _texto_visible(imagen, caja: tuple[int, int, int, int]) -> list[ocr.LineaOCR]:
    return ocr.reconocer(imagen, caja)


def _contiene_fragmento(imagen, caja, fragmento: str) -> bool:
    lineas = _texto_visible(imagen, caja)
    objetivo = ocr.normalizar(fragmento)
    LOGGER.debug("OCR en %s -> %s", caja, [linea.texto for linea in lineas])
    return any(objetivo in ocr.normalizar(linea.texto) for linea in lineas)


def _confirmar_escritura(texto: str) -> None:
    imagen = pantalla.capturar_pantalla()
    if _contiene_fragmento(
        imagen, cfg.REGION_TEXTO_COMPOSER, cfg.FRAGMENTO_VERIFICACION_PROMPT
    ):
        LOGGER.info("Texto del prompt verificado en el composer.")
        return
    # Reintento único: el primer OCR puede fallar si el composer aún se está
    # reacomodando.
    time.sleep(cfg.INTERVALO_OCR_S)
    imagen = pantalla.capturar_pantalla()
    if _contiene_fragmento(
        imagen, cfg.REGION_TEXTO_COMPOSER, cfg.FRAGMENTO_VERIFICACION_PROMPT
    ):
        LOGGER.info("Texto del prompt verificado en el composer (reintento).")
        return
    raise ErrorPrompt(
        "El prompt no se detectó por OCR en el composer; no se pulsa Enter "
        f"(caracteres esperados={len(texto)})."
    )


def _confirmar_envio() -> int:
    limite = time.monotonic() + cfg.ESPERA_ENVIO_S
    intentos = 0
    ultimo_estado = "sin capturas"
    while time.monotonic() < limite:
        intentos += 1
        imagen = pantalla.capturar_pantalla()
        texto_pendiente = _contiene_fragmento(
            imagen, cfg.REGION_TEXTO_COMPOSER, cfg.FRAGMENTO_VERIFICACION_PROMPT
        )
        adjunto_pendiente = (
            pantalla.pixeles_boton_enviar(imagen) >= cfg.UMBRAL_PIXELES_ENVIAR
        )
        vacio = _contiene_fragmento(
            imagen, cfg.REGION_COMPOSER_VACIO, "pregunta"
        )
        if not texto_pendiente and not adjunto_pendiente and vacio:
            LOGGER.info(
                "Envío confirmado: composer vacío y sin adjunto (intentos=%d).",
                intentos,
            )
            return intentos
        ultimo_estado = (
            f"texto_pendiente={texto_pendiente} "
            f"adjunto_pendiente={adjunto_pendiente} composer_vacio={vacio}"
        )
        time.sleep(cfg.INTERVALO_OCR_S)
    raise ErrorPrompt(
        f"El prompt no se confirmó como enviado ({ultimo_estado})."
    )


def escribir_y_enviar(ventana: navegador.Ventana, texto: str) -> ResultadoEnvio:
    """Escribe `texto` en el composer, lo verifica y lo envía con Enter."""
    inicio = time.perf_counter()
    if not texto.strip():
        raise ErrorPrompt("El prompt está vacío; no se envía nada.")

    navegador.activar_ventana(ventana)
    entrada.clic(*cfg.CLICK_COMPOSER)
    time.sleep(cfg.INTERVALO_OCR_S)

    LOGGER.info(
        "Escribiendo prompt en el composer: caracteres=%d.", len(texto)
    )
    entrada.escribir(texto, intervalo=cfg.INTERVALO_TECLADO_PROMPT_S)
    time.sleep(cfg.INTERVALO_OCR_S)
    _confirmar_escritura(texto)

    LOGGER.info("Pulsando Enter para enviar el prompt.")
    entrada.tecla("enter")
    intentos = _confirmar_envio()

    LOGGER.info(
        "Prompt enviado: caracteres=%d intentos_verificacion=%d duracion_s=%.2f.",
        len(texto),
        intentos,
        time.perf_counter() - inicio,
    )
    return ResultadoEnvio(len(texto), intentos)
