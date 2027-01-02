"""Secciones del panel lateral: variable, radar, rayos y opciones de los símbolos.

La hora del mapa no está aquí: es la barra inferior, que crea web/hud.html.
"""

from datetime import datetime, timedelta, timezone

import streamlit as st

from .avisos import FUENTES, NIVELES
from .boyas import FUENTE as FUENTE_BOYAS, GRADOS, VALORES
from .catalunya import ACUMULADO_INICIAL, ACUMULADOS, FUENTE as FUENTE_CATALUNYA, al_encender
from .cache import obtener_icon_data_cacheado
from .ciclones import COLOR_SIN_VIENTO, FUENTE as FUENTE_CICLONES, VIENTOS
from .encuadre import es_movil
from .estado import PRECIPITACION, nombre_variable, opciones_variables
from .leyendas import mostrar_leyenda_variable
from .rayos import TRAMOS
from .satelite import MODO_INICIAL, MODOS


CLAVES_VARIABLES = {
    "Símbolos": "btn_var_simbolos",
    "Temperatura": "btn_var_temperatura",
    "Temp 24h": "btn_var_cambio24h",
    "Presión": "btn_var_presion",
    "Visibilidad": "btn_var_visibilidad",
    "Humedad": "btn_var_humedad",
    "Viento": "btn_var_viento",
    PRECIPITACION: "btn_var_precipitacion",
}


def titulo_seccion(texto):
    st.markdown(f'<div class="metar-seccion">{texto}</div>', unsafe_allow_html=True)


def mostrar_cabecera_panel(version):
    """Nombre del visor, a la altura del botón que pliega el panel."""
    st.sidebar.markdown(
        f'<div class="metar-marca">METAR Global <span>{version}</span></div>', unsafe_allow_html=True
    )


def mostrar_panel_variable():
    """Lista de variables con la leyenda de la elegida; devuelve (variable, tarjetas activas)."""
    def seleccionar_variable(nombre_var):
        st.session_state["variable_elegida"] = nombre_var

    variable_elegida = st.session_state["variable_elegida"]
    st.session_state.setdefault("mostrar_tarjetas_mapa", es_movil())  # con el dedo no estorban

    with st.sidebar.container(key="seccion_variable"):
        titulo_seccion("Variable")
        with st.container(key="grupo_botones_variables_metar", gap=None):
            for nombre_var in opciones_variables():
                # hud.html les pone el icono y marca la elegida (data-activa).
                st.button(
                    nombre_variable(nombre_var),
                    key=CLAVES_VARIABLES[nombre_var],
                    on_click=seleccionar_variable,
                    args=(nombre_var,),
                    width="stretch",
                )
        acumulado = ""
        if variable_elegida == PRECIPITACION:
            acumulado = st.segmented_control(
                "Acumulada en", list(ACUMULADOS), key="acumulado_catalunya", default=ACUMULADO_INICIAL,
                required=True, label_visibility="collapsed", width="stretch",
            )
        mostrar_leyenda_variable(variable_elegida, acumulado)
    return variable_elegida, st.session_state["mostrar_tarjetas_mapa"]


def mostrar_panel_radar(radar_disponible, mensaje_estado_radar):
    """Capa de radar y su escala. El bucle se maneja en la barra inferior."""
    with st.sidebar.container(key="seccion_capas"):
        titulo_seccion("Capas")
        st.toggle(
            "Radar",
            key="mostrar_radar_mapa",
            disabled=not radar_disponible,
            help="Lluvia y nieve, cada 10 min aprox.",
        )
        if mensaje_estado_radar:
            st.caption(mensaje_estado_radar)
        if radar_disponible and st.session_state.get("mostrar_radar_mapa"):
            st.markdown(
                """<div class="metar-leyenda" title="Escala orientativa">
                  <div class="metar-leyenda-barra" style="background:linear-gradient(90deg,
                    #3155C6 0%,#28A9E0 24%,#39C77A 48%,#F3D43B 70%,#F28B32 85%,#D93636 100%);"></div>
                  <div class="metar-leyenda-marcas"><span>Débil</span><span>Fuerte</span></div>
                </div>""",
                unsafe_allow_html=True,
            )


