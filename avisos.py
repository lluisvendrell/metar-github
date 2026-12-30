"""Avisos oficiales de tiempo adverso: lectura de su base y capas del mapa.

Los descarga avisos_descarga.py en un proceso aparte, que se lanza desde aquí. Cada zona sale
con el color del aviso más grave: rellena si está en vigor a la hora del mapa y solo con
contorno si empieza en las 24 h siguientes. Los países cuyo servicio no publica avisos van en
gris: «sin datos» no es lo mismo que «sin avisos».

Las zonas van en un archivo que el navegador pide una vez, no dentro de cada respuesta.
"""

import hashlib
import json
import logging
import math
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing

import pandas as pd
import pydeck as pdk
import streamlit as st

from .avisos_descarga import SEGUNDOS_HUECO, simplificar
from .cache import CARPETA_COMPONENTE, NOMBRE_COMPONENTE
from .encuadre import cargar_contornos
from .paises import CATALOGO_MUNDIAL_ISO2
from .rutas import RAIZ, leer_web, ruta_base_metar


registro = logging.getLogger("visor_metar")

NOMBRE_HILO = "avisos-oficiales"
SEGUNDOS_ENTRE_DESCARGAS = 600
SEGUNDOS_REINTENTO = 180
HORAS_PROXIMAS = 24
MINUTOS_PASO = 30
# Forma de las zonas según el ancho cargado, en grados: cuanto más lejos, más sencilla.
FORMAS = ((22, "cerca"), (220, "lejos"), (361, "mundo"))

# nivel: (nombre, color). Los del código de colores de los servicios europeos.
NIVELES = {2: ("Amarillo", (250, 204, 21)), 3: ("Naranja", (249, 115, 22)), 4: ("Rojo", (236, 28, 68))}
OPACIDAD_EN_VIGOR, OPACIDAD_PROXIMO = 90, 14
COLOR_SIN_DATOS = (148, 163, 184, 46)
MAX_POR_TARJETA = 3  # los huecos de web/tarjeta_aviso.html
# Territorios que cubre el servicio de otro país.
CUBIERTOS_POR = {"PR": "US", "VI": "US", "GU": "US", "AS": "US", "MP": "US", "VA": "IT", "SM": "IT", "MC": "FR", "LI": "CH"}
FUENTES = {
    "omm": "Servicios meteorológicos nacionales · OMM (severeweather.wmo.int)",
    "meteoalarm": "Servicios meteorológicos nacionales · EUMETNET – MeteoAlarm (www.meteoalarm.org)",
}
HTML_TARJETA_AVISO = leer_web("tarjeta_aviso.html")


# --- Descarga --------------------------------------------------------------------------------

def ruta_base_avisos():
    return os.path.join(os.path.dirname(os.path.abspath(ruta_base_metar())), "avisos.sqlite3")


def _repetir_descarga(ruta):
    while True:
        try:
            espera = SEGUNDOS_ENTRE_DESCARGAS - (time.time() - _ultima_descarga(ruta))
            if espera > 5:
                time.sleep(min(espera, SEGUNDOS_ENTRE_DESCARGAS))
                continue
            proceso = subprocess.run(
                [sys.executable, "-m", "visor_metar.avisos_descarga", ruta], cwd=RAIZ, timeout=420,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proceso.returncode == 0:
                continue
        except (OSError, subprocess.SubprocessError):
            registro.warning("No se pudieron descargar los avisos", exc_info=True)
        time.sleep(SEGUNDOS_REINTENTO)


def mantener_avisos():
    """Descarga los avisos cada 10 minutos, una sola vez para todas las visitas."""
    if os.environ.get("METAR_SIN_AVISOS") or any(h.name == NOMBRE_HILO for h in threading.enumerate()):
        return
    threading.Thread(target=_repetir_descarga, args=(ruta_base_avisos(),), name=NOMBRE_HILO, daemon=True).start()


# --- Lectura ---------------------------------------------------------------------------------

def _abrir(ruta):
    return closing(sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=10))


def _ultima_descarga(ruta):
    try:
        with _abrir(ruta) as con:
            return con.execute("SELECT MAX(fin) FROM cobertura").fetchone()[0] or 0
    except sqlite3.Error:
        return 0


