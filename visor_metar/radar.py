"""Radar RainViewer: metadatos, fotograma de cada hora y teselas del mapa.

RainViewer solo publica la lista de las últimas 2 h, pero sigue sirviendo durante un tiempo
las imágenes que retira de ella. El recopilador (v4.37 o posterior) anota sus direcciones en
la tabla radar_imagenes; aquí se añaden las que el servicio todavía entrega.
"""

import base64
import logging
import math
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone

import pydeck as pdk
import requests
import streamlit as st

from .rutas import ruta_base_metar


registro = logging.getLogger("visor_metar")

SEGUNDOS_ENTRE_IMAGENES = 900  # llegan cada 10 min; con más separación, falta alguna
SEGUNDOS_BUCLE = 2 * 3600  # lo que se anima, hasta la hora del mapa


@st.cache_data(ttl=300, show_spinner=False)
def cargar_metadatos_radar_rainviewer():
    """Imágenes de radar disponibles, cada 10 min: las publicadas (2 h) y las anteriores anotadas."""
    url = "https://api.rainviewer.com/public/weather-maps.json"
    respuesta = requests.get(url, timeout=12)
    respuesta.raise_for_status()
    datos = respuesta.json()
    frames = datos.get("radar", {}).get("past", [])
    host = datos.get("host")
    if not host or not frames:
        raise ValueError("RainViewer no ha devuelto imágenes de radar.")
    host = host.rstrip("/")
    anteriores = leer_imagenes_anotadas(host, min(int(f["time"]) for f in frames))
    return host, quitar_retiradas(host, anteriores) + frames


def leer_imagenes_anotadas(host, antes_de):
    """Imágenes anteriores a una hora anotadas por el recopilador, de antigua a reciente."""
    ruta = os.path.abspath(ruta_base_metar())
    try:
        with closing(sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=10)) as con:
            if not con.execute("SELECT 1 FROM sqlite_master WHERE name='radar_imagenes'").fetchone():
                return []
            filas = con.execute(
                "SELECT hora, ruta FROM radar_imagenes WHERE hora < ? AND servidor = ? ORDER BY hora",
                (antes_de, host),
            ).fetchall()
    except (sqlite3.Error, OSError):
        registro.warning("No se pudo leer la lista de imágenes de radar", exc_info=True)
        return []
    return [{"time": hora, "path": ruta_imagen} for hora, ruta_imagen in filas]


def sigue_disponible(url_frame):
    """False solo si el servicio dice que ya no tiene la imagen."""
    try:
        return requests.get(f"{url_frame}/256/2/1/1/2/1_1.png", timeout=6).status_code not in (404, 410)
    except requests.RequestException:
        return True


def quitar_retiradas(host, frames):
    """Descarta las imágenes que RainViewer ya no sirve: no se promete un radar que no se verá.

    Se retiran por antigüedad, así que basta buscar la primera que siga disponible
    (una petición si están todas; unas ocho, si no).
    """
    primera, fin = 0, len(frames)
    prueba = 0
    while primera < fin:
        if sigue_disponible(host + frames[prueba]["path"].rstrip("/")):
            fin = prueba
        else:
            primera = prueba + 1
        prueba = (primera + fin) // 2
    return frames[primera:]


def crear_capas_radar_rainviewer(url_base_frame, lat_centro, lon_centro, zoom_mapa):
    """Crea una cuadrícula 5x5 de teselas radar alrededor del centro visible.

    Se conserva el límite de zoom publicado por RainViewer para esta capa.
    La cuadrícula ampliada deja margen para desplazamientos. En cuanto el navegador
    localiza el mapa, bucle_radar.js las cambia por las del zoom y la zona a la vista.
    """
    if not url_base_frame:
        ruta_transparente = os.path.join(
            tempfile.gettempdir(), "visor_metar_radar_transparente_v2.png"
        )
        if not getattr(crear_capas_radar_rainviewer, "_png_listo", False):
            if not os.path.exists(ruta_transparente):
                png_transparente = base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII="
                )
                with open(ruta_transparente, "wb") as archivo_png:
                    archivo_png.write(png_transparente)
            crear_capas_radar_rainviewer._png_listo = True
        imagen_tesela = ruta_transparente
        opacidad_tesela = 0
    else:
        imagen_tesela = None
        opacidad_tesela = 0.58

    zoom_radar = max(2, min(7, int(round(float(zoom_mapa)))))
    n = 2 ** zoom_radar

    lat_centro = max(-85.05112878, min(85.05112878, float(lat_centro)))
    lon_centro = ((float(lon_centro) + 180.0) % 360.0) - 180.0

    x_centro = int((lon_centro + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat_centro)
    y_centro = int(
        (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    )
    y_centro = max(0, min(n - 1, y_centro))

    capas = []
    # Con el mundo entero solo hay 4 columnas: sin repetir ninguna, o el navegador las rechaza.
    for x in dict.fromkeys((x_centro + d) % n for d in range(-2, 3)):
        for desplazamiento_y in range(-2, 3):
            y = y_centro + desplazamiento_y
            if y < 0 or y >= n:
                continue

            oeste = x / n * 360.0 - 180.0
            este = (x + 1) / n * 360.0 - 180.0
            norte = math.degrees(
                math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n)))
            )
            sur = math.degrees(
                math.atan(math.sinh(math.pi * (1.0 - 2.0 * (y + 1) / n)))
            )
            url_tesela = (
                f"{url_base_frame}/512/{zoom_radar}/{x}/{y}/2/1_1.png"
                if url_base_frame else imagen_tesela
            )
            capas.append(
                pdk.Layer(
                    "BitmapLayer",
                    id=f"radar-rainviewer-{zoom_radar}-{x}-{y}",
                    data=None,
                    image=url_tesela,
                    bounds=[oeste, sur, este, norte],
                    opacity=opacidad_tesela,
                    pickable=False,
                )
            )
    return capas


