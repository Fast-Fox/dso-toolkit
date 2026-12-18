# -*- coding: utf-8 -*-
"""
Kernlogica voor het verwerken van DSO Verzoekenmonitor JSON-exports
(STAM4 / STAM5 / toekomstige STAM-versies).

Deze module heeft GEEN afhankelijkheden van QGIS of shapely, zodat hij
los van de plugin getest kan worden met echte exportbestanden. De
plugin (plugin_main.py) gebruikt deze module om:
  - de invoer te groeperen per verzoek (verzoeknummer),
  - per verzoek een samengevatte set attributen af te leiden,
  - de geometrie (polygon-onderdelen of een enkel punt) te bepalen,
  - optionele detailtabellen (proceshistorie, activiteiten) op te bouwen.

Geometrieconversie gebeurt met simpele string-opbouw naar WKT, zodat er
geen externe geometriebibliotheek (zoals shapely) nodig is.
"""

import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal

from .activiteit_categorisatie import (
    categorize_activiteit,
    combined_category,
    categorize_organisatie,
)

VOLGNUMMER_INTREKKEN = "999"

# Veldschema's. 'type' is een generieke aanduiding (string/int/date/datetime)
# die plugin_main.py vertaalt naar QGIS QVariant-types.
MAIN_FIELDS = [
    ("verzoeknummer", "string"),
    ("status", "string"),
    ("verzoekType", "string"),
    ("plichtType", "string"),
    ("bevoegdGezagNaam", "string"),
    ("bevoegdGezagOIN", "string"),
    ("bevoegdGezagCategorie", "string"),
    ("bevoegdGezagSoort", "string"),
    ("behandeldienstNaam", "string"),
    ("behandeldienstOIN", "string"),
    ("datumIngediend", "date"),
    ("datumLaatsteUpdate", "datetime"),
    ("aantalAanvullingen", "int"),
    ("aantalActiviteiten", "int"),
    ("aantalPolygonen", "int"),
    ("activiteitCategorie", "string"),
    ("activiteitenNamen", "string"),
]

HISTORY_FIELDS = [
    ("verzoeknummer", "string"),
    ("volgnummer", "string"),
    ("doelVerzoek", "string"),
    ("datumIngediend", "date"),
    ("tijdIngediend", "string"),
    ("recordRetrieved", "datetime"),
    ("behandeldienstNaam", "string"),
    ("behandeldienstOIN", "string"),
    ("plichtType", "string"),
]

ACTIVITEIT_FIELDS = [
    ("verzoeknummer", "string"),
    ("volgnummer", "string"),
    ("activiteitID", "string"),
    ("activiteitURN", "string"),
    ("activiteitNaam", "string"),
    ("activiteitCategorie", "string"),
    ("subactiviteit", "string"),
]

# Schema voor de optionele activiteiten-vlakkenlaag: een feature per
# (huidige) activiteit, met dezelfde geometrie als het verzoek. Let op:
# 'activiteitCategorie' heeft hier een ANDERE betekenis dan in MAIN_FIELDS -
# daar is het de gecombineerde categorie van alle activiteiten van het
# verzoek, hier is het de categorie van DEZE ENE activiteit.
ACTIVITEIT_GEOMETRY_FIELDS = [
    ("verzoeknummer", "string"),
    ("status", "string"),
    ("verzoekType", "string"),
    ("plichtType", "string"),
    ("bevoegdGezagNaam", "string"),
    ("bevoegdGezagOIN", "string"),
    ("bevoegdGezagCategorie", "string"),
    ("bevoegdGezagSoort", "string"),
    ("behandeldienstNaam", "string"),
    ("behandeldienstOIN", "string"),
    ("datumIngediend", "date"),
    ("datumLaatsteUpdate", "datetime"),
    ("aantalAanvullingen", "int"),
    ("aantalActiviteiten", "int"),
    ("aantalPolygonen", "int"),
    ("activiteitID", "string"),
    ("activiteitURN", "string"),
    ("activiteitNaam", "string"),
    ("activiteitCategorie", "string"),
    ("subactiviteit", "string"),
]


# ---------------------------------------------------------------------------
# Datum/tijd helpers
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\s*(\d{1,2})-(\d{1,2})-(\d{4})\s*$")
_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2}):(\d{2})\s*$")