def leer_estado():
    """(tramos de cobertura, {clave: valor}); None si aún no se ha descargado nada."""
    if not os.path.isfile(ruta_base_avisos()):
        return None
    with _abrir(ruta_base_avisos()) as con:
        try:
            tramos = con.execute("SELECT fuente, inicio, fin FROM cobertura ORDER BY fin").fetchall()
        except sqlite3.OperationalError:  # la base se está creando
            return None
        return (tramos, dict(con.execute("SELECT clave, valor FROM estado"))) if tramos else None


def elegir_fuente(tramos, momento):
    """La OMM si hay datos suyos de esa hora; si no, MeteoAlarm; si tampoco, None."""
    for fuente in ("omm", "meteoalarm"):
        if any(f == fuente and i <= momento <= fin + SEGUNDOS_HUECO for f, i, fin in tramos):
            return fuente
    return None


def cortes_zona(bbox):
    """[(oeste, este), …] de la zona cargada, partida si cruza el antimeridiano."""
    _, _, oeste, este, mundo = bbox
    if mundo or este - oeste >= 360:
        return [(-180.0, 180.0)]
    if oeste < -180:
        return [(-180.0, este), (oeste + 360, 180.0)]
    if este > 180:
        return [(oeste, 180.0), (-180.0, este - 360)]
    return [(oeste, este)]


def leer_avisos(fuente, momento, conocido, bbox, forma):
    """Avisos en vigor en ese momento o que empiezan en las horas siguientes, del más grave al menos.

    conocido: hora hasta la que se cuentan los emitidos; al mirar atrás no salen los posteriores.
    """
    zona = " OR ".join("(este>=? AND oeste<=?)" for _ in cortes_zona(bbox))
    with _abrir(ruta_base_avisos()) as con:
        return con.execute(
            f"SELECT servicio, nivel, tipo, zona, enviado, inicio, fin, {forma} FROM avisos"
            " WHERE fuente=? AND inicio<=? AND (fin IS NULL OR fin>?) AND (retirado IS NULL OR retirado>?)"
            f" AND IFNULL(enviado, 0)<=? AND norte>=? AND sur<=? AND ({zona})"
            " ORDER BY nivel DESC, inicio",
            (fuente, momento + HORAS_PROXIMAS * 3600, momento, momento, conocido, bbox[0], bbox[1],
             *(v for corte in cortes_zona(bbox) for v in corte)),
        ).fetchall()


# --- Zonas para el navegador -----------------------------------------------------------------

def _hora(segundos):
    return f"{pd.Timestamp(segundos, unit='s'):%d/%m %H:%M}"


def _recortar(texto, largo):
    texto = " ".join(str(texto).split())
    return texto if len(texto) <= largo else texto[:largo - 1].rstrip() + "…"


def nombre_servicio(servicio):
    """«es-aemet-es» -> «AEMET · España»."""
    partes = servicio.split("-")
    iso2 = {"UK": "GB"}.get(partes[0].upper(), partes[0].upper())
    pais = CATALOGO_MUNDIAL_ISO2.get(iso2, (iso2,))[0]
    siglas = partes[1].upper() if len(partes) > 1 else ""
    return f"vía MeteoAlarm · {pais}" if siglas == "METEOALARM" else f"{siglas} · {pais}"


def ficha_aviso(aviso, momento):
    """(nivel, color, tipo, horario, emisor) para la tarjeta. El texto es el del servicio, sin cambiarlo."""
    servicio, nivel, tipo, _, enviado, inicio, fin, _ = aviso
    nombre, color = NIVELES[nivel]
    return (
        f"{nombre} · {'en vigor' if inicio <= momento else 'próximo'}",
        f"rgb{color}",
        _recortar(tipo, 90),
        f"{_hora(inicio)} – {_hora(fin) if fin else 'sin hora de fin'} UTC",
        nombre_servicio(servicio) + (f" · emitido {_hora(enviado)}" if enviado else ""),
    )


