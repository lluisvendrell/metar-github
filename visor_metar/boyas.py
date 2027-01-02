"""Boyas y oleaje: lectura de lo guardado por boyas_descarga.py y capas del mapa.

Cada boya lleva el dibujo de su grado de la escala Douglas, según la altura significativa de las
olas que midió. Las que no miden olas llevan una boya. Los partes son de cada hora en punto: el
paso de las 16:30 enseña los de las 16:00. La que no tiene parte de esa hora no sale.
"""

import json
import logging
import math
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from functools import lru_cache
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

from .aligerado import zoom_visible
from .avisos import publicar
from .boyas_descarga import CAMPOS, CON_PUERTOS_DEL_ESTADO, PUERTOS_DEL_ESTADO, descargar, es_boya
from .cache import obtener_icon_data_cacheado
from .colores import obtener_color_presion, obtener_color_temperatura, obtener_color_viento
from .estado import nombre_variable
from .fondo import LETRA
from .rutas import RAIZ, leer_web, ruta_base_metar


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

PIXELES_HUECO = 20  # como el de los símbolos de mapa.py
PIXELES_HUECO_ALTURA = 40
# Variable del mapa -> (dato de la boya, cómo se nombra). Con Símbolos se ven las olas.
VALORES = {"Temperatura": ("aire", "temperatura"), "Presión": ("presion", "presión"), "Viento": ("viento", "viento")}
BORDE_PUNTO = [13, 17, 23, 230]  # como el de las estaciones
PARTES_AVERIA = 12  # con menos partes no se puede dar por averiado un sensor
ZOOM_FIN = 99
KM_SITIO = 12
FUENTE = "NOAA / National Weather Service · " + "Puertos del Estado · " * CON_PUERTOS_DEL_ESTADO + "Ogimet"
RUMBOS = "N NNE NE ENE E ESE SE SSE S SSO SO OSO O ONO NO NNO".split()
FLECHAS = "↓↙←↖↑↗→↘"  # hacia donde va el viento que viene del N, NE, E…

# --- Tarjeta: el estilo de web/tarjeta.html ----------------------------------------------------

HORAS_EVOLUCION = 36
CON_DIBUJOS = False  # True: una fila de símbolos de olas encima de la curva
HORAS_POR_DIBUJO = 4
DIBUJOS_EVOLUCION = HORAS_EVOLUCION // HORAS_POR_DIBUJO + 1 if CON_DIBUJOS else 0
NUMERO_DIBUJO = {d: n for n, (*_, d, _) in enumerate(reversed(GRADOS), 1)}
X0, PASO = 36, 6.45  # dónde empieza la gráfica y cuánto ocupa una hora


def _dibujos():
    """Los mismos SVG del mapa como símbolos reutilizables: #ola1 a #ola4."""
    simbolos = []
    for dibujo, n in NUMERO_DIBUJO.items():
        svg = (Path(RAIZ) / "icon_svg_fixed" / dibujo).read_text(encoding="utf-8")
        vista, dentro = re.search(r'viewBox="([^"]+)"[^>]*>(.*)</svg>', svg, re.S).groups()
        simbolos.append(f'<symbol id="ola{n}" viewBox="{vista}">{dentro}</symbol>')
    return "".join(simbolos)


def _celda(titulo, campo, ver="block"):
    return f'<div style="display:none;display:{ver};"><div style="font-size:9px;font-weight:400;color:#94A3B8;">{titulo}</div>{{{campo}}}</div>'


def _lineas():
    fijas = "".join(
        f'<line x1="{X0}" y1="{y}" x2="{X0 + PASO * HORAS_EVOLUCION}" y2="{y}" stroke="#64748B" stroke-width=".8" opacity=".6" stroke-dasharray="3 3"/>'
        f'<text x="{X0 - 4}" y="{y + 3}" fill="#CBD5E1" font-size="8.5" text-anchor="end">{{y{n}}}</text>'
        for n, y in enumerate((26, 42, 58)))
    horas = "".join(
        f'<text x="{X0 + PASO * h}" y="70" fill="#94A3B8" font-size="8.5" text-anchor="{ancla}">{texto}</text>'
        for h, texto, ancla in ((0, "−36 h", "start"), (9, "−27 h", "middle"), (18, "−18 h", "middle"),
                                (27, "−9 h", "middle"), (36, "Ahora", "end")))
    return fijas + horas


