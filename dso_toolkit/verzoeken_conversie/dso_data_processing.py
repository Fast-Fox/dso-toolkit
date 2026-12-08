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


def parse_nl_date(date_str):
    """Zet 'D-M-YYYY' om naar ISO 'YYYY-MM-DD'. Geeft '' bij onbekend formaat."""
    if not date_str:
        return ""
    m = _DATE_RE.match(date_str)
    if not m:
        return ""
    d, mo, y = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def parse_nl_datetime(dt_str):
    """Zet 'D-M-YYYY, HH:MM:SS' om naar ISO 'YYYY-MM-DD HH:MM:SS'."""
    if not dt_str or "," not in dt_str:
        return ""
    date_part, _, time_part = dt_str.partition(",")
    iso_date = parse_nl_date(date_part)
    if not iso_date:
        return ""
    return f"{iso_date} {time_part.strip()}"


# ---------------------------------------------------------------------------
# Geometrie helpers (GeoJSON -> WKT, zonder shapely)
# ---------------------------------------------------------------------------

def _ring_to_wkt(ring):
    return "(" + ", ".join(f"{pt[0]} {pt[1]}" for pt in ring) + ")"


def _polygon_coords_to_wkt(coords):
    return "(" + ", ".join(_ring_to_wkt(ring) for ring in coords) + ")"


def collect_polygon_parts(geometry):
    """Verzamel alle Polygon-onderdelen (elk als lijst van rings, dus het
    'coordinates'-formaat van een GeoJSON Polygon) uit een geometrie die
    een Polygon, MultiPolygon of GeometryCollection kan zijn."""
    parts = []
    if not geometry:
        return parts
    gtype = geometry.get("type")
    if gtype == "Polygon":
        parts.append(geometry["coordinates"])
    elif gtype == "MultiPolygon":
        parts.extend(geometry["coordinates"])
    elif gtype == "GeometryCollection":
        for g in geometry.get("geometries", []):
            parts.extend(collect_polygon_parts(g))
    return parts


def first_point(geometry):
    """Geef de coordinaten van het eerste Point in de geometrie, of None."""
    if not geometry:
        return None
    gtype = geometry.get("type")
    if gtype == "Point":
        return geometry.get("coordinates")
    if gtype == "GeometryCollection":
        for g in geometry.get("geometries", []):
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
    v = record.get("volgnummer", "0")
    try:
        return int(v)
    except (TypeError, ValueError):
        return 10**9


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

        # Geometrie is gelijk over alle volgnummers van een verzoek; pak de
        # eerste die er een heeft.
        geometry = None
        for e in entries_sorted:
            locatie = e.get("locatie")
            if locatie and locatie.get("geometrie"):
                geometry = locatie["geometrie"]
                break

        polygon_parts = collect_polygon_parts(geometry)
        point_coords = None if polygon_parts else first_point(geometry)

        if polygon_parts:
            geometry_type = "polygon"
        elif point_coords:
            geometry_type = "point"
        else:
            geometry_type = "none"

        doelen = [e.get("doelVerzoek", "") for e in entries_sorted]
        status = _status_from_doelen(doelen)
        aantal_aanvullingen = doelen.count("Aanvullen")

        # bevoegdGezag (in de praktijk gelijk voor alle records van een verzoek)
        bg = first.get("bevoegdGezag") or {}
        bg_oin = bg.get("organisatieIdentificatieNummer", "")
        bg_naam = bg_lookup.get(bg_oin, bg.get("naam", ""))
        bg_categorie = categorize_organisatie(bg_naam)

        # behandeldienst: van het meest recente record dat er een heeft
        bd_naam, bd_oin = "", ""
        for e in reversed(entries_sorted):
            bd = e.get("behandeldienst")
            if bd:
                bd_oin = bd.get("organisatieIdentificatieNummer", "")
                bd_naam = bd_lookup.get(bd_oin, bd.get("naam", ""))
                break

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
            "datumLaatsteUpdate": parse_nl_datetime(last.get("recordRetrieved", "")),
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


def merge_records(records_per_file):
    """Combineer records uit meerdere STAM-exportbestanden tot één lijst,
    met deduplicatie op (verzoeknummer, volgnummer).

    Bedoeld voor het samenvoegen van meerdere exports (bv. opeenvolgende
    of overlappende 3-maands periodes), zodat verzoeken waarvan de
    geschiedenis over meerdere exports verspreid is (initiele indiening in
    de ene export, een aanvulling in de andere) toch als één compleet
    verzoek verwerkt worden.

    Als hetzelfde (verzoeknummer, volgnummer) in meerdere bestanden
    voorkomt (bv. door overlappende exportperiodes), wordt de versie met
    de meest recente 'recordRetrieved' bewaard.

    records_per_file: lijst van lijsten records (zoals geladen uit elk
    JSON-bestand).
    """
    best = {}
    for records in records_per_file:
        for r in records:
            key = (r.get("verzoeknummer"), r.get("volgnummer"))
            existing = best.get(key)
            if existing is None:
                best[key] = r
                continue
            new_ts = parse_nl_datetime(r.get("recordRetrieved", ""))
            old_ts = parse_nl_datetime(existing.get("recordRetrieved", ""))
            if new_ts > old_ts:
                best[key] = r
    return list(best.values())


def load_and_process(path):
    """Laad een STAM JSON-bestand en geef het resultaat van process_records terug."""
    import json
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return process_records(data)
