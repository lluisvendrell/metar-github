#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
RECOPILADOR METAR v4.39 — METAR MUNDIALES, RAYOS POR SATÉLITE Y RADAR

NOVEDADES v4.39 (gasta mucho menos procesador; los datos que guarda son los mismos):
  - NOAA: la caché repite cada 5 minutos los ~5.000 informes. Solo se analizan y guardan los que
    han cambiado; first_seen_at, last_seen_at y seen_count ya no cuentan las repeticiones.
  - La variación de 24 h se calcula tras cada NOAA solo para los informes nuevos. La revisión
    completa se hace al arrancar y al terminar Ogimet.
  - Ogimet: análisis más rápido y con prioridad baja. En la nube (con streamlit_app.py en la
    carpeta) además hace pausas, no escribe los CSV grandes ni la copia por fuente (tabla metar), y de lo anterior
    a las 36 h del visor guarda el original y la temperatura. En el PC se guarda todo, como antes.

NOVEDADES v4.38 (se aplica a lo que se descarga; no se recalcula lo ya guardado):
  - Símbolos nuevos: METAR sin dato de cielo, chubascos y tormenta cerca (VCSH, VCTS), niebla
    engelante, niebla baja, en bancos o cerca, lluvia y llovizna engelantes, ventisca, nieve
    levantada por el viento, hielo granulado, cristales de hielo, pocas nubes (FEW) y tormenta
    de polvo o arena. Necesitan los SVG que trae el visor v3.06 en icon_svg_fixed.
  - La niebla engelante ya no tapa la nieve, la lluvia ni la tormenta del mismo METAR.
  - Los chubascos con granizo (SHRAGS) llevan granizo, y FGRA ya no se lee como granizo.
  - La turbonada y el tornado se ven aunque haya lluvia. Con tormenta en la estación, sigue
    mandando la tormenta.

NOVEDADES v4.37:
  - Anota cada 10 minutos en la tabla radar_imagenes la dirección de cada imagen de radar de
    RainViewer, que solo publica la lista de las últimas 2 h. Así el visor puede pedir las
    anteriores. No se guardan las imágenes: si el servicio las retira, dejan de verse.

NOVEDADES v4.36 (se aplica a lo que se descarga; no se recalcula lo ya guardado):
  - Lluvia con sol o luna solo si todas las capas son FEW/SCT. Si además hay BKN, OVC o VV,
    se usa el símbolo de lluvia sin sol ni luna (ra.svg).

NOVEDADES v4.35 (se aplica a lo que se descarga; no se recalcula lo ya guardado):
  - Sol o luna con nube oscura (sol_nube_oscura.svg, luna_nube_oscura.svg): cielo solo con
    capas FEW/SCT, alguna de ellas CB o TCU, y sin fenómeno. Con lluvia o llovizna, lo mismo
    con gotas (sol_ra_nube_oscura.svg, luna_ra_nube_oscura.svg). Con BKN u OVC no cambia nada.

NOVEDADES v4.34 (se aplica a lo que se descarga; no se recalcula lo ya guardado):
  - El símbolo de nubes altas admite también capas BKN, siempre que todas las capas estén
    a 20.000 pies o más y no haya fenómeno. OVC sigue con su símbolo de cubierto.

NOVEDADES v4.33 (se aplica a lo que se descarga; no se recalcula lo ya guardado):
  - Si el METAR trae temperatura pero no punto de rocío (27///, 00/), se guarda la
    temperatura. Punto de rocío y humedad quedan como dato ausente.

NOVEDADES v4.32:
  - Guarda los rayos detectados por satélite (LibreWXR) cada 10 minutos en la tabla rayos,
    y en rayos_cobertura de qué horas hay datos: un hueco no es ausencia de rayos.
  - Trabaja en un hilo aparte: si ese servicio falla o tarda, los METAR siguen igual.
  - Los rayos de más de 48 h se borran solos. Las tablas de METAR no cambian.

NOVEDADES v4.31:
  - Sin las conversiones de un solo uso para bases de versiones anteriores a la v4.26.
  - Sin la tabla de diagnóstico station_snapshot ni su CSV estaciones_por_descarga.

NOVEDADES v4.30 (se aplican a lo que se descarga; no se recalcula lo ya guardado):
  - Los valores imposibles (Q9999, 99/99…) se guardan como dato ausente. El METAR original no cambia.
  - La variación de 24 h ya no se borra en los informes de más de 48 h.

NOVEDADES v4.29:
  - Soles de noche: las estaciones cuyo código OACI oficial no coincide con el
    identificador de OurAirports (UZTT, OODQ, ORSJ…) quedaban sin coordenadas y siempre
    salían de día. Ahora se usa el código oficial, como en el visor.
  - Lluvia débil con pocas nubes: de noche usa la luna con lluvia (luna_ra.svg).

NOVEDADES v4.28 (incluye lo de la v4.27, que además corregía lo ya guardado):
  - La turbonada (SQ) usa el símbolo del tornado; antes no tenía ninguno propio.
  - El código OACI ya no se interpreta como fenómeno (SASA salía con arena, VAPO con polvo).
    Solo afecta a lo que se descarga; no se recalcula lo ya guardado.

NOVEDADES v4.26 (se aplican a lo que se descarga; no se recalcula lo ya guardado):
  - Visibilidad en fracciones de milla (1/2SM, M1/4SM), 9999NDV y 4000NE.
  - Viento, visibilidad y temperatura salen de lo observado, no de TEMPO/BECMG/RMK.
  - Símbolos: aguanieve débil, hielo (IC/PL), tormenta con lluvia débil y nubes sin dato.
  - Viento variable guardado como «VRB» en metar_clean.
  - Se descartan informes con fecha futura.
  - Un tramo de Ogimet solo cuenta como cubierto si trae informes y ya es antiguo.
  - Ogimet se relanza solo tras un corte o si la última carga falló.
  - Se borran los datos de más de DIAS_HISTORICO días.

FASES:
  1) Descarga NOAA primero y guarda sus observaciones en SQLite.
  2) El visor ya puede iniciarse; Ogimet completa el histórico en segundo plano.
  3) Ogimet trabaja de más reciente a más antiguo, en tramos de hasta 12 h.
  4) Registra intervalos consultados correctamente y omite la cobertura histórica existente.
  5) Reconsulta siempre las últimas 3 h para recoger informes retrasados/corregidos.
  6) En modo continuo, NOAA se refresca cada 5 minutos mientras Ogimet trabaja.
  7) Cada hora borra lo que supera DIAS_HISTORICO (7 días).
  8) Los rayos se descargan cada 10 min en otro hilo y se conservan 48 h.
  9) La lista de imágenes de radar se anota cada 10 min en otro hilo y se conserva 48 h.
 10) Por defecto funciona indefinidamente hasta Ctrl+C; --once espera a completar Ogimet.

IMPORTANTE:
- No se consulta la API individual de NOAA en esta versión.
- Se descartan de antemano los boletines NIL tanto en Ogimet como en NOAA
  para no acumular registros vacíos en SQLite ni en los CSV.
- Se calcula y guarda delta_temp_24h en todas las observaciones válidas.
- La caché contiene los METAR actuales disponibles, no un archivo histórico.
  Cada descarga se incorpora a SQLite y no elimina observaciones anteriores.
- metar conserva originales por fuente; metar_clean es la tabla consolidada para el visor.
- metar_clean publica viento en nudos, redondeado a un decimal como máximo; metar conserva precisión completa.
- station_catalog aporta nombre, coordenadas y país cuando OurAirports dispone de ellos.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import logging
import math
import os
import re
import sqlite3
import sys
import time
import threading
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Optional

import requests

# ---------------------------------------------------------------------------
# ⚙️ CONFIGURACIÓN GENERAL — modificar aquí si se desea otra prueba
# ---------------------------------------------------------------------------
VERSION = "v4.39"
OGIMET_URL = "https://www.ogimet.com/cgi-bin/getmetar"
OURAIRPORTS_URL = (
    "https://raw.githubusercontent.com/davidmegginson/ourairports-data/"
    "main/airports.csv"
)
NOAA_CACHE_URL = "https://aviationweather.gov/data/cache/metars.cache.csv.gz"

CARPETA_DATOS = Path("metar_datos")
# Streamlit limita el procesador y nadie abre allí los CSV: se ahorran y el histórico entra
# a ritmo tranquilo. En el PC (sin streamlit_app.py en la carpeta) todo sigue igual.
EN_LA_NUBE = Path("streamlit_app.py").exists()
HORAS_VISOR = 36             # Lo anterior solo sirve allí para la variación de 24 h.
INFORMES_POR_TURNO = 1000
DESCANSO_OGIMET = 0.5        # Tras cada turno para la mitad de lo que ha trabajado.
DB_PATH = CARPETA_DATOS / "metar_mundial.sqlite3"
LOG_PATH = CARPETA_DATOS / "recopilador_metar.log"
CATALOGO_VISOR = Path("aeropuertos_mundo.csv")  # El del visor; se usa si está en la carpeta.
USER_AGENT = "METAR-Collector/4.39 (personal research; contact: local-user)"
TIMEOUT_OGIMET = 240
TIMEOUT_NOAA = 90
MAX_CYCLE_SECONDS = 300
MAX_METARS_OGIMET = 200_000
OGIMET_CHUNK_HOURS = 12
OGIMET_RECENT_REFRESH_HOURS = 3  # Reconsulta breve para retrasos y correcciones.
NOAA_INTERVAL_SECONDS = 300
DEFAULT_RUN_MINUTES = 0  # 0 = ejecución continua hasta Ctrl+C
LATE_REPORT_MINUTES = 90
DIAS_HISTORICO = 7           # Observaciones que se conservan; 0 = no borrar nunca.
LIMPIEZA_CADA_SEGUNDOS = 3600
MARGEN_FUTURO_MINUTOS = 30   # Un informe fechado más adelante se considera erróneo.
CORTE_NOAA_MINUTOS = 45      # Sin NOAA durante más tiempo: Ogimet rellena el hueco.
REINTENTO_OGIMET_MINUTOS = 30
URL_RAYOS = "https://api.librewxr.net/v2/lightning"
# El servicio solo guarda unos 50 min: una descarga fallida se recupera en las siguientes.
RAYOS_INTERVALO_SEGUNDOS = 600
RAYOS_REINTENTO_SEGUNDOS = 120
RAYOS_HORAS = 48             # Rayos que se conservan.
# Hay rayos a todas horas en cada región: un silencio mayor es un corte de datos.
RAYOS_CORTE_SEGUNDOS = 300
# Nombre en el servicio -> (número que se guarda, región). El visor usa los mismos números.
SATELITES_RAYOS = {
    "goes18": (18, "América"),
    "goes19": (19, "América"),
    "meteosat12": (12, "Europa y África"),
}
URL_RADAR = "https://api.rainviewer.com/public/weather-maps.json"
# La lista abarca 2 h: un corte más corto no deja huecos.
RADAR_INTERVALO_SEGUNDOS = 600
RADAR_REINTENTO_SEGUNDOS = 120
RADAR_HORAS = 48             # Direcciones que se conservan.
# Fuera de estos límites el dato es una errata: se guarda como ausente. Son algo más
# amplios que los récords mundiales, para no descartar nunca un valor real.
LIMITES_VALORES = {
    "temp_c": (-95, 60),
    "dewpoint_c": (-100, 40),
    "qnh_hpa": (860, 1090),
    "wind_dir_deg": (0, 360),
    "wind_speed_kt": (0, 200),
    "wind_gust_kt": (0, 250),
}


# ---------------------------------------------------------------------------
# 🚩 LOG Y BANDERAS VISIBLES
# ---------------------------------------------------------------------------
def configurar_log(verbose: bool = True) -> None:
    CARPETA_DATOS.mkdir(parents=True, exist_ok=True)
    handlers = [logging.FileHandler(LOG_PATH, encoding="utf-8")]
    if verbose:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )


def bandera(texto: str) -> None:
    logging.info("🚩 %s", texto)


def cronometro_inicio() -> float:
    return time.perf_counter()


def mostrar_duracion(etiqueta: str, inicio: float) -> float:
    segundos = time.perf_counter() - inicio
    logging.info("⏱️ %s: %.2f s (%.2f min)", etiqueta, segundos, segundos / 60)
    return segundos


def ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


def sello_archivo(dt: Optional[datetime] = None) -> str:
    return (dt or ahora_utc()).strftime("%Y%m%dT%H%M%SZ")


def crear_id_ciclo() -> str:
    return sello_archivo() + f"_{int(time.time() * 1000) % 1000:03d}"


def crear_directorios() -> None:
    CARPETA_DATOS.mkdir(parents=True, exist_ok=True)
    (CARPETA_DATOS / "ogimet_snapshots").mkdir(exist_ok=True)


# ---------------------------------------------------------------------------
# 🗃️ BASE SQLITE — una fila por estación y hora de observación
# ---------------------------------------------------------------------------

def _fecha_observacion_utc(valor):
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


@lru_cache(maxsize=4096)
def _posicion_del_sol(dt_utc):
    """(declinación, ecuación del tiempo, minutos UTC): igual para todas las estaciones de esa hora."""
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt_utc.astimezone(timezone.utc)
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
    return decl, eqtime, minutos


def _es_de_noche(dt_utc, latitud, longitud):
    """Determina día/noche en la estación; cálculo ejecutado solo por el recopilador."""
    if dt_utc is None or latitud is None or longitud is None:
        return False
    try:
        lat = math.radians(float(latitud))
        lon = float(longitud)
        if not (-90 <= math.degrees(lat) <= 90 and -180 <= lon <= 180):
            return False
        decl, eqtime, minutos = _posicion_del_sol(dt_utc)
        ha = math.radians((minutos + eqtime + 4 * lon) / 4 - 180)
        seno = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(ha)
        elevacion = math.degrees(math.asin(max(-1.0, min(1.0, seno))))
        return elevacion <= -0.833
    except (TypeError, ValueError, OverflowError):
        return False