HTML_TARJETA_BOYA = f"""<div style="display:none;display:{{tb}};width:272px;font-family:var(--metar-letra);overflow:hidden;border-radius:9px;">
<div style="background:rgba(23,28,36,0.94);border-bottom:1px solid #2B3442;padding:5px 8px;">
  <div style="display:flex;justify-content:space-between;gap:8px;font-size:10px;line-height:1.2;white-space:nowrap;">
    <span style="color:#7DD3FC;font-weight:700;">● {{ti}}</span><span style="color:#94A3B8;">{{th}}</span>
  </div>
  <div style="font-size:12px;font-weight:700;color:#F8FAFC;line-height:1.2;margin-top:1px;">{{tn}}</div>
</div>
<div style="padding:5px 8px 6px;background:rgba(30,36,46,0.94);">
  <svg width="0" height="0" style="position:absolute;">{_dibujos()}</svg>
  <div style="display:none;display:{{to}};align-items:center;gap:7px;border-bottom:1px solid #2B3442;margin-bottom:4px;padding-bottom:5px;">
    <svg width="34" height="34" style="flex:none;"><use href="#ola{{tl}}" width="34" height="34"/></svg>
    <div style="flex:1;min-width:0;">
      <div style="font-size:13px;font-weight:700;line-height:1.15;color:#F8FAFC;">{{tg}}</div>
      <div style="font-size:10px;line-height:1.2;color:#AAB6C5;margin-top:1px;">{{td}}</div>
    </div>
    <div style="flex:none;font-size:22px;font-weight:700;line-height:1;color:{{tc}};white-space:nowrap;">{{tm}}</div>
  </div>
  <div style="display:flex;justify-content:space-between;gap:6px;font-size:12px;font-weight:700;line-height:1.25;color:#F1F5F9;white-space:nowrap;">
    {_celda("Viento", "tv")}{_celda("Aire", "ta")}{_celda("Temp. agua", "tw", "{tq}")}{_celda("Presión", "tp")}
  </div>
  <div style="display:none;display:{{ts}};border-top:1px solid #2B3442;margin-top:5px;padding-top:4px;">
    <div style="display:flex;justify-content:space-between;font-size:9px;line-height:1.2;color:#94A3B8;white-space:nowrap;">
      <span style="font-weight:700;color:#CBD5E1;">Oleaje · 36 h</span><span>{{tr}}</span>
    </div>
    <svg viewBox="0 {0 if CON_DIBUJOS else 22} 278 {73 if CON_DIBUJOS else 51}" style="display:block;width:100%;margin-top:5px;overflow:visible;">
      {_lineas()}
      {"".join(f'<use href="#ola{{o{n}}}" x="{X0 + PASO * n * HORAS_POR_DIBUJO - 14:.1f}" y="-3" width="28" height="28"/>' for n in range(DIBUJOS_EVOLUCION))}
      <g transform="translate({X0} 26) scale({PASO} .32)">
        <path d="{{tt}}" fill="none" stroke="#4FBDF4" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>
        <path d="M{{tx}},{-78 if CON_DIBUJOS else -6}V104" stroke="#F43F5E" stroke-width="1.6" opacity=".95" vector-effect="non-scaling-stroke" style="display:none;display:{{tk}};"/>
      </g>
    </svg>
  </div>
  <div style="border-top:1px solid #2B3442;margin-top:4px;padding-top:4px;font-size:10px;line-height:1.25;color:#94A3B8;">{{m}}{{tf}}</div>
</div>
</div>"""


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


