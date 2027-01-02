"""Estaciones automáticas de Meteocat (red XEMA) en Cataluña: descarga, lectura y dibujo.

Fuente: el portal de datos abiertos de la Generalitat, sin clave. Cada lectura es la media (la
precipitación, la suma) de media hora y el portal la fecha al empezar: la de 12:00 a 12:30 sale
en el paso de las 12:30. La estación que no tiene lectura de esa media hora no sale.
"""

import logging
import os
import sqlite3
import threading
import time
from calendar import timegm
from contextlib import closing
from functools import lru_cache

import pandas as pd
import requests
import streamlit as st

from .aligerado import zoom_visible
from .avisos import publicar
from .boyas import BORDE_PUNTO, RUMBOS, _decimal
from .colores import (
    obtener_color_cambio, obtener_color_humedad, obtener_color_presion, obtener_color_temperatura,
    obtener_color_viento, redondear_viento,
)
from .encuadre import encuadrar, es_movil, margenes_libres, mover_vista
from .estado import PRECIPITACION
from .leyendas import BLOQUES
from .rutas import ruta_base_metar


registro = logging.getLogger("visor_metar.catalunya")

PORTAL = "https://analisi.transparenciacatalunya.cat/resource/"
LECTURAS, ESTACIONES = "nzvn-apee", "yqwd-vj5e"
CABECERAS = {"User-Agent": "visor-meteorologico/1.0"}
FUENTE = "Servei Meteorològic de Catalunya (Meteocat) · Dades obertes de la Generalitat"
NOMBRE_HILO = "catalunya"
SEGUNDOS_ENTRE_DESCARGAS = 600
SEGUNDOS_REINTENTO = 180
HORAS_CONSERVA = 62  # las 36 del mapa, las 24 anteriores para comparar con ayer y margen
HORAS_POR_PETICION = 6
HORAS_REPASO = 4  # las lecturas llegan tarde y se corrigen: se vuelven a leer
MAX_FILAS = 50000
ALTITUD_MAXIMA = 3200

# Código de variable de la XEMA -> campo. El viento se mide a 10, 6 o 2 m según la estación.
CODIGOS = {32: "temp", 33: "humedad", 34: "presion", 35: "lluvia"}
VIENTO = {10: (30, 31, 50), 6: (48, 49, 53), 2: (46, 47, 56)}  # altura: (velocidad, dirección, racha)
CAMPOS = ("minutos", "temp", "humedad", "presion", "lluvia", "viento", "viento_dir", "racha", "altura_viento")
LIMITES = {"temp": (-40, 50), "humedad": (0, 100), "presion": (600, 1080), "lluvia": (0, 200),
           "viento": (0, 90), "viento_dir": (0, 360), "racha": (0, 120)}
NUDOS = 3600 / 1852  # de m/s

CAJA = (0.15, 40.5, 3.35, 42.9)  # oeste, sur, este, norte
PANTALLA_MOVIL = (390, 760)  # hasta que el navegador dice cuánto mide
ACUMULADOS = {"30 min": 0.5, "1 h": 1, "24 h": 24}
ACUMULADO_INICIAL = "24 h"
COLOR_SIN_LLUVIA = [148, 163, 184, 150]
COLOR_SIN_VARIABLE = [203, 213, 225, 215]
# Variable del mapa -> (dato, cómo se nombra). Con las demás, un punto sin dato que abre la tarjeta.
VALORES = {"Temperatura": ("temp", "temperatura"), "Temp 24h": ("cambio", "dato de ayer"),
           "Presión": ("presion", "presión"), "Humedad": ("humedad", "humedad"), "Viento": ("viento", "viento"),
           PRECIPITACION: ("acumulado", "precipitación")}

# --- Tarjeta: el estilo de web/tarjeta.html ----------------------------------------------------

HORAS_EVOLUCION = 36
X0, PASO = 36, 6.45  # dónde empieza la gráfica y cuánto ocupa una hora


def _celda(titulo, campo):
    return f'<div><div style="font-size:9px;font-weight:400;color:#94A3B8;">{titulo}</div>{{{campo}}}</div>'


