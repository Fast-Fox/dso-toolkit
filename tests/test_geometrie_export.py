# -*- coding: utf-8 -*-
"""
Tests voor de functie "Locatiefilter exporteren".

Uitvoeren vanuit de hoofdmap van de repository (QGIS-Python, zonder
beeldscherm):

    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v

De vergelijking met het TAM-formaat gebruikt het referentiebestand in
tests/gegevens/tam. Met de omgevingsvariabele TAM_REPOSITORY wijs je een
lokale kopie van de TAM2.0-Geometrie-repository aan; dan worden ook vier
provinciebestanden daaruit vergeleken.
"""
import glob
import json
import os
import tempfile
import unittest

import qgis_start  # noqa: F401  (start QGIS en zet het zoekpad)

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer,
)

from dso_toolkit.geometrie_export import exporteren, geojson_schrijver as gs, naamgeving
from dso_toolkit.geometrie_export import dialoog as pm

RD = QgsCoordinateReferenceSystem("EPSG:28992")
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
REPOSITORY = os.environ.get("TAM_REPOSITORY", "")


# --- Hulpmiddelen ---------------------------------------------------------------

def laag(naam, crs, velden, rijen, geom_type="Polygon"):
    """Maak een geheugenlaag; rijen = [(wkt, {veld: waarde}), ...]."""
    uri = f"{geom_type}?crs={crs}&" + "&".join(f"field={v}:string" for v in velden)
    vl = QgsVectorLayer(uri, naam, "memory")
    feats = []
    for wkt, attrs in rijen:
        f = QgsFeature(vl.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        for k, v in attrs.items():
            f[k] = v
        feats.append(f)
    vl.dataProvider().addFeatures(feats)
    vl.updateExtents()
    QgsProject.instance().addMapLayer(vl)
    return vl


def vierkant(x, y, zijde=1000):
    return f"POLYGON(({x} {y},{x+zijde} {y},{x+zijde} {y+zijde},{x} {y+zijde},{x} {y}))"


def gemeenten():
    return laag("Gemeenten", "EPSG:28992", ["naam", "provincie"], [
        (vierkant(100000, 450000), {"naam": "Amsterdam", "provincie": "Noord-Holland"}),
        (vierkant(101000, 450000), {"naam": "Zevenhuizen", "provincie": "Groningen"}),
        (vierkant(102000, 450000), {"naam": "Zevenhuizen", "provincie": "Zuid-Holland"}),
        (vierkant(103000, 450000), {"naam": "Ameland", "provincie": "Fryslân"}),
        (vierkant(105000, 450000), {"naam": "Ameland", "provincie": "Fryslân"}),
        (vierkant(106000, 450000), {"naam": "'s-Gravenhage", "provincie": "Zuid-Holland"}),
        (vierkant(107000, 450000), {"naam": "Ede", "provincie": "Gelderland"}),
        (vierkant(108000, 450000), {"naam": "EDE", "provincie": "Utrecht"}),
        (vierkant(109000, 450000), {"naam": "", "provincie": "Zeeland"}),
        ("POLYGON((110000 450000,111000 451000,111000 450000,110000 451000,110000 450000))",
         {"naam": "Vlinder", "provincie": "Drenthe"}),
        ("POLYGON EMPTY", {"naam": "Leeg", "provincie": "Limburg"}),
    ])


def provincies_wgs84():
    return laag("Provincies", "EPSG:4326", ["prov"], [
        ("POLYGON((4.60 52.03,4.633 52.03,4.633 52.06,4.60 52.06,4.60 52.03))", {"prov": "West"}),
        ("POLYGON((4.633 52.03,4.66 52.03,4.66 52.06,4.633 52.06,4.633 52.03))", {"prov": "Midden"}),
        ("POLYGON((4.66 52.03,4.68 52.03,4.68 52.06,4.66 52.06,4.66 52.03))", {"prov": "Midden"}),
        ("POLYGON((6.0 53.0,6.1 53.0,6.1 53.1,6.0 53.1,6.0 53.0))", {"prov": "Ver weg"}),
    ])


def opp_met_teken(ring):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / 2


def lees(pad):
    with open(pad, encoding="utf-8") as f:
        return json.load(f)


def lees_tekst(pad):
    with open(pad, encoding="utf-8") as f:
        return f.read()


def namen_in(map_):
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(map_, "*")))