def leer_partes(hora, campo="ola"):
    """Un parte por boya, de esa hora (±30 min): con ese dato si lo hay, y el más cercano a la hora."""
    with _abrir() as con:
        filas = con.execute(
            f"SELECT boya, hora, lat, lon, {', '.join(CAMPOS)} FROM partes WHERE hora >= ? AND hora < ?"
            f" ORDER BY {campo} IS NULL, ABS(hora - ?)", (hora - 1800, hora + 1800, hora)).fetchall()
        # Sensores averiados: calma o la misma temperatura en todos sus partes de las últimas 40 h.
        sin_viento = {f[0] for f in con.execute(
            "SELECT boya FROM partes WHERE viento IS NOT NULL GROUP BY boya HAVING MAX(viento) = 0 AND COUNT(*) >= ?",
            (PARTES_AVERIA,))}
        sin_aire = {f[0] for f in con.execute(
            "SELECT boya FROM partes WHERE aire IS NOT NULL GROUP BY boya HAVING MAX(aire) = MIN(aire) AND COUNT(*) >= ?",
            (2 * PARTES_AVERIA,))}
    partes = {}
    for fila in filas:
        if es_boya(fila[0]):
            partes.setdefault(fila[0], dict(zip(("boya", "hora", "lat", "lon", *CAMPOS), fila)))
    for boya in sin_viento & partes.keys():
        partes[boya] |= {"viento": None, "viento_dir": None}
    for boya in sin_aire & partes.keys():
        partes[boya]["aire"] = None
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
    dibujo, color = next((d, c) for minimo, _, _, d, c in GRADOS if ola >= minimo)
    return next(nombre for minimo, nombre in DOUGLAS if ola >= minimo), dibujo, color


def _decimal(valor):
    return f"{valor:.1f}".replace(".", ",").replace("-0,0", "0,0")


def posicion(lat, lon):
    """Último renglón de la tarjeta: el sitio real, porque el dibujo puede estar apartado de la costa."""
    grados = [f"{abs(x):.2f}°".replace(".", ",") for x in (lat, lon)]
    return f"{grados[0]} {'N' if lat >= 0 else 'S'}, {grados[1]} {'E' if lon >= 0 else 'O'}"


def ficha(parte, nombre, evolucion=None):
    """Campos de HTML_TARJETA_BOYA. Lo que la boya no mide lleva una raya; el agua y las olas, sin dato, no salen."""
    campos = {
        "e": "none", "r": "no", "tb": "block",  # solo se ve esta parte de la plantilla (mapa.py)
        "ti": f"Boya {parte['boya']}", "th": f"{pd.Timestamp(parte['hora'], unit='s'):%d/%m · %H:%M} UTC",
        "tn": nombre, "tv": "—", "tp": "—", "ta": "—",
        "tf": " · Puertos del Estado" if parte["boya"] in PUERTOS_DEL_ESTADO else "",
    }
    if parte["ola"] is not None:
        titulo, dibujo, color = grado(parte["ola"])
        detalle = []
        if parte["periodo"]:
            detalle.append(f"Periodo {parte['periodo']:.0f} s")
        if parte["mar_fondo"]:
            detalle.append(f"Mar de fondo del {RUMBOS[round(parte['mar_fondo'] / 22.5) % 16]}")
        campos |= {"to": "flex", "tg": titulo, "td": " · ".join(detalle), "tm": f"{_decimal(parte['ola'])} m",
                   "tc": "rgb({},{},{})".format(*color), "tl": NUMERO_DIBUJO[dibujo]}
    if parte["viento"] is not None:
        flecha = FLECHAS[round(parte["viento_dir"] / 45) % 8] + " " if parte["viento_dir"] and parte["viento"] else ""
        campos["tv"] = f"{flecha}{parte['viento']:.0f} kt"
    if parte["presion"] is not None:
        campos["tp"] = f"{parte['presion']:.0f} hPa"
    if parte["aire"] is not None:
        campos["ta"] = f"{_decimal(parte['aire'])}°"
    if parte["agua"] is not None:
        campos |= {"tw": f"{_decimal(parte['agua'])}°", "tq": "block"}
    return campos | (evolucion or {})


@lru_cache(maxsize=2)  # sirve para todas las horas del mapa y todas las variables
def leer_oleaje(ahora, ruta, descarga):
    """{boya: {horas antes de «ahora»: altura}} de las últimas 36 h. Las horas sin parte faltan.

    ruta y descarga: solo para volver a leerlo cuando cambian.
    """
    fin = ahora // 3600
    with _abrir() as con:
        filas = con.execute(
            "SELECT boya, (hora + 1800) / 3600, ola FROM partes WHERE hora >= ? AND ola IS NOT NULL"
            " ORDER BY ABS(hora - (hora + 1800) / 3600 * 3600) DESC", ((fin - HORAS_EVOLUCION) * 3600 - 1800,)).fetchall()
    series = {}
    for boya, hora, ola in filas:  # si hay varios en la misma hora, queda el más cercano a ella
        if hora <= fin:
            series.setdefault(boya, {})[fin - hora] = ola
    return series


