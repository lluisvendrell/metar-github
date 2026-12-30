"""Ciclones tropicales: lectura de lo guardado por ciclones_descarga.py y capas del mapa.

Cada ciclón lleva su símbolo en la última posición publicada a la hora del mapa, el recorrido en
línea continua y la previsión oficial en discontinua. El color es el viento máximo que da el
centro que lo vigila; si no lo da, gris. Las horas y categorías son las del centro.
"""

import json
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import pandas as pd
import pydeck as pdk
import streamlit as st

from .avisos import publicar, tarjeta
from .ciclones_descarga import descargar
from .fondo import LETRA
from .rutas import ruta_base_metar


registro = logging.getLogger("visor_metar")

NOMBRE_HILO = "ciclones-tropicales"
SEGUNDOS_ENTRE_DESCARGAS = 600
SEGUNDOS_REINTENTO = 180
SEGUNDOS_VALIDEZ = 2 * 3600  # sin consultas durante este tiempo, no se sabe qué hay
PIXELES_ICONO = 46

# (viento mínimo en nudos, texto en km/h, color)
VIENTOS = (
    (96, "178 o más", (217, 70, 239)),
    (64, "119–177", (249, 80, 60)),
    (34, "63–118", (250, 204, 21)),
    (0, "Menos de 63", (96, 165, 250)),
)
COLOR_SIN_VIENTO = (170, 180, 195)
OSCURO = (13, 17, 23)
FUENTE = "Centros regionales de ciclones · OMM (severeweather.wmo.int)"

CENTROS = {
    1: "Hong Kong", 2: "CMA Pekín", 3: "CPHC Honolulu", 4: "NHC Miami", 5: "JMA Tokio", 6: "IMD Nueva Delhi",
    7: "Météo-France La Reunión", 8: "BoM Australia", 9: "BoM Australia", 10: "BoM Australia", 11: "FMS Fiyi",
    12: "MetService Nueva Zelanda", 13: "JTWC", 14: "PAGASA Filipinas", 15: "Macao",
}
# Lo que no esté aquí sale como lo escribe el centro.
CATEGORIAS = {
    "hurricane": "Huracán", "typhoon": "Tifón", "ty": "Tifón",
    "td": "Depresión tropical", "tropical depression": "Depresión tropical", "depression": "Depresión",
    "deep depression": "Depresión profunda", "ts": "Tormenta tropical", "tropical storm": "Tormenta tropical",
    "moderate tropical storm": "Tormenta tropical moderada", "sts": "Tormenta tropical severa",
    "severe tropical storm": "Tormenta tropical severa", "tropical cyclone": "Ciclón tropical",
    "severe tropical cyclone": "Ciclón tropical severo", "intense tropical cyclone": "Ciclón tropical intenso",
    "very intense tropical cyclone": "Ciclón tropical muy intenso", "cyclonic storm": "Tormenta ciclónica",
    "severe cyclonic storm": "Tormenta ciclónica severa",
    "very severe cyclonic storm": "Tormenta ciclónica muy severa",
    "extremely severe cyclonic storm": "Tormenta ciclónica extremadamente severa",
    "super cyclonic storm": "Supertormenta ciclónica", "post-tropical cyclone": "Ciclón postropical",
    "post-tropical depression": "Depresión postropical", "subtropical storm": "Tormenta subtropical",
    "subtropical depression": "Depresión subtropical", "tropical low": "Baja tropical",
    "tropical disturbance": "Perturbación tropical", "zone of disturbed weather": "Zona de tiempo perturbado",
    "developing low": "Baja en desarrollo", "potential tropical cyclone": "Posible ciclón tropical",
    "remnants": "Restos", "remnant low": "Baja remanente",
}
SIN_NOMBRE = {"", "noname", "unnamed", "nameless"}


# --- Descarga --------------------------------------------------------------------------------

def ruta_base_ciclones():
    return os.path.join(os.path.dirname(os.path.abspath(ruta_base_metar())), "ciclones.sqlite3")


def _repetir_descarga(ruta):
    while True:
        try:
            descargar(ruta)
            time.sleep(SEGUNDOS_ENTRE_DESCARGAS)
        except Exception as error:  # el hilo debe seguir vivo pase lo que pase
            registro.warning("No se pudieron descargar los ciclones: %s", error)
            time.sleep(SEGUNDOS_REINTENTO)


def mantener_ciclones():
    """Consulta los ciclones cada 10 minutos, una sola vez para todas las visitas."""
    if os.environ.get("METAR_SIN_CICLONES") or any(h.name == NOMBRE_HILO for h in threading.enumerate()):
        return
    threading.Thread(target=_repetir_descarga, args=(ruta_base_ciclones(),), name=NOMBRE_HILO, daemon=True).start()


# --- Lectura ---------------------------------------------------------------------------------

