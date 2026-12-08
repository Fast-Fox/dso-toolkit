# -*- coding: utf-8 -*-
"""
DSO toolkit - pluginklasse.

Meldt de functies van de toolkit aan in QGIS: elk een eigen item in het menu
Plug-ins > DSO toolkit en een eigen knop op de werkbalk. De functies zelf
staan elk in een eigen map:

- ``verzoeken_conversie``: export van de Verzoekenmonitor omzetten naar
  GIS-lagen.
- ``geometrie_export``: een polygoonlaag exporteren als GeoJSON-locatiefilter.

Een nieuwe functie toevoegen: maak een map met een dialoogvenster en zet een
regel in :data:`FUNCTIES`. De module van een functie wordt pas geladen als
de gebruiker de functie opent, zodat QGIS er bij het opstarten niet op
hoeft te wachten.
"""

import importlib
import os
from collections import namedtuple

from qgis.PyQt.QtGui import QIcon

# QAction staat in Qt6 in QtGui en in Qt5 in QtWidgets.
try:
    from qgis.PyQt.QtWidgets import QAction
except ImportError:
    from qgis.PyQt.QtGui import QAction

#: Naam van de plugin en van het submenu onder Plug-ins.
PLUGIN_NAAM = "DSO toolkit"

PLUGIN_MAP = os.path.dirname(__file__)

#: Beschrijving van één functie van de toolkit.
#:
#: - ``sleutel``: korte interne naam.
#: - ``titel``: tekst van het menu-item en de knopinfo.
#: - ``icoon``: pad van het icoon, ten opzichte van de pluginmap.
#: - ``module``: module met het dialoogvenster, ten opzichte van dit pakket.
#: - ``klasse``: naam van de dialoogklasse in die module.
#: - ``modaal``: ``True`` als het venster QGIS blokkeert tot het gesloten is.
#: - ``met_iface``: ``True`` als de klasse de QgisInterface verwacht,
#:   ``False`` als ze het hoofdvenster als ouder verwacht.
Functie = namedtuple(
    "Functie", "sleutel titel icoon module klasse modaal met_iface"
)

FUNCTIES = (
    Functie(
        sleutel="verzoeken_conversie",
        titel="Verzoeken converteren...",
        icoon="icon.png",
        module=".verzoeken_conversie.dialoog",
        klasse="DSOVerzoekenConversieDialog",
        modaal=True,
        met_iface=True,
    ),
    Functie(
        sleutel="geometrie_export",
        titel="Locatiefilter exporteren...",
        icoon=os.path.join("geometrie_export", "icoon.svg"),
        module=".geometrie_export.dialoog",
        klasse="ExportDialoog",
        modaal=False,
        met_iface=False,
    ),
)


class DSOToolkitPlugin:
    """Registreert de functies van de toolkit in QGIS en opent hun vensters."""

    def __init__(self, iface):
        """:param iface: QgisInterface van de draaiende applicatie."""
        self.iface = iface
        self.acties = []     # QAction per functie, in de volgorde van FUNCTIES
        self.dialogen = {}   # sleutel -> geopend dialoogvenster

    def initGui(self):
        """Menu-items en werkbalkknoppen toevoegen (aangeroepen door QGIS)."""
        for functie in FUNCTIES:
            actie = QAction(
                self._laad_icoon(functie.icoon), functie.titel, self.iface.mainWindow()
            )
            actie.setObjectName(f"dso_toolkit_{functie.sleutel}")
            # De standaardwaarde bindt de functie van deze ronde aan de actie.
            actie.triggered.connect(
                lambda _aangevinkt=False, f=functie: self.open_functie(f)
            )
            self.iface.addPluginToMenu(PLUGIN_NAAM, actie)
            self.iface.addToolBarIcon(actie)
            self.acties.append(actie)

    def unload(self):
        """Menu-items en werkbalkknoppen opruimen (aangeroepen door QGIS)."""
        for actie in self.acties:
            self.iface.removePluginMenu(PLUGIN_NAAM, actie)
            self.iface.removeToolBarIcon(actie)
        self.acties = []
        for dialoog in self.dialogen.values():
            dialoog.close()
        self.dialogen = {}

    @staticmethod
    def _laad_icoon(relatief_pad):
        """Laad een icoon; een leeg icoon als het bestand ontbreekt."""
        pad = os.path.join(PLUGIN_MAP, relatief_pad)
        return QIcon(pad) if os.path.isfile(pad) else QIcon()

    def _maak_dialoog(self, functie):
        """Laad de module van een functie en maak het dialoogvenster."""
        module = importlib.import_module(functie.module, package=__package__)
        klasse = getattr(module, functie.klasse)
        return klasse(self.iface if functie.met_iface else self.iface.mainWindow())

    def open_functie(self, functie):
        """Open het venster van een functie.

        Een modaal venster wordt elke keer opnieuw gemaakt en blokkeert QGIS
        tot het gesloten is. Een niet-modaal venster wordt één keer gemaakt en
        daarna naar voren gehaald, zodat de gebruiker ernaast in de kaart kan
        werken.

        :param functie: een regel uit :data:`FUNCTIES`.
        """
        if functie.modaal:
            dialoog = self._maak_dialoog(functie)
            self.dialogen[functie.sleutel] = dialoog
            # exec() bestaat in Qt5 en Qt6; exec_() is in Qt6 verdwenen.
            dialoog.exec()
            return

        dialoog = self.dialogen.get(functie.sleutel)
        if dialoog is None:
            dialoog = self._maak_dialoog(functie)
            self.dialogen[functie.sleutel] = dialoog
        dialoog.show()
        dialoog.raise_()
        dialoog.activateWindow()
