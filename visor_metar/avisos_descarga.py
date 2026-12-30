"""Descarga de los avisos oficiales de tiempo adverso.

Lo lanza avisos.py cada 10 minutos en un proceso aparte, para que el mapa no lo note:

    python -m visor_metar.avisos_descarga ruta/avisos.sqlite3

Fuente principal: Severe Weather Information Centre de la OMM, que reúne los avisos de los
servicios meteorológicos nacionales de todo el mundo. Reserva, solo para Europa: MeteoAlarm,
que se usa cuando la OMM lleva un rato sin responder.

Se guardan en su propia base, sin tocar la de los METAR. Los textos no se modifican.
"""

import json
import logging
import os
import re
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import requests


registro = logging.getLogger("visor_metar.avisos")

CABECERAS = {"User-Agent": "visor-metar/1.0"}
URL_OMM = "https://severeweather.wmo.int"
URL_CAPA = URL_OMM + "/f/wfs"
URL_LISTA = URL_OMM + "/v2/json/wmo_all.json"
URL_ACTIVIDAD = URL_OMM + "/json/last24hrsCAP.json"
URL_METEOALARM = "https://feeds.meteoalarm.org/feeds/meteoalarm-legacy-atom-"

MAX_AVISOS = 20_000
AVISOS_POR_PETICION = 30
PETICIONES_A_LA_VEZ = 4
# Las horas de la capa de la OMM llegan retrasadas 8 h. En cada descarga se comprueba con la
# lista de avisos de la propia OMM, que sí va en UTC.
DESFASE_SUPUESTO = 8 * 3600
MINIMO_PARA_CALIBRAR = 20
SEGUNDOS_HASTA_RESERVA = 1500  # sin la OMM durante este tiempo, entra MeteoAlarm
SEGUNDOS_HUECO = 3600  # un silencio mayor es un hueco: de ese rato no se sabe nada
SEGUNDOS_CONSERVA = 48 * 3600
# Forma de las zonas: tolerancia en grados al simplificar y decimales, según lo lejos que se mire.
DETALLES = {"mundo": (0.12, 2), "lejos": (0.03, 2), "cerca": (0.004, 3)}

