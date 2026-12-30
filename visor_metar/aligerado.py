"""Qué estaciones caben en el mapa según el zoom.

Cada estación recibe el zoom desde el que se ve: aquel en el que ninguna más importante cae
en su hueco. Depende solo de las posiciones, así que al arrastrar el mapa no cambia nada; con
el filtro de Deck.gl se volvía a decidir en cada fotograma, con opacidades a medias, y los
símbolos parpadeaban. web/aligerado.js pasa al filtro el zoom que se está viendo.
"""

import numpy as np

LADO_MUNDO = 512  # unidades del plano de Deck.gl; una unidad son 2**zoom píxeles
METROS_MUNDO = 40075016.7


def _pares(lon, lat, prioridad, codigo, pixeles, zoom_minimo, metros, pixeles_maximo):
    """Tandas (estación oculta, la que la tapa, zoom desde el que caben las dos)."""
    n = len(lon)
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
        yield oculta, tapa, np.log2(hueco / distancia)


def zoom_visible(lon, lat, prioridad, codigo, pixeles, zoom_minimo, zoom_maximo, metros=None, pixeles_maximo=None):
    """Zoom desde el que se ve cada estación.

    El hueco es un radio en píxeles; con metros, crece con el terreno entre pixeles y
    pixeles_maximo. A igual prioridad gana el código alfabético, para que no dependa del orden.
    """
    desde = np.zeros(len(lon))
    if len(desde):
        for oculta, _, zoom in _pares(lon, lat, prioridad, codigo, pixeles, zoom_minimo, metros, pixeles_maximo):
            np.maximum.at(desde, oculta, zoom)
    # Dos en el mismo punto se verían las dos solo con el zoom al máximo.
    return np.clip(desde, 0, zoom_maximo)


class Vecinas:
    """zoom_visible para muchas horas seguidas: quién tapa a quién se mide una sola vez.

    Una hora solo se distingue de otra en qué estaciones tienen dato. Los valores por debajo del
    zoom mínimo salen como 0: a cualquier zoom del mapa, la estación se ve igual.
    """

    def __init__(self, lon, lat, prioridad, codigo, pixeles, zoom_minimo, zoom_maximo, metros=None, pixeles_maximo=None):
        self.total, self.maximo = len(lon), zoom_maximo
        tandas = []
        for oculta, tapa, zoom in _pares(lon, lat, prioridad, codigo, pixeles, zoom_minimo, metros, pixeles_maximo):
            importa = zoom > zoom_minimo
            tandas.append((oculta[importa].astype(np.int32), tapa[importa].astype(np.int32), zoom[importa]))
        oculta, tapa, zoom = (np.concatenate(c) for c in zip(*tandas)) if tandas else (np.zeros(0, int),) * 3
        # Para cada estación, primero la que la tapa hasta más cerca.
        orden = np.lexsort((-zoom, oculta))
        self.tapa, self.zoom = tapa[orden], zoom[orden]
        self.inicio = np.searchsorted(oculta[orden], np.arange(self.total + 1))

    def zoom_visible(self, cuales):
        """Lo mismo que zoom_visible con solo esas estaciones (números de la lista completa)."""
        cuales = np.asarray(cuales, dtype=int)
        hay = np.zeros(self.total, dtype=bool)
        hay[cuales] = True
        desde = np.zeros(self.total)
        faltan, puesto = cuales, self.inicio[cuales]
        while True:
            quedan = puesto < self.inicio[faltan + 1]
            faltan, puesto = faltan[quedan], puesto[quedan]
            if not len(faltan):
                break
            tapada = hay[self.tapa[puesto]]
            desde[faltan[tapada]] = self.zoom[puesto[tapada]]
            faltan, puesto = faltan[~tapada], puesto[~tapada] + 1
        return np.clip(desde[cuales], 0, self.maximo)
