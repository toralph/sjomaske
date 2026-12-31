"""Samanlikn alle ni klassane og begge bitnivåa i Horten med bygg.py."""

import gzip
import json
from pathlib import Path
import sys
import subprocess
from tempfile import TemporaryDirectory
import numpy as np
import bygg


def les(mappe, indeks, slag, x, y):
    n = 160 if slag == "g" else 1000
    verdi = indeks.get((slag, x, y), "0")
    if verdi != "f":
        return np.full((n, n), int(verdi), np.uint8)
    fil = mappe / f"{slag}{x}_{y}.gz"
    data = np.frombuffer(gzip.decompress(fil.read_bytes()), np.uint8)
    if slag != "k":
        data = np.unpackbits(data)
    return data.reshape(n, n)


def kontroller(mappe):
    indeks = {}
    for linje in (mappe / "indeks.txt").read_text().splitlines():
        slag, x, y, verdi, *storleik = linje.split()
        if verdi == "f":
            sti = mappe / f"{slag}{x}_{y}.gz"
            if storleik != [str(sti.stat().st_size)]:
                raise ValueError(f"Feil storleik for {sti}")
        key = slag, int(x), int(y)
        if key in indeks:
            raise ValueError(f"Duplikat {key}")
        indeks[key] = verdi
    if not indeks:
        raise ValueError("Tom indeks")
    for slag, x, y in indeks:
        if slag == "k" and (
            ("m", x, y) not in indeks or ("g", x // 4, y // 4) not in indeks
        ):
            raise ValueError(f"Manglande bitflis for {x} {y}")
    for slag, x, y in indeks:
        if slag == "k":
            np.testing.assert_array_equal(
                les(mappe, indeks, slag, x, y) == bygg.SJO,
                les(mappe, indeks, "m", x, y),
            )
        if slag == "g":
            maske = np.block(
                [
                    [les(mappe, indeks, "m", x * 4 + i, y * 4 + j) for i in range(4)]
                    for j in reversed(range(4))
                ]
            )
            np.testing.assert_array_equal(
                maske.reshape(160, 25, 160, 25).all(axis=(1, 3)),
                les(mappe, indeks, slag, x, y),
            )
    return indeks


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--indeks":
        indeks = kontroller(Path(sys.argv[2]))
        print("Kontrollerte", len(indeks), "indekspostar")
        return
    grunnlag = json.loads(bygg.GRUNNLAG.read_text())
    rot, program = [Path(s).resolve() for s in sys.argv[1:]]
    bygg.sjekk_inndata(rot, grunnlag)
    stiar = {k["id"]: f'/vsizip/{rot / k["fil"]}/{k["gml"]}' for k in grunnlag["gml"]}
    kjelder = {k: bygg.ogr.Open(v) for k, v in stiar.items()}

    print("stad celler klasseavvik ekstra_sjø manglande_sjø")
    avvik = 0
    with TemporaryDirectory() as tmp:
        mappe = Path(tmp)
        subprocess.run(
            [program, "horten", stiar["dybdedata"], stiar["innsjo"]],
            cwd=mappe,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        indeks = kontroller(mappe)
        # landsmaal les heile kommunen og bygg.py berre polygona i utsnittet.
        # Like klassar viser difor òg at svaret ikkje avheng av utvalet.
        for stad in grunnlag["utsnitt"]:
            fasit = bygg.bygg_klassar(stad, kjelder, grunnlag["epsg"])[0]
            v, s, a, n = stad["ramme"]
            data = np.block(
                [
                    [
                        les(mappe, indeks, "k", x, y)
                        for x in range(v // 1000, (a - 1) // 1000 + 1)
                    ]
                    for y in reversed(range(s // 1000, (n - 1) // 1000 + 1))
                ]
            )
            malt = data[-n % 1000 : -n % 1000 + n - s, v % 1000 : v % 1000 + a - v]
            ulike = np.count_nonzero(malt != fasit)
            avvik += ulike
            print(
                stad["id"],
                fasit.size,
                ulike,
                np.count_nonzero((malt == bygg.SJO) & (fasit != bygg.SJO)),
                np.count_nonzero((malt != bygg.SJO) & (fasit == bygg.SJO)),
            )
    if avvik:
        raise SystemExit(f"{avvik} celler har ulik klasse i landsmaal og bygg.py")


if __name__ == "__main__":
    main()
