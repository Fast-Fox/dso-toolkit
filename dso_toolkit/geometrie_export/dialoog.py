# -*- coding: utf-8 -*-
"""
DSO toolkit - dialoogvenster "Locatiefilter exporteren".

Deze module bevat alleen schermcode: het dialoogvenster waarin de gebruiker
laag, exportmodus en outputmap kiest. De exportmodi zelf staan in
:mod:`exporteren`, de geometrieverwerking in :mod:`geojson_schrijver` en de
naamgeving in :mod:`naamgeving`. Het menu-item en de werkbalkknop staan in
plugin_main.py van de toolkit.

Alle Qt-imports lopen via ``qgis.PyQt``, zodat de code zowel op Qt5 als op
Qt6 kan draaien.
"""

import os

from qgis.PyQt.QtCore import QCoreApplication, QEventLoop, Qt
from qgis.PyQt.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from qgis.core import (
    Qgis, QgsCoordinateReferenceSystem, QgsFeatureRequest, QgsMapLayerProxyModel, QgsVectorLayer,
)
from qgis.gui import QgsFieldComboBox, QgsFileWidget, QgsMapLayerComboBox

from . import exporteren
from .geojson_schrijver import BESTANDSEXTENSIE, attribuut_naar_tekst
from .naamgeving import hoofdwaarden_met_duplicaten, sanitize_bestandsnaam

#: Titel van het dialoogvenster en van de meldingen.
VENSTERTITEL = "DSO toolkit - Locatiefilter exporteren"

#: Maximaal aantal namen dat in een melding wordt opgesomd.
MAX_NAMEN_IN_MELDING = 8

#: Aandeel van de voortgangsbalk voor het voorbereiden (de rest is schrijven).
VOORTGANG_VOORBEREIDEN = 60

# processEvents-vlag die het scherm bijwerkt maar muis en toetsenbord laat
# wachten. De schrijfwijze verschilt tussen Qt5 en Qt6.
_ZONDER_INVOER = getattr(QEventLoop, "ProcessEventsFlag", QEventLoop).ExcludeUserInputEvents

# Enkele opsommingen hebben in nieuwere QGIS-versies een andere plek. Beide
# varianten worden ondersteund.
try:
    _ALLEEN_POLYGOONLAGEN = Qgis.LayerFilter.PolygonLayer
except AttributeError:
    _ALLEEN_POLYGOONLAGEN = QgsMapLayerProxyModel.PolygonLayer

try:
    _ZONDER_GEOMETRIE = Qgis.FeatureRequestFlag.NoGeometry
except AttributeError:
    _ZONDER_GEOMETRIE = QgsFeatureRequest.NoGeometry

try:
    _MAP_KIEZEN = QgsFileWidget.StorageMode.GetDirectory
except AttributeError:
    _MAP_KIEZEN = QgsFileWidget.GetDirectory


