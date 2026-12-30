"""Componente de teclado y HUD flotante, y guía de bienvenida."""

import json
import os
import shutil
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from .cache import CARPETA_COMPONENTE, NOMBRE_COMPONENTE
from .estado import OPCIONES_VARIABLES, nombre_variable
from .leyendas import html_leyenda
from .paneles import CLAVES_VARIABLES
from .rutas import CARPETA_WEB, RAIZ, leer_web
from .paises import PAISES_MAPA


@st.cache_resource
def inicializar_componente_teclado():
    ruta_dir = CARPETA_COMPONENTE
    os.makedirs(ruta_dir, exist_ok=True)
    archivo_html = os.path.join(ruta_dir, "index.html")
    html_componente_actual = leer_web("hud.html").replace(
        "/*__BUCLE_RADAR_JS__*/", leer_web("bucle_radar.js")
    ).replace(
        "/*__SATELITE_JS__*/", leer_web("satelite.js")
    ).replace(
        "/*__SATELITE_HILO_JS__*/", leer_web("satelite_hilo.js")
    ).replace(
        "/*__ALIGERADO_JS__*/", leer_web("aligerado.js")
    ).replace(
        "/*__CONTORNO_JS__*/", leer_web("contorno.js")
    ).replace(
        "__LEYENDAS_JSON__", json.dumps({v: html_leyenda(v) for v in OPCIONES_VARIABLES}, ensure_ascii=False)
    ).replace(
        "__NOMBRES_JSON__",
        json.dumps({v: [CLAVES_VARIABLES[v], nombre_variable(v)] for v in OPCIONES_VARIABLES}, ensure_ascii=False),
    ).replace(
        "__PAISES_HUD_JSON__", json.dumps(list(PAISES_MAPA.keys()), ensure_ascii=False)
    )
    necesita_escritura = True
    if os.path.exists(archivo_html):
        try:
            with open(archivo_html, "r", encoding="utf-8") as f:
                if f.read() == html_componente_actual:
                    necesita_escritura = False
        except OSError:
            pass
    if necesita_escritura:
        with open(archivo_html, "w", encoding="utf-8") as f:
            f.write(html_componente_actual)
    # satelite.js lo pide al encender la capa, para dibujar las fronteras encima.
    shutil.copyfile(CARPETA_WEB / "contornos.json", os.path.join(ruta_dir, "contornos.json"))
    return components.declare_component(NOMBRE_COMPONENTE, path=ruta_dir)


PREF_BIENVENIDA_PATH = Path(RAIZ) / ".bienvenida_prefs_v2.json"


def _bienvenida_oculta():
    """Respeta la preferencia en disco de versiones anteriores, si existe."""
    try:
        datos = json.loads(PREF_BIENVENIDA_PATH.read_text(encoding="utf-8"))
        return bool(datos.get("ocultar_bienvenida", False))
    except (OSError, ValueError, AttributeError):
        return False


def mostrar_bienvenida_inicial():
    """Abre la guía una vez por sesión, flotando sobre el visor y sin rerun al cerrarla.

    «No volver a mostrar» se guarda en el navegador (localStorage).
    """
    if st.session_state.get("bienvenida_mostrada") or _bienvenida_oculta():
        return
    st.session_state["bienvenida_mostrada"] = True
    components.html(leer_web("bienvenida.html"), height=1, width=1, scrolling=False)
