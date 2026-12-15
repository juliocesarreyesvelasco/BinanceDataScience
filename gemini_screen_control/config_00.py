"""config_00.py: Parámetros fijos del control de pantalla de Gemini.

Supuestos del primer incremento:
- Una sola pantalla X11 de 1920x1080.
- Google Chrome maximizado en (0,0).
- Gemini abierto como página inicial de Chrome.
- Interfaz en español y tema claro.

Las coordenadas se calibraron con esa configuración. Un cambio de resolución,
zoom, tema o diseño de Gemini puede invalidarlas.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Se usará en el siguiente incremento (adjuntar archivo, prompt y respuesta).
RUTA_PROMPT = PROJECT_ROOT / "logs" / "prompt_gemini.txt"

NAVEGADOR = "google-chrome"
CLASE_VENTANA = "google-chrome.Google-chrome"
TITULO_GEMINI = "gemini"

ANCHO_PANTALLA = 1920
ALTO_PANTALLA = 1080
TOLERANCIA_ALTO_VENTANA = 60

ESPERA_ARRANQUE_S = 25.0
ESPERA_PAGINA_S = 25.0
ESPERA_MAXIMIZAR_S = 8.0
ESPERA_UI_S = 1.0
INTERVALO_SONDEO_S = 0.4
PAUSA_PYAUTOGUI_S = 0.15

# Regiones (x0, y0, x1, y1) medidas sobre la captura de pantalla completa.
REGION_ICONO_GEMINI = (13, 103, 43, 132)
REGION_WORDMARK = (50, 106, 114, 128)
REGION_TEXTO_PANEL = (50, 158, 195, 180)

# Caja (x0, y0, x1, y1) del icono multicolor medida en la calibración. Si el
# zoom o la posición cambian, la caja se desplaza y el flujo se detiene.
BBOX_ICONO_GEMINI = (16, 106, 40, 129)
TOLERANCIA_BBOX_ICONO = 4

# Clics fijos. El segundo queda reservado para el flujo inverso.
CLICK_EXPANDIR_PANEL = (20, 100)
CLICK_COLAPSAR_PANEL = (286, 109)

# Apertura de Chrome desde el menú Inicio de XFCE (Whisker Menu).
# El panel está abajo a la izquierda; el icono de Inicio ocupa el primer
# plugin. Tras abrirlo se activa el menú, se escribe "chrome" y se pulsa Enter.
CLICK_INICIO = (16, 1063)
TITULO_MENU_INICIO = "Whisker Menu"
BUSQUEDA_CHROME = "chrome"
ESPERA_MENU_INICIO_S = 1.0
ESPERA_BUSQUEDA_INICIO_S = 1.0

UMBRAL_PIXELES_ICONO = 60
UMBRAL_STDDEV_PANEL = 15.0

# --- Inicio de sesión de Google (solo si la sesión está cerrada) ---
# Botón superior derecho "Iniciar sesión" de la página de Gemini. El color se
# midió sobre las capturas de hola_deepseek: relleno azul claro #9DD2FF.
REGION_BOTON_LOGIN = (1760, 95, 1915, 150)
COLOR_BOTON_LOGIN = (157, 210, 255)
TOLERANCIA_COLOR_LOGIN = 10
UMBRAL_PIXELES_LOGIN = 300
# Con la sesión iniciada, Gemini muestra otro botón azul ("Probar") en la misma
# franja. "Iniciar sesión" queda pegado al borde derecho (x≈1906) y "Probar"
# termina antes (x≈1853). Estas dos cotas evitan confundirlos.
BORDE_DERECHO_MIN_LOGIN = 1890
ANCHO_MINIMO_LOGIN = 110

# Borde azul #0B57D0 del campo de contraseña de accounts.google.com.
REGION_CAMPO_PASSWORD = (975, 490, 1455, 565)
COLOR_AZUL_GOOGLE = (11, 87, 208)
TOLERANCIA_COLOR_AZUL = 35
UMBRAL_PIXELES_PASSWORD = 150

# Coordenadas fijas del flujo de acceso, medidas sobre las capturas.
CLICK_LOGIN = (1845, 121)
CLICK_CUENTA = (1180, 497)
CLICK_CAMPO_PASSWORD = (1215, 540)
CLICK_SIGUIENTE = (1389, 670)

ESPERA_TRANSICION_S = 1.2
INTERVALO_TECLADO_S = 0.05
# Variable de entorno donde vive la contraseña; nunca se escribe en el código.
VARIABLE_PASSWORD = "GEMINI_PASSWORD"

# --- Flujo de cuaderno TradingBitcoin y adjunto del snapshot 5m ---
# Coordenadas fijas medidas sobre las capturas screen1..screen6 de hola_deepseek.
CLICK_CUADERNO = (150, 465)
CLICK_CONVERSACION = (1000, 698)
CLICK_MAS = (785, 939)
CLICK_SUBIR_ARCHIVOS = (867, 579)
CLICK_ABRIR_DIALOGO = (1455, 939)
CLICK_COLUMNA_ARCHIVO_X = 760

# Regiones (x0, y0, x1, y1) para validar cada paso con OCR.
REGION_CONVERSACIONES = (650, 630, 1500, 735)
REGION_COMPOSER_COMPACTO = (700, 900, 1050, 980)
REGION_MENU_SUBIR = (780, 552, 1040, 600)
REGION_TITULO_DIALOGO = (700, 82, 1450, 122)
REGION_LISTA_ARCHIVOS = (630, 180, 1230, 500)

# Botón de envío del composer: azul claro solo cuando hay adjunto. El tono
# varía entre corridas ((157,210,255) y (145,194,235)), así que se detecta por
# rango y por dominancia del canal azul.
REGION_BOTON_ENVIAR = (1425, 915, 1475, 965)
ENVIAR_R_MINIMO = 120
ENVIAR_R_MAXIMO = 195
ENVIAR_G_MINIMO = 170
ENVIAR_G_MAXIMO = 230
ENVIAR_B_MINIMO = 225
ENVIAR_DIFERENCIA_BR_MINIMA = 50
ENVIAR_DIFERENCIA_GR_MINIMA = 20
UMBRAL_PIXELES_ENVIAR = 300

# La tarjeta del adjunto puede partir el nombre en dos líneas. Se concatenan
# las líneas alineadas a la izquierda con la que contiene "bitcoin".
REGION_TARJETA_ADJUNTO = (720, 690, 1030, 905)
TOLERANCIA_X_TARJETA = 15
MAX_GAP_Y_TARJETA = 30

# Fila seleccionada en el diálogo GTK (degradado azul).
COLOR_FILA_SELECCIONADA = (84, 153, 190)
TOLERANCIA_COLOR_SELECCION = 32
UMBRAL_PIXELES_SELECCION = 1500

ESPERA_CONVERSACION_LISTA_S = 4.0
ESPERA_CUADERNO_S = 2.0
ESPERA_MENU_MAX_S = 4.0
ESPERA_DIALOGO_S = 10.0
ESPERA_ADJUNTO_S = 25.0
INTERVALO_OCR_S = 0.5

# Snapshot 5m más reciente generado por data_ingestion.
SNAPSHOT_DIR = PROJECT_ROOT / "outputs" / "btcusdt"
PATRON_SNAPSHOT_5M = "Bitcoin_*_5.csv"

# Respaldo local de cada respuesta copiada de Gemini.
RESPUESTAS_DIR = PROJECT_ROOT / "hola_deepseek"

# Alertas de error por Telegram (mismos nombres que usa telegram_control).
VARIABLE_TELEGRAM_TOKEN = "TELEGRAM_BOT_TOKEN"
VARIABLES_TELEGRAM_CHAT = ("TELEGRAM_GEMINI_CHAT_ID", "TELEGRAM_CONTROL_CHAT_ID")

# Capturas de progreso enviadas a Telegram en los hitos del flujo. No se
# capturan pasos de autenticación para no exponer datos de la cuenta.
CAPTURAS_PASOS_ACTIVAS = True
PAUSA_ENTRE_CAPTURAS_S = 0.3
TIMEOUT_TELEGRAM_PASOS_S = 10.0

# --- Envío del prompt tras adjuntar el snapshot ---
CLICK_COMPOSER = (900, 905)
# Zona donde se dibuja el texto escrito (debajo de la tarjeta del adjunto).
REGION_TEXTO_COMPOSER = (800, 845, 1450, 942)
# Zona del placeholder compacto cuando el composer queda vacío tras enviar.
REGION_COMPOSER_VACIO = (700, 900, 1050, 980)
FRAGMENTO_VERIFICACION_PROMPT = "microestructura"
ESPERA_ENVIO_S = 20.0
INTERVALO_TECLADO_PROMPT_S = 0.015

# --- Fin de respuesta, copia del resultado y envío a Telegram ---
# Botón del composer: cuadrado relleno mientras Gemini procesa, micrófono
# (contorno alto) cuando termina. Se clasifica por forma, no por color.
REGION_BOTON_COMPOSER = (1425, 920, 1470, 960)
UMBRAL_OSCURO_COMPOSER = 120
RELLENO_MINIMO_STOP = 0.70
ANCHO_MAXIMO_STOP = 16
ALTO_MAXIMO_STOP = 16
RELLENO_MAXIMO_MIC = 0.45
ALTO_MINIMO_MIC = 16

INTERVALO_PROCESO_S = 2.0
LECTURAS_MIC_CONSECUTIVAS = 2
ESPERA_RESPUESTA_S = 540.0
MAX_LECTURAS_DESCONOCIDAS = 10

# Fila de acciones de la respuesta: pulgar arriba/abajo, rehacer, copiar, más.
REGION_FILA_ACCIONES = (700, 840, 950, 900)
UMBRAL_OSCURO_ICONO = 160
CLICK_COPIAR_FALLBACK = (845, 876)
MAX_SCROLLS_RESPUESTA = 12
PASO_SCROLL_RESPUESTA = -600
PUNTO_SCROLL = (1100, 600)
ESPERA_SCROLL_S = 0.6
ESPERA_CIERRE_CHROME_S = 15.0

# Validación del texto copiado contra el OCR de la respuesta visible.
REGION_TEXTO_RESPUESTA = (650, 300, 1560, 840)
ESPERA_PORTAPAPELES_S = 6.0
INTERVALO_PORTAPAPELES_S = 0.4
MIN_CARACTERES_RESPUESTA = 80
LONGITUD_MINIMA_TOKEN = 7
TOKENS_VALIDACION_MINIMOS = 2

LIMITE_TELEGRAM = 4000

# --- Postprocesamiento de la respuesta copiada ---
# Alerta textual que Gemini debe añadir cuando el prompt no le da datos
# suficientes para completar el análisis.
ALERTA_COMPLETITUD = (
    "NOTA IMPORTANTE, EL ACTUAL PROMT ESTA LIMITADO EN SU RESPUESTA, "
    "SE REQUIERE MAYOR INTERACCION."
)

# El código Python de la respuesta se ejecuta aislado con bubblewrap para
# regenerar la gráfica. Sin red, sin acceso al proyecto y con límites de
# recursos. El CSV de la corrida se copia a la carpeta temporal de trabajo.
EJECUTABLE_BWRAP = "bwrap"
DIRECTORIO_TEMPORAL = Path("/tmp/opencode")
TIMEOUT_GRAFICOS_S = 90.0
CPU_GRAFICOS_S = 75
MEMORIA_MAXIMA_GRAFICOS_MB = 4096
TAMANO_MAXIMO_ARCHIVO_GRAFICO_MB = 200
MAX_PROCESOS_GRAFICOS = 4096
MAX_ARCHIVOS_ABIERTOS_GRAFICOS = 128
MAX_PIXELES_GRAFICA = 40_000_000
MIN_ANCHO_GRAFICA = 320
MIN_ALTO_GRAFICA = 200
GRAFICOS_DIR = PROJECT_ROOT / "logs" / "graficos"
NOMBRE_IMAGEN_GRAFICA = "imagen.png"

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_NAVEGADOR = 2
EXIT_PAGINA = 3
EXIT_PANEL = 4
EXIT_INESPERADO = 5
EXIT_SESION = 6
EXIT_CUADERNO = 7
EXIT_OCR = 8
EXIT_PROMPT = 9
EXIT_RESPUESTA = 10
EXIT_CIERRE_CHROME = 11
