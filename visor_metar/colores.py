"""Escalas de color, umbrales operativos y validación numérica."""

import math

import pandas as pd


OPACIDAD = 220
GRIS = [150, 150, 150, OPACIDAD]

PARADAS_TEMPERATURA = [
    (-20, (147, 112, 219)), (-10, (100, 149, 237)), (0, (0, 191, 255)), (10, (50, 205, 50)),
    (20, (255, 215, 0)), (35, (255, 127, 80)), (40, (220, 20, 60)),
]
PARADAS_CAMBIO = [
    (-15, (0, 0, 255)), (-7.5, (135, 206, 250)), (0, (255, 255, 255)),
    (7.5, (255, 165, 0)), (15, (255, 0, 0)),
]
PARADAS_PRESION = [(998, (0, 0, 255)), (1013, (255, 255, 255)), (1028, (255, 0, 0))]
PARADAS_HUMEDAD = [
    (0, (220, 35, 35)), (25, (245, 125, 35)), (50, (245, 210, 45)),
    (70, (70, 185, 95)), (85, (45, 170, 205)), (100, (20, 55, 180)),
]


def interpolar_color(valor, paradas):
    """Color [r, g, b, a] entre las dos paradas vecinas; fuera de rango, el del extremo."""
    v = max(paradas[0][0], min(paradas[-1][0], float(valor)))
    for (v1, c1), (v2, c2) in zip(paradas, paradas[1:]):
        if v <= v2:
            factor = (v - v1) / (v2 - v1)
            return [int(a + factor * (b - a)) for a, b in zip(c1, c2)] + [OPACIDAD]


def obtener_color_temperatura(temp_num):
    if temp_num is None or pd.isna(temp_num):
        return list(GRIS)
    return interpolar_color(temp_num, PARADAS_TEMPERATURA)


def obtener_color_cambio(diff_num):
    if diff_num is None or pd.isna(diff_num):
        return None
    return interpolar_color(diff_num, PARADAS_CAMBIO)


def obtener_color_presion(pres_num):
    if pres_num is None or pd.isna(pres_num):
        return None
    return interpolar_color(pres_num, PARADAS_PRESION)


def obtener_color_humedad(hr):
    if hr is None or pd.isna(hr):
        return None
    return interpolar_color(hr, PARADAS_HUMEDAD)


def obtener_color_visibilidad(vis_km):
    """Color discreto de visibilidad, coherente con la colorbar del visor."""
    if vis_km is None or pd.isna(vis_km):
        return None
    try:
        v = float(vis_km)
    except (TypeError, ValueError):
        return None

    # Intervalos: <1, 1–2, 2–4, 4–6, 6–8 y >=8 km.
    if v < 1.0:
        rgb = (153, 27, 27)       # rojo fuerte #991B1B
    elif v < 2.0:
        rgb = (239, 68, 68)      # rojo suave #EF4444
    elif v < 4.0:
        rgb = (249, 115, 22)     # naranja #F97316
    elif v < 6.0:
        rgb = (234, 179, 8)      # amarillo #EAB308
    elif v < 8.0:
        rgb = (22, 163, 74)      # verde #16A34A
    else:
        rgb = (14, 165, 233)     # azul #0EA5E9
    return [*rgb, 220]


def obtener_color_viento(velocidad):
    if velocidad is None or pd.isna(velocidad):
        return [140, 140, 140, 220]
    v = max(0, float(velocidad))
    if math.isclose(v, 0.0, rel_tol=0.0, abs_tol=1e-9):
        return [245, 245, 245, 255]
    if v < 5:
        return [80, 180, 235, 235]
    elif v < 10:
        return [0, 190, 200, 235]
    elif v < 15:
        return [40, 190, 100, 235]
    elif v < 20:
        return [245, 190, 35, 245]
    elif v < 25:
        return [242, 140, 40, 245]
    return [220, 45, 45, 245]


def es_numero_valido(val):
    if val is None or isinstance(val, bool):
        return False
    try:
        f = float(val)
        return math.isfinite(f)
    except (TypeError, ValueError):
        return False


def redondear_viento(velocidad):
    """Nudos enteros para mostrar; None si no hay dato. La base conserva los decimales.

    Un viento flojo no llega a 0, que se leería como calma.
    """
    if not es_numero_valido(velocidad):
        return None
    v = float(velocidad)
    return max(1, math.floor(v + 0.5)) if v > 0 else 0


def texto_visibilidad_mapa(km):
    """Kilómetros enteros, hasta 10. Por debajo de 0,5 lleva un decimal: un 0 escondería la niebla."""
    if not es_numero_valido(km):
        return ""
    v = float(km)
    if v < 0.05:
        return "<0.1"
    return f"{v:.1f}" if v < 0.5 else str(min(10, math.floor(v + 0.5)))


def texto_visibilidad_tarjeta(km):
    """El valor del METAR, sin redondear a enteros; 9999 significa 10 km o más."""
    if not es_numero_valido(km):
        return "—"
    v = float(km)
    if v >= 10:
        return "≥10 km"
    return f"{v:.{2 if v < 1 else 1}f}".rstrip("0").rstrip(".") + " km"


def evaluar_umbrales_estacion(temp_actual, cambio_24h, pres_actual, vis_actual, humedad_actual, viento_vel, viento_racha, hay_fenomeno):
    """Evalúa umbrales operativos rápidos para el mapa y la tarjeta sin saturar la interfaz."""
    alerta_temp = es_numero_valido(temp_actual) and (float(temp_actual) >= 38.0 or float(temp_actual) <= -15.0)
    alerta_cambio = es_numero_valido(cambio_24h) and abs(float(cambio_24h)) >= 8.0
    alerta_pres = es_numero_valido(pres_actual) and (float(pres_actual) <= 998.0 or float(pres_actual) >= 1030.0)
    alerta_vis = es_numero_valido(vis_actual) and float(vis_actual) <= 3.0
    racha_o_viento = 0.0
    if es_numero_valido(viento_racha):
        racha_o_viento = max(racha_o_viento, float(viento_racha))
    if es_numero_valido(viento_vel):
        racha_o_viento = max(racha_o_viento, float(viento_vel))
    alerta_viento = racha_o_viento >= 25.0

    estilo_normal_texto = "color:#F1F5F9;"
    estilo_resalte_texto = "color:#FCA5A5;font-weight:700;"

    return {
        "temp_style": estilo_resalte_texto if alerta_temp else estilo_normal_texto,
        "pres_style": estilo_resalte_texto if alerta_pres else estilo_normal_texto,
        "vis_style": estilo_resalte_texto if alerta_vis else estilo_normal_texto,
        "cambio_style": estilo_resalte_texto if alerta_cambio else estilo_normal_texto,
        "viento_style": estilo_resalte_texto if alerta_viento else estilo_normal_texto,
        "racha_style": estilo_resalte_texto if (es_numero_valido(viento_racha) and float(viento_racha) >= 25.0) else estilo_normal_texto,
    }
