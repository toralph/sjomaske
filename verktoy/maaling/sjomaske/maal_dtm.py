"""Mål høgder i stadfesta sjø mot NHM DTM 1 m i tilfeldige kystfliser (#892).

Bruk: maal_dtm.py <resultatmappe> <mellomlager> [tal på fliser]

Resultatmappa er frå `landsmaal fgdb-filer`. Kvar flis er 1 × 1 km med både sjø og
land, trekt med fast frø. Høgdene kjem frå hoydedata.no og blir lagra i mellomlageret.
Hol og 0 er talde saman, fordi tenesta kan gi tomme TIFF-blokker som 0. Krev SciPy.

Avstanden går mellom cellesentra til næraste celle som ikkje er stadfesta sjø. Han
tek med naboflisene og er rett ut til KANT meter. Ein flekk er celler med anna høgd
som heng saman, òg diagonalt. Høgder er berre henta for den trekte flisa, så ein
flekk blir delt ved flisgrensa. Då kan den delen vi ser, starte lenger frå land enn
heile flekken gjer.
"""

from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
import random
import sys
import time
from urllib.request import urlopen

import numpy as np
from osgeo import gdal
from scipy import ndimage

import bygg
from kontroll_fylke import les_indeks
from kontroll_landsmaal import les

FRO = 892
TENESTE = "https://hoydedata.no/arcgis/rest/services/NHM_DTM_25833/ImageServer/exportImage"
AVSTANDAR = (1, 2, 5, 10, 20, 50)
KANT = 100


def hent(lager, x, y):
    fil = lager / f"dtm{x}_{y}.tif"
    if fil.exists():
        return fil
    v, s = x * 1000, y * 1000
    url = (
        f"{TENESTE}?bbox={v},{s},{v + 1000},{s + 1000}&bboxSR=25833&imageSR=25833"
        "&size=1000,1000&format=tiff&pixelType=F32&interpolation=RSP_NearestNeighbor&f=image"
    )
    for forsok in range(4):
        try:
            with urlopen(url, timeout=90) as svar:
                data = svar.read()
            if data[:2] not in (b"II", b"MM"):
                raise ValueError(data[:120])
            fil.write_bytes(data)
            return fil
        except (OSError, ValueError) as feil:
            if forsok == 3:
                raise RuntimeError(f"Fekk ikkje høgder for {x} {y}: {feil}") from feil
            time.sleep(5 * (forsok + 1))


def med_kant(les_flis, x, y, kant=KANT):
    """Flisa med ein kant frå dei åtte naboflisene. Rad 0 er i nord."""
    rader = [np.hstack([les_flis(x + i, y + j) for i in (-1, 0, 1)]) for j in (1, 0, -1)]
    ut = 1000 - kant
    return np.vstack(rader)[ut:-ut, ut:-ut]


def avstand(klassar, kant=KANT):
    """Meter til næraste celle som ikkje er stadfesta sjø, for flisa utan kanten."""
    sjo = klassar == bygg.SJO
    if sjo.all():
        return np.full((1000, 1000), np.inf)
    return ndimage.distance_transform_edt(sjo)[kant:-kant, kant:-kant]


def main():
    mappe, lager = Path(sys.argv[1]), Path(sys.argv[2])
    antal = int(sys.argv[3]) if len(sys.argv) > 3 else 150
    lager.mkdir(parents=True, exist_ok=True)
    indeks = les_indeks(mappe)
    fliser = [(x, y) for (slag, x, y), v in sorted(indeks.items()) if slag == "m" and v == "f"]
    random.Random(FRO).shuffle(fliser)
    valde = []
    for x, y in fliser:
        if len(valde) == antal:
            break
        if (les(mappe, indeks, "k", x, y) == bygg.LAND).any():
            valde.append((x, y))
    if not valde:
        raise SystemExit("Ingen kystfliser valde. Sjekk flisetalet og indeks.txt.")

    @lru_cache(maxsize=32)
    def les_flis(x, y):
        return les(mappe, indeks, "k", x, y)

    with ThreadPoolExecutor(3) as pool:
        filer = list(pool.map(lambda f: hent(lager, *f), valde))

    sjo_tal = anna = over1 = over5 = 0
    naer = dict.fromkeys(AVSTANDAR, 0)
    flekkar = delte = naer_start = flate = 0
    verst, storst = [], []
    for (x, y), fil in zip(valde, filer):
        d = les_flis(x, y)
        h = gdal.Open(str(fil)).ReadAsArray().astype(np.float64)
        h[~np.isfinite(h) | (h < -500) | (h > 3000)] = 0
        sjo = d == bygg.SJO
        avvik = sjo & (np.abs(h) >= 0.001)
        sjo_tal += int(sjo.sum())
        anna += int(avvik.sum())
        over1 += int((avvik & (h > 1)).sum())
        over5 += int((avvik & (h > 5)).sum())
        meter = avstand(med_kant(les_flis, x, y))
        for grense in AVSTANDAR:
            naer[grense] += int((avvik & (meter <= grense)).sum())
        verst.append((int((avvik & (h > 1)).sum()), int((avvik & (meter > 50)).sum()), float(h[avvik].max(initial=0)), x, y))
        nummer, n = ndimage.label(avvik, np.ones((3, 3)))
        flekkar += n
        for i, boks in enumerate(ndimage.find_objects(nummer), 1):
            med = nummer[boks] == i
            hogder, start = h[boks][med], float(meter[boks][med].min())
            rad, kol = boks
            delte += rad.start == 0 or kol.start == 0 or rad.stop == 1000 or kol.stop == 1000
            naer_start += hogder.size if start <= 3 else 0
            flate += hogder.size if hogder.size >= 50 and hogder.std() < 0.1 else 0
            if start > 3:
                ost, nord = x * 1000 + (kol.start + kol.stop) // 2, y * 1000 + 1000 - (rad.start + rad.stop) // 2
                storst.append((hogder.size, round(start, 1), round(float(hogder.max()), 2), ost, nord))
    if not sjo_tal:
        raise SystemExit("Ingen stadfesta sjøceller. Sjekk klasserasteret mot bitmaska.")
    print(f"{len(valde)} fliser, {sjo_tal} celler i stadfesta sjø")
    print(f"anna høgd enn 0/hol: {anna} ({100 * anna / sjo_tal:.4f} %), over 1 m: {over1}, over 5 m: {over5}")
    for grense, n in naer.items():
        print(f"  innan {grense} m frå anna enn sjø: {n} ({100 * n / max(anna, 1):.1f} %)")
    print(f"{flekkar} flekker, {delte} av dei rører flisgrensa")
    print(f"  celler i flekker som startar innan 3 m: {naer_start} ({100 * naer_start / max(anna, 1):.1f} %)")
    print(f"  celler i flate flekker (minst 50 celler, std < 10 cm): {flate} ({100 * flate / max(anna, 1):.1f} %)")
    print("største flekker som startar meir enn 3 m ut (celler, start m, høgste m, aust, nord):")
    for rad in sorted(storst, reverse=True)[:5]:
        print(" ", *rad)
    print("flest celler over 1 m (tal, meir enn 50 m frå land o.l., høgste m, x km, y km):")
    for rad in sorted(verst, reverse=True)[:12]:
        print(" ", *rad)


if __name__ == "__main__":
    main()
