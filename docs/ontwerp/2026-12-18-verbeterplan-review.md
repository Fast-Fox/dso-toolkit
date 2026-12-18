# Verbeterplan na externe review (naar versie 3.1.0)

Datum: 18 december 2026
Beoordeelde code: versie 3.0.0, commit `1b54b7f` (dit is nog steeds de laatste
commit op `main`).

## 1. Aanleiding

Een externe review (ChatGPT, 18 december 2026) heeft de code doorgelicht en
elf verbeterpunten opgeleverd, met dertien proeven als bewijs. Dit plan zegt
per punt of het klopt, hoe zwaar het weegt en wat we eraan doen.

## 2. Eigen controle

De bevindingen zijn nagerekend op dezelfde commit met QGIS 3.34.4 (de review
gebruikte 3.40.6). Het bijgeleverde proefscript was afgekapt na regel 127;
de controle is daarom met een eigen script gedaan.

| Nr | Bevinding uit de review | Nagerekend | Oordeel |
| --- | --- | --- | --- |
| 1 | Bestaand GeoPackage wordt zonder vraag vervangen | Ja | Klopt. Zwaarste punt. |
| 2 | Mislukte schrijfactie wordt als geslaagd gemeld | Ja | Klopt. Kleine reparatie. |
| 3 | `[null]` geeft een Python-fout; verzoek zonder locatie geeft "Conversie voltooid" zonder bestand; lege polygoon wordt een leeg object | Ja | Klopt. De gevraagde oplossing is zwaarder dan nodig. |
| 4 | Dubbele start mogelijk; exportvenster leest het stelsel tijdens het schrijven opnieuw | Gelezen in de code | Klopt, maar het risico is klein en de oplossing eenvoudig. |
| 5 | 31-02-2026 wordt geaccepteerd; 9:00 geldt als later dan 10:00 | Ja | Klopt. Of het in echte exports voorkomt, is onbekend. |
| 6 | Samengestelde bestandsnaam kan 403 tekens worden; `CON.txt` blijft staan | Niet nagerekend | Aannemelijk. Randgeval, goedkoop op te lossen. |
| 7 | Mislukt opslaan van een stijlbestand wordt als gelukt gemeld; stijlen komen alleen in het GeoPackage als de lagen aan het project worden toegevoegd | Deels (retourwaarde `saveNamedStyle` is tekst, dan ja/nee) | Klopt. |
| 8 | Een mislukte knipbewerking telt als "geen overlap" | Deels | Theoretisch, door de review zelf niet gereproduceerd. Wel eenvoudig te onderscheiden: geen overlap geeft een lege geometrie, een fout geeft geen geometrie. |
| 9 | Voortgang loopt op tot 302%; alle records staan tegelijk in het geheugen | Gelezen in de code | De voortgang klopt. Het geheugenverhaal is een ontwerpwens, geen fout. |
| 10 | Vragen over domeinaannames | n.v.t. | Terechte vragen. Alleen de eigenaar kan ze beantwoorden. |
| 11 | Geen automatische tests bij elke wijziging; metadata verwijst naar de oude repositorynaam | n.v.t. | Klopt. |

Extra gevonden bij het narekenen, niet in de review:

- **Opnieuw converteren naar een bestand dat in het project geladen is.**
  Onder Linux slaagt dit, maar de lagen komen er dubbel bij (12 werden 16)
  en de oude lagen wijzen naar een vervangen bestand. Onder Windows houdt
  QGIS het bestand vast; wat er dan gebeurt, is niet getest. Dit is het
  meest voorkomende geval: je draait de conversie opnieuw met een nieuwere
  export.
- **De slotmelding noemt geen aantallen.** "Conversie voltooid" zegt niet
  hoeveel verzoeken er zijn geschreven of overgeslagen. Punt 2 en 3 zijn
  daardoor onzichtbaar voor de gebruiker.

## 3. Oordeel over de review

