# -*- coding: utf-8 -*-
"""
Geometrieverwerking en GeoJSON-uitvoer voor de functie "Locatiefilter exporteren".

Deze module maakt GeoJSON-bestanden in het formaat van de bestanden in de
TAM2.0-Geometrie-repository, die in de Verzoekenmonitor zijn getest:

- één FeatureCollection per bestand, met "name" gelijk aan de bestandsnaam;
- CRS-vermelding ``urn:ogc:def:crs:OGC:1.3:CRS84`` (WGS84, lengte/breedte);
- één feature met een MultiPolygon-geometrie;
- tweedimensionale coördinaten (geen hoogte- of meetwaarden);
- buitenringen met de klok mee, gaten tegen de klok in;
- geen bronattributen (alleen een gegenereerd veld "naam").

De module gebruikt uitsluitend ``qgis.core`` (geen GUI), zodat de
verwerking los van het dialoogvenster getest en hergebruikt kan worden.
"""

import json
import math
import os
import tempfile

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsGeometry,
    QgsProject,
    QgsWkbTypes,
)

# --- Constanten -------------------------------------------------------------

#: CRS-blok zoals gebruikt in de bestaande TAM2.0-Geometrie-bestanden.
GEOJSON_CRS = {
    "type": "name",
    "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"},
}

#: Doel-CRS voor alle uitvoer (WGS84; QGIS levert dan lengte/breedte als x/y).
WGS84_AUTH_ID = "EPSG:4326"

#: Aantal decimalen in de coördinaten; gelijk aan de bestaande bestanden.
COORDINATEN_PRECISIE = 15

#: Bestandsextensie van de uitvoer.
BESTANDSEXTENSIE = ".geojson"

#: Achtervoegsel van het tijdelijke bestand waarin eerst geschreven wordt.
TIJDELIJK_ACHTERVOEGSEL = ".tmp"
TIJDELIJK_VOORVOEGSEL = "dso_toolkit_"

#: Geldig bereik van WGS84-coördinaten.
WGS84_LON_BEREIK = (-180.0, 180.0)
WGS84_LAT_BEREIK = (-90.0, 90.0)

#: Een gesloten ring heeft minstens vier punten (eerste = laatste).
MIN_PUNTEN_PER_RING = 4

# Het geometrietype 'polygoon' en het resultaat 'gelukt' heten in nieuwere
# QGIS-versies anders dan in oudere; beide varianten worden ondersteund.
try:
    _POLYGOON = Qgis.GeometryType.Polygon
except AttributeError:  # oudere QGIS 3-versies
    _POLYGOON = QgsWkbTypes.PolygonGeometry

try:
    _TRANSFORMATIE_GELUKT = Qgis.GeometryOperationResult.Success
except AttributeError:  # oudere QGIS 3-versies
    _TRANSFORMATIE_GELUKT = 0


# --- Geometrieverwerking ----------------------------------------------------

def _is_polygoon(wkb_type):
    """Geef terug of een WKB-type een (multi)polygoon of gekromd vlak is."""
    return QgsWkbTypes.geometryType(wkb_type) == _POLYGOON


def extraheer_polygonen(geometrie):
    """Haal uitsluitend de polygoondelen uit een geometrie.

    ``makeValid()`` en doorsnedes kunnen een GeometryCollection opleveren
    met daarin ook lijn- of puntfragmenten. Die zijn voor de
    Verzoekenmonitor onbruikbaar en worden hier weggefilterd.

    :param geometrie: QgsGeometry (mogelijk een collectie).
    :returns: QgsGeometry met alleen polygonen, of ``None`` als er geen
        polygoondeel aanwezig is.
    """
    if geometrie is None or geometrie.isNull() or geometrie.isEmpty():
        return None

    if _is_polygoon(geometrie.wkbType()):
        return geometrie

    polygonen = [
        QgsGeometry(deel.clone())
        for deel in geometrie.constParts()
        if _is_polygoon(deel.wkbType())
    ]
    if not polygonen:
        return None
    return QgsGeometry.collectGeometry(polygonen)


def naar_2d(geometrie):
    """Verwijder hoogte- (Z) en meetwaarden (M) uit een geometrie.

    De bestanden in de repository zijn tweedimensionaal. Een bronlaag met
    hoogtewaarden (bijvoorbeeld uit een 3D-bestand) zou anders drie getallen
    per coördinaat opleveren.

    :param geometrie: QgsGeometry; wordt ter plekke aangepast.
    :returns: dezelfde QgsGeometry, nu tweedimensionaal.
    """
    abstract = geometrie.get()
    if abstract.is3D():
        abstract.dropZValue()
    if abstract.isMeasure():
        abstract.dropMValue()
    return geometrie


