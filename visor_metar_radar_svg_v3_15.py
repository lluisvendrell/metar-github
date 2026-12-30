"""VISOR METAR v3.15 — Mapa meteorológico METAR mundial con Streamlit y PyDeck.

Ejecutar: streamlit run visor_metar_radar_svg_v3_15.py

Este archivo solo ordena la carga y el dibujo. El resto está en visor_metar/:
  aeropuertos, datos_metar   catálogo OurAirports y lectura de metar_clean (SQLite)
  instantes, sparkline       tabla de cada hora, tarjetas y serie de 36 h
  tarjeta                    textos de la tarjeta de estación
  dia_noche                  sol o luna según la posición de la estación
  luna                       fase de la luna e inclinación según la latitud
  encuadre                   centro y zoom de cada país y región
  radar, mapa, animaciones   RainViewer, capas de Deck.gl y resaltados
  aligerado                  qué estaciones caben en el mapa según el zoom
  rayos                      detecciones de satélite guardadas por el recopilador
  avisos, avisos_descarga    avisos oficiales de los servicios meteorológicos
  ciclones, ciclones_descarga  ciclones tropicales activos en el mundo
  boyas, boyas_descarga      olas, agua y viento medidos por boyas
  buscador, paneles, leyendas, cabecera   interfaz
  refresco                   lectura inicial, actualización automática y carga por zona
  estado, componente         sesión, atajos y HUD flotante
  colores, cache, paises, rutas           piezas comunes
  web/                       HTML, CSS y JavaScript
"""

import os
import logging
from datetime import timezone

import streamlit as st

from visor_metar.rutas import leer_web
from visor_metar.paises import CODIGOS_ISO3_PAISES_MAPA, PAISES_MAPA, completar_paises
from visor_metar.aeropuertos import (
    asegurar_base_datos,
    cargar_aeropuertos_mundo,
    crear_indice_aeropuertos,
    limpiar_catalogo,
)
from visor_metar.datos_metar import ErrorLecturaMetar, calcular_bounding_box_vista
from visor_metar.instantes import PrecargaVecinas, obtener_instantanea
from visor_metar.radar import (
    datos_bucle,
    localizar_frame_radar,
    texto_tramos_radar,
    tramos_radar,
)
from visor_metar.rayos import obtener_rayos, tramos_guardados
from visor_metar.avisos import mantener_avisos, obtener_avisos
from visor_metar.boyas import mantener_boyas, obtener_boyas
from visor_metar.ciclones import mantener_ciclones, obtener_ciclones
from visor_metar.animaciones import mostrar_animacion_pendiente
from visor_metar.componente import inicializar_componente_teclado, mostrar_bienvenida_inicial
from visor_metar.encuadre import anotar_pantalla, es_movil, vista_inicial
from visor_metar.estado import aplicar_evento, inicializar_estado, texto_desfase
from visor_metar.refresco import (
    SEGUNDOS_REFRESCO,
    anotar_zona_pedida,
    cargar_zona_pedida,
    leer_observaciones,
    olvidar_zona_pedida,
    refrescar_datos,
)
from visor_metar.buscador import mostrar_buscador
from visor_metar.paneles import (
    mostrar_cabecera_panel,
    mostrar_panel_avisos,
    mostrar_panel_boyas,
    mostrar_panel_ciclones,
    mostrar_panel_opciones,
    mostrar_panel_radar,
    modo_satelite,
    mostrar_panel_rayos,
    mostrar_panel_satelite,
    mostrar_panel_variable,
)
from visor_metar.satelite import consultar_satelite, horas_satelite
from visor_metar.mapa import construir_mapa, construir_mapa_base
from visor_metar.cabecera import VERSION, mostrar_aviso_datos_atrasados, mostrar_cabecera, reservar_cabecera


registro = logging.getLogger("visor_metar")

# Configuración inicial de Streamlit (debe ser la primera orden de st).
CLAVE_TECLADO = "captura_teclas_tiempo_metar"
_directorio_programa = os.path.dirname(os.path.abspath(__file__))
_rutas_icono_pestana = (
    os.path.join(_directorio_programa, "icon_svg_fixed", "favicon.svg"),
    os.path.join(_directorio_programa, "favicon.svg"),
    os.path.join(_directorio_programa, "sol.svg"),
    os.path.join(_directorio_programa, "icon_svg_fixed", "sol.svg"),
    os.path.join(_directorio_programa, "icon_metar_fixed", "sol.svg"),
)
_icono_pestana = next(
    (ruta for ruta in _rutas_icono_pestana if os.path.isfile(ruta)),
    "☀️",
)
st.set_page_config(
    page_title="METAR Global",
    page_icon=_icono_pestana,
    layout="wide",
    initial_sidebar_state="collapsed" if es_movil() else "expanded",  # en el teléfono taparía el mapa
)