def mostrar_panel_rayos(mensaje_rayos, tiempo):
    """Capa de rayos, con la hora que corresponde a cada color."""
    with st.sidebar.container(key="seccion_rayos"):
        st.toggle(
            "Rayos",
            key="mostrar_rayos_mapa",
            help=(
                "Media hora previa a la del mapa. Europa y África: 20-30 min de retraso. "
                "Asia y Oceanía: sin datos."
            ),
        )
        if mensaje_rayos:
            st.caption(mensaje_rayos)
        if not st.session_state.get("mostrar_rayos_mapa"):
            return
        # Dibujado y no con el emoji ⚡, que sale siempre del mismo color.
        colores = "".join(
            f'<span><i class="metar-rayo" style="background:rgb{color};"></i>'
            f'{tiempo - timedelta(minutes=hasta):%H:%M}–{tiempo - timedelta(minutes=desde):%H:%M}</span>'
            for desde, hasta, color in TRAMOS
        )
        st.markdown(
            f"""<div class="metar-leyenda">
              <div class="metar-leyenda-marcas">{colores}</div>
              <div class="metar-fuente">LibreWXR · NOAA GOES · Contains modified EUMETSAT Meteosat data</div>
            </div>""",
            unsafe_allow_html=True,
        )


def modo_satelite():
    """Clave del tipo de imagen elegido, o None con la capa apagada."""
    if not st.session_state.get("mostrar_satelite_mapa"):
        return None
    return st.session_state.get("modo_satelite") or MODO_INICIAL


def mostrar_panel_satelite(mensaje_satelite):
    """Capa de satélite y tipo de imagen."""
    with st.sidebar.container(key="seccion_satelite"):
        st.toggle(
            "Satélite",
            key="mostrar_satelite_mapa",
            help="Nubes a la hora del mapa. Visible y RGB, solo de día; en Asia y Oceanía no hay RGB ni GeoColor. GeoColor, día y noche: sus luces de ciudad son un fondo fijo, no de esa hora.",
        )
        if not modo_satelite():
            return
        st.segmented_control(
            "Imagen de satélite", list(MODOS), format_func=MODOS.get, key="modo_satelite", default=MODO_INICIAL,
            required=True, label_visibility="collapsed", width="stretch",
        )
        st.caption(mensaje_satelite)
        if modo_satelite() == "geo":
            st.caption("Noche: azul, nubes bajas · luces fijas")
        st.markdown(
            '<div class="metar-fuente">NASA GIBS · NOAA · JMA · Contains modified EUMETSAT Meteosat data</div>',
            unsafe_allow_html=True,
        )


def mostrar_panel_avisos(mensaje_avisos, fuente):
    """Capa de avisos oficiales, con sus colores."""
    with st.sidebar.container(key="seccion_avisos"):
        st.toggle(
            "Avisos oficiales",
            key="mostrar_avisos_mapa",
            help="Avisos de los servicios meteorológicos: en vigor a la hora del mapa y próximas 24 h.",
        )
        if not st.session_state.get("mostrar_avisos_mapa"):
            return
        st.caption(mensaje_avisos)
        if not fuente:
            return
        niveles = "".join(
            f'<span><i class="metar-aviso" style="--nivel:rgb{color};"></i>{nombre}</span>'
            for nombre, color in NIVELES.values()
        )
        st.markdown(
            f"""<div class="metar-leyenda">
              <div class="metar-leyenda-marcas">{niveles}</div>
              <div class="metar-leyenda-marcas"><span><i class="metar-aviso"></i>En vigor</span>
                <span><i class="metar-aviso" data-tipo="proximo"></i>Próximo</span>
                <span><i class="metar-aviso" data-tipo="sin-datos"></i>Sin datos</span></div>
              <div class="metar-fuente">{FUENTES[fuente]}</div>
            </div>""",
            unsafe_allow_html=True,
        )


