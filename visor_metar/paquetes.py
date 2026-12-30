"""Mapa rápido: archivos con los datos de cada hora, que el navegador descarga directamente.

Un proceso aparte lee la base una vez para todas las visitas y deja, en la carpeta que ya sirve
Streamlit, un archivo comprimido por hora y variable (todo el mundo), otro con las tarjetas de
esa hora, otro con sus rayos y las curvas de 36 h por celdas. web/estaciones.js los dibuja.
El nombre de cada archivo sale de su contenido: lo que no cambia no se vuelve a descargar.

Trabaja hora a hora para ocupar poca memoria, y solo rehace las horas con METAR nuevos.
Mientras no hay paquetes, o si el navegador no puede usarlos, el visor los dibuja con Python.

    python -m visor_metar.paquetes        crea los paquetes una vez y termina
"""

import gzip
import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta, timezone

from .cache import CARPETA_COMPONENTE, NOMBRE_COMPONENTE
from .rutas import RAIZ, ruta_base_metar


registro = logging.getLogger("visor_metar")

CARPETA = os.path.join(CARPETA_COMPONENTE, "paquetes")
MANIFIESTO = os.path.join(CARPETA, "manifiesto.json")
DIRECCION = f"component/visor_metar.componente.{NOMBRE_COMPONENTE}/paquetes/"
NOMBRE_HILO = "paquetes-metar"
AVANCE = os.path.join(CARPETA, "avance.json")
SEGUNDOS_ENTRE_LECTURAS = 240  # como mucho una por cada descarga del recopilador, que es cada 5 minutos
SEGUNDOS_SIN_VISITAS = 600  # con el visor abierto pero sin nadie mirando
SEGUNDOS_SIN_NOVEDAD = 1200  # aunque no lleguen METAR: menos que SEGUNDOS_PARADO
SEGUNDOS_MIRAR = 15
SEGUNDOS_HISTORICO = 45 * 60  # lo más que se espera a que acabe de entrar el histórico
METAR_CARGANDO = 3000  # por minuto: con más, el histórico aún está entrando
SEGUNDOS_CON_PRISA = 20  # mientras se está cargando el histórico
HORAS_SEGUIDAS = 60  # de 73: con menos, falta histórico por llegar
SEGUNDOS_VIEJOS = 2 * 3600  # un archivo que ya no hace falta se conserva: puede haber mapas abiertos con él
SEGUNDOS_CURVAS = 840  # las de 36 h de todas las estaciones: es lo más caro de cada repaso
HORAS_POR_AVANCE = 12  # cada cuántas horas hechas se anota por dónde va
SEGUNDOS_PARADO = 1800  # sin renovarse en este tiempo, no valen: el visor vuelve a leer la base
HORAS = 36
PASO = 1800
LADO_CELDA = 30  # grados, igual en web/estaciones.js
COLUMNAS_METAR = (
    "icao", "obs_time", "raw_metar", "temp_c", "dewpoint_c", "humidity_pct", "qnh_hpa", "wind_dir_deg",
    "wind_speed_kt", "wind_gust_kt", "visibility_km", "phenomena_json", "clouds_json", "weather_code",
    "symbol_code", "simbolo", "delta_temp_24h",
)
COLUMNAS_CURVA = ("icao", "obs_time", "temp_c", "humidity_pct", "qnh_hpa", "visibility_km", "wind_speed_kt")

CODIGO_FALTA = 10  # así avisa el proceso de que conviene repetir pronto

_leido = (0, None)


# --- Archivos --------------------------------------------------------------------------------

def _reemplazar(temporal, ruta):
    for _ in range(20):
        try:
            return os.replace(temporal, ruta)
        except PermissionError:  # Windows: otro proceso lo está leyendo
            time.sleep(0.05)
    os.replace(temporal, ruta)


def _guardar(prefijo, datos):
    texto = json.dumps(datos, ensure_ascii=False, separators=(",", ":")).encode()
    nombre = f"{prefijo}_{hashlib.sha256(texto).hexdigest()[:14]}.bin"
    ruta = os.path.join(CARPETA, nombre)
    if not os.path.isfile(ruta):
        with open(ruta + ".tmp", "wb") as archivo:
            archivo.write(gzip.compress(texto, 5, mtime=0))
        _reemplazar(ruta + ".tmp", ruta)
    return nombre


