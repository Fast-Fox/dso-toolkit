# -*- coding: utf-8 -*-
"""
Kleurschema en laagopmaak voor de activiteitCategorie-classificatie van de
DSO Verzoeken conversie plugin.

Elke hoofdcategorie krijgt een eigen kleur. Gecombineerde categorieën
(bv. "Bouwen + Slopen") erven de kleur van de EERSTE categorie
(bepaald door categorie_volgorde.csv) en worden 45% opgelicht richting wit,
zodat ze visueel gegroepeerd zijn bij hun primaire categorie maar
onderscheidbaar blijven van de enkelvoudige variant.

De stijl gebruikt een rule-based renderer in QGIS met twee regels per
hoofdcategorie: één voor de enkelvoudige waarde en één voor alle
combinaties die met die categorie beginnen. Zo zijn alle 64+ mogelijke
combinaties gedekt met slechts 20 regels, zonder dat ze hoeven te worden
opgesomd.

Als je kleuren wilt aanpassen: pas BASE_COLORS_HEX hieronder aan en
herlaad de plugin (of start QGIS opnieuw). De categorieën zelf en hun
volgorde staan in categorisatie/categorie_volgorde.csv.
"""

import os

from qgis.core import (
    QgsRuleBasedRenderer,
    QgsFillSymbol,
    QgsMarkerSymbol,
    QgsWkbTypes,
    QgsVectorLayer,
    QgsField,
)
from qgis.PyQt.QtCore import QVariant
from qgis.PyQt.QtGui import QColor

from .activiteit_categorisatie import categorie_volgorde

# De categorieën en hun volgorde komen uit categorie_volgorde.csv (zie
# activiteit_categorisatie.categorie_volgorde). De kleuren staan hier. Een
# categorie die in het CSV-bestand is toegevoegd maar hier geen kleur heeft,
# krijgt de grijze terugvalkleur; voeg haar kleur dan toe aan BASE_COLORS_HEX.
BASE_COLORS_HEX = {
    "Bouwen":                      "#E8820C",
    "Slopen":                      "#C0392B",
    "Groen & natuur":              "#27AE60",
    "Bodem":                       "#6D4C41",
    "Water":                       "#1565C0",
    "Kabels, leidingen & infra":   "#6A1B9A",
    "Milieu, veiligheid & opslag": "#F9A825",
    "Erfgoed & monumenten":        "#00695C",
    "Regelgeving & procedures":    "#37474F",
    "Overig":                      "#9E9E9E",
}

_FALLBACK_COLOR = "#CCCCCC"
_LIGHTEN_FACTOR = 0.45


def _lighten(hex_color, factor=_LIGHTEN_FACTOR):
    """Licht een hex-kleur op door hem richting wit te mengen."""
    c = QColor(hex_color)
    r = int(c.red()   + (255 - c.red())   * factor)
    g = int(c.green() + (255 - c.green()) * factor)
    b = int(c.blue()  + (255 - c.blue())  * factor)
    return QColor(r, g, b)


def get_category_color(category_string):
    """Geef de weergavekleur voor een (mogelijk gecombineerde)
    activiteitCategorie-waarde als QColor."""
    if not category_string:
        return QColor(_FALLBACK_COLOR)
    primary = category_string.split(" + ")[0]
    base_hex = BASE_COLORS_HEX.get(primary, _FALLBACK_COLOR)
    base = QColor(base_hex)
    if "+" not in category_string:
        return base
    return _lighten(base)


def _fill_symbol(fill_color):
    stroke = fill_color.darker(160)
    symbol = QgsFillSymbol.createSimple({
        "color":          fill_color.name(),
        "outline_color":  stroke.name(),
        "outline_width":  "0.26",
        "outline_style":  "solid",
    })
    return symbol


def _marker_symbol(fill_color):
    stroke = fill_color.darker(160)
    symbol = QgsMarkerSymbol.createSimple({
        "name":           "circle",
        "color":          fill_color.name(),
        "outline_color":  stroke.name(),
        "outline_width":  "0.4",
        "size":           "3",
    })
    return symbol