def tarjeta(lugar, fichas=()):
    """Campos de web/tarjeta_aviso.html. Los huecos sin campo se quedan en «{…}» y no se ven (estilos.css)."""
    campos = {"e": "none", "r": "no", "v": "si", "z": lugar}
    for n, ficha in enumerate(fichas[:MAX_POR_TARJETA]):
        campos |= {f"{letra}{n}": valor for letra, valor in zip("nctqo", ficha)}
    de_mas = len(fichas) - MAX_POR_TARJETA
    return campos | {"m": f"y {de_mas} más"} if de_mas > 0 else campos


def crear_zonas(avisos, momento):
    """(GeoJSON, zonas en vigor, zonas próximas). Los avisos de la misma zona van juntos."""
    por_zona = {}
    for aviso in avisos:
        por_zona.setdefault(aviso[7], []).append(aviso)
    zonas = []
    for forma, lista in por_zona.items():
        # Manda lo que está en vigor; después, la gravedad.
        lista.sort(key=lambda a: (a[5] > momento, -a[1], a[5]))
        fichas = list(dict.fromkeys(ficha_aviso(a, momento) for a in lista))
        zonas.append((lista[0][5] <= momento, lista[0][1], forma,
                      tarjeta(_recortar(lista[0][3], 80) or "Aviso oficial", fichas)))
    # Encima, lo que está en vigor y lo más grave: es lo que se toca primero.
    zonas.sort(key=lambda z: z[:2])
    capa = {"type": "FeatureCollection", "features": [
        {
            "type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": json.loads(forma)},
            "properties": {
                "f": [*NIVELES[nivel][1], OPACIDAD_EN_VIGOR if en_vigor else OPACIDAD_PROXIMO],
                "l": [*NIVELES[nivel][1], 255 if en_vigor else 190],
            },
            **campos,
        } for en_vigor, nivel, forma, campos in zonas]}
    en_vigor = sum(z[0] for z in zonas)
    return capa, en_vigor, len(zonas) - en_vigor


def contorno_a_poligonos(contorno):
    """Pasa el camino de contornos.json (plano mundial, relativo) a longitud y latitud."""
    poligonos = []
    for x0, y0, pasos in re.findall(r"M(-?\d+)[ ]?(-?\d+)l([^z]*)z", contorno["d"]):
        x, y = int(x0), int(y0)
        anillo = [(x, y)]
        numeros = [int(n) for n in re.findall(r"-?\d+", pasos)]
        for dx, dy in zip(numeros[::2], numeros[1::2]):
            x, y = x + dx, y + dy
            anillo.append((x, y))
        grados = []
        for px, py in [*anillo, anillo[0]]:
            mx, my = contorno["x"] + px * contorno["u"], contorno["y"] + py * contorno["u"]
            grados.append((mx * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * my))))))
        poligonos.append([grados])
    # Se pintan enteros y sin borde: basta una forma sencilla.
    return simplificar(poligonos, 0.05, 2)


@st.cache_data(max_entries=4, show_spinner=False)
def crear_sin_datos(paises):
    """GeoJSON con los países cuyo servicio no publica avisos en la fuente."""
    con_datos = set(paises)
    zonas = []
    for iso2, (nombre, iso3, *_) in CATALOGO_MUNDIAL_ISO2.items():
        if iso2 in con_datos or CUBIERTOS_POR.get(iso2) in con_datos or iso3 not in cargar_contornos():
            continue
        zonas.append({
            "type": "Feature",
            "geometry": {"type": "MultiPolygon", "coordinates": contorno_a_poligonos(cargar_contornos()[iso3])},
            "properties": {}, **tarjeta(f"{nombre}: sin datos de avisos"),
        })
    return publicar({"type": "FeatureCollection", "features": zonas})


