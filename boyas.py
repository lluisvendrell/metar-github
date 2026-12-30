"""Boyas y oleaje: lectura de lo guardado por boyas_descarga.py y capas del mapa.

Cada boya lleva el dibujo de su grado de la escala Douglas, según la altura significativa de las
olas que midió. Las que no miden olas llevan una boya. Los partes son de cada hora en punto: el
paso de las 16:30 enseña los de las 16:00. La que no tiene parte de esa hora no sale.
"""

import json
import logging
import math
import os
import sqlite3
import threading
import time
from contextlib import closing
from functools import lru_cache

import pandas as pd
import pydeck as pdk
import streamlit as st

from .aligerado import zoom_visible
from .avisos import publicar, tarjeta
from .boyas_descarga import CAMPOS, CON_PUERTOS_DEL_ESTADO, PUERTOS_DEL_ESTADO, descargar, es_boya
from .cache import obtener_icon_data_cacheado
from .fondo import LETRA
from .rutas import leer_web, ruta_base_metar


registro = logging.getLogger("visor_metar")

NOMBRE_HILO = "boyas"
SEGUNDOS_ENTRE_DESCARGAS = 600
SEGUNDOS_REINTENTO = 180
SEGUNDOS_LLEGANDO = 75 * 60  # los partes tardan hasta algo más de una hora

# (altura mínima en metros, nombre y texto de la leyenda, dibujo de icon_svg_fixed, color en la tarjeta)
GRADOS = (
    (4, "Muy gruesa o más", "4 m o más", "mar_4.svg", (145, 165, 255)),
    (2.5, "Gruesa", "2,5–4 m", "mar_3.svg", (125, 185, 245)),
    (0.5, "Marejada o fuerte marejada", "0,5–2,5 m", "mar_2.svg", (140, 215, 246)),
    (0, "Calma o marejadilla", "Menos de 0,5 m", "mar_1.svg", (190, 240, 245)),
)
# La tarjeta da el nombre exacto de la escala Douglas.
DOUGLAS = ((6, "Arbolada o más"), (4, "Muy gruesa"), (2.5, "Gruesa"), (1.25, "Fuerte marejada"), (0.5, "Marejada"),
           (0.1, "Marejadilla"), (0, "Calma o rizada"))
SIN_OLAS = ("Sin dato de olas", "boya.svg", (203, 213, 225))

PIXELES_HUECO = 20  # como el de los símbolos de mapa.py
PIXELES_HUECO_ALTURA = 40
ZOOM_ALTURA = 5  # la altura en metros sale al acercar el mapa hasta aquí
ZOOM_FIN = 99
KM_SITIO = 12
FUENTE = "NOAA / National Weather Service · " + "Puertos del Estado · " * CON_PUERTOS_DEL_ESTADO + "Ogimet"
RUMBOS = "N NNE NE ENE E ESE SE SSE S SSO SO OSO O ONO NO NNO".split()
FLECHAS = "↓↙←↖↑↗→↘"  # hacia donde va el viento que viene del N, NE, E…


# --- Descarga --------------------------------------------------------------------------------

def ruta_base_boyas():
    return os.path.join(os.path.dirname(os.path.abspath(ruta_base_metar())), "boyas.sqlite3")


def _repetir_descarga(ruta):
    while True:
        try:
            descargar(ruta)
            time.sleep(SEGUNDOS_ENTRE_DESCARGAS)
        except Exception as error:  # el hilo debe seguir vivo pase lo que pase
            registro.warning("No se pudieron descargar las boyas: %s", error)
            time.sleep(SEGUNDOS_REINTENTO)


def mantener_boyas():
    """Descarga los partes cada 10 minutos, una sola vez para todas las visitas."""
    if os.environ.get("METAR_SIN_BOYAS") or any(h.name == NOMBRE_HILO for h in threading.enumerate()):
        return
    threading.Thread(target=_repetir_descarga, args=(ruta_base_boyas(),), name=NOMBRE_HILO, daemon=True).start()


# --- Lectura ---------------------------------------------------------------------------------

def _abrir():
    return closing(sqlite3.connect(f"file:{ruta_base_boyas()}?mode=ro", uri=True, timeout=10))


def leer_partes(hora):
    """Un parte por boya, de esa hora (±30 min): con olas si lo hay, y el más cercano a la hora."""
    with _abrir() as con:
        filas = con.execute(
            f"SELECT boya, hora, lat, lon, {', '.join(CAMPOS)} FROM partes WHERE hora >= ? AND hora < ?"
            " ORDER BY ola IS NULL, ABS(hora - ?)", (hora - 1800, hora + 1800, hora)).fetchall()
    partes = {}
    for fila in filas:
        if es_boya(fila[0]):
            partes.setdefault(fila[0], dict(zip(("boya", "hora", "lat", "lon", *CAMPOS), fila)))
    return list(partes.values())


