"""Lectura de METAR y radar para el visor, actualización automática y carga por zona."""

import gc
import logging
import time
from datetime import datetime, timezone

import streamlit as st

from .cache import MAX_INSTANTES_SESION, CacheLimitada
from .datos_metar import (
    ErrorLecturaMetar,
    construir_eje_temporal,
    filtrar_oacis_por_bounding_box,
    obtener_historico_metars,
    ultimo_metar_guardado,
)
from .estado import EstacionesPorHora, reubicar_hora
from .paquetes import DIRECCION, leer_manifiesto
from .radar import cargar_metadatos_radar_rainviewer


registro = logging.getLogger("visor_metar")

SEGUNDOS_REFRESCO = 600  # cada cuánto se releen solos los METAR y el radar
MARGEN_ZONA = 0.25  # parte del ancho y del alto visibles que se carga de más por cada lado


def obtener_instantaneas(bbox, registros, max_dt):
    """Horas ya preparadas de esta sesión; se descartan al cambiar la zona o los METAR."""
    clave = (
        "instantaneas_metar_" + "_".join(f"{v:.1f}" for v in bbox[:4])
        # La firma cambia al llegar METAR nuevos o tardíos: no se reutilizan instantes viejos.
        + f"_{max_dt.isoformat()}_{sum(map(len, registros.values()))}"
    )
    for antigua in [
        k for k in st.session_state
        if str(k).startswith("instantaneas_metar_") and k != clave
    ]:
        del st.session_state[antigua]
    return st.session_state.setdefault(clave, CacheLimitada(MAX_INSTANTES_SESION))


def _leer_radar():
    try:
        return cargar_metadatos_radar_rainviewer()
    except Exception:
        # Sin radar el visor sigue funcionando; el panel lo indica.
        registro.warning("RainViewer no disponible", exc_info=True)
        return None, []


def lista_vigente():
    """Los paquetes que puede usar esta visita, o None.

    mapa_rapido lo pone el programa principal: uno anterior a la v3.16 sigue dibujando con Python.
    """
    if not st.session_state.get("mapa_rapido") or st.session_state.get("sin_paquetes"):
        return None
    return leer_manifiesto()


def leer_paquetes(lista):
    """Horas y radar cuando los METAR van en paquetes: aquí no se lee ni se guarda ninguno."""
    host_radar, frames_radar = _leer_radar()
    st.session_state["ultimo_metar"] = datetime.fromisoformat(lista["ultimo_metar"])
    cuentas = EstacionesPorHora({datetime.fromtimestamp(h["t"], timezone.utc): h["n"] for h in lista["horas"]})
    return {
        "registros": {},
        "indice_30m": cuentas,
        "tiempos": [t.replace(tzinfo=None) for t in cuentas],
        "instantaneas": {},
        "host_radar": host_radar,
        "frames_radar": frames_radar,
        "proxima_lectura": time.monotonic() + SEGUNDOS_REFRESCO - 5,
        "paquetes": {
            "para_navegador": {"carpeta": DIRECCION, **{c: lista[c] for c in ("lista", "estaciones", "iconos")}},
            "archivos": {h["t"]: h["h"] for h in lista["horas"]},
            "rayos": {h["t"]: h["nr"] for h in lista["horas"]},
        },
    }


def leer_observaciones(aeropuertos, bbox):
    """METAR de la zona y radar disponibles ahora; None si no hay ningún METAR."""
    lista = lista_vigente()
    if lista:
        return leer_paquetes(lista)
    # Streamlit repasa toda la memoria tras cada acción (gc.collect), y con decenas de miles
    # de METAR eso retiene el mapa ya listo. Se dejan fuera del repaso hasta la próxima lectura.
    gc.unfreeze()
    registros, max_dt = obtener_historico_metars(
        filtrar_oacis_por_bounding_box(aeropuertos, bbox), horas=36, bbox=bbox
    )
    if not max_dt:
        return None
    host_radar, frames_radar = _leer_radar()
    indice_30m, tiempos = construir_eje_temporal(registros, max_dt)
    # De todo el mundo, no de la zona: en una con pocas estaciones es normal que el último
    # informe tenga horas, y eso no significa que el recopilador esté parado.
    st.session_state["ultimo_metar"] = ultimo_metar_guardado() or max_dt
    gc.freeze()
    return {
        "registros": registros,
        "indice_30m": indice_30m,
        "tiempos": tiempos,
        "instantaneas": obtener_instantaneas(bbox, registros, max_dt),
        "host_radar": host_radar,
        "frames_radar": frames_radar,
        "paquetes": None,
        # Unos segundos de margen: el temporizador del navegador no es exacto.
        "proxima_lectura": time.monotonic() + SEGUNDOS_REFRESCO - 5,
    }