def lees_datum(date_str):
    """Lees 'D-M-JJJJ' als :class:`datetime.date`.

    Geeft ``None`` bij een onbekend formaat of een datum die niet bestaat
    (zoals 31-2-2026)."""
    if not isinstance(date_str, str):
        return None
    m = _DATE_RE.match(date_str)
    if not m:
        return None
    dag, maand, jaar = (int(deel) for deel in m.groups())
    try:
        return date(jaar, maand, dag)
    except ValueError:
        return None


def lees_tijdstip(dt_str):
    """Lees 'D-M-JJJJ, U:MM:SS' als :class:`datetime.datetime`.

    Zo staat ``recordRetrieved`` in de export: de dag met één of twee
    cijfers, het uur in de praktijk altijd met twee. Een uur met één cijfer
    wordt ook gelezen. De export noemt geen tijdzone; tijdstippen worden
    alleen onderling vergeleken. Geeft ``None`` bij een onbekend formaat of
    een tijdstip dat niet bestaat."""
    if not isinstance(dt_str, str) or "," not in dt_str:
        return None
    datumdeel, _, tijddeel = dt_str.partition(",")
    datum = lees_datum(datumdeel)
    m = _TIME_RE.match(tijddeel)
    if datum is None or not m:
        return None
    uur, minuut, seconde = (int(deel) for deel in m.groups())
    try:
        return datetime(datum.year, datum.month, datum.day, uur, minuut, seconde)
    except ValueError:
        return None


def parse_nl_date(date_str):
    """Zet 'D-M-YYYY' om naar ISO 'YYYY-MM-DD'. Geeft '' bij een onbekend
    formaat of een datum die niet bestaat."""
    datum = lees_datum(date_str)
    return datum.isoformat() if datum else ""


def parse_nl_datetime(dt_str):
    """Zet 'D-M-YYYY, HH:MM:SS' om naar ISO 'YYYY-MM-DD HH:MM:SS'. Geeft ''
    bij een onbekend formaat of een tijdstip dat niet bestaat."""
    tijdstip = lees_tijdstip(dt_str)
    return tijdstip.strftime("%Y-%m-%d %H:%M:%S") if tijdstip else ""


# ---------------------------------------------------------------------------
# Geometrie helpers (GeoJSON -> WKT, zonder shapely)
# ---------------------------------------------------------------------------

def _ring_to_wkt(ring):
    return "(" + ", ".join(f"{pt[0]} {pt[1]}" for pt in ring) + ")"


def _polygon_coords_to_wkt(coords):
    return "(" + ", ".join(_ring_to_wkt(ring) for ring in coords) + ")"


def _is_positie(punt):
    """Een positie is een lijst van minstens twee getallen (x, y)."""
    return (
        isinstance(punt, (list, tuple)) and len(punt) >= 2
        and all(isinstance(c, (int, float, Decimal)) and not isinstance(c, bool) for c in punt[:2])
    )


def _is_bruikbaar_vlak(coords):
    """Een vlak is bruikbaar als de buitenring minstens vier posities heeft.

    Gaten (de volgende ringen) worden niet beoordeeld; een onbruikbaar gat
    wordt bij het wegschrijven door de geometriecontrole opgevangen."""
    if not isinstance(coords, (list, tuple)) or not coords:
        return False
    buitenring = coords[0]
    return (
        isinstance(buitenring, (list, tuple)) and len(buitenring) >= 4
        and all(_is_positie(punt) for punt in buitenring)
    )


def collect_polygon_parts(geometry):
    """Verzamel alle Polygon-onderdelen (elk als lijst van rings, dus het
    'coordinates'-formaat van een GeoJSON Polygon) uit een geometrie die
    een Polygon, MultiPolygon of GeometryCollection kan zijn.

    Lege of onbruikbare vlakken (zonder buitenring van minstens vier
    posities) worden overgeslagen, zodat er geen leeg object in de laag
    komt."""
    parts = []
    if not isinstance(geometry, dict):
        return parts
    gtype = geometry.get("type")
    coords = geometry.get("coordinates")
    if gtype == "Polygon":
        if _is_bruikbaar_vlak(coords):
            parts.append(coords)
    elif gtype == "MultiPolygon":
        if isinstance(coords, (list, tuple)):
            parts.extend(vlak for vlak in coords if _is_bruikbaar_vlak(vlak))
    elif gtype == "GeometryCollection":
        for g in geometry.get("geometries") or []:
            parts.extend(collect_polygon_parts(g))
    return parts


