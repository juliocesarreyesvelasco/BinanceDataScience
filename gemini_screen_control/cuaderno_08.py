"""cuaderno_08.py: Adjunta el snapshot 5m en el cuaderno TradingBitcoin.

Flujo:
1. Clic en el cuaderno "TradingBitcoin" (panel izquierdo expandido).
2. Clic en la única conversación del cuaderno y espera fija de 4 segundos
   (sin validar el composer por OCR).
3. Clic en "+" del composer.
4. Clic en "Subir archivos".
5. En el diálogo, localizar por OCR la fila `Bitcoin_DDMM_HHMM_5.csv`,
   seleccionarla y pulsar "Abrir".
6. Verificar que la tarjeta del adjunto apareció en el composer y que el botón
   de envío está azul.

Los clics son fijos; OCR solo se usa para localizar la fila del archivo y
confirmar el resultado.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path

import config_00 as cfg
import entrada_03 as entrada
import navegador_01 as navegador
import ocr_06 as ocr
import pantalla_02 as pantalla
import alertas_07 as alertas
from log_00 import logger_gemini

LOGGER = logger_gemini("cuaderno")


class ErrorCuaderno(RuntimeError):
    """El flujo del cuaderno o el adjunto no alcanzó el estado esperado."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_CUADERNO):
        super().__init__(mensaje)
        self.codigo = codigo


@dataclass(frozen=True)
class ResultadoAdjunto:
    archivo: str
    fila_y: int
    clics: int
    intentos_verificacion: int


def _comprobar(
    imagen,
    caja: tuple[int, int, int, int],
    fragmentos: tuple[str, ...],
) -> bool:
    encontrado, lineas = ocr.contiene(imagen, caja, fragmentos)
    if LOGGER.isEnabledFor(logging.DEBUG):
        LOGGER.debug(
            "OCR en %s -> %s",
            caja,
            [linea.texto for linea in lineas],
        )
    return encontrado


def _abrir_cuaderno():
    for intento in range(1, 3):
        entrada.clic(*cfg.CLICK_CUADERNO)
        time.sleep(cfg.ESPERA_CUADERNO_S)
        imagen = pantalla.capturar_pantalla()
        if _comprobar(
            imagen,
            cfg.REGION_CONVERSACIONES,
            ("conversaciones anteriores", "analisis integral"),
        ):
            LOGGER.info(
                "Cuaderno TradingBitcoin abierto (intento=%d).", intento
            )
            alertas.notificar_paso(imagen, "Cuaderno TradingBitcoin abierto")
            return imagen
        LOGGER.warning(
            "El cuaderno no mostró la conversación esperada (intento=%d).",
            intento,
        )
    raise ErrorCuaderno(
        "No se pudo abrir el cuaderno 'TradingBitcoin'. Revisa que el panel "
        "izquierdo esté expandido y que el cuaderno siga en la lista."
    )


def _abrir_conversacion() -> None:
    """Selecciona el chat objetivo y espera a que la vista quede lista.

    No se valida el placeholder por OCR: una vez seleccionado el chat se espera
    un tiempo fijo y se continúa con el adjunto del snapshot.
    """
    entrada.clic(*cfg.CLICK_CONVERSACION)
    time.sleep(cfg.ESPERA_CONVERSACION_LISTA_S)
    imagen = pantalla.capturar_pantalla()
    LOGGER.info(
        "Conversación seleccionada; composer asumido listo tras %.1f s.",
        cfg.ESPERA_CONVERSACION_LISTA_S,
    )
    alertas.notificar_paso(
        imagen,
        "Conversación abierta",
        f"Chat seleccionado · espera {cfg.ESPERA_CONVERSACION_LISTA_S:.0f} s",
    )


