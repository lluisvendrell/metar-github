# METAR Global en Streamlit Community Cloud

- `streamlit_app.py`: arranque. Lanza el recopilador, espera a los primeros METAR y abre el visor.
- `visor_metar_radar_svg_v3_06.py` y `visor_metar/`: el visor v3.06, sin cambios (se añade `nube.py`).
- `recopilador_metar_global_v4_38.py`: el recopilador v4.38, sin cambios.
- `.streamlit/config.toml`: compresión de los datos que viajan al navegador.

La base `metar_datos/` se crea sola y no se sube a GitHub.

Para actualizar, sube los archivos nuevos encima. Se usa siempre el número de versión más alto.
Si cambia el recopilador, reinicia la app («Reboot app») para que empiece a usarse.