def first_point(geometry):
    """Geef de coordinaten van het eerste Point in de geometrie, of None."""
    if not isinstance(geometry, dict):
        return None
    gtype = geometry.get("type")
    if gtype == "Point":
        coords = geometry.get("coordinates")
        return coords if _is_positie(coords) else None
    if gtype == "GeometryCollection":
        for g in geometry.get("geometries") or []:
            p = first_point(g)
            if p:
                return p
    return None


def multipolygon_parts_to_wkt(parts):
    """Zet een lijst polygon-coordinates (zoals uit collect_polygon_parts) om
    naar een MULTIPOLYGON WKT-string. parts mag niet leeg zijn."""
    polys = (_polygon_coords_to_wkt(coords) for coords in parts)
    return "MULTIPOLYGON(" + ", ".join(polys) + ")"


def point_coords_to_wkt(coords):
    return f"POINT({coords[0]} {coords[1]})"


# ---------------------------------------------------------------------------
# Normalisatie van bevoegdGezag / behandeldienst namen
# ---------------------------------------------------------------------------

def _build_organisatie_lookup(records, key):
    """Bouw een OIN -> canonieke naam lookup voor 'bevoegdGezag' of
    'behandeldienst'. Placeholdernamen ("naam tijdelijk niet beschikbaar")
    worden genegeerd bij het bepalen van de canonieke naam, maar als een
    OIN ALLEEN placeholdernamen heeft, wordt die placeholder toch
    teruggegeven (beter dan een lege naam)."""
    name_counts = defaultdict(Counter)
    fallback = {}
    for r in records:
        org = r.get(key)
        if not org:
            continue
        oin = org.get("organisatieIdentificatieNummer")
        naam = org.get("naam")
        if not oin or not naam:
            continue
        if "tijdelijk niet beschikbaar" in naam.lower():
            fallback.setdefault(oin, naam)
            continue
        name_counts[oin][naam] += 1

    lookup = {}
    for oin, counter in name_counts.items():
        lookup[oin] = counter.most_common(1)[0][0]
    for oin, naam in fallback.items():
        lookup.setdefault(oin, naam)
    return lookup


def _zelfde_organisatie(naam_a, oin_a, naam_b, oin_b):
    """Bepaal of twee organisatievermeldingen dezelfde organisatie zijn.

    Vergelijkt eerst op OIN (het betrouwbaarst); als niet beide OIN's
    aanwezig zijn, op de (genormaliseerde) naam, hoofdletterongevoelig en
    zonder dubbele spaties."""
    if oin_a and oin_b:
        return oin_a == oin_b
    norm_a = " ".join((naam_a or "").lower().split())
    norm_b = " ".join((naam_b or "").lower().split())
    return bool(norm_a) and norm_a == norm_b


def bepaal_bevoegd_gezag_soort(bg_categorie, bg_naam, bg_oin, bd_naam, bd_oin):
    """Leid de tekstuele soortaanduiding van het bevoegd gezag af.

    Regels:
      - Geen behandeldienst, of een behandeldienst die dezelfde organisatie
        is als het bevoegd gezag: de soort is simpelweg het type bevoegd
        gezag in kleine letters ("gemeente", "waterschap", "provincie",
        "rijk", "overig").
      - Wel een (afwijkende) behandeldienst: "Behandeldienst (namens
        <type>)", bijvoorbeeld "Behandeldienst (namens gemeente)". Is het
        type van het bevoegd gezag niet te bepalen (categorie "Overig"),
        dan alleen "Behandeldienst".

    :param bg_categorie: categorie uit categorize_organisatie
        ("Gemeente", "Waterschap", "Provincie", "Rijk" of "Overig").
    :param bg_naam: (genormaliseerde) naam van het bevoegd gezag.
    :param bg_oin: OIN van het bevoegd gezag ("" indien onbekend).
    :param bd_naam: (genormaliseerde) naam van de behandeldienst
        ("" indien geen behandeldienst).
    :param bd_oin: OIN van de behandeldienst ("" indien onbekend).
    :returns: de soortaanduiding als string.
    """
    soort = (bg_categorie or "Overig").lower()

    heeft_afwijkende_behandeldienst = bool(bd_naam or bd_oin) and not _zelfde_organisatie(
        bg_naam, bg_oin, bd_naam, bd_oin
    )
    if not heeft_afwijkende_behandeldienst:
        return soort

    if (bg_categorie or "Overig") == "Overig":
        return "Behandeldienst"
    return f"Behandeldienst (namens {soort})"


