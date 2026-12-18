# -*- coding: utf-8 -*-
"""
Tests voor de betrouwbaarheid van "Verzoeken converteren": wat er gebeurt als
het misgaat. Geen onbedoeld vervangen van bestaande uitvoer, geen succesmelding
bij een mislukte of onvolledige conversie, duidelijke meldingen bij ongeldige
invoer en geen dubbele start.

Elke test controleert de bestanden op schijf en de meldingen die de gebruiker
ziet, niet de interne toestand van de code.

Uitvoeren vanuit de hoofdmap van de repository:

    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import copy
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import types
import unittest

import qgis_start

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QTimer
from qgis.PyQt.QtWidgets import QApplication

from dso_toolkit.verzoeken_conversie import dialoog as cd
from dso_toolkit.verzoeken_conversie import uitvoer

from hulp_conversie import voer_conversie_uit

VOORBEELD = os.path.join(qgis_start.GEGEVENSMAP, "verzoeken_voorbeeld.json")
with open(VOORBEELD, encoding="utf-8") as _f:
    RECORDS = json.load(_f)


def _hash(pad):
    with open(pad, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _tabellen(gpkg):
    verbinding = sqlite3.connect(gpkg)
    try:
        return {rij[0] for rij in verbinding.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        verbinding.close()


def _aantal(gpkg, laag):
    return QgsVectorLayer(f"{gpkg}|layername={laag}", "controle", "ogr").featureCount()


class ConversieBasis(unittest.TestCase):
    """Tijdelijke map per test, een leeg project en hulpfuncties."""

    def setUp(self):
        QgsProject.instance().removeAllMapLayers()
        self.map = tempfile.mkdtemp(prefix="dso_toolkit_test_")
        self.doel = os.path.join(self.map, "uit.gpkg")

    def tearDown(self):
        QgsProject.instance().removeAllMapLayers()
        # Verwijderde lagen echt laten opruimen voordat hun bestanden verdwijnen.
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        shutil.rmtree(self.map, ignore_errors=True)

    def schrijf_invoer(self, records, naam="invoer.json"):
        pad = os.path.join(self.map, naam)
        with open(pad, "w", encoding="utf-8") as f:
            json.dump(records, f)
        return pad

    def converteer(self, records=None, **opties):
        invoer = VOORBEELD if records is None else self.schrijf_invoer(records)
        opties.setdefault("toevoegen", False)
        return voer_conversie_uit(cd.DSOVerzoekenConversieDialog, [invoer], self.doel, **opties)

    def soorten(self, meldingen):
        return [soort for soort, _, _ in meldingen]

    def assertGeenTijdelijkeMappen(self):
        resten = [n for n in os.listdir(self.map) if n.startswith(uitvoer.VOORVOEGSEL_TIJDELIJKE_MAP)]
        self.assertEqual(resten, [], "er is een tijdelijke map achtergebleven")

    def maak_bestaande_uitvoer_met_eigen_tabel(self):
        """Een eerdere conversie, waaraan de gebruiker zelf een tabel toevoegde."""
        self.assertEqual(self.soorten(self.converteer()), ["information"])
        verbinding = sqlite3.connect(self.doel)
        verbinding.execute("CREATE TABLE eigen_notities(tekst TEXT)")
        verbinding.execute("INSERT INTO eigen_notities VALUES ('bewaar mij')")
        verbinding.commit()
        verbinding.close()
        return _hash(self.doel)


class BestaandeUitvoerTest(ConversieBasis):
    """Punt 1 van de review: bestaande uitvoer veilig vervangen."""

    def test_zonder_toestemming_verandert_er_niets(self):
        voor = self.maak_bestaande_uitvoer_met_eigen_tabel()
        meldingen = self.converteer(vervangen=False)
        self.assertEqual(self.soorten(meldingen), ["question"])
        self.assertEqual(_hash(self.doel), voor)
        self.assertIn("eigen_notities", _tabellen(self.doel))
        self.assertGeenTijdelijkeMappen()

    def test_de_vraag_zegt_dat_het_hele_geopackage_wordt_vervangen(self):
        self.maak_bestaande_uitvoer_met_eigen_tabel()
        vraag = self.converteer(vervangen=False)[0][2]
        self.assertIn("uit.gpkg bestaat al", vraag)
        self.assertIn("Het hele GeoPackage wordt vervangen", vraag)

    def test_met_toestemming_wordt_het_bestand_vervangen(self):
        self.maak_bestaande_uitvoer_met_eigen_tabel()
        meldingen = self.converteer(RECORDS[:2], vervangen=True)
        self.assertEqual(self.soorten(meldingen), ["question", "information"])
        self.assertNotIn("eigen_notities", _tabellen(self.doel))
        self.assertEqual(_aantal(self.doel, "Verzoeken_vlakken"), 1)
        self.assertGeenTijdelijkeMappen()

    def test_eerste_conversie_stelt_geen_vraag(self):
        self.assertEqual(self.soorten(self.converteer()), ["information"])

    def test_fout_bij_tweede_laag_laat_bestaande_uitvoer_intact(self):
        voor = self.maak_bestaande_uitvoer_met_eigen_tabel()
        echt = cd._open_gpkg_writer
        aanroepen = []

        def faalt_bij_tweede(*args, **kwargs):
            aanroepen.append(args[1])
            if len(aanroepen) == 2:
                raise uitvoer.UitvoerFout("nagebootste fout bij de tweede laag")
            return echt(*args, **kwargs)

        cd._open_gpkg_writer = faalt_bij_tweede
        try:
            meldingen = self.converteer(vervangen=True)
        finally:
            cd._open_gpkg_writer = echt
        self.assertEqual(self.soorten(meldingen), ["question", "critical"])
        self.assertIn("nagebootste fout", meldingen[1][2])
        self.assertEqual(_hash(self.doel), voor)
        self.assertGeenTijdelijkeMappen()

    def test_doel_is_geladen_in_het_project(self):
        self.converteer(toevoegen=True)
        project = QgsProject.instance()
        aantal_lagen = len(project.mapLayers())
        self.assertEqual(aantal_lagen, 6)

        meldingen = self.converteer(RECORDS[:2], toevoegen=True, vervangen=True)
        self.assertEqual(self.soorten(meldingen), ["question", "information"])
        self.assertIn("staan in het project", meldingen[0][2])
        # De oude lagen zijn weg; er staan geen lagen dubbel.
        namen = sorted(laag.name() for laag in project.mapLayers().values())
        self.assertEqual(len(namen), len(set(namen)), namen)
        vlakken = project.mapLayersByName("Verzoeken_vlakken")[0]
        self.assertTrue(vlakken.isValid())
        self.assertEqual(vlakken.featureCount(), 1)
        self.assertGeenTijdelijkeMappen()

    def test_andere_formaten_ruimen_verouderde_bestanden_op(self):
        self.doel = os.path.join(self.map, "uit.geojson")
        self.converteer(bestandsformaat="GeoJSON")
        self.assertTrue(os.path.isfile(os.path.join(self.map, "uit_punten.geojson")))
        # Tweede conversie zonder punten: het oude puntenbestand mag niet blijven staan.
        zonder_punt = [r for r in RECORDS if r["verzoeknummer"] != "2026120100003"]
        meldingen = self.converteer(zonder_punt, bestandsformaat="GeoJSON", vervangen=True)
        self.assertEqual(self.soorten(meldingen), ["question", "information"])
        self.assertIn("uit_punten.geojson", meldingen[0][2])
        self.assertFalse(os.path.exists(os.path.join(self.map, "uit_punten.geojson")))
        self.assertTrue(os.path.isfile(os.path.join(self.map, "uit_vlakken.geojson")))


class _Schrijver:
    """Echte schrijver waarvan één handeling nagebootst mislukt."""

    def __init__(self, echt, faal_bij_blok=None, flush_mislukt=False, teller=None):
        self._echt = echt
        self._faal_bij_blok = faal_bij_blok
        self._flush_mislukt = flush_mislukt
        self._teller = teller if teller is not None else [0]

    def addFeatures(self, objecten):
        self._teller[0] += 1
        if self._faal_bij_blok == self._teller[0]:
            return False
        return self._echt.addFeatures(objecten)

    def flushBuffer(self):
        return False if self._flush_mislukt else self._echt.flushBuffer()

    def hasError(self):
        return self._echt.hasError()

    def errorMessage(self):
        return "nagebootste schrijffout"


class SchrijffoutTest(ConversieBasis):
    """Punt 2 van de review: een mislukte schrijfactie is geen succes."""

    def _converteer_met(self, **schrijver_opties):
        echt = cd._open_gpkg_writer
        teller = [0]
        cd._open_gpkg_writer = lambda *a, **k: _Schrijver(echt(*a, **k), teller=teller, **schrijver_opties)
        try:
            return self.converteer(vervangen=True)
        finally:
            cd._open_gpkg_writer = echt

    def test_geweigerd_blok_geeft_een_foutmelding_en_geen_bestand(self):
        meldingen = self._converteer_met(faal_bij_blok=1)
        self.assertEqual(self.soorten(meldingen), ["critical"])
        self.assertIn("nagebootste schrijffout", meldingen[0][2])
        self.assertFalse(os.path.exists(self.doel))
        self.assertGeenTijdelijkeMappen()

    def test_mislukt_wegschrijven_van_de_buffer_geeft_een_foutmelding(self):
        meldingen = self._converteer_met(flush_mislukt=True)
        self.assertEqual(self.soorten(meldingen), ["critical"])
        self.assertFalse(os.path.exists(self.doel))

    def test_fout_na_een_eerder_geslaagd_blok_laat_bestaande_uitvoer_intact(self):
        voor = self.maak_bestaande_uitvoer_met_eigen_tabel()
        blokgrootte = cd.GPKG_CHUNK_SIZE
        cd.GPKG_CHUNK_SIZE = 2  # drie vlakken: het tweede blok mislukt
        try:
            meldingen = self._converteer_met(faal_bij_blok=2)
        finally:
            cd.GPKG_CHUNK_SIZE = blokgrootte
        self.assertEqual(self.soorten(meldingen), ["question", "critical"])
        self.assertEqual(_hash(self.doel), voor)
        self.assertGeenTijdelijkeMappen()

    def test_te_weinig_objecten_in_het_bestand_wordt_opgemerkt(self):
        echt = uitvoer.tel_objecten
        uitvoer.tel_objecten = lambda pad, laag=None: max(echt(pad, laag) - 1, 0)
        try:
            meldingen = self.converteer()
        finally:
            uitvoer.tel_objecten = echt
        self.assertEqual(self.soorten(meldingen), ["critical"])
        self.assertIn("onvolledig", meldingen[0][2])
        self.assertFalse(os.path.exists(self.doel))

    def test_geslaagde_conversie_heeft_de_verwachte_aantallen(self):
        self.assertEqual(self.soorten(self.converteer()), ["information"])
        self.assertEqual(
            {laag: uitvoer.tel_objecten(self.doel, laag) for laag in
             ("Verzoeken_vlakken", "Verzoeken_punten", "Proces_historie", "Activiteiten")},
            {"Verzoeken_vlakken": 3, "Verzoeken_punten": 1, "Proces_historie": 6, "Activiteiten": 6},
        )


class InvoerTest(ConversieBasis):
    """Punt 3 van de review: ongeldige invoer en ontbrekende geometrie."""

    def assertOngeldig(self, records, *fragmenten):
        meldingen = self.converteer(records)
        self.assertEqual(self.soorten(meldingen), ["critical"], meldingen)
        self.assertEqual(meldingen[0][1], "Ongeldige invoer")
        for fragment in ("invoer.json",) + fragmenten:
            self.assertIn(fragment, meldingen[0][2])
        self.assertFalse(os.path.exists(self.doel))

    def test_record_dat_null_is(self):
        self.assertOngeldig([None], "record 1", "geen object")

    def test_record_dat_tekst_is(self):
        self.assertOngeldig([RECORDS[0], "tekst"], "record 2", "geen object")

    def test_ontbrekend_verzoeknummer(self):
        record = copy.deepcopy(RECORDS[0])
        del record["verzoeknummer"]
        self.assertOngeldig([RECORDS[1], record], "record 2", "verzoeknummer")

    def test_ontbrekend_volgnummer_noemt_het_verzoek(self):
        record = copy.deepcopy(RECORDS[0])
        del record["volgnummer"]
        self.assertOngeldig([record], "record 1", "verzoek 2026120100001", "volgnummer")

    def test_onderdelen_met_het_verkeerde_type(self):
        for veld, waarde in (("bevoegdGezag", "tekst"), ("behandeldienst", 5),
                             ("locatie", []), ("activiteit", "tekst"), ("activiteit", [1])):
            with self.subTest(veld=veld, waarde=waarde):
                record = copy.deepcopy(RECORDS[0])
                record[veld] = waarde
                self.assertOngeldig([record], "record 1", veld)

    def test_records_zonder_nummers_vallen_niet_stil_samen(self):
        self.assertOngeldig([{"doelVerzoek": "Initieren"}, {"doelVerzoek": "Aanvullen"}],
                            "record 1", "record 2")

    def test_hoofdstructuur_is_geen_lijst(self):
        meldingen = self.converteer({"records": RECORDS})
        self.assertEqual([(s, t) for s, t, _ in meldingen], [("critical", "Onverwacht formaat")])
        self.assertIn("bevat geen lijst", meldingen[0][2])

    def test_dezelfde_melding_met_de_optionele_lezer_ijson(self):
        nep = types.ModuleType("ijson")
        nep.items = lambda bestand, pad: iter(json.load(bestand))
        sys.modules["ijson"] = nep
        zonder = self.converteer({"records": RECORDS})
        try:
            met = self.converteer({"records": RECORDS})
            geldig = self.converteer(RECORDS)
        finally:
            del sys.modules["ijson"]
        self.assertEqual(met, zonder)
        self.assertEqual(self.soorten(geldig), ["information"])
        self.assertEqual(_aantal(self.doel, "Verzoeken_vlakken"), 3)

    def test_volgnummer_als_getal_of_tekst_is_hetzelfde_record(self):
        als_getal = copy.deepcopy(RECORDS[0])
        als_getal["volgnummer"] = 1
        met_nullen = copy.deepcopy(RECORDS[0])
        met_nullen["volgnummer"] = "001"
        meldingen = self.converteer([RECORDS[0], als_getal, met_nullen])
        self.assertEqual(self.soorten(meldingen), ["information"])
        self.assertIn("2 dubbele record(s) overgeslagen", meldingen[0][2])
        self.assertEqual(_aantal(self.doel, "Proces_historie"), 1)

    def test_verzoek_zonder_locatie_staat_in_de_slotmelding(self):
        zonder = copy.deepcopy(RECORDS[0])
        zonder["verzoeknummer"] = "2026129999999"
        zonder["locatie"] = None
        meldingen = self.converteer(RECORDS + [zonder])
        self.assertEqual(self.soorten(meldingen), ["information"])
        self.assertIn("5 verzoeken verwerkt", meldingen[0][2])
        self.assertIn("1 zonder bruikbare locatie", meldingen[0][2])
        self.assertEqual(_aantal(self.doel, "Verzoeken_vlakken"), 3)

    def test_alleen_verzoeken_zonder_locatie_geeft_geen_succesmelding(self):
        record = copy.deepcopy(RECORDS[0])
        record.pop("locatie")
        for detailtabellen in (False, True):
            with self.subTest(detailtabellen=detailtabellen):
                meldingen = self.converteer([record], detailtabellen=detailtabellen)
                self.assertEqual([(s, t) for s, t, _ in meldingen], [("warning", "Geen uitvoer gemaakt")])
                self.assertFalse(os.path.exists(self.doel))
                self.assertEqual([n for n in os.listdir(self.map) if n.endswith(".qml")], [])

    def test_lege_polygoon_komt_niet_als_leeg_object_in_de_laag(self):
        leeg = copy.deepcopy(RECORDS[0])
        leeg["verzoeknummer"] = "2026129999998"
        leeg["locatie"]["geometrie"] = {"type": "Polygon", "coordinates": [[]]}
        meldingen = self.converteer(RECORDS + [leeg])
        self.assertIn("1 zonder bruikbare locatie", meldingen[0][2])
        laag = QgsVectorLayer(f"{self.doel}|layername=Verzoeken_vlakken", "controle", "ogr")
        self.assertEqual(laag.featureCount(), 3)
        self.assertFalse(any(f.geometry().isEmpty() for f in laag.getFeatures()))

    def test_geometrie_die_niet_om_te_rekenen_is_wordt_gemeld(self):
        buiten = copy.deepcopy(RECORDS[0])
        buiten["verzoeknummer"] = "2026129999997"
        buiten["locatie"]["geometrie"] = {
            "type": "Polygon",
            "coordinates": [[[5.0, 95.0], [5.1, 95.0], [5.1, 95.1], [5.0, 95.1], [5.0, 95.0]]],
        }
        meldingen = self.converteer(RECORDS + [buiten])
        self.assertEqual(self.soorten(meldingen), ["information"])
        self.assertIn("Geometrie niet bruikbaar", meldingen[0][2])
        self.assertIn("2026129999997", meldingen[0][2])
        self.assertIn("1 zonder bruikbare locatie", meldingen[0][2])
        self.assertEqual(_aantal(self.doel, "Verzoeken_vlakken"), 3)


class EenTaakTegelijkTest(ConversieBasis):
    """Punt 4 van de review: geen dubbele start, toestand altijd hersteld."""

    def _met_geteld_schrijven(self, tijdens, **opties):
        echt = cd.DSOVerzoekenConversieDialog.write_outputs
        aanroepen = []

        def geteld(dialoog, *args, **kwargs):
            aanroepen.append(1)
            return echt(dialoog, *args, **kwargs)

        cd.DSOVerzoekenConversieDialog.write_outputs = geteld
        try:
            meldingen = self.converteer(tijdens=tijdens, **opties)
        finally:
            cd.DSOVerzoekenConversieDialog.write_outputs = echt
        return meldingen, len(aanroepen)

    def test_tweede_start_tijdens_het_werk_wordt_genegeerd(self):
        dialogen = []

        def plan_tweede_start(dialoog):
            dialogen.append(dialoog)
            QTimer.singleShot(0, dialoog.run_conversion)

        meldingen, aantal = self._met_geteld_schrijven(plan_tweede_start)
        self.assertEqual(aantal, 1)
        self.assertEqual(self.soorten(meldingen), ["information"])
        self.assertEqual(_aantal(self.doel, "Verzoeken_vlakken"), 3)

    def test_knop_staat_uit_tijdens_het_werk_en_weer_aan_erna(self):
        tijdens_werk = []
        dialogen = []

        def onthoud(dialoog):
            dialogen.append(dialoog)
            QTimer.singleShot(0, lambda: tijdens_werk.append(dialoog.run_btn.isEnabled()))

        self.converteer(tijdens=onthoud)
        self.assertEqual(tijdens_werk, [False])
        self.assertTrue(dialogen[0].run_btn.isEnabled())
        self.assertIsNone(QApplication.overrideCursor())

    def test_toestand_is_hersteld_na_een_fout(self):
        dialogen = []
        echt = cd._open_gpkg_writer

        def faalt(*args, **kwargs):
            raise RuntimeError("onverwachte nagebootste fout")

        cd._open_gpkg_writer = faalt
        try:
            meldingen = self.converteer(tijdens=dialogen.append)
        finally:
            cd._open_gpkg_writer = echt
        self.assertEqual(self.soorten(meldingen), ["critical"])
        self.assertTrue(dialogen[0].run_btn.isEnabled())
        self.assertIsNone(QApplication.overrideCursor())
        # Na de fout kan de gebruiker het gewoon opnieuw proberen.
        self.assertEqual(self.soorten(self.converteer()), ["information"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
