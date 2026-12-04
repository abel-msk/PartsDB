"""Manual project matching and reusable section pickers use disposable databases."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import Qt, QRect
from PyQt6.QtGui import QImage, QPainter, QColor
from PyQt6.QtWidgets import QMessageBox, QStyleOptionViewItem, QComboBox
from ElConfig import ElConfig
from ElConstants import PROJECT_MATCH_STATUS_COLUMN, PROJECT_ORDERED_ROLE, PROJECT_MATCHED_COLOR
from ElData.ElDBScheme import DBFactory, ELEMENT_FLD_NAMES
from ElHdrEditDialog import HeaderEditDialog
from ElMainWindow import MainWindow
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject, Nominal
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
        self.purchase = self.window.purchaseWindow

    def choose(self, part):
        """Select a stock card. @param part [Part] Card in the child section."""
        self.controller.sectionSelector.select(self.child.recId)
        for row in range(self.controller.catalogModel.rowCount()):
            index = self.controller.catalogModel.index(row, 0)
            if index.data(Qt.ItemDataRole.UserRole).id == part.id:
                self.window.parts_list.setCurrentIndex(index)
                return
        self.fail('Catalog card missing')

    def test_order_project_button_uses_selected_projects_plugin_without_switching_tabs(self):
        """Open the ordered project using its own plugin and preserve project-tab selection.

        @return [None] Verify detached arguments and safe handling after the project is deleted.
        """
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        from ElData.ElDBDataPlagins import PluginDataStore
        plugin = dict(id='order-plugin', plugin_type='project_import', name='Order plugin', version='1',
                      api_version=1, system_id='test', system_name='Test', description='',
                      author='', enabled=1, manifest_json='{}')
        with self.factory.scheme.db.conn:
            self.factory.scheme.storePluginMetadata(plugin)
        PluginDataStore(self.factory.scheme).saveApplications(
            {'order-plugin': ('/tmp/Project application', '--project "{file}"')})
        project_id = self.repo.save(ImportedProject('Ordered project', components=[]),
                                    'order-plugin', 'file:///tmp/ordered%20board.kicad_pro')
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Shop', '', '')
        order_id = OrdersDataStore(self.factory.scheme).create(market_id, 'PROJECT', part_data={
            '_purchase_sources': [dict(project_id=project_id, project_name='Ordered project',
                                       model='Part', quantity=2, reference='R1, R2')]})
        orders = self.purchase.ordersUi
        original = self.controller.project
        orders.refreshOrders(order_id)
        self.assertTrue(self.window.ord_proj_open_cmd.isEnabled())
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(orders.projectPartsModel.headerData(0, Qt.Orientation.Horizontal), 'Поле')
        self.assertEqual(self.window.ord_proj_open_cmd.text(), 'Открыть проект')
        self.assertEqual(orders.projectPartsModel.index(3, 1).data(), 2)
        with mock.patch('ElProjWindow.QProcess.startDetached', return_value=(True, 123)) as launch:
            self.window.ord_proj_open_cmd.click()
        launch.assert_called_once_with('/tmp/Project application', ['--project', '/tmp/ordered board.kicad_pro'])
        self.assertIs(self.controller.project, original)
        self.factory.scheme.deleteImportedProject(project_id)
        with mock.patch('ElProjWindow.QProcess.startDetached') as launch:
            self.window.ord_proj_open_cmd.click()
        launch.assert_not_called()
        self.assertFalse(self.window.ord_proj_open_cmd.isEnabled())

    def test_delivery_signals_rematch_and_select_received_catalog_card(self):
        """Receive an unmatched part and update project matching and both catalog selectors.

        @return [None] Verify committed signals, preserved component/confirmed link and exact catalog selection.
        """
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from PyQt6.QtTest import QSignalSpy
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        self.repo.set_match(self.component_id, self.first.id)
        self.controller.refreshMatching()
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 0))
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Delivery shop', '', '')
        store = OrdersDataStore(self.factory.scheme)
        order_id = store.create(market_id, 'RECEIVED-SIGNALS', quantity=4, part_data={
            'type_id': self.child.recId, 'part_num': 'missing', 'value': 3, 'units': 'kR', 'package': '0603'})
        orders = self.purchase.ordersUi
        matching_signal = QSignalSpy(orders.partReceived)
        catalog_signal = QSignalSpy(orders.catalogSelectionRequested)
        committed = []
        orders.partReceived.connect(lambda part_id: committed.append(
            (store.orders()[0]['status'], self.factory.loadElementById(part_id)['quantity'])))
        self.window.searchStr.setText('First')
        self.window.onSearch()
        self.assertTrue(self.window.partsTable.searchMode)
        self.window.view.setCurrentWidget(self.window.orders_tab)
        orders.refreshOrders(order_id)

        def deliver():
            """Accept the real delivery prompt. @return [None] Choose Delivered by button role."""
            prompt = QApplication.activeModalWidget()
            next(button for button in prompt.buttons()
                 if prompt.buttonRole(button) == QMessageBox.ButtonRole.AcceptRole).click()

        QTimer.singleShot(0, deliver)
        with mock.patch.object(orders.ordersStore, 'complete', side_effect=ValueError('Delivery failed')), \
                mock.patch('ElOrderProcessing.QMessageBox.critical') as error, \
                self.assertLogs('ElOrderProcessing', level='ERROR'):
            self.window.order_complete_cmd.click()
        error.assert_called_once()
        self.assertEqual(len(matching_signal), 0)
        self.assertEqual(len(catalog_signal), 0)
        self.assertTrue(self.window.partsTable.searchMode)
        QTimer.singleShot(0, deliver)
        with mock.patch('ElOrderProcessing.QMessageBox.critical') as error:
            self.window.order_complete_cmd.click()
        error.assert_not_called()
        part_id = store.orders()[0]['part_id']
        self.assertEqual(list(matching_signal), [[part_id]])
        self.assertEqual(list(catalog_signal), [[part_id]])
        self.assertEqual(committed, [('completed', 4)])
        self.assertEqual(self.controller.selectedComponentId, self.component_id)
        self.assertEqual(self.window.prj_parts_all.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole),
                         self.component_id)
        self.assertIn(part_id, [candidate.part_id for candidate in self.controller.matchingCandidates[self.component_id]])
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        self.assertEqual(self.controller.sectionSelector.currentTypeId, self.child.recId)
        self.assertEqual(self.window.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole).id, part_id)
        self.assertEqual(self.window.types_tree_view.currentIndex().data(Qt.ItemDataRole.UserRole).recId,
                         self.child.recId)
        self.assertFalse(self.window.partsTable.searchMode)
        self.assertEqual(self.window.searchStr.text(), '')
        self.assertEqual(self.window.partsTable.getSelected().id, part_id)
        self.assertIs(self.window.view.currentWidget(), self.window.orders_tab)
        repeat_id = store.create(market_id, 'RECEIVED-AGAIN', part_id=part_id, quantity=2)
        store.updatePartField(repeat_id, 'part_num', 'Changed received model')
        orders.refreshOrders(repeat_id)
        QTimer.singleShot(0, deliver)
        with mock.patch('ElOrderProcessing.QMessageBox.critical') as error:
            self.window.order_complete_cmd.click()
        error.assert_not_called()
        self.assertEqual(list(matching_signal), [[part_id], [part_id]])
        self.assertEqual(list(catalog_signal), [[part_id], [part_id]])
        self.assertEqual(self.controller.matchingCandidates[self.component_id], [])
        self.assertEqual(self.window.partsTable.getSelected().id, part_id)
        self.assertEqual(self.window.partsTable.getSelected()['quantity'], 6)
        self.assertEqual(self.window.partsTable.getSelected()['part_num'], 'Changed received model')

    def test_order_creation_removes_purchase_until_cancelled(self):
        """Move a purchase position into a persisted order, restoring it only on order cancellation.

        @return [None] Verify real creation/cancellation dialogs, refresh persistence and dismissed creation.
        """
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        MarketsDataStore(self.factory.scheme).save(None, 'Order shop', '', '')
        self.window.reserve_cmd.click()
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 1)
        self.window.purchase_tbl.setCurrentIndex(self.purchase.purchaseModel.index(0, 0))
        QTimer.singleShot(0, lambda: QApplication.activeModalWidget().reject())
        self.window.start_order_cmd.click()
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 1)
        self.assertEqual(OrdersDataStore(self.factory.scheme).orders(), [])

        def create_order():
            """Create the selected purchase order. @return [None] Accept the real form."""
            dialog = QApplication.activeModalWidget()
            dialog.ui.number.setText('PURCHASE-MOVED')
            dialog.accept()

        QTimer.singleShot(0, create_order)
        self.window.start_order_cmd.click()
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 0)
        self.assertIsNone(self.purchase.purchaseDraftSource)
        status = self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'Ordered')
        self.assertTrue(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual(status.data(Qt.ItemDataRole.ForegroundRole).name(), PROJECT_MATCHED_COLOR)
        self.controller.loadComponents(self.controller.project)
        self.assertEqual(self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN).data(), 'Ordered')
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN).data(), 'Ordered')
        self.window.languageManager.setLanguage('en')
        self.purchase.refreshPurchases()
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 0)
        other = DBFactory(self.factory.db_file)
        self.addCleanup(other.disconnect)
        self.assertEqual(other.scheme.loadPurchaseRows(), [])
        self.assertEqual(other.scheme.orderedProjectComponents(self.project_id), {self.component_id})

        def cancel_order():
            """Revoke the active order. @return [None] Select its real cancellation button."""
            prompt = QApplication.activeModalWidget()
            next(button for button in prompt.buttons()
                 if prompt.buttonRole(button) == QMessageBox.ButtonRole.DestructiveRole).click()

        QTimer.singleShot(0, cancel_order)
        self.window.order_complete_cmd.click()
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 1)
        self.assertEqual(self.purchase.purchaseModel.index(0, 3).data(), 1)
        self.assertEqual(OrdersDataStore(self.factory.scheme).orders()[0]['status'], 'Cancel')
        status = self.controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(status.data(), 'NO')
        self.assertFalse(status.data(PROJECT_ORDERED_ROLE))
        self.assertEqual(other.scheme.orderedProjectComponents(self.project_id), set())

    def test_orders_cover_only_original_purchase_requirements(self):
        """Keep changed requirements and new projects visible while retaining delivered positions as covered.

        @return [None] Do not suppress unrelated demand for the same card or changed imported values.
        """
        from ElData import ElDBDataParts
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        self.factory.scheme.setProjectReserved(self.project_id, True)
        self.purchase.refreshPurchases()
        self.window.purchase_tbl.setCurrentIndex(self.purchase.purchaseModel.index(0, 0))
        source = self.purchase.purchaseDraftSource
        part_id, snapshot = ElDBDataParts.orderPartSnapshot(self.factory, source,
            self.purchase.purchaseDraftType, self.purchase.purchaseDraftValues())
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Source shop', '', '')
        store = OrdersDataStore(self.factory.scheme)
        order_id = store.create(market_id, 'COVERED', part_id=part_id, part_data=snapshot)
        self.assertEqual(self.factory.scheme.loadPurchaseRows(), [])
        self.assertEqual(self.factory.scheme.orderedProjectComponents(self.project_id), {self.component_id})
        other_id = self.repo.save(ImportedProject('Other', components=[
            ImportedComponent('other', 'R2', kind='resistor', value_raw='missing')]), 'test', 'file:///tmp/other-source')
        self.factory.scheme.setProjectReserved(other_id, True)
        self.assertEqual([row['project_id'] for row in self.factory.scheme.loadPurchaseRows()], [other_id])
        store.updatePartField(order_id, 'value', 3)
        store.updatePartField(order_id, 'units', 'kR')
        store.complete(order_id, True)
        self.assertEqual(self.factory.scheme.orderedProjectComponents(self.project_id), {self.component_id})
        self.assertEqual([row['project_id'] for row in self.factory.scheme.loadPurchaseRows()], [other_id])
        self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='changed')]), 'test', 'file:///tmp/sidebar',
            self.project_id)
        rows = self.factory.scheme.loadPurchaseRows()
        self.assertEqual(self.factory.scheme.orderedProjectComponents(self.project_id), set())
        self.assertEqual({row['project_id'] for row in rows}, {self.project_id, other_id})
        self.assertEqual(next(row['value_raw'] for row in rows if row['project_id'] == self.project_id), 'changed')

    def test_manual_link_refreshes_reserved_catalog_and_purchase_views(self):
        """Link a reserved row and refresh purchases immediately without a release. @return [None]."""
        self.first['quantity'] = 5
        self.first.save()
        self.window.reserve_cmd.click()
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 1)
        self.window.prj_parts_all.setCurrentIndex(self.controller.componentsModel.index(0, 2))
        self.choose(self.first)
        self.assertTrue(self.window.p_link_cmd.isEnabled())
        self.window.p_link_cmd.click()
        self.assertEqual(self.repo.matches(self.project_id)[self.component_id]['part_id'], self.first.id)
        self.assertTrue(self.factory.scheme.projectReserved(self.project_id))
        self.assertEqual(self.factory.scheme.reservedQuantities(), {self.first.id: 1})
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 0)
        self.assertEqual(self.controller.selectedComponentId, self.component_id)
        self.controller.refresh()
        self.assertTrue(self.window.p_link_cmd.isEnabled())

    def test_purchase_table_refresh_and_translation(self):
        """Show global purchase demand, hidden provenance, localized headers and release updates."""
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 0)
        self.window.reserve_cmd.click()
        model = self.purchase.purchaseModel
        self.assertEqual(model.rowCount(), 1)
        self.assertEqual(model.index(0, 3).data(), 1)
        self.assertEqual(model.columnCount(), 5)
        self.window.purchase_tbl.setCurrentIndex(model.index(0, 3))
        self.assertEqual(self.purchase.purchaseProjectsModel.index(0, 0).data(), 'Test')
        self.assertEqual(self.purchase.purchaseProjectsModel.index(0, 1).data(), 1)
        self.assertEqual(model.index(0, 0).data(Qt.ItemDataRole.UserRole)['sources'][0]['project_id'],
                         self.project_id)
        self.assertFalse(model.flags(model.index(0, 3)) & Qt.ItemFlag.ItemIsEditable)
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(model.headerData(3, Qt.Orientation.Horizontal), 'К закупке')
        self.window.reserve_cmd.click()
        self.assertEqual(model.rowCount(), 0)
        self.assertEqual(self.purchase.purchaseProjectsModel.rowCount(), 0)
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.factory.scheme.setProjectReserved(self.project_id, True)
        self.window.view.setCurrentWidget(self.window.purchases_tab)
        self.assertEqual(model.rowCount(), 1)

    def test_purchase_project_breakdown_aggregates_by_project_identity(self):
        """Aggregate project quantities and references across sorted purchases. @return [None]."""
        self.repo.set_match(self.component_id, self.first.id)
        second = self.repo.save(ImportedProject('Test', components=[
            ImportedComponent('b', 'R2', kind='resistor', value_raw='different'),
            ImportedComponent('c', 'R3', kind='resistor', value_raw='another'),
            ImportedComponent('e', 'R4', kind='resistor', value_raw='another')]),
            'test', '/tmp/breakdown-second')
        for component in self.repo.components(second):
            self.repo.set_match(component['id'], self.first.id)
        other = self.repo.save(ImportedProject('Unmatched', components=[
            ImportedComponent('d', 'U1', kind='ic', value_raw='INA')]),
            'test', '/tmp/breakdown-other')
        for project in (self.project_id, second, other):
            self.factory.scheme.setProjectReserved(project, True)
        self.purchase.refreshPurchases()
        self.window.purchase_tbl.sortByColumn(3, Qt.SortOrder.DescendingOrder)
        model = self.purchase.purchaseModel
        self.assertEqual(model.rowCount(), 2)
        self.window.purchase_tbl.setCurrentIndex(model.index(0, 3))
        self.assertEqual(model.index(0, 3).data(), 4)
        detail = self.purchase.purchaseProjectsModel
        self.assertEqual(detail.rowCount(), 2)
        self.assertEqual([detail.index(row, 0).data() for row in range(2)], ['Test', 'Test'])
        self.assertEqual({detail.index(row, 0).data(Qt.ItemDataRole.UserRole): detail.index(row, 1).data()
                          for row in range(2)}, {self.project_id: 1, second: 3})
        self.assertEqual(detail.columnCount(), 3)
        self.assertEqual({detail.index(row, 0).data(Qt.ItemDataRole.UserRole): detail.index(row, 2).data()
                          for row in range(2)}, {self.project_id: 'R1', second: 'R2, R3, R4'})
        self.purchase.refreshPurchases()
        self.assertEqual(detail.rowCount(), 2)
        self.window.purchase_tbl.setCurrentIndex(model.index(1, 2))
        self.assertEqual(detail.rowCount(), 1)
        self.assertEqual(detail.index(0, 2).data(), 'U1')
        self.assertFalse(detail.flags(detail.index(0, 2)) & Qt.ItemFlag.ItemIsEditable)
        self.assertEqual(detail.index(0, 0).data(), 'Unmatched')
        self.assertEqual(detail.index(0, 1).data(), 1)
        self.factory.scheme.setProjectReserved(other, False)
        self.purchase.refreshPurchases()
        self.assertEqual(detail.rowCount(), 0)
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(detail.headerData(0, Qt.Orientation.Horizontal), 'Проект')
        self.assertEqual(detail.headerData(2, Qt.Orientation.Horizontal), 'Обозначение')

    def purchaseProperties(self):
        """Read selected purchase property metadata. @return [dict[str,str]] Visible raw values."""
        result = {}
        for row in range(self.purchase.purchasePropertiesModel.rowCount()):
            header, field, value = self.purchase.purchasePropertiesModel.item(row).data(Qt.ItemDataRole.UserRole)
            if field != 'type_id':
                result[field] = value
        return result

    def test_matched_purchase_properties_use_visible_stock_fields(self):
        """Use the exact linked section, ordered headers and current stock values; clear stale details."""
        self.repo.set_match(self.component_id, self.first.id)
        self.factory.scheme.setProjectReserved(self.project_id, True)
        self.purchase.refreshPurchases()
        self.window.purchase_tbl.setCurrentIndex(self.purchase.purchaseModel.index(0, 2))
        values = self.purchaseProperties()
        self.assertEqual(values['part_num'], 'First')
        self.assertEqual(values['units'], 'kR')
        self.assertNotIn('description', values)
        self.assertNotIn('id', values)
        self.assertNotIn('type_id', values)
        from ElData.ElDBDataParts import visibleHeaders
        self.assertEqual(list(values), [h['field_name'] for h in visibleHeaders(self.factory, self.child.recId)])
        self.assertEqual(self.purchase.purchasePropertiesModel.item(0, 1).text(), 'Root/Child')
        for row in range(1, self.purchase.purchasePropertiesModel.rowCount()):
            item = self.purchase.purchasePropertiesModel.item(row)
            header, field, value = item.data(Qt.ItemDataRole.UserRole)
            self.assertEqual(self.purchase.purchasePropertiesModel.columnCount(), 2)
            value_item = self.purchase.purchasePropertiesModel.item(row, 1)
            if value_item.isCheckable():
                self.assertEqual(value_item.checkState(), Qt.CheckState.Checked if value in ('True', '1')
                                 else Qt.CheckState.Unchecked)
            else:
                self.assertEqual(value_item.text(), value)
            self.assertNotIn(' — ', item.text())
            from ElConstants import CATALOG_READONLY_FIELDS
            if field in CATALOG_READONLY_FIELDS:
                self.assertFalse(self.purchase.purchasePropertiesModel.item(row, 1).isEditable())
            self.assertFalse(item.isEditable())
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(self.purchaseProperties(), values)
        self.assertEqual(self.purchase.purchasePropertiesModel.headerData(1, Qt.Orientation.Horizontal), 'Значение')
        self.factory.scheme.setProjectReserved(self.project_id, False)
        self.purchase.refreshPurchases()
        self.assertEqual(self.purchaseProperties(), {})

    def test_unmatched_purchase_properties_fill_only_visible_keys_for_kind(self):
        """Map imported nominal, units, footprint and extra keys while keeping non-keys blank."""
        fields = ('part_num', 'value', 'units', 'package', 'max_voltage', 'description')
        headers = self.section.refreshHeaders()
        for field in ELEMENT_FLD_NAMES[2:]:
            header = headers[field]
            header['hidden'] = field not in fields
            header['is_key'] = field in fields[:-1]
            if field in fields:
                header['position'] = fields.index(field)
            if field == 'max_voltage':
                header['display'] = 'Rated voltage'
            header.save()
        project = self.repo.save(ImportedProject('Purchase', components=[
            ImportedComponent('x', 'R2', kind='resistor', value_raw='10k', nominal=Nominal('10', 'kR'), model='Resistor model', footprint='0603',
                              description='Source description', properties={'Rated voltage': '25V'})]),
            'test', '/tmp/purchase-properties')
        self.factory.scheme.setProjectReserved(project, True)
        self.purchase.refreshPurchases()
        self.window.purchase_tbl.setCurrentIndex(self.purchase.purchaseModel.index(0, 0))
        self.assertEqual(self.purchaseProperties(), dict(part_num='Resistor model', value='10', units='kR',
                                                       package='0603', max_voltage='25V', description=''))
        self.assertEqual(self.window.search_pattern.text(), '')
        self.assertIsNone(self.controller.sectionSelector.currentTypeId)
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(self.purchaseProperties()['max_voltage'], '25V')
        self.assertTrue(any(self.purchase.purchasePropertiesModel.item(row).text() == 'Rated voltage'
                            and self.purchase.purchasePropertiesModel.item(row, 1).text() == '25V'
                            for row in range(self.purchase.purchasePropertiesModel.rowCount())))
        self.purchase.showPurchaseProperties(dict(part_id=None, kind='no-such-kind'))
        self.assertEqual(self.purchaseProperties(), {})
        self.assertEqual(self.purchase.purchasePropertiesModel.rowCount(), 1)
        self.assertFalse(self.window.save_part_cmd.isEnabled())
        self.purchase.setPurchaseSection(self.section.recId)
        self.assertTrue(self.window.save_part_cmd.isEnabled())

    def test_purchase_controller_works_without_a_project_controller(self):
        """Initialize and switch purchase databases using only the generated form and active factory."""
        from PyQt6.QtWidgets import QMainWindow
        from ElParts import Ui_MainWindow
        from ElPurchaseWindow import PurchaseWindow
        window = QMainWindow()
        self.addCleanup(window.close)
        # setupUi stores widgets on its instance; use the generated form as the owner surface.
        ui = Ui_MainWindow()
        ui.setupUi(window)
        for name, widget in vars(ui).items():
            setattr(window, name, widget)
        purchase = PurchaseWindow(self.factory, window)
        self.assertFalse(hasattr(window, 'projWindow'))
        self.assertEqual(purchase.purchaseModel.rowCount(), 0)
        self.factory.scheme.setProjectReserved(self.project_id, True)
        purchase.refreshPurchases()
        self.assertEqual(purchase.purchaseModel.rowCount(), 1)
        window.purchase_tbl.setCurrentIndex(purchase.purchaseModel.index(0, 0))
        self.assertIsNotNone(purchase.purchaseDraftType)
        other = DBFactory(str(self.root / 'purchase-only.sqlite'))
        self.addCleanup(other.disconnect)
        purchase.setFactory(other)
        self.assertIs(purchase.factory, other)
        self.assertEqual(purchase.purchaseModel.rowCount(), 0)
        self.assertIsNone(purchase.purchaseDraftSource)

    def test_purchase_controller_owns_models_and_refreshes_after_project_changes(self):
        """Keep purchase state in its own controller and connect reservation and saved-card signals.

        @return [None] Verify purchase/order model ownership and reservation refreshes.
        """
        from ElPurchaseWindow import PurchaseWindow
        from PyQt6.QtTest import QSignalSpy
        self.assertIsInstance(self.purchase, PurchaseWindow)
        self.assertIs(self.window.purchase_tbl.model(), self.purchase.purchaseModel)
        self.assertIs(self.window.purch_part_tbl.model(), self.purchase.purchasePropertiesModel)
        self.assertIs(self.window.in_proj_tbl.model(), self.purchase.purchaseProjectsModel)
        self.assertFalse(hasattr(self.controller, 'purchaseModel'))
        self.assertFalse(hasattr(self.purchase, 'projList'))
        self.assertEqual(len(self.controller.tableLayouts), 1)
        self.assertEqual(len(self.purchase.purchaseLayouts), 3)
        self.assertEqual(len(self.purchase.ordersUi.layouts), 4)
        self.assertIs(self.window.parts_by_project.model(), self.purchase.ordersUi.projectPartsModel)
        self.assertIs(self.window.cur_order_tbl.model(), self.purchase.ordersUi.ordersModel)
        self.assertNotIn('order_detail_tbl', self.purchase.ordersUi.layouts)
        changed = QSignalSpy(self.controller.reservationsChanged)
        self.window.reserve_cmd.click()
        self.assertEqual(len(changed), 1)
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 1)
        self.window.reserve_cmd.click()
        self.assertEqual(len(changed), 2)
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 0)

    def test_purchase_draft_section_editor_validation_and_atomic_save(self):
        """Edit a draft with full section paths, numeric rules and checkboxes, then save one absent card."""
        self.window.reserve_cmd.click()
        self.window.purchase_tbl.setCurrentIndex(self.purchase.purchaseModel.index(0, 0))
        model = self.purchase.purchasePropertiesModel
        delegate = self.purchase.purchasePropertyDelegate
        editor = delegate.createEditor(self.window.purch_part_tbl, QStyleOptionViewItem(), model.index(0, 1))
        self.assertIsInstance(editor, QComboBox)
        self.assertEqual(editor.itemText(editor.findData(self.child.recId)), 'Root/Child')
        delegate.setEditorData(editor, model.index(0, 1))
        editor.setCurrentIndex(editor.findData(self.child.recId))
        delegate.setModelData(editor, model, model.index(0, 1))
        self.assertEqual(model.index(0, 1).data(), 'Root/Child')
        editor.deleteLater()
        fields = {model.item(row).data(Qt.ItemDataRole.UserRole)[1]: row for row in range(1, model.rowCount())}
        numeric = delegate.createEditor(self.window.purch_part_tbl, QStyleOptionViewItem(),
                                        model.index(fields['value'], 1))
        self.assertEqual(numeric.validator().validate('3,3', 0)[0].name, 'Acceptable')
        self.assertEqual(numeric.validator().validate('', 0)[0].name, 'Acceptable')
        self.assertEqual(numeric.validator().validate('invalid', 0)[0].name, 'Invalid')
        numeric.deleteLater()
        self.assertFalse(model.setData(model.index(fields['value'], 1), 'bad', Qt.ItemDataRole.EditRole))
        self.assertTrue(model.setData(model.index(fields['value'], 1), '3,3', Qt.ItemDataRole.EditRole))
        self.assertFalse(model.setData(model.index(fields['value'], 0), 'bad', Qt.ItemDataRole.EditRole))
        self.assertTrue(model.setData(model.index(fields['part_num'], 1), 'Purchased resistor', Qt.ItemDataRole.EditRole))
        if 'units' in fields:
            model.setData(model.index(fields['units'], 1), 'kR', Qt.ItemDataRole.EditRole)
        if 'present' in fields:
            self.assertTrue(model.setData(model.index(fields['present'], 1), Qt.CheckState.Checked,
                                          Qt.ItemDataRole.CheckStateRole))
        if 'created_at' in fields:
            self.assertFalse(model.setData(model.index(fields['created_at'], 1), 'overwrite'))
        self.window.save_part_cmd.click()
        match = self.repo.matches(self.project_id)[self.component_id]
        part = self.factory.loadElementById(match['part_id'])
        self.assertEqual(part['part_num'], 'Purchased resistor')
        self.assertEqual(part['type_id'], self.child.recId)
        self.assertEqual(part['value'], 3.3)
        self.assertEqual(part['present'], 0)
        self.assertTrue(self.controller.reserved)
        self.assertEqual(self.purchase.purchaseModel.rowCount(), 1)
        self.assertEqual(self.purchase.purchaseDraftSource['part_id'], part.id)

    def test_purchase_auto_si_editor_and_hidden_values_survive_language_change(self):
        """Reuse the catalog SI selector and preserve pending field edits across translation changes."""
        headers = self.section.refreshHeaders()
        headers['units']['auto_si'] = True
        headers['units']['hidden'] = False
        headers['units'].save()
        self.window.reserve_cmd.click()
        self.window.purchase_tbl.setCurrentIndex(self.purchase.purchaseModel.index(0, 0))
        model = self.purchase.purchasePropertiesModel
        fields = {model.item(row).data(Qt.ItemDataRole.UserRole)[1]: row for row in range(1, model.rowCount())}
        editor = self.purchase.purchasePropertyDelegate.createEditor(self.window.purch_part_tbl,
            QStyleOptionViewItem(), model.index(fields['units'], 1))
        from ElCommonUI import SiUnitComboBox
        self.assertIsInstance(editor, SiUnitComboBox)
        model.setData(model.index(fields['part_num'], 1), 'Draft')
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(model.index(0, 0).data(), 'Раздел')
        self.assertEqual(model.index(fields['part_num'], 1).data(), 'Draft')
        editor.deleteLater()

    def test_all_purchase_table_widths_restore_after_refresh_and_restart(self):
        """Keep six independent layouts across model resets, language changes and a new window."""
        from PyQt6.QtGui import QStandardItemModel
        from ElData import ElDBDataProj
        self.window.reserve_cmd.click()
        self.window.purchase_tbl.setCurrentIndex(self.purchase.purchaseModel.index(0, 0))
        layouts = {**self.purchase.purchaseLayouts, **self.purchase.ordersUi.layouts}
        expected = {}
        saved_layouts = {}
        for number, (name, layout) in enumerate(layouts.items()):
            view = getattr(self.window, name)
            if view.model() is None:
                view.setModel(QStandardItemModel(1, 3, view))
            app.processEvents()
            header = view.horizontalHeader()
            layout.dragging = True
            for column in range(header.count()):
                header.resizeSection(column, 130 + number * 19 + column * 23)
            layout.dragging = False
            self.assertTrue(layout.saveUserWidths())
            expected[name] = [header.sectionSize(column) for column in range(header.count())]
            saved_layouts[name] = ElDBDataProj.columnWidths(self.factory, layout.settingsKey)
            if layout.scaleColumns and layout.stretchField is None:
                self.assertEqual(sum(saved_layouts[name].values()), 1000000)
                total = sum(expected[name])
                for field, width in zip(layout.fieldNames(), expected[name]):
                    self.assertAlmostEqual(saved_layouts[name][field], 1000000 * width / total, delta=1)
            else:
                self.assertEqual(saved_layouts[name],
                                 {field: width for field, width in zip(layout.fieldNames(), expected[name])
                                  if field != layout.stretchField})
        self.purchase.refreshPurchases()
        self.window.languageManager.setLanguage('ru')
        app.processEvents()
        for name, widths in expected.items():
            header = getattr(self.window, name).horizontalHeader()
            layout = layouts[name]
            if layout.scaleColumns and layout.stretchField is None:
                self.assertEqual(header.length(), max(500, header.parent().viewport().width()))
                self.assertEqual(ElDBDataProj.columnWidths(self.factory, layout.settingsKey),
                                 saved_layouts[name])
                continue
            for column, field in enumerate(layout.fieldNames()):
                if field != layout.stretchField:
                    expected_width = widths[column]
                    if layout.stretchField is not None:
                        expected_width = max(header.minimumSectionSize(), min(expected_width,
                                             header.parent().viewport().width() - header.minimumSectionSize()))
                    self.assertEqual(header.sectionSize(column), expected_width)
        other = MainWindow(self.factory, self.config)
        self.addCleanup(other.languageManager.close)
        self.addCleanup(other.close)
        other_layouts = {**other.purchaseWindow.purchaseLayouts, **other.purchaseWindow.ordersUi.layouts}
        for name, widths in expected.items():
            view = getattr(other, name)
            if view.model() is None:
                view.setModel(QStandardItemModel(1, len(widths), view))
        app.processEvents()
        for name, widths in expected.items():
            header = getattr(other, name).horizontalHeader()
            layout = other_layouts[name]
            if layout.scaleColumns and layout.stretchField is None:
                self.assertEqual(header.length(), max(500, header.parent().viewport().width()))
                self.assertEqual(ElDBDataProj.columnWidths(self.factory, layout.settingsKey),
                                 saved_layouts[name])
                continue
            for column, field in enumerate(layout.fieldNames()):
                if field != layout.stretchField:
                    expected_width = widths[column]
                    if layout.stretchField is not None:
                        expected_width = max(header.minimumSectionSize(), min(expected_width,
                                             header.parent().viewport().width() - header.minimumSectionSize()))
                    self.assertEqual(header.sectionSize(column), expected_width)

    def test_purchase_detail_tables_fill_viewport_and_save_only_fixed_column(self):
        """Resize detail and current-order tables and restore only their fixed column after model replacement."""
        from PyQt6.QtGui import QStandardItemModel
        from PyQt6.QtWidgets import QTableView
        from ElTableLayout import SimpleTableLayout
        from PyQt6.QtTest import QTest
        from ElData import ElDBDataProj
        for name, fields, stretch in (('in_proj_tbl', ('project', 'quantity'), 'project'),
                                      ('purch_part_tbl', ('field', 'value'), 'value')):
            with self.subTest(table=name):
                view = QTableView()
                self.addCleanup(view.close)
                view.setModel(QStandardItemModel(30, 2, view))
                layout = SimpleTableLayout(view, self.factory, name, fields, scale_columns=True)
                self.assertEqual(layout.stretchField, stretch)
                expected_key = name
                self.assertEqual(layout.settingsKey, expected_key)
                view.resize(600, 240)
                view.show()
                app.processEvents()
                fixed = 1 if stretch == fields[0] else 0
                header = view.horizontalHeader()
                header.resizeSection(fixed, 170)
                self.assertTrue(layout.saveUserWidths())
                app.processEvents()
                self.assertEqual(ElDBDataProj.columnWidths(self.factory, layout.settingsKey), {fields[fixed]: 170})
                for width in (800, 450, 650):
                    view.resize(width, 240)
                    app.processEvents()
                    app.processEvents()
                    self.assertEqual(header.sectionSize(fixed), 170)
                    self.assertEqual(header.length(), view.viewport().width())
                    self.assertEqual(view.horizontalScrollBar().maximum(), 0)
                layout.dragging = True
                header.resizeSection(0, header.sectionSize(0) + 20)
                layout.dragging = False
                self.assertEqual(header.length(), view.viewport().width())
                self.assertTrue(layout.saveUserWidths())
                app.processEvents()
                saved = header.sectionSize(fixed)
                self.assertEqual(ElDBDataProj.columnWidths(self.factory, layout.settingsKey), {fields[fixed]: saved})
                view.setModel(QStandardItemModel(0, 2, view))
                QTest.qWait(30)
                self.assertEqual(header.sectionSize(fixed), saved)
                self.assertEqual(header.length(), view.viewport().width())

    def test_remaining_purchase_tables_resize_in_saved_proportions(self):
        """Grow and shrink purchase/order tables without changing saved proportions, including hidden columns."""
        from PyQt6.QtGui import QStandardItemModel
        from PyQt6.QtWidgets import QTableView
        from PyQt6.QtTest import QTest
        from ElTableLayout import SimpleTableLayout
        from ElConstants import PURCHASE_TABLE_COLUMNS, ORDER_TABLE_COLUMNS
        from ElData import ElDBDataProj
        for name in ('purchase_tbl', 'hist_order_tbl'):
            with self.subTest(table=name):
                fields = {**PURCHASE_TABLE_COLUMNS, **ORDER_TABLE_COLUMNS}[name]
                count = len(fields) if fields else 3
                keys = fields or tuple('column_' + str(i) for i in range(count))
                weights = {field: 100 * (index + 1) for index, field in enumerate(keys)}
                ElDBDataProj.saveColumnWidths(self.factory, name, weights)
                view = QTableView()
                self.addCleanup(view.close)
                view.setModel(QStandardItemModel(40, count, view))
                layout = SimpleTableLayout(view, self.factory, name, fields, scale_columns=True)
                view.show()
                for hidden in (False, True):
                    view.setColumnHidden(1, hidden)
                    for width in (1200, 700, 170, 950):
                        view.resize(width, 240)
                        QTest.qWait(20)
                        header = view.horizontalHeader()
                        visible = [i for i in range(count) if not view.isColumnHidden(i)]
                        self.assertEqual(header.length(), max(500, view.viewport().width()))
                        self.assertEqual(view.horizontalScrollBar().maximum() > 0, view.viewport().width() < 500)
                        if width > 500:
                            total = sum(weights[keys[i]] for i in visible)
                            for index in visible:
                                self.assertAlmostEqual(header.sectionSize(index),
                                    view.viewport().width() * weights[keys[index]] / total, delta=1)
                        self.assertEqual(ElDBDataProj.columnWidths(self.factory, name), weights)
                view.setModel(QStandardItemModel(0, count, view))
                QTest.qWait(30)
                self.assertEqual(view.horizontalHeader().length(), view.viewport().width())
                self.assertEqual(layout.minimums, weights)

    def test_proportions_are_saved_only_on_change_and_scroll_below_500(self):
        """Persist normalized shares once; window resize, clicks and unchanged ratios never write."""
        from PyQt6.QtGui import QStandardItemModel
        from PyQt6.QtWidgets import QTableView
        from PyQt6.QtTest import QTest
        from ElTableLayout import SimpleTableLayout
        from ElData import ElDBDataProj
        self.assertEqual(ElDBDataProj.columnProportions({'a': 200, 'b': 300}, {}, ('a', 'b')),
                         {'a': 400000, 'b': 600000})
        view = QTableView()
        self.addCleanup(view.close)
        view.setModel(QStandardItemModel(20, 2, view))
        layout = SimpleTableLayout(view, self.factory, 'ratio-test', ('a', 'b'), scale_columns=True)
        view.resize(900, 240)
        view.show()
        QTest.qWait(30)
        header = view.horizontalHeader()
        header.resizeSection(0, 200)
        header.resizeSection(1, 300)
        self.assertTrue(layout.saveUserWidths())
        saved = ElDBDataProj.columnWidths(self.factory, 'ratio-test')
        self.assertEqual(saved, {'a': 400000, 'b': 600000})
        with mock.patch('ElTableLayout.ElDBDataProj.saveColumnWidths') as writer:
            for width in (1000, 700, 502, 450, 300, 800):
                view.resize(width, 240)
                QTest.qWait(30)
                self.assertEqual(header.length(), max(500, view.viewport().width()))
                self.assertEqual(view.horizontalScrollBar().maximum() > 0, view.viewport().width() < 500)
                self.assertTrue(layout.saveUserWidths())
            # A drag returned to its starting point must also be a no-op.
            before = header.sectionSize(0)
            layout.dragging = True
            header.resizeSection(0, before + 10)
            header.resizeSection(0, before)
            layout.dragging = False
            self.assertTrue(layout.saveUserWidths())
            writer.assert_not_called()
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, 'ratio-test'), saved)

    def test_purchase_absolute_widths_survive_resize_without_writes(self):
        """Keep purchase widths absolute through resize, refresh and no-op saves; scroll when needed."""
        from ElData import ElDBDataProj
        from ElConstants import PURCHASE_TABLE_ABSOLUTE_LAYOUT
        from PyQt6.QtTest import QTest
        layout = self.purchase.purchaseLayouts['purchase_tbl']
        self.assertFalse(layout.scaleColumns)
        view = self.window.purchase_tbl
        header = view.horizontalHeader()
        widths = [180, 140, 160, 110, 220]
        for index, width in enumerate(widths):
            header.resizeSection(index, width)
        self.assertTrue(layout.saveUserWidths())
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, PURCHASE_TABLE_ABSOLUTE_LAYOUT),
                         dict(zip(layout.fieldNames(), widths)))
        self.window.view.setCurrentWidget(self.window.purchases_tab)
        self.window.show()
        with mock.patch('ElTableLayout.ElDBDataProj.saveColumnWidths') as writer:
            for size in (1600, 900, 1200):
                self.window.resize(size, 700)
                QTest.qWait(30)
                self.assertEqual([header.sectionSize(i) for i in range(header.count())], widths)
                self.assertEqual(header.length(), sum(widths))
                self.assertEqual(view.horizontalScrollBar().maximum() > 0,
                                 view.viewport().width() < sum(widths))
                self.assertTrue(layout.saveUserWidths())
            self.purchase.refreshPurchases()
            QTest.qWait(30)
            self.assertEqual([header.sectionSize(i) for i in range(header.count())], widths)
            writer.assert_not_called()

    def test_purchase_explicit_scaling_keeps_mode_settings_separate(self):
        """Load old proportions when scaling is enabled without overwriting saved absolute widths."""
        from ElConstants import PURCHASE_TABLE_ABSOLUTE_LAYOUT
        from ElData import ElDBDataProj
        from PyQt6.QtTest import QTest
        fields = self.purchase.purchaseLayouts['purchase_tbl'].fieldNames()
        absolute = dict(zip(fields, (150, 170, 190, 210, 230)))
        shares = dict(zip(fields, (100000, 150000, 200000, 250000, 300000)))
        ElDBDataProj.saveColumnWidths(self.factory, PURCHASE_TABLE_ABSOLUTE_LAYOUT, absolute)
        ElDBDataProj.saveColumnWidths(self.factory, 'purchase_tbl', shares)
        from PyQt6.QtGui import QStandardItemModel
        from PyQt6.QtWidgets import QTableView
        from ElTableLayout import SimpleTableLayout
        view = QTableView()
        self.addCleanup(view.close)
        view.setModel(QStandardItemModel(0, len(fields), view))
        layout = SimpleTableLayout(view, self.factory, 'purchase_tbl', fields, scale_columns=True)
        view.show()
        QTest.qWait(30)
        self.assertTrue(layout.scaleColumns)
        self.assertEqual(layout.minimums, shares)
        self.assertEqual(view.horizontalHeader().length(), max(500, view.viewport().width()))
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, PURCHASE_TABLE_ABSOLUTE_LAYOUT), absolute)
        self.purchase.purchaseLayouts['purchase_tbl'].setFactory(self.factory)
        QTest.qWait(30)
        header = self.window.purchase_tbl.horizontalHeader()
        self.assertEqual([header.sectionSize(i) for i in range(header.count())], list(absolute.values()))

    def test_purchase_widths_follow_the_selected_database(self):
        """Read widths independently for each catalog and restore the previous database's settings."""
        layout = self.purchase.purchaseLayouts['purchase_tbl']
        header = self.window.purchase_tbl.horizontalHeader()
        header.resizeSection(0, 237)
        self.assertTrue(layout.saveUserWidths())
        first_saved = dict(layout.minimums)
        self.assertEqual(first_saved['model'], 237)
        other = DBFactory(str(self.root / 'other-widths.sqlite'))
        self.addCleanup(other.disconnect)
        try:
            self.purchase.setFactory(other)
            app.processEvents()
            self.assertEqual(layout.minimums, {})
            self.assertEqual([header.sectionSize(i) for i in range(header.count())], [100] * header.count())
            header.resizeSection(0, 319)
            self.assertTrue(layout.saveUserWidths())
        finally:
            self.purchase.setFactory(self.factory)
        app.processEvents()
        self.assertEqual(layout.minimums, first_saved)
        self.assertEqual(header.length(), sum(first_saved.values()))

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
        self.purchase.setFactory(other)
        self.controller.setFactory(other)
        self.assertEqual(self.window.section_list.count(), 1)
        self.assertEqual(self.window.section_list.itemText(0), 'Other')
        self.assertEqual(self.window.section_list.currentIndex(), -1)
        self.assertEqual(self.controller.catalogModel.rowCount(), 0)
        self.assertEqual(self.controller.propertyModel.rowCount(), 0)
        self.assertIsNone(self.controller.selectedComponentId)
        self.assertTrue(self.window.candidats_list.isHidden())
        self.assertTrue(self.window.candidat_lbl.isHidden())

    def test_purchase_splitter_width_survives_restart(self):
        """Persist the order-panel width to disk and restore it in a newly created window.

        @return [None] Retain a narrow order panel without resetting it on tab switches.
        """
        self.window.show()
        self.window.view.setCurrentWidget(self.window.purchases_tab)
        app.processEvents()
        app.processEvents()
        previous = self.config.get_value('purchase_right_width', 'window')
        with mock.patch.object(self.config, 'save') as writer, \
                mock.patch.object(self.config, 'set_value', wraps=self.config.set_value) as updates:
            self.window.purchase_spliter.setSizes([900, 240])
            app.processEvents()
            expected = self.window.purchase_spliter.sizes()[1]
            self.assertEqual(self.config.get_value('purchase_right_width', 'window'), previous)
            self.window.close()
            self.assertEqual(sum(call.args[0] == 'purchase_right_width' for call in updates.call_args_list), 1)
            writer.assert_not_called()
        self.assertEqual(self.config.get_value('purchase_right_width', 'window'), expected)
        self.config.save()
        restored = ElConfig()
        restored.load(self.config.filename)
        reopened = MainWindow(self.factory, restored)
        self.addCleanup(reopened.languageManager.close)
        self.addCleanup(reopened.close)
        reopened.resize(self.window.size())
        reopened.show()
        app.processEvents()
        app.processEvents()
        self.assertAlmostEqual(reopened.purchase_spliter.sizes()[1], expected, delta=1)
        reopened.view.setCurrentWidget(reopened.catalog_tab)
        reopened.view.setCurrentWidget(reopened.purchases_tab)
        app.processEvents()
        self.assertAlmostEqual(reopened.purchase_spliter.sizes()[1], expected, delta=1)

    def test_all_order_columns_translate_without_reloading_the_database(self):
        """Localize status and creation date in the order row while retaining selection.

        @return [None] Translation uses cached order metadata and never touches the unused table.
        """
        from ElData.ElDBDataMarkets import MarketsDataStore
        from ElData.ElDBDataOrders import OrdersDataStore
        self.window.languageManager.setLanguage('en')
        market_id = MarketsDataStore(self.factory.scheme).save(None, 'Shop', '', '')
        order_id = OrdersDataStore(self.factory.scheme).create(market_id, '00123')
        orders = self.purchase.ordersUi
        orders.refreshOrders(order_id)
        model = orders.ordersModel
        self.assertEqual(model.columnCount(), 5)
        self.assertEqual(model.item(0, 3).text(), 'In progress')
        english_date = model.item(0, 4).text()
        self.window.cur_order_tbl.setCurrentIndex(model.index(0, 4))
        with mock.patch.object(orders.ordersStore, 'orders', side_effect=AssertionError('Unexpected reload')):
            self.window.languageManager.setLanguage('ru')
        self.assertEqual(model.headerData(3, Qt.Orientation.Horizontal), 'Статус')
        self.assertNotEqual(model.item(0, 3).text(), 'In progress')
        self.assertNotEqual(model.item(0, 4).text(), english_date)
        selected = self.window.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        self.assertEqual(selected['id'], order_id)
        self.assertNotIn('order_detail_tbl', self.purchase.ordersUi.layouts)

    def test_order_splitter_and_translations_are_independent_of_purchases(self):
        """Restore each page independently, translate moved controls and save order width on exit.

        @return [None] Persist only initialized splitters, without writing during dragging.
        """
        self.config.set_value('order_right_width', 245, 'window')
        self.config.set_value('purchase_right_width', 235, 'window')
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.show()
        app.processEvents()
        self.assertFalse(self.window._order_width_restored)
        self.window.close()
        self.assertEqual(self.config.get_value('order_right_width', 'window'), 245)
        self.window.show()
        self.window.view.setCurrentWidget(self.window.orders_tab)
        app.processEvents()
        app.processEvents()
        self.assertAlmostEqual(self.window.order_splitter.sizes()[1], 245, delta=1)
        self.window.languageManager.setLanguage('ru')
        self.assertEqual(self.window.view.tabText(self.window.view.indexOf(self.window.orders_tab)), 'Заказы')
        self.assertEqual(self.window.view_order_cmd.text(), 'Просмотр заказа')
        self.assertEqual(self.window.order_complete_cmd.text(), 'Завершить заказ')
        with mock.patch.object(self.config, 'set_value', wraps=self.config.set_value) as updates:
            self.window.order_splitter.setSizes([700, 280])
            app.processEvents()
            expected = self.window.order_splitter.sizes()[1]
            self.assertEqual(self.config.get_value('order_right_width', 'window'), 245)
            self.window.close()
            self.assertEqual(sum(call.args[0] == 'order_right_width' for call in updates.call_args_list), 1)
        self.assertEqual(self.config.get_value('purchase_right_width', 'window'), 235)
        reopened = MainWindow(self.factory, self.config)
        self.addCleanup(reopened.languageManager.close)
        self.addCleanup(reopened.close)
        reopened.resize(self.window.size())
        reopened.show()
        reopened.view.setCurrentWidget(reopened.orders_tab)
        app.processEvents()
        app.processEvents()
        self.assertAlmostEqual(reopened.order_splitter.sizes()[1], expected, delta=1)

    def test_unvisited_purchases_keep_saved_splitter_width(self):
        """Do not replace a saved width with geometry from a hidden Purchases tab.

        @return [None] Keep the preference until the tab has actually been laid out.
        """
        self.config.set_value('purchase_right_width', 235, 'window')
        self.window.view.setCurrentWidget(self.window.catalog_tab)
        self.window.show()
        app.processEvents()
        self.assertFalse(self.window._purchase_width_restored)
        self.window.close()
        self.assertEqual(self.config.get_value('purchase_right_width', 'window'), 235)
        self.window.show()
        self.window.view.setCurrentWidget(self.window.purchases_tab)
        app.processEvents()
        app.processEvents()
        self.assertAlmostEqual(self.window.purchase_spliter.sizes()[1], 235, delta=1)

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
        self.assertTrue(self.window.p_link_cmd.isEnabled())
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