class GeometrieFout(Exception):
    """Een geometriebewerking is mislukt.

    Dit is iets anders dan een leeg resultaat. "Geen overlap" geeft een lege
    geometrie terug; een mislukte bewerking geeft helemaal geen geometrie.
    Wie dat verschil niet maakt, meldt een fout als "geen overlap".
    """


def _vereis_resultaat(resultaat, bewerking):
    """Geef het resultaat van een bewerking terug, of meld dat ze mislukt is.

    :raises GeometrieFout: als de bewerking geen geometrie opleverde.
    """
    if resultaat is None or resultaat.isNull():
        reden = resultaat.lastError() if resultaat is not None else ""
        raise GeometrieFout(f"{bewerking} is mislukt" + (f": {reden}" if reden else ""))
    return resultaat


def maak_geldige_polygoon(geometrie):
    """Repareer een geometrie en lever een geldig, tweedimensionaal vlak.

    :param geometrie: ruwe QgsGeometry uit een feature of bewerking.
    :returns: geldige polygon-/multipolygon-geometrie, of ``None`` als de
        geometrie leeg is of geen polygoondeel bevat.
    :raises GeometrieFout: als het herstellen van een ongeldige geometrie
        mislukt.
    """
    if geometrie is None or geometrie.isNull() or geometrie.isEmpty():
        return None

    geometrie = naar_2d(QgsGeometry(geometrie))
    if not geometrie.isGeosValid():
        geometrie = _vereis_resultaat(geometrie.makeValid(), "het herstellen van de geometrie")

    return extraheer_polygonen(geometrie)


def combineer_tot_multipolygon(geometrieen):
    """Voeg polygoongeometrieën samen tot één MultiPolygon.

    Gebruikt ``unaryUnion``, zodat overlappende en aangrenzende vlakken
    worden samengesmolten.

    :param geometrieen: lijst met QgsGeometry-polygonen (zelfde CRS).
    :returns: één geldige MultiPolygon-QgsGeometry, of ``None`` bij een
        leeg resultaat.
    :raises GeometrieFout: als het samenvoegen mislukt.
    """
    if not geometrieen:
        return None

    samengevoegd = maak_geldige_polygoon(
        _vereis_resultaat(QgsGeometry.unaryUnion(geometrieen), "het samenvoegen")
    )
    if samengevoegd is None or samengevoegd.isEmpty():
        return None

    samengevoegd.convertToMultiType()
    return samengevoegd


def knip_geometrie(bron_geometrie, knipvlak):
    """Bepaal het deel van de brongeometrie dat binnen een knipvlak valt.

    :param bron_geometrie: te knippen QgsGeometry (polygonen).
    :param knipvlak: knipvlak-QgsGeometry, in hetzelfde CRS als de bron.
    :returns: geldige MultiPolygon, of ``None`` als er geen overlappend
        vlak is (alleen raken aan een rand telt niet als overlap).
    :raises GeometrieFout: als het knippen mislukt.
    """
    doorsnede = maak_geldige_polygoon(
        _vereis_resultaat(bron_geometrie.intersection(knipvlak), "het knippen")
    )
    if doorsnede is None or doorsnede.isEmpty():
        return None
    doorsnede.convertToMultiType()
    return doorsnede


def rest_geometrie(bron_geometrie, alle_knipvlakken):
    """Bepaal de brongeometrie die buiten alle knipvlakken valt.

    :param bron_geometrie: volledige (samengevoegde) brongeometrie.
    :param alle_knipvlakken: lijst met alle knipgeometrieën (zelfde CRS).
    :returns: geldige MultiPolygon, of ``None`` als er geen rest is.
    :raises GeometrieFout: als het samenvoegen van de knipvlakken of het
        bepalen van het verschil mislukt.
    """
    if alle_knipvlakken:
        totaal_knipvlak = _vereis_resultaat(
            QgsGeometry.unaryUnion(alle_knipvlakken), "het samenvoegen van de knipvlakken"
        )
        rest = _vereis_resultaat(
            bron_geometrie.difference(totaal_knipvlak), "het bepalen van het restgebied"
        )
    else:
        rest = bron_geometrie

    rest = maak_geldige_polygoon(rest)
    if rest is None or rest.isEmpty():
        return None
    rest.convertToMultiType()
    return rest


# --- Coördinatenstelsels ------------------------------------------------------