def _geojson_naar_geometrie(inhoud):
    polys = inhoud["features"][0]["geometry"]["coordinates"]
    wkt = "MULTIPOLYGON(" + ",".join(
        "(" + ",".join("(" + ",".join(f"{x!r} {y!r}" for x, y in ring) + ")" for ring in poly) + ")"
        for poly in polys) + ")"
    return QgsGeometry.fromWkt(wkt)


class BasisTest(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().removeAllMapLayers()
        self.uit = tempfile.mkdtemp(prefix="dso_toolkit_test_")

    def controleer_repositoryformaat(self, pad):
        """Het bestand heeft de eigenschappen van de geteste bestanden in de repository."""
        inhoud = lees(pad)
        self.assertEqual(inhoud["type"], "FeatureCollection")
        self.assertEqual(inhoud["name"], os.path.splitext(os.path.basename(pad))[0])
        self.assertEqual(inhoud["crs"]["properties"]["name"], "urn:ogc:def:crs:OGC:1.3:CRS84")
        self.assertEqual(len(inhoud["features"]), 1)
        self.assertEqual(list(inhoud["features"][0]["properties"]), ["naam"])
        geometrie = inhoud["features"][0]["geometry"]
        self.assertEqual(geometrie["type"], "MultiPolygon")
        for poly in geometrie["coordinates"]:
            for i, ring in enumerate(poly):
                self.assertEqual(ring[0], ring[-1], "ring is niet gesloten")
                self.assertTrue(all(len(p) == 2 for p in ring), "coordinaat is niet 2D")
                if i == 0:
                    self.assertLess(opp_met_teken(ring), 0, "buitenring loopt niet met de klok mee")
                else:
                    self.assertGreater(opp_met_teken(ring), 0, "gat loopt niet tegen de klok in")
        self.assertTrue(_geojson_naar_geometrie(inhoud).isGeosValid())


# --- Naamgeving (pure Python) -----------------------------------------------------

class NaamgevingTest(unittest.TestCase):
    def test_opschonen(self):
        s = naamgeving.sanitize_bestandsnaam
        self.assertEqual(s("'s-Gravenhage"), "'s-Gravenhage")
        self.assertEqual(s("Fryslân"), "Fryslân")
        self.assertEqual(s("  raar/pad:naam?  "), "raar_pad_naam_")
        self.assertEqual(s("CON"), "CON_")
        self.assertEqual(s(""), "naamloos")
        self.assertEqual(s(None), "naamloos")
        self.assertEqual(s("eindigt op punt."), "eindigt op punt")
        self.assertEqual(len(s("a" * 300)), 200)

    def test_tweede_veld_alleen_bij_dubbele_waarde(self):
        self.assertEqual(
            naamgeving.maak_namen_met_tweede_veld([
                ("Amsterdam", "Noord-Holland"),
                ("Zevenhuizen", "Groningen"),
                ("Zevenhuizen", "Zuid-Holland"),
            ]),
            ["Amsterdam", "Zevenhuizen (Groningen)", "Zevenhuizen (Zuid-Holland)"],
        )

    def test_gelijke_combinatie_krijgt_volgnummers_1_en_2(self):
        self.assertEqual(
            naamgeving.maak_namen_met_tweede_veld([
                ("Ameland", "Fryslân"), ("Ameland", "Fryslân"), ("Ede", "Gelderland"),
            ]),
            ["Ameland (Fryslân)-1", "Ameland (Fryslân)-2", "Ede"],
        )

    def test_hoofdletters_botsen_op_windows(self):
        namen = naamgeving.maak_namen_met_tweede_veld([("Ede", None), ("EDE", None)])
        self.assertEqual(namen, ["Ede-1", "EDE-2"])
        self.assertEqual(len({n.casefold() for n in namen}), 2)

    def test_volgnummer_botst_niet_met_bestaande_naam(self):
        namen = naamgeving.maak_unieke_namen(["X", "X", "X-1"])
        self.assertEqual(len({n.casefold() for n in namen}), 3)
        self.assertIn("X-1", namen)

    def test_lege_tweede_waarde(self):
        self.assertEqual(
            naamgeving.maak_namen_met_tweede_veld([("A", ""), ("A", None)]), ["A-1", "A-2"])

    def test_duplicaten_melden(self):
        self.assertEqual(
            naamgeving.hoofdwaarden_met_duplicaten(["Zevenhuizen", "Ede", "zevenhuizen ", "EDE"]),
            ["Ede", "Zevenhuizen"],
        )


# --- Geometrie ----------------------------------------------------------------------

class GeometrieTest(BasisTest):
    def test_ongeldige_geometrie_wordt_hersteld(self):
        g = QgsGeometry.fromWkt("POLYGON((0 0,10 10,10 0,0 10,0 0))")
        self.assertFalse(g.isGeosValid())
        hersteld = gs.maak_geldige_polygoon(g)
        self.assertTrue(hersteld.isGeosValid())
        self.assertAlmostEqual(hersteld.area(), 50.0)

    def test_lege_en_lijnresten_geven_none(self):
        self.assertIsNone(gs.maak_geldige_polygoon(QgsGeometry.fromWkt("POLYGON EMPTY")))
        self.assertIsNone(gs.maak_geldige_polygoon(QgsGeometry()))
        self.assertIsNone(gs.extraheer_polygonen(QgsGeometry.fromWkt("LINESTRING(0 0,1 1)")))

    def test_collectie_houdt_alleen_vlakken(self):
        g = QgsGeometry.fromWkt(
            "GEOMETRYCOLLECTION(POLYGON((0 0,1 0,1 1,0 1,0 0)),LINESTRING(5 5,6 6),POINT(9 9))")
        vlak = gs.extraheer_polygonen(g)
        self.assertAlmostEqual(vlak.area(), 1.0)

    def test_hoogte_en_meetwaarden_verdwijnen(self):
        g = gs.maak_geldige_polygoon(
            QgsGeometry.fromWkt("POLYGON ZM((0 0 5 1,1 0 5 1,1 1 5 1,0 1 5 1,0 0 5 1))"))
        self.assertFalse(g.constGet().is3D())
        self.assertFalse(g.constGet().isMeasure())

    def test_knippen_rakend_is_geen_overlap(self):
        a = QgsGeometry.fromWkt(vierkant(0, 0))
        b = QgsGeometry.fromWkt(vierkant(1000, 0))      # deelt alleen een rand
        self.assertIsNone(gs.knip_geometrie(a, b))
        c = QgsGeometry.fromWkt(vierkant(500, 0))
        self.assertAlmostEqual(gs.knip_geometrie(a, c).area(), 500000.0)

    def test_rest(self):
        a = QgsGeometry.fromWkt(vierkant(0, 0))
        self.assertAlmostEqual(gs.rest_geometrie(a, [QgsGeometry.fromWkt(vierkant(500, 0))]).area(), 500000.0)
        self.assertIsNone(gs.rest_geometrie(a, [QgsGeometry.fromWkt(vierkant(-10, -10, 2000))]))
        self.assertAlmostEqual(gs.rest_geometrie(a, []).area(), 1000000.0)

    def test_verkeerd_crs_wordt_tegengehouden(self):
        # RD-coordinaten in een laag die zegt WGS84 te zijn.
        fout = gs.schrijf_gebied(os.path.join(self.uit, "x.geojson"), "x",
                                 QgsGeometry.fromWkt(vierkant(100000, 450000)), WGS84)
        self.assertIn("WGS84-bereik", fout)
        self.assertEqual(namen_in(self.uit), [])

    def test_schrijven_met_gat_en_hoogte(self):
        g = QgsGeometry.fromWkt(
            "POLYGON Z((100000 450000 5,101000 450000 5,101000 451000 5,100000 451000 5,100000 450000 5),"
            "(100400 450400 5,100600 450400 5,100600 450600 5,100400 450600 5,100400 450400 5))")
        pad = os.path.join(self.uit, "Met gat.geojson")
        self.assertIsNone(gs.schrijf_gebied(pad, "Met gat", g, RD))
        self.controleer_repositoryformaat(pad)
        self.assertEqual(len(lees(pad)["features"][0]["geometry"]["coordinates"][0]), 2)
        self.assertEqual(namen_in(self.uit), ["Met gat.geojson"])   # geen .tmp achtergebleven

    def test_mislukte_export_laat_bestaand_bestand_intact(self):
        pad = os.path.join(self.uit, "x.geojson")
        with open(pad, "w", encoding="utf-8") as f:
            f.write("oud en goed")
        fout = gs.schrijf_gebied(pad, "x", QgsGeometry.fromWkt(vierkant(100000, 450000)), WGS84)
        self.assertIsNotNone(fout)
        self.assertEqual(lees_tekst(pad), "oud en goed")


# --- De drie modi, zonder scherm -------------------------------------------------------

class ExporterenTest(BasisTest):
    def test_samenvoegen(self):
        gem = gemeenten()
        v = exporteren.bereid_samenvoegen(gem.getFeatures(), gem.featureCount(), "Nederland")
        self.assertEqual(v.overgeslagen, 1)
        self.assertEqual([g.naam for g in v.gebieden], ["Nederland"])
        r = exporteren.schrijf(v, self.uit, gem.crs())
        self.assertEqual(r.fouten, [])
        self.assertEqual(namen_in(self.uit), ["Nederland.geojson"])
        self.controleer_repositoryformaat(r.geschreven[0])
        # 9 vierkanten van 1 km2 en de vlinderdas (0,5 km2)
        self.assertAlmostEqual(v.gebieden[0].geometrie.area(), 9.5e6, delta=1)

    def test_splitsen_zonder_tweede_veld_voegt_gelijke_waarden_samen(self):
        gem = gemeenten()
        v = exporteren.bereid_splitsen(gem.getFeatures(), gem.featureCount(), "naam")
        namen = {g.naam: g.geometrie for g in v.gebieden}
        self.assertEqual(sorted(namen), sorted([
            "'s-Gravenhage", "Ameland", "Amsterdam", "EDE-2", "Ede-1",
            "Vlinder", "Zevenhuizen", "naamloos"]))
        self.assertAlmostEqual(namen["Ameland"].area(), 2e6, delta=1)       # twee rijen samen
        self.assertAlmostEqual(namen["Zevenhuizen"].area(), 2e6, delta=1)   # ook samengevoegd

    def test_splitsen_met_tweede_veld_geeft_elk_object_een_bestand(self):
        gem = gemeenten()
        v = exporteren.bereid_splitsen(gem.getFeatures(), gem.featureCount(), "naam", "provincie")
        namen = [g.naam for g in v.gebieden]
        self.assertEqual(len(namen), 10)                     # 11 rijen, 1 zonder geometrie
        self.assertEqual(len({n.casefold() for n in namen}), 10)
        for verwacht in ("Zevenhuizen (Groningen)", "Zevenhuizen (Zuid-Holland)",
                         "Ameland (Fryslân)-1", "Ameland (Fryslân)-2",
                         "Ede (Gelderland)", "EDE (Utrecht)", "Amsterdam"):
            self.assertIn(verwacht, namen)
        r = exporteren.schrijf(v, self.uit, gem.crs())
        self.assertEqual(r.fouten, [])
        for pad in r.geschreven:
            self.controleer_repositoryformaat(pad)

    def test_knippen_met_laag_in_ander_stelsel(self):
        gem, prov = gemeenten(), provincies_wgs84()
        v = exporteren.bereid_knippen(
            gem.getFeatures(), gem.featureCount(), gem.crs(),
            prov.getFeatures(), prov.featureCount(), prov.crs(), "prov", "Gemeenten")
        namen = {g.naam: g.geometrie for g in v.gebieden}
        self.assertEqual(sorted(namen), ["Gemeenten", "Gemeenten (Midden)", "Gemeenten (West)"])
        self.assertEqual(v.zonder_overlap, 1)                # 'Ver weg'
        self.assertTrue(v.rest_aanwezig)
        # De stukken en de rest vormen samen weer de hele bron, zonder overlap.
        self.assertAlmostEqual(sum(g.area() for g in namen.values()), 9.5e6, delta=1)
        r = exporteren.schrijf(v, self.uit, gem.crs())
        self.assertEqual(r.fouten, [])
        for pad in r.geschreven:
            self.controleer_repositoryformaat(pad)

    def test_knippen_zonder_rest(self):
        gem, prov = gemeenten(), provincies_wgs84()
        v = exporteren.bereid_knippen(
            gem.getFeatures(), gem.featureCount(), gem.crs(),
            prov.getFeatures(), prov.featureCount(), prov.crs(), "prov", "Gemeenten",
            met_rest=False)
        self.assertEqual(sorted(g.naam for g in v.gebieden),
                         ["Gemeenten (Midden)", "Gemeenten (West)"])
        self.assertIsNone(v.rest_aanwezig)

    def test_voortgang_loopt_van_0_naar_1(self):
        gem = gemeenten()
        fracties = []
        exporteren.bereid_splitsen(gem.getFeatures(), gem.featureCount(), "naam",
                                   voortgang=lambda f, t: fracties.append(f))
        self.assertEqual(fracties, sorted(fracties))
        self.assertAlmostEqual(fracties[-1], 1.0)
        self.assertTrue(all(0 <= f <= 1 for f in fracties))


# --- Het dialoogvenster ---------------------------------------------------------------

class DialoogTest(BasisTest):
    def setUp(self):
        super().setUp()
        self.meldingen = []
        self.antwoord = pm.QMessageBox.StandardButton.Yes
        self.vragen = []
        # Meldingsvensters opvangen; tearDown zet de echte functies terug.
        self._echte_vensters = (pm.QMessageBox.question, pm.QMessageBox.warning)
        pm.QMessageBox.question = staticmethod(self._vraag)
        pm.QMessageBox.warning = staticmethod(
            lambda parent, titel, tekst, *a, **k: self.meldingen.append(tekst))
        self.gem = gemeenten()
        self.prov = provincies_wgs84()
        self.d = pm.ExportDialoog()
        self.d.laag_combo.setLayer(self.gem)
        self.d.map_kiezer.setFilePath(self.uit)

    def tearDown(self):
        pm.QMessageBox.question, pm.QMessageBox.warning = self._echte_vensters

    def _vraag(self, parent, titel, tekst, *a, **k):
        self.vragen.append(tekst)
        return self.antwoord

    def test_modus_1(self):
        self.d.radio_samenvoegen.setChecked(True)
        self.d._start_export()
        self.assertEqual(namen_in(self.uit), ["Gemeenten.geojson"])
        self.assertEqual(self.d.voortgangsbalk.value(), 100)
        self.assertIn("1 bestand(en) geschreven", self.d.status_label.text())
        self.assertEqual(self.meldingen, [])

    def test_modus_2_tweede_veld_wordt_actief_bij_dubbele_waarden(self):
        self.d.radio_splitsen.setChecked(True)
        self.d.veld_combo.setField("provincie")      # Zuid-Holland en Fryslan komen twee keer voor
        self.assertTrue(self.d.tweede_veld_combo.isEnabled())
        self.assertIn("2 waarde(n)", self.d.duplicaat_label.text())
        self.d.veld_combo.setField("naam")
        self.assertIn("3 waarde(n)", self.d.duplicaat_label.text())   # Ameland, Ede/EDE, Zevenhuizen

    def test_modus_2_met_tweede_veld(self):
        self.d.radio_splitsen.setChecked(True)
        self.d.veld_combo.setField("naam")
        self.d.tweede_veld_combo.setField("provincie")
        self.d._start_export()
        namen = namen_in(self.uit)
        self.assertEqual(len(namen), 10)
        self.assertIn("Zevenhuizen (Groningen).geojson", namen)
        self.assertIn("Ameland (Fryslân)-2.geojson", namen)
        self.assertEqual(self.vragen, [])             # geen bevestiging nodig

    def test_modus_2_zonder_tweede_veld_vraagt_bevestiging(self):
        self.d.radio_splitsen.setChecked(True)
        self.d.veld_combo.setField("naam")
        self.antwoord = pm.QMessageBox.StandardButton.No
        self.d._start_export()
        self.assertEqual(namen_in(self.uit), [])
        self.assertEqual(len(self.vragen), 1)
        self.antwoord = pm.QMessageBox.StandardButton.Yes
        self.d._start_export()
        self.assertEqual(len(namen_in(self.uit)), 8)

    def test_modus_3(self):
        self.d.radio_knippen.setChecked(True)
        self.assertEqual(self.d.kniplaag_combo.currentLayer().id(), self.prov.id())
        self.assertEqual(self.d.knipveld_combo.currentField(), "prov")   # veldkeuze is gevuld
        self.d._start_export()
        self.assertEqual(namen_in(self.uit), [
            "Gemeenten (Midden).geojson", "Gemeenten (West).geojson", "Gemeenten.geojson"])
        self.assertIn("restbestand", self.d.status_label.text())
        self.assertIn("1 knipvlak(ken) zonder overlap", self.d.status_label.text())

    def test_veldkeuze_kniplaag_volgt_bij_wisselen_van_bronlaag(self):
        self.d.radio_knippen.setChecked(True)
        self.d.laag_combo.setLayer(self.prov)
        self.assertEqual(self.d.kniplaag_combo.currentLayer().id(), self.gem.id())
        self.assertEqual(self.d.knipveld_combo.fields().names(), ["naam", "provincie"])

    def test_overschrijven_wordt_gevraagd_en_nee_laat_alles_staan(self):
        pad = os.path.join(self.uit, "Gemeenten.geojson")
        with open(pad, "w", encoding="utf-8") as f:
            f.write("bestaand")
        self.antwoord = pm.QMessageBox.StandardButton.No
        self.d.radio_samenvoegen.setChecked(True)
        self.d._start_export()
        self.assertEqual(len(self.vragen), 1)
        self.assertIn("Gemeenten.geojson", self.vragen[0])
        self.assertEqual(lees_tekst(pad), "bestaand")
        self.assertIn("niets overschreven", self.d.status_label.text())

    def test_selectie_wordt_aangevinkt_en_gebruikt(self):
        ids = [f.id() for f in self.gem.getFeatures() if f["naam"] in ("Amsterdam", "Ede")]
        self.gem.selectByIds(ids)
        self.assertTrue(self.d.selectie_checkbox.isChecked())
        self.d.radio_splitsen.setChecked(True)
        self.d.veld_combo.setField("naam")
        self.assertFalse(self.d.tweede_veld_combo.isEnabled())   # binnen de selectie geen dubbelen
        self.d._start_export()
        self.assertEqual(namen_in(self.uit), ["Amsterdam.geojson", "Ede.geojson"])
        self.d.selectie_checkbox.setChecked(False)               # vinkje mag uit
        self.assertTrue(self.d.tweede_veld_combo.isEnabled())

    def test_ontbrekende_invoer_geeft_melding(self):
        self.d.map_kiezer.setFilePath("")
        self.d._start_export()
        self.assertEqual(self.meldingen, ["Kies eerst een outputmap."])
        self.d.map_kiezer.setFilePath(self.uit)
        self.d.radio_samenvoegen.setChecked(True)
        self.d.naam_invoer.setText("   ")
        self.d._start_export()
        self.assertEqual(self.meldingen[-1], "Vul een bestandsnaam in.")
        self.assertEqual(namen_in(self.uit), [])

    def test_laag_zonder_bruikbare_geometrie(self):
        leeg = laag("Leeg", "EPSG:28992", ["naam"], [("POLYGON EMPTY", {"naam": "x"})])
        self.d.laag_combo.setLayer(leeg)
        self.d.radio_samenvoegen.setChecked(True)
        self.d._start_export()
        self.assertIn("geen bruikbare polygoongeometrie", self.meldingen[-1])
        self.assertEqual(namen_in(self.uit), [])


# --- Vergelijking met een getest bestand uit de repository -------------------------------

class RepositoryTest(BasisTest):
    """Een bestand dat in de Verzoekenmonitor werkt, als bronlaag inlezen en
    opnieuw exporteren moet dezelfde geometrie in hetzelfde formaat geven."""

    def test_referentiebestand_komt_ongewijzigd_door_de_plugin(self):
        self._vergelijk([os.path.join(qgis_start.GEGEVENSMAP, "tam", "Flevoland.geojson")])

    @unittest.skipUnless(REPOSITORY and os.path.isdir(REPOSITORY), "TAM_REPOSITORY is niet ingesteld")
    def test_bestanden_uit_lokale_kopie_van_de_repository(self):
        self._vergelijk(sorted(glob.glob(os.path.join(REPOSITORY, "Provincies", "*.geojson")))[:4])

    def _vergelijk(self, bronnen):
        self.assertTrue(bronnen, "geen referentiebestanden gevonden")
        for bron in bronnen:
            naam = os.path.splitext(os.path.basename(bron))[0]
            vl = QgsVectorLayer(bron, naam, "ogr")
            self.assertTrue(vl.isValid(), bron)
            v = exporteren.bereid_samenvoegen(vl.getFeatures(), vl.featureCount(), naam)
            r = exporteren.schrijf(v, self.uit, vl.crs())
            self.assertEqual(r.fouten, [], bron)
            self.controleer_repositoryformaat(r.geschreven[0])
            origineel = _geojson_naar_geometrie(lees(bron)).makeValid()
            nieuw = _geojson_naar_geometrie(lees(r.geschreven[0]))
            verschil = origineel.symDifference(nieuw).area() / origineel.area()
            self.assertLess(verschil, 1e-9, f"{naam}: geometrie wijkt af")


if __name__ == "__main__":
    unittest.main(verbosity=2)
