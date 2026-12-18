# Validatieverslag versie 3.1.0

Datum: 18 december 2026
Tak: `review-verbeteringen`, uitgaand van versie 3.0.0 (commit `1b54b7f`).
Plan: [2026-12-18-verbeterplan-review.md](2026-12-18-verbeterplan-review.md).

## Wat is gedraaid

| Controle | Uitkomst |
| --- | --- |
| Alle tests, QGIS 3.34.4, Linux zonder beeldscherm, met `TAM_REPOSITORY` | 147 tests, alle geslaagd, geen overgeslagen |
| Dezelfde tests tegen het uitgepakte zip-bestand | 147 geslaagd |
| Alle tests in de container met QGIS 3.40.15, Qt 5.15.13 (GitHub Actions) | 147 tests, 146 geslaagd, 1 overgeslagen (de vergelijking met een lokale kopie van de TAM-repository; het referentiebestand is wel vergeleken) |
| Zip-bestand bouwen en controleren (`tests/controleer_zip.py`) | In orde |
| Vergelijking met 3.0.0 op het voorbeeldbestand | Alle lagen, attributen en geometrie gelijk |
| Vergelijking met 3.0.0 op een echte export (1.964 records, 1.698 verzoeken) | Alle lagen, attributen en geometrie gelijk |

De echte export staat niet in de repository. In die export levert de nieuwe
regel voor bevoegd gezag, behandeldienst en laatste update dezelfde uitkomst
als de oude. Dat de regel in andere gevallen anders uitpakt, is met eigen
voorbeelden getest (`tests/test_verwerking.py`).

Versie 3.0.0 had 56 tests. Er zijn 91 tests bijgekomen.

## Per punt uit de review

| Punt | Wijziging | Bestanden | Test | Resterende beperking |
| --- | --- | --- | --- | --- |
| 1 Bestaande uitvoer | Vraag vooraf; schrijven in een tijdelijke map; aantallen controleren; dan vervangen. Geladen lagen gaan eerst uit het project. | `uitvoer.py` (nieuw), `dialoog.py` | `BestaandeUitvoerTest` (7) | Niet op Windows getest. Bij Shapefile, GeoJSON en GML worden de bestanden één voor één vervangen. |
| 2 Schrijffouten | Resultaat van elk blok en van het afsluiten gecontroleerd; objecten per laag geteld na het schrijven. | `dialoog.py`, `uitvoer.py` | `SchrijffoutTest` (5) | De fouten zijn nagebootst; een volle schijf is niet echt gemaakt. |
| 3 Invoer | Controle per record; volgnummer op waarde; lege geometrie telt als geen locatie; mislukt omrekenen per verzoek gemeld; slotmelding met aantallen. | `dso_data_processing.py`, `dialoog.py` | `InvoerTest` (13), `VerzoekGeometrieTest` (4) | Er is geen volledig schema voor alle geneste velden; gecontroleerd wordt wat de code gebruikt. |
| 4 Eén taak tegelijk | Tweede start genegeerd; muis en toetsenbord wachten; stelsel bij de start vastgelegd; toestand altijd hersteld. | beide `dialoog.py` | `EenTaakTegelijkTest` (3), `ExportvensterTest` (4) | Geen annuleerknop. Wijzigingen door andere plugins tijdens het werk zijn niet uitgesloten. |
| 5 Datums | Echte datums en tijdstippen; ontdubbelen op tijdstip; gelijk tijdstip met andere inhoud wordt gemeld. | `dso_data_processing.py` | `DatumTest` (4), `OntdubbelenTest` (6) | De export noemt geen tijdzone; tijdstippen worden alleen onderling vergeleken. |
| 6 Bestandsnamen | Hele naam begrensd in bytes; uniek na inkorten; Windows-namen met extensie; uniek tijdelijk bestand; te lang pad gemeld. | `naamgeving.py`, `geojson_schrijver.py`, `exporteren.py` | `NaamgevingRandgevallenTest` (9), `TijdelijkBestandTest` (3) | De Windows-regels zijn op Linux getest, niet op Windows. |
| 7 Stijlen en categorieën | Uitkomst van `saveNamedStyle` goed gelezen; stijlen altijd in het GeoPackage; stijlbestanden per soort laag; CSV-bestanden gecontroleerd. | `layer_styling.py`, `activiteit_categorisatie.py`, `dialoog.py` | `StijlenTest` (5), `CsvControleTest` (5) | Kleuren per categorie staan nog in de code; een nieuwe categorie wordt grijs. |
| 8 Knippen | Bewerking zonder resultaat is een fout; bij een mislukt knipvlak geen restbestand; ongeldig stelsel is een fout. | `geojson_schrijver.py`, `exporteren.py` | `GeometriefoutTest` (9) | Een echte GEOS-storing is niet opgewekt; de fouten zijn nagebootst. |
| 9 Voortgang en schaal | Voortgang telt de rijen die geschreven worden. De bewering over 1 miljoen objecten is uit de code gehaald. | `dialoog.py` | `VoortgangTest` (4) | Geheugengebruik is niet gemeten en niet veranderd. |
| 10 Domein | Bevoegd gezag en behandeldienst van het laatst opgehaalde record; laatste update is het laatste tijdstip van ophalen. | `dso_data_processing.py`, README | `ActueleStandTest` (7) | De lezing van het antwoord over `datumLaatsteUpdate` moet de eigenaar nog bevestigen. |
| 11 Afwerking | Tests automatisch op QGIS 3.40; TAM-referentiebestand; controle van de zip; metadata naar `dso-toolkit`; test voor opnieuw laden. | `.github/workflows/tests.yml`, `tests/` | `RepositoryTest` (2), `PluginTest` (8), `MetadataTest` (3) | Qt6 niet getest. |

## Niet gevalideerd

- **Windows.** Het vervangen van een GeoPackage dat in het project geladen
  is, is de stap die daar het meest kan afwijken. Onder Linux staan er op
  het moment van vervangen geen verwijzingen naar het bestand meer open.
- **QGIS-desktop zelf.** Alle tests draaien zonder beeldscherm.
- **Qt6 / QGIS 4.**
- **Grote exports.** De grootste gebruikte export heeft 1.964 records.