# --- Dibujo ----------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def cargar_sitios():
    """{boya: (lat, lon, nombre)} del Aviation Weather Center. Muchos partes redondean a 11 km."""
    return json.loads(leer_web("boyas_sitios.json"))


@lru_cache(maxsize=1)
def cargar_costa():
    """{boya: (lat, lon, [(zoom, lat, lon)…])}: dónde dibujarla desde cada zoom para no pisar tierra."""
    return json.loads(leer_web("boyas_costa.json"))


def tramos(boya, lat, lon):
    """[(desde qué zoom, hasta cuál, lat, lon)]. Solo cambia de sitio el dibujo, no el dato."""
    costa = cargar_costa().get(boya)
    if not costa or _km(lat, lon, costa[0], costa[1]) > KM_SITIO:
        return [(-1, ZOOM_FIN, lat, lon)]
    pasos = costa[2]
    fines = [p[0] - 0.001 for p in pasos[1:]] + [ZOOM_FIN]
    return [(-1 if i == 0 else z, fin, la, lo) for i, ((z, la, lo), fin) in enumerate(zip(pasos, fines))]


def _km(lat, lon, lat2, lon2):
    return 111 * math.hypot(lat - lat2, (lon - lon2) * math.cos(math.radians(lat)))


def situar(parte):
    """(lat, lon, nombre). La posición exacta solo vale si la boya sigue donde dice el parte."""
    lat, lon, nombre = parte["lat"], parte["lon"], PUERTOS_DEL_ESTADO.get(parte["boya"], "")
    sitio = cargar_sitios().get(parte["boya"])
    if sitio:
        if _km(lat, lon, sitio[0], sitio[1]) <= KM_SITIO:
            return sitio
    return lat, lon, nombre


def grado(ola):
    """(nombre, dibujo, color) de esa altura de ola."""
    if ola is None:
        return SIN_OLAS
    dibujo, color = next((d, c) for minimo, _, _, d, c in GRADOS if ola >= minimo)
    return next(nombre for minimo, nombre in DOUGLAS if ola >= minimo), dibujo, color


def _decimal(valor):
    return f"{valor:.1f}".replace(".", ",").replace("-0,0", "0,0")


def posicion(lat, lon):
    """Último renglón de la tarjeta: el sitio real, porque el dibujo puede estar apartado de la costa."""
    grados = [f"{abs(x):.2f}°".replace(".", ",") for x in (lat, lon)]
    return f"{grados[0]} {'N' if lat >= 0 else 'S'}, {grados[1]} {'E' if lon >= 0 else 'O'}"


def ficha(parte, nombre):
    """Campos de la tarjeta. Lo que la boya no mide no sale."""
    ola, titulo = parte["ola"], grado(parte["ola"])[0]
    mar, resto = [], []
    if parte["periodo"]:
        mar.append(f"Periodo {parte['periodo']:.0f} s")
    if parte["mar_fondo"]:
        mar.append(f"Mar de fondo del {RUMBOS[round(parte['mar_fondo'] / 22.5) % 16]}")
    if parte["agua"] is not None:
        resto.append(f"Agua {_decimal(parte['agua'])}°")
    if parte["aire"] is not None:
        resto.append(f"Aire {_decimal(parte['aire'])}°")
    tiempo = []
    if parte["viento"] is not None:
        flecha = FLECHAS[round(parte["viento_dir"] / 45) % 8] + " " if parte["viento_dir"] and parte["viento"] else ""
        tiempo.append(f"Viento {flecha}{parte['viento']:.0f} kt")
    if parte["presion"] is not None:
        tiempo.append(f"{parte['presion']:.0f} hPa")
    pie = f"{pd.Timestamp(parte['hora'], unit='s'):%d/%m %H:%M} UTC"
    if parte["boya"] in PUERTOS_DEL_ESTADO:
        pie += " · Puertos del Estado"
    lineas = [" · ".join(x) for x in (mar, resto + tiempo) if x]
    lineas = [*lineas, pie, "", ""][:3]  # sin huecos entre renglones
    return tarjeta(f"Boya {parte['boya']}" + (f" · {nombre}" if nombre else ""), [(
        f"Olas de {_decimal(ola)} m · {titulo}" if ola is not None else titulo,
        "rgb({},{},{})".format(*grado(ola)[2]), *lineas)])