def mostrar_panel_ciclones(mensaje_ciclones, hay_ciclones):
    """Capa de ciclones tropicales, con los colores del viento."""
    with st.sidebar.container(key="seccion_ciclones"):
        st.toggle(
            "Ciclones tropicales",
            key="mostrar_ciclones_mapa",
            help="Huracanes, tifones y ciclones activos en el mundo: posición, recorrido y previsión oficial.",
        )
        if not st.session_state.get("mostrar_ciclones_mapa"):
            return
        st.caption(mensaje_ciclones)
        if not hay_ciclones:
            return
        muestras = "".join(
            f'<span><i class="metar-aviso" data-tipo="ciclon" style="--nivel:rgb{color};"></i>{texto}</span>'
            for texto, color in [*((t, c) for _, t, c in reversed(VIENTOS)), ("Sin dato", COLOR_SIN_VIENTO)]
        )
        st.markdown(
            f"""<div class="metar-leyenda">
              <div class="metar-fuente">Viento máximo en km/h, según cada centro</div>
              <div class="metar-leyenda-marcas metar-leyenda-filas">{muestras}</div>
              <div class="metar-leyenda-marcas metar-leyenda-filas"><span><i class="metar-trazo"></i>Recorrido</span>
                <span><i class="metar-trazo" data-tipo="prevision"></i>Previsión</span></div>
              <div class="metar-fuente">{FUENTE_CICLONES}</div>
            </div>""",
            unsafe_allow_html=True,
        )


def mostrar_panel_boyas(mensaje_boyas, hay_boyas, variable="Símbolos"):
    """Capa de boyas, con los dibujos de la escala Douglas o el dato de la variable elegida."""
    with st.sidebar.container(key="seccion_boyas"):
        st.toggle(
            "Boyas y oleaje",
            key="mostrar_boyas_mapa",
            help="Con Tiempo, las olas que miden boyas y plataformas cada hora. Con Temperatura, Presión o Viento, "
                 "ese dato de cada boya. Enciende Etiquetas para ver los números.",
        )
        if not st.session_state.get("mostrar_boyas_mapa"):
            return
        st.caption(mensaje_boyas)
        if not hay_boyas:
            return
        if variable in VALORES:  # los colores son los de la leyenda de la variable
            st.markdown(f'<div class="metar-leyenda"><div class="metar-fuente">{FUENTE_BOYAS}</div></div>',
                        unsafe_allow_html=True)
            return
        filas = "".join(
            f'<span><img alt="" src="{obtener_icon_data_cacheado(dibujo)["url"]}">{nombre}<em>{altura}</em></span>'
            for _, nombre, altura, dibujo, _ in reversed(GRADOS)
        )
        st.markdown(
            f"""<div class="metar-leyenda">
              <div class="metar-leyenda-olas">{filas}</div>
              <div class="metar-fuente">{FUENTE_BOYAS}</div>
            </div>""",
            unsafe_allow_html=True,
        )


def mostrar_panel_catalunya(mensaje):
    """Estaciones de Meteocat. Al encenderlas aparece la variable Precipitación."""
    with st.sidebar.container(key="seccion_catalunya"):
        st.toggle(
            "Cataluña · Meteocat",
            key="mostrar_catalunya_mapa",
            on_change=al_encender,
            help="Las estaciones automáticas de Meteocat, cada media hora. Añade la variable Precipitación.",
        )
        if not st.session_state.get("mostrar_catalunya_mapa"):
            return
        st.caption(mensaje)
        descarga = st.session_state.get("descarga_catalunya")  # Meteocat pide decir de cuándo son los datos
        fecha = f" · Actualizado: {datetime.fromtimestamp(descarga, timezone.utc):%d/%m %H:%M} UTC" if descarga else ""
        st.markdown(f'<div class="metar-leyenda"><div class="metar-fuente">{FUENTE_CATALUNYA}{fecha}</div></div>',
                    unsafe_allow_html=True)


def mostrar_panel_opciones():
    """Cómo se ven las estaciones."""
    with st.sidebar.container(key="seccion_opciones"):
        titulo_seccion("Estaciones")
        st.toggle(
            "Etiquetas",
            key="mostrar_etiquetas_mapa",
            help="El dato de cada estación y de cada boya, en el mapa",
        )
        st.toggle(
            "Tarjetas al tocar" if es_movil() else "Tarjetas al pasar el cursor",
            key="mostrar_tarjetas_mapa",
            help=f"Datos, gráfica y METAR al {'tocar una estación' if es_movil() else 'pasar el cursor'}",
        )
        st.toggle(
            "Menos símbolos al alejar",
            value=True,
            key="aligerar_simbolos",
            help="Al alejar, oculta los que se pisan",
        )
