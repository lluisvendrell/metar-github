  // Mapa rápido: estaciones y rayos dibujados en el navegador con los archivos de paquetes.py.
  //
  // Python manda las capas vacías; aquí se rellenan con la hora y la variable elegidas en la
  // barra, sin esperar su respuesta. Los rayos, igual. Radar y satélite siguen como estaban.
  // Si este navegador no puede con los archivos, se avisa a Python (renunciar), que dibuja como antes.
  function crearEstaciones(ventana, bucle, renunciar) {
    const MAX_GUARDADOS = 60;
    const MAX_TARJETAS = 5;         // las de una hora pesan mucho más que lo demás
    const ESPERA_VIEJA_MS = 1500;   // una hora no se queda en pantalla con el letrero de otra
    const MAX_CELDAS_PREVIAS = 6;
    const VACIO = [];
    let config = null, lista = null, catalogo = null, dibujos = {}, porHora = new Map();
    let pedido = { t: 0, variable: "Símbolos", etiquetas: false };
    let visto = null;               // {t, variable, archivo, filas, tarjetas}
    let turno = 0, relojViejo = 0, relojVecinas = 0;
    const guardados = new Map();    // archivo -> Promise(datos)
    const listos = new Map();       // archivo -> datos

    async function bajar(archivo) {
      const r = await ventana.fetch(config.carpeta + archivo);
      if (!r.ok) throw new Error(`${archivo}: ${r.status}`);
      return new ventana.Response(r.body.pipeThrough(new ventana.DecompressionStream("gzip"))).json();
    }
    function pedir(archivo) {
      if (guardados.has(archivo)) {
        const p = guardados.get(archivo);
        guardados.delete(archivo); guardados.set(archivo, p);  // el más usado, al final
        return p;
      }
      const p = bajar(archivo).then((d) => { listos.set(archivo, d); return d; })
        .catch((e) => { guardados.delete(archivo); throw e; });
      guardados.set(archivo, p);
      const tarjetas = [...guardados.keys()].filter((a) => a.startsWith("k_"));
      if (tarjetas.length > MAX_TARJETAS) { guardados.delete(tarjetas[0]); listos.delete(tarjetas[0]); }
      while (guardados.size > MAX_GUARDADOS) {
        const viejo = guardados.keys().next().value;
        guardados.delete(viejo); listos.delete(viejo);
      }
      return p;
    }

    let fallos = 0;
    async function configurar(nueva) {
      if (!nueva) {                 // Python vuelve a mandar las estaciones
        config = lista = visto = null;
        ventana.clearTimeout(relojViejo);
        relojViejo = 0;
        return;
      }
      if (!ventana.DecompressionStream) return renunciarUnaVez();
      const cambia = !config || nueva.lista !== config.lista;
      const tarjetas = !config || nueva.tarjetas !== config.tarjetas;
      config = nueva;
      if (cambia) await leerLista(nueva);
      else if (tarjetas) actualizar();
    }
    async function leerLista(nueva) {
      try {
        // Todo a la vez: cada espera encadenada es un viaje más hasta el servidor.
        if (nueva.primera) pedir(nueva.primera).catch(() => {});
        const [l, c, i] = await Promise.all([
          bajar(nueva.lista),
          catalogo && catalogo.archivo === nueva.estaciones ? catalogo : bajar(nueva.estaciones),
          dibujos.archivo === nueva.iconos ? dibujos : bajar(nueva.iconos)
        ]);
        if (!config || config.lista !== nueva.lista) return;
        catalogo = c;
        catalogo.archivo = nueva.estaciones;
        if (i !== dibujos) {
          dibujos = Object.fromEntries(Object.entries(i).map(([url, svg]) =>
            [url, `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`]));
          dibujos.archivo = nueva.iconos;
        }
        lista = l;
        porHora = new Map(l.horas.map((h) => [h.t, h]));
        fallos = 0;
        actualizar();
      } catch (e) {
        console.debug("[visor METAR]", e);
        if (++fallos >= 3 && !lista) return renunciarUnaVez();
        ventana.setTimeout(() => { if (config && config.lista === nueva.lista) leerLista(nueva); }, 1500 * fallos);
      }
    }
    let renunciado = false;
    function renunciarUnaVez() {
      if (!renunciado) renunciar();
      renunciado = true;
    }

    // ---- Filas que dibuja Deck.gl ----
    function crearFilas(d, variable, archivoTarjetas) {
      const de = (tabla, i) => tabla[0][tabla[1][i]];
      const iconos = d.i && d.i[0].map((url) => ({ id: url, url: dibujos[url] || url, width: 100, height: 100, anchorY: 50 }));
      return d.e.map((e, i) => {
        const fila = {
          p: [catalogo.lon[e], catalogo.lat[e]], d: d.d, i,
          // Deck.gl busca aquí los {campos} de la tarjeta, solo al pasar el cursor.
          get properties() { return camposTarjeta(e, d.f[i], variable, archivoTarjetas); }
        };
        if (iconos) fila.icono = iconos[d.i[1][i]];
        else { fila.c = de(d.c, i); fila.t = de(d.t, i); }
        if (d.vel) {
          fila.calma = d.vel[i] === 0;
          fila.dir = d.dir[i];
          fila.largo = 35000 + 500 * Math.min(50, d.vel[i]);
        }
        return fila;
      });
    }

    const SIN_CURVA = {
      spark_rango: "", spark_poly_pts: "", spark_area_pts: "", spark_stroke: "#FBBF24", spark_fill: "none",
      spark_ultimo_x: 0, spark_ultimo_y: 0, spark_cursor_x: 0, spark_cursor_y: 0, spark_cursor_display: "none",
      spark_svg_display: "none", spark_vacio_display: "block", spark_y_max: "—", spark_y_mid: "—", spark_y_min: "—",
      spark_plot_x0: "43", spark_y_label_x: "39", spark_grid_x1: "101.5", spark_grid_x2: "160",
      spark_grid_x3: "218.5", spark_grid_x4: "277"
    };
    function camposCurva(e, variable) {
      const serie = variable === "Símbolos" ? "Temperatura" : variable;
      const nombre = serie === "Temp 24h" ? "Temperatura" : serie;
      const titulo = `${nombre}${serie === "Presión" ? " (hPa)" : ""} · 36 h`;
      const vacia = (texto) => ({ ...SIN_CURVA, spark_titulo: titulo, spark_vacio_texto: texto });
      const archivo = (lista.curvas[serie] || {})[catalogo.celda[e]];
      if (!archivo) return vacia("Sin datos suficientes");
      const datos = listos.get(archivo);
      if (!datos) { pedir(archivo).catch(() => {}); return vacia("Cargando…"); }
      const est = datos.est[catalogo.oaci[e]];
      if (!est || (est[3] && variable !== "Símbolos")) return vacia("Sin datos suficientes");
      const [valores, x0, [min, max], , puntos] = est;
      const campos = Object.fromEntries(datos.campos.map((c, i) => [c, valores[i]]));
      const pts = campos.spark_poly_pts;
      campos.spark_area_pts = `${pts.split(",", 1)[0]},36.0 ${pts} ${campos.spark_ultimo_x},36.0`;
      const t = Math.min(visto.t, datos.ahora);
      const visible = t >= datos.inicio;
      const x = x0 + Math.max(0, Math.min(1, (t - datos.inicio) / 129600)) * (277 - x0);
      let v = puntos[puntos.length - 1][1];
      const k = puntos.findIndex(([f]) => f > t);
      if (k === 0) v = puntos[0][1];
      else if (k > 0) {
        const [[t0, v0], [t1, v1]] = [puntos[k - 1], puntos[k]];
        v = v0 + (v1 - v0) * ((t - t0) / (t1 - t0));
      }
      const y = 36 - Math.max(0, Math.min(1, (v - min) / (max - min))) * 32;
      return { ...campos, spark_cursor_x: x.toFixed(1), spark_cursor_y: visible ? y.toFixed(1) : 0,
        spark_cursor_display: visible ? "block" : "none" };
    }
    function camposTarjeta(e, f, variable, archivo) {
      const k = listos.get(archivo);
      if (!config.tarjetas || !k) return {};
      const campos = { oaci: catalogo.oaci[e], aeropuerto: catalogo.nombre[e] };
      for (const c in k) campos[c] = k[c][0][k[c][1][f]];
      return { ...campos, ...camposCurva(e, variable) };
    }

    // ---- Elegir qué se ve ----
    function elegir(t, variable, etiquetas) {
      if (t === pedido.t && variable === pedido.variable && etiquetas === pedido.etiquetas) return;
      pedido = { t, variable, etiquetas };
      actualizar();
    }

    function actualizar() {
      if (!lista) return;
      const mio = ++turno;
      const { t, variable } = pedido;
      const hora = porHora.get(t);
      ventana.clearTimeout(relojVecinas);
      if (visto && visto.t !== t && !relojViejo) {
        relojViejo = ventana.setTimeout(() => {
          relojViejo = 0;
          visto = { t, variable, archivo: "", tarjetas: "", filas: VACIO };
          bucle.repintar();
        }, ESPERA_VIEJA_MS);
      }
      if (!hora) return;            // la lista que la trae está en camino
      const archivo = hora.h[variable];
      if (!archivo) {               // Precipitación: los aeropuertos no la miden (catalunya.py)
        ventana.clearTimeout(relojViejo); relojViejo = 0;
        visto = { t, variable, archivo: "", tarjetas: hora.k, filas: VACIO };
        return bucle.repintar();
      }
      const poner = (d) => {
        ventana.clearTimeout(relojViejo); relojViejo = 0;
        if (!visto || visto.archivo !== archivo || visto.t !== t || visto.tarjetas !== hora.k) {
          visto = { t, variable, archivo, tarjetas: hora.k, filas: crearFilas(d, variable, hora.k) };
        }
        bucle.repintar();
        relojVecinas = ventana.setTimeout(() => preparar(t, variable), 250);
      };
      if (listos.has(archivo)) { pedir(archivo); return poner(listos.get(archivo)); }
      // Al arrastrar la barra se pasan muchas horas: solo se baja donde se para.
      ventana.setTimeout(() => {
        if (mio !== turno) return;
        pedir(archivo).then((d) => { if (mio === turno) poner(d); })
          .catch(() => ventana.setTimeout(() => { if (mio === turno) actualizar(); }, 2000));
      }, 40);
    }

    // Con el mapa ya dibujado: la tarjeta de esta hora, las horas vecinas y las otras variables.
    async function preparar(t, variable) {
      const mio = turno;
      const hora = porHora.get(t);
      const cola = [];
      if (config.tarjetas) cola.push(hora.k, ...celdasVisibles(variable));
      for (const paso of [-1, 1, -2, 2, -3]) {
        const vecina = porHora.get(t + paso * 1800);
        if (vecina) cola.push(vecina.h[variable], ...(vecina.r && Math.abs(paso) < 2 ? [vecina.r] : []));
      }
      cola.push(...Object.values(hora.h));
      if (config.tarjetas) for (const paso of [-1, 1]) if (porHora.get(t + paso * 1800)) cola.push(porHora.get(t + paso * 1800).k);
      for (const archivo of cola) {
        if (mio !== turno) return;
        const nuevo = !listos.has(archivo);
        try { await pedir(archivo); } catch (e) { return; }
        if (nuevo && archivo === hora.k && mio === turno) bucle.repintar();  // ya responde al cursor
      }
    }
    function celdasVisibles(variable) {
      const deck = bucle.buscarDeckVivo();
      const vista = deck && deck.getViewports()[0];
      if (!vista || !lista) return [];
      const [o, s, e, n] = vista.getBounds();
      const archivos = lista.curvas[variable === "Símbolos" ? "Temperatura" : variable] || {};
      const salida = [];
      for (let x = Math.floor((o + 180) / 30); x <= Math.floor((e + 180) / 30); x++) {
        for (let y = Math.max(0, Math.floor((s + 90) / 30)); y <= Math.min(5, Math.floor((n + 90) / 30)); y++) {
          const a = archivos[`${((x % 12) + 12) % 12}-${y}`];
          if (a && !salida.includes(a)) salida.push(a);
        }
      }
      return salida.length > MAX_CELDAS_PREVIAS ? [] : salida;
    }

    // ---- Capas ----
    const OSCURO = [13, 17, 23, 230], BLANCO = [245, 245, 245, 255], NADA = [0, 0, 0, 0];
    const AZUL = [70, 130, 180, 90];
    function transformar(capas) {
      if (!visto) return capas;
      const base = capas.find((c) => c && c.id === "capa-metar-circulos");
      const iconos = capas.find((c) => c && c.id === "capa-metar-iconos");
      if (!base || !iconos) return capas;
      const { variable, filas, t } = visto;
      const m = config.medidas;
      const simbolos = variable === "Símbolos", viento = variable === "Viento";
      const etiquetas = pedido.etiquetas && !simbolos;
      const n = Number(etiquetas);
      const metros = m[variable].metros;
      const iso = new Date(t * 1000).toISOString().slice(0, 19);
      const conTarjeta = config.tarjetas && listos.has(visto.tarjetas);
      const comun = { data: filas, getPosition: (f) => f.p, getFilterValue: (f) => f.d[n][f.i] };
      const disparos = { getFilterValue: n };
      return capas.flatMap((capa) => {
        if (!capa || typeof capa.id !== "string") return [capa];
        if (capa.id.startsWith("capa-rayos-")) {
          const datos = rayosDe(porHora.get(t));   // siempre los de la hora que se ve
          return [capa.clone({ data: (datos && datos[Number(capa.id.slice(11)) / 10]) || VACIO, getPosition: (f) => f.p })];
        }
        if (capa.id === "capa-viento-flechas" || capa.id === "capa-viento-calma-centro") return [];
        if (capa === base) {
          const circulo = capa.clone({
            ...comun,
            getFillColor: simbolos ? AZUL : (f) => f.c,
            getRadius: simbolos ? 500 : metros,
            radiusMinPixels: simbolos ? 0 : m[variable].radio[n], radiusMaxPixels: simbolos ? 1 : m.radioCerca,
            stroked: !simbolos,
            getLineColor: viento ? (f) => (f.calma ? BLANCO : OSCURO) : OSCURO,
            getLineWidth: viento ? (f) => (f.calma ? 2 : 1) : 1,
            autoHighlight: !simbolos, pickable: !simbolos && (!config.tarjetas || conTarjeta),
            updateTriggers: { ...disparos, get_fill_color: [variable, iso] }
          });
          if (!viento) return [circulo];
          return [iconos.clone({
            ...comun, id: "capa-viento-flechas",
            iconAtlas: m.flechaSvg, iconMapping: { flecha: { x: 0, y: 0, width: 256, height: 256, mask: true } },
            getIcon: () => "flecha", getColor: (f) => (f.dir === null ? NADA : f.c),
            getAngle: (f) => -(f.dir || 0), getSize: (f) => f.largo * 2, sizeUnits: "meters",
            sizeMinPixels: 2 * m.flecha[n], sizeMaxPixels: 2 * m.flechaCerca, billboard: false,
            visible: true, pickable: false, autoHighlight: false, updateTriggers: disparos
          }), circulo, base.clone({
            ...comun, id: "capa-viento-calma-centro",
            getFillColor: (f) => (f.calma ? BLANCO : NADA), getRadius: 1100, radiusMinPixels: 1.5, radiusMaxPixels: 3,
            stroked: false, pickable: false, autoHighlight: false, updateTriggers: disparos
          })];
        }
        if (capa.id === "capa-metar-etiquetas") return [capa.clone({
          ...comun, data: etiquetas ? filas : VACIO, visible: etiquetas, getText: (f) => f.t,
          getSize: metros * m.textoCerca / m.radioCerca, updateTriggers: disparos
        })];
        if (capa === iconos) return [capa.clone({
          ...comun, data: simbolos ? filas : VACIO, visible: simbolos, getIcon: (f) => f.icono,
          pickable: simbolos && conTarjeta, updateTriggers: { ...disparos, get_icon: [iso] }
        })];
        return [capa];
      });
    }
    // Tres tramos de 10 min; las filas se crean una vez por archivo.
    const filasRayos = new Map();
    const SATELITES = { 18: "GOES-18", 19: "GOES-19", 12: "Meteosat-12" };
    function rayosDe(hora) {
      if (!hora || !hora.r) return null;
      if (filasRayos.has(hora.r)) return filasRayos.get(hora.r);
      const d = listos.get(hora.r);
      if (!d) { pedir(hora.r).then(() => { if (visto && visto.t === hora.t) bucle.repintar(); }).catch(() => {}); return null; }
      const tramos = [[], [], []];
      d.h.forEach((hace, i) => {
        const tramo = tramos[Math.floor(hace / 600)];
        if (tramo) tramo.push({
          p: [d.x[i] / 1000, d.y[i] / 1000],
          get properties() {
            return { h: new Date((hora.t - hace) * 1000).toISOString().slice(11, 19), s: SATELITES[d.s[i]], e: "none", r: "si" };
          }
        });
      });
      filasRayos.set(hora.r, tramos);
      if (filasRayos.size > 12) filasRayos.delete(filasRayos.keys().next().value);
      return tramos;
    }
    bucle.conCapas(transformar);

    let vistaCurvas = "";
    return {
      configurar, elegir,
      activo: () => Boolean(visto),
      seguirZona: () => Boolean(config && config.seguir_zona),
      // Al mover el mapa con las tarjetas encendidas, trae las curvas de lo que se ve.
      vigilar() {
        if (!visto || !config.tarjetas || !listos.has(visto.tarjetas)) return;
        const celdas = celdasVisibles(visto.variable);
        if (celdas.join() === vistaCurvas) return;
        vistaCurvas = celdas.join();
        celdas.forEach((c) => pedir(c).catch(() => {}));
      }
    };
  }
