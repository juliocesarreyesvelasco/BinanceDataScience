"""entrada_03.py: Envoltura mínima de PyAutoGUI para clics y pantalla."""

from __future__ import annotations

import config_00 as cfg
from log_00 import logger_gemini

LOGGER = logger_gemini("entrada")


class ErrorEntrada(RuntimeError):
    """PyAutoGUI no está disponible o la sesión gráfica no responde."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_ENTORNO):
        super().__init__(mensaje)
        self.codigo = codigo


def _pyautogui():
    try:
        import pyautogui
    except Exception as exc:  # PyAutoGUI falla con KeyError si no hay DISPLAY.
        raise ErrorEntrada(
            "PyAutoGUI no pudo inicializarse. Verifica DISPLAY/XAUTHORITY y que "
            "la sesión gráfica X11 esté activa."
        ) from exc
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = cfg.PAUSA_PYAUTOGUI_S
    LOGGER.debug(
        "PyAutoGUI listo: FAILSAFE=True, PAUSE=%.2fs", cfg.PAUSA_PYAUTOGUI_S
    )
    return pyautogui


def tamano_pantalla() -> tuple[int, int]:
    tamano = _pyautogui().size()
    return int(tamano.width), int(tamano.height)


def posicion() -> tuple[int, int]:
    punto = _pyautogui().position()
    return int(punto.x), int(punto.y)


def mover(x: int, y: int) -> None:
    _pyautogui().moveTo(x, y, duration=0)


def clic(x: int, y: int) -> None:
    LOGGER.debug("Ejecutando clic en (%d, %d)", x, y)
    _pyautogui().click(x, y)


def hotkey(*teclas: str) -> None:
    LOGGER.debug("Ejecutando combinación de teclas: %s", "+".join(teclas))
    _pyautogui().hotkey(*teclas)


def escribir(texto: str, intervalo: float | None = None) -> None:
    """Escribe texto con el teclado. Nunca registra el contenido."""
    if intervalo is None:
        intervalo = cfg.INTERVALO_TECLADO_S
    LOGGER.debug(
        "Escribiendo texto con el teclado: caracteres=%d intervalo=%.3fs",
        len(texto),
        intervalo,
    )
    _pyautogui().write(texto, interval=intervalo)


def tecla(nombre: str) -> None:
    LOGGER.debug("Presionando tecla: %s", nombre)
    _pyautogui().press(nombre)


def desplazar(pasos: int, x: int, y: int) -> None:
    LOGGER.debug("Desplazando rueda: pasos=%d en (%d, %d)", pasos, x, y)
    _pyautogui().scroll(pasos, x=x, y=y)