cabecera_principal = st.empty()
reservar_cabecera(cabecera_principal)
panel_espera_principal = st.empty()

# Barra de carga discreta: acompaña la preparación real del visor y se retira
# cuando el mapa con datos meteorológicos ya está renderizado.
with panel_espera_principal.container(key="espera_visor"):
    st.markdown(
        '<div style="font-size:13px;font-weight:700;color:#E2E8F0;margin:2px 0 5px;">Cargando METAR Global</div>',
        unsafe_allow_html=True,
    )
    barra_carga_visor = st.progress(5, text="Abriendo el mapa…")

# Mapa base inmediato: se dibuja antes de abrir/consultar SQLite, cargar
# aeropuertos, construir GeoJSON o preparar las capas meteorológicas.
# El mismo placeholder y la misma key se actualizan después con el mapa real.
inicializar_componente_teclado()  # antes del mapa: sirve también el estilo del fondo
inicio_principal = st.empty()
try:
    inicio_principal.pydeck_chart(
        construir_mapa_base(),
        width="stretch",
        height=1000,  # web/estilos.css lo ajusta a la pantalla
        key="mapa_paises_evento",
    )
except Exception:
    # Si el navegador no puede inicializar PyDeck todavía, al menos mantiene
    # una superficie de mapa oscura en vez de dejar toda la zona vacía.
    inicio_principal.markdown(
        """
        <div style="height:1000px;background:#101820;display:flex;align-items:center;
                    justify-content:center;color:#94A3B8;font:13px system-ui,-apple-system,Segoe UI,Roboto,sans-serif;">
          Abriendo el mapa…
        </div>
        """,
        unsafe_allow_html=True,
    )


# La guía flota sobre el mapa base mientras se cargan los datos.
mostrar_bienvenida_inicial()
st.markdown(f"<style>{leer_web('estilos.css')}</style>", unsafe_allow_html=True)


