"""Samanlikn landsmaal.cpp med bygg.py i tilfeldige ruter i eit heilt fylke (#892).

Bruk: kontroll_fylke.py <Dybdedata.gdb> <N50Kartdata.gdb> <resultatmappe> [ruter per type] [dtm.tif]

Resultatmappa er frå `landsmaal fgdb-filer`. Rutene er 500 × 500 m og blir trekte
med fast frø per kysttype, så ei ny køyring gir dei same rutene. DTM-en er grov
(til dømes 50 m) og blir berre brukt til å finne bratte fjordar. Utan han fell
den typen bort. Skriv ruter.json i resultatmappa.
"""

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import random
import sys

import numpy as np
from osgeo import gdal, ogr

import bygg
from kontroll_landsmaal import les

EPSG = 25833
SIDE = 500
FRO = 892
LAG = {
    "Dybdeareal": "dybdeareal",
    "Landareal": "landareal",
    "Tørrfall": "torrfall",
    "IkkeKartlagtSjømåltOmr": "ikkekartlagtsjomaltomr",
    "Skjær": "skjer",
    "Innsjø": "N50_Arealdekke_omrade",
}


def rett(geometri):
    """Rett ringar som rører seg sjølve. bygg.py avviser dei, men landsmaal.cpp les
    dei som dei er. Rettinga er berre gyldig her når arealet er uendra."""
    if geometri.IsValid():
        return geometri
    ny = geometri.MakeValid()
    if ny.GetGeometryName() not in ("POLYGON", "MULTIPOLYGON") or abs(ny.GetArea() - geometri.GetArea()) > 0.001:
        raise ValueError("Ugyldig kjeldegeometri som ikkje kan rettast utan å endre arealet")
    return ny


class Objekt:
    def __init__(self, objekt):
        self.objekt = objekt

    def GetFID(self):  # noqa: N802 (same namn som i OGR)
        return self.objekt.GetFID()

    def GetGeometryRef(self):  # noqa: N802
        geometri = self.objekt.GetGeometryRef()
        return None if geometri is None else rett(geometri)


class Lag:
    def __init__(self, lag):
        self.lag = lag
        self.GetSpatialRef = lag.GetSpatialRef
        self.SetSpatialFilterRect = lag.SetSpatialFilterRect

    def __iter__(self):
        return map(Objekt, self.lag)


class Kjelde:
    """FileGDB med laga under GML-namna bygg.py spør etter."""

    def __init__(self, sti):
        self.datasett = ogr.Open(str(sti))

    def GetLayerByName(self, namn):  # noqa: N802
        if namn not in LAG:
            return None  # InnsjøRegulert ligg i same N50-lag og er med i filteret under.
        lag = self.datasett.GetLayerByName(LAG[namn])
        if namn == "Innsjø":
            lag.SetAttributeFilter("objtype IN ('Innsjø','InnsjøRegulert')")
        return Lag(lag)


def les_indeks(mappe):
    indeks = {}
    for linje in (mappe / "indeks.txt").read_text().splitlines():
        slag, x, y, verdi, *_ = linje.split()
        indeks[slag, int(x), int(y)] = verdi
    return indeks


def bratt(dtm, vest, sor):
    """Om høgdeskilnaden i ruta er minst 200 m."""
    if dtm is None:
        return False
    hogder, (x0, dx, _, y0, _, dy) = dtm
    r, k = int((sor + SIDE - y0) / dy), int((vest - x0) / dx)
    n = int(SIDE / dx)
    if r < 0 or k < 0:
        return False
    utsnitt = hogder[r : r + n, k : k + n]
    gyldige = utsnitt[np.isfinite(utsnitt)]
    return gyldige.size > 0 and np.ptp(gyldige) >= 200


def typar(d, er_bratt):
    """Kva kysttypar ei rute høyrer til."""
    tal = np.bincount(d.ravel(), minlength=9)
    sjo = np.isin(d, [bygg.SJO, bygg.NAER_SKJER])
    land = d == bygg.LAND
    ns, au = sjo[0].any() and sjo[-1].any(), sjo[:, 0].any() and sjo[:, -1].any()
    lns, lau = land[0].any() and land[-1].any(), land[:, 0].any() and land[:, -1].any()
    har_kyst = tal[bygg.SJO] and tal[bygg.LAND]
    if tal[bygg.SKJER] >= 3 and tal[bygg.SJO]:
        yield "skjergard"
    if har_kyst and tal[bygg.SJO] < 0.3 * d.size and ((ns and lau) or (au and lns)):
        yield "smalt sund"
    if er_bratt and tal[bygg.SJO] > 0.1 * d.size and tal[bygg.LAND]:
        yield "bratt fjord"
    if tal[bygg.INNSJO] and tal[bygg.LAND]:
        yield "innsjø"
    if tal[bygg.IKKJE_SJOMALT] and tal[bygg.IKKJE_SJOMALT] < d.size:
        yield "ikkje sjømålt"
    if tal[bygg.UTAN_DEKNING] and tal[bygg.SJO]:
        yield "kant av dekninga"
    if har_kyst:
        yield "tilfeldig kyst"


