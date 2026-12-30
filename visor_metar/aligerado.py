"""Qué estaciones caben en el mapa según el zoom.

Cada estación recibe el zoom desde el que se ve: aquel en el que ninguna más importante cae
en su hueco. Depende solo de las posiciones, así que al arrastrar el mapa no cambia nada; con
el filtro de Deck.gl se volvía a decidir en cada fotograma, con opacidades a medias, y los
símbolos parpadeaban. web/aligerado.js pasa al filtro el zoom que se está viendo.
"""

import numpy as np

LADO_MUNDO = 512  # unidades del plano de Deck.gl; una unidad son 2**zoom píxeles
METROS_MUNDO = 40075016.7


def zoom_visible(lon, lat, prioridad, codigo, pixeles, zoom_minimo, zoom_maximo, metros=None, pixeles_maximo=None):
    """Zoom desde el que se ve cada estación.

    El hueco es un radio en píxeles; con metros, crece con el terreno entre pixeles y
    pixeles_maximo. A igual prioridad gana el código alfabético, para que no dependa del orden.
    """
    n = len(lon)
    if not n:
        return np.zeros(0)
    lat = np.radians(np.clip(np.asarray(lat, dtype=float), -85.05, 85.05))
    x = (np.asarray(lon, dtype=float) + 180) % 360 / 360 * LADO_MUNDO
    y = (1 + np.arcsinh(np.tan(lat)) / np.pi) / 2 * LADO_MUNDO
    puesto = np.empty(n, dtype=int)  # 0 = la más importante
    puesto[np.lexsort((np.asarray(codigo, dtype=str), -np.asarray(prioridad, dtype=float)))] = np.arange(n)
    if metros:
        radio = metros / (METROS_MUNDO * np.cos(lat)) * LADO_MUNDO
    else:
        radio, pixeles_maximo = np.zeros(n), pixeles

    # Más lejos que esto nunca se pisan, ni con el mapa alejado del todo.
    alcance = max(pixeles / 2 ** zoom_minimo, float(radio.max()))
    # El mapa da la vuelta: las del borde oeste se repiten al este.
    borde = np.flatnonzero(x < alcance)
    quien = np.concatenate([np.arange(n), borde])
    x = np.concatenate([x, x[borde] + LADO_MUNDO])
    orden = np.argsort(x, kind="stable")
    quien, x = quien[orden], x[orden]
    y = y[quien]

    desde = np.zeros(n)
    for salto in range(1, len(x)):
        dx = x[salto:] - x[:-salto]
        cerca = np.flatnonzero(dx < alcance)
        if not len(cerca):
            break
        distancia = np.hypot(dx[cerca], y[cerca + salto] - y[cerca])
        dentro = distancia < alcance
        cerca, distancia = cerca[dentro], np.maximum(distancia[dentro], 1e-9)
        a, b = quien[cerca], quien[cerca + salto]
        gana_a = puesto[a] < puesto[b]
        oculta, tapa = np.where(gana_a, b, a), np.where(gana_a, a, b)
        hueco = np.where(distancia < radio[tapa], pixeles_maximo, pixeles)
        np.maximum.at(desde, oculta, np.log2(hueco / distancia))
    # Dos en el mismo punto se verían las dos solo con el zoom al máximo.
    return np.clip(desde, 0, zoom_maximo)
