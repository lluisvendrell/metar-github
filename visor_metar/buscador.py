"""Buscador global: regiones, países, ciudades, aeropuertos y códigos OACI."""

import difflib
import re
import time
import unicodedata

import pandas as pd
import streamlit as st
from streamlit.errors import StreamlitAPIException

from .encuadre import acercar_a_punto, centrar_en_area


def repetir_fragmento():
    """Vuelve a empezar con el destino ya elegido, sin ejecutar otra vez todo el programa."""
    try:
        st.rerun(scope="fragment")
    except StreamlitAPIException:
        st.rerun()  # el clic coincidió con una recarga completa


def reabrir_opciones_busqueda_mapa():
    # Al modificar la consulta, volver a mostrar las sugerencias.
    st.session_state["_busqueda_mapa_opciones_ocultas"] = False


def normalizar_busqueda_mapa(valor):
    valor = unicodedata.normalize("NFKD", str(valor or ""))
    valor = "".join(
        caracter for caracter in valor
        if not unicodedata.combining(caracter)
    )
    return re.sub(r"\s+", " ", valor.casefold()).strip()


def similitud_busqueda_aproximada(consulta, candidato):
    """Compara texto normalizado y también palabras sin importar el orden."""
    consulta = normalizar_busqueda_mapa(consulta)
    candidato = normalizar_busqueda_mapa(candidato)
    if not consulta or not candidato:
        return 0.0
    directa = difflib.SequenceMatcher(None, consulta, candidato).ratio()
    palabras_consulta = " ".join(sorted(consulta.split()))
    palabras_candidato = " ".join(sorted(candidato.split()))
    reordenada = difflib.SequenceMatcher(
        None, palabras_consulta, palabras_candidato
    ).ratio()
    return max(directa, reordenada)


def etiqueta_boton(texto):
    """Los botones interpretan Markdown: un nombre con * o [ no debe cambiar de aspecto."""
    return re.sub(r"([\\`*_\[\]$~:#])", r"\\\1", texto)


def titulo_resultados(titulo, resultados):
    """Si nada coincide exactamente, se avisa de que son nombres parecidos."""
    return f"{titulo} parecidos" if resultados[0]["aproximada"] else titulo


