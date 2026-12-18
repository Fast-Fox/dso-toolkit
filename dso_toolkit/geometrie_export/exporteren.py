# -*- coding: utf-8 -*-
"""
De drie exportmodi van de functie "Locatiefilter exporteren", zonder schermcode.

Elke modus heeft een functie ``bereid_...`` die de uit te voeren gebieden
bepaalt (naam + geometrie). Daarna schrijft :func:`schrijf` ze weg. Door die
tweedeling kan het dialoogvenster tussen beide stappen vragen of bestaande
bestanden overschreven mogen worden, en is de logica los te testen.

Modi:

1. **Samenvoegen** - de hele laag wordt één geometrie in één bestand.
2. **Splitsen op attribuut** - zonder tweede veld één bestand per waarde
   (objecten met dezelfde waarde worden samengevoegd); met een tweede veld
   één bestand per object, waarbij dubbele waarden de tweede waarde tussen
   haakjes krijgen en gelijke combinaties een volgnummer.
3. **Knippen met een tweede laag** - de brongeometrie wordt geknipt per
   waarde in de kniplaag; wat buiten alle knipvlakken valt, kan als
   restbestand zonder toevoeging worden geschreven.

Voortgang wordt gemeld via een optionele functie ``voortgang(fractie, tekst)``
met ``fractie`` tussen 0 en 1.
"""

import os
from dataclasses import dataclass, field

from .geojson_schrijver import (
    BESTANDSEXTENSIE,
    GeometrieFout,
    attribuut_naar_tekst,
    combineer_tot_multipolygon,
    knip_geometrie,
    maak_geldige_polygoon,
    rest_geometrie,
    schrijf_gebied,
    transformeer,
)
from .naamgeving import (
    maak_namen_met_tweede_veld,
    maak_unieke_namen,
    sanitize_bestandsnaam,
)

#: Aandeel van de voortgang voor het inlezen van de bronlaag bij knippen.
KNIPPEN_AANDEEL_BRON = 0.35
#: Aandeel van de voortgang voor het inlezen van de kniplaag bij knippen.
KNIPPEN_AANDEEL_KNIPLAAG = 0.15

#: Langste volledige pad dat het besturingssysteem toestaat, of ``None`` als
#: er geen grens is die hier bewaakt hoeft te worden. Windows staat standaard
#: 259 tekens toe.
MAX_PADLENGTE = 259 if os.name == "nt" else None


@dataclass
class Gebied:
    """Eén uit te voeren bestand: de naam (zonder extensie) en de geometrie
    in het coördinatenstelsel van de bronlaag."""
    naam: str
    geometrie: object


@dataclass
class Voorbereiding:
    """Uitkomst van een ``bereid_...``-functie."""
    gebieden: list = field(default_factory=list)
    #: Bronobjecten zonder bruikbare polygoongeometrie.
    overgeslagen: int = 0
    #: Objecten in de kniplaag zonder bruikbare polygoongeometrie.
    overgeslagen_kniplaag: int = 0
    #: Knipvlakken zonder overlap met de bron (geen bestand).
    zonder_overlap: int = 0
    #: ``True``/``False`` als om een restbestand is gevraagd, anders ``None``.
    rest_aanwezig: object = None
    #: ``True`` als het restbestand is weggelaten omdat een knipvlak niet
    #: verwerkt kon worden. Het restgebied zou dan te groot zijn.
    rest_weggelaten: bool = False
    fouten: list = field(default_factory=list)


@dataclass
class Resultaat:
    """Uitkomst van :func:`schrijf`."""
    geschreven: list = field(default_factory=list)
    fouten: list = field(default_factory=list)


def _meld(voortgang, fractie, tekst):
    """Geef voortgang door als er een voortgangsfunctie is."""
    if voortgang is not None:
        voortgang(fractie, tekst)


def _verzamel(features, totaal, voortgang, tekst, begin=0.0, aandeel=1.0):
    """Lees de geldige polygoongeometrie van elk object.

    :returns: tuple ``(lijst van (feature, geometrie), aantal overgeslagen)``.
    """
    bruikbaar = []
    overgeslagen = 0
    for volgnummer, feature in enumerate(features, start=1):
        try:
            geometrie = maak_geldige_polygoon(feature.geometry())
        except GeometrieFout:
            geometrie = None  # niet te herstellen: telt als overgeslagen
        if geometrie is None:
            overgeslagen += 1
        else:
            bruikbaar.append((feature, geometrie))
        _meld(voortgang, begin + aandeel * volgnummer / max(totaal, 1), tekst)
    return bruikbaar, overgeslagen


# --- Modus 1 -----------------------------------------------------------------