# ---------------------------------------------------------------------------
# Invoercontrole
# ---------------------------------------------------------------------------

#: Hoeveel fouten een foutmelding hooguit opsomt.
MAX_GEMELDE_FOUTEN = 10


class InvoerFout(ValueError):
    """De invoer voldoet niet aan wat de conversie nodig heeft.

    De tekst is bedoeld voor de gebruiker en noemt het bestand, de positie
    van het record en het veld."""


def volgnummer_sleutel(waarde):
    """Geef een volgnummer als getal, of ``None`` als het geen getal is.

    In de export is een volgnummer tekst van drie cijfers ('000', '001',
    '999' voor een intrekking). Om records te vergelijken telt de waarde,
    niet de schrijfwijze: 1, '1' en '001' zijn hetzelfde volgnummer."""
    if isinstance(waarde, bool):
        return None
    if isinstance(waarde, int):
        return waarde if waarde >= 0 else None
    if isinstance(waarde, str) and waarde.strip().isdigit():
        return int(waarde.strip())
    return None


def _controleer_record(record):
    """Geef de problemen van één record als lijst ``(veld, uitleg)``."""
    if not isinstance(record, dict):
        return [("", "is geen object maar " + type(record).__name__)]
    problemen = []
    verzoeknummer = record.get("verzoeknummer")
    if not isinstance(verzoeknummer, str) or not verzoeknummer.strip():
        problemen.append(("verzoeknummer", "ontbreekt of is geen tekst"))
    if volgnummer_sleutel(record.get("volgnummer")) is None:
        problemen.append(("volgnummer", "ontbreekt of is geen getal"))
    for veld in ("bevoegdGezag", "behandeldienst", "locatie"):
        if record.get(veld) is not None and not isinstance(record[veld], dict):
            problemen.append((veld, "is geen object"))
    locatie = record.get("locatie")
    if isinstance(locatie, dict) and locatie.get("geometrie") is not None \
            and not isinstance(locatie["geometrie"], dict):
        problemen.append(("locatie.geometrie", "is geen object"))
    activiteiten = record.get("activiteit")
    if activiteiten is not None:
        if not isinstance(activiteiten, list):
            problemen.append(("activiteit", "is geen lijst"))
        elif any(not isinstance(a, dict) for a in activiteiten):
            problemen.append(("activiteit", "bevat een element dat geen object is"))
    return problemen


def controleer_records(records, bestandsnaam):
    """Controleer of een ingelezen bestand te verwerken is.

    Gecontroleerd wordt wat de conversie gebruikt: de hoofdstructuur is een
    lijst, elk record is een object met een verzoeknummer (tekst) en een
    volgnummer (getal, als tekst of als getal), en de onderdelen
    bevoegdGezag, behandeldienst, locatie en activiteit hebben de juiste
    vorm als ze aanwezig zijn.

    :raises InvoerFout: met het bestand, de positie van het record (vanaf 1),
        het veld en zo mogelijk het verzoeknummer. Er worden hooguit
        :data:`MAX_GEMELDE_FOUTEN` fouten opgesomd.
    """
    if not isinstance(records, list):
        raise InvoerFout(f"'{bestandsnaam}' bevat geen lijst met verzoeken zoals verwacht.")
    regels = []
    aantal = 0
    for positie, record in enumerate(records, start=1):
        for veld, uitleg in _controleer_record(record):
            aantal += 1
            if len(regels) < MAX_GEMELDE_FOUTEN:
                nummer = record.get("verzoeknummer") if isinstance(record, dict) else None
                bij = f" (verzoek {nummer})" if isinstance(nummer, str) and nummer.strip() else ""
                waar = f"veld {veld} " if veld else ""
                regels.append(f"record {positie}{bij}: {waar}{uitleg}")
    if aantal:
        meer = f"\n... en nog {aantal - len(regels)} fout(en)." if aantal > len(regels) else ""
        raise InvoerFout(
            f"'{bestandsnaam}' kan niet worden verwerkt:\n" + "\n".join(regels) + meer
        )


