"""Descarga de los partes de boyas y plataformas de todo el mundo: olas, agua, viento y presión.

Fuente: el servidor de la NOAA que reparte los partes del intercambio meteorológico mundial, en
las claves FM 13 (BBXX) y FM 18 (ZZYY). Son archivos de texto que rotan: cada 10 minutos se leen
solo los nuevos. Las boyas de Puertos del Estado salen aparte y sin historial; por eso, al arrancar
o tras un parón, las horas que faltan se piden a Ogimet.
"""

import logging
import re
import sqlite3
import threading
import time
from calendar import timegm
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import requests


registro = logging.getLogger("visor_metar.boyas")

# Las boyas españolas son de Puertos del Estado. Con False no se descargan ni se muestran:
# es lo único que hay que cambiar para quitarlas.
CON_PUERTOS_DEL_ESTADO = True
PUERTOS_DEL_ESTADO = {
    "62024": "Bilbao-Vizcaya", "62025": "Cabo de Peñas", "62082": "Estaca de Bares", "62083": "Villano-Sisargas",
    "62084": "Cabo Silleiro", "62085": "Golfo de Cádiz", "61198": "Cabo de Gata", "61417": "Cabo de Palos",
    "61281": "Valencia", "61280": "Tarragona", "61196": "Cabo de Begur", "61197": "Mahón", "61430": "Dragonera",
    "13130": "Gran Canaria", "13131": "Tenerife Sur",
}

CABECERAS = {"User-Agent": "visor-metar/1.0"}
NOAA = "https://tgftp.nws.noaa.gov/"
# (carpeta, qué archivos): partes de barcos y plataformas, de boyas, y el último de cada emisor.
CARPETAS = (
    ("SL.us008001/DF.an/DC.sfmar/DS.ships/", r"sn\.\d+\.txt"),
    ("SL.us008001/DF.an/DC.sfmar/DS.dbuoy/", r"sn\.\d+\.txt"),
    ("data/raw/ss/", r"ss[a-z]{2}\d\d\.[a-z]{4}\.[a-z]*\.txt"),
)
OGIMET = "https://www.ogimet.com/cgi-bin/getbuoy"
HORAS_CONSERVA = 40  # el mapa muestra 36
HORAS_POR_PETICION = 12
SEGUNDOS_PARON = 75 * 60  # sin descargar más que esto, pueden faltar partes que ya no están
PETICIONES_A_LA_VEZ = 6
MESES = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()

CAMPOS = ("ola", "periodo", "mar_fondo", "agua", "aire", "viento", "viento_dir", "presion")
# Fuera de estos límites, el valor es un error de transmisión: se guarda como dato ausente.
LIMITES = {"ola": (0, 25), "periodo": (1, 30), "agua": (-3, 40), "aire": (-60, 55), "viento": (0, 140), "presion": (870, 1085)}
VIENTO_FLOJO = 7  # nudos: a partir de aquí siempre hay olas

ESQUEMA = f"""
CREATE TABLE IF NOT EXISTS partes (
    boya TEXT, hora INTEGER, lat REAL, lon REAL, {', '.join(f'{c} REAL' for c in CAMPOS)}, PRIMARY KEY (boya, hora)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS partes_hora ON partes (hora);
CREATE TABLE IF NOT EXISTS archivos (ruta TEXT PRIMARY KEY, fecha INTEGER);
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor INTEGER);
"""


def abrir(ruta):
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(ESQUEMA)
    return con


# --- Claves meteorológicas -------------------------------------------------------------------

def _hora(dia, hora, minuto, referencia):
    """Instante con ese día del mes, el más cercano a la referencia; None si no existe."""
    if hora > 23 or minuto > 59:
        return None
    for dias in (0, 1, -1, 2):
        t = time.gmtime(referencia - dias * 86400)
        if t.tm_mday == dia:
            return timegm((t.tm_year, t.tm_mon, t.tm_mday, hora, minuto, 0))
    return None


def _temperatura(grupo):
    """«11023» -> -2.3"""
    return (-1 if grupo[1] == "1" else 1) * int(grupo[2:]) / 10


def _presion(grupo):
    """«40132» -> 1013.2; «49956» -> 995.6"""
    decimas = int(grupo[1:])
    return (decimas + 10000 if decimas < 5000 else decimas) / 10


