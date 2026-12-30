"""Descarga de los ciclones tropicales activos en todo el mundo.

Fuente: Severe Weather Information Centre de la OMM, que reúne lo que publica el centro oficial
de cada océano. Son archivos pequeños: basta un hilo, que lanza ciclones.py cada 10 minutos.

La OMM guarda una copia de cada hora. Con ella se rellenan las horas anteriores al arrancar y se
comprueba que la fuente sigue viva: la lista del momento no cambia mientras no haya novedades.
"""

import json
import logging
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import requests


registro = logging.getLogger("visor_metar.ciclones")

CABECERAS = {"User-Agent": "visor-metar/1.0"}
URL = "https://severeweather.wmo.int/v2/json/"
HORAS_CONSERVA = 40  # el mapa muestra 36
HORAS_SIN_COPIA = 3  # sin copias más recientes que esto, la lista del momento no es de fiar
PETICIONES_A_LA_VEZ = 4

ESQUEMA = """
CREATE TABLE IF NOT EXISTS horas (hora INTEGER PRIMARY KEY, consultado INTEGER, claves TEXT, faltan INTEGER);
CREATE TABLE IF NOT EXISTS ciclones (clave TEXT PRIMARY KEY, datos TEXT);
"""


def abrir(ruta):
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(ESQUEMA)
    return con


def pedir(ruta):
    """El JSON de esa ruta; None si no existe."""
    respuesta = requests.get(URL + ruta, headers=CABECERAS, timeout=(10, 30))
    if respuesta.status_code == 404:
        return None
    respuesta.raise_for_status()
    return respuesta.json()


def leer_lista(carpeta):
    """{clave: número del ciclón} de los activos; None si no hay copia de esa hora."""
    lista = pedir(carpeta + "tc_inforce.json")
    if lista is None:
        return None
    # La clave cambia cuando hay datos nuevos: lo que no cambia no se vuelve a pedir.
    return {"|".join(str(v) for v in fila): str(fila[0]) for fila in lista["inforce"]}


def carpeta_hora(hora):
    return time.strftime("archive/%Y%m%d%H/", time.gmtime(hora))


def guardar(con, hilos, hora, consultado, carpeta, lista, repetir=False):
    """Guarda la lista de esa hora y los ciclones que falten. Devuelve cuántos no se han podido leer."""
    tengo = set() if repetir else {c for c, in con.execute("SELECT clave FROM ciclones")}

    def detalle(par):
        clave, numero = par
        try:
            datos = pedir(f"{carpeta}tc_{int(numero)}.json")
            return clave, datos if datos and datos["track"] else None
        except (requests.RequestException, ValueError, KeyError, TypeError) as error:
            registro.warning("Ciclón %s: %s", clave, error)
            return clave, None

    nuevos = [(c, d) for c, d in hilos.map(detalle, [p for p in lista.items() if p[0] not in tengo]) if d]
    with con:
        con.executemany("INSERT OR REPLACE INTO ciclones VALUES (?,?)", [(c, json.dumps(d)) for c, d in nuevos])
        tengo = {c for c, in con.execute("SELECT clave FROM ciclones")}
        faltan = len(set(lista) - tengo)
        con.execute("INSERT OR REPLACE INTO horas VALUES (?,?,?,?)", (hora, consultado, json.dumps(list(lista)), faltan))
    return faltan


def descargar(ruta, ahora=None):
    """Un ciclo completo. Devuelve cuántos ciclones hay activos; error si la fuente no responde."""
    ahora = int(ahora or time.time())
    actual = ahora // 3600 * 3600
    with closing(abrir(ruta)) as con, ThreadPoolExecutor(PETICIONES_A_LA_VEZ) as hilos:
        completas = {h for h, in con.execute("SELECT hora FROM horas WHERE faltan=0")}
        horas = [actual - n * 3600 for n in range(HORAS_CONSERVA)]
        # Las dos últimas se miran siempre: son la prueba de que la OMM sigue publicando.
        pendientes = [h for h in horas if h not in completas or h >= actual - 3600]
        copias = list(zip(pendientes, hilos.map(lambda h: leer_lista(carpeta_hora(h)), pendientes)))
        vivas = [h for h, lista in copias if lista is not None] + [h for h in completas if h < actual - 3600]
        if not vivas or actual - max(vivas) > HORAS_SIN_COPIA * 3600:
            raise RuntimeError("la OMM no publica copias recientes")
        lista = leer_lista("")
        if lista is None:
            raise RuntimeError("la OMM no publica la lista de ciclones")
        # Primero lo de ahora; después, de lo más reciente a lo más antiguo.
        guardar(con, hilos, actual, ahora, "", lista, repetir=True)
        for hora, copia in copias:
            if copia is not None and hora != actual and hora not in completas:
                guardar(con, hilos, hora, hora, carpeta_hora(hora), copia)
        with con:
            con.execute("DELETE FROM horas WHERE hora < ?", (actual - HORAS_CONSERVA * 3600,))
            usadas = {c for claves, in con.execute("SELECT claves FROM horas") for c in json.loads(claves)}
            guardadas = [c for c, in con.execute("SELECT clave FROM ciclones")]
            con.executemany("DELETE FROM ciclones WHERE clave=?", [(c,) for c in guardadas if c not in usadas])
    return len(lista)
