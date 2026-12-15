"""panel_03.py: Verifica y expande el panel izquierdo de Gemini si hace falta."""

from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum

import config_00 as cfg
import entrada_03 as entrada
import navegador_01 as navegador
import pantalla_02 as pantalla
from log_00 import logger_gemini

LOGGER = logger_gemini("panel")


class EstadoPanel(str, Enum):
    EXPANDIDO = "expandido"
    COLAPSADO = "colapsado"
    DESCONOCIDO = "desconocido"


class ErrorPanel(RuntimeError):
    """No se pudo verificar o alcanzar el estado expandido del panel."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_PANEL):
        super().__init__(mensaje)
        self.codigo = codigo


@dataclass(frozen=True)
class ResultadoPanel:
    estado_inicial: EstadoPanel
    estado_final: EstadoPanel
    clics: int


def _resumen_metricas(metricas: dict[str, object]) -> str:
    return (
        f"wordmark_stddev={metricas.get('wordmark_stddev')} "
        f"panel_texto_stddev={metricas.get('panel_texto_stddev')} "
        f"icono_bbox={metricas.get('icono_gemini_bbox')} "
        f"alineado={metricas.get('icono_gemini_alineado')}"
    )


def _capturar_estado() -> tuple[EstadoPanel, dict[str, object]]:
    metricas = pantalla.medidas(pantalla.capturar_pantalla())
    if not metricas["pagina_gemini_visible"]:
        estado = EstadoPanel.DESCONOCIDO
    elif metricas["panel_expandido"]:
        estado = EstadoPanel.EXPANDIDO
    else:
        estado = EstadoPanel.COLAPSADO
    return estado, metricas


def asegurar_panel_expandido(
    ventana: navegador.Ventana | None = None,
) -> ResultadoPanel:
    """Si el panel está colapsado, activa Chrome, hace un clic fijo y confirma."""
    inicio = time.perf_counter()
    limite = time.monotonic() + cfg.ESPERA_PAGINA_S
    estado = EstadoPanel.DESCONOCIDO
    metricas: dict[str, object] = {}

    while time.monotonic() < limite:
        estado, metricas = _capturar_estado()
        LOGGER.debug(
            "Sondeo inicial del panel: estado=%s %s",
            estado.value,
            _resumen_metricas(metricas),
        )
        if estado is EstadoPanel.EXPANDIDO:
            LOGGER.debug(
                "Panel ya expandido (%s) duracion_s=%.2f.",
                _resumen_metricas(metricas),
                time.perf_counter() - inicio,
            )
            return ResultadoPanel(estado, estado, 0)
        if estado is EstadoPanel.COLAPSADO:
            LOGGER.debug("Panel colapsado detectado (%s).", _resumen_metricas(metricas))
            break
        time.sleep(cfg.INTERVALO_SONDEO_S)

    if estado is not EstadoPanel.COLAPSADO:
        LOGGER.error(
            "No se reconoce la interfaz de Gemini; último estado=%s %s",
            estado.value,
            _resumen_metricas(metricas),
        )
        raise ErrorPanel(
            "No se reconoce la interfaz de Gemini; no se puede verificar el panel.",
            codigo=cfg.EXIT_PAGINA,
        )

    if ventana is not None:
        navegador.activar_ventana(ventana)
        time.sleep(cfg.INTERVALO_SONDEO_S)

    x, y = cfg.CLICK_EXPANDIR_PANEL
    LOGGER.debug("Clic para expandir el panel en (%d, %d).", x, y)
    entrada.clic(x, y)
    time.sleep(cfg.ESPERA_UI_S)

    limite = time.monotonic() + cfg.ESPERA_PAGINA_S
    estado_final = EstadoPanel.DESCONOCIDO
    metricas_final: dict[str, object] = {}
    while time.monotonic() < limite:
        estado_final, metricas_final = _capturar_estado()
        LOGGER.debug(
            "Sondeo tras clic: estado=%s %s",
            estado_final.value,
            _resumen_metricas(metricas_final),
        )
        if estado_final is EstadoPanel.EXPANDIDO:
            LOGGER.debug(
                "Panel expandido confirmado (%s) duracion_s=%.2f.",
                _resumen_metricas(metricas_final),
                time.perf_counter() - inicio,
            )
            return ResultadoPanel(EstadoPanel.COLAPSADO, estado_final, 1)
        time.sleep(cfg.INTERVALO_SONDEO_S)

    LOGGER.error(
        "No se pudo confirmar la expansión del panel; último estado=%s %s",
        estado_final.value,
        _resumen_metricas(metricas_final),
    )
    raise ErrorPanel(
        "Se hizo clic para expandir el panel, pero no se pudo confirmar el estado "
        f"expandido (último estado: {estado_final.value})."
    )
