"""Datos del mapa para cada hora: tabla de estaciones y tarjetas."""

import re
import threading
from datetime import timezone

import pandas as pd
from streamlit.runtime.scriptrunner import add_script_run_ctx

from .rutas import leer_web
from .colores import (
    es_numero_valido,
    evaluar_umbrales_estacion,
    obtener_color_cambio,
    obtener_color_humedad,
    obtener_color_presion,
    obtener_color_temperatura,
    obtener_color_viento,
    obtener_color_visibilidad,
    texto_visibilidad_mapa,
    texto_visibilidad_tarjeta,
    redondear_viento,
)
from .cache import obtener_cache_renderizado_ram, obtener_icon_data_cacheado
from .datos_metar import redondear_a_30_minutos
from .dia_noche import CON_LUNA, ajustar_simbolo
from .luna import luna_del_lugar
from .sparkline import construir_datos_sparkline_24h
from .tarjeta import SIN_DATO, crear_textos_tarjeta


COLUMNAS_DF_MAPA = [
    'oaci', 'aeropuerto', 'lat', 'lon', 'temperatura_num', 'temperatura_str',
    'color_temp', 'humedad_num', 'humedad_str', 'humedad_mapa_str', 'color_hum', 'cambio_num',
    'cambio_str', 'color_cambio', 'presion_num', 'presion_str', 'color_pres',
    'visibilidad_num', 'visibilidad_str', 'visibilidad_mapa_str', 'color_vis',
    'viento_dir_num', 'viento_vel_num', 'viento_racha_num', 'viento_direccion',
    'viento_flecha_grados', 'viento_flecha_visible', 'viento_velocidad',
    'viento_rachas', 'cielo_titulo', 'cielo_detalle', 'cambio_tarjeta',
    'presion_tarjeta', 'viento_texto_mapa', 'color_viento', 'simbolo',
    'color_simbolo', 'icon_data', 'fenomeno_icon_uri', 'metar', 'metar_24h', 'hora_metar', 'hora_mapa',
    'antiguedad_min', 'antiguedad_str', 'age_badge_style',
    'temp_style', 'pres_style', 'vis_style',
    'cambio_style', 'viento_style', 'racha_style',
    'vis_temp', 'vis_cambio', 'vis_pres', 'vis_vis', 'vis_hum', 'vis_simbolo', 'vis_viento'
]

# Gráfica de 36 h de la tarjeta: depende de la variable y se añade aparte.
COLUMNAS_SERIE = [
    'spark_titulo', 'spark_rango', 'spark_poly_pts', 'spark_area_pts', 'spark_symbol_marks',
    'spark_stroke', 'spark_fill', 'spark_ultimo_x', 'spark_ultimo_y',
    'spark_svg_display', 'spark_vacio_display', 'spark_vacio_texto', 'spark_eje_y', 'spark_eje_x',
    'spark_y_max', 'spark_y_mid', 'spark_y_min', 'spark_plot_x0', 'spark_y_label_x',
    'spark_grid_x1', 'spark_grid_x2', 'spark_grid_x3', 'spark_grid_x4',
    'spark_cursor_x', 'spark_cursor_y', 'spark_cursor_display', 'spark_hora_ref',
]

# Plantilla de la tarjeta emergente. Deck.gl sustituye cada {campo} por la columna
# del mismo nombre, así que CAMPOS_TARJETA se deduce de ella y nunca se desajusta.
HTML_TARJETA_ESTACION = leer_web("tarjeta.html")
CAMPOS_TARJETA = tuple(dict.fromkeys(re.findall(r"\{(\w+)\}", HTML_TARJETA_ESTACION)))

SEGUNDOS_ESPERA_PRECARGA = 0.4  # sin cambios durante este tiempo se preparan las horas vecinas


