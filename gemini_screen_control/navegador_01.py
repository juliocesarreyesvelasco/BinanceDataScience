"""navegador_01.py: Abre o enfoca Google Chrome y lo deja maximizado."""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass

import config_00 as cfg
import entrada_03 as entrada
import pantalla_02 as pantalla
from log_00 import logger_gemini

LOGGER = logger_gemini("navegador")


class ErrorNavegador(RuntimeError):
    """Chrome no está disponible o la ventana no quedó en el estado esperado."""

    def __init__(self, mensaje: str, codigo: int = cfg.EXIT_NAVEGADOR):
        super().__init__(mensaje)
        self.codigo = codigo


@dataclass(frozen=True)
class Ventana:
    id_hex: str
    titulo: str
    clase: str


def _ejecutar(comando: list[str], timeout: float = 8.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        comando,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _listar_ventanas() -> list[Ventana]:
    inicio = time.perf_counter()
    try:
        resultado = _ejecutar(["wmctrl", "-lx"])
    except FileNotFoundError as exc:
        LOGGER.error("wmctrl no está instalado; no se pueden listar ventanas.")
        raise ErrorNavegador(
            "wmctrl no está instalado; es necesario para localizar la ventana de Chrome."
        ) from exc

    if resultado.returncode != 0:
        LOGGER.warning(
            "wmctrl -lx devolvió código %s: %s",
            resultado.returncode,
            resultado.stderr.strip() or "(sin salida)",
        )

    ventanas: list[Ventana] = []
    for linea in resultado.stdout.splitlines():
        partes = linea.split(maxsplit=4)
        if len(partes) < 3:
            continue
        id_hex, clase = partes[0], partes[2]
        if clase != cfg.CLASE_VENTANA and not clase.startswith("google-chrome."):
            continue
        titulo = partes[4] if len(partes) > 4 else ""
        ventanas.append(Ventana(id_hex=id_hex, titulo=titulo, clase=clase))
    LOGGER.debug(
        "Listado de ventanas Chrome: %d encontrada(s) en %.1f ms %s",
        len(ventanas),
        (time.perf_counter() - inicio) * 1000,
        [f"{v.id_hex}:{v.titulo or '(sin título)'}" for v in ventanas],
    )
    return ventanas


def _elegir_ventana(ventanas: list[Ventana]) -> Ventana | None:
    """Devuelve solo la ventana que ya muestra Gemini; nunca otra página."""
    for ventana in ventanas:
        if cfg.TITULO_GEMINI in ventana.titulo.lower():
            return ventana
    return None


def _activar_menu_inicio() -> None:
    """Da foco al Whisker Menu para que la búsqueda reciba el teclado."""
    try:
        resultado = _ejecutar(["wmctrl", "-l"])
    except FileNotFoundError as exc:
        LOGGER.error("wmctrl no está instalado; no se puede activar el menú Inicio.")
        raise ErrorNavegador("wmctrl no está instalado.") from exc

    for linea in resultado.stdout.splitlines():
        if cfg.TITULO_MENU_INICIO not in linea:
            continue
        partes = linea.split(maxsplit=1)
        if not partes:
            continue
        ventana_id = partes[0]
        activacion = _ejecutar(["wmctrl", "-i", "-a", ventana_id])
        if activacion.returncode == 0:
            LOGGER.debug("Menú Inicio activado: %s", ventana_id)
            return
        LOGGER.error(
            "No se pudo activar el menú Inicio %s: código=%s stderr=%s",
            ventana_id,
            activacion.returncode,
            activacion.stderr.strip() or "(sin salida)",
        )
        break
    raise ErrorNavegador(
        "No apareció el menú Inicio de XFCE tras pulsar el botón de Inicio."
    )


def _lanzar_chrome() -> None:
    """Abre Chrome desde Inicio: clic, escribe 'chrome' y pulsa Enter."""
    LOGGER.debug("Abriendo Chrome desde el botón de Inicio de XFCE.")
    try:
        entrada.clic(*cfg.CLICK_INICIO)
        time.sleep(cfg.ESPERA_MENU_INICIO_S)
        _activar_menu_inicio()
        # El menú puede conservar una búsqueda anterior.
        entrada.hotkey("ctrl", "a")
        entrada.tecla("backspace")
        entrada.escribir(
            cfg.BUSQUEDA_CHROME, intervalo=cfg.INTERVALO_TECLADO_S
        )
        time.sleep(cfg.ESPERA_BUSQUEDA_INICIO_S)
        entrada.tecla("enter")
    except entrada.ErrorEntrada as exc:
        LOGGER.error("No se pudo ejecutar la secuencia de Inicio: %s", exc)
        raise ErrorNavegador(
            "PyAutoGUI no pudo pulsar Inicio o escribir la búsqueda de Chrome."
        ) from exc
    LOGGER.debug(
        "Secuencia enviada: Inicio -> %s -> Enter.", cfg.BUSQUEDA_CHROME
    )


def _activar(ventana: Ventana) -> None:
    inicio = time.perf_counter()
    try:
        resultado = _ejecutar(["wmctrl", "-i", "-a", ventana.id_hex])
    except FileNotFoundError as exc:
        LOGGER.error("wmctrl no está instalado; no se puede activar la ventana.")
        raise ErrorNavegador("wmctrl no está instalado.") from exc
    if resultado.returncode != 0:
        LOGGER.error(
            "Fallo al activar ventana %s: wmctrl código=%s stderr=%s",
            ventana.id_hex,
            resultado.returncode,
            resultado.stderr.strip() or "(sin salida)",
        )
        raise ErrorNavegador(
            f"No se pudo activar la ventana {ventana.id_hex}: "
            f"{resultado.stderr.strip() or 'wmctrl devolvió error'}."
        )
    LOGGER.debug(
        "Ventana %s activada en %.1f ms",
        ventana.id_hex,
        (time.perf_counter() - inicio) * 1000,
    )


def activar_ventana(ventana: Ventana) -> None:
    """Activa Chrome justo antes de un clic para evitar perder el primer evento."""
    _activar(ventana)


def _maximizar(ventana: Ventana) -> None:
    try:
        resultado = _ejecutar(
            [
                "wmctrl",
                "-i",
                "-r",
                ventana.id_hex,
                "-b",
                "add,maximized_vert,maximized_horz",
            ]
        )
    except FileNotFoundError as exc:
        LOGGER.error("wmctrl no está instalado; no se puede maximizar la ventana.")
        raise ErrorNavegador("wmctrl no está instalado.") from exc
    if resultado.returncode != 0:
        LOGGER.error(
            "Fallo al maximizar ventana %s: wmctrl código=%s stderr=%s",
            ventana.id_hex,
            resultado.returncode,
            resultado.stderr.strip() or "(sin salida)",
        )
        raise ErrorNavegador(
            f"No se pudo maximizar la ventana {ventana.id_hex}: "
            f"{resultado.stderr.strip() or 'wmctrl devolvió error'}."
        )
    LOGGER.debug("Maximización solicitada para ventana %s", ventana.id_hex)


def _geometria(ventana: Ventana) -> dict[str, int]:
    try:
        resultado = _ejecutar(
            ["xdotool", "getwindowgeometry", "--shell", ventana.id_hex]
        )
    except FileNotFoundError as exc:
        raise ErrorNavegador("xdotool no está instalado.") from exc

    datos: dict[str, int] = {}
    for linea in resultado.stdout.splitlines():
        if "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        valor = valor.strip()
        if valor.lstrip("-").isdigit():
            datos[clave.strip()] = int(valor)
    return datos


def _tamano_pantalla() -> tuple[int, int]:
    try:
        resultado = _ejecutar(["xdotool", "getdisplaygeometry"])
    except FileNotFoundError as exc:
        raise ErrorNavegador("xdotool no está instalado.") from exc

    partes = resultado.stdout.split()
    if len(partes) < 2 or not all(parte.isdigit() for parte in partes[:2]):
        raise ErrorNavegador(
            "No se pudo leer el tamaño de la pantalla con xdotool."
        )
    return int(partes[0]), int(partes[1])


def _validar_pantalla() -> None:
    ancho, alto = _tamano_pantalla()
    if (ancho, alto) != (cfg.ANCHO_PANTALLA, cfg.ALTO_PANTALLA):
        LOGGER.error(
            "Pantalla %dx%d no coincide con la calibrada %dx%d.",
            ancho,
            alto,
            cfg.ANCHO_PANTALLA,
            cfg.ALTO_PANTALLA,
        )
        raise ErrorNavegador(
            f"Pantalla {ancho}x{alto}; las coordenadas fijas se calibraron para "
            f"{cfg.ANCHO_PANTALLA}x{cfg.ALTO_PANTALLA}. "
            "Ajusta config_00.py antes de continuar."
        )
    LOGGER.debug("Pantalla validada: %dx%d.", ancho, alto)


def _ventana_maximizada(ventana: Ventana) -> tuple[bool, str]:
    geometria = _geometria(ventana)
    x = geometria.get("X")
    y = geometria.get("Y")
    ancho = geometria.get("WIDTH")
    alto = geometria.get("HEIGHT")

    if None in (x, y, ancho, alto):
        LOGGER.warning(
            "Geometría incompleta para %s: %s", ventana.id_hex, geometria
        )
        return False, f"no se pudo leer la geometría de {ventana.id_hex}"

    alto_minimo = cfg.ALTO_PANTALLA - cfg.TOLERANCIA_ALTO_VENTANA
    LOGGER.debug(
        "Geometría %s: x=%s y=%s ancho=%s alto=%s (mínimo alto=%s)",
        ventana.id_hex,
        x,
        y,
        ancho,
        alto,
        alto_minimo,
    )
    if x != 0 or y != 0 or ancho != cfg.ANCHO_PANTALLA or alto < alto_minimo:
        return False, (
            f"posición=({x},{y}), tamaño={ancho}x{alto}. "
            "Las coordenadas fijas dejarían de ser válidas."
        )
    return True, ""


def _esperar_ventana_maximizada(ventana: Ventana) -> None:
    inicio = time.perf_counter()
    limite = time.monotonic() + cfg.ESPERA_MAXIMIZAR_S
    ultimo_detalle = "sin datos"
    sondeos = 0
    while time.monotonic() < limite:
        sondeos += 1
        correcta, detalle = _ventana_maximizada(ventana)
        if correcta:
            LOGGER.debug(
                "Ventana %s maximizada en (0,0) confirmada tras %d sondeo(s) "
                "en %.2fs.",
                ventana.id_hex,
                sondeos,
                time.perf_counter() - inicio,
            )
            return
        ultimo_detalle = detalle
        time.sleep(cfg.INTERVALO_SONDEO_S)
    LOGGER.error(
        "Ventana %s no quedó maximizada tras %.1fs: %s",
        ventana.id_hex,
        time.perf_counter() - inicio,
        ultimo_detalle,
    )
    raise ErrorNavegador(
        f"Chrome no quedó maximizado en (0,0): {ultimo_detalle}"
    )


def _titulo_actual(ventana: Ventana) -> str:
    for actual in _listar_ventanas():
        if actual.id_hex == ventana.id_hex:
            return actual.titulo
    return ""


def titulo_ventana(ventana: Ventana) -> str:
    """Título actual de la ventana, útil para seguir transiciones de página."""
    return _titulo_actual(ventana)


def _ventana_por_id(id_hex: str) -> Ventana | None:
    for actual in _listar_ventanas():
        if actual.id_hex == id_hex:
            return actual
    return None


def ventanas_chrome() -> list[Ventana]:
    """Ventanas de Google Chrome (el flujo reutiliza la primera disponible)."""
    try:
        return _listar_ventanas()
    except ErrorNavegador:
        LOGGER.warning("No se pudieron listar ventanas para cerrar Chrome.")
        return []


def listar_ventanas_chrome() -> list[Ventana]:
    """Como `ventanas_chrome`, pero propaga errores del listado."""
    return _listar_ventanas()


def cerrar_ventana(
    ventana: Ventana, espera_s: float = cfg.ESPERA_CIERRE_CHROME_S
) -> bool:
    """Cierra la ventana con Ctrl+W y confirma que desapareció.

    Ctrl+W cierra una pestaña por pulsación; si la ventana tiene varias, se
    repite hasta que la ventana desaparece. Así el cierre no depende de
    `windowclose` ni de `wmctrl -c`.
    """
    inicio = time.perf_counter()
    limite = time.monotonic() + espera_s
    while time.monotonic() < limite:
        try:
            if _ventana_por_id(ventana.id_hex) is None:
                LOGGER.debug(
                    "Ventana %s cerrada con Ctrl+W en %.2f s.",
                    ventana.id_hex,
                    time.perf_counter() - inicio,
                )
                return True
            _activar(ventana)
            entrada.hotkey("ctrl", "w")
        except (ErrorNavegador, entrada.ErrorEntrada) as exc:
            LOGGER.error(
                "No se pudo enviar Ctrl+W a la ventana %s: %s",
                ventana.id_hex,
                exc,
            )
            return False
        time.sleep(cfg.INTERVALO_SONDEO_S)
    LOGGER.error(
        "La ventana %s sigue abierta tras %.1f s de Ctrl+W.",
        ventana.id_hex,
        espera_s,
    )
    return False


def cerrar_chrome() -> int:
    """Cierra todas las ventanas de Chrome; devuelve cuántas se cerraron.

    El flujo de Gemini reutiliza (y navega) la ventana de Chrome disponible,
    así que un fallo deja esa ventana en un estado indeterminado: se cierra
    para que la siguiente corrida arranque limpia.
    """
    abiertas = ventanas_chrome()
    if not abiertas:
        LOGGER.debug("No hay ventanas de Chrome abiertas; nada que cerrar.")
        return 0
    cerradas = 0
    for ventana in abiertas:
        if cerrar_ventana(ventana):
            cerradas += 1
    LOGGER.debug(
        "Ventanas de Chrome cerradas: %d/%d.", cerradas, len(abiertas)
    )
    return cerradas


def abrir_o_enfocar_chrome() -> Ventana:
    """Devuelve la ventana de Chrome activa y maximizada en (0,0)."""
    inicio = time.perf_counter()
    _validar_pantalla()

    ventana = _elegir_ventana(_listar_ventanas())
    if ventana is None:
        LOGGER.debug(
            "No hay una ventana de Gemini disponible; se abrirá Chrome "
            "desde el botón de Inicio."
        )
        _lanzar_chrome()
        limite = time.monotonic() + cfg.ESPERA_ARRANQUE_S
        sondeos = 0
        while time.monotonic() < limite:
            sondeos += 1
            time.sleep(cfg.INTERVALO_SONDEO_S)
            ventana = _elegir_ventana(_listar_ventanas())
            if ventana is not None:
                LOGGER.debug(
                    "Ventana de Gemini detectada tras %d sondeo(s) y %.2fs: "
                    "%s — %s",
                    sondeos,
                    time.perf_counter() - inicio,
                    ventana.id_hex,
                    ventana.titulo or "(sin título)",
                )
                break
        if ventana is None:
            LOGGER.error(
                "Chrome no abrió una ventana de Gemini en %.1fs.",
                cfg.ESPERA_ARRANQUE_S,
            )
            raise ErrorNavegador(
                "Chrome no abrió una ventana de Gemini en "
                f"{cfg.ESPERA_ARRANQUE_S:.0f}s."
            )
    else:
        LOGGER.debug(
            "Ventana de Gemini existente reutilizada: %s — %s",
            ventana.id_hex,
            ventana.titulo or "(sin título)",
        )

    _activar(ventana)
    _maximizar(ventana)
    _esperar_ventana_maximizada(ventana)
    time.sleep(cfg.ESPERA_UI_S)
    LOGGER.debug(
        "Chrome listo: ventana=%s titulo=%s duracion_s=%.2f.",
        ventana.id_hex,
        ventana.titulo,
        time.perf_counter() - inicio,
    )
    return ventana


def esperar_pagina_gemini(ventana: Ventana) -> None:
    """Espera el título de Gemini y el icono multicolor de la interfaz."""
    inicio = time.perf_counter()
    limite = time.monotonic() + cfg.ESPERA_PAGINA_S
    ultimo_titulo = ""
    ultima_captura = None
    ultimo_error_captura = None
    hubo_captura = False
    sondeos = 0

    while time.monotonic() < limite:
        sondeos += 1
        ultimo_titulo = _titulo_actual(ventana)
        try:
            ultima_captura = pantalla.capturar_pantalla()
        except pantalla.ErrorCaptura as exc:
            ultimo_error_captura = exc
            LOGGER.debug(
                "Sondeo %d sin captura: %s", sondeos, exc
            )
            time.sleep(cfg.INTERVALO_SONDEO_S)
            continue
        hubo_captura = True

        visible = pantalla.pagina_gemini_visible(ultima_captura)
        LOGGER.debug(
            "Sondeo %d de página: titulo=%r visible=%s transcurrido_s=%.2f",
            sondeos,
            ultimo_titulo,
            visible,
            time.perf_counter() - inicio,
        )
        if (
            cfg.TITULO_GEMINI in ultimo_titulo.lower()
            and visible
        ):
            LOGGER.debug(
                "Página de Gemini lista en %.2fs tras %d sondeo(s) "
                "(ventana=%s titulo=%r).",
                time.perf_counter() - inicio,
                sondeos,
                ventana.id_hex,
                ultimo_titulo,
            )
            return
        time.sleep(cfg.INTERVALO_SONDEO_S)

    if not hubo_captura and ultimo_error_captura is not None:
        LOGGER.error(
            "Sin capturas durante %.1fs; último error: %s",
            time.perf_counter() - inicio,
            ultimo_error_captura,
        )
        raise ultimo_error_captura

    if cfg.TITULO_GEMINI not in ultimo_titulo.lower():
        LOGGER.error(
            "Título de Gemini ausente tras %.1fs: %r",
            time.perf_counter() - inicio,
            ultimo_titulo,
        )
        raise ErrorNavegador(
            "La ventana de Chrome no muestra Gemini "
            f"(título actual: {ultimo_titulo or '(sin título)'}). "
            "Abre https://gemini.google.com/app o configura esa página como inicial.",
            codigo=cfg.EXIT_PAGINA,
        )

    LOGGER.error(
        "Título de Gemini presente (%r) pero icono no detectado tras %.1fs.",
        ultimo_titulo,
        time.perf_counter() - inicio,
    )
    raise ErrorNavegador(
        "Se detectó el título de Gemini, pero no el icono de la interfaz. "
        "La página puede seguir cargando, mostrar un CAPTCHA o haber cambiado de diseño.",
        codigo=cfg.EXIT_PAGINA,
    )