**Wat goed is.** De bevindingen zijn concreet, met proeven onderbouwd, en de
review zegt zelf wat bevestigd is en wat alleen is gelezen. Alles wat is
nagerekend, klopt. De review heeft bovendien de 56 tests op QGIS 3.40.6
gedraaid: 55 geslaagd, 1 overgeslagen. Dat is de eerste onafhankelijke
bevestiging op de versie die de plugin als minimum noemt.

**Wat te zwaar is aangezet.**

- *Gegevensverlies.* De bronbestanden (de JSON-exports) worden nooit
  geraakt. Wat verloren kan gaan, is uitvoer die opnieuw te maken is, plus
  wat een gebruiker zelf aan hetzelfde GeoPackage heeft toegevoegd. Dat is
  ernstig genoeg om op te lossen, maar het is geen verlies van brongegevens.
- *Punt 4 als hoogste prioriteit.* Het conversievenster blokkeert QGIS al.
  Een dubbele klik op Uitvoeren is mogelijk, maar een momentopname van alle
  lagen, een achtergrondtaak en een annuleerknop zijn daar geen
  proportionele oplossing voor.
- *Punt 9.* Verwerking met begrensd geheugen via tijdelijke opslag is een
  herontwerp. Zonder een gemeten probleem is dat niet te verantwoorden.
- *Punt 3.* Een volledig invoercontract voor alle geneste structuren is
  meer dan nodig. Controleren wat de code werkelijk gebruikt, volstaat.

De opdracht zegt zelf "beperk de omvang van de wijzigingen", maar vraagt op
deze punten om een herontwerp. Dit plan kiest per punt de kleinste oplossing
die het probleem wegneemt.

**Wat ontbreekt.** Niemand heeft op Windows getest, ook de review niet. De
oplossing voor punt 1 (tijdelijk bestand, daarna vervangen) is juist op
Windows gevoelig, omdat een geopend bestand daar niet te vervangen is. Een
test op Windows door de eigenaar hoort daarom bij de acceptatie van stap 1.

## 4. Besluiten

Besloten op 18 december 2026. Bij 1 tot en met 4 is het voorstel gevolgd,
omdat de eigenaar opdracht gaf het plan uit te voeren.

1. **Bestaand GeoPackage.** Het hele bestand wordt vervangen, na een vraag
   die dat letterlijk zegt.
2. **Verzoeken zonder locatie.** Het aantal staat in de slotmelding. Ze
   staan ook in de detailtabel `Proces_historie`.
3. **Annuleren, achtergrondtaak en zeer grote bestanden.** Nu niet. De
   bewering over 1 miljoen objecten gaat uit de code en de README tot er een
   meting is.
4. **Onbekende categorie in de CSV-bestanden.** Een foutmelding die de
   categorie en het bestand noemt.
5. **Domeinvragen.** Beantwoord, zie paragraaf 7.

## 5. Stappen

Elke stap is een eigen commit met tests die eerst falen en daarna slagen. Na
elke stap blijven de 56 bestaande tests slagen en blijft de uitkomst op het
voorbeeldbestand gelijk aan die van 3.0.0, behalve waar de stap dat bewust
verandert.

### Stap 0: vangnet

- Tests automatisch draaien bij elke wijziging, in een container met
  QGIS 3.40 (GitHub Actions). Daarmee is elke volgende stap op 3.40 getest.
- De vergelijking met de TAM-bestanden laten meedraaien met een vaste versie
  van `TAM2.0-Geometrie`, zodat die test niet meer wordt overgeslagen.
- Controle dat versienummer, metadata en de inhoud van het zip-bestand bij
  elkaar passen.
- Koppelingen in `metadata.txt` en de README naar `Fast-Fox/dso-toolkit`.

### Stap 1: uitvoer veilig schrijven (punt 1 en 2)

- Vóór het schrijven vaststellen welke bestanden worden gemaakt, inclusief
  de stijlbestanden en bij Shapefile de nevenbestanden.
- Bestaan er al bestanden: één vraag, die bij GeoPackage zegt dat het hele
  bestand wordt vervangen. Zonder ja verandert er niets.