PRECIPITACION = {"RA", "DZ", "SN", "SG", "PL", "GR", "GS", "UP"}


def _siglas(grupo: str) -> list:
    """Siglas de un grupo de dos en dos: «-SHRAGS» -> SH, RA, GS. Evita leer GR en FGRA."""
    limpio = str(grupo).upper().strip().lstrip("+-")
    return [limpio[i:i + 2] for i in range(0, len(limpio), 2)]


def _precipitacion_en_estacion(grupos: list) -> set:
    """Tipos de precipitación que caen en la estación: ni en las cercanías ni levantados del suelo."""
    tipos = set()
    for grupo in grupos:
        siglas = _siglas(grupo)
        if siglas and siglas[0] not in {"VC", "BL", "DR"}:
            tipos.update(PRECIPITACION.intersection(siglas))
    return tipos


def _cielo(nubes: list, despejado: bool, noche: bool):
    """Cielo que acompaña a un fenómeno: sol, luna, nube o cubierto; None si no hay dato."""
    if any(n.startswith(("OVC", "VV")) for n in nubes):
        return "cubierto"
    if any(n.startswith("BKN") for n in nubes):
        return "nube"
    if nubes or despejado:
        return "luna" if noche else "sol"
    return None


def _simbolo_especial(grupos: list, nubes: list, codigo: str, despejado: bool, noche: bool):
    """Símbolos de la v4.38 que dependen del grupo completo; None si vale la regla general."""
    siglas = [_siglas(g) for g in grupos]
    lluvia_o_nieve = _precipitacion_en_estacion(grupos)
    tormenta = any(s and s[0] == "TS" for s in siglas)
    cielo = _cielo(nubes, despejado, noche)

    # La precipitación engelante manda sobre todo lo demás, también sobre la tormenta.
    if any("FZ" in s and ("RA" in s or "DZ" in s) for s in siglas):
        return "engelante.svg"
    if tormenta:
        return None
    if any("FC" in s or "SQ" in s for s in siglas):
        return "twister.svg"
    if "PL" in lluvia_o_nieve:
        return "hielo_granulado.svg"
    if lluvia_o_nieve & {"GR", "GS"}:
        return "gr.svg"
    # Nieve que cae con ventisca; si va mezclada con lluvia, se queda el aguanieve.
    if (any(s[0] == "BL" and "SN" in s for s in siglas)
            and lluvia_o_nieve & {"SN", "SG"} and not lluvia_o_nieve & {"RA", "DZ"}):
        return "ventisca.svg"
    if lluvia_o_nieve:
        return None
    if any("FZ" in s and "FG" in s for s in siglas):
        return "niebla_engelante.svg"
    # Nieve levantada del suelo: el viento la mueve, pero no está nevando.
    if any("SN" in s and ("BL" in s or "DR" in s) for s in siglas):
        return "nieve_levantada.svg"
    if any("DS" in s or "SS" in s for s in siglas):
        return "tormenta_polvo.svg"
    if codigo == "IC":
        return "cristales_hielo.svg"
    if any(s[:2] == ["VC", "TS"] for s in siglas):
        return "vcts.svg"
    # Con nieve cerca (VCSN) no se usan gotas: sigue la regla general.
    if any(s[0] == "VC" and (s == ["VC", "SH"] or {"RA", "DZ"}.intersection(s)) for s in siglas):
        if cielo in {"sol", "luna"} and any("CB" in n or "TCU" in n for n in nubes):
            return f"vcsh_{cielo}_nube_oscura.svg"
        return f"vcsh_{cielo or 'nube'}.svg"
    # Niebla baja (MI), en bancos (BC), parcial (PR) o en las cercanías (VC), sin niebla cerrada.
    # Sin dato de cielo se queda fg.svg: no se puede dibujar ni sol ni nube.
    nieblas = [s for s in siglas if "FG" in s]
    if (codigo == "FG" and nieblas and cielo
            and all(s[0] in {"MI", "BC", "PR", "VC"} for s in nieblas)):
        return f"niebla_parcial_{cielo}.svg"
    return None


def resolver_nombre_svg(variables: dict, obs_time, latitud=None, longitud=None) -> str:
    """Resuelve en el recopilador el nombre exacto del SVG que guardará SQLite."""
    grupos = [str(x).upper().strip() for x in (variables.get("phenomena") or [])]
    # Conservar el grupo completo (p. ej. FEW200 o SCT250) para poder
    # distinguir las capas altas; no truncarlo a sus tres primeras letras.
    nubes = [str(x).upper().strip() for x in (variables.get("clouds") or [])]
    codigo = str(variables.get("symbol_code") or "").upper().strip()
    noche = _es_de_noche(obs_time, latitud, longitud)

    especial = _simbolo_especial(
        grupos, nubes, codigo, bool(variables.get("sky_clear")), noche
    )
    if especial:
        return especial

    mapa = {
        "TSGR": "tsgr.svg", "TSSN": "tssn.svg", "TSRA": "tsra.svg",
        "TSRA_WEAK": "tsra_debil.svg",
        "TS": "ts.svg", "FC": "twister.svg", "SQ": "twister.svg", "SS": "sa.svg",
        "DS": "du.svg", "PO": "du.svg", "FZ": "unknown.svg",
        "UP": "up.svg", "UNKNOWN": "unknown.svg",
        "RASN": "rasn.svg", "SNRA": "rasn.svg", "GR": "gr.svg",
        "GS": "gr.svg", "PL": "sn.svg", "IC": "sn.svg", "SG": "sn.svg",
        "RA": "ra.svg", "PY": "ra.svg", "DZ": "dz.svg", "SN": "sn.svg",
        "SN_WEAK": "sn_debil.svg",
        "VA": "va.svg", "FU": "fu.svg", "HZ": "hz.svg", "FG": "fg.svg",
        "BR": "br.svg", "DU": "du.svg", "SA": "sa.svg",
    }
    # Excepción: lluvia débil con cielo cubierto o visibilidad vertical.
    # clasificar_symbol_code() agrupa aquí -RA, -SHRA y mezclas débiles como DZ.
    # OVC/VV debe estar presente en el mismo METAR para usar el símbolo combinado.
    if codigo == "DZ" and any(n.startswith(("OVC", "VV")) for n in nubes):
        return "dz_ovc.svg"

    # Nubes de tormenta o de gran desarrollo (CB/TCU) con el cielo solo en parte cubierto.
    nube_oscura = (bool(nubes) and all(n.startswith(("FEW", "SCT")) for n in nubes)
                   and any("CB" in n or "TCU" in n for n in nubes))
    if nube_oscura and codigo in {"RA", "PY", "DZ"}:
        return "luna_ra_nube_oscura.svg" if noche else "sol_ra_nube_oscura.svg"

    # Lluvia débil con nubosidad máxima FEW/SCT: se admite una sola capa
    # o ambas, pero no debe existir ninguna capa BKN, OVC o VV.
    if (codigo == "DZ" and nubes
            and all(n.startswith(("FEW", "SCT")) for n in nubes)):
        # No hay un icono propio de llovizna nocturna: se usa el de lluvia con luna.
        return "luna_ra.svg" if noche else "dz_few.svg"

    # Un fenómeno presente identificado siempre prevalece sobre la nubosidad.
    if codigo in mapa:
        if (codigo in {"RA", "PY"} and nubes
                and all(n.startswith(("FEW", "SCT")) for n in nubes)):
            return "luna_ra.svg" if noche else "sol_ra.svg"
        return mapa[codigo]

    # La cobertura más extensa prevalece sobre las capas FEW/SCT, incluso
    # cuando estas últimas están a gran altura. VV sin fenómeno equivale
    # visualmente a cielo cubierto y utiliza ovc.svg.
    if codigo in {"OVC", "VV"} or any(n.startswith(("OVC", "VV")) for n in nubes):
        return "ovc.svg"
    if nube_oscura:
        return "luna_nube_oscura.svg" if noche else "sol_nube_oscura.svg"
    # Símbolo especial de nubes altas: todas las capas deben ser FEW/SCT/BKN
    # con altura conocida de 20.000 ft o superior (altura METAR en centenas
    # de pies). No se activa con capas OVC/VV ni con altura ///.
    if nubes:
        capas_altas = []
        for nube in nubes:
            m = re.match(r"^(FEW|SCT|BKN)(\d{3})(?:CB|TCU)?(?:/{1,3})?$", nube)
            if not m:
                capas_altas = []
                break
            capas_altas.append(int(m.group(2)) >= 200)
        if capas_altas and all(capas_altas):
            return "luna_few20.svg" if noche else "sol_few20.svg"

    if codigo == "BKN" or any(n.startswith("BKN") for n in nubes):
        return "bkn.svg"
    if codigo == "SCT" or any(n.startswith("SCT") for n in nubes):
        return "luna_nubes.svg" if noche else "sol_nubes.svg"
    if codigo == "FEW" or any(n.startswith("FEW") for n in nubes):
        return "pocas_nubes_luna.svg" if noche else "pocas_nubes_sol.svg"
    if codigo == "CLR":
        return "luna.svg" if noche else "sol.svg"
    # VMC: el METAR no dice nada del cielo. ND: nubes no medidas (//////).
    if codigo in {"VMC", "ND"}:
        return "sin_dato_cielo.svg"
    return "unknown.svg"


def abrir_db() -> sqlite3.Connection:
    crear_directorios()
    # WAL permite que el visor lea mientras el recopilador incorpora registros.
    # timeout/busy_timeout reducen errores SQLITE_BUSY si coinciden escrituras.
    con = sqlite3.connect(DB_PATH, timeout=60)
    con.execute("PRAGMA busy_timeout=60000")
    modo_journal = con.execute("PRAGMA journal_mode").fetchone()[0].lower()
    if modo_journal != "wal":
        con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("""
        CREATE TABLE IF NOT EXISTS metar (
            icao TEXT NOT NULL, obs_time TEXT NOT NULL, source TEXT NOT NULL,
            downloaded_at TEXT NOT NULL, raw_metar TEXT NOT NULL,
            temp_c REAL, dewpoint_c REAL, qnh_hpa REAL, wind_dir_deg REAL,
            wind_speed_kt REAL, wind_gust_kt REAL, visibility_km REAL,
            is_nil INTEGER NOT NULL DEFAULT 0, is_valid_metar INTEGER NOT NULL DEFAULT 1,
            age_minutes REAL, is_late_report INTEGER NOT NULL DEFAULT 0,
            first_seen_at TEXT, last_seen_at TEXT, seen_count INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (icao, obs_time, source)
        )
    """)
    # Migración defensiva: permite reabrir una DB creada por una ejecución parcial.
    columnas = {r[1] for r in con.execute("PRAGMA table_info(metar)")}
    for nombre, definicion in (("first_seen_at", "TEXT"), ("last_seen_at", "TEXT"),
                               ("seen_count", "INTEGER NOT NULL DEFAULT 1")):
        if nombre not in columnas:
            con.execute(f"ALTER TABLE metar ADD COLUMN {nombre} {definicion}")
    con.execute("CREATE INDEX IF NOT EXISTS idx_metar_obs_time ON metar(obs_time)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_metar_source_obs ON metar(source, obs_time)")
    # Registro de intervalos Ogimet consultados correctamente.
    con.execute("""
        CREATE TABLE IF NOT EXISTS ogimet_coverage (
            coverage_id INTEGER PRIMARY KEY AUTOINCREMENT,
            start_utc TEXT NOT NULL,
            end_utc TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            records_count INTEGER NOT NULL DEFAULT 0,
            raw_rows INTEGER NOT NULL DEFAULT 0
        )
    """)
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_ogimet_coverage_range "
        "ON ogimet_coverage(start_utc, end_utc)"
    )
    con.execute("""
        CREATE TABLE IF NOT EXISTS source_station (
            source TEXT NOT NULL, icao TEXT NOT NULL, last_seen TEXT NOT NULL,
            PRIMARY KEY (source, icao)
        )
    """)
    # Tabla de diagnóstico de versiones anteriores a la v4.31; no contenía informes.
    con.execute("DROP TABLE IF EXISTS station_snapshot")
    con.execute("""
        CREATE TABLE IF NOT EXISTS cycle_metrics (
            cycle_id TEXT PRIMARY KEY, source TEXT NOT NULL, started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL, duration_seconds REAL NOT NULL,
            raw_rows INTEGER NOT NULL DEFAULT 0, valid_rows INTEGER NOT NULL DEFAULT 0,
            nil_rows INTEGER NOT NULL DEFAULT 0, stations INTEGER NOT NULL DEFAULT 0,
            inserted_rows INTEGER NOT NULL DEFAULT 0, duplicate_rows INTEGER NOT NULL DEFAULT 0,
            late_rows INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL, error_text TEXT
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS station_catalog (
            icao TEXT PRIMARY KEY, name TEXT, latitude REAL, longitude REAL,
            country TEXT, municipality TEXT, airport_type TEXT, updated_at TEXT
        )
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS metar_clean (
            icao TEXT NOT NULL, obs_time TEXT NOT NULL, source TEXT NOT NULL,
            downloaded_at TEXT NOT NULL, raw_metar TEXT NOT NULL,
            temp_c REAL, dewpoint_c REAL, humidity_pct REAL, qnh_hpa REAL,
            wind_dir_deg REAL, wind_speed_kt REAL, wind_gust_kt REAL,
            visibility_km REAL, phenomena_json TEXT, clouds_json TEXT,
            weather_code TEXT, symbol_code TEXT, simbolo TEXT, station_name TEXT, latitude REAL, longitude REAL,
            country TEXT, municipality TEXT, delta_temp_24h REAL,
            PRIMARY KEY (icao, obs_time)
        )
    """)
    columnas_clean = {
        r[1] for r in con.execute("PRAGMA table_info(metar_clean)")
    }
    if "symbol_code" not in columnas_clean:
        con.execute("ALTER TABLE metar_clean ADD COLUMN symbol_code TEXT")
    if "simbolo" not in columnas_clean:
        con.execute("ALTER TABLE metar_clean ADD COLUMN simbolo TEXT")
    # Migración aditiva para bases creadas por versiones previas.
    for nombre, definicion in (
        ("phenomena_json", "TEXT"), ("clouds_json", "TEXT"),
        ("weather_code", "TEXT"), ("station_name", "TEXT"),
        ("latitude", "REAL"), ("longitude", "REAL"),
        ("country", "TEXT"), ("municipality", "TEXT"),
        ("delta_temp_24h", "REAL"),
    ):
        if nombre not in columnas_clean:
            con.execute(f"ALTER TABLE metar_clean ADD COLUMN {nombre} {definicion}")

    con.execute("CREATE INDEX IF NOT EXISTS idx_clean_obs_time ON metar_clean(obs_time)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_clean_icao_obs ON metar_clean(icao, obs_time)")
    # Millones de filas: enteros y sin rowid para que ocupen poco y se lean por hora.
    # hora, inicio y fin: segundos UTC desde 1970. lat y lon: grados × 10 000 (unos 10 m).
    con.execute("""
        CREATE TABLE IF NOT EXISTS rayos (
            hora INTEGER NOT NULL, satelite INTEGER NOT NULL,
            lat INTEGER NOT NULL, lon INTEGER NOT NULL,
            PRIMARY KEY (hora, satelite, lat, lon)
        ) WITHOUT ROWID
    """)
    con.execute("""
        CREATE TABLE IF NOT EXISTS rayos_cobertura (
            region TEXT NOT NULL, inicio INTEGER NOT NULL, fin INTEGER NOT NULL,
            PRIMARY KEY (region, inicio)
        ) WITHOUT ROWID
    """)
    # Solo la dirección de cada imagen (servidor y ruta), no la imagen. hora: segundos UTC.
    con.execute("""
        CREATE TABLE IF NOT EXISTS radar_imagenes (
            hora INTEGER PRIMARY KEY, servidor TEXT NOT NULL, ruta TEXT NOT NULL
        )
    """)

    con.commit()
    return con