def _ejes():
    return "".join(
        f'<line x1="{X0}" y1="{y}" x2="{X0 + PASO * HORAS_EVOLUCION}" y2="{y}" stroke="#64748B" stroke-width=".8" opacity=".6" stroke-dasharray="3 3"/>'
        f'<text x="{X0 - 4}" y="{y + 3}" fill="#CBD5E1" font-size="8.5" text-anchor="end">{{qy{n}}}</text>'
        for n, y in enumerate((26, 42, 58))) + "".join(
        f'<text x="{X0 + PASO * h}" y="70" fill="#94A3B8" font-size="8.5" text-anchor="{ancla}">{texto}</text>'
        for h, texto, ancla in ((0, "−36 h", "start"), (9, "−27 h", "middle"), (18, "−18 h", "middle"),
                                (27, "−9 h", "middle"), (36, "Ahora", "end")))


HTML_TARJETA_CATALUNYA = f"""<div style="display:none;display:{{qb}};width:272px;font-family:var(--metar-letra);overflow:hidden;border-radius:9px;">
<div style="background:rgba(23,28,36,0.94);border-bottom:1px solid #2B3442;padding:5px 8px;">
  <div style="display:flex;justify-content:space-between;gap:8px;font-size:10px;line-height:1.2;white-space:nowrap;">
    <span style="color:#FCD34D;font-weight:700;">● Meteocat {{qi}}</span><span style="color:#94A3B8;">{{qh}}</span>
  </div>
  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:2px;">
    <div style="min-width:0;">
      <div style="font-size:12px;font-weight:700;color:#F8FAFC;line-height:1.2;">{{qn}}</div>
      <div style="font-size:10px;line-height:1.2;color:#AAB6C5;margin-top:1px;">{{qd}}</div>
    </div>
    <div style="flex:none;text-align:right;white-space:nowrap;">
      <div style="font-size:22px;font-weight:700;line-height:1;color:#F8FAFC;">{{qt}}</div>
      <div style="font-size:10px;line-height:1.2;color:#AAB6C5;margin-top:1px;">{{qc}}</div>
    </div>
  </div>
</div>
<div style="padding:5px 8px 6px;background:rgba(30,36,46,0.94);">
  <div style="display:flex;justify-content:space-between;gap:6px;font-size:12px;font-weight:700;line-height:1.25;color:#F1F5F9;white-space:nowrap;">
    {_celda("Viento", "qv")}{_celda("Racha", "qg")}{_celda("Humedad", "qu")}{_celda("Presión", "qp")}
  </div>
  <div style="display:flex;justify-content:space-between;gap:6px;border-top:1px solid #2B3442;margin-top:4px;padding-top:4px;font-size:12px;font-weight:700;line-height:1.25;color:#F1F5F9;white-space:nowrap;">
    {_celda("Precipitación 30 min", "q0")}{_celda("En 1 h", "q1")}{_celda("En 24 h", "q2")}
  </div>
  <div style="display:none;display:{{qs}};border-top:1px solid #2B3442;margin-top:5px;padding-top:4px;">
    <div style="display:flex;justify-content:space-between;font-size:9px;line-height:1.2;color:#94A3B8;white-space:nowrap;">
      <span style="font-weight:700;color:#CBD5E1;">{{qe}} · 36 h</span><span>{{qr}}</span>
    </div>
    <svg viewBox="0 22 278 51" style="display:block;width:100%;margin-top:5px;overflow:visible;">
      {_ejes()}
      <g transform="translate({X0} 26) scale({PASO} .32)">
        <path d="{{ql}}" fill="none" stroke="{{qk}}" stroke-width="{{qw}}" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>
        <path d="M{{qx}},-6V104" stroke="#F43F5E" stroke-width="1.6" opacity=".95" vector-effect="non-scaling-stroke" style="display:none;display:{{qq}};"/>
      </g>
    </svg>
  </div>
  <div style="border-top:1px solid #2B3442;margin-top:4px;padding-top:4px;font-size:10px;line-height:1.25;color:#94A3B8;">{{qf}}</div>
</div>
</div>"""


# --- Descarga --------------------------------------------------------------------------------

def ruta_base_catalunya():
    return os.path.join(os.path.dirname(os.path.abspath(ruta_base_metar())), "catalunya.sqlite3")


