"""Recopilador lanzado por el propio visor, para servidores donde no hay otra ventana abierta."""

import ctypes
import logging
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
from pathlib import Path

from .rutas import RAIZ, ruta_base_metar


registro = logging.getLogger("visor_metar")

NOMBRE_VIGILANTE = "vigilante-recopilador"
SEGUNDOS_REINICIO = 30  # espera antes de volver a lanzarlo si se para
_candado = threading.Lock()


def version_mas_alta(patron):
    """Archivo del programa con el número de versión más alto, como hace iniciar_metar.bat."""
    archivos = list(Path(RAIZ).glob(patron))
    if not archivos:
        raise FileNotFoundError(f"Falta {patron} junto a streamlit_app.py")
    return max(archivos, key=lambda ruta: [int(n) for n in re.findall(r"\d+", ruta.stem)])


def _cerrar_con_el_visor():
    """Linux: si el visor muere, el recopilador también. Evita que queden dos escribiendo."""
    PR_SET_PDEATHSIG = 1
    ctypes.CDLL(None).prctl(PR_SET_PDEATHSIG, signal.SIGTERM)


def _apartar_datos():
    """Pone la carpeta de datos fuera de la del programa, con un enlace en su sitio.

    Streamlit vigila cada archivo que cambia en la carpeta del programa: con la base dentro,
    gastaba procesador en cada escritura del recopilador. Si la carpeta ya existe, no se toca.
    """
    carpeta = os.path.join(RAIZ, "metar_datos")
    if sys.platform != "linux" or os.path.exists(carpeta):
        return
    try:
        if os.path.islink(carpeta):  # el enlace sigue, pero lo que señalaba se ha borrado
            os.remove(carpeta)
        os.symlink(tempfile.mkdtemp(prefix="metar_datos_"), carpeta, target_is_directory=True)
    except OSError:
        registro.warning("Los datos se quedan en la carpeta del programa", exc_info=True)


def _vigilar(ruta):
    while True:
        try:
            proceso = subprocess.Popen(
                [sys.executable, str(ruta)],
                cwd=RAIZ,
                env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"},
                preexec_fn=_cerrar_con_el_visor if sys.platform == "linux" else None,
            )
            registro.warning("Recopilador en marcha: %s", ruta.name)
            codigo = proceso.wait()
            registro.warning("El recopilador se ha parado (código %s); se reinicia", codigo)
        except OSError:
            registro.exception("No se pudo iniciar el recopilador")
        time.sleep(SEGUNDOS_REINICIO)


def mantener_recopilador():
    """Lanza el recopilador una sola vez para todas las visitas y lo repone si se para."""
    with _candado:
        # Por nombre de hilo: si Streamlit recarga este módulo, no se lanza otro.
        if any(hilo.name == NOMBRE_VIGILANTE for hilo in threading.enumerate()):
            return
        ruta = version_mas_alta("recopilador_metar_global_v*.py")
        _apartar_datos()
        threading.Thread(target=_vigilar, args=(ruta,), name=NOMBRE_VIGILANTE, daemon=True).start()


def hay_metar():
    """True en cuanto la base tiene algún METAR."""
    try:
        with closing(sqlite3.connect(
            f"file:{os.path.abspath(ruta_base_metar())}?mode=ro", uri=True, timeout=5
        )) as con:
            return con.execute("SELECT 1 FROM metar_clean LIMIT 1").fetchone() is not None
    except sqlite3.Error:
        return False  # aún no existe la base o la tabla
