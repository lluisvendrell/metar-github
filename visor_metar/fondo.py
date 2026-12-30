"""Letra del programa y mapa de fondo con una lo más parecida posible."""

import json
import logging
import os

import requests
import streamlit as st

from .cache import CARPETA_COMPONENTE, NOMBRE_COMPONENTE


registro = logging.getLogger("visor_metar")

# La letra de todo el programa: la misma lista que --metar-letra en web/estilos.css.
LETRA = 'system-ui, -apple-system, "Segoe UI", Roboto, sans-serif'

URL_ESTILO = "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json"
NOMBRE_ESTILO = "mapa_fondo.json"
# El mapa solo admite letras de su propio servidor. Trae Montserrat y, de reserva, Open Sans,
# que es la más parecida a la del programa.
LETRA_DESCARTADA = "Montserrat"


def cambiar_letra(estilo):
    """Quita Montserrat de los nombres del mapa: pasan a su letra de reserva, Open Sans."""
    for capa in estilo["layers"]:
        letras = capa.get("layout", {}).get("text-font")
        if isinstance(letras, list):
            otras = [n for n in letras if not str(n).startswith(LETRA_DESCARTADA)]
            capa["layout"]["text-font"] = otras or letras
    return estilo


@st.cache_resource(ttl=24 * 3600, show_spinner=False)
def estilo_mapa():
    """Dirección del estilo del mapa. Si algo falla, la original, con su propia letra."""
    try:
        respuesta = requests.get(URL_ESTILO, timeout=5)
        respuesta.raise_for_status()
        texto = json.dumps(cambiar_letra(respuesta.json()), ensure_ascii=False, separators=(",", ":"))
        os.makedirs(CARPETA_COMPONENTE, exist_ok=True)
        ruta = os.path.join(CARPETA_COMPONENTE, NOMBRE_ESTILO)
        with open(ruta + ".tmp", "w", encoding="utf-8") as archivo:
            archivo.write(texto)
        os.replace(ruta + ".tmp", ruta)
    except (requests.RequestException, OSError, ValueError, KeyError, TypeError, AttributeError):
        registro.warning("El mapa de fondo conserva su letra original", exc_info=True)
        return URL_ESTILO
    return f"component/visor_metar.componente.{NOMBRE_COMPONENTE}/{NOMBRE_ESTILO}"