def abrir(ruta):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    con = sqlite3.connect(ruta, timeout=30)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute(f"CREATE TABLE IF NOT EXISTS lecturas (estacion TEXT, fin INTEGER, {' REAL, '.join(CAMPOS)} REAL,"
                " PRIMARY KEY (estacion, fin)) WITHOUT ROWID")
    con.execute("CREATE TABLE IF NOT EXISTS estaciones (estacion TEXT PRIMARY KEY, lat REAL, lon REAL, altitud REAL,"
                " nombre TEXT, comarca TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS estado (clave TEXT PRIMARY KEY, valor INTEGER)")
    return con


def pedir(conjunto, **consulta):
    respuesta = requests.get(f"{PORTAL}{conjunto}.json", headers=CABECERAS, timeout=(10, 90),
                             params={f"${clave}": valor for clave, valor in consulta.items()})
    respuesta.raise_for_status()
    return respuesta.json()


def _numero(texto):
    try:
        return float(texto)
    except (TypeError, ValueError):
        return None


def leer_estaciones(filas):
    """[(código, lat, lon, altitud, nombre, comarca)]"""
    estaciones = []
    for f in filas:
        lat, lon = _numero(f.get("latitud")), _numero(f.get("longitud"))
        if f.get("codi_estacio") and lat and lon:
            estaciones.append((f["codi_estacio"], lat, lon, _numero(f.get("altitud")),
                               f.get("nom_estacio", ""), f.get("nom_comarca", "")))
    # El portal da la altitud en decímetros, sin decirlo: nada en Cataluña pasa de 3.143 m.
    if any(e[3] and e[3] > ALTITUD_MAXIMA for e in estaciones):
        estaciones = [(*e[:3], None if e[3] is None else e[3] / 10, *e[4:]) for e in estaciones]
    return estaciones


def _segundos(fecha):
    return timegm(time.strptime(fecha[:19], "%Y-%m-%dT%H:%M:%S"))


def leer_lecturas(filas):
    """[(estación, fin, *CAMPOS)]. Un valor imposible no se guarda; el viento, en nudos."""
    juntas = {}
    for f in filas:
        valor = _numero(f.get("valor_lectura"))
        if valor is not None:
            minutos = 60 if f.get("codi_base") == "HO" else 30
            clave = f["codi_estacio"], _segundos(f["data_lectura"]) + minutos * 60, minutos
            juntas.setdefault(clave, {})[int(f["codi_variable"])] = valor
    lecturas = {}
    # Si una estación da la hora y la media hora, queda la media hora (va la última).
    for (estacion, fin, minutos), valores in sorted(juntas.items(), key=lambda par: -par[0][2]):
        datos = {campo: valores[codigo] for codigo, campo in CODIGOS.items() if codigo in valores}
        altura = next((a for a, (velocidad, *_) in VIENTO.items() if velocidad in valores), None)
        if altura:
            datos |= {c: valores[codigo] for c, codigo in zip(("viento", "viento_dir", "racha"), VIENTO[altura]) if codigo in valores}
            datos["altura_viento"] = altura
        datos = {c: v for c, v in datos.items() if c not in LIMITES or LIMITES[c][0] <= v <= LIMITES[c][1]}
        if datos.keys() - {"altura_viento"}:
            for campo in ("viento", "racha"):
                if campo in datos:
                    datos[campo] *= NUDOS
            datos["minutos"] = minutos
            lecturas[estacion, fin] = (estacion, fin, *(datos.get(c) for c in CAMPOS))
    return list(lecturas.values())


def _fecha(segundos):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(segundos))


def pedir_lecturas(desde, hasta):
    codigos = sorted({*CODIGOS, *(c for grupo in VIENTO.values() for c in grupo)})
    filas = pedir(
        LECTURAS, select="codi_estacio,codi_variable,data_lectura,valor_lectura,codi_base",
        where=f"data_lectura >= '{_fecha(desde)}' AND data_lectura < '{_fecha(hasta)}'"
              f" AND codi_variable in ({','.join(repr(str(c)) for c in codigos)})",
        limit=MAX_FILAS)
    if len(filas) >= MAX_FILAS:
        raise RuntimeError("Meteocat: respuesta cortada")
    return leer_lecturas(filas)