def transformeer(geometrie, van_crs, naar_crs):
    """Herprojecteer een geometrie van het ene CRS naar het andere.

    :param geometrie: QgsGeometry in het bron-CRS.
    :param van_crs: QgsCoordinateReferenceSystem van de bron.
    :param naar_crs: QgsCoordinateReferenceSystem van het doel.
    :returns: getransformeerde kopie van de geometrie.
    :raises ValueError: als de transformatie mislukt.
    """
    # Met een ongeldig stelsel rekent QGIS niets om en meldt het toch succes.
    if not van_crs.isValid() or not naar_crs.isValid():
        raise ValueError("Herprojectie is mislukt: een van de lagen heeft geen geldig coördinatenstelsel.")

    kopie = QgsGeometry(geometrie)
    if van_crs == naar_crs:
        return kopie

    transformatie = QgsCoordinateTransform(van_crs, naar_crs, QgsProject.instance())
    if not transformatie.isValid():
        raise ValueError("Herprojectie is mislukt: tussen deze coördinatenstelsels kan niet worden omgerekend.")
    try:
        resultaat = kopie.transform(transformatie)
    except Exception as fout:  # QgsCsException bij onmogelijke omrekening
        raise ValueError(f"Herprojectie is mislukt: {fout}") from fout
    if resultaat != _TRANSFORMATIE_GELUKT:
        raise ValueError(
            "Herprojectie is mislukt; controleer het CRS van de betrokken lagen."
        )
    return kopie


def transformeer_naar_wgs84(geometrie, bron_crs):
    """Herprojecteer een geometrie naar WGS84 (EPSG:4326).

    QGIS hanteert bij EPSG:4326 de volgorde x = lengte, y = breedte. Dat is
    de CRS84-notatie van de bestaande GeoJSON-bestanden.

    :param geometrie: QgsGeometry in het bron-CRS.
    :param bron_crs: QgsCoordinateReferenceSystem van de bronlaag.
    :returns: getransformeerde kopie van de geometrie.
    :raises ValueError: als de transformatie mislukt.
    """
    return transformeer(geometrie, bron_crs, QgsCoordinateReferenceSystem(WGS84_AUTH_ID))


def controleer_wgs84_plausibiliteit(geometrie):
    """Controleer of de geometrie binnen geldige WGS84-grenzen valt.

    Vangt het geval af waarin een laag met een verkeerd ingesteld CRS wordt
    geëxporteerd en er bijvoorbeeld RD-coördinaten als graden in het bestand
    zouden komen.

    :param geometrie: QgsGeometry in (verondersteld) WGS84.
    :returns: tuple ``(is_ok, melding)``.
    """
    grenzen = geometrie.boundingBox()
    waarden = (grenzen.xMinimum(), grenzen.xMaximum(),
               grenzen.yMinimum(), grenzen.yMaximum())

    if any(math.isnan(w) or math.isinf(w) for w in waarden):
        return False, "De geometrie bevat ongeldige coördinaten (NaN of oneindig)."

    if not (WGS84_LON_BEREIK[0] <= grenzen.xMinimum()
            and grenzen.xMaximum() <= WGS84_LON_BEREIK[1]
            and WGS84_LAT_BEREIK[0] <= grenzen.yMinimum()
            and grenzen.yMaximum() <= WGS84_LAT_BEREIK[1]):
        return False, (
            "De coördinaten vallen buiten het geldige WGS84-bereik; "
            "waarschijnlijk is het CRS van de bronlaag onjuist ingesteld."
        )

    return True, ""


def normaliseer_voor_uitvoer(geometrie_wgs84):
    """Breng een geometrie in de vorm van de bestanden in de repository.

    Na een herprojectie kan een geometrie net ongeldig zijn geworden; die
    wordt hier opnieuw gerepareerd. Daarna wordt het een tweedimensionale
    MultiPolygon met buitenringen met de klok mee en gaten ertegenin.

    :param geometrie_wgs84: QgsGeometry in WGS84.
    :returns: genormaliseerde MultiPolygon, of ``None`` als er geen vlak
        overblijft.
    """
    geometrie = maak_geldige_polygoon(geometrie_wgs84)
    if geometrie is None or geometrie.isEmpty():
        return None
    geometrie.convertToMultiType()
    return geometrie.forcePolygonClockwise()


# --- Serialisatie en bestandsafhandeling ------------------------------------

def maak_feature_collection(naam, geometrie_wgs84):
    """Bouw het FeatureCollection-dict in het repositoryformaat.

    :param naam: naam van het gebied; komt in de collectie ("name") en in
        de feature-properties ("naam").
    :param geometrie_wgs84: genormaliseerde MultiPolygon in WGS84.
    :returns: dict dat direct als GeoJSON weggeschreven kan worden.
    """
    geometrie_dict = json.loads(geometrie_wgs84.asJson(COORDINATEN_PRECISIE))
    return {
        "type": "FeatureCollection",
        "name": naam,
        "crs": GEOJSON_CRS,
        "features": [
            {
                "type": "Feature",
                "properties": {"naam": naam},
                "geometry": geometrie_dict,
            }
        ],
    }