def leer_ciclones(momento, ahora):
    """(consultado, [ciclones], cuántos faltan) de esa hora del mapa; None si no se sabe qué había.

    La última hora del mapa usa la consulta más reciente. Error de SQLite si no hay base.
    """
    hasta = ahora if ahora - momento < 3600 else momento
    with closing(sqlite3.connect(f"file:{ruta_base_ciclones()}?mode=ro", uri=True, timeout=10)) as con:
        fila = con.execute(
            "SELECT consultado, claves, faltan FROM horas WHERE hora<=? ORDER BY hora DESC LIMIT 1", (hasta,)
        ).fetchone()
        if not fila or hasta - fila[0] > SEGUNDOS_VALIDEZ:
            return None
        claves = json.loads(fila[1])
        datos = dict(con.execute(
            f"SELECT clave, datos FROM ciclones WHERE clave IN ({','.join('?' * len(claves))})", claves))
    return fila[0], [json.loads(datos[c]) for c in claves if c in datos], fila[2]


# --- Dibujo ----------------------------------------------------------------------------------

def numero(valor):
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def color_viento(nudos):
    if nudos is None:
        return COLOR_SIN_VIENTO
    return next(color for minimo, _, color in VIENTOS if nudos >= minimo)


def _svg_ciclon(color, sur):
    """Disco con dos brazos; en el hemisferio sur, al revés, como gira de verdad."""
    brazo = '<path d="M14 33C12 16 27 5 51 4C43 9 39 14 38 21L33 33Z"/>'
    cuerpo = f'{brazo}<g transform="rotate(180 32 32)">{brazo}</g><circle cx="32" cy="32" r="17"/>'
    relleno, borde = "rgb({},{},{})".format(*color), "rgb({},{},{})".format(*OSCURO)
    espejo = ' transform="matrix(-1 0 0 1 64 0)"' if sur else ""
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 64 64"><g{espejo}>'
        f'<g fill="{borde}" stroke="{borde}" stroke-width="5" stroke-linejoin="round">{cuerpo}</g>'
        f'<g fill="{relleno}">{cuerpo}</g><circle cx="32" cy="32" r="7.5" fill="{borde}"/></g></svg>'
    )
    return {"url": "data:image/svg+xml;charset=utf-8," + quote(svg), "width": 128, "height": 128, "anchorY": 64}


def _rumbo(texto):
    return str(texto).replace("W", "O")  # NW -> NO; el resto de letras coincide en español


def ficha(punto, hora, nombre, centro, previsto=False):
    """Campos de la tarjeta de un punto. Lo que el centro no da, no sale."""
    nudos, presion = numero(punto.get("max_wind_speed")), numero(punto.get("pressure"))
    velocidad, rumbo = numero(punto.get("speed_of_movement")), punto.get("movement_direction")
    datos = [f"Viento {nudos:.0f} kt ({nudos * 1.852:.0f} km/h)" if nudos is not None else "Viento: sin dato"]
    if presion:
        datos.append(f"{presion:.0f} hPa")
    categoria = str(punto.get("intensity") or "").strip()
    titulo = CATEGORIAS.get(categoria.lower(), categoria)
    if previsto:
        titulo = f"Previsión · {titulo}" if titulo else "Previsión"
    pie = f"{centro} · {hora:%d/%m %H:%M} UTC"
    movimiento = f"Se mueve al {_rumbo(rumbo)} a {velocidad * 1.852:.0f} km/h" if velocidad and rumbo else None
    color = "rgb({},{},{})".format(*color_viento(nudos))
    # Sin movimiento, el pie sube a su línea: no queda un renglón vacío.
    return tarjeta(nombre, [(titulo or "Sin categoría", color, " · ".join(datos), movimiento or pie,
                             pie if movimiento else "")])


def crear_dibujo(ciclones):
    """(tramos, puntos, símbolos) para el mapa."""
    tramos, puntos, simbolos = [], [], []
    for ciclon in ciclones:
        con_sitio = lambda p: numero(p.get("lat")) is not None and numero(p.get("lng")) is not None  # noqa: E731
        recorrido = [p for p in ciclon["track"] if con_sitio(p)]
        if not recorrido:
            continue
        actual = recorrido[-1]
        este = (numero(actual["lng"]) + 180) % 360 - 180
        emitido = datetime.fromisoformat(actual["analysis_time"])
        centro = CENTROS.get(int(numero(actual.get("center_id")) or 0), "OMM")
        nombre = str(actual.get("tc_name") or "").strip()
        nombre = "Sin nombre" if nombre.lower() in SIN_NOMBRE else nombre.title()

        def sitio(p):
            # Seguido al cruzar el antimeridiano: todo cerca de la posición actual.
            return [round(este + (numero(p["lng"]) - este + 180) % 360 - 180, 2), round(numero(p["lat"]), 2)]

        prevision = []
        for p in ciclon.get("forecast") or []:
            plazo = str(p.get("time_interval") or "")  # HHMM: «0900», «11700»
            if con_sitio(p) and plazo.isdigit():
                prevision.append((p, emitido + timedelta(hours=int(plazo[:-2] or 0), minutes=int(plazo[-2:]))))
        for camino, trazo in ((recorrido, [0, 0]), ([actual, *(p for p, _ in prevision)], [3, 2.5])):
            for a, b in zip(camino, camino[1:]):
                tramos.append({"p": [sitio(a), sitio(b)], "d": trazo,
                               "c": [*color_viento(numero(b.get("max_wind_speed"))), 235]})
        for p in recorrido[:-1]:
            hora = datetime.fromisoformat(p["analysis_time"])
            puntos.append({"p": sitio(p), "f": [*color_viento(numero(p.get("max_wind_speed"))), 255],
                           "l": [*OSCURO, 255], **ficha(p, hora, nombre, centro)})
        for p, hora in prevision:
            puntos.append({"p": sitio(p), "f": [*OSCURO, 255], **ficha(p, hora, nombre, centro, previsto=True),
                           "l": [*color_viento(numero(p.get("max_wind_speed"))), 255]})
        simbolos.append({
            "p": sitio(actual), "nombre": nombre, **ficha(actual, emitido, nombre, centro),
            "i": _svg_ciclon(color_viento(numero(actual.get("max_wind_speed"))), numero(actual["lat"]) < 0),
        })
    return tuple(con_copias(lista) for lista in (tramos, puntos, simbolos))


