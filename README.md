# DSO verzoeken conversie

QGIS-plugin die DSO Verzoekenmonitor JSON-exports (STAM4/STAM5/...) omzet
naar GIS-lagen.

Vereist QGIS 3.40 LTR of hoger. Het versienummer en de wijzigingen per versie
staan in `dso_verzoeken_conversie/metadata.txt`.

## Meerdere bestanden tegelijk (samenvoegen)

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
selecteert: sommige STAM-exports bevatten voor hetzelfde
`(verzoeknummer, volgnummer)` meerdere snapshots (bv. met een andere
behandeldienst-toewijzing op een later moment). De plugin houdt dan
automatisch de meest recente snapshot aan, in plaats van beide te
verwerken. Dit voorkomt dubbele rijen in Proces_historie/Activiteiten en
een willekeurige keuze van `behandeldienstNaam`/`behandeldienstOIN`.

## Wat het doet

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

### Attributen van Verzoeken_vlakken / Verzoeken_punten

| Veld | Betekenis |
|---|---|
| `verzoeknummer` | Identificatie van het verzoek |
| `status` | `Actief` / `Concept` / `Ingetrokken` (zie beperking hieronder) |
| `verzoekType` | Type verzoek |
| `plichtType` | Soort plicht (alleen aanwezig in STAM5+) |
| `bevoegdGezagNaam` / `OIN` / `Categorie` | Genormaliseerde naam, OIN en categorie (Gemeente/Waterschap/Provincie/Rijk/Overig) |
| `behandeldienstNaam` / `OIN` | Genormaliseerde naam en OIN van de behandeldienst |
| `datumIngediend` | Datum van de eerste indiening |
| `datumLaatsteUpdate` | Tijdstip van de laatste update (van het laatste record) |
| `aantalAanvullingen` | Aantal "Aanvullen"-records voor dit verzoek |
| `aantalActiviteiten` | Aantal activiteiten in het laatste record |
| `aantalPolygonen` | Aantal samengevoegde polygoondelen |
| `activiteitCategorie` | Gecombineerde categorie(en), bv. "Bouwen + Slopen" |
| `activiteitenNamen` | Alle activiteit-namen, gescheiden door "; " |

## Bekende beperking: STAM5 en "Concept"-status

STAM4 maakt onderscheid tussen `Initieren` (formeel ingediend) en
`Conceptverzoek` (nog concept) via het veld `doelVerzoek`. **STAM5 gebruikt
voor beide dezelfde waarde (`Indienen`)** en heeft geen apart
`Conceptverzoek`. Voor data die alleen als STAM5 is geëxporteerd, kan de
plugin het onderscheid Concept/Actief dus niet afleiden - zulke verzoeken
krijgen status `Actief`. Dit is een eigenschap van de STAM5-data, geen fout
in de plugin.

## Installatie

1. Download het bestand `dso_verzoeken_conversie_<versie>.zip` van de
   [releases-pagina](https://github.com/Fast-Fox/dso-verzoeken-conversie/releases). Gebruik niet de knop "Download ZIP"
   van GitHub: die geeft de map een andere naam.
2. Kies in QGIS **Plug-ins > Beheer en installeer plug-ins > Installeren
   uit ZIP** en selecteer het gedownloade bestand.
3. De plugin staat daarna onder **Plug-ins > DSO verzoeken conversie** en
   als knop op de werkbalk.

**Bijwerken:** een nieuwe versie installeer je op dezelfde manier over de
oude heen. Heb je de CSV-bestanden in de map `categorisatie` zelf aangepast
(zie hieronder), maak daar dan eerst een kopie van: de installatie zet de
meegeleverde bestanden terug.

## Gebruik

1. Open de plugin via het menu of de werkbalk ("DSO verzoeken conversie").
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

## activiteitCategorie: twee betekenissen

In **Verzoeken_vlakken** is `activiteitCategorie` de *gecombineerde* categorie
van alle activiteiten van een verzoek (bv. "Bouwen + Slopen"). In
**Verzoeken_activiteiten_vlakken/_punten** is `activiteitCategorie` de
categorie van die ENE activiteit op die rij (bv. "Bouwen"). Dit is met opzet
zo - in de activiteiten-laag beschrijft elke rij precies één activiteit.

## Let op bij Shapefile

DBF-veldnamen zijn beperkt tot 10 tekens. De plugin gebruikt daarom
verkorte veldnamen bij Shapefile-uitvoer (bv. `bevoegdGezagNaam` ->
`bg_naam`). Voor de volledige, leesbare veldnamen: gebruik GeoPackage of
GeoJSON.

## Categorisatie aanpassen (Excel/CSV)

De indeling van activiteiten in categorieen (en de indeling van
bevoegdGezag/behandeldienst in Gemeente/Waterschap/Provincie/Rijk/Overig)
staat niet in de plugin-code, maar in 4 CSV-bestanden in de map
`dso_verzoeken_conversie/categorisatie/`. Deze kun je openen, aanpassen en
opslaan met Excel (of een andere spreadsheet-toepassing) - sla ze op als
**CSV** (niet als `.xlsx`).

| Bestand | Kolommen | Werking |
|---|---|---|
| `categorie_volgorde.csv` | `categorie` | Volgorde van de categorieen. Bepaalt de volgorde in het gecombineerde `activiteitCategorie`-veld (bv. "Bouwen + Slopen", niet "Slopen + Bouwen") en kan gebruikt worden voor een vaste kleurvolgorde. |
| `activiteit_trefwoorden.csv` | `categorie`, `trefwoord`, `match_type`, `toelichting` | Eén rij per trefwoord. Een activiteit-naam krijgt de categorie van het EERSTE trefwoord (van boven naar onder) dat in de (lowercase) naam voorkomt. Volgorde is dus belangrijk. `match_type` bepaalt hoe het trefwoord moet voorkomen (zie hieronder); `toelichting` is vrije tekst voor de lezer. Beide kolommen zijn optioneel. |
| `activiteit_overrides.csv` | `activiteit_naam`, `categorie` | Exacte uitzonderingen: als de activiteit-naam precies overeenkomt (hoofdletter-gevoelig), wint deze categorie altijd, ongeacht de trefwoorden. |
| `organisatie_trefwoorden.csv` | `trefwoord`, `categorie`, `match_type` | Voor `bevoegdGezagCategorie`. `match_type` is `startswith` (naam begint met trefwoord) of `contains` (trefwoord komt ergens in de naam voor). Eerste match (van boven naar onder) wint. |

Activiteiten/organisaties die nergens matchen krijgen categorie "Overig".

### Trefwoorden scherp stellen met `match_type`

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
- Als een bestand ontbreekt of geen geldige rijen bevat, toont de plugin een
  duidelijke foutmelding in plaats van (stilletjes) verkeerde categorieën te
  geven.

## Licentie en contact

Deze plugin is vrije software onder de GNU General Public License, versie 3
(zie `LICENSE`).

Een fout gevonden of een wens? Maak een melding aan op
[github.com/Fast-Fox/dso-verzoeken-conversie/issues](https://github.com/Fast-Fox/dso-verzoeken-conversie/issues) of mail naar
msnel@fast-fox.nl.