def bereid_samenvoegen(features, totaal, naam, voortgang=None):
    """Voeg alle geometrie samen tot één gebied.

    :param features: iterabel met QgsFeature-objecten van de bronlaag.
    :param totaal: aantal objecten (voor de voortgang).
    :param naam: bestandsnaam zonder extensie.
    """
    bruikbaar, overgeslagen = _verzamel(
        features, totaal, voortgang, "Geometrie inlezen en controleren...", aandeel=0.8
    )
    uitkomst = Voorbereiding(overgeslagen=overgeslagen)

    _meld(voortgang, 0.8, "Geometrie samenvoegen...")
    samengevoegd = combineer_tot_multipolygon([g for _, g in bruikbaar])
    if samengevoegd is not None:
        uitkomst.gebieden.append(Gebied(sanitize_bestandsnaam(naam), samengevoegd))
    _meld(voortgang, 1.0, "Geometrie samengevoegd.")
    return uitkomst


# --- Modus 2 -----------------------------------------------------------------

def bereid_splitsen(features, totaal, veld, tweede_veld=None, voortgang=None):
    """Splits de laag op de waarden van een veld.

    Zonder ``tweede_veld`` komt er één gebied per waarde: objecten met
    dezelfde waarde worden samengevoegd. Met ``tweede_veld`` is elk object
    een eigen gebied; de naamgeving maakt de namen uniek.

    :param veld: naam van het veld met de bestandsnamen.
    :param tweede_veld: optioneel veld dat dubbele waarden onderscheidt.
    """
    bruikbaar, overgeslagen = _verzamel(
        features, totaal, voortgang, "Geometrie inlezen en controleren...", aandeel=0.6
    )
    uitkomst = Voorbereiding(overgeslagen=overgeslagen)

    if tweede_veld:
        paren = [
            (attribuut_naar_tekst(f[veld]), attribuut_naar_tekst(f[tweede_veld]))
            for f, _ in bruikbaar
        ]
        groepen = [[geometrie] for _, geometrie in bruikbaar]
    else:
        per_waarde = {}
        for feature, geometrie in bruikbaar:
            per_waarde.setdefault(attribuut_naar_tekst(feature[veld]), []).append(geometrie)
        paren = [(waarde, None) for waarde in per_waarde]
        groepen = list(per_waarde.values())

    namen = maak_namen_met_tweede_veld(paren)
    for volgnummer, (naam, groep) in enumerate(zip(namen, groepen), start=1):
        try:
            samengevoegd = combineer_tot_multipolygon(groep)
            if samengevoegd is None:
                raise GeometrieFout("samenvoegen leverde geen vlak op")
            uitkomst.gebieden.append(Gebied(naam, samengevoegd))
        except GeometrieFout as fout:
            uitkomst.fouten.append(f"{naam}: {fout}")
        _meld(voortgang, 0.6 + 0.4 * volgnummer / len(namen), "Gebieden samenstellen...")
    return uitkomst


# --- Modus 3 -----------------------------------------------------------------

