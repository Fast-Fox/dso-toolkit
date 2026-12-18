# -*- coding: utf-8 -*-
"""
Categorisatie van DSO 'activiteit'-omschrijvingen en bestuursorganen naar een
beperkte set thematische categorieen, bedoeld voor visualisatie (kleuren/
labels) in QGIS en voor gebruik in andere projecten (bv. dashboards) die met
dezelfde activiteiten-catalogus werken.

De regels staan NIET in deze module, maar in CSV-bestanden in de map
"categorisatie/" naast deze file. Die bestanden zijn met Excel (of een andere
spreadsheet-toepassing) te openen en aan te passen:

  - categorie_volgorde.csv     : volgorde van categorieen (1 kolom: categorie)
  - activiteit_trefwoorden.csv : trefwoord-regels (categorie, trefwoord,
                                  match_type, toelichting), in volgorde van
                                  prioriteit - eerste match wint. match_type
                                  bepaalt HOE het trefwoord moet voorkomen:
                                    bevat  - ergens in de naam (standaard)
                                    woord  - als heel woord ("dam" matcht
                                             "dam aanleggen", niet "Amsterdam")
                                    begin  - aan het begin van een woord
                                             ("boom" matcht "boomgaard", niet
                                             "slagboom")
                                    einde  - aan het einde van een woord
                                             ("weg" matcht "rijksweg", niet
                                             "weghalen" of "vanwege")
                                  De kolommen match_type en toelichting zijn
                                  optioneel; toelichting is alleen voor de lezer.
  - activiteit_overrides.csv   : exacte uitzonderingen (activiteit_naam, categorie)
  - organisatie_trefwoorden.csv: regels voor bevoegdGezag/behandeldienst
                                  (trefwoord, categorie, match_type), waarbij
                                  match_type "startswith" of "contains" is

Onbekende activiteiten vallen terug op "Overig", zodat nieuwe activiteiten
(bv. in een toekomstige STAM-versie) niet crashen, maar gewoon in de
restcategorie belanden totdat ze in de CSV-bestanden worden toegevoegd.

De regels worden eenmalig gelezen en in het geheugen bewaard (_CACHE); dit
heeft geen merkbare invloed op de performance, ook niet bij tienduizenden
activiteiten.
"""

import csv
import io
import os
import re

#: Toegestane waarden voor de kolom match_type in activiteit_trefwoorden.csv.
MATCH_TYPES = ("bevat", "woord", "begin", "einde")


def _trefwoord_patroon(trefwoord, match_type):
    """Vertaal een trefwoord + match_type naar een gecompileerd zoekpatroon.

    Woordgrenzen worden bepaald met \\w (letters, cijfers en underscore,
    inclusief letters met accenten), zodat ook trefwoorden van meerdere
    woorden ("natura 2000") en woorden naast leestekens ("bouw-", "dam(")
    goed werken. Een onbekend match_type valt terug op 'bevat', zodat een
    tikfout in de CSV de conversie niet laat mislukken."""
    kern = re.escape(trefwoord)
    if match_type == "woord":
        return re.compile(r"(?<!\w)" + kern + r"(?!\w)")
    if match_type == "begin":
        return re.compile(r"(?<!\w)" + kern)
    if match_type == "einde":
        return re.compile(kern + r"(?!\w)")
    return re.compile(kern)

_DATA_DIR = os.path.join(os.path.dirname(__file__), "categorisatie")

CATEGORY_ORDER_FILE = os.path.join(_DATA_DIR, "categorie_volgorde.csv")
KEYWORD_RULES_FILE = os.path.join(_DATA_DIR, "activiteit_trefwoorden.csv")
OVERRIDES_FILE = os.path.join(_DATA_DIR, "activiteit_overrides.csv")
ORGANISATIE_RULES_FILE = os.path.join(_DATA_DIR, "organisatie_trefwoorden.csv")

_CACHE = None

#: Onthoudt per activiteitnaam de eenmaal bepaalde categorie. Er bestaan
#: slechts enkele duizenden verschillende activiteitnamen, terwijl
#: categorize_activiteit bij grote exports miljoenen keren wordt aangeroepen;
#: zo worden de trefwoordregels per naam maar een keer doorlopen.
_CATEGORIE_PER_NAAM = {}


