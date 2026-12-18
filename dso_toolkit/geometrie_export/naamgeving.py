# -*- coding: utf-8 -*-
"""
Bestandsnaamlogica voor de functie "Locatiefilter exporteren".

Deze module is bewust QGIS-onafhankelijk (pure Python), zodat de logica
los van QGIS getest kan worden. Hier staan:

- het opschonen van bestandsnamen (veilig op Windows, macOS en Linux);
- het uniek maken van bestandsnamen met een tweede attribuut en, als dat
  niet volstaat, een volgnummer.

Het naamgevingspatroon volgt de TAM2.0-Geometrie-repository:
    <waarde>.geojson
    <waarde> (<tweede waarde>).geojson
    <waarde> (<tweede waarde>)-1.geojson, ...-2.geojson   # bij gelijke combinaties

Namen worden hoofdletterongevoelig vergeleken. Op Windows en macOS zijn
``Ede.geojson`` en ``EDE.geojson`` hetzelfde bestand; zonder die vergelijking
zou het tweede bestand het eerste ongemerkt overschrijven.
"""

import unicodedata

# Tekens die in bestandsnamen niet zijn toegestaan (Windows is het strengst).
ONGELDIGE_TEKENS = '<>:"/\\|?*'

# Vervangteken voor ongeldige tekens.
VERVANGTEKEN = "_"

# Namen die Windows reserveert, ongeacht extensie.
GERESERVEERDE_NAMEN = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}

# Maximale lengte van één onderdeel van een naam, in tekens.
MAX_NAAM_LENGTE = 200

# Maximale lengte van de uiteindelijke bestandsnaam (zonder extensie), in
# bytes zoals het bestandssysteem ze telt (UTF-8). Gangbare bestandssystemen
# staan 255 toe; de rest is ruimte voor de extensie en voor de naam van het
# tijdelijke bestand tijdens het schrijven. Dit geldt voor de hele naam,
# dus inclusief een tweede waarde tussen haakjes en een volgnummer.
MAX_NAAM_BYTES = 200

# Naam voor objecten waarvan het gekozen veld leeg is.
NAAM_BIJ_LEEG = "naamloos"


def sanitize_bestandsnaam(naam):
    """Maak van een attribuutwaarde een veilige bestandsnaam (zonder extensie).

    - Vervangt tekens die op Windows, macOS of Linux ongeldig zijn.
    - Verwijdert stuurtekens en spaties/punten aan begin en eind.
    - Vangt gereserveerde Windows-namen en lege resultaten af.

    :param naam: ruwe waarde (mag elk type zijn; wordt naar str omgezet).
    :returns: veilige bestandsnaam zonder extensie, nooit leeg.
    """
    tekst = "" if naam is None else str(naam)

    # Ongeldige tekens en stuurtekens vervangen.
    schoon = "".join(
        VERVANGTEKEN if (teken in ONGELDIGE_TEKENS or ord(teken) < 32) else teken
        for teken in tekst
    )

    # Spaties en punten aan de randen zijn op Windows problematisch.
    schoon = schoon.strip(" .")

    # Lengte begrenzen (attribuutwaarden kunnen onverwacht lang zijn).
    schoon = begrens_naam(schoon[:MAX_NAAM_LENGTE])

    if not schoon:
        return NAAM_BIJ_LEEG
    return _ontwijk_gereserveerde_naam(schoon)


def _ontwijk_gereserveerde_naam(naam):
    """Pas een naam aan die Windows als apparaatnaam leest.

    Windows kijkt naar het deel voor de eerste punt: ook ``CON.txt`` en
    ``nul.tar.gz`` zijn gereserveerd. Achter dat deel komt een
    onderstrepingsteken: ``CON_`` en ``CON_.txt``.
    """
    stam, punt, rest = naam.partition(".")
    if stam.rstrip(" ").upper() in GERESERVEERDE_NAMEN:
        return stam.rstrip(" ") + VERVANGTEKEN + punt + rest
    return naam


def begrens_naam(naam, max_bytes=MAX_NAAM_BYTES):
    """Kort een naam in tot hij in ``max_bytes`` bytes (UTF-8) past.

    Er wordt op hele tekens afgekapt, nooit midden in een teken. Spaties en
    punten die daardoor aan het eind komen te staan, vervallen.
    """
    if len(naam.encode("utf-8")) <= max_bytes:
        return naam
    ingekort = naam.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")
    return ingekort.rstrip(" .")


def _sleutel(naam):
    """Vergelijkingssleutel voor bestandsnamen.

    Hoofdletterongevoelig (Windows, macOS) en ongevoelig voor de manier
    waarop letters met accenten zijn opgebouwd (macOS): ``é`` als één teken
    en als ``e`` met een los accent zijn op schijf dezelfde naam.
    """
    return unicodedata.normalize("NFC", naam).casefold()


