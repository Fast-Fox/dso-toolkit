# -*- coding: utf-8 -*-
"""
Uitvoerbestanden veilig vervangen.

De conversie schrijft nooit rechtstreeks naar het doel. De werkwijze is:

1. Vooraf bepalen welke bestanden gemaakt kunnen worden
   (:func:`hoofdbestanden`, :func:`nevenbestanden`) en welke daarvan al
   bestaan, zodat de gebruiker één keer om toestemming gevraagd kan worden.
2. Alles schrijven in een tijdelijke map naast het doel
   (:class:`TijdelijkeUitvoer`). Naast het doel, omdat verplaatsen binnen
   één schijf een hernoeming is en geen kopie.
3. Het resultaat controleren (:func:`controleer_aantallen`).
4. Pas daarna de bestanden op hun plek zetten (:meth:`TijdelijkeUitvoer.publiceer`).

Gaat er in stap 2 of 3 iets mis, dan wordt de tijdelijke map opgeruimd en
is er aan de bestaande uitvoer niets veranderd.

Een GeoPackage is één bestand en wordt dus in één keer vervangen. Shapefile,
GeoJSON en GML bestaan uit meerdere bestanden; die worden één voor één
vervangen. Mislukt dat halverwege, dan blijft de tijdelijke map staan en
noemt de foutmelding welke bestanden al vervangen zijn.

Deze module gebruikt geen QGIS-klassen. Het tellen van objecten gaat via
GDAL/OGR, dat een bestand na het lezen direct weer vrijgeeft.
"""

import gc
import os
import shutil
import tempfile
import time
import warnings

#: Bestanden die bij een hoofdbestand horen, per extensie. Bij een Shapefile
#: en GML vervangt de eerste extensie die van het hoofdbestand; bij een
#: GeoPackage wordt het achtervoegsel erachter geplakt.
_NEVEN_VERVANG = {
    ".shp": (".shx", ".dbf", ".prj", ".cpg", ".qix", ".qmd", ".sbn", ".sbx"),
    ".gml": (".xsd", ".gfs"),
}
_NEVEN_ERACHTER = {
    ".gpkg": ("-wal", "-shm", "-journal"),
}

#: Hoe vaak en met welke pauze (seconden) het vervangen opnieuw wordt
#: geprobeerd als het doelbestand nog in gebruik is. Onder Windows geeft QGIS
#: een bestand soms pas even na het sluiten van de laag vrij.
POGINGEN_VERVANGEN = 12
PAUZE_VERVANGEN = 0.25

VOORVOEGSEL_TIJDELIJKE_MAP = "dso_toolkit_tijdelijk_"


class UitvoerFout(RuntimeError):
    """De uitvoer kon niet worden geschreven, gecontroleerd of vervangen.

    De tekst is bedoeld voor de gebruiker."""


def hoofdbestanden(uitvoerpad, extensie, een_bestand):
    """Geef de gegevensbestanden die de conversie kan maken.

    :param uitvoerpad: het pad dat de gebruiker heeft opgegeven.
    :param extensie: extensie van het gekozen formaat, met punt (``.gpkg``).
    :param een_bestand: ``True`` als alle lagen in één bestand komen
        (GeoPackage); anders komt er een bestand voor vlakken en een voor
        punten.
    """
    if een_bestand:
        return [uitvoerpad if uitvoerpad.lower().endswith(extensie) else uitvoerpad + extensie]
    basis = os.path.splitext(uitvoerpad)[0]
    return [f"{basis}_vlakken{extensie}", f"{basis}_punten{extensie}"]


def nevenbestanden(pad):
    """Geef de bestanden die bij een hoofdbestand kunnen horen (zonder het
    hoofdbestand zelf), ook als ze nu niet bestaan."""
    basis, extensie = os.path.splitext(pad)
    extensie = extensie.lower()
    return ([basis + neven for neven in _NEVEN_VERVANG.get(extensie, ())]
            + [pad + neven for neven in _NEVEN_ERACHTER.get(extensie, ())])


def bestaande(paden):
    """De paden uit de lijst die nu bestaan, in dezelfde volgorde."""
    return [pad for pad in paden if os.path.exists(pad)]


def zelfde_bestand(pad_a, pad_b):
    """Vergelijk twee paden zoals het besturingssysteem dat doet
    (hoofdletterongevoelig onder Windows, relatieve paden uitgeschreven)."""
    def norm(pad):
        return os.path.normcase(os.path.abspath(pad))
    return norm(pad_a) == norm(pad_b)


def tel_objecten(pad, laagnaam=None):
    """Tel de objecten in een laag van een geschreven bestand.

    :param laagnaam: naam van de laag in het bestand; ``None`` voor de eerste
        (en bij GeoJSON, Shapefile en GML enige) laag.
    :raises UitvoerFout: als het bestand of de laag niet te openen is.
    """
    from osgeo import ogr  # pas hier, zodat de module zonder GDAL te importeren is

    with warnings.catch_warnings():
        # GDAL waarschuwt dat de keuze voor uitzonderingen niet is vastgelegd.
        # Die keuze geldt voor heel QGIS en hoort niet bij deze plugin.
        warnings.simplefilter("ignore", FutureWarning)
        try:
            bron = ogr.Open(pad)
        except RuntimeError:  # als elders uitzonderingen zijn ingeschakeld
            bron = None
    if bron is None:
        raise UitvoerFout(f"Het geschreven bestand is niet te openen: {os.path.basename(pad)}")
    try:
        laag = bron.GetLayerByName(laagnaam) if laagnaam else bron.GetLayer(0)
        if laag is None:
            raise UitvoerFout(
                f"De laag {laagnaam or '(eerste laag)'} ontbreekt in {os.path.basename(pad)}"
            )
        return laag.GetFeatureCount()
    finally:
        bron = None  # sluit het bestand


