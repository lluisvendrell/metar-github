"""Estado de la sesión y acciones de teclado y HUD."""

from datetime import timezone

import streamlit as st

from .encuadre import centrar_en_area, vista_inicial


OPCIONES_VARIABLES = [
    "Símbolos", "Temperatura", "Temp 24h",
    "Presión", "Visibilidad", "Humedad", "Viento",
]
PRECIPITACION = "Precipitación"  # solo con las estaciones de Cataluña (catalunya.py)


def opciones_variables():
    """Las variables que se pueden elegir ahora."""
    return OPCIONES_VARIABLES + [PRECIPITACION] * bool(st.session_state.get("mostrar_catalunya_mapa"))



class EstacionesPorHora(dict):
    """Hora -> número de estaciones. Con paquetes (paquetes.py) sustituye al índice por estación."""

    def contar(self, hora):
        return self.get(hora, 0)


def nombre_variable(variable):
    """Nombre en pantalla. Las claves internas no cambian."""
    return {"Símbolos": "Tiempo", "Temp 24h": "Temp. 24 h"}.get(variable, variable)


def inicializar_estado(tiempos_disponibles, indice_30m):
    """Rellena los valores que falten en la sesión; la hora inicial es la última con bastantes estaciones."""
    pedida = st.session_state.pop("hora_pedida", None)  # al encender Cataluña
    if pedida is not None:
        st.session_state["selected_time"] = next(
            (t for t in tiempos_disponibles if t.replace(tzinfo=timezone.utc).timestamp() == pedida),
            st.session_state.get("selected_time"))
    if st.session_state.get("selected_time") not in tiempos_disponibles:
        st.session_state["selected_time"] = ultima_hora_poblada(tiempos_disponibles, indice_30m)
    if st.session_state.get("variable_elegida") not in opciones_variables():
        st.session_state["variable_elegida"] = "Símbolos"
    st.session_state.setdefault("mostrar_etiquetas_mapa", False)
    st.session_state.setdefault("ultima_secuencia_teclado_metar", 0)
    if not st.session_state.get("radar_inicio_v2_aplicado", False):
        st.session_state["mostrar_radar_mapa"] = True
        st.session_state["radar_inicio_v2_aplicado"] = True
    else:
        st.session_state.setdefault("mostrar_radar_mapa", True)
    st.session_state.setdefault("mostrar_rayos_mapa", True)
    st.session_state.setdefault("mostrar_satelite_mapa", False)
    st.session_state.setdefault("mostrar_avisos_mapa", False)
    st.session_state.setdefault("mostrar_ciclones_mapa", False)
    st.session_state.setdefault("mostrar_boyas_mapa", False)
    st.session_state.setdefault("mostrar_catalunya_mapa", False)
    if "lat_centro" not in st.session_state:
        for clave, valor in zip(("lat_centro", "lon_centro", "zoom_mapa"), vista_inicial()):
            st.session_state[clave] = valor


def ultima_hora_poblada(tiempos, indice_30m):
    """Último paso con al menos la cuarta parte de estaciones que el mejor de las 2 h previas.

    Al empezar cada media hora solo han informado unas pocas estaciones.
    """
    recientes = tiempos[-5:]
    cuentas = [
        indice_30m.contar(t.replace(tzinfo=timezone.utc)) if isinstance(indice_30m, EstacionesPorHora)
        else sum(t.replace(tzinfo=timezone.utc) in por_hora for por_hora in indice_30m.values())
        for t in recientes
    ]
    minimo = max(cuentas) / 4
    return next(t for t, n in zip(reversed(recientes), reversed(cuentas)) if n >= minimo)


def reubicar_hora(antes, ahora):
    """Tras refrescar: quien miraba lo más reciente avanza; el resto no se mueve.

    antes y ahora son los datos del visor (tiempos e indice_30m). No se salta a un paso
    recién empezado, para que el mapa no se quede casi vacío sin haber tocado nada.
    """
    elegida = st.session_state.get("selected_time")
    if elegida is None:
        return
    if elegida >= ultima_hora_poblada(antes["tiempos"], antes["indice_30m"]):
        elegida = max(elegida, ultima_hora_poblada(ahora["tiempos"], ahora["indice_30m"]))
    st.session_state["selected_time"] = max(elegida, ahora["tiempos"][0])