PAISES_METEOALARM = {
    "AD": "andorra", "AT": "austria", "BA": "bosnia-herzegovina", "BE": "belgium", "BG": "bulgaria",
    "CH": "switzerland", "CY": "cyprus", "CZ": "czechia", "DE": "germany", "DK": "denmark",
    "EE": "estonia", "ES": "spain", "FI": "finland", "FR": "france", "GB": "united-kingdom",
    "GR": "greece", "HR": "croatia", "HU": "hungary", "IE": "ireland", "IL": "israel",
    "IS": "iceland", "IT": "italy", "LT": "lithuania", "LU": "luxembourg", "LV": "latvia",
    "MD": "moldova", "ME": "montenegro", "MK": "republic-of-north-macedonia", "MT": "malta",
    "NL": "netherlands", "NO": "norway", "PL": "poland", "PT": "portugal", "RO": "romania",
    "RS": "serbia", "SE": "sweden", "SI": "slovenia", "SK": "slovakia", "UA": "ukraine",
}
NIVELES_CAP = {"Moderate": 2, "Severe": 3, "Extreme": 4}
ATOM = "{http://www.w3.org/2005/Atom}"
CAP = "{urn:oasis:names:tc:emergency:cap:1.2}"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS avisos (
    fuente TEXT, id TEXT, servicio TEXT, nivel INTEGER, tipo TEXT, zona TEXT,
    enviado INTEGER, inicio INTEGER, fin INTEGER, retirado INTEGER,
    oeste REAL, sur REAL, este REAL, norte REAL, mundo TEXT, lejos TEXT, cerca TEXT
);
CREATE INDEX IF NOT EXISTS avisos_id ON avisos (fuente, id);
CREATE TABLE IF NOT EXISTS cobertura (fuente TEXT, inicio INTEGER, fin INTEGER);
CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor TEXT);
"""


def abrir(ruta):
    Path(ruta).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(ruta, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(ESQUEMA)
    return con


def pedir(url, **parametros):
    respuesta = requests.get(url, params=parametros or None, headers=CABECERAS, timeout=(10, 60))
    respuesta.raise_for_status()
    return respuesta


def segundos(texto):
    """Fecha ISO a segundos UTC; None si falta."""
    if not texto:
        return None
    fecha = datetime.fromisoformat(texto.strip().replace("Z", "+00:00"))
    return int((fecha if fecha.tzinfo else fecha.replace(tzinfo=timezone.utc)).timestamp())


# --- Zonas -----------------------------------------------------------------------------------

def _area(anillo):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(anillo, anillo[1:]))) / 2


def simplificar_anillo(anillo, tolerancia, decimales):
    """Douglas-Peucker sobre un anillo cerrado, tras quitar los puntos que caen en la misma celda."""
    celda = tolerancia / 2
    puntos, ultima = [], None
    for x, y, *_ in anillo:
        actual = (round(x / celda), round(y / celda))
        if actual != ultima:
            puntos.append((x, y))
            ultima = actual
    if len(puntos) < 4:
        return []
    puntos[-1] = puntos[0]
    lejano = max(range(len(puntos)), key=lambda i: (puntos[i][0] - puntos[0][0]) ** 2 + (puntos[i][1] - puntos[0][1]) ** 2)
    guardar = {0, lejano, len(puntos) - 1}
    pendientes = [(0, lejano), (lejano, len(puntos) - 1)]
    while pendientes:
        a, b = pendientes.pop()
        if b - a < 2:
            continue
        (ax, ay), (bx, by) = puntos[a], puntos[b]
        dx, dy = bx - ax, by - ay
        largo = (dx * dx + dy * dy) ** 0.5
        mayor, corte = -1.0, a
        for i in range(a + 1, b):
            x, y = puntos[i]
            distancia = (abs(dx * (y - ay) - dy * (x - ax)) / largo if largo
                         else ((x - ax) ** 2 + (y - ay) ** 2) ** 0.5)
            if distancia > mayor:
                mayor, corte = distancia, i
        if mayor > tolerancia:
            guardar.add(corte)
            pendientes += [(a, corte), (corte, b)]
    limpio = [[round(puntos[i][0], decimales), round(puntos[i][1], decimales)] for i in sorted(guardar)]
    return limpio if len(limpio) >= 4 else []


def simplificar(poligonos, tolerancia, decimales):
    """Multipolígono ligero: sin islotes que no se verían, pero siempre queda la parte mayor."""
    poligonos = sorted((p for p in poligonos if p and len(p[0]) >= 4), key=lambda p: -_area(p[0]))
    salida = []
    for poligono in poligonos:
        if salida and _area(poligono[0]) < 4 * tolerancia ** 2:
            break
        exterior = simplificar_anillo(poligono[0], tolerancia, decimales)
        if not exterior:
            if salida:
                continue
            # Zona menor que la tolerancia: se dibuja tal cual.
            exterior = [[round(x, 3), round(y, 3)] for x, y, *_ in poligono[0]]
        huecos = [
            h for h in (simplificar_anillo(h, tolerancia, decimales) for h in poligono[1:]
                        if _area(h) > 4 * tolerancia ** 2) if h
        ]
        salida.append([exterior, *huecos])
    return salida


def poligonos_de(geometria):
    if not geometria:
        return []
    if geometria["type"] == "Polygon":
        return [geometria["coordinates"]]
    if geometria["type"] == "MultiPolygon":
        return geometria["coordinates"]
    return [p for g in geometria.get("geometries", []) for p in poligonos_de(g)]


def fila(fuente, ident, servicio, nivel, tipo, zona, enviado, inicio, fin, poligonos):
    """Fila de la tabla avisos, o None si no hay nada que dibujar."""
    formas = {k: simplificar(poligonos, *v) for k, v in DETALLES.items()}
    if not formas["cerca"]:
        return None
    xs = [x for p in formas["cerca"] for x, _ in p[0]]
    ys = [y for p in formas["cerca"] for _, y in p[0]]
    return (
        fuente, ident, servicio, nivel, (tipo or "").strip(), (zona or "").strip(), enviado, inicio, fin, None,
        min(xs), min(ys), max(xs), max(ys),
        *(json.dumps(formas[k], separators=(",", ":")) for k in DETALLES),
    )


# --- OMM -------------------------------------------------------------------------------------

def pedir_capa(filtro, campos=None):
    datos = pedir(
        URL_CAPA, request="GetFeature", version="1.1.0", typeName="local_postgis:postgis_geojsons",
        outputFormat="json", maxFeatures=MAX_AVISOS, cql_filter=filtro,
        **({"propertyName": campos} if campos else {}),
    ).json()
    return datos["features"]


def calcular_desfase(avisos, lista):
    """Segundos que hay que sumar a las horas de la capa.

    Empareja los avisos que en la capa y en la lista son únicos por servicio y zona. None si no
    hay bastantes para saberlo; error si no se ponen de acuerdo.
    """
    def unicos(pares):
        cuenta = Counter(clave for clave, _ in pares)
        return {clave: hora for clave, hora in pares if cuenta[clave] == 1 and clave[1] and hora is not None}

    en_capa = unicos([((p["capurl"].split("/")[0], (p.get("areadesc") or "")[:60]), segundos(p.get("sent")))
                      for p in avisos])
    en_lista = unicos([((str(i.get("capURL") or i.get("url") or "").split("/")[0], (i.get("areaDesc") or "")[:60]),
                        segundos(i.get("sent"))) for i in lista])
    cuartos = Counter(round((en_lista[k] - en_capa[k]) / 900) for k in en_capa.keys() & en_lista.keys())
    total = sum(cuartos.values())
    if total < MINIMO_PARA_CALIBRAR:
        return None
    valor, votos = cuartos.most_common(1)[0]
    if votos < total / 2:
        raise RuntimeError(f"las horas de la OMM no cuadran con su lista ({votos} de {total})")
    return valor * 900


def quitar_traducciones(avisos):
    """Un aviso puede venir en varios idiomas: queda el español o, si no, el primero."""
    por_zona = {}
    for aviso in avisos:
        p = aviso["properties"]
        clave = (p["capurl"], p.get("areadesc"), p.get("onset"), p.get("expires"), p["s"],
                 tuple(aviso.get("bbox") or ()))
        previo = por_zona.get(clave)
        if previo is None or (str(p.get("event")).startswith("Aviso")
                              and not str(previo["properties"].get("event")).startswith("Aviso")):
            por_zona[clave] = aviso
    return list(por_zona.values())


def descargar_omm(con, ahora):
    """Actualiza los avisos de la OMM; solo pide la forma de los que aún no tiene."""
    base = "row_type NOT IN ('POINT','BOUNDARY') AND s IN (2,3,4)"
    avisos = [f["properties"] for f in pedir_capa(base, "capurl,s,sent,areadesc") if f["properties"].get("capurl")]
    if len(avisos) >= MAX_AVISOS:
        raise RuntimeError("la lista de la OMM llega cortada")
    vigentes = {p["capurl"] for p in avisos}
    previos = con.execute(
        "SELECT COUNT(DISTINCT id) FROM avisos WHERE fuente='omm' AND retirado IS NULL AND (fin IS NULL OR fin>?)",
        (ahora,)).fetchone()[0]
    if len(vigentes) < max(1, previos * 0.3):
        raise RuntimeError(f"la OMM solo da {len(vigentes)} avisos y había {previos}")

    try:
        desfase = calcular_desfase(avisos, pedir(URL_LISTA).json()["items"])
    except (requests.RequestException, ValueError, KeyError, TypeError):
        registro.warning("Sin la lista de la OMM para comprobar las horas", exc_info=True)
        desfase = None
    anterior = con.execute("SELECT valor FROM estado WHERE clave='desfase'").fetchone()
    if desfase is None:
        desfase = int(anterior[0]) if anterior else DESFASE_SUPUESTO
    elif anterior and int(anterior[0]) != desfase:
        with con:  # las horas guardadas eran de otra hora: se vuelven a pedir
            con.execute("DELETE FROM avisos WHERE fuente='omm'")

    guardados = {i for i, in con.execute("SELECT DISTINCT id FROM avisos WHERE fuente='omm'")}
    vacios = json.loads((con.execute("SELECT valor FROM estado WHERE clave='sin_forma'").fetchone() or ["[]"])[0])
    vacios = set(vacios) & vigentes
    nuevos = sorted(vigentes - guardados - vacios, reverse=True)

    def pedir_formas(ids):
        lista = ",".join("'" + i.replace("'", "''") + "'" for i in ids)
        try:
            return ids, pedir_capa(f"{base} AND capurl IN ({lista})")
        except (requests.RequestException, ValueError, KeyError) as error:
            registro.warning("Faltan %s avisos: %s", len(ids), error)
            return ids, None

    faltan = 0
    grupos = [nuevos[i:i + AVISOS_POR_PETICION] for i in range(0, len(nuevos), AVISOS_POR_PETICION)]
    mover = lambda t: None if segundos(t) is None else segundos(t) + desfase  # noqa: E731
    with ThreadPoolExecutor(PETICIONES_A_LA_VEZ) as hilos:
        for ids, formas in hilos.map(pedir_formas, grupos):
            if formas is None:
                faltan += len(ids)
                continue
            filas = []
            for f in quitar_traducciones(formas):
                p = f["properties"]
                filas.append(fila(
                    "omm", p["capurl"], p["capurl"].split("/")[0], int(p["s"]), p.get("event"), p.get("areadesc"),
                    mover(p.get("sent")), mover(p.get("onset") or p.get("effective") or p.get("sent")),
                    mover(p.get("expires")), poligonos_de(f["geometry"]),
                ))
            filas = [x for x in filas if x]
            vacios |= set(ids) - {x[1] for x in filas}
            with con:
                con.executemany(f"INSERT INTO avisos VALUES ({','.join('?' * 17)})", filas)
    try:
        activos = {s[:2].upper() for s in pedir(URL_ACTIVIDAD).json()["thirtyDays"]}
    except (requests.RequestException, ValueError, KeyError, TypeError):
        activos = set(json.loads((con.execute("SELECT valor FROM estado WHERE clave='paises_omm'").fetchone() or ["[]"])[0]))
    activos |= {v[:2].upper() for v in vigentes if re.match(r"[a-z]{2}-", v)}
    paises = sorted({"GB" if p == "UK" else p for p in activos})
    cerrar_ciclo(con, "omm", vigentes, ahora, paises, desfase=desfase, faltan=faltan, sin_forma=json.dumps(sorted(vacios)))
    return len(vigentes), len(nuevos), faltan


# --- MeteoAlarm ------------------------------------------------------------------------------

def leer_atom(texto, zonas):
    """[(id, nivel, tipo, zona, enviado, inicio, fin, polígonos)] de un canal de MeteoAlarm."""
    salida = []
    for entrada in ET.fromstring(texto).iter(ATOM + "entry"):
        dato = lambda n: (entrada.findtext(CAP + n) or "").strip()  # noqa: E731,B023
        nivel = NIVELES_CAP.get(dato("severity"))
        if nivel is None or dato("message_type") == "Cancel" or dato("status") not in ("Actual", ""):
            continue
        poligonos = []
        for nodo in entrada.iter(CAP + "polygon"):
            anillo = [[float(v) for v in reversed(par.split(","))] for par in (nodo.text or "").split()]
            if len(anillo) >= 3:
                poligonos.append([anillo if anillo[0] == anillo[-1] else anillo + anillo[:1]])
        if not poligonos:
            codigos = {m for e in entrada.iter(ATOM + "link")
                       for m in re.findall(r"EMMA_ID:(\w+)", e.get("href") or "")}
            codigos |= {(v.text or "").strip() for v in entrada.iter(ATOM + "value")}  # así, sin «cap:»
            poligonos = [[anillo] for c in sorted(codigos) for anillo in zonas.get(c, [])]
        if not poligonos:
            registro.warning("MeteoAlarm: zona sin forma, %s", dato("areaDesc"))
        else:
            salida.append((
                entrada.findtext(ATOM + "id"), nivel, dato("event"), dato("areaDesc"), segundos(dato("sent")),
                segundos(dato("onset") or dato("effective") or dato("sent")), segundos(dato("expires")), poligonos,
            ))
    return salida


def descargar_meteoalarm(con, ahora):
    zonas = json.loads((Path(__file__).parent / "web" / "zonas_meteoalarm.json").read_text(encoding="utf-8"))

    def pedir_pais(par):
        pais, nombre = par
        try:
            return pais, leer_atom(pedir(URL_METEOALARM + nombre).content, zonas)
        except (requests.RequestException, ET.ParseError, ValueError) as error:
            registro.warning("MeteoAlarm, %s: %s", nombre, error)
            return pais, None

    with ThreadPoolExecutor(PETICIONES_A_LA_VEZ) as hilos:
        canales = [(p, a) for p, a in hilos.map(pedir_pais, PAISES_METEOALARM.items()) if a is not None]
    if not canales:
        raise RuntimeError("MeteoAlarm no responde")
    guardados = {i for i, in con.execute("SELECT DISTINCT id FROM avisos WHERE fuente='meteoalarm'")}
    filas = [
        fila("meteoalarm", a[0], f"{pais.lower()}-meteoalarm", *a[1:])
        for pais, avisos in canales for a in avisos if a[0] not in guardados
    ]
    with con:
        con.executemany(f"INSERT INTO avisos VALUES ({','.join('?' * 17)})", [f for f in filas if f])
    vigentes = {a[0] for _, avisos in canales for a in avisos}
    cerrar_ciclo(con, "meteoalarm", vigentes, ahora, sorted(p for p, _ in canales))
    return len(vigentes), len(filas), len(PAISES_METEOALARM) - len(canales)


# --- Común -----------------------------------------------------------------------------------

def cerrar_ciclo(con, fuente, vigentes, ahora, paises, **estado):
    """Marca los retirados, amplía la cobertura y borra lo antiguo, todo junto."""
    with con:
        con.execute("CREATE TEMP TABLE IF NOT EXISTS ahora_hay (id TEXT PRIMARY KEY)")
        con.execute("DELETE FROM ahora_hay")
        con.executemany("INSERT OR IGNORE INTO ahora_hay VALUES (?)", [(i,) for i in vigentes])
        con.execute(
            "UPDATE avisos SET retirado=? WHERE fuente=? AND retirado IS NULL AND (fin IS NULL OR fin>?)"
            " AND id NOT IN (SELECT id FROM ahora_hay)", (ahora, fuente, ahora))
        con.execute("UPDATE avisos SET retirado=NULL WHERE fuente=? AND retirado IS NOT NULL"
                    " AND id IN (SELECT id FROM ahora_hay)", (fuente,))
        previo = con.execute(
            "SELECT rowid, fin FROM cobertura WHERE fuente=? ORDER BY fin DESC LIMIT 1", (fuente,)).fetchone()
        if previo and ahora - previo[1] <= SEGUNDOS_HUECO:
            con.execute("UPDATE cobertura SET fin=? WHERE rowid=?", (ahora, previo[0]))
        else:
            # La lista trae lo que sigue en vigor: vale también para la última hora del mapa.
            con.execute("INSERT INTO cobertura VALUES (?,?,?)", (fuente, ahora - SEGUNDOS_HUECO, ahora))
        limite = ahora - SEGUNDOS_CONSERVA
        con.execute("DELETE FROM avisos WHERE MIN(IFNULL(fin, 9e12), IFNULL(retirado, 9e12)) < ?", (limite,))
        con.execute("DELETE FROM cobertura WHERE fin < ?", (limite,))
        estado[f"paises_{fuente}"] = json.dumps(paises)
        con.executemany("INSERT OR REPLACE INTO estado VALUES (?,?)", [(k, str(v)) for k, v in estado.items()])


def descargar(ruta, ahora=None):
    """Un ciclo completo. Devuelve la fuente que ha respondido; error si no responde ninguna."""
    ahora = int(ahora or time.time())
    inicio = time.perf_counter()
    with closing(abrir(ruta)) as con:
        try:
            fuente, cuenta = "omm", descargar_omm(con, ahora)
        except (requests.RequestException, ValueError, KeyError, TypeError, RuntimeError) as error:
            registro.warning("OMM no disponible: %s", error)
            ultimo = con.execute("SELECT MAX(fin) FROM cobertura WHERE fuente='omm'").fetchone()[0]
            if ultimo and ahora - ultimo < SEGUNDOS_HASTA_RESERVA:
                raise
            fuente, cuenta = "meteoalarm", descargar_meteoalarm(con, ahora)
    registro.warning("Avisos (%s): en lista=%s nuevos=%s sin leer=%s en %.1f s", fuente, *cuenta,
                     time.perf_counter() - inicio)
    return fuente


if __name__ == "__main__":
    logging.basicConfig(format="%(asctime)s | %(message)s", level=logging.WARNING)
    try:
        descargar(sys.argv[1] if len(sys.argv) > 1 else os.path.join("metar_datos", "avisos.sqlite3"))
    except Exception as fallo:  # el proceso termina aquí: basta con dejarlo escrito
        registro.error("Avisos sin actualizar: %s", fallo)
        sys.exit(1)