def crear_evolucion(serie, hace):
    """Campos de la gráfica de la tarjeta. hace: horas desde la hora del mapa hasta ahora."""
    if not serie:
        return {}
    minimo, maximo = min(serie.values()), max(serie.values())
    abajo = math.floor(minimo)
    arriba = max(math.ceil(maximo), abajo + 1)
    trazo, anterior = [], None
    for antes in sorted(serie, reverse=True):
        punto = f"{HORAS_EVOLUCION - antes},{round((arriba - serie[antes]) / (arriba - abajo) * 100)}"
        # Sin parte en la hora de antes no se une: la línea se corta. «h0» deja un punto.
        trazo.append(f"L{punto}" if anterior == antes + 1 else f"M{punto}h0")
        anterior = antes
    campos = {"ts": "block", "tr": f"mín {_decimal(minimo)} · máx {_decimal(maximo)} m", "tt": "".join(trazo),
              "y0": f"{_decimal(arriba)} m", "y1": f"{_decimal((arriba + abajo) / 2)} m", "y2": f"{_decimal(abajo)} m"}
    if 0 <= hace <= HORAS_EVOLUCION:
        campos |= {"tx": HORAS_EVOLUCION - hace, "tk": "block"}
    for n in range(DIBUJOS_EVOLUCION):
        centro = HORAS_EVOLUCION - n * HORAS_POR_DIBUJO
        cercana = next((h for h in (centro, centro - 1, centro + 1, centro - 2, centro + 2) if h in serie), None)
        if cercana is not None:
            campos[f"o{n}"] = NUMERO_DIBUJO[grado(serie[cercana])[1]]
    return campos


def _repartir(partes, sitios, desde):
    """(parte, sitio, posición en la lista, desde qué zoom, hasta cuál, lat, lon) de cada dibujo."""
    for n, (parte, sitio) in enumerate(zip(partes, sitios)):
        for inicio, fin, lat, lon in tramos(parte["boya"], sitio[0], sitio[1]):
            if fin > min(desde[n], 20):
                yield parte, sitio, n, inicio, fin, lat, lon


def crear_dibujo(partes, evolucion=None):
    """Una fila por boya con dato de olas, con el zoom desde el que se ve y desde el que cabe su altura."""
    evolucion = evolucion or {}
    partes = [p for p in partes if p["ola"] is not None]
    if not partes:
        return []
    sitios = [situar(p) for p in partes]
    lat, lon = [s[0] for s in sitios], [s[1] for s in sitios]
    # Al alejar quedan las olas más altas.
    orden = [p["ola"] for p in partes]
    codigos = [p["boya"] for p in partes]
    desde, altura = (zoom_visible(lon, lat, orden, codigos, pixeles=pixeles, zoom_minimo=2, zoom_maximo=20)
                     for pixeles in (PIXELES_HUECO, PIXELES_HUECO_ALTURA))
    return [{
        "p": [round(lon_dibujo, 4), round(lat_dibujo, 4)], "i": obtener_icon_data_cacheado(grado(p["ola"])[1]),
        "b": inicio, "f": fin,
        "d": round(max(float(desde[n]), inicio), 2), "a": round(max(float(altura[n]), inicio), 2),
        "w": f"{_decimal(p['ola'])} m", "m": posicion(s[0], s[1]),
        **ficha(p, s[2], evolucion.get(p["boya"])),
    } for p, s, n, inicio, fin, lat_dibujo, lon_dibujo in _repartir(partes, sitios, desde)]