def descargar(ruta, ahora=None):
    """Un ciclo: lo que falta, de lo más reciente a lo más antiguo. Devuelve cuántas lecturas se han leído."""
    ahora = int(ahora or time.time())
    limite = ahora - HORAS_CONSERVA * 3600
    total = 0
    with closing(abrir(ruta)) as con:
        estado = dict(con.execute("SELECT clave, valor FROM estado"))
        if ahora - estado.get("estaciones", 0) > 86400:
            estaciones = leer_estaciones(pedir(ESTACIONES, limit=5000))
            with con:
                con.executemany("INSERT OR REPLACE INTO estaciones VALUES (?,?,?,?,?,?)", estaciones)
                con.execute("INSERT OR REPLACE INTO estado VALUES ('estaciones', ?)", (ahora,))
        ultima = con.execute("SELECT MAX(fin) FROM lecturas").fetchone()[0] or 0
        # La primera vez, o si una descarga larga se cortó, todo el periodo.
        desde = max(limite, ultima - HORAS_REPASO * 3600) if estado.get("completa") else limite
        hasta = ahora + 1800
        while hasta > desde:
            inicio = max(desde, hasta - HORAS_POR_PETICION * 3600)
            lecturas = pedir_lecturas(inicio, hasta)
            total += len(lecturas)
            with con:
                con.executemany(f"INSERT OR REPLACE INTO lecturas VALUES (?,?{',?' * len(CAMPOS)})", lecturas)
                con.execute("INSERT OR REPLACE INTO estado VALUES ('descarga', ?)", (int(time.time()),))
            hasta = inicio
        with con:
            con.execute("INSERT OR REPLACE INTO estado VALUES ('completa', 1)")
            con.execute("DELETE FROM lecturas WHERE fin < ?", (limite,))
    return total


def _repetir_descarga(ruta):
    while True:
        try:
            descargar(ruta)
            time.sleep(SEGUNDOS_ENTRE_DESCARGAS)
        except Exception as error:  # el hilo debe seguir vivo pase lo que pase
            registro.warning("No se pudieron descargar los datos de Meteocat: %s", error)
            time.sleep(SEGUNDOS_REINTENTO)


def mantener_catalunya():
    """Descarga las lecturas cada 10 minutos, una sola vez para todas las visitas."""
    if os.environ.get("METAR_SIN_CATALUNYA") or any(h.name == NOMBRE_HILO for h in threading.enumerate()):
        return
    threading.Thread(target=_repetir_descarga, args=(ruta_base_catalunya(),), name=NOMBRE_HILO, daemon=True).start()


# --- Lectura ---------------------------------------------------------------------------------

def _abrir_lectura():
    return closing(sqlite3.connect(f"file:{ruta_base_catalunya()}?mode=ro", uri=True, timeout=10))


@lru_cache(maxsize=1)
def leer_base(ruta, descarga):
    """({código: datos fijos}, {código: {fin: lectura}}). ruta y descarga: para releer cuando cambian."""
    with _abrir_lectura() as con:
        estaciones = {f[0]: dict(zip(("lat", "lon", "altitud", "nombre", "comarca"), f[1:]))
                      for f in con.execute("SELECT * FROM estaciones")}
        series = {}
        for estacion, fin, *valores in con.execute("SELECT * FROM lecturas"):
            if estacion in estaciones:
                series.setdefault(estacion, {})[fin] = dict(zip(CAMPOS, valores))
    for estacion, serie in series.items():
        for lectura in serie.values():
            lectura["presion_medida"] = lectura["presion"]
            lectura["presion"] = presion_nivel_mar(lectura["presion"], estaciones[estacion]["altitud"])
    return estaciones, series


def presion_nivel_mar(presion, altitud):
    """QNH, como en los METAR: la presión medida, llevada al nivel del mar con la atmósfera estándar."""
    if presion is None or altitud is None:
        return None
    return (presion ** 0.190284 + 8.417286e-5 * altitud) ** (1 / 0.190284)


def acumular(serie, fin, horas):
    """Milímetros caídos en las horas anteriores, o None si falta alguna lectura."""
    minutos = total = 0
    desde = fin - horas * 3600
    momento = fin
    while momento > desde:
        lectura = serie.get(momento)
        if not lectura or lectura["lluvia"] is None:
            return None
        total += lectura["lluvia"]
        minutos += lectura["minutos"]
        momento -= int(lectura["minutos"]) * 60
    return round(total, 1) if minutos == horas * 60 else None