def finn_ruter(mappe, indeks, dtm, per_type):
    kandidatar = {}
    for (slag, x, y), verdi in sorted(indeks.items()):
        if slag != "k" or verdi != "f":
            continue
        d = les(mappe, indeks, "k", x, y)
        for i in range(2):
            for j in range(2):
                vest, sor = x * 1000 + i * SIDE, y * 1000 + j * SIDE
                rute = d[(1 - j) * SIDE : (2 - j) * SIDE, i * SIDE : (i + 1) * SIDE]
                for t in typar(rute, bratt(dtm, vest, sor)):
                    kandidatar.setdefault(t, []).append((vest, sor))
    valde = {}
    for t, ruter in sorted(kandidatar.items()):
        trekk = random.Random(f"{FRO} {t}").sample(ruter, min(per_type, len(ruter)))
        print(f"{t}: {len(ruter)} ruter, trekte {len(trekk)}", flush=True)
        for r in trekk:
            valde.setdefault(r, []).append(t)
    return valde


def start(dybde, n50, mappe):
    global KJELDER, MAPPE, INDEKS
    KJELDER = {"dybdedata": Kjelde(dybde), "innsjo": Kjelde(n50)}
    MAPPE, INDEKS = mappe, les_indeks(mappe)


def samanlikn(rute):
    vest, sor = rute
    try:
        fasit = bygg.bygg_klassar({"ramme": [vest, sor, vest + SIDE, sor + SIDE]}, KJELDER, EPSG)[0]
    except (ValueError, RuntimeError) as feil:
        return rute, None, str(feil)
    x, y = vest // 1000, sor // 1000
    i, j = (vest - x * 1000) // SIDE, (sor - y * 1000) // SIDE
    malt = les(MAPPE, INDEKS, "k", x, y)[(1 - j) * SIDE : (2 - j) * SIDE, i * SIDE : (i + 1) * SIDE]
    par = Counter(
        (bygg.KLASSAR[a], bygg.KLASSAR[b]) for a, b in zip(fasit[fasit != malt], malt[fasit != malt])
    )
    celler = [(vest + int(k), sor + SIDE - 1 - int(r)) for r, k in np.argwhere(fasit != malt)[:20]]
    return rute, par, celler


def main():
    dybde, n50, mappe = [Path(s).resolve() for s in sys.argv[1:4]]
    per_type = int(sys.argv[4]) if len(sys.argv) > 4 else 40
    if per_type <= 0:
        raise SystemExit("Talet på ruter per type må vere positivt")
    dtm = None
    if len(sys.argv) > 5:
        ds = gdal.Open(sys.argv[5])
        band = ds.GetRasterBand(1)
        hogder = band.ReadAsArray().astype(np.float32)
        ugyldig = band.GetMaskBand().ReadAsArray() == 0
        # Manglande høgder skal ikkje telje som 0 moh. i høgdeskilnaden.
        hogder[ugyldig | (hogder < -100) | (hogder > 3000)] = np.nan
        dtm = hogder, ds.GetGeoTransform()
    valde = finn_ruter(mappe, les_indeks(mappe), dtm, per_type)
    if not valde:
        raise SystemExit("Ingen eigna ruter i indeksen")
    resultat, feila, samla = [], [], {}
    with ProcessPoolExecutor(initializer=start, initargs=(dybde, n50, mappe)) as pool:
        for rute, par, detalj in pool.map(samanlikn, valde):
            if par is None:
                feila.append(rute)
                print("FEIL", *rute, *valde[rute], detalj, flush=True)
                continue
            ulike = sum(par.values())
            if ulike:
                print("AVVIK", *rute, valde[rute], ulike, dict(par), detalj[:3], flush=True)
            for t in valde[rute]:
                s = samla.setdefault(t, [0, 0, 0, 0])
                s[0] += 1
                s[1] += ulike
                s[2] += sum(n for (_, b), n in par.items() if b == "stadfesta_sjo")
                s[3] += sum(n for (a, _), n in par.items() if a == "stadfesta_sjo")
            resultat.append({
                "rute": rute, "typar": valde[rute], "ulike": ulike,
                "par": {f"{a} -> {b}": n for (a, b), n in par.items()}, "celler": detalj,
            })
    (mappe / "ruter.json").write_text(json.dumps(resultat, ensure_ascii=False))
    print("type ruter ulike ekstra_sjø manglande_sjø")
    for t, s in sorted(samla.items()):
        print(t, *s)
    ulike = sum(r["ulike"] for r in resultat)
    print(f"Samla: {len(resultat)} ruter, {len(resultat) * SIDE * SIDE} celler, {ulike} ulike, {len(feila)} feila")
    if ulike or feila:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