def refrescar_datos(datos):
    """Si toca, relee METAR y radar sin recargar la página ni mover el mapa."""
    lista = lista_vigente()
    usados = datos.get("paquetes")
    if time.monotonic() < datos["proxima_lectura"] and (
            (usados and usados["para_navegador"]["lista"]) == (lista and lista["lista"])):
        return
    try:
        nuevos = leer_observaciones(datos["aeropuertos"], datos["bbox"])
    except ErrorLecturaMetar:
        registro.warning("No se pudieron refrescar los METAR", exc_info=True)
        nuevos = None
    if nuevos is None:
        # Se mantiene lo que hay en pantalla y se reintenta más tarde.
        datos["proxima_lectura"] = time.monotonic() + 60
        return
    reubicar_hora(datos, nuevos)
    datos.update(nuevos)


def zona_para_vista(limites):
    """Zona que se carga para una vista [oeste, sur, este, norte], con margen alrededor."""
    oeste, sur, este, norte = limites
    ancho, alto = este - oeste, norte - sur
    lon_min, lon_max = oeste - ancho * MARGEN_ZONA, este + ancho * MARGEN_ZONA
    if lon_max - lon_min >= 340.0:
        return (-90.0, 90.0, -180.0, 180.0, True)
    return (
        max(-90.0, sur - alto * MARGEN_ZONA), min(90.0, norte + alto * MARGEN_ZONA),
        lon_min, lon_max, False,
    )


def olvidar_zona_pedida():
    """La vista vuelve a ser la del país o estación elegidos."""
    st.session_state.pop("zona_pedida", None)
    st.session_state.pop("vista_radar", None)


def anotar_zona_pedida(evento):
    """Guarda la vista que pide el navegador; sigue pendiente aunque otra tecla interrumpa la carga."""
    if not isinstance(evento, dict) or evento.get("tecla") != "MoverMapa":
        return
    if evento.get("instante") == st.session_state.get("ultima_zona_instante"):
        return
    st.session_state["ultima_zona_instante"] = evento.get("instante")
    st.session_state["zona_pedida"] = (evento["limites"], evento["centro"])


def cargar_zona_pedida(datos):
    """Sustituye los METAR cargados por los de la zona a la que se ha movido el mapa."""
    pedida = st.session_state.get("zona_pedida")
    if pedida is None:
        return
    limites, centro = pedida
    bbox = zona_para_vista(limites)
    if datos.get("paquetes"):
        # Las estaciones ya están todas en el navegador: la zona es solo para los avisos.
        datos["bbox"] = bbox
        if centro is None:
            st.session_state.pop("vista_radar", None)
        else:
            st.session_state["vista_radar"] = centro
        del st.session_state["zona_pedida"]
        return
    try:
        nuevos = leer_observaciones(datos["aeropuertos"], bbox)
    except ErrorLecturaMetar:
        # El navegador lo vuelve a pedir pasados unos segundos.
        registro.warning("No se pudo cargar la zona del mapa", exc_info=True)
        del st.session_state["zona_pedida"]
        return
    if nuevos is not None:
        # Cada zona tiene su última hora: se mantiene la elegida si también existe en esta.
        elegida = st.session_state["selected_time"]
        st.session_state["selected_time"] = min(
            max(elegida, nuevos["tiempos"][0]), nuevos["tiempos"][-1]
        )
        datos.update(nuevos)
    # Sin METAR (en pleno océano) se conserva lo cargado, pero la zona ya está consultada.
    datos["bbox"] = bbox
    if centro is None:
        # País o estación elegidos: el radar usa la vista del propio mapa.
        st.session_state.pop("vista_radar", None)
    else:
        st.session_state["vista_radar"] = centro
    del st.session_state["zona_pedida"]