@st.fragment(run_every=SEGUNDOS_REFRESCO)
def renderizar_visor_metar(datos):
    """Parte interactiva: se repite en cada clic o tecla sin volver a leer la base.

    También se repite sola cada SEGUNDOS_REFRESCO, y entonces sí relee los datos.
    """
    precarga = st.session_state.setdefault("precarga_vecinas", PrecargaVecinas())
    precarga.cancelar()
    refrescar_datos(datos)
    evento_recibido = st.session_state.get(CLAVE_TECLADO) or {}
    anotar_pantalla(evento_recibido)
    anotar_zona_pedida(evento_recibido)
    paises = PAISES_MAPA.copy()
    codigos_iso3 = CODIGOS_ISO3_PAISES_MAPA.copy()
    tiempos = datos["tiempos"]
    inicializar_estado(tiempos, datos["indice_30m"])

    # La acción recibida se aplica antes de responder al navegador: si no, el HUD
    # mostraría la hora anterior a la que se acaba de elegir.
    aplicar_evento(
        evento_recibido, tiempos, tiempos.index(st.session_state["selected_time"]), paises, codigos_iso3
    )
    if st.session_state.pop("vista_por_mostrar", False):
        # Primero se mueve el mapa; los METAR llegan después.
        inicio_principal.pydeck_chart(
            construir_mapa_base(), width="stretch", height=1000, key="mapa_paises_evento"
        )
    # Antes de leer los METAR. Se envía siempre: si faltara en el ciclo siguiente, Streamlit
    # podría retirar el contorno antes de dibujarlo. Con el mismo contenido no se repite.
    mostrar_animacion_pendiente()
    cargar_zona_pedida(datos)
    tiempos = datos["tiempos"]
    inicializar_estado(tiempos, datos["indice_30m"])
    indice_tiempo = tiempos.index(st.session_state["selected_time"])
    inicio_eje, fin_eje = (int(t.replace(tzinfo=timezone.utc).timestamp()) for t in (tiempos[0], tiempos[-1]))
    tiempo = st.session_state["selected_time"]
    url_radar, mensaje_radar = localizar_frame_radar(
        tiempo, datos["host_radar"], datos["frames_radar"]
    )
    modo = modo_satelite()
    satelite, mensaje_satelite = consultar_satelite(modo, tiempo) if modo else (None, "")
    if satelite:
        satelite |= {"inicio": inicio_eje, "horas": horas_satelite(modo, tiempos, tiempo)}
    bucle = datos_bucle(datos["host_radar"], datos["frames_radar"], url_radar)
    horas_radar = [
        [max(desde, inicio_eje), hasta]
        for desde, hasta in tramos_radar(datos["frames_radar"]) if hasta >= inicio_eje
    ]
    tramos_rayos, texto_rayos = tramos_guardados(inicio_eje, fin_eje)
    datos["componente_teclado"](
        variable_activa=st.session_state["variable_elegida"],
        mostrar_etiquetas=bool(st.session_state["mostrar_etiquetas_mapa"]),
        hora_texto=st.session_state["selected_time"].strftime("%d/%m · %H:%M UTC"),
        desfase_texto=texto_desfase(st.session_state["selected_time"], tiempos[-1]),
        es_ultimo=(indice_tiempo == len(tiempos) - 1),
        indice_tiempo=indice_tiempo,
        total_tiempos=len(tiempos),
        base_tiempo_ms=inicio_eje * 1000,
        zona_cargada=list(datos["bbox"]),
        bucle_radar=bucle,
        satelite=satelite,
        cobertura={
            "radar": horas_radar, "rayos": tramos_rayos,
            "texto": f"{texto_tramos_radar(horas_radar)}\n{texto_rayos}",
        },
        secuencia_procesada=st.session_state["ultima_secuencia_teclado_metar"],
        secuencia_recibida=int(evento_recibido.get("secuencia", 0)),
        default=None,
        key=CLAVE_TECLADO,
    )

    # Panel lateral
    mostrar_cabecera_panel(VERSION)
    mostrar_buscador(datos["df_mundo"], paises, codigos_iso3)
    variable, con_tarjetas = mostrar_panel_variable()
    mostrar_panel_radar(bool(url_radar), mensaje_radar)
    rayos, mensaje_rayos = obtener_rayos(datos, tiempo)
    mostrar_panel_rayos(mensaje_rayos, tiempo)
    mostrar_panel_satelite(mensaje_satelite)
    avisos, mensaje_avisos, fuente_avisos = obtener_avisos(datos, tiempo)
    mostrar_panel_avisos(mensaje_avisos, fuente_avisos)
    ciclones, mensaje_ciclones = obtener_ciclones(tiempo)
    mostrar_panel_ciclones(mensaje_ciclones, bool(ciclones))
    boyas, mensaje_boyas = obtener_boyas(tiempo)
    mostrar_panel_boyas(mensaje_boyas, bool(boyas))
    mostrar_panel_opciones()

    # Datos de la hora elegida
    paquete = obtener_instantanea(datos, tiempo, variable, con_tarjetas)

    # Mapa y cabecera
    deck = construir_mapa(
        paquete["df"], variable, tiempo, con_tarjetas, url_radar, rayos, avisos, ciclones, boyas
    )
    mostrar_cabecera(cabecera_principal, len(paquete["df"]), bool(url_radar), mensaje_radar)
    inicio_principal.pydeck_chart(
        deck,
        width="stretch",
        height=1000,
        # Clave estable: evita destruir y volver a montar el canvas WebGL
        # en cada cambio de hora/variable (pantalla negra durante la carga).
        key="mapa_paises_evento",
    )
    panel_espera_principal.empty()

    # Las horas vecinas se preparan aparte, cuando se deja de pulsar.
    precarga.programar(datos, tiempo, variable, con_tarjetas)


def cargar_visor():
    """Lee aeropuertos, METAR y radar y muestra el visor, o el motivo por el que no puede."""
    olvidar_zona_pedida()
    asegurar_base_datos()
    mantener_avisos()
    mantener_ciclones()
    mantener_boyas()
    barra_carga_visor.progress(30, text="Aeropuertos…")
    df_mundo = cargar_aeropuertos_mundo()
    if df_mundo is None or df_mundo.empty:
        inicio_principal.error("Sin catálogo de aeropuertos. Revisa la conexión y recarga.")
        return
    barra_carga_visor.progress(45, text="Estaciones…")
    df_estaciones = limpiar_catalogo(df_mundo)
    completar_paises(df_estaciones)
    aeropuertos = crear_indice_aeropuertos(df_estaciones)

    bbox = calcular_bounding_box_vista(
        *(
            float(st.session_state.get(clave, inicial))
            for clave, inicial in zip(("lat_centro", "lon_centro", "zoom_mapa"), vista_inicial())
        )
    )
    barra_carga_visor.progress(65, text="METAR…")
    try:
        observaciones = leer_observaciones(aeropuertos, bbox)
    except ErrorLecturaMetar as error:
        inicio_principal.error(f"{error}\n\nRecarga la página.")
        return
    if observaciones is None:
        inicio_principal.warning("Aún no hay METAR en esta zona. Recarga en unos minutos.")
        return

    barra_carga_visor.progress(95, text="Mapa…")
    mostrar_aviso_datos_atrasados()
    renderizar_visor_metar({
        "componente_teclado": inicializar_componente_teclado(),
        "df_mundo": df_mundo,
        "aeropuertos": aeropuertos,
        "bbox": bbox,
        **observaciones,
    })


cargar_visor()
panel_espera_principal.empty()