def crear_valores(partes, variable, hueco, evolucion=None):
    """Como crear_dibujo, con el valor de la variable y los colores de los aeropuertos. partes: las que lo miden."""
    if not partes:
        return []
    campo, evolucion = VALORES[variable][0], evolucion or {}
    sitios = [situar(p) for p in partes]
    desde = zoom_visible([s[1] for s in sitios], [s[0] for s in sitios], [0] * len(partes), [p["boya"] for p in partes],
                         zoom_minimo=2, zoom_maximo=20, **hueco)
    filas = []
    for p, s, n, inicio, fin, lat, lon in _repartir(partes, sitios, desde):
        valor = p[campo]
        fila = {"p": [round(lon, 4), round(lat, 4)], "b": inicio, "f": fin,
                "d": round(max(float(desde[n]), inicio), 2), "m": posicion(s[0], s[1]),
                **ficha(p, s[2], evolucion.get(p["boya"]))}
        if variable == "Viento":
            nudos = round(valor)
            fila |= {"u": obtener_color_viento(nudos), "w": str(nudos), "g": 0, "l": 0}
            if nudos == 0:  # el aro blanco de la calma
                fila |= {"u": [0, 0, 0, 0], "w": "", "s": [245, 245, 245, 255], "h": 2}
            elif p["viento_dir"]:
                fila |= {"g": -((round(p["viento_dir"]) + 180) % 360), "l": 35000 + 500 * min(nudos, 50)}
        elif variable == "Presión":
            fila |= {"u": obtener_color_presion(valor), "w": f"{valor:.0f}"}
        else:
            fila |= {"u": obtener_color_temperatura(valor), "w": f"{round(valor)}°"}
        filas.append({"s": BORDE_PUNTO, "h": 1, **fila})
    return filas


