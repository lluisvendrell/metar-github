"""Arranque del visor METAR en Streamlit Community Cloud.

Pone en marcha el recopilador, espera a los primeros METAR y abre el visor. En tu PC no hace
falta: allí sigue valiendo iniciar_metar.bat.
"""

import os
import time

import streamlit as st

from visor_metar.nube import hay_metar, mantener_recopilador, version_mas_alta
from visor_metar.rutas import RAIZ


SEGUNDOS_ESPERA = 180

os.chdir(RAIZ)  # la base y el catálogo se buscan en la carpeta del programa
mantener_recopilador()

if not hay_metar():
    st.set_page_config(page_title="METAR Global", page_icon="☀️", layout="wide")
    with st.spinner("Descargando los METAR de todo el mundo. La primera vez tarda un poco…"):
        limite = time.monotonic() + SEGUNDOS_ESPERA
        while not hay_metar() and time.monotonic() < limite:
            time.sleep(1)
    if hay_metar():
        st.rerun()
    st.error("NOAA no ha entregado los METAR. El recopilador sigue intentándolo cada 5 minutos: "
             "recarga la página dentro de un rato.")
    st.stop()

# El visor se ejecuta tal cual, sin cambiarlo: para actualizarlo basta con subir la versión nueva.
_visor = version_mas_alta("visor_metar_radar_svg_v*.py")
exec(compile(_visor.read_text(encoding="utf-8"), str(_visor), "exec"),
     {"__name__": "__main__", "__file__": str(_visor)})
