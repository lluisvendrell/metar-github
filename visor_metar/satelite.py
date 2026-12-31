"""Satélite: visible, infrarrojo, RGB y GeoColor. Qué imágenes hay a la hora del mapa.

Las imágenes las pide y las dibuja el navegador (web/satelite.js). Aquí solo se comprueba qué
satélites tienen imagen de esa hora exacta: si falta una, no se enseña otra en su lugar.
"""

import io
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone

import pydeck as pdk
import requests
from PIL import Image

EUMETSAT = "https://view.eumetsat.int/geoserver/wms"
NASA = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best"

# Clave interna -> nombre en el panel.
MODOS = {"vis": "Visible", "ir": "Infrarrojo", "rgb": "RGB", "geo": "GeoColor"}
MODO_INICIAL = "ir"  # el único que sirve a cualquier hora y en todo el mundo
SOLO_DE_DIA = ("vis", "rgb")

# Altura del sol, en grados, entre la que aparece poco a poco la imagen; por debajo, el mapa normal.
SOL_VISIBLE = (2, 6)
SOL_TRUE_COLOUR = (3, 7)
# El RGB de la NASA (GeoColor) lleva de noche unas luces de ciudad que son un fondo fijo, no de
# ese momento, y asoman hasta unos 9°. El de EUMETSAT (True Colour) no las tiene.
# El modo GeoColor las enseña tal como vienen, a cualquier hora, y el panel lo avisa.
SOL_GEOCOLOR = (9, 12)

# Cada satélite cubre su franja de longitudes. «capas»: modo -> (capa, nivel máximo de la NASA).
SATELITES = [
    {"id": "meteosat", "zona": "Europa y África", "oeste": -37, "este": 68, "servicio": "eumetsat",
     "capas": {"vis": ("mtg_fd:vis06_hrfi", 0), "ir": ("mtg_fd:ir105_hrfi", 0), "rgb": ("mtg_fd:rgb_truecolour", 0),
              "geo": ("mtg_fd:rgb_geocolour", 0)}},
    {"id": "goes_este", "zona": "América", "oeste": -106, "este": -37, "servicio": "nasa",
     "capas": {"vis": ("GOES-East_ABI_Band2_Red_Visible_1km", 7), "ir": ("GOES-East_ABI_Band13_Clean_Infrared", 6),
               "rgb": ("GOES-East_ABI_GeoColor", 7), "geo": ("GOES-East_ABI_GeoColor", 7)}},
    {"id": "goes_oeste", "zona": "oeste de América", "oeste": -180, "este": -106, "servicio": "nasa",
     "capas": {"vis": ("GOES-West_ABI_Band2_Red_Visible_1km", 7), "ir": ("GOES-West_ABI_Band13_Clean_Infrared", 6),
               "rgb": ("GOES-West_ABI_GeoColor", 7), "geo": ("GOES-West_ABI_GeoColor", 7)}},
    # La NASA no publica el RGB ni el GeoColor de Himawari.
    {"id": "himawari", "zona": "Asia y Oceanía", "oeste": 68, "este": 180, "servicio": "nasa",
     "capas": {"vis": ("Himawari_AHI_Band3_Red_Visible_1km", 7), "ir": ("Himawari_AHI_Band13_Clean_Infrared", 6)}},
]

SEGUNDOS_REINTENTO = 300  # una imagen que falta puede llegar más tarde
SEGUNDOS_ESPERA = 6
PASOS_VECINOS = 2  # horas a cada lado que se comprueban de antemano
_PNG_VACIO = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII="
)

_hilos = ThreadPoolExecutor(max_workers=6, thread_name_prefix="satelite")
_cerrojo = threading.Lock()
_respuestas = {}  # clave -> (cuándo caduca, futuro)
_SONDEOS = 3
_hilos_sondeo = ThreadPoolExecutor(max_workers=_SONDEOS, thread_name_prefix="satelite-sondeo")
_sondeos = {}  # modo -> (cuándo empezó, futuros)


def _iso(momento):
    return momento.strftime("%Y-%m-%dT%H:%M:%SZ")


def _pedir(clave, funcion, *args):
    """Futuro con la respuesta; una misma pregunta no se repite mientras valga."""
    ahora = time.monotonic()
    with _cerrojo:
        caduca, futuro = _respuestas.get(clave, (0, None))
        # Que haya imagen no cambia; que falte, o un fallo de red, se vuelve a mirar.
        firme = futuro is not None and futuro.done() and futuro.exception() is None and futuro.result() is True
        if futuro is None or (ahora > caduca and not firme):
            futuro = _hilos.submit(funcion, *args)
            _respuestas[clave] = (ahora + SEGUNDOS_REINTENTO, futuro)
            if len(_respuestas) > 1000:
                for vieja in list(_respuestas)[:300]:
                    del _respuestas[vieja]
    return futuro


