"""Capas de Deck.gl del visor."""

import pandas as pd
import pydeck as pdk
import streamlit as st

from .instantes import COLUMNAS_DF_MAPA
from .aeropuertos import prioridades_aeropuertos
from .aligerado import zoom_visible
from .avisos import HTML_TARJETA_AVISO, crear_capas_avisos
from .boyas import HTML_TARJETA_BOYA, VALORES, crear_capas_boyas, crear_capas_valores
from .catalunya import HTML_TARJETA_CATALUNYA
from .ciclones import crear_capas_ciclones
from .encuadre import vista_inicial
from .estado import PRECIPITACION
from .fondo import LETRA, estilo_mapa
from .instantes import CAMPOS_TARJETA, HTML_TARJETA_ESTACION
from .radar import crear_capas_radar_rainviewer
from .rayos import crear_capas_rayos
from .rutas import leer_web
from .satelite import crear_capas_satelite


ZOOM_MINIMO_MAPA = 2
ZOOM_MAXIMO_MAPA = 20

# Tamaño de los símbolos en píxeles: lejos, el pequeño; crecen con el mapa al acercarse
# y desde ZOOM_ICONO_GRANDE tienen el grande.
PIXELES_ICONO_LEJOS = 26
PIXELES_ICONO_CERCA = 40
ZOOM_ICONO_GRANDE = 5.4
# Hueco que reserva cada símbolo al aligerar: distancia mínima en píxeles hasta otro más
# importante. Es fijo: si encogiera con el símbolo, saldrían más y el mapa seguiría igual de lleno.
PIXELES_HUECO_ICONO = 20

# Radio en píxeles de los puntos de las demás variables. De cerca miden METROS_PUNTO sobre
# el terreno, hasta el máximo; de lejos no bajan del mínimo, mayor si llevan el valor escrito.
RADIO_PUNTO_LEJOS = 7
RADIO_PUNTO_VIENTO_LEJOS = 5
RADIO_PUNTO_CON_TEXTO = 11
RADIO_PUNTO_VIENTO_CON_TEXTO = 10
# El valor escrito crece con su punto, entre estos dos tamaños.
PIXELES_TEXTO_LEJOS = 10
PIXELES_TEXTO_CERCA = 13
PESO_TEXTO = 600
RADIO_PUNTO_CERCA = 18
METROS_PUNTO = 14500
METROS_PUNTO_VIENTO = 7500  # más pequeño, para que se vea la flecha
RADIO_PUNTO_SIN_DATO = 5
RADIO_PUNTO_PRESION_CON_TEXTO = 13  # cuatro cifras
# Flecha hacia donde va el viento. Sale del centro del punto y mide sobre el terreno
# 35-60 km según la velocidad, pero en pantalla no baja ni pasa de estos píxeles.
LARGO_FLECHA_LEJOS = 24
LARGO_FLECHA_CON_TEXTO = 28
LARGO_FLECHA_CERCA = 48
_SVG_FLECHA_VIENTO = (
    "data:image/svg+xml;charset=utf-8,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' width='256' height='256' viewBox='0 0 64 64'%3E"
    "%3Cpath d='M32 0 41 15H34V32H30V15H23z' fill='%23fff'/%3E%3C/svg%3E"
)

# Variable -> (columna de color, columna de texto, columna que indica si hay dato)
COLUMNAS_VARIABLE = {
    "Temperatura": ("color_temp", "temperatura_str", "vis_temp"),
    "Temp 24h": ("color_cambio", "cambio_str", "vis_cambio"),
    "Presión": ("color_pres", "presion_str", "vis_pres"),
    "Visibilidad": ("color_vis", "visibilidad_mapa_str", "vis_vis"),
    "Humedad": ("color_hum", "humedad_mapa_str", "vis_hum"),
    "Símbolos": ("color_simbolo", "simbolo", "vis_simbolo"),
    "Viento": ("color_viento", "viento_texto_mapa", "vis_viento"),
}

# Deck.gl solo admite una plantilla para todas las capas. Cada parte se ve o no según los
# campos «e» y «r» del rayo; las estaciones no los llevan y muestran solo su tarjeta.
HTML_TARJETA_RAYO = leer_web("tarjeta_rayo.html")
HTML_TARJETAS = (
    '<div style="display:block;display:{e};">' + HTML_TARJETA_ESTACION + "</div>" + HTML_TARJETA_RAYO
    + HTML_TARJETA_AVISO + HTML_TARJETA_BOYA + HTML_TARJETA_CATALUNYA
)