def _viento(parte, grupo, en_metros):
    """«x2309»: dirección en decenas de grados y velocidad. Se guarda en nudos."""
    if re.fullmatch(r".(\d\d|//)\d\d", grupo):
        parte["viento"] = round(int(grupo[3:]) / (0.514444 if en_metros else 1), 1)
        if grupo[1:3].isdigit() and 1 <= int(grupo[1:3]) <= 36:
            parte["viento_dir"] = int(grupo[1:3]) * 10


def _depurar(parte):
    """El parte con los valores imposibles quitados; None si no queda ninguno."""
    for campo, (minimo, maximo) in LIMITES.items():
        if parte.get(campo) is not None and not minimo <= parte[campo] <= maximo:
            del parte[campo]
    # Hay sensores averiados que mandan siempre cero, también con temporal. Un cero solo vale
    # si la propia boya mide un viento flojo.
    if parte.get("ola") == 0 and parte.get("viento", VIENTO_FLOJO) >= VIENTO_FLOJO:
        del parte["ola"]
        parte.pop("periodo", None)
    return parte if any(c in parte for c in ("ola", "agua", "aire", "viento", "presion")) else None


def leer_bbxx(texto, referencia):
    """Un parte FM 13 sin su «BBXX»; None si no es de una boya o plataforma o no se entiende."""
    g = texto.split()
    if len(g) < 6 or not es_boya(g[0]) or not re.fullmatch(r"\d{5}", g[1]):
        return None
    if not re.fullmatch(r"99\d{3}", g[2]) or not re.fullmatch(r"[1357]\d{4}", g[3]):
        return None
    dia, hora = int(g[1][:2]), int(g[1][2:4])
    cuadrante = g[3][0]
    parte = {
        "boya": g[0], "hora": _hora(dia, hora, 0, referencia),
        "lat": int(g[2][2:]) / 10 * (-1 if cuadrante in "35" else 1),
        "lon": int(g[3][1:]) / 10 * (-1 if cuadrante in "57" else 1),
    }
    if parte["hora"] is None or abs(parte["lat"]) > 90 or abs(parte["lon"]) > 180:
        return None
    if len(g) > 5:
        _viento(parte, g[5], g[1][4] in "01")
    seccion = 1
    for grupo in g[6:]:
        if seccion == 1 and re.fullmatch(r"222[\d/]{2}", grupo):
            seccion = 2
        elif grupo in ("333", "444", "555") or grupo == "ICE":
            break
        elif not re.fullmatch(r"\d[\d/]{4}", grupo):
            continue
        elif seccion == 1:
            if re.fullmatch(r"1[01]\d{3}", grupo):
                parte["aire"] = _temperatura(grupo)
            elif re.fullmatch(r"4[09]\d{3}", grupo):
                parte["presion"] = _presion(grupo)
            elif re.fullmatch(r"9\d{4}", grupo):  # hora exacta, si no es la de la cabecera
                exacta = _hora(dia, int(grupo[1:3]), int(grupo[3:]), referencia)
                if exacta and abs(exacta - parte["hora"]) <= 3600:
                    parte["hora"] = exacta
        elif re.fullmatch(r"0[0-7]\d{3}", grupo):
            parte["agua"] = int(grupo[2:]) / 10 * (-1 if grupo[1] in "1357" else 1)
        elif re.fullmatch(r"1..\d\d", grupo):
            parte["ola"] = int(grupo[3:]) / 2
            if grupo[1:3].isdigit():
                parte["periodo"] = int(grupo[1:3])
        elif re.fullmatch(r"3\d\d..", grupo) and 1 <= int(grupo[1:3]) <= 36:
            parte["mar_fondo"] = int(grupo[1:3]) * 10
        elif re.fullmatch(r"70\d{3}", grupo):  # la misma ola, con decímetros
            parte["ola"] = int(grupo[2:]) / 10
    return _depurar(parte)