def crear_dibujo(partes):
    """Una fila por boya para el navegador, con el zoom desde el que se ve y desde el que lleva su altura."""
    if not partes:
        return []
    sitios = [situar(p) for p in partes]
    lat, lon = [s[0] for s in sitios], [s[1] for s in sitios]
    # Al alejar quedan las olas más altas.
    orden = [-1 if p["ola"] is None else p["ola"] for p in partes]
    codigos = [p["boya"] for p in partes]
    desde, altura = (zoom_visible(lon, lat, orden, codigos, pixeles=pixeles, zoom_minimo=2, zoom_maximo=20)
                     for pixeles in (PIXELES_HUECO, PIXELES_HUECO_ALTURA))
    return [{
        "p": [round(lon_dibujo, 4), round(lat_dibujo, 4)], "i": obtener_icon_data_cacheado(grado(p["ola"])[1]),
        "b": inicio, "f": fin,
        "d": round(max(float(d), inicio), 2), "a": round(max(float(a), ZOOM_ALTURA, inicio), 2),
        "w": "" if p["ola"] is None else f"{_decimal(p['ola'])} m", "m": posicion(la, lo),
        **{k: v for k, v in ficha(p, s[2]).items() if v != ""},
    } for p, s, la, lo, d, a in zip(partes, sitios, lat, lon, desde, altura)
        for inicio, fin, lat_dibujo, lon_dibujo in tramos(p["boya"], la, lo) if fin > min(d, 20)]


@st.cache_data(max_entries=80, show_spinner=False)
def preparar_dibujo(hora, descarga):
    """(dirección del archivo que pide el navegador o None, boyas, con olas). descarga: cambia con cada una."""
    partes = leer_partes(hora)
    con_olas = sum(p["ola"] is not None for p in partes)
    return (publicar(crear_dibujo(partes)) if partes else None), len(partes), con_olas


def obtener_boyas(tiempo):
    """(dirección o None, mensaje). Un fallo no afecta al resto del visor."""
    if not st.session_state.get("mostrar_boyas_mapa"):
        return None, ""
    esperar = "Descargando las boyas. Vuelve a encender la capa en un minuto."
    if not os.path.isfile(ruta_base_boyas()):
        return None, esperar
    hora = int(pd.Timestamp(tiempo, tz="UTC").timestamp()) // 3600 * 3600
    try:
        with _abrir() as con:
            hay, descarga = con.execute(
                "SELECT EXISTS (SELECT 1 FROM partes), (SELECT MAX(valor) FROM estado WHERE clave='descarga')").fetchone()
        if not hay:
            return None, esperar
        # Mientras dura la primera descarga no hay marca: se mira de nuevo cada minuto.
        direccion, total, con_olas = preparar_dibujo(hora, descarga or int(time.time()) // 60)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        registro.warning("No se pudieron leer las boyas", exc_info=True)
        return None, "Error al leer las boyas"
    texto = f"{pd.Timestamp(hora, unit='s'):%H:%M} UTC"
    llegando = time.time() - hora < SEGUNDOS_LLEGANDO
    if not total:
        return None, f"{texto} · " + (f"aún no han llegado; retrocede a las {pd.Timestamp(hora - 3600, unit='s'):%H:%M}" if llegando else "sin datos de boyas")
    return direccion, f"{texto} · {con_olas} de {total} {'boya' if total == 1 else 'boyas'} con olas" + (" · siguen llegando" if llegando else "")


def crear_capas_boyas(direccion, zoom, aligerar, pixeles_lejos, pixeles_cerca, zoom_cerca):
    """Dibujo de cada boya y, al acercar, su altura de ola. Los tamaños son los de los símbolos."""
    # web/aligerado.js pone en filter_range el zoom que se está viendo: cada dibujo sale desde un
    # zoom y hasta otro, porque cerca de la costa se aparta más cuanto más lejos está el mapa.
    filtro = {"extensions": [{"@@type": "DataFilterExtension", "filterSize": 2}],
              "filter_range": [[-1, zoom], [zoom, ZOOM_FIN]], "filter_enabled": True}
    return [
        pdk.Layer(
            "IconLayer", id="capa-boyas-simbolos", data=direccion, get_position="p", get_icon="i",
            get_size=pixeles_cerca / 2 ** zoom_cerca, size_units=pdk.types.String("common"),
            size_min_pixels=pixeles_lejos, size_max_pixels=pixeles_cerca, pickable=True,
            get_filter_value="[d, f]" if aligerar else "[b, f]", **filtro,
        ),
        pdk.Layer(
            "TextLayer", id="capa-boyas-alturas", data=direccion, get_position="p", get_text="w",
            get_size=12, get_color=[255, 255, 255, 255], get_pixel_offset=[0, 27],
            font_family=pdk.types.String(LETRA), font_weight=700, character_set=pdk.types.String("auto"),
            font_settings={"sdf": True}, outline_width=4, outline_color=[13, 17, 23, 255],
            get_filter_value="[a, f]", pickable=False, **filtro,
        ),
    ]