- Is het doelbestand in het project geladen: de vraag zegt dat de lagen
  eerst uit het project worden gehaald. Zo raken er geen lagen dubbel en
  houdt QGIS het bestand niet vast.
- Schrijven naar een tijdelijke naam in dezelfde map. Het resultaat van
  elke schrijfactie controleren, de schrijvers sluiten, het bestand openen
  en de aantallen per laag vergelijken met wat verwacht wordt. Pas daarna
  het oude bestand vervangen.
- Bij een fout: tijdelijke bestanden weg, het oude bestand blijft staan,
  de gebruiker krijgt een foutmelding.
- Formaten met meerdere bestanden (Shapefile, en de aparte vlakken- en
  puntenbestanden bij GeoJSON en GML) worden per bestand vervangen. Dat is
  niet in één keer; de documentatie zegt dat.

Tests: geen toestemming, dus niets gewijzigd; fout bij de tweede laag, dus
oud bestand intact; schrijfactie geeft "mislukt", dus foutmelding; doel is
geladen in het project; geen tijdelijke bestanden na afloop.

Acceptatie buiten de tests: de eigenaar probeert op Windows opnieuw
converteren naar een bestand dat in het project geladen is.

### Stap 2: invoer controleren en eerlijk melden (punt 3)

- Per record controleren: het is een object, `verzoeknummer` is gevuld,
  `volgnummer` is aanwezig. `volgnummer` wordt als tekst vergeleken, zodat
  1 en "1" hetzelfde zijn. Voorloopnullen in `verzoeknummer` blijven staan.
- Een fout noemt het bestand, de positie van het record en het veld. De
  conversie stopt vóór er iets wordt geschreven.
- Dezelfde melding met en zonder de optionele `ijson`-lezer.
- Een lege of onbruikbare geometrie telt als "geen locatie"; er komt geen
  leeg object in de laag.
- De slotmelding noemt aantallen: verzoeken als vlak, als punt, zonder
  locatie, en herstelde geometrieën. Is er geen hoofdbestand gemaakt, dan
  is de melding een waarschuwing en geen "voltooid".

Niet: een volledig schema voor alle geneste velden.

### Stap 3: één taak tegelijk (punt 4)

- Tijdens het werk verwerkt het venster wel het bijwerken van de
  voortgangsbalk, maar geen muisklikken of toetsen. Daarmee is een dubbele
  start uitgesloten en kan de gebruiker de laag niet tussendoor wijzigen.
- De knop Uitvoeren en Exporteren uitgeschakeld tijdens het werk; cursor en
  knoppen altijd hersteld, ook na een fout.
- Het exportvenster legt bij de start het coördinatenstelsel vast en
  gebruikt dat tot het einde.

Niet: momentopnames van lagen, een achtergrondtaak, een annuleerknop.

### Stap 4: kleine correcties (punt 5, 6 en de voortgang uit 9)

- Datums worden echte datums. Een datum die niet bestaat, wordt geweigerd.
  Bij dubbele records wint de laatst opgehaalde op tijd, niet op tekst.
  Gelijke tijdstippen met verschillende inhoud worden gemeld.
- Bestandsnamen: de lengte wordt begrensd op de uiteindelijke naam, namen
  blijven ook na inkorten uniek, en Windows-apparaatnamen worden ook met
  een extensie afgevangen. Het tijdelijke bestand krijgt een unieke naam.
- De voortgang telt per laag wat er werkelijk geschreven wordt en blijft
  tussen 0 en 100.

### Stap 5: stijlen en categorieën (punt 7)

- Het resultaat van het opslaan van een stijlbestand goed uitlezen en een
  mislukking melden.
- Stijlen in het GeoPackage bewaren, ook als de lagen niet aan het project
  worden toegevoegd.
- Stijlbestanden maken voor de lagen zoals ze werkelijk zijn: vlakken en
  punten apart, en bij Shapefile met de ingekorte veldnamen.
- De CSV-bestanden controleren bij het inlezen: kolomkoppen, en of elke
  categorie uit de trefwoorden en uitzonderingen in de volgorde staat.
