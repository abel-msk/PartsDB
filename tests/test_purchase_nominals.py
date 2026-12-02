"""Preserve project-scale purchase nominal fields while storing separate reduced SI values."""
import tempfile
import unittest
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QMainWindow, QStyleOptionViewItem
from ElData.ElDBScheme import DBFactory
from ElData.ElDBDataUnits import UnitsDataStore
from ElData import ElDBDataParts, ElDBDataProj
from ElPluginMgr.repository import ProjectRepository
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject, Nominal
from ElParts import Ui_MainWindow
from ElPurchaseWindow import PurchaseWindow
from tests.qt_support import application

app = application()


class PurchaseNominalTests(unittest.TestCase):
    """Exercise original-scale parsing and real purchase draft persistence on temporary databases.

    @attr factory [DBFactory] Disposable catalog.
    @attr store [UnitsDataStore] SI references and reduced-value calculation.
    @attr capacitor [Type] Destination section with farad-based SI references.
    @attr resistor [Type] Destination section with ohm-based SI references.
    """

    def setUp(self):
        """Create sections and project data access without reading the personal stock database.

        @return [None] Register temporary file and database cleanup.
        """
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.factory = DBFactory(str(Path(folder.name) / 'purchases.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.store = UnitsDataStore(self.factory.scheme)
        self.capacitor = self.factory.appendType('Capacitors', None, 2)
        self.resistor = self.factory.appendType('Resistors', None, 3)
        self.repo = ProjectRepository(self.factory.scheme)
        for section in (self.capacitor, self.resistor):
            headers = section.refreshHeaders()
            for field in ('value', 'units'):
                headers[field]['hidden'] = False
                headers[field]['is_key'] = True
                headers[field]['auto_si'] = field == 'units'
                headers[field].save()

    def controller(self):
        """Attach purchase controls to the generated form.

        @return [PurchaseWindow] Controller using only the disposable catalog.
        """
        window = QMainWindow()
        ui = Ui_MainWindow()
        ui.setupUi(window)
        for name, widget in vars(ui).items():
            setattr(window, name, widget)
        self.addCleanup(window.close)
        return PurchaseWindow(self.factory, window)

    def addProject(self, name, raw, value, unit, part_id=None):
        """Import one source requirement and reserve it.

        @param name [str] Unique project name and source.
        @param raw [str] Original nominal spelling.
        @param value [str] Imported normalized numeric nominal.
        @param unit [str] Imported normalized unit.
        @param part_id [int, None] Optional shared stock match.
        @return [int] Reserved project ID.
        """
        project = self.repo.save(ImportedProject(name, components=[ImportedComponent(
            name, 'C1', kind='capacitor', value_raw=raw, nominal=Nominal(value, unit), footprint='0603')]),
            'test', '/tmp/' + name)
        if part_id is not None:
            self.repo.set_match(self.repo.components(project)[0]['id'], part_id)
        self.factory.scheme.setProjectReserved(project, True)
        return project

    def test_parse_original_prefixes_and_calculate_reduced_values_separately(self):
        """Check capacitance prefixes, comma decimals, micro glyphs and resistor notation.

        @return [None] Keep displayed/saved magnitudes in the original unit scale.
        """
        cases = [
            (self.capacitor, '100nF', '0.0000001', 'F', ('100', 'nF'), 1e-7),
            (self.capacitor, '0.1uF', '0.0000001', 'F', ('0.1', 'uF'), 1e-7),
            (self.capacitor, '100n', '0.0000001', 'F', ('100', 'nF'), 1e-7),
            (self.capacitor, '4,7µF', '0.0000047', 'F', ('4,7', 'µF'), 4.7e-6),
            (self.capacitor, '1мкФ', '0.000001', 'F', ('1', 'мкФ'), 1e-6),
            (self.resistor, '4k7', '4700', 'ohm', ('4.7', 'k'), 4700),
            (self.resistor, '10k', '10', 'kR', ('10', 'kR'), 10000),
            (self.resistor, '10mR', '0.01', 'ohm', ('10', 'mR'), 0.01),
            (self.resistor, '10M', '10000000', 'ohm', ('10', 'M'), 1e7),
        ]
        for section, raw, value, unit, expected, reduced in cases:
            with self.subTest(raw=raw):
                pair = self.store.projectNominal(dict(value_raw=raw, nominal_value=value, nominal_unit=unit), section.recId)
                self.assertEqual(pair, expected)
                normalized = self.store.normalizePart(dict(type_id=section.recId, value=pair[0], units=pair[1]))
                self.assertEqual((normalized['value'], normalized['units']), expected)
                self.assertAlmostEqual(normalized['reduced_val'], reduced)

    def test_original_capacitor_scale_is_displayed_edited_and_saved(self):
        """Run the actual draft and Save command with a normalized project nominal.

        @return [None] Store 100 nF and reduced 1e-7 F, preserving the project snapshot.
        """
        project = self.addProject('capacitor-source', '100nF', '0.0000001', 'F')
        controller = self.controller()
        controller.refreshPurchases()
        controller.ui.purchase_tbl.setCurrentIndex(controller.purchaseModel.index(0, 0))
        self.assertEqual(controller.purchaseDraftValues()['value'], '100')
        self.assertEqual(controller.purchaseDraftValues()['units'], 'nF')
        controller.retranslate()
        self.assertEqual(controller.purchaseDraftValues()['value'], '100')
        rows = {controller.purchasePropertiesModel.item(row).data(Qt.ItemDataRole.UserRole)[1]: row
                for row in range(controller.purchasePropertiesModel.rowCount())}
        delegate = controller.purchasePropertyDelegate
        editor = delegate.createEditor(controller.ui.purch_part_tbl, QStyleOptionViewItem(),
                                       controller.purchasePropertiesModel.index(rows['units'], 1))
        delegate.setEditorData(editor, controller.purchasePropertiesModel.index(rows['units'], 1))
        delegate.setModelData(editor, controller.purchasePropertiesModel, controller.purchasePropertiesModel.index(rows['units'], 1))
        self.assertEqual(controller.purchaseDraftValues()['units'], 'nF')
        editor.deleteLater()
        controller.ui.save_part_cmd.click()
        part_id = next(iter(self.repo.matches(project).values()))['part_id']
        part = self.factory.loadElementById(part_id)
        self.assertEqual(part['value'], 100)
        self.assertEqual(part['units'], 'nF')
        self.assertAlmostEqual(part['reduced_val'], 1e-7)
        self.assertEqual(part['reduced_val_units'], 'F')
        component = self.repo.components(project)[0]
        self.assertEqual((component['value_raw'], component['nominal_value'], component['nominal_unit']),
                         ('100nF', '0.0000001', 'F'))

    def test_combined_purchase_uses_first_project_scale_instead_of_stock_scale(self):
        """Retain the first project's unit when equivalent values share one stock card.

        @return [None] Rebind all sources to a new original-scale card without changing the old card.
        """
        stock = self.factory.createPart(self.capacitor, dict(value=100000, units='pF', quantity=0))
        first = self.addProject('first-project', '100nF', '0.0000001', 'F', stock.id)
        second = self.addProject('second-project', '0.1uF', '0.0000001', 'F', stock.id)
        purchase = ElDBDataProj.groupedPurchases(self.factory)[0]
        self.assertEqual(len(purchase['sources']), 2)
        self.assertEqual(ElDBDataParts.purchaseNominal(self.factory, purchase, self.capacitor.recId),
                         {'value': '100', 'units': 'nF'})
        controller = self.controller()
        controller.refreshPurchases()
        controller.ui.purchase_tbl.setCurrentIndex(controller.purchaseModel.index(0, 0))
        self.assertEqual(controller.purchaseDraftValues()['value'], '100')
        self.assertEqual(controller.purchaseDraftValues()['units'], 'nF')
        controller.setPurchaseSection(self.capacitor.recId)
        self.assertEqual(controller.purchaseDraftValues()['units'], 'nF')
        controller.ui.save_part_cmd.click()
        new_id = next(iter(self.repo.matches(first).values()))['part_id']
        self.assertEqual(next(iter(self.repo.matches(second).values()))['part_id'], new_id)
        saved = self.factory.loadElementById(new_id)
        self.assertEqual((saved['value'], saved['units']), (100, 'nF'))
        original = self.factory.loadElementById(stock.id)
        self.assertEqual((original['value'], original['units']), (100000, 'pF'))

    def test_hidden_unit_column_does_not_drop_original_scale_on_save(self):
        """Keep source units when the section hides their editor.

        @return [None] Save the original prefix and correct reduced value without exposing hidden columns.
        """
        self.addProject('hidden-units', '100nF', '0.0000001', 'F')
        headers = self.capacitor.refreshHeaders()
        headers['units']['hidden'] = True
        headers['units'].save()
        controller = self.controller()
        controller.refreshPurchases()
        controller.ui.purchase_tbl.setCurrentIndex(controller.purchaseModel.index(0, 0))
        self.assertNotIn('units', controller.purchaseDraftValues())
        controller.ui.save_part_cmd.click()
        part_id = ElDBDataProj.groupedPurchases(self.factory)[0]['part_id']
        saved = self.factory.loadElementById(part_id)
        self.assertEqual((saved['value'], saved['units']), (100, 'nF'))
        self.assertAlmostEqual(saved['reduced_val'], 1e-7)