def radio_minimo_punto(variable, etiquetas):
    es_viento = variable == "Viento"
    if variable == "Presión" and etiquetas:
        return RADIO_PUNTO_PRESION_CON_TEXTO
    return {
        (False, False): RADIO_PUNTO_LEJOS, (False, True): RADIO_PUNTO_CON_TEXTO,
        (True, False): RADIO_PUNTO_VIENTO_LEJOS, (True, True): RADIO_PUNTO_VIENTO_CON_TEXTO,
    }[es_viento, etiquetas]


def hueco_estaciones(variable, etiquetas):
    """Argumentos de zoom_visible para una variable."""
    if variable == "Símbolos":
        return {"pixeles": PIXELES_HUECO_ICONO}
    es_viento = variable == "Viento"
    minimo = radio_minimo_punto(variable, etiquetas) * (
        4.8 if es_viento and not etiquetas else 2.7 if etiquetas else 2.4)
    metros = METROS_PUNTO_VIENTO if es_viento else METROS_PUNTO
    return {"pixeles": minimo, "pixeles_maximo": max(32, minimo), "metros": 1.8 * metros}


def medidas_capas():
    """Lo que web/estaciones.js necesita para dibujar igual que construir_mapa."""
    return {
        v: {"radio": [radio_minimo_punto(v, e) for e in (False, True)],
            "metros": METROS_PUNTO_VIENTO if v == "Viento" else METROS_PUNTO}
        for v in [*COLUMNAS_VARIABLE, PRECIPITACION]
    } | {
        "radioCerca": RADIO_PUNTO_CERCA, "textoCerca": PIXELES_TEXTO_CERCA, "flechaSvg": _SVG_FLECHA_VIENTO,
        "flecha": [LARGO_FLECHA_LEJOS, LARGO_FLECHA_CON_TEXTO], "flechaCerca": LARGO_FLECHA_CERCA,
    }


def seleccionar_columnas_capa(df, columnas, con_datos=True):
    """Tabla mínima para una capa: cada columna de más viaja al navegador en cada clic."""
    columnas = [c for c in dict.fromkeys(columnas) if c in df.columns]
    return df[columnas] if con_datos else df.iloc[0:0][columnas]


def vistas_mapa():
    """Las mismas en todos los mapas: si cambian, Streamlit recoloca el mapa desde cero."""
    return [pdk.View(
        type="MapView",
        controller={"minZoom": ZOOM_MINIMO_MAPA, "maxZoom": ZOOM_MAXIMO_MAPA},
    )]


def construir_mapa_base():
    """Mapa sin estaciones en la vista actual: se muestra mientras se leen los METAR."""
    inicial = vista_inicial()
    return pdk.Deck(
        layers=[],
        initial_view_state=pdk.ViewState(
            latitude=float(st.session_state.get("lat_centro", inicial[0])),
            longitude=float(st.session_state.get("lon_centro", inicial[1])),
            zoom=float(st.session_state.get("zoom_mapa", inicial[2])),
            pitch=0,
        ),
        views=vistas_mapa(),
        map_style=estilo_mapa(),
        tooltip=None,
    )


