# Planning DSO toolkit

Bijgewerkt: 18 december 2026

## Nu: versie 3.1.0 (betrouwbaarheid)

Aanleiding is een externe review van versie 3.0.0. Het oordeel per bevinding
en de onderbouwing staan in
[ontwerp/2026-12-18-verbeterplan-review.md](ontwerp/2026-12-18-verbeterplan-review.md).
Het werk staat op de tak `review-verbeteringen`.

| Stap | Wat | Punt uit de review |
| --- | --- | --- |
| 0 | Tests draaien automatisch op QGIS 3.40 bij elke wijziging; koppelingen naar `dso-toolkit` | 11 |
| 1 | Uitvoer veilig schrijven: vragen voor vervangen, tijdelijke map, controleren, dan pas vervangen | 1, 2 |
| 2 | Invoer controleren, domeinregels voor bevoegd gezag en behandeldienst, aantallen in de slotmelding | 3, 10 |
| 3 | Eén taak tegelijk: geen dubbele start, geen wijzigingen tijdens het werk | 4 |
| 4 | Datums als echte datums, veilige bestandsnamen, kloppende voortgang | 5, 6, 9 |
| 5 | Stijlen altijd in het GeoPackage, fouten bij stijlen melden, CSV-bestanden controleren | 7 |
| 6 | Knippen: een mislukte bewerking is een fout en geen "geen overlap" | 8 |
| 7 | Afronden: README, changelog, zip-bestand om te testen | 11 |

Stand op 18 december 2026: alle stappen zijn gebouwd en getest; zie het
[validatieverslag](ontwerp/2026-12-18-validatieverslag-3.1.0.md). Wat nog
moet gebeuren:

1. De eigenaar test het zip-bestand op Windows, met name opnieuw converteren
   naar een GeoPackage dat in het project geladen is.
2. De eigenaar bevestigt de lezing van `datumLaatsteUpdate`: het laatste
   tijdstip waarop een record van het verzoek is opgehaald.
3. Samenvoegen met `main` en een release maken.

## Later

Niet ingepland. De volgorde is geen prioriteit.

### Nieuwe gegevens in de uitvoer

- **Aantal wijzigingen van bevoegd gezag en behandeldienst per verzoek.**
  Gevraagd door de eigenaar. Een wijziging verschijnt in de export als een
  tweede record met hetzelfde volgnummer. Het ontdubbelen gooit het oudere
  record nu weg; voor deze telling moet het bewaard blijven.
- **De `punaise` uit de export gebruiken.** Elk record heeft een punt met
  lengte- en breedtegraad. Bruikbaar als locatie voor verzoeken zonder vlak,
  of als aparte puntenlaag.
- **Aparte tabel voor verzoeken zonder locatie.** Nu staat alleen het aantal
  in de slotmelding.

### Bediening

- **Annuleren van een lopende conversie of export**, met de verwerking op de
  achtergrond.
- **Kleuren per categorie in `categorie_volgorde.csv`**, zodat een nieuwe
  categorie op één plek wordt toegevoegd.
- **Eigen CSV-bestanden buiten de pluginmap bewaren**, zodat een update ze
  niet terugzet.

### Onderhoud

- **Meten met grote exports**: doorlooptijd en geheugen bij 100.000 en meer
  verzoeken. Pas daarna beslissen over verwerking met begrensd geheugen.
- **Conversie geschikt maken voor Qt6** (QGIS 4).
- **Engelse functienamen in de conversiecode vertalen** naar het Nederlands,
  zoals in de exportcode.
- **Trefwoord `ontgronding`** vangt de activiteit "Ontgronden" niet; die valt
  nu onder Overig.

### Documentatie

- **Handleiding bijwerken na 3.1.0**: de slotmelding en de vraag bij
  vervangen veranderen, dus ook de schermafbeeldingen daarvan.
- **HTML-versie van de handleiding.**
- **Paragraaf 7.6 van de handleiding**: hoe je een locatiefilter inlaadt in
  de Verzoekenmonitor.