def procesar_datos_para_tiempo(
    dict_aeropuertos,
    registros_por_estacion,
    tiempo_seleccionado,
    indice_30m=None,
    incluir_tarjetas=True,
    cancelada=None,
):
    """Estaciones de una hora; sirve para todas las variables.

    La gráfica de la tarjeta, que sí depende de la variable, la añade obtener_instantanea.
    cancelada: Event que interrumpe el cálculo; entonces devuelve None.
    """
    if tiempo_seleccionado.tzinfo is None:
        tiempo_seleccionado = tiempo_seleccionado.replace(tzinfo=timezone.utc)
    else:
        tiempo_seleccionado = tiempo_seleccionado.astimezone(timezone.utc)

    cache_render = obtener_cache_renderizado_ram()
    cache_nodos = cache_render["nodos_estacion"]
    cache_estaciones = cache_render.setdefault("estaciones_estables", {})
    datos_mapa = []
    if indice_30m is not None:
        candidatos_oaci = (
            (oaci, indice_30m[oaci].get(tiempo_seleccionado, []))
            for oaci in indice_30m
            if oaci in dict_aeropuertos
        )
    else:
        candidatos_oaci = (
            (
                oaci,
                [
                    r for r in registros_por_estacion.get(oaci, [])
                    if redondear_a_30_minutos(r["dt"]) == tiempo_seleccionado
                ],
            )
            for oaci in dict_aeropuertos
        )

    for oaci, reps_cercanos in candidatos_oaci:
        if cancelada is not None and cancelada.is_set():
            return None
        if not reps_cercanos:
            continue
        info = dict_aeropuertos[oaci]

        # La identidad y posición de la estación no dependen del METAR.
        # Se conservan en una caché separada, reutilizable entre instantes.
        firma_estacion = (info.get("nombre"), info.get("lat"), info.get("lon"))
        estable_cacheado = cache_estaciones.get(oaci)
        if estable_cacheado is None or estable_cacheado[0] != firma_estacion:
            datos_estables = {
                "oaci": oaci,
                "aeropuerto": info["nombre"],
                "lat": info["lat"],
                "lon": info["lon"],
            }
            cache_estaciones[oaci] = (firma_estacion, datos_estables)
        else:
            datos_estables = estable_cacheado[1]

        rep_actual = min(
            reps_cercanos,
            key=lambda r: abs((r["dt"] - tiempo_seleccionado).total_seconds()),
        )
        dt_actual = rep_actual["dt"]
        metar_actual = rep_actual["metar"]
        # La tarjeta también depende del instante consultado: muestra la hora del mapa
        # y la antigüedad del METAR, aunque el más cercano siga siendo el mismo.
        clave_nodo = (
            oaci,
            dt_actual.isoformat(),
            metar_actual,
            tiempo_seleccionado.isoformat(),
            bool(incluir_tarjetas),
        )

        nodo = cache_nodos.get(clave_nodo)
        if nodo is None:
            temp_actual = rep_actual["temp"]
            humedad_actual = rep_actual.get("humedad")
            pres_actual = rep_actual["pres"]
            vis_actual = rep_actual["vis"]
            viento_dir = rep_actual.get("viento_dir")
            # Redondeados desde aquí: el valor escrito y su color coinciden siempre.
            viento_vel = redondear_viento(rep_actual.get("viento_vel"))
            viento_racha = redondear_viento(rep_actual.get("viento_racha"))

            cambio_24h = rep_actual.get("temp24h_delta_precalc")
            metar_24h = ("Variación en 24 h" if cambio_24h is not None else "N/A") if incluir_tarjetas else ""

            nombre_archivo_icono = ajustar_simbolo(
                rep_actual.get("simbolo") or "unknown.svg", dt_actual, info["lat"], info["lon"]
            )
            luna = (
                luna_del_lugar(dt_actual, info["lat"], info["lon"])
                if nombre_archivo_icono in CON_LUNA else None
            )
            icon_data_obj = obtener_icon_data_cacheado(nombre_archivo_icono, luna)
            hay_fenomeno_observado = bool(rep_actual.get("phenomena") or rep_actual.get("weather_code"))
            simbolo_actual = (rep_actual.get("codigo_fenomeno") or "—") if hay_fenomeno_observado else "—"

            vis_str = texto_visibilidad_mapa(vis_actual)
            vis_tabla_str = texto_visibilidad_tarjeta(vis_actual) if incluir_tarjetas else ""

            if incluir_tarjetas:
                textos_tarjeta = crear_textos_tarjeta(rep_actual)
                hora_mapa_str = tiempo_seleccionado.strftime("%d/%m %H:%M UTC")
                antiguedad_min = max(0, int(round(abs((tiempo_seleccionado - dt_actual).total_seconds()) / 60.0)))
                antiguedad_str = f"{antiguedad_min}m" if antiguedad_min <= 15 else f"+{antiguedad_min}m"
                if antiguedad_min <= 15:
                    age_badge_style = "background:rgba(52,211,153,0.16);border:1px solid rgba(52,211,153,0.42);color:#6EE7B7;"
                elif antiguedad_min <= 45:
                    age_badge_style = "background:rgba(251,191,36,0.16);border:1px solid rgba(251,191,36,0.45);color:#FDE68A;"
                else:
                    age_badge_style = "background:rgba(248,113,113,0.18);border:1px solid rgba(248,113,113,0.50);color:#FCA5A5;"
                umbrales = evaluar_umbrales_estacion(
                    temp_actual, cambio_24h, pres_actual, vis_actual,
                    humedad_actual, viento_vel, viento_racha, hay_fenomeno_observado,
                )
            else:
                textos_tarjeta = {}
                hora_mapa_str = antiguedad_str = ""
                antiguedad_min = None
                age_badge_style = ""
                umbrales = {}

            # La tarjeta conserva el porcentaje; la etiqueta dentro del círculo no lleva unidad.
            humedad_str = f"{humedad_actual:.0f}%" if humedad_actual is not None else SIN_DATO
            humedad_mapa_str = f"{humedad_actual:.0f}" if humedad_actual is not None else ""
            es_vrb = isinstance(viento_dir, str) and viento_dir.strip().upper() == "VRB"
            es_calma = viento_vel == 0
            if incluir_tarjetas:
                viento_dir_str = (
                    f"{int(round(float(viento_dir))) % 360}°"
                    if viento_dir is not None and not es_vrb
                    else "VRB" if es_vrb else ""
                )
            else:
                viento_dir_str = ""

            viento_mapa_fmt = "" if viento_vel is None else str(viento_vel)
            texto_viento_mapa = "" if es_calma else viento_mapa_fmt  # en calma basta con el aro
            color_viento = obtener_color_viento(viento_vel)
            if es_calma:
                color_viento_punto = [0, 0, 0, 0]
            else:
                color_viento_punto = color_viento

            # Este objeto contiene exclusivamente valores meteorológicos y
            # presentación dependiente de la observación/instante.
            nodo = {
                "temperatura_num": temp_actual,
                "temperatura_str": (
                    f"{round(temp_actual)}°"  # sin «-0°»
                    if temp_actual is not None and pd.notna(temp_actual)
                    else ""
                ),
                "color_temp": obtener_color_temperatura(temp_actual),
                "humedad_num": humedad_actual,
                "humedad_str": humedad_str,
                "humedad_mapa_str": humedad_mapa_str,
                "color_hum": obtener_color_humedad(humedad_actual),
                "cambio_num": cambio_24h,
                "cambio_str": f"{cambio_24h:+.0f}°".replace("-0°", "0°").replace("+0°", "0°") if cambio_24h is not None else "",
                "color_cambio": obtener_color_cambio(cambio_24h),
                "presion_num": pres_actual,
                "presion_str": f"{pres_actual:.0f}" if pres_actual is not None else "",
                "color_pres": obtener_color_presion(pres_actual),
                "visibilidad_num": vis_actual,
                "visibilidad_str": vis_tabla_str,
                "visibilidad_mapa_str": vis_str,
                "color_vis": obtener_color_visibilidad(vis_actual),
                "viento_dir_num": viento_dir,
                "viento_vel_num": viento_vel,
                "viento_racha_num": viento_racha,
                "viento_direccion": viento_dir_str,
                "viento_flecha_grados": (
                    ((int(round(float(viento_dir))) + 180) % 360)
                    if viento_dir is not None and not es_vrb and not es_calma else 0
                ),
                "viento_flecha_visible": (
                    "↑" if viento_dir is not None and not es_vrb and not es_calma else ""
                ),
                "viento_texto_mapa": texto_viento_mapa,
                "color_viento": color_viento_punto,
                "simbolo": simbolo_actual,
                "fenomeno_icon_uri": icon_data_obj.get("url", "") if incluir_tarjetas else "",
                "color_simbolo": [70, 130, 180, 90],
                "icon_data": icon_data_obj,
                "metar": metar_actual,
                "metar_24h": metar_24h,
                "hora_mapa": hora_mapa_str,
                "antiguedad_min": antiguedad_min,
                "antiguedad_str": antiguedad_str,
                "age_badge_style": age_badge_style,
                **({
                    "temp_style": umbrales["temp_style"],
                    "pres_style": umbrales["pres_style"],
                    "vis_style": umbrales["vis_style"],
                    "cambio_style": umbrales["cambio_style"],
                    "viento_style": umbrales["viento_style"],
                    "racha_style": umbrales["racha_style"],
                    **textos_tarjeta,
                } if incluir_tarjetas else {}),
                "vis_temp": 1 if (temp_actual is not None and pd.notna(temp_actual)) else 0,
                "vis_cambio": 1 if (cambio_24h is not None and pd.notna(cambio_24h)) else 0,
                "vis_pres": 1 if (pres_actual is not None and pd.notna(pres_actual)) else 0,
                "vis_vis": 1 if (vis_actual is not None and pd.notna(vis_actual)) else 0,
                "vis_hum": 1 if (humedad_actual is not None and pd.notna(humedad_actual)) else 0,
                "vis_simbolo": 1 if simbolo_actual != "—" else 0,
                "vis_viento": 1 if (viento_vel is not None and pd.notna(viento_vel)) else 0,
            }
            cache_nodos[clave_nodo] = nodo

        # Se aplana únicamente al preparar la salida para Pandas/Deck.gl.
        # La caché temporal mantiene una sola copia lógica de los datos estables.
        nodo_salida = {**datos_estables, **nodo}

        datos_mapa.append(nodo_salida)

    df_res = pd.DataFrame(datos_mapa, columns=COLUMNAS_DF_MAPA)
    return {"df": df_res}