def leer_zzyy(texto, referencia):
    """Un parte FM 18 sin su «ZZYY»; None si no es de una boya o no se entiende."""
    g = texto.split()
    if len(g) < 6 or not es_boya(g[0]) or not re.fullmatch(r"\d{5}", g[1]) or not re.fullmatch(r"\d{4}[\d/]", g[2]):
        return None
    lat, lon = g[3].rstrip("/"), g[4].rstrip("/")
    if not re.fullmatch(r"[1357]\d{3,5}", lat) or not re.fullmatch(r"\d{4,6}", lon):
        return None
    parte = {
        "boya": g[0], "hora": _hora(int(g[1][:2]), int(g[2][:2]), int(g[2][2:4]), referencia),
        "lat": int(lat[1:]) / 10 ** (len(lat) - 3) * (-1 if lat[0] in "35" else 1),
        "lon": int(lon) / 10 ** (len(lon) - 3) * (-1 if lat[0] in "57" else 1),
    }
    if parte["hora"] is None or abs(parte["lat"]) > 90 or abs(parte["lon"]) > 180:
        return None
    seccion = 0
    for grupo in g[5:]:
        if re.fullmatch(r"111[\d/]{2}", grupo) and seccion == 0:
            seccion = 1
        elif re.fullmatch(r"222[\d/]{2}", grupo) and seccion < 2:
            seccion = 2
        elif seccion and re.fullmatch(r"333[\d/]{2}|444", grupo):
            break
        elif seccion == 1:
            if grupo[0] == "0":
                _viento(parte, grupo, g[2][4] in "01/")
            elif re.fullmatch(r"1[01]\d{3}", grupo):
                parte["aire"] = _temperatura(grupo)
            elif re.fullmatch(r"4[09]\d{3}", grupo):
                parte["presion"] = _presion(grupo)
        elif seccion == 2:
            if re.fullmatch(r"0[01]\d{3}", grupo):
                parte["agua"] = _temperatura(grupo)
            elif re.fullmatch(r"1\d{4}", grupo):
                parte["periodo"], parte["ola"] = int(grupo[1:3]), int(grupo[3:]) / 2
            elif re.fullmatch(r"20\d{3}", grupo):
                parte["periodo"] = int(grupo[2:]) / 10
            elif re.fullmatch(r"21\d{3}", grupo):
                parte["ola"] = int(grupo[2:]) / 10
    return _depurar(parte)


def es_boya(codigo):
    """Número de boya de la OMM; los barcos llevan letras."""
    return bool(re.fullmatch(r"[1-7]\d{4}(\d\d)?", codigo)) and (
        CON_PUERTOS_DEL_ESTADO or codigo not in PUERTOS_DEL_ESTADO)


def es_fija(codigo):
    """Las derivantes llevan de la 500 en adelante; sin olas, no interesan."""
    return len(codigo) == 5 and int(codigo[2:]) < 500


def leer_boletin(texto, referencia):
    """Partes de boya de un archivo de la NOAA."""
    partes = []
    # El rótulo va una vez en los BBXX, y en cada parte en los ZZYY. «=» termina cada parte.
    for trozo in re.split(r"\b(?=BBXX\b|ZZYY\b)", texto.replace("\r", "")):
        clave, cuerpo = trozo[:4], trozo[4:]
        if clave not in ("BBXX", "ZZYY"):
            continue
        cuerpo = re.split(r"\n####|\x03", cuerpo)[0]
        for parte in cuerpo.split("="):
            partes.append((leer_bbxx if clave == "BBXX" else leer_zzyy)(parte, referencia))
    return [p for p in partes if p and ("ola" in p or es_fija(p["boya"]))]


# --- Descarga --------------------------------------------------------------------------------

_por_hilo = threading.local()


def pedir(url, **parametros):
    # Son cientos de archivos del mismo servidor: con la conexión abierta cuestan la mitad.
    if not hasattr(_por_hilo, "sesion"):
        _por_hilo.sesion = requests.Session()
    respuesta = _por_hilo.sesion.get(url, headers=CABECERAS, timeout=(10, 60), **parametros)
    respuesta.raise_for_status()
    return respuesta.text


def listar(carpeta, patron, desde):
    """[(ruta, fecha)] de los archivos de esa carpeta modificados a partir de «desde»."""
    archivos = []
    for nombre, dia, mes, anio, hora, minuto in re.findall(
            rf'href="({patron})".*?(\d\d)-([A-Z][a-z]{{2}})-(\d{{4}}) (\d\d):(\d\d)', pedir(NOAA + carpeta)):
        fecha = timegm((int(anio), MESES.index(mes) + 1, int(dia), int(hora), int(minuto), 0))
        if fecha >= desde:
            archivos.append((carpeta + nombre, fecha))
    return archivos


