"""Skjer og skjermargin i sjømaska (#891, ADR-0048).

Reine reglar utan GDAL, så dei kan testast åleine (test_skjermargin.py).
bygg.py avgjer kva skjer som ligg i sjø, og brukar så desse reglane på det
ferdige 1 m-rasteret.

Reglar:
- Eit skjerpunkt høyrer til nøyaktig éi 1 m-celle. Cella er halvopa,
  [x, x + 1) × [y, y + 1), så eit punkt på ei cellegrense går til cella
  aust for og nord for grensa.
- Ei celle er innanfor marginen når den kortaste avstanden frå skjerpunktet
  til cella (eit lukka rektangel) er høgst radiusen. Ei celle som berre
  tangerer sirkelen, er med.
- Marginen gjer berre om stadfesta sjø. Overlappande marginar gir same
  resultat uansett rekkjefølgje.
- Skjercella har høgast prioritet og blir sett til slutt.
"""

import math

RADIUS_M = 5


def celle_for_punkt(x, y, vest, nord):
    """Rad og kolonne (frå nordvest) for cella som eig punktet (x, y)."""
    return nord - 1 - math.floor(y), math.floor(x) - vest


def innanfor_margin(px, py, x0, y0, steg=1, radius=RADIUS_M):
    """Om cella [x0, x0 + steg] × [y0, y0 + steg] er høgst radius frå punktet."""
    dx = max(x0 - px, 0, px - (x0 + steg))
    dy = max(y0 - py, 0, py - (y0 + steg))
    return dx * dx + dy * dy <= radius * radius


def merk_skjer(klassar, vest, nord, skjerpunkt, sjoskjer, sjo, skjer, naer_skjer, radius=RADIUS_M):
    """Skriv skjer og skjermargin inn i eit ferdig 1 m-klasseraster (endrar klassar).

    klassar er eit 2D-raster (rad 0 i nord) som dekkjer [vest, vest + breidd) ×
    [nord - høgd, nord). skjerpunkt er alle skjer, sjoskjer dei som ligg i sjø.
    Punkt utanfor rasteret er lov; berre cellene inne i rasteret blir endra.
    """
    hoegd, breidd = klassar.shape
    for px, py in sjoskjer:
        # Alle celler med x0 i [px - r - 1, px + r] og y0 i [py - r - 1, py + r]
        # kan liggje innanfor; tangerande celler i kanten er med.
        fra_x = max(math.ceil(px - radius) - 1 - vest, 0)
        til_x = min(math.floor(px + radius) - vest, breidd - 1)
        fra_rad = max(nord - 1 - math.floor(py + radius), 0)
        til_rad = min(nord - math.ceil(py - radius), hoegd - 1)
        for rad in range(fra_rad, til_rad + 1):
            y0 = nord - rad - 1
            for kolonne in range(fra_x, til_x + 1):
                if klassar[rad, kolonne] == sjo and innanfor_margin(px, py, vest + kolonne, y0, 1, radius):
                    klassar[rad, kolonne] = naer_skjer
    for px, py in skjerpunkt:
        rad, kolonne = celle_for_punkt(px, py, vest, nord)
        if 0 <= rad < hoegd and 0 <= kolonne < breidd:
            klassar[rad, kolonne] = skjer
    return klassar