def _build_renderer(field_name, is_polygon):
    """Bouw een rule-based renderer voor vlakken- of puntenlagen."""
    make_symbol = _fill_symbol if is_polygon else _marker_symbol
    root_rule = QgsRuleBasedRenderer.Rule(None)

    for cat in categorie_volgorde():
        base_hex = BASE_COLORS_HEX.get(cat, _FALLBACK_COLOR)
        base_color = QColor(base_hex)
        esc = cat.replace("'", "''")

        # Enkelvoudige categorie
        single_rule = QgsRuleBasedRenderer.Rule(make_symbol(base_color))
        single_rule.setFilterExpression(f'"{field_name}" = \'{esc}\'')
        single_rule.setLabel(cat)
        root_rule.appendChild(single_rule)

        # Gecombineerde categorieën waarbij dit de primaire is
        combined_color = _lighten(base_color)
        combined_rule = QgsRuleBasedRenderer.Rule(make_symbol(combined_color))
        combined_rule.setFilterExpression(f'"{field_name}" LIKE \'{esc} + %\'')
        combined_rule.setLabel(f"{cat} + …")
        root_rule.appendChild(combined_rule)

    # Fallback voor eventuele onbekende waarden
    fallback_rule = QgsRuleBasedRenderer.Rule(
        make_symbol(QColor(_FALLBACK_COLOR)),
        0, 0, '', '(onbekend)', '', True   # laatste param = elseRule
    )
    root_rule.appendChild(fallback_rule)

    return QgsRuleBasedRenderer(root_rule)


def apply_activiteit_style(layer, field_name="activiteitCategorie", repaint=True):
    """Pas het activiteitCategorie-kleurschema toe op een laag.
    Werkt zowel voor vlakken- als puntenlagen. Heeft geen effect als de
    laag het opgegeven veld niet bevat.

    Parameters
    ----------
    layer      : QgsVectorLayer
    field_name : str
        Naam van het veld met de categoriewaarden. Standaard
        'activiteitCategorie'; bij Shapefile-uitvoer 'act_categ'.
    repaint    : bool
        Roep triggerRepaint() aan na het instellen van de renderer.
        Standaard True. Stel in op False bij intern gebruik (bv. stijlen
        opslaan) om onnodige renders van grote lagen te voorkomen.
    """
    if layer is None or not layer.isValid():
        return
    if layer.fields().indexOf(field_name) < 0:
        return

    wkb = layer.wkbType()
    geom_type = QgsWkbTypes.geometryType(wkb)
    is_polygon = (geom_type == QgsWkbTypes.PolygonGeometry)
    is_point = (geom_type == QgsWkbTypes.PointGeometry)

    if not is_polygon and not is_point:
        return  # tabellen/andere typen overslaan

    renderer = _build_renderer(field_name, is_polygon)
    layer.setRenderer(renderer)
    if repaint:
        layer.triggerRepaint()


# ---------------------------------------------------------------------------
# Kleurschema: bevoegdGezagCategorie
# ---------------------------------------------------------------------------

BEVOEGD_GEZAG_ORDER = [
    "Gemeente",
    "Waterschap",
    "Provincie",
    "Rijk",
    "Overig",
]

BEVOEGD_GEZAG_COLORS_HEX = {
    "Gemeente":   "#E65100",  # Diep oranje — meest voorkomende categorie
    "Waterschap": "#0097A7",  # Aquablauw — waterbeheer
    "Provincie":  "#558B2F",  # Olijfgroen — provinciaal/regionaal
    "Rijk":       "#1A237E",  # Donkerblauw — rijksoverheid
    "Overig":     "#9E9E9E",  # Grijs
}


def _build_simple_renderer(field_name, color_order, color_map, is_polygon):
    """Bouw een rule-based renderer met één regel per categorie (geen
    gecombineerde varianten)."""
    make_symbol = _fill_symbol if is_polygon else _marker_symbol
    root_rule = QgsRuleBasedRenderer.Rule(None)

    for cat in color_order:
        color = QColor(color_map.get(cat, _FALLBACK_COLOR))
        esc = cat.replace("'", "''")
        rule = QgsRuleBasedRenderer.Rule(make_symbol(color))
        rule.setFilterExpression(f'"{field_name}" = \'{esc}\'')
        rule.setLabel(cat)
        root_rule.appendChild(rule)

    fallback_rule = QgsRuleBasedRenderer.Rule(
        make_symbol(QColor(_FALLBACK_COLOR)),
        0, 0, '', '(onbekend)', '', True   # elseRule
    )
    root_rule.appendChild(fallback_rule)

    return QgsRuleBasedRenderer(root_rule)


