"""Tel liner av uavklart kyst ute i sjøen i eit heilt fylke (#892).

Bruk: maal_liner.py <resultatmappe>

Resultatmappa er frå `landsmaal fgdb-filer`. Linene kjem der naboflater i kjelda
ikkje har samsvarande kantar (landsmaal.md). Ei celle tel når ho er uavklart kyst,
ligg meir enn 10 m frå alle andre klassar enn sjø, og har sjø høgst 2 celler unna.
Naboflisene er med i avstanden. Krev SciPy.
"""

from functools import lru_cache
from pathlib import Path
import sys

import numpy as np
from scipy import ndimage

import bygg
from kontroll_fylke import les_indeks
from kontroll_landsmaal import les
from maal_dtm import med_kant

KANT = 20
GRENSE_M = 10


def grov(sjo):
    """25 m-celler der alle 1 m-cellene er med."""
    return sjo.reshape(40, 25, 40, 25).all(axis=(1, 3))


def main():
    mappe = Path(sys.argv[1])
    indeks = les_indeks(mappe)

    @lru_cache(maxsize=600)
    def les_flis(x, y):
        return les(mappe, indeks, "k", x, y)

    sjo_celler = liner = grove = tapte = fliser = 0
    # Rad for rad, så naboflisene ofte ligg i minnet.
    for x, y in sorted(((x, y) for slag, x, y in indeks if slag == "k"), key=lambda f: (f[1], f[0])):
        verdi = indeks["k", x, y]
        if verdi != "f":
            if int(verdi) == bygg.SJO:
                sjo_celler += 1000 * 1000
                grove += 40 * 40
            continue
        d = les_flis(x, y)
        sjo = d == bygg.SJO
        sjo_celler += int(sjo.sum())
        fin = grov(sjo)
        grove += int(fin.sum())
        if not (d == bygg.KYST).any():
            continue
        stor = med_kant(les_flis, x, y, KANT)
        kyst, stor_sjo = stor == bygg.KYST, stor == bygg.SJO
        if not stor_sjo.any():
            continue
        anna = ~(kyst | stor_sjo)
        langt = ndimage.distance_transform_edt(~anna) > GRENSE_M if anna.any() else True
        treff = (kyst & langt & ndimage.binary_dilation(stor_sjo, iterations=2))[KANT:-KANT, KANT:-KANT]
        tal = int(treff.sum())
        if tal:
            fliser += 1
            liner += tal
            tapte += int((grov(sjo | treff) & ~fin).sum())
    if not sjo_celler:
        raise SystemExit("Ingen stadfesta sjøceller. Sjekk indeks.txt.")
    print(f"{sjo_celler} sjøceller på 1 m, {grove} på 25 m")
    print(f"{liner} celler i liner ({100 * liner / sjo_celler:.4f} %) i {fliser} fliser")
    print(f"{tapte} celler på 25 m blir ikkje sjø på grunn av linene ({100 * tapte / max(grove, 1):.3f} %)")


if __name__ == "__main__":
    main()
