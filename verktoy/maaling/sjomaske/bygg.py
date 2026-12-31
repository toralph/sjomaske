"""Bygg innhaldsadresserte fliser for Horisont-piloten frå frosne kjeldefiler."""

import argparse
import base64
import gzip
import hashlib
import json
import math
from pathlib import Path
from platform import python_version
from tempfile import NamedTemporaryFile
import zlib

import numpy as np
from osgeo import gdal, ogr

from skjermargin import RADIUS_M, merk_skjer


ROT = Path(__file__).resolve().parents[3]
GRUNNLAG = Path(__file__).with_name("grunnlag.json")
UTAN_DEKNING, SJO, INNSJO, LAND, TORRFALL, SKJER, KYST, IKKJE_SJOMALT, NAER_SKJER = range(9)
# Ny klasse kjem sist, så indeksane til dei eldre klassane står fast (#891).
KLASSAR = [
    "utan_dekning", "stadfesta_sjo", "innsjo", "land", "torrfall",
    "skjer", "uavklart_kyst", "ikkje_sjomalt", "naer_skjer",
]
# Ei celle som ligg heilt inne i fleire av desse, får den første klassen i lista.
# Same rekkjefølgje som classify() i landsmaal.cpp.
PRIORITET = (INNSJO, TORRFALL, IKKJE_SJOMALT, LAND)
DJUPNELAG = {
    SJO: "Dybdeareal",
    LAND: "Landareal",
    TORRFALL: "Tørrfall",
    IKKJE_SJOMALT: "IkkeKartlagtSjømåltOmr",
}

# FileGDB-kjelda til landsbygget lagrar koordinatar med 0,1 mm presisjon. GML har
# opptil ti desimalar, og då kan to polygon som deler ein kant, få ei glipe på
# nokre nanometer mellom seg (#666, ADR-0050).
SKALA = 10_000

gdal.UseExceptions()
ogr.UseExceptions()


def sjekksum(sti):
    with sti.open("rb") as fil:
        return hashlib.file_digest(fil, "sha256").hexdigest()


def kjeldefiler(grunnlag):
    return grunnlag["gml"] + [tiff for stad in grunnlag["utsnitt"] for tiff in stad["tiff"]]


def sjekk_inndata(mappe, grunnlag):
    for kjelde in kjeldefiler(grunnlag):
        sti = mappe / kjelde["fil"]
        if sjekksum(sti) != kjelde["sha256"]:
            raise ValueError(f"Feil sjekksum for {sti.name}")


def celle(x, y, steg):
    return ogr.CreateGeometryFromWkt(
        f"POLYGON(({x} {y},{x + steg} {y},{x + steg} {y + steg},{x} {y + steg},{x} {y}))"
    )


def les_geometri(datasett, namn, ramme, epsg):
    resultat = []
    for lag_namn in namn:
        lag = datasett.GetLayerByName(lag_namn)
        if lag is None:
            continue
        if lag.GetSpatialRef().GetAuthorityCode(None) != str(epsg):
            raise ValueError(f"Feil kjeldesone i {lag_namn}")
        lag.SetSpatialFilterRect(*ramme)
        for objekt in lag:
            geometri = objekt.GetGeometryRef()
            if geometri is None or geometri.IsEmpty():
                continue
            if not geometri.IsValid():
                raise ValueError(f"Ugyldig kjeldegeometri i {lag_namn}, FID {objekt.GetFID()}")
            resultat.append(geometri.Clone())
    return resultat


def avrund_koordinat(verdi):
    """Rund til 0,1 mm som llround i landsmaal.cpp: skaler først, halve steg
    vekk frå null. round() i Python ville gitt andre svar på halve steg."""
    rest, heiltal = math.modf(verdi * SKALA)
    if abs(rest) >= 0.5:
        heiltal += math.copysign(1, rest)
    return int(heiltal)


def fell_saman(punkt):
    """Om alle punkta (i heile steg) ligg på éi linje, så ringen ikkje har areal."""
    x0, y0 = punkt[0]
    x1, y1 = next((p for p in punkt if p != punkt[0]), punkt[0])
    return all((x1 - x0) * (y - y0) == (y1 - y0) * (x - x0) for x, y in punkt)


