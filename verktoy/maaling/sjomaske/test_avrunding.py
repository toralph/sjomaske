"""Avrunding og kantregel i bygg.py (#666, ADR-0050).

Støygliper blir sjø, ekte gliper står opne, og berre overlapp med areal tel."""

import unittest

from osgeo import ogr, osr

import bygg


def rektangel(vest, aust, sør=6000000, nord=6000100):
    return ogr.CreateGeometryFromWkt(
        f"POLYGON(({vest} {sør},{aust} {sør},{aust} {nord},{vest} {nord},{vest} {sør}))"
    )


def klasse_ved_glipa(glipe):
    sjø = bygg.førebu_geometri([rektangel(100, 200), rektangel(200 + glipe, 300)])
    return bygg.klasse(200, 6000050, 1, {bygg.SJO: sjø})


class Avrunding(unittest.TestCase):
    def test_glipe_under_presisjonen_er_sjø(self):
        for glipe in (0, 1e-9, 1e-8, 1e-5):
            self.assertEqual(klasse_ved_glipa(glipe), bygg.SJO, glipe)

    def test_ekte_glipe_er_uavklart_kyst(self):
        for glipe in (0.0002, 0.001, 0.1):
            self.assertEqual(klasse_ved_glipa(glipe), bygg.KYST, glipe)

    def test_hol_og_multipolygon_blir_bevarte(self):
        ytre = rektangel(100, 200)
        # Hald på polygonet medan ringen blir kopiert; GDAL eig minnet hans.
        indre = rektangel(140, 150, 6000040, 6000050)
        ytre.AddGeometry(indre.GetGeometryRef(0))
        multi = ogr.Geometry(ogr.wkbMultiPolygon)
        multi.AddGeometry(ytre)
        multi.AddGeometry(rektangel(300, 400))
        avrunda = bygg.avrund(multi)
        self.assertEqual(avrunda.GetGeometryCount(), 2)
        self.assertEqual(avrunda.GetArea(), round(multi.GetArea()) * bygg.SKALA**2)

    def test_flate_smalare_enn_presisjonen_fell_bort(self):
        self.assertTrue(bygg.avrund(rektangel(100, 100.00001)).IsEmpty())

    def test_ring_som_blir_ei_linje_fell_bort(self):
        smal = "100 6000000,101 6000000,102 6000000.00001,100 6000000"
        self.assertTrue(bygg.avrund(ogr.CreateGeometryFromWkt(f"POLYGON(({smal}))")).IsEmpty())
        med_hol = ogr.CreateGeometryFromWkt(
            f"POLYGON((0 5999900,200 5999900,200 6000100,0 6000100,0 5999900),({smal}))"
        )
        avrunda = bygg.avrund(med_hol)
        self.assertEqual(avrunda.GetGeometryCount(), 1)
        self.assertEqual(avrunda.GetArea(), (200 * bygg.SKALA) ** 2)

    def test_halve_steg_blir_runda_vekk_frå_null(self):
        for verdi, venta in [(8499.99995, 85000000), (-8499.99995, -85000000), (1.00004, 10000), (-1.00006, -10001), (0, 0)]:
            self.assertEqual(bygg.avrund_koordinat(verdi), venta, verdi)

    def test_berre_overlapp_med_areal_tel(self):
        sjø = bygg.førebu_geometri([rektangel(100, 200)])
        for land, venta in [
            (rektangel(200, 300), bygg.SJO),  # felles kant
            (rektangel(200, 300, 6000051, 6000060), bygg.SJO),  # felles hjørne
            (rektangel(199.9999, 300), bygg.KYST),  # 0,1 mm overlapp
        ]:
            areal = {bygg.SJO: sjø, bygg.LAND: bygg.førebu_geometri([land])}
            self.assertEqual(bygg.klasse(199, 6000050, 1, areal), venta)
        self.assertEqual(bygg.klasse(200, 6000050, 1, {bygg.SJO: sjø}), bygg.UTAN_DEKNING)

    def test_kanten_avheng_ikkje_av_utsnittet(self):
        minne = ogr.GetDriverByName("Memory").CreateDataSource("")
        ref = osr.SpatialReference()
        ref.ImportFromEPSG(25832)
        for namn, flate in {"Dybdeareal": rektangel(0, 225), "Landareal": rektangel(225.00001, 300)}.items():
            lag = minne.CreateLayer(namn, ref, ogr.wkbPolygon)
            objekt = ogr.Feature(lag.GetLayerDefn())
            objekt.SetGeometry(flate)
            lag.CreateFeature(objekt)
        kjelder = {"dybdedata": minne, "innsjo": minne}
        for aust in (225, 250):
            stad = {"ramme": [200, 6000025, aust, 6000050]}
            klassar = bygg.bygg_klassar(stad, kjelder, 25832)[0]
            self.assertTrue((klassar[:, 24] == bygg.SJO).all(), aust)
            if aust > 225:
                self.assertTrue((klassar[:, 25:] == bygg.LAND).all())

    def test_innsjøstrand_inne_i_land_blir_delt_på_1_m(self):
        # Stranda går 2,7 m inn i 5 m-cella som startar på x=205 (#991).
        areal = {
            bygg.LAND: bygg.førebu_geometri([rektangel(0, 400)]),
            bygg.INNSJO: bygg.førebu_geometri([rektangel(100, 207.7)]),
        }
        for x, venta in [(200, bygg.INNSJO), (205, bygg.KYST), (210, bygg.LAND)]:
            self.assertEqual(bygg.grovklasse(x, 6000050, areal), venta, x)
        for x, venta in [(206, bygg.INNSJO), (207, bygg.LAND)]:
            self.assertEqual(bygg.klasse(x, 6000050, 1, areal), venta, x)


if __name__ == "__main__":
    unittest.main()
