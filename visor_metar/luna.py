"""La luna de los símbolos nocturnos: su fase y la inclinación con que se ve según la latitud.

El llenado es el de la hora del METAR, redondeado, y es el mismo en toda la Tierra. El giro
depende solo de la latitud, no de la hora: así cada sitio tiene la misma luna toda la noche.
En el norte la menguante es una C, en el sur se ve al revés y hacia el ecuador se tumba.
La luna se dibuja sobre la que trae cada SVG de icon_svg_fixed; esos archivos no se tocan.
"""

import base64
import math
import re
from datetime import datetime, timezone
from functools import lru_cache


PASO_LLENADO = 10  # por ciento
# Cada giro distinto es un icono más por símbolo. Medido con METAR reales, viendo todo el mundo:
# cada 5° el mapa tarda lo mismo que con la luna de cuatro fases; cada 1° (el doble de iconos), un 25 % más.
GRADOS_LATITUD = 5
# Desde esta latitud, norte o sur, la luna se dibuja derecha; hacia el ecuador se va tumbando.
LATITUD_DERECHA = 40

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


@lru_cache(maxsize=4096)
def fase_lunar(dt_utc):
    """(llenado, creciente): tanto por ciento iluminado, de PASO_LLENADO en PASO_LLENADO."""
    dias = (dt_utc - J2000).total_seconds() / 86400
    elongacion = 297.850 + 12.19074912 * dias
    anomalia_sol = 357.529 + 0.98560028 * dias
    anomalia_luna = 134.963 + 13.06499295 * dias
    # Términos principales de Meeus: error de unas décimas de grado.
    separacion = (
        elongacion + 6.289 * _seno(anomalia_luna) + 1.274 * _seno(2 * elongacion - anomalia_luna)
        + 0.658 * _seno(2 * elongacion) + 0.214 * _seno(2 * anomalia_luna) - 2.100 * _seno(anomalia_sol)
    ) % 360
    llenado = 50 * (1 - math.cos(math.radians(separacion)))
    return round(llenado / PASO_LLENADO) * PASO_LLENADO, separacion < 180


def luna_del_lugar(dt_utc, latitud):
    """(llenado, creciente, giro); el giro, en grados y sentido horario: 0 en el norte, 180 en el sur."""
    dt_utc = dt_utc.replace(tzinfo=timezone.utc) if dt_utc.tzinfo is None else dt_utc.astimezone(timezone.utc)
    llenado, creciente = fase_lunar(dt_utc)
    latitud = round(float(latitud) / GRADOS_LATITUD) * GRADOS_LATITUD
    giro = 90 - 90 * max(-1.0, min(1.0, latitud / LATITUD_DERECHA))
    # En el ecuador la luz queda abajo, como una U: la menguante se tumba hacia el otro lado.
    return llenado, creciente, giro if creciente else -giro


# La luna de los iconos: el único trazado con relleno degradado y borde blanco.
_LUNA_SVG = re.compile(r'<path fill="url\(#\w+\)" stroke="#FFF(?:FFF)?" stroke-width="4" d="[^"]*"\s*/>')
_DEGRADADO = re.compile(r'<radialGradient[^>]*?\bcx="([\d.]+)"\s+cy="([\d.]+)"\s+r="([\d.]+)"')
_VISTA = re.compile(r'viewBox="[^"]*"')


def _dibujar(llenado, creciente, giro, x, y, radio):
    """Disco completo con la parte iluminada que toque, centrado en (x, y)."""
    manchas = "".join(
        f'<circle cx="{a * radio:.2f}" cy="{b * radio:.2f}" r="{c * radio:.2f}"/>' for a, b, c in MANCHAS)
    r = f"{radio:.2f}"
    if llenado >= 100:
        claro = f'<circle r="{r}" '
    else:
        # Medio borde del disco y, de vuelta, media elipse: el límite entre luz y sombra.
        ancho = f"{radio * abs(1 - llenado / 50):.2f}"
        fuera = int(creciente)
        dentro = fuera if llenado > 50 else 1 - fuera
        claro = f'<path d="M0-{r}A{r} {r} 0 0 {fuera} 0 {r}A{ancho} {r} 0 0 {dentro} 0-{r}z" '
    partes = [f'<g transform="translate({x:.2f} {y:.2f}) rotate({giro:g})">']
    if llenado < 100:
        partes.append(f'<circle r="{r}" fill="{COLOR_SOMBRA}" stroke="{COLOR_BORDE_SOMBRA}" stroke-width="3"/>'
                      f'<g fill="{COLOR_MANCHAS_SOMBRA}">{manchas}</g>')
    if llenado > 0:
        partes.append(
            f'<clipPath id="luz">{claro}/></clipPath>{claro}fill="{COLOR_LUZ}"/>'
            f'<g clip-path="url(#luz)" fill="{COLOR_MANCHAS}">{manchas}</g>'
            f'{claro}fill="none" stroke="#FFF" stroke-width="{BORDE_LUZ}" stroke-linejoin="round"/>')
    return "".join(partes) + "</g>"


def poner_luna(uri, llenado, creciente, giro):
    """El icono con esa luna. Si no se reconoce la suya, lo devuelve igual."""
    svg = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8", "replace")
    luna, degradado = _LUNA_SVG.search(svg), _DEGRADADO.search(svg)
    if not luna or not degradado:
        return uri
    # El degradado está siempre en el mismo punto de la luna: da el centro y el radio del disco.
    cx, cy, r = map(float, degradado.groups())
    escala = r / 27.94
    x, y, radio = cx + 8.87 * escala, cy + 5.63 * escala, 22.6 * escala
    resto = svg[:luna.start()] + svg[luna.end():]
    svg = svg[:luna.start()] + _dibujar(llenado, creciente, giro, x, y, radio) + svg[luna.end():]
    if not re.search(r"<(?:path|rect)\b", resto):
        # Luna sola: el disco entero ocupa más que la luna de antes y se vuelve a centrar.
        svg = _VISTA.sub(f'viewBox="{x - 50:.2f} {y - 50:.2f} 100 100"', svg, count=1)
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode("utf-8")).decode("ascii")