def _abrir_paquete(nombre):
    with gzip.open(os.path.join(CARPETA, nombre)) as archivo:
        return json.load(archivo)


def _tabla(valores):
    """Columna con muchos repetidos: [valores distintos, índice de cada estación]."""
    valores = list(valores)
    tipos = set(map(type, valores))
    if list not in tipos and len(tipos - {str, type(None)}) <= 1:  # sin confundir 1, 1.0 y True
        distintos = {}
        indices = [distintos.setdefault(v, len(distintos)) for v in valores]
        return [list(distintos), indices]
    distintos, indices = {}, []
    for v in valores:
        clave = tuple(v) if isinstance(v, list) else v
        indices.append(distintos.setdefault((type(v), clave), (len(distintos), v))[0])
    return [[v for _, v in distintos.values()], indices]


def _base():
    return os.path.realpath(ruta_base_metar())


def _parado():
    """Sin renovarse. Con el procesador limitado un repaso puede tardar: mientras avance, no está parado."""
    ultima = os.stat(MANIFIESTO).st_mtime
    if os.path.isfile(AVANCE):
        ultima = max(ultima, os.stat(AVANCE).st_mtime)
    return time.time() - ultima > SEGUNDOS_PARADO


def leer_manifiesto(para_crear=False):
    """La lista de paquetes de esta base; None si no los hay, están a medias o llevan rato sin renovarse."""
    global _leido
    try:
        marca = os.stat(MANIFIESTO).st_mtime_ns
        if not para_crear and _parado():
            return None
        if _leido[0] != marca:
            with open(MANIFIESTO, encoding="utf-8") as archivo:
                _leido = (marca, json.load(archivo))
        sirve = _leido[1].get("base") == _base() and os.path.isfile(_base())
        return _leido[1] if sirve and (para_crear or _leido[1].get("completo")) else None
    except (OSError, ValueError):
        return None


# --- Contenido de los paquetes ---------------------------------------------------------------

def crear_zooms(aeropuertos, numero, prioridades, muchas_horas):
    """Función que da el zoom desde el que se ve cada estación de una lista."""
    from .aligerado import Vecinas, zoom_visible
    from .mapa import ZOOM_MAXIMO_MAPA, ZOOM_MINIMO_MAPA

    vecinas = {}

    def argumentos(codigos):
        return ([aeropuertos[o]["lon"] for o in codigos], [aeropuertos[o]["lat"] for o in codigos],
                [prioridades.get(o, 0) for o in codigos], codigos)

    def zooms(codigos, hueco):
        limites = {"zoom_minimo": ZOOM_MINIMO_MAPA, "zoom_maximo": ZOOM_MAXIMO_MAPA}
        if muchas_horas:
            clave = (len(numero), *sorted(hueco.items()))
            if clave not in vecinas:
                vecinas[clave] = Vecinas(*argumentos(list(numero)), **limites, **hueco)
            salida = vecinas[clave].zoom_visible([numero[o] for o in codigos])
        else:
            salida = zoom_visible(*argumentos(codigos), **limites, **hueco)
        # Por debajo del zoom mínimo da igual: así las dos formas dan los mismos archivos.
        return [round(float(z), 3) if z > ZOOM_MINIMO_MAPA else 0.0 for z in salida]

    return zooms