def publicar(capa):
    """Guarda el GeoJSON donde Streamlit lo sirve y devuelve su dirección, que cambia con el contenido."""
    contenido = json.dumps(capa, ensure_ascii=False, separators=(",", ":")).encode()
    nombre = hashlib.sha256(contenido).hexdigest()[:16] + ".json"
    carpeta = os.path.join(CARPETA_COMPONENTE, "avisos")
    ruta = os.path.join(carpeta, nombre)
    if os.path.isfile(ruta):
        os.utime(ruta)
    else:
        os.makedirs(carpeta, exist_ok=True)
        for antiguo in os.scandir(carpeta):
            if time.time() - antiguo.stat().st_mtime > 2 * 86400:
                os.remove(antiguo.path)
        temporal = f"{ruta}.{threading.get_ident()}"
        with open(temporal, "wb") as archivo:
            archivo.write(contenido)
        os.replace(temporal, ruta)
    return f"component/visor_metar.componente.{NOMBRE_COMPONENTE}/avisos/{nombre}"


@st.cache_data(max_entries=60, show_spinner=False)
def preparar_zonas(fuente, momento, conocido, bbox, forma, version):
    """(dirección del GeoJSON, en vigor, próximas). version: cambia con cada descarga."""
    capa, en_vigor, proximas = crear_zonas(leer_avisos(fuente, momento, conocido, bbox, forma), momento)
    return (publicar(capa) if capa["features"] else None), en_vigor, proximas


def obtener_avisos(datos, tiempo):
    """({"zonas", "sin_datos"} o None, mensaje, fuente). Un fallo no afecta al resto del visor."""
    if not st.session_state.get("mostrar_avisos_mapa"):
        return None, "", None
    momento = int(pd.Timestamp(tiempo, tz="UTC").timestamp())
    ahora = int(time.time())
    try:
        leido = leer_estado()
        if leido is None:
            return None, "Descargando los avisos. Vuelve a encender la capa en un minuto.", None
        tramos, estado = leido
        fuente = elegir_fuente(tramos, momento)
        if fuente is None:
            if momento < tramos[0][1]:
                return None, f"Sin datos a esta hora: guardados desde el {_hora(tramos[0][1])} UTC", None
            return None, f"Sin datos de avisos a esta hora · última descarga {_hora(tramos[-1][2])} UTC", None
        # En la última hora del mapa cuentan también los que acaban de salir.
        conocido = momento + MINUTOS_PASO * 60
        if ahora - momento < 2 * MINUTOS_PASO * 60:
            conocido = max(conocido, ahora)
        bbox = tuple(datos["bbox"])
        ancho = 360 if bbox[4] else bbox[3] - bbox[2]
        forma = next(f for tope, f in FORMAS if ancho <= tope)
        ultima = max(fin for f, _, fin in tramos if f == fuente)
        zonas, en_vigor, proximas = preparar_zonas(
            fuente, momento, conocido // 600 * 600 + 600, bbox, forma, ultima)
        sin_datos = crear_sin_datos(tuple(json.loads(estado[f"paises_{fuente}"])))
    except (sqlite3.Error, OSError, ValueError, KeyError):
        registro.warning("No se pudieron leer los avisos", exc_info=True)
        return None, "Error al leer los avisos", None
    partes = [f"{en_vigor} en vigor", f"{proximas} próximos"] if en_vigor or proximas else ["Sin avisos en esta zona"]
    if fuente == "meteoalarm":
        partes.append("ahora, solo Europa")
    elif int(estado.get("faltan", 0)):
        partes.append("incompleto")
    partes.append(f"{pd.Timestamp(ultima, unit='s'):%H:%M} UTC")
    return {"zonas": zonas, "sin_datos": sin_datos}, " · ".join(partes), fuente


def crear_capas_avisos(avisos):
    """Países sin datos, debajo, y zonas con aviso."""
    capas = []
    if avisos["sin_datos"]:
        capas.append(pdk.Layer(
            "GeoJsonLayer", id="capa-avisos-sin-datos", data=avisos["sin_datos"],
            stroked=False, filled=True, get_fill_color=list(COLOR_SIN_DATOS), pickable=True,
        ))
    if avisos["zonas"]:
        capas.append(pdk.Layer(
            "GeoJsonLayer", id="capa-avisos-zonas", data=avisos["zonas"],
            stroked=True, filled=True, get_fill_color="properties.f", get_line_color="properties.l",
            line_width_units=pdk.types.String("pixels"), get_line_width=1.3, pickable=True,
        ))
    return capas
