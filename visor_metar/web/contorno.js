  // Contorno rojo del país elegido.
  //
  // Python envía el camino ya simplificado (web/contornos.json) nada más elegir el país, sin
  // esperar a los METAR. Aquí se coloca sobre el mapa y lo sigue si se arrastra o se acerca.
  // Es un solo dibujo y solo se anima su opacidad: así el navegador no lo repinta en cada
  // fotograma. No añadir filtros (sombras) ni un elemento por isla: eso lo hacía ir a tirones.
  function crearContorno(ventana, buscarDeck) {
    const doc = ventana.document;
    const NS = "http://www.w3.org/2000/svg";
    const DURACION_MS = 2000;
    const ESPERA_VISTA_MS = 3000;
    const ID = "metar-contorno-animado";

    const mercatorX = (lon) => (lon + 180) / 360;
    const mercatorY = (lat) => {
      const r = lat * Math.PI / 180;
      return (1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2;
    };

    function crearSvg(d) {
      const svg = doc.createElementNS(NS, "svg");
      svg.id = ID;
      svg.setAttribute("aria-hidden", "true");
      Object.assign(svg.style, {
        position: "fixed", overflow: "hidden", zIndex: "9000", opacity: "0", willChange: "opacity"
      });
      // Es decorativo: nunca debe quedarse con los clics.
      svg.style.setProperty("pointer-events", "none", "important");
      const grupo = doc.createElementNS(NS, "g");
      for (const [grosor, opacidad] of [["7", "0.28"], ["2.2", "1"]]) {
        const trazo = doc.createElementNS(NS, "path");
        for (const [nombre, valor] of Object.entries({
          d, fill: "none", stroke: "#ff3030", "stroke-width": grosor, "stroke-opacity": opacidad,
          "stroke-linejoin": "round", "vector-effect": "non-scaling-stroke"
        })) trazo.setAttribute(nombre, valor);
        grupo.appendChild(trazo);
      }
      svg.appendChild(grupo);
      return svg;
    }

    // datos: {x, y, u, d} en coordenadas del plano mundial, vista: [lat, lon, zoom], id
    return function dibujar(datos) {
      if (!datos || datos.id === ventana.metarContornoId) return;
      const mio = ventana.metarContornoId = datos.id;
      const previo = doc.getElementById(ID);
      if (previo) previo.remove();
      const [lat, lon, zoom] = datos.vista;
      const desde = ventana.performance.now();
      let deck = null;
      let buscado = 0;
      let svg = null;
      let colocado = "";
      let fin = Infinity;

      function paso() {
        const ahora = ventana.performance.now();
        if (mio !== ventana.metarContornoId || ahora > fin) {
          if (svg) svg.remove();
          return;
        }
        ventana.requestAnimationFrame(paso);
        if ((!deck || !deck.layerManager || !deck.canvas || !deck.canvas.isConnected) && ahora - buscado > 60) {
          buscado = ahora;
          deck = buscarDeck();
        }
        const vista = deck && deck.layerManager && deck.getViewports()[0];
        if (!vista) return;
        if (!svg) {
          // El mapa aún está en el país anterior: se espera a que el nuevo entre en pantalla.
          const mundo = 512 * Math.pow(2, zoom);
          const llegado = Math.abs(vista.zoom - zoom) < 0.02
            && Math.abs(mercatorX(vista.longitude) - mercatorX(lon)) * mundo < vista.width / 2
            && Math.abs(mercatorY(vista.latitude) - mercatorY(lat)) * mundo < vista.height / 2;
          if (!llegado && ahora - desde < ESPERA_VISTA_MS) return;
          svg = crearSvg(datos.d);
        }
        const caja = deck.canvas.getBoundingClientRect();
        const firma = [vista.longitude, vista.latitude, vista.zoom, caja.left, caja.top, caja.width, caja.height].join();
        if (firma !== colocado) {
          colocado = firma;
          const mundo = 512 * Math.pow(2, vista.zoom);
          const cx = mercatorX(vista.longitude);
          const vuelta = Math.round(cx - mercatorX(lon));
          const tx = (datos.x + vuelta - cx) * mundo + caja.width / 2;
          const ty = (datos.y - mercatorY(vista.latitude)) * mundo + caja.height / 2;
          Object.assign(svg.style, {
            left: `${caja.left}px`, top: `${caja.top}px`, width: `${caja.width}px`, height: `${caja.height}px`
          });
          svg.firstChild.setAttribute("transform", `translate(${tx} ${ty}) scale(${datos.u * mundo})`);
        }
        if (fin === Infinity) {
          fin = ahora + DURACION_MS;
          doc.body.appendChild(svg);
          svg.animate(
            [{ opacity: 0 }, { opacity: 0.95, offset: 0.06 }, { opacity: 0.95, offset: 0.25 }, { opacity: 0.3, offset: 0.45 },
              { opacity: 0.9, offset: 0.62 }, { opacity: 0.9, offset: 0.75 }, { opacity: 0 }],
            { duration: DURACION_MS, easing: "linear", fill: "forwards" }
          );
        }
      }
      paso();
    };
  }
