"""Syntetisk kontroll av dei to leveringsnivåa, utan kjeldearkiv."""

import gzip
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import ogr, osr

import bygg
from kontroll_landsmaal import kontroller, les

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "publisering"))
import pakk  # noqa: E402


def kontroller_pakke(rot, indeks, kjelder):
    """Pakk ekte fliser frå byggjaren, og les dei slik klienten skal: storleik, bitrekkjefølgje og indeks."""
    pakk.pakk(rot, rot / "pakke", "0000_Norge", kjelder)
    info = pakk.kontroller(rot / "pakke" / "maske")
    for slag, (namn, _, _) in pakk.NIVAA.items():
        nett = info["nivaa"][namn]
        n = 160 if slag == "g" else 1000
        oppslag = gzip.decompress((rot / "pakke" / "maske" / f"{namn}.indeks").read_bytes())
        for (s, x, y), verdi in indeks.items():
            if s != slag:
                continue
            kode = pakk.slaa_opp(oppslag, nett, x, y)
            np.testing.assert_equal(kode, {"f": pakk.FIL, "1": pakk.SJO, "0": pakk.UTAN}[verdi])
            if kode == pakk.FIL:
                data = gzip.decompress((rot / "pakke" / "maske" / namn / f"{x}_{y}.bin").read_bytes())
                np.testing.assert_equal(len(data), n * n // 8)
                bit = np.unpackbits(np.frombuffer(data, np.uint8), bitorder="big").reshape(n, n)
                np.testing.assert_array_equal(bit, les(rot, indeks, slag, x, y))


def kjelde(sti, lag):
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(str(sti))
    ref = osr.SpatialReference()
    ref.ImportFromEPSG(25832)
    for namn, objekt in lag.items():
        layer = ds.CreateLayer(namn, ref, objekt[0].GetGeometryType())
        for g in objekt:
            f = ogr.Feature(layer.GetLayerDefn())
            f.SetGeometry(g)
            layer.CreateFeature(f)
    ds.Close()


def rektangel(vest, aust):
    return ogr.CreateGeometryFromWkt(
        f"POLYGON(({vest} 6000000,{aust} 6000000,{aust} 6001000,{vest} 6001000,{vest} 6000000))"
    )


def flate(hjørne):
    """Polygon frå «x y»-par; ringen blir lukka."""
    return ogr.CreateGeometryFromWkt(f"POLYGON(({hjørne},{hjørne.split(',')[0]}))")


def tilfeldig_prøve(program, runde):
    """Tilfeldig oppdeling i trekantar med hjørne på eit grovt rutenett.

    Mange kantar følgjer cellegrenser eller går gjennom cellehjørne. Der skilde
    dei to byggjarane seg før kantregelen i ADR-0050. Returnerer talet på celler
    og talet på ulike klassar."""
    tal = random.Random(runde)
    steg = (1, 0.5, 0.25, 0.1, 0.0001)[runde % 5]

    def hjørne(i, j):
        flytt = [0 if k in (0, 8) else round(tal.uniform(-2.5, 2.5) / steg) * steg for k in (i, j)]
        return i * 12 + 50 + flytt[0], j * 12 + 6000050 + flytt[1]

    punkt = {(i, j): hjørne(i, j) for i in range(9) for j in range(9)}
    # Verktøyet krev minst eitt objekt i kvart lag.
    lag = {
        namn: [bygg.celle(900, 6000900, 1)]
        for namn in ["Dybdeareal", "Landareal", "Tørrfall", "IkkeKartlagtSjømåltOmr", "Innsjø"]
    }
    for i in range(8):
        for j in range(8):
            a, b, c, d = punkt[i, j], punkt[i + 1, j], punkt[i + 1, j + 1], punkt[i, j + 1]
            for trekant in ((a, b, c), (a, c, d)):
                namn = tal.choices([*lag, None], [60, 14, 8, 4, 4, 10])[0]
                if namn:
                    ring = ",".join(f"{x!r} {y!r}" for x, y in (*trekant, trekant[0]))
                    lag[namn].append(ogr.CreateGeometryFromWkt(f"POLYGON(({ring}))"))
    with TemporaryDirectory() as tmp:
        rot = Path(tmp)
        kjelde(rot / "vatn.gpkg", {"Innsjø": lag.pop("Innsjø")})
        lag["Skjær"] = [ogr.CreateGeometryFromWkt("POINT (950 6000950)")]
        kjelde(rot / "sjo.gpkg", lag)
        subprocess.run(
            [program, "horten", rot / "sjo.gpkg", rot / "vatn.gpkg"],
            cwd=rot,
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        indeks = kontroller(rot)
        kjelder = {
            "dybdedata": ogr.Open(str(rot / "sjo.gpkg")),
            "innsjo": ogr.Open(str(rot / "vatn.gpkg")),
        }
        fasit = bygg.bygg_klassar({"ramme": [25, 6000025, 175, 6000175]}, kjelder, 25832)[0]
        malt = les(rot, indeks, "k", 0, 6000)[825:975, 25:175]
        return fasit.size, np.count_nonzero(fasit != malt)


def main():
    program = Path(sys.argv[1]).resolve()
    runder = int(sys.argv[2]) if len(sys.argv) > 2 else 50
    resultat = [tilfeldig_prøve(program, runde) for runde in range(runder)]
    celler, ulike = map(sum, zip(*resultat))
    print(f"Tilfeldig prøve: {ulike} ulike av {celler} celler")
    np.testing.assert_equal(ulike, 0)
    with TemporaryDirectory() as tmp:
        rot = Path(tmp)
        sjø = rot / "sjo.gpkg"
        vatn = rot / "vatn.gpkg"
        # To sjøpolygon deler kanten x=0. Skjeret i vest påverkar begge
        # sider av både kilometergrensa og 4 km-grensa.
        kjelde(
            sjø,
            {
                "Dybdeareal": [
                    bygg.celle(-4000, 6000000, 4000),
                    bygg.celle(0, 6000000, 4000),
                    # Glipe på 1 nm ved x=8500 (støy) og på 1 mm ved x=9000.
                    rektangel(8000, 8500),
                    rektangel(8500.000000001, 9000),
                    rektangel(9000.001, 9500),
                    # Halvt avrundingssteg ved x=10500.
                    rektangel(10000, 10499.99995),
                    rektangel(10500, 11000),
                    # Sjø som startar på ei cellegrense, og endar mot land.
                    rektangel(12000, 12225),
                    # Skrå kant og spiss som går om lag 1e-11 m inn i ei celle (#979).
                    flate("14224.9999 6000000,14300 6000000,14300 6000999.9999,14225.0001 6000999.9999"),
                    rektangel(15000, 15200),
                    # Felleskant på 20 km. Kilometerstripene langt frå endane lagrar
                    # han utan å pakke endepunkta, men skal òg fjerne han (#991).
                    flate("18000 6000000,18100.3 6000000,18102.7 6020000,18000 6020000"),
                    flate("18100.3 6000000,18200 6000000,18200 6020000,18102.7 6020000"),
                    # Like lang kant mot land. Han skil to klassar og skal stå.
                    flate("20000 6000000,20100.3 6000000,20102.7 6020000,20000 6020000"),
                ],
                "Skjær": [ogr.CreateGeometryFromWkt("POINT (-0.5 6001000.5)")],
                "Landareal": [
                    bygg.celle(100, 6000100, 100),
                    # Blir ei linje etter avrunding og fell bort.
                    ogr.CreateGeometryFromWkt(
                        "POLYGON((10100.2 6000500.5,10101.2 6000500.5,10102.2 6000500.50001,10100.2 6000500.5))"
                    ),
                    # Blir runda til x=12225 og rører cella i vest utan overlapp.
                    rektangel(12225.00001, 12300),
                    flate("14100 6000000,14224.9999 6000000,14225.0001 6000999.9999,14100 6000999.9999"),
                    flate("15100 6000000.9999,15100.0001 6000200,15099 6000200"),
                    # Innsjøen med strand på x=16107.7 ligg inne i dette landet (#991).
                    rektangel(16000, 16200),
                    flate("20100.3 6000000,20200 6000000,20200 6020000,20102.7 6020000"),
                ],
                "Tørrfall": [bygg.celle(300, 6000300, 100)],
                "IkkeKartlagtSjømåltOmr": [bygg.celle(500, 6000500, 100)],
            },
        )
        kjelde(vatn, {"Innsjø": [bygg.celle(700, 6000700, 100), rektangel(16050, 16107.7)]})
        subprocess.run([program, "horten", sjø, vatn], cwd=rot, check=True)
        indeks = kontroller(rot)
        kjelder = {"dybdedata": ogr.Open(str(sjø)), "innsjo": ogr.Open(str(vatn))}

        def klasse(x, y):
            return les(rot, indeks, "k", x // 1000, y // 1000)[999 - y % 1000, x % 1000]

        for x, y, k in [
            (-1, 6001000, bygg.SKJER),
            (0, 6000999, bygg.NAER_SKJER),
            (4, 6001000, bygg.NAER_SKJER),
            (5, 6001000, bygg.SJO),
            (0, 6001100, bygg.SJO),
            (150, 6000150, bygg.LAND),
            (350, 6000350, bygg.TORRFALL),
            (550, 6000550, bygg.IKKJE_SJOMALT),
            (750, 6000750, bygg.INNSJO),
            (8499, 6000500, bygg.SJO),
            (8500, 6000500, bygg.SJO),
            (8999, 6000500, bygg.SJO),
            (9000, 6000500, bygg.KYST),
            (9001, 6000500, bygg.SJO),
            (10101, 6000500, bygg.SJO),
            (10499, 6000500, bygg.SJO),
            (10500, 6000500, bygg.SJO),
            (11999, 6000500, bygg.UTAN_DEKNING),
            (12000, 6000500, bygg.SJO),
            (12224, 6000500, bygg.SJO),
            (12225, 6000500, bygg.LAND),
            (14225, 6000499, bygg.KYST),
            (15100, 6000000, bygg.KYST),
            (16106, 6000500, bygg.INNSJO),
            (16107, 6000500, bygg.LAND),
            (18100, 6000500, bygg.SJO),
            (18101, 6010500, bygg.SJO),
            (18102, 6019500, bygg.SJO),
            (20101, 6010500, bygg.KYST),
        ]:
            np.testing.assert_equal(klasse(x, y), k)
            # bygg.py skal gi same klasse frå dei same kjeldene.
            v, s = x // 25 * 25, y // 25 * 25
            fasit = bygg.bygg_klassar({"ramme": [v, s, v + 25, s + 25]}, kjelder, 25832)[0]
            np.testing.assert_equal(fasit[s + 24 - y, x - v], k, f"bygg.py {x} {y}")
        for x, col in [(-1, 159), (0, 0)]:
            g = les(rot, indeks, "g", x, 1500)
            np.testing.assert_array_equal(g[118:122, col], [1, 0, 0, 1])
        np.testing.assert_equal(indeks["m", 2, 6002], "1")
        np.testing.assert_equal((rot / "m2_6002.gz").exists(), False)
        kontroller_pakke(rot, indeks, [sjø, vatn])


if __name__ == "__main__":
    main()