def construir_mapa(df_aeropuertos, variable_elegida, tiempo_elegido,
                   mostrar_tarjetas_mapa, url_radar, rayos=None, avisos=None, ciclones=None, boyas=None,
                   con_paquetes=False, catalunya=None):
    """Monta el pdk.Deck de la hora y la variable elegidas.

    con_paquetes: estaciones (df_aeropuertos es None) y rayos van vacíos y los rellena web/estaciones.js.
    """
    con_lluvia = variable_elegida == PRECIPITACION  # los aeropuertos no la miden: solo salen las de Cataluña
    col_color, col_texto, col_vis = COLUMNAS_VARIABLE["Temperatura" if con_lluvia else variable_elegida]

    df_mapa = pd.DataFrame(columns=COLUMNAS_DF_MAPA) if con_paquetes or con_lluvia else df_aeropuertos

    st.session_state["zoom_mapa"] = max(
        ZOOM_MINIMO_MAPA,
        min(ZOOM_MAXIMO_MAPA, float(st.session_state["zoom_mapa"])),
    )
    view_state = pdk.ViewState(
        latitude=st.session_state["lat_centro"],
        longitude=st.session_state["lon_centro"],
        zoom=st.session_state["zoom_mapa"],
        pitch=0,
    )

    es_simbolos = variable_elegida == "Símbolos"
    # Aligerar al alejar: se oculta lo que se pisa y quedan primero los aeropuertos grandes.
    # Al acercar hay sitio y vuelven a salir todos.
    aligerar = st.session_state.get("aligerar_simbolos", True)
    if not df_mapa.empty:
        df_mapa = df_mapa.assign(
            prioridad=df_mapa["oaci"].map(prioridades_aeropuertos()).fillna(0)
        )
        # Sin dato no hay nada que dibujar: el tamaño mínimo haría visible un punto vacío.
        df_mapa = df_mapa[df_mapa[col_vis] > 0]
    es_viento = variable_elegida == "Viento"
    # La calma es un aro blanco con un punto en el centro; el resto lleva un borde oscuro,
    # invisible sobre el mapa, que lo separa de los colores del radar.
    borde, grosor_borde = [13, 17, 23, 230], 1
    if es_viento and not df_mapa.empty:
        velocidad = pd.to_numeric(df_mapa["viento_vel_num"], errors="coerce")
        en_calma = velocidad.eq(0)
        df_mapa = df_mapa.assign(
            borde=[[245, 245, 245, 255] if c else borde for c in en_calma],
            grosor=[2 if c else 1 for c in en_calma],
            centro=[[245, 245, 245, 255] if c else [0, 0, 0, 0] for c in en_calma],
            # Viento variable o en calma: sin flecha.
            giro=-df_mapa["viento_flecha_grados"],
            largo=35000 + 500 * velocidad.clip(upper=50),
            color_flecha=[c if v else [0, 0, 0, 0] for c, v in zip(
                df_mapa["color_viento"], df_mapa["viento_flecha_visible"])],
        )
        borde, grosor_borde = "borde", "grosor"

    # En «Símbolos» el código quedaba debajo del icono y solo asomaban los más largos.
    etiquetas_visibles = bool(st.session_state["mostrar_etiquetas_mapa"]) and not es_simbolos
    radio_minimo = radio_minimo_punto(variable_elegida, etiquetas_visibles)
    metros_punto = METROS_PUNTO_VIENTO if es_viento else METROS_PUNTO

    if not df_mapa.empty:
        # El mismo valor en todas las capas de una estación: se ven o se ocultan juntas.
        df_mapa = df_mapa.assign(desde=zoom_visible(
            df_mapa["lon"], df_mapa["lat"], df_mapa["prioridad"], df_mapa["oaci"],
            zoom_minimo=ZOOM_MINIMO_MAPA, zoom_maximo=ZOOM_MAXIMO_MAPA,
            **hueco_estaciones(variable_elegida, etiquetas_visibles)).round(3))

    # Las capas conservan siempre la extensión; solo se enciende o apaga.
    # Quitarla de una capa ya creada provoca errores en el navegador.
    filtro_zoom = {
        "extensions": [{"@@type": "DataFilterExtension", "filterSize": 1}],
        "filter_enabled": bool(aligerar),
        "get_filter_value": "desde",
        # Al llegar al navegador, web/aligerado.js pone el zoom que se está viendo.
        "filter_range": [-1, st.session_state["zoom_mapa"]],
    }

    # Cada capa recibe solo lo que dibuja; los textos de la tarjeta viajan una
    # única vez, en la capa sobre la que se pasa el cursor.
    columnas_base = ["lat", "lon", "desde"]
    columnas_tarjeta = list(CAMPOS_TARJETA) if mostrar_tarjetas_mapa else []
    datos_circulos = seleccionar_columnas_capa(
        df_mapa,
        columnas_base + [col_color, "borde", "grosor"] + ([] if es_simbolos else columnas_tarjeta),
    )
    datos_textos = seleccionar_columnas_capa(
        df_mapa, columnas_base + [col_texto], con_datos=etiquetas_visibles
    )
    datos_iconos = seleccionar_columnas_capa(
        df_mapa,
        columnas_base + ["icon_data"] + columnas_tarjeta,
        con_datos=es_simbolos,
    )

    capa_circulo = pdk.Layer(
        "ScatterplotLayer",
        id="capa-metar-circulos",
        data=datos_circulos,
        get_position="[lon, lat]",
        get_fill_color=col_color,
        get_radius=500 if es_simbolos else metros_punto,
        radius_min_pixels=0 if es_simbolos else radio_minimo,
        radius_max_pixels=1 if es_simbolos else RADIO_PUNTO_CERCA,
        stroked=not es_simbolos,
        get_line_color=borde,
        get_line_width=grosor_borde,
        line_width_units=pdk.types.String("pixels"),
        update_triggers={
            "get_fill_color": [col_color, tiempo_elegido.isoformat()],
            "get_radius": [variable_elegida],
            "get_line_color": [es_viento, tiempo_elegido.isoformat()],
            "get_line_width": [es_viento, tiempo_elegido.isoformat()],
        },
        auto_highlight=not es_simbolos,
        highlight_color=[56, 189, 248, 235],
        pickable=not es_simbolos,
        **filtro_zoom,
    )

    # Debajo de todo.
    lista_capas = crear_capas_satelite() if st.session_state.get("mostrar_satelite_mapa") else []

    if st.session_state.get("mostrar_radar_mapa", False):
        # Tras arrastrar el mapa, el radar se centra en lo que se está viendo.
        vista_radar = st.session_state.get("vista_radar") or (
            st.session_state["lat_centro"],
            st.session_state["lon_centro"],
            st.session_state["zoom_mapa"],
        )
        lista_capas.extend(
            crear_capas_radar_rainviewer(
                url_radar, *vista_radar
            )
        )

    # Encima del radar, para que se vea el color, y debajo de rayos y estaciones.
    if avisos:
        lista_capas.extend(crear_capas_avisos(avisos))

    # Debajo de las estaciones: no tapan los símbolos ni les quitan el cursor.
    hay_rayos = rayos is not None and (con_paquetes or not rayos.empty)
    if hay_rayos:
        lista_capas.extend(crear_capas_rayos(rayos, tiempo_elegido))

    if es_viento and not df_mapa.empty:
        lista_capas.append(pdk.Layer(
            "IconLayer",
            id="capa-viento-flechas",
            data=df_mapa[columnas_base + ["color_flecha", "giro", "largo"]],
            get_position="[lon, lat]",
            icon_atlas=pdk.types.String(_SVG_FLECHA_VIENTO),
            icon_mapping={"flecha": {"x": 0, "y": 0, "width": 256, "height": 256, "mask": True}},
            get_icon="'flecha'",
            get_color="color_flecha",
            get_angle="giro",
            # El dibujo gira sobre su centro: la flecha ocupa la mitad del tamaño.
            get_size="largo * 2",
            size_units=pdk.types.String("meters"),
            size_min_pixels=2 * (LARGO_FLECHA_CON_TEXTO if etiquetas_visibles else LARGO_FLECHA_LEJOS),
            size_max_pixels=2 * LARGO_FLECHA_CERCA,
            billboard=False,
            pickable=False,
            **filtro_zoom,
        ))
    lista_capas.append(capa_circulo)
    if es_viento and not df_mapa.empty:
        lista_capas.append(pdk.Layer(
            "ScatterplotLayer",
            id="capa-viento-calma-centro",
            data=df_mapa[columnas_base + ["centro"]],
            get_position="[lon, lat]",
            get_fill_color="centro",
            get_radius=1100,
            radius_min_pixels=1.5,
            radius_max_pixels=3,
            pickable=False,
            **filtro_zoom,
        ))

    capa_texto = pdk.Layer(
        "TextLayer",
        id="capa-metar-etiquetas",
        data=datos_textos,
        visible=etiquetas_visibles,
        get_position="[lon, lat]",
        get_text=col_texto,
        get_size=metros_punto * PIXELES_TEXTO_CERCA / RADIO_PUNTO_CERCA,
        size_units=pdk.types.String("meters"),
        size_min_pixels=PIXELES_TEXTO_LEJOS,
        size_max_pixels=PIXELES_TEXTO_CERCA,
        get_color=[0, 0, 0, 255],
        font_family=pdk.types.String(LETRA),
        font_weight=PESO_TEXTO,
        character_set=pdk.types.String("auto"),  # sin esto falta el signo de grado
        get_alignment_baseline="'center'",
        get_text_anchor="'middle'",
        update_triggers={
            "get_text": [col_texto, tiempo_elegido.isoformat()],
        },
        # El cursor atraviesa el texto y llega al círculo o icono de debajo.
        pickable=False,
        **filtro_zoom,
    )
    lista_capas.append(capa_texto)

    capa_iconos = pdk.Layer(
        "IconLayer",
        id="capa-metar-iconos",
        data=datos_iconos,
        visible=bool(es_simbolos),
        get_position="[lon, lat]",
        get_icon="icon_data",
        # «common» mide sobre el plano del mapa: se dobla en cada nivel de zoom, igual en
        # todas las latitudes. Sin String(), pydeck lo envía como fórmula y se ignora.
        get_size=PIXELES_ICONO_CERCA / 2 ** ZOOM_ICONO_GRANDE,
        size_units=pdk.types.String("common"),
        size_min_pixels=PIXELES_ICONO_LEJOS,
        size_max_pixels=PIXELES_ICONO_CERCA,
        update_triggers={
            "get_icon": [tiempo_elegido.isoformat()],
        },
        auto_highlight=True,
        highlight_color=[56, 189, 248, 235],
        pickable=bool(es_simbolos and mostrar_tarjetas_mapa),
        **filtro_zoom,
    )
    lista_capas.append(capa_iconos)

    medidas = {
        "metros": metros_punto, "radio": radio_minimo, "radio_cerca": RADIO_PUNTO_CERCA,
        "flecha_svg": _SVG_FLECHA_VIENTO, "flecha_cerca": LARGO_FLECHA_CERCA,
        "flecha": LARGO_FLECHA_CON_TEXTO if etiquetas_visibles else LARGO_FLECHA_LEJOS,
        "texto_lejos": PIXELES_TEXTO_LEJOS, "texto_cerca": PIXELES_TEXTO_CERCA, "peso": PESO_TEXTO,
    }
    if catalunya:
        # Sin dato de la variable (Tiempo, Visibilidad), un punto pequeño.
        sin_dato = variable_elegida in ("Símbolos", "Visibilidad")
        lista_capas.extend(crear_capas_valores(
            catalunya, st.session_state["zoom_mapa"], aligerar, es_viento, etiquetas_visibles and not sin_dato,
            medidas | ({"radio": RADIO_PUNTO_SIN_DATO, "radio_cerca": RADIO_PUNTO_SIN_DATO} if sin_dato else {}),
            nombre="catalunya"))
    if boyas and variable_elegida in VALORES:
        lista_capas.extend(crear_capas_valores(
            boyas, st.session_state["zoom_mapa"], aligerar, es_viento, etiquetas_visibles, medidas))
    elif boyas:
        lista_capas.extend(crear_capas_boyas(
            boyas, st.session_state["zoom_mapa"], aligerar,
            PIXELES_ICONO_LEJOS, PIXELES_ICONO_CERCA, ZOOM_ICONO_GRANDE))

    # Encima de todo: son pocos y es lo que se busca al encender la capa.
    if ciclones:
        lista_capas.extend(crear_capas_ciclones(ciclones))

    deck = pdk.Deck(
        layers=lista_capas,
        initial_view_state=view_state,
        views=vistas_mapa(),
        map_style=estilo_mapa(),
        tooltip=({
            "html": HTML_TARJETAS if mostrar_tarjetas_mapa else HTML_TARJETA_RAYO + HTML_TARJETA_AVISO + HTML_TARJETA_BOYA + HTML_TARJETA_CATALUNYA,
            "style": {
                "backgroundColor": "rgba(30,36,46,0.88)",
                "color": "#FFFFFF",
                "padding": "0px",
                "borderRadius": "9px",
                "border": "1px solid #2E3746",
                "boxShadow": "0 4px 16px rgba(0,0,0,0.45)",
                "maxWidth": "312px",
                "zIndex": "1000",
            } if mostrar_tarjetas_mapa else {
                # Sin tarjetas de estación, el recuadro vacío no debe verse sobre ellas.
                "backgroundColor": "transparent", "padding": "0px",
                "border": "none", "boxShadow": "none",
            },
        } if mostrar_tarjetas_mapa or hay_rayos or avisos or ciclones or boyas or catalunya else None),
    )
    return deck