def reunir(hora, estaciones, series):
    """Una ficha por estación con lectura de esa hora: lo medido, el cambio con ayer y los acumulados."""
    fichas = []
    for codigo, serie in series.items():
        lectura = serie.get(hora)
        if lectura:
            ayer = serie.get(hora - 86400, {}).get("temp")
            fichas.append({
                "codigo": codigo, "fin": hora, **estaciones[codigo], **lectura,
                "cambio": None if ayer is None or lectura["temp"] is None else round(lectura["temp"] - ayer, 1),
                **{f"lluvia_{h}": acumular(serie, hora, h) for h in ACUMULADOS.values()},
            })
    return fichas


# --- Dibujo ----------------------------------------------------------------------------------

def color_lluvia(mm):
    if mm <= 0:
        return COLOR_SIN_LLUVIA
    desde = (0, 1, 5, 15, 30, 60)
    color = BLOQUES[PRECIPITACION][2][sum(mm >= d for d in desde) - 1][0]
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)] + [235]


def _con_signo(valor):
    return f"{valor:+.1f}".replace(".", ",").replace("-", "−")


def _mm(valor):
    return "—" if valor is None else f"{_decimal(valor)} mm"


def ficha(f):
    """Campos de HTML_TARJETA_CATALUNYA. Lo que la estación no mide lleva una raya."""
    inicio = f["fin"] - f["minutos"] * 60
    campos = {
        "e": "none", "r": "no", "qb": "block",  # solo se ve esta parte de la plantilla (mapa.py)
        "qi": f["codigo"], "qn": f["nombre"],
        "qh": f"{pd.Timestamp(inicio, unit='s'):%d/%m · %H:%M}–{pd.Timestamp(f['fin'], unit='s'):%H:%M} UTC",
        "qd": " · ".join(([f["comarca"]] if f["comarca"] else []) + ([f"{f['altitud']:.0f} m"] if f["altitud"] is not None else [])),
        "qt": "—" if f["temp"] is None else f"{_decimal(f['temp'])}°",
        "qc": "" if f["cambio"] is None else f"{_con_signo(f['cambio'])}° / 24 h",
        "qu": "—" if f["humedad"] is None else f"{f['humedad']:.0f} %",
        "qp": "—" if f["presion"] is None else f"{f['presion']:.0f} hPa",
        "qv": "—", "qg": "—" if f["racha"] is None else f"{redondear_viento(f['racha'])} kt",
        "q0": _mm(f["lluvia_0.5"]), "q1": _mm(f["lluvia_1"]), "q2": _mm(f["lluvia_24"]),
        "qf": "Servei Meteorològic de Catalunya",
    }
    if f["presion"] is not None:  # la del mapa es calculada; la que da Meteocat, también a la vista
        campos["qf"] += f" · Presión medida: {_decimal(f['presion_medida'])} hPa"
    if f["viento"] is not None:
        nudos = redondear_viento(f["viento"])
        rumbo = f"{RUMBOS[round(f['viento_dir'] / 22.5) % 16]} " if f["viento_dir"] is not None and nudos else ""
        campos["qv"] = f"{rumbo}{nudos} kt" if nudos else "Calma"
        if f["altura_viento"] and f["altura_viento"] < 10:
            campos["qf"] += f" · Viento a {f['altura_viento']:.0f} m"
    return campos


