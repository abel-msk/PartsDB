"""Manual project matching and reusable section pickers use disposable databases."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import Qt, QRect
from PyQt6.QtGui import QImage, QPainter, QColor
from PyQt6.QtWidgets import QMessageBox, QStyleOptionViewItem
from ElConfig import ElConfig
from ElData.ElDBScheme import DBFactory
from ElHdrEditDialog import HeaderEditDialog
from ElMainWindow import MainWindow
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject
from ElPluginMgr.repository import ProjectRepository
from tests.qt_support import application

app = application()


class ProjectSelectorTests(unittest.TestCase):
    """Exercise sidebar state, confirmed links, vetoes and width persistence.

    @attr factory [DBFactory] Disposable catalog factory.
    @attr window [MainWindow] Complete application using a temporary configuration.
    """

    def setUp(self):
        """Create two catalog cards, a nested section and an imported position."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.factory = DBFactory(str(self.root / 'catalog.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.section = self.factory.appendType('Root', None, 3)
        self.child = self.factory.appendType('Child', self.section, 3)
        headers = self.child.refreshHeaders()
        for field in ('part_num', 'value', 'units', 'description'):
            header = headers[field]
            header['hidden'] = field == 'description'
            header['is_key'] = field in ('part_num', 'value')
            header['position'] = ('part_num', 'value', 'units', 'description').index(field)
            header.save()
        self.first = self.factory.createPart(self.child, {'part_num': 'First', 'value': 1, 'units': 'kR', 'description': 'hidden'})
        self.second = self.factory.createPart(self.child, {'part_num': 'Second', 'value': 2, 'units': 'kR'})
        self.repo = ProjectRepository(self.factory.scheme)
        self.project_id = self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='missing')]), 'test', 'file:///tmp/sidebar')
        self.component_id = self.repo.components(self.project_id)[0]['id']
        self.config = ElConfig()
        self.config.filename = str(self.root / 'test.conf')
        self.config.set_value('language', 'en')
        self.window = MainWindow(self.factory, self.config)
        self.addCleanup(self.window.languageManager.close)
        self.addCleanup(self.window.close)
        self.controller = self.window.projWindow

    def choose(self, part):
        """Select a stock card. @param part [Part] Card in the child section."""
        self.controller.sectionSelector.select(self.child.recId)
        for row in range(self.controller.catalogModel.rowCount()):
            index = self.controller.catalogModel.index(row, 0)
            if index.data(Qt.ItemDataRole.UserRole).id == part.id:
                self.window.parts_list.setCurrentIndex(index)
                return
        self.fail('Catalog card missing')

    def test_keys_properties_link_and_row_synchronization(self):
        """Join keys, hide private fields and persist a link from the component table."""
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 2))
        self.assertEqual(self.window.section_list.currentData(), self.section.recId)
        self.choose(self.first)
        self.assertEqual(self.window.parts_list.currentIndex().data(), 'First 1.0')
        values = [self.controller.propertyModel.index(row, 1).data()
                  for row in range(self.controller.propertyModel.rowCount())]
        self.assertFalse(any('hidden' in value for value in values))
        self.assertIn('First', values)
        self.assertEqual(self.controller.propertyModel.columnCount(), 2)
        names = [self.controller.propertyModel.index(row, 0).data()
                 for row in range(self.controller.propertyModel.rowCount())]
        self.assertTrue(all(name and not name.endswith(':') for name in names))
        self.window.languageManager.setLanguage('ru')
        app.processEvents()
        self.assertEqual([self.controller.propertyModel.index(row, 1).data()
                          for row in range(self.controller.propertyModel.rowCount())], values)
        self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        self.choose(self.second)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 2))
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.first.id)

    def test_project_component_table_keeps_all_rows_after_form_regeneration(self):
        """Keep unmatched positions in the sole Used Parts table.

        @return [None] Verify the direct component table binding and visible NO status.
        """
        self.assertIs(self.window.prj_parts_all.model(), self.controller.componentsModel)
        self.assertEqual(self.controller.componentsModel.rowCount(), 1)
        self.assertEqual(self.controller.componentsModel.index(0, 0).data(), 'NO')

    def propertyIndex(self, field):
        """Find a property's value cell. @param field [str] Catalog field name. @return [QModelIndex]."""
        for row in range(self.controller.propertyModel.rowCount()):
            if self.controller.propertyModel.item(row, 0).data(Qt.ItemDataRole.UserRole)[1] == field:
                return self.controller.propertyModel.index(row, 1)
        self.fail('Property missing: ' + field)

    def test_property_icon_uses_catalog_default_without_expanding_text_rows(self):
        """Use the same fallback as the parts table while leaving other values as compact text."""
        self.choose(self.first)
        index = self.propertyIndex('icon')
        delegate = self.window.prop_list.itemDelegateForColumn(1)
        option = QStyleOptionViewItem()
        self.assertEqual(delegate.imagePath(index), '')
        self.assertEqual(index.data(Qt.ItemDataRole.UserRole).id, self.first.id)
        fallback = delegate.defaultIconPath(index)
        self.assertTrue(fallback)
        self.assertEqual(fallback, self.window.partsTable.iconDelegate.defaultIconPath(index))
        self.assertIsNotNone(delegate.pixmap(fallback, delegate.iconSize))
        self.assertGreater(delegate.sizeHint(option, index).height(),
                           delegate.sizeHint(option, self.propertyIndex('part_num')).height())
        self.assertIsNone(self.propertyIndex('part_num').data(Qt.ItemDataRole.UserRole))

    def test_property_icon_renders_relative_file_as_an_image(self):
        """Render a real icon from the catalog icon directory instead of its filename."""
        icons = Path(self.factory.getIconsDir())
        icons.mkdir(parents=True, exist_ok=True)
        source = QImage(20, 20, QImage.Format.Format_ARGB32)
        source.fill(QColor('red'))
        self.assertTrue(source.save(str(icons / 'property-test.png')))
        card = self.factory.createPart(self.child, {'part_num': 'Picture', 'icon': 'property-test.png'})
        self.choose(card)
        index = self.propertyIndex('icon')
        delegate = self.window.prop_list.itemDelegateForColumn(1)
        self.assertEqual(delegate.imagePath(index), str(icons / 'property-test.png'))
        option = QStyleOptionViewItem()
        option.initFrom(self.window.prop_list)
        option.widget = self.window.prop_list
        option.rect = QRect(0, 0, 80, 80)
        rendered = QImage(80, 80, QImage.Format.Format_ARGB32)
        rendered.fill(QColor('white'))
        painter = QPainter(rendered)
        try:
            delegate.paint(painter, option, index)
        finally:
            painter.end()
        self.assertTrue(any(rendered.pixelColor(x, y) == QColor('red')
                            for x in range(80) for y in range(80)))

    def test_candidate_menu_previews_cards_and_hides_when_selection_is_cleared(self):
        """Show candidates for a selected component and preview choices without saving links."""
        from ElData.ElDBDataParts import CatalogMatch
        combo = self.window.candidats_list
        label = self.window.candidat_lbl
        self.assertTrue(combo.isHidden())
        self.assertTrue(label.isHidden())
        self.controller.matchingCandidates[self.component_id] = [
            CatalogMatch(self.first.id, self.child.recId, 'First', ('part_num',)),
            CatalogMatch(self.second.id, self.child.recId, 'Second', ('part_num',))]
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.assertFalse(combo.isHidden())
        self.assertFalse(label.isHidden())
        self.assertEqual(combo.count(), 2)
        combo.setCurrentIndex(combo.findData(self.second.id))
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.assertEqual(self.window.section_list.currentData(), self.child.recId)
        self.assertIn('Second', [self.controller.propertyModel.index(row, 1).data()
                                 for row in range(self.controller.propertyModel.rowCount())])
        self.assertEqual(self.repo.matches(self.project_id), {})
        self.controller.selectComponentById(None)
        self.assertTrue(combo.isHidden())
        self.assertTrue(label.isHidden())
        self.assertEqual(combo.count(), 0)

    def test_row_without_candidates_hides_only_candidate_controls(self):
        """Selecting an unmatched row hides the dropdown and caption, preserving the component table."""
        from ElData.ElDBDataParts import CatalogMatch
        self.controller.matchingCandidates[self.component_id] = [
            CatalogMatch(self.first.id, self.child.recId, 'First', ('part_num',))]
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.assertFalse(self.window.candidats_list.isHidden())
        self.controller.matchingCandidates[self.component_id] = []
        self.controller.selectComponent(self.controller.componentsModel.index(0, 0))
        self.assertTrue(self.window.candidats_list.isHidden())
        self.assertTrue(self.window.candidat_lbl.isHidden())
        self.assertEqual(self.window.candidats_list.count(), 0)
        self.assertFalse(self.window.prj_parts_all.isHidden())

    def test_missing_selection_and_replacement_confirmation(self):
        """Warn about absent choices and retain the existing link when replacement is rejected."""
        with mock.patch.object(QMessageBox, 'warning') as warning:
            self.window.p_link_cmd.click()
        warning.assert_called_once()
        self.repo.set_match(self.component_id, self.first.id)
        self.controller.refresh()
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.choose(self.second)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No):
            self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.second.id)

    def test_editor_shared_selector_can_veto_section_change(self):
        """Preserve pending header edits and restore the combo when a section change is cancelled."""
        dialog = HeaderEditDialog(self.window, self.factory)
        self.addCleanup(dialog.deleteLater)
        dialog.loadData(self.child.recId)
        self.assertEqual(dialog.ui.typesList.currentText(), 'Root / Child')
        dialog.pendingIcon = 'pending'
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Cancel):
            dialog.ui.typesList.setCurrentIndex(dialog.ui.typesList.findData(self.section.recId))
        self.assertEqual(dialog.currentTypeId, self.child.recId)
        self.assertEqual(dialog.ui.typesList.currentData(), self.child.recId)
        self.assertEqual(dialog.pendingIcon, 'pending')

    def test_candidates_require_confirmation_and_cleared_selection_warns(self):
        """Synchronize automatic candidates, ask before confirming, and reject cleared selections."""
        from ElData.ElDBDataParts import CatalogMatch
        self.controller.matchingCandidates[self.component_id] = [
            CatalogMatch(self.first.id, self.child.recId, 'First', ('part_num',))]
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.first.id)
        with mock.patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as question:
            self.window.p_link_cmd.click()
        question.assert_called_once()
        self.assertEqual(self.repo.matches(self.project_id), {})
        self.window.prj_parts_all.clearSelection()
        with mock.patch.object(QMessageBox, 'warning') as warning:
            self.window.p_link_cmd.click()
        warning.assert_called_once()
        self.assertEqual(self.repo.matches(self.project_id), {})

    def test_switching_database_clears_catalog_cards_and_component(self):
        """Repopulate the shared selector without carrying IDs or cards into another database."""
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        self.choose(self.first)
        other = DBFactory(str(self.root / 'other.sqlite'))
        self.addCleanup(other.disconnect)
        other.appendType('Other', None, 3)
        self.controller.setFactory(other)
        self.assertEqual(self.window.section_list.count(), 1)
        self.assertEqual(self.window.section_list.itemText(0), 'Other')
        self.assertEqual(self.window.section_list.currentIndex(), -1)
        self.assertEqual(self.controller.catalogModel.rowCount(), 0)
        self.assertEqual(self.controller.propertyModel.rowCount(), 0)
        self.assertIsNone(self.controller.selectedComponentId)
        self.assertTrue(self.window.candidats_list.isHidden())
        self.assertTrue(self.window.candidat_lbl.isHidden())

    def test_right_width_is_saved_and_restored(self):
        """Persist the actual right panel width and use it when the project tab first appears."""
        self.window.show()
        self.window.view.setCurrentWidget(self.window.project_tab)
        app.processEvents()
        self.window.project_split.setSizes([230, 400, 310])
        app.processEvents()
        width = self.window.project_split.sizes()[2]
        self.window.close()
        self.assertEqual(self.config.get_value('project_right_width', 'window'), width)
        self.window._project_width_restored = False
        self.window.show()
        self.window.restoreProjectWidth()
        app.processEvents()
        self.assertAlmostEqual(self.window.project_split.sizes()[2], width, delta=1)

    def test_search_reset_sort_and_reservation_controls(self):
        """Keep both searches independent, restore the sidebar on Reset and persist reservation state."""
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        header = self.child.refreshHeaders()['value']
        header['sort'] = True
        header.save()
        third = self.factory.createPart(self.child, {'part_num': 'Before', 'value': 10})
        self.controller.sectionSelector.select(self.child.recId)
        ids = [self.controller.catalogModel.index(row, 0).data(Qt.ItemDataRole.UserRole).id
               for row in range(self.controller.catalogModel.rowCount())]
        self.assertEqual(ids, [self.first.id, self.second.id, third.id])
        self.window.search_pattern.setText('Second')
        self.window.search_cmd.click()
        self.assertEqual(self.controller.catalogModel.rowCount(), 1)
        self.assertEqual(self.controller.catalogModel.index(0, 0).data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.window.searchStr.setText('First')
        self.window.searchBtn.click()
        self.assertEqual(self.controller.catalogModel.rowCount(), 1)
        self.assertEqual(self.controller.catalogModel.index(0, 0).data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.assertEqual(self.window.search_pattern.text(), 'Second')
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.first.id])
        self.window.reset_cmd.click()
        self.assertEqual(self.window.search_pattern.text(), '')
        self.assertEqual(self.window.searchStr.text(), 'First')
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.first.id])
        self.assertEqual(self.window.section_list.currentData(), self.section.recId)
        self.assertEqual(self.controller.catalogModel.rowCount(), 3)
        self.repo.set_match(self.component_id, self.first.id)
        self.window.reserve_cmd.click()
        self.assertTrue(self.factory.scheme.projectReserved(self.project_id))
        self.assertEqual(self.window.reserve_cmd.text(), 'Release reservations')
        self.assertFalse(self.window.p_link_cmd.isEnabled())
        self.assertEqual(self.factory.scheme.reservedQuantities(), {self.first.id: 1})
        self.window.reserve_cmd.click()
        self.assertFalse(self.factory.scheme.projectReserved(self.project_id))
        self.assertEqual(self.window.reserve_cmd.text(), 'Reserve parts')
        self.assertTrue(self.window.p_link_cmd.isEnabled())

    def test_reserved_catalog_column_can_resize_without_saving_a_stock_header(self):
        """Resize derived totals without indexing past physical stock fields or creating Headers rows."""
        from ElPartsTable import PARTS_COLUMN_COUNT
        self.window.partsTable.loadData(self.child)
        table = self.window.partsTable
        table.header.resizeSection(PARTS_COLUMN_COUNT, 140)
        table.saveHeaderWidth(PARTS_COLUMN_COUNT)
        self.assertNotIn(PARTS_COLUMN_COUNT, table.timestamp)
        self.assertEqual(table.tableModel.index(0, PARTS_COLUMN_COUNT).data(), 0)
        self.assertFalse(table.tableModel.setData(table.tableModel.index(0, PARTS_COLUMN_COUNT), 7))

    def test_catalog_search_button_and_enter_leave_project_state_unchanged(self):
        """Display catalog results locally and retain the other tab's query, card and component selection."""
        from PyQt6.QtTest import QTest
        self.window.view.setCurrentWidget(self.window.project_tab)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 1))
        self.window.search_pattern.setText('Second')
        self.window.search_cmd.click()
        self.window.parts_list.setCurrentIndex(self.controller.catalogModel.index(0, 0))
        selected_component = self.controller.selectedComponentId
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.partsTable.loadData(self.child)
        from ElPartsTable import DB_COLUMNS
        part_num_column = DB_COLUMNS.index('part_num') - 2
        self.window.partsTable.tableView.setColumnHidden(part_num_column, True)
        self.window.searchStr.setText('First')
        self.window.searchBtn.click()
        self.assertTrue(self.window.partsTable.searchMode)
        self.assertFalse(self.window.partsTable.tableView.isColumnHidden(part_num_column))
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.first.id])
        self.assertEqual(self.window.search_pattern.text(), 'Second')
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.assertEqual(self.controller.selectedComponentId, selected_component)
        self.window.searchStr.setText('Second')
        QTest.keyClick(self.window.searchStr, Qt.Key.Key_Return)
        self.assertEqual([part.id for part in self.window.partsTable.tableModel.parts], [self.second.id])
        self.assertEqual(self.window.search_pattern.text(), 'Second')
        self.assertEqual(self.controller.selectedComponentId, selected_component)

    def test_project_search_button_and_enter_preserve_catalog_results(self):
        """Update only parts_list and leave Catalog text, model, selected stock and empty-result state intact."""
        from PyQt6.QtTest import QTest
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.searchStr.setText('First')
        self.window.searchBtn.click()
        catalog = self.window.partsTable.tableModel
        self.window.partsTable.tableView.setCurrentIndex(catalog.index(0, 0))
        selected = self.window.partsTable.tableView.currentIndex()
        self.window.view.setCurrentWidget(self.window.project_tab)
        self.window.search_pattern.setText('Second')
        self.window.search_cmd.click()
        self.assertIs(self.window.partsTable.tableModel, catalog)
        self.assertEqual(self.window.partsTable.tableView.currentIndex(), selected)
        self.assertEqual(self.window.searchStr.text(), 'First')
        self.assertEqual(self.controller.catalogModel.rowCount(), 1)
        self.assertEqual(self.controller.catalogModel.index(0, 0).data(Qt.ItemDataRole.UserRole).id, self.second.id)
        self.window.search_pattern.setText('missing search value')
        QTest.keyClick(self.window.search_pattern, Qt.Key.Key_Return)
        self.assertEqual(self.controller.catalogModel.rowCount(), 0)
        self.assertIs(self.window.partsTable.tableModel, catalog)
        self.assertEqual(self.window.searchStr.text(), 'First')
        self.assertEqual([part.id for part in catalog.parts], [self.first.id])
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.searchStr.setText('missing search value')
        self.window.searchBtn.click()
        self.assertEqual(self.window.partsTable.tableModel.rowCount(), 0)
        self.assertEqual(self.window.search_pattern.text(), 'missing search value')
        self.window.searchStr.clear()
        self.window.searchBtn.click()
        self.assertEqual(self.window.partsTable.tableModel.rowCount(), 2)
        self.assertEqual(self.controller.catalogModel.rowCount(), 0)

    def test_reservation_status_follows_state_language_reload_and_empty_selection(self):
        """Show reservation state, retranslate immediately and reload persisted changes."""
        self.assertEqual(self.window.d_reserv_status.text(), 'Not reserved')
        self.window.reserve_cmd.click()
        self.assertEqual(self.window.d_reserv_status.text(), 'Reserved')
        self.window.languageManager.setLanguage('ru')
        app.processEvents()
        self.assertEqual(self.window.d_reserv_status.text(), 'Зарезервировано')
        self.controller.refresh()
        self.assertEqual(self.window.d_reserv_status.text(), 'Зарезервировано')
        self.window.reserve_cmd.click()
        self.assertEqual(self.window.d_reserv_status.text(), 'Не зарезервировано')
        self.window.languageManager.setLanguage('en')
        app.processEvents()
        self.assertEqual(self.window.d_reserv_status.text(), 'Not reserved')
        project = self.controller.project
        self.controller.onProjectSelected(None)
        self.assertEqual(self.window.d_reserv_status.text(), '--')
        self.factory.scheme.setProjectReserved(project.id, True)
        self.controller.onProjectSelected(project)
        self.assertEqual(self.window.d_reserv_status.text(), 'Reserved')
