"""Serie de 36 horas de la tarjeta emergente."""

import math
from bisect import bisect_right
from datetime import datetime, timedelta, timezone

from .colores import es_numero_valido
from .cache import obtener_cache_renderizado_ram


# Magnitud -> (campo del registro, unidad, color del trazo, color del área, decimales)
SERIES = {
    "Temperatura": ("temp", "°C", "#FBBF24", "rgba(251,191,36,0.16)", 0),
    "Temp 24h": ("temp", "°C", "#38BDF8", "rgba(56,189,248,0.16)", 1),
    "Presión": ("pres", "hPa", "#A78BFA", "rgba(167,139,250,0.16)", 0),
    "Visibilidad": ("vis", "km", "#34D399", "rgba(52,211,153,0.16)", 1),
    "Humedad": ("humedad", "%", "#7DD3FC", "rgba(125,211,252,0.16)", 0),
    "Viento": ("viento_vel", "kt", "#FB923C", "rgba(251,146,60,0.16)", 0),
}
MINUTOS_CURVA = 10  # cada cuánto se vuelve a trazar la curva: «Ahora» es su borde derecho
X1 = 277.0
Y0, Y1 = 4.0, 36.0  # las mismas líneas están dibujadas en web/tarjeta.html
SEGUNDOS_36H = 36.0 * 3600.0


def _titulo(var_key):
    return ("Temperatura" if var_key == "Temp 24h" else var_key) + (" (hPa)" if var_key == "Presión" else "") + " · 36 h"


def _tarjeta_sin_curva(var_key):
    return {
        "spark_titulo": _titulo(var_key),
        "spark_rango": "",
        "spark_poly_pts": "",
        "spark_area_pts": "",
        "spark_symbol_marks": "",
        "spark_stroke": "#FBBF24",
        "spark_fill": "rgba(251,191,36,0.16)",
        "spark_ultimo_x": 0.0,
        "spark_ultimo_y": 0.0,
        "spark_cursor_x": 0.0,
        "spark_cursor_y": 0.0,
        "spark_cursor_display": "none",
        "spark_svg_display": "none",
        "spark_vacio_display": "block",
        "spark_vacio_texto": "Sin datos suficientes",
        "spark_eje_y": "",
        "spark_eje_x": "",
        "spark_y_max": "—",
        "spark_y_mid": "—",
        "spark_y_min": "—",
        "spark_plot_x0": "43",
        "spark_y_label_x": "39",
        "spark_grid_x1": "101.5",
        "spark_grid_x2": "160",
        "spark_grid_x3": "218.5",
        "spark_grid_x4": "277",
        "spark_hora_ref": "",
    }


def _utc(dt):
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _x_de_fecha(fecha, inicio, x0):
    fraccion = (fecha - inicio).total_seconds() / SEGUNDOS_36H
    return x0 + max(0.0, min(1.0, fraccion)) * (X1 - x0)


def _y_de_valor(valor, escala_min, escala_max):
    norma = (valor - escala_min) / (escala_max - escala_min)
    return Y1 - max(0.0, min(1.0, norma)) * (Y1 - Y0)


