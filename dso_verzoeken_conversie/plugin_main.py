# -*- coding: utf-8 -*-
"""
DSO Verzoeken conversie - QGIS plugin
======================================

Converteert een DSO Verzoekenmonitor export (STAM4/STAM5/...) naar:
  - een polygonenlaag "Verzoeken_vlakken" (een feature per verzoeknummer,
    met genormaliseerde/afgeleide attributen voor visualisatie),
  - een puntenlaag "Verzoeken_punten" voor de (zeldzame) verzoeken zonder
    polygoongeometrie,
  - optioneel (alleen GeoPackage) twee detailtabellen:
    "Proces_historie" (een rij per indiening/aanvulling/intrekking) en
    "Activiteiten" (een rij per activiteit per indiening).

Alle zware verwerking (groeperen, normaliseren, categoriseren, geometrie
samenvoegen) gebeurt in dso_data_processing.py, dat geen QGIS-afhankelijkheden
heeft en los getest kan worden.

Architectuurkeuzes voor schaalbaarheid (1M+ features):
  - Geen geheugenlaag als tussenopslag: features worden direct in blokken
    van GPKG_CHUNK_SIZE naar het GeoPackage geschreven via
    QgsVectorFileWriter.create(). Dit bespaart 1-2 GB RAM ten opzichte van
    de oude aanpak (eerst alles in memory-layer, dan wegschrijven).
  - JSON-streaming via ijson (optioneel): als ijson geïnstalleerd is,
    wordt het invoerbestand als stroom verwerkt i.p.v. in één keer geladen.
    Vereist: pip install ijson  (in de OSGeo4W-shell of QGIS Python-console).
  - Stijlen worden opgeslagen zonder tussenliggende triggerRepaint()-aanroepen;
    slechts één render aan het einde.
  - Schaalafhankelijke zichtbaarheid: de vlakkenlaag wordt pas zichtbaar
    onder 1:500.000 om te voorkomen dat QGIS bij landelijk overzicht
    alle 1M+ geometrieën tegelijk probeert te renderen.
"""

import os
import json

from qgis.core import (
    QgsVectorLayer,
    QgsProject,
    QgsVectorFileWriter,
    QgsFields,
    QgsField,
    QgsFeature,
    QgsGeometry,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsWkbTypes,
)
from qgis.PyQt.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QComboBox,
    QCheckBox,
    QFileDialog,
    QMessageBox,
    QAction,
    QApplication,
    QProgressBar,
)
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtCore import QVariant, QDate, QDateTime, Qt

from .dso_data_processing import (
    process_records,
    merge_records,
    multipolygon_parts_to_wkt,
    point_coords_to_wkt,
    activiteit_geometry_rows,
    MAIN_FIELDS,
    HISTORY_FIELDS,
    ACTIVITEIT_FIELDS,
    ACTIVITEIT_GEOMETRY_FIELDS,
)
from .activiteit_categorisatie import reload_rules
from .layer_styling import (
    generate_style_qml,
    register_layer_styles,
    save_styles_to_gpkg,
)

PLUGIN_DIR = os.path.dirname(__file__)

# Bron-CRS van de coördinaten in de DSO JSON-export (lon/lat, WGS84)
SOURCE_CRS = QgsCoordinateReferenceSystem("EPSG:4326")

CRS_OPTIONS = [
    ("Project CRS (standaard)", None),
    ("EPSG:4326 (WGS 84)", "EPSG:4326"),
    ("EPSG:3857 (Pseudo Mercator)", "EPSG:3857"),
    ("EPSG:28992 (Amersfoort / RD New)", "EPSG:28992"),
]

FILE_TYPE_EXTENSIONS = {
    "GeoJSON":    ".geojson",
    "Shapefile":  ".shp",
    "GeoPackage": ".gpkg",
    "GML":        ".gml",
}

FILE_TYPE_DRIVERS = {
    "GeoJSON":    "GeoJSON",
    "Shapefile":  "ESRI Shapefile",
    "GeoPackage": "GPKG",
    "GML":        "GML",
}

_QVARIANT_BY_TYPE = {
    "string":   QVariant.String,
    "int":      QVariant.Int,
    "date":     QVariant.Date,
    "datetime": QVariant.DateTime,
}

