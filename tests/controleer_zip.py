# -*- coding: utf-8 -*-
"""
Bouwt het installeerbare zip-bestand van de plugin en controleert het.

QGIS installeert een zip alleen als de pluginmap de enige map op het hoogste
niveau is en daarin ``metadata.txt`` en ``__init__.py`` staan. Dit script
bouwt de zip op dezelfde manier als de workflow ``plugin-zip.yml`` en
controleert die eisen, plus dat alle Python-bestanden geldig zijn.

Uitvoeren vanuit de hoofdmap van de repository:

    python3 tests/controleer_zip.py [doelmap]

Zonder doelmap komt de zip in een tijdelijke map.
"""
import ast
import configparser
import os
import sys
import tempfile
import zipfile

REPOSITORYMAP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGINMAP = "dso_toolkit"


def bouw_zip(doelmap):
    """Maak ``<pluginmap>_<versie>.zip`` in ``doelmap`` en geef het pad terug."""
    metadata = configparser.ConfigParser()
    metadata.read(os.path.join(REPOSITORYMAP, PLUGINMAP, "metadata.txt"), encoding="utf-8")
    versie = metadata["general"]["version"]
    pad = os.path.join(doelmap, f"{PLUGINMAP}_{versie}.zip")
    with zipfile.ZipFile(pad, "w", zipfile.ZIP_DEFLATED) as z:
        for map_, mappen, bestanden in os.walk(os.path.join(REPOSITORYMAP, PLUGINMAP)):
            mappen[:] = sorted(m for m in mappen if m != "__pycache__")
            for naam in sorted(bestanden):
                if naam.endswith(".pyc"):
                    continue
                volledig = os.path.join(map_, naam)
                z.write(volledig, os.path.relpath(volledig, REPOSITORYMAP))
    return pad, versie


def controleer_zip(pad, versie):
    """Geef een lijst met gevonden problemen; leeg als de zip in orde is."""
    problemen = []
    with zipfile.ZipFile(pad) as z:
        namen = z.namelist()
        hoofdmappen = {naam.split("/")[0] for naam in namen}
        if hoofdmappen != {PLUGINMAP}:
            problemen.append(f"hoofdmappen zijn {sorted(hoofdmappen)}, verwacht alleen {PLUGINMAP}")
        for verplicht in ("metadata.txt", "__init__.py", "LICENSE"):
            if f"{PLUGINMAP}/{verplicht}" not in namen:
                problemen.append(f"{verplicht} ontbreekt")
        metadata = configparser.ConfigParser()
        metadata.read_string(z.read(f"{PLUGINMAP}/metadata.txt").decode("utf-8"))
        algemeen = metadata["general"]
        if algemeen["version"] != versie:
            problemen.append("versie in de zip wijkt af")
        if not algemeen["changelog"].startswith(versie):
            problemen.append("de changelog begint niet met de huidige versie")
        if f"{PLUGINMAP}/{algemeen['icon']}" not in namen:
            problemen.append("het icoon uit metadata.txt ontbreekt")
        for naam in namen:
            if naam.endswith(".py"):
                try:
                    ast.parse(z.read(naam).decode("utf-8"))
                except SyntaxError as fout:
                    problemen.append(f"{naam}: {fout}")
            if "__pycache__" in naam or naam.startswith("tests/"):
                problemen.append(f"{naam} hoort niet in de zip")
    return problemen


if __name__ == "__main__":
    doel = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp(prefix="dso_toolkit_zip_")
    zip_pad, zip_versie = bouw_zip(doel)
    gevonden = controleer_zip(zip_pad, zip_versie)
    for probleem in gevonden:
        print("FOUT:", probleem)
    print(f"{zip_pad}: {'niet in orde' if gevonden else 'in orde'} (versie {zip_versie})")
    sys.exit(1 if gevonden else 0)