class ExportDialoog(QDialog):
    """Dialoogvenster waarin de gebruiker laag, modus en outputmap kiest."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(VENSTERTITEL)
        self.setMinimumWidth(560)

        self._huidige_laag = None     # voor het (los)koppelen van selectiesignalen
        self._duplicaten = []         # waarden die als bestandsnaam dubbel voorkomen
        self._laatste_voortgang = -1  # laatst getoonde percentage
        self._bezig = False           # True zolang een export loopt

        self._bouw_interface()
        self._koppel_signalen()
        self._laag_gewijzigd(self.laag_combo.currentLayer())
        self._werk_zichtbaarheid_bij()

    # --- Opbouw van de interface --------------------------------------------

    def _bouw_interface(self):
        """Alle onderdelen aanmaken en in de lay-out plaatsen."""
        hoofd_layout = QVBoxLayout(self)

        # 1. Laagkeuze: alleen polygoonlagen uit het huidige project.
        hoofd_layout.addWidget(QLabel("Te exporteren laag (alleen polygoonlagen):"))
        self.laag_combo = QgsMapLayerComboBox()
        self.laag_combo.setFilters(_ALLEEN_POLYGOONLAGEN)
        hoofd_layout.addWidget(self.laag_combo)

        # 2. Alleen geselecteerde objecten (aangevinkt zodra er een selectie is).
        self.selectie_checkbox = QCheckBox("Alleen geselecteerde objecten exporteren")
        hoofd_layout.addWidget(self.selectie_checkbox)

        # 3. Exportmodus.
        modus_groep = QGroupBox("Exportmodus")
        modus_layout = QVBoxLayout(modus_groep)
        self.radio_samenvoegen = QRadioButton(
            "Alles samenvoegen tot één geometrie (één bestand)"
        )
        self.radio_splitsen = QRadioButton(
            "Splitsen op attribuut (één bestand per waarde of per object)"
        )
        self.radio_knippen = QRadioButton(
            "Knippen met een tweede laag (één bestand per knipvlak)"
        )
        self.radio_samenvoegen.setChecked(True)
        self.modus_knoppen = QButtonGroup(self)
        for knop in (self.radio_samenvoegen, self.radio_splitsen, self.radio_knippen):
            self.modus_knoppen.addButton(knop)
            modus_layout.addWidget(knop)
        hoofd_layout.addWidget(modus_groep)

        # 4. Bestandsnaam of basisnaam (modus 1 en 3).
        self.naam_rij = QWidget()
        naam_layout = QHBoxLayout(self.naam_rij)
        naam_layout.setContentsMargins(0, 0, 0, 0)
        self.naam_label = QLabel("Bestandsnaam:")
        naam_layout.addWidget(self.naam_label)
        self.naam_invoer = QLineEdit()
        self.naam_invoer.setPlaceholderText("Naam van het exportbestand (zonder extensie)")
        naam_layout.addWidget(self.naam_invoer)
        naam_layout.addWidget(QLabel(BESTANDSEXTENSIE))
        hoofd_layout.addWidget(self.naam_rij)

        # 5. Opties voor modus 2: splitsen op attribuut.
        self.splits_groep = QGroupBox("Splitsen op attribuut")
        splits_layout = QVBoxLayout(self.splits_groep)
        splits_layout.addWidget(QLabel("Veld met de bestandsnamen:"))
        self.veld_combo = QgsFieldComboBox()
        splits_layout.addWidget(self.veld_combo)
        self.duplicaat_label = QLabel("")
        self.duplicaat_label.setWordWrap(True)
        splits_layout.addWidget(self.duplicaat_label)
        splits_layout.addWidget(QLabel("Tweede veld (onderscheid bij dubbele waarden):"))
        self.tweede_veld_combo = QgsFieldComboBox()
        self.tweede_veld_combo.setAllowEmptyFieldName(True)
        self.tweede_veld_combo.setEnabled(False)
        splits_layout.addWidget(self.tweede_veld_combo)
        hoofd_layout.addWidget(self.splits_groep)

        # 6. Opties voor modus 3: knippen met een tweede laag.
        self.knip_groep = QGroupBox("Knippen met een tweede laag")
        knip_layout = QVBoxLayout(self.knip_groep)
        knip_layout.addWidget(QLabel("Kniplaag (alleen polygoonlagen):"))
        self.kniplaag_combo = QgsMapLayerComboBox()
        self.kniplaag_combo.setFilters(_ALLEEN_POLYGOONLAGEN)
        knip_layout.addWidget(self.kniplaag_combo)
        knip_layout.addWidget(QLabel("Veld uit de kniplaag voor de naamgeving:"))
        self.knipveld_combo = QgsFieldComboBox()
        knip_layout.addWidget(self.knipveld_combo)
        self.rest_checkbox = QCheckBox(
            "Geometrie buiten de knipvlakken exporteren (bestand zonder toevoeging)"
        )
        self.rest_checkbox.setChecked(True)
        knip_layout.addWidget(self.rest_checkbox)
        hoofd_layout.addWidget(self.knip_groep)

        # 7. Outputmap.
        hoofd_layout.addWidget(QLabel("Outputmap:"))
        self.map_kiezer = QgsFileWidget()
        self.map_kiezer.setStorageMode(_MAP_KIEZEN)
        self.map_kiezer.setDialogTitle("Kies de outputmap")
        hoofd_layout.addWidget(self.map_kiezer)

        # 8. Voortgang en statusmelding.
        self.voortgangsbalk = QProgressBar()
        self.voortgangsbalk.setRange(0, 100)
        self.voortgangsbalk.setValue(0)
        hoofd_layout.addWidget(self.voortgangsbalk)
        self.status_label = QLabel("")
        self.status_label.setWordWrap(True)
        hoofd_layout.addWidget(self.status_label)

        # 9. Knoppen.
        knoppen_layout = QHBoxLayout()
        knoppen_layout.addStretch()
        self.export_knop = QPushButton("Exporteren")
        self.sluit_knop = QPushButton("Sluiten")
        knoppen_layout.addWidget(self.export_knop)
        knoppen_layout.addWidget(self.sluit_knop)
        hoofd_layout.addLayout(knoppen_layout)

    def _koppel_signalen(self):
        """Signalen van de onderdelen aan hun afhandeling koppelen."""
        self.laag_combo.layerChanged.connect(self._laag_gewijzigd)
        self.kniplaag_combo.layerChanged.connect(self._kniplaag_gewijzigd)
        self.veld_combo.fieldChanged.connect(self._controleer_duplicaten)
        self.selectie_checkbox.toggled.connect(self._controleer_duplicaten)
        for knop in (self.radio_samenvoegen, self.radio_splitsen, self.radio_knippen):
            knop.toggled.connect(self._werk_zichtbaarheid_bij)
        self.export_knop.clicked.connect(self._start_export)
        self.sluit_knop.clicked.connect(self.close)

    # --- Reageren op wijzigingen ---------------------------------------------

    def _werk_zichtbaarheid_bij(self, *args):
        """Toon alleen de opties die bij de gekozen modus horen."""
        samenvoegen = self.radio_samenvoegen.isChecked()
        splitsen = self.radio_splitsen.isChecked()
        knippen = self.radio_knippen.isChecked()

        self.naam_rij.setVisible(samenvoegen or knippen)
        self.naam_label.setText("Basisnaam:" if knippen else "Bestandsnaam:")
        self.splits_groep.setVisible(splitsen)
        self.knip_groep.setVisible(knippen)

        if splitsen:
            self._controleer_duplicaten()
        self.adjustSize()

    def _laag_gewijzigd(self, laag):
        """Bij een andere bronlaag: naam, veldkeuzes en selectie bijwerken."""
        if self._huidige_laag is not None:
            try:
                self._huidige_laag.selectionChanged.disconnect(self._selectie_gewijzigd)
            except (TypeError, RuntimeError):
                pass  # laag is verwijderd of het signaal was al losgekoppeld

        self._huidige_laag = laag if isinstance(laag, QgsVectorLayer) else None

        if self._huidige_laag is None:
            self.naam_invoer.setText("")
            self.veld_combo.setLayer(None)
            self.tweede_veld_combo.setLayer(None)
            self.selectie_checkbox.setEnabled(False)
            self.selectie_checkbox.setChecked(False)
            return

        self._huidige_laag.selectionChanged.connect(self._selectie_gewijzigd)
        self.naam_invoer.setText(sanitize_bestandsnaam(self._huidige_laag.name()))
        self.veld_combo.setLayer(self._huidige_laag)
        self.tweede_veld_combo.setLayer(self._huidige_laag)
        # De bronlaag mag niet ook de kniplaag zijn. Daarna de veldkeuze van de
        # kniplaag uitdrukkelijk gelijkzetten: de keuzelijst meldt een andere
        # laag niet in elke situatie zelf.
        self.kniplaag_combo.setExceptedLayerList([self._huidige_laag])
        self._kniplaag_gewijzigd(self.kniplaag_combo.currentLayer())
        self._selectie_gewijzigd()

    def _kniplaag_gewijzigd(self, laag):
        """Bij een andere kniplaag: de veldkeuze voor de naamgeving bijwerken."""
        self.knipveld_combo.setLayer(laag if isinstance(laag, QgsVectorLayer) else None)

    def _selectie_gewijzigd(self, *args):
        """Vink 'alleen selectie' aan zodra er een selectie is.

        De gebruiker kan het vinkje daarna zelf uitzetten. Omdat een andere
        selectie ook andere dubbele waarden kan geven, wordt die controle
        hier opnieuw gedaan.
        """
        heeft_selectie = (
            self._huidige_laag is not None
            and self._huidige_laag.selectedFeatureCount() > 0
        )
        self.selectie_checkbox.setEnabled(heeft_selectie)
        self.selectie_checkbox.setChecked(heeft_selectie)
        self.selectie_checkbox.setToolTip(
            "" if heeft_selectie
            else "Er zijn geen objecten geselecteerd in de gekozen laag."
        )
        self._controleer_duplicaten()

    def _controleer_duplicaten(self, *args):
        """Bepaal of het gekozen splitsveld dubbele waarden bevat.

        Bij dubbele waarden wordt het tweede veld actief en legt het label
        uit wat de keuze betekent; anders blijft het tweede veld grijs.
        """
        self._duplicaten = []
        if not self.radio_splitsen.isChecked():
            return

        veld = self.veld_combo.currentField()
        veld_index = (
            self._huidige_laag.fields().indexOf(veld)
            if self._huidige_laag is not None and veld else -1
        )
        if veld_index < 0:
            self.duplicaat_label.setText("")
            self.tweede_veld_combo.setEnabled(False)
            return

        # Alleen dit ene attribuut ophalen, zonder geometrie: ook bij grote
        # lagen snel.
        verzoek = (
            QgsFeatureRequest()
            .setFlags(_ZONDER_GEOMETRIE)
            .setSubsetOfAttributes([veld_index])
        )
        if self._alleen_selectie():
            features = self._huidige_laag.getSelectedFeatures(verzoek)
        else:
            features = self._huidige_laag.getFeatures(verzoek)
        self._duplicaten = hoofdwaarden_met_duplicaten(
            attribuut_naar_tekst(f[veld]) for f in features
        )

        if self._duplicaten:
            voorbeelden = ", ".join(self._duplicaten[:MAX_NAMEN_IN_MELDING])
            if len(self._duplicaten) > MAX_NAMEN_IN_MELDING:
                voorbeelden += ", ..."
            self.duplicaat_label.setText(
                f"Let op: {len(self._duplicaten)} waarde(n) komen meerdere keren "
                f"voor ({voorbeelden}).\n"
                "Zonder tweede veld worden objecten met dezelfde waarde "
                "samengevoegd tot één bestand.\n"
                "Met een tweede veld krijgt elk object een eigen bestand: de "
                "tweede waarde komt tussen haakjes achter de naam, en bij een "
                "gelijke combinatie volgt -1, -2."
            )
            self.tweede_veld_combo.setEnabled(True)
        else:
            self.duplicaat_label.setText(
                "Geen dubbele waarden gevonden; een tweede veld is niet nodig."
            )
            self.tweede_veld_combo.setEnabled(False)
            self.tweede_veld_combo.setField("")

    def _alleen_selectie(self):
        """Geef terug of alleen de geselecteerde objecten worden geëxporteerd."""
        return self.selectie_checkbox.isEnabled() and self.selectie_checkbox.isChecked()

    # --- Hulpmiddelen -----------------------------------------------------------

    def _toon_voortgang(self, percentage, tekst=None):
        """Werk de voortgangsbalk en de statusregel bij.

        Het venster wordt alleen ververst als het hele percentage of de
        tekst verandert; bij grote lagen komt deze functie per object langs.
        """
        percentage = int(percentage)
        if percentage == self._laatste_voortgang and (
            tekst is None or tekst == self.status_label.text()
        ):
            return
        self._laatste_voortgang = percentage
        self.voortgangsbalk.setValue(percentage)
        if tekst is not None:
            self.status_label.setText(tekst)
        # Alleen het scherm bijwerken. Muisklikken en toetsen wachten tot de
        # export klaar is, zodat de gebruiker tussendoor geen laag kan
        # wijzigen of een tweede export kan starten.
        QCoreApplication.processEvents(_ZONDER_INVOER)

    def _meld(self, tekst):
        """Toon een statusmelding onder de voortgangsbalk."""
        self.status_label.setText(tekst)
        QCoreApplication.processEvents(_ZONDER_INVOER)

    def _fout(self, tekst):
        """Toon een foutmelding in een venster en in de statusregel."""
        self.voortgangsbalk.setValue(0)
        self._laatste_voortgang = -1
        self._meld(tekst)
        QMessageBox.warning(self, VENSTERTITEL, tekst)

    def _vraag(self, tekst):
        """Stel een ja/nee-vraag; geeft ``True`` terug bij ja."""
        antwoord = QMessageBox.question(
            self,
            VENSTERTITEL,
            tekst,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return antwoord == QMessageBox.StandardButton.Yes

    def _bron_features(self, laag):
        """Geef (objecten, aantal) van de bronlaag, rekening houdend met de selectie."""
        if self._alleen_selectie():
            return laag.getSelectedFeatures(), laag.selectedFeatureCount()
        return laag.getFeatures(), laag.featureCount()

    def _mag_overschrijven(self, paden):
        """Vraag één keer toestemming voor alle doelbestanden die al bestaan."""
        bestaand = [pad for pad in paden if os.path.exists(pad)]
        if not bestaand:
            return True

        opsomming = "\n".join(os.path.basename(pad) for pad in bestaand[:MAX_NAMEN_IN_MELDING])
        if len(bestaand) > MAX_NAMEN_IN_MELDING:
            opsomming += f"\n... en nog {len(bestaand) - MAX_NAMEN_IN_MELDING} bestanden"
        return self._vraag(
            f"{len(bestaand)} doelbestand(en) bestaan al in de outputmap:\n\n"
            f"{opsomming}\n\nOverschrijven?"
        )

    # --- Invoer controleren -------------------------------------------------------

    def _controleer_invoer(self):
        """Controleer de invoer die voor elke modus geldt.

        :returns: tuple ``(laag, outputmap)``, of ``None`` als er iets
            ontbreekt (de melding is dan al getoond).
        """
        laag = self.laag_combo.currentLayer()
        if not isinstance(laag, QgsVectorLayer):
            self._fout("Kies eerst een polygoonlaag om te exporteren.")
            return None
        if not laag.crs().isValid():
            self._fout(
                "De gekozen laag heeft geen geldig CRS. Stel eerst het juiste "
                "CRS in via de laageigenschappen."
            )
            return None

        outputmap = self.map_kiezer.filePath().strip()
        if not outputmap:
            self._fout("Kies eerst een outputmap.")
            return None
        if not os.path.isdir(outputmap):
            self._fout("De gekozen outputmap bestaat niet.")
            return None
        if not os.access(outputmap, os.W_OK):
            self._fout("Er kan niet geschreven worden in de gekozen outputmap.")
            return None
        return laag, outputmap

    def _lees_basisnaam(self):
        """Lees de bestands- of basisnaam; ``None`` als het veld leeg is."""
        if not self.naam_invoer.text().strip():
            self._fout("Vul een bestandsnaam in.")
            return None
        return sanitize_bestandsnaam(self.naam_invoer.text())

    # --- Exporteren ---------------------------------------------------------------

    def _start_export(self):
        """Voer de export uit voor de gekozen modus.

        Tijdens het werk is het venster geblokkeerd; een tweede start wordt
        genegeerd. Het coördinatenstelsel van de laag wordt bij de start
        vastgelegd en tot het einde gebruikt.
        """
        if self._bezig:
            return
        invoer = self._controleer_invoer()
        if invoer is None:
            return
        laag, outputmap = invoer

        # Eerst de invoer voor de gekozen modus controleren (met eventuele
        # vragen aan de gebruiker); pas daarna begint het rekenwerk.
        taak = self._kies_taak(laag)
        if taak is None:
            return

        bron_crs = QgsCoordinateReferenceSystem(laag.crs())  # eigen kopie
        self._bezig = True
        self._laatste_voortgang = -1
        self.voortgangsbalk.setValue(0)
        self.export_knop.setEnabled(False)
        try:
            voorbereiding = self._met_wachtcursor(
                taak, lambda fractie, tekst: self._toon_voortgang(
                    fractie * VOORTGANG_VOORBEREIDEN, tekst)
            )
            if voorbereiding is not None:
                self._schrijf_en_meld(voorbereiding, bron_crs, outputmap)
        finally:
            # Klikken die tijdens het werk zijn gedaan nu afhandelen, terwijl
            # de knop nog uit staat. Anders starten ze alsnog een export.
            QCoreApplication.processEvents()
            self.export_knop.setEnabled(True)
            self._bezig = False

    def _met_wachtcursor(self, functie, *argumenten):
        """Voer rekenwerk uit met een wachtcursor.

        Een onverwachte fout wordt als melding getoond in plaats van als
        Python-foutvenster; de functie geeft dan ``None`` terug.
        """
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return functie(*argumenten)
        except exporteren.GeometrieFout as fout:
            QApplication.restoreOverrideCursor()
            self._fout(f"De export is gestopt: {fout}. Er zijn geen bestanden gewijzigd.")
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            return None
        except Exception as fout:
            QApplication.restoreOverrideCursor()
            self._fout(f"De export is gestopt door een onverwachte fout: {fout}")
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            return None
        finally:
            QApplication.restoreOverrideCursor()

    def _kies_taak(self, laag):
        """Controleer de invoer van de gekozen modus en geef het rekenwerk terug.

        :returns: een functie ``taak(voortgang)`` die een
            ``exporteren.Voorbereiding`` oplevert, of ``None`` als de invoer
            niet compleet is of de gebruiker afbreekt (de melding is dan al
            getoond).
        """
        if self.radio_samenvoegen.isChecked():
            naam = self._lees_basisnaam()
            if naam is None:
                return None
            features, totaal = self._bron_features(laag)
            return lambda voortgang: exporteren.bereid_samenvoegen(
                features, totaal, naam, voortgang)

        if self.radio_splitsen.isChecked():
            veld = self.veld_combo.currentField()
            if not veld:
                self._fout("Kies eerst het veld met de bestandsnamen.")
                return None
            self._controleer_duplicaten()
            tweede_veld = (
                self.tweede_veld_combo.currentField()
                if self.tweede_veld_combo.isEnabled() else ""
            )
            if tweede_veld == veld:
                self._fout("Het tweede veld moet een ander veld zijn dan het eerste.")
                return None
            if self._duplicaten and not tweede_veld and not self._vraag(
                f"Het veld '{veld}' bevat {len(self._duplicaten)} dubbele "
                "waarde(n) en er is geen tweede veld gekozen.\n\n"
                "Objecten met dezelfde waarde worden dan samengevoegd tot één "
                "bestand. Doorgaan?"
            ):
                self._meld("Export geannuleerd.")
                return None
            features, totaal = self._bron_features(laag)
            return lambda voortgang: exporteren.bereid_splitsen(
                features, totaal, veld, tweede_veld or None, voortgang)

        basisnaam = self._lees_basisnaam()
        if basisnaam is None:
            return None
        kniplaag = self.kniplaag_combo.currentLayer()
        if not isinstance(kniplaag, QgsVectorLayer):
            self._fout("Kies eerst een kniplaag.")
            return None
        if kniplaag.id() == laag.id():
            self._fout("De kniplaag moet een andere laag zijn dan de bronlaag.")
            return None
        if not kniplaag.crs().isValid():
            self._fout("De kniplaag heeft geen geldig CRS.")
            return None
        knipveld = self.knipveld_combo.currentField()
        if not knipveld:
            self._fout("Kies eerst het veld uit de kniplaag voor de naamgeving.")
            return None
        features, totaal = self._bron_features(laag)
        # De kniplaag wordt altijd volledig gebruikt; de selectie geldt
        # alleen voor de bronlaag.
        met_rest = self.rest_checkbox.isChecked()
        # Alles wat de taak nodig heeft, wordt hier vastgelegd; tijdens het
        # rekenen worden de lagen zelf niet meer geraadpleegd.
        bron_crs = QgsCoordinateReferenceSystem(laag.crs())
        knip_crs = QgsCoordinateReferenceSystem(kniplaag.crs())
        knip_features, knip_totaal = kniplaag.getFeatures(), kniplaag.featureCount()
        return lambda voortgang: exporteren.bereid_knippen(
            features, totaal, bron_crs,
            knip_features, knip_totaal, knip_crs,
            knipveld, basisnaam, met_rest, voortgang,
        )

    def _schrijf_en_meld(self, voorbereiding, bron_crs, outputmap):
        """Vraag zo nodig om overschrijven, schrijf de bestanden en meld het resultaat.

        :param bron_crs: het coördinatenstelsel van de bronlaag zoals het bij
            de start van de export was.
        """
        if not voorbereiding.gebieden:
            oorzaak = (
                "Geen enkel knipvlak overlapt met de bronlaag."
                if voorbereiding.zonder_overlap
                else "Er is geen bruikbare polygoongeometrie gevonden."
            )
            self._fout(f"{oorzaak} Er zijn geen bestanden aangemaakt.")
            return

        if not self._mag_overschrijven(exporteren.doelpaden(voorbereiding, outputmap)):
            self.voortgangsbalk.setValue(0)
            self._meld("Export geannuleerd; er is niets overschreven.")
            return

        def voortgang(fractie, tekst):
            self._toon_voortgang(
                VOORTGANG_VOORBEREIDEN + fractie * (100 - VOORTGANG_VOORBEREIDEN), tekst
            )

        resultaat = self._met_wachtcursor(
            exporteren.schrijf, voorbereiding, outputmap, bron_crs, voortgang
        )
        if resultaat is None:
            return
        self._toon_voortgang(100)
        self._meld(self._samenvatting(voorbereiding, resultaat, outputmap))

    @staticmethod
    def _samenvatting(voorbereiding, resultaat, outputmap):
        """Stel de slotmelding samen uit de voorbereiding en het schrijfresultaat."""
        regels = [
            f"Klaar. {len(resultaat.geschreven)} bestand(en) geschreven en "
            f"gecontroleerd in:\n{outputmap}"
        ]
        if voorbereiding.rest_aanwezig is True:
            regels.append("Daarvan is één het restbestand buiten de knipvlakken.")
        elif voorbereiding.rest_aanwezig is False:
            regels.append("Er was geen geometrie buiten de knipvlakken.")
        if voorbereiding.zonder_overlap:
            regels.append(
                f"{voorbereiding.zonder_overlap} knipvlak(ken) zonder overlap met "
                "de bron: geen bestand aangemaakt."
            )
        if voorbereiding.overgeslagen:
            regels.append(
                f"{voorbereiding.overgeslagen} object(en) in de bronlaag zonder "
                "bruikbare polygoongeometrie zijn overgeslagen."
            )
        if voorbereiding.overgeslagen_kniplaag:
            regels.append(
                f"{voorbereiding.overgeslagen_kniplaag} object(en) in de kniplaag "
                "zonder bruikbare polygoongeometrie zijn overgeslagen."
            )
        if resultaat.fouten:
            regels.append("Fouten:")
            regels.extend(resultaat.fouten[:MAX_NAMEN_IN_MELDING])
            if len(resultaat.fouten) > MAX_NAMEN_IN_MELDING:
                regels.append(f"... en nog {len(resultaat.fouten) - MAX_NAMEN_IN_MELDING}")
        return "\n".join(regels)
