"""Resaltado temporal del país o la estación elegidos."""

import json

import streamlit as st
import streamlit.components.v1 as components

from .encuadre import cargar_contornos


def crear_html_contorno(iso3, vista, nonce):
    """Entrega el contorno a web/contorno.js, que vive en el HUD y lo dibuja sobre el mapa."""
    contorno = cargar_contornos().get(iso3)
    if not contorno:
        return None
    datos = json.dumps(
        {"id": str(nonce), "vista": vista, **{k: contorno[k] for k in ("x", "y", "u", "d")}},
        separators=(",", ":"),
    )
    return f"""<!doctype html><html><body><script>
(function(){{
  const datos = {datos};
  let intentos = 0;
  (function entregar() {{
    if (window.parent.metarContorno) window.parent.metarContorno(datos);
    else if (++intentos < 100) setTimeout(entregar, 50);
  }})();
}})();
</script></body></html>"""


def crear_html_animacion_estacion(desvio, nonce):
    """Dibuja un círculo rojo pulsante sobre la estación y lo elimina al terminar.

    desvio: píxeles (derecha, abajo) de la estación respecto al centro del mapa.
    """
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
html,body{{margin:0;padding:0;width:1px;height:1px;overflow:hidden;background:transparent;}}
</style></head><body><script>
(function(){{
  // Elección {int(nonce)}: distingue dos búsquedas seguidas de la misma estación.
  const padre = window.parent;
  let intentos = 0;
  function dibujar() {{
    try {{
      const doc = padre.document;
      const chart = doc.querySelector('[data-testid="stDeckGlJsonChart"]') ||
                    doc.querySelector('canvas')?.parentElement;
      if (!chart) {{ if (++intentos < 30) setTimeout(dibujar, 100); return; }}
      const rect = chart.getBoundingClientRect();
      if (rect.width < 10 || rect.height < 10) {{
        if (++intentos < 30) setTimeout(dibujar, 100);
        return;
      }}
      // La estación queda en el centro de la parte que no tapan los paneles.
      const x = rect.width / 2 + ({float(desvio[0])});
      const y = rect.height / 2 + ({float(desvio[1])});
      const ns = "http://www.w3.org/2000/svg";
      const svg = doc.createElementNS(ns, "svg");
      svg.setAttribute("viewBox", `0 0 ${{rect.width}} ${{rect.height}}`);
      Object.assign(svg.style, {{
        position:"fixed",left:rect.left+"px",top:rect.top+"px",
        width:rect.width+"px",height:rect.height+"px",
        pointerEvents:"none",zIndex:"1000000",overflow:"hidden"
      }});
      const estilo = doc.createElementNS(ns, "style");
      estilo.textContent = `
        @keyframes metarStationPulse {{
          0% {{ opacity:0; transform:scale(.35); }}
          12% {{ opacity:1; transform:scale(1); }}
          42% {{ opacity:.2; transform:scale(1.8); }}
          58% {{ opacity:.95; transform:scale(1); }}
          100% {{ opacity:0; transform:scale(2.2); }}
        }}
        .metar-station-ring {{
          fill:rgba(255,35,35,.12);stroke:#ff2525;stroke-width:3;
          transform-box:fill-box;transform-origin:center;
          filter:drop-shadow(0 0 5px rgba(255,0,0,.8));
          animation:metarStationPulse 2450ms ease-out forwards;
        }}
        .metar-station-core {{
          fill:#ff2525;stroke:#fff;stroke-width:1.5;
          transform-box:fill-box;transform-origin:center;
          filter:drop-shadow(0 0 5px rgba(255,0,0,.9));
          animation:metarStationPulse 2450ms ease-out forwards;
        }}`;
      svg.appendChild(estilo);
      const aro = doc.createElementNS(ns,"circle");
      aro.setAttribute("cx",x); aro.setAttribute("cy",y); aro.setAttribute("r","10");
      aro.setAttribute("class","metar-station-ring");
      const punto = doc.createElementNS(ns,"circle");
      punto.setAttribute("cx",x); punto.setAttribute("cy",y); punto.setAttribute("r","5");
      punto.setAttribute("class","metar-station-core");
      svg.appendChild(aro); svg.appendChild(punto);
      const previo = doc.getElementById("metar-estacion-animada");
      if (previo) previo.remove();
      svg.id = "metar-estacion-animada";
      doc.body.appendChild(svg);
      setTimeout(() => {{ if (svg.isConnected) svg.remove(); }}, 2650);
    }} catch(e) {{ console.warn("No se pudo dibujar el marcador de estación:",e); }}
  }}
  dibujar();
}})();
</script></body></html>"""


def mostrar_animacion_pendiente():
    """Resalta el país o la estación recién elegidos, sin esperar a que se lean los METAR.

    El HTML solo cambia al elegir otro destino: Streamlit no repite la animación en los demás casos.
    """
    estado = st.session_state
    html = None
    if estado.get("animacion_estacion_ts"):
        html = crear_html_animacion_estacion(
            estado.get("animacion_estacion_desvio", (0, 0)), estado["animacion_estacion_ts"]
        )
    elif estado.get("animacion_contorno_pais_ts"):
        html = crear_html_contorno(
            estado.get("busqueda_iso3_activo"),
            [estado["lat_centro"], estado["lon_centro"], estado["zoom_mapa"]],
            estado["animacion_contorno_pais_ts"],
        )
    hueco = st.empty()
    if html:
        with hueco:
            components.html(html, height=1, width=1, scrolling=False)