def datos_bucle(host, frames, url_elegida=None):
    """Lo que el navegador necesita para dibujar y animar el radar.

    «elegida» es la ruta del fotograma de la hora del mapa; vacía si no hay radar.
    «frames», los que se animan: las 2 h que terminan en esa hora. «reciente» indica que
    llegan hasta la última imagen; así es también si la hora elegida no tiene radar.
    """
    validos = [
        {"time": int(f["time"]), "path": f["path"]}
        for f in frames
        if isinstance(f, dict) and f.get("time") is not None and f.get("path")
    ]
    validos.sort(key=lambda f: f["time"])
    host = host or ""
    elegida = (url_elegida or "").removeprefix(host).rstrip("/")
    ultima = validos[-1]["time"] if validos else 0
    fin = next((f["time"] for f in validos if f["path"].rstrip("/") == elegida), ultima)
    # El último paso del mapa puede ir algo por detrás de la última imagen.
    reciente = ultima - fin < 30 * 60
    if reciente:
        fin = ultima
    return {
        "host": host,
        "frames": [f for f in validos if fin - SEGUNDOS_BUCLE <= f["time"] <= fin],
        "elegida": elegida,
        "reciente": reciente,
    }


def tramos_radar(frames):
    """Ratos con imágenes de radar, [[desde, hasta], …]; si falta alguna, queda el hueco."""
    tramos = []
    for hora in sorted(f["time"] for f in frames):
        if tramos and hora - tramos[-1][1] <= SEGUNDOS_ENTRE_IMAGENES:
            tramos[-1][1] = hora
        else:
            tramos.append([hora, hora])
    return tramos


def texto_tramos_radar(tramos):
    """Horas con radar, para la ayuda de la barra inferior."""
    if not tramos:
        return "Radar: sin datos"
    desde, hasta = (datetime.fromtimestamp(t, timezone.utc) for t in (tramos[0][0], tramos[-1][1]))
    dia = "" if desde.date() == hasta.date() else "%d/%m "
    texto = f"Radar (azul): {desde.strftime(dia + '%H:%M')}–{hasta.strftime(dia + '%H:%M')} UTC"
    return texto + (", con huecos" if len(tramos) > 1 else "")


def localizar_frame_radar(tiempo, host_radar, frames_radar):
    """Devuelve (url del fotograma más próximo a la hora o None, mensaje de estado)."""
    url_radar = None
    mensaje_estado_radar = ""
    try:
        if not host_radar or not frames_radar:
            raise ValueError("RainViewer no ha devuelto fotogramas disponibles.")
        ahora_utc = datetime.now(timezone.utc)
        seleccionado_utc = tiempo
        if seleccionado_utc.tzinfo is None:
            seleccionado_utc = seleccionado_utc.replace(tzinfo=timezone.utc)
        else:
            seleccionado_utc = seleccionado_utc.astimezone(timezone.utc)

        antiguedad_seleccion = (ahora_utc - seleccionado_utc).total_seconds()
        # El eje redondea a 30 min: el último dato (p. ej. METAR de las 14:50)
        # puede caer hasta 15 min en el futuro y sigue teniendo radar.
        if antiguedad_seleccion >= -15 * 60:
            referencia_radar = min(seleccionado_utc, ahora_utc).timestamp()
            frame_mas_cercano = min(
                frames_radar,
                key=lambda frame: abs(
                    int(frame["time"]) - referencia_radar
                ),
            )
            diferencia_frame = abs(int(frame_mas_cercano["time"]) - referencia_radar)
            if diferencia_frame <= 16 * 60:
                ruta_frame = frame_mas_cercano["path"].rstrip("/")
                url_radar = f"{host_radar}{ruta_frame}"
                mensaje_estado_radar = (
                    datetime.fromtimestamp(
                        int(frame_mas_cercano["time"]), timezone.utc
                    ).strftime("%H:%M UTC")
                    + " · RainViewer"
                )
            else:
                mensaje_estado_radar = "Sin radar a esta hora"
        else:
            mensaje_estado_radar = "Sin radar a esta hora"
    except Exception:
        mensaje_estado_radar = "Radar no disponible"
    return url_radar, mensaje_estado_radar
