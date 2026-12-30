  // Trabajo pesado del satélite, en un hilo aparte: descargar, convertir y dibujar fronteras.
  //
  // En el hilo de la página, cada imagen frenaba el mapa mientras se convertía. satelite.js
  // copia el texto de esta función en un Worker: no puede usar nada de fuera. Recibe encargos
  // {id, tipo, …} y responde {id, imagen, completa}.
  function trabajadorSatelite() {
    const LADO = 512;
    const LADO_FRONTERAS = 1024; // el doble: siguen finas entre un nivel de zoom y el siguiente
    const MAX_DESCARGAS = 4;     // por hilo, y hay dos: EUMETSAT admite 8 por usuario
    const MAX_EN_DISCO = 1200;   // imágenes de la NASA que se conservan
    // Visible: con el sol bajo todo sale oscuro. Se compensa según su altura, como en las
    // imágenes meteorológicas. Brillo ya compensado que se pinta negro y el más claro
    // (215 y no 255, para que los símbolos blancos se distingan sobre las nubes).
    const VISIBLE = { eumetsat: [10, 190], nasa: [15, 225] };
    // Temperatura de cada color del infrarrojo de la NASA (Clean_Longwave_Infrared_Window_Band.xml).
    const TABLA_NASA = [[16777215,-92.1],[8323199,-91.1],[9178503,-90.1],[10033550,-89.1],[10823318,-88.1],[11678621,-87.1],[12533925,-86.1],[13388973,-85.1],[14244276,-84.1],[15034044,-83.1],[15889091,-82.1],[16744395,-81.1],[15132390,-80.1],[13421772,-79.1],[11645361,-78.1],[10197915,-77.1],[8487297,-76.1],[6710886,-75.1],[5000268,-74.1],[3552822,-73.1],[1776411,-72.1],[328965,-71.1],[1703936,-70.1],[3342336,-69.1],[5046272,-68.1],[6684672,-67.1],[8388608,-66.1],[10027008,-65.1],[11730944,-64.1],[13369344,-63.1],[15073280,-62.1],[16711680,-61.1],[16718336,-60.1],[16724736,-59.1],[16731392,-58.1],[16737792,-57.1],[16744448,-56.1],[16750848,-55.1],[16757504,-54.1],[16763904,-53.1],[16770560,-52.1],[16776960,-51.1],[15138560,-50.1],[13434624,-49.1],[11796224,-48.1],[10092288,-47.1],[8453888,-46.1],[6749952,-45.1],[5111552,-44.1],[3407616,-43.1],[1769216,-42.1],[65280,-41.1],[59914,-40.1],[54291,-39.1],[48925,-38.1],[43558,-37.1],[38192,-36.1],[32826,-35.1],[27203,-34.1],[21837,-33.1],[16470,-32.1],[10848,-31.1],[5481,-30.6],[115,-30.1],[125,-29.6],[3450,-29.1],[6785,-28.6],[9864,-28.1],[13199,-27.6],[16534,-27.1],[19613,-26.6],[22948,-26.1],[26283,-25.6],[29618,-25.1],[32953,-24.6],[36032,-24.1],[39367,-23.6],[42702,-23.1],[45781,-22.6],[49116,-22.1],[52451,-21.6],[55786,-21.1],[59121,-20.6],[62200,-20.1],[65535,-19.6],[12961221,-19.1],[12895428,-18.6],[12763842,-18.1],[12698049,-17.6],[12632256,-17.1],[12566463,-16.6],[12434877,-16.1],[12369084,-15.6],[12303291,-15.1],[12171705,-14.6],[12105912,-14.1],[12040119,-13.6],[11908533,-13.1],[11842740,-12.6],[11776947,-12.1],[11711154,-11.6],[11579568,-11.1],[11513775,-10.6],[11447982,-10.1],[11316396,-9.6],[11250603,-9.1],[11184810,-8.6],[11119017,-8.1],[10987431,-7.6],[10921638,-7.1],[10855845,-6.6],[10724259,-6.1],[10658466,-5.6],[10592673,-5.1],[10461087,-4.6],[10395294,-4.1],[10329501,-3.6],[10263708,-3.1],[10132122,-2.6],[10066329,-2.1],[10000536,-1.6],[9868950,-1.1],[9803157,-0.6],[9737364,-0.1],[9671571,0.4],[9539985,0.9],[9474192,1.4],[9408399,1.9],[9276813,2.4],[9211020,2.9],[9145227,3.4],[9079434,3.9],[8947848,4.4],[8882055,4.9],[8816262,5.4],[8684676,5.9],[8618883,6.4],[8553090,6.9],[8421504,7.4],[8355711,7.9],[8289918,8.4],[8224125,8.9],[8092539,9.4],[8026746,9.9],[7960953,10.4],[7829367,10.9],[7763574,11.4],[7697781,11.9],[7631988,12.4],[7500402,12.9],[7434609,13.4],[7368816,13.9],[7237230,14.4],[7171437,14.9],[7105644,15.4],[6974058,15.9],[6908265,16.4],[6842472,16.9],[6776679,17.4],[6645093,17.9],[6579300,18.4],[6513507,18.9],[6381921,19.4],[6316128,19.9],[6250335,20.4],[6184542,20.9],[6052956,21.4],[5987163,21.9],[5921370,22.4],[5789784,22.9],[5723991,23.4],[5658198,23.9],[5526612,24.4],[5460819,24.9],[5395026,25.4],[5329233,25.9],[5197647,26.4],[5131854,26.9],[5066061,27.4],[4934475,27.9],[4868682,28.4],[4802889,28.9],[4737096,29.4],[4605510,29.9],[4539717,30.4],[4473924,30.9],[4342338,31.4],[4276545,31.9],[4210752,32.4],[4079166,32.9],[4013373,33.4],[3947580,33.9],[3881787,34.4],[3750201,34.9],[3684408,35.4],[3618615,35.9],[3487029,36.4],[3421236,36.9],[3355443,37.4],[3289650,37.9],[3158064,38.4],[3092271,38.9],[3026478,39.4],[2894892,39.9],[2829099,40.4],[2763306,40.9],[2697513,41.4],[2565927,41.9],[2500134,42.4],[2434341,42.9],[2302755,43.4],[2236962,43.9],[2171169,44.4],[2039583,44.9],[1973790,45.4],[1907997,45.9],[1842204,46.4],[1710618,46.9],[1644825,47.4],[1579032,47.9],[1447446,48.4],[1381653,48.9],[1315860,49.4],[1250067,49.9],[1118481,50.4],[1052688,50.9],[986895,51.4],[855309,51.9],[789516,52.4],[723723,52.9],[592137,53.4],[526344,53.9],[460551,54.4],[394758,54.9],[263172,55.4],[197379,55.9],[131586,56.4],[65793,56.9]];
    const calidos = new Map();
    const frios = new Map();     // por debajo de -71 °C repite los grises de lo cálido
    for (const [color, grados] of TABLA_NASA) {
      const gris = (color >> 16) === (color & 255) && ((color >> 8) & 255) === (color & 255);
      (gris && grados < -25 ? frios : calidos).set(color, grados);
    }

    // De lejos la NASA mezcla píxeles vecinos y salen colores que no están en la tabla: el más parecido.
    const parecidos = new Map();
    function gradosDe(color) {
      if (calidos.has(color)) return calidos.get(color);
      if (!parecidos.has(color)) {
        let mejor = Infinity;
        let grados = 99;
        for (const [otro, g] of calidos) {
          const d = ((color >> 16) - (otro >> 16)) ** 2 + (((color >> 8) & 255) - ((otro >> 8) & 255)) ** 2
            + ((color & 255) - (otro & 255)) ** 2;
          if (d < mejor) { mejor = d; grados = g; }
        }
        if (parecidos.size > 50000) parecidos.clear();
        parecidos.set(color, grados);
      }
      return parecidos.get(color);
    }

    // ---- Descargas ----
    let activas = 0;
    const espera = [];
    async function pedir(url) {
      while (activas >= MAX_DESCARGAS) await new Promise((sigue) => espera.push(sigue));
      activas++;
      try {
        const r = await fetch(url);
        return r.ok && (r.headers.get("content-type") || "").startsWith("image/") ? r : null;
      } catch (e) {
        return null;
      } finally {
        activas--;
        const siguiente = espera.shift();
        if (siguiente) siguiente();
      }
    }

    // Las de EUMETSAT las guarda ya el navegador; la NASA pide que no se guarden y habría que
    // bajarlas otra vez al volver a una hora. Son de una hora pasada: no cambian.
    const almacen = self.caches ? caches.open("metar-satelite").catch(() => null) : null;
    let guardadas = 0;
    async function descargar(url) {
      const disco = url.includes("gibs.") ? await almacen : null;
      try {
        let r = disco && await disco.match(url);
        if (!r) {
          r = await pedir(url) || await pedir(url);  // un fallo suelto dejaría un hueco
          if (r && disco) {
            await disco.put(url, r.clone());
            if (guardadas++ % 100 === 0) podar(disco);
          }
        }
        return r ? await createImageBitmap(await r.blob()) : null;
      } catch (e) { return null; }
    }
    async function podar(disco) {
      const claves = await disco.keys();  // las más antiguas, primero
      for (const clave of claves.slice(0, Math.max(0, claves.length - MAX_EN_DISCO))) await disco.delete(clave);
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

    // ---- Conversión de colores ----
    const recortar = (v) => (v < 0 ? 0 : v > 1 ? 1 : v);
    function convertir(datos, ancho, desdeX, { modo, epoca }, fuente, z, x, y) {
      const p = datos.data;
      const alto = datos.height;
      const n = 2 ** z;
      const s = fuente.sol ? sol(epoca) : null;
      const [negro, blanco] = VISIBLE[fuente.servicio];
      const [bajo, altoSol] = (fuente.sol || [0, 0]).map((g) => Math.sin((g * Math.PI) / 180));
      const horas = s && Float64Array.from({ length: ancho }, (_, i) =>
        Math.cos(s.declinacion) * Math.cos(longitudDe(x + (desdeX + i + 0.5) / LADO, n) - s.lon));
      for (let fila = 0, k = 0; fila < alto; fila++) {
        const lat = s && latitudDe(y + (fila + 0.5) / LADO, n);
        const a = s && Math.sin(lat) * Math.sin(s.declinacion);
        const b = s && Math.cos(lat);
        let previa = 99;
        for (let col = 0; col < ancho; col++, k += 4) {
          if (!p[k + 3]) continue;
          if (s) {
            const luz = a + b * horas[col];
            // Fuera del disco del satélite la imagen es negra.
            const vacio = p[k] + p[k + 1] + p[k + 2] < 6;
            if (modo === "vis") {
              const brillo = p[k] / Math.sqrt(Math.max(luz, bajo));
              p[k] = p[k + 1] = p[k + 2] = 215 * recortar((brillo - negro) / (blanco - negro)) ** 0.8;
            }
            p[k + 3] = vacio ? 0 : 217 * recortar((luz - bajo) / (altoSol - bajo));
            continue;
          }
          let grados;
          if (fuente.servicio === "nasa") {
            const color = (p[k] << 16) | (p[k + 1] << 8) | p[k + 2];
            grados = previa < -62 && frios.has(color) ? frios.get(color) : gradosDe(color);
            previa = grados;
          } else {
            grados = p[k] < 2 ? 99 : 30.9 - 0.437 * p[k];  // escala de su leyenda
          }
          const nube = recortar((8 - grados) / 58);
          const gris = 150 + 105 * nube;
          p[k] = p[k + 1] = p[k + 2] = gris;
          p[k + 3] = 230 * nube;
        }
      }
    }

    // ---- Una tesela: puede juntar dos satélites, cada uno en su franja ----
    const R = 20037508.342789244;
    function trozos(fuente, tiempo, z, x, y) {
      if (fuente.servicio === "eumetsat") {
        const m = (2 * R) / 2 ** z;
        const caja = [x * m - R, R - (y + 1) * m, (x + 1) * m - R, R - y * m].join();
        return [{
          url: "https://view.eumetsat.int/geoserver/wms?service=WMS&version=1.3.0&request=GetMap&styles="
            + `&layers=${fuente.capa}&crs=EPSG:3857&bbox=${caja}&width=${LADO}&height=${LADO}`
            + `&format=image/jpeg&time=${tiempo}`,
          sx: 0, sy: 0, s: LADO, dx: 0, dy: 0, d: LADO
        }];
      }
      const url = (nz, nx, ny) => "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/"
        + `${fuente.capa}/default/${tiempo}/GoogleMapsCompatible_Level${fuente.nivel}/${nz}/${ny}/${nx}.png`;
      // Las de la NASA miden 256: cuatro del nivel siguiente, si lo hay.
      if (z + 1 > fuente.nivel) return [{ url: url(z, x, y), sx: 0, sy: 0, s: 256, dx: 0, dy: 0, d: LADO }];
      return [0, 1, 2, 3].map((i) => ({
        url: url(z + 1, 2 * x + (i & 1), 2 * y + (i >> 1)),
        sx: 0, sy: 0, s: 256, dx: 256 * (i & 1), dy: 256 * (i >> 1), d: 256
      }));
    }

    // {imagen, completa}; imagen null si no hay nada que enseñar.
    async function crearTesela({ p, zxy }) {
      const [z, x, y] = zxy.split("-").map(Number);
      const { fuentes } = p;
      const n = 2 ** z;
      const columna = (lon) => Math.round(Math.max(0, Math.min(1, ((lon + 180) / 360) * n - x)) * LADO);
      const lienzo = new OffscreenCanvas(LADO, LADO);
      const salida = lienzo.getContext("2d");
      let completa = true;
      let algo = false;
      await Promise.all(fuentes.map(async (fuente) => {
        const desde = columna(fuente.oeste);
        const hasta = columna(fuente.este);
        if (hasta <= desde) return;
        const partes = trozos(fuente, p.tiempo, z, x, y).filter((t) => t.dx < hasta && t.dx + t.d > desde);
        const bitmaps = await Promise.all(partes.map((t) => descargar(t.url)));
        if (bitmaps.some((b) => !b)) completa = false;
        if (!bitmaps.some(Boolean)) return;
        const borrador = new OffscreenCanvas(LADO, LADO);
        const ctx = borrador.getContext("2d", { willReadFrequently: true });
        // Sin suavizar: mezclar dos colores de la escala daría una temperatura que no existe.
        ctx.imageSmoothingEnabled = false;
        partes.forEach((t, i) => {
          if (!bitmaps[i]) return;
          ctx.drawImage(bitmaps[i], t.sx, t.sy, t.s, t.s, t.dx, t.dy, t.d, t.d);
          bitmaps[i].close();
        });
        const datos = ctx.getImageData(desde, 0, hasta - desde, LADO);
        convertir(datos, hasta - desde, desde, p, fuente, z, x, y);
        salida.putImageData(datos, desde, 0);
        algo = true;
      }));
      if (!algo) return { imagen: null, completa };
      return { imagen: lienzo.transferToImageBitmap(), completa };
    }

    // ---- Fronteras: la imagen tapa las del mapa de fondo y se dibujan otra vez encima ----
    let paises = null;
    function leerPaises(url) {
      paises = paises || fetch(url).then((r) => r.json()).then((datos) =>
        // Coordenadas de 0 a 1 en el mapa entero; «caja», para saltar lo que no se ve.
        Object.values(datos).flatMap((pais) => (pais.d.match(/M[^M]*/g) || []).map((isla) => {
          const v = isla.match(/-?\d+/g).map(Number);
          const puntos = new Float64Array(v.length - (v.length % 2));
          let [a, b] = [0, 0];
          const caja = [Infinity, Infinity, -Infinity, -Infinity];
          for (let i = 0; i < puntos.length; i += 2) {
            a += v[i];
            b += v[i + 1];
            const px = puntos[i] = pais.x + a * pais.u;
            const py = puntos[i + 1] = pais.y + b * pais.u;
            caja[0] = Math.min(caja[0], px);
            caja[1] = Math.min(caja[1], py);
            caja[2] = Math.max(caja[2], px);
            caja[3] = Math.max(caja[3], py);
          }
          return { puntos, caja };
        }))).catch(() => { paises = null; return []; });
      return paises;
    }
    async function crearFronteras({ zxy, url }) {
      const lineas = await leerPaises(url);
      const [z, x, y] = zxy.split("-").map(Number);
      const n = 2 ** z;
      const margen = 2 / LADO_FRONTERAS;
      const lienzo = new OffscreenCanvas(LADO_FRONTERAS, LADO_FRONTERAS);
      const ctx = lienzo.getContext("2d");
      ctx.strokeStyle = "rgb(225,235,245)";  // la transparencia, en la capa
      ctx.lineWidth = 2.6;
      ctx.lineJoin = "round";
      let algo = false;
      ctx.beginPath();
      for (const { puntos, caja } of lineas) {
        if (caja[2] * n < x - margen || caja[0] * n > x + 1 + margen
          || caja[3] * n < y - margen || caja[1] * n > y + 1 + margen) continue;
        algo = true;
        let previoX = Infinity;
        let previoY = Infinity;
        for (let i = 0; i < puntos.length; i += 2) {
          const px = (puntos[i] * n - x) * LADO_FRONTERAS;
          const py = (puntos[i + 1] * n - y) * LADO_FRONTERAS;
          if (i && Math.abs(px - previoX) + Math.abs(py - previoY) < 1.5) continue;
          if (i) ctx.lineTo(px, py); else ctx.moveTo(px, py);
          previoX = px;
          previoY = py;
        }
        ctx.closePath();
      }
      if (algo) ctx.stroke();
      return { imagen: algo ? lienzo.transferToImageBitmap() : null, completa: lineas.length > 0 };
    }

    self.onmessage = async ({ data }) => {
      let hecho = { imagen: null, completa: false };
      try { hecho = await (data.tipo === "fronteras" ? crearFronteras(data) : crearTesela(data)); } catch (e) { console.debug("[visor METAR]", e); }
      self.postMessage({ id: data.id, ...hecho }, hecho.imagen ? [hecho.imagen] : []);
    };
  }