def crear_variables(df, numero, zooms):
    """{variable: datos} de una hora: solo las estaciones que tienen ese dato."""
    from .mapa import COLUMNAS_VARIABLE, hueco_estaciones

    oaci = df["oaci"].tolist()
    paquetes, hechos = {}, {}
    for variable, (color, texto, visible) in COLUMNAS_VARIABLE.items():
        hay = df[visible].to_numpy() > 0
        columnas = ["icon_data"] if variable == "Símbolos" else [color, texto]
        if variable == "Viento":
            columnas += ["viento_vel_num", "viento_flecha_grados", "viento_flecha_visible"]
        filas = df[list(dict.fromkeys(columnas))][hay]
        puestos = [i for i, si in enumerate(hay.tolist()) if si]
        codigos = [oaci[i] for i in puestos]

        def zoom(etiquetas):
            # Muchas variables tienen las mismas estaciones y el mismo hueco: se calcula una vez.
            hueco = hueco_estaciones(variable, etiquetas)
            clave = (hay.tobytes(), *sorted(hueco.items()))
            if clave not in hechos:
                hechos[clave] = zooms(codigos, hueco)
            return hechos[clave]

        capa = {
            "e": [numero[o] for o in codigos],  # estación
            "f": puestos,                       # fila en el paquete de tarjetas
            # Zoom desde el que se ve, sin etiquetas y con ellas.
            "d": [zoom(etiquetas) for etiquetas in ((False,) if variable == "Símbolos" else (False, True))],
        }
        if variable == "Símbolos":
            capa["i"] = _tabla(d["url"] for d in filas["icon_data"])
        else:
            capa["c"] = _tabla(filas[color])
            capa["t"] = _tabla(filas[texto])
        if variable == "Viento":
            capa["vel"] = [int(v) for v in filas["viento_vel_num"]]
            capa["dir"] = [int(g) if v else None for g, v in zip(
                filas["viento_flecha_grados"], filas["viento_flecha_visible"])]
        paquetes[variable] = capa
    return paquetes


def crear_tarjetas(df):
    from .instantes import CAMPOS_TARJETA

    return {
        c: _tabla(df[c].astype(object).where(df[c].notna(), None)) for c in CAMPOS_TARJETA
        if c not in ("oaci", "aeropuerto") and not c.startswith("spark_")
    }


def crear_rayos(t, cobertura):
    """(número de rayos, archivo o None) de la media hora que termina en t."""
    from .rayos import MINUTOS_FRANJA, leer_franja

    tabla = leer_franja(t - MINUTOS_FRANJA * 60, t, (-90.0, 90.0, -180.0, 180.0, True), cobertura)
    leer_franja.clear()
    if tabla.empty:
        return 0, None
    hace = [t - int(h.timestamp()) for h in tabla["hora"]]
    # Del más antiguo al más reciente: el último queda encima.
    orden = sorted(range(len(tabla)), key=lambda i: -hace[i])
    lon, lat, satelite = (tabla[c].tolist() for c in ("lon", "lat", "satelite"))
    return len(tabla), _guardar("r", {
        "x": [round(lon[i] * 1000) for i in orden], "y": [round(lat[i] * 1000) for i in orden],
        "h": [hace[i] for i in orden], "s": [int(satelite[i]) for i in orden],
    })


def crear_iconos(archivos_simbolos):
    """Todos los dibujos en un archivo: pedirlos de uno en uno cuesta un viaje por cada seis."""
    from .cache import URL_ICONOS

    urls = set()
    for nombre in archivos_simbolos:
        urls.update(_abrir_paquete(nombre)["i"][0])
    iconos = {}
    for url in sorted(urls):
        if url.startswith(URL_ICONOS):
            with open(os.path.join(CARPETA_COMPONENTE, "iconos", url.rsplit("/", 1)[1]), encoding="utf-8") as archivo:
                iconos[url] = archivo.read()
    return _guardar("i", iconos)


def celda(info):
    return f"{int((info['lon'] + 180) % 360 // LADO_CELDA)}-{int((info['lat'] + 90) // LADO_CELDA)}"


def crear_curvas(con, aeropuertos, estaciones, limite, ahora):
    """{variable: {celda: archivo}} con la curva de cada estación, sin el cursor de la hora."""
    from .datos_metar import _datetime_utc
    from .instantes import CAMPOS_TARJETA
    from .sparkline import SERIES, _trazar_curva

    # spark_area_pts sale de spark_poly_pts: lo monta el navegador.
    campos = [c for c in CAMPOS_TARJETA if c.startswith("spark_") and "cursor" not in c and c != "spark_area_pts"]
    por_celda = defaultdict(list)
    for oaci in estaciones:
        por_celda[celda(aeropuertos[oaci])].append(oaci)
    salida = {variable: {} for variable in SERIES}
    for nombre, codigos in por_celda.items():
        registros = defaultdict(list)
        for i in range(0, len(codigos), 500):
            bloque = codigos[i:i + 500]
            for icao, hora, temp, humedad, pres, vis, viento in con.execute(
                f"SELECT {', '.join(COLUMNAS_CURVA)} FROM metar_clean WHERE obs_time >= ? AND icao IN"
                f" ({','.join('?' * len(bloque))}) ORDER BY icao, obs_time", (limite, *bloque),
            ):
                registros[icao].append({
                    "dt": _datetime_utc(hora), "temp": temp, "humedad": humedad, "pres": pres, "vis": vis, "viento_vel": viento})
        for variable in SERIES:
            curvas = {}
            for oaci, regs in registros.items():
                curva = _trazar_curva(regs, variable, ahora)
                if curva:
                    curvas[oaci] = [
                        [curva["campos"][c] for c in campos], round(curva["x0"], 3),
                        [round(v, 4) for v in curva["escala"]], int(curva["unico"]),
                        [[int(f.timestamp()), v] for f, v in curva["puntos"]],
                    ]
            if curvas:
                salida[variable][nombre] = _guardar("c", {
                    "inicio": ahora.timestamp() - HORAS * 3600, "ahora": ahora.timestamp(), "campos": campos, "est": curvas})
    return salida