def _abrir_menu_subir() -> None:
    for intento in range(1, 3):
        entrada.clic(*cfg.CLICK_MAS)
        limite = time.monotonic() + cfg.ESPERA_MENU_MAX_S
        while time.monotonic() < limite:
            time.sleep(cfg.INTERVALO_OCR_S)
            imagen = pantalla.capturar_pantalla()
            if _comprobar(imagen, cfg.REGION_MENU_SUBIR, ("subir archivos",)):
                LOGGER.info(
                    "Menú del '+' abierto con la opción 'Subir archivos' "
                    "(intento=%d).",
                    intento,
                )
                return
        LOGGER.warning(
            "El menú del '+' no mostró 'Subir archivos' (intento=%d).",
            intento,
        )
    raise ErrorCuaderno(
        "El menú del '+' no mostró la opción 'Subir archivos'."
    )


def _abrir_dialogo() -> None:
    entrada.clic(*cfg.CLICK_SUBIR_ARCHIVOS)
    limite = time.monotonic() + cfg.ESPERA_DIALOGO_S
    while time.monotonic() < limite:
        time.sleep(cfg.INTERVALO_OCR_S)
        imagen = pantalla.capturar_pantalla()
        if _comprobar(imagen, cfg.REGION_TITULO_DIALOGO, ("abrir archivos",)):
            LOGGER.info("Diálogo 'Abrir archivos' visible.")
            alertas.notificar_paso(imagen, "Selector de archivos abierto")
            return
    raise ErrorCuaderno(
        "No se abrió el diálogo 'Abrir archivos' tras pulsar 'Subir archivos'."
    )


def _buscar_fila_archivo(imagen, archivo: str) -> tuple[int, int] | None:
    """Devuelve (x, y) de la fila cuyo nombre coincide con `archivo`."""
    objetivo = ocr.normalizar(Path(archivo).stem)
    lineas = ocr.reconocer(imagen, cfg.REGION_LISTA_ARCHIVOS)
    LOGGER.debug("OCR lista de archivos: %s", [l.texto for l in lineas])
    for linea in lineas:
        texto = ocr.normalizar(linea.texto)
        if objetivo and objetivo in texto:
            _, centro_y = linea.centro
            return cfg.CLICK_COLUMNA_ARCHIVO_X, centro_y
    return None


def _localizar_archivo(archivo: str) -> tuple[int, int]:
    imagen = pantalla.capturar_pantalla()
    fila = _buscar_fila_archivo(imagen, archivo)
    if fila is not None:
        return fila

    # Si la lista es larga, el archivo más reciente puede quedar fuera de la
    # vista. End desplaza la lista al final y se reintenta el OCR.
    LOGGER.info(
        "El archivo %s no está visible; desplazando la lista al final.", archivo
    )
    entrada.tecla("end")
    time.sleep(cfg.ESPERA_CUADERNO_S)
    imagen = pantalla.capturar_pantalla()
    fila = _buscar_fila_archivo(imagen, archivo)
    if fila is not None:
        return fila
    raise ErrorCuaderno(
        f"El archivo '{archivo}' no aparece en el diálogo. Verifica que "
        "outputs/btcusdt contenga ese snapshot 5m y que el diálogo se abra en "
        "esa carpeta."
    )


def _fila_seleccionada(imagen, centro_y: int) -> bool:
    caja = (
        cfg.REGION_LISTA_ARCHIVOS[0],
        max(0, centro_y - 9),
        cfg.REGION_LISTA_ARCHIVOS[2],
        centro_y + 10,
    )
    pixeles = pantalla.contar_pixeles_color_cercano(
        imagen,
        caja,
        cfg.COLOR_FILA_SELECCIONADA,
        cfg.TOLERANCIA_COLOR_SELECCION,
    )
    LOGGER.debug(
        "Selección de fila y=%d: pixeles_azules=%d (umbral=%d).",
        centro_y,
        pixeles,
        cfg.UMBRAL_PIXELES_SELECCION,
    )
    return pixeles >= cfg.UMBRAL_PIXELES_SELECCION


