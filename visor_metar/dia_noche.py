"""Sol o luna del símbolo, según la posición con la que se dibuja la estación.

La base puede traer un sol de noche (hasta la v4.28, el recopilador no tenía coordenadas de
algunas estaciones). Se corrige solo al mostrarlo; la base no se toca.
"""

import math
from datetime import timezone


DE_NOCHE = {
    "sol.svg": "luna.svg",
    "sol_nubes.svg": "luna_nubes.svg",
    "sol_few20.svg": "luna_few20.svg",
    "sol_nube_oscura.svg": "luna_nube_oscura.svg",
    "sol_ra_nube_oscura.svg": "luna_ra_nube_oscura.svg",
    "sol_ra.svg": "luna_ra.svg",
    "dz_few.svg": "luna_ra.svg",
    "pocas_nubes_sol.svg": "pocas_nubes_luna.svg",
    "vcsh_sol.svg": "vcsh_luna.svg",
    "vcsh_sol_nube_oscura.svg": "vcsh_luna_nube_oscura.svg",
    "niebla_parcial_sol.svg": "niebla_parcial_luna.svg",
}
# luna_ra.svg no se invierte: puede venir de sol_ra.svg o de dz_few.svg.
DE_DIA = {
    "luna.svg": "sol.svg",
    "luna_nubes.svg": "sol_nubes.svg",
    "luna_few20.svg": "sol_few20.svg",
    "luna_nube_oscura.svg": "sol_nube_oscura.svg",
    "luna_ra_nube_oscura.svg": "sol_ra_nube_oscura.svg",
    "pocas_nubes_luna.svg": "pocas_nubes_sol.svg",
    "vcsh_luna.svg": "vcsh_sol.svg",
    "vcsh_luna_nube_oscura.svg": "vcsh_sol_nube_oscura.svg",
    "niebla_parcial_luna.svg": "niebla_parcial_sol.svg",
}

# Símbolos en los que luna.py dibuja la fase y la inclinación de cada lugar.
CON_LUNA = frozenset(DE_NOCHE.values())


def es_de_noche(dt_utc, latitud, longitud):
    """Sol bajo el horizonte en la estación. Misma fórmula que el recopilador."""
    if dt_utc is None or latitud is None or longitud is None:
        return False
    try:
        if dt_utc.tzinfo is None:
            dt_utc = dt_utc.replace(tzinfo=timezone.utc)
        else:
            dt_utc = dt_utc.astimezone(timezone.utc)
        lat = math.radians(float(latitud))
        lon = float(longitud)
        if not (-90 <= math.degrees(lat) <= 90 and -180 <= lon <= 180):
            return False
        anio, mes = dt_utc.year, dt_utc.month
        dia = dt_utc.day + (dt_utc.hour + dt_utc.minute / 60 + dt_utc.second / 3600) / 24
        if mes <= 2:
            anio -= 1
            mes += 12
        a = anio // 100
        b = 2 - a + a // 4
        jd = int(365.25 * (anio + 4716)) + int(30.6001 * (mes + 1)) + dia + b - 1524.5
        t = (jd - 2451545.0) / 36525.0
        l0 = (280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360
        m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
        excentricidad = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
        mr = math.radians(m)
        centro = (math.sin(mr) * (1.914602 - t * (0.004817 + 0.000014 * t))
                  + math.sin(2 * mr) * (0.019993 - 0.000101 * t)
                  + math.sin(3 * mr) * 0.000289)
        omega = 125.04 - 1934.136 * t
        lambda_sol = l0 + centro - 0.00569 - 0.00478 * math.sin(math.radians(omega))
        epsilon0 = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
        epsilon = epsilon0 + 0.00256 * math.cos(math.radians(omega))
        decl = math.asin(math.sin(math.radians(epsilon)) * math.sin(math.radians(lambda_sol)))
        y = math.tan(math.radians(epsilon) / 2) ** 2
        l0r = math.radians(l0)
        eqtime = 4 * math.degrees(
            y * math.sin(2 * l0r) - 2 * excentricidad * math.sin(mr)
            + 4 * excentricidad * y * math.sin(mr) * math.cos(2 * l0r)
            - 0.5 * y * y * math.sin(4 * l0r)
            - 1.25 * excentricidad * excentricidad * math.sin(2 * mr))
        minutos = dt_utc.hour * 60 + dt_utc.minute + dt_utc.second / 60
        ha = math.radians((minutos + eqtime + 4 * lon) / 4 - 180)
        seno = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(ha)
        elevacion = math.degrees(math.asin(max(-1.0, min(1.0, seno))))
        return elevacion <= -0.833
    except (TypeError, ValueError, OverflowError):
        return False


def ajustar_simbolo(simbolo, dt_utc, latitud, longitud):
    """Cambia sol por luna, o al revés, si no corresponde; el resto queda igual."""
    if simbolo in DE_NOCHE and es_de_noche(dt_utc, latitud, longitud):
        return DE_NOCHE[simbolo]
    if simbolo in DE_DIA and not es_de_noche(dt_utc, latitud, longitud):
        return DE_DIA[simbolo]
    return simbolo
