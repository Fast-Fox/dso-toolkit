# -*- coding: utf-8 -*-
"""
Functie "Locatiefilter exporteren" van de DSO toolkit.

Exporteert een polygoonlaag als GeoJSON-locatiefilter voor TAM gerelateerd
verzoeken 2.0 (de Verzoekenmonitor van het DSO).

- ``dialoog``: het dialoogvenster. Alleen schermcode.
- ``exporteren``: de drie exportmodi (samenvoegen, splitsen, knippen).
- ``geojson_schrijver``: geometrie herstellen, omrekenen en wegschrijven.
- ``naamgeving``: bestandsnamen opschonen en uniek maken (pure Python).
"""
