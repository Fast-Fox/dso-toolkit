# -*- coding: utf-8 -*-
"""
DSO toolkit - dialoogvenster "Verzoeken converteren"
=====================================================

Converteert een DSO Verzoekenmonitor export (STAM4/STAM5/...) naar:
  - een polygonenlaag "Verzoeken_vlakken" (een feature per verzoeknummer,
    met genormaliseerde/afgeleide attributen voor visualisatie),
  - een puntenlaag "Verzoeken_punten" voor de (zeldzame) verzoeken zonder
    polygoongeometrie,
  - optioneel (alleen GeoPackage) twee detailtabellen:
    "Proces_historie" (een rij per indiening/aanvulling/intrekking) en
    "Activiteiten" (een rij per activiteit per indiening).

Deze module bevat het dialoogvenster en het wegschrijven naar QGIS-lagen.
Het menu-item en de werkbalkknop staan in plugin_main.py van de toolkit.

Alle zware verwerking (groeperen, normaliseren, categoriseren, geometrie
samenvoegen) gebeurt in dso_data_processing.py, dat geen QGIS-afhankelijkheden
heeft en los getest kan worden.

Hoe de uitvoer tot stand komt:
  - Alles wordt eerst in een tijdelijke map naast het doel geschreven en
    gecontroleerd. Pas daarna vervangt het de bestaande uitvoer (zie
    uitvoer.py). Bij een fout verandert er niets aan bestaande bestanden.
  - Naar GeoPackage wordt direct in blokken van GPKG_CHUNK_SIZE geschreven
    via QgsVectorFileWriter.create(), zonder geheugenlaag als tussenstap.
  - Stijlen worden zonder tussentijds hertekenen opgeslagen; de kaart wordt
    aan het einde één keer getekend.
  - Schaalafhankelijke zichtbaarheid: de vlakkenlaag wordt pas getekend onder
    1:500.000, zodat QGIS bij een landelijk overzicht niet alle vlakken
    tegelijk hoeft te tekenen.

Grenzen: alle records en alle verwerkte verzoeken staan tijdens de conversie
in het geheugen. Hoe groot een export kan zijn, is niet gemeten.
"""

import os
import json
from collections import namedtuple

from qgis.core import (
    Qgis,
    QgsCsException,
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
    QApplication,
    QProgressBar,
)
from qgis.PyQt.QtCore import QCoreApplication, QEvent, QVariant, QDate, QDateTime, QEventLoop, Qt

from . import uitvoer
from .dso_data_processing import (
    InvoerFout,
    controleer_records,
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
    qml_paden,
    register_layer_styles,
    save_styles_to_gpkg,
)

#: Titel van het dialoogvenster.
VENSTERTITEL = "DSO toolkit - Verzoeken converteren"

#: Hoeveel namen (bestanden, verzoeknummers) een melding hooguit opsomt.
MAX_GETOONDE_NAMEN = 8

#: Eén geschreven laag.
#:
#: - ``bestand``: bestandsnaam zonder map.
#: - ``laag``: naam van de laag in het bestand; ``None`` als het bestand één
#:   laag heeft.
#: - ``naam``: naam van de laag in het project.
#: - ``aantal``: aantal geschreven objecten.
#: - ``soort``: ``vlak``, ``punt`` of ``tabel``.
#: - ``hoofdlaag``: ``True`` voor de lagen met één object per verzoek.
GeschrevenLaag = namedtuple("GeschrevenLaag", "bestand laag naam aantal soort hoofdlaag")

# processEvents-vlag die het scherm bijwerkt maar muis en toetsenbord laat
# wachten. De schrijfwijze verschilt tussen Qt5 en Qt6.
_ZONDER_INVOER = getattr(QEventLoop, "ProcessEventsFlag", QEventLoop).ExcludeUserInputEvents

# Uitkomst van QgsGeometry.transform() als het omrekenen is gelukt.
try:
    _TRANSFORMATIE_GELUKT = Qgis.GeometryOperationResult.Success