TOKENS_IGNORADOS_METAR = {"SOCC"}
CIELO_SIN_NUBES = {"CAVOK", "SKC", "CLR", "NSC", "NCD"}


def extraer_tokens_observados(texto: str) -> list:
    """Devuelve solo los grupos anteriores a TEMPO/BECMG/RMK/etc."""
    tokens = texto.split()
    observados = []
    marcadores = {"TEMPO", "BECMG", "PROB30", "PROB40",
                  "RMK", "NOSIG", "INTER"}

    for token in tokens:
        limpio = token.strip("=,")
        if limpio in marcadores or (limpio[:2] == "FM" and re.fullmatch(r"FM\d{6}", limpio)):
            break
        if limpio.upper() in TOKENS_IGNORADOS_METAR:
            continue
        observados.append(limpio)

    return observados


def quitar_cabecera_metar(tokens: list) -> list:
    """Quita METAR/SPECI, el código OACI y la hora, que no son grupos meteorológicos.

    Hay códigos OACI formados por siglas de fenómenos: SASA (SA), VAPO (VA+PO), SNRA…
    """
    for i, token in enumerate(tokens[:6]):
        if re.fullmatch(r"\d{6}Z?", token):
            return tokens[i + 1:]
    # Sin grupo de hora reconocible: se salta el tipo de informe y la estación.
    i = 0
    while i < len(tokens) and tokens[i] in {"METAR", "SPECI", "COR", "AUTO"}:
        i += 1
    return tokens[i + 1:]


def _codigo_del_cielo(clouds: list, tokens: list) -> str:
    # 7) Nubosidad/cielo: solo cuando no hay fenómeno presente.
    for grupo in ("OVC", "BKN", "SCT", "FEW", "VV"):
        if any(str(n).startswith(grupo) for n in (clouds or [])):
            return grupo
    upper_tokens = {str(t).upper() for t in (tokens or [])}
    if upper_tokens.intersection(CIELO_SIN_NUBES):
        return "CLR"
    # Nubosidad no medida (//////, ///015CB): no se puede afirmar que esté despejado.
    if any(re.fullmatch(r"///(?:\d{3}|///)(?:CB|TCU|///)?", t) for t in upper_tokens):
        return "ND"
    return "VMC"


def clasificar_symbol_code(phenomena: list, clouds: list,
                           tokens: list) -> str:
    """Elige un único símbolo según prioridad, conservando todos los grupos aparte."""
    originales = [str(x).upper().strip() for x in (phenomena or [])]
    if not originales:
        return _codigo_del_cielo(clouds, tokens)
    # La niebla engelante no debe tapar la lluvia o la nieve que cae a la vez.
    if _precipitacion_en_estacion(originales):
        originales = [x for x in originales if "FZFG" not in x]
    grupos = [x.lstrip("+-") for x in originales]

    # 1) Combinaciones de tormenta: prevalecen sobre TS aislado y sobre el
    # fenómeno acompañante. Se admiten tanto grupos compuestos como separados.
    # Van antes que las intensidades débiles para que «TS -RA» no pierda la tormenta.
    hay_ts = any(x.startswith("TS") for x in grupos)
    if hay_ts:
        if any("GR" in x or "GS" in x for x in grupos):
            return "TSGR"
        if any("RA" in x or "DZ" in x for x in grupos):
            debil = any(re.match(r"-(?:TS|SH)?(?:RA|DZ)", x) for x in originales)
            fuerte = any(re.match(r"\+?(?:TS|SH)?(?:RA|DZ)", x) for x in originales)
            return "TSRA_WEAK" if debil and not fuerte else "TSRA"
        if any("SN" in x or "SG" in x for x in grupos):
            return "TSSN"

    # Lluvia o llovizna mezclada con nieve en un mismo grupo, de cualquier intensidad.
    if any(("RA" in x or "DZ" in x) and "SN" in x and "FZ" not in x for x in grupos):
        return "RASN"

    # Intensidades débiles: conservar el signo original para elegir el símbolo.
    if any(x.startswith("-SHSN") or x.startswith("-SN") or x.startswith("-SG") or x.startswith("-SHSG") for x in originales):
        return "SN_WEAK"
    # Chubascos débiles de lluvia siguen el criterio visual de lluvia débil.
    if any(x.startswith("-SHRA") for x in originales):
        return "DZ"
    # Lluvia débil y mezclas lluvia/llovizna usan el símbolo de llovizna.
    if any(x.startswith("-RA") or "RADZ" in x or "DZRA" in x for x in originales):
        return "DZ"

    # 2) Fenómenos severos independientes.
    if any("FC" in x for x in grupos):
        return "FC"
    if any(x.startswith("TS") for x in grupos):
        return "TS"
    if any("SHGR" in x for x in grupos):
        return "GR"
    if any("SHSN" in x for x in grupos):
        return "SN"
    if any("SHRA" in x or x == "VCSH" for x in grupos):
        return "RA"
    if any("SQ" in x for x in grupos):
        return "SQ"

    # 3) Tormentas de polvo/arena y remolinos.
    if any("SS" in x for x in grupos):
        return "SS"
    if any("DS" in x for x in grupos):
        return "DS"
    if any("PO" in x for x in grupos):
        return "PO"

    # 4) Precipitación desconocida. En FZUP, FZ es un descriptor
    # de congelación y UP identifica el tipo de precipitación desconocido.
    # Debe prevalecer UP para usar up.svg, no el símbolo desconocido genérico.
    if any("UP" in x for x in grupos):
        return "UP"

    # 5) Engelante sin tipo de precipitación identificado.
    if any("FZ" in x for x in grupos):
        return "FZ"
    if any("RASN" in x or "SNRA" in x for x in grupos):
        return "RASN"
    if any({"GR", "GS"}.intersection(_siglas(x)) for x in grupos):
        return "GR"
    if any("PL" in x for x in grupos):
        return "PL"
    if any("RA" in x for x in grupos):
        return "RA"
    if any("DZ" in x for x in grupos):
        return "DZ"
    if any("SN" in x or "SG" in x for x in grupos):
        return "SN"
    if any("PY" in x for x in grupos):
        return "PY"
    if any("IC" in x for x in grupos):
        return "IC"
    # VCTS solo se representa como tormenta cuando no hay un fenómeno
    # observado en superficie que tenga un símbolo más específico.
    if any(x == "VCTS" for x in grupos):
        return "TS"

    # 6) Obscurecimientos: VA > FU > HZ > FG > BR > DU > SA.
    if any("VA" in x for x in grupos):
        return "VA"
    if any("FU" in x for x in grupos):
        return "FU"
    if any("HZ" in x for x in grupos):
        return "HZ"
    if any("FG" in x for x in grupos):
        return "FG"
    if any("BR" in x for x in grupos):
        return "BR"
    if any("DU" in x for x in grupos):
        return "DU"
    if any("SA" in x for x in grupos):
        return "SA"

    # Si hay un grupo meteorológico capturado pero ninguno de sus códigos
    # pertenece al catálogo conocido, activar el símbolo de diagnóstico.
    codigos_conocidos = (
        "VCTS", "VCSH", "MI", "PR", "BC", "DR", "BL", "SH", "TS", "FZ",
        "DZ", "RA", "SN", "SG", "IC", "PL", "GR", "GS", "UP", "BR", "FG",
        "FU", "VA", "DU", "SA", "HZ", "PY", "PO", "SQ", "FC", "SS", "DS",
    )
    if any(not any(codigo in grupo for codigo in codigos_conocidos) for grupo in grupos):
        return "UNKNOWN"

    return _codigo_del_cielo(clouds, tokens)


def detectar_grupos_metar_desconocidos(tokens: list, grupos_conocidos: list) -> list:
    """Detecta posibles grupos de tiempo presente no soportados, sin confundir cabecera/estación."""
    conocidos = {str(x).upper() for x in (grupos_conocidos or [])}
    excluidos = {
        "METAR", "SPECI", "AUTO", "COR", "NIL", "CAVOK", "NSW",
        "NSC", "NCD", "SKC", "CLR", "NOSIG", "TEMPO", "BECMG", "MM",
        "RMK", "INTER", "PROB30", "PROB40", "VV",
    } | TOKENS_IGNORADOS_METAR
    # Empezar después del grupo de visibilidad reduce falsos positivos en ICAO y viento.
    inicio = None
    for i, token in enumerate(tokens or []):
        t = str(token).upper().strip("=,")
        if _empieza_tiempo_presente(t):
            inicio = i + 1
            break
    if inicio is None:
        return []

    desconocidos = []
    for token in (tokens or [])[inicio:]:
        t = str(token).upper().strip("=,")
        if _acaba_tiempo_presente(t):
            break
        if t in excluidos or t in conocidos:
            continue
        if _es_posible_fenomeno(t):
            limpio = t.lstrip("+-")
            if limpio not in conocidos and limpio not in excluidos:
                desconocidos.append(t)
    return list(dict.fromkeys(desconocidos))


# Los mismos grupos (9999, FEW030, Q1015…) se repiten en miles de informes: se analizan una vez.
_en_cache = lru_cache(maxsize=20_000)
_RE_FENOMENO = re.compile(
    # Grupos de fenómeno: admite RASN, SHRASN, TSRA, -FZDZ y VCSH.
    r"^(?:[-+])?(?:VCTS|VCSH|TS|"
    r"(?:VC)?(?:MI|PR|BC|DR|BL|SH|TS|FZ)?"
    r"(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP|BR|FG|FU|VA|DU|SA|HZ|"
    r"PY|PO|SQ|FC|SS|DS)+)$"
)
# FEW/SCT/BKN/OVC/VV con altura numérica o desconocida y CB/TCU.
_RE_NUBE = re.compile(r"^(FEW|SCT|BKN|OVC|VV)(?:[0-9]{3}|///)(?:CB|TCU)?(?:/{1,3})?$")
_RE_POSIBLE_FENOMENO = re.compile(r"^(?:[-+])?(?:VC)?(?:MI|PR|BC|DR|BL|SH|TS|FZ)?[A-Z]{2,6}$")


@_en_cache
def _es_fenomeno(token: str) -> bool:
    return bool(_RE_FENOMENO.fullmatch(token))


@_en_cache
def _es_nube(token: str) -> bool:
    return bool(_RE_NUBE.fullmatch(token))


@_en_cache
def _es_posible_fenomeno(token: str) -> bool:
    return bool(_RE_POSIBLE_FENOMENO.fullmatch(token))


@_en_cache
def _empieza_tiempo_presente(t: str) -> bool:
    """Grupo de visibilidad: lo que va detrás puede ser un fenómeno."""
    return bool(t == "CAVOK" or re.fullmatch(r"\d{4}", t)
                or re.fullmatch(r"\d+(?:\s+\d+/\d+|/\d+)?SM", t))


@_en_cache
def _acaba_tiempo_presente(t: str) -> bool:
    return bool(re.fullmatch(r"\d{2}/\d{2}|M\d{2}/M?\d{2}|Q\d{4}|A\d{4}", t)
                or re.fullmatch(r"(?:FEW|SCT|BKN|OVC|VV)(?:\d{3}|///)(?:CB|TCU)?", t)
                or re.fullmatch(r"(?:\d{3}|VRB)\d{2,3}(?:G\d{2,3})?(?:KT|MPS)", t))


@_en_cache
def _visibilidad_millas(token: str):
    return re.fullmatch(r"[MP]?(\d{1,3})(?:/(\d{1,2}))?SM", token)


