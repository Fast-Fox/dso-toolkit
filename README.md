# DSO toolkit

QGIS-plugin met hulpmiddelen rond het Digitaal Stelsel Omgevingswet (DSO).
De toolkit heeft twee functies, elk met een eigen item onder
**Plug-ins > DSO toolkit** en een eigen knop op de werkbalk:

| Functie | Wat je ermee doet |
|---|---|
| [Verzoeken converteren](#verzoeken-converteren) | JSON-exports van de DSO Verzoekenmonitor (STAM4/STAM5/...) omzetten naar GIS-lagen met genormaliseerde en gecategoriseerde attributen. |
| [Locatiefilter exporteren](#locatiefilter-exporteren) | Een polygoonlaag uit je project exporteren als GeoJSON-locatiefilter voor TAM gerelateerd verzoeken 2.0. |

Vereist QGIS 3.40 LTR of hoger. Het versienummer en de wijzigingen per versie
staan in `dso_toolkit/metadata.txt`.

## Installatie

1. Download het bestand `dso_toolkit_<versie>.zip` van de
   [releases-pagina](https://github.com/Fast-Fox/dso-toolkit/releases).
   Het staat bij een release onder **Assets**. Gebruik niet "Source code
   (zip)" en ook niet de knop "Download ZIP" van GitHub: daarin zit de hele
   repository in een map met een andere naam, en dat bestand kan QGIS niet
   installeren.
2. Kies in QGIS **Plug-ins > Beheer en installeer plug-ins > Installeren
   uit ZIP** en selecteer het gedownloade bestand.
3. De functies staan daarna onder **Plug-ins > DSO toolkit** en als twee
   knoppen op de werkbalk.

**Overstappen van een oudere versie:** tot en met versie 2.3.1 heette de
plugin "DSO verzoeken conversie" en was de export een losse plugin, "TAM
Geometrie Export". Verwijder die via **Plug-ins > Beheer en installeer
plug-ins > Geïnstalleerd** voordat je de DSO toolkit installeert. Anders
staan de knoppen dubbel op de werkbalk.

**Bijwerken:** een nieuwe versie van de DSO toolkit installeer je op dezelfde
manier over de oude heen. Heb je de CSV-bestanden in de map `categorisatie`
zelf aangepast (zie [Categorisatie aanpassen](#categorisatie-aanpassen-excelcsv)),
maak daar dan eerst een kopie van: de installatie zet de meegeleverde
bestanden terug.

## Verzoeken converteren

Zet een of meer JSON-exports van de Verzoekenmonitor om naar een vlakkenlaag
en een puntenlaag met één feature per verzoeknummer.

### Gebruik

1. Kies **Plug-ins > DSO toolkit > Verzoeken converteren...** of klik op de
   knop op de werkbalk.
2. Selecteer een of meer JSON-bestanden van de Verzoekenmonitor-export
   (Ctrl/Shift-klik voor meerdere). Bij meerdere bestanden worden ze
   samengevoegd tot één resultaat (zie boven).
3. Controleer/aanpassen van het voorgestelde uitvoerbestand.
4. Kies een CRS (standaard: project-CRS; de brondata is WGS84/EPSG:4326).
5. Kies een bestandsformaat. **GeoPackage wordt aanbevolen**: alle lagen
   (en eventuele detailtabellen) komen dan in één `.gpkg`-bestand.
   Bij GeoJSON/Shapefile/GML worden een `_vlakken`- en (indien nodig)
   `_punten`-bestand geschreven; detailtabellen zijn dan niet beschikbaar.
6. Vink "Voeg detailtabellen toe" en/of "Voeg activiteiten-vlakkenlaag toe"
   aan indien gewenst (beide alleen bij GeoPackage).
7. Klik op "Uitvoeren".

### Bestaande uitvoer en de slotmelding

Bestaat het uitvoerbestand al, dan vraagt de plugin eerst of het vervangen
mag worden. Bij GeoPackage wordt **het hele bestand** vervangen, ook lagen,
tabellen en stijlen die je er zelf aan hebt toegevoegd. Staan lagen uit het
bestand in je project, dan worden die er eerst uit gehaald.

De nieuwe uitvoer wordt in een tijdelijke map naast het doel geschreven en
gecontroleerd: per laag wordt geteld of alle objecten erin staan. Pas daarna
vervangt ze de bestaande uitvoer. Gaat er iets mis, dan krijg je een
foutmelding en is er aan je bestaande bestanden niets veranderd. Bij
GeoJSON, Shapefile en GML bestaat de uitvoer uit meerdere bestanden; die
worden één voor één vervangen. Mislukt dat halverwege, dan noemt de melding
welke bestanden al vervangen zijn en waar de rest staat.

Na afloop noemt de melding de aantallen: hoeveel verzoeken er zijn verwerkt,
hoeveel als vlak en als punt, en hoeveel geen bruikbare locatie hebben. Een
verzoek zonder bruikbare locatie staat niet op de kaart. Het staat wel in de
tabel `Proces_historie`, als je de detailtabellen hebt aangevinkt. Heeft geen
enkel verzoek een bruikbare locatie, dan wordt er geen uitvoer gemaakt.

### Wat de plugin van de invoer verwacht

Een bestand is een lijst met records. Elk record heeft een `verzoeknummer`
(tekst) en een `volgnummer` (een getal, als tekst of als getal: `1`, `"1"` en
`"001"` zijn hetzelfde volgnummer). Voldoet een record daar niet aan, dan
stopt de conversie voor er iets is geschreven. De melding noemt het bestand,
de positie van het record en het veld.

### Meerdere bestanden tegelijk (samenvoegen)

Je kunt meerdere JSON-exports in één keer selecteren. Ze worden
samengevoegd tot één resultaat, op basis van `(verzoeknummer, volgnummer)`:

- Verzoeken waarvan de geschiedenis over meerdere exports verspreid is (bv.
  de initiele indiening valt in de ene 3-maands-export en een aanvulling in
  de volgende) worden zo toch als één compleet verzoek verwerkt, met de
  juiste `status`, `aantalAanvullingen`, `activiteitCategorie`, etc.
- Komt hetzelfde `(verzoeknummer, volgnummer)` in meerdere bestanden voor
  (bv. door overlappende exportperiodes), dan wordt alleen de versie met de
  meest recente `recordRetrieved` gebruikt - de rest wordt als duplicaat
  genegeerd.

Deze controle/samenvoeging gebeurt ook als je maar **één** bestand
selecteert. Wijzigt het bevoegd gezag of de behandeldienst van een verzoek,
dan komt er in de export een tweede record met hetzelfde
`(verzoeknummer, volgnummer)` en een later tijdstip in `recordRetrieved`. De
plugin bewaart het laatst opgehaalde record. De slotmelding noemt hoeveel
dubbele records er zijn overgeslagen. Hebben twee records hetzelfde tijdstip
maar een andere inhoud, dan is niet te zeggen welk actueel is; het eerst
gelezen record wordt gebruikt en de melding noemt de verzoeknummers.

### Bevoegd gezag, behandeldienst en laatste update

Het bevoegd gezag en de behandeldienst van een verzoek kunnen tijdens de
behandeling wijzigen; een behandeldienst kan ook worden verwijderd. De
kaartlagen tonen de actuele stand: die van het **laatst opgehaalde** record
van het verzoek. Is de behandeldienst daarin leeg, dan heeft het verzoek nu
geen behandeldienst. Het verloop staat in de tabel `Proces_historie`.

`datumLaatsteUpdate` is het laatste tijdstip waarop een record van het
verzoek is opgehaald (`recordRetrieved`). De export noemt geen tijdzone.

### Wat de conversie oplevert

Voor elk **verzoeknummer** wordt een enkele feature gemaakt:

- **Verzoeken_vlakken**: alle polygoondelen van een verzoek samengevoegd tot
  een MultiPolygon.
- **Verzoeken_punten**: voor de (zeldzame) verzoeken zonder polygoongeometrie
  wordt een puntfeature gemaakt op basis van de Point-geometrie.
- (optioneel, alleen GeoPackage) **Proces_historie**: een rij per indiening /
  aanvulling / intrekking (gekoppeld via `verzoeknummer`).
- (optioneel, alleen GeoPackage) **Activiteiten**: een rij per activiteit per
  indiening (gekoppeld via `verzoeknummer`).
- (optioneel, alleen GeoPackage) **Verzoeken_activiteiten_vlakken** /
  **Verzoeken_activiteiten_punten**: een feature per *huidige* activiteit van
  een verzoek, met dezelfde geometrie als het verzoek. Hiermee toont QGIS'
  "Identify"-tool bij het klikken op een locatie elke activiteit afzonderlijk
  (met zijn eigen `activiteitNaam`/`activiteitCategorie`), in plaats van de
  samengevatte waarde uit Verzoeken_vlakken. Let op: een verzoek met meerdere
  activiteiten levert hier meerdere features met dezelfde geometrie op.

#### Attributen van Verzoeken_vlakken / Verzoeken_punten

| Veld | Betekenis |
|---|---|
| `verzoeknummer` | Identificatie van het verzoek |
| `status` | `Actief` / `Concept` / `Ingetrokken` (zie beperking hieronder) |
| `verzoekType` | Type verzoek |
| `plichtType` | Soort plicht (alleen aanwezig in STAM5+) |
| `bevoegdGezagNaam` / `OIN` / `Categorie` | Genormaliseerde naam, OIN en categorie (Gemeente/Waterschap/Provincie/Rijk/Overig) van het actuele bevoegd gezag |
| `bevoegdGezagSoort` | Type bevoegd gezag in kleine letters (`gemeente`, `waterschap`, `provincie`, `rijk`, `overig`). Is de behandeldienst een andere organisatie dan het bevoegd gezag, dan staat hier `Behandeldienst (namens <type>)` |
| `behandeldienstNaam` / `OIN` | Genormaliseerde naam en OIN van de actuele behandeldienst; leeg als er nu geen is |
| `datumIngediend` | Datum van de eerste indiening |
| `datumLaatsteUpdate` | Laatste tijdstip waarop een record van het verzoek is opgehaald |
| `aantalAanvullingen` | Aantal "Aanvullen"-records voor dit verzoek |
| `aantalActiviteiten` | Aantal activiteiten in het laatste record |
| `aantalPolygonen` | Aantal samengevoegde polygoondelen |
| `activiteitCategorie` | Gecombineerde categorie(en), bv. "Bouwen + Slopen" |
| `activiteitenNamen` | Alle activiteit-namen, gescheiden door "; " |

### Bekende beperking: STAM5 en "Concept"-status

STAM4 maakt onderscheid tussen `Initieren` (formeel ingediend) en
`Conceptverzoek` (nog concept) via het veld `doelVerzoek`. **STAM5 gebruikt
voor beide dezelfde waarde (`Indienen`)** en heeft geen apart
`Conceptverzoek`. Voor data die alleen als STAM5 is geëxporteerd, kan de
plugin het onderscheid Concept/Actief dus niet afleiden - zulke verzoeken
krijgen status `Actief`. Dit is een eigenschap van de STAM5-data, geen fout
in de plugin.

### activiteitCategorie: twee betekenissen

In **Verzoeken_vlakken** is `activiteitCategorie` de *gecombineerde* categorie
van alle activiteiten van een verzoek (bv. "Bouwen + Slopen"). In
**Verzoeken_activiteiten_vlakken/_punten** is `activiteitCategorie` de
categorie van die ENE activiteit op die rij (bv. "Bouwen"). Dit is met opzet
zo - in de activiteiten-laag beschrijft elke rij precies één activiteit.

### Let op bij Shapefile

DBF-veldnamen zijn beperkt tot 10 tekens. De plugin gebruikt daarom
verkorte veldnamen bij Shapefile-uitvoer (bv. `bevoegdGezagNaam` ->
`bg_naam`). Voor de volledige, leesbare veldnamen: gebruik GeoPackage of
GeoJSON. Tekstvelden zijn in een Shapefile hooguit 254 tekens lang; een
langere lijst in `act_namen` wordt afgekapt.

### Stijlbestanden

Naast de uitvoer komen stijlbestanden (`.qml`) voor de drie kaartstijlen.
Een stijl voor vlakken werkt niet op een puntenlaag. Daarom is er per stijl
een bestand voor de vlakken (`..._stijl_activiteit.qml`) en, als er punten
zijn, een voor de punten (`..._stijl_activiteit_punten.qml`). Bij een
Shapefile verwijzen de stijlen naar de verkorte veldnamen. Bij GeoPackage
staan de stijlen ook in het bestand zelf, of je de lagen nu aan het project
toevoegt of niet. Lukt het opslaan van een stijl niet, dan staat dat in de
slotmelding; de gegevens zelf zijn dan wel volledig.

### Categorisatie aanpassen (Excel/CSV)

De indeling van activiteiten in categorieen (en de indeling van
bevoegdGezag/behandeldienst in Gemeente/Waterschap/Provincie/Rijk/Overig)
staat niet in de plugin-code, maar in 4 CSV-bestanden in de map
`dso_toolkit/verzoeken_conversie/categorisatie/`. Deze kun je openen, aanpassen en
opslaan met Excel (of een andere spreadsheet-toepassing) - sla ze op als
**CSV** (niet als `.xlsx`).

| Bestand | Kolommen | Werking |
|---|---|---|
| `categorie_volgorde.csv` | `categorie` | Volgorde van de categorieen. Bepaalt de volgorde in het gecombineerde `activiteitCategorie`-veld (bv. "Bouwen + Slopen", niet "Slopen + Bouwen") en kan gebruikt worden voor een vaste kleurvolgorde. |
| `activiteit_trefwoorden.csv` | `categorie`, `trefwoord`, `match_type`, `toelichting` | Eén rij per trefwoord. Een activiteit-naam krijgt de categorie van het EERSTE trefwoord (van boven naar onder) dat in de (lowercase) naam voorkomt. Volgorde is dus belangrijk. `match_type` bepaalt hoe het trefwoord moet voorkomen (zie hieronder); `toelichting` is vrije tekst voor de lezer. Beide kolommen zijn optioneel. |
| `activiteit_overrides.csv` | `activiteit_naam`, `categorie` | Exacte uitzonderingen: als de activiteit-naam precies overeenkomt (hoofdletter-gevoelig), wint deze categorie altijd, ongeacht de trefwoorden. |
| `organisatie_trefwoorden.csv` | `trefwoord`, `categorie`, `match_type` | Voor `bevoegdGezagCategorie`. `match_type` is `startswith` (naam begint met trefwoord) of `contains` (trefwoord komt ergens in de naam voor). Eerste match (van boven naar onder) wint. |

Activiteiten/organisaties die nergens matchen krijgen categorie "Overig".

#### Trefwoorden scherp stellen met `match_type`

Een trefwoord dat overal in de naam mag voorkomen, vangt ook woorden waar het
toevallig in zit: "dam" zit in "Amsterdam" en "fundament", "weg" in "vanwege",
"lak" in "bouwvlak". Met `match_type` in `activiteit_trefwoorden.csv` stel je
per trefwoord in hoe het moet voorkomen:

| `match_type` | Betekenis | Voorbeeld |
|---|---|---|
| `bevat` (standaard) | Ergens in de naam | `water` matcht "hemelwater" en "waterkering" |
| `woord` | Als heel woord | `dam` matcht "Dam aanleggen", niet "Amsterdam" |
| `begin` | Aan het begin van een woord | `grond` matcht "grondverzet", niet "ondergronds" |
| `einde` | Aan het einde van een woord | `weg` matcht "rijksweg", niet "weghalen" |

Twee vuistregels bij het onderhoud:

- **Uitzondering voor het brede trefwoord.** Omdat de eerste match wint, zet
  je een specifieke uitzondering simpelweg hoger in de lijst. Zo staat
  `bermmonument` (Overig) boven `monument` (Erfgoed) en `waterstof` (Milieu)
  boven `water` (Water).
- **Domein gaat voor handeling.** Onderwerpen als water, bodem en natuur
  staan boven algemene handelingen als `bouwen` en `verwijder`. "Bouwen bij
  een waterkering" is daardoor Water en "Boom verwijderen" Groen & natuur.

**Belangrijk:**
- Bewaar de bestanden als CSV met UTF-8-codering (Excel's "CSV UTF-8
  (door komma's gescheiden)" werkt prima, ook met een BOM).
- Komma's en puntkomma's als scheidingsteken werken allebei. Excel met
  Nederlandse landinstellingen bewaart CSV met puntkomma's; dat is geen
  probleem. Toont Excel bij het openen alles in een kolom, gebruik dan
  **Gegevens > Uit tekst/CSV** en kies de komma als scheidingsteken.
- De kolomkoppen (`categorie`, `trefwoord`, `activiteit_naam`, `match_type`,
  `toelichting`) moeten ongewijzigd blijven - alleen de rijen erna mogen aangepast worden.
- Wijzigingen worden bij elke conversie opnieuw ingelezen; QGIS herstarten
  is niet nodig.
- Als een bestand ontbreekt, een kolomkop mist of geen geldige rijen bevat,
  toont de plugin een foutmelding die het bestand en het probleem noemt.
- Elke categorie waar een trefwoord of uitzondering naar verwijst, moet in
  `categorie_volgorde.csv` staan. Staat ze er niet, bijvoorbeeld door een
  tikfout, dan stopt de conversie met een melding die de categorie en het
  bestand noemt. Een nieuwe categorie voeg je dus eerst toe aan
  `categorie_volgorde.csv`. Ze krijgt op de kaart een grijze kleur; de
  kleuren per categorie staan in `layer_styling.py`.

## Locatiefilter exporteren

Exporteert een polygoonlaag als GeoJSON-locatiefilter voor **TAM gerelateerd
verzoeken 2.0** (de Verzoekenmonitor van het DSO). De bestanden hebben het
formaat van de bestanden in de
[TAM2.0-Geometrie-repository](https://github.com/Fast-Fox/TAM2.0-Geometrie),
die in de Verzoekenmonitor zijn getest.

### Gebruik

1. Kies **Plug-ins > DSO toolkit > Locatiefilter exporteren...** of klik op de
   knop op de werkbalk. Het venster blijft open terwijl je in de kaart werkt.
2. Kies de polygoonlaag en een van de drie exportmodi.
3. Kies de outputmap en klik op **Exporteren**.

| Modus | Uitvoer |
| --- | --- |
| Alles samenvoegen | Eén bestand met de hele laag als één geometrie. |
| Splitsen op attribuut | Zonder tweede veld één bestand per waarde: objecten met dezelfde waarde worden samengevoegd. Met een tweede veld krijgt elk object een eigen bestand. |
| Knippen met een tweede laag | Eén bestand per waarde in de kniplaag: `Snelwegen (Zuid-Holland).geojson`. Wat buiten alle knipvlakken valt, komt desgewenst in een restbestand zonder toevoeging. |

### Namen bij splitsen

De bestandsnaam is de waarde van het gekozen veld. Komt een waarde vaker
voor, dan meldt de plugin dat en kun je een tweede veld kiezen:

- `Amsterdam.geojson`: de waarde komt één keer voor.
- `Zevenhuizen (Groningen).geojson` en `Zevenhuizen (Zuid-Holland).geojson`:
  de waarde komt vaker voor en het tweede veld onderscheidt ze.
- `Ameland (Fryslân)-1.geojson` en `Ameland (Fryslân)-2.geojson`: ook de
  combinatie is gelijk.

Namen worden hoofdletterongevoelig vergeleken, omdat `Ede.geojson` en
`EDE.geojson` op Windows hetzelfde bestand zijn.

### Het formaat van de bestanden

- één FeatureCollection met één feature van het type MultiPolygon;
- WGS84 met de vermelding `urn:ogc:def:crs:OGC:1.3:CRS84`;
- tweedimensionale coördinaten, ook als de bronlaag hoogtewaarden heeft;
- buitenringen met de klok mee, gaten tegen de klok in;
- één eigenschap `naam`; de attributen van de bronlaag gaan niet mee.

### Controles

- Alleen polygoonlagen zijn te kiezen.
- Is er een selectie, dan wordt alleen die geëxporteerd; het vinkje kan uit.
- Ongeldige geometrie wordt hersteld. Objecten zonder bruikbaar vlak worden
  overgeslagen en geteld in de slotmelding.
- Een laag met een verkeerd ingesteld coördinatenstelsel wordt tegengehouden.
- Mislukt een geometriebewerking, dan is dat een fout en geen "geen overlap".
  Kan bij knippen een knipvlak niet verwerkt worden, dan wordt het
  restbestand niet gemaakt: het restgebied zou dan te groot zijn.
- De bestandsnaam wordt als geheel begrensd op 200 bytes, inclusief de tweede
  waarde tussen haakjes en het volgnummer, en blijft daarbij uniek.
- Tijdens een export is het venster geblokkeerd. Het coördinatenstelsel van
  de laag wordt bij de start vastgelegd.
- Elk bestand wordt eerst naar een tijdelijk bestand geschreven en
  teruggelezen. Pas als de controle slaagt, vervangt het een bestaand bestand.
- Bestaande bestanden worden alleen na bevestiging overschreven.

## Voor ontwikkelaars

### Opbouw van de code

Elke functie staat in een eigen map. `plugin_main.py` meldt ze aan in QGIS.

| Pad | Rol |
| --- | --- |
| `dso_toolkit/plugin_main.py` | Menu-items en werkbalkknoppen. De lijst `FUNCTIES` beschrijft elke functie; een nieuwe functie is een nieuwe map en één regel in die lijst. |
| `dso_toolkit/verzoeken_conversie/dialoog.py` | Venster "Verzoeken converteren" en het wegschrijven naar QGIS-lagen. |
| `dso_toolkit/verzoeken_conversie/dso_data_processing.py` | Invoer controleren, verzoeken groeperen en normaliseren. Zonder QGIS-afhankelijkheden. |
| `dso_toolkit/verzoeken_conversie/uitvoer.py` | Uitvoer veilig vervangen: tijdelijke map, aantallen controleren, op zijn plek zetten. Zonder QGIS-klassen. |
| `dso_toolkit/verzoeken_conversie/activiteit_categorisatie.py` | Classificatie op basis van de CSV-bestanden in `categorisatie/`. |
| `dso_toolkit/verzoeken_conversie/layer_styling.py` | De drie weergavestijlen van de lagen. |
| `dso_toolkit/geometrie_export/dialoog.py` | Venster "Locatiefilter exporteren". Alleen schermcode. |
| `dso_toolkit/geometrie_export/exporteren.py` | De drie exportmodi. Geen schermcode. |
| `dso_toolkit/geometrie_export/geojson_schrijver.py` | Geometrie herstellen, samenvoegen, knippen, omrekenen en als GeoJSON wegschrijven. |
| `dso_toolkit/geometrie_export/naamgeving.py` | Bestandsnamen opschonen en uniek maken. Pure Python. |
| `tests/` | Tests voor beide functies en voor het laden van de plugin. |
| `docs/ontwerp/` | Ontwerpbeslissingen. |

### Tests draaien

De tests gebruiken de Python van QGIS en draaien zonder beeldscherm. Vanuit
de hoofdmap van de repository:

```
QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
```

Bij elke wijziging op GitHub draaien de tests automatisch in een container
met QGIS 3.40 (workflow `tests.yml`). Die bouwt en controleert ook het
installeerbare zip-bestand (`tests/controleer_zip.py`).

De aansluiting op het TAM-formaat wordt getest met het referentiebestand in
`tests/gegevens/tam`. Met de omgevingsvariabele `TAM_REPOSITORY` wijs je een
lokale kopie van de TAM2.0-Geometrie-repository aan; dan worden ook vier
provinciebestanden daaruit opnieuw geëxporteerd en vergeleken.

### Waarop is getest

| Omgeving | Stand |
| --- | --- |
| QGIS 3.40 (Qt5), Linux, zonder beeldscherm | Alle tests, automatisch bij elke wijziging |
| QGIS 3.34 (Qt5), Linux, zonder beeldscherm | Alle tests, tijdens de ontwikkeling |
| QGIS 3.40 op Windows, met de hand | Door de eigenaar, per versie |
| Qt6 (QGIS 4) | Niet getest. De exportcode houdt er rekening mee, de conversiecode niet. |

De planning en de lijst met punten voor later staan in
[docs/PLANNING.md](docs/PLANNING.md).

### Een release maken

Maak op GitHub een release met een tag die gelijk is aan het versienummer in
`metadata.txt`. De workflow `.github/workflows/plugin-zip.yml` bouwt daarna
`dso_toolkit_<versie>.zip` en hangt het aan de release. Dat duurt ongeveer
een halve minuut.

## Licentie en contact

Deze plugin is vrije software onder de GNU General Public License, versie 3
(zie `LICENSE`).

Een fout gevonden of een wens? Maak een melding aan op
[github.com/Fast-Fox/dso-toolkit/issues](https://github.com/Fast-Fox/dso-toolkit/issues) of mail naar
msnel@fast-fox.nl.
