# -*- coding: utf-8 -*-
"""
Functie "Verzoeken converteren" van de DSO toolkit.

Zet een export van de DSO Verzoekenmonitor (JSON) om naar GIS-lagen met
genormaliseerde en gecategoriseerde attributen.

- ``dialoog``: het dialoogvenster en het wegschrijven naar QGIS-lagen.
- ``dso_data_processing``: groeperen en normaliseren van de verzoeken
  (zonder QGIS-afhankelijkheden).
- ``activiteit_categorisatie``: classificatie op basis van de CSV-bestanden
  in de map ``categorisatie``.
- ``layer_styling``: de weergavestijlen van de lagen.
"""
