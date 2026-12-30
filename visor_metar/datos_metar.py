"""Lectura de metar_clean (SQLite), zona visible y eje temporal."""

import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import streamlit as st

from .rutas import ruta_base_metar


def redondear_a_30_minutos(dt):
    epoch = datetime(2000, 1, 1, tzinfo=timezone.utc)
    delta = dt - epoch
    total_minutos = round(delta.total_seconds() / 60 / 30) * 30
    return epoch + timedelta(minutes=total_minutos)


def _datetime_utc(valor):
    """Convierte ISO-8601 SQLite a datetime UTC aware."""
    if not valor:
        return None
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _json_lista(valor):
    try:
        resultado = json.loads(valor) if valor else []
        return resultado if isinstance(resultado, list) else []
    except (TypeError, ValueError, json.JSONDecodeError):
        return []


@st.cache_resource
def asegurar_indices_sqlite_metar(ruta_db):
    """Crea índices compuestos sobre metar_clean y activa WAL/NORMAL sin tocar la estructura del recopilador."""
    if not ruta_db or not os.path.isfile(ruta_db):
        return False
    try:
        with sqlite3.connect(ruta_db, timeout=15) as con:
            con.execute("PRAGMA journal_mode=WAL;")
            con.execute("PRAGMA synchronous=NORMAL;")
            con.execute("PRAGMA temp_store=MEMORY;")
            columnas = {
                fila[1] for fila in con.execute("PRAGMA table_info(metar_clean)")
            }
            if {"obs_time", "icao"}.issubset(columnas):
                con.execute(
                    "CREATE INDEX IF NOT EXISTS idx_metar_clean_obs_icao "
                    "ON metar_clean(obs_time, icao);"
                )
                con.execute(
                    "CREATE INDEX IF NOT EXISTS idx_metar_clean_icao_obs "
                    "ON metar_clean(icao, obs_time);"
                )
            if {"lat", "lon", "obs_time"}.issubset(columnas):
                con.execute(
                    "CREATE INDEX IF NOT EXISTS idx_metar_clean_bbox_obs "
                    "ON metar_clean(obs_time, lat, lon);"
                )
            con.commit()
        return True
    except sqlite3.Error:
        return False


def calcular_bounding_box_vista(lat_centro, lon_centro, zoom_mapa):
    """Calcula el bounding box geográfico visible (con margen de seguridad) a partir del centro y zoom."""
    z = max(2.0, min(20.0, float(zoom_mapa)))
    if z <= 2.35:
        return (-90.0, 90.0, -180.0, 180.0, True)
    span_lat = min(170.0, (195.0 / (2.0 ** (z - 1.5))) * 1.65)
    cos_lat = max(0.22, math.cos(math.radians(float(lat_centro))))
    span_lon = min(360.0, (290.0 / (2.0 ** (z - 1.5)) / cos_lat) * 1.65)
    if span_lon >= 340.0 or span_lat >= 165.0:
        return (-90.0, 90.0, -180.0, 180.0, True)
    lat_min = max(-90.0, float(lat_centro) - span_lat * 0.5)
    lat_max = min(90.0, float(lat_centro) + span_lat * 0.5)
    lon_min = float(lon_centro) - span_lon * 0.5
    lon_max = float(lon_centro) + span_lon * 0.5
    return (lat_min, lat_max, lon_min, lon_max, False)


def filtrar_oacis_por_bounding_box(dict_aeropuertos, bbox):
    """Devuelve la tupla ordenada de OACIs dentro del bounding box activo."""
    lat_min, lat_max, lon_min, lon_max, es_global = bbox
    if es_global:
        return tuple(sorted(dict_aeropuertos.keys()))
    cruza_antimeridiano = lon_min < -180.0 or lon_max > 180.0
    lon_min_norm = ((lon_min + 180.0) % 360.0) - 180.0
    lon_max_norm = ((lon_max + 180.0) % 360.0) - 180.0
    seleccionados = []
    for oaci, info in dict_aeropuertos.items():
        lat = info["lat"]
        if not (lat_min <= lat <= lat_max):
            continue
        lon = info["lon"]
        if cruza_antimeridiano:
            if lon >= lon_min_norm or lon <= lon_max_norm:
                seleccionados.append(oaci)
        else:
            if lon_min_norm <= lon <= lon_max_norm:
                seleccionados.append(oaci)
    seleccionados.sort()
    return tuple(seleccionados)


