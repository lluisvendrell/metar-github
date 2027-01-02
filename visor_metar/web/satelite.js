  // Imágenes de satélite: se piden, se convierten y se colocan en el navegador.
  //
  // satelite.py dice qué satélites tienen imagen de la hora del mapa y deja una capa vacía
  // («satelite-base»). Aquí se cambia por las imágenes de lo que se está viendo, que prepara
  // satelite_hilo.js en segundo plano. Los colores se convierten para que todos los satélites se vean igual:
  // las nubes, blancas; lo despejado, transparente.
  function crearSatelite(ventana, bucle) {
    const ZOOM_MAXIMO = 6;       // ~1 km por píxel: lo que dan los satélites
    const MAX_TESELAS = 16;      // por vista; si no caben, un nivel menos
    const HILOS = 2;
    const MAX_ENCARGOS = 4;      // por hilo; el resto espera aquí, donde aún se puede anular
    const MAX_GUARDADAS = 90;
    const MAX_GUARDADAS_BUCLE = 320;
    const PASOS_BUCLE = 12;      // medias horas que se animan, hasta la hora del mapa
    const PASO_MS = 300;
    const PAUSA_FINAL_MS = 1300;
    const ESPERA_MAXIMA_MS = 12000;  // si la red va lenta, desde aquí se enseña lo que haya
    let pedido = null;           // lo que manda Python; null, apagado
    let imagenes = new Map();    // "z-x-y" -> ImageBitmap a la vista
    let puesto = "";             // modo y hora de lo que hay en «imagenes»
    let fronteras = new Map();   // "z-x-y" -> ImageBitmap con las líneas de la vista
    let fronterasDe = "";        // teselas a las que corresponden, o que se están dibujando
    const lineasGuardadas = new Map();
    let turno = 0;
    let cargando = "";
    let vistaVista = "";
    let vistaDesde = 0;
    let reintentarEn = 0;
    let epocaPrevia = 0;
    let sentido = -1;            // hacia dónde se está cambiando de hora
    // Animación. «marcos»: [{epoca, teselas}], solo con imágenes enteras.
    const animacion = { estado: "parado", indice: 0, marcos: [], aviso: "", clave: "", firma: "", desde: 0, visto: "" };
    let vuelta = 0;              // cambia al parar o reiniciar: invalida lo que esté en marcha
    const cola = [];
    const guardadas = new Map(); // clave completa -> ImageBitmap ya convertido

    const clavePedido = (p) => `${p.modo}|${p.tiempo}|${p.fuentes.map((f) => f.id).join()}`;

    // ---- Hilos aparte (satelite_hilo.js) ----
    let hilos = null;
    let ultimoEncargo = 0;
    function arrancarHilos() {
      const texto = new ventana.Blob([`(${trabajadorSatelite})()`], { type: "text/javascript" });
      const url = ventana.URL.createObjectURL(texto);
      // Se crean en la página del mapa: Deck.gl solo reconoce las imágenes de su propia ventana.
      hilos = Array.from({ length: HILOS }, () => {
        const hilo = { hilo: new ventana.Worker(url), encargos: new Map() };
        hilo.hilo.onmessage = ({ data }) => {
          const listo = hilo.encargos.get(data.id);
          hilo.encargos.delete(data.id);
          if (listo) listo(data);
          atender();
        };
        hilo.hilo.onerror = () => {
          for (const listo of hilo.encargos.values()) listo(null);
          hilo.encargos.clear();
        };
        return hilo;
      });
      window.addEventListener("pagehide", () => hilos.forEach(({ hilo }) => hilo.terminate()));
    }
    // Respuesta del hilo, o null si dejó de hacer falta antes de empezar.
    function encargar(datos, vigente) {
      return new Promise((listo) => { cola.push({ datos, vigente, listo }); atender(); });
    }
    function atender() {
      if (!hilos) arrancarHilos();
      while (cola.length) {
        if (!cola[0].vigente()) { cola.shift().listo(null); continue; }
        const libre = hilos.reduce((a, b) => (b.encargos.size < a.encargos.size ? b : a));
        if (libre.encargos.size >= MAX_ENCARGOS) return;
        const { datos, listo } = cola.shift();
        const id = ++ultimoEncargo;
        libre.encargos.set(id, listo);
        libre.hilo.postMessage({ id, ...datos });
      }
    }

    // {imagen, completa}; imagen null si no hay nada que enseñar.
    async function crearTesela(p, zxy, vigente) {
      const [z, x, y] = zxy.split("-").map(Number);
      const clave = `${clavePedido(p)}|${zxy}`;
      if (guardadas.has(clave)) {
        const imagen = guardadas.get(clave);
        guardadas.delete(clave);
        guardadas.set(clave, imagen);  // la más reciente, al final
        return { imagen, completa: true };
      }
      if (p.fuentes.every((f) => f.sol) && !haySol(p, z, x, y, Math.min(...p.fuentes.map((f) => f.sol[0])))) return { imagen: null, completa: true };
      const { modo, epoca, tiempo, fuentes } = p;
      const hecha = await encargar({ tipo: "tesela", p: { modo, epoca, tiempo, fuentes }, zxy }, vigente);
      if (!hecha) return { imagen: null, completa: false };
      if (hecha.imagen && hecha.completa) guardar(clave, hecha.imagen);
      return hecha;
    }

    // Fronteras de la vista, ya dibujadas: al arrastrar cuestan lo mismo que una imagen.
    async function ponerFronteras(vista) {
      const teselas = bucle.teselasVisibles(vista, nivelPara(vista, 14));  // sin tope: siempre finas
      const firma = teselas.join();
      if (firma === fronterasDe) return;
      fronterasDe = firma;
      const vigente = () => firma === fronterasDe;
      const url = new URL("contornos.json", window.location.href).href;
      const nuevas = new Map();
      let completas = true;
      await Promise.all(teselas.map(async (zxy) => {
        let imagen = lineasGuardadas.get(zxy);
        if (imagen === undefined) {
          const hecha = await encargar({ tipo: "fronteras", zxy, url }, vigente);
          if (!hecha || !hecha.completa) { completas = false; return; }
          imagen = hecha.imagen;
          lineasGuardadas.set(zxy, imagen);
          if (lineasGuardadas.size > 40) lineasGuardadas.delete(lineasGuardadas.keys().next().value);
        }
        if (imagen) nuevas.set(zxy, imagen);
      }));
      if (!vigente()) return;
      if (!completas) ventana.setTimeout(() => { if (vigente()) fronterasDe = ""; }, 5000);
      fronteras = nuevas;
      if (imagenes.size) bucle.repintar();
    }

    // ---- Sol ----
    function sol(epoca) {
      const dias = epoca / 86400 - 10957.5;  // desde el 1-1-2000 a las 12
      const rad = Math.PI / 180;
      const g = (357.529 + 0.98560028 * dias) * rad;
      const q = 280.459 + 0.98564736 * dias;
      const l = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * rad;
      const e = 23.439 * rad;
      const ascension = Math.atan2(Math.cos(e) * Math.sin(l), Math.cos(l));
      const sideral = (280.46061837 + 360.98564736629 * dias) * rad;
      return { declinacion: Math.asin(Math.sin(e) * Math.sin(l)), lon: ascension - sideral };
    }
    const latitudDe = (fila, n) => Math.atan(Math.sinh(Math.PI * (1 - (2 * fila) / n)));
    const longitudDe = (columna, n) => (columna / n) * 2 * Math.PI - Math.PI;

    function haySol(p, z, x, y, minimo) {
      const s = sol(p.epoca);
      const n = 2 ** z;
      for (let i = 0; i <= 8; i++) for (let j = 0; j <= 8; j++) {
        const lat = latitudDe(y + i / 8, n);
        const seno = Math.sin(lat) * Math.sin(s.declinacion)
          + Math.cos(lat) * Math.cos(s.declinacion) * Math.cos(longitudDe(x + j / 8, n) - s.lon);
        if (seno > Math.sin((minimo * Math.PI) / 180)) return true;
      }
      return false;
    }

    function guardar(clave, imagen) {
      guardadas.set(clave, imagen);
      const visibles = new Set(imagenes.values());
      for (const [k, vieja] of guardadas) {
        if (guardadas.size <= (animacion.estado === "parado" ? MAX_GUARDADAS : MAX_GUARDADAS_BUCLE)) break;
        if (k !== clave && !visibles.has(vieja)) guardadas.delete(k);
      }
    }

    // ---- Capas del mapa ----
    function transformar(lista) {
      return lista.flatMap((capa) => {
        if (!capa || typeof capa.id !== "string") return [capa];
        // El radar, los rayos, los avisos, los ciclones y las boyas son de la hora del mapa: no acompañan a las nubes de otras horas.
        if (animacion.marcos.length && /^(radar-rainviewer|capa-rayos|capa-avisos|capa-ciclones|capa-boyas|capa-catalunya)-/.test(capa.id)) return [];
        if (capa.id === "satelite-base") {
          const poner = (prefijo, teselas, opacity) => [...teselas].map(([zxy, image]) =>
            capa.clone({ id: `${prefijo}-${zxy}`, image, opacity, bounds: bucle.limitesTesela(zxy) }));
          return imagenes.size ? [...poner("satelite", imagenes, 1), ...poner("satelite-lineas", fronteras, 0.6)] : [];
        }
        return [capa];
      });
    }
    bucle.conCapas(transformar);

    function poner(nuevas, clave) {
      if (!nuevas.size && !imagenes.size) { puesto = clave; return; }
      imagenes = nuevas;
      puesto = clave;
      bucle.repintar();
    }

    function nivelPara(vista, maximo = ZOOM_MAXIMO) {
      let z = Math.max(1, Math.min(maximo, Math.round(vista.zoom)));
      while (z > 1 && bucle.teselasVisibles(vista, z).length > MAX_TESELAS) z--;
      return z;
    }

    // La imagen anterior sigue a la vista hasta que la nueva está entera: cambia de una vez.
    async function mostrar(teselas, clave) {
      const mio = ++turno;
      cargando = `${clave}|${teselas.join()}`;
      const vigente = () => mio === turno;
      const p = pedido;
      const nuevas = new Map();
      const reloj = puesto !== clave && ventana.setTimeout(() => {
        if (vigente()) poner(new Map(nuevas), clave);
      }, ESPERA_MAXIMA_MS);
      let completas = true;
      await Promise.all(teselas.map(async (zxy) => {
        const { imagen, completa } = await crearTesela(p, zxy, vigente);
        if (!vigente()) return;
        if (imagen) nuevas.set(zxy, imagen);
        if (!completa) completas = false;
      }));
      if (reloj) ventana.clearTimeout(reloj);
      if (!vigente()) return;
      if (!completas) { reintentarEn = Date.now() + 15000; cargando = ""; }
      poner(nuevas, clave);
      if (completas) anticipar(teselas, vigente);
    }

    // ---- Horas del eje ----
    // Lo mismo que manda Python para la hora del mapa, para el paso «i»; null si no hay imagen.
    function pedidoDelPaso(i) {
      const fuentes = pedido.horas.filter((f) => f.pasos[i] === "1");
      if (!fuentes.length) return null;
      const epoca = pedido.inicio + i * 1800;
      return { modo: pedido.modo, epoca, fuentes, tiempo: `${new Date(epoca * 1000).toISOString().slice(0, 19)}Z` };
    }

    // Con la imagen ya puesta, se preparan las horas a las que se irá probablemente.
    async function anticipar(teselas, vigente) {
      const paso = Math.round((pedido.epoca - pedido.inicio) / 1800);
      for (const i of [paso + sentido, paso + 2 * sentido, paso - sentido]) {
        const p = vigente() && pedidoDelPaso(i);
        if (p) await Promise.all(teselas.map((zxy) => crearTesela(p, zxy, vigente)));
      }
    }

    // Por cada paso del eje, si hay imagen en el centro del mapa: 1, 0 o ? (sin comprobar).
    function pasosEnCentro(vista) {
      const lon = ((((vista.longitude + 180) % 360) + 360) % 360) - 180;
      const fuente = pedido.horas.find((f) => lon >= f.oeste && lon < f.este);
      const rad = Math.PI / 180;
      return [...(fuente ? fuente.pasos : "")].map((hay, i) => {
        const epoca = pedido.inicio + i * 1800;
        if (hay !== "0" && fuente.sol) {
          const s = sol(epoca);
          const seno = Math.sin(vista.latitude * rad) * Math.sin(s.declinacion)
            + Math.cos(vista.latitude * rad) * Math.cos(s.declinacion) * Math.cos(lon * rad - s.lon);
          if (seno < Math.sin(((fuente.sol[0] + fuente.sol[1]) / 2) * rad)) return "0";
        }
        return hay;
      });
    }

    // Ratos con imagen en el centro del mapa, [desde, hasta, 2 | 1 sin comprobar], y su texto.
    function horasConImagen() {
      const deck = pedido && bucle.buscarDeckVivo();
      const vista = deck && deck.getViewports()[0];
      if (!vista) return null;
      const tramos = [];
      pasosEnCentro(vista).forEach((hay, i) => {
        if (hay === "0") return;
        const epoca = pedido.inicio + i * 1800;
        const zonas = hay === "1" ? 2 : 1;
        const ultimo = tramos[tramos.length - 1];
        if (ultimo && ultimo[1] === epoca - 900 && ultimo[2] === zonas) ultimo[1] = epoca + 900;
        else tramos.push([epoca - 900, epoca + 900, zonas]);
      });
      return { tramos, texto: `Satélite (violeta), en el centro del mapa: ${textoTramos(tramos)}` };
    }
    function textoTramos(tramos) {
      const hora = (seg) => new Date(seg * 1000).toISOString().slice(11, 16);
      const dia = (seg) => new Date(seg * 1000).toISOString().slice(5, 10).split("-").reverse().join("/");
      const juntos = [];
      for (const [desde, hasta] of tramos) {
        const ultimo = juntos[juntos.length - 1];
        if (ultimo && ultimo[1] === desde) ultimo[1] = hasta;
        else juntos.push([desde, hasta]);
      }
      if (!juntos.length) return "sin imágenes";
      return `${juntos.map(([a, b]) => `${dia(a + 900)} ${hora(a + 900)}${b - a > 1800 ? `–${hora(b - 900)}` : ""}`).join(", ")} UTC`;
    }

    // ---- Animación: las horas anteriores a la del mapa, con los controles del bucle de radar ----
    const esperar = (ms) => new Promise((fin) => ventana.setTimeout(fin, ms));
    const claveBucle = () => (pedido ? `${pedido.modo}|${pedido.epoca}` : "");

    // Pasos que se animan, como índices del eje, y si queda alguno por comprobar.
    function ventanaBucle(vista) {
      const ultimo = Math.round((pedido.epoca - pedido.inicio) / 1800);
      const hay = pasosEnCentro(vista);
      const indices = [];
      for (let i = Math.max(0, ultimo - PASOS_BUCLE); i <= ultimo; i++) indices.push(i);
      return { listos: indices.filter((i) => hay[i] === "1"), faltan: indices.some((i) => hay[i] === "?") };
    }
    const firmaBucle = (vista) =>
      `${claveBucle()}|${vista.getBounds().map((v) => v.toFixed(3)).join()}|${ventanaBucle(vista).listos.join()}`;

    // Marcos enteros para la vista con el detalle «z»; el que tenga un hueco se salta.
    async function cargarMarcos(vista, z, vigente, alAvanzar) {
      const teselas = bucle.teselasVisibles(vista, z);
      const pasos = ventanaBucle(vista).listos.map(pedidoDelPaso).filter(Boolean);
      let hechos = 0;
      const marcos = await Promise.all(pasos.map(async (p) => {
        const marco = { epoca: p.epoca, teselas: new Map(), completo: true };
        await Promise.all(teselas.map(async (zxy) => {
          const { imagen, completa } = await crearTesela(p, zxy, vigente);
          if (imagen) marco.teselas.set(zxy, imagen);
          if (!completa) marco.completo = false;
        }));
        if (vigente()) alAvanzar(++hechos, pasos.length);
        return marco;
      }));
      return marcos.filter((m) => m.completo && m.teselas.size);
    }

    // Sustituye los marcos sin perder la hora que se está viendo.
    function cambiarMarcos(nuevos) {
      const vista = animacion.marcos[animacion.indice];
      animacion.marcos = nuevos;
      const i = vista ? nuevos.findIndex((m) => m.epoca >= vista.epoca) : 0;
      animacion.indice = i < 0 ? nuevos.length - 1 : i;
    }

    // Primero con menos detalle, para empezar pronto; el nítido llega detrás y entra entero.
    async function prepararBucle(mia) {
      const deck = bucle.buscarDeckVivo();
      const vista = deck && deck.getViewports()[0];
      if (!vista) return false;
      animacion.firma = firmaBucle(vista);
      const { firma } = animacion;
      const vigente = () => mia === vuelta && firma === animacion.firma;
      const ideal = nivelPara(vista);
      const rapido = Math.max(1, ideal - 1);
      const primeros = await cargarMarcos(vista, rapido, vigente, (n, total) => {
        if (!animacion.marcos.length) { animacion.aviso = `Cargando ${n}/${total}`; bucle.actualizarControles(); }
      });
      if (!vigente()) return false;
      if (primeros.length < 2) return true;
      cambiarMarcos(primeros);
      if (animacion.estado === "pausado") ensenarMarco();
      if (ideal > rapido && ventana.innerWidth > 760) {
        cargarMarcos(vista, ideal, vigente, () => {}).then((nitidos) => {
          if (!vigente() || !nitidos.length) return;
          const porHora = new Map(nitidos.map((m) => [m.epoca, m]));
          cambiarMarcos(animacion.marcos.map((m) => porHora.get(m.epoca) || m));
          if (animacion.estado === "pausado") ensenarMarco();
        });
      }
      return true;
    }

    function ensenarMarco() {
      const marco = animacion.marcos[animacion.indice];
      if (!marco) return;
      poner(marco.teselas, `bucle|${marco.epoca}`);
      bucle.actualizarControles();
    }

    async function reproducir() {
      if (!pedido) return;
      const mia = ++vuelta;
      turno++;  // lo que se estuviera cargando para la hora fija ya no hace falta
      cargando = "";
      const seguir = animacion.estado === "pausado" && animacion.marcos.length;
      Object.assign(animacion, { estado: "reproduciendo", clave: claveBucle(), aviso: "" });
      if (!seguir) {
        Object.assign(animacion, { marcos: [], indice: 0, aviso: "Cargando…" });
        bucle.actualizarControles();
        // Recién encendido, puede que Python aún esté comprobando qué horas hay.
        for (let i = 0; i < 60 && mia === vuelta; i++) {
          const deck = bucle.buscarDeckVivo();
          const { listos, faltan } = deck ? ventanaBucle(deck.getViewports()[0]) : { listos: [], faltan: true };
          if (!faltan || listos.length >= PASOS_BUCLE / 2) break;
          await esperar(1000);
        }
        while (mia === vuelta && !animacion.marcos.length) {
          const acabado = await prepararBucle(mia);
          if (acabado && !animacion.marcos.length) return mia === vuelta && fallar("Sin imágenes en 6 h");
          if (!acabado) await esperar(300);  // se movió el mapa mientras cargaba
        }
        if (mia !== vuelta) return;
        Object.assign(animacion, { indice: 0, aviso: "" });
      } else {
        animacion.indice = (animacion.indice + 1) % animacion.marcos.length;
      }
      while (mia === vuelta) {
        ensenarMarco();
        const ultimo = animacion.indice >= animacion.marcos.length - 1;
        await esperar(ultimo ? PAUSA_FINAL_MS : PASO_MS);
        if (mia === vuelta) animacion.indice = (animacion.indice + 1) % animacion.marcos.length;
      }
    }

    function pausar() {
      if (!animacion.marcos.length) return parar();
      vuelta++;
      animacion.estado = "pausado";
      animacion.firma = "";  // si algo quedó a medias, se vuelve a preparar
      bucle.actualizarControles();
    }

    // Vuelve a la imagen de la hora del mapa: «vigilar» la pone.
    function parar() {
      vuelta++;
      const ultimo = animacion.marcos[animacion.marcos.length - 1];
      Object.assign(animacion, { estado: "parado", marcos: [], indice: 0, aviso: "", firma: "" });
      cargando = "";
      reintentarEn = 0;
      if (ultimo && pedido && ultimo.epoca === pedido.epoca) poner(ultimo.teselas, "bucle");
      bucle.repintar();
      bucle.actualizarControles();
    }

    function fallar(texto) {
      parar();
      animacion.aviso = texto;
      bucle.actualizarControles();
      ventana.setTimeout(() => {
        if (animacion.aviso === texto) { animacion.aviso = ""; bucle.actualizarControles(); }
      }, 5000);
    }

    function irA(i) {
      if (!animacion.marcos[i]) return;
      if (animacion.estado === "reproduciendo") pausar();
      animacion.indice = i;
      ensenarMarco();
    }

    // Con la animación en marcha o en pausa: atiende a lo que cambie por debajo.
    function vigilarBucle(deck) {
      if (!pedido) return parar();
      if (animacion.clave !== claveBucle()) {
        // Otro tipo de imagen: se anima ese. Otra hora: se va a ella.
        const soloModo = animacion.clave.split("|")[1] === String(pedido.epoca);
        const seguia = animacion.estado === "reproduciendo";
        parar();
        if (soloModo && seguia) reproducir();
        return;
      }
      bucle.prepararDeck(deck);
      const vista = deck.getViewports()[0];
      if (!vista || !animacion.marcos.length) return;
      const firma = firmaBucle(vista);
      if (firma !== animacion.visto) { animacion.visto = firma; animacion.desde = Date.now(); return; }
      if (firma === animacion.firma || Date.now() - animacion.desde < 300) return;
      ponerFronteras(vista);
      prepararBucle(vuelta);
    }

    function textoBucle() {
      const marco = animacion.marcos[animacion.indice];
      if (!marco) return animacion.estado === "parado" ? "" : animacion.aviso;
      const min = Math.round((pedido.epoca - marco.epoca) / 60);
      const hora = `${new Date(marco.epoca * 1000).toISOString().slice(11, 16)} UTC`;
      if (min <= 0) return hora;
      return `${hora} · −${min >= 60 ? `${Math.floor(min / 60)} h` : ""}${min % 60 ? `${min >= 60 ? " " : ""}${min % 60}${min < 60 ? " min" : ""}` : ""}`;
    }

    const control = {
      encendido: () => Boolean(pedido),
      datos: () => ({
        estado: animacion.estado, indice: animacion.indice, total: animacion.marcos.length, listo: true,
        texto: textoBucle(), aviso: animacion.estado === "parado" ? animacion.aviso : ""
      }),
      reproducir, pausar, parar, irA
    };
    bucle.conSatelite(control);

    // Se llama varias veces por segundo desde hud.html.
    function vigilar() {
      const deck = bucle.buscarDeckVivo();
      if (!deck) return;
      if (animacion.estado !== "parado") return vigilarBucle(deck);
      if (!pedido || !pedido.fuentes.length) {
        if (cargando || imagenes.size) { turno++; cargando = ""; poner(new Map(), ""); }
        return;
      }
      bucle.prepararDeck(deck);
      const vista = deck.getViewports()[0];
      if (!vista) return;
      const clave = clavePedido(pedido);
      const ahora = Date.now();
      const firma = vista.getBounds().map((v) => v.toFixed(3)).join();
      if (firma !== vistaVista) {
        vistaVista = firma;
        vistaDesde = ahora;
        reintentarEn = 0;
      }
      // Al mover el mapa se espera a que se quede quieto; al cambiar de hora, no.
      if (ahora - vistaDesde < 300 && puesto === clave) return;
      if (ahora < reintentarEn) return;
      const teselas = bucle.teselasVisibles(vista, nivelPara(vista));
      ponerFronteras(vista);
      if (cargando === `${clave}|${teselas.join()}`) return;
      mostrar(teselas, clave);
    }

    return {
      configurar(datos) {
        if (datos && epocaPrevia && datos.epoca !== epocaPrevia) sentido = Math.sign(datos.epoca - epocaPrevia);
        epocaPrevia = datos ? datos.epoca : 0;
        pedido = datos || null;
        reintentarEn = 0;
      },
      horasConImagen,
      faltanHoras: () => Boolean(pedido) && pedido.horas.some((f) => f.pasos.includes("?")),
      movido: () => Date.now() - vistaDesde < 1500,
      // La animación está esperando a saber qué horas hay.
      conPrisa: () => animacion.estado === "reproduciendo" && !animacion.marcos.length,
      vigilar,
      estado: () => ({ puesto, teselas: imagenes.size, guardadas: guardadas.size, cola: cola.length })
    };
  }