# --- Creación --------------------------------------------------------------------------------

def firma_programa():
    """Cambia si se cambia el dibujo o el texto de algo: entonces se rehacen todas las horas."""
    h = hashlib.sha256()
    carpeta = os.path.dirname(os.path.abspath(__file__))
    rutas = [os.path.join(carpeta, n) for n in (
        "aligerado.py", "cache.py", "colores.py", "datos_metar.py", "dia_noche.py", "instantes.py", "luna.py",
        "mapa.py", "paquetes.py", "rayos.py", "sparkline.py", "tarjeta.py", os.path.join("web", "tarjeta.html"))]
    iconos = os.path.join(RAIZ, "icon_svg_fixed")
    if os.path.isdir(iconos):
        rutas += [os.path.join(iconos, n) for n in sorted(os.listdir(iconos)) if n.endswith(".svg")]
    for ruta in rutas:
        with open(ruta, "rb") as archivo:
            h.update(os.path.basename(ruta).encode() + archivo.read())
    return h.hexdigest()[:16]


def _utc(t):
    return datetime.fromtimestamp(t, timezone.utc)


def _firmas_por_hora(con, limite):
    """{media hora: firma} sin leer los METAR: basta con saber si han cambiado."""
    from .datos_metar import _datetime_utc, redondear_a_30_minutos

    partes = defaultdict(list)
    for fila in con.execute(
        "SELECT obs_time, COUNT(*), MAX(rowid), SUM(rowid), TOTAL(delta_temp_24h) FROM metar_clean"
        " WHERE obs_time >= ? GROUP BY obs_time ORDER BY obs_time", (limite,),
    ):
        dt = _datetime_utc(fila[0])
        if dt is not None:
            partes[int(redondear_a_30_minutos(dt).timestamp())].append(fila)
    return {t: hashlib.sha256(repr(filas).encode()).hexdigest()[:16] for t, filas in partes.items()}


def _leer_hora(con, t, aeropuertos, limite):
    """{estación: [registros]} de una media hora."""
    from .datos_metar import crear_registro_metar, redondear_a_30_minutos

    margen = timedelta(seconds=PASO / 2 + 60)
    salida = defaultdict(list)
    for fila in con.execute(
        f"SELECT {', '.join(COLUMNAS_METAR)} FROM metar_clean WHERE obs_time >= ? AND obs_time <= ? ORDER BY icao, obs_time",
        ((_utc(t) - margen).isoformat(timespec="seconds"), (_utc(t) + margen).isoformat(timespec="seconds")),
    ):
        r = dict(zip(COLUMNAS_METAR, fila))
        oaci = str(r["icao"] or "").strip().upper()
        if oaci not in aeropuertos:
            continue
        dato = crear_registro_metar(r, limite)
        if dato and redondear_a_30_minutos(dato["dt"]) == _utc(t):
            salida[oaci].append(dato)
    return salida


def _ultimo_metar(con, aeropuertos, limite):
    """Hora del METAR más reciente de una estación conocida."""
    from .datos_metar import _datetime_utc

    for icao, hora in con.execute(
            "SELECT icao, obs_time FROM metar_clean WHERE obs_time >= ? ORDER BY obs_time DESC", (limite,)):
        if str(icao).strip().upper() in aeropuertos:
            return _datetime_utc(hora)
    return None


def _escribir(ruta, datos):
    with open(ruta + ".tmp", "w", encoding="utf-8") as archivo:
        json.dump(datos, archivo, separators=(",", ":"))
    _reemplazar(ruta + ".tmp", ruta)