def avrund(geometri):
    """Kopi av eit polygon eller multipolygon med koordinatar i heile steg på 0,1 mm.

    Heiltala blir lagra eksakt, så ein kant på ei cellegrense ligg nøyaktig der.

    Utan avrunding avgjer støy i GML-koordinatane om unionen får ei glipe
    mellom to djupneareal, og svaret varierer med kor mange polygon som er med.
    Ringar som fell saman til ei linje eller eit punkt, blir utelatne, som i
    landsmaal.cpp."""
    if geometri.GetGeometryName() == "MULTIPOLYGON":
        samla = ogr.Geometry(ogr.wkbMultiPolygon)
        for flate in geometri:
            avrunda = avrund(flate)
            if not avrunda.IsEmpty():
                samla.AddGeometry(avrunda)
        return samla
    if geometri.GetGeometryName() != "POLYGON":
        raise ValueError(f"Venta polygon, fekk {geometri.GetGeometryName()}")
    polygon = ogr.Geometry(ogr.wkbPolygon)
    for nummer, ring in enumerate(geometri):
        punkt = []
        for i in range(ring.GetPointCount()):
            xy = avrund_koordinat(ring.GetX(i)), avrund_koordinat(ring.GetY(i))
            if not punkt or xy != punkt[-1]:
                punkt.append(xy)
        if fell_saman(punkt):
            if nummer == 0:
                return polygon
            continue
        ny = ogr.Geometry(ogr.wkbLinearRing)
        for x, y in punkt:
            ny.AddPoint_2D(x, y)
        polygon.AddGeometry(ny)
    if not polygon.IsValid():
        raise ValueError("Avrundinga gav ugyldig geometri")
    return polygon


def førebu_geometri(geometriar):
    samla = ogr.Geometry(ogr.wkbMultiPolygon)
    for geometri in map(avrund, geometriar):
        if geometri.GetGeometryName() == "MULTIPOLYGON":
            for flate in geometri:
                samla.AddGeometry(flate)
        else:
            samla.AddGeometry(geometri)
    ferdig = samla.UnionCascaded()
    # Den førebudde geometrien brukar originalen under oppslag.
    return ferdig, ferdig.CreatePreparedGeometry()


def les_skjer(datasett, ramme, epsg):
    """Skjerpunkt og skjerpunkt i sjø innanfor ramma.

    Eit skjer ligg i sjø når det ikkje ligg strengt inne i eit land- eller
    tørrfallpolygon. Skjer på kanten av eit slikt polygon får difor margin
    (ADR-0048, #891). Kvar flate blir sjekka for seg, utan union: ein union
    fjernar felleskanten mellom land og tørrfall, og eit skjer på den kanten
    ville då rekna seg som inne i polygonet og miste marginen."""
    punkt = les_geometri(datasett, ["Skjær"], ramme, epsg)
    if not punkt:
        return [], []
    flater = [
        flate.CreatePreparedGeometry()
        for flate in les_geometri(datasett, ["Landareal", "Tørrfall"], ramme, epsg)
    ]
    alle, i_sjo = [], []
    for geometri in punkt:
        xy = (geometri.GetX(), geometri.GetY())
        alle.append(xy)
        if not any(flate.Contains(geometri) for flate in flater):
            i_sjo.append(xy)
    return alle, i_sjo


def overlappar(rute, areal, kode):
    """Om flata dekkjer ein del av cella. Kontakt langs kanten eller i eit hjørne
    tel ikkje (ADR-0050), same regel som edges() i landsmaal.cpp."""
    samla, førebudd = areal[kode]
    # Contains er rask på førebudd geometri og avgjer dei fleste cellene.
    return førebudd.Contains(rute) or (førebudd.Intersects(rute) and not samla.Touches(rute))


def _klasse_for_rute(rute, areal):
    for kode in PRIORITET:
        if kode in areal and areal[kode][1].Contains(rute):
            return kode
    treff = [kode for kode in areal if overlappar(rute, areal, kode)]
    if treff == [SJO] and areal[SJO][1].Contains(rute):
        return SJO
    return KYST if treff else UTAN_DEKNING


def klasse(x, y, steg, areal):
    """Klassen til cella med sørvesthjørne (x, y) og sidelengd steg, i meter."""
    return _klasse_for_rute(celle(x * SKALA, y * SKALA, steg * SKALA), areal)


