"""Cabecera del visor y aviso de datos atrasados."""

from datetime import datetime, timezone

import streamlit as st


VERSION = "v3.06"
MINUTOS_AVISO_ATRASO = 75  # los METAR se emiten cada 30 o 60 minutos


@st.fragment(run_every="60s")
def mostrar_aviso_datos_atrasados():
    """Avisa si el METAR más reciente de la base es viejo. Se revisa cada minuto."""
    ultimo_metar = st.session_state["ultimo_metar"]
    minutos = int((datetime.now(timezone.utc) - ultimo_metar).total_seconds() // 60)
    if minutos < MINUTOS_AVISO_ATRASO:
        return
    horas, resto = divmod(minutos, 60)
    edad = f"{horas} h {resto:02d} min" if horas else f"{resto} min"
    st.markdown(
        '<div role="alert" class="metar-atraso">'
        f'<b>Datos de hace {edad}.</b> Revisa el recopilador.</div>',
        unsafe_allow_html=True,
    )


def mostrar_cabecera(destino, estaciones_con_dato, radar_disponible, mensaje_estado_radar):
    """Resumen de la esquina superior derecha: estaciones con dato y radar."""
    texto_radar = "Radar" if radar_disponible else "Sin radar"
    cantidad = f"{estaciones_con_dato:,}".replace(",", ".")
    contenido = (
        '<div class="metar-estado">'
        '<span title="Con METAR a esta hora">'
        f'<i data-ok="{int(bool(estaciones_con_dato))}"></i><b>{cantidad}</b> {"estación" if estaciones_con_dato == 1 else "estaciones"}</span>'
        f'<span title="{mensaje_estado_radar}"><i data-ok="{int(radar_disponible)}"></i>{texto_radar}</span>'
        "</div>"
    )
    st.session_state["_cabecera_html"] = contenido
    destino.markdown(contenido, unsafe_allow_html=True)


def reservar_cabecera(destino):
    """Mientras se carga otro país se deja el resumen anterior."""
    destino.markdown(
        st.session_state.get("_cabecera_html", '<div class="metar-estado" hidden></div>'), unsafe_allow_html=True
    )
