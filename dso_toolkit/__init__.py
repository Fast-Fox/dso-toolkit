# -*- coding: utf-8 -*-
"""
DSO toolkit - QGIS-plugin met hulpmiddelen rond het Digitaal Stelsel
Omgevingswet (DSO).

Dit bestand bevat uitsluitend de classFactory die QGIS aanroept bij het
laden van de plugin.
"""


def classFactory(iface):
    """Startpunt van de plugin; wordt door QGIS aangeroepen.

    :param iface: QgisInterface-instantie van de draaiende QGIS-applicatie.
    :returns: het hoofdobject van de plugin.
    """
    from .plugin_main import DSOToolkitPlugin
    return DSOToolkitPlugin(iface)