def _leer_avance(programa):
    try:
        with open(AVANCE, encoding="utf-8") as archivo:
            avance = json.load(archivo)
        sirve = avance["base"] == _base() and avance["programa"] == programa
        archivos = [a for h in avance["horas"] for a in (h["k"], h["r"], *h["h"].values()) if a] if sirve else []
        return avance if sirve and all(os.path.isfile(os.path.join(CARPETA, a)) for a in archivos) else None
    except (OSError, ValueError, KeyError):
        return None


def crear_paquetes(segundos_curvas=SEGUNDOS_CURVAS):
    """Lee la base y crea lo que falte. Devuelve cuántas horas se han rehecho."""
    from . import aeropuertos as catalogo_aeropuertos
    from .cache import obtener_cache_renderizado_ram
    from .datos_metar import asegurar_indices_sqlite_metar, redondear_a_30_minutos
    from .instantes import procesar_datos_para_tiempo
    from .paises import completar_paises
    from .rayos import MINUTOS_FRANJA, leer_cobertura

    ruta = ruta_base_metar()
    if not os.path.isfile(ruta):
        return 0
    asegurar_indices_sqlite_metar(ruta)
    os.makedirs(CARPETA, exist_ok=True)
    catalogo = catalogo_aeropuertos.limpiar_catalogo(catalogo_aeropuertos.cargar_aeropuertos_mundo())
    completar_paises(catalogo)
    aeropuertos = catalogo_aeropuertos.crear_indice_aeropuertos(catalogo)
    prioridades = catalogo_aeropuertos.prioridades_aeropuertos()
    del catalogo

    ahora = datetime.now(timezone.utc)
    limite = ahora - timedelta(hours=HORAS)
    limite_sql = limite.isoformat(timespec="seconds")
    programa = firma_programa()
    anterior = leer_manifiesto(para_crear=True) or {}
    if anterior.get("programa") != programa:
        anterior = {}
    sigue_completo = bool(anterior) and anterior["completo"] and not _parado()
    previas = {h["t"]: h for h in anterior.get("horas", [])}
    avance = _leer_avance(programa)  # lo que dejó hecho un repaso que no pudo acabar

    with closing(sqlite3.connect(f"file:{os.path.abspath(ruta)}?mode=ro", uri=True, timeout=30)) as con:
        ultimo = _ultimo_metar(con, aeropuertos, limite_sql)
        if ultimo is None:
            return 0
        firmas = _firmas_por_hora(con, limite_sql)
        # Las estaciones nuevas se añaden al final: así los números de las demás no cambian.
        estaciones = _abrir_paquete(anterior["estaciones"])["oaci"] if anterior else []
        if avance and avance["oaci"][:len(estaciones)] == estaciones:
            estaciones = avance["oaci"]
            previas |= {h["t"]: h for h in avance["horas"]}
        estaciones = [o for o in estaciones if o in aeropuertos] if all(o in aeropuertos for o in estaciones) else []
        if not estaciones:
            previas = {}
        conocidas = set(estaciones)
        estaciones += [o for o in (str(f[0]).strip().upper() for f in con.execute(
            "SELECT DISTINCT icao FROM metar_clean WHERE obs_time >= ? ORDER BY icao", (limite_sql,)))
            if o in aeropuertos and o not in conocidas]
        numero = {o: i for i, o in enumerate(estaciones)}

        try:
            cobertura = leer_cobertura() or ()
        except sqlite3.Error:
            cobertura = ()
        fin = int(redondear_a_30_minutos(ultimo).timestamp())
        horas, rehechas = [], 0
        tiempos = range(fin, fin - HORAS * 3600 - 1, -PASO)
        por_hacer = sum(previas.get(t, {}).get("firma") != firmas.get(t, "") for t in tiempos)
        zooms = crear_zooms(aeropuertos, numero, prioridades, muchas_horas=por_hacer > 6)
        # De la más reciente a la más antigua: es el orden en que se miran.
        for t in tiempos:
            previa = previas.get(t, {})
            hora = {"t": t, "firma": firmas.get(t, ""), "firma_rayos": ""}
            if previa.get("firma") == hora["firma"]:
                hora |= {c: previa[c] for c in ("n", "h", "k")}
            else:
                registros = _leer_hora(con, t, aeropuertos, limite)
                for oaci in registros:  # el recopilador puede traer una estación nueva entretanto
                    if oaci not in numero:
                        numero[oaci] = len(estaciones)
                        estaciones.append(oaci)
                df = procesar_datos_para_tiempo(
                    aeropuertos, {}, _utc(t), {o: {_utc(t): r} for o, r in registros.items()}, incluir_tarjetas=True)["df"]
                obtener_cache_renderizado_ram()["nodos_estacion"].clear()
                hora |= {
                    "n": len(df), "k": _guardar("k", crear_tarjetas(df)),
                    "h": {v: _guardar("h", p) for v, p in crear_variables(df, numero, zooms).items()},
                }
                rehechas += 1
            if cobertura:
                hora["firma_rayos"] = str(con.execute(
                    "SELECT COUNT(*) FROM rayos WHERE hora > ? AND hora <= ?", (t - MINUTOS_FRANJA * 60, t)).fetchone()[0])
            if previa and previa["firma_rayos"] == hora["firma_rayos"]:
                hora |= {c: previa[c] for c in ("nr", "r")}
            else:
                hora["nr"], hora["r"] = crear_rayos(t, cobertura) if cobertura else (0, None)
            horas.append(hora)
            if rehechas and rehechas % HORAS_POR_AVANCE == 0:
                _escribir(AVANCE, {"base": _base(), "programa": programa, "oaci": estaciones, "horas": horas})
        horas.reverse()

        curvas, hora_curvas = anterior.get("curvas"), anterior.get("hora_curvas", 0)
        if not curvas or time.time() - hora_curvas > segundos_curvas:
            curvas, hora_curvas = crear_curvas(con, aeropuertos, estaciones, limite_sql, ahora), time.time()

    datos = {
        "ultimo_metar": ultimo.isoformat(), "horas": horas, "curvas": curvas,
        "estaciones": _guardar("e", {
            "oaci": estaciones, "nombre": [aeropuertos[o]["nombre"] for o in estaciones],
            "lat": [aeropuertos[o]["lat"] for o in estaciones], "lon": [aeropuertos[o]["lon"] for o in estaciones],
            "celda": [celda(aeropuertos[o]) for o in estaciones],
        }),
        "iconos": crear_iconos([h["h"]["Símbolos"] for h in horas]),
    }
    datos["lista"] = _guardar("m", {**datos, "horas": [{c: h[c] for c in ("t", "h", "k", "r")} for h in horas]})
    # Recién arrancado solo hay METAR de las últimas horas: se espera al histórico, o a que ya no venga más.
    completo = sigue_completo or sum(h["n"] > 0 for h in horas) >= HORAS_SEGUIDAS or (bool(anterior) and rehechas <= 3)
    datos |= {"completo": completo, "base": _base(), "programa": programa, "hora_curvas": hora_curvas}
    _limpiar({
        datos["lista"], datos["estaciones"], datos["iconos"], *(h["k"] for h in horas), *(h["r"] for h in horas if h["r"]),
        *(a for h in horas for a in h["h"].values()), *(a for celdas in curvas.values() for a in celdas.values())})
    _escribir(MANIFIESTO, datos)
    if os.path.isfile(AVANCE):
        os.remove(AVANCE)
    return rehechas


