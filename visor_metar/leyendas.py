"""Leyenda de cada variable: la misma en el panel lateral y con el panel plegado (web/hud.html)."""

import streamlit as st

from .estado import PRECIPITACION


# variable: (unidad, nota, paradas del degradado (posición %, color, etiqueta))
DEGRADADOS = {
    "Temperatura": ("°C", "", [
        (0, "#9370DB", "−20"), (14.3, "#6495ED", "−10"), (28.6, "#00BFFF", "0"),
        (42.9, "#32CD32", "10"), (57.1, "#FFD700", "20"), (78.6, "#FF7F50", "35"),
        (100, "#DC143C", "40+"),
    ]),
    "Temp 24h": ("°C", "Respecto a ayer", [
        (0, "#0000FF", "−15"), (25, "#87CEFA", "−7,5"), (50, "#FFFFFF", "0"),
        (75, "#FFA500", "+7,5"), (100, "#FF0000", "+15"),
    ]),
    "Presión": ("hPa", "", [
        (0, "#0000FF", "≤998"), (50, "#FFFFFF", "1013"), (100, "#FF0000", "≥1028"),
    ]),
    "Humedad": ("%", "", [
        (0, "#DC2323", "0"), (25, "#F57D23", "25"), (50, "#F5D22D", "50"),
        (70, "#46B95F", "70"), (85, "#2DAACD", "85"), (100, "#1437B4", "100"),
    ]),
}
# variable: (unidad, nota, bloques (color, rango))
BLOQUES = {
    "Visibilidad": ("km", "", [
        ("#991B1B", "<1"), ("#EF4444", "1–2"), ("#F97316", "2–4"),
        ("#EAB308", "4–6"), ("#16A34A", "6–8"), ("#0EA5E9", "≥8"),
    ]),
    "Viento": ("kt", "Aro: calma · Sin flecha: variable", [
        ("#50B4EB", "1–4"), ("#00BEC8", "5–9"), ("#28BE64", "10–14"),
        ("#F5BE23", "15–19"), ("#F28C28", "20–24"), ("#DC2D2D", "≥25"),
    ]),
    PRECIPITACION: ("mm", "Gris: 0", [
        ("#7DD3FC", "<1"), ("#2E90FA", "1–5"), ("#22C55E", "5–15"),
        ("#FACC15", "15–30"), ("#F97316", "30–60"), ("#D92D8A", "≥60"),
    ]),
}


def html_leyenda(variable):
    """Contenido de la leyenda, sin la caja que lo rodea."""
    if variable in DEGRADADOS:
        unidad, nota, paradas = DEGRADADOS[variable]
        gradiente = ", ".join(f"{color} {posicion}%" for posicion, color, _ in paradas)
        escala = (
            f'<div class="metar-leyenda-barra" style="background:linear-gradient(90deg,{gradiente});"></div>'
            '<div class="metar-leyenda-marcas">'
            + "".join(f'<span style="color:#F8FAFC;">{etiqueta}</span>' for _, _, etiqueta in paradas) + "</div>"
        )
    elif variable in BLOQUES:
        unidad, nota, bloques = BLOQUES[variable]
        escala = '<div class="metar-leyenda-bloques">' + "".join(
            f'<span style="color:#F8FAFC;"><i style="background:{color};"></i>{rango}</span>'
            for color, rango in bloques
        ) + "</div>"
    else:
        return ""  # los símbolos se explican solos
    return (
        f'<div class="metar-leyenda-titulo"><span>{unidad}</span><span>{nota}</span></div>{escala}'
    )


def mostrar_leyenda_variable(variable, acumulado=""):
    contenido = html_leyenda(variable)
    if acumulado:  # lo mismo hace web/hud.html con el panel plegado
        contenido = contenido.replace("<span>mm</span>", f"<span>mm en {acumulado}</span>")
    if contenido:
        st.markdown(f'<div class="metar-leyenda">{contenido}</div>', unsafe_allow_html=True)
