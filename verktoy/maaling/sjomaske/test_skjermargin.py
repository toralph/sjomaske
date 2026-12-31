"""Testar for skjer og skjermargin i sjømaska (#891, ADR-0048).

Køyr frå reporota: python3 -m unittest discover -s verktoy/maaling/sjomaske -p 'test_*.py'
Dei reine reglane treng berre NumPy. Testane av kva skjer som ligg i sjø
treng GDAL-bindingane og blir hoppa over utan dei.
"""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from skjermargin import celle_for_punkt, innanfor_margin, merk_skjer  # noqa: E402

try:
    from osgeo import ogr, osr
    import bygg
except ImportError:  # pragma: no cover
    ogr = None

UT, SJO, INNSJO, LAND, TORR, SKJER, KYST, IKKJE, NAER = range(9)
VEST, NORD = 1000, 2000


def raster(breidd=20, hoegd=20, klasse=SJO):
    return np.full((hoegd, breidd), klasse, dtype=np.uint8)


def celle(klassar, x0, y0):
    """Klassen til cella med sørvestre hjørne (x0, y0)."""
    return klassar[NORD - y0 - 1, x0 - VEST]


class Skjercelle(unittest.TestCase):
    def test_punkt_inne_i_cella(self):
        self.assertEqual(celle_for_punkt(1003.4, 1995.6, VEST, NORD), (4, 3))

    def test_punkt_på_cellegrense_gir_éi_celle_aust_og_nord(self):
        self.assertEqual(celle_for_punkt(1003.0, 1995.0, VEST, NORD), (4, 3))
        klassar = merk_skjer(raster(), VEST, NORD, [(1003.0, 1995.0)], [], SJO, SKJER, NAER)
        self.assertEqual(int((klassar == SKJER).sum()), 1)
        self.assertEqual(celle(klassar, 1003, 1995), SKJER)

    def test_skjer_vinn_over_alle_klassar(self):
        klassar = merk_skjer(raster(klasse=LAND), VEST, NORD, [(1005.5, 1990.5)], [], SJO, SKJER, NAER)
        self.assertEqual(celle(klassar, 1005, 1990), SKJER)

    def test_skjer_utanfor_rasteret_blir_ikkje_skrive(self):
        klassar = merk_skjer(raster(), VEST, NORD, [(998.5, 1990.5)], [], SJO, SKJER, NAER)
        self.assertEqual(int((klassar == SKJER).sum()), 0)


class Margin(unittest.TestCase):
    def test_avstand_til_celle(self):
        self.assertTrue(innanfor_margin(0.5, 0.5, 0, 0))  # punktet i cella
        self.assertTrue(innanfor_margin(0, 0, 3, 4))  # hjørnet nøyaktig 5 m unna: tangerer
        self.assertFalse(innanfor_margin(0, 0, 3, 4.001))
        self.assertTrue(innanfor_margin(0, 0, 5, -0.5))  # kanten nøyaktig 5 m unna
        self.assertFalse(innanfor_margin(0, 0, 5.001, -0.5))

    def test_marginen_er_ein_sirkel_med_tangerande_celler(self):
        punkt = (1010.0, 1990.0)
        klassar = merk_skjer(raster(30, 30), VEST, NORD, [], [punkt], SJO, SKJER, NAER)
        for rad, kolonne in np.ndindex(klassar.shape):
            x0, y0 = VEST + kolonne, NORD - rad - 1
            dx = max(x0 - punkt[0], 0, punkt[0] - (x0 + 1))
            dy = max(y0 - punkt[1], 0, punkt[1] - (y0 + 1))
            venta = NAER if dx * dx + dy * dy <= 25 else SJO
            self.assertEqual(klassar[rad, kolonne], venta, (x0, y0))
        # Cellene med sørvest-hjørne (1014, 1993) og (1006, 1985) har eit hjørne nøyaktig 5 m unna.
        self.assertEqual(celle(klassar, 1014, 1993), NAER)
        self.assertEqual(celle(klassar, 1006, 1985), NAER)
        self.assertEqual(celle(klassar, 1005, 1985), SJO)
        self.assertEqual(celle(klassar, 1015, 1990), NAER)  # kanten 5 m aust
        self.assertEqual(celle(klassar, 1015, 1993), SJO)

    def test_berre_stadfesta_sjo_blir_endra(self):
        klassar = raster()
        andre = [UT, INNSJO, LAND, TORR, KYST, IKKJE]
        for i, kode in enumerate(andre):
            klassar[10, 8 + i] = kode
        før = klassar.copy()
        merk_skjer(klassar, VEST, NORD, [], [(1010.5, 1989.5)], SJO, SKJER, NAER)
        for i, kode in enumerate(andre):
            self.assertEqual(klassar[10, 8 + i], kode)
        endra = klassar != før
        self.assertTrue(np.all(før[endra] == SJO))
        self.assertTrue(np.all(klassar[endra] == NAER))

    def test_skjer_vinn_over_margin(self):
        klassar = merk_skjer(raster(), VEST, NORD, [(1010.5, 1989.5)], [(1010.5, 1989.5)], SJO, SKJER, NAER)
        self.assertEqual(celle(klassar, 1010, 1989), SKJER)
        self.assertEqual(celle(klassar, 1011, 1989), NAER)

    def test_overlappande_marginar_uavhengig_av_rekkjefølgje(self):
        punkt = [(1006.2, 1993.7), (1009.9, 1991.1), (1013.0, 1994.0)]
        a = merk_skjer(raster(), VEST, NORD, punkt, punkt, SJO, SKJER, NAER)
        b = merk_skjer(raster(), VEST, NORD, punkt[::-1], punkt[::-1], SJO, SKJER, NAER)
        np.testing.assert_array_equal(a, b)

    def test_margin_frå_skjer_utanfor_flisa_når_inn(self):
        # Skjeret ligg 3 m vest for flisa; marginen når dei tre første kolonnane
        # (vestkanten av kolonne 1002 ligg nøyaktig 5 m unna).
        klassar = merk_skjer(raster(), VEST, NORD, [(997.0, 1990.5)], [(997.0, 1990.5)], SJO, SKJER, NAER)
        self.assertEqual(celle(klassar, 1000, 1990), NAER)
        self.assertEqual(celle(klassar, 1002, 1990), NAER)
        self.assertEqual(celle(klassar, 1003, 1990), SJO)
        self.assertEqual(int((klassar == SKJER).sum()), 0)