@_en_cache
def _visibilidad_metros(token: str):
    return re.fullmatch(r"(\d{4})(?:NDV|N|NE|E|SE|S|SW|W|NW)?", token)


def extraer_visibilidad_km(tokens: list) -> Optional[float]:
    """Visibilidad predominante observada, en km (10 = 10 km o más en METAR métricos)."""
    if "CAVOK" in tokens:
        return 10.0
    for i, token in enumerate(tokens):
        # 10SM, 1/2SM, M1/4SM («menos de», se guarda el límite) y «1 1/2SM» en dos grupos.
        m = _visibilidad_millas(token)
        if m:
            millas = float(m.group(1))
            if m.group(2):
                if int(m.group(2)) == 0:
                    return None
                millas /= int(m.group(2))
                if i and re.fullmatch(r"\d{1,2}", tokens[i - 1]):
                    millas += int(tokens[i - 1])
            return round(millas * 1.609344, 2)
        # 9999, 0800, 9999NDV (sin variación direccional) y 4000NE.
        m = _visibilidad_metros(token)
        if m:
            metros = int(m.group(1))
            return 10.0 if metros == 9999 else metros / 1000.0
    return None


def descartar_valores_imposibles(variables: dict) -> None:
    """Deja como ausente lo que está fuera de LIMITES_VALORES."""
    for campo, (minimo, maximo) in LIMITES_VALORES.items():
        if variables[campo] is not None and not minimo <= variables[campo] <= maximo:
            variables[campo] = None
    if variables["temp_c"] is None or variables["dewpoint_c"] is None:
        variables["humidity_pct"] = None


def _leer_temperatura(observado: str, out: dict) -> None:
    m = re.search(r"\b(M?\d{2})/(M?\d{2})\b", observado)
    if m:
        out["temp_c"] = float(m.group(1).replace("M", "-"))
        out["dewpoint_c"] = float(m.group(2).replace("M", "-"))
        t, td = out["temp_c"], out["dewpoint_c"]
        es = 6.112 * math.exp((17.67 * t) / (t + 243.5))
        e = 6.112 * math.exp((17.67 * td) / (td + 243.5))
        out["humidity_pct"] = round(max(0.0, min(100.0, 100.0 * e / es)), 1)
    else:
        # Sin punto de rocío (27///, 00/, 15/XX): la temperatura sí es un dato observado.
        m = re.search(r"(?:^| )(M?\d{2})/(?://|XX|MM)?(?= |$)", observado)
        if m:
            out["temp_c"] = float(m.group(1).replace("M", "-"))


def extraer_variables_metar(raw: str) -> dict:
    """Normaliza variables meteorológicas y grupos de tiempo/nubosidad."""
    texto = " ".join((raw or "").upper().split())
    out = {
        "temp_c": None, "dewpoint_c": None, "humidity_pct": None,
        "qnh_hpa": None, "wind_dir_deg": None, "wind_speed_kt": None,
        "wind_gust_kt": None, "visibility_km": None,
        "wind_variable": False,
        "phenomena": [], "clouds": [], "weather_code": None, "symbol_code": None,
    }
    # Todo lo que sigue a TEMPO, BECMG o RMK es pronóstico o comentario.
    tokens_observados = quitar_cabecera_metar(extraer_tokens_observados(texto))
    observado = " ".join(tokens_observados)
    _leer_temperatura(observado, out)

    m = re.search(r"\bQ(\d{4})\b", texto)
    if m:
        out["qnh_hpa"] = float(m.group(1))
    else:
        m = re.search(r"\bA(\d{4})\b", texto)
        if m:
            out["qnh_hpa"] = round(int(m.group(1)) * 0.338638866667, 2)

    # METAR de la mayoría de países usa KT; algunos, como Rusia, pueden
    # publicar el viento en MPS. La BD conserva siempre velocidades en nudos.
    m = re.search(
        r"\b(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)\b",
        observado,
    )
    if m:
        if m.group(1) != "VRB":
            out["wind_dir_deg"] = float(m.group(1))
        else:
            out["wind_variable"] = True
        factor_a_nudos = 1.0 if m.group(4) == "KT" else 1.9438444924406
        out["wind_speed_kt"] = float(m.group(2)) * factor_a_nudos
        if m.group(3):
            out["wind_gust_kt"] = float(m.group(3)) * factor_a_nudos

    descartar_valores_imposibles(out)
    out["visibility_km"] = extraer_visibilidad_km(tokens_observados)

    for token in tokens_observados:
        if _es_fenomeno(token):
            out["phenomena"].append(token)
    out["phenomena"] = list(dict.fromkeys(out["phenomena"]))
    grupos_desconocidos = detectar_grupos_metar_desconocidos(
        tokens_observados, out["phenomena"]
    )
    if grupos_desconocidos:
        out["phenomena"].extend(grupos_desconocidos)
    out["phenomena"] = [
        p for p in out["phenomena"]
        if str(p).upper() not in TOKENS_IGNORADOS_METAR
    ]

    for token in tokens_observados:
        if _es_nube(token):
            out["clouds"].append(token)
    out["clouds"] = list(dict.fromkeys(out["clouds"]))

    # Solo para elegir el símbolo; no se guarda en la base.
    out["sky_clear"] = bool(CIELO_SIN_NUBES.intersection(tokens_observados))

    out["symbol_code"] = clasificar_symbol_code(
        out["phenomena"], out["clouds"], tokens_observados
    )

    codigo = out["symbol_code"]
    if codigo in {"TS", "TSRA", "TSRA_WEAK", "TSGR", "TSSN", "FC", "SQ", "SS", "DS", "PO"}:
        out["weather_code"] = "TS" if codigo in {"TS", "TSRA", "TSRA_WEAK", "TSGR", "TSSN"} else codigo
    elif codigo in {"SN", "SN_WEAK", "GR", "FZ", "RASN", "UP", "PL", "IC"}:
        out["weather_code"] = "SN" if codigo in {"SN", "SN_WEAK", "RASN", "PL", "IC"} else codigo
    elif codigo in {"RA", "DZ", "PY"}:
        out["weather_code"] = "RA"
    elif codigo in {"FG", "BR", "HZ", "DU", "SA", "FU", "VA"}:
        out["weather_code"] = codigo
    elif codigo in {"OVC", "BKN", "SCT", "FEW", "VV"}:
        out["weather_code"] = "CLOUD"
    elif codigo == "CLR":
        out["weather_code"] = "CLR"
    elif out["phenomena"]:
        out["weather_code"] = "UNKNOWN"
    return out


@lru_cache(maxsize=20_000)
def _lista_json(grupos: tuple) -> str:
    return json.dumps(grupos, ensure_ascii=False)


def viento_para_visor(valor):
    """Redondea una velocidad numérica a 0,1 kt sin alterar el dato original."""
    if valor is None:
        return None
    return round(float(valor) + 1e-10, 1)


def guardar_referencia(con, icao, obs_time, source, raw_metar, downloaded_at) -> bool:
    """Informe anterior a lo que enseña el visor: original y temperatura, para la variación de 24 h.

    Solo en la nube. No sustituye a un informe ya guardado; devuelve si era nuevo.
    """
    if _es_metar_nil(raw_metar):
        return False
    variables = dict.fromkeys(LIMITES_VALORES) | {"humidity_pct": None}
    texto = " ".join((raw_metar or "").upper().split())
    _leer_temperatura(" ".join(quitar_cabecera_metar(extraer_tokens_observados(texto))), variables)
    descartar_valores_imposibles(variables)
    return con.execute(
        "INSERT OR IGNORE INTO metar_clean "
        "(icao, obs_time, source, downloaded_at, raw_metar, temp_c, dewpoint_c, humidity_pct) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (icao, obs_time.isoformat(), source, downloaded_at.isoformat(), raw_metar,
         variables["temp_c"], variables["dewpoint_c"], variables["humidity_pct"]),
    ).rowcount > 0


def guardar_registro(con, icao, obs_time, source, raw_metar, downloaded_at=None, con_original=True):
    """Guarda el original por fuente y actualiza la observación normalizada del visor.

    con_original=False: sin la copia por fuente de la tabla metar, que el visor no lee.
    """
    if obs_time.tzinfo is None:
        obs_time = obs_time.replace(tzinfo=timezone.utc)
    obs_time = obs_time.astimezone(timezone.utc)
    downloaded_at = downloaded_at or ahora_utc()
    obs_iso, downloaded_iso = obs_time.isoformat(), downloaded_at.isoformat()
    is_nil = int(_es_metar_nil(raw_metar))
    if is_nil:
        return False, False, {
            "is_nil": 1, "is_valid_metar": 0,
            "age_minutes": (downloaded_at - obs_time).total_seconds() / 60,
            "is_late_report": 0, "futuro": 0,
        }
    if obs_time > downloaded_at + timedelta(minutes=MARGEN_FUTURO_MINUTOS):
        # Un solo informe mal fechado adelantaría la línea temporal del visor.
        logging.warning("⏭️ %s descartado por fecha futura: %s", icao, obs_iso)
        return False, False, {"is_nil": 0, "is_valid_metar": 0, "age_minutes": 0,
                              "is_late_report": 0, "futuro": 1}
    variables = extraer_variables_metar(raw_metar)
    age_minutes = (downloaded_at - obs_time).total_seconds() / 60
    is_late = int(age_minutes > LATE_REPORT_MINUTES)
    exists = con.execute(
        "SELECT 1 FROM metar WHERE icao=? AND obs_time=? AND source=?"
        if con_original else
        "SELECT 1 FROM metar_clean WHERE icao=? AND obs_time=? AND ? != ''",
        (icao, obs_iso, source)
    ).fetchone() is not None
    if con_original:
        con.execute("""
            INSERT INTO metar (
                icao, obs_time, source, downloaded_at, raw_metar, temp_c, dewpoint_c,
                qnh_hpa, wind_dir_deg, wind_speed_kt, wind_gust_kt, visibility_km,
                is_nil, is_valid_metar, age_minutes, is_late_report,
                first_seen_at, last_seen_at, seen_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(icao, obs_time, source) DO UPDATE SET
                downloaded_at=excluded.downloaded_at, raw_metar=excluded.raw_metar,
                temp_c=excluded.temp_c, dewpoint_c=excluded.dewpoint_c,
                qnh_hpa=excluded.qnh_hpa, wind_dir_deg=excluded.wind_dir_deg,
                wind_speed_kt=excluded.wind_speed_kt, wind_gust_kt=excluded.wind_gust_kt,
                visibility_km=excluded.visibility_km, is_nil=excluded.is_nil,
                is_valid_metar=excluded.is_valid_metar, age_minutes=excluded.age_minutes,
                is_late_report=excluded.is_late_report,
                last_seen_at=excluded.last_seen_at, seen_count=metar.seen_count+1
        """, (
            icao, obs_iso, source, downloaded_iso, raw_metar,
            variables["temp_c"], variables["dewpoint_c"], variables["qnh_hpa"],
            variables["wind_dir_deg"], variables["wind_speed_kt"],
            variables["wind_gust_kt"], variables["visibility_km"],
            is_nil, 1-is_nil, age_minutes, is_late, downloaded_iso, downloaded_iso
        ))

    if not is_nil:
        station = con.execute(
            "SELECT name, latitude, longitude, country, municipality FROM station_catalog WHERE icao=?",
            (icao,)
        ).fetchone() or (None, None, None, None, None)
        simbolo_svg = resolver_nombre_svg(variables, obs_time, station[1], station[2])
        # Para una misma observación, NOAA tiene preferencia operativa.
        # Las dos versiones originales permanecen en la tabla metar.
        con.execute("""
            INSERT INTO metar_clean (
                icao, obs_time, source, downloaded_at, raw_metar,
                temp_c, dewpoint_c, humidity_pct, qnh_hpa, wind_dir_deg,
                wind_speed_kt, wind_gust_kt, visibility_km, phenomena_json,
                clouds_json, weather_code, symbol_code, simbolo, station_name, latitude, longitude,
                country, municipality
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(icao, obs_time) DO UPDATE SET
                source=excluded.source, downloaded_at=excluded.downloaded_at,
                raw_metar=excluded.raw_metar, temp_c=excluded.temp_c,
                dewpoint_c=excluded.dewpoint_c, humidity_pct=excluded.humidity_pct,
                qnh_hpa=excluded.qnh_hpa, wind_dir_deg=excluded.wind_dir_deg,
                wind_speed_kt=excluded.wind_speed_kt, wind_gust_kt=excluded.wind_gust_kt,
                visibility_km=excluded.visibility_km, phenomena_json=excluded.phenomena_json,
                clouds_json=excluded.clouds_json, weather_code=excluded.weather_code,
                symbol_code=excluded.symbol_code, simbolo=excluded.simbolo,
                station_name=excluded.station_name, latitude=excluded.latitude,
                longitude=excluded.longitude, country=excluded.country,
                municipality=excluded.municipality
            WHERE excluded.source='NOAA' OR metar_clean.source!='NOAA'
        """, (
            icao, obs_iso, source, downloaded_iso, raw_metar,
            variables["temp_c"], variables["dewpoint_c"], variables["humidity_pct"],
            variables["qnh_hpa"],
            "VRB" if variables["wind_variable"] else variables["wind_dir_deg"],
            viento_para_visor(variables["wind_speed_kt"]),
            viento_para_visor(variables["wind_gust_kt"]), variables["visibility_km"],
            _lista_json(tuple(variables["phenomena"])),
            _lista_json(tuple(variables["clouds"])),
            variables["weather_code"], variables["symbol_code"], simbolo_svg, *station
        ))
    return not exists, exists, {
        "is_nil": is_nil, "is_valid_metar": 1-is_nil,
        "age_minutes": age_minutes, "is_late_report": is_late, "futuro": 0
    }


