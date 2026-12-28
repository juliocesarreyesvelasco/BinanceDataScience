"""grafica_bollinger_15.py: Genera, guarda y envía la gráfica local.

Lee los dos snapshots de la corrida (velas de 5 min y de 12 h), calcula las
Bandas de Bollinger (20, 2) en 5m, 30m (resample desde 5m) y 12h, y renderiza
el PNG en memoria con la composición acordada: velas 30m de fondo, BB 5m con
relleno, velas 5m al frente, BB 30m/12h en escalón y tabla resumen dibujada
dentro de la imagen. Todo se procesa localmente en CPU con pandas/matplotlib;
no se ejecuta código de Gemini.

La imagen se guarda en `outputs/imagenes/<timestamp>.png` y se envía como
bytes a Telegram, salvo que se indique `--no-enviar` (en ese caso solo se
guarda en disco). El timestamp da nombre tanto al archivo como al adjunto en
Telegram.

Uso:
    venv/bin/python gemini_screen_control_v2/grafica_bollinger_15.py \
        --snapshot-5m RUTA_5M --snapshot-12h RUTA_12H \
        [--timestamp ISO] [--chat-id ID] [--no-enviar] [--debug]

Códigos de salida:
- 0: imagen generada y enviada (o envío omitido con --no-enviar).
- 1: fallo de entorno, argumentos o inesperado.
- 2: no hay un par de snapshots válido para la corrida.
- 3: fallo al leer los CSV o al generar la imagen.
- 4: fallo al enviar la imagen a Telegram.
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import matplotlib

matplotlib.use("Agg", force=True)

import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402
from dotenv import load_dotenv  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_ROOT / "logs"
GEMINI_LOG = LOG_DIR / "gemini.log"
LOGGER_BASE = "gemini_screen_control_v2.grafica_bollinger"
FORMATO_LOG = "%(asctime)s - %(levelname)s - [%(name)s] - %(message)s"

SNAPSHOT_DIR = PROJECT_ROOT / "outputs" / "btcusdt"
IMAGENES_DIR = PROJECT_ROOT / "outputs" / "imagenes"
PATRON_SNAPSHOT = re.compile(r"^Bitcoin_(\d{4}_\d{4})_(5|720)\.csv$")
SUFIJO_SNAPSHOT_5M = "5"
SUFIJO_SNAPSHOT_12H = "720"

ZONA_HORARIA = ZoneInfo("America/Mexico_City")
WINDOW_HOURS = 4
BB_WINDOW = 20
BB_STD = 2.0
FIG_SIZE = (21.0, 9.2)
DPI = 150

COLUMNAS_REQUERIDAS = ("fecha_local", "open", "high", "low", "close")
VARIABLE_TELEGRAM_TOKEN = "TELEGRAM_BOT_TOKEN"
VARIABLE_TELEGRAM_CHAT = "TELEGRAM_CONTROL_CHAT_ID"
TIMEOUT_TELEGRAM_S = 60.0

EXIT_OK = 0
EXIT_ENTORNO = 1
EXIT_SNAPSHOTS = 2
EXIT_GRAFICA = 3
EXIT_TELEGRAM = 4

LOGGER = logging.getLogger(LOGGER_BASE)


class ErrorPaso(RuntimeError):
    """Error con código de salida específico del paso que falló."""

    def __init__(self, mensaje: str, codigo: int) -> None:
        super().__init__(mensaje)
        self.codigo = codigo


def _configurar_logging(nivel: int, consola: bool) -> None:
    """Escribe `logs/gemini.log`; con `consola` duplica el detalle en stderr."""
    LOG_DIR.mkdir(exist_ok=True)
    logger_raiz = logging.getLogger("gemini_screen_control_v2")
    logger_raiz.setLevel(logging.DEBUG)
    logger_raiz.propagate = False

    ruta = str(GEMINI_LOG)
    archivo = next(
        (
            handler
            for handler in logger_raiz.handlers
            if getattr(handler, "baseFilename", None) == ruta
        ),
        None,
    )
    if archivo is None:
        archivo = logging.FileHandler(GEMINI_LOG, encoding="utf-8")
        archivo.setFormatter(logging.Formatter(FORMATO_LOG))
        logger_raiz.addHandler(archivo)
    archivo.setLevel(logging.INFO)

    if consola and not any(
        getattr(handler, "_consola_v2", False) for handler in logger_raiz.handlers
    ):
        consola_handler = logging.StreamHandler()
        consola_handler.setFormatter(logging.Formatter(FORMATO_LOG))
        consola_handler._consola_v2 = True  # type: ignore[attr-defined]
        consola_handler.setLevel(logging.DEBUG)
        logger_raiz.addHandler(consola_handler)

    LOGGER.setLevel(nivel)


def resolver_snapshots() -> tuple[Path, Path]:
    """Devuelve (snapshot 5m, snapshot 12h) de la misma corrida más reciente."""
    if not SNAPSHOT_DIR.is_dir():
        raise ErrorPaso(
            f"No existe el directorio de snapshots {SNAPSHOT_DIR}.",
            EXIT_SNAPSHOTS,
        )

    por_base: dict[str, dict[str, tuple[Path, int]]] = {}
    for ruta in SNAPSHOT_DIR.iterdir():
        if not ruta.is_file():
            continue
        coincidencia = PATRON_SNAPSHOT.match(ruta.name)
        if coincidencia is None:
            continue
        try:
            stat = ruta.stat()
        except OSError:
            continue
        if stat.st_size <= 0:
            continue
        base, sufijo = coincidencia.groups()
        por_base.setdefault(base, {})[sufijo] = (ruta, stat.st_mtime_ns)

    pares = [
        (
            max(
                datos[SUFIJO_SNAPSHOT_5M][1],
                datos[SUFIJO_SNAPSHOT_12H][1],
            ),
            base,
            datos,
        )
        for base, datos in por_base.items()
        if SUFIJO_SNAPSHOT_5M in datos and SUFIJO_SNAPSHOT_12H in datos
    ]
    if not pares:
        raise ErrorPaso(
            f"No hay un par de snapshots 5m/12h de la misma corrida en "
            f"{SNAPSHOT_DIR}.",
            EXIT_SNAPSHOTS,
        )

    _, _base, datos = max(pares, key=lambda item: (item[0], item[1]))
    return datos[SUFIJO_SNAPSHOT_5M][0], datos[SUFIJO_SNAPSHOT_12H][0]


def _validar_ruta_snapshot(ruta: Path, etiqueta: str) -> Path:
    if not ruta.is_file():
        raise ErrorPaso(f"No existe el snapshot {etiqueta}: {ruta}", EXIT_SNAPSHOTS)
    try:
        if ruta.stat().st_size <= 0:
            raise ErrorPaso(
                f"El snapshot {etiqueta} está vacío: {ruta}", EXIT_SNAPSHOTS
            )
    except OSError as exc:
        raise ErrorPaso(
            f"No se pudo consultar el snapshot {etiqueta} {ruta}: {exc}",
            EXIT_SNAPSHOTS,
        ) from exc
    return ruta


def resolver_rutas(
    snapshot_5m: str | None, snapshot_12h: str | None
) -> tuple[Path, Path]:
    """Usa las rutas explícitas o resuelve el último par de la corrida."""
    if bool(snapshot_5m) != bool(snapshot_12h):
        raise ErrorPaso(
            "Deben indicarse --snapshot-5m y --snapshot-12h juntos.",
            EXIT_SNAPSHOTS,
        )
    if snapshot_5m and snapshot_12h:
        return (
            _validar_ruta_snapshot(Path(snapshot_5m).expanduser(), "5m"),
            _validar_ruta_snapshot(Path(snapshot_12h).expanduser(), "12h"),
        )
    return resolver_snapshots()


def _parsear_timestamp_proceso(valor: str | None) -> datetime:
    if not valor:
        return datetime.now(ZONA_HORARIA)
    try:
        momento = datetime.fromisoformat(valor)
    except ValueError as exc:
        raise ErrorPaso(
            f"Timestamp inválido para la imagen: {valor!r}.", EXIT_ENTORNO
        ) from exc
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=ZONA_HORARIA)
    else:
        momento = momento.astimezone(ZONA_HORARIA)
    return momento


def nombre_imagen_proceso(momento: datetime) -> str:
    return f"{momento.strftime('%Y-%m-%d_%H-%M-%S')}.png"


def _convertir_a_cdmx_naive(serie: pd.Series, origen_utc: bool) -> pd.Series:
    """Convierte fechas a hora local de CDMX sin offset.

    El snapshot de 5m se exporta con `fecha_local` en America/Mexico_City;
    el de 12h se exporta con `fecha_local` en UTC. Aquí se homologa todo a
    hora local de CDMX para que la alineación no tenga un desfase de 6 horas.
    """
    try:
        fechas = pd.to_datetime(serie, errors="coerce")
    except (TypeError, ValueError):
        fechas = pd.to_datetime(serie, errors="coerce", utc=True).dt.tz_convert(
            ZONA_HORARIA
        ).dt.tz_localize(None)
    if getattr(fechas.dt, "tz", None) is not None:
        return fechas.dt.tz_convert(ZONA_HORARIA).dt.tz_localize(None)
    if origen_utc:
        return (
            fechas.dt.tz_localize("UTC")
            .dt.tz_convert(ZONA_HORARIA)
            .dt.tz_localize(None)
        )
    return fechas


def _cargar_snapshot(ruta: Path, es_12h: bool) -> pd.DataFrame:
    try:
        df = pd.read_csv(ruta)
    except Exception as exc:
        raise ErrorPaso(
            f"No se pudo leer el snapshot {ruta.name}: {type(exc).__name__}: {exc}",
            EXIT_GRAFICA,
        ) from exc
    if df.empty:
        raise ErrorPaso(f"El snapshot {ruta.name} está vacío.", EXIT_GRAFICA)

    faltantes = [col for col in COLUMNAS_REQUERIDAS if col not in df.columns]
    if faltantes:
        raise ErrorPaso(
            f"Al snapshot {ruta.name} le faltan columnas: {', '.join(faltantes)}.",
            EXIT_GRAFICA,
        )

    df = df.copy()
    df["dt"] = _convertir_a_cdmx_naive(df["fecha_local"], origen_utc=es_12h)
    for columna in ("open", "high", "low", "close", "volume"):
        if columna in df.columns:
            df[columna] = pd.to_numeric(df[columna], errors="coerce")
        elif columna == "volume":
            df[columna] = 0.0
    df = (
        df.dropna(subset=["dt", "open", "high", "low", "close"])
        .sort_values("dt")
        .drop_duplicates("dt")
        .reset_index(drop=True)
    )
    if df.empty:
        raise ErrorPaso(
            f"El snapshot {ruta.name} no contiene filas OHLC válidas.",
            EXIT_GRAFICA,
        )
    return df


def add_bollinger(
    data: pd.DataFrame,
    window: int = BB_WINDOW,
    num_std: float = BB_STD,
    prefix: str = "bb",
) -> pd.DataFrame:
    mid = data["close"].rolling(window=window, min_periods=window).mean()
    std = data["close"].rolling(window=window, min_periods=window).std(ddof=0)
    data[f"{prefix}_mid"] = mid
    data[f"{prefix}_upper"] = mid + num_std * std
    data[f"{prefix}_lower"] = mid - num_std * std
    return data


def _preparar_datos(
    df_5m: pd.DataFrame, df_12h: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    df_5m = add_bollinger(df_5m, prefix="bb_5m")

    ohlc_30m = (
        df_5m.set_index("dt")
        .resample("30min", label="left", closed="left")
        .agg(
            {
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        .dropna(subset=["close"])
    )
    ohlc_30m = add_bollinger(ohlc_30m, prefix="bb_30m")

    bb_30m_cols = ohlc_30m[
        ["bb_30m_mid", "bb_30m_upper", "bb_30m_lower"]
    ].copy()
    bb_30m_cols["dt_close_30m"] = bb_30m_cols.index + pd.Timedelta(minutes=30)
    bb_30m_cols = bb_30m_cols.reset_index().rename(columns={"dt": "dt_left_30m"})
    df_5m = pd.merge_asof(
        df_5m.sort_values("dt"),
        bb_30m_cols.sort_values("dt_close_30m"),
        left_on="dt",
        right_on="dt_close_30m",
        direction="backward",
    )

    df_12h = add_bollinger(df_12h, prefix="bb_12h")
    bb_12h_cols = df_12h[
        ["bb_12h_mid", "bb_12h_upper", "bb_12h_lower"]
    ].copy()
    bb_12h_cols["dt_close_12h"] = df_12h["dt"] + pd.Timedelta(hours=12)
    df_5m = pd.merge_asof(
        df_5m.sort_values("dt"),
        bb_12h_cols[["dt_close_12h", "bb_12h_mid", "bb_12h_upper", "bb_12h_lower"]]
        .sort_values("dt_close_12h"),
        left_on="dt",
        right_on="dt_close_12h",
        direction="backward",
    )

    end_dt = df_5m["dt"].max()
    start_dt = end_dt - pd.Timedelta(hours=WINDOW_HOURS)
    df_plot = df_5m[df_5m["dt"] >= start_dt].copy().reset_index(drop=True)
    ohlc_30m_win = ohlc_30m[
        (ohlc_30m.index >= start_dt) & (ohlc_30m.index <= end_dt)
    ].copy()

    if df_plot.empty:
        raise ErrorPaso(
            "No hay velas de 5m en la ventana de énfasis de la gráfica.",
            EXIT_GRAFICA,
        )
    columnas_bb = [
        "bb_5m_lower",
        "bb_5m_mid",
        "bb_5m_upper",
        "bb_30m_lower",
        "bb_30m_mid",
        "bb_30m_upper",
        "bb_12h_lower",
        "bb_12h_mid",
        "bb_12h_upper",
    ]
    if df_plot[columnas_bb].iloc[-1].isna().any():
        raise ErrorPaso(
            "No hay suficientes velas para calcular las Bandas de Bollinger "
            "de 5m/30m/12h en la ventana de la gráfica.",
            EXIT_GRAFICA,
        )
    return df_plot, ohlc_30m_win


def _resumen_bb(df_plot: pd.DataFrame) -> dict[str, dict[str, float]]:
    ultimo = df_plot.iloc[-1]
    return {
        "5m": {
            "Lower": float(ultimo["bb_5m_lower"]),
            "Mid": float(ultimo["bb_5m_mid"]),
            "Upper": float(ultimo["bb_5m_upper"]),
        },
        "30m": {
            "Lower": float(ultimo["bb_30m_lower"]),
            "Mid": float(ultimo["bb_30m_mid"]),
            "Upper": float(ultimo["bb_30m_upper"]),
        },
        "12h": {
            "Lower": float(ultimo["bb_12h_lower"]),
            "Mid": float(ultimo["bb_12h_mid"]),
            "Upper": float(ultimo["bb_12h_upper"]),
        },
    }


def _dibujar_grafica(
    df_plot: pd.DataFrame,
    ohlc_30m_win: pd.DataFrame,
    resumen: dict[str, dict[str, float]],
) -> bytes:
    end_dt = df_plot["dt"].max()
    start_dt = end_dt - pd.Timedelta(hours=WINDOW_HOURS)
    y_min, y_max = df_plot["low"].min(), df_plot["high"].max()
    pad = (y_max - y_min) * 0.08

    fig, (ax, ax_tabla) = plt.subplots(
        2,
        1,
        figsize=FIG_SIZE,
        gridspec_kw={"height_ratios": [8.0, 1.35], "hspace": 0.6},
    )

    # Velas 30m OHLC completas (fondo, difuminadas, contorno remarcado + ticks O/C)
    for t_left, row in ohlc_30m_win.iterrows():
        o, h, l, c = row["open"], row["high"], row["low"], row["close"]
        is_bull = c >= o
        edge_col = "#15803d" if is_bull else "#b91c1c"
        fill_col = "#86efac" if is_bull else "#fca5a5"
        t_right = t_left + pd.Timedelta(minutes=30)
        x0, x1 = mdates.date2num(t_left), mdates.date2num(t_right)
        xm = (x0 + x1) / 2.0
        w = (x1 - x0) * 0.88

        ax.plot(
            [xm, xm],
            [l, h],
            color=edge_col,
            linewidth=1.8,
            alpha=0.85,
            zorder=1,
        )
        body_low = min(o, c)
        body_h = max(abs(c - o), (y_max - y_min) * 0.001)
        ax.add_patch(
            Rectangle(
                (xm - w / 2, body_low),
                w,
                body_h,
                facecolor=fill_col,
                alpha=0.22,
                edgecolor=edge_col,
                linewidth=2.0,
                zorder=2,
            )
        )
        tick_half = w * 0.5
        ax.plot(
            [xm - tick_half, xm],
            [o, o],
            color=edge_col,
            linewidth=2.2,
            alpha=0.95,
            zorder=3,
        )
        ax.plot(
            [xm, xm + tick_half],
            [c, c],
            color=edge_col,
            linewidth=2.2,
            alpha=0.95,
            zorder=3,
        )

    # Relleno suave BB 5m
    ax.fill_between(
        df_plot["dt"],
        df_plot["bb_5m_lower"],
        df_plot["bb_5m_upper"],
        color="#3b82f6",
        alpha=0.06,
        zorder=2,
    )

    # Velas 5m estilizadas (primer plano)
    x_5m = mdates.date2num(df_plot["dt"])
    candle_w = (
        (x_5m[1] - x_5m[0]) * 0.46 if len(x_5m) > 1 else 0.0015
    )
    for i in range(len(df_plot)):
        o, h, l, c = df_plot.loc[i, ["open", "high", "low", "close"]]
        is_bull = c >= o
        col = "#16a34a" if is_bull else "#dc2626"
        xi = x_5m[i]
        ax.plot([xi, xi], [l, h], color=col, linewidth=1.0, zorder=5)
        body_low = min(o, c)
        body_h = max(abs(c - o), (y_max - y_min) * 0.001)
        ax.add_patch(
            Rectangle(
                (xi - candle_w / 2, body_low),
                candle_w,
                body_h,
                facecolor=col,
                edgecolor=col,
                linewidth=0.55,
                zorder=6,
            )
        )

    # BB 5m (con relleno previo)
    ax.plot(
        df_plot["dt"],
        df_plot["bb_5m_mid"],
        color="#2563eb",
        lw=1.2,
        ls="--",
        zorder=7,
    )
    ax.plot(
        df_plot["dt"],
        df_plot["bb_5m_upper"],
        color="#3b82f6",
        lw=1.0,
        alpha=0.85,
        zorder=7,
    )
    ax.plot(
        df_plot["dt"],
        df_plot["bb_5m_lower"],
        color="#3b82f6",
        lw=1.0,
        alpha=0.85,
        zorder=7,
    )

    # BB 30m (sin relleno)
    ax.plot(
        df_plot["dt"],
        df_plot["bb_30m_mid"],
        color="#d97706",
        lw=1.55,
        drawstyle="steps-post",
        zorder=8,
    )
    ax.plot(
        df_plot["dt"],
        df_plot["bb_30m_upper"],
        color="#f59e0b",
        lw=1.15,
        ls="-.",
        drawstyle="steps-post",
        zorder=8,
    )
    ax.plot(
        df_plot["dt"],
        df_plot["bb_30m_lower"],
        color="#f59e0b",
        lw=1.15,
        ls="-.",
        drawstyle="steps-post",
        zorder=8,
    )

    # BB 12h (sin relleno)
    ax.plot(
        df_plot["dt"],
        df_plot["bb_12h_mid"],
        color="#7c3aed",
        lw=1.9,
        drawstyle="steps-post",
        zorder=9,
    )
    ax.plot(
        df_plot["dt"],
        df_plot["bb_12h_upper"],
        color="#8b5cf6",
        lw=1.35,
        ls=":",
        drawstyle="steps-post",
        zorder=9,
    )
    ax.plot(
        df_plot["dt"],
        df_plot["bb_12h_lower"],
        color="#8b5cf6",
        lw=1.35,
        ls=":",
        drawstyle="steps-post",
        zorder=9,
    )

    legend_elements = [
        Line2D([0], [0], color="#16a34a", lw=4, label="Velas 5m Alcista / Bajista"),
        Rectangle(
            (0, 0),
            1,
            1,
            facecolor="#86efac",
            edgecolor="#15803d",
            alpha=0.45,
            lw=2.0,
            label="Velas 30m OHLC (closed=left)",
        ),
        Line2D([0], [0], color="#2563eb", lw=1.2, ls="--", label="BB 5m (20,2) Mid"),
        Line2D([0], [0], color="#3b82f6", lw=1.0, label="BB 5m Upper/Lower"),
        Line2D([0], [0], color="#d97706", lw=1.55, label="BB 30m (20,2) Mid"),
        Line2D(
            [0],
            [0],
            color="#f59e0b",
            lw=1.15,
            ls="-.",
            label="BB 30m Upper/Lower",
        ),
        Line2D([0], [0], color="#7c3aed", lw=1.9, label="BB 12h (20,2) Mid"),
        Line2D([0], [0], color="#8b5cf6", lw=1.35, ls=":", label="BB 12h Upper/Lower"),
    ]
    ax.legend(
        handles=legend_elements,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.13),
        ncol=4,
        fontsize=9.2,
        framealpha=0.95,
    )

    ax.set_xlim(start_dt, end_dt)
    ax.set_ylim(y_min - pad, y_max + pad)
    ax.set_title(
        "Bitcoin — Velas 5m + Velas 30m OHLC (closed=left) + "
        f"BB (20,2) 5m / 30m / 12h (Últimas {WINDOW_HOURS}h)",
        fontsize=13.5,
        fontweight="bold",
        pad=46,
    )
    ax.set_xlabel("Fecha / Hora local (America/Mexico_City)")
    ax.set_ylabel("Precio (USD)")
    ax.grid(True, linestyle=":", alpha=0.5)
    ax.xaxis.set_major_locator(mdates.MinuteLocator(byminute=[0, 30]))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))

    # Tabla resumen dibujada dentro del PNG
    filas = ["5m", "30m", "12h"]
    columnas = ["Lower", "Mid", "Upper"]
    celdas = [
        [f"{resumen[fila][columna]:.2f}" for columna in columnas]
        for fila in filas
    ]
    ax_tabla.axis("off")
    tabla = ax_tabla.table(
        cellText=celdas,
        rowLabels=filas,
        colLabels=columnas,
        loc="center",
        cellLoc="center",
        rowLoc="center",
    )
    tabla.auto_set_font_size(False)
    tabla.set_fontsize(10)
    tabla.scale(1.0, 1.3)
    for (fila, columna), celda in tabla.get_celld().items():
        celda.set_edgecolor("#94a3b8")
        celda.set_linewidth(0.8)
        if fila == 0:
            celda.set_facecolor("#e2e8f0")
            celda.set_text_props(weight="bold")
    ax_tabla.set_title(
        "Resumen Bandas de Bollinger (20, 2) — últimos valores",
        fontsize=11,
        fontweight="bold",
        pad=10,
    )

    buffer = io.BytesIO()
    try:
        plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
        fig.savefig(buffer, format="png", dpi=DPI, bbox_inches="tight")
    finally:
        plt.close(fig)
    return buffer.getvalue()


def construir_grafica(
    snapshot_5m: Path,
    snapshot_12h: Path,
) -> dict[str, object]:
    """Lee ambos CSV, dibuja la gráfica en memoria y devuelve el resumen."""
    df_5m = _cargar_snapshot(snapshot_5m, es_12h=False)
    df_12h = _cargar_snapshot(snapshot_12h, es_12h=True)
    df_plot, ohlc_30m_win = _preparar_datos(df_5m, df_12h)
    resumen = _resumen_bb(df_plot)
    imagen_bytes = _dibujar_grafica(df_plot, ohlc_30m_win, resumen)
    if not imagen_bytes:
        raise ErrorPaso(
            "No se generó la imagen PNG en memoria.", EXIT_GRAFICA
        )
    ultimo = df_plot.iloc[-1]
    return {
        "imagen_bytes": imagen_bytes,
        "fecha_ultima_local": ultimo["dt"].isoformat(sep=" "),
        "close": float(ultimo["close"]),
        "resumen": resumen,
    }


def guardar_imagen(imagen: bytes, nombre: str, directorio: Path | None = None) -> Path:
    """Guarda la gráfica en disco y devuelve su ruta final."""
    destino_dir = directorio or IMAGENES_DIR
    ruta = destino_dir / nombre
    try:
        destino_dir.mkdir(parents=True, exist_ok=True)
        temporal = ruta.with_name(f".{ruta.name}.tmp")
        temporal.write_bytes(imagen)
        temporal.replace(ruta)
    except OSError as exc:
        raise ErrorPaso(
            f"No se pudo guardar la gráfica {nombre} en {destino_dir}: {exc}",
            EXIT_GRAFICA,
        ) from exc
    return ruta


def _credenciales_telegram(chat_id: str | None) -> tuple[str, str]:
    load_dotenv(PROJECT_ROOT / ".env")
    token = os.environ.get(VARIABLE_TELEGRAM_TOKEN, "").strip()
    chat = (chat_id or os.environ.get(VARIABLE_TELEGRAM_CHAT, "")).strip()
    return token, chat


def enviar_imagen(imagen: bytes, nombre: str, token: str, chat: str) -> bool:
    if not imagen:
        LOGGER.error("Imagen Telegram no enviada: los bytes están vacíos.")
        return False
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    try:
        respuesta = requests.post(
            url,
            data={"chat_id": chat},
            files={"photo": (nombre, imagen, "image/png")},
            timeout=TIMEOUT_TELEGRAM_S,
        )
    except Exception as exc:
        LOGGER.error("Imagen Telegram falló por %s.", type(exc).__name__)
        return False
    ok = False
    try:
        ok = respuesta.status_code == 200 and bool(respuesta.json().get("ok"))
    except ValueError:
        ok = False
    LOGGER.debug(
        "Imagen Telegram %s (http=%d, nombre=%s, bytes=%d).",
        "enviada" if ok else "rechazada",
        respuesta.status_code,
        nombre,
        len(imagen),
    )
    return ok


def procesar(
    snapshot_5m: str | None,
    snapshot_12h: str | None,
    timestamp_arg: str | None,
    chat_id: str | None,
    no_enviar: bool,
) -> dict[str, object]:
    inicio = time.perf_counter()
    ruta_5m, ruta_12h = resolver_rutas(snapshot_5m, snapshot_12h)
    momento = _parsear_timestamp_proceso(timestamp_arg)
    nombre_imagen = nombre_imagen_proceso(momento)
    LOGGER.info(
        "Generando gráfica local en memoria: 5m=%s 12h=%s nombre=%s.",
        ruta_5m.name,
        ruta_12h.name,
        nombre_imagen,
    )
    resultado = construir_grafica(ruta_5m, ruta_12h)
    imagen_bytes = resultado.pop("imagen_bytes")
    resultado["nombre_imagen"] = nombre_imagen
    resultado["bytes_imagen"] = len(imagen_bytes)
    resultado["timestamp_proceso"] = momento.isoformat(timespec="seconds")
    resultado["snapshot_5m"] = ruta_5m.name
    resultado["snapshot_12h"] = ruta_12h.name
    LOGGER.info(
        "Gráfica local generada en memoria: nombre=%s bytes=%d close=%.2f "
        "resumen=%s.",
        nombre_imagen,
        resultado["bytes_imagen"],
        resultado["close"],
        resultado["resumen"],
    )

    ruta_imagen = guardar_imagen(imagen_bytes, nombre_imagen)
    resultado["ruta_imagen"] = str(ruta_imagen)
    LOGGER.info("Gráfica guardada en disco: ruta=%s.", ruta_imagen)

    if no_enviar:
        resultado["enviado"] = False
        resultado["telegram"] = "omitido"
    else:
        token, chat = _credenciales_telegram(chat_id)
        if not token or not chat:
            raise ErrorPaso(
                f"Faltan credenciales de Telegram ({VARIABLE_TELEGRAM_TOKEN} "
                f"o {VARIABLE_TELEGRAM_CHAT}).",
                EXIT_TELEGRAM,
            )
        ok = enviar_imagen(imagen_bytes, nombre_imagen, token, chat)
        if not ok:
            raise ErrorPaso(
                f"Telegram rechazó o no recibió la imagen {nombre_imagen}.",
                EXIT_TELEGRAM,
            )
        resultado["enviado"] = True
        resultado["telegram"] = "enviado"

    resultado["duracion_s"] = round(time.perf_counter() - inicio, 2)
    return resultado


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Genera la gráfica de Bandas de Bollinger 5m/30m/12h a partir de "
            "los snapshots 5m y 12h, la guarda en outputs/imagenes y envía sus "
            "bytes a Telegram."
        )
    )
    parser.add_argument("--snapshot-5m", help="Ruta del snapshot de 5 minutos.")
    parser.add_argument("--snapshot-12h", help="Ruta del snapshot de 12 horas.")
    parser.add_argument(
        "--timestamp",
        help="Timestamp ISO del proceso para nombrar el adjunto en Telegram.",
    )
    parser.add_argument(
        "--chat-id",
        help=(
            "Chat de Telegram; por defecto se usa "
            f"{VARIABLE_TELEGRAM_CHAT} del .env."
        ),
    )
    parser.add_argument(
        "--no-enviar",
        action="store_true",
        help="Genera y guarda la gráfica; no la envía a Telegram.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Duplica DEBUG en stderr.",
    )
    args = parser.parse_args()
    _configurar_logging(logging.DEBUG, consola=args.debug)

    LOGGER.info(
        "===== grafica_bollinger: pid=%s snapshot_5m=%s snapshot_12h=%s "
        "no_enviar=%s =====",
        os.getpid(),
        args.snapshot_5m,
        args.snapshot_12h,
        args.no_enviar,
    )
    try:
        resultado = procesar(
            args.snapshot_5m,
            args.snapshot_12h,
            args.timestamp,
            args.chat_id,
            args.no_enviar,
        )
    except ErrorPaso as exc:
        LOGGER.error("Paso fallido (codigo=%d): %s", exc.codigo, exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return exc.codigo
    except Exception as exc:
        LOGGER.exception("No se pudo generar/enviar la gráfica: %s", exc)
        print(f"[ERROR] {exc}", file=sys.stderr, flush=True)
        return EXIT_ENTORNO

    print(
        f"[GRAFICA] imagen={resultado['nombre_imagen']} "
        f"ruta={resultado['ruta_imagen']} "
        f"bytes={resultado['bytes_imagen']} "
        f"telegram={resultado['telegram']}.",
        flush=True,
    )
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
