"""Pakk resultatet frå `landsmaal fgdb-filer` til generasjonar for R2 (kartapp #892, ADR-0048 og ADR-0053).

Bruk: pakk.py <resultatmappe> <ny mappe> <område> <kjeldefil> [<kjeldefil> …]

maske/ er det appen les:
  1m/{x}_{y}.bin, 25m/{x}_{y}.bin   1 bit per celle, gzip. Berre blanda fliser.
  1m.indeks, 25m.indeks             2 bit per flis, gzip: 0 utan sjø, 1 heilt sjø, 2 har fil.
  generasjon.json                   Rutenett, format, kjelder og kreditering. Blir lasta opp sist.
klassar/ er grunnlaget for kontroll og seinare analysar:
  {X}_{Y}.tar                       8 bit-klassane, samla per 100 × 100 km.
  indeks.txt.gz                     Full indeks frå byggjaren, òg med klassen til einsarta fliser.
  generasjon.json                   Kjelder, og kva maskegenerasjon klassane høyrer til.

Kvar del får generasjon etter sitt eige innhald. Ei ny kjeldefil som gir same maske, gir då same
maskegenerasjon, også når klassane (til dømes ein innsjø) er endra.
"""

import gzip
import io
import json
import os
from pathlib import Path
import sys
import tarfile

import numpy as np

from generasjon import EPSG, FORMAT, SLUTT, innhaldssum, kontroller, sjekksum  # noqa: F401

KLASSEBLOKK = 100  # kilometerfliser per side
NIVAA = {"m": ("1m", 1, 1000), "g": ("25m", 25, 4000)}
UTAN, SJO, FIL = 0, 1, 2
BYGGJAR = Path(__file__).resolve().parents[1] / "maaling" / "sjomaske" / "landsmaal.cpp"


def les_indeks(tekst):
    """Gir {slag: {(x, y): verdi}}, der verdi er 'f' for fil eller ein konstant klasse."""
    ut = {"m": {}, "g": {}, "k": {}}
    for linje in tekst.splitlines():
        slag, x, y, verdi = linje.split()[:4]
        key = int(x), int(y)
        if key in ut[slag]:
            raise ValueError(f"Duplikat {slag} {key}")
        ut[slag][key] = verdi
    if not all(ut.values()):
        raise ValueError("Indeksen manglar minst eitt nivå")
    return ut


def pakk_nivaa(fliser):
    """2 bit per flis, radvis frå nord, mest signifikante bit først. Rader er fylte til heile byte.

    Nettet dekkjer berre fliser med sjø, så ei ny flis med berre land ikkje gir ny generasjon.
    """
    fliser = {k: v for k, v in fliser.items() if v != "0"}
    if not fliser:
        return b"", {"vest": 0, "nord": 0, "kolonnar": 0, "rader": 0}
    xs, ys = zip(*fliser)
    x0, y1 = min(xs), max(ys)
    kol, rad = max(xs) - x0 + 1, y1 - min(ys) + 1
    verdiar = np.zeros((rad, (kol + 3) // 4 * 4), np.uint8)
    for (x, y), v in fliser.items():
        verdiar[y1 - y, x - x0] = FIL if v == "f" else {"1": SJO}[v]
    v = verdiar.reshape(rad, -1, 4)
    data = v[..., 0] << 6 | v[..., 1] << 4 | v[..., 2] << 2 | v[..., 3]
    return data.astype(np.uint8).tobytes(), {
        "vest": x0, "nord": y1, "kolonnar": kol, "rader": rad,
    }


def slaa_opp(data, nett, x, y):
    """Referanse for klienten: verdien til flis (x, y). Utanfor nettet er det ikkje stadfesta sjø."""
    k, r = x - nett["vest"], nett["nord"] - y
    if not (0 <= k < nett["kolonnar"] and 0 <= r < nett["rader"]):
        return UTAN
    byte = data[r * ((nett["kolonnar"] + 3) // 4) + k // 4]
    return byte >> (6 - 2 * (k % 4)) & 3


def skriv_klassar(kjelde, maal, fliser):
    blokker = {}
    for (x, y), v in fliser.items():
        if v == "f":
            blokker.setdefault((x // KLASSEBLOKK, y // KLASSEBLOKK), []).append((x, y))
    maal.mkdir(parents=True)
    for (bx, by), liste in blokker.items():
        with tarfile.open(maal / f"{bx}_{by}.tar", "w", format=tarfile.USTAR_FORMAT) as tar:
            for x, y in sorted(liste):
                data = (kjelde / f"k{x}_{y}.gz").read_bytes()
                info = tarfile.TarInfo(f"{x}_{y}.bin")  # utan tid og eigar, så arkivet er bitlikt
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return len(blokker)


def merk(mappe, fast, kjelder):
    """Skriv generasjon.json. Berre `fast` og filinnhaldet avgjer generasjonen; kjelder er opplysning."""
    sha = innhaldssum(mappe, fast)
    (mappe / SLUTT).write_text(json.dumps({
        "generasjon": sha[:16], "sha256": sha, **fast, "byggjar": sjekksum(BYGGJAR), "kjelder": kjelder,
        "kreditering": "© Kartverket, Sjøkart – Dybdedata og N50 Kartdata, CC BY 4.0. Bearbeidde som rastermaske.",
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return sha[:16]


def pakk(kjelde, maal, omrade, kjeldefiler):
    raa = (kjelde / "indeks.txt").read_bytes()
    indeks = les_indeks(raa.decode())
    maske, klassar = maal / "maske", maal / "klassar"
    maske.mkdir(parents=True)
    nivaa = {}
    for slag, (namn, celle, flis) in NIVAA.items():
        data, nett = pakk_nivaa(indeks[slag])
        (maske / f"{namn}.indeks").write_bytes(gzip.compress(data, 9, mtime=0))
        (maske / namn).mkdir()
        tal = 0
        for (x, y), v in indeks[slag].items():
            if v == "f":
                os.link(kjelde / f"{slag}{x}_{y}.gz", maske / namn / f"{x}_{y}.bin")
                tal += 1
        nivaa[namn] = {"celleM": celle, "flisM": flis, **nett, "filer": tal}
    skriv_klassar(kjelde, klassar, indeks["k"])
    (klassar / "indeks.txt.gz").write_bytes(gzip.compress(raa, 9, mtime=0))

    kjelder = {Path(f).name: sjekksum(f) for f in kjeldefiler}
    felles = {"format": FORMAT, "omrade": omrade, "epsg": EPSG}
    # dtmGenerasjon blir fylt ut når høgdedata har eigne generasjonar (kartapp #265).
    gen = merk(maske, {**felles, "dtmGenerasjon": None, "nivaa": nivaa}, kjelder)
    klassegen = merk(klassar, {**felles, "blokkKm": KLASSEBLOKK, "maske": gen}, kjelder)
    return gen, klassegen


if __name__ == "__main__":
    if len(sys.argv) < 5:
        sys.exit(__doc__)
    print("Maske- og klassegenerasjon:", *pakk(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4:]))
