"""Textos de la tarjeta de estación, sacados solo de lo que dice el METAR."""

import re

from .colores import es_numero_valido, redondear_viento


SIN_DATO = "—"

COBERTURAS = (  # de más a menos cielo cubierto
    ("OVC", "Cubierto"), ("BKN", "Muy nuboso"), ("SCT", "Nubes dispersas"), ("FEW", "Pocas nubes"),
)
CIELO_SIN_NUBES = (
    ("SKC", "Despejado"), ("CAVOK", "Sin nubes"), ("NSC", "Sin nubes"),
    ("CLR", "Sin nubes"), ("NCD", "Sin nubes"),
)
FENOMENOS = {
    "RA": "lluvia", "DZ": "llovizna", "SN": "nieve", "SG": "cinarra", "IC": "cristales de hielo",
    "PL": "hielo granulado", "GR": "granizo", "GS": "granizo pequeño",
    "UP": "precipitación", "BR": "neblina", "FG": "niebla", "FU": "humo",
    "VA": "ceniza volcánica", "DU": "polvo", "SA": "arena", "HZ": "calima",
    "PY": "agua pulverizada", "PO": "remolinos de polvo", "SQ": "turbonada", "FC": "nube embudo",
    "SS": "tormenta de arena", "DS": "tormenta de polvo",
}
GRUPOS_PROPIOS = {
    "+FC": "tornado o tromba", "MIFG": "niebla baja", "BCFG": "bancos de niebla",
    "PRFG": "niebla parcial", "BLSN": "ventisca", "DRSN": "ventisca baja",
    "BLDU": "polvo levantado", "BLSA": "arena levantada",
    "DRDU": "polvo a ras de suelo", "DRSA": "arena a ras de suelo",
}
PATRON_FENOMENO = re.compile(
    r"([+-]?)(VC)?(SH|TS|FZ)?((?:" + "|".join(FENOMENOS) + r")*)"
)


def _unir(textos):
    return " y ".join(filter(None, [", ".join(textos[:-1]), textos[-1]])) if textos else ""


def _mayuscula(texto):
    return texto[:1].upper() + texto[1:]


def _describir_fenomeno(grupo):
    """«-SHRA» -> «chubascos débiles»; None si el grupo no se reconoce."""
    grupo = str(grupo).upper().strip()
    if grupo in GRUPOS_PROPIOS:
        return GRUPOS_PROPIOS[grupo]
    sin_vecindad = grupo.removeprefix("VC")
    if sin_vecindad in GRUPOS_PROPIOS:
        return GRUPOS_PROPIOS[sin_vecindad] + " cerca"
    m = PATRON_FENOMENO.fullmatch(grupo)
    if not m or not (m.group(3) or m.group(4)):
        return None
    signo, cerca, descriptor, siglas = m.groups()
    nombres = [FENOMENOS[siglas[i:i + 2]] for i in range(0, len(siglas), 2)]
    fuerza = {"-": " débil", "+": " fuerte"}.get(signo, "")
    plural = fuerza + "es" if signo == "-" else fuerza + "s" if signo else ""
    if descriptor == "SH":
        texto = "chubascos" + plural + (" de " + _unir(nombres) if nombres and nombres != ["lluvia"] else "")
    else:
        texto = _unir(nombres)
        if descriptor == "FZ":
            texto = f"{texto} engelante" if texto else "precipitación engelante"
        texto += plural if len(nombres) > 1 or siglas in {"IC", "PO"} else fuerza
        if descriptor == "TS":
            texto = f"tormenta con {texto}" if nombres else "tormenta" + fuerza
    return texto + (" cerca" if cerca else "")


def _altura(centenas):
    """Centenas de pies del METAR en metros: «009» -> «270 m»."""
    metros = int(centenas) * 30.48
    if metros == 0:
        return "<30 m"
    metros = round(metros, -1 if metros < 1000 else -2)
    return f"{metros:.0f} m"


def grupos_observados(metar):
    """Grupos del informe anteriores a la tendencia y a las observaciones (RMK)."""
    grupos = []
    for grupo in str(metar or "").upper().replace("=", " ").split():
        if grupo in {"RMK", "TEMPO", "BECMG", "NOSIG", "INTER", "PROB30", "PROB40"}:
            break
        grupos.append(grupo)
    return grupos


def describir_cielo(fenomenos, nubes, observados):
    """(título, detalle) del estado del cielo; vacíos si el METAR no lo informa."""
    capas = [
        m.groups() for m in
        (re.match(r"(FEW|SCT|BKN|OVC|VV)(\d{3})?", str(n).upper()) for n in (nubes or [])) if m
    ]
    tipos = {tipo for tipo, _ in capas}
    cobertura = next((texto for sigla, texto in COBERTURAS if sigla in tipos), "")
    if not cobertura and "VV" in tipos:
        cobertura = "Cielo no visible"
    if not capas:
        cobertura = next((texto for sigla, texto in CIELO_SIN_NUBES if sigla in observados), "")

    alturas = [altura for tipo, altura in capas if tipo != "VV" and altura]
    vertical = next((altura for tipo, altura in capas if tipo == "VV" and altura), None)
    if alturas:
        detalle = f"Nubes {'desde' if len(capas) > 1 else 'a'} {_altura(min(alturas))}"
    elif vertical:
        detalle = f"Vis. vertical: {_altura(vertical)}"
    else:
        detalle = ""

    fenomeno = _unir([t for t in map(_describir_fenomeno, fenomenos or []) if t])
    if not fenomeno:
        return cobertura, detalle
    if cobertura and detalle:
        detalle = f"{cobertura}, {detalle[0].lower()}{detalle[1:]}"
    return _mayuscula(fenomeno), detalle or cobertura


def crear_textos_tarjeta(registro):
    """Campos de texto que usa web/tarjeta.html y que no dependen de la hora del mapa."""
    observados = grupos_observados(registro["metar"])
    titulo, detalle = describir_cielo(registro.get("phenomena"), registro.get("clouds"), observados)
    velocidad = redondear_viento(registro.get("viento_vel"))
    racha = redondear_viento(registro.get("viento_racha"))
    cambio, presion = registro.get("temp24h_delta_precalc"), registro.get("pres")

    if velocidad is None:
        viento = SIN_DATO
    elif velocidad == 0:
        viento = "Calma"
    else:
        viento = f"{velocidad} kt"
    return {
        "hora_metar": registro["dt"].strftime("%d/%m · %H:%M UTC"),
        "cielo_titulo": titulo,
        "cielo_detalle": detalle,
        "cambio_tarjeta": (
            f"{round(float(cambio)):+d}° / 24 h".replace("-", "−").replace("+0°", "0°")
            if es_numero_valido(cambio) else ""
        ),
        "viento_velocidad": viento,
        "viento_rachas": "" if racha is None else f"({racha})",
        "presion_tarjeta": f"{float(presion):.0f} hPa" if es_numero_valido(presion) else SIN_DATO,
    }