def controleer_aantallen(verwacht):
    """Vergelijk het aantal objecten per laag met wat er geschreven had
    moeten worden.

    :param verwacht: lijst ``(pad, laagnaam of None, aantal)``.
    :raises UitvoerFout: met alle afwijkingen.
    """
    afwijkingen = []
    for pad, laagnaam, aantal in verwacht:
        geteld = tel_objecten(pad, laagnaam)
        if geteld != aantal:
            naam = laagnaam or os.path.basename(pad)
            afwijkingen.append(f"{naam}: {geteld} geschreven, {aantal} verwacht")
    if afwijkingen:
        raise UitvoerFout(
            "De geschreven uitvoer is onvolledig en is daarom niet in gebruik genomen:\n"
            + "\n".join(afwijkingen)
        )


class TijdelijkeUitvoer:
    """Tijdelijke map naast het doel, waarin de uitvoer eerst wordt gemaakt.

    Gebruik als contextmanager. Bij het verlaten wordt de map opgeruimd,
    behalve als het op zijn plek zetten halverwege is mislukt: dan staat de
    nieuwe uitvoer er nog in en noemt de foutmelding de map.
    """

    def __init__(self, doelmap):
        """:param doelmap: bestaande map waarin de uitvoer moet komen."""
        self.doelmap = doelmap
        self.map = None
        self._bewaren = False

    def __enter__(self):
        try:
            self.map = tempfile.mkdtemp(prefix=VOORVOEGSEL_TIJDELIJKE_MAP, dir=self.doelmap)
        except OSError as fout:
            raise UitvoerFout(f"In de map {self.doelmap} kan niet worden geschreven: {fout}")
        return self

    def __exit__(self, soort, waarde, spoor):
        if not self._bewaren:
            self.ruim_op()
        return False

    def pad(self, bestandsnaam):
        """Pad van een bestand in de tijdelijke map."""
        return os.path.join(self.map, bestandsnaam)

    def ruim_op(self):
        """Verwijder de tijdelijke map met alles erin.

        Lukt dat niet meteen, bijvoorbeeld omdat een schrijver zijn bestand
        nog niet heeft losgelaten, dan worden losse objecten eerst opgeruimd
        en volgt een tweede poging."""
        if not (self.map and os.path.isdir(self.map)):
            return
        shutil.rmtree(self.map, ignore_errors=True)
        if os.path.isdir(self.map):
            gc.collect()
            shutil.rmtree(self.map, ignore_errors=True)

    @staticmethod
    def _vervang(bron, doel, tussendoor=None):
        """Zet één bestand op zijn plek; probeer het opnieuw zolang het doel
        in gebruik is."""
        for poging in range(POGINGEN_VERVANGEN):
            try:
                os.replace(bron, doel)
                return
            except PermissionError:
                if poging == POGINGEN_VERVANGEN - 1:
                    raise
                if tussendoor is not None:
                    tussendoor()
                time.sleep(PAUZE_VERVANGEN)

    def publiceer(self, verouderd=(), tussendoor=None):
        """Zet alle bestanden uit de tijdelijke map in de doelmap.

        :param verouderd: bestaande bestanden van een eerdere conversie. Wat
            daarvan niet opnieuw is geschreven, wordt verwijderd, zodat er
            geen bestanden van twee conversies door elkaar staan.
        :param tussendoor: optionele functie die tussen twee pogingen wordt
            aangeroepen als een bestand nog in gebruik is. Het venster
            gebruikt dit om QGIS de kans te geven gesloten lagen los te laten.
        :returns: lijst met de paden van de geplaatste bestanden.
        :raises UitvoerFout: als een bestand niet te vervangen is. De
            tijdelijke map blijft dan staan.
        """
        geplaatst = []
        for naam in sorted(os.listdir(self.map)):
            doel = os.path.join(self.doelmap, naam)
            try:
                self._vervang(self.pad(naam), doel, tussendoor)
            except OSError as fout:
                self._bewaren = True
                al_vervangen = (
                    "\nAl vervangen: " + ", ".join(os.path.basename(p) for p in geplaatst)
                    if geplaatst else "\nEr is nog niets vervangen."
                )
                raise UitvoerFout(
                    f"{naam} kan niet worden vervangen ({fout.strerror or fout}). "
                    "Is het bestand geopend in QGIS of een ander programma?"
                    f"{al_vervangen}\nDe nieuwe uitvoer staat in de map:\n{self.map}"
                )
            geplaatst.append(doel)

        for pad in verouderd:
            if os.path.exists(pad) and not any(zelfde_bestand(pad, nieuw) for nieuw in geplaatst):
                try:
                    os.remove(pad)
                except OSError:
                    pass  # een achtergebleven oud bestand is geen reden om te falen
        return geplaatst
