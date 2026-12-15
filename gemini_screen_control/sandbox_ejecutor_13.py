"""sandbox_ejecutor_13.py: Ejecuta dentro de bwrap el código copiado de Gemini.

Vive en la carpeta temporal del sandbox como /work/sandbox_ejecutor_13.py y no
importa nada del proyecto. Después de ejecutar el código de Gemini:

1. Reactiva el autoescalado del eje Y en todos los ejes, porque el código de la
   respuesta suele fijar `set_ylim(...)` con valores de otra corrida y recorta
   las series.
2. Vuelca las figuras abiertas como `imagen.png` (o `imagen_N.png`).

Códigos de salida: 0 correcto, 1 el código de Gemini falló, 2 fallo del entorno.
"""

from __future__ import annotations

import sys
import traceback
import types
from pathlib import Path

TRABAJO = Path("/work")
CODIGO = TRABAJO / "codigo_gemini.py"
NOMBRE_IMAGEN = "imagen.png"
DPI = 160


def _instalar_ipython_minimo() -> None:
    """Evita que imports de notebook rompan la ejecución del código.

    matplotlib consulta `IPython.get_ipython()` y `IPython.version_info` desde
    `pyplot` y desde el canvas base, así que el stub debe existir antes de
    importar `matplotlib.pyplot` y debe exponer ambos atributos.
    """
    modulo_ipython = types.ModuleType("IPython")
    modulo_display = types.ModuleType("IPython.display")
    modulo_display.display = lambda *args, **kwargs: None
    modulo_display.DisplayObject = object
    modulo_ipython.display = modulo_display
    modulo_ipython.get_ipython = lambda: None
    modulo_ipython.version_info = (8, 0, 0)
    sys.modules.setdefault("IPython", modulo_ipython)
    sys.modules.setdefault("IPython.display", modulo_display)


def _autoescalar_ejes_y(plt) -> None:
    """Recalcula el eje Y de todas las figuras a partir de los datos dibujados."""
    for numero in plt.get_fignums():
        figura = plt.figure(numero)
        for indice, eje in enumerate(figura.axes, 1):
            try:
                eje.relim()
                eje.autoscale(enable=True, axis="y")
                eje.autoscale_view(scalex=False, scaley=True)
                inferior, superior = eje.get_ylim()
                print(
                    f"Eje Y autoescalado (figura {numero}, eje {indice}): "
                    f"({inferior:.4f}, {superior:.4f})",
                    flush=True,
                )
            except Exception as exc:
                print(
                    "No se pudo autoescalar un eje Y: "
                    f"{type(exc).__name__}: {exc}",
                    flush=True,
                )


def _guardar_figuras(plt) -> int:
    """Guarda las figuras abiertas como imagen.png / imagen_N.png."""
    figuras = [plt.figure(numero) for numero in plt.get_fignums()]
    if not figuras:
        return 0
    # El código de Gemini suele llamar a savefig por su cuenta; esas imágenes se
    # descartan porque no tienen el eje Y autoescalado aplicado.
    for ruta in TRABAJO.rglob("*.png"):
        try:
            ruta.unlink()
        except OSError:
            pass
    for indice, figura in enumerate(figuras, 1):
        nombre = NOMBRE_IMAGEN if indice == 1 else f"imagen_{indice}.png"
        figura.savefig(TRABAJO / nombre, dpi=DPI, bbox_inches="tight")
        print(f"Figura guardada con eje Y automático: {nombre}", flush=True)
    return len(figuras)


def main() -> int:
    if not CODIGO.is_file():
        print(f"No existe el código a ejecutar: {CODIGO}", flush=True)
        return 2
    try:
        fuente = CODIGO.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        print(f"No se pudo leer el código: {exc}", flush=True)
        return 2

    _instalar_ipython_minimo()
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
        import matplotlib.pyplot as plt
    except BaseException:
        traceback.print_exc()
        return 2

    espacio = {"__name__": "__main__", "__file__": str(CODIGO)}
    try:
        exec(compile(fuente, str(CODIGO), "exec"), espacio)
    except SystemExit as exc:
        # El código puede terminar con sys.exit(0); eso no es un fallo.
        codigo = exc.code
        if codigo not in (None, 0):
            print(f"El código terminó con SystemExit({codigo}).", flush=True)
            return 1
    except BaseException:
        traceback.print_exc()
        return 1

    try:
        _autoescalar_ejes_y(plt)
        guardadas = _guardar_figuras(plt)
    except BaseException:
        traceback.print_exc()
        return 1

    if not guardadas:
        print("El código no dejó figuras abiertas para guardar.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