except AttributeError:  # oudere QGIS-versies
    _TRANSFORMATIE_GELUKT = 0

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

    De hoofdstructuur moet een lijst zijn. Dat wordt vooraf gecontroleerd,
    zodat de melding gelijk is met en zonder de optionele lezer ijson.

    Met ijson (pip install ijson, in de OSGeo4W-shell of de Python-console van
    QGIS) wordt het bestand als stroom gelezen. Dat scheelt geheugen tijdens
    het lezen; de records zelf staan daarna wel allemaal in het geheugen.

    :raises InvoerFout: als het bestand geen lijst bevat.
    """
    naam = os.path.basename(path)
    with open(path, "rb") as f:
        begin = f.read(256).lstrip(b"\xef\xbb\xbf").lstrip()
    if not begin.startswith(b"["):
        raise InvoerFout(f"'{naam}' bevat geen lijst met verzoeken zoals verwacht.")

    try:
        import ijson
    except ImportError:
        ijson = None
    if ijson is not None:
        with open(path, "rb") as f:
            return list(ijson.items(f, "item"))

    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Direct GeoPackage write helpers
# ---------------------------------------------------------------------------

def _open_gpkg_writer(gpkg_path, layer_name, wkb_type, fields, target_crs, overwrite_file):
    """Maak een QgsVectorFileWriter aan voor directe chunk-write naar GeoPackage.
    Gooit UitvoerFout als de writer niet aangemaakt kan worden.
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
        raise uitvoer.UitvoerFout(
            f"Kan laag '{layer_name}' niet aanmaken in GeoPackage: {writer.errorMessage()}"
        )
    return writer


def _schrijffout(writer, layer_name):
    """Maak een UitvoerFout met de fouttekst van de schrijver, als die er is."""
    tekst = ""
    if hasattr(writer, "errorMessage"):
        tekst = writer.errorMessage() or ""
    return uitvoer.UitvoerFout(
        f"Schrijven naar laag '{layer_name}' is mislukt" + (f": {tekst}" if tekst else ".")
    )


def _flush_chunk(writer, chunk, layer_name=""):
    """Schrijf een blok objecten naar de schrijver en maak de lijst leeg.

    :raises uitvoer.UitvoerFout: als de schrijver het blok niet aanneemt. De
        lijst blijft dan gevuld; er is niets stil weggegooid.
    """
    if chunk:
        if not writer.addFeatures(chunk):
            raise _schrijffout(writer, layer_name)
        chunk.clear()


def _sluit_schrijver(writer, layer_name):
    """Schrijf de buffer weg en controleer of de schrijver een fout meldt.

    :raises uitvoer.UitvoerFout: bij een fout.
    """
    if hasattr(writer, "flushBuffer") and not writer.flushBuffer():
        raise _schrijffout(writer, layer_name)
    if hasattr(writer, "hasError") and writer.hasError() != QgsVectorFileWriter.NoError:
        raise _schrijffout(writer, layer_name)


def _verwerk_uitgestelde_opruiming():
    """Laat Qt verwijderde lagen nu echt opruimen, zodat hun bestanden vrijkomen."""
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents(_ZONDER_INVOER)


def _getal(aantal):
    """Schrijf een aantal met punten tussen de duizendtallen (1.698)."""
    return f"{aantal:,}".replace(",", ".")


class _Melding(Exception):
    """Een uitkomst die aan de gebruiker getoond wordt.

    Wordt als uitzondering gebruikt om de conversie te verlaten, en als
    gewone waarde voor de melding na een geslaagde conversie.
    """

    def __init__(self, soort, titel, tekst):
        """:param soort: ``information``, ``warning`` of ``critical``."""
        super().__init__(tekst)
        self.soort = soort
        self.titel = titel
        self.tekst = tekst