def apply_bevoegdgezag_style(layer, field_name="bevoegdGezagCategorie", repaint=True):
    """Pas het bevoegdGezagCategorie-kleurschema toe op een laag.
    Werkt zowel voor vlakken- als puntenlagen. Heeft geen effect als de
    laag het opgegeven veld niet bevat of geen vlak/punt-geometrie heeft.

    Parameters
    ----------
    layer      : QgsVectorLayer
    field_name : str
        Naam van het veld. Standaard 'bevoegdGezagCategorie';
        bij Shapefile-uitvoer 'bg_categ'.
    repaint    : bool
        Roep triggerRepaint() aan na het instellen van de renderer.
        Standaard True. Stel in op False bij intern gebruik om onnodige
        renders van grote lagen te voorkomen.
    """
    if layer is None or not layer.isValid():
        return
    if layer.fields().indexOf(field_name) < 0:
        return

    wkb = layer.wkbType()
    geom_type = QgsWkbTypes.geometryType(wkb)
    is_polygon = (geom_type == QgsWkbTypes.PolygonGeometry)
    is_point = (geom_type == QgsWkbTypes.PointGeometry)

    if not is_polygon and not is_point:
        return

    renderer = _build_simple_renderer(
        field_name, BEVOEGD_GEZAG_ORDER, BEVOEGD_GEZAG_COLORS_HEX, is_polygon
    )
    layer.setRenderer(renderer)
    if repaint:
        layer.triggerRepaint()


# ---------------------------------------------------------------------------
# Kleurschema: bevoegdGezagSoort
# ---------------------------------------------------------------------------
#
# Waarden in dit veld: "gemeente", "waterschap", "provincie", "rijk",
# "overig" (kleine letters), "Behandeldienst (namens <type>)" en kaal
# "Behandeldienst" (bij categorie Overig). De behandeldienst-varianten
# erven de kleur van het achterliggende type bevoegd gezag en worden
# opgelicht richting wit — hetzelfde visuele principe als de
# gecombineerde activiteitcategorieën, zodat de kaartbeelden consistent
# lezen: vol = het bevoegd gezag zelf, licht = een behandeldienst namens dat
# bevoegd gezag.


def apply_bevoegdgezagsoort_style(layer, field_name="bevoegdGezagSoort", repaint=True):
    """Pas het bevoegdGezagSoort-kleurschema toe op een laag.
    Werkt zowel voor vlakken- als puntenlagen. Heeft geen effect als de
    laag het opgegeven veld niet bevat of geen vlak/punt-geometrie heeft.

    Parameters
    ----------
    layer      : QgsVectorLayer
    field_name : str
        Naam van het veld. Standaard 'bevoegdGezagSoort';
        bij Shapefile-uitvoer 'bg_soort'.
    repaint    : bool
        Roep triggerRepaint() aan na het instellen van de renderer.
        Standaard True. Stel in op False bij intern gebruik om onnodige
        renders van grote lagen te voorkomen.
    """
    if layer is None or not layer.isValid():
        return
    if layer.fields().indexOf(field_name) < 0:
        return

    wkb = layer.wkbType()
    geom_type = QgsWkbTypes.geometryType(wkb)
    is_polygon = (geom_type == QgsWkbTypes.PolygonGeometry)
    is_point = (geom_type == QgsWkbTypes.PointGeometry)

    if not is_polygon and not is_point:
        return

    make_symbol = _fill_symbol if is_polygon else _marker_symbol
    root_rule = QgsRuleBasedRenderer.Rule(None)

    for cat in BEVOEGD_GEZAG_ORDER:
        base_color = QColor(BEVOEGD_GEZAG_COLORS_HEX.get(cat, _FALLBACK_COLOR))
        soort = cat.lower()

        # Het bevoegd gezag zelf (volle kleur)
        rule = QgsRuleBasedRenderer.Rule(make_symbol(base_color))
        rule.setFilterExpression(f'"{field_name}" = \'{soort}\'')
        rule.setLabel(soort)
        root_rule.appendChild(rule)

        # Behandeldienst namens dit type (opgelichte kleur); 'Overig' kent
        # geen namens-variant maar een kale 'Behandeldienst'-waarde.
        licht = _lighten(base_color)
        bd_rule = QgsRuleBasedRenderer.Rule(make_symbol(licht))
        if cat == "Overig":
            bd_rule.setFilterExpression(f'"{field_name}" = \'Behandeldienst\'')
            bd_rule.setLabel("Behandeldienst")
        else:
            bd_rule.setFilterExpression(
                f'"{field_name}" = \'Behandeldienst (namens {soort})\''
            )
            bd_rule.setLabel(f"Behandeldienst (namens {soort})")
        root_rule.appendChild(bd_rule)

    fallback_rule = QgsRuleBasedRenderer.Rule(
        make_symbol(QColor(_FALLBACK_COLOR)),
        0, 0, '', '(onbekend)', '', True   # elseRule
    )
    root_rule.appendChild(fallback_rule)

    layer.setRenderer(QgsRuleBasedRenderer(root_rule))
    if repaint:
        layer.triggerRepaint()