SHAPEFILE_RENAMES = {
    "verzoeknummer":       "verzoeknr",
    "verzoekType":         "verzoekTyp",
    "bevoegdGezagNaam":    "bg_naam",
    "bevoegdGezagOIN":     "bg_oin",
    "bevoegdGezagCategorie": "bg_categ",
    "bevoegdGezagSoort":   "bg_soort",
    "behandeldienstNaam":  "bd_naam",
    "behandeldienstOIN":   "bd_oin",
    "datumIngediend":      "datum_ing",
    "datumLaatsteUpdate":  "datum_upd",
    "aantalAanvullingen":  "n_aanvul",
    "aantalActiviteiten":  "n_activ",
    "aantalPolygonen":     "n_polygon",
    "activiteitCategorie": "act_categ",
    "activiteitenNamen":   "act_namen",
    "doelVerzoek":         "doelVerzoe",
    "tijdIngediend":       "tijd_ing",
    "recordRetrieved":     "retrieved",
    "activiteitID":        "act_id",
    "activiteitURN":       "act_urn",
    "subactiviteit":       "subactivit",
}

# Blokgrootte voor directe GeoPackage-write (features per schrijfoperatie).
# Groter = minder I/O-overhead, maar meer RAM per blok.
GPKG_CHUNK_SIZE = 10_000

# Schaalgrens voor schaalafhankelijke zichtbaarheid van de vlakkenlaag.
# Boven deze schaal (nationaal overzicht) worden de polygonen niet
# gerenderd. Pas aan als gewenst.
VISIBILITY_MAX_SCALE = 500_000


# ---------------------------------------------------------------------------
# QGIS plugin entry point
# ---------------------------------------------------------------------------

class DSOVerzoekenConversiePlugin:

    def __init__(self, iface):
        self.iface = iface
        self.dlg = None
        self.action = None

    def initGui(self):
        icon_path = os.path.join(PLUGIN_DIR, "icon.png")
        self.action = QAction(QIcon(icon_path), "DSO verzoeken conversie", self.iface.mainWindow())
        self.action.triggered.connect(self.run)
        self.iface.addPluginToMenu("&DSO verzoeken conversie", self.action)
        self.iface.addToolBarIcon(self.action)

    def unload(self):
        self.iface.removePluginMenu("&DSO verzoeken conversie", self.action)
        self.iface.removeToolBarIcon(self.action)

    def run(self):
        self.dlg = DSOVerzoekenConversieDialog(self.iface)
        self.dlg.exec_()


# ---------------------------------------------------------------------------
# Field / geometry helpers (QGIS-specific glue)
# ---------------------------------------------------------------------------

def _build_qgs_fields(field_defs, rename_map=None):
    fields = QgsFields()
    for name, ftype in field_defs:
        qgis_name = (rename_map or {}).get(name, name)
        fields.append(QgsField(qgis_name, _QVARIANT_BY_TYPE[ftype]))
    return fields


def _attribute_values(field_defs, attr_dict):
    """Geef een lijst attribuutwaarden in de volgorde van field_defs."""
    values = []
    for name, ftype in field_defs:
        val = attr_dict.get(name)
        if ftype == "date":
            values.append(QDate.fromString(val, "yyyy-MM-dd") if val else QVariant(QVariant.Date))
        elif ftype == "datetime":
            values.append(QDateTime.fromString(val, "yyyy-MM-dd HH:mm:ss") if val else QVariant(QVariant.DateTime))
        elif ftype == "int":
            values.append(int(val) if val not in (None, "") else 0)
        else:
            values.append("" if val is None else str(val))
    return values


def _load_json_records(path):
    """Laad records uit een STAM JSON-bestand.

    Probeert ijson te gebruiken voor streaming (minder geheugengebruik bij
    grote bestanden — voorkomt dat de volledige JSON parse-boom in RAM komt).
    Valt terug op standaard json.load als ijson niet beschikbaar is.

    ijson installeren: pip install ijson  (in OSGeo4W-shell of QGIS Python-console)
    """
    try:
        import ijson
        records = []
        with open(path, "rb") as f:
            for record in ijson.items(f, "item"):
                records.append(record)
        return records
    except ImportError:
        pass

    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Direct GeoPackage write helpers
# ---------------------------------------------------------------------------