def _seleccionar_archivo(archivo: str) -> int:
    x, y = _localizar_archivo(archivo)
    entrada.clic(x, y)
    time.sleep(cfg.INTERVALO_OCR_S)
    imagen = pantalla.capturar_pantalla()
    if not _fila_seleccionada(imagen, y):
        LOGGER.warning(
            "La fila no quedó seleccionada tras el primer clic; reintentando."
        )
        entrada.clic(x, y)
        time.sleep(cfg.INTERVALO_OCR_S)
        imagen = pantalla.capturar_pantalla()
        if not _fila_seleccionada(imagen, y):
            raise ErrorCuaderno(
                f"El archivo '{archivo}' no quedó seleccionado en el diálogo "
                f"(fila y={y})."
            )
    LOGGER.info("Archivo seleccionado en el diálogo: %s (fila y=%d).", archivo, y)
    alertas.notificar_paso(
        imagen, "Snapshot seleccionado", f"Archivo: {archivo}"
    )
    return y


def _boton_enviar_azul(imagen) -> bool:
    pixeles = pantalla.pixeles_boton_enviar(imagen)
    return pixeles >= cfg.UMBRAL_PIXELES_ENVIAR


def _texto_tarjeta(lineas: list[ocr.LineaOCR]) -> str:
    """Concatena el nombre del adjunto aunque el OCR lo parta en dos líneas."""
    for indice, linea in enumerate(lineas):
        texto = ocr.normalizar(linea.texto)
        if "bitcoin" not in texto:
            continue
        partes = [texto]
        x0 = linea.bbox[0]
        y_anterior = linea.bbox[3]
        for siguiente in lineas[indice + 1 :]:
            if siguiente.bbox[1] - y_anterior > cfg.MAX_GAP_Y_TARJETA:
                break
            if abs(siguiente.bbox[0] - x0) <= cfg.TOLERANCIA_X_TARJETA:
                partes.append(ocr.normalizar(siguiente.texto))
                y_anterior = siguiente.bbox[3]
        return "".join(partes)
    return ""


def _verificar_adjunto(archivo: str) -> int:
    objetivo = ocr.normalizar(Path(archivo).stem)
    limite = time.monotonic() + cfg.ESPERA_ADJUNTO_S
    intentos = 0
    ultimo_estado = "sin capturas"
    while time.monotonic() < limite:
        intentos += 1
        imagen = pantalla.capturar_pantalla()
        if not _boton_enviar_azul(imagen):
            ultimo_estado = "botón de envío no azul"
            time.sleep(cfg.INTERVALO_OCR_S)
            continue
        lineas = ocr.reconocer(imagen, cfg.REGION_TARJETA_ADJUNTO)
        texto = _texto_tarjeta(lineas)
        if objetivo and objetivo in texto:
            LOGGER.info(
                "Adjunto verificado: %s (intentos=%d).", archivo, intentos
            )
            alertas.notificar_paso(
                imagen,
                "Snapshot adjunto verificado",
                f"Archivo: {archivo}",
            )
            return intentos
        ultimo_estado = f"OCR tarjeta={[l.texto for l in lineas]}"
        time.sleep(cfg.INTERVALO_OCR_S)
    raise ErrorCuaderno(
        f"El adjunto '{archivo}' no se confirmó en el composer "
        f"({ultimo_estado})."
    )


def adjuntar_snapshot_5m(
    ventana: navegador.Ventana, archivo: str
) -> ResultadoAdjunto:
    """Ejecuta el flujo fijo y confirma que el snapshot quedó adjunto."""
    inicio = time.perf_counter()
    navegador.activar_ventana(ventana)
    clics = 0

    _abrir_cuaderno()
    clics += 1

    _abrir_conversacion()
    clics += 1

    _abrir_menu_subir()
    clics += 1

    _abrir_dialogo()
    clics += 1

    fila_y = _seleccionar_archivo(archivo)
    clics += 1

    entrada.clic(*cfg.CLICK_ABRIR_DIALOGO)
    clics += 1
    LOGGER.info("Clic en 'Abrir'; esperando la tarjeta del adjunto...")

    intentos = _verificar_adjunto(archivo)

    LOGGER.info(
        "Adjunto completado: archivo=%s clics=%d intentos_verificacion=%d "
        "duracion_s=%.2f.",
        archivo,
        clics,
        intentos,
        time.perf_counter() - inicio,
    )
    return ResultadoAdjunto(archivo, fila_y, clics, intentos)
