"""Cachés en memoria, con tope de tamaño, y carga de iconos SVG."""

import base64
import hashlib
import logging
import mimetypes
import os
import threading

import streamlit as st

from .luna import poner_luna
from .rutas import RAIZ


registro = logging.getLogger("visor_metar")

# Carpeta que Streamlit ya sirve para el HUD; los iconos se copian en su subcarpeta «iconos».
CARPETA_COMPONENTE = os.path.join(RAIZ, "_componente_teclado_metar_v24")
NOMBRE_COMPONENTE = "capturar_tecla_temporal_metar_v24"
URL_ICONOS = f"component/visor_metar.componente.{NOMBRE_COMPONENTE}/iconos"
# En algunos Windows el registro asocia .svg a otro tipo y la tarjeta no lo dibujaría.
mimetypes.add_type("image/svg+xml", ".svg")


class CacheLimitada(dict):
    """Diccionario con tope: al llenarse descarta las entradas más antiguas."""

    def __init__(self, maximo):
        super().__init__()
        self.maximo = maximo
        self._candado = threading.Lock()  # la caché se comparte entre sesiones

    def __setitem__(self, clave, valor):
        with self._candado:
            super().__setitem__(clave, valor)
            while len(self) > self.maximo:
                super().pop(next(iter(self)), None)


MAX_INSTANTES_SESION = 24


@st.cache_resource
def obtener_cache_renderizado_ram():
    """Caché persistente en RAM del servidor para iconos, datos de estación y curvas."""
    return {
        "icon_data": {},
        # Metadatos de estación reutilizados entre todos los instantes.
        "estaciones_estables": {},
        # Solo datos dependientes del METAR/instante; no duplica nombre ni coordenadas.
        # No dependen de la variable elegida.
        "nodos_estacion": CacheLimitada(12000),
        # Curva de 36 h de cada estación y magnitud, sin el cursor de la hora elegida.
        "curvas_36h": CacheLimitada(6000),
    }


@st.cache_data(show_spinner=False)
def obtener_icono_base64(nombre_archivo):
    """Carga el SVG local; si falta el archivo, usa el interrogante rojo de diagnóstico."""
    carpeta_iconos = os.path.join(RAIZ, "icon_svg_fixed")
    ruta = os.path.join(carpeta_iconos, nombre_archivo)
    if not os.path.isfile(ruta):
        ruta = os.path.join(carpeta_iconos, "interrogante_rojo.svg")
    if os.path.isfile(ruta):
        try:
            with open(ruta, "rb") as archivo_svg:
                contenido = archivo_svg.read().lstrip(b"\xef\xbb\xbf")
            encoded = base64.b64encode(contenido).decode("ascii")
            return f"data:image/svg+xml;base64,{encoded}"
        except OSError:
            pass
    svg_interrogante = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 64 64">'
        '<circle cx="32" cy="32" r="25" fill="#FFFFFF" stroke="#777777" stroke-width="3"/>'
        '<path d="M23 23.5c.8-6.3 5.1-9.8 11.2-9.8 6.3 0 10.7 3.9 10.7 9.6 0 4.7-2.8 7.2-7.1 10.2-3.7 2.6-5.1 4.4-5.1 8.2" fill="none" stroke="#D62828" stroke-width="5" stroke-linecap="round"/>'
        '<circle cx="32.6" cy="49.5" r="2.9" fill="#D62828"/></svg>'
    ).encode("utf-8")
    return "data:image/svg+xml;base64," + base64.b64encode(svg_interrogante).decode("ascii")


def publicar_icono(uri):
    """Guarda el SVG donde Streamlit lo sirve y devuelve su dirección, corta.

    Así cada estación lleva solo la dirección y el navegador pide el dibujo una vez.
    El nombre depende del contenido: si se cambia un icono, no queda el antiguo en caché.
    """
    contenido = base64.b64decode(uri.split(",", 1)[1])
    nombre = hashlib.sha256(contenido).hexdigest()[:16] + ".svg"
    carpeta = os.path.join(CARPETA_COMPONENTE, "iconos")
    ruta = os.path.join(carpeta, nombre)
    try:
        if not os.path.isfile(ruta) or os.path.getsize(ruta) != len(contenido):
            os.makedirs(carpeta, exist_ok=True)
            with open(ruta, "wb") as archivo_svg:
                archivo_svg.write(contenido)
    except OSError:
        registro.warning("No se pudo publicar un icono; se envía incrustado", exc_info=True)
        return uri
    return f"{URL_ICONOS}/{nombre}"


def obtener_icon_data_cacheado(nombre_archivo, luna=None):
    """Devuelve el diccionario icon_data reutilizando la misma referencia en RAM por icono SVG.

    luna: lo que da luna_del_lugar, con lo que se dibuja la luna del icono; None deja el SVG como está.
    """
    cache_iconos = obtener_cache_renderizado_ram()["icon_data"]
    nombre = nombre_archivo or "unknown.svg"
    clave = (nombre, luna)
    icon_obj = cache_iconos.get(clave)
    if icon_obj is None:
        uri = obtener_icono_base64(nombre)
        icon_obj = {
            "url": publicar_icono(poner_luna(uri, *luna) if luna else uri),
            "width": 100,
            "height": 100,
            "anchorY": 50,
        }
        cache_iconos[clave] = icon_obj
    return icon_obj
