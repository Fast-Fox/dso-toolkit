# -*- coding: utf-8 -*-
"""
Tests voor de verwerking van records (dso_data_processing): datums,
ontdubbelen en de regels voor bevoegd gezag, behandeldienst en de laatste
update. Deze functies gebruiken geen QGIS.

De regels komen van de eigenaar van de plugin en uit een echte export; zie
docs/ontwerp/2026-12-18-verbeterplan-review.md, paragraaf 7.

Uitvoeren vanuit de hoofdmap van de repository:

    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import copy
import unittest

import qgis_start  # noqa: F401  (zet het zoekpad)

from dso_toolkit.verzoeken_conversie import dso_data_processing as dp

GEMEENTE = {"organisatieIdentificatieNummer": "00000001001234567000", "naam": "Gemeente Voorbeeldstad"}
PROVINCIE = {"organisatieIdentificatieNummer": "00000001001111111000", "naam": "Provincie Voorbeeldland"}
DIENST_A = {"organisatieIdentificatieNummer": "00000001002222222000", "naam": "Omgevingsdienst A"}
DIENST_B = {"organisatieIdentificatieNummer": "00000001003333333000", "naam": "Omgevingsdienst B"}


def record(volgnummer="000", opgehaald="5-10-2026, 08:15:00", **velden):
    """Een record zoals in de export, met redelijke standaardwaarden."""
    basis = {
        "verzoeknummer": "2026100500001", "volgnummer": volgnummer, "doelVerzoek": "Initieren",
        "verzoekType": "Aanvraag vergunning", "datumIngediend": "5-10-2026", "tijdIngediend": "08:00:00",
        "recordRetrieved": opgehaald, "bevoegdGezag": GEMEENTE, "behandeldienst": None,
        "activiteit": [], "locatie": {"geometrie": {"type": "Point", "coordinates": [5.1, 52.0]}},
    }
    basis.update(velden)
    return basis


def kenmerken(records):
    resultaten = dp.process_records(dp.merge_records([records]))
    assert len(resultaten) == 1
    return resultaten[0]["attributes"]


class DatumTest(unittest.TestCase):
    def test_datum_die_niet_bestaat_wordt_geweigerd(self):
        self.assertEqual(dp.parse_nl_date("31-02-2026"), "")
        self.assertEqual(dp.parse_nl_date("29-2-2026"), "")
        self.assertEqual(dp.parse_nl_date("29-2-2028"), "2028-02-29")

    def test_dag_en_maand_met_een_of_twee_cijfers(self):
        self.assertEqual(dp.parse_nl_date("5-10-2026"), "2026-10-05")
        self.assertEqual(dp.parse_nl_date("05-1-2026"), "2026-01-05")

    def test_tijdstip_met_een_of_twee_cijfers_voor_het_uur(self):
        self.assertEqual(dp.parse_nl_datetime("5-10-2026, 08:15:00"), "2026-10-05 08:15:00")
        self.assertEqual(dp.parse_nl_datetime("5-10-2026, 8:15:00"), "2026-10-05 08:15:00")

    def test_tijdstip_dat_niet_bestaat_wordt_geweigerd(self):
        for tekst in ("5-10-2026, 25:00:00", "5-10-2026, 08:61:00", "31-2-2026, 08:00:00",
                      "5-10-2026", "", None, 5):
            self.assertEqual(dp.parse_nl_datetime(tekst), "", tekst)


class OntdubbelenTest(unittest.TestCase):
    def test_het_laatst_opgehaalde_record_blijft_ook_bij_een_uur_van_een_cijfer(self):
        oud = record(opgehaald="8-12-2026, 9:00:00", behandeldienst=DIENST_A)
        nieuw = record(opgehaald="8-12-2026, 10:00:00", behandeldienst=DIENST_B)
        for volgorde in ([oud, nieuw], [nieuw, oud]):
            rapport = {}
            bewaard = dp.merge_records([volgorde], rapport)
            self.assertEqual(len(bewaard), 1)
            self.assertEqual(bewaard[0]["behandeldienst"], DIENST_B)
            self.assertEqual(rapport, {"dubbel": 1, "conflicten": []})

    def test_de_dag_telt_als_getal_en_niet_als_tekst(self):
        oud = record(opgehaald="9-12-2026, 08:00:00", behandeldienst=DIENST_A)
        nieuw = record(opgehaald="10-12-2026, 08:00:00", behandeldienst=DIENST_B)
        self.assertEqual(dp.merge_records([[nieuw, oud]])[0]["behandeldienst"], DIENST_B)

    def test_volgnummer_wordt_op_waarde_vergeleken(self):
        records = [record(volgnummer="001"), record(volgnummer=1), record(volgnummer="1")]
        self.assertEqual(len(dp.merge_records([records])), 1)
        self.assertEqual(len(dp.merge_records([[record("000"), record("001")]])), 2)

    def test_gelijk_tijdstip_met_andere_inhoud_wordt_gemeld(self):
        een = record(behandeldienst=DIENST_A)
        twee = record(behandeldienst=DIENST_B)
        rapport = {}
        bewaard = dp.merge_records([[een, twee]], rapport)
        self.assertEqual(bewaard[0]["behandeldienst"], DIENST_A)  # het eerst gelezen record
        self.assertEqual(rapport["conflicten"], [("2026100500001", "000")])

    def test_identiek_record_in_twee_bestanden_is_geen_conflict(self):
        rapport = {}
        dp.merge_records([[record()], [copy.deepcopy(record())]], rapport)
        self.assertEqual(rapport, {"dubbel": 1, "conflicten": []})

    def test_record_zonder_leesbaar_tijdstip_verliest_van_een_met(self):
        zonder = record(opgehaald="onbekend", behandeldienst=DIENST_A)
        met = record(behandeldienst=DIENST_B)
        self.assertEqual(dp.merge_records([[met, zonder]])[0]["behandeldienst"], DIENST_B)


class ActueleStandTest(unittest.TestCase):
    """Bevoegd gezag en behandeldienst komen van het laatst opgehaalde record."""

    def test_gewijzigde_behandeldienst(self):
        a = kenmerken([
            record("000", "5-10-2026, 08:00:00", behandeldienst=DIENST_A),
            record("000", "20-10-2026, 08:00:00", behandeldienst=DIENST_B),
        ])
        self.assertEqual(a["behandeldienstNaam"], "Omgevingsdienst B")

    def test_wijziging_op_een_lager_volgnummer_na_een_aanvulling(self):
        a = kenmerken([
            record("000", "20-10-2026, 08:00:00", behandeldienst=DIENST_B),
            record("001", "7-10-2026, 08:00:00", behandeldienst=DIENST_A, doelVerzoek="Aanvullen"),
        ])
        self.assertEqual(a["behandeldienstNaam"], "Omgevingsdienst B")
        self.assertEqual(a["datumLaatsteUpdate"], "2026-10-20 08:00:00")

    def test_verwijderde_behandeldienst_blijft_leeg(self):
        a = kenmerken([
            record("000", "5-10-2026, 08:00:00", behandeldienst=DIENST_A),
            record("001", "9-10-2026, 08:00:00", behandeldienst=None, doelVerzoek="Aanvullen"),
        ])
        self.assertEqual((a["behandeldienstNaam"], a["behandeldienstOIN"]), ("", ""))
        self.assertEqual(a["bevoegdGezagSoort"], "gemeente")

    def test_later_toegevoegde_behandeldienst(self):
        a = kenmerken([
            record("000", "5-10-2026, 08:00:00"),
            record("001", "9-10-2026, 08:00:00", behandeldienst=DIENST_A, doelVerzoek="Aanvullen"),
        ])
        self.assertEqual(a["behandeldienstNaam"], "Omgevingsdienst A")
        self.assertEqual(a["bevoegdGezagSoort"], "Behandeldienst (namens gemeente)")

    def test_gewijzigd_bevoegd_gezag(self):
        a = kenmerken([
            record("000", "5-10-2026, 08:00:00", bevoegdGezag=GEMEENTE),
            record("001", "9-10-2026, 08:00:00", bevoegdGezag=PROVINCIE, doelVerzoek="Aanvullen"),
        ])
        self.assertEqual(a["bevoegdGezagNaam"], "Provincie Voorbeeldland")
        self.assertEqual(a["bevoegdGezagSoort"], "provincie")

    def test_laatste_update_is_het_laatste_tijdstip_van_ophalen(self):
        a = kenmerken([
            record("000", "10-12-2026, 12:00:00"),
            record("001", "5-12-2026, 12:00:00", doelVerzoek="Aanvullen"),
        ])
        self.assertEqual(a["datumLaatsteUpdate"], "2026-12-10 12:00:00")

    def test_intrekking_bepaalt_de_status(self):
        a = kenmerken([
            record("000", "5-10-2026, 08:00:00"),
            record("999", "9-10-2026, 08:00:00", doelVerzoek="Intrekken"),
        ])
        self.assertEqual(a["status"], "Ingetrokken")


class VerzoekGeometrieTest(unittest.TestCase):
    def test_lege_of_onvolledige_vlakken_worden_overgeslagen(self):
        for coordinaten in ([[]], [], [[[5, 52], [5.1, 52]]], None, "tekst"):
            self.assertEqual(dp.collect_polygon_parts({"type": "Polygon", "coordinates": coordinaten}), [])

    def test_bruikbare_delen_van_een_verzameling_blijven(self):
        vlak = [[[5, 52], [5.1, 52], [5.1, 52.1], [5, 52]]]
        geometrie = {"type": "GeometryCollection", "geometries": [
            {"type": "Polygon", "coordinates": [[]]},
            {"type": "Polygon", "coordinates": vlak},
            {"type": "MultiPolygon", "coordinates": [vlak, [[]]]},
        ]}
        self.assertEqual(dp.collect_polygon_parts(geometrie), [vlak, vlak])

    def test_punt_zonder_bruikbare_coordinaten(self):
        self.assertIsNone(dp.first_point({"type": "Point", "coordinates": []}))
        self.assertEqual(dp.first_point({"type": "Point", "coordinates": [5.1, 52.0]}), [5.1, 52.0])

    def test_geometrie_komt_van_het_eerste_record_met_een_bruikbare_locatie(self):
        vlak = {"type": "Polygon", "coordinates": [[[5, 52], [5.1, 52], [5.1, 52.1], [5, 52]]]}
        resultaat = dp.process_records([
            record("000", locatie={"geometrie": {"type": "Polygon", "coordinates": [[]]}}),
            record("001", "9-10-2026, 08:00:00", locatie={"geometrie": vlak}),
        ])[0]
        self.assertEqual(resultaat["geometry_type"], "polygon")


if __name__ == "__main__":
    unittest.main(verbosity=2)