@unittest.skipIf(ogr is None, "krev GDAL-bindingane")
class SkjerISjo(unittest.TestCase):
    """bygg.les_skjer: eit skjer ligg i sjø når det ikkje ligg strengt inne i land eller tørrfall."""

    def datasett(self, skjer, land=(), torrfall=()):
        ogr.UseExceptions()
        ds = ogr.GetDriverByName("Memory").CreateDataSource("")
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(25832)
        for namn, wkt in (("Skjær", skjer), ("Landareal", land), ("Tørrfall", torrfall)):
            lag = ds.CreateLayer(namn, srs)
            for tekst in wkt:
                objekt = ogr.Feature(lag.GetLayerDefn())
                objekt.SetGeometry(ogr.CreateGeometryFromWkt(tekst))
                lag.CreateFeature(objekt)
        return ds

    def test_klassifisering(self):
        land = ["POLYGON((0 0,10 0,10 10,0 10,0 0))"]
        torr = ["POLYGON((20 0,30 0,30 10,20 10,20 0))"]
        skjer = {
            "i land": "POINT(5 5)",
            "på landkanten": "POINT(10 5)",
            "i tørrfall": "POINT(25 5)",
            "på hjørnet av tørrfall": "POINT(20 0)",
            "i sjø": "POINT(15 5)",
            "langt ute": "POINT(50 50)",
        }
        alle, i_sjo = bygg.les_skjer(self.datasett(skjer.values(), land, torr), (-10, -10, 60, 60), 25832)
        self.assertEqual(len(alle), 6)
        self.assertEqual(sorted(i_sjo), sorted([(10.0, 5.0), (20.0, 0.0), (15.0, 5.0), (50.0, 50.0)]))

    def test_felleskant_mellom_land_og_tørrfall_gir_margin(self):
        # Frå reviewen av #893: ein union fjerna felleskanten, og skjeret mista marginen.
        ds = self.datasett(
            ["POINT(2 1)"],
            ["POLYGON((0 0,2 0,2 2,0 2,0 0))"],
            ["POLYGON((2 0,4 0,4 2,2 2,2 0))"],
        )
        _, i_sjo = bygg.les_skjer(ds, (-10, -10, 10, 10), 25832)
        self.assertEqual(i_sjo, [(2.0, 1.0)])

    def test_ingen_skjer(self):
        self.assertEqual(bygg.les_skjer(self.datasett([], ["POLYGON((0 0,2 0,2 2,0 2,0 0))"]), (-1, -1, 5, 5), 25832), ([], []))

    def test_utan_land_og_tørrfall(self):
        alle, i_sjo = bygg.les_skjer(self.datasett(["POINT(1 1)"]), (0, 0, 5, 5), 25832)
        self.assertEqual(alle, i_sjo)


if __name__ == "__main__":
    unittest.main()