def bereid_knippen(features, totaal, bron_crs, knip_features, knip_totaal,
                   knip_crs, knipveld, basisnaam, met_rest=True, voortgang=None):
    """Knip de brongeometrie per waarde in de kniplaag.

    Knipvlakken met dezelfde waarde worden eerst samengevoegd. Ze worden
    naar het stelsel van de bronlaag omgerekend, zodat de doorsnede daar
    wordt berekend. Een knipvlak zonder overlap levert geen gebied op.

    Kan een knipvlak niet verwerkt worden (samenvoegen, omrekenen of knippen
    mislukt), dan komt dat in ``fouten`` en gaan de andere knipvlakken door:
    elk bestand staat op zichzelf. Het restbestand wordt dan niet gemaakt.
    Het restgebied is "alles buiten alle knipvlakken"; met een ontbrekend
    knipvlak zou het te groot zijn zonder dat iemand dat ziet.

    :param bron_crs: QgsCoordinateReferenceSystem van de bronlaag.
    :param knip_features: iterabel met QgsFeature-objecten van de kniplaag.
    :param knip_crs: QgsCoordinateReferenceSystem van de kniplaag.
    :param knipveld: veld uit de kniplaag dat de naam tussen haakjes levert.
    :param basisnaam: eerste deel van elke bestandsnaam.
    :param met_rest: ook de geometrie buiten alle knipvlakken uitvoeren,
        onder de basisnaam zonder toevoeging.
    """
    basisnaam = sanitize_bestandsnaam(basisnaam)
    uitkomst = Voorbereiding(rest_aanwezig=False if met_rest else None)

    bruikbaar, uitkomst.overgeslagen = _verzamel(
        features, totaal, voortgang, "Brongeometrie inlezen...",
        aandeel=KNIPPEN_AANDEEL_BRON,
    )
    bron = combineer_tot_multipolygon([g for _, g in bruikbaar])
    if bron is None:
        return uitkomst

    knip_bruikbaar, uitkomst.overgeslagen_kniplaag = _verzamel(
        knip_features, knip_totaal, voortgang, "Kniplaag inlezen...",
        begin=KNIPPEN_AANDEEL_BRON, aandeel=KNIPPEN_AANDEEL_KNIPLAAG,
    )
    per_waarde = {}
    for feature, geometrie in knip_bruikbaar:
        per_waarde.setdefault(attribuut_naar_tekst(feature[knipveld]), []).append(geometrie)

    namen = maak_unieke_namen(
        [f"{basisnaam} ({sanitize_bestandsnaam(waarde)})" for waarde in per_waarde]
    )
    begin = KNIPPEN_AANDEEL_BRON + KNIPPEN_AANDEEL_KNIPLAAG
    stap = (0.9 - begin) / max(len(namen), 1)
    alle_knipvlakken = []
    knipvlak_mislukt = False
    for volgnummer, (naam, groep) in enumerate(zip(namen, per_waarde.values()), start=1):
        _meld(voortgang, begin + stap * volgnummer, f"Knippen: {naam}...")
        try:
            knipvlak = combineer_tot_multipolygon(groep)
            if knipvlak is None:
                raise GeometrieFout("het knipvlak leverde geen vlak op")
            knipvlak = transformeer(knipvlak, knip_crs, bron_crs)
            geknipt = knip_geometrie(bron, knipvlak)
        except (GeometrieFout, ValueError) as fout:
            uitkomst.fouten.append(f"{naam}: {fout}")
            knipvlak_mislukt = True
            continue
        alle_knipvlakken.append(knipvlak)

        if geknipt is None:
            uitkomst.zonder_overlap += 1
        else:
            uitkomst.gebieden.append(Gebied(naam, geknipt))

    if met_rest and knipvlak_mislukt:
        uitkomst.rest_aanwezig = None
        uitkomst.rest_weggelaten = True
        uitkomst.fouten.append(
            "Het restbestand is niet gemaakt, omdat niet alle knipvlakken verwerkt konden worden."
        )
    elif met_rest:
        _meld(voortgang, 0.9, "Geometrie buiten de knipvlakken bepalen...")
        try:
            rest = rest_geometrie(bron, alle_knipvlakken)
        except GeometrieFout as fout:
            rest = None
            uitkomst.rest_aanwezig = None
            uitkomst.rest_weggelaten = True
            uitkomst.fouten.append(f"Het restbestand is niet gemaakt: {fout}.")
        if rest is not None:
            uitkomst.gebieden.append(Gebied(basisnaam, rest))
            uitkomst.rest_aanwezig = True
    _meld(voortgang, 1.0, "Knippen klaar.")
    return uitkomst


# --- Schrijven ------------------------------------------------------------------

def doelpaden(voorbereiding, outputmap):
    """Geef de volledige paden van de bestanden die geschreven gaan worden."""
    return [
        os.path.join(outputmap, gebied.naam + BESTANDSEXTENSIE)
        for gebied in voorbereiding.gebieden
    ]


def schrijf(voorbereiding, outputmap, bron_crs, voortgang=None):
    """Schrijf alle gebieden als GeoJSON en controleer elk bestand.

    Een fout in één bestand stopt de export niet; de fout komt in het
    resultaat en de overige bestanden worden gewoon geschreven.

    :param voorbereiding: uitkomst van een ``bereid_...``-functie.
    :param outputmap: bestaande, schrijfbare map.
    :param bron_crs: QgsCoordinateReferenceSystem van de geometrieën.
    """
    resultaat = Resultaat(fouten=list(voorbereiding.fouten))
    aantal = len(voorbereiding.gebieden)
    for volgnummer, (gebied, pad) in enumerate(
        zip(voorbereiding.gebieden, doelpaden(voorbereiding, outputmap)), start=1
    ):
        _meld(voortgang, (volgnummer - 1) / aantal,
              f"Schrijven: {gebied.naam}{BESTANDSEXTENSIE} ({volgnummer}/{aantal})...")
        if MAX_PADLENGTE is not None and len(os.path.abspath(pad)) > MAX_PADLENGTE:
            fout = (f"het volledige pad is langer dan {MAX_PADLENGTE} tekens; "
                    "kies een outputmap met een korter pad")
        else:
            fout = schrijf_gebied(pad, gebied.naam, gebied.geometrie, bron_crs)
        if fout:
            resultaat.fouten.append(f"{gebied.naam}: {fout}")
        else:
            resultaat.geschreven.append(pad)
    _meld(voortgang, 1.0, "Schrijven klaar.")
    return resultaat