def mostrar_buscador(df_mundo, paises_dict, codigos_iso3_paises):
    """Tarjeta «Buscar en el mapa» del panel lateral."""
    # --- BUSCADOR INTELIGENTE: RESULTADOS AGRUPADOS ---
    # La limpieza se aplica antes de crear el widget para respetar
    # las reglas de estado de Streamlit (no modificarlo después).
    if st.session_state.pop("_limpiar_busqueda_mapa_pendiente", False):
        st.session_state["busqueda_general_mapa"] = ""
        st.session_state["_busqueda_mapa_opciones_ocultas"] = False

    with st.sidebar.container(key="seccion_buscador"):
        texto_busqueda_mapa = st.text_input(
            "Buscar en el mapa",
            key="busqueda_general_mapa",
            placeholder="País, ciudad u OACI…",
            label_visibility="collapsed",
            on_change=reabrir_opciones_busqueda_mapa,
        ).strip()


        consulta_mapa = normalizar_busqueda_mapa(texto_busqueda_mapa)
        resultados_areas = []
        resultados_estaciones = []

        # No recalcular coincidencias durante los reruns provocados
        # por la navegación temporal o el cambio de variable. La búsqueda
        # solo está activa mientras el campo contiene una consulta visible.
        busqueda_activa = bool(consulta_mapa) and not st.session_state.get(
            "_busqueda_mapa_opciones_ocultas", False
        )
        if busqueda_activa:
            # Regiones y países del catálogo geográfico existente.
            for etiqueta_area in paises_dict:
                if consulta_mapa in normalizar_busqueda_mapa(etiqueta_area):
                    tipo_area = (
                        "REGIÓN"
                        if etiqueta_area.startswith(("🌍", "🌐"))
                        else "PAÍS"
                    )
                    resultados_areas.append({
                        "etiqueta": etiqueta_area,
                        "tipo": "area",
                        "valor": etiqueta_area,
                        "categoria": tipo_area,
                        "aproximada": False,
                    })

            # Si no hay coincidencia literal en áreas, probar similitud
            # ortográfica (p. ej. «Islas Canorias» -> «Islas Canarias»).
            if not resultados_areas and len(consulta_mapa) >= 4:
                candidatas_areas = []
                for etiqueta_area in paises_dict:
                    # Las etiquetas llevan una bandera/emblema al principio
                    # (p. ej. «🇩🇪 Alemania»). Para la similitud se compara
                    # solo el nombre, sin ese prefijo visual.
                    nombre_area_limpio = etiqueta_area.split(" ", 1)[-1]
                    puntuacion = similitud_busqueda_aproximada(
                        consulta_mapa, nombre_area_limpio
                    )
                    # Umbral menos restrictivo para admitir erratas cortas
                    # como «alemanio» -> «Alemania».
                    umbral_area = 0.82 if len(consulta_mapa) >= 8 else 0.80
                    if puntuacion >= umbral_area:
                        candidatas_areas.append((puntuacion, etiqueta_area))
                candidatas_areas.sort(key=lambda item: item[0], reverse=True)
                for puntuacion, etiqueta_area in candidatas_areas[:5]:
                    tipo_area = (
                        "REGIÓN"
                        if etiqueta_area.startswith(("🌍", "🌐"))
                        else "PAÍS"
                    )
                    resultados_areas.append({
                        "etiqueta": etiqueta_area,
                        "tipo": "area",
                        "valor": etiqueta_area,
                        "categoria": tipo_area,
                        "aproximada": True,
                        "puntuacion": puntuacion,
                    })

            # Estaciones/aeropuertos: búsqueda simultánea por código,
            # nombre y municipio, tolerante a mayúsculas y acentos.
            # Reutilizar el catálogo durante las pulsaciones: no copiar ni
            # normalizar miles de filas en cada rerun de Streamlit.
            df_catalogo_busqueda = df_mundo if df_mundo is not None else pd.DataFrame()
            if not df_catalogo_busqueda.empty:
                columnas_necesarias = (
                    "ident", "name", "municipality", "country",
                    "latitude_deg", "longitude_deg",
                )
                for col_estacion in columnas_necesarias:
                    if col_estacion not in df_catalogo_busqueda.columns:
                        # No modificar el DataFrame original.
                        df_catalogo_busqueda = df_catalogo_busqueda.assign(
                            **{col_estacion: ""}
                        )

                clave_cache_busqueda = (
                    "catalogo_busqueda_normalizado",
                    id(df_catalogo_busqueda),
                    len(df_catalogo_busqueda),
                    tuple(df_catalogo_busqueda.columns),
                )
                cache_preparado = st.session_state.get("_cache_busqueda_estaciones")
                if not cache_preparado or cache_preparado[0] != clave_cache_busqueda:
                    # Normalización vectorizada una sola vez por catálogo.
                    campos_normalizados = {}
                    for col in ("ident", "name", "municipality"):
                        serie = (
                            df_catalogo_busqueda[col]
                            .fillna("")
                            .astype(str)
                            .str.normalize("NFKD")
                            .str.encode("ascii", "ignore")
                            .str.decode("ascii")
                            .str.casefold()
                            .str.replace(r"\s+", " ", regex=True)
                            .str.strip()
                        )
                        campos_normalizados[col] = serie
                    st.session_state["_cache_busqueda_estaciones"] = (
                        clave_cache_busqueda,
                        campos_normalizados,
                    )
                else:
                    campos_normalizados = cache_preparado[1]

                terminos_busqueda = [
                    normalizar_busqueda_mapa(t)
                    for t in texto_busqueda_mapa.split()
                    if normalizar_busqueda_mapa(t)
                ]
                mascara = pd.Series(True, index=df_catalogo_busqueda.index)
                for termino in terminos_busqueda:
                    coincide = pd.Series(False, index=df_catalogo_busqueda.index)
                    for col in ("ident", "name", "municipality"):
                        coincide |= campos_normalizados[col].str.contains(
                            re.escape(termino), regex=True, na=False
                        )
                    mascara &= coincide

                indices_coincidencia = df_catalogo_busqueda.index[mascara]
                if len(indices_coincidencia):
                    ids_norm = campos_normalizados["ident"].loc[indices_coincidencia]
                    nombres_norm = campos_normalizados["name"].loc[indices_coincidencia]
                    municipios_norm = campos_normalizados["municipality"].loc[indices_coincidencia]

                    # Ranking vectorizado, evitando DataFrame.apply por fila.
                    orden = pd.Series(5, index=indices_coincidencia, dtype="int8")
                    orden.loc[municipios_norm.str.startswith(consulta_mapa)] = 3
                    orden.loc[nombres_norm.str.startswith(consulta_mapa)] = 4
                    orden.loc[nombres_norm.eq(consulta_mapa)] = 2
                    orden.loc[municipios_norm.eq(consulta_mapa)] = 1
                    orden.loc[ids_norm.eq(consulta_mapa)] = 0

                    indices_ordenados = (
                        pd.DataFrame({
                            "_orden": orden,
                            "_nombre": df_catalogo_busqueda.loc[
                                indices_coincidencia, "name"
                            ].fillna("").astype(str),
                        })
                        .sort_values(["_orden", "_nombre"], kind="stable")
                        .head(12)
                        .index
                    )
                    for idx in indices_ordenados:
                        fila = df_catalogo_busqueda.loc[idx]
                        ident = str(fila.get("ident", "")).strip().upper()
                        nombre = str(fila.get("name", "")).strip()
                        ciudad = str(fila.get("municipality", "")).strip()
                        pais = str(fila.get("country", "")).strip().upper()
                        etiqueta = " · ".join(
                            parte for parte in (ident, nombre, ciudad, pais) if parte
                        )
                        resultados_estaciones.append({
                            "etiqueta": etiqueta or ident or nombre,
                            "tipo": "estacion",
                            "valor": ident,
                            "aproximada": False,
                        })

                # Segundo nivel aproximado para nombres/códigos de estación.
                # Solo se ejecuta cuando la búsqueda literal no devuelve nada,
                # y con consultas de al menos cuatro caracteres.
                if not resultados_estaciones and len(consulta_mapa) >= 5:
                    # Tercer nivel: similitud ortográfica solo sobre un grupo
                    # reducido de candidatos plausibles. Evita comparar cada
                    # estación del catálogo con SequenceMatcher en cada tecla.
                    umbral_aprox = 0.80 if len(consulta_mapa) < 8 else 0.82
                    tokens_consulta = consulta_mapa.split()
                    primeras_letras = {t[0] for t in tokens_consulta if len(t) >= 3}
                    candidatos_reducidos = set()
                    for col in ("name", "municipality", "ident"):
                        serie = campos_normalizados[col].dropna()
                        mascara_candidatos = serie.map(
                            lambda valor: bool(valor) and any(
                                token and token[0] in primeras_letras
                                for token in str(valor).split()
                            )
                        )
                        candidatos_reducidos.update(
                            serie[mascara_candidatos].unique().tolist()
                        )

                    mejores = []
                    with st.spinner("Buscando…"):
                        for candidato in candidatos_reducidos:
                            puntuacion = similitud_busqueda_aproximada(
                                consulta_mapa, candidato
                            )
                            if puntuacion >= umbral_aprox:
                                mejores.append((puntuacion, candidato))

                    mejores.sort(key=lambda item: item[0], reverse=True)
                    indices_aprox = []
                    vistos_aprox = set()
                    for puntuacion, candidato in mejores[:20]:
                        for col in ("ident", "name", "municipality"):
                            filas_candidatas = df_catalogo_busqueda.index[
                                campos_normalizados[col].eq(candidato)
                            ]
                            for idx_aprox in filas_candidatas:
                                ident_aprox = str(
                                    df_catalogo_busqueda.at[idx_aprox, "ident"]
                                ).strip().upper()
                                if ident_aprox and ident_aprox not in vistos_aprox:
                                    vistos_aprox.add(ident_aprox)
                                    indices_aprox.append((puntuacion, idx_aprox))
                        if len(indices_aprox) >= 12:
                            break

                    for puntuacion, idx in sorted(
                        indices_aprox, key=lambda item: item[0], reverse=True
                    )[:8]:
                        fila = df_catalogo_busqueda.loc[idx]
                        ident = str(fila.get("ident", "")).strip().upper()
                        nombre = str(fila.get("name", "")).strip()
                        ciudad = str(fila.get("municipality", "")).strip()
                        pais = str(fila.get("country", "")).strip().upper()
                        etiqueta = " · ".join(
                            parte for parte in (ident, nombre, ciudad, pais) if parte
                        )
                        resultados_estaciones.append({
                            "etiqueta": etiqueta or ident or nombre,
                            "tipo": "estacion",
                            "valor": ident,
                            "aproximada": True,
                            "puntuacion": puntuacion,
                        })

        def ir_a_resultado_busqueda(resultado):
            # Tras pulsar «Ir», limpiar la consulta en el siguiente ciclo
            # (antes de recrear el widget) y dejar de ejecutar el fuzzy search.
            st.session_state["_limpiar_busqueda_mapa_pendiente"] = True
            st.session_state["_busqueda_mapa_opciones_ocultas"] = True
            if resultado["tipo"] == "area":
                centrar_en_area(resultado["valor"], paises_dict, codigos_iso3_paises)
                repetir_fragmento()
            elif resultado["tipo"] == "estacion":
                ident_elegido = resultado["valor"]
                coincidencia_estacion = df_catalogo_busqueda[
                    df_catalogo_busqueda["ident"].astype(str).str.upper()
                    == str(ident_elegido).upper()
                ]
                if not coincidencia_estacion.empty:
                    fila_elegida = coincidencia_estacion.iloc[0]
                    lat_estacion = float(fila_elegida["latitude_deg"])
                    lon_estacion = float(fila_elegida["longitude_deg"])
                    st.session_state["animacion_estacion_desvio"] = acercar_a_punto(
                        lat_estacion, lon_estacion, 8.5
                    )
                    st.session_state["aeropuerto_seleccionado"] = ident_elegido
                    st.session_state["animacion_estacion_ts"] = time.time_ns()
                    st.session_state["animacion_contorno_pais_ts"] = None
                    st.session_state["busqueda_iso3_activo"] = None
                    repetir_fragmento()

        if consulta_mapa and not st.session_state.get("_busqueda_mapa_opciones_ocultas", False):
            # Ordenar las áreas para que las coincidencias que empiezan
            # por lo escrito aparezcan antes que las coincidencias parciales.
            resultados_areas.sort(
                key=lambda r: (
                    0 if not r.get("aproximada") else 1,
                    -r.get("puntuacion", 1.0),
                    0 if normalizar_busqueda_mapa(r["valor"]).lstrip("🌍🌐 ").startswith(consulta_mapa) else 1,
                    normalizar_busqueda_mapa(r["valor"]),
                )
            )

            if resultados_areas:
                st.markdown(
                    f'<div class="metar-seccion">{titulo_resultados("Países y regiones", resultados_areas)}</div>',
                    unsafe_allow_html=True,
                )
                for indice, resultado in enumerate(resultados_areas[:8]):
                    if st.button(
                        etiqueta_boton(resultado["etiqueta"]), key=f"ir_area_busqueda_{indice}", width="stretch"
                    ):
                        ir_a_resultado_busqueda(resultado)

            if resultados_estaciones:
                st.markdown(
                    f'<div class="metar-seccion">{titulo_resultados("Aeropuertos", resultados_estaciones)}</div>',
                    unsafe_allow_html=True,
                )
                for indice, resultado in enumerate(resultados_estaciones[:8]):
                    if st.button(
                        etiqueta_boton(resultado["etiqueta"]), key=f"ir_estacion_busqueda_{indice}", width="stretch"
                    ):
                        ir_a_resultado_busqueda(resultado)

            if not resultados_areas and not resultados_estaciones:
                st.markdown(
                    '<div class="metar-leyenda-nota">'
                    'Sin resultados</div>',
                    unsafe_allow_html=True,
                )
            elif max(len(resultados_areas), len(resultados_estaciones)) > 8:
                st.caption("Hay más: sigue escribiendo")