def obtener_instantanea(datos, tiempo, variable, con_tarjetas, cancelada=None):
    """Datos del mapa para una hora y una variable, reaprovechando lo ya calculado.

    Las estaciones se calculan una vez por hora. Al cambiar de variable solo se rehace,
    si hay tarjetas, la gráfica de 36 h. Devuelve None si se cancela a medias.
    """
    instantaneas = datos["instantaneas"]
    clave = (tiempo, bool(con_tarjetas))
    base = instantaneas.get(clave)
    if base is None:
        base = procesar_datos_para_tiempo(
            datos["aeropuertos"], datos["registros"], tiempo, datos["indice_30m"],
            incluir_tarjetas=con_tarjetas, cancelada=cancelada,
        )
        if base is None:
            return None
        instantaneas[clave] = base
    if not con_tarjetas:
        return base

    clave = (tiempo, True, variable)
    completa = instantaneas.get(clave)
    if completa is None:
        series = []
        for oaci in base["df"]["oaci"]:
            if cancelada is not None and cancelada.is_set():
                return None
            series.append(construir_datos_sparkline_24h(
                datos["registros"].get(oaci, []), tiempo, variable
            ))
        completa = {**base, "df": base["df"].assign(
            **pd.DataFrame(series, columns=COLUMNAS_SERIE, index=base["df"].index)
        )}
        instantaneas[clave] = completa
    return completa


