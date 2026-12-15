"""sesion_05.py: Inicia sesión en Google cuando Gemini abre sin sesión.

El escenario está hardcodeado con clics fijos medidos sobre las capturas de
`hola_deepseek/`:

1. Botón superior derecho "Iniciar sesión".
2. Fila de la cuenta disponible en el selector de cuentas.
3. Campo de contraseña.
4. Botón "Siguiente".

La contraseña se lee de `GEMINI_PASSWORD` en `.env` (ignorado por git). Nunca
se registra en el log, ni se imprime, ni se escribe en el código.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

from dotenv import load_dotenv

import config_00 as cfg
import entrada_03 as entrada
import navegador_01 as navegador
import pantalla_02 as pantalla
from log_00 import logger_gemini

LOGGER = logger_gemini("sesion")

# El título de la pestaña del selector de cuentas de Google. Sirve para no
# hacer clics a ciegas mientras la página anterior sigue cargando.
FRAGMENTOS_SELECTOR_CUENTA = ("cuentas de google", "inicia sesión", "iniciar sesión")


class ErrorSesion(RuntimeError):
    """No se pudo completar el inicio de sesión guiado por clics fijos."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_SESION):
        super().__init__(mensaje)
        self.codigo = codigo


@dataclass(frozen=True)
class ResultadoSesion:
    ya_activa: bool
    clics: int
    password_caracteres: int
    pasos: tuple[str, ...] = field(default_factory=tuple)


def _cargar_password() -> str:
    load_dotenv(cfg.PROJECT_ROOT / ".env")
    return os.environ.get(cfg.VARIABLE_PASSWORD, "").strip()


def _capturar_estado() -> tuple[bool, bool]:
    imagen = pantalla.capturar_pantalla()
    return pantalla.boton_login_visible(imagen), pantalla.campo_password_visible(imagen)


def _esperar_selector_cuenta(ventana: navegador.Ventana) -> str:
    limite = time.monotonic() + cfg.ESPERA_PAGINA_S
    titulo = ""
    while time.monotonic() < limite:
        titulo = navegador.titulo_ventana(ventana)
        if any(fragmento in titulo.lower() for fragmento in FRAGMENTOS_SELECTOR_CUENTA):
            return titulo
        time.sleep(cfg.INTERVALO_SONDEO_S)
    raise ErrorSesion(
        "No apareció el selector de cuentas de Google "
        f"(título actual: {titulo or '(sin título)'})."
    )


def _esperar_campo_password(ventana: navegador.Ventana) -> None:
    limite = time.monotonic() + cfg.ESPERA_PAGINA_S
    titulo = ""
    sondeos = 0
    while time.monotonic() < limite:
        sondeos += 1
        titulo = navegador.titulo_ventana(ventana)
        _, campo_visible = _capturar_estado()
        if campo_visible:
            LOGGER.debug(
                "Pantalla de contraseña detectada tras %d sondeo(s) (título=%r).",
                sondeos,
                titulo,
            )
            return
        time.sleep(cfg.INTERVALO_SONDEO_S)
    raise ErrorSesion(
        "No se detectó el campo de contraseña de Google "
        f"(título actual: {titulo or '(sin título)'})."
    )


def _esperar_sesion_confirmada(ventana: navegador.Ventana) -> None:
    limite = time.monotonic() + cfg.ESPERA_PAGINA_S
    while time.monotonic() < limite:
        login_visible, _ = _capturar_estado()
        if not login_visible:
            return
        time.sleep(cfg.INTERVALO_SONDEO_S)
    raise ErrorSesion(
        "Se envió la contraseña, pero Gemini sigue mostrando 'Iniciar sesión'. "
        "Puede requerir verificación en dos pasos o la contraseña no es correcta."
    )


def asegurar_sesion_iniciada(ventana: navegador.Ventana) -> ResultadoSesion:
    """Si Gemini está cerrado, ejecuta el flujo fijo de acceso de Google."""
    inicio = time.perf_counter()
    pasos: list[str] = []
    password = _cargar_password()
    login_visible, _ = _capturar_estado()

    if not login_visible:
        LOGGER.debug(
            "Sesión de Google ya iniciada: el botón 'Iniciar sesión' no está "
            "visible (duracion_s=%.2f).",
            time.perf_counter() - inicio,
        )
        return ResultadoSesion(True, 0, len(password), tuple(pasos))

    LOGGER.debug("Sesión cerrada detectada: botón 'Iniciar sesión' visible.")
    if not password:
        LOGGER.error(
            "%s no está definida en .env; no se inicia sesión.", cfg.VARIABLE_PASSWORD
        )
        raise ErrorSesion(
            f"Falta {cfg.VARIABLE_PASSWORD} en .env. No se hará clic en "
            "'Iniciar sesión' sin una contraseña configurada."
        )

    navegador.activar_ventana(ventana)
    x, y = cfg.CLICK_LOGIN
    LOGGER.debug("Clic en 'Iniciar sesión' (%d, %d).", x, y)
    entrada.clic(x, y)
    pasos.append("clic_iniciar_sesion")
    clics = 1

    titulo = _esperar_selector_cuenta(ventana)
    LOGGER.debug("Selector de cuentas listo (título=%r).", titulo)
    time.sleep(cfg.ESPERA_TRANSICION_S)

    x, y = cfg.CLICK_CUENTA
    LOGGER.debug("Clic en la cuenta disponible (%d, %d).", x, y)
    entrada.clic(x, y)
    pasos.append("clic_cuenta")
    clics += 1

    _esperar_campo_password(ventana)
    time.sleep(cfg.ESPERA_TRANSICION_S)

    x, y = cfg.CLICK_CAMPO_PASSWORD
    LOGGER.debug("Clic en el campo de contraseña (%d, %d).", x, y)
    entrada.clic(x, y)
    pasos.append("clic_campo_password")
    clics += 1

    # Reemplaza cualquier autocompletado previo. El contenido no se registra.
    entrada.hotkey("ctrl", "a")
    entrada.escribir(password)
    pasos.append("escribir_password")
    LOGGER.debug(
        "Contraseña escrita desde %s (caracteres=%d).",
        cfg.VARIABLE_PASSWORD,
        len(password),
    )

    x, y = cfg.CLICK_SIGUIENTE
    LOGGER.debug("Clic en 'Siguiente' (%d, %d).", x, y)
    entrada.clic(x, y)
    pasos.append("clic_siguiente")
    clics += 1

    LOGGER.debug("Esperando la página de Gemini con la sesión iniciada...")
    navegador.esperar_pagina_gemini(ventana)
    _esperar_sesion_confirmada(ventana)

    LOGGER.debug(
        "Sesión iniciada y confirmada: clics=%d caracteres_password=%d "
        "duracion_s=%.2f.",
        clics,
        len(password),
        time.perf_counter() - inicio,
    )
    return ResultadoSesion(False, clics, len(password), tuple(pasos))