class ErrorLecturaMetar(RuntimeError):
    """No se pudo leer la base METAR; el mensaje se muestra tal cual al usuario."""


def crear_registro_metar(r, limite):
    """Convierte una fila de metar_clean en el registro del visor; None si no sirve."""
    dt_metar = _datetime_utc(r.get("obs_time"))
    metar = str(r.get("raw_metar") or "").strip()
    if dt_metar is None or dt_metar < limite or not metar:
        return None
    return {
        "temp": r.get("temp_c"),
        "punto_rocio": r.get("dewpoint_c"),
        "humedad": r.get("humidity_pct"),
        "pres": r.get("qnh_hpa"),
        "vis": r.get("visibility_km"),
        "viento_dir": r.get("wind_dir_deg"),
        "viento_vel": r.get("wind_speed_kt"),
        "viento_racha": r.get("wind_gust_kt"),
        "dt": dt_metar,
        "metar": metar,
        "phenomena": _json_lista(r.get("phenomena_json")),
        "clouds": _json_lista(r.get("clouds_json")),
        "weather_code": r.get("weather_code"),
        "symbol_code": r.get("symbol_code"),
        "simbolo": r.get("simbolo"),
        "codigo_fenomeno": r.get("symbol_code"),
        "temp24h_delta_precalc": r.get("delta_temp_24h"),
    }


# max_entries: cada zona visitada ocupa memoria; basta con recordar las últimas.
@st.cache_data(ttl=300, max_entries=6, show_spinner=False)
def obtener_historico_metars(tuple_oacis, horas=36, bbox=None):
    """Lee exclusivamente metar_clean usando índices compuestos y filtro por bounding box; no realiza peticiones externas.

    Los fallos se lanzan como ErrorLecturaMetar: Streamlit no guarda en caché las
    excepciones, así que un bloqueo momentáneo de SQLite no dura los 5 min del TTL.
    """
    registros_por_estacion = {str(oaci).strip().upper(): [] for oaci in tuple_oacis}
    if not registros_por_estacion:
        return registros_por_estacion, None

    ruta_db = ruta_base_metar()
    if not os.path.isfile(ruta_db):
        raise ErrorLecturaMetar(
            f"Falta la base METAR ({ruta_db}). "
            "Inicia el recopilador."
        )

    asegurar_indices_sqlite_metar(ruta_db)

    limite = datetime.now(timezone.utc) - timedelta(hours=float(horas))
    max_dt_encontrado = None
    try:
        with sqlite3.connect(f"file:{os.path.abspath(ruta_db)}?mode=ro", uri=True, timeout=10) as con:
            con.execute("PRAGMA synchronous=NORMAL;")
            con.execute("PRAGMA temp_store=MEMORY;")
            con.execute("PRAGMA cache_size=-32768;")
            columnas = {
                fila[1] for fila in con.execute("PRAGMA table_info(metar_clean)")
            }
            requeridas = {"icao", "obs_time", "raw_metar"}
            if not requeridas.issubset(columnas):
                raise sqlite3.DatabaseError(
                    "La tabla metar_clean no contiene las columnas mínimas requeridas."
                )
            disponibles = [
                "icao", "obs_time", "raw_metar", "temp_c", "dewpoint_c",
                "humidity_pct", "qnh_hpa", "wind_dir_deg", "wind_speed_kt",
                "wind_gust_kt", "visibility_km", "phenomena_json", "clouds_json",
                "weather_code", "symbol_code", "simbolo", "delta_temp_24h",
            ]
            seleccion = [nombre for nombre in disponibles if nombre in columnas]
            limite_sql = limite.isoformat(timespec="seconds")

            clausula_bbox_sql = ""
            params_bbox = []
            if (
                bbox is not None
                and not bbox[4]
                and {"lat", "lon"}.issubset(columnas)
            ):
                lat_min, lat_max, lon_min, lon_max, _ = bbox
                if -180.0 <= lon_min and lon_max <= 180.0:
                    clausula_bbox_sql = " AND lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?"
                    params_bbox = [lat_min, lat_max, lon_min, lon_max]

            sql = (
                "SELECT " + ", ".join(seleccion)
                + " FROM metar_clean WHERE obs_time >= ?" + clausula_bbox_sql
            )
            params = (limite_sql, *params_bbox)
            oacis = list(registros_por_estacion)
            # Por bloques de 500, para aprovechar el índice (icao, obs_time). También con todo
            # el mundo: recorrer el índice por hora obliga a saltar por toda la tabla.
            consultas = []
            for inicio in range(0, len(oacis), 500):
                bloque = oacis[inicio:inicio + 500]
                marcadores = ",".join("?" * len(bloque))
                consultas.append((f"{sql} AND icao IN ({marcadores})", (*params, *bloque)))
            for consulta, valores in consultas:
                for fila in con.execute(consulta, valores):
                    r = dict(zip(seleccion, fila))
                    oaci = str(r.get("icao") or "").strip().upper()
                    if oaci not in registros_por_estacion:
                        continue
                    registro = crear_registro_metar(r, limite)
                    if registro is None:
                        continue
                    registros_por_estacion[oaci].append(registro)
                    if max_dt_encontrado is None or registro["dt"] > max_dt_encontrado:
                        max_dt_encontrado = registro["dt"]
    except (sqlite3.Error, OSError) as error:
        raise ErrorLecturaMetar(
            f"Error al leer la base METAR ({ruta_db}): {error}"
        ) from error

    for oaci, lista in registros_por_estacion.items():
        if lista:
            lista.sort(key=lambda registro: registro["dt"])
    return registros_por_estacion, max_dt_encontrado