def _miniatura(capa, momento):
    respuesta = requests.get(EUMETSAT, timeout=SEGUNDOS_ESPERA, params={
        "service": "WMS", "version": "1.3.0", "request": "GetMap", "layers": capa, "styles": "",
        "crs": "EPSG:3857", "bbox": "-7000000,-7000000,7000000,7000000", "width": 48, "height": 48,
        "format": "image/png", "time": _iso(momento),
    })
    respuesta.raise_for_status()
    if not respuesta.headers.get("content-type", "").startswith("image/"):
        return None, ""  # aviso del servicio: fuera del periodo con imágenes
    return respuesta.content, respuesta.headers.get("warning", "")


def _parecidas(una, otra):
    """El servicio no siempre codifica igual la misma imagen; dos horas distintas difieren mucho más."""
    if una == otra:
        return True
    pixeles = [list(Image.open(io.BytesIO(i)).convert("L").tobytes()) for i in (una, otra)]
    return sum(abs(a - b) for a, b in zip(*pixeles)) < 0.5 * len(pixeles[0])


def _hay_en_eumetsat(capa, momento):
    """EUMETSAT no avisa si falta una hora: entrega la de al lado.

    En el infrarrojo dice cuál en una cabecera. En las demás se descubre porque es la misma
    imagen que la vecina: la anterior en el visible y la siguiente en RGB y GeoColor (comprobado).
    """
    imagen, aviso = _miniatura(capa, momento)
    if imagen is None:
        return False
    usada = re.search(r"time=(\d{4}-\d\d-\d\dT\d\d:\d\d)", aviso)
    if usada:
        return usada.group(1) == _iso(momento)[:16]
    try:
        vecina = _miniatura(capa, momento + timedelta(minutes=10 if "rgb" in capa else -10))[0]
    except requests.HTTPError:
        return True  # más allá de la última publicada, el servicio da error
    return vecina is None or not _parecidas(imagen, vecina)


def _horas_nasa(capa, nivel):
    """Horas publicadas en los últimos dos días, como tramos (desde, hasta)."""
    ahora = datetime.now(timezone.utc)
    respuesta = requests.get(
        f"{NASA}/1.0.0/{capa}/default/GoogleMapsCompatible_Level{nivel}/all/"
        f"{_iso(ahora - timedelta(hours=48))}--{_iso(ahora)}.xml", timeout=SEGUNDOS_ESPERA,
    )
    respuesta.raise_for_status()
    dominio = re.search(r"<Domain>(.*?)</Domain>", respuesta.text, re.S)
    return leer_tramos(dominio.group(1) if dominio else "")


def leer_tramos(dominio):
    """«desde/hasta/PT10M,…» -> [(desde, hasta), …]"""
    def leer(texto):
        momento = datetime.fromisoformat(texto.strip().replace("Z", "+00:00"))
        return momento if momento.tzinfo else momento.replace(tzinfo=timezone.utc)

    tramos = []
    for trozo in filter(None, (t.strip() for t in dominio.split(","))):
        partes = trozo.split("/")
        tramos.append((leer(partes[0]), leer(partes[1] if len(partes) > 1 else partes[0])))
    return tramos


def _licencia_libre(momento):
    """EUMETSAT: libres las de cada hora en punto, y todas con una hora de antigüedad."""
    return not momento.minute or datetime.now(timezone.utc) - momento >= timedelta(hours=1)


def _preguntar(satelite, modo, momento):
    """(futuro, cómo interpretarlo), o None si ya se sabe que no se puede enseñar."""
    capa, nivel = satelite["capas"][modo]
    if satelite["servicio"] == "nasa":
        futuro = _pedir((capa,), _horas_nasa, capa, nivel)
        return futuro, lambda tramos: any(a <= momento <= b for a, b in tramos) and momento.minute % 10 == 0
    if not _licencia_libre(momento):
        return None
    return _pedir((capa, momento), _hay_en_eumetsat, capa, momento), bool


def es_de_dia(oeste, este, momento):
    """Si es de día en una parte apreciable de la franja, no solo amaneciendo en el borde."""
    dias = momento.timestamp() / 86400 - 10957.5
    declinacion = -23.44 * math.cos(math.radians((dias + 10.5) * 360 / 365.25))
    mediodia = 180 - (momento.hour + momento.minute / 60) * 15  # longitud con el sol más alto
    distancia = min(abs((lon - mediodia + 180) % 360 - 180) for lon in range(oeste, este + 1))
    alturas = (
        math.asin(math.sin(math.radians(lat)) * math.sin(math.radians(declinacion))
                  + math.cos(math.radians(lat)) * math.cos(math.radians(declinacion)) * math.cos(math.radians(distancia)))
        for lat in range(-55, 61, 5)
    )
    return math.degrees(max(alturas)) > 20


def _sol(modo, servicio):
    """Altura del sol, en grados, entre la que aparece la imagen; None si no depende de la luz."""
    if modo not in SOLO_DE_DIA:
        return None
    if modo == "vis":
        return SOL_VISIBLE
    return SOL_GEOCOLOR if servicio == "nasa" else SOL_TRUE_COLOUR