def _scheidingsteken(kopregel):
    """Bepaal aan de hand van de kopregel of een CSV-bestand komma's of
    puntkomma's als scheidingsteken gebruikt.

    Excel met Nederlandse landinstellingen bewaart CSV-bestanden met
    puntkomma's, ook bij de keuze "CSV UTF-8 (door komma's gescheiden)".
    Beide varianten worden daarom geaccepteerd. Bij een bestand met maar een
    kolom (geen scheidingsteken in de kopregel) wordt de puntkomma gekozen,
    zodat een waarde als "Kabels, leidingen & infra" ook zonder
    aanhalingstekens heel blijft."""
    return "," if kopregel.count(",") > kopregel.count(";") else ";"


#: Categorie voor activiteiten waar geen regel op past. Moet in
#: categorie_volgorde.csv staan.
RESTCATEGORIE = "Overig"


def _read_rows(path, verplichte_kolommen=()):
    """Lees een CSV-bestand als lijst van dicts (kolomnaam -> waarde,
    waarden gestript van omliggende spaties). Negeert lege regels. Werkt met
    komma- en puntkommagescheiden bestanden, en ook met bestanden die Excel
    met een UTF-8 BOM heeft opgeslagen.

    :param verplichte_kolommen: kolomkoppen die in de eerste regel moeten
        staan. Ontbreekt er een, dan volgt een RuntimeError die het bestand
        en de kolom noemt."""
    if not os.path.isfile(path):
        raise RuntimeError(f"Categorisatie-bestand niet gevonden: {path}")
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        tekst = f.read()
    kopregel = tekst.splitlines()[0] if tekst.strip() else ""
    reader = csv.DictReader(
        io.StringIO(tekst, newline=""), delimiter=_scheidingsteken(kopregel)
    )
    koppen = [k.strip() for k in (reader.fieldnames or []) if k is not None]
    ontbreekt = [k for k in verplichte_kolommen if k not in koppen]
    if ontbreekt:
        raise RuntimeError(
            f"In {os.path.basename(path)} ontbreekt de kolom "
            f"{' en '.join(repr(k) for k in ontbreekt)} in de eerste regel. "
            f"Gevonden kolommen: {', '.join(koppen) or '(geen)'}."
        )
    rows = []
    for row in reader:
        # Kolommen zonder kop (bv. losse cellen rechts van de tabel) hebben
        # sleutel None en een lijst als waarde; die worden genegeerd.
        cleaned = {
            k.strip(): (v.strip() if isinstance(v, str) else "")
            for k, v in row.items()
            if k is not None
        }
        if any(cleaned.values()):
            rows.append(cleaned)
    return rows


