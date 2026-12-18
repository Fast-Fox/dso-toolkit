# -*- coding: utf-8 -*-
"""
Tests voor de betrouwbaarheid van "Locatiefilter exporteren": bestandsnamen in
randgevallen, mislukte geometriebewerkingen, en het venster dat tijdens een
export niet verstoord mag worden.

Uitvoeren vanuit de hoofdmap van de repository:

    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import os
import unicodedata
import unittest

import qgis_start  # noqa: F401  (start QGIS en zet het zoekpad)

from qgis.core import QgsCoordinateReferenceSystem, QgsGeometry, QgsProject
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QApplication

from dso_toolkit.geometrie_export import dialoog as pm
from dso_toolkit.geometrie_export import exporteren, geojson_schrijver as gs, naamgeving

import test_geometrie_export as basis

RD = QgsCoordinateReferenceSystem("EPSG:28992")
VIERKANT = "POLYGON((100000 400000, 101000 400000, 101000 401000, 100000 401000, 100000 400000))"


def _bytes(naam):
    return len(naam.encode("utf-8"))


class NaamgevingRandgevallenTest(basis.BasisTest):
    """Punt 6 van de review: de uiteindelijke bestandsnaam moet kloppen."""

    def assertSchrijfbaar(self, namen):
        for naam in namen:
            self.assertLessEqual(_bytes(naam), naamgeving.MAX_NAAM_BYTES, naam[:40])
            pad = os.path.join(self.uit, naam + gs.BESTANDSEXTENSIE)
            with open(pad, "w", encoding="utf-8") as f:
                f.write("x")
        self.assertEqual(len(os.listdir(self.uit)), len(namen))

    def test_twee_lange_waarden_geven_een_schrijfbare_naam(self):
        namen = naamgeving.maak_namen_met_tweede_veld([("a" * 200, "b" * 200), ("a" * 200, "c" * 200)])
        self.assertEqual(len(set(namen)), 2)
        self.assertSchrijfbaar(namen)

    def test_namen_die_alleen_aan_het_eind_verschillen_blijven_uniek_na_inkorten(self):
        namen = naamgeving.maak_unieke_namen(["x" * 250 + "1", "x" * 250 + "2", "x" * 250 + "3"])
        self.assertEqual(len({n.casefold() for n in namen}), 3)
        self.assertTrue(all(n.endswith(("-1", "-2", "-3")) for n in namen), [n[-5:] for n in namen])
        self.assertSchrijfbaar(namen)

    def test_het_volgnummer_telt_mee_in_de_lengte(self):
        namen = naamgeving.maak_unieke_namen(["y" * 200] * 12)
        self.assertEqual(len(set(namen)), 12)
        self.assertTrue(all(_bytes(n) <= naamgeving.MAX_NAAM_BYTES for n in namen))
        self.assertTrue(namen[11].endswith("-12"))

    def test_letters_met_accenten_tellen_in_bytes_en_worden_niet_doormidden_geknipt(self):
        naam = naamgeving.sanitize_bestandsnaam("é" * 180)
        self.assertLessEqual(_bytes(naam), naamgeving.MAX_NAAM_BYTES)
        self.assertEqual(set(naam), {"é"})
        self.assertSchrijfbaar([naam])

    def test_zelfde_naam_in_twee_unicode_vormen_krijgt_volgnummers(self):
        samengesteld = unicodedata.normalize("NFC", "Fryslân")
        los = unicodedata.normalize("NFD", "Fryslân")
        self.assertNotEqual(samengesteld, los)
        namen = naamgeving.maak_unieke_namen([samengesteld, los])
        self.assertTrue(namen[0].endswith("-1") and namen[1].endswith("-2"), namen)

    def test_windows_apparaatnamen_ook_met_extensie(self):
        for invoer, verwacht in (
            ("CON", "CON_"), ("con", "con_"), ("CON.txt", "CON_.txt"), ("nul.tar.gz", "nul_.tar.gz"),
            ("COM1.dwg", "COM1_.dwg"), ("LPT9", "LPT9_"), ("Console", "Console"),
            ("Contactgebied.noord", "Contactgebied.noord"),
        ):
            self.assertEqual(naamgeving.sanitize_bestandsnaam(invoer), verwacht)

    def test_verboden_tekens_randen_en_lege_namen(self):
        self.assertEqual(naamgeving.sanitize_bestandsnaam('a/b:c*d?"e<f>g|h\\i'), "a_b_c_d__e_f_g_h_i")
        self.assertEqual(naamgeving.sanitize_bestandsnaam("  naam. . "), "naam")
        for leeg in ("", "   ", "...", None):
            self.assertEqual(naamgeving.sanitize_bestandsnaam(leeg), naamgeving.NAAM_BIJ_LEEG)

    def test_inkorten_laat_geen_spatie_of_punt_aan_het_eind(self):
        naam = naamgeving.begrens_naam("z" * 199 + " en verder")
        self.assertEqual(naam, "z" * 199)

    def test_lange_namen_worden_ook_echt_geexporteerd(self):
        vl = basis.laag("lang", "EPSG:28992", ["naam", "extra"], [
            (VIERKANT, {"naam": "a" * 200, "extra": "b" * 200}),
            (VIERKANT.replace("100000", "110000").replace("101000", "111000"),
             {"naam": "a" * 200, "extra": "c" * 200}),
        ])
        v = exporteren.bereid_splitsen(vl.getFeatures(), 2, "naam", "extra")
        r = exporteren.schrijf(v, self.uit, RD)
        self.assertEqual(r.fouten, [])
        self.assertEqual(len(basis.namen_in(self.uit)), 2)


class TijdelijkBestandTest(basis.BasisTest):
    def setUp(self):
        super().setUp()
        self.geometrie = QgsGeometry.fromWkt(VIERKANT)
        self.pad = os.path.join(self.uit, "Gebied.geojson")

    def test_bestaand_bestand_met_de_oude_tijdelijke_naam_blijft_ongemoeid(self):
        oud_tijdelijk = self.pad + ".tmp"
        with open(oud_tijdelijk, "w", encoding="utf-8") as f:
            f.write("van iemand anders")
        self.assertIsNone(gs.schrijf_gebied(self.pad, "Gebied", self.geometrie, RD))
        with open(oud_tijdelijk, encoding="utf-8") as f:
            self.assertEqual(f.read(), "van iemand anders")
        self.assertEqual(basis.namen_in(self.uit), ["Gebied.geojson", "Gebied.geojson.tmp"])

    def test_na_een_mislukte_controle_blijft_er_geen_tijdelijk_bestand_achter(self):
        with open(self.pad, "w", encoding="utf-8") as f:
            f.write("goed bestaand bestand")
        echt = gs.controleer_geojson_bestand
        gs.controleer_geojson_bestand = lambda pad: (False, "nagebootste afkeuring")
        try:
            fout = gs.schrijf_gebied(self.pad, "Gebied", self.geometrie, RD)
        finally:
            gs.controleer_geojson_bestand = echt
        self.assertIn("nagebootste afkeuring", fout)
        self.assertEqual(basis.namen_in(self.uit), ["Gebied.geojson"])
        with open(self.pad, encoding="utf-8") as f:
            self.assertEqual(f.read(), "goed bestaand bestand")

    def test_te_lang_pad_wordt_gemeld_in_plaats_van_geprobeerd(self):
        vl = basis.laag("kort", "EPSG:28992", ["naam"], [(VIERKANT, {"naam": "A"})])
        v = exporteren.bereid_samenvoegen(vl.getFeatures(), 1, "Gebied")
        grens = exporteren.MAX_PADLENGTE
        exporteren.MAX_PADLENGTE = 10
        try:
            r = exporteren.schrijf(v, self.uit, RD)
        finally:
            exporteren.MAX_PADLENGTE = grens
        self.assertEqual(r.geschreven, [])
        self.assertIn("pad is langer dan 10 tekens", r.fouten[0])
        self.assertEqual(basis.namen_in(self.uit), [])


class _SamenvoegenMislukt(QgsGeometry):
    """QgsGeometry waarvan het samenvoegen niets oplevert (nagebootste GEOS-fout)."""

    @staticmethod
    def unaryUnion(geometrieen):
        return QgsGeometry()


class _VerschilMislukt(QgsGeometry):
    def difference(self, andere):
        return QgsGeometry()


class GeometriefoutTest(basis.BasisTest):
    """Punt 8 van de review: een mislukte bewerking is geen "geen overlap"."""

    def setUp(self):
        super().setUp()
        self.vlak = QgsGeometry.fromWkt(VIERKANT)
        self.ver_weg = QgsGeometry.fromWkt(
            "POLYGON((200000 500000, 201000 500000, 201000 501000, 200000 501000, 200000 500000))")
        self.buur = QgsGeometry.fromWkt(
            "POLYGON((101000 400000, 102000 400000, 102000 401000, 101000 401000, 101000 400000))")

    def test_geen_overlap_is_geen_fout(self):
        self.assertIsNone(gs.knip_geometrie(self.vlak, self.ver_weg))

    def test_alleen_een_gedeelde_rand_is_geen_overlap(self):
        self.assertIsNone(gs.knip_geometrie(self.vlak, self.buur))

    def test_knippen_met_gat_en_meerdere_delen(self):
        met_gat = QgsGeometry.fromWkt(
            "POLYGON((100000 400000, 104000 400000, 104000 404000, 100000 404000, 100000 400000),"
            "(101000 401000, 103000 401000, 103000 403000, 101000 403000, 101000 401000))")
        twee_stroken = QgsGeometry.fromWkt(
            "MULTIPOLYGON(((99000 400500, 105000 400500, 105000 400800, 99000 400800, 99000 400500)),"
            "((99000 402000, 105000 402000, 105000 402500, 99000 402500, 99000 402000)))")
        geknipt = gs.knip_geometrie(met_gat, twee_stroken)
        # Bovenste strook loopt door het gat en valt in twee stukken uiteen.
        self.assertEqual(len(geknipt.asMultiPolygon()), 3)
        self.assertAlmostEqual(geknipt.area(), 4000 * 300 + 2 * 1000 * 500, places=3)

    def test_mislukt_knippen_is_een_fout(self):
        with self.assertRaises(gs.GeometrieFout) as fout:
            gs.knip_geometrie(self.vlak, QgsGeometry())
        self.assertIn("het knippen is mislukt", str(fout.exception))

    def test_mislukt_samenvoegen_is_een_fout(self):
        echt = gs.QgsGeometry
        gs.QgsGeometry = _SamenvoegenMislukt
        try:
            with self.assertRaises(gs.GeometrieFout):
                gs.combineer_tot_multipolygon([self.vlak, self.buur])
        finally:
            gs.QgsGeometry = echt

    def test_mislukt_verschil_is_een_fout(self):
        with self.assertRaises(gs.GeometrieFout) as fout:
            gs.rest_geometrie(_VerschilMislukt(self.vlak), [self.buur])
        self.assertIn("restgebied", str(fout.exception))

    def test_mislukt_herstellen_is_een_fout(self):
        with self.assertRaises(gs.GeometrieFout):
            gs._vereis_resultaat(QgsGeometry(), "het herstellen van de geometrie")

    def _knip_met_nagebootste_fout(self, faal_bij):
        gem, prov = basis.gemeenten(), basis.provincies_wgs84()
        echt = exporteren.knip_geometrie
        aanroepen = []

        def knip(bron, knipvlak):
            aanroepen.append(1)
            if len(aanroepen) == faal_bij:
                raise gs.GeometrieFout("het knippen is mislukt: nagebootst")
            return echt(bron, knipvlak)

        exporteren.knip_geometrie = knip
        try:
            return exporteren.bereid_knippen(
                gem.getFeatures(), gem.featureCount(), gem.crs(),
                prov.getFeatures(), prov.featureCount(), prov.crs(), "prov", "Gemeenten", True)
        finally:
            exporteren.knip_geometrie = echt

    def test_mislukt_knipvlak_geeft_een_fout_en_geen_restbestand(self):
        goed = self._knip_met_nagebootste_fout(faal_bij=None)
        self.assertEqual(goed.fouten, [])
        self.assertFalse(goed.rest_weggelaten)

        v = self._knip_met_nagebootste_fout(faal_bij=1)
        self.assertTrue(v.rest_weggelaten)
        self.assertIsNone(v.rest_aanwezig)
        self.assertEqual(v.zonder_overlap, goed.zonder_overlap)  # de fout telt niet als "geen overlap"
        self.assertTrue(any("nagebootst" in f for f in v.fouten), v.fouten)
        self.assertTrue(any("restbestand is niet gemaakt" in f for f in v.fouten), v.fouten)
        namen = [g.naam for g in v.gebieden]
        self.assertNotIn("Gemeenten", namen)                      # geen restgebied
        self.assertEqual(len(namen), len(goed.gebieden) - 1 - (1 if goed.rest_aanwezig else 0))

    def test_kniplaag_die_niet_om_te_rekenen_is(self):
        gem, prov = basis.gemeenten(), basis.provincies_wgs84()
        v = exporteren.bereid_knippen(
            gem.getFeatures(), gem.featureCount(), gem.crs(),
            prov.getFeatures(), prov.featureCount(), QgsCoordinateReferenceSystem(), "prov",
            "Gemeenten", True)
        self.assertEqual(v.gebieden, [])
        self.assertTrue(v.rest_weggelaten)
        self.assertEqual(v.zonder_overlap, 0)
        self.assertGreaterEqual(len(v.fouten), 2)


class ExportvensterTest(basis.BasisTest):
    """Punt 4 van de review, voor het exportvenster."""

    def setUp(self):
        super().setUp()
        self.meldingen = []
        self._echte_vensters = (pm.QMessageBox.question, pm.QMessageBox.warning)
        pm.QMessageBox.question = staticmethod(lambda *a, **k: pm.QMessageBox.StandardButton.Yes)
        pm.QMessageBox.warning = staticmethod(
            lambda parent, titel, tekst, *a, **k: self.meldingen.append(tekst))
        self.gem = basis.gemeenten()
        self.d = pm.ExportDialoog()
        self.d.laag_combo.setLayer(self.gem)
        self.d.map_kiezer.setFilePath(self.uit)
        self.d.radio_samenvoegen.setChecked(True)

    def tearDown(self):
        pm.QMessageBox.question, pm.QMessageBox.warning = self._echte_vensters

    def _referentie(self):
        """De inhoud van een gewone export, om mee te vergelijken."""
        self.d._start_export()
        inhoud = basis.lees(os.path.join(self.uit, "Gemeenten.geojson"))
        os.remove(os.path.join(self.uit, "Gemeenten.geojson"))
        return inhoud

    def test_tweede_start_tijdens_het_werk_wordt_genegeerd(self):
        echt = exporteren.schrijf
        aanroepen = []

        def geteld(*args, **kwargs):
            aanroepen.append(1)
            return echt(*args, **kwargs)

        exporteren.schrijf = geteld
        QTimer.singleShot(0, self.d._start_export)
        try:
            self.d._start_export()
        finally:
            exporteren.schrijf = echt
        self.assertEqual(len(aanroepen), 1)
        self.assertEqual(basis.namen_in(self.uit), ["Gemeenten.geojson"])
        self.assertTrue(self.d.export_knop.isEnabled())

    def test_gewijzigd_stelsel_tijdens_de_export_heeft_geen_invloed(self):
        verwacht = self._referentie()
        QTimer.singleShot(0, lambda: self.gem.setCrs(QgsCoordinateReferenceSystem("EPSG:4326")))
        self.d._start_export()
        self.assertEqual(self.meldingen, [])
        self.assertEqual(basis.lees(os.path.join(self.uit, "Gemeenten.geojson")), verwacht)

    def test_laag_verwijderd_tijdens_de_export(self):
        verwacht = self._referentie()
        laag_id = self.gem.id()
        QTimer.singleShot(0, lambda: QgsProject.instance().removeMapLayer(laag_id))
        self.d._start_export()
        # De objecten waren bij de start al opgevraagd: de export is volledig.
        self.assertEqual(basis.lees(os.path.join(self.uit, "Gemeenten.geojson")), verwacht)

    def test_toestand_is_hersteld_na_een_fout(self):
        echt = exporteren.schrijf

        def faalt(*args, **kwargs):
            raise RuntimeError("nagebootste fout")

        exporteren.schrijf = faalt
        try:
            self.d._start_export()
        finally:
            exporteren.schrijf = echt
        self.assertTrue(any("nagebootste fout" in m for m in self.meldingen))
        self.assertTrue(self.d.export_knop.isEnabled())
        self.assertIsNone(QApplication.overrideCursor())
        self.assertEqual(basis.namen_in(self.uit), [])
        self.d._start_export()   # daarna werkt het gewoon weer
        self.assertEqual(basis.namen_in(self.uit), ["Gemeenten.geojson"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
