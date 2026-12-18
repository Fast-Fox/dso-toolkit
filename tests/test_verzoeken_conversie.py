# -*- coding: utf-8 -*-
"""
Tests voor de functie "Verzoeken converteren".

De conversie draait van begin tot eind op ``gegevens/verzoeken_voorbeeld.json``:
een klein, verzonnen bestand in het formaat van de Verzoekenmonitor met vier
verzoeken (zie de toelichting in :class:`ConversieTest`).

Uitvoeren vanuit de hoofdmap van de repository:

    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import os
import tempfile
import unittest

import qgis_start

from qgis.core import QgsProject

from dso_toolkit.verzoeken_conversie import activiteit_categorisatie
from dso_toolkit.verzoeken_conversie.dialoog import DSOVerzoekenConversieDialog

from hulp_conversie import stijlbestanden_naast, vat_geopackage_samen, voer_conversie_uit

VOORBEELD = os.path.join(qgis_start.GEGEVENSMAP, "verzoeken_voorbeeld.json")


class ConversieTest(unittest.TestCase):
    """Het voorbeeldbestand bevat:

    1. een verzoek bij een gemeente, ingediend en daarna aangevuld (één vlak);
    2. een verzoek bij een waterschap met een omgevingsdienst als
       behandeldienst (twee vlakken), dat twee keer in het bestand staat;
    3. een verzoek bij een provincie met alleen een punt;
    4. een ingetrokken verzoek met een ongeldige (vlindervormige) geometrie.
    """

    @classmethod
    def setUpClass(cls):
        QgsProject.instance().removeAllMapLayers()
        cls.map = tempfile.mkdtemp(prefix="dso_toolkit_test_")
        cls.pad = os.path.join(cls.map, "uit.gpkg")
        cls.meldingen = voer_conversie_uit(DSOVerzoekenConversieDialog, [VOORBEELD], cls.pad)
        cls.inhoud = vat_geopackage_samen(cls.pad)

    def _rijen(self, laag):
        """Rijen van een laag als lijst van dicts (veldnaam -> waarde)."""
        velden = self.inhoud[laag]["velden"]
        return [dict(zip(velden, waarden)) for waarden, _ in self.inhoud[laag]["rijen"]]

    def _verzoek(self, nummer, laag="Verzoeken_vlakken"):
        return next(r for r in self._rijen(laag) if r["verzoeknummer"] == nummer)

    def test_conversie_slaagt_zonder_foutmelding(self):
        self.assertEqual([soort for soort, _, _ in self.meldingen], ["information"])
        self.assertIn("Conversie voltooid", self.meldingen[0][2])

    def test_lagen_en_aantallen(self):
        aantallen = {naam: len(laag["rijen"]) for naam, laag in self.inhoud.items()}
        self.assertEqual(aantallen, {
            "Verzoeken_vlakken": 3,
            "Verzoeken_punten": 1,
            "Proces_historie": 6,
            "Activiteiten": 6,
            "Verzoeken_activiteiten_vlakken": 3,
            "Verzoeken_activiteiten_punten": 1,
        })

    def test_uitvoer_staat_in_gekozen_stelsel(self):
        self.assertEqual(self.inhoud["Verzoeken_vlakken"]["crs"], "EPSG:28992")
        self.assertEqual(self.inhoud["Verzoeken_punten"]["crs"], "EPSG:28992")

    def test_status_per_verzoek(self):
        self.assertEqual(self._verzoek("2026120100001")["status"], "Actief")
        self.assertEqual(self._verzoek("2026120100004")["status"], "Ingetrokken")

    def test_aanvulling_wordt_geteld(self):
        self.assertEqual(self._verzoek("2026120100001")["aantalAanvullingen"], "1")
        self.assertEqual(self._verzoek("2026120100001")["aantalActiviteiten"], "2")

    def test_soort_bevoegd_gezag(self):
        self.assertEqual(self._verzoek("2026120100001")["bevoegdGezagSoort"], "gemeente")
        self.assertEqual(
            self._verzoek("2026120100002")["bevoegdGezagSoort"],
            "Behandeldienst (namens waterschap)",
        )
        self.assertEqual(
            self._verzoek("2026120100003", "Verzoeken_punten")["bevoegdGezagSoort"], "provincie"
        )

    def test_dubbel_record_wordt_een_keer_meegenomen(self):
        historie = [r for r in self._rijen("Proces_historie") if r["verzoeknummer"] == "2026120100002"]
        self.assertEqual(len(historie), 1)

    def test_slotmelding_noemt_de_aantallen(self):
        tekst = self.meldingen[0][2]
        self.assertIn("4 verzoeken verwerkt", tekst)
        self.assertIn("3 als vlak", tekst)
        self.assertIn("1 als punt", tekst)
        self.assertNotIn("zonder bruikbare locatie", tekst)
        self.assertIn("1 dubbele record(s) overgeslagen", tekst)

    def test_ongeldige_geometrie_is_hersteld(self):
        self.assertIn("1 geometrie", self.meldingen[0][2])
        self.assertIn("hersteld", self.meldingen[0][2])

    def test_activiteiten_zijn_gecategoriseerd(self):
        categorieen = {r["activiteitNaam"]: r["activiteitCategorie"] for r in self._rijen("Activiteiten")}
        self.assertEqual(categorieen["Boom kappen"], "Groen & natuur")
        self.assertEqual(categorieen["Garage bouwen"], "Bouwen")

    def test_stijlbestanden_staan_naast_de_uitvoer(self):
        # Per stijl een bestand voor de vlakken en een voor de punten.
        self.assertEqual(stijlbestanden_naast(self.pad), [
            "uit_stijl_activiteit.qml",
            "uit_stijl_activiteit_punten.qml",
            "uit_stijl_bevoegdgezag.qml",
            "uit_stijl_bevoegdgezag_punten.qml",
            "uit_stijl_bevoegdgezagsoort.qml",
            "uit_stijl_bevoegdgezagsoort_punten.qml",
        ])

    def test_lagen_staan_in_het_project_met_drie_stijlen(self):
        lagen = QgsProject.instance().mapLayersByName("Verzoeken_vlakken")
        self.assertEqual(len(lagen), 1)
        stijlen = set(lagen[0].styleManager().styles())
        self.assertTrue(
            {"Activiteit categorie", "Bevoegd gezag categorie", "Bevoegd gezag soort"} <= stijlen,
            f"gevonden stijlen: {sorted(stijlen)}",
        )


class CategorisatiebestandenTest(unittest.TestCase):
    """De CSV-bestanden die gebruikers mogen aanpassen, staan op hun plek."""

    def test_bestanden_bestaan(self):
        for pad in (
            activiteit_categorisatie.CATEGORY_ORDER_FILE,
            activiteit_categorisatie.KEYWORD_RULES_FILE,
            activiteit_categorisatie.OVERRIDES_FILE,
            activiteit_categorisatie.ORGANISATIE_RULES_FILE,
        ):
            self.assertTrue(os.path.isfile(pad), pad)

    def test_map_staat_bij_de_conversie(self):
        self.assertTrue(
            activiteit_categorisatie.KEYWORD_RULES_FILE.replace("\\", "/").endswith(
                "dso_toolkit/verzoeken_conversie/categorisatie/activiteit_trefwoorden.csv"
            )
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