- Kleuren per categorie uit `categorie_volgorde.csv` halen (extra kolom),
  zodat een nieuwe categorie op één plek wordt toegevoegd.

### Stap 6: knippen (punt 8)

- Een bewerking die geen geometrie teruggeeft, is een fout en geen "geen
  overlap".
- Mislukt een knipvlak, dan wordt er geen restbestand geschreven en zegt de
  melding waarom.

### Stap 7: afronden

- Test voor uitschakelen en opnieuw laden van de plugin met een geopend
  exportvenster.
- README, changelog en handleiding bijwerken (de slotmelding en de
  overschrijfvraag veranderen, dus ook de schermafbeeldingen daarvan).
- Versie 3.1.0, een zip-bestand om te testen en een kort verslag per punt.
  Geen release zonder opdracht.

## 6. Wat bewust niet in dit plan zit

| Onderwerp | Reden |
| --- | --- |
| Verwerking met begrensd geheugen, tijdelijke database | Herontwerp zonder gemeten probleem. Eerst meten met een realistisch bestand. |
| Achtergrondtaak en annuleren | Nieuwe functie, geen reparatie. Kan later. |
| Momentopname van lagen tijdens de export | De invoer blokkeren lost hetzelfde op met een paar regels. |
| Qt6 voor de conversie | Stond al buiten de afspraak voor 3.0.0. |
| GeoJSON-uitvoer aanpassen aan een andere conventie | De review raadt het zelf af; het formaat is in de Verzoekenmonitor getest. |

## 7. Domeinregels

Antwoorden van de eigenaar (18 december 2026), aangevuld met wat een echte
export laat zien (1.964 records, 1.698 verzoeken, oktober en november 2026).
De export zelf staat niet in de repository.

| Vraag | Antwoord | Gevolg voor de code |
| --- | --- | --- |
| Blijven geometrie en bevoegd gezag gelijk over de records van een verzoek? | De geometrie wel. Het bevoegd gezag en de behandeldienst kunnen wijzigen; een behandeldienst kan ook worden verwijderd. | Bevoegd gezag en behandeldienst komen van het laatst opgehaalde record. Was: het eerste record, en de laatste niet-lege behandeldienst. |
| Kan een behandeldienst later leeg zijn? | Ja. Leeg betekent: er is nu geen behandeldienst. | Een lege behandeldienst in het laatst opgehaalde record blijft leeg. |
| Waar komt `datumLaatsteUpdate` vandaan? | Altijd de laatste update. | Het laatste tijdstip van `recordRetrieved` over alle records van het verzoek. Was: dat van het hoogste volgnummer. |
| Klopt de afleiding van de status? | Ja. | Geen wijziging. |
| Hoe staat `recordRetrieved` in de export? | Zie de export. | Dag met één of twee cijfers, uur altijd met twee: `5-10-2026, 08:15:00`. Vergelijken gebeurt op echte tijdstippen. |

Wat de export verder laat zien:

- `volgnummer` is altijd tekst van drie cijfers (`000`, `001`, `999` voor een
  intrekking).
- Een wijziging van de behandeldienst verschijnt als een tweede record met
  hetzelfde verzoeknummer en volgnummer en een later `recordRetrieved`. Dat
  komt in deze export drie keer voor. Het ontdubbelen bewaart het laatst
  opgehaalde record; dat is dus de actuele stand.
- `behandeldienst` is altijd aanwezig: gevuld of leeg (`null`).
- De geometrie is een Polygon, een GeometryCollection van Polygons of een
  Point. Elk record heeft daarnaast een `punaise` met lengte- en
  breedtegraad. Die wordt nu niet gebruikt.
- `plichtType` komt in deze export niet voor.

## 8. Wat niet kan worden getest in de ontwikkelomgeving

- Windows en de QGIS-desktop zelf: alleen door de eigenaar.
- QGIS 3.40: via de automatische tests uit stap 0. Lokaal is 3.34 aanwezig.
- Grote echte exports: alleen als de eigenaar er een aanlevert.