class PrecargaVecinas:
    """Prepara en segundo plano las horas vecinas cuando se deja de tocar el visor.

    Cada acción nueva la cancela: así el cálculo adelantado nunca hace esperar.
    """

    def __init__(self):
        self._cancelada = threading.Event()

    def cancelar(self):
        self._cancelada.set()

    def programar(self, datos, tiempo, variable, con_tarjetas):
        self.cancelar()
        self._cancelada = threading.Event()
        # Copia: si el visor cambia de zona a medias, el hilo sigue con los datos con que empezó.
        hilo = threading.Thread(
            target=self._preparar, name="precarga_metar", daemon=True,
            args=(dict(datos), tiempo, variable, con_tarjetas, self._cancelada),
        )
        # Sin esto, Streamlit escribe un aviso en la consola por cada hilo que usa sus cachés.
        add_script_run_ctx(hilo)
        hilo.start()

    @staticmethod
    def _preparar(datos, tiempo, variable, con_tarjetas, cancelada):
        if cancelada.wait(SEGUNDOS_ESPERA_PRECARGA):
            return
        tiempos = datos["tiempos"]
        indice = tiempos.index(tiempo)
        for paso in (-1, 1, -2, 2):
            if 0 <= indice + paso < len(tiempos) and not cancelada.is_set():
                obtener_instantanea(datos, tiempos[indice + paso], variable, con_tarjetas, cancelada)