def con_copias(lista):
    """Lo mismo en las vueltas vecinas del mundo, para que no se corte al mirar el Pacífico."""
    def mover(p, grados):
        return [mover(q, grados) for q in p] if isinstance(p[0], list) else [round(p[0] + grados, 2), p[1]]
    return [{**dato, "p": mover(dato["p"], grados)} for grados in (0, -360, 360) for dato in lista]


@st.cache_data(max_entries=80, show_spinner=False)
def preparar_dibujo(_ciclones, consultado, faltan):
    """Direcciones de los tres archivos que pide el navegador. Cambian solo si cambia el contenido."""
    return tuple(publicar(lista) for lista in crear_dibujo(_ciclones))


def _hora(segundos):
    return f"{datetime.fromtimestamp(segundos, timezone.utc):%d/%m %H:%M} UTC"


def obtener_ciclones(tiempo):
    """(direcciones o None, mensaje). Un fallo no afecta al resto del visor."""
    if not st.session_state.get("mostrar_ciclones_mapa"):
        return None, ""
    if not os.path.isfile(ruta_base_ciclones()):
        return None, "Consultando los ciclones. Vuelve a encender la capa en un minuto."
    momento, ahora = int(pd.Timestamp(tiempo, tz="UTC").timestamp()), int(time.time())
    try:
        leido = leer_ciclones(momento, ahora)
        if leido is None:
            return None, "Sin datos de ciclones a esta hora"
        consultado, ciclones, faltan = leido
        if not ciclones:
            texto = "Sin datos de ciclones: hay activos, pero no se han podido leer" if faltan else (
                f"Sin ciclones activos en el mundo · {_hora(consultado)}")
            return None, texto
        direcciones = preparar_dibujo(ciclones, consultado, faltan)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        registro.warning("No se pudieron leer los ciclones", exc_info=True)
        return None, "Sin datos de ciclones: error al leerlos"
    partes = [f"{len(ciclones)} {'activo' if len(ciclones) == 1 else 'activos'} en el mundo"]
    if faltan:
        partes.append(f"{'falta' if faltan == 1 else 'faltan'} {faltan} por leer")
    return direcciones, " · ".join([*partes, _hora(consultado)])


def crear_capas_ciclones(direcciones):
    """Recorrido y previsión, puntos, símbolo y nombre."""
    tramos, puntos, simbolos = direcciones
    pixeles = pdk.types.String("pixels")
    return [
        pdk.Layer(
            "PathLayer", id="capa-ciclones-lineas", data=tramos, get_path="p", get_color="c",
            get_width=2.5, width_units=pixeles, cap_rounded=True, get_dash_array="d",
            extensions=[{"@@type": "PathStyleExtension", "dash": True}], pickable=False,
        ),
        pdk.Layer(
            "ScatterplotLayer", id="capa-ciclones-puntos", data=puntos, get_position="p",
            get_fill_color="f", get_line_color="l", stroked=True, get_line_width=1.8, line_width_units=pixeles,
            get_radius=4, radius_units=pixeles, pickable=True,
        ),
        pdk.Layer(
            "IconLayer", id="capa-ciclones-simbolos", data=simbolos, get_position="p", get_icon="i",
            get_size=PIXELES_ICONO, size_units=pixeles, pickable=True,
        ),
        pdk.Layer(
            "TextLayer", id="capa-ciclones-nombres", data=simbolos, get_position="p", get_text="nombre",
            get_size=14, get_color=[255, 255, 255, 255], get_pixel_offset=[0, 33],
            font_family=pdk.types.String(LETRA), font_weight=700, character_set=pdk.types.String("auto"),
            font_settings={"sdf": True}, outline_width=4, outline_color=[*OSCURO, 255], pickable=False,
        ),
    ]
