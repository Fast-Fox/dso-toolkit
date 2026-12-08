# -*- coding: utf-8 -*-
"""
Start QGIS één keer voor alle tests en zet de repositorymap op het zoekpad,
zodat ``import dso_toolkit`` werkt.

Elke testmodule importeert dit bestand als eerste. Python laadt een module
maar één keer, dus er ontstaat één QgsApplication, hoeveel testmodules er
ook zijn.
"""

import os
import sys

from qgis.core import QgsApplication

#: Hoofdmap van de repository (de map waarin ``dso_toolkit`` staat).
REPOSITORYMAP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
#: Met DSO_TOOLKIT_MAP test je een andere kopie, bijvoorbeeld een uitgepakte zip.
PLUGIN_OUDERMAP = os.environ.get("DSO_TOOLKIT_MAP", REPOSITORYMAP)
sys.path.insert(0, PLUGIN_OUDERMAP)

#: Map met voorbeeldgegevens voor de tests.
GEGEVENSMAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gegevens")

APP = QgsApplication([], True)
APP.initQgis()
