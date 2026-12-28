"""gui_countdown_00.py: Cuenta regresiva de inicio con cuatro acciones.

Botones:
- Solo descarga: ingesta y snapshots, sin Gemini (`--sin-gemini`).
- Descarga + Gemini: ingesta y después el flujo de pantalla de Gemini.
- Descarga + Gráfica: ingesta y envío de la gráfica local a Telegram, sin Gemini.
- Cancelar: no ejecuta nada.

La cuenta regresiva ejecuta "Descarga + Gemini" si nadie responde. El launcher
traduce el código de salida a los flags del orquestador maestro.
"""

import os
import re
import subprocess
import sys
import tkinter as tk
from pathlib import Path

# Códigos de salida que el launcher traduce a una acción.
CODIGO_SOLO_DESCARGA = 0      # Botón "Solo descarga".
CODIGO_CANCELAR = 1           # Botón "Cancelar" o cierre de ventana.
CODIGO_DESCARGA_GEMINI = 2    # Botón "Descarga + Gemini" o timeout.
CODIGO_ERROR_GRAFICO = 3      # Fallo de Tkinter: el launcher usa solo descarga.
CODIGO_DESCARGA_GRAFICA = 4   # Botón "Descarga + Gráfica" (sin Gemini).
SEGUNDOS_CUENTA = 10


def obtener_geometria_pantalla_principal() -> dict:
    """Detecta la resolución y offset (+X+Y) de la pantalla principal vía xrandr."""
    env = os.environ.copy()
    env.setdefault("DISPLAY", ":0")
    env.setdefault("XAUTHORITY", f"{Path.home()}/.Xauthority")
    try:
        salida = subprocess.check_output(["xrandr"], env=env).decode("utf-8")

        # 1. Prioridad: monitor marcado como primary.
        for linea in salida.splitlines():
            if " connected" in linea and "primary" in linea:
                match = re.search(r"(\d+)x(\d+)\+(\d+)\+(\d+)", linea)
                if match:
                    w, h, x, y = map(int, match.groups())
                    return {"w": w, "h": h, "x": x, "y": y}

        # 2. Respaldo: monitor con origen en +0+0.
        for linea in salida.splitlines():
            if " connected" in linea:
                match = re.search(r"(\d+)x(\d+)\+(\d+)\+(\d+)", linea)
                if match:
                    w, h, x, y = map(int, match.groups())
                    if x == 0 and y == 0:
                        return {"w": w, "h": h, "x": 0, "y": 0}
    except Exception as e:
        print(f"[GUI_COUNTDOWN] Advertencia detectando monitor con xrandr: {e}")

    return {"w": 1920, "h": 1080, "x": 0, "y": 0}


class CuentaRegresivaApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Iniciando Ingesta Binance")
        self.tiempo_restante = SEGUNDOS_CUENTA
        # El timeout ejecuta el flujo completo; cerrar la ventana lo cancela.
        self.codigo_salida = CODIGO_DESCARGA_GEMINI

        mon = obtener_geometria_pantalla_principal()

        ancho_ventana = 1060
        alto_ventana = 390
        pos_x = mon["x"] + int((mon["w"] / 2) - (ancho_ventana / 2))
        pos_y = mon["y"] + int((mon["h"] / 2) - (alto_ventana / 2))

        self.root.geometry(f"{ancho_ventana}x{alto_ventana}+{pos_x}+{pos_y}")
        self.root.configure(bg="#1f1f1f")
        self.root.attributes("-topmost", True)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.cancelar)

        lbl_titulo = tk.Label(
            self.root,
            text="El pipeline se ejecutará automáticamente en:",
            font=("Arial", 16, "bold"),
            bg="#1f1f1f",
            fg="#ffffff",
        )
        lbl_titulo.pack(pady=(25, 5))

        self.lbl_reloj = tk.Label(
            self.root,
            text=str(self.tiempo_restante),
            font=("Arial", 60, "bold"),
            bg="#1f1f1f",
            fg="#e0a96d",
        )
        self.lbl_reloj.pack(pady=(0, 5))

        lbl_hint = tk.Label(
            self.root,
            text=(
                "Al llegar a 0 se ejecuta Descarga + Gemini. "
                "Gemini usa mouse y teclado durante ~5 min."
            ),
            font=("Arial", 9),
            bg="#1f1f1f",
            fg="#b0b0b0",
        )
        lbl_hint.pack(pady=(0, 5))

        frame_btn = tk.Frame(self.root, bg="#1f1f1f")
        frame_btn.pack(pady=10)

        btn_solo_descarga = tk.Button(
            frame_btn,
            text="Solo descarga\n(sin Gemini)",
            font=("Arial", 11, "bold"),
            bg="#1565c0",
            fg="white",
            cursor="hand2",
            width=18,
            height=2,
            relief="flat",
            command=self.solo_descarga,
        )
        btn_solo_descarga.pack(side=tk.LEFT, padx=8)

        btn_gemini = tk.Button(
            frame_btn,
            text="Descarga + Gemini\n(solo BTC · mouse/teclado)",
            font=("Arial", 11, "bold"),
            bg="#2e7d32",
            fg="white",
            cursor="hand2",
            width=22,
            height=2,
            relief="flat",
            command=self.descarga_gemini,
        )
        btn_gemini.pack(side=tk.LEFT, padx=8)

        btn_grafica = tk.Button(
            frame_btn,
            text="Descarga + Gráfica\n(solo BTC · sin Gemini)",
            font=("Arial", 11, "bold"),
            bg="#6a1b9a",
            fg="white",
            cursor="hand2",
            width=22,
            height=2,
            relief="flat",
            command=self.descarga_grafica,
        )
        btn_grafica.pack(side=tk.LEFT, padx=8)

        btn_cancelar = tk.Button(
            frame_btn,
            text="Cancelar\nProceso",
            font=("Arial", 11, "bold"),
            bg="#c62828",
            fg="white",
            cursor="hand2",
            width=14,
            height=2,
            relief="flat",
            command=self.cancelar,
        )
        btn_cancelar.pack(side=tk.LEFT, padx=8)

        self.actualizar_reloj()

    def actualizar_reloj(self):
        # Primero muestra el valor actual; al llegar a 0 dispara el timeout.
        self.lbl_reloj.config(text=str(self.tiempo_restante))
        if self.tiempo_restante <= 0:
            self.tiempo_agotado()
            return
        self.tiempo_restante -= 1
        self.root.after(1000, self.actualizar_reloj)

    def _cerrar(self, codigo: int):
        """Guarda la acción elegida y cierra la ventana."""
        self.codigo_salida = codigo
        self.root.destroy()

    def solo_descarga(self):
        print("[GUI_COUNTDOWN] Acción elegida: solo descarga (sin Gemini).")
        self._cerrar(CODIGO_SOLO_DESCARGA)

    def descarga_gemini(self):
        print("[GUI_COUNTDOWN] Acción elegida: descarga + Gemini.")
        self._cerrar(CODIGO_DESCARGA_GEMINI)

    def descarga_grafica(self):
        print("[GUI_COUNTDOWN] Acción elegida: descarga + gráfica (sin Gemini).")
        self._cerrar(CODIGO_DESCARGA_GRAFICA)

    def cancelar(self):
        print("[GUI_COUNTDOWN] Acción elegida: cancelar.")
        self._cerrar(CODIGO_CANCELAR)

    def tiempo_agotado(self):
        print("[GUI_COUNTDOWN] Tiempo agotado: se ejecuta descarga + Gemini.")
        self._cerrar(CODIGO_DESCARGA_GEMINI)


if __name__ == "__main__":
    try:
        app = CuentaRegresivaApp()
        app.root.mainloop()
    except Exception as e:
        # Un fallo de la propia GUI no debe lanzar el flujo que mueve mouse y
        # teclado. El launcher interpreta este código como solo descarga.
        print(f"[GUI_COUNTDOWN] Error gráfico: {e}")
        sys.exit(CODIGO_ERROR_GRAFICO)
    sys.exit(app.codigo_salida)