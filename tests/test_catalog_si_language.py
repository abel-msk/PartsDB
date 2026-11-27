"""Check localized SI presentation without changing catalog values on language switches."""
import tempfile
import unittest
from pathlib import Path
from PyQt6.QtCore import Qt, QRect
from PyQt6.QtWidgets import QStyleOptionViewItem, QStyledItemDelegate
from PyQt6.QtGui import QImage, QPainter
from ElConfig import ElConfig
from ElCommonUI import PartValuesDialog, SiUnitComboBox
from ElData.ElDBDataUnits import UnitsDataStore
from ElData.ElDBScheme import DBFactory, ELEMENT_FLD_NAMES
from ElMainWindow import MainWindow
from ElPartsTable import PartUnitDelegate
from tests.qt_support import application

app = application()


class CatalogSiLanguageTests(unittest.TestCase):
    """Exercise live catalog, search and selector localization using a disposable catalog.

    @attr window [MainWindow] Catalog UI connected to the language manager.
    @attr factory [DBFactory] Disposable inventory database.
    """

    def setUp(self):
        """Create a resistor card with a saved alias and English UI. @return [None]."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.factory = DBFactory(str(Path(folder.name)/'catalog.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.section = self.factory.appendType('Resistors', None, 3)
        self.part = self.factory.createPart(self.section, {'part_num':'R1', 'value':2, 'units':'kR'})
        config = ElConfig()
        config.filename = str(Path(folder.name)/'preferences.conf')
        config.set_value('language', 'en')
        self.window = MainWindow(self.factory, config)
        self.manager = self.window.languageManager
        self.addCleanup(self.manager.close)
        self.addCleanup(self.window.close)
        self.window.partsTable.loadData(self.section)
        self.store = UnitsDataStore(self.factory.scheme)
        _, self.units = self.store.sectionUnits(self.section.recId)
        self.kilo = next(unit for unit in self.units if unit[5] == 1000)
        self.column = ELEMENT_FLD_NAMES.index('units')-2

    def switch(self, language):
        """Switch UI language and dispatch Qt events. @param language [str] en/ru. @return [None]."""
        self.manager.setLanguage(language, persist=False)
        app.processEvents()

    def test_catalog_language_switch_repaints_without_changing_saved_units(self):
        """Refresh display roles immediately and retain raw values and model identity. @return [None]."""
        model = self.window.partsTable.tableModel
        index = model.index(0, self.column)
        raw = self.factory.scheme.loadPart(self.part.id)
        self.assertEqual(index.data(), self.kilo[3])
        self.assertEqual(index.data(Qt.ItemDataRole.EditRole), 'kR')
        self.switch('ru')
        self.assertIs(self.window.partsTable.tableModel, model)
        self.assertEqual(index.data(), self.kilo[4])
        self.assertEqual(index.data(Qt.ItemDataRole.EditRole), 'kR')
        self.switch('en')
        self.assertEqual(index.data(), self.kilo[3])
        self.assertEqual(self.factory.scheme.loadPart(self.part.id), raw)

    def test_search_units_follow_the_active_language(self):
        """Localize known aliases in catalog-wide results. @return [None]."""
        self.window.partsTable.loadSearchData(self.factory.search('R1'))
        model = self.window.partsTable.tableModel
        index = model.index(0, self.column)
        self.switch('ru')
        self.assertEqual(index.data(), self.kilo[4])
        self.switch('en')
        self.assertEqual(index.data(), self.kilo[3])
        self.assertEqual(index.data(Qt.ItemDataRole.EditRole), 'kR')

    def test_edit_combo_uses_one_localized_choice_and_preserves_selection(self):
        """Translate an open editor without duplicating aliases or changing unit identity. @return [None]."""
        view = self.window.partsTable.tableView
        model = view.model()
        index = model.index(0, self.column)
        delegate = PartUnitDelegate(view)
        editor = delegate.createEditor(view, QStyleOptionViewItem(), index)
        self.addCleanup(editor.close)
        delegate.setEditorData(editor, index)
        self.assertIsInstance(editor, SiUnitComboBox)
        self.assertEqual(editor.count(), len(self.units)+1)
        self.assertEqual(editor.currentText(), self.kilo[3])
        self.switch('ru')
        self.assertEqual(editor.currentText(), self.kilo[4])
        self.assertEqual(editor.currentData(), self.kilo[3])
        self.assertEqual([editor.itemText(i) for i in range(1, editor.count())],
                         [unit[4] or unit[3] for unit in sorted(self.units, key=lambda row: row[5])])
        delegate.setModelData(editor, model, index)
        self.assertEqual(model.parts[0]['reduced_val'], 2000)
        editor.selectValue('custom unit')
        self.switch('en')
        self.assertEqual(editor.currentText(), 'custom unit')

    def test_add_dialog_translates_units_without_losing_pending_selection(self):
        """Refresh dialog symbols and preserve the selected pending value. @return [None]."""
        dialog = PartValuesDialog(self.window, [self.section.getHeaders()['units']])
        self.addCleanup(dialog.close)
        editor = dialog.editors['units']
        editor.selectValue('kR')
        values = dialog.values()
        self.switch('ru')
        self.assertEqual(editor.currentText(), self.kilo[4])
        self.assertEqual(dialog.values(), values)
        self.assertEqual(editor.currentData(), self.kilo[3])

    def test_missing_localization_falls_back_to_english_and_unknown_text_is_retained(self):
        """Use English for absent language data. @return [None]."""
        unit = (*self.kilo[:4], '', *self.kilo[5:])
        markers = self.store.markerTranslations([unit], {})
        for language in ('ru', 'de', 'fr_FR'):
            self.assertEqual(self.store.displayMarker(unit[3], markers, language), unit[3])
        self.assertEqual(self.store.displayMarker('custom', markers, 'ru'), 'custom')

    def test_idle_si_cell_is_painted_as_plain_text_and_editing_opens_combo(self):
        """Render like a standard text cell and create a selector only on editing. @return [None]."""
        view = self.window.partsTable.tableView
        index = view.model().index(0, self.column)
        option = QStyleOptionViewItem()
        option.initFrom(view)
        option.rect = QRect(0, 0, 160, 30)
        option.widget = view
        pictures = []
        for delegate in (view.itemDelegateForIndex(index), QStyledItemDelegate(view)):
            picture = QImage(160, 30, QImage.Format.Format_ARGB32)
            picture.fill(Qt.GlobalColor.white)
            painter = QPainter(picture)
            delegate.paint(painter, option, index)
            painter.end()
            pictures.append(picture)
        self.assertEqual(pictures[0], pictures[1])
        self.assertEqual(view.findChildren(SiUnitComboBox), [])
        view.edit(index)
        app.processEvents()
        editors = view.findChildren(SiUnitComboBox)
        self.assertEqual(len(editors), 1)
        editor = editors[0]
        editor.selectValue('MR')
        pending = editor.currentData()
        self.switch('ru')
        self.assertEqual(editor.currentData(), pending)
        self.assertEqual(view.model().parts[0]['units'], 'kR')