def ultimo_metar_guardado():
    """Hora del METAR más reciente de toda la base, o None si no se puede leer."""
    try:
        with closing(sqlite3.connect(
            f"file:{os.path.abspath(ruta_base_metar())}?mode=ro", uri=True, timeout=10
        )) as con:
            return _datetime_utc(con.execute("SELECT MAX(obs_time) FROM metar_clean").fetchone()[0])
    except sqlite3.Error:
        return None


def construir_eje_temporal(registros_por_estacion, max_dt_encontrado):
    """Agrupa los METAR cada 30 min y devuelve (índice por estación, 73 horas del mapa)."""
    max_dt_eje = (
        max_dt_encontrado.astimezone(timezone.utc).replace(tzinfo=None)
        if max_dt_encontrado.tzinfo is not None
        else max_dt_encontrado
    )
    max_tiempo = redondear_a_30_minutos(
        max_dt_eje.replace(tzinfo=timezone.utc)
    ).replace(tzinfo=None)

    indice_30m_global = {}
    tiempos_con_metar = set()
    for _oaci, _reps in registros_por_estacion.items():
        if not _reps:
            continue
        _por_hora = {}
        for _r in _reps:
            _b = redondear_a_30_minutos(_r["dt"])
            _por_hora.setdefault(_b, []).append(_r)
            tiempos_con_metar.add(_b.replace(tzinfo=None))
        indice_30m_global[_oaci] = _por_hora

    ultimo_metar_con_datos = max(tiempos_con_metar) if tiempos_con_metar else max_tiempo
    max_tiempo = min(max_tiempo, ultimo_metar_con_datos)
    min_tiempo = max_tiempo - timedelta(hours=36)

    fin_eje_temporal = max_tiempo
    total_intervalos = int((fin_eje_temporal - min_tiempo).total_seconds() // 1800)
    tiempos_disponibles = [
        min_tiempo + timedelta(minutes=30 * i)
        for i in range(total_intervalos + 1)
    ]
    return indice_30m_global, tiempos_disponibles
