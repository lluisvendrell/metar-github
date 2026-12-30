"""Rayos detectados por satélite: lectura de la base y capas del mapa.

Los descarga y guarda el recopilador (v4.32 o posterior) en las tablas rayos y
rayos_cobertura; el visor solo lee. Son detecciones reales: GOES-18 y GOES-19 (América) y
Meteosat-12 (Europa y África), que llega con 20-30 minutos de retraso. Asia y Oceanía no
tienen satélite en este servicio.

Cada paso del mapa muestra solo los rayos de su franja: la media hora que termina en la
hora elegida. La cobertura distingue un rato sin rayos de un rato sin datos.
"""

import logging
import os
import sqlite3
import time
from contextlib import closing

import pandas as pd
import pydeck as pdk
import streamlit as st

from .rutas import ruta_base_metar


registro = logging.getLogger("visor_metar")

MINUTOS_FRANJA = 30  # igual que el paso del eje de tiempo: ningún rayo sale en dos pasos
MARGEN_SEGUNDOS = 120  # diferencia que no se considera falta de datos
SEGUNDOS_PENDIENTE = 3600  # una franja más reciente puede estar aún por llegar
CELDA_GRADOS = 0.05  # unos 5 km, similar o menor que el píxel de los satélites

# Los números son los que guarda el recopilador (SATELITES_RAYOS).
SATELITES = {18: "GOES-18", 19: "GOES-19", 12: "Meteosat-12"}
REGIONES = ("América", "Europa y África")
# (minutos desde, minutos hasta, color), contados hacia atrás desde la hora del mapa.
TRAMOS = (
    (0, 10, (255, 240, 90)),
    (10, 20, (255, 159, 28)),
    (20, MINUTOS_FRANJA, (255, 45, 45)),
)
OPACIDAD_RAYOS = 0.8  # 1 = opacos, 0 = invisibles; igual para todos
# Tamaño en píxeles: muy lejos, el pequeño; crecen con el mapa hasta ZOOM_RAYO_GRANDE.
PIXELES_RAYO_LEJOS = 8
PIXELES_RAYO_CERCA = 18
ZOOM_RAYO_GRANDE = 4.2  # el de la vista inicial
TABLA_VACIA = pd.DataFrame({"lon": [], "lat": [], "hora": pd.to_datetime([], utc=True), "satelite": []})
_SVG_RAYO = (
    "data:image/svg+xml;charset=utf-8,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='64' viewBox='0 0 64 64'%3E"
    "%3Cpath d='M37 3 13 36h15l-6 25 29-36H34z' fill='%23fff'/%3E%3C/svg%3E"
)


def _abrir_base():
    ruta = os.path.abspath(ruta_base_metar())
    return closing(sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=10))


def leer_cobertura():
    """((región, inicio, fin), …) con datos, en segundos UTC; None si la base no tiene rayos."""
    with _abrir_base() as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='rayos_cobertura'").fetchone():
            return None
        return tuple(con.execute("SELECT region, inicio, fin FROM rayos_cobertura ORDER BY inicio"))


@st.cache_data(max_entries=40, show_spinner=False)
def leer_franja(inicio, fin, bbox, cobertura):
    """Rayos de (inicio, fin] en la zona, del más reciente al más antiguo.

    cobertura solo sirve de clave: cambia con cada descarga y obliga a releer.
    """
    with _abrir_base() as con:
        filas = con.execute(
            "SELECT lon, lat, hora, satelite FROM rayos"
            " WHERE hora > ? AND hora <= ? AND lat BETWEEN ? AND ? ORDER BY hora DESC",
            (inicio, fin, int(bbox[0] * 10_000), int(bbox[1] * 10_000)),
        ).fetchall()
    tabla = pd.DataFrame(filas, columns=["lon", "lat", "hora", "satelite"])
    tabla[["lon", "lat"]] = tabla[["lon", "lat"]].astype(float) / 10_000
    tabla["hora"] = pd.to_datetime(tabla["hora"].astype("int64"), unit="s", utc=True)
    return quitar_superpuestos(filtrar_zona(tabla, bbox)).reset_index(drop=True)


def quitar_superpuestos(tabla):
    """Varias detecciones en el mismo punto se pisarían: queda la más reciente, sin moverla."""
    celda = (tabla[["lon", "lat"]] / CELDA_GRADOS).round()
    return tabla[~celda.duplicated()]


def filtrar_zona(tabla, bbox):
    """Rayos dentro de la zona cargada, también si cruza el antimeridiano."""
    lat_min, lat_max, lon_min, lon_max, es_global = bbox
    if es_global or lon_max - lon_min >= 360.0:
        return tabla
    desde_oeste = (tabla["lon"] - lon_min) % 360.0
    return tabla[tabla["lat"].between(lat_min, lat_max) & (desde_oeste <= lon_max - lon_min)]


def aviso_region(intervalos, desde, hasta, ahora):
    """Qué parte de la franja falta en una región, o "" si está entera."""
    solapados = [i for i in intervalos if i[0] < hasta and i[1] > desde]
    if not solapados:
        pendiente = ahora - hasta < SEGUNDOS_PENDIENTE and (not intervalos or intervalos[-1][1] <= desde)
        return "aún sin datos" if pendiente else "sin datos"
    if len(solapados) > 1 or solapados[0][0] > desde + MARGEN_SEGUNDOS:
        return "incompleto"
    fin = solapados[0][1]
    if fin >= hasta - MARGEN_SEGUNDOS:
        return ""
    return f"hasta {pd.Timestamp(fin, unit='s'):%H:%M}"