def registrar_metricas(con, cycle_id, source, started, duration, raw_rows,
                       valid_rows, nil_rows, stations, inserted, duplicates,
                       late_rows, errors):
    finished = ahora_utc()
    con.execute("""
        INSERT OR REPLACE INTO cycle_metrics
        (cycle_id, source, started_at, finished_at, duration_seconds, raw_rows,
         valid_rows, nil_rows, stations, inserted_rows, duplicate_rows,
         late_rows, status, error_text)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (cycle_id, source, started.isoformat(), finished.isoformat(), duration,
          raw_rows, valid_rows, nil_rows, stations, inserted, duplicates,
          late_rows, "ERROR" if errors else "OK", " | ".join(errors) or None))
    con.commit()


def guardar_estaciones_fuente(con, source, downloaded_at, por_estacion):
    """Estaciones presentes en la última descarga de cada fuente."""
    con.execute("DELETE FROM source_station WHERE source=?", (source,))
    con.executemany(
        "INSERT INTO source_station(source, icao, last_seen) VALUES (?, ?, ?)",
        [(source, icao, downloaded_at.isoformat()) for icao in por_estacion])
    con.commit()


# ---------------------------------------------------------------------------
# ✈️ FASE 0 — CATÁLOGO DE AEROPUERTOS (OurAirports)
# ---------------------------------------------------------------------------
def leer_catalogo_ourairports(ruta: Path) -> dict:
    """{OACI: (nombre, lat, lon, país, municipio, tipo)} con el código oficial como clave.

    OurAirports guarda a veces en ident un código local o antiguo (Taskent es UTTT en ident
    y UZTT en icao_code). Si dos filas compiten por un código, gana el oficial.
    """
    oficiales, locales = {}, {}
    with ruta.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            tipo = (row.get("type") or "").strip()
            if tipo not in {"large_airport", "medium_airport", "small_airport"}:
                continue
            oficial = (row.get("icao_code") or "").strip().upper()
            ident = (row.get("ident") or "").strip().upper()
            es_oficial = bool(re.fullmatch(r"[A-Z]{4}", oficial))
            codigo = oficial if es_oficial else ident
            if not re.fullmatch(r"[A-Z]{4}", codigo):
                continue
            try:
                lat, lon = float(row["latitude_deg"]), float(row["longitude_deg"])
            except (TypeError, ValueError):
                lat = lon = None
            (oficiales if es_oficial else locales).setdefault(codigo, (
                row.get("name") or None, lat, lon,
                row.get("iso_country") or row.get("country") or None,
                row.get("municipality") or None, tipo,
            ))
    return {**locales, **oficiales}


def cargar_catalogo_aeropuertos_local(con) -> int:
    """Usa el CSV local de OurAirports; solo lo descarga si todavía no existe."""
    bandera("FASE 0/3 — Catálogo OurAirports (caché local)")
    t0 = cronometro_inicio()
    CARPETA_DATOS.mkdir(parents=True, exist_ok=True)
    archivo_catalogo = CARPETA_DATOS / "ourairports_airports.csv"

    def csv_valido(ruta):
        try:
            with ruta.open("r", encoding="utf-8-sig", newline="") as f:
                columnas = {c.strip().lower() for c in next(csv.reader(f), [])}
            return {"ident", "type", "latitude_deg", "longitude_deg"}.issubset(columnas)
        except (OSError, UnicodeError, csv.Error):
            return False

    # Si el fichero esperado no existe, reutiliza cualquier CSV OurAirports válido
    # que ya esté en la carpeta de datos o en la carpeta de ejecución.
    if not archivo_catalogo.exists() or not csv_valido(archivo_catalogo):
        candidatos = []
        for carpeta in (CARPETA_DATOS, Path(".")):
            if carpeta.exists():
                candidatos.extend(sorted(carpeta.glob("*.csv")))
        encontrado = next(
            (p for p in candidatos if p != archivo_catalogo and csv_valido(p)),
            None
        )
        if encontrado is not None:
            archivo_catalogo = encontrado

    # Solo se accede a Internet si no hay ningún catálogo local utilizable.
    if not archivo_catalogo.exists() or not csv_valido(archivo_catalogo):
        logging.info("📥 No hay catálogo OurAirports local válido; descargando una copia inicial")
        try:
            respuesta = requests.get(
                OURAIRPORTS_URL, headers={"User-Agent": USER_AGENT}, timeout=60
            )
            respuesta.raise_for_status()
            contenido = respuesta.content
            cabecera = next(csv.reader(io.StringIO(
                contenido.decode("utf-8-sig", errors="replace")
            )), [])
            columnas = {c.strip().lower() for c in cabecera}
            requeridas = {"ident", "type", "latitude_deg", "longitude_deg"}
            if not requeridas.issubset(columnas):
                raise ValueError("El CSV descargado no contiene las columnas esperadas")
            temporal = archivo_catalogo.with_suffix(".csv.tmp")
            temporal.write_bytes(contenido)
            temporal.replace(archivo_catalogo)
            logging.info("💾 Catálogo OurAirports guardado en caché: %s", archivo_catalogo)
        except Exception as exc:
            existentes = con.execute("SELECT COUNT(*) FROM station_catalog").fetchone()[0]
            logging.exception("No se pudo descargar OurAirports; se conserva el catálogo SQLite")
            mostrar_duracion("Catálogo OurAirports (sin actualización)", t0)
            return existentes

    ahora = ahora_utc().isoformat()
    estaciones = leer_catalogo_ourairports(archivo_catalogo)
    if CATALOGO_VISOR.exists() and csv_valido(CATALOGO_VISOR):
        # Manda el catálogo del visor: el día y la noche se calculan donde se dibuja la estación.
        estaciones.update(leer_catalogo_ourairports(CATALOGO_VISOR))
    rows = [(icao, *datos, ahora) for icao, datos in estaciones.items()]

    if rows:
        con.executemany("""
            INSERT INTO station_catalog
            (icao, name, latitude, longitude, country, municipality, airport_type, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(icao) DO UPDATE SET
                name=excluded.name, latitude=excluded.latitude,
                longitude=excluded.longitude, country=excluded.country,
                municipality=excluded.municipality, airport_type=excluded.airport_type,
                updated_at=excluded.updated_at
        """, rows)
        con.commit()

    logging.info("🏁 OurAirports: %s aeropuertos OACI leídos desde caché local (%s)",
                 f"{len(rows):,}", archivo_catalogo)
    mostrar_duracion("Lectura y guardado OurAirports local", t0)
    return len(rows)


# ---------------------------------------------------------------------------
# 🌍 FASE 1 — OGIMET GLOBAL, ÚLTIMAS 60 HORAS
# ---------------------------------------------------------------------------
_RE_METAR_NIL = re.compile(r"\bNIL\b", re.IGNORECASE)


def _es_metar_nil(raw: str) -> bool:
    return bool(raw and "NIL" in raw.upper() and _RE_METAR_NIL.search(raw))


def parsear_ogimet(contenido):
    """Informes de una respuesta de Ogimet: su texto o sus filas ya leídas."""
    filas = list(csv.reader(io.StringIO(contenido))) if isinstance(contenido, str) else contenido
    if filas and filas[0]:
        cabecera = filas[0][0].strip().lower()
        if cabecera in {"icaoind", "station", "estacion"}:
            filas = filas[1:]

    descargado = ahora_utc()
    for fila in filas:
        if len(fila) < 7:
            continue
        icao = (fila[0] or "").strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{4}", icao):
            continue
        try:
            dt = datetime(
                int(fila[1]), int(fila[2]), int(fila[3]),
                int(fila[4]), int(fila[5]), tzinfo=timezone.utc
            )
        except (ValueError, TypeError, IndexError):
            continue
        raw = ",".join(fila[6:]).strip()
        if _es_metar_nil(raw):
            continue
        upper = raw.upper()
        if not (upper.startswith("METAR ") or upper.startswith("SPECI ") or upper.startswith(icao + " ")):
            continue
        yield icao, dt, raw, descargado


def _restar_intervalos_cubiertos(inicio, fin, cubiertos):
    """Devuelve los huecos de [inicio, fin) que no cubren intervalos exitosos."""
    solapados = []
    for a, b in cubiertos:
        a, b = max(inicio, a), min(fin, b)
        if a < b:
            solapados.append((a, b))
    solapados.sort(key=lambda x: x[0])
    huecos, cursor = [], inicio
    for a, b in solapados:
        if a > cursor:
            huecos.append((cursor, a))
        cursor = max(cursor, b)
        if cursor >= fin:
            break
    if cursor < fin:
        huecos.append((cursor, fin))
    return huecos


def _dividir_huecos_recientes_primero(huecos, max_horas):
    """Divide huecos en bloques máximos y los ordena de más nuevo a más antiguo."""
    tramos = []
    max_delta = timedelta(hours=max_horas)
    for inicio, fin in huecos:
        cursor = fin
        while cursor > inicio:
            comienzo = max(inicio, cursor - max_delta)
            tramos.append((comienzo, cursor))
            cursor = comienzo
    return sorted(tramos, key=lambda tramo: tramo[1], reverse=True)


class OgimetSinInformes(RuntimeError):
    """Respuesta de Ogimet sin ningún METAR utilizable."""


def descargar_ogimet_global(con, horas, tramo_horas=OGIMET_CHUNK_HOURS, etiqueta="inicial"):
    """Completa la ventana histórica sin repetir intervalos ya cubiertos.

    Las últimas OGIMET_RECENT_REFRESH_HOURS se reconsultan en cada ejecución
    para recoger METAR retrasados o corregidos. El resto solo se descarga si
    no existe cobertura exitosa registrada en ogimet_coverage.
    """
    cycle_id, started = crear_id_ciclo(), ahora_utc()
    t_total = cronometro_inicio()
    bandera(
        f"OGIMET {etiqueta.upper()}: completar últimas {horas:g}h; "
        f"tramos máximos de {tramo_horas}h; refresco reciente {OGIMET_RECENT_REFRESH_HOURS}h"
    )
    fin_global = ahora_utc().replace(second=0, microsecond=0)
    inicio_global = fin_global - timedelta(hours=horas)
    inicio_refresco = max(inicio_global, fin_global - timedelta(hours=OGIMET_RECENT_REFRESH_HOURS))

    # Se ignoran los tramos sin informes (versiones anteriores daban por buena una
    # respuesta de error) y las horas demasiado recientes cuando se consultaron.
    margen = timedelta(hours=OGIMET_RECENT_REFRESH_HOURS)
    filas = con.execute(
        "SELECT start_utc, end_utc, completed_at FROM ogimet_coverage "
        "WHERE records_count > 0 ORDER BY start_utc"
    ).fetchall()
    cubiertos = []
    for inicio_txt, fin_txt, completado_txt in filas:
        try:
            a = datetime.fromisoformat(inicio_txt)
            b = datetime.fromisoformat(fin_txt)
            a = a.replace(tzinfo=timezone.utc) if a.tzinfo is None else a.astimezone(timezone.utc)
            b = b.replace(tzinfo=timezone.utc) if b.tzinfo is None else b.astimezone(timezone.utc)
            completado = _fecha_observacion_utc(completado_txt)
            if completado is not None:
                b = min(b, completado - margen)
            if a < b:
                cubiertos.append((a, b))
        except (TypeError, ValueError):
            logging.warning("⚠️ Registro de cobertura Ogimet inválido: %r → %r", inicio_txt, fin_txt)

    huecos = _restar_intervalos_cubiertos(inicio_global, inicio_refresco, cubiertos)
    historicos = _dividir_huecos_recientes_primero(huecos, tramo_horas)
    # El refresco reciente siempre va primero; después, los huecos históricos
    # pendientes en orden cronológico inverso.
    ventanas = [(inicio_refresco, fin_global, True)] + [(a, b, False) for a, b in historicos]
    # Calcular la unión de los intervalos dentro de la ventana objetivo,
    # sin sumar varias veces las horas que aparecen en ciclos solapados.
    intervalos_en_ventana = sorted(
        (max(inicio_global, a), min(fin_global, b))
        for a, b in cubiertos
        if min(fin_global, b) > max(inicio_global, a)
    )
    horas_cubiertas = 0.0
    if intervalos_en_ventana:
        union_inicio, union_fin = intervalos_en_ventana[0]
        for a, b in intervalos_en_ventana[1:]:
            if a <= union_fin:
                union_fin = max(union_fin, b)
            else:
                horas_cubiertas += (union_fin - union_inicio).total_seconds() / 3600
                union_inicio, union_fin = a, b
        horas_cubiertas += (union_fin - union_inicio).total_seconds() / 3600
    logging.info("🕒 Ogimet UTC objetivo: %s → %s", inicio_global.isoformat(), fin_global.isoformat())
    logging.info(
        "🧭 Ogimet: refresco reciente=%sh; huecos históricos=%s; peticiones=%s; "
        "cobertura efectiva previa dentro de ventana=%.2fh",
        OGIMET_RECENT_REFRESH_HOURS, len(huecos), len(ventanas), horas_cubiertas
    )

    raw_path = (CARPETA_DATOS / "ogimet_global_60h_raw.csv" if etiqueta == "inicial"
                else CARPETA_DATOS / "ogimet_snapshots" / f"ogimet_{sello_archivo(started)}.csv")
    descanso = DESCANSO_OGIMET if EN_LA_NUBE else 0
    solo_referencia = (fin_global - timedelta(hours=HORAS_VISOR + 1) if EN_LA_NUBE
                       else datetime.min.replace(tzinfo=timezone.utc))
    raw_all, raw_rows, valid_rows, nil_rows = [], 0, 0, 0
    inserted = duplicates = late_rows = total_bytes = 0
    por_estacion, errors = defaultdict(lambda: {"count": 0, "latest": None}), []
    for i, (begin, finish, es_refresco) in enumerate(ventanas, 1):
        params = {"begin": begin.strftime("%Y%m%d%H%M"),
                  "end": finish.strftime("%Y%m%d%H%M"), "lang": "eng", "header": "yes"}
        t_http = cronometro_inicio()
        try:
            response = requests.get(OGIMET_URL, params=params,
                                    headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_OGIMET)
            response.raise_for_status()
            content = response.content.decode("utf-8-sig", errors="replace")
            if not content.strip() or content.lstrip().lower().startswith(("sorry", "status: 501")):
                raise RuntimeError("respuesta vacía o mensaje de error de Ogimet")
            rows = list(csv.reader(io.StringIO(content)))
            informes = list(parsear_ogimet(rows))
            if not informes:
                # Mensajes de cuota, páginas HTML…: no es un tramo consultado con éxito.
                raise OgimetSinInformes(
                    "Ogimet no devolvió informes: " + " ".join(content.split())[:160]
                )
            raw_n = max(0, len(rows)-1)
            raw_rows += raw_n
            total_bytes += len(response.content)
            if not EN_LA_NUBE:
                raw_all.extend(rows if i == 1 else rows[1:])
            del rows, content
            t_parse = cronometro_inicio()
            tr_valid = tr_nil = tr_insert = tr_dup = tr_late = 0
            icaos_tramo = set()
            turno = time.perf_counter()
            for numero, (icao, obs, raw, downloaded) in enumerate(informes, 1):
                if numero % INFORMES_POR_TURNO == 0 and descanso:
                    # Se guarda antes de parar: así NOAA, los rayos y el visor no esperan.
                    con.commit()
                    time.sleep((time.perf_counter() - turno) * descanso)
                    turno = time.perf_counter()
                if _es_metar_nil(raw):
                    tr_nil += 1
                    continue
                tr_valid += 1
                icaos_tramo.add(icao)
                d = por_estacion[icao]
                d["count"] += 1
                if d["latest"] is None or obs > d["latest"]:
                    d["latest"] = obs
                if obs < solo_referencia:
                    was_new = guardar_referencia(con, icao, obs, "OGIMET", raw, downloaded)
                    tr_insert += int(was_new)
                    tr_dup += int(not was_new)
                    continue
                was_new, was_dup, flags = guardar_registro(
                    con, icao, obs, "OGIMET", raw, downloaded, con_original=not EN_LA_NUBE
                )
                tr_insert += int(was_new)
                tr_dup += int(was_dup)
                tr_late += flags["is_late_report"]

            # Un tramo que alcanza el límite podría estar truncado: no se marca cubierto.
            limitado = raw_n >= MAX_METARS_OGIMET
            if limitado:
                errors.append(f"tramo {i} alcanzó el límite de {MAX_METARS_OGIMET}")
                logging.warning("🚩 FLAG_OGIMET_LIMITE_FILAS tramo=%s", i)
                cobertura = "NO MARCADA (límite)"
            else:
                # Las últimas horas aún pueden recibir informes: quedan pendientes
                # para que la próxima carga vuelva a pedirlas.
                fin_cubierto = min(finish, fin_global - margen)
                if begin < fin_cubierto:
                    con.execute(
                        """INSERT INTO ogimet_coverage
                           (start_utc, end_utc, completed_at, records_count, raw_rows)
                           VALUES (?, ?, ?, ?, ?)""",
                        (begin.isoformat(), fin_cubierto.isoformat(), ahora_utc().isoformat(),
                         tr_valid, raw_n)
                    )
                    cobertura = "GUARDADA"
                else:
                    cobertura = "PENDIENTE (reciente)"
            con.commit()
            valid_rows += tr_valid
            nil_rows += tr_nil
            inserted += tr_insert
            duplicates += tr_dup
            late_rows += tr_late
            tipo = "REFRESCO RECIENTE" if es_refresco else "HUECO HISTÓRICO"
            logging.info(
                "📥 Ogimet %s tramo %s/%s [%s]: %s → %s UTC",
                etiqueta, i, len(ventanas), tipo, begin.isoformat(), finish.isoformat()
            )
            logging.info("⏱️ Ogimet %s tramo %s/%s HTTP: %.2fs", etiqueta, i, len(ventanas),
                         time.perf_counter()-t_http)
            logging.info("⏱️ Ogimet %s tramo %s/%s parseo/SQLite: %.2fs", etiqueta, i, len(ventanas),
                         time.perf_counter()-t_parse)
            logging.info(
                "📦 Ogimet %s tramo %s/%s: brutas=%s informes=%s NIL=%s estaciones=%s "
                "nuevos=%s repetidos=%s cobertura=%s",
                etiqueta, i, len(ventanas), raw_n, tr_valid, tr_nil, len(icaos_tramo),
                tr_insert, tr_dup, cobertura
            )
        except Exception as exc:
            con.rollback()
            errors.append(f"tramo {i}: {exc}")
            if isinstance(exc, OgimetSinInformes):
                # Insistir con más tramos solo agravaría una cuota agotada.
                logging.warning("🚩 FLAG_OGIMET_SIN_INFORMES tramo %s/%s: %s", i, len(ventanas), exc)
                break
            logging.exception("🚩 FLAG_ERROR_OGIMET tramo %s/%s", i, len(ventanas))

    if raw_all:
        with raw_path.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(raw_all)
    # Antes de anotar el ciclo: el visor espera a esa anotación para preparar el mapa.
    actualizar_variacion_temperatura_24h(con)
    downloaded_at = ahora_utc()
    guardar_estaciones_fuente(con, "OGIMET", downloaded_at, por_estacion)
    duration = time.perf_counter()-t_total
    registrar_metricas(con, cycle_id, "OGIMET_"+etiqueta.upper(), started, duration,
                       raw_rows, valid_rows - nil_rows, nil_rows, len(por_estacion), inserted,
                       duplicates, late_rows, errors)
    logging.info("📊 OGIMET %s: brutas=%s informes=%s NIL=%s estaciones=%s nuevos=%s repetidos=%s retrasados=%s bytes=%s",
                 etiqueta.upper(), raw_rows, valid_rows, nil_rows, len(por_estacion),
                 inserted, duplicates, late_rows, total_bytes)
    if errors:
        logging.warning("🚩 FLAG_OGIMET_CON_ERRORES %s", " | ".join(errors))
    logging.info("⏱️ Ogimet total %s: %.2fs", etiqueta, duration)
    return {"cycle_id": cycle_id, "raw_rows": raw_rows, "records": valid_rows,
            "nil_rows": nil_rows, "stations": len(por_estacion), "inserted": inserted,
            "duplicates": duplicates, "late_rows": late_rows, "errors": errors,
            "requested_windows": len(ventanas), "skipped_covered_hours": max(
                0.0, horas - sum((b-a).total_seconds() for a, b, _ in ventanas) / 3600
            )}


# 🛰️ FASE 2 — NOAA: CACHÉ GLOBAL COMPLETA (SIN CONSULTAS API)
# ---------------------------------------------------------------------------
def parsear_fecha_noaa(valor, raw: str = "") -> Optional[datetime]:
    if valor not in (None, ""):
        s = str(valor).strip()
        try:
            if re.fullmatch(r"\d{9,13}(?:\.\d+)?", s):
                n = float(s)
                if n > 10**12:
                    n /= 1000.0
                return datetime.fromtimestamp(n, tz=timezone.utc)
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except (ValueError, OverflowError, OSError):
            pass

    m = re.search(r"\b(\d{2})(\d{2})(\d{2})Z\b", (raw or "").upper())
    if m:
        now = ahora_utc()
        day, hour, minute = map(int, m.groups())
        candidatos = []
        for delta_mes in (-1, 0, 1):
            mes = now.month + delta_mes
            anio = now.year
            if mes < 1:
                mes, anio = 12, anio - 1
            elif mes > 12:
                mes, anio = 1, anio + 1
            try:
                candidatos.append(datetime(anio, mes, day, hour, minute, tzinfo=timezone.utc))
            except ValueError:
                continue
        if candidatos:
            return min(candidatos, key=lambda d: abs((d - now).total_seconds()))
    return None


def extraer_campos_csv_noaa(row: dict):
    lower = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
    icao = (lower.get("icaoid") or lower.get("station") or lower.get("station_id")
            or lower.get("stationid") or lower.get("id") or "")
    raw = (lower.get("rawob") or lower.get("raw_metar") or lower.get("raw")
           or lower.get("report") or lower.get("rawtext") or lower.get("raw_text") or "")
    icao = str(icao).strip().upper()
    raw = str(raw).strip()
    if not re.fullmatch(r"[A-Z0-9]{4}", icao) or not raw or _es_metar_nil(raw):
        return None
    dt = parsear_fecha_noaa(
        lower.get("obstime") or lower.get("obs_time") or lower.get("observation_time"), raw
    )
    if dt is None:
        return None
    return icao, dt, raw


def parsear_csv_noaa(contenido: str):
    lector = csv.DictReader(io.StringIO(contenido))
    for row in lector:
        parsed = extraer_campos_csv_noaa(row)
        if parsed:
            yield parsed


def completar_catalogo_con_noaa(con, contenido: str) -> int:
    """Añade coordenadas de estaciones que OurAirports no tiene (para el icono día/noche)."""
    conocidas = {f[0] for f in con.execute("SELECT icao FROM station_catalog")}
    nuevas = {}
    for row in csv.DictReader(io.StringIO(contenido)):
        lower = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
        campos = extraer_campos_csv_noaa(row)
        if campos is None or campos[0] in conocidas:
            continue
        try:
            lat = float(lower.get("latitude") or lower.get("lat") or "")
            lon = float(lower.get("longitude") or lower.get("lon") or "")
        except (TypeError, ValueError):
            continue
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            nuevas[campos[0]] = (lat, lon)
    con.executemany(
        "INSERT OR IGNORE INTO station_catalog(icao, latitude, longitude, airport_type, updated_at) "
        "VALUES (?, ?, ?, 'noaa', ?)",
        [(icao, lat, lon, ahora_utc().isoformat()) for icao, (lat, lon) in nuevas.items()],
    )
    con.commit()
    return len(nuevas)


# Línea del CSV -> estación (o None si no era válida) de la última descarga ya guardada.
_noaa_guardadas = {}


def descargar_noaa_cache(con):
    cycle_id, started = crear_id_ciclo(), ahora_utc()
    t_total = cronometro_inicio(); bandera("NOAA: CACHÉ GLOBAL COMPLETA")
    downloaded = None; errors = []
    t_http = cronometro_inicio()
    try:
        response = requests.get(NOAA_CACHE_URL,
            headers={"User-Agent": USER_AGENT, "Accept": "application/gzip, */*"},
            timeout=TIMEOUT_NOAA)
        response.raise_for_status()
        http_seconds = time.perf_counter() - t_http
        downloaded = ahora_utc()  # momento en que la caché completa ya está recibida
        t_parse = cronometro_inicio()
        content = gzip.decompress(response.content).decode("utf-8-sig", errors="replace")
        lineas = content.splitlines()
        # La caché trae cada vez los ~5.000 informes y casi todos son los de hace 5 minutos.
        nuevas_lineas = [linea for linea in lineas[1:] if linea and linea not in _noaa_guardadas]
        repetidas = [_noaa_guardadas[linea] for linea in lineas[1:] if linea in _noaa_guardadas]
        informes = {linea: next(parsear_csv_noaa(lineas[0] + "\n" + linea), None)
                    for linea in nuevas_lineas}
        records = [informe for informe in informes.values() if informe]
        if not records and not any(repetidas):
            raise RuntimeError("la caché de NOAA ha llegado sin informes")
        logging.info("⏱️ NOAA HTTP/descarga: %.2fs | bytes comprimidos: %s", http_seconds, len(response.content))
        logging.info("⏱️ NOAA descompresión/parseo: %.2fs", time.perf_counter() - t_parse)
    except Exception as exc:
        errors.append(str(exc)); duration = time.perf_counter()-t_total
        logging.exception("🚩 FLAG_ERROR_NOAA")
        registrar_metricas(con, cycle_id, "NOAA", started, duration, 0, 0, 0, 0, 0, 0, 0, errors)
        return {"stations": 0, "errors": errors, "duration_seconds": duration}
    t_sqlite = cronometro_inicio()
    por_estacion = defaultdict(lambda: {"count": 0, "latest": None})
    inserted = duplicates = nils = late = 0
    guardados = []
    for icao in filter(None, repetidas):
        por_estacion[icao]["count"] += 1
        duplicates += 1
    nuevas_estaciones = completar_catalogo_con_noaa(
        con, "\n".join(lineas[:1] + nuevas_lineas)) if records else 0
    if nuevas_estaciones:
        logging.info("📍 Coordenadas tomadas de NOAA para %s estaciones", nuevas_estaciones)
    for icao, obs, raw in records:
        if _es_metar_nil(raw):
            nils += 1
            continue
        d = por_estacion[icao]; d["count"] += 1
        if d["latest"] is None or obs > d["latest"]: d["latest"] = obs
        new, dup, flags = guardar_registro(con, icao, obs, "NOAA", raw, downloaded)
        guardados.append((icao, obs))
        inserted += int(new); duplicates += int(dup); late += flags["is_late_report"]
    con.commit()
    if _noaa_guardadas:
        actualizar_variacion_de(con, guardados)
    else:
        actualizar_variacion_temperatura_24h(con)
    # Solo se recuerdan las líneas cuando sus informes ya están en la base.
    # Las que ya no vienen se olvidan.
    recordar = {linea: _noaa_guardadas[linea] for linea in lineas[1:] if linea in _noaa_guardadas}
    recordar.update((linea, informe and informe[0]) for linea, informe in informes.items())
    _noaa_guardadas.clear()
    _noaa_guardadas.update(recordar)
    guardar_estaciones_fuente(con, "NOAA", downloaded, por_estacion)
    logging.info("⏱️ NOAA escritura SQLite: %.2fs", time.perf_counter() - t_sqlite)
    duration = time.perf_counter()-t_total
    total = len(records) + sum(map(bool, repetidas))
    registrar_metricas(con, cycle_id, "NOAA", started, duration, total, total - nils,
                       nils, len(por_estacion), inserted, duplicates, late, errors)
    logging.info("📊 NOAA: informes=%s estaciones=%s nuevos=%s repetidos=%s NIL=%s retrasados=%s",
                 total, len(por_estacion), inserted, duplicates, nils, late)
    logging.info("🚩 FLAGS NOAA NIL=%s RETRASADOS(>%smin)=%s DUPLICADOS=%s",
                 nils, LATE_REPORT_MINUTES, late, duplicates)
    logging.info("⏱️ NOAA ciclo completo: %.2fs", duration)
    return {"cycle_id": cycle_id, "stations": len(por_estacion), "records": total,
            "inserted": inserted, "duplicates": duplicates, "nil_rows": nils,
            "late_rows": late, "station_ids": set(por_estacion), "errors": errors,
            "duration_seconds": duration, "downloaded_at": downloaded}




def actualizar_variacion_de(con, informes, horas_ventana: float = 72.0) -> int:
    """Lo mismo que actualizar_variacion_temperatura_24h, solo para informes recién guardados.

    Cambian ellos y los de 24 h después de la misma estación, para los que son la referencia.
    """
    limite = ahora_utc() - timedelta(hours=float(horas_ventana))
    dia, hora = timedelta(hours=24), timedelta(hours=1)
    consulta = ("SELECT obs_time, temp_c, delta_temp_24h FROM metar_clean WHERE icao=? "
                "AND obs_time BETWEEN ? AND ? AND temp_c IS NOT NULL ORDER BY obs_time")
    cambios = {}
    for icao, obs in informes:
        afectados = con.execute(consulta, (icao, obs.isoformat(), obs.isoformat())).fetchall()
        if obs + dia - hora <= ahora_utc() + timedelta(minutes=MARGEN_FUTURO_MINUTOS):
            afectados += con.execute(
                consulta, (icao, (obs + dia - hora).isoformat(), (obs + dia + hora).isoformat()))
        for obs_iso, temp, previo in afectados:
            objetivo = _fecha_observacion_utc(obs_iso) - dia
            if objetivo - hora < limite:
                continue
            referencias = con.execute(consulta, (
                icao, (objetivo - hora).isoformat(), (objetivo + hora).isoformat())).fetchall()
            if not referencias:
                continue
            # La más cercana a 24 h antes; si empatan, la anterior.
            cercana = min(referencias, key=lambda f: abs(_fecha_observacion_utc(f[0]) - objetivo))
            nuevo = round(temp - cercana[1], 1)
            if nuevo != previo:
                cambios[icao, obs_iso] = nuevo
    if cambios:
        with con:
            con.executemany("UPDATE metar_clean SET delta_temp_24h=? WHERE icao=? AND obs_time=?",
                            [(delta, *clave) for clave, delta in cambios.items()])
    logging.info("🌡️ Variación Temp 24h de los informes nuevos: %s filas modificadas", len(cambios))
    return len(cambios)


def actualizar_variacion_temperatura_24h(con, horas_ventana: float = 72.0):
    """Calcula y guarda delta_temp_24h en todas las observaciones válidas de metar_clean.

    Para cada informe (icao, obs_time) con temperatura disponible dentro de la ventana
    reciente, busca la observación más cercana a exactamente 24 h antes con una
    tolerancia de ±60 minutos y guarda la diferencia (T_actual - T_24h_antes).
    No toca los informes cuya referencia ya queda fuera de la ventana, ni borra un
    valor guardado porque falte la referencia.
    """
    from bisect import bisect_left

    limite = ahora_utc() - timedelta(hours=float(horas_ventana))
    limite_sql = limite.isoformat()
    filas = con.execute(
        "SELECT icao, obs_time, temp_c, delta_temp_24h FROM metar_clean "
        "WHERE obs_time >= ? AND temp_c IS NOT NULL ORDER BY icao, obs_time",
        (limite_sql,),
    ).fetchall()

    por_estacion = defaultdict(list)
    for icao, obs_time, temp_c, delta_previo in filas:
        dt = _fecha_observacion_utc(obs_time)
        if dt is None:
            continue
        try:
            por_estacion[str(icao).upper()].append(
                (dt, float(temp_c), str(obs_time), delta_previo)
            )
        except (TypeError, ValueError):
            continue

    tolerancia_seg = 60 * 60
    actualizaciones = []
    estaciones_con_dato = 0

    for icao, observaciones in por_estacion.items():
        if len(observaciones) < 2:
            continue
        observaciones.sort(key=lambda r: r[0])
        tiempos = [r[0] for r in observaciones]
        estacion_actualizada = False

        for idx, (dt_act, temp_act, obs_iso, delta_previo) in enumerate(observaciones):
            objetivo = dt_act - timedelta(hours=24)
            if objetivo - timedelta(seconds=tolerancia_seg) < limite:
                continue
            pos = bisect_left(tiempos, objetivo)
            mejor_ref = None
            mejor_diff = tolerancia_seg + 1.0

            for cand_idx in (pos - 1, pos):
                if 0 <= cand_idx < idx:
                    cand = observaciones[cand_idx]
                    diff_seg = abs((cand[0] - objetivo).total_seconds())
                    if diff_seg <= tolerancia_seg and diff_seg < mejor_diff:
                        mejor_diff = diff_seg
                        mejor_ref = cand

            nuevo_delta = round(temp_act - mejor_ref[1], 1) if mejor_ref is not None else None
            if nuevo_delta is not None:
                estacion_actualizada = True

            if nuevo_delta is not None and nuevo_delta != delta_previo:
                actualizaciones.append((nuevo_delta, icao, obs_iso))

        if estacion_actualizada:
            estaciones_con_dato += 1

    if actualizaciones:
        with con:
            con.executemany(
                "UPDATE metar_clean SET delta_temp_24h = ? WHERE icao = ? AND obs_time = ?",
                actualizaciones,
            )
    logging.info(
        "🌡️ Variación Temp 24h actualizada en metar_clean: %s filas modificadas (%s estaciones con referencia 24h)",
        len(actualizaciones),
        estaciones_con_dato,
    )


def limpiar_datos_antiguos(con) -> dict:
    """Borra lo que supera DIAS_HISTORICO, por lotes para no bloquear al visor.

    El límite se cuenta desde la última observación guardada (o desde ahora, si es
    anterior): un reloj mal ajustado o una temporada sin usar el programa no vacían la base.
    """
    if DIAS_HISTORICO <= 0:
        return {}
    ultima = _fecha_observacion_utc(con.execute("SELECT MAX(obs_time) FROM metar_clean").fetchone()[0])
    if ultima is None:
        return {}
    referencia = min(ultima, ahora_utc())
    limite = (referencia - timedelta(days=DIAS_HISTORICO)).isoformat()
    borradas = {}
    for tabla, columna, corte in (
        ("metar_clean", "obs_time", limite),
        ("metar", "obs_time", limite),
        ("ogimet_coverage", "end_utc", limite),
    ):
        total = 0
        while True:
            n = con.execute(
                f"DELETE FROM {tabla} WHERE rowid IN "
                f"(SELECT rowid FROM {tabla} WHERE {columna} < ? LIMIT 20000)", (corte,)
            ).rowcount
            con.commit()
            total += n
            if n < 20000:
                break
        borradas[tabla] = total
    for archivo in (CARPETA_DATOS / "ogimet_snapshots").glob("ogimet_*.csv"):
        if archivo.stat().st_mtime < time.time() - DIAS_HISTORICO * 86400:
            archivo.unlink()
    if any(borradas.values()):
        logging.info("🧹 Limpieza (más de %s días): %s", DIAS_HISTORICO, borradas)
    return borradas


# ---------------------------------------------------------------------------
# ⚡ RAYOS POR SATÉLITE (LibreWXR)
# ---------------------------------------------------------------------------
def parsear_rayos(geojson: dict) -> list:
    """Filas (hora, satelite, lat, lon) de la tabla rayos; omite lo que no sea válido."""
    filas = []
    futuro = time.time() + MARGEN_FUTURO_MINUTOS * 60
    for elemento in geojson["features"]:
        try:
            lon, lat = elemento["geometry"]["coordinates"][:2]
            datos = elemento["properties"]
            satelite, _ = SATELITES_RAYOS[datos["satellite"]]
            hora = datetime.fromisoformat(datos["utc"].replace("Z", "+00:00"))
            if hora.tzinfo is None:
                hora = hora.replace(tzinfo=timezone.utc)
            hora = int(hora.timestamp())
            if abs(lat) <= 90 and abs(lon) <= 180 and hora <= futuro:
                filas.append((hora, satelite, round(lat * 10_000), round(lon * 10_000)))
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return filas


def intervalos_con_datos(horas) -> list:
    """Intervalos (inicio, fin) sin silencios de más de RAYOS_CORTE_SEGUNDOS."""
    intervalos = []
    for hora in sorted(set(horas)):
        if intervalos and hora - intervalos[-1][1] <= RAYOS_CORTE_SEGUNDOS:
            intervalos[-1][1] = hora
        else:
            intervalos.append([hora, hora])
    return intervalos


def unir_intervalos(intervalos) -> list:
    unidos = []
    for inicio, fin in sorted(map(tuple, intervalos)):
        if unidos and inicio <= unidos[-1][1]:
            unidos[-1][1] = max(fin, unidos[-1][1])
        else:
            unidos.append([inicio, fin])
    return unidos


def guardar_rayos(con, filas) -> int:
    """Añade los rayos que falten y amplía la cobertura; devuelve cuántos eran nuevos."""
    region_de = {numero: region for numero, region in SATELITES_RAYOS.values()}
    horas = defaultdict(list)
    for hora, satelite, _, _ in filas:
        horas[region_de[satelite]].append(hora)
    with con:  # rayos y cobertura, juntos o nada
        antes = con.total_changes
        con.executemany("INSERT OR IGNORE INTO rayos VALUES (?,?,?,?)", sorted(filas))
        nuevos = con.total_changes - antes
        for region, lista in horas.items():
            previos = con.execute(
                "SELECT inicio, fin FROM rayos_cobertura WHERE region=?", (region,)).fetchall()
            con.execute("DELETE FROM rayos_cobertura WHERE region=?", (region,))
            con.executemany(
                "INSERT INTO rayos_cobertura VALUES (?,?,?)",
                [(region, *i) for i in unir_intervalos(previos + intervalos_con_datos(lista))])
    return nuevos


def limpiar_rayos(con) -> int:
    """Borra los rayos de más de RAYOS_HORAS, de hora en hora para no bloquear a los METAR."""
    primera, ultima = con.execute("SELECT MIN(hora), MAX(hora) FROM rayos").fetchone()
    if ultima is None:
        return 0
    # Como en limpiar_datos_antiguos: un reloj adelantado no debe vaciar la tabla.
    limite = min(ultima, int(time.time())) - RAYOS_HORAS * 3600
    borrados = 0
    while primera < limite:
        primera = min(primera + 3600, limite)
        with con:
            borrados += con.execute("DELETE FROM rayos WHERE hora < ?", (primera,)).rowcount
    with con:
        con.execute("DELETE FROM rayos_cobertura WHERE fin <= ?", (limite,))
        con.execute("UPDATE rayos_cobertura SET inicio=? WHERE inicio < ?", (limite, limite))
    return borrados


def descargar_rayos() -> None:
    inicio = time.perf_counter()
    respuesta = requests.get(URL_RAYOS, params={"minutes": 120},
                             headers={"User-Agent": USER_AGENT}, timeout=(10, 60))
    respuesta.raise_for_status()
    filas = parsear_rayos(respuesta.json())
    if not filas:
        raise RuntimeError("el servicio no ha devuelto ningún rayo")
    con = abrir_db()
    try:
        nuevos = guardar_rayos(con, filas)
        borrados = limpiar_rayos(con)
    finally:
        con.close()
    logging.info("⚡ Rayos: recibidos=%s nuevos=%s borrados(>%sh)=%s en %.1fs",
                 len(filas), nuevos, RAYOS_HORAS, borrados, time.perf_counter() - inicio)


def _trabajo_rayos(parar, repetir):
    while True:
        espera = RAYOS_INTERVALO_SEGUNDOS
        try:
            descargar_rayos()
        except Exception as exc:
            # Sin detalles de traza: en un corte largo llenarían el registro.
            logging.warning("🚩 Rayos no disponibles (los METAR no se ven afectados): %s", exc)
            espera = RAYOS_REINTENTO_SEGUNDOS
        if not repetir or parar.wait(espera):
            return


def lanzar_rayos(repetir=True):
    """Descarga los rayos en su propio hilo; devuelve (hilo, evento para pararlo)."""
    parar = threading.Event()
    hilo = threading.Thread(target=_trabajo_rayos, args=(parar, repetir), name="rayos", daemon=True)
    hilo.start()
    return hilo, parar


# ---------------------------------------------------------------------------
# 🌧️ RADAR (RainViewer): lista de imágenes
# ---------------------------------------------------------------------------
def guardar_radar(con, datos: dict) -> int:
    """Anota las imágenes que falten y borra las de más de RADAR_HORAS; devuelve las nuevas."""
    servidor = str(datos["host"]).rstrip("/")
    filas = [(int(i["time"]), servidor, str(i["path"])) for i in datos["radar"]["past"]]
    if not filas:
        raise RuntimeError("el servicio no ha devuelto ninguna imagen")
    with con:
        antes = con.total_changes
        con.executemany("INSERT OR IGNORE INTO radar_imagenes VALUES (?,?,?)", filas)
        nuevas = con.total_changes - antes
        # Como en limpiar_rayos: un reloj adelantado no debe vaciar la tabla.
        ultima = con.execute("SELECT MAX(hora) FROM radar_imagenes").fetchone()[0]
        limite = min(ultima, int(time.time())) - RADAR_HORAS * 3600
        con.execute("DELETE FROM radar_imagenes WHERE hora < ?", (limite,))
    return nuevas


def descargar_lista_radar() -> None:
    respuesta = requests.get(URL_RADAR, headers={"User-Agent": USER_AGENT}, timeout=(10, 30))
    respuesta.raise_for_status()
    con = abrir_db()
    try:
        nuevas = guardar_radar(con, respuesta.json())
    finally:
        con.close()
    logging.info("🌧️ Radar: imágenes nuevas anotadas=%s", nuevas)


def _trabajo_radar(parar, repetir):
    while True:
        espera = RADAR_INTERVALO_SEGUNDOS
        try:
            descargar_lista_radar()
        except Exception as exc:
            logging.warning("🚩 Lista de radar no disponible (los METAR no se ven afectados): %s", exc)
            espera = RADAR_REINTENTO_SEGUNDOS
        if not repetir or parar.wait(espera):
            return


def lanzar_radar(repetir=True):
    """Anota la lista de radar en su propio hilo; devuelve (hilo, evento para pararlo)."""
    parar = threading.Event()
    hilo = threading.Thread(target=_trabajo_radar, args=(parar, repetir), name="radar", daemon=True)
    hilo.start()
    return hilo, parar


def compactar_base() -> None:
    """Limpia y devuelve al disco el espacio libre de SQLite (--compact)."""
    con = abrir_db()
    try:
        antes = DB_PATH.stat().st_size
        limpiar_datos_antiguos(con)
        limpiar_rayos(con)
        con.execute("VACUUM")
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        logging.info("🗜️ Base compactada: %.0f MB → %.0f MB",
                     antes / 1e6, DB_PATH.stat().st_size / 1e6)
    finally:
        con.close()


def exportar_resumen(con):
    bandera("EXPORTANDO INFORMES Y FLAGS")
    path = CARPETA_DATOS/"metar_consolidado.csv"
    cur=con.execute("""SELECT icao,obs_time,source,downloaded_at,raw_metar,temp_c,dewpoint_c,
        qnh_hpa,wind_dir_deg,wind_speed_kt,wind_gust_kt,visibility_km,is_nil,
        is_valid_metar,age_minutes,is_late_report,first_seen_at,last_seen_at,seen_count FROM metar ORDER BY icao,obs_time,source""")
    with path.open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.writer(f);w.writerow([d[0] for d in cur.description]);w.writerows(cur)
    cur=con.execute("SELECT * FROM cycle_metrics")
    with (CARPETA_DATOS/"ciclos_resumen.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.writer(f);w.writerow([d[0] for d in cur.description]);w.writerows(cur)
    cur=con.execute("SELECT * FROM metar_clean ORDER BY icao, obs_time")
    with (CARPETA_DATOS/"metar_limpio.csv").open("w",newline="",encoding="utf-8-sig") as f:
        w=csv.writer(f);w.writerow([d[0] for d in cur.description]);w.writerows(cur)
    total,stations,nils,late=con.execute(
        "SELECT COUNT(*),COUNT(DISTINCT icao),SUM(is_nil),SUM(is_late_report) FROM metar").fetchone()
    logging.info("💾 CSV observaciones=%s ciclos=ciclos_resumen.csv",path)
    logging.info("🧮 BASE: filas=%s estaciones=%s NIL=%s retrasados=%s",total,stations,nils or 0,late or 0)


# Resultado de la última carga de Ogimet; lo consulta el bucle para reintentar.
estado_ogimet = {"errores": False, "terminado": None}


def _trabajo_ogimet_en_segundo_plano(horas, tramo_ogimet_horas, etiqueta="inicial"):
    """Completa el histórico después de que NOAA haya dejado el visor operativo."""
    fallo = True
    bandera("OGIMET: INICIO DE CARGA HISTÓRICA EN SEGUNDO PLANO")
    if sys.platform == "linux":
        os.nice(10)  # en Linux solo afecta a este hilo: primero, quien está usando el visor
    con = None
    try:
        # Cada hilo usa su propia conexión SQLite.
        con = abrir_db()
        resultado = descargar_ogimet_global(con, horas, tramo_ogimet_horas, etiqueta)
        # Un tramo que llega al límite de filas saldría igual al repetirlo.
        fallo = any("alcanzó el límite" not in e for e in resultado["errors"])
        if etiqueta == "inicial" and not EN_LA_NUBE:
            exportar_resumen(con)
        logging.info(
            "%s: informes=%s; NOAA ya estaba disponible desde el inicio",
            "⚠️ HISTÓRICO OGIMET INCOMPLETO, se reintentará" if fallo else "🚀 HISTÓRICO OGIMET COMPLETADO",
            resultado.get("records", 0),
        )
    except Exception:
        logging.exception("🚩 FLAG_ERROR_OGIMET_SEGUNDO_PLANO")
    finally:
        estado_ogimet.update(errores=fallo, terminado=ahora_utc())
        if con is not None:
            con.close()


def lanzar_ogimet(horas, tramo_ogimet_horas, etiqueta):
    """Arranca Ogimet en otro hilo, con su propia conexión SQLite."""
    hilo = threading.Thread(
        target=_trabajo_ogimet_en_segundo_plano,
        args=(horas, tramo_ogimet_horas, etiqueta),
        name=f"ogimet-{etiqueta}",
        daemon=False,
    )
    hilo.start()
    return hilo


def horas_ogimet_necesarias(ultimo_noaa, noaa_actual, horas_maximas):
    """Horas que debe pedir Ogimet, o 0 si no hace falta relanzarlo."""
    if noaa_actual is not None and ultimo_noaa is not None:
        corte = noaa_actual - ultimo_noaa
        if corte > timedelta(minutes=CORTE_NOAA_MINUTOS):
            # El hueco más el margen de informes retrasados de su comienzo.
            horas = corte.total_seconds() / 3600 + OGIMET_RECENT_REFRESH_HOURS
            return min(horas_maximas, math.ceil(horas))
    terminado = estado_ogimet["terminado"]
    if (estado_ogimet["errores"] and terminado is not None
            and ahora_utc() - terminado >= timedelta(minutes=REINTENTO_OGIMET_MINUTOS)):
        return horas_maximas
    return 0


def ejecutar_carga_inicial(horas=60, tramo_ogimet_horas=12):
    """Prepara catálogo y NOAA; devuelve el hilo que completa Ogimet en segundo plano."""
    bandera(f"INICIO RECOPILADOR METAR {VERSION}")
    logging.info("📁 Carpeta: %s", CARPETA_DATOS.resolve())
    logging.info(
        "⚙️ Prioridad: NOAA primero; después Ogimet %sh sin repetir cobertura, en tramos de hasta %sh; NOAA cada 5 min",
        horas, tramo_ogimet_horas,
    )

    con = abrir_db()
    try:
        # El catálogo local se carga antes de NOAA para enriquecer desde el inicio
        # las estaciones con nombre y coordenadas.
        try:
            cargar_catalogo_aeropuertos_local(con)
        except Exception:
            logging.exception("🚩 No se pudo actualizar OurAirports; se continúa con el catálogo SQLite")

        resultado_noaa = descargar_noaa_cache(con)
        if not resultado_noaa.get("errors"):
            bandera("🚀 NOAA DESCARGADO, DESCODIFICADO Y GUARDADO EN SQLITE: EL VISOR YA PUEDE INICIARSE")
            limpiar_datos_antiguos(con)
        else:
            logging.warning("🚩 NOAA inicial terminó con errores; Ogimet continuará en segundo plano")
    finally:
        con.close()

    # Ogimet empieza solo después del commit NOAA y usa una conexión independiente.
    return lanzar_ogimet(horas, tramo_ogimet_horas, "inicial")


def bucle_programado(duracion_minutos=0, intervalo_noaa=300, tarea_ogimet=None,
                     horas_ogimet=60, tramo_ogimet_horas=OGIMET_CHUNK_HOURS):
    """Actualiza NOAA cada 5 min mientras Ogimet completa el histórico en otro hilo."""
    modo = "indefinida" if not duracion_minutos else f"{duracion_minutos} minutos"
    bandera(f"INICIO RECOPILADOR CONTINUO ({modo})")
    inicio = time.monotonic()
    fin = inicio + duracion_minutos * 60 if duracion_minutos else None
    siguiente_noaa = inicio + intervalo_noaa
    ciclo = 0
    # Hora de reloj, no time.monotonic(): así se detecta también una suspensión del equipo.
    ultimo_noaa = ahora_utc()
    proxima_limpieza = inicio + LIMPIEZA_CADA_SEGUNDOS
    huecos_pendientes = 0
    while fin is None or time.monotonic() < fin:
        espera = max(0, siguiente_noaa - time.monotonic())
        if fin is not None:
            espera = min(espera, max(0, fin - time.monotonic()))
        if espera:
            time.sleep(espera)
        if fin is not None and time.monotonic() >= fin:
            break
        ciclo += 1
        bandera(f"CICLO {ciclo}: ACTUALIZACIÓN NOAA")
        noaa_actual = None
        con = None
        try:
            con = abrir_db()
            if not descargar_noaa_cache(con)["errors"]:
                noaa_actual = ahora_utc()
                if time.monotonic() >= proxima_limpieza:
                    limpiar_datos_antiguos(con)
                    proxima_limpieza = time.monotonic() + LIMPIEZA_CADA_SEGUNDOS
        except Exception:
            logging.exception("🚩 FLAG_ERROR_CICLO_NOAA")
        finally:
            if con is not None:
                con.close()
        # Si Ogimet sigue trabajando, el hueco queda anotado para cuando termine.
        huecos_pendientes = max(
            huecos_pendientes, horas_ogimet_necesarias(ultimo_noaa, noaa_actual, horas_ogimet)
        )
        if noaa_actual is not None:
            ultimo_noaa = noaa_actual
            if huecos_pendientes and (tarea_ogimet is None or not tarea_ogimet.is_alive()):
                bandera(f"OGIMET: RELLENO AUTOMÁTICO DE LAS ÚLTIMAS {huecos_pendientes} H")
                tarea_ogimet = lanzar_ogimet(huecos_pendientes, tramo_ogimet_horas, "hueco")
                huecos_pendientes = 0
        siguiente_noaa += intervalo_noaa
        while siguiente_noaa <= time.monotonic():
            siguiente_noaa += intervalo_noaa
    bandera("FIN RECOPILADOR CONTINUO")
    # No exportar ni cerrar el ciclo final mientras Ogimet siga escribiendo.
    if tarea_ogimet is not None and tarea_ogimet.is_alive():
        bandera("ESPERANDO A QUE OGIMET TERMINE PARA CERRAR EL RECOPILADOR")
        tarea_ogimet.join()
    con = abrir_db()
    try:
        exportar_resumen(con)
        integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
        logging.info("🚩 FLAG_SQLITE_INTEGRITY=%s", integrity)
    finally:
        con.close()


def main():
    parser = argparse.ArgumentParser(
        description="Recopilador METAR global: NOAA prioritario + Ogimet incremental sin repetir cobertura."
    )
    parser.add_argument("--hours", type=int, default=60,
                        help="Horas históricas iniciales de Ogimet (por defecto 60).")
    parser.add_argument("--interval", type=int, default=300,
                        help="Intervalo NOAA en segundos (por defecto 300).")
    parser.add_argument("--run-minutes", type=int, default=0,
                        help="Duración del bucle NOAA; 0 = indefinido hasta Ctrl+C.")
    parser.add_argument("--ogimet-chunk-hours", type=int, default=12,
                        help="Tamaño máximo de cada tramo pendiente de Ogimet (por defecto 12 h).")
    parser.add_argument("--once", action="store_true",
                        help="Realiza NOAA primero, completa Ogimet en segundo plano y termina al finalizar todo.")
    parser.add_argument("--compact", action="store_true",
                        help="Borra lo antiguo, reduce el archivo de la base y termina.")
    args = parser.parse_args()
    if not 1 <= args.hours <= 96:
        parser.error("--hours debe estar entre 1 y 96")
    if args.interval < 60:
        parser.error("--interval mínimo: 60 segundos")
    if not 1 <= args.ogimet_chunk_hours <= 24:
        parser.error("--ogimet-chunk-hours debe estar entre 1 y 24")
    if args.run_minutes < 0:
        parser.error("--run-minutes debe ser >=0")
    configurar_log()
    if args.compact:
        compactar_base()
        return
    try:
        hilo_ogimet = ejecutar_carga_inicial(args.hours, args.ogimet_chunk_hours)
        hilo_rayos, parar_rayos = lanzar_rayos(repetir=not args.once)
        hilo_radar, parar_radar = lanzar_radar(repetir=not args.once)
        if args.once:
            # --once conserva su significado: espera también a que termine el histórico.
            hilo_ogimet.join()
            hilo_rayos.join()
            hilo_radar.join()
            con = abrir_db()
            try:
                integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
                logging.info("🚩 FLAG_SQLITE_INTEGRITY=%s", integrity)
            finally:
                con.close()
        else:
            # En modo normal NOAA se refresca cada 5 min mientras Ogimet sigue en segundo plano.
            bucle_programado(args.run_minutes, args.interval, hilo_ogimet,
                             args.hours, args.ogimet_chunk_hours)
            parar_rayos.set()
            parar_radar.set()
            hilo_rayos.join()
            hilo_radar.join()
    except KeyboardInterrupt:
        logging.info("🛑 Parada solicitada (Ctrl+C)")
    except Exception:
        logging.exception("💥 Error fatal del recopilador")
        raise


if __name__=="__main__":
    main()
