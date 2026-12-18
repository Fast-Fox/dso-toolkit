# -*- coding: utf-8 -*-
"""
Tests voor de pluginklasse: het laden en uitschakelen van de DSO toolkit en
het openen van de vensters van beide functies.

QGIS zelf draait hier niet; een nagebootste interface (:class:`NepInterface`)
onthoudt welke menu-items en knoppen de plugin aanmeldt.

Uitvoeren vanuit de hoofdmap van de repository:

    QT_QPA_PLATFORM=offscreen python3 -m unittest discover -s tests -v
"""
import configparser
import importlib
import os
import unittest

import qgis_start

from qgis.PyQt.QtWidgets import QDialog, QMainWindow

import dso_toolkit
from dso_toolkit import plugin_main

PLUGINMAP = os.path.dirname(dso_toolkit.__file__)


class NepInterface:
    """Bootst het deel van QgisInterface na dat de plugin gebruikt."""

    def __init__(self):
        self.venster = QMainWindow()
        self.menu = []       # (menunaam, actie)
        self.werkbalk = []   # actie

    def mainWindow(self):
        return self.venster

    def addPluginToMenu(self, naam, actie):
        self.menu.append((naam, actie))

    def addToolBarIcon(self, actie):
        self.werkbalk.append(actie)

    def removePluginMenu(self, naam, actie):
        self.menu.remove((naam, actie))

    def removeToolBarIcon(self, actie):
        self.werkbalk.remove(actie)


class PluginTest(unittest.TestCase):
    def setUp(self):
        self.iface = NepInterface()
        self.plugin = dso_toolkit.classFactory(self.iface)
        self.plugin.initGui()
        # Een modaal venster zou de test laten wachten op een gebruiker.
        self._echte_exec = QDialog.exec
        self.modaal_geopend = []
        QDialog.exec = lambda dialoog: self.modaal_geopend.append(dialoog)

    def tearDown(self):
        QDialog.exec = self._echte_exec
        self.plugin.unload()

    def test_twee_functies_in_menu_en_op_werkbalk(self):
        self.assertEqual(
            [(naam, actie.text()) for naam, actie in self.iface.menu],
            [("DSO toolkit", "Verzoeken converteren..."),
             ("DSO toolkit", "Locatiefilter exporteren...")],
        )
        self.assertEqual(len(self.iface.werkbalk), 2)

    def test_elke_knop_heeft_een_eigen_icoon(self):
        for actie in self.iface.werkbalk:
            self.assertFalse(actie.icon().isNull(), actie.text())
        eerste, tweede = (a.icon().pixmap(32, 32).toImage() for a in self.iface.werkbalk)
        self.assertNotEqual(eerste, tweede)

    def test_verzoeken_converteren_opent_het_conversievenster(self):
        self.iface.werkbalk[0].trigger()
        self.assertEqual(len(self.modaal_geopend), 1)
        self.assertEqual(
            self.modaal_geopend[0].windowTitle(), "DSO toolkit - Verzoeken converteren"
        )

    def test_locatiefilter_exporteren_opent_het_exportvenster(self):
        self.iface.werkbalk[1].trigger()
        dialoog = self.plugin.dialogen["geometrie_export"]
        self.assertTrue(dialoog.isVisible())
        self.assertEqual(dialoog.windowTitle(), "DSO toolkit - Locatiefilter exporteren")
        self.assertEqual(self.modaal_geopend, [])

    def test_exportvenster_wordt_hergebruikt(self):
        self.iface.werkbalk[1].trigger()
        eerste = self.plugin.dialogen["geometrie_export"]
        self.iface.werkbalk[1].trigger()
        self.assertIs(self.plugin.dialogen["geometrie_export"], eerste)

    def test_uitschakelen_ruimt_alles_op(self):
        self.iface.werkbalk[1].trigger()
        dialoog = self.plugin.dialogen["geometrie_export"]
        self.plugin.unload()
        self.assertEqual(self.iface.menu, [])
        self.assertEqual(self.iface.werkbalk, [])
        self.assertFalse(dialoog.isVisible())

    def test_uitschakelen_en_opnieuw_laden_met_een_open_exportvenster(self):
        """Na uitschakelen mag het oude venster niet meer reageren op het
        project, en een opnieuw geladen plugin moet gewoon werken."""
        from qgis.core import QgsProject, QgsVectorLayer
        self.iface.werkbalk[1].trigger()
        oud_venster = self.plugin.dialogen["geometrie_export"]
        self.plugin.unload()
        self.assertFalse(oud_venster.isVisible())

        # Wijzigingen in het project na het uitschakelen geven geen fout.
        laag = QgsVectorLayer("Polygon?crs=EPSG:28992&field=naam:string", "na_uitschakelen", "memory")
        QgsProject.instance().addMapLayer(laag)
        QgsProject.instance().removeMapLayer(laag.id())

        self.plugin = dso_toolkit.classFactory(self.iface)
        self.plugin.initGui()
        self.assertEqual(len(self.iface.werkbalk), 2)
        self.iface.werkbalk[1].trigger()
        nieuw_venster = self.plugin.dialogen["geometrie_export"]
        self.assertIsNot(nieuw_venster, oud_venster)
        self.assertTrue(nieuw_venster.isVisible())

    def test_elke_functie_verwijst_naar_een_bestaande_klasse(self):
        for functie in plugin_main.FUNCTIES:
            module = importlib.import_module(functie.module, package="dso_toolkit")
            self.assertTrue(hasattr(module, functie.klasse), functie.sleutel)
            self.assertTrue(os.path.isfile(os.path.join(PLUGINMAP, functie.icoon)), functie.icoon)


class MetadataTest(unittest.TestCase):
    """QGIS leest metadata.txt met configparser; een fout daarin maakt de
    plugin onbruikbaar ("Fout bij inlezen metadata")."""

    def setUp(self):
        self.metadata = configparser.ConfigParser()
        self.metadata.read(os.path.join(PLUGINMAP, "metadata.txt"), encoding="utf-8")

    def test_verplichte_velden(self):
        algemeen = self.metadata["general"]
        for veld in ("name", "description", "version", "qgisMinimumVersion", "author", "email"):
            self.assertTrue(algemeen.get(veld), veld)
        self.assertEqual(algemeen["name"], plugin_main.PLUGIN_NAAM)

    def test_icoon_bestaat(self):
        self.assertTrue(os.path.isfile(os.path.join(PLUGINMAP, self.metadata["general"]["icon"])))

    def test_changelog_begint_met_de_huidige_versie(self):
        algemeen = self.metadata["general"]
        self.assertTrue(algemeen["changelog"].startswith(algemeen["version"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