# ---------------------------------------------------------------------------
# Stijlen opslaan en registreren
# ---------------------------------------------------------------------------

#: De drie weergavestijlen: (weergavenaam, stijlfunctie, veldnaam,
#: shapefile-veldnaam, qml-achtervoegsel). Eén plek om een stijl toe te
#: voegen; save_styles_to_gpkg, register_layer_styles en generate_style_qml
#: gebruiken allemaal deze lijst. De EERSTE regel is de standaardstijl.
STIJLEN = [
    ("Activiteit categorie", apply_activiteit_style,
     "activiteitCategorie", "act_categ", "stijl_activiteit"),
    ("Bevoegd gezag categorie", apply_bevoegdgezag_style,
     "bevoegdGezagCategorie", "bg_categ", "stijl_bevoegdgezag"),
    ("Bevoegd gezag soort", apply_bevoegdgezagsoort_style,
     "bevoegdGezagSoort", "bg_soort", "stijl_bevoegdgezagsoort"),
]


def _veldnaam_in_laag(layer, veldnaam, shapefile_veldnaam):
    """Geef de veldnaam terug zoals die daadwerkelijk in de laag staat
    (volledige naam of de ingekorte shapefile-variant), of None."""
    if layer.fields().indexOf(veldnaam) >= 0:
        return veldnaam
    if layer.fields().indexOf(shapefile_veldnaam) >= 0:
        return shapefile_veldnaam
    return None


def register_layer_styles(layer):
    """Registreer alle stijlen als benoemde stijlen op de laag zelf
    (QgsMapLayerStyleManager), zodat de gebruiker direct kan wisselen via
    rechtsklik op de laag → Stijlen → <naam>, zonder dialoogvensters.

    De stijlen worden in omgekeerde volgorde toegepast zodat de laag
    eindigt op de standaardstijl (eerste regel van STIJLEN); die wordt in
    de stijlmanager geregistreerd door de bestaande 'standaard'-ingang te
    hernoemen. Er wordt niet gerepaint; de aanroeper bepaalt wanneer.

    Geeft True terug als de registratie is gelukt, anders False."""
    if layer is None or not layer.isValid():
        return False
    try:
        sm = layer.styleManager()
        # Eerst de niet-standaardstijlen: toepassen en als snapshot bewaren.
        for naam, stijl_fn, veld, sf_veld, _suffix in reversed(STIJLEN[1:]):
            echte_veldnaam = _veldnaam_in_laag(layer, veld, sf_veld)
            if echte_veldnaam is None:
                continue
            stijl_fn(layer, echte_veldnaam, repaint=False)
            sm.addStyleFromLayer(naam)
        # Dan de standaardstijl toepassen en de actieve ingang hernoemen.
        naam, stijl_fn, veld, sf_veld, _suffix = STIJLEN[0]
        echte_veldnaam = _veldnaam_in_laag(layer, veld, sf_veld)
        if echte_veldnaam is not None:
            stijl_fn(layer, echte_veldnaam, repaint=False)
            sm.renameStyle(sm.currentStyle(), naam)
        return True
    except Exception:
        return False