def _load():
    """Lees en controleer de vier CSV-bestanden.

    Naast de kolomkoppen wordt gecontroleerd dat elke categorie waar een
    trefwoord of uitzondering naar verwijst in categorie_volgorde.csv staat.
    Een categorie die daar ontbreekt, zou anders stil uit de samengestelde
    categorie van een verzoek verdwijnen.

    :raises RuntimeError: met een tekst voor de gebruiker die het bestand en
        het probleem noemt.
    """
    global _CACHE
    if _CACHE is not None:
        return _CACHE

    category_order = [
        r["categorie"] for r in _read_rows(CATEGORY_ORDER_FILE, ("categorie",)) if r.get("categorie")
    ]
    if not category_order:
        raise RuntimeError(f"Geen categorieen gevonden in {CATEGORY_ORDER_FILE}")
    if RESTCATEGORIE not in category_order:
        raise RuntimeError(
            f"In {os.path.basename(CATEGORY_ORDER_FILE)} ontbreekt de categorie "
            f"'{RESTCATEGORIE}'. Die is nodig voor activiteiten waar geen regel op past."
        )
    bekend = set(category_order)
    onbekend = {}  # categorie -> bestandsnaam waarin ze voor het eerst voorkomt

    keyword_rules = []
    for r in _read_rows(KEYWORD_RULES_FILE, ("categorie", "trefwoord")):
        if not (r.get("categorie") and r.get("trefwoord")):
            continue
        if r["categorie"] not in bekend:
            onbekend.setdefault(r["categorie"], os.path.basename(KEYWORD_RULES_FILE))
        trefwoord = r["trefwoord"].lower()
        match_type = (r.get("match_type") or "bevat").lower()
        if match_type not in MATCH_TYPES:
            match_type = "bevat"
        keyword_rules.append(
            (r["categorie"], trefwoord, _trefwoord_patroon(trefwoord, match_type))
        )

    if not keyword_rules:
        raise RuntimeError(
            f"Geen geldige trefwoordregels gevonden in {KEYWORD_RULES_FILE}. "
            "Controleer of de kolomkoppen 'categorie' en 'trefwoord' nog "
            "ongewijzigd in de eerste regel staan."
        )

    overrides = {}
    for r in _read_rows(OVERRIDES_FILE, ("activiteit_naam", "categorie")):
        if r.get("activiteit_naam") and r.get("categorie"):
            if r["categorie"] not in bekend:
                onbekend.setdefault(r["categorie"], os.path.basename(OVERRIDES_FILE))
            overrides[r["activiteit_naam"]] = r["categorie"]

    if onbekend:
        regels = "\n".join(f"  '{cat}' (in {bestand})" for cat, bestand in sorted(onbekend.items()))
        raise RuntimeError(
            "Deze categorieën worden gebruikt maar staan niet in "
            f"{os.path.basename(CATEGORY_ORDER_FILE)}:\n{regels}\n"
            "Voeg ze daar toe, of verbeter de schrijfwijze."
        )

    organisatie_rules = []
    for r in _read_rows(ORGANISATIE_RULES_FILE, ("trefwoord", "categorie")):
        trefwoord = r.get("trefwoord", "").lower()
        categorie = r.get("categorie", "")
        match_type = (r.get("match_type") or "contains").lower()
        if trefwoord and categorie and match_type in ("startswith", "contains"):
            organisatie_rules.append((trefwoord, categorie, match_type))

    _CACHE = {
        "category_order": category_order,
        "keyword_rules": keyword_rules,
        "overrides": overrides,
        "organisatie_rules": organisatie_rules,
    }
    return _CACHE


def categorie_volgorde():
    """De categorieën in de volgorde van categorie_volgorde.csv. Dit is ook
    de volgorde in de legenda van de kaartstijl."""
    return list(_load()["category_order"])


def reload_rules():
    """Forceer het opnieuw inlezen van de CSV-bestanden (bv. na handmatige
    aanpassingen), zonder dat QGIS herstart hoeft te worden."""
    global _CACHE
    _CACHE = None
    _CATEGORIE_PER_NAAM.clear()
    return _load()


def categorize_activiteit(naam: str) -> str:
    """Geef de categorie voor een activiteit-omschrijving/naam."""
    if not naam:
        return RESTCATEGORIE
    bekend = _CATEGORIE_PER_NAAM.get(naam)
    if bekend is not None:
        return bekend
    data = _load()
    categorie = _bepaal_categorie(naam, data)
    _CATEGORIE_PER_NAAM[naam] = categorie
    return categorie


def _bepaal_categorie(naam, data):
    """Bepaal de categorie van een activiteitnaam: eerst de exacte
    uitzonderingen, daarna de trefwoordregels in volgorde (eerste match
    wint), en anders "Overig"."""
    if naam in data["overrides"]:
        return data["overrides"][naam]
    n = naam.lower()
    for categorie, _trefwoord, patroon in data["keyword_rules"]:
        if patroon.search(n):
            return categorie
    return RESTCATEGORIE


def combined_category(activiteit_namen):
    """Combineer de categorieen van een lijst activiteit-namen tot een
    vaste, consistent-geordende string, bv. "Bouwen" of "Bouwen + Slopen".
    Geeft een lege string terug als de lijst leeg is."""
    data = _load()
    aanwezig = {categorize_activiteit(naam) for naam in activiteit_namen}
    geordend = [c for c in data["category_order"] if c in aanwezig]
    return " + ".join(geordend)


def categorize_organisatie(naam: str) -> str:
    """Grove categorie voor een bestuursorgaan/behandeldienst op basis van naam."""
    data = _load()
    n = (naam or "").strip().lower()
    for trefwoord, categorie, match_type in data["organisatie_rules"]:
        if match_type == "startswith" and n.startswith(trefwoord):
            return categorie
        if match_type == "contains" and trefwoord in n:
            return categorie
    return "Overig"
