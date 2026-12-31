import gzip
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
from tempfile import TemporaryDirectory
import time
import unittest

sys.path.insert(0, str(Path(__file__).parent))
import last_opp  # noqa: E402
import pakk  # noqa: E402

INDEKS = """k -23 6466 f 5
m -23 6466 f 5
k -22 6466 1
m -22 6466 1
k -18 6463 f 5
m -18 6463 0
k 101 6463 3
m 101 6463 0
g -6 1616 f 5
g -5 1615 1
"""


class Avvist(Exception):
    """Same form som botocore.exceptions.ClientError ved 412."""

    response = {"ResponseMetadata": {"HTTPStatusCode": 412}}


class FalskR2:
    def __init__(self):
        self.filer, self.rekkje, self.feil_etter = {}, [], None
        self.foer_skriving = lambda nykel: None  # for å spele ein samtidig opplastar

    def get_paginator(self, _):
        return self

    def paginate(self, Bucket, Prefix):
        yield {"Contents": [{"Key": k, "ETag": f'"{hashlib.md5(v).hexdigest()}"'}
                            for k, v in self.filer.items() if k.startswith(Prefix)]}

    def get_object(self, Bucket, Key):
        return {"Body": io.BytesIO(self.filer[Key])}

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, IfMatch=None, **_):
        if self.feil_etter is not None and len(self.filer) >= self.feil_etter:
            raise OSError("brot")
        self.foer_skriving(Key)
        gammal = self.filer.get(Key)
        if (IfNoneMatch and gammal is not None) or (
                IfMatch and (gammal is None or IfMatch != f'"{hashlib.md5(gammal).hexdigest()}"')):
            raise Avvist
        self.filer[Key] = Body
        self.rekkje.append(Key)


