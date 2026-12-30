"""Centrado del mapa en un país o región: el territorio entero, en el centro de la pantalla."""

import json
import math
import time

import streamlit as st

from .rutas import leer_web


PANTALLA_SUPUESTA = (1400, 820)  # hasta que el navegador dice cuánto mide el mapa
# (latitud, longitud, zoom) al abrir: Europa, en el hueco que dejan el panel y la barra de la hora.
VISTA_INICIAL = (40.9, 4.6, 4.2)
VISTA_INICIAL_MOVIL = (43.5, 3.5, 3.6)
ANCHO_MOVIL, ALTO_MOVIL = 760, 500  # como en web/estilos.css
MARGEN_LATERAL = 290  # sin panel, el buscador tapa la esquina izquierda; igual a la derecha, para centrar
MARGEN_VERTICAL = 30
# El mapa ocupa toda la ventana y los paneles flotan encima: se centra en la parte libre.
MARGEN_JUNTO_AL_PANEL = 24
MARGEN_DERECHO_CON_PANEL = 64  # botones de zoom
MARGEN_BARRA_HORA = 108
# En el teléfono los paneles van arriba y abajo, a todo lo ancho (izquierdo, superior, derecho, inferior).
MARGENES_MOVIL = (18, 112, 18, 140)
MARGENES_MOVIL_TUMBADO = (24, 60, 52, 96)
# Los países diminutos no se acercan más, para que se vea lo que tienen alrededor.
ZOOM_MAXIMO_ENCUADRE = 9.0
ZOOM_MINIMO_ENCUADRE = 2.0


@st.cache_resource(show_spinner=False)
def cargar_contornos():
    """ISO3 -> caja (oeste, sur, este, norte) y contorno. Lo crea herramientas/generar_contornos.py."""
    return json.loads(leer_web("contornos.json"))


def _mercator_y(lat):
    r = math.radians(max(-85.05, min(85.05, lat)))
    return (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2


def es_movil():
    """El navegador dice que es un teléfono. Las tabletas usan el diseño del ordenador."""
    try:
        return "Mobi" in (st.context.headers.get("User-Agent") or "")
    except Exception:  # sin navegador, como en las pruebas
        return False


def vista_inicial():
    return VISTA_INICIAL_MOVIL if es_movil() else VISTA_INICIAL


def margenes_libres(tapado=0, pantalla=None):
    """(izquierdo, superior, derecho, inferior) que ocupan los paneles; tapado: borde del lateral, en px."""
    if pantalla and pantalla[0] <= ANCHO_MOVIL:
        return MARGENES_MOVIL
    if pantalla and pantalla[1] <= ALTO_MOVIL and es_movil():
        return MARGENES_MOVIL_TUMBADO
    if tapado:
        return tapado + MARGEN_JUNTO_AL_PANEL, MARGEN_VERTICAL, MARGEN_DERECHO_CON_PANEL, MARGEN_BARRA_HORA
    return MARGEN_LATERAL, MARGEN_VERTICAL, MARGEN_LATERAL, MARGEN_BARRA_HORA


def ajustar_margenes(margenes, pantalla):
    """En ventanas pequeñas los márgenes encogen: siempre queda más de media pantalla útil."""
    izquierdo, superior, derecho, inferior = margenes
    ancho, alto = pantalla
    en_x = min(1, ancho * 0.45 / max(izquierdo + derecho, 1))
    # En el teléfono sobra alto, y tapados quedan solo los bordes.
    en_y = min(1, alto * (0.45 if ancho <= ANCHO_MOVIL or alto <= ALTO_MOVIL else 0.25) / max(superior + inferior, 1))
    return izquierdo * en_x, superior * en_y, derecho * en_x, inferior * en_y


def desvio_del_centro(margenes):
    """Píxeles (derecha, abajo) entre el centro de la ventana y el de la parte libre."""
    izquierdo, superior, derecho, inferior = margenes
    return (izquierdo - derecho) / 2, (superior - inferior) / 2


def desplazar_centro(lat, lon, zoom, desvio):
    """Centro del mapa con el que (lat, lon) aparece a ese desvío del centro de la ventana."""
    mundo = 512 * 2 ** zoom
    y = _mercator_y(lat) - desvio[1] / mundo
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y))))
    return lat, (lon - desvio[0] / mundo * 360 + 180) % 360 - 180