def _limpiar(usados):
    """La fecha de un archivo es la última vez que hizo falta; pasado el plazo, se borra."""
    for entrada in list(os.scandir(CARPETA)):
        if entrada.name in (os.path.basename(MANIFIESTO), os.path.basename(AVANCE)):
            continue
        try:
            if entrada.name in usados:
                os.utime(entrada.path)
            elif time.time() - entrada.stat().st_mtime > SEGUNDOS_VIEJOS:
                os.remove(entrada.path)
        except OSError:
            continue


# --- Lanzamiento desde el visor --------------------------------------------------------------

def _consultar(sql, *valores):
    """Primera casilla de una consulta; None si no hay base, tabla o filas."""
    try:
        with closing(sqlite3.connect(f"file:{_base()}?mode=ro", uri=True, timeout=5)) as con:
            fila = con.execute(sql, valores).fetchone()
            return fila and fila[0]
    except sqlite3.Error:
        return None


def _ultima_descarga():
    return _consultar("SELECT MAX(finished_at) FROM cycle_metrics WHERE status = 'OK'")


def _hay_visitas():
    """False solo si es seguro que nadie tiene el visor abierto."""
    try:
        from streamlit import runtime

        return runtime.get_instance()._session_mgr.num_active_sessions() > 0
    except Exception:  # es una parte interna de Streamlit: si cambia, se trabaja como siempre
        return True


