"""La luna de los símbolos nocturnos: su fase y la inclinación con que se ve en cada estación.

Sale de la hora del METAR y de las coordenadas, sin red. Es aproximada a propósito: cuatro
fases y el giro en pasos de GRADOS_GIRO. En el hemisferio sur se ve al revés que en el norte.
La luna se dibuja sobre la que trae cada SVG de icon_svg_fixed; esos archivos no se tocan.
"""

import base64
import math
import re
from datetime import datetime, timezone
from functools import lru_cache


FASES = ("nueva", "creciente", "llena", "menguante")
# Cada giro distinto es un icono más que pide el navegador; más fino no se aprecia a 40 px.
GRADOS_GIRO = 15

# Forma de C de la creciente y la menguante: 0, media luna recta; cerca de 1, una C muy fina.
CURVA_C = 0.45
BORDE_LUZ = 3
COLOR_SOMBRA = "#22324A"
COLOR_MANCHAS_SOMBRA = "#3D5478"
COLOR_BORDE_SOMBRA = "#8FA9CC"
COLOR_LUZ = "#B4D2FA"
COLOR_MANCHAS = "#6F9BD8"
# Manchas de la cara visible con el norte arriba: x, y, radio, con el disco de radio 1.
MANCHAS = ((-.30, -.42, .25), (.24, -.36, .18), (.42, -.06, .20), (-.52, .04, .22), (-.22, .42, .15))

J2000 = datetime(2000, 1, 1, 12, tzinfo=timezone.utc)


def _seno(grados):
    return math.sin(math.radians(grados))


def _escalar(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cruz(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _vector(longitud, latitud):
    lo, la = math.radians(longitud), math.radians(latitud)
    return (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))


@lru_cache(maxsize=4096)
def _astros(dt_utc):
    """Lo común a toda la Tierra: fase, vectores ecuatoriales y hora sidérea."""
    dias = (dt_utc - J2000).total_seconds() / 86400
    elongacion = 297.850 + 12.19074912 * dias
    anomalia_sol = 357.529 + 0.98560028 * dias
    anomalia_luna = 134.963 + 13.06499295 * dias
    latitud = 5.128 * _seno(93.272 + 13.22935024 * dias)
    # Términos principales de Meeus: error de unas décimas de grado.
    longitud_luna = (
        218.316 + 13.17639647 * dias + 6.289 * _seno(anomalia_luna)
        + 1.274 * _seno(2 * elongacion - anomalia_luna) + 0.658 * _seno(2 * elongacion)
        + 0.214 * _seno(2 * anomalia_luna) - 0.185 * _seno(anomalia_sol)
    )
    longitud_sol = 280.466 + 0.98564736 * dias + 1.915 * _seno(anomalia_sol) + 0.020 * _seno(2 * anomalia_sol)

    oblicuidad = math.radians(23.439)
    coseno, seno = math.cos(oblicuidad), math.sin(oblicuidad)

    def ecuatorial(v):
        return (v[0], v[1] * coseno - v[2] * seno, v[1] * seno + v[2] * coseno)

    fase = FASES[round(((longitud_luna - longitud_sol) % 360) / 90) % 4]
    sideral = 280.461 + 360.98564737 * dias
    return fase, ecuatorial(_vector(longitud_luna, latitud)), ecuatorial((0.0, 0.0, 1.0)), sideral


def luna_del_lugar(dt_utc, latitud, longitud):
    """(fase, giro) de la luna; el giro, en grados y sentido horario respecto a su norte."""
    dt_utc = dt_utc.replace(tzinfo=timezone.utc) if dt_utc.tzinfo is None else dt_utc.astimezone(timezone.utc)
    fase, luna, norte, sideral = _astros(dt_utc)
    vertical = _vector(sideral + float(longitud), float(latitud))
    # Quien mira la luna tiene la vertical arriba; «derecha» es perpendicular a las dos.
    derecha = _cruz(luna, vertical)
    arriba = _cruz(derecha, luna)
    giro = math.degrees(math.atan2(_escalar(norte, derecha), _escalar(norte, arriba)))
    return fase, round(giro / GRADOS_GIRO) * GRADOS_GIRO % 360


# La luna de los iconos: el único trazado con relleno degradado y borde blanco.
_LUNA_SVG = re.compile(r'<path fill="url\(#\w+\)" stroke="#FFF(?:FFF)?" stroke-width="4" d="[^"]*"\s*/>')
_DEGRADADO = re.compile(r'<radialGradient[^>]*?\bcx="([\d.]+)"\s+cy="([\d.]+)"\s+r="([\d.]+)"')
_VISTA = re.compile(r'viewBox="[^"]*"')


def _dibujar(fase, giro, x, y, radio):
    """Disco completo con la parte iluminada que toque, centrado en (x, y)."""
    manchas = "".join(
        f'<circle cx="{a * radio:.2f}" cy="{b * radio:.2f}" r="{c * radio:.2f}"/>' for a, b, c in MANCHAS)
    r = f"{radio:.2f}"
    # En los cuartos, la luz es una C: por dentro la limita una elipse de ancho CURVA_C.
    c = f"{radio * CURVA_C:.2f}"
    claro = {
        "llena": f'<circle r="{r}" ',
        "creciente": f'<path d="M0-{r}A{r} {r} 0 0 1 0 {r}A{c} {r} 0 0 0 0-{r}z" ',
        "menguante": f'<path d="M0-{r}A{r} {r} 0 0 0 0 {r}A{c} {r} 0 0 1 0-{r}z" ',
    }.get(fase)
    partes = [f'<g transform="translate({x:.2f} {y:.2f}) rotate({giro})">']
    if fase != "llena":
        partes.append(f'<circle r="{r}" fill="{COLOR_SOMBRA}" stroke="{COLOR_BORDE_SOMBRA}" stroke-width="3"/>'
                      f'<g fill="{COLOR_MANCHAS_SOMBRA}">{manchas}</g>')
    if claro:
        partes.append(
            f'<clipPath id="luz">{claro}/></clipPath>{claro}fill="{COLOR_LUZ}"/>'
            f'<g clip-path="url(#luz)" fill="{COLOR_MANCHAS}">{manchas}</g>'
            f'{claro}fill="none" stroke="#FFF" stroke-width="{BORDE_LUZ}" stroke-linejoin="round"/>')
    return "".join(partes) + "</g>"


def poner_luna(uri, fase, giro):
    """El icono con la luna de esa fase. Si no se reconoce la suya, lo devuelve igual."""
    svg = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8", "replace")
    luna, degradado = _LUNA_SVG.search(svg), _DEGRADADO.search(svg)
    if not luna or not degradado:
        return uri
    # El degradado está siempre en el mismo punto de la luna: da el centro y el radio del disco.
    cx, cy, r = map(float, degradado.groups())
    escala = r / 27.94
    x, y, radio = cx + 8.87 * escala, cy + 5.63 * escala, 22.6 * escala
    resto = svg[:luna.start()] + svg[luna.end():]
    svg = svg[:luna.start()] + _dibujar(fase, giro, x, y, radio) + svg[luna.end():]
    if not re.search(r"<(?:path|rect)\b", resto):
        # Luna sola: el disco entero ocupa más que la luna de antes y se vuelve a centrar.
        svg = _VISTA.sub(f'viewBox="{x - 50:.2f} {y - 50:.2f} 100 100"', svg, count=1)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
