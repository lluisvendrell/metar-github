"""Componente de teclado y HUD flotante, y guía de bienvenida."""

import json
import os
import shutil
from datetime import datetime, timezone

import streamlit as st
import streamlit.components.v1 as components

from .boyas_descarga import CON_PUERTOS_DEL_ESTADO
from .cabecera import VERSION
from .cache import CARPETA_COMPONENTE, NOMBRE_COMPONENTE, obtener_icono_base64
from .estado import OPCIONES_VARIABLES, nombre_variable
from .leyendas import html_leyenda
from .luna import luna_del_lugar, poner_luna
from .paneles import CLAVES_VARIABLES
from .rutas import CARPETA_WEB, leer_web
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


ICONOS_GUIA = ("sol.svg", "sol_nubes.svg", "tsra.svg", "sn.svg", "luna.svg")  # la luna, la última
LATITUD_LUNA_GUIA = 40


def mostrar_bienvenida_inicial():
    """Guía flotante con el uso y las fuentes, y botón «Guía y fuentes» para reabrirla.

    Se envía en cada ejecución para que el botón siga vivo; la guía solo se abre sola al
    cargar la página. «No mostrar al abrir» se guarda en el navegador (localStorage).
    Los avisos oficiales, los ciclones y las boyas se citan solo si el visor los lleva.
    """
    ahora = datetime.now(timezone.utc)
    iconos = [obtener_icono_base64(nombre) for nombre in ICONOS_GUIA]
    # La misma luna que el mapa, con la fase de hoy y como se ve desde España.
    iconos[-1] = poner_luna(iconos[-1], *luna_del_lugar(ahora, LATITUD_LUNA_GUIA))
    datos = {
        "version": VERSION,
        "anio": ahora.year,
        "avisos": (CARPETA_WEB.parent / "avisos.py").is_file(),
        "boyas": (CARPETA_WEB.parent / "boyas.py").is_file(),
        "puertos": CON_PUERTOS_DEL_ESTADO,
        "ciclones": (CARPETA_WEB.parent / "ciclones.py").is_file(),
        "iconos": iconos,
    }
    html = leer_web("bienvenida.html").replace("__GUIA_DATOS__", json.dumps(datos, ensure_ascii=False))
    components.html(html, height=1, width=1, scrolling=False)