# ---------------------------------------------------------------------------
# Hoofdverwerking
# ---------------------------------------------------------------------------

def _status_from_doelen(doelen):
    """Leid de status van een verzoek af uit de doelVerzoek-waarden van al
    zijn records.

    Let op: STAM4 maakt onderscheid tussen 'Initieren' (formeel ingediend)
    en 'Conceptverzoek' (nog concept). STAM5 gebruikt voor beide 'Indienen'
    en kent geen apart 'Conceptverzoek'. Voor STAM5-only data is het
    onderscheid Concept/Actief dus niet af te leiden; zo'n verzoek wordt
    als 'Actief' beschouwd (de meest waarschijnlijke status)."""
    doelen_set = set(doelen)
    if "Intrekken" in doelen_set:
        return "Ingetrokken"
    if doelen_set and doelen_set <= {"Conceptverzoek"}:
        return "Concept"
    if doelen_set:
        return "Actief"
    return "Onbekend"


def _volgnummer_sort_key(record):
    """Sorteersleutel voor volgnummer. Valt terug op een hoog getal voor
    onverwachte/non-numerieke waarden, zodat toekomstige STAM-versies met
    een afwijkend formaat niet meteen een fout geven."""
    sleutel = volgnummer_sleutel(record.get("volgnummer", "0"))
    return 10**9 if sleutel is None else sleutel


def _actualiteit_sleutel(record):
    """Sorteersleutel voor "meest actueel": eerst het tijdstip waarop het
    record is opgehaald, bij gelijke tijdstippen het hoogste volgnummer.

    Een record zonder leesbaar tijdstip telt als het oudste."""
    return (lees_tijdstip(record.get("recordRetrieved")) or datetime.min,
            _volgnummer_sort_key(record))