def maak_unieke_namen(namen):
    """Maak een lijst bestandsnamen uniek met volgnummers.

    De namen worden eerst ingekort tot de toegestane lengte
    (:data:`MAX_NAAM_BYTES`); pas daarna wordt vergeleken. Zo blijven namen
    die alleen aan het eind verschillen ook na het inkorten uit elkaar.

    Komt een naam vaker voor (zie :func:`_sleutel`), dan krijgen ALLE
    exemplaren een volgnummer: ``naam-1``, ``naam-2``, enzovoort. Een naam
    die maar één keer voorkomt, blijft ongewijzigd. Het volgnummer telt mee
    in de lengte: de naam wordt zo nodig verder ingekort.

    :param namen: lijst met (al opgeschoonde) bestandsnamen zonder extensie.
    :returns: lijst met unieke namen, in dezelfde volgorde als de invoer.
    """
    namen = [begrens_naam(naam) or NAAM_BIJ_LEEG for naam in namen]
    telling = {}
    for naam in namen:
        telling[_sleutel(naam)] = telling.get(_sleutel(naam), 0) + 1

    # Namen die al uniek zijn, zijn bezet; een volgnummer mag daar niet op botsen.
    bezet = {_sleutel(naam) for naam in namen if telling[_sleutel(naam)] == 1}
    laatste_nummer = {}
    uniek = []
    for naam in namen:
        sleutel = _sleutel(naam)
        if telling[sleutel] == 1:
            uniek.append(naam)
            continue
        nummer = laatste_nummer.get(sleutel, 0)
        while True:
            nummer += 1
            achtervoegsel = f"-{nummer}"
            kandidaat = begrens_naam(naam, MAX_NAAM_BYTES - len(achtervoegsel)) + achtervoegsel
            if _sleutel(kandidaat) not in bezet:
                break
        laatste_nummer[sleutel] = nummer
        bezet.add(_sleutel(kandidaat))
        uniek.append(kandidaat)
    return uniek


def maak_namen_met_tweede_veld(paren):
    """Bepaal unieke bestandsnamen voor (hoofdwaarde, tweede waarde)-paren.

    Regels:

    1. Komt een hoofdwaarde maar één keer voor, dan is de bestandsnaam
       de hoofdwaarde: ``Amsterdam``.
    2. Komt een hoofdwaarde vaker voor en is er een tweede waarde, dan komt
       die tussen haakjes erachter: ``Zevenhuizen (Groningen)``.
    3. Is de combinatie dan nog niet uniek, of ontbreekt de tweede waarde,
       dan volgen volgnummers: ``Zevenhuizen (Groningen)-1`` en ``...-2``.

    :param paren: lijst van tuples ``(hoofdwaarde, tweede_waarde)``;
        ``tweede_waarde`` mag ``None`` of leeg zijn.
    :returns: lijst met unieke, opgeschoonde bestandsnamen (zonder
        extensie), in dezelfde volgorde als de invoer.
    """
    hoofdnamen = [sanitize_bestandsnaam(hoofd) for hoofd, _ in paren]
    telling = {}
    for naam in hoofdnamen:
        telling[_sleutel(naam)] = telling.get(_sleutel(naam), 0) + 1

    basisnamen = []
    for (_hoofd, tweede), hoofdnaam in zip(paren, hoofdnamen):
        heeft_tweede = tweede is not None and str(tweede).strip() != ""
        if telling[_sleutel(hoofdnaam)] > 1 and heeft_tweede:
            basisnamen.append(f"{hoofdnaam} ({sanitize_bestandsnaam(tweede)})")
        else:
            basisnamen.append(hoofdnaam)

    return maak_unieke_namen(basisnamen)


def hoofdwaarden_met_duplicaten(waarden):
    """Geef de waarden terug die als bestandsnaam vaker dan één keer voorkomen.

    Wordt door de dialoog gebruikt om te bepalen of een tweede
    onderscheidend veld zinvol is. De vergelijking is gelijk aan die van de
    naamgeving: na opschonen en hoofdletterongevoelig.

    :param waarden: iterabel met hoofdwaarden.
    :returns: gesorteerde lijst met de (opgeschoonde) namen die dubbel
        voorkomen, in de schrijfwijze van het eerste exemplaar.
    """
    telling = {}
    eerste_schrijfwijze = {}
    for waarde in waarden:
        naam = sanitize_bestandsnaam(waarde)
        sleutel = _sleutel(naam)
        telling[sleutel] = telling.get(sleutel, 0) + 1
        eerste_schrijfwijze.setdefault(sleutel, naam)
    return sorted(
        eerste_schrijfwijze[sleutel] for sleutel, aantal in telling.items() if aantal > 1
    )