def grovklasse(x, y, areal):
    """Klassen til ei 5 m-celle, eller KYST når ho må delast i 1 m-celler.

    Ei celle heilt inne i land kan bli kryssa av ei innsjøstrand. Då er nokre av
    1 m-cellene innsjø, så ein klasse gjeld heile cella berre når ingen klasse med
    høgare prioritet overlappar henne (#991)."""
    rute = celle(x * SKALA, y * SKALA, 5 * SKALA)
    kode = _klasse_for_rute(rute, areal)
    if kode in PRIORITET:
        hogare = PRIORITET[: PRIORITET.index(kode)]
        if any(k in areal and overlappar(rute, areal, k) for k in hogare):
            return KYST
    return kode


def grovramme(stad):
    vest, sør, aust, nord = stad["ramme"]
    # Same 25 m-justerte ramme som i det opphavlege pilotopptaket.
    return vest // 25 * 25, sør // 25 * 25, (aust + 24) // 25 * 25, (nord + 24) // 25 * 25


def skjer_for_flis(stad, kjelder, epsg):
    """Skjer som kan påverke flisa: ramma pluss marginen, så skjer like utanfor
    flisa også gir margin inn i henne."""
    v5, s5, a5, n5 = grovramme(stad)
    return les_skjer(kjelder["dybdedata"], (v5 - RADIUS_M, s5 - RADIUS_M, a5 + RADIUS_M, n5 + RADIUS_M), epsg)