def _fuente(satelite, modo):
    capa, nivel = satelite["capas"][modo]
    return {
        "id": satelite["id"], "oeste": satelite["oeste"], "este": satelite["este"],
        "servicio": satelite["servicio"], "capa": capa, "nivel": nivel, "sol": _sol(modo, satelite["servicio"]),
    }


def consultar_satelite(modo, tiempo):
    """(datos para el navegador, texto del panel) a la hora del mapa."""
    momento = tiempo.replace(tzinfo=timezone.utc) if tiempo.tzinfo is None else tiempo.astimezone(timezone.utc)
    con_capa = [s for s in SATELITES if modo in s["capas"]]
    preguntas = {s["id"]: _preguntar(s, modo, momento) for s in con_capa}
    wait([p[0] for p in preguntas.values() if p], timeout=SEGUNDOS_ESPERA)

    fuentes, faltan, fallos = [], [], 0
    for satelite in con_capa:
        pregunta = preguntas[satelite["id"]]
        hay = False
        if pregunta:
            futuro, interpretar = pregunta
            if futuro.done() and futuro.exception() is None:
                hay = interpretar(futuro.result())
            else:
                fallos += 1
        if not hay:
            # De noche el servicio no publica visible ni RGB: no es que falte.
            if modo not in SOLO_DE_DIA or es_de_dia(satelite["oeste"], satelite["este"], momento):
                faltan.append(satelite["zona"])
            continue
        fuentes.append(_fuente(satelite, modo))
    # Las horas vecinas se miran sin esperar: así, al avanzar, la respuesta ya está.
    for paso in range(1, PASOS_VECINOS + 1):
        for vecino in (momento - timedelta(minutes=30 * paso), momento + timedelta(minutes=30 * paso)):
            if vecino <= datetime.now(timezone.utc):
                _preguntar(con_capa[0], modo, vecino)

    if fallos == len(con_capa):
        texto = "Satélite no disponible"
    elif not fuentes:
        texto = "Sin imagen a esta hora"
    else:
        texto = f"{momento:%H:%M} UTC"
        if modo in SOLO_DE_DIA:
            texto += " · Solo de día"
        if faltan:
            texto += " · Sin imagen: " + ", ".join(faltan)
    return {"modo": modo, "tiempo": _iso(momento), "epoca": int(momento.timestamp()), "fuentes": fuentes}, texto


def _sondear(satelite, modo, momentos):
    """Comprueba las horas de una en una, para no quitar el sitio a la que se está viendo."""
    for momento in momentos:
        pregunta = _preguntar(satelite, modo, momento)
        if pregunta:
            wait([pregunta[0]], timeout=3 * SEGUNDOS_ESPERA)


def horas_satelite(modo, tiempos, elegida):
    """Qué horas del eje tienen imagen, por satélite, para la línea de la barra inferior.

    «pasos» lleva una cifra por hora: 1, hay imagen; 0, no hay; ?, aún sin comprobar.
    No espera: lo que falta se comprueba aparte.
    """
    momentos = [t.replace(tzinfo=timezone.utc) for t in tiempos]
    europa = SATELITES[0]
    # Las 6 h hasta la elegida, que son las que se animan, no esperan a las demás.
    elegida = elegida.replace(tzinfo=timezone.utc)
    for momento in momentos:
        if timedelta(0) <= elegida - momento <= timedelta(hours=6):
            _preguntar(europa, modo, momento)
    empezado, sondeo = _sondeos.get(modo, (-math.inf, ()))
    if all(f.done() for f in sondeo) and time.monotonic() - empezado >= SEGUNDOS_REINTENTO:
        # Primero las más recientes; en visible y RGB, las de día.
        orden = sorted(momentos[::-1], key=lambda m: modo in SOLO_DE_DIA and not es_de_dia(europa["oeste"], europa["este"], m))
        _sondeos[modo] = (
            time.monotonic(), [_hilos_sondeo.submit(_sondear, europa, modo, orden[i::_SONDEOS]) for i in range(_SONDEOS)]
        )

    def cifra(satelite, momento):
        capa = satelite["capas"][modo][0]
        if satelite is europa:
            if not _licencia_libre(momento):
                return "0"
            futuro = _respuestas.get((capa, momento), (0, None))[1]
            interpretar = bool
        else:
            futuro, interpretar = _preguntar(satelite, modo, momento)
        if futuro is None or not futuro.done():
            return "?"
        return "1" if futuro.exception() is None and interpretar(futuro.result()) else "0"

    return [
        _fuente(s, modo) | {"pasos": "".join(cifra(s, m) for m in momentos)}
        for s in SATELITES if modo in s["capas"]
    ]


def crear_capas_satelite():
    """Capa vacía, debajo de todo: web/satelite.js la cambia por las imágenes y las fronteras."""
    return [
        pdk.Layer("BitmapLayer", id="satelite-base", data=None, image=pdk.types.String(_PNG_VACIO),
                  bounds=[-1, -1, 1, 1], opacity=0, pickable=False),
    ]