def controleer_geojson_bestand(pad):
    """Lees een geschreven bestand terug en controleer de inhoud.

    Controles:

    1. het bestand bestaat en is geldige JSON;
    2. het is een FeatureCollection met precies één feature;
    3. de geometrie is een niet-lege MultiPolygon;
    4. elke coördinaat heeft twee getallen binnen het WGS84-bereik;
    5. elke ring is gesloten en heeft minstens vier punten.

    :param pad: pad naar het geschreven bestand.
    :returns: tuple ``(is_ok, melding)``.
    """
    if not os.path.isfile(pad):
        return False, "Het bestand is niet aangemaakt."

    try:
        with open(pad, "r", encoding="utf-8") as bestand:
            inhoud = json.load(bestand)
    except (OSError, ValueError) as fout:
        return False, f"Het bestand is niet leesbaar als JSON: {fout}"

    if inhoud.get("type") != "FeatureCollection":
        return False, "Het bestand is geen FeatureCollection."

    features = inhoud.get("features", [])
    if len(features) != 1:
        return False, f"Verwacht precies 1 feature, gevonden: {len(features)}."

    geometrie = features[0].get("geometry") or {}
    if geometrie.get("type") != "MultiPolygon":
        return False, f"Verwacht MultiPolygon, gevonden: {geometrie.get('type')}."

    polygonen = geometrie.get("coordinates") or []
    if not polygonen:
        return False, "De geometrie bevat geen coördinaten."

    for polygoon in polygonen:
        if not polygoon:
            return False, "De geometrie bevat een vlak zonder ringen."
        for ring in polygoon:
            if len(ring) < MIN_PUNTEN_PER_RING or ring[0] != ring[-1]:
                return False, "De geometrie bevat een ring die niet gesloten is."
            for punt in ring:
                if len(punt) != 2:
                    return False, "De geometrie bevat coördinaten met een hoogtewaarde."
                lengte, breedte = punt
                if not (WGS84_LON_BEREIK[0] <= lengte <= WGS84_LON_BEREIK[1]
                        and WGS84_LAT_BEREIK[0] <= breedte <= WGS84_LAT_BEREIK[1]):
                    return False, "Het bestand bevat coördinaten buiten het WGS84-bereik."

    return True, ""


def schrijf_gebied(pad, naam, geometrie, bron_crs):
    """Herprojecteer, schrijf en controleer één gebied.

    Er wordt eerst naar een tijdelijk bestand geschreven. Pas als de
    controle slaagt, vervangt dat het doelbestand. Een mislukte export laat
    een bestaand, goed bestand dus intact.

    :param pad: volledig doelpad, inclusief extensie.
    :param naam: naam van het gebied (voor in het bestand).
    :param geometrie: polygoongeometrie in het bron-CRS.
    :param bron_crs: QgsCoordinateReferenceSystem van de geometrie.
    :returns: foutmelding als tekst, of ``None`` als het bestand is
        geschreven en gecontroleerd.
    """
    try:
        wgs84 = transformeer_naar_wgs84(geometrie, bron_crs)
    except ValueError as fout:
        return str(fout)

    plausibel, melding = controleer_wgs84_plausibiliteit(wgs84)
    if not plausibel:
        return melding

    wgs84 = normaliseer_voor_uitvoer(wgs84)
    if wgs84 is None:
        return "na herprojectie bleef geen vlak over"

    # Een unieke tijdelijke naam in dezelfde map: een bestand dat toevallig
    # <naam>.geojson.tmp heet, wordt zo nooit overschreven.
    tijdelijk = None
    try:
        handvat, tijdelijk = tempfile.mkstemp(
            prefix=TIJDELIJK_VOORVOEGSEL, suffix=TIJDELIJK_ACHTERVOEGSEL,
            dir=os.path.dirname(pad) or ".",
        )
        with os.fdopen(handvat, "w", encoding="utf-8") as bestand:
            json.dump(maak_feature_collection(naam, wgs84), bestand, ensure_ascii=False)
        geldig, melding = controleer_geojson_bestand(tijdelijk)
        if not geldig:
            return f"controle mislukt: {melding}"
        os.replace(tijdelijk, pad)
        tijdelijk = None  # staat nu op zijn plek
    except OSError as fout:
        return f"schrijven mislukt: {fout}"
    finally:
        if tijdelijk is not None and os.path.exists(tijdelijk):
            try:
                os.remove(tijdelijk)
            except OSError:
                pass  # een achtergebleven tijdelijk bestand is geen reden om te falen

    return None


# --- Attributen ----------------------------------------------------------------

def attribuut_naar_tekst(waarde):
    """Zet een attribuutwaarde om naar tekst; NULL wordt een lege tekst.

    QGIS levert lege attributen afhankelijk van de versie als ``None`` of
    als een lege QVariant; beide worden hier een lege tekst.

    :param waarde: ruwe attribuutwaarde uit een QgsFeature.
    :returns: de waarde als tekst.
    """
    if waarde is None:
        return ""
    is_null = getattr(waarde, "isNull", None)
    if callable(is_null) and is_null():
        return ""
    return str(waarde)