def process_records(records, progress_callback=None):
    """Groepeer records per verzoeknummer en leid voor elk verzoek de
    samengevatte attributen, geometrie en (optionele) detailrijen af.

    progress_callback, indien gegeven, wordt periodiek aangeroepen als
    progress_callback(done, total) met het aantal verwerkte verzoeken
    t.o.v. het totaal (niet bij elke iteratie, om overhead te beperken).

    Geeft een lijst dicts terug, een per verzoeknummer, met:
      - 'attributes': dict volgens MAIN_FIELDS
      - 'geometry_type': 'polygon' | 'point' | 'none'
      - 'polygon_parts': lijst polygon-coordinates (alleen als 'polygon')
      - 'point_coords': [x, y] (alleen als 'point')
      - 'history': lijst dicts volgens HISTORY_FIELDS
      - 'activiteiten': lijst dicts volgens ACTIVITEIT_FIELDS
    """
    bg_lookup = _build_organisatie_lookup(records, "bevoegdGezag")
    bd_lookup = _build_organisatie_lookup(records, "behandeldienst")

    groups = defaultdict(list)
    for r in records:
        groups[r.get("verzoeknummer")].append(r)

    total = len(groups)
    progress_step = max(1, total // 50)

    results = []
    for i, (verzoeknummer, entries) in enumerate(groups.items()):
        entries_sorted = sorted(entries, key=_volgnummer_sort_key)
        first = entries_sorted[0]
        last = entries_sorted[-1]

        # Het meest actuele record: het laatst opgehaalde. Een wijziging van
        # het bevoegd gezag of de behandeldienst komt in de export als een
        # nieuw record met een later tijdstip in recordRetrieved.
        actueel = max(entries_sorted, key=_actualiteit_sleutel)

        # Geometrie is gelijk over alle volgnummers van een verzoek; pak de
        # eerste die bruikbaar is.
        polygon_parts, point_coords = [], None
        for e in entries_sorted:
            geometry = (e.get("locatie") or {}).get("geometrie")
            polygon_parts = collect_polygon_parts(geometry)
            point_coords = None if polygon_parts else first_point(geometry)
            if polygon_parts or point_coords:
                break

        if polygon_parts:
            geometry_type = "polygon"
        elif point_coords:
            geometry_type = "point"
        else:
            geometry_type = "none"

        doelen = [e.get("doelVerzoek", "") for e in entries_sorted]
        status = _status_from_doelen(doelen)
        aantal_aanvullingen = doelen.count("Aanvullen")

        # Bevoegd gezag en behandeldienst kunnen tijdens de behandeling
        # wijzigen; de actuele stand staat in het laatst opgehaalde record.
        bg = actueel.get("bevoegdGezag") or {}
        bg_oin = bg.get("organisatieIdentificatieNummer", "")
        bg_naam = bg_lookup.get(bg_oin, bg.get("naam", ""))
        bg_categorie = categorize_organisatie(bg_naam)

        # Een lege behandeldienst in het actuele record betekent dat er nu
        # geen behandeldienst is (nooit ingesteld, of later verwijderd).
        bd = actueel.get("behandeldienst") or {}
        bd_oin = bd.get("organisatieIdentificatieNummer", "")
        bd_naam = bd_lookup.get(bd_oin, bd.get("naam", "")) if bd else ""

        # Laatste update: het laatste tijdstip waarop een record van dit
        # verzoek is opgehaald.
        tijdstippen = [t for t in (lees_tijdstip(e.get("recordRetrieved")) for e in entries_sorted) if t]
        laatste_update = max(tijdstippen) if tijdstippen else None

        activiteiten = last.get("activiteit") or []
        activiteit_namen_lijst = [a.get("naam", "") for a in activiteiten]

        # Huidige activiteiten (van het laatste record), als losse rijen voor
        # de optionele activiteiten-vlakkenlaag (1 feature per activiteit,
        # zelfde geometrie als het verzoek).
        activiteiten_huidig = []
        for a in activiteiten:
            sub = a.get("subactiviteit")
            activiteiten_huidig.append({
                "activiteitID": str(a.get("id", "")),
                "activiteitURN": a.get("urn", ""),
                "activiteitNaam": a.get("naam", ""),
                "activiteitCategorie": categorize_activiteit(a.get("naam", "")),
                "subactiviteit": "" if not sub else str(sub),
            })

        attributes = {
            "verzoeknummer": verzoeknummer,
            "status": status,
            "verzoekType": last.get("verzoekType", ""),
            "plichtType": last.get("plichtType", ""),
            "bevoegdGezagNaam": bg_naam,
            "bevoegdGezagOIN": bg_oin,
            "bevoegdGezagCategorie": bg_categorie,
            "bevoegdGezagSoort": bepaal_bevoegd_gezag_soort(
                bg_categorie, bg_naam, bg_oin, bd_naam, bd_oin
            ),
            "behandeldienstNaam": bd_naam,
            "behandeldienstOIN": bd_oin,
            "datumIngediend": parse_nl_date(first.get("datumIngediend", "")),
            "datumLaatsteUpdate": laatste_update.strftime("%Y-%m-%d %H:%M:%S") if laatste_update else "",
            "aantalAanvullingen": aantal_aanvullingen,
            "aantalActiviteiten": len(activiteiten),
            "aantalPolygonen": len(polygon_parts),
            "activiteitCategorie": combined_category(activiteit_namen_lijst),
            "activiteitenNamen": "; ".join(n for n in activiteit_namen_lijst if n),
        }

        history = []
        for e in entries_sorted:
            bd = e.get("behandeldienst") or {}
            bd_oin_h = bd.get("organisatieIdentificatieNummer", "")
            history.append({
                "verzoeknummer": verzoeknummer,
                "volgnummer": e.get("volgnummer", ""),
                "doelVerzoek": e.get("doelVerzoek", ""),
                "datumIngediend": parse_nl_date(e.get("datumIngediend", "")),
                "tijdIngediend": e.get("tijdIngediend", ""),
                "recordRetrieved": parse_nl_datetime(e.get("recordRetrieved", "")),
                "behandeldienstNaam": bd_lookup.get(bd_oin_h, bd.get("naam", "")) if bd else "",
                "behandeldienstOIN": bd_oin_h,
                "plichtType": e.get("plichtType", ""),
            })

        activiteiten_rows = []
        for e in entries_sorted:
            for a in (e.get("activiteit") or []):
                sub = a.get("subactiviteit")
                activiteiten_rows.append({
                    "verzoeknummer": verzoeknummer,
                    "volgnummer": e.get("volgnummer", ""),
                    "activiteitID": str(a.get("id", "")),
                    "activiteitURN": a.get("urn", ""),
                    "activiteitNaam": a.get("naam", ""),
                    "activiteitCategorie": categorize_activiteit(a.get("naam", "")),
                    "subactiviteit": "" if not sub else str(sub),
                })

        results.append({
            "verzoeknummer": verzoeknummer,
            "geometry_type": geometry_type,
            "polygon_parts": polygon_parts,
            "point_coords": point_coords,
            "attributes": attributes,
            "history": history,
            "activiteiten": activiteiten_rows,
            "activiteiten_huidig": activiteiten_huidig,
        })

        if progress_callback and ((i + 1) % progress_step == 0 or i + 1 == total):
            progress_callback(i + 1, total)

    return results


def activiteit_geometry_rows(result):
    """Geef voor een verwerkt verzoek (een element uit process_records) een
    lijst attribuutdicts volgens ACTIVITEIT_GEOMETRY_FIELDS, een per huidige
    activiteit. Bedoeld voor een laag waarin elke activiteit zijn eigen
    feature krijgt met dezelfde geometrie als het verzoek (zodat klikken op
    een locatie alle afzonderlijke activiteiten toont). Geeft een lege lijst
    als het verzoek geen huidige activiteiten heeft."""
    base = result["attributes"]
    common = {name: base.get(name) for name, _ in ACTIVITEIT_GEOMETRY_FIELDS if name in base}

    rows = []
    for a in result["activiteiten_huidig"]:
        row = dict(common)
        row["activiteitID"] = a["activiteitID"]
        row["activiteitURN"] = a["activiteitURN"]
        row["activiteitNaam"] = a["activiteitNaam"]
        row["activiteitCategorie"] = a["activiteitCategorie"]
        row["subactiviteit"] = a["subactiviteit"]
        rows.append(row)
    return rows


def merge_records(records_per_file, rapport=None):
    """Combineer records uit meerdere STAM-exportbestanden tot één lijst,
    met deduplicatie op (verzoeknummer, volgnummer).

    Bedoeld voor het samenvoegen van meerdere exports (bv. opeenvolgende
    of overlappende 3-maands periodes), zodat verzoeken waarvan de
    geschiedenis over meerdere exports verspreid is (initiele indiening in
    de ene export, een aanvulling in de andere) toch als één compleet
    verzoek verwerkt worden.

    Als hetzelfde (verzoeknummer, volgnummer) vaker voorkomt, wordt het
    record met het laatste tijdstip in 'recordRetrieved' bewaard. Dat gebeurt
    ook binnen één export: een wijziging van de behandeldienst levert daar
    een tweede record met hetzelfde volgnummer en een later tijdstip op.
    Volgnummers worden op waarde vergeleken (1, '1' en '001' zijn gelijk).

    Hebben twee records hetzelfde tijdstip maar een andere inhoud, dan is
    niet te zeggen welk actueel is. Het eerst gelezen record blijft dan
    staan en het geval wordt geteld in het rapport.

    :param records_per_file: lijst van lijsten records (zoals geladen uit
        elk JSON-bestand).
    :param rapport: optionele dict die wordt aangevuld met ``dubbel`` (aantal
        overgeslagen dubbele records) en ``conflicten`` (lijst
        ``(verzoeknummer, volgnummer)`` met gelijk tijdstip en andere inhoud).
    """
    best = {}
    dubbel = 0
    conflicten = []
    for records in records_per_file:
        for r in records:
            key = (r.get("verzoeknummer"), volgnummer_sleutel(r.get("volgnummer")))
            existing = best.get(key)
            if existing is None:
                best[key] = r
                continue
            dubbel += 1
            new_ts = lees_tijdstip(r.get("recordRetrieved")) or datetime.min
            old_ts = lees_tijdstip(existing.get("recordRetrieved")) or datetime.min
            if new_ts > old_ts:
                best[key] = r
            elif new_ts == old_ts and r != existing:
                conflicten.append((r.get("verzoeknummer"), r.get("volgnummer")))
    if rapport is not None:
        rapport["dubbel"] = dubbel
        rapport["conflicten"] = conflicten
    return list(best.values())


def load_and_process(path):
    """Laad een STAM JSON-bestand en geef het resultaat van process_records terug."""
    import json
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return process_records(data)