class Publisering(unittest.TestCase):
    def setUp(self):
        self.mappe = TemporaryDirectory()
        self.addCleanup(self.mappe.cleanup)
        rot = Path(self.mappe.name)
        self.ut, self.pakke, self.kjelde = rot / "ut", rot / "pakke", rot / "kjelde.zip"
        self.ut.mkdir()
        self.kjelde.write_bytes(b"kjelde")
        (self.ut / "indeks.txt").write_text(INDEKS)
        for linje in INDEKS.splitlines():
            slag, x, y, v = linje.split()[:4]
            if v == "f":
                (self.ut / f"{slag}{x}_{y}.gz").write_bytes(f"{slag}{x}"[:5].encode())

    def pakk(self, omrade="0000_Norge", mappe=None):
        return pakk.pakk(self.ut, mappe or self.pakke, omrade, [self.kjelde])

    def test_indeksen_gir_same_svar_som_byggjaren(self):
        self.pakk()
        info = json.loads((self.pakke / "maske" / "generasjon.json").read_text())
        fasit = pakk.les_indeks(INDEKS)
        for slag, (namn, _, _) in pakk.NIVAA.items():
            data = gzip.decompress((self.pakke / "maske" / f"{namn}.indeks").read_bytes())
            nett = info["nivaa"][namn]
            for y in range(nett["nord"] - nett["rader"] - 1, nett["nord"] + 3):
                for x in range(nett["vest"] - 2, nett["vest"] + nett["kolonnar"] + 6):
                    venta = {"f": 2, "1": 1}.get(fasit[slag].get((x, y)), 0)
                    self.assertEqual(pakk.slaa_opp(data, nett, x, y), venta, (namn, x, y))

    def test_filer_og_klassearkiv(self):
        self.pakk()
        self.assertEqual([p.name for p in (self.pakke / "maske" / "1m").iterdir()], ["-23_6466.bin"])
        with tarfile.open(self.pakke / "klassar" / "-1_64.tar") as tar:
            self.assertEqual(tar.getnames(), ["-23_6466.bin", "-18_6463.bin"])
            self.assertEqual(tar.extractfile("-18_6463.bin").read(), b"k-18")

    def test_ny_kjelde_med_same_innhald_gir_same_generasjon(self):
        rot = self.pakke.parent
        a = self.pakk()
        self.kjelde.write_bytes(b"ny")
        self.assertEqual(a, self.pakk(mappe=rot / "b"))

    def test_klasseendring_roerer_ikkje_maska_men_sjoeendring_gjer(self):
        rot = self.pakke.parent
        gen, klassar = self.pakk()
        (self.ut / "k-18_6463.gz").write_bytes(b"innsj")
        gen2, klassar2 = self.pakk(mappe=rot / "b")
        self.assertEqual(gen, gen2)
        self.assertNotEqual(klassar, klassar2)
        (self.ut / "indeks.txt").write_text(INDEKS.replace("m -18 6463 0", "m -18 6463 1"))
        self.assertNotEqual(gen, self.pakk(mappe=rot / "c")[0])

    def test_opplasting_kan_takast_opp_att_og_avsluttar_sist(self):
        gen, klassar = self.pakk()
        r2 = FalskR2()
        r2.feil_etter = 3
        with self.assertRaises(OSError):
            last_opp.last_opp(r2, "b", self.pakke, True, traadar=1)
        self.assertFalse(any(k.endswith(".json") for k in r2.filer))
        r2.feil_etter = None
        last_opp.last_opp(r2, "b", self.pakke, True, traadar=1)
        self.assertEqual([k for k in r2.rekkje if k.endswith(".json")], [
            f"sjomaske/v1/g{gen}/generasjon.json",
            f"sjomaske/v1/klassar/k{klassar}/generasjon.json",
            "sjomaske/v1/gjeldande.json",
        ])
        self.assertEqual(r2.rekkje[-1], "sjomaske/v1/gjeldande.json")
        self.assertEqual(len(r2.rekkje), len(set(r2.rekkje)))

    def test_uendra_generasjon_blir_ikkje_lasta_opp_paa_nytt(self):
        self.pakk()
        r2 = FalskR2()
        last_opp.last_opp(r2, "b", self.pakke, traadar=1)
        foer, r2.rekkje = dict(r2.filer), []
        self.kjelde.write_bytes(b"ny")
        ny = self.pakke.parent / "b"
        self.pakk(mappe=ny)
        last_opp.last_opp(r2, "b", ny, traadar=1)
        self.assertEqual((r2.filer, r2.rekkje), (foer, []))

    def test_skriv_aldri_over(self):
        gen, _ = self.pakk()
        r2 = FalskR2()
        r2.filer[f"sjomaske/v1/g{gen}/1m.indeks"] = b"anna"
        with self.assertRaises(ValueError):
            last_opp.last_opp(r2, "b", self.pakke)
        self.assertEqual(r2.rekkje, [])

    def test_fylke_kan_ikkje_bli_gjeldande(self):
        self.pakk("11_Rogaland")
        r2 = FalskR2()
        with self.assertRaises(ValueError):
            last_opp.last_opp(r2, "b", self.pakke, True)
        self.assertEqual(r2.filer, {})

    def test_endra_lokal_fil_blir_ikkje_publisert(self):
        self.pakk()
        (self.pakke / "maske" / "1m" / "-23_6466.bin").write_bytes(b"anna")
        r2 = FalskR2()
        with self.assertRaises(ValueError):
            last_opp.last_opp(r2, "b", self.pakke, True)
        self.assertEqual(r2.filer, {})

    def test_klassar_fraa_ei_anna_maske_blir_avviste(self):
        self.pakk()
        (self.ut / "indeks.txt").write_text(INDEKS.replace("m -18 6463 0", "m -18 6463 1"))
        ny = self.pakke.parent / "b"
        self.pakk(mappe=ny)
        (ny / "klassar").rename(ny / "gamle")
        (self.pakke / "klassar").rename(ny / "klassar")
        with self.assertRaises(ValueError):
            last_opp.last_opp(FalskR2(), "b", ny)

    def test_oeydelagt_manifest_i_r2_blir_ikkje_gjeldande(self):
        gen, _ = self.pakk()
        r2 = FalskR2()
        last_opp.last_opp(r2, "b", self.pakke)
        for innhald in (b"tull", b"[]", b'{"generasjon": "anna"}'):
            r2.filer[f"sjomaske/v1/g{gen}/generasjon.json"] = innhald
            with self.assertRaises(ValueError):
                last_opp.last_opp(r2, "b", self.pakke, True)
        self.assertNotIn("sjomaske/v1/gjeldande.json", r2.filer)

    def test_samtidig_opplastar_blir_ikkje_overskriven(self):
        gen, _ = self.pakk()
        nykel = f"sjomaske/v1/g{gen}/1m.indeks"
        r2 = FalskR2()
        r2.foer_skriving = lambda k: k == nykel and r2.filer.setdefault(k, b"anna")
        with self.assertRaises(ValueError):
            last_opp.last_opp(r2, "b", self.pakke, traadar=1)
        self.assertEqual(r2.filer[nykel], b"anna")
        self.assertFalse(any(k.endswith(".json") for k in r2.filer))

    def test_samtidig_opplastar_med_same_innhald_er_greitt(self):
        self.pakk()
        a, b = FalskR2(), FalskR2()
        last_opp.last_opp(a, "b", self.pakke, traadar=1)
        b.foer_skriving = lambda k: k in a.filer and b.filer.setdefault(k, a.filer[k])
        last_opp.last_opp(b, "b", self.pakke, traadar=1)
        self.assertEqual(b.filer, a.filer)

    def test_annan_aktivering_undervegs_blir_oppdaga(self):
        self.pakk()
        peikar = "sjomaske/v1/gjeldande.json"
        for foer in (None, b"gammal"):
            r2 = FalskR2()
            if foer:
                r2.filer[peikar] = foer
            r2.foer_skriving = lambda k: k.endswith("1m.indeks") and r2.filer.update({peikar: b"annan"})
            with self.assertRaises(ValueError):
                last_opp.last_opp(r2, "b", self.pakke, True, traadar=1)
            self.assertEqual(r2.filer[peikar], b"annan")

    def test_stoppar_koen_ved_foerste_feil(self):
        self.pakk()
        r2 = FalskR2()
        forsoek = []

        def feil(nykel):
            forsoek.append(nykel)
            time.sleep(0.05)
            raise OSError("brot")

        r2.foer_skriving = feil
        with self.assertRaises(OSError):
            last_opp.last_opp(r2, "b", self.pakke, traadar=1)
        self.assertLess(len(forsoek), 3)  # maska har tre filer

    def test_ny_landflis_utanfor_gir_same_maske(self):
        gen, _ = self.pakk()
        (self.ut / "indeks.txt").write_text(INDEKS + "k 500 7000 3\nm 500 7000 0\ng 30 1800 0\n")
        self.assertEqual(self.pakk(mappe=self.pakke.parent / "b")[0], gen)

    def test_nivaa_utan_sjoe(self):
        data, nett = pakk.pakk_nivaa({(1, 2): "0"})
        self.assertEqual((data, nett["kolonnar"], nett["rader"]), (b"", 0, 0))
        self.assertEqual(pakk.slaa_opp(data, nett, 1, 2), pakk.UTAN)


if __name__ == "__main__":
    unittest.main()