def texto_desfase(tiempo, ultimo):
    """«Más reciente» o el tiempo retrocedido, p. ej. «hace 2 h 30 min»."""
    minutos = max(0, int((ultimo - tiempo).total_seconds() // 60))
    if minutos == 0:
        return "Más reciente"
    horas, resto = divmod(minutos, 60)
    return "hace " + " ".join(([f"{horas} h"] if horas else []) + ([f"{resto} min"] if resto else []))


def aplicar_evento(evento_teclado, tiempos_disponibles, indice_tiempo, paises_dict, codigos_iso3_paises):
    """Aplica a la sesión una acción del teclado o del HUD (una sola vez por evento)."""
    if isinstance(evento_teclado, dict):
        instante_tecla = evento_teclado.get("instante")
        secuencia_tecla = int(evento_teclado.get("secuencia", 0))
        id_evento = (instante_tecla, secuencia_tecla)
        if instante_tecla is not None and id_evento != st.session_state.get("ultimo_evento_teclado_metar"):
            st.session_state["ultimo_evento_teclado_metar"] = id_evento
            if secuencia_tecla > st.session_state["ultima_secuencia_teclado_metar"]:
                st.session_state["ultima_secuencia_teclado_metar"] = secuencia_tecla
            tecla = evento_teclado.get("tecla")
            if tecla == "CambiarPaisHud":
                pais_hud_sel = evento_teclado.get("pais_seleccionado")
                if pais_hud_sel in paises_dict:
                    st.session_state["selector_pais_mapa"] = pais_hud_sel
                    centrar_en_area(pais_hud_sel, paises_dict, codigos_iso3_paises)
            elif tecla == "CambiarEtiquetasHud":
                st.session_state["mostrar_etiquetas_mapa"] = bool(evento_teclado.get("mostrar_etiquetas", False))
            elif tecla in ("ArrowLeft", "ArrowRight"):
                desplazamiento = -1 if tecla == "ArrowLeft" else 1
                nuevo_indice = max(0, min(len(tiempos_disponibles) - 1, indice_tiempo + desplazamiento))
                st.session_state["selected_time"] = tiempos_disponibles[nuevo_indice]
            elif tecla == "5":
                st.session_state["selected_time"] = tiempos_disponibles[-1]
            elif tecla == "SinPaquetes":
                st.session_state["sin_paquetes"] = True  # este navegador no puede usarlos
            elif tecla == "SliderTiempo":
                # Si este evento sustituyó a un cambio de variable aún sin leer, no se pierde.
                if evento_teclado.get("variable_destino") in opciones_variables():
                    st.session_state["variable_elegida"] = evento_teclado["variable_destino"]
                idx_slider = evento_teclado.get("indice_tiempo")
                if idx_slider is not None:
                    # El navegador cuenta los pasos desde la primera hora que conocía, y el
                    # eje puede haberse movido entretanto (refresco automático o cambio de zona).
                    primera = tiempos_disponibles[0].replace(tzinfo=timezone.utc).timestamp()
                    base = evento_teclado.get("base_tiempo_ms") or primera * 1000
                    movido = round((base / 1000 - primera) / 1800)
                    nuevo_indice = max(0, min(len(tiempos_disponibles) - 1, int(idx_slider) + movido))
                    st.session_state["selected_time"] = tiempos_disponibles[nuevo_indice]
            elif tecla in opciones_variables():
                st.session_state["variable_elegida"] = tecla
            elif tecla in ("ArrowUp", "ArrowDown"):
                var_destino = evento_teclado.get("variable_destino")
                if var_destino in opciones_variables():
                    st.session_state["variable_elegida"] = var_destino
                else:
                    indice_actual = opciones_variables().index(st.session_state["variable_elegida"])
                    desplazamiento = -1 if tecla == "ArrowUp" else 1
                    nuevo_indice = (indice_actual + desplazamiento) % len(opciones_variables())
                    st.session_state["variable_elegida"] = opciones_variables()[nuevo_indice]