def guardar(con, partes, desde, hasta):
    """Añade los partes. Uno repetido o corregido completa el que había."""
    con.executemany(
        f"INSERT INTO partes VALUES (?,?,?,?{',?' * len(CAMPOS)}) ON CONFLICT DO UPDATE SET "
        + ", ".join(f"{c}=IFNULL(excluded.{c}, {c})" for c in CAMPOS),
        [(p["boya"], p["hora"], p["lat"], p["lon"], *(p.get(c) for c in CAMPOS))
         for p in partes if desde <= p["hora"] <= hasta])


def pedir_ogimet(desde, hasta):
    """Partes de boya guardados por Ogimet entre dos horas. Error si no los da."""
    formato = "%Y%m%d%H%M"
    texto = pedir(OGIMET, params={
        "begin": time.strftime(formato, time.gmtime(desde)), "end": time.strftime(formato, time.gmtime(hasta))})
    partes = [leer_zzyy(linea.split("ZZYY", 1)[1].split("=")[0], hasta) for linea in texto.splitlines() if ",ZZYY " in linea]
    if not partes:
        raise RuntimeError(f"Ogimet no da partes de boyas: {texto[:80]!r}")
    return [p for p in partes if p and ("ola" in p or es_fija(p["boya"]))]


def descargar(ruta, ahora=None):
    """Un ciclo completo. Devuelve cuántos archivos nuevos se han leído; error si la NOAA no responde."""
    ahora = int(ahora or time.time())
    desde = ahora - HORAS_CONSERVA * 3600
    with closing(abrir(ruta)) as con, ThreadPoolExecutor(PETICIONES_A_LA_VEZ) as hilos:
        leidos = dict(con.execute("SELECT ruta, fecha FROM archivos"))
        listas = list(hilos.map(lambda c: listar(*c, desde), CARPETAS))
        # Los más recientes, primero.
        nuevos = sorted((a for lista in listas for a in lista if leidos.get(a[0]) != a[1]), key=lambda a: -a[1])

        def leer(archivo):
            try:
                return archivo, leer_boletin(pedir(NOAA + archivo[0]), archivo[1])
            except requests.RequestException as error:  # se vuelve a intentar en el ciclo siguiente
                registro.warning("Boyas, %s: %s", archivo[0], error)
                return archivo, None

        completo = True
        for archivo, partes in hilos.map(leer, nuevos):
            if partes is None:
                completo = False
                continue
            with con:
                guardar(con, partes, desde, ahora + 1800)
                con.execute("INSERT OR REPLACE INTO archivos VALUES (?,?)", archivo)
        estado = dict(con.execute("SELECT clave, valor FROM estado"))
        with con:
            if ahora - estado.get("descarga", 0) > SEGUNDOS_PARON:
                # Desde la última descarga pueden faltar partes; se anotan por si Ogimet falla ahora.
                estado["hueco"] = max(desde, min(estado.get("hueco", ahora), estado.get("descarga", 0)))
                con.execute("INSERT OR REPLACE INTO estado VALUES ('hueco', ?)", (estado["hueco"],))
            if completo:
                con.execute("INSERT OR REPLACE INTO estado VALUES ('descarga', ?)", (ahora,))
            con.execute("DELETE FROM partes WHERE hora < ?", (desde,))
            con.execute("DELETE FROM archivos WHERE fecha < ?", (desde,))
        if "hueco" in estado:
            try:
                rellenar(con, max(estado["hueco"], desde), ahora)
            except (requests.RequestException, RuntimeError) as error:
                registro.warning("Boyas, horas anteriores: %s", error)
    return len(nuevos)


def rellenar(con, desde, hasta):
    """Pide a Ogimet las horas que faltan, de la más reciente a la más antigua."""
    while hasta > desde:
        inicio = max(desde, hasta - HORAS_POR_PETICION * 3600)
        partes = pedir_ogimet(inicio, hasta)
        with con:
            guardar(con, partes, desde, hasta)
        hasta = inicio
    with con:
        con.execute("DELETE FROM estado WHERE clave='hueco'")