def _open_gpkg_writer(gpkg_path, layer_name, wkb_type, fields, target_crs, overwrite_file):
    """Maak een QgsVectorFileWriter aan voor directe chunk-write naar GeoPackage.
    Gooit RuntimeError als de writer niet aangemaakt kan worden.
    """
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.fileEncoding = "UTF-8"
    options.layerName = layer_name
    options.actionOnExistingFile = (
        QgsVectorFileWriter.CreateOrOverwriteFile if overwrite_file
        else QgsVectorFileWriter.CreateOrOverwriteLayer
    )
    writer = QgsVectorFileWriter.create(
        gpkg_path, fields, wkb_type, target_crs,
        QgsProject.instance().transformContext(), options
    )
    if writer.hasError() != QgsVectorFileWriter.NoError:
        raise RuntimeError(
            f"Kan laag '{layer_name}' niet aanmaken in GeoPackage: {writer.errorMessage()}"
        )
    return writer


def _flush_chunk(writer, chunk):
    """Schrijf een chunk features naar de writer en maak de lijst leeg."""
    if chunk:
        writer.addFeatures(chunk)
        chunk.clear()


# ---------------------------------------------------------------------------
# Dialog
# ---------------------------------------------------------------------------

class DSOVerzoekenConversieDialog(QDialog):

    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self.input_files = []
        self._setup_ui()

    # -- UI -----------------------------------------------------------------

    def _setup_ui(self):
        self.setWindowTitle("DSO verzoeken conversie")
        self.resize(440, 280)
        layout = QVBoxLayout()

        # Invoerbestand(en)
        self.input_file_label = QLabel("Selecteer JSON-bestand(en):")
        input_row = QHBoxLayout()
        self.input_file_edit = QLineEdit()
        self.input_file_edit.setReadOnly(True)
        self.input_file_btn = QPushButton("Bladeren...")
        self.input_file_btn.clicked.connect(self.select_input_files)
        input_row.addWidget(self.input_file_edit)
        input_row.addWidget(self.input_file_btn)

        # Uitvoerbestand
        self.output_file_label = QLabel("Uitvoerbestand:")
        output_row = QHBoxLayout()
        self.output_file_edit = QLineEdit()
        self.output_file_btn = QPushButton("Bladeren...")
        self.output_file_btn.clicked.connect(self.select_output_file)
        output_row.addWidget(self.output_file_edit)
        output_row.addWidget(self.output_file_btn)

        # CRS
        self.crs_label = QLabel("Selecteer CRS:")
        self.crs_combo = QComboBox()
        for label, _ in CRS_OPTIONS:
            self.crs_combo.addItem(label)

        # Bestandsformaat
        self.file_type_label = QLabel("Selecteer bestandsformaat:")
        self.file_type_combo = QComboBox()
        for ft in ("GeoPackage", "GeoJSON", "Shapefile", "GML"):
            self.file_type_combo.addItem(ft)
        self.file_type_combo.currentIndexChanged.connect(self.on_file_type_changed)

        # Detailtabellen (alleen GeoPackage)
        self.detail_tables_checkbox = QCheckBox(
            "Voeg detailtabellen toe (proces-historie & activiteiten) - alleen bij GeoPackage"
        )

        # Activiteiten-vlakkenlaag (alleen GeoPackage)
        self.activiteiten_layer_checkbox = QCheckBox(
            "Voeg activiteiten-vlakkenlaag toe (een feature per activiteit, "
            "zelfde geometrie als het verzoek) - alleen bij GeoPackage"
        )

        # Schaalafhankelijke zichtbaarheid
        self.scale_visibility_checkbox = QCheckBox(
            f"Schaalafhankelijke zichtbaarheid (vlakkenlaag zichtbaar onder 1:{VISIBILITY_MAX_SCALE:,}) "
            "— aanbevolen bij 100.000+ features"
        )
        self.scale_visibility_checkbox.setChecked(True)

        # Toevoegen aan project
        self.add_to_project = QCheckBox("Voeg resultaat toe aan huidig project")
        self.add_to_project.setChecked(True)

        # Uitvoeren
        self.run_btn = QPushButton("Uitvoeren")
        self.run_btn.clicked.connect(self.run_conversion)

        # Voortgang
        self.progress_label = QLabel("")
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_label.setVisible(False)
        self.progress_bar.setVisible(False)

        layout.addWidget(self.input_file_label)
        layout.addLayout(input_row)
        layout.addWidget(self.output_file_label)
        layout.addLayout(output_row)
        layout.addWidget(self.crs_label)
        layout.addWidget(self.crs_combo)
        layout.addWidget(self.file_type_label)
        layout.addWidget(self.file_type_combo)
        layout.addWidget(self.detail_tables_checkbox)
        layout.addWidget(self.activiteiten_layer_checkbox)
        layout.addWidget(self.scale_visibility_checkbox)
        layout.addWidget(self.add_to_project)
        layout.addWidget(self.run_btn)
        layout.addWidget(self.progress_label)
        layout.addWidget(self.progress_bar)
        self.setLayout(layout)

        self.on_file_type_changed()

    # -- bestandskeuze ------------------------------------------------------

    def select_input_files(self):
        input_files, _ = QFileDialog.getOpenFileNames(
            self, "Selecteer JSON-bestand(en)", "", "JSON-bestanden (*.json)"
        )
        if not input_files:
            return
        self.input_files = input_files
        if len(input_files) == 1:
            self.input_file_edit.setText(input_files[0])
            self.input_file_edit.setToolTip("")
        else:
            names = "\n".join(os.path.basename(p) for p in input_files)
            self.input_file_edit.setText(f"{len(input_files)} bestanden geselecteerd (worden samengevoegd)")
            self.input_file_edit.setToolTip("Worden samengevoegd tot één resultaat:\n" + names)
        self.output_file_edit.setText(self.suggest_output_file(self.input_files))

    def select_output_file(self):
        file_type = self.file_type_combo.currentText()
        ext = FILE_TYPE_EXTENSIONS.get(file_type, ".gpkg")
        start = self.output_file_edit.text() or (self.input_files[0] if self.input_files else "")
        path, _ = QFileDialog.getSaveFileName(
            self, "Kies uitvoerlocatie", start, f"{file_type} (*{ext})"
        )
        if path:
            self.output_file_edit.setText(path)

    def suggest_output_file(self, input_files):
        base = os.path.splitext(input_files[0])[0]
        if len(input_files) > 1:
            base += "_gecombineerd"
        if not base.endswith("_DSO"):
            base += "_DSO"
        ext = FILE_TYPE_EXTENSIONS.get(self.file_type_combo.currentText(), ".gpkg")
        return base + ext

    def on_file_type_changed(self):
        is_gpkg = self.file_type_combo.currentText() == "GeoPackage"
        self.detail_tables_checkbox.setEnabled(is_gpkg)
        self.activiteiten_layer_checkbox.setEnabled(is_gpkg)
        if not is_gpkg:
            self.detail_tables_checkbox.setChecked(False)
            self.activiteiten_layer_checkbox.setChecked(False)

        current = self.output_file_edit.text()
        if current:
            base = os.path.splitext(current)[0]
            ext = FILE_TYPE_EXTENSIONS.get(self.file_type_combo.currentText(), ".gpkg")
            self.output_file_edit.setText(base + ext)

    # -- CRS ----------------------------------------------------------------

    def get_target_crs(self):
        index = self.crs_combo.currentIndex()
        _, epsg = CRS_OPTIONS[index]
        if epsg is None:
            crs = QgsProject.instance().crs()
            if crs.isValid():
                return crs
            return SOURCE_CRS
        return QgsCoordinateReferenceSystem(epsg)

    def get_transform(self, target_crs):
        if target_crs.authid() == SOURCE_CRS.authid():
            return None
        return QgsCoordinateTransform(SOURCE_CRS, target_crs, QgsProject.instance())

    # -- voortgang ----------------------------------------------------------

    def _set_progress(self, value, text):
        self.progress_bar.setVisible(True)
        self.progress_label.setVisible(True)
        self.progress_bar.setValue(value)
        self.progress_label.setText(text)
        QApplication.processEvents()

    def _hide_progress(self):
        self.progress_bar.setVisible(False)
        self.progress_label.setVisible(False)
        QApplication.processEvents()

    # -- conversie ----------------------------------------------------------

    def run_conversion(self):
        if not self.input_files:
            QMessageBox.warning(self, "Geen invoerbestand", "Selecteer eerst een of meer JSON-bestanden.")
            return

        output_path = self.output_file_edit.text().strip()
        if not output_path:
            QMessageBox.warning(self, "Geen uitvoerbestand", "Geef een uitvoerlocatie op.")
            return

        file_type = self.file_type_combo.currentText()
        write_details = self.detail_tables_checkbox.isChecked() and file_type == "GeoPackage"
        write_activiteiten_layer = self.activiteiten_layer_checkbox.isChecked() and file_type == "GeoPackage"
        use_scale_visibility = self.scale_visibility_checkbox.isChecked()

        try:
            target_crs = self.get_target_crs()
        except Exception as e:
            QMessageBox.critical(self, "Ongeldige CRS", f"Kan de gekozen CRS niet gebruiken:\n{e}")
            return

        QApplication.setOverrideCursor(Qt.WaitCursor)
        self._repaired_geom_count = 0
        self._qml_paths = ()
        try:
            self._set_progress(0, "Categorisatie-regels laden...")
            try:
                reload_rules()
            except Exception as e:
                QMessageBox.critical(
                    self, "Fout bij categorisatie-bestanden",
                    f"Kan de categorisatie-CSV-bestanden niet lezen:\n{e}"
                )
                return

            n_files = len(self.input_files)
            records_per_file = []
            for i, path in enumerate(self.input_files):
                name = os.path.basename(path)
                self._set_progress(
                    int(5 * i / n_files),
                    f"Bestand lezen ({i + 1}/{n_files}): {name}..."
                )
                try:
                    file_data = _load_json_records(path)
                except (OSError, Exception) as e:
                    QMessageBox.critical(self, "Fout bij lezen", f"Kan '{name}' niet lezen:\n{e}")
                    return

                if not isinstance(file_data, list):
                    QMessageBox.critical(
                        self, "Onverwacht formaat",
                        f"'{name}' bevat geen lijst met verzoeken zoals verwacht."
                    )
                    return

                records_per_file.append(file_data)

            label = (
                f"{n_files} bestanden samenvoegen..."
                if n_files > 1
                else "Bestand controleren op dubbele records..."
            )
            self._set_progress(5, label)
            data = merge_records(records_per_file)

            # Ruim invoerbestanden op zodra ze samengevoegd zijn
            records_per_file.clear()

            self._set_progress(5, "Verzoeken groeperen en verwerken...")

            def on_process_progress(done, total):
                pct = 5 + int(40 * done / max(total, 1))
                self._set_progress(pct, f"Verzoeken verwerken... ({done:,}/{total:,})")

            try:
                results = process_records(data, progress_callback=on_process_progress)
            except Exception as e:
                QMessageBox.critical(self, "Fout bij verwerken", f"Er ging iets mis bij het verwerken:\n{e}")
                return

            # Ruim ruwe data op: verwerkte resultaten zijn nu de enige kopie
            data.clear()

            if not results:
                QMessageBox.information(self, "Geen gegevens", "Het invoerbestand bevat geen verzoeken.")
                return

            self._set_progress(50, "Wegschrijven naar uitvoerbestand...")

            def on_output_progress(pct, text):
                self._set_progress(pct, text)

            try:
                self.write_outputs(
                    results, output_path, file_type, target_crs,
                    write_details, write_activiteiten_layer,
                    use_scale_visibility, on_output_progress
                )
            except Exception as e:
                QMessageBox.critical(self, "Fout bij opslaan", f"Kan de uitvoer niet opslaan:\n{e}")
                return

            self._set_progress(100, "Klaar")
        finally:
            QApplication.restoreOverrideCursor()
            self._hide_progress()

        msg = "Conversie voltooid."
        if self._repaired_geom_count > 0:
            msg += (
                f"\n\n{self._repaired_geom_count} geometrie(ën) met "
                "topologische fouten zijn automatisch hersteld via makeValid()."
            )
        qml_saved = [p for p in self._qml_paths if p]
        if qml_saved:
            names = "\n".join(f"  • {os.path.basename(p)}" for p in qml_saved)
            msg += f"\n\nStijlbestanden opgeslagen naast het uitvoerbestand:\n{names}"
        QMessageBox.information(self, "Succes", msg)

    # -- makeValid ----------------------------------------------------------

    def _make_valid_geom(self, geom):
        """Herstel geometrieën met topologische fouten via makeValid()."""
        if not hasattr(geom, "makeValid") or geom.isNull() or geom.isEmpty():
            return geom
        if not geom.isGeosValid():
            fixed = geom.makeValid()
            if fixed is None or fixed.isNull() or fixed.isEmpty():
                return geom

            if QgsWkbTypes.geometryType(fixed.wkbType()) != QgsWkbTypes.PolygonGeometry:
                poly_parts = [
                    g for g in fixed.asGeometryCollection()
                    if QgsWkbTypes.geometryType(g.wkbType()) == QgsWkbTypes.PolygonGeometry
                    and not g.isEmpty()
                ]
                if not poly_parts:
                    return geom
                fixed = QgsGeometry.collectGeometry(poly_parts)
                if fixed is None or fixed.isNull() or fixed.isEmpty():
                    return geom

            self._repaired_geom_count += 1
            return fixed
        return geom

    # -- output writing -----------------------------------------------------

    def write_outputs(self, results, output_path, file_type, target_crs,
                      write_details, write_activiteiten_layer,
                      use_scale_visibility, progress_callback=None):

        polygon_results = [r for r in results if r["geometry_type"] == "polygon"]
        point_results   = [r for r in results if r["geometry_type"] == "point"]
        transform       = self.get_transform(target_crs)
        rename_map      = SHAPEFILE_RENAMES if file_type == "Shapefile" else None
        add_layers      = []  # (uri, layer_name) voor projecttoevoeging

        if file_type == "GeoPackage":
            gpkg_path = output_path if output_path.lower().endswith(".gpkg") else output_path + ".gpkg"
            first_layer = [True]  # muteerbare vlag voor CreateOrOverwriteFile

            def write_next(layer_name, wkb_type, field_defs, row_iter, total,
                           pct_start, pct_end, label):
                """Directe chunk-write van een laag naar het GeoPackage."""
                fields = _build_qgs_fields(field_defs, rename_map)
                is_geom_layer = (wkb_type != QgsWkbTypes.NoGeometry)

                writer = _open_gpkg_writer(
                    gpkg_path, layer_name, wkb_type, fields, target_crs,
                    overwrite_file=first_layer[0]
                )
                first_layer[0] = False

                chunk = []
                done = 0
                step = max(1, total // 40)

                for row_data in row_iter:
                    feat = QgsFeature(fields)

                    if is_geom_layer:
                        # row_data is een result-dict
                        r = row_data
                        if wkb_type == QgsWkbTypes.MultiPolygon:
                            wkt = multipolygon_parts_to_wkt(r["polygon_parts"])
                            geom = QgsGeometry.fromWkt(wkt)
                            geom = self._make_valid_geom(geom)
                        else:
                            wkt = point_coords_to_wkt(r["point_coords"])
                            geom = QgsGeometry.fromWkt(wkt)
                        if transform is not None:
                            geom.transform(transform)
                        feat.setGeometry(geom)
                        feat.setAttributes(_attribute_values(field_defs, r["attributes"]))
                    else:
                        # row_data is een attribuut-dict
                        feat.setAttributes(_attribute_values(field_defs, row_data))

                    chunk.append(feat)
                    if len(chunk) >= GPKG_CHUNK_SIZE:
                        _flush_chunk(writer, chunk)

                    done += 1
                    if progress_callback and done % step == 0:
                        pct = pct_start + int((pct_end - pct_start) * done / max(total, 1))
                        progress_callback(pct, f"{label} ({done:,}/{total:,})...")

                _flush_chunk(writer, chunk)
                del writer  # sluit en flush GeoPackage

            # Verdeel het voortgangsbereik 50-95 over de lagen evenredig
            # aan het aantal te schrijven features.
            n_poly    = len(polygon_results)
            n_point   = len(point_results)
            n_history = sum(len(r["history"]) for r in results)      if write_details else 0
            n_act_tbl = sum(len(r["activiteiten"]) for r in results) if write_details else 0
            n_act_geo = n_poly + n_point                              if write_activiteiten_layer else 0
            n_total   = max(n_poly + n_point + n_history + n_act_tbl + n_act_geo, 1)

            def pct_range(offset, count):
                """Bereken voortgangspercentage-bereik voor een laag."""
                start = 50 + int(45 * offset / n_total)
                end   = 50 + int(45 * (offset + count) / n_total)
                return start, end

            offset = 0

            if polygon_results:
                ps, pe = pct_range(offset, n_poly)
                write_next(
                    "Verzoeken_vlakken", QgsWkbTypes.MultiPolygon,
                    MAIN_FIELDS, polygon_results, n_poly, ps, pe,
                    "Vlakken wegschrijven"
                )
                add_layers.append((f"{gpkg_path}|layername=Verzoeken_vlakken", "Verzoeken_vlakken"))
                offset += n_poly

            if point_results:
                ps, pe = pct_range(offset, n_point)
                write_next(
                    "Verzoeken_punten", QgsWkbTypes.Point,
                    MAIN_FIELDS, point_results, n_point, ps, pe,
                    "Punten wegschrijven"
                )
                add_layers.append((f"{gpkg_path}|layername=Verzoeken_punten", "Verzoeken_punten"))
                offset += n_point

            if write_details:
                # Proceshistorie
                history_rows = (row for r in results for row in r["history"])
                ps, pe = pct_range(offset, n_history)
                write_next(
                    "Proces_historie", QgsWkbTypes.NoGeometry,
                    HISTORY_FIELDS, history_rows, n_history, ps, pe,
                    "Proceshistorie wegschrijven"
                )
                add_layers.append((f"{gpkg_path}|layername=Proces_historie", "Proces_historie"))
                offset += n_history

                # Activiteitentabel
                act_rows = (row for r in results for row in r["activiteiten"])
                ps, pe = pct_range(offset, n_act_tbl)
                write_next(
                    "Activiteiten", QgsWkbTypes.NoGeometry,
                    ACTIVITEIT_FIELDS, act_rows, n_act_tbl, ps, pe,
                    "Activiteiten wegschrijven"
                )
                add_layers.append((f"{gpkg_path}|layername=Activiteiten", "Activiteiten"))
                offset += n_act_tbl

            if write_activiteiten_layer:
                # Activiteiten-vlakken: één feature per activiteit, geometrie = verzoek
                if polygon_results:
                    ps, pe = pct_range(offset, n_poly)

                    def _act_geom_poly_iter():
                        for r in polygon_results:
                            for row in activiteit_geometry_rows(r):
                                yield r, row  # (result voor geometrie, attribuut-rij)

                    fields_ag = _build_qgs_fields(ACTIVITEIT_GEOMETRY_FIELDS, rename_map)
                    writer_ag = _open_gpkg_writer(
                        gpkg_path, "Verzoeken_activiteiten_vlakken",
                        QgsWkbTypes.MultiPolygon, fields_ag, target_crs,
                        overwrite_file=first_layer[0]
                    )
                    first_layer[0] = False
                    chunk = []
                    done = 0
                    step = max(1, n_poly // 40)
                    for r, row in _act_geom_poly_iter():
                        wkt  = multipolygon_parts_to_wkt(r["polygon_parts"])
                        geom = QgsGeometry.fromWkt(wkt)
                        geom = self._make_valid_geom(geom)
                        if transform is not None:
                            geom.transform(transform)
                        feat = QgsFeature(fields_ag)
                        feat.setGeometry(geom)
                        feat.setAttributes(_attribute_values(ACTIVITEIT_GEOMETRY_FIELDS, row))
                        chunk.append(feat)
                        if len(chunk) >= GPKG_CHUNK_SIZE:
                            _flush_chunk(writer_ag, chunk)
                        done += 1
                        if progress_callback and done % step == 0:
                            pct = ps + int((pe - ps) * done / max(n_poly, 1))
                            progress_callback(pct, f"Activiteiten-vlakken wegschrijven ({done:,}/{n_poly:,})...")
                    _flush_chunk(writer_ag, chunk)
                    del writer_ag
                    add_layers.append((f"{gpkg_path}|layername=Verzoeken_activiteiten_vlakken", "Verzoeken_activiteiten_vlakken"))
                    offset += n_poly

                if point_results:
                    fields_agp = _build_qgs_fields(ACTIVITEIT_GEOMETRY_FIELDS, rename_map)
                    writer_agp = _open_gpkg_writer(
                        gpkg_path, "Verzoeken_activiteiten_punten",
                        QgsWkbTypes.Point, fields_agp, target_crs,
                        overwrite_file=first_layer[0]
                    )
                    first_layer[0] = False
                    chunk = []
                    for r in point_results:
                        for row in activiteit_geometry_rows(r):
                            wkt  = point_coords_to_wkt(r["point_coords"])
                            geom = QgsGeometry.fromWkt(wkt)
                            if transform is not None:
                                geom.transform(transform)
                            feat = QgsFeature(fields_agp)
                            feat.setGeometry(geom)
                            feat.setAttributes(_attribute_values(ACTIVITEIT_GEOMETRY_FIELDS, row))
                            chunk.append(feat)
                            if len(chunk) >= GPKG_CHUNK_SIZE:
                                _flush_chunk(writer_agp, chunk)
                    _flush_chunk(writer_agp, chunk)
                    del writer_agp
                    add_layers.append((f"{gpkg_path}|layername=Verzoeken_activiteiten_punten", "Verzoeken_activiteiten_punten"))

        else:
            # Niet-GeoPackage: gebruik geheugenlaag (formaten niet geschikt
            # voor 1M+ features maar de logica blijft beschikbaar)
            ext  = FILE_TYPE_EXTENSIONS.get(file_type, ".geojson")
            base = os.path.splitext(output_path)[0]

            if polygon_results:
                layer = self._build_geometry_layer(polygon_results, "polygon", target_crs, transform, rename_map)
                path = f"{base}_vlakken{ext}"
                self._write_to_file(layer, path, file_type)
                add_layers.append((path, "DSO_verzoeken_vlakken"))

            if point_results:
                layer = self._build_geometry_layer(point_results, "point", target_crs, transform, rename_map)
                path = f"{base}_punten{ext}"
                self._write_to_file(layer, path, file_type)
                add_layers.append((path, "DSO_verzoeken_punten"))

        # QML-stijlbestanden genereren (niet-kritisch, fout gooit geen exception)
        qml_base = os.path.splitext(output_path)[0]
        try:
            self._qml_paths = generate_style_qml(qml_base)
        except Exception:
            self._qml_paths = ()

        if progress_callback:
            progress_callback(95, "Lagen toevoegen aan project...")

        if self.add_to_project.isChecked():
            style_targets = {
                "Verzoeken_vlakken",
                "Verzoeken_punten",
                "Verzoeken_activiteiten_vlakken",
                "Verzoeken_activiteiten_punten",
                "DSO_verzoeken_vlakken",
                "DSO_verzoeken_punten",
            }
            poly_layers = {
                "Verzoeken_vlakken",
                "Verzoeken_activiteiten_vlakken",
                "DSO_verzoeken_vlakken",
            }

            for uri, name in add_layers:
                vl = QgsVectorLayer(uri, name, "ogr")
                if not vl.isValid():
                    continue

                # Schaalafhankelijke zichtbaarheid voor vlakkenlagen
                if use_scale_visibility and name in poly_layers:
                    vl.setMinimumScale(VISIBILITY_MAX_SCALE)
                    vl.setScaleBasedVisibility(True)

                QgsProject.instance().addMapLayer(vl)

                if name in style_targets:
                    try:
                        if file_type == "GeoPackage":
                            # repaint=False: hieronder wordt EENMALIG
                            # gerenderd, na register_layer_styles
                            save_styles_to_gpkg(vl, repaint=False)
                        # Alle stijlen ook als benoemde stijlen op de laag
                        # registreren: wisselen kan dan direct via
                        # rechtsklik op de laag -> Stijlen -> <naam>.
                        # register_layer_styles eindigt op de standaardstijl
                        # en repaint niet zelf; EENMALIG renderen hierna.
                        register_layer_styles(vl)
                        vl.triggerRepaint()
                    except Exception:
                        pass  # stijl is niet-kritisch

    # -- fallback voor niet-GeoPackage formaten ----------------------------

    def _build_geometry_layer(self, results, geom_kind, target_crs, transform, rename_map):
        """Bouw een geheugenlaag. Alleen gebruikt voor niet-GeoPackage uitvoer."""
        wkb = "MultiPolygon" if geom_kind == "polygon" else "Point"
        layer = QgsVectorLayer(f"{wkb}?crs={target_crs.authid()}", "temp", "memory")
        pr = layer.dataProvider()
        pr.addAttributes(_build_qgs_fields(MAIN_FIELDS, rename_map))
        layer.updateFields()

        features = []
        for r in results:
            if geom_kind == "polygon":
                wkt = multipolygon_parts_to_wkt(r["polygon_parts"])
            else:
                wkt = point_coords_to_wkt(r["point_coords"])
            geom = QgsGeometry.fromWkt(wkt)
            if geom_kind == "polygon":
                geom = self._make_valid_geom(geom)
            if transform is not None:
                geom.transform(transform)

            fet = QgsFeature(layer.fields())
            fet.setGeometry(geom)
            fet.setAttributes(_attribute_values(MAIN_FIELDS, r["attributes"]))
            features.append(fet)

        pr.addFeatures(features)
        layer.updateExtents()
        return layer

    @staticmethod
    def _write_vector_layer(layer, path, options):
        transform_context = QgsProject.instance().transformContext()
        if hasattr(QgsVectorFileWriter, "writeAsVectorFormatV3"):
            return QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, transform_context, options)
        return QgsVectorFileWriter.writeAsVectorFormatV2(layer, path, transform_context, options)

    def _write_to_file(self, layer, path, file_type):
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = FILE_TYPE_DRIVERS.get(file_type, "GeoJSON")
        options.fileEncoding = "UTF-8"

        result = self._write_vector_layer(layer, path, options)
        error_code = result[0]
        if error_code != QgsVectorFileWriter.NoError:
            message = result[1] if len(result) > 1 else "onbekende fout"
            raise RuntimeError(f"Schrijven naar {path} is mislukt: {message}")
