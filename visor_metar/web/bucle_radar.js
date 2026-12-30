  // Bucle de radar en el navegador.
  //
  // Python dibuja las teselas de la hora elegida (capas «radar-rainviewer-z-x-y») con el
  // detalle de la vista inicial. Aquí se cambian por las que tocan a lo que se está viendo,
  // al acercar, arrastrar o animar, sin volver a Python: se localiza el objeto Deck del
  // mapa y se sustituyen esas capas. Las demás no se tocan.
  // RainViewer admite 100 peticiones por minuto: MAX_PETICIONES deja margen. Si no caben
  // las teselas nítidas, se usa un nivel menos y se afina cuando vuelve a haber sitio.
  // Localizarlo depende de cómo monta Streamlit el mapa: por eso requirements.txt
  // fija la versión. Si no se encuentra, el visor avisa y el radar sigue estático.
  function crearBucleRadar(ventana, propietario) {
    const doc = ventana.document;
    const PREFIJO = "radar-rainviewer-";
    const PASO_MS = 450;
    const PAUSA_FINAL_MS = 1300;
    let marcos = [];            // [{time, path}], del más antiguo al más reciente
    let host = "";
    let reciente = true;        // los marcos llegan hasta la última imagen
    let estado = "parado";      // parado | reproduciendo | pausado
    let indice = 0;
    let turno = 0;              // cambia al parar o reiniciar: invalida cargas en curso
    const MAX_PETICIONES = 85;  // por minuto
    const ZOOM_MAXIMO_RADAR = 7;  // el mayor que sirve RainViewer
    const ESPERA_VIEJAS_MS = 1500;  // una imagen de otra hora no se mantiene más que esto
    const PASAR_HORAS_MS = 600;
    let imagenes = null;        // Map "z-x-y" -> ImageBitmap del fotograma visible
    let pintado = null;         // {path, z} de lo que hay en «imagenes»
    let elegida = "";           // path de la hora elegida en el mapa; vacío, sin radar
    let nivelBucle = null;      // {vista, z}: detalle con el que se anima esta vista
    let deckVisto = null;
    let vistaVista = "";
    let vistaDesde = 0;
    let rutaVista = "";
    let rutaDesde = 0;
    let conPrisa = false;       // se pasan horas seguidas: no se gastan peticiones en cada una
    let cargandoFijo = "";
    let reintentarEn = 0;
    let aviso = "";
    let indiceHora = null;
    const descargas = new Map(); // url -> Promise<Blob|null>
    const MAX_DESCARGAS = 600;   // al cambiar de hora se conservan; unos 15 MB

    function buscarDeck() {
      const mapa = doc.querySelector('[data-testid="stDeckGlJsonChart"]');
      if (!mapa) return null;
      for (const nodo of [mapa, ...mapa.querySelectorAll("*")]) {
        const clave = Object.keys(nodo).find((k) => k.startsWith("__reactFiber$"));
        let fibra = clave ? nodo[clave] : null;
        for (let i = 0; fibra && i < 40; i++, fibra = fibra.return) {
          let gancho = fibra.memoizedState;
          for (let j = 0; gancho && typeof gancho === "object" && j < 60; j++, gancho = gancho.next) {
            const ref = gancho.memoizedState;
            const deck = ref && ref.current && ref.current.deck;
            if (deck && typeof deck.setProps === "function" && deck.layerManager) return deck;
          }
        }
      }
      return null;
    }

    const esRadar = (capa) => capa && typeof capa.id === "string" && capa.id.startsWith(PREFIJO);
    // Python deja opacity 0 en las teselas cuando no hay radar para la hora elegida.
    const esRadarActivo = (capa) => esRadar(capa) && capa.props.opacity > 0;

    let satelite = null;         // su animación (satelite.js) usa estos mismos controles
    let conSatelite = false;     // capa de satélite encendida
    let fuente = "radar";        // lo que maneja el botón: radar | satelite

    const otrasCapas = [];       // satelite.js y aligerado.js cambian también las suyas

    function transformar(capas) {
      let lista = (capas || []).flat(Infinity);
      for (const cambiar of otrasCapas) lista = cambiar(lista);
      if (!imagenes) return lista.map((capa) => (esRadarActivo(capa) ? capa.clone({}) : capa));
      let puestas = false;
      return lista.flatMap((capa) => {
        if (!esRadarActivo(capa)) return [capa];
        if (puestas) return [];
        puestas = true;
        return [...imagenes].map(([zxy, image]) =>
          capa.clone({ id: PREFIJO + zxy, image, bounds: limitesTesela(zxy) }));
      });
    }

    // Intercepta setProps para que un redibujado de Streamlit o un desplazamiento
    // del mapa no devuelvan por un instante la imagen fija.
    function prepararDeck(conocido) {
      const deck = conocido || buscarDeck();
      if (!deck) return null;
      if (deck.__metarBucle !== propietario) {
        if (!deck.__metarSetProps) {
          deck.__metarSetProps = deck.setProps.bind(deck);
          deck.__metarCapas = deck.props.layers;
          // Las que Python ya ha pedido por su cuenta también cuentan para el límite.
          capasRadar(deck).forEach(() => peticiones().push(Date.now()));
        }
        deck.__metarBucle = propietario;
        deck.setProps = (props) => {
          if (props && props.layers) {
            deck.__metarCapas = props.layers;
            if (imagenes || otrasCapas.length) props = { ...props, layers: transformar(props.layers) };
          }
          return deck.__metarSetProps(props);
        };
      }
      return deck;
    }

    function repintar() {
      const deck = prepararDeck();
      if (deck) deck.__metarSetProps({ layers: transformar(deck.__metarCapas) });
    }

    function capasRadar(deck) {
      return (deck.__metarCapas || []).flat(Infinity).filter(esRadarActivo);
    }

    // ---- Teselas que tocan a la vista ----
    function limitesTesela(zxy) {
      const [z, x, y] = zxy.split("-").map(Number);
      const n = 2 ** z;
      const latitud = (fila) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * fila) / n))) * 180) / Math.PI;
      return [(x / n) * 360 - 180, latitud(y + 1), ((x + 1) / n) * 360 - 180, latitud(y)];
    }

    const nivelIdeal = (vista) => Math.max(2, Math.min(ZOOM_MAXIMO_RADAR, Math.round(vista.zoom)));

    function teselasVisibles(vista, z) {
      const [oeste, sur, este, norte] = vista.getBounds();
      const n = 2 ** z;
      const columna = (lon) => Math.floor(((lon + 180) / 360) * n);
      const fila = (lat) => {
        const rad = (Math.max(-85.05, Math.min(85.05, lat)) * Math.PI) / 180;
        return Math.max(0, Math.min(n - 1, Math.floor(((1 - Math.asinh(Math.tan(rad)) / Math.PI) / 2) * n)));
      };
      const primera = columna(oeste);
      const ultima = Math.min(columna(este), primera + n - 1);  // sin repetir al ver el mundo entero
      const lista = [];
      for (let x = primera; x <= ultima; x++) {
        for (let y = fila(norte); y <= fila(sur); y++) lista.push(`${z}-${((x % n) + n) % n}-${y}`);
      }
      return lista;
    }

    const direccion = (path, zxy) =>
      `${host}${path.replace(/\/+$/, "")}/512/${zxy.split("-").join("/")}/2/1_1.png`;

    // ---- Límite de peticiones. La cuenta vive en la página: sobrevive a este iframe. ----
    function peticiones() {
      const hace1min = Date.now() - 60000;
      ventana.__metarPeticionesRadar = (ventana.__metarPeticionesRadar || []).filter((t) => t > hace1min);
      return ventana.__metarPeticionesRadar;
    }
    const libres = () => MAX_PETICIONES - peticiones().length;

    async function esperarTurno() {
      while (libres() <= 0) await esperar(500);
      peticiones().push(Date.now());
    }

    const faltan = (paths, teselas) =>
      paths.reduce((n, p) => n + teselas.filter((t) => !descargas.has(direccion(p, t))).length, 0);

    // El nivel más nítido que cabe en el límite, sin bajar más de dos.
    function nivelPosible(vista, paths) {
      const ideal = nivelIdeal(vista);
      const minimo = Math.max(2, ideal - 2);
      let z = ideal;
      while (z > minimo && faltan(paths, teselasVisibles(vista, z)) > libres()) z--;
      return z;
    }

    function descargar(url) {
      if (!descargas.has(url)) {
        descargas.set(url, esperarTurno()
          .then(() => ventana.fetch(url))
          .then((r) => (r.ok ? r.blob() : null))
          .catch(() => null)
          .then((blob) => { if (!blob) descargas.delete(url); return blob; }));
      }
      return descargas.get(url);
    }

    // Map con las teselas de una hora; «completo» indica si han llegado todas.
    async function cargarTeselas(path, teselas) {
      const mapa = new Map();
      await Promise.all(teselas.map(async (zxy) => {
        const blob = await descargar(direccion(path, zxy));
        if (!blob) return;
        try { mapa.set(zxy, await ventana.createImageBitmap(blob)); } catch (e) { /* tesela dañada: se omite */ }
      }));
      mapa.completo = mapa.size === teselas.length;
      return mapa;
    }

    async function cargarMarco(deck, i) {
      const vista = deck.getViewports()[0];
      const paths = marcos.map((m) => m.path);
      const ideal = nivelIdeal(vista);
      const nitidas = teselasVisibles(vista, ideal);
      const firma = nitidas.join();
      if (!nivelBucle || nivelBucle.vista !== firma) {
        nivelBucle = { vista: firma, z: nivelPosible(vista, paths) };
      } else if (nivelBucle.z < ideal) {
        // Mientras se anima, las nítidas se bajan poco a poco; se cambia cuando están todas.
        const pendiente = paths.find((p) => faltan([p], nitidas));
        if (!pendiente) nivelBucle.z = ideal;
        else if (libres() >= nitidas.length + 20) nitidas.forEach((t) => descargar(direccion(pendiente, t)));
      }
      const mapa = await cargarTeselas(marcos[i].path, teselasVisibles(vista, nivelBucle.z));
      mapa.pintado = { path: marcos[i].path, z: nivelBucle.z };
      return mapa;
    }

    // ---- Radar quieto: el de la hora elegida o el del fotograma en pausa ----
    async function mostrarFijo(vista, path) {
      const z = nivelPosible(vista, [path]);
      const teselas = teselasVisibles(vista, z);
      const deOtraHora = !pintado || pintado.path !== path;
      if (!deOtraHora && imagenes && z <= pintado.z && teselas.every((t) => imagenes.has(t))) return;
      const mio = turno;
      const clave = `${path}|${teselas.join()}`;
      if (cargandoFijo === clave) return;
      cargandoFijo = clave;
      const vigente = () => mio === turno && cargandoFijo === clave;
      const retirar = deOtraHora && imagenes && ventana.setTimeout(() => {
        if (vigente()) cambiarImagenes(new Map());
      }, ESPERA_VIEJAS_MS);
      const cargadas = await cargarTeselas(path, teselas);
      if (retirar) ventana.clearTimeout(retirar);
      const sirve = vigente();
      if (cargandoFijo === clave) cargandoFijo = "";
      if (!sirve) return cargadas.forEach((b) => b.close());
      if (!cargadas.completo) reintentarEn = Date.now() + 10000;
      // Una carga a medias no sustituye a otra completa de la misma hora.
      if (!cargadas.completo && !deOtraHora && imagenes && imagenes.size) return cargadas.forEach((b) => b.close());
      cargadas.pintado = { path, z };
      cambiarImagenes(cargadas);
    }

    function buscarDeckVivo() {
      if (!deckVisto || !deckVisto.layerManager || !deckVisto.canvas || !deckVisto.canvas.isConnected) {
        deckVisto = buscarDeck();
      }
      return deckVisto;
    }

    // Se llama varias veces por segundo desde hud.html.
    function vigilar() {
      if (estado === "reproduciendo" || !host) return;
      if (!buscarDeckVivo()) return;
      const path = estado === "pausado" ? (marcos[indice] || {}).path : elegida;
      if (!path) {
        if (imagenes && imagenes.size) cambiarImagenes(new Map());
        return;
      }
      const deck = prepararDeck(deckVisto);
      const vista = deck.getViewports()[0];
      if (!vista) return;
      if (!capasRadar(deck).length) {
        // Radar apagado: al encenderlo no debe asomar una imagen antigua.
        if (imagenes && imagenes.size) cambiarImagenes(new Map());
        return;
      }
      const ahora = Date.now();
      const firma = `${path}|${vista.getBounds().map((v) => v.toFixed(3)).join()}`;
      if (firma !== vistaVista) {
        vistaVista = firma;
        vistaDesde = ahora;
        reintentarEn = 0;
        if (path !== rutaVista) {
          conPrisa = ahora - rutaDesde < PASAR_HORAS_MS;
          rutaVista = path;
          rutaDesde = ahora;
        }
        // Al cambiar de hora no se espera; al mover el mapa, a que se quede quieto.
        if (pintado && pintado.path === path) return;
      } else if (pintado && pintado.path === path && ahora - vistaDesde < 300) return;
      if (conPrisa && ahora - rutaDesde < PASAR_HORAS_MS) return;
      if (ahora < reintentarEn) return;
      mostrarFijo(vista, path);
    }

    function cambiarImagenes(nuevas) {
      const viejas = imagenes;
      imagenes = nuevas;
      pintado = (nuevas && nuevas.pintado) || null;
      repintar();
      // La textura ya está en la GPU; se libera la memoria del fotograma anterior.
      if (viejas) ventana.setTimeout(() => viejas.forEach((b) => b.close()), 2000);
    }

    const esperar = (ms) => new Promise((fin) => ventana.setTimeout(fin, ms));

    async function reproducir() {
      const deck = prepararDeck();
      if (!deck) return fallar("Instala el Streamlit de requirements.txt");
      if (marcos.length < 2 || !capasRadar(deck).length) {
        return fallar(elegida ? "Activa el radar" : "Sin radar a esta hora");
      }
      const mio = ++turno;
      // Desde parado empieza por el más antiguo; desde pausa, continúa.
      let siguiente = estado === "pausado" ? (indice + 1) % marcos.length : 0;
      estado = "reproduciendo";
      aviso = "Cargando…";
      actualizarControles();
      cargandoFijo = "";
      nivelBucle = null;
      let fallos = 0;
      let espera = 0;
      while (mio === turno) {
        const actual = prepararDeck();
        if (!actual || !capasRadar(actual).length) return parar();
        siguiente = Math.min(siguiente, marcos.length - 1);
        const [cargadas] = await Promise.all([cargarMarco(actual, siguiente), esperar(espera)]);
        if (mio !== turno) return cargadas.forEach((b) => b.close());
        if (cargadas.size) {
          fallos = 0;
          aviso = "";
          indice = siguiente;
          cambiarImagenes(cargadas);
          actualizarControles();
        } else if (++fallos >= marcos.length) {
          return fallar("Radar no descargado");
        }
        espera = siguiente === marcos.length - 1 ? PAUSA_FINAL_MS : PASO_MS;
        siguiente = (siguiente + 1) % marcos.length;
      }
    }

    function pausar() {
      if (estado !== "reproduciendo") return;
      turno++;
      estado = imagenes ? "pausado" : "parado";
      aviso = "";
      actualizarControles();
    }

    function parar() {
      turno++;
      estado = "parado";
      aviso = "";
      indice = Math.max(0, marcos.length - 1);
      cargandoFijo = "";
      actualizarControles();
      vigilar();  // vuelve a la imagen de la hora elegida
    }

    function fallar(texto) {
      parar();
      aviso = texto;
      actualizarControles();
      ventana.setTimeout(() => { if (aviso === texto) { aviso = ""; actualizarControles(); } }, 5000);
    }

    async function irA(i) {
      const deck = prepararDeck();
      if (!deck || !marcos[i] || !capasRadar(deck).length) return;
      const mio = ++turno;
      estado = "pausado";
      indice = i;
      actualizarControles();
      const cargadas = await cargarMarco(deck, i);
      if (mio !== turno) return cargadas.forEach((b) => b.close());
      if (cargadas.size) cambiarImagenes(cargadas);
      else fallar("Imagen no descargada");
    }

    // ---- Controles, en la barra inferior ----
    function textoMarco() {
      const marco = marcos[indice];
      if (!marco) return "Sin radar";
      const horaUtc = (m) => new Date(m.time * 1000).toISOString().slice(11, 16);
      const ultimo = marcos[marcos.length - 1];
      if (estado === "parado" && !elegida) return "Sin radar a esta hora";
      if (estado === "parado") return reciente ? "Radar · últimas 2 h" : `Radar · hasta ${horaUtc(ultimo)}`;
      const min = Math.round((ultimo.time - marco.time) / 60);
      return `${horaUtc(marco)} UTC · ${min ? `−${min} min` : reciente ? "más reciente" : "hora del mapa"}`;
    }

    const control = {
      datos: () => ({ estado, indice, total: marcos.length, listo: marcos.length >= 2, texto: textoMarco(), aviso }),
      reproducir, pausar, parar, irA
    };
    const manejado = () => (fuente === "satelite" && satelite ? satelite : control);

    // Solo se anima una cosa a la vez.
    function elegirFuente(nueva) {
      if (nueva !== fuente) {
        if (manejado().datos().estado !== "parado") manejado().parar();
        fuente = nueva;
      }
      actualizarControles();
    }

    function crearFuentes() {
      const grupo = doc.createElement("div");
      grupo.setAttribute("data-bucle", "fuentes");
      grupo.setAttribute("role", "group");
      grupo.setAttribute("aria-label", "Qué se anima");
      for (const [clave, nombre, titulo] of [
        ["radar", "Radar", "Animar el radar: 2 h hasta la hora del mapa"],
        ["satelite", "Satélite", "Animar el satélite: 6 h hasta la hora del mapa"]
      ]) {
        const b = doc.createElement("button");
        b.type = "button";
        b.textContent = nombre;
        b.title = titulo;
        b.setAttribute("data-fuente", clave);
        b.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); elegirFuente(clave); });
        grupo.append(b);
      }
      return grupo;
    }

    function crearBoton(accion, titulo) {
      const b = doc.createElement("button");
      b.type = "button";
      b.setAttribute("data-bucle", accion);
      b.title = titulo;
      b.setAttribute("aria-label", titulo);
      b.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        const c = manejado();
        if (accion === "parar") c.parar();
        else if (c.datos().estado === "reproduciendo") c.pausar();
        else c.reproducir();
      });
      return b;
    }

    function rellenar(caja) {
      const texto = doc.createElement("span");
      texto.setAttribute("data-bucle", "texto");
      const barra = doc.createElement("input");
      barra.type = "range";
      barra.min = "0";
      barra.step = "1";
      barra.className = "metar-time-range";
      barra.setAttribute("data-bucle", "barra");
      barra.setAttribute("aria-label", "Imagen de la animación");
      barra.addEventListener("input", (ev) => manejado().irA(Number(ev.target.value)));
      const linea = doc.createElement("span");
      linea.setAttribute("data-bucle", "aviso");
      const columna = doc.createElement("div");
      columna.append(crearFuentes(), texto, barra, linea);
      caja.append(crearBoton("play", "Reproducir o pausar"),
                  crearBoton("parar", "Detener"), columna);
    }

    function obtenerCaja(padre) {
      let caja = doc.getElementById("metar-radar-bucle");
      if (caja && (caja.getAttribute("data-owner") !== propietario || caja.parentElement !== padre)) {
        caja.remove();
        caja = null;
      }
      if (!caja) {
        caja = doc.createElement("div");
        caja.id = "metar-radar-bucle";
        caja.setAttribute("data-owner", propietario);
        rellenar(caja);
        padre.appendChild(caja);
      }
      return caja;
    }

    function poner(el, propiedad, valor) {
      if (el && el[propiedad] !== valor) el[propiedad] = valor;
    }

    function actualizarControles() {
      const padre = doc.getElementById("metar-radar-bucle-host");  // en la barra inferior (hud.html)
      if (!padre) return;
      const caja = obtenerCaja(padre);
      const el = (n) => caja.querySelector(`[data-bucle="${n}"]`);
      const encendido = Boolean(satelite && satelite.encendido());
      if (encendido !== conSatelite) {
        // Al encender el satélite, el botón pasa a animarlo, salvo que el radar ya se esté moviendo.
        conSatelite = encendido;
        fuente = encendido && estado === "parado" ? "satelite" : "radar";
      }
      const { estado: marcha, indice: puesto, total, listo, texto, aviso: nota } = manejado().datos();
      caja.dataset.estado = marcha;
      caja.toggleAttribute("data-elegir", encendido && marcha === "parado");
      caja.toggleAttribute("data-nota", marcha === "parado" && Boolean(nota));
      caja.querySelectorAll("[data-fuente]").forEach((b) => {
        const valor = String(b.getAttribute("data-fuente") === fuente);
        if (b.getAttribute("aria-pressed") !== valor) b.setAttribute("aria-pressed", valor);
      });
      poner(el("play"), "textContent", marcha === "reproduciendo" ? "Ⅱ" : "▶");
      poner(el("play"), "disabled", !listo);
      poner(el("parar"), "textContent", "■");
      poner(el("parar"), "disabled", marcha === "parado");
      poner(el("texto"), "textContent", marcha === "parado" && nota ? "" : texto);
      poner(el("aviso"), "textContent", nota);
      const barra = el("barra");
      const max = Math.max(1, total - 1);
      poner(barra, "max", String(max));
      poner(barra, "value", String(puesto));
      poner(barra, "disabled", total < 2);
      barra.style.setProperty("--avance", `${(puesto / max) * 100}%`);
    }

    function configurar(datos) {
      const nuevos = (datos && datos.frames) || [];
      const firma = (l) => l.map((m) => m.path).join("|");
      elegida = (datos && datos.elegida) || "";
      reciente = !datos || datos.reciente !== false;
      if (firma(nuevos) !== firma(marcos)) {
        const visto = (marcos[indice] || {}).path;
        marcos = nuevos;
        nivelBucle = null;
        host = (datos && datos.host) || "";
        for (const url of [...descargas.keys()]) {
          if (descargas.size <= MAX_DESCARGAS) break;
          if (!marcos.some((m) => url.includes(m.path))) descargas.delete(url);
        }
        const mismo = marcos.findIndex((m) => m.path === visto);
        if (estado === "parado") indice = Math.max(0, marcos.length - 1);
        else if (marcos.length < 2) parar();
        else indice = mismo >= 0 ? mismo : Math.min(indice, marcos.length - 1);
      }
      actualizarControles();
    }

    // En pausa, elegir otra hora devuelve el mapa a la imagen de esa hora.
    function alCambiarHora(nuevoIndice) {
      if (indiceHora !== null && nuevoIndice !== indiceHora && estado === "pausado") parar();
      indiceHora = nuevoIndice;
    }

    return {
      configurar, alCambiarHora, actualizarControles, buscarDeck, vigilar,
      buscarDeckVivo, prepararDeck, repintar, teselasVisibles, limitesTesela,
      conSatelite: (otro) => { satelite = otro; },
      conCapas: (funcion) => { otrasCapas.push(funcion); }
    };
  }