def bygg_klassar(stad, kjelder, epsg):
    vest, sør, aust, nord = stad["ramme"]
    v5, s5, a5, n5 = ramme = grovramme(stad)
    oppslag = [
        (kode, kjelder["dybdedata"], [lag]) for kode, lag in DJUPNELAG.items()
    ] + [(INNSJO, kjelder["innsjo"], ["Innsjø", "InnsjøRegulert"])]
    areal = {}
    for kode, datasett, lag in oppslag:
        geometriar = les_geometri(datasett, lag, ramme, epsg)
        if geometriar:
            areal[kode] = førebu_geometri(geometriar)

    grovmaska = np.empty(((n5 - s5) // 5, (a5 - v5) // 5), dtype=np.uint8)
    for rad, kolonne in np.ndindex(grovmaska.shape):
        grovmaska[rad, kolonne] = grovklasse(v5 + 5 * int(kolonne), n5 - 5 * (int(rad) + 1), areal)

    rad = np.arange(nord - sør)
    kolonne = np.arange(aust - vest)
    klassar = grovmaska[np.ix_((n5 - nord + rad) // 5, (vest - v5 + kolonne) // 5)]
    for y, x in np.argwhere(klassar == KYST):
        klassar[y, x] = klasse(vest + int(x), nord - int(y) - 1, 1, areal)
    # Skjer og margin kjem til slutt, på 1 m. Ei celle som er sjø på 5 m, er
    # sjø i alle 1 m-cellene sine, så grovsteget treng ikkje vite om skjera.
    skjerpunkt, sjoskjer = skjer_for_flis(stad, kjelder, epsg)
    merk_skjer(klassar, vest, nord, skjerpunkt, sjoskjer, SJO, SKJER, NAER_SKJER)
    return klassar, skjerpunkt, sjoskjer


def bygg_filer(grunnlag, mappe):
    kjelder = {
        kjelde["id"]: ogr.Open(f'/vsizip/{mappe / kjelde["fil"]}/{kjelde["gml"]}')
        for kjelde in grunnlag["gml"]
    }
    pakka_fliser = {}
    fliser = []
    skjer = {}
    for stad in grunnlag["utsnitt"]:
        if not stad["flis"]:
            continue
        klassar, alle, i_sjo = bygg_klassar(stad, kjelder, grunnlag["epsg"])
        sjosett = set(i_sjo)
        skjer[stad["id"]] = [[x, y, (x, y) in sjosett] for x, y in alle]
        pakka = gzip.compress(klassar.tobytes(), compresslevel=9, mtime=0)
        hashbyte = hashlib.sha256(pakka).digest()
        fil = f'{stad["id"]}-{hashbyte.hex()[:16]}.bin'
        pakka_fliser[fil] = pakka
        fliser.append({
            "id": stad["id"],
            "fil": fil,
            "ramme": stad["ramme"],
            "integritet": "sha256-" + base64.b64encode(hashbyte).decode(),
        })

    innhald = {
        "epsg": grunnlag["epsg"],
        "celleM": 1,
        "hogdekjelde": grunnlag["hogde"]["kjelde"],
        "klassar": KLASSAR,
        "fliser": fliser,
    }
    # Nye maskekjelder og endra flisinnhald gir ei ny generasjon. Høgdeutsnitta
    # til målinga påverkar ikkje maska og er difor ikkje med.
    identitet = {
        "format": 2,
        "kjelder": {kjelde["fil"]: kjelde["sha256"] for kjelde in grunnlag["gml"]},
        **innhald,
    }
    versjon = hashlib.sha256(json.dumps(identitet, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    flismappe = ROT / "public" / "sjomaske-pilot" / versjon[:16]
    filer = {flismappe / fil: pakka for fil, pakka in pakka_fliser.items()}
    data = {
        "versjon": versjon,
        **innhald,
        "referanseKodeCommit": grunnlag["referanseKodeCommit"],
        "kreditering": "Kartverket – Sjøkart – Dybdedata og N50 Kartdata, CC BY 4.0. Bearbeidde som rastermaske.",
    }
    modul = "// Generert med verktoy/maaling/sjomaske/bygg.py (#666).\n"
    modul += "export default " + json.dumps(data, ensure_ascii=False, indent=2) + ";\n"
    filer[ROT / "src" / "sjomaske-pilot-data.js"] = modul.encode()
    # Skjerpunkta for Node-testen av flisene (tests/sjomaske-skjer.test.mjs).
    fixture = {
        "kjelde": "Kartverket – Sjøkart – Dybdedata, CC BY 4.0. Skjerpunkt rundt pilotflisene, generert av bygg.py (#891).",
        "versjon": versjon,
        "radiusM": RADIUS_M,
        "felt": ["x", "y", "iSjo"],
        "fliser": skjer,
    }
    tekst = json.dumps(fixture, ensure_ascii=False, indent=1) + "\n"
    filer[ROT / "tests" / "fixtures" / "sjomaske-skjer.json"] = tekst.encode()
    return filer


def vis_byggjemiljo():
    geos = f"{ogr.GetGEOSVersionMajor()}.{ogr.GetGEOSVersionMinor()}.{ogr.GetGEOSVersionMicro()}"
    print(
        f"Byggjemiljøet brukar Python {python_version()}, NumPy {np.__version__}, "
        f"GDAL {gdal.VersionInfo('RELEASE_NAME')}, GEOS {geos} og zlib {zlib.ZLIB_RUNTIME_VERSION}."
    )
    print(f"Byggjeskriptet har SHA-256 {sjekksum(Path(__file__))}.")


def publiser_filer(filer, sjekk):
    statiske_filer = [sti for sti in filer if sti.suffix == ".bin"]
    for sti in statiske_filer:
        if sti.exists() and sti.read_bytes() != filer[sti]:
            raise ValueError(f"Innhaldet er endra under innhaldsadressa {sti.relative_to(ROT)}")
    for sti, data in filer.items():
        if sti.exists() and sti.read_bytes() == data:
            print(f"Bitlik {sti.relative_to(ROT)}")
        elif sjekk:
            raise ValueError(f"Bygget avvik frå {sti.relative_to(ROT)}")
        else:
            sti.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=sti.parent, delete=False) as temp:
                mellombels = Path(temp.name)
                try:
                    temp.write(data)
                    temp.close()
                    # NamedTemporaryFile gir 0600; flisene skal vere lesbare for alle
                    # (t.d. for opplasting etter bygg i container som root).
                    mellombels.chmod(0o644)
                    mellombels.replace(sti)
                finally:
                    mellombels.unlink(missing_ok=True)
            print(f"Skreiv {sti.relative_to(ROT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inndata", type=Path, help="mappe med dei frosne kjeldefilene frå grunnlag.json")
    parser.add_argument("--sjekk", action="store_true", help="samanlikn med flisene og manifestet i arbeidskopien")
    val = parser.parse_args()
    grunnlag = json.loads(GRUNNLAG.read_text(encoding="utf-8"))
    mappe = val.inndata.resolve()
    vis_byggjemiljo()
    sjekk_inndata(mappe, grunnlag)
    publiser_filer(bygg_filer(grunnlag, mappe), val.sjekk)


if __name__ == "__main__":
    main()
