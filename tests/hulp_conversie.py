# -*- coding: utf-8 -*-
"""
Hulpfuncties voor de tests van de verzoekenconversie.

De conversie wordt aangestuurd zoals een gebruiker dat doet: via het
dialoogvenster. Meldingsvensters worden opgevangen, zodat de test zonder
beeldscherm kan draaien.
"""

import os

from qgis.core import QgsVectorLayer
from qgis.PyQt.QtWidgets import QMessageBox


def voer_conversie_uit(dialoogklasse, invoerbestanden, uitvoerpad,
                       bestandsformaat="GeoPackage", detailtabellen=True,
                       activiteitenlaag=True):
    """Draai de conversie via het dialoogvenster.

    :returns: lijst ``(soort, titel, tekst)`` van de getoonde meldingen.
    """
    meldingen = []
    origineel = {}
    for soort in ("information", "warning", "critical"):
        origineel[soort] = getattr(QMessageBox, soort)
        setattr(QMessageBox, soort, staticmethod(
            lambda ouder, titel, tekst, *a, _soort=soort, **k:
                meldingen.append((_soort, titel, tekst))
        ))
    try:
        dialoog = dialoogklasse(None)
        dialoog.input_files = list(invoerbestanden)
        dialoog.file_type_combo.setCurrentText(bestandsformaat)
        dialoog.crs_combo.setCurrentIndex(3)  # EPSG:28992
        dialoog.output_file_edit.setText(uitvoerpad)
        dialoog.detail_tables_checkbox.setChecked(detailtabellen)
        dialoog.activiteiten_layer_checkbox.setChecked(activiteitenlaag)
        dialoog.run_conversion()
    finally:
        for soort, functie in origineel.items():
            setattr(QMessageBox, soort, functie)
    return meldingen


def vat_geopackage_samen(pad):
    """Beschrijf de inhoud van een GeoPackage als vergelijkbare structuur:
    per laag de veldnamen en alle rijen (attributen en afgeronde geometrie)."""
    samenvatting = {}
    basis = QgsVectorLayer(pad, "basis", "ogr")
    namen = sorted(
        deel.split("!!::!!")[1] for deel in basis.dataProvider().subLayers()
    )
    for naam in namen:
        laag = QgsVectorLayer(f"{pad}|layername={naam}", naam, "ogr")
        velden = [veld.name() for veld in laag.fields() if veld.name() != "fid"]
        rijen = []
        for feature in laag.getFeatures():
            waarden = []
            for veld in velden:
                waarde = feature[veld]
                waarden.append("" if waarde is None else str(
                    waarde.toString("yyyy-MM-dd HH:mm:ss") if hasattr(waarde, "toString") else waarde
                ))
            geometrie = feature.geometry()
            wkt = "" if geometrie.isNull() else geometrie.asWkt(2)
            rijen.append((tuple(waarden), wkt))
        samenvatting[naam] = {"crs": laag.crs().authid(), "velden": velden, "rijen": sorted(rijen)}
    return samenvatting


def stijlbestanden_naast(pad):
    """Namen van de .qml-bestanden die naast het uitvoerbestand staan."""
    map_ = os.path.dirname(pad)
    return sorted(naam for naam in os.listdir(map_) if naam.endswith(".qml"))