def save_styles_to_gpkg(layer, repaint=True):
    """Sla alle stijlen uit STIJLEN op als benoemde stijlen in het
    GeoPackage-bestand zelf (layer_styles-tabel), zodat ze ook beschikbaar
    zijn wanneer het bestand later elders geopend wordt.

    De eerste stijl uit STIJLEN wordt als standaard opgeslagen
    (useAsDefault=True), de overige als alternatieve stijlen.

    repaint=False wordt doorgegeven aan alle tussenliggende stijlwisselingen,
    zodat een grote laag niet meerdere keren opnieuw getekend wordt.

    :returns: lijst met foutteksten; leeg als alle stijlen zijn opgeslagen.
    """
    if layer is None or not layer.isValid():
        return ["de laag is niet te openen"]
    fouten = []
    # Van achteren naar voren, zodat de standaardstijl als laatste actief is.
    for i, (naam, stijl_fn, veld, sf_veld, _suffix) in enumerate(reversed(STIJLEN)):
        is_standaard = (i == len(STIJLEN) - 1)
        echte_veldnaam = _veldnaam_in_laag(layer, veld, sf_veld)
        if echte_veldnaam is None:
            continue
        try:
            stijl_fn(layer, echte_veldnaam, repaint=False)
            # saveStyleToDatabase geeft een fouttekst terug; leeg betekent gelukt.
            fout = layer.saveStyleToDatabase(
                naam,
                f"Categorisatie op {veld}" + (" (standaard)" if is_standaard else ""),
                is_standaard, ""
            )
        except Exception as e:  # stijlen mogen de conversie niet afbreken
            fout = str(e) or type(e).__name__
        if fout:
            fouten.append(f"{naam}: {fout}")
    if repaint:
        layer.triggerRepaint()
    return fouten


#: Achtervoegsel van de stijlbestanden voor puntenlagen.
ACHTERVOEGSEL_PUNTEN = "_punten"


def qml_paden(base_path):
    """Alle stijlbestanden die naast een uitvoerbestand kunnen komen: per
    stijl een bestand voor vlakken en een voor punten."""
    paden = []
    for _naam, _fn, _veld, _sf_veld, suffix in STIJLEN:
        paden.append(f"{base_path}_{suffix}.qml")
        paden.append(f"{base_path}_{suffix}{ACHTERVOEGSEL_PUNTEN}.qml")
    return paden


def generate_style_qml(base_path, vlakken=True, punten=False, shapefile=False):
    """Schrijf de stijlen uit STIJLEN als .qml-bestanden naast het
    uitvoerbestand, passend bij de lagen die er werkelijk zijn.

    Een stijlbestand voor vlakken werkt niet op een puntenlaag en
    andersom. Daarom komt er per stijl een bestand voor vlakken
    (``{base_path}_stijl_activiteit.qml``) en, als er punten zijn, een voor
    punten (``{base_path}_stijl_activiteit_punten.qml``). Bij een Shapefile
    verwijzen de stijlen naar de ingekorte veldnamen.

    :param vlakken: er is een vlakkenlaag geschreven.
    :param punten: er is een puntenlaag geschreven.
    :param shapefile: de uitvoer is een Shapefile.
    :returns: tuple ``(paden, fouten)``: de geschreven bestanden en per
        mislukt bestand een tekst met de reden.
    """
    paden, fouten = [], []
    varianten = []
    if vlakken:
        varianten.append(("MultiPolygon", ""))
    if punten:
        varianten.append(("Point", ACHTERVOEGSEL_PUNTEN))

    for geometrie, achtervoegsel in varianten:
        for _naam, style_fn, veld, sf_veld, suffix in STIJLEN:
            field_name = sf_veld if shapefile else veld
            qml_path = f"{base_path}_{suffix}{achtervoegsel}.qml"
            try:
                tmp = QgsVectorLayer(f"{geometrie}?crs=EPSG:4326", "_qml_tmp", "memory")
                pr = tmp.dataProvider()
                pr.addAttributes([QgsField(field_name, QVariant.String)])
                tmp.updateFields()
                # repaint=False: tijdelijke geheugenlaag nooit naar canvas sturen
                style_fn(tmp, field_name, repaint=False)
                # saveNamedStyle geeft (melding, gelukt) terug.
                melding, gelukt = tmp.saveNamedStyle(qml_path)
                if gelukt and os.path.isfile(qml_path):
                    paden.append(qml_path)
                else:
                    fouten.append(f"{os.path.basename(qml_path)}: {melding or 'niet geschreven'}")
            except Exception as e:  # stijlen mogen de conversie niet afbreken
                fouten.append(f"{os.path.basename(qml_path)}: {e}")

    return paden, fouten
