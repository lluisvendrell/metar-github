"""Catálogo de aeropuertos (OurAirports): descarga, limpieza y consulta."""

import io
import os

import pandas as pd
import requests
import streamlit as st


RUTA_AEROPUERTOS = "aeropuertos_mundo.csv"
URL_AEROPUERTOS = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/airports.csv"


def preparar_catalogo_aeropuertos(df):
    """Filtra OurAirports y usa como clave el código OACI oficial (icao_code) si existe.

    OurAirports guarda a veces en ident un código local (PPIT figura como «16A»), y los
    METAR llegan con el oficial. Si dos filas compiten por un código, gana el oficial.
    """
    df = df[df["type"].isin(["large_airport", "medium_airport", "small_airport"])].copy()
    ident = df["ident"].fillna("").astype(str).str.strip()
    oficial = (
        df["icao_code"].fillna("").astype(str).str.strip()
        if "icao_code" in df.columns else pd.Series("", index=df.index)
    )
    es_oficial = oficial.str.fullmatch(r"[A-Z]{4}")
    df["ident"] = oficial.where(es_oficial, ident)
    df["_orden"] = (~es_oficial).astype(int)
    df = (
        df[df["ident"].str.fullmatch(r"[A-Z]{4}")]
        .sort_values("_orden", kind="stable")
        .drop_duplicates("ident")
        .sort_index()
        .rename(columns={"iso_country": "country"})
    )
    for columna in ("municipality", "type"):
        if columna not in df.columns:
            df[columna] = ""
    return df[["ident", "name", "latitude_deg", "longitude_deg", "country", "municipality", "type"]]


@st.cache_resource
def asegurar_base_datos():
    df_existente = None
    if os.path.exists(RUTA_AEROPUERTOS):
        try:
            # keep_default_na=False: sin él, pandas lee «NA» (Namibia) como vacío.
            df_existente = pd.read_csv(RUTA_AEROPUERTOS, keep_default_na=False)
            if not {"ident", "country", "municipality", "type"}.issubset(df_existente.columns):
                df_existente = None
        except Exception:
            df_existente = None
    # Los catálogos hasta la v2.66 no tienen ninguna fila con país NA: así se
    # reconocen y se actualizan una sola vez.
    if (
        df_existente is not None
        and len(df_existente) >= 12000
        and df_existente["country"].eq("NA").any()
    ):
        return

    try:
        response = requests.get(URL_AEROPUERTOS, timeout=20)
        response.raise_for_status()
        df_final = preparar_catalogo_aeropuertos(
            pd.read_csv(io.StringIO(response.text), keep_default_na=False)
        )
        if df_existente is not None:
            # Conserva las estaciones que solo estaban en el archivo local.
            solo_locales = df_existente[~df_existente["ident"].isin(df_final["ident"])]
            df_final = pd.concat([df_final, solo_locales], ignore_index=True)
        # Escritura en dos pasos: un corte a medias no deja un catálogo roto.
        ruta_temporal = RUTA_AEROPUERTOS + ".tmp"
        df_final.to_csv(ruta_temporal, index=False, encoding="utf-8")
        if os.path.exists(RUTA_AEROPUERTOS):
            os.replace(RUTA_AEROPUERTOS, "aeropuertos_mundo_anterior.csv")
        os.replace(ruta_temporal, RUTA_AEROPUERTOS)
    except Exception as e:
        if df_existente is None:
            st.error(f"No se pudo descargar el catálogo de aeropuertos. ({e})")
        else:
            st.warning(f"Catálogo sin actualizar: se usa el anterior ({e})")


@st.cache_data
def cargar_aeropuertos_mundo():
    if os.path.exists("aeropuertos_mundo.csv"):
        try:
            df = pd.read_csv("aeropuertos_mundo.csv", keep_default_na=False)
            for columna in ("municipality", "type"):
                if columna not in df.columns:
                    df[columna] = ""
            return df
        except Exception:
            return None
    return None


@st.cache_data(show_spinner=False)
def prioridades_aeropuertos():
    """Los grandes se conservan primero cuando no hay sitio para todos."""
    catalogo = cargar_aeropuertos_mundo()
    if catalogo is None:
        return {}
    pesos = {"large_airport": 900, "medium_airport": 400, "small_airport": 50}
    return dict(zip(catalogo["ident"], catalogo["type"].map(pesos).fillna(0)))


def limpiar_catalogo(df_mundo):
    """Descarta filas sin código OACI de cuatro letras o sin coordenadas válidas."""
    df_filtrado = df_mundo.copy()
    df_filtrado["ident"] = df_filtrado["ident"].astype(str).str.strip().str.upper()
    df_filtrado["country"] = df_filtrado["country"].astype(str).str.strip().str.upper()
    df_filtrado["latitude_deg"] = pd.to_numeric(df_filtrado["latitude_deg"], errors="coerce")
    df_filtrado["longitude_deg"] = pd.to_numeric(df_filtrado["longitude_deg"], errors="coerce")
    df_filtrado = df_filtrado[
        df_filtrado["ident"].str.fullmatch(r"[A-Z]{4}", na=False)
        & df_filtrado["latitude_deg"].between(-90, 90)
        & df_filtrado["longitude_deg"].between(-180, 180)
    ].drop_duplicates(subset=["ident"]).copy()
    return df_filtrado


def crear_indice_aeropuertos(df_filtrado):
    """{OACI: {nombre, lat, lon, pais}} para consultas rápidas."""
    return {
        row["ident"]: {
            "nombre": row["name"],
            "lat": row["latitude_deg"],
            "lon": row["longitude_deg"],
            "pais": row["country"]
        }
        for _, row in df_filtrado.iterrows()
    }
