# Ontwerp: DSO toolkit (versie 3.0.0)

Datum: 8 december 2026

## Aanleiding

Er waren twee losse plugins: DSO verzoeken conversie (gepubliceerd als 2.3.1)
en TAM Geometrie Export (0.3.0, niet gepubliceerd). Beide horen bij het werken
met de DSO Verzoekenmonitor. Martijn Snel wil ze als één plugin aanbieden en
verwacht later meer functies, zoals het combineren van verzoeken op de kaart
met gegevens uit omgevingsdocumenten (bijvoorbeeld het omgevingsplan).

## Doel

- Eén plugin, **DSO toolkit**, met de twee bestaande functies.
- Een opbouw waarin een derde functie erbij kan zonder de bestaande code te
  raken.
- Een release op GitHub waar een installeerbaar zip-bestand aan hangt.

Geen doel van deze versie: het gedrag van de functies wijzigen, de Engelse
functienamen in de conversiecode vertalen, of de conversiecode geschikt maken
voor Qt6.

## Overwogen opzetten

| Opzet | Afweging |
| --- | --- |
| **Twee knoppen, elk een eigen venster (gekozen)** | De functies delen geen invoer: de ene leest JSON-bestanden, de andere een laag uit het project. Elk venster blijft zoals het getest is. Een nieuwe functie is een nieuwe knop. |
| Eén venster met tabbladen | Suggereert dat de functies bij elkaar horen in één handeling. Het conversievenster is modaal en het exportvenster niet; in één venster moet een van beide zijn gedrag opgeven. |
| Twee plugins houden | Twee installaties, twee handleidingen en twee releases voor dezelfde doelgroep. |

## Beslissingen

Van Martijn Snel:

- De plugin heet **DSO toolkit**. Hernoemen kan nog, omdat de plugin op één
  testgebruiker na niet in gebruik is.
- De export wordt een tweede functie in dezelfde plugin.
- Het icoon van de conversieplugin blijft voorlopig.

Van de bouwer (te herzien als ze niet bevallen):

- **Mapnaam `dso_toolkit`.** QGIS ziet dit als een andere plugin dan
  `dso_verzoeken_conversie`; de oude plugins moeten met de hand worden
  verwijderd. Dat staat in de README en in de changelog.
- **Versie 3.0.0**, omdat naam en mapnaam wijzigen.
- **Een map per functie** (`verzoeken_conversie`, `geometrie_export`) en een
  kleine `plugin_main.py` met de lijst `FUNCTIES`. De module van een functie
  wordt pas geladen als de gebruiker haar opent.
- **De map `categorisatie` verhuist mee** naar `verzoeken_conversie/`, omdat
  de CSV-bestanden alleen bij de conversie horen.
- **Menu:** Plug-ins > DSO toolkit > "Verzoeken converteren..." en
  "Locatiefilter exporteren...". De exportknop gebruikt het icoon van TAM
  Geometrie Export.
- **De naam van de repository blijft `dso-verzoeken-conversie`** tot de
  eigenaar haar hernoemt. GitHub stuurt oude koppelingen dan door.
- **Tests in `tests/`**, buiten het plugin-zipbestand.
- **Workflow `plugin-zip.yml`** bouwt het zip-bestand bij elke release.

## Hoe is gecontroleerd dat de conversie niet is veranderd

De conversiecode is alleen verplaatst. Vóór de verhuizing is de uitkomst van
versie 2.3.1 op `tests/gegevens/verzoeken_voorbeeld.json` vastgelegd: alle
lagen, attributen, geometrie, meldingen en stijlbestanden. Na de verhuizing
is die uitkomst gelijk.

## Nog open

- Getest in QGIS 3.34 zonder beeldscherm. Testen in QGIS 3.40 gebeurt door
  Martijn Snel.
- De handleiding (Word) heet nog "DSO verzoeken conversie" en mist het
  hoofdstuk over de export.
- De repository hernoemen naar `dso-toolkit`.