def encuadrar(caja, pantalla=None, zoom_maximo=ZOOM_MAXIMO_ENCUADRE, margenes=None):
    """(latitud, longitud, zoom) con los que la caja queda centrada y entera en la parte libre."""
    oeste, sur, este, norte = caja
    ancho, alto = pantalla or PANTALLA_SUPUESTA
    arriba, abajo = _mercator_y(norte), _mercator_y(sur)
    margenes = ajustar_margenes(margenes or margenes_libres(), (ancho, alto))
    util_x = ancho - margenes[0] - margenes[2]
    util_y = alto - margenes[1] - margenes[3]
    escala = min(
        util_x / max((este - oeste) / 360, 1e-9),
        util_y / max(abajo - arriba, 1e-9),
    )
    zoom = max(ZOOM_MINIMO_ENCUADRE, min(zoom_maximo, math.log2(escala / 512)))
    # El centro va a media altura del dibujo, no de los grados: el mapa estira el norte.
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - (arriba + abajo)))))
    lat, lon = desplazar_centro(lat, (oeste + este) / 2, zoom, desvio_del_centro(margenes))
    return round(lat, 5), round(lon, 5), round(zoom, 3)


def limites_visibles(lat, lon, zoom, pantalla=None):
    """Lo que se ve con ese centro y zoom: [oeste, sur, este, norte]."""
    ancho, alto = pantalla or PANTALLA_SUPUESTA
    mundo = 512 * 2 ** zoom
    y = _mercator_y(lat)
    norte, sur = (
        math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * min(1, max(0, y + signo * alto / 2 / mundo))))))
        for signo in (-1, 1)
    )
    medio = ancho / 2 / mundo * 360
    return [lon - medio, sur, lon + medio, norte]


def acercar_a_punto(lat, lon, zoom):
    """Lleva el mapa a una estación, en el centro de la parte libre; devuelve su desvío en píxeles."""
    pantalla = st.session_state.get("pantalla_mapa") or PANTALLA_SUPUESTA
    margenes = margenes_libres(st.session_state.get("panel_tapa", 0), pantalla)
    desvio = desvio_del_centro(ajustar_margenes(margenes, pantalla))
    mover_vista(*desplazar_centro(lat, lon, zoom, desvio), zoom)
    return desvio


def mover_vista(lat, lon, zoom):
    """Lleva el mapa a otra vista; las estaciones de la zona se cargan en el mismo ciclo.

    No hace falta volver a ejecutar todo el programa: eso tardaba segundos y, mientras,
    Streamlit perdía los clics en el HUD.
    """
    estado = st.session_state
    # Streamlit solo mueve el mapa por los valores que cambian: sin esta diferencia invisible,
    # tras arrastrarlo no volvería al mismo sitio, o conservaría el zoom del ratón.
    estado["_movimientos"] = estado.get("_movimientos", 0) % 1000 + 1
    minucia = estado["_movimientos"] * 1e-9
    estado["lat_centro"] = float(lat) + minucia
    estado["lon_centro"] = float(lon) + minucia
    estado["zoom_mapa"] = float(zoom) + minucia
    limites = limites_visibles(lat, lon, zoom, estado.get("pantalla_mapa"))
    estado["zona_pedida"] = (limites, None)
    estado["vista_por_mostrar"] = True


def anotar_pantalla(evento):
    """Guarda el tamaño del mapa, que el navegador adjunta a cada acción."""
    pantalla = evento.get("pantalla") if isinstance(evento, dict) else None
    if pantalla and len(pantalla) == 2 and min(pantalla) >= 200:
        st.session_state["pantalla_mapa"] = (float(pantalla[0]), float(pantalla[1]))
        st.session_state["panel_tapa"] = float(evento.get("panel_tapa") or 0)


def centrar_en_area(etiqueta, paises, codigos_iso3):
    """Lleva el mapa al país o región elegidos y pide su contorno."""
    area = paises[etiqueta]
    iso3 = codigos_iso3.get(etiqueta)
    caja = area.get("caja") or cargar_contornos().get(iso3, {}).get("caja")
    if caja:
        lat, lon, zoom = encuadrar(
            caja, st.session_state.get("pantalla_mapa"), max(ZOOM_MAXIMO_ENCUADRE, area["zoom"]),
            margenes_libres(st.session_state.get("panel_tapa", 0), st.session_state.get("pantalla_mapa")),
        )
    else:
        lat, lon, zoom = area["lat"], area["lon"], area["zoom"]
    mover_vista(lat, lon, zoom)
    st.session_state["ultimo_pais_seleccionado"] = etiqueta
    st.session_state["busqueda_iso3_activo"] = iso3
    st.session_state["animacion_estacion_ts"] = None
    st.session_state["animacion_contorno_pais_ts"] = time.time_ns()