class _Voortgang:
    """Houdt de voortgang van het wegschrijven bij, van 50 tot 95 procent.

    Telt elke geschreven rij en meldt de voortgang ongeveer honderd keer,
    zodat de balk gelijkmatig loopt en nooit terugvalt.
    """

    BEGIN, EIND = 50, 95

    def __init__(self, callback, totaal):
        self.callback = callback
        self.totaal = max(totaal, 1)
        self.gedaan = 0
        self.tekst = ""
        self._stapgrootte = max(1, self.totaal // 100)

    def stap(self):
        self.gedaan += 1
        if self.callback and self.gedaan % self._stapgrootte == 0:
            deel = min(self.gedaan / self.totaal, 1.0)
            procent = self.BEGIN + int((self.EIND - self.BEGIN) * deel)
            self.callback(procent, f"{self.tekst} ({_getal(self.gedaan)}/{_getal(self.totaal)})...")


# ---------------------------------------------------------------------------
# Dialog
# ---------------------------------------------------------------------------

class DSOVerzoekenConversieDialog(QDialog):

    def __init__(self, iface):
        super().__init__()
        self.iface = iface
        self.input_files = []
        self._bezig = False               # True zolang een conversie loopt
        self._herstelde_verzoeken = set()  # verzoeknummers met herstelde geometrie
        self._afgekeurd = {}              # verzoeknummer -> reden (geometrie niet bruikbaar)
        self._qml_paths = []              # geschreven stijlbestanden
        self._setup_ui()

    # -- UI -----------------------------------------------------------------

    def _setup_ui(self):
        self.setWindowTitle(VENSTERTITEL)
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
        self.progress_bar.setValue(max(0, min(100, int(value))))
        self.progress_label.setText(text)
        # Alleen het scherm bijwerken. Muisklikken en toetsen blijven wachten
        # tot de conversie klaar is, zodat de gebruiker tijdens het rekenen
        # geen tweede conversie kan starten of instellingen kan wijzigen.
        QApplication.processEvents(_ZONDER_INVOER)

    def _hide_progress(self):
        self.progress_bar.setVisible(False)
        self.progress_label.setVisible(False)
        QApplication.processEvents(_ZONDER_INVOER)

    # -- bestaande uitvoer ----------------------------------------------------

    @staticmethod
    def _lagen_op_bestanden(paden):
        """De lagen in het project die een van de bestanden als bron hebben."""
        gevonden = []
        for laag in QgsProject.instance().mapLayers().values():
            bron = laag.source().split("|")[0]
            if bron and any(uitvoer.zelfde_bestand(bron, pad) for pad in paden):
                gevonden.append(laag)
        return gevonden

    @staticmethod
    def _haal_uit_project(lagen):
        """Haal lagen uit het project en laat QGIS hun bestanden loslaten.

        QGIS houdt een bestand nog even open nadat een laag is verwijderd.
        Onder Windows is het bestand dan niet te vervangen. Daarom worden de
        verbindingen met het bestand hier uitdrukkelijk gesloten.
        """
        if not lagen:
            return
        for laag in lagen:
            try:
                aanbieder = laag.dataProvider()
                aanbieder.invalidateConnections(laag.source().split("|")[0])
            except Exception:
                pass  # niet elke gegevensbron kent dit; het vervangen probeert het daarna zelf
        QgsProject.instance().removeMapLayers([laag.id() for laag in lagen])
        _verwerk_uitgestelde_opruiming()

    def _vraag_vervangen(self, file_type, bestaand, geladen):
        """Vraag of bestaande uitvoer vervangen mag worden.

        :param bestaand: de bestanden die al bestaan.
        :param geladen: lagen in het project die deze bestanden gebruiken.
        :returns: ``True`` als de gebruiker akkoord gaat.
        """
        namen = [os.path.basename(pad) for pad in bestaand]
        if file_type == "GeoPackage" and any(n.lower().endswith(".gpkg") for n in namen):
            gpkg = next(n for n in namen if n.lower().endswith(".gpkg"))
            tekst = (
                f"Het bestand {gpkg} bestaat al.\n\n"
                "Het hele GeoPackage wordt vervangen. Lagen, tabellen en stijlen die je er "
                "zelf aan hebt toegevoegd, gaan daarbij verloren."
            )
            overig = [n for n in namen if n != gpkg]
            if overig:
                tekst += "\n\nOok vervangen: " + ", ".join(overig) + "."
        else:
            getoond = namen[:MAX_GETOONDE_NAMEN]
            meer = f"\n  ... en nog {len(namen) - len(getoond)}" if len(namen) > len(getoond) else ""
            tekst = (
                "Deze bestanden bestaan al en worden vervangen of verwijderd:\n"
                + "\n".join(f"  {n}" for n in getoond) + meer
            )
        if geladen:
            tekst += (
                f"\n\n{len(geladen)} laag/lagen uit deze bestanden staan in het project. "
                "Die worden eerst uit het project gehaald."
            )
        tekst += "\n\nDoorgaan?"
        antwoord = QMessageBox.question(
            self, "Bestaande uitvoer vervangen?", tekst,
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        return antwoord == QMessageBox.Yes

    # -- conversie ----------------------------------------------------------

    def run_conversion(self):
        """Voer de conversie uit met de instellingen uit het venster.

        Controleert eerst de invoer van het venster en vraagt toestemming als
        er bestaande uitvoer vervangen wordt. Tijdens het werk is het venster
        geblokkeerd; een tweede start wordt genegeerd.
        """
        if self._bezig:
            return

        if not self.input_files:
            QMessageBox.warning(self, "Geen invoerbestand", "Selecteer eerst een of meer JSON-bestanden.")
            return

        output_path = self.output_file_edit.text().strip()
        if not output_path:
            QMessageBox.warning(self, "Geen uitvoerbestand", "Geef een uitvoerlocatie op.")
            return
        output_path = os.path.abspath(output_path)
        doelmap = os.path.dirname(output_path)
        if not os.path.isdir(doelmap):
            QMessageBox.warning(self, "Map bestaat niet", f"De map voor de uitvoer bestaat niet:\n{doelmap}")
            return

        # Alle instellingen worden hier één keer uitgelezen en daarna niet meer.
        file_type = self.file_type_combo.currentText()
        opties = {
            "file_type": file_type,
            "write_details": self.detail_tables_checkbox.isChecked() and file_type == "GeoPackage",
            "write_activiteiten_layer": self.activiteiten_layer_checkbox.isChecked() and file_type == "GeoPackage",
            "use_scale_visibility": self.scale_visibility_checkbox.isChecked(),
            "add_to_project": self.add_to_project.isChecked(),
            "input_files": list(self.input_files),
        }
        try:
            opties["target_crs"] = self.get_target_crs()
        except Exception as e:
            QMessageBox.critical(self, "Ongeldige CRS", f"Kan de gekozen CRS niet gebruiken:\n{e}")
            return

        # Welke bestanden kunnen er komen, en welke bestaan al?
        extensie = FILE_TYPE_EXTENSIONS.get(file_type, ".geojson")
        hoofd = uitvoer.hoofdbestanden(output_path, extensie, een_bestand=(file_type == "GeoPackage"))
        kandidaten = list(hoofd)
        for pad in hoofd:
            kandidaten.extend(uitvoer.nevenbestanden(pad))
        kandidaten.extend(qml_paden(os.path.splitext(output_path)[0]))
        bestaand = uitvoer.bestaande(kandidaten)
        geladen = self._lagen_op_bestanden(kandidaten)
        if bestaand and not self._vraag_vervangen(file_type, bestaand, geladen):
            return

        self._bezig = True
        self.run_btn.setEnabled(False)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self._herstelde_verzoeken = set()
        self._afgekeurd = {}
        self._qml_paths = []
        try:
            melding = self._converteer(output_path, opties, bestaand, geladen)
        except _Melding as m:
            melding = m
        except (uitvoer.UitvoerFout, InvoerFout) as e:
            melding = _Melding("critical", "Conversie mislukt", str(e))
        except Exception as e:
            melding = _Melding(
                "critical", "Onverwachte fout",
                f"Er ging iets mis tijdens de conversie:\n{type(e).__name__}: {e}\n\n"
                "Er is niets aan bestaande uitvoer veranderd, tenzij een eerdere melding anders zegt."
            )
        finally:
            QApplication.restoreOverrideCursor()
            self._hide_progress()
            # Klikken die tijdens het werk zijn gedaan nu afhandelen, terwijl
            # de knop nog uit staat. Anders starten ze alsnog een conversie.
            QApplication.processEvents()
            self.run_btn.setEnabled(True)
            self._bezig = False

        toon = {"information": QMessageBox.information, "warning": QMessageBox.warning,
                "critical": QMessageBox.critical}[melding.soort]
        toon(self, melding.titel, melding.tekst)

    def _converteer(self, output_path, opties, bestaand, geladen):
        """Lees, verwerk, schrijf en controleer. Geeft de slotmelding terug.

        Alles wordt eerst in een tijdelijke map geschreven. Pas na de controle
        van de aantallen vervangt het resultaat de bestaande uitvoer.

        :raises _Melding: voor een uitkomst die de gebruiker moet zien en die
            geen geslaagde conversie is.
        """
        file_type = opties["file_type"]
        self._set_progress(0, "Categorisatie-regels laden...")
        try:
            reload_rules()
        except Exception as e:
            raise _Melding(
                "critical", "Fout bij categorisatie-bestanden",
                f"Kan de categorisatie-CSV-bestanden niet gebruiken:\n{e}"
            )

        input_files = opties["input_files"]
        n_files = len(input_files)
        records_per_file = []
        for i, path in enumerate(input_files):
            name = os.path.basename(path)
            self._set_progress(int(5 * i / n_files), f"Bestand lezen ({i + 1}/{n_files}): {name}...")
            try:
                file_data = _load_json_records(path)
            except InvoerFout as e:
                raise _Melding("critical", "Onverwacht formaat", str(e))
            except Exception as e:
                raise _Melding("critical", "Fout bij lezen", f"Kan '{name}' niet lezen:\n{e}")
            try:
                controleer_records(file_data, name)
            except InvoerFout as e:
                raise _Melding("critical", "Ongeldige invoer", str(e))
            records_per_file.append(file_data)
            del file_data

        label = (
            f"{n_files} bestanden samenvoegen..."
            if n_files > 1
            else "Bestand controleren op dubbele records..."
        )
        self._set_progress(5, label)
        merge_rapport = {}
        data = merge_records(records_per_file, merge_rapport)
        records_per_file.clear()  # de samengevoegde lijst is nu de enige kopie

        self._set_progress(5, "Verzoeken groeperen en verwerken...")

        def on_process_progress(done, total):
            pct = 5 + int(40 * done / max(total, 1))
            self._set_progress(pct, f"Verzoeken verwerken... ({done:,}/{total:,})")

        results = process_records(data, progress_callback=on_process_progress)
        data.clear()  # de verwerkte resultaten zijn nu de enige kopie

        if not results:
            raise _Melding("information", "Geen gegevens", "Het invoerbestand bevat geen verzoeken.")
        if not any(r["geometry_type"] in ("polygon", "point") for r in results):
            raise _Melding(
                "warning", "Geen uitvoer gemaakt",
                f"Geen van de {_getal(len(results))} verzoeken heeft een bruikbare locatie. "
                "Er is geen uitvoer gemaakt en bestaande bestanden zijn niet gewijzigd."
            )

        self._set_progress(50, "Wegschrijven naar uitvoerbestand...")
        doelmap = os.path.dirname(output_path)
        with uitvoer.TijdelijkeUitvoer(doelmap) as tijdelijk:
            tijdelijk_pad = tijdelijk.pad(os.path.basename(output_path))
            lagen = self.write_outputs(
                results, tijdelijk_pad, file_type, opties["target_crs"],
                opties["write_details"], opties["write_activiteiten_layer"],
                self._set_progress,
            )
            kaartlagen = [laag for laag in lagen if laag.soort in ("vlak", "punt") and laag.hoofdlaag]
            if not any(laag.aantal for laag in kaartlagen):
                raise _Melding(
                    "warning", "Geen uitvoer gemaakt",
                    "Van geen enkel verzoek kon de locatie worden geschreven. "
                    "Er is geen uitvoer gemaakt en bestaande bestanden zijn niet gewijzigd.\n\n"
                    + self._tekst_afgekeurd()
                )

            self._set_progress(95, "Uitvoer controleren...")
            uitvoer.controleer_aantallen(
                [(tijdelijk.pad(laag.bestand), laag.laag, laag.aantal) for laag in lagen]
            )

            self._qml_paths, stijlfouten = generate_style_qml(
                os.path.splitext(tijdelijk_pad)[0],
                vlakken=any(laag.soort == "vlak" for laag in kaartlagen),
                punten=any(laag.soort == "punt" for laag in kaartlagen),
                shapefile=(file_type == "Shapefile"),
            )

            self._set_progress(97, "Uitvoer op zijn plek zetten...")
            self._haal_uit_project(geladen)
            tijdelijk.publiceer(verouderd=bestaand, tussendoor=_verwerk_uitgestelde_opruiming)

        self._qml_paths = [
            os.path.join(doelmap, os.path.basename(pad)) for pad in self._qml_paths
        ]
        self._set_progress(98, "Stijlen opslaan en lagen laden...")
        stijlfouten += self._stijlen_en_project(
            lagen, doelmap, file_type, opties["use_scale_visibility"], opties["add_to_project"]
        )
        self._set_progress(100, "Klaar")
        return _Melding(
            "information", "Succes",
            self._slotmelding(results, lagen, merge_rapport, stijlfouten, doelmap)
        )

    # -- slotmelding -----------------------------------------------------------

    def _tekst_afgekeurd(self):
        """Tekst over verzoeken waarvan de geometrie niet bruikbaar was."""
        if not self._afgekeurd:
            return ""
        nummers = list(self._afgekeurd.items())
        regels = [f"  {nummer}: {reden}" for nummer, reden in nummers[:MAX_GETOONDE_NAMEN]]
        if len(nummers) > MAX_GETOONDE_NAMEN:
            regels.append(f"  ... en nog {len(nummers) - MAX_GETOONDE_NAMEN}")
        return "Geometrie niet bruikbaar:\n" + "\n".join(regels)

    def _slotmelding(self, results, lagen, merge_rapport, stijlfouten, doelmap):
        """Stel de melding na een geslaagde conversie samen, met aantallen."""
        n_totaal = len(results)
        n_vlak = sum(laag.aantal for laag in lagen if laag.soort == "vlak" and laag.hoofdlaag)
        n_punt = sum(laag.aantal for laag in lagen if laag.soort == "punt" and laag.hoofdlaag)
        n_zonder = n_totaal - n_vlak - n_punt

        delen = ["Conversie voltooid."]
        telling = [
            f"{_getal(n_totaal)} verzoeken verwerkt:",
            f"  • {_getal(n_vlak)} als vlak",
            f"  • {_getal(n_punt)} als punt",
        ]
        if n_zonder:
            telling.append(f"  • {_getal(n_zonder)} zonder bruikbare locatie (niet op de kaart)")
        delen.append("\n".join(telling))
        if self._afgekeurd:
            delen.append(self._tekst_afgekeurd())

        dubbel = merge_rapport.get("dubbel", 0)
        if dubbel:
            delen.append(
                f"{_getal(dubbel)} dubbele record(s) overgeslagen; "
                "het laatst opgehaalde record is steeds bewaard."
            )
        conflicten = merge_rapport.get("conflicten") or []
        if conflicten:
            voorbeelden = ", ".join(f"{nr} ({volg})" for nr, volg in conflicten[:MAX_GETOONDE_NAMEN])
            delen.append(
                f"{_getal(len(conflicten))} dubbele record(s) hebben hetzelfde tijdstip maar een "
                f"andere inhoud. Het eerst gelezen record is gebruikt: {voorbeelden}."
            )

        hersteld = len(self._herstelde_verzoeken)
        if hersteld:
            delen.append(
                f"{_getal(hersteld)} geometrie(ën) met topologische fouten zijn automatisch hersteld."
            )

        bestanden = sorted({laag.bestand for laag in lagen})
        delen.append("Uitvoer in " + doelmap + ":\n" + "\n".join(f"  • {naam}" for naam in bestanden))
        if self._qml_paths:
            names = "\n".join(f"  • {os.path.basename(p)}" for p in self._qml_paths)
            delen.append(f"Stijlbestanden opgeslagen naast het uitvoerbestand:\n{names}")
        if stijlfouten:
            delen.append(
                "Let op: niet alle stijlen zijn opgeslagen. De gegevens zelf zijn volledig.\n"
                + "\n".join(f"  {fout}" for fout in stijlfouten[:MAX_GETOONDE_NAMEN])
            )
        return "\n\n".join(delen)

    # -- geometrie --------------------------------------------------------------

    def _keur_af(self, verzoeknummer, reden):
        """Noteer dat de geometrie van een verzoek niet bruikbaar is."""
        self._afgekeurd.setdefault(verzoeknummer, reden)
        return None

    def _make_valid_geom(self, geom, verzoeknummer=None):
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

            self._herstelde_verzoeken.add(verzoeknummer)
            return fixed
        return geom

    def _maak_geometrie(self, result, is_vlak, transform):
        """Bouw de geometrie van een verzoek in het doelstelsel.

        Een geometrie die niet te lezen is, leeg is of niet om te rekenen is
        naar het doelstelsel, komt niet in de uitvoer. Het verzoek wordt dan
        genoteerd met de reden en telt in de slotmelding mee als "zonder
        bruikbare locatie".

        :returns: een QgsGeometry, of ``None`` als de geometrie is afgekeurd.
        """
        nummer = result["verzoeknummer"]
        if nummer in self._afgekeurd:
            return None
        try:
            if is_vlak:
                wkt = multipolygon_parts_to_wkt(result["polygon_parts"])
            else:
                wkt = point_coords_to_wkt(result["point_coords"])
            geom = QgsGeometry.fromWkt(wkt)
        except (TypeError, ValueError, IndexError, KeyError):
            return self._keur_af(nummer, "de coördinaten zijn niet te lezen")
        if geom.isNull() or geom.isEmpty():
            return self._keur_af(nummer, "de geometrie is leeg of niet te lezen")
        if is_vlak:
            geom = self._make_valid_geom(geom, nummer)
        if transform is not None:
            try:
                uitkomst = geom.transform(transform)
            except QgsCsException:
                uitkomst = None
            if uitkomst != _TRANSFORMATIE_GELUKT:
                return self._keur_af(nummer, "omrekenen naar het gekozen coördinatenstelsel is mislukt")
        if geom.isEmpty() or not geom.boundingBox().isFinite():
            return self._keur_af(nummer, "de geometrie is na het omrekenen leeg of ongeldig")
        return geom

    def _kaartrijen(self, results, is_vlak, transform):
        """Rijen voor een hoofdlaag: per verzoek (geometrie, attributen)."""
        for r in results:
            geom = self._maak_geometrie(r, is_vlak, transform)
            if geom is not None:
                yield geom, r["attributes"]

    def _activiteitrijen(self, results, is_vlak, transform):
        """Rijen voor een activiteitenlaag: per huidige activiteit van een
        verzoek (geometrie van het verzoek, attributen van de activiteit)."""
        for r in results:
            rijen = activiteit_geometry_rows(r)
            if not rijen:
                continue
            geom = self._maak_geometrie(r, is_vlak, transform)
            if geom is None:
                continue
            for rij in rijen:
                yield QgsGeometry(geom), rij

    # -- output writing -----------------------------------------------------

    def write_outputs(self, results, output_path, file_type, target_crs,
                      write_details, write_activiteiten_layer, progress_callback=None):
        """Schrijf de uitvoerbestanden en geef terug wat er geschreven is.

        Deze functie schrijft alleen bestanden. Het vervangen van bestaande
        uitvoer, het opslaan van stijlen en het laden in het project gebeuren
        daarna (zie :meth:`_converteer`).

        :param output_path: het uitvoerpad; bij andere formaten dan
            GeoPackage komen er ``_vlakken`` en ``_punten`` achter de naam.
        :returns: lijst :class:`GeschrevenLaag`, met per laag het aantal
            geschreven objecten.
        :raises uitvoer.UitvoerFout: als een schrijfactie mislukt.
        """
        polygon_results = [r for r in results if r["geometry_type"] == "polygon"]
        point_results = [r for r in results if r["geometry_type"] == "point"]
        transform = self.get_transform(target_crs)
        lagen = []

        if file_type == "GeoPackage":
            gpkg_path = output_path if output_path.lower().endswith(".gpkg") else output_path + ".gpkg"
            bestand = os.path.basename(gpkg_path)

            # (laagnaam, wkb-type, velden, rijen, aantal rijen voor de voortgang,
            #  tekst, soort, is het een hoofdlaag)
            plan = []
            if polygon_results:
                plan.append((
                    "Verzoeken_vlakken", QgsWkbTypes.MultiPolygon, MAIN_FIELDS,
                    self._kaartrijen(polygon_results, True, transform), len(polygon_results),
                    "Vlakken wegschrijven", "vlak", True,
                ))
            if point_results:
                plan.append((
                    "Verzoeken_punten", QgsWkbTypes.Point, MAIN_FIELDS,
                    self._kaartrijen(point_results, False, transform), len(point_results),
                    "Punten wegschrijven", "punt", True,
                ))
            if write_details:
                plan.append((
                    "Proces_historie", QgsWkbTypes.NoGeometry, HISTORY_FIELDS,
                    ((None, rij) for r in results for rij in r["history"]),
                    sum(len(r["history"]) for r in results),
                    "Proceshistorie wegschrijven", "tabel", False,
                ))
                plan.append((
                    "Activiteiten", QgsWkbTypes.NoGeometry, ACTIVITEIT_FIELDS,
                    ((None, rij) for r in results for rij in r["activiteiten"]),
                    sum(len(r["activiteiten"]) for r in results),
                    "Activiteiten wegschrijven", "tabel", False,
                ))
            if write_activiteiten_layer:
                if polygon_results:
                    plan.append((
                        "Verzoeken_activiteiten_vlakken", QgsWkbTypes.MultiPolygon,
                        ACTIVITEIT_GEOMETRY_FIELDS,
                        self._activiteitrijen(polygon_results, True, transform),
                        sum(len(r["activiteiten_huidig"]) for r in polygon_results),
                        "Activiteiten-vlakken wegschrijven", "vlak", False,
                    ))
                if point_results:
                    plan.append((
                        "Verzoeken_activiteiten_punten", QgsWkbTypes.Point,
                        ACTIVITEIT_GEOMETRY_FIELDS,
                        self._activiteitrijen(point_results, False, transform),
                        sum(len(r["activiteiten_huidig"]) for r in point_results),
                        "Activiteiten-punten wegschrijven", "punt", False,
                    ))

            # De voortgang (50-95%) loopt mee met het werkelijke aantal rijen.
            voortgang = _Voortgang(progress_callback, sum(stap[4] for stap in plan))
            for nummer, (naam, wkb_type, velden, rijen, _n, tekst, soort, hoofdlaag) in enumerate(plan):
                voortgang.tekst = tekst
                aantal = self._schrijf_gpkg_laag(
                    gpkg_path, naam, wkb_type, velden, rijen, target_crs,
                    eerste_laag=(nummer == 0), voortgang=voortgang,
                )
                lagen.append(GeschrevenLaag(bestand, naam, naam, aantal, soort, hoofdlaag))

        else:
            # Andere formaten gaan via een geheugenlaag: een bestand voor de
            # vlakken en een voor de punten.
            ext = FILE_TYPE_EXTENSIONS.get(file_type, ".geojson")
            base = os.path.splitext(output_path)[0]
            rename_map = SHAPEFILE_RENAMES if file_type == "Shapefile" else None
            for deel, soort, groep in (("vlakken", "vlak", polygon_results), ("punten", "punt", point_results)):
                if not groep:
                    continue
                if progress_callback:
                    progress_callback(50 if soort == "vlak" else 75, f"{deel.capitalize()} wegschrijven...")
                layer, aantal = self._build_geometry_layer(groep, soort == "vlak", target_crs, transform, rename_map)
                path = f"{base}_{deel}{ext}"
                self._write_to_file(layer, path, file_type)
                lagen.append(GeschrevenLaag(
                    os.path.basename(path), None, f"DSO_verzoeken_{deel}", aantal, soort, True
                ))

        return lagen

    def _schrijf_gpkg_laag(self, gpkg_path, layer_name, wkb_type, field_defs, rijen,
                           target_crs, eerste_laag, voortgang):
        """Schrijf één laag in blokken naar het GeoPackage.

        :param rijen: iterator van ``(geometrie of None, attributen)``.
        :param eerste_laag: ``True`` voor de eerste laag, die het bestand
            aanmaakt.
        :returns: het aantal geschreven objecten.
        :raises uitvoer.UitvoerFout: als de schrijver een blok weigert of bij
            het afsluiten een fout meldt.
        """
        fields = _build_qgs_fields(field_defs)
        writer = _open_gpkg_writer(
            gpkg_path, layer_name, wkb_type, fields, target_crs, overwrite_file=eerste_laag
        )
        chunk = []
        aantal = 0
        fouttekst = None
        try:
            for geom, attributen in rijen:
                feat = QgsFeature(fields)
                if geom is not None:
                    feat.setGeometry(geom)
                feat.setAttributes(_attribute_values(field_defs, attributen))
                chunk.append(feat)
                aantal += 1
                if len(chunk) >= GPKG_CHUNK_SIZE:
                    _flush_chunk(writer, chunk, layer_name)
                voortgang.stap()
            _flush_chunk(writer, chunk, layer_name)
            _sluit_schrijver(writer, layer_name)
        except uitvoer.UitvoerFout as fout:
            fouttekst = str(fout)
        except Exception as fout:
            fouttekst = f"Schrijven naar laag '{layer_name}' is mislukt: {type(fout).__name__}: {fout}"
        finally:
            del writer  # sluit het GeoPackage, ook na een fout
        if fouttekst is not None:
            # Een nieuwe fout, zonder het spoor van de oude: dat spoor houdt de
            # schrijver vast, en dan blijft het bestand open tot na het
            # opruimen van de tijdelijke map.
            raise uitvoer.UitvoerFout(fouttekst)
        return aantal

    # -- stijlen en project ---------------------------------------------------

    def _stijlen_en_project(self, lagen, doelmap, file_type, use_scale_visibility, add_to_project):
        """Bewaar de stijlen in het GeoPackage en laad de lagen in het project.

        De stijlen worden altijd in het GeoPackage bewaard, ook als de lagen
        niet aan het project worden toegevoegd. Een fout bij een stijl breekt
        de conversie niet af; de gegevens staan dan al op hun plek.

        :returns: lijst met teksten over stijlen die niet zijn opgeslagen.
        """
        fouten = []
        for laag in lagen:
            is_kaartlaag = laag.soort in ("vlak", "punt")
            stijl_in_bestand = (file_type == "GeoPackage" and is_kaartlaag)
            if not add_to_project and not stijl_in_bestand:
                continue
            pad = os.path.join(doelmap, laag.bestand)
            uri = f"{pad}|layername={laag.laag}" if laag.laag else pad
            vl = QgsVectorLayer(uri, laag.naam, "ogr")
            if not vl.isValid():
                fouten.append(f"{laag.naam}: de laag is niet te openen")
                continue

            if add_to_project:
                if use_scale_visibility and laag.soort == "vlak":
                    vl.setMinimumScale(VISIBILITY_MAX_SCALE)
                    vl.setScaleBasedVisibility(True)
                QgsProject.instance().addMapLayer(vl)

            if stijl_in_bestand:
                fouten.extend(f"{laag.naam}, {fout}" for fout in save_styles_to_gpkg(vl, repaint=False))
            if add_to_project and is_kaartlaag:
                # Alle stijlen ook als benoemde stijlen op de laag registreren:
                # wisselen kan dan via rechtsklik op de laag -> Stijlen.
                if not register_layer_styles(vl):
                    fouten.append(f"{laag.naam}: de stijlen zijn niet op de laag gezet")
                vl.triggerRepaint()
        return fouten

    # -- andere formaten dan GeoPackage ---------------------------------------

    def _build_geometry_layer(self, results, is_vlak, target_crs, transform, rename_map):
        """Bouw een geheugenlaag voor uitvoer naar GeoJSON, Shapefile of GML.

        :returns: tuple ``(laag, aantal objecten)``.
        :raises uitvoer.UitvoerFout: als de laag de objecten niet aanneemt.
        """
        wkb = "MultiPolygon" if is_vlak else "Point"
        layer = QgsVectorLayer(f"{wkb}?crs={target_crs.authid()}", "temp", "memory")
        pr = layer.dataProvider()
        pr.addAttributes(_build_qgs_fields(MAIN_FIELDS, rename_map))
        layer.updateFields()

        features = []
        for geom, attributen in self._kaartrijen(results, is_vlak, transform):
            fet = QgsFeature(layer.fields())
            fet.setGeometry(geom)
            fet.setAttributes(_attribute_values(MAIN_FIELDS, attributen))
            features.append(fet)

        gelukt, _toegevoegd = pr.addFeatures(features)
        if not gelukt:
            raise uitvoer.UitvoerFout(
                f"De {'vlakken' if is_vlak else 'punten'} konden niet worden klaargezet: {pr.lastError()}"
            )
        layer.updateExtents()
        return layer, len(features)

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
            raise uitvoer.UitvoerFout(f"Schrijven naar {os.path.basename(path)} is mislukt: {message}")
