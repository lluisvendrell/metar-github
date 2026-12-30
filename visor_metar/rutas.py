"""Rutas del proyecto y lectura de los recursos de web/."""

import os
from pathlib import Path


# Carpeta del programa principal: ahí siguen los iconos y las preferencias.
RAIZ = str(Path(__file__).resolve().parent.parent)
CARPETA_WEB = Path(__file__).resolve().parent / "web"


def ruta_base_metar():
    """Base SQLite del recopilador."""
    return os.environ.get("METAR_DB_PATH", os.path.join("metar_datos", "metar_mundial.sqlite3"))


def leer_web(nombre):
    """Devuelve el texto de un recurso HTML, CSS o JS de visor_metar/web."""
    return (CARPETA_WEB / nombre).read_text(encoding="utf-8")