def _trazar_curva(registros_estacion, var_key, ahora):
    """Todo lo que no depende de la hora elegida. None si no hay ningún valor en las 36 h."""
    campo, unidad, trazo_hex, area_rgba, decimales = SERIES[var_key]
    inicio = ahora - timedelta(hours=36)

    def formato(v):
        return f"{v:.{decimales}f}"

    # Por fecha: si hay duplicados se conserva la última observación válida.
    por_fecha = {}
    for registro in registros_estacion:
        dt_r, valor = registro.get("dt"), registro.get(campo)
        if dt_r is None or not es_numero_valido(valor):
            continue
        dt_r = _utc(dt_r)
        if inicio <= dt_r <= ahora:
            por_fecha[dt_r] = float(valor)
    puntos = sorted(por_fecha.items())
    if not puntos:
        return None

    unico = len(puntos) == 1
    if unico:
        # En la tarjeta «Símbolos» un solo valor basta: duplicarlo permite calcular la escala.
        fecha, valor = puntos[0]
        puntos.append((min(ahora, fecha + timedelta(seconds=1)), valor))
    if len(puntos) > 100:
        indices = sorted(set(round(i * (len(puntos) - 1) / 99) for i in range(100)))
        puntos = [puntos[i] for i in indices]

    valores = [valor for _, valor in puntos]
    v_min, v_max = min(valores), max(valores)
    if abs(v_max - v_min) < 1e-9:
        margen = max(1.0, abs(v_max) * 0.03)
    else:
        margen = (v_max - v_min) * 0.12
    escala = (v_min - margen, v_max + margen)

    # Reserva a la izquierda el ancho estimado de las etiquetas del eje Y, con un
    # límite para que el gráfico no se quede sin área útil.
    unidad_eje = "" if var_key == "Presión" else f" {unidad}"
    etiquetas_y = [f"{formato(v)}{unidad_eje}" for v in (v_max, (v_min + v_max) / 2.0, v_min)]
    ancho_etiqueta = max(map(len, etiquetas_y)) * 4.35
    x0 = max(26.0, min(94.0, ancho_etiqueta + 8.0))
    ancho = X1 - x0

    coords = [
        (round(_x_de_fecha(fecha, inicio, x0), 1), round(_y_de_valor(valor, *escala), 1))
        for fecha, valor in puntos
    ]
    poly_pts = " ".join(f"{x},{y}" for x, y in coords)
    return {
        "ahora": ahora,
        "inicio": inicio,
        "x0": x0,
        "escala": escala,
        "puntos": puntos,
        "unico": unico,
        "campos": {
            "spark_titulo": _titulo(var_key),
            "spark_rango": f"mín {formato(v_min)} · máx {formato(v_max)}{unidad_eje}",
            "spark_poly_pts": poly_pts,
            "spark_area_pts": f"{coords[0][0]},{Y1} {poly_pts} {coords[-1][0]},{Y1}",
            # Mini símbolos sobre la gráfica: desactivados deliberadamente.
            "spark_symbol_marks": "",
            "spark_stroke": trazo_hex,
            "spark_fill": area_rgba,
            "spark_ultimo_x": coords[-1][0],
            "spark_ultimo_y": coords[-1][1],
            "spark_svg_display": "block",
            "spark_vacio_display": "none",
            "spark_vacio_texto": "",
            "spark_eje_y": "",
            "spark_eje_x": "",
            "spark_y_max": etiquetas_y[0],
            "spark_y_mid": etiquetas_y[1],
            "spark_y_min": etiquetas_y[2],
            "spark_plot_x0": f"{x0:.1f}",
            "spark_y_label_x": f"{x0 - 4.0:.1f}",
            # Cinco divisiones temporales dentro del ancho útil restante.
            "spark_grid_x1": f"{x0 + ancho * 0.25:.1f}",
            "spark_grid_x2": f"{x0 + ancho * 0.50:.1f}",
            "spark_grid_x3": f"{x0 + ancho * 0.75:.1f}",
            "spark_grid_x4": f"{X1:.1f}",
        },
    }


def _obtener_curva(registros_estacion, var_key, ahora):
    """Curva ya trazada si los METAR de la estación no han cambiado."""
    campo = SERIES[var_key][0]
    clave = (
        tuple((r.get("dt"), r.get(campo)) for r in registros_estacion),
        var_key,
        int(ahora.timestamp()) // (MINUTOS_CURVA * 60),
    )
    curvas = obtener_cache_renderizado_ram()["curvas_36h"]
    curva = curvas.get(clave)
    if curva is None:
        curva = _trazar_curva(registros_estacion, var_key, ahora)
        if curva is not None:
            curvas[clave] = curva
    return curva


def _valor_en(puntos, fecha):
    """Valor de la serie en esa fecha, interpolado; fuera de ella, el del extremo más próximo."""
    if fecha <= puntos[0][0]:
        return puntos[0][1]
    if fecha >= puntos[-1][0]:
        return puntos[-1][1]
    i = bisect_right(puntos, fecha, key=lambda punto: punto[0])
    (t0, v0), (t1, v1) = puntos[i - 1], puntos[i]
    return v0 + (v1 - v0) * ((fecha - t0).total_seconds() / (t1 - t0).total_seconds())


def construir_datos_sparkline_24h(registros_estacion, dt_referencia, variable_activa):
    """Serie fija de 36 h hasta ahora, con cursor rojo en el tiempo seleccionado."""
    var_key = variable_activa if variable_activa in SERIES else "Temperatura"
    if not registros_estacion or dt_referencia is None:
        return _tarjeta_sin_curva(var_key)
    ahora = datetime.now(timezone.utc)
    curva = _obtener_curva(registros_estacion, var_key, ahora)
    if curva is None or (curva["unico"] and variable_activa != "Símbolos"):
        return _tarjeta_sin_curva(var_key)

    # El último dato se redondea a 30 min y puede caer en el futuro: el cursor
    # se queda entonces en el borde derecho («Ahora») en vez de desaparecer.
    dt_referencia = min(_utc(dt_referencia), ahora)
    dt_cursor = min(dt_referencia, curva["ahora"])
    visible = dt_cursor >= curva["inicio"]
    return {
        **curva["campos"],
        "spark_cursor_x": round(_x_de_fecha(dt_cursor, curva["inicio"], curva["x0"]), 1),
        "spark_cursor_y": (
            round(_y_de_valor(_valor_en(curva["puntos"], dt_cursor), *curva["escala"]), 1)
            if visible else 0.0
        ),
        "spark_cursor_display": "block" if visible else "none",
        "spark_hora_ref": dt_referencia.strftime("%d/%m %H:%M UTC"),
    }