def crear_evolucion(serie, variable, ahora, hora):
    """Campos de la gráfica: la variable elegida, o la temperatura; la precipitación, en barras de una hora."""
    campo, nombre, unidad = {
        "Presión": ("presion", "Presión", "hPa"), "Humedad": ("humedad", "Humedad", "%"),
        "Viento": ("viento", "Viento", "kt"), PRECIPITACION: ("lluvia", "Precipitación por hora", "mm"),
    }.get(variable, ("temp", "Temperatura", "°C"))
    inicio, lluvia = ahora - HORAS_EVOLUCION * 3600, campo == "lluvia"
    if lluvia:
        puntos = [(t, acumular(serie, t, 1)) for t in range(inicio + 3600, ahora + 1, 3600)]
    else:
        puntos = [(t, serie[t][campo]) for t in sorted(serie) if inicio <= t <= ahora]
    puntos = [(t, v) for t, v in puntos if v is not None]
    if not puntos:
        return {}
    minimo, maximo = min(v for _, v in puntos), max(v for _, v in puntos)
    abajo = 0 if lluvia else int(minimo // 1)
    arriba = max(int(-(-maximo // 1)), abajo + 1)
    trazo, anterior = [], None
    for t, v in puntos:
        x, y = f"{(t - inicio) / 3600:g}", round((arriba - v) / (arriba - abajo) * 100)
        if lluvia:
            if v > 0:
                trazo.append(f"M{(t - inicio) / 3600 - 0.5:g},100V{y}")
        else:  # sin una lectura no se une: la línea se corta. «h0» deja un punto
            trazo.append(f"L{x},{y}" if anterior and t - anterior <= serie[t]["minutos"] * 60 else f"M{x},{y}h0")
        anterior = t
    texto = (lambda v: f"{v:.0f}") if unidad in ("hPa", "%", "kt") else _decimal
    mitad = (arriba + abajo) / 2
    campos = {
        "qs": "block", "qe": nombre, "ql": "".join(trazo) or "M0,0", "qk": "#38BDF8" if lluvia else "#FBBF24", "qw": 4 if lluvia else 2,
        "qr": f"total {_decimal(sum(v for _, v in puntos))} mm" if lluvia else f"mín {texto(minimo)} · máx {texto(maximo)} {unidad}",
        "qy0": str(arriba), "qy1": _decimal(mitad) if mitad % 1 else f"{mitad:.0f}", "qy2": str(abajo),
    }
    if inicio <= hora <= ahora:
        campos |= {"qx": f"{(hora - inicio) / 3600:g}", "qq": "block"}
    return campos


def crear_puntos(fichas, variable, hueco, evoluciones, horas=24):
    """Filas de las capas de boyas.crear_capas_valores. fichas: las que tienen el dato de la variable."""
    if not fichas:
        return []
    lluvia = variable == PRECIPITACION
    # Al alejar quedan las estaciones donde más ha llovido.
    desde = zoom_visible([f["lon"] for f in fichas], [f["lat"] for f in fichas],
                         [f[f"lluvia_{horas}"] if lluvia else 0 for f in fichas], [f["codigo"] for f in fichas],
                         zoom_minimo=2, zoom_maximo=20, **hueco)
    filas = []
    for f, zoom in zip(fichas, desde):
        fila = {"p": [round(f["lon"], 4), round(f["lat"], 4)], "b": -1, "f": 99, "d": round(float(zoom), 2),
                "s": BORDE_PUNTO, "h": 1, "g": 0, "l": 0, **ficha(f), **evoluciones.get(f["codigo"], {})}
        if variable == "Viento":
            nudos = redondear_viento(f["viento"])
            fila |= {"u": obtener_color_viento(nudos), "w": str(nudos)}
            if nudos == 0:  # el aro blanco de la calma
                fila |= {"u": [0, 0, 0, 0], "w": "", "s": [245, 245, 245, 255], "h": 2}
            elif f["viento_dir"] is not None:
                fila |= {"g": -((round(f["viento_dir"]) + 180) % 360), "l": 35000 + 500 * min(nudos, 50)}
        elif lluvia:
            mm = f[f"lluvia_{horas}"]
            fila |= {"u": color_lluvia(mm), "w": "0" if not mm else _decimal(mm) if mm < 10 else f"{mm:.0f}"}
        elif variable == "Temperatura":
            fila |= {"u": obtener_color_temperatura(f["temp"]), "w": f"{round(f['temp'])}°"}
        elif variable == "Temp 24h":
            fila |= {"u": obtener_color_cambio(f["cambio"]), "w": f"{round(f['cambio']):+d}°".replace("+0", "0")}
        elif variable == "Presión":
            fila |= {"u": obtener_color_presion(f["presion"]), "w": f"{f['presion']:.0f}"}
        elif variable == "Humedad":
            fila |= {"u": obtener_color_humedad(f["humedad"]), "w": f"{f['humedad']:.0f}"}
        else:
            fila |= {"u": COLOR_SIN_VARIABLE, "w": ""}
        filas.append(fila)
    return filas


@st.cache_data(max_entries=80, show_spinner=False)
def preparar_dibujo(hora, descarga, variable, etiquetas, horas):
    """(dirección del archivo que pide el navegador o None, estaciones, con dato). descarga: cambia con cada una."""
    from .mapa import hueco_estaciones
    estaciones, series = leer_base(ruta_base_catalunya(), descarga)
    fichas = reunir(hora, estaciones, series)
    if variable == PRECIPITACION:
        con_dato = [f for f in fichas if f[f"lluvia_{horas}"] is not None]
    elif variable in VALORES:
        con_dato = [f for f in fichas if f[VALORES[variable][0]] is not None]
    else:
        con_dato = fichas
    ahora = int(time.time()) // 1800 * 1800
    evoluciones = {f["codigo"]: crear_evolucion(series[f["codigo"]], variable, ahora, hora) for f in con_dato}
    filas = crear_puntos(con_dato, variable, hueco_estaciones(variable, etiquetas), evoluciones, horas)
    return (publicar(filas) if filas else None), len(fichas), len(con_dato)


def _segundos_mapa(tiempo):
    return int(pd.Timestamp(tiempo, tz="UTC").timestamp()) // 1800 * 1800


def ultima_lectura():
    """Última media hora con al menos la mitad de estaciones que la que más tiene, o None."""
    try:
        with _abrir_lectura() as con:
            cuentas = con.execute("SELECT fin, COUNT(*) FROM lecturas GROUP BY fin ORDER BY fin DESC LIMIT 48").fetchall()
    except sqlite3.Error:
        return None
    return next((fin for fin, n in cuentas if n >= max(c for _, c in cuentas) / 2), None)


def al_encender():
    """Encender la capa lleva el mapa a Cataluña y, si la hora elegida aún no ha llegado, a la última que hay."""
    estado = st.session_state
    if not estado.get("mostrar_catalunya_mapa"):
        return
    pantalla = estado.get("pantalla_mapa") or (PANTALLA_MOVIL if es_movil() else None)
    mover_vista(*encuadrar(CAJA, pantalla, margenes=margenes_libres(estado.get("panel_tapa", 0), pantalla)))
    ultima = ultima_lectura()
    if ultima and estado.get("selected_time") and _segundos_mapa(estado["selected_time"]) > ultima:
        estado["hora_pedida"] = ultima


def obtener_catalunya(tiempo, variable, etiquetas=False):
    """(dirección o None, mensaje). Un fallo no afecta al resto del visor."""
    if not st.session_state.get("mostrar_catalunya_mapa"):
        return None, ""
    esperar = "Descargando las estaciones de Meteocat. Espera un minuto y cambia de hora."
    hora = _segundos_mapa(tiempo)
    horas = ACUMULADOS[st.session_state.get("acumulado_catalunya") or ACUMULADO_INICIAL]
    if not os.path.isfile(ruta_base_catalunya()):
        return None, esperar
    try:
        with _abrir_lectura() as con:
            descarga = con.execute("SELECT MAX(valor) FROM estado WHERE clave='descarga'").fetchone()[0]
        if not descarga:
            return None, esperar
        direccion, total, con_dato = preparar_dibujo(hora, descarga, variable, bool(etiquetas), horas)
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError):
        registro.warning("No se pudieron leer los datos de Meteocat", exc_info=True)
        return None, "Error al leer los datos de Meteocat"
    st.session_state["descarga_catalunya"] = descarga
    texto = f"{pd.Timestamp(hora, unit='s'):%H:%M} UTC"
    ultima = ultima_lectura()
    if not total:
        if ultima and hora > ultima:
            return None, f"{texto} · aún no han llegado; retrocede a las {pd.Timestamp(ultima, unit='s'):%H:%M}"
        return None, f"{texto} · sin datos de Meteocat"
    if variable not in VALORES:
        return direccion, f"{texto} · {total} estaciones. No miden el tiempo ni la visibilidad: elige otra variable."
    return direccion, f"{texto} · {con_dato} de {total} estaciones con {VALORES[variable][1]}" + (
        " · siguen llegando" if ultima and hora > ultima else "")