def _esperar_historico():
    """Recién instalado, el histórico tarda unos minutos: hacer antes los paquetes sería hacerlos dos veces."""
    inicio = time.time()
    desde = _utc(inicio).isoformat()
    total = _consultar("SELECT MAX(rowid) FROM metar_clean") or 0
    while leer_manifiesto() is None and time.time() - inicio < SEGUNDOS_HISTORICO:
        if _consultar("SELECT 1 FROM cycle_metrics WHERE source LIKE 'OGIMET%' AND finished_at > ?", desde):
            return
        time.sleep(SEGUNDOS_MIRAR)
        horas = _consultar(
            "SELECT COUNT(DISTINCT substr(obs_time, 1, 13)) FROM metar_clean WHERE obs_time >= ?",
            (_utc(time.time()) - timedelta(hours=HORAS)).isoformat(timespec="seconds")) or 0
        antes, total = total, _consultar("SELECT MAX(rowid) FROM metar_clean") or 0
        if horas * 2 >= HORAS_SEGUIDAS and total - antes < METAR_CARGANDO * SEGUNDOS_MIRAR / 60:
            return


def _esperar_novedades(ultima, vista):
    """Hasta que haya METAR nuevos y toque: antes si hay alguien mirando."""
    while True:
        time.sleep(SEGUNDOS_MIRAR)
        pasado = time.time() - ultima
        if pasado >= SEGUNDOS_SIN_NOVEDAD:
            return
        if pasado >= (SEGUNDOS_ENTRE_LECTURAS if _hay_visitas() else SEGUNDOS_SIN_VISITAS):
            actual = _ultima_descarga()
            if actual is None or actual != vista:
                return


def _repetir():
    _esperar_historico()
    while True:
        inicio, vista, espera = time.time(), _ultima_descarga(), 0
        try:
            fin = subprocess.run(
                [sys.executable, "-m", "visor_metar.paquetes"] + ([] if _hay_visitas() else ["--sin-visitas"]),
                cwd=RAIZ, timeout=3600,
                env={**os.environ, "METAR_DB_PATH": os.path.abspath(ruta_base_metar()), "PYTHONIOENCODING": "utf-8"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0),
            )
            if fin.returncode:
                espera = SEGUNDOS_CON_PRISA if fin.returncode == CODIGO_FALTA else 60
        except (OSError, subprocess.SubprocessError):
            registro.warning("No se pudieron crear los paquetes del mapa", exc_info=True)
            espera = 60
        # Si le ha costado mucho (procesador limitado), descansa al menos lo mismo que ha trabajado.
        espera = max(espera, min(time.time() - inicio, SEGUNDOS_SIN_VISITAS)) if espera else 0
        if espera:
            time.sleep(espera)
        else:
            _esperar_novedades(time.time() if time.time() - inicio > SEGUNDOS_ENTRE_LECTURAS else inicio, vista)


def mantener_paquetes():
    """Los renueva cada pocos minutos, una sola vez para todas las visitas y sin frenar el visor."""
    if os.environ.get("METAR_SIN_PAQUETES") or any(h.name == NOMBRE_HILO for h in threading.enumerate()):
        return
    threading.Thread(target=_repetir, name=NOMBRE_HILO, daemon=True).start()


if __name__ == "__main__":
    logging.disable(logging.WARNING)  # Streamlit avisa de que no hay página
    if hasattr(os, "nice"):
        os.nice(15)  # primero, quien está usando el mapa
    _inicio = time.time()
    _hechas = crear_paquetes(1500 if "--sin-visitas" in sys.argv else SEGUNDOS_CURVAS)
    if "--medir" in sys.argv:
        import resource
        print(f"{_hechas} horas, {time.time() - _inicio:.1f} s, {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024} MB")
    _lista = leer_manifiesto(para_crear=True)
    if not (_lista and _lista["completo"]):
        sys.exit(CODIGO_FALTA)