@st.cache_data(max_entries=80, show_spinner=False)
def preparar_dibujo(hora, descarga, variable="", etiquetas=False):
    """(dirección del archivo que pide el navegador o None, boyas, con dato). descarga: cambia con cada una."""
    partes = leer_partes(hora, VALORES[variable][0]) if variable else leer_partes(hora)
    ahora = int(time.time()) // 3600 * 3600
    evolucion = {boya: crear_evolucion(serie, (ahora - hora) // 3600) for boya, serie in leer_oleaje(ahora, ruta_base_boyas(), descarga).items()}
    if variable:
        from .mapa import hueco_estaciones
        con_dato = [p for p in partes if p[VALORES[variable][0]] is not None]
        filas = crear_valores(con_dato, variable, hueco_estaciones(variable, etiquetas), evolucion)
    else:
        con_dato = [p for p in partes if p["ola"] is not None]
        filas = crear_dibujo(con_dato, evolucion)
    return (publicar(filas) if filas else None), len(partes), len(con_dato)


def obtener_boyas(tiempo, variable="Símbolos", etiquetas=False):
    """(dirección o None, mensaje). Un fallo no afecta al resto del visor.

    Con Símbolos, cada boya lleva sus olas; con las variables de VALORES, su dato como los aeropuertos;
    con las demás no hay boyas (LLUIS, 30/12/2026).
    """
    if not st.session_state.get("mostrar_boyas_mapa"):
        return None, ""
    if variable != "Símbolos" and variable not in VALORES:
        return None, f"Las boyas no se muestran con {nombre_variable(variable)}. Las olas salen con Tiempo."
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
        direccion, total, con_dato = preparar_dibujo(
            hora, descarga or int(time.time()) // 60, variable if variable in VALORES else "", bool(etiquetas))
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        registro.warning("No se pudieron leer las boyas", exc_info=True)
        return None, "Error al leer las boyas"
    texto = f"{pd.Timestamp(hora, unit='s'):%H:%M} UTC"
    llegando = time.time() - hora < SEGUNDOS_LLEGANDO
    if not total:
        return None, f"{texto} · " + (f"aún no han llegado; retrocede a las {pd.Timestamp(hora - 3600, unit='s'):%H:%M}" if llegando else "sin datos de boyas")
    dato = VALORES[variable][1] if variable in VALORES else "olas"
    return direccion, f"{texto} · {con_dato} de {total} {'boya' if total == 1 else 'boyas'} con {dato}" + (" · siguen llegando" if llegando else "")


def crear_capas_boyas(direccion, zoom, aligerar, pixeles_lejos, pixeles_cerca, zoom_cerca):
    """Dibujo de cada boya y, con «Etiquetas», su altura de ola. Los tamaños son los de los símbolos."""
    # web/aligerado.js pone en filter_range el zoom que se está viendo: cada dibujo sale desde un
    # zoom y hasta otro, porque cerca de la costa se aparta más cuanto más lejos está el mapa.
    filtro = {"extensions": [{"@@type": "DataFilterExtension", "filterSize": 2}],
              "filter_range": [[-1, zoom], [zoom, ZOOM_FIN]], "filter_enabled": True}
    capas = [
        pdk.Layer(
            "IconLayer", id="capa-boyas-simbolos", data=direccion, get_position="p", get_icon="i",
            get_size=pixeles_cerca / 2 ** zoom_cerca, size_units=pdk.types.String("common"),
            size_min_pixels=pixeles_lejos, size_max_pixels=pixeles_cerca, pickable=True,
            get_filter_value="[d, f]" if aligerar else "[b, f]", **filtro,
        ),
    ]
    if st.session_state.get("mostrar_etiquetas_mapa"):
        capas.append(pdk.Layer(
            "TextLayer", id="capa-boyas-alturas", data=direccion, get_position="p", get_text="w",
            get_size=12, get_color=[255, 255, 255, 255], get_pixel_offset=[0, 20],
            font_family=pdk.types.String(LETRA), font_weight=700, character_set=pdk.types.String("auto"),
            font_settings={"sdf": True}, outline_width=4, outline_color=[13, 17, 23, 255],
            get_filter_value="[a, f]", pickable=False, **filtro,
        ))
    return capas


def crear_capas_valores(direccion, zoom, aligerar, viento, etiquetas, medidas, nombre="boyas"):
    """El dato de cada boya, o de cada estación de catalunya.py, con la forma y los tamaños de los aeropuertos (mapa.py)."""
    comun = {"data": direccion, "get_position": "p", "get_filter_value": "[d, f]" if aligerar else "[b, f]",
             "extensions": [{"@@type": "DataFilterExtension", "filterSize": 2}],
             "filter_range": [[-1, zoom], [zoom, ZOOM_FIN]], "filter_enabled": True}
    metros, pixeles = pdk.types.String("meters"), pdk.types.String("pixels")
    capas = [pdk.Layer(
        "ScatterplotLayer", id=f"capa-{nombre}-puntos", get_fill_color="u", get_radius=medidas["metros"],
        radius_min_pixels=medidas["radio"], radius_max_pixels=medidas["radio_cerca"], stroked=True,
        get_line_color="s", get_line_width="h", line_width_units=pixeles,
        auto_highlight=True, highlight_color=[56, 189, 248, 235], pickable=True, **comun)]
    if viento:
        capas.insert(0, pdk.Layer(
            "IconLayer", id=f"capa-{nombre}-flechas", icon_atlas=pdk.types.String(medidas["flecha_svg"]),
            icon_mapping={"flecha": {"x": 0, "y": 0, "width": 256, "height": 256, "mask": True}},
            get_icon="'flecha'", get_color="l ? u : [0, 0, 0, 0]", get_angle="g", get_size="l * 2", size_units=metros,
            size_min_pixels=2 * medidas["flecha"], size_max_pixels=2 * medidas["flecha_cerca"],
            billboard=False, pickable=False, **comun))
        capas.append(pdk.Layer(
            "ScatterplotLayer", id=f"capa-{nombre}-calma", get_fill_color="h == 2 ? s : [0, 0, 0, 0]", get_radius=1100,
            radius_min_pixels=1.5, radius_max_pixels=3, pickable=False, **comun))
    if etiquetas:
        capas.append(pdk.Layer(
            "TextLayer", id=f"capa-{nombre}-valores", get_text="w",
            get_size=medidas["metros"] * medidas["texto_cerca"] / medidas["radio_cerca"], size_units=metros,
            size_min_pixels=medidas["texto_lejos"], size_max_pixels=medidas["texto_cerca"], get_color=[0, 0, 0, 255],
            font_family=pdk.types.String(LETRA), font_weight=medidas["peso"], character_set=pdk.types.String("auto"),
            get_alignment_baseline="'center'", get_text_anchor="'middle'", pickable=False, **comun))
    return capas
