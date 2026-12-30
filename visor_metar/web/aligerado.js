  // Aligerar símbolos: Python da a cada estación el zoom desde el que se ve (aligerado.py) y
  // aquí se pone el del mapa. Deck.gl lee filterRange cada vez que dibuja: con un valor vivo,
  // al acercar o alejar aparecen y desaparecen sin esperar a Python y sin rehacer las capas.
  function crearAligerado(bucle) {
    let deckListo = null;
    const rango = [-1, 0];
    Object.defineProperty(rango, 1, {
      enumerable: true,
      get() {
        const vista = deckListo && deckListo.layerManager && deckListo.getViewports()[0];
        return vista ? vista.zoom : 0;
      }
    });

    bucle.conCapas((lista) => (!deckListo ? lista : lista.map((capa) =>
      capa && capa.props && capa.props.filterRange ? capa.clone({ filterRange: rango }) : capa)));

    // Se llama varias veces por segundo desde hud.html; solo actúa cuando el mapa es nuevo.
    return {
      vigilar() {
        const deck = bucle.buscarDeckVivo();
        if (!deck || deck === deckListo || !deck.getViewports()[0]) return;
        deckListo = deck;
        bucle.repintar();
      }
    };
  }