def _duracion(segundos):
    minutos = round(segundos / 60)
    horas, minutos = divmod(minutos, 60)
    return " ".join([f"{horas} h"] * (horas > 0) + [f"{minutos} min"] * (minutos > 0)) or "sin datos"


def tramos_guardados(inicio, fin):
    """Ratos con rayos guardados entre dos horas, para la línea amarilla de la barra inferior.

    Devuelve ([[desde, hasta, número de regiones con datos], …], texto). Los huecos no se
    rellenan: donde no hay tramo, no hay datos.
    """
    try:
        cobertura = leer_cobertura() or ()
    except (sqlite3.Error, OSError):
        registro.warning("No se pudo leer la cobertura de rayos", exc_info=True)
        return [], "Error al leer los rayos"
    recortada = [
        (region, max(desde, inicio), min(hasta, fin))
        for region, desde, hasta in cobertura if desde < fin and hasta > inicio
    ]
    cortes = sorted({hora for _, desde, hasta in recortada for hora in (desde, hasta)})
    tramos = []
    for desde, hasta in zip(cortes, cortes[1:]):
        regiones = len({r for r, i, f in recortada if i <= desde and f >= hasta})
        if regiones:
            tramos.append([desde, hasta, regiones])
    texto = " · ".join(
        f"{region}: {_duracion(sum(f - i for r, i, f in recortada if r == region))}" for region in REGIONES
    )
    if any(regiones < len(REGIONES) for *_, regiones in tramos):
        texto += "\nAmarillo apagado: solo una de las dos zonas"
    return tramos, f"Rayos guardados (amarillo) · {texto}"


def obtener_rayos(datos, tiempo):
    """(rayos de la franja o None, mensaje para el panel). Un fallo no afecta al resto del visor."""
    if not st.session_state.get("mostrar_rayos_mapa", True):
        return None, ""
    ahora = int(time.time())
    fin = int(pd.Timestamp(tiempo, tz="UTC").timestamp())
    inicio = fin - MINUTOS_FRANJA * 60
    try:
        cobertura = leer_cobertura()
        if cobertura is None:
            return None, "Rayos: usa el recopilador v4.32 o posterior"
        # La franja más reciente puede estar aún en curso.
        avisos = {
            region: aviso_region([i[1:] for i in cobertura if i[0] == region], inicio, min(fin, ahora), ahora)
            for region in REGIONES
        }
        franja = f"{pd.Timestamp(inicio, unit='s'):%H:%M}–{pd.Timestamp(fin, unit='s'):%H:%M} UTC"
        if all("sin datos" in aviso for aviso in avisos.values()):
            # Sin datos no se puede decir que no hubo rayos.
            return None, f"Sin datos de rayos · {franja}"
        paquetes = datos.get("paquetes")
        # Con paquetes, el navegador ya tiene los rayos: aquí solo se cuentan.
        tabla = TABLA_VACIA if paquetes else leer_franja(inicio, fin, tuple(datos["bbox"]), cobertura)
    except (sqlite3.Error, OSError):
        registro.warning("No se pudieron leer los rayos", exc_info=True)
        return None, "Error al leer los rayos"
    total = paquetes["rayos"].get(fin, 0) if paquetes else len(tabla)
    cantidad = "Sin rayos" if not total else "1 rayo" if total == 1 else f"{total:,} rayos".replace(",", ".")
    return tabla, " · ".join(
        [f"{cantidad} · {franja}"]
        + [f"{region}: {aviso}" for region, aviso in avisos.items() if aviso]
    )


def crear_capas_rayos(tabla, tiempo):
    """Una capa por tramo de la franja, del más antiguo al más reciente (queda encima)."""
    minutos = (pd.Timestamp(tiempo, tz="UTC") - tabla["hora"]).dt.total_seconds() / 60
    # Nombres cortos: estas columnas viajan al navegador en cada clic.
    # «e» y «r» deciden qué parte de la tarjeta emergente se ve (web/tarjeta_rayo.html y estilos.css).
    puntos = pd.DataFrame({
        "lon": tabla["lon"].round(3),
        "lat": tabla["lat"].round(3),
        "h": tabla["hora"].dt.strftime("%H:%M:%S"),
        "s": tabla["satelite"].map(SATELITES),
        "e": "none",
        "r": "si",
    })
    capas = []
    for desde, hasta, color in reversed(TRAMOS):
        en_tramo = (minutos >= desde) & (minutos < hasta)
        capas.append(pdk.Layer(
            "IconLayer",
            id=f"capa-rayos-{desde}",
            data=puntos[en_tramo],
            get_position="[lon, lat]",
            icon_atlas=pdk.types.String(_SVG_RAYO),
            icon_mapping={"rayo": {"x": 0, "y": 0, "width": 64, "height": 64, "mask": True}},
            get_icon="'rayo'",
            get_color=[*color, round(255 * OPACIDAD_RAYOS)],
            # «common» se dobla en cada nivel de zoom, como los símbolos (mapa.py).
            get_size=PIXELES_RAYO_CERCA / 2 ** ZOOM_RAYO_GRANDE,
            size_units=pdk.types.String("common"),
            size_min_pixels=PIXELES_RAYO_LEJOS,
            size_max_pixels=PIXELES_RAYO_CERCA,
            pickable=True,
        ))
    return capas
