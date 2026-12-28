"""Verify shop order persistence, creation dialogs and purchase table selection."""
import sqlite3
import json
import base64
import plistlib
import tempfile
import unittest
from datetime import datetime
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtCore import Qt, QTimer, QMimeData, QPointF, QPersistentModelIndex, QRect, QUrl
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QMainWindow, QMessageBox, QApplication, QStyleOptionViewItem, QAbstractItemView
from PyQt6.QtGui import QImage, QColor, QDragEnterEvent, QDragMoveEvent, QDropEvent, QPainter, QTextDocument
from PyQt6.QtTest import QSignalSpy

from ElConstants import MAGNIT_TRACKING_PLUGIN_ID, ORDER_STATUS_IN_PROGRESS
from ElConfig import ElConfig
from ElData.ElDBDataMarkets import MarketsDataStore
from ElData.ElDBDataOrders import OrdersDataStore
from ElData.ElDBScheme import DBFactory, DB_VERSION, _migrate_to_17, _migrate_to_19, _migrate_to_20, _migrate_to_21, _migrate_to_25
from ElPartsPluginApi import PLUGIN_TYPE_IMPORT, PLUGIN_TYPE_SHIPMENT_TRACKING
from ElPartsPluginApi.importers import PluginError
from ElOrderDialog import ManualOrderDialog, OrderDialog
from ElParts import Ui_MainWindow
from ElOrderProcessing import OrderProcessing
from ElTranslations import translate
from tests.qt_support import application

app = application()


class OrdersTests(unittest.TestCase):
    """Exercise real order transactions and Qt controls on a disposable database.

    @attr factory [DBFactory] Isolated catalog connection.
    @attr store [OrdersDataStore] Order persistence facade.
    @attr market_id [int] Shop available to the creation dialog.
    """

    def setUp(self):
        """Create an isolated catalog and a shop.

        @return [None] Register database and folder cleanup.
        """
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.factory = DBFactory(str(self.root / 'orders.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.markets = MarketsDataStore(self.factory.scheme)
        self.market_id = self.markets.save(None, 'Components shop', 'https://example.com', 'Description')
        self.store = OrdersDataStore(self.factory.scheme)

    def controller(self):
        """Build the standalone order controller from the generated form.

        @return [OrderProcessing] Independent order controller with window cleanup.
        """
        window = QMainWindow()
        ui = Ui_MainWindow()
        ui.setupUi(window)
        for name, widget in vars(ui).items():
            setattr(window, name, widget)
        self.addCleanup(window.close)
        from types import SimpleNamespace
        from PyQt6.QtGui import QStandardItem, QStandardItemModel
        from ElPluginMgr.repository import ProjectRepository
        from ElPartsPluginApi.importers import ImportedComponent, ImportedProject
        repository = ProjectRepository(self.factory.scheme)
        project_id = repository.save(ImportedProject('Order source', components=[
            ImportedComponent('order-source', 'R1', value_raw='Order part')]),
            'test', 'file:///tmp/order-source')
        component_id = repository.components(project_id)[0]['id']
        model = QStandardItemModel(window.prj_parts_all)
        item = QStandardItem('Order part')
        item.setData(component_id, Qt.ItemDataRole.UserRole)
        model.appendRow(item)
        window.prj_parts_all.setModel(model)
        window.prj_parts_all.setCurrentIndex(model.index(0, 0))
        window.projWindow = SimpleNamespace(project=SimpleNamespace(id=project_id),
            sectionSelector=SimpleNamespace(currentTypeId=None),
            componentsModel=SimpleNamespace(canOrder=lambda _component_id: True,
                                            componentValue=lambda _component_id, _field: 1))
        return OrderProcessing(self.factory, window)

    def test_track_selected_order_with_existing_tracking_number(self):
        """Send the selected order's tracking number only to its delivery plugin."""
        controller = self.controller()
        card_url = 'https://c2c.magnit.ru/tracking/example-card'
        order_id = self.store.create(self.market_id, 'STORE-ORDER-001')
        plugin = SimpleNamespace(enabled=True, manifest=SimpleNamespace(
            id=MAGNIT_TRACKING_PLUGIN_ID, name='Carrier', plugin_type=PLUGIN_TYPE_SHIPMENT_TRACKING))
        plugin_manager = Mock()
        plugin_manager.list_plugins.return_value = [plugin]
        plugin_manager.get.return_value = plugin
        controller.ui.projectImports = Mock(manager=plugin_manager)
        self.store.updatePartField(order_id, 'tracking_plugin_id', plugin.manifest.id)
        controller.refreshOrders(order_id)
        self.assertFalse(controller.ui.track_order_cmd.isEnabled())

        self.store.updatePartField(order_id, 'tracking_number', '000-Отправление 42/B')
        controller.refreshOrders(order_id)
        self.assertTrue(controller.ui.track_order_cmd.isEnabled())
        with (patch('ElOrderProcessing.PluginDataStore.application', return_value=Mock(app_path='  ')),
              patch.object(QMessageBox, 'warning') as warn,
              patch('ElOrderProcessing.run_import_task') as task):
            controller.ui.track_order_cmd.click()
        warn.assert_called_once()
        self.assertIn('browser path is empty', warn.call_args.args[2])
        task.assert_not_called()
        self.assertTrue(controller.ui.track_order_cmd.isEnabled())

        with (patch('ElOrderProcessing.PluginDataStore.application', return_value=Mock(
                    app_path='/Applications/Google Chrome.app')),
              patch('ElOrderProcessing.run_import_task', side_effect=lambda owner, task, **options:
                    task(None, None)),
              patch('ElOrderProcessing.PluginRunner.track_shipment', return_value={
                  'found': True, 'message': 'Found', 'tracking_url': card_url, 'delivery_id': card_url,
              }) as track,
              patch.object(QMessageBox, 'exec') as show_message):
            controller.ui.track_order_cmd.click()
            self.assertEqual(self.store.orders()[0]['delivery_id'], card_url)
            self.assertEqual(self.partFields(controller)['delivery_id'].data(), card_url)
            track.assert_called_once_with(plugin_manager.get.return_value, '000-Отправление 42/B',
                                          cancel=None, on_event=None,
                                          browser_path='/Applications/Google Chrome.app', delivery_id='')
            controller.ui.track_order_cmd.click()
            show_message.assert_not_called()
        plugin_manager.get.assert_called_with(MAGNIT_TRACKING_PLUGIN_ID, expected_type=PLUGIN_TYPE_SHIPMENT_TRACKING)
        self.assertEqual(track.call_count, 2)
        track.assert_called_with(plugin_manager.get.return_value, '000-Отправление 42/B',
                                 cancel=None, on_event=None, browser_path='/Applications/Google Chrome.app',
                                 delivery_id=card_url)
        self.assertTrue(controller.ui.track_order_cmd.isEnabled())
        self.store.updatePartField(order_id, 'tracking_number', '000-Отправление 42/B')
        self.assertEqual(self.store.orders()[0]['delivery_id'], card_url)
        self.store.updatePartField(order_id, 'tracking_number', 'Другой номер')
        self.assertEqual(self.store.orders()[0]['delivery_id'], '')

    def test_delivery_service_editor_and_tracking_button(self):
        """Always offer None and enable tracking only when both order fields are set."""
        controller = self.controller()
        order_id = self.store.create(self.market_id, 'STORE-ORDER-002')
        controller.refreshOrders(order_id)
        service_index = self.partFields(controller)['tracking_plugin_id']
        editor = controller.partDelegate.createEditor(controller.ui, QStyleOptionViewItem(), service_index)
        self.addCleanup(editor.deleteLater)
        self.assertTrue(editor.autoFillBackground())
        self.assertEqual(editor.count(), 1)
        self.assertIsNone(editor.currentData())
        self.assertFalse(controller.ui.track_order_cmd.isEnabled())

        tracker = SimpleNamespace(enabled=True, manifest=SimpleNamespace(
            id='example.tracker', name='Carrier', plugin_type=PLUGIN_TYPE_SHIPMENT_TRACKING))
        importer = SimpleNamespace(enabled=True, manifest=SimpleNamespace(
            id='example.import', name='Importer', plugin_type=PLUGIN_TYPE_IMPORT))
        disabled = SimpleNamespace(enabled=False, manifest=SimpleNamespace(
            id='example.disabled', name='Disabled', plugin_type=PLUGIN_TYPE_SHIPMENT_TRACKING))
        plugin_manager = Mock()
        plugin_manager.list_plugins.return_value = [tracker, importer, disabled]
        plugin_manager.get.side_effect = PluginError('Tracker is unavailable')
        controller.ui.projectImports = Mock(manager=plugin_manager)
        self.store.updatePartField(order_id, 'tracking_number', 'AER016450800')
        controller.refreshOrders(order_id)
        self.assertFalse(controller.ui.track_order_cmd.isEnabled())
        service_index = self.partFields(controller)['tracking_plugin_id']
        editor = controller.partDelegate.createEditor(controller.ui, QStyleOptionViewItem(), service_index)
        self.addCleanup(editor.deleteLater)
        controller.partDelegate.setEditorData(editor, service_index)
        self.assertEqual([editor.itemData(i) for i in range(editor.count())], [None, tracker.manifest.id])
        self.assertIsNone(editor.currentData())
        editor.setCurrentIndex(1)
        controller.partDelegate.setModelData(editor, controller.orderedPartModel, service_index)
        self.assertTrue(controller.ui.track_order_cmd.isEnabled())
        self.assertEqual(self.store.orders()[0]['tracking_plugin_id'], tracker.manifest.id)
        self.assertEqual(self.partFields(controller)['tracking_plugin_id'].data(), 'Carrier')
        with self.assertLogs('ElOrderProcessing', level='DEBUG'), patch.object(QMessageBox, 'information') as show_message:
            controller.ui.track_order_cmd.click()
        show_message.assert_called_once()

        self.store.updatePartField(order_id, 'tracking_plugin_id', None)
        controller.refreshOrders(order_id)
        self.assertFalse(controller.ui.track_order_cmd.isEnabled())

    def test_migration_copies_tracking_plugin_from_saved_delivery_service(self):
        """Keep tracking numbers and copy the previous service's assigned tracker."""
        from ElData.ElDBScheme import DBScheme

        with closing(sqlite3.connect(':memory:')) as conn:
            conn.executescript("""
                CREATE TABLE ENVIRONMENT(name TEXT PRIMARY KEY, value TEXT);
                INSERT INTO ENVIRONMENT VALUES('db_version', '24');
                CREATE TABLE markets(id INTEGER PRIMARY KEY, type TEXT, plugin_id TEXT);
                INSERT INTO markets VALUES(1, 'delivery', 'example.tracker'), (2, 'delivery', NULL);
                CREATE TABLE orders(id INTEGER PRIMARY KEY, tracking_number TEXT, delivery_market_id INTEGER);
                INSERT INTO orders VALUES(1, 'AER016450800', 1), (2, 'ABC001234567', 2);
            """)
            scheme = DBScheme.using(conn)
            _migrate_to_25(scheme)
            self.assertEqual(conn.execute(
                'SELECT tracking_number,tracking_plugin_id FROM orders ORDER BY id'
            ).fetchall(), [('AER016450800', 'example.tracker'), ('ABC001234567', None)])
            self.assertEqual(scheme.getDBVersion(), 25)

    def test_icon_delegate_ignores_events_after_attributes_are_cleared(self):
        """Keep late viewport notifications safe while Python collects an order controller.

        @return [None] Ignore unrelated events when drop callback attributes are already gone.
        """
        from PyQt6.QtCore import QEvent
        controller = self.controller()
        delegate = controller.partDelegate
        column, callback = delegate.dropColumn, delegate.onDrop
        try:
            del delegate.dropColumn
            del delegate.onDrop
            self.assertFalse(delegate.eventFilter(controller.ui.ordered_detail_tbl.viewport(),
                QEvent(QEvent.Type.User)))
        finally:
            delegate.dropColumn, delegate.onDrop = column, callback

    def test_zero_calculated_quantity_is_visible_and_requires_positive_input(self):
        """Display zero shortage without silently replacing it with one orderable part.

        @return [None] Enable saving after positive input only when a shop exists.
        """
        dialog = OrderDialog(self.factory.scheme, quantity=0)
        self.addCleanup(dialog.close)
        ok = dialog.ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok)
        self.assertEqual(dialog.ui.quantity.value(), 0)
        self.assertFalse(ok.isEnabled())
        dialog.ui.quantity.setValue(3)
        self.assertTrue(ok.isEnabled())
        dialog.ui.quantity.setValue(0)
        self.assertFalse(ok.isEnabled())

    def test_project_quantity_warning_blocks_zero_and_below_minimum(self):
        """Validate the project quantity when the user presses OK and allow a larger quantity."""
        dialog = OrderDialog(self.factory.scheme, quantity=4, project_position=(1, 2))
        self.addCleanup(dialog.close)
        dialog.ui.order_id.setText('PROJECT-MINIMUM')
        self.assertEqual(dialog.ui.quantity.value(), 4)
        ok = dialog.ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok)
        with patch('ElOrderDialog.QMessageBox.warning') as warning:
            for quantity in (0, 3):
                with self.subTest(quantity=quantity):
                    warning.reset_mock()
                    dialog.ui.quantity.setValue(quantity)
                    ok.click()
                    warning.assert_called_once()
                    self.assertIn('4', warning.call_args.args[2])
                    self.assertIsNone(dialog.orderId)
                    self.assertEqual(self.store.orders(), [])
            warning.reset_mock()
            dialog.ui.quantity.setValue(6)
            ok.click()
            warning.assert_not_called()
        self.assertEqual(self.store.orders()[0]['quantity'], 6)

    def test_saved_designer_form_initializes_order_controller(self):
        """Load the saved Designer source to catch renamed or missing controller widgets.

        @return [None] Initialize the standalone order controller from .ui independently of generated Python.
        """
        from PyQt6 import uic
        window = uic.loadUi(str(Path(__file__).resolve().parents[1] / 'qt' / 'ElPartsMain.ui'))
        self.addCleanup(window.close)
        controller = OrderProcessing(self.factory, window)
        self.assertIs(window.cur_order_tbl.model(), controller.ordersModel)
        self.assertNotIn('order_detail_tbl', controller.layouts)
        self.assertTrue(window.orders_tab.isAncestorOf(window.order_splitter))

    def test_saved_designer_order_dialog_supports_both_modes(self):
        """Exercise the saved .ui against the controller before regenerating Python."""
        from PyQt6 import uic

        ui_path = Path(__file__).resolve().parents[1] / 'qt' / 'ElOrderWnd.ui'
        form_class, _ = uic.loadUiType(str(ui_path))
        order_id = self.store.create(self.market_id, 'DESIGNER')
        with patch('ElOrderDialog.Ui_OrderWnd', form_class):
            dialog = OrderDialog(self.factory.scheme, project_position=(1, 1), quantity=3)
        self.addCleanup(dialog.close)
        ui = dialog.ui
        self.assertTrue(ui.new_order_radio.isChecked())
        self.assertFalse(ui.order_mode_frm.isHidden())
        self.assertEqual(ui.quantity.value(), 3)
        ui.exist_order_radio.click()
        self.assertTrue(ui.new_order_frm.isHidden())
        self.assertFalse(ui.exist_order_frm.isHidden())
        self.assertIsNone(dialog.selectedOrderId())
        ui.exist_order_tbl.selectRow(0)
        self.assertEqual(dialog.selectedOrderId(), order_id)

    def test_create_order_button_uses_nested_section_keys_and_si_units(self):
        """Create a manual order through the Orders button using a dynamic SI key row."""
        root = self.factory.appendType('Components', None)
        section = self.factory.appendType('Resistors', root, 3)
        headers = section.getHeaders()
        for field, position, caption in (('value', 1, 'Resistance'), ('units', 2, 'Resistance unit')):
            header = headers[field]
            header['is_key'] = field == 'value'
            header['hidden'] = False
            header['position'] = position
            header['display'] = caption
            header.save()
        controller = self.controller()

        def fill_order(dialog):
            """Choose the nested section, enter its key and save the order.

            @param dialog [ManualOrderDialog] Modal form opened by the button.
            @return [int] Qt dialog result.
            """
            from ElCommonUI import SiUnitComboBox
            self.assertTrue(dialog.ui.order_mode_frm.isHidden())
            self.assertTrue(dialog.ui.exist_order_frm.isHidden())
            combo = dialog.ui.part_type
            index = combo.findText('Components/Resistors')
            self.assertGreaterEqual(index, 0)
            combo.setCurrentIndex(index)
            self.assertEqual(dialog.ui.l1.text(), 'Resistance')
            self.assertIs(dialog.editors['value'], dialog.ui.p1)
            unit = dialog.editors['units']
            self.assertIsInstance(unit, SiUnitComboBox)
            self.assertEqual(dialog.labels['units'].text(), 'Resistance unit')
            self.assertIs(dialog.ui.keyLayout.itemAtPosition(1, 1).widget(), unit)
            self.assertEqual(unit.findData('F'), -1)
            self.assertEqual(unit.currentData(), 'R')
            dialog.ui.p1.setText('470')
            unit.selectValue('кОм')
            dialog.ui.order_id.setText('MANUAL-470K')
            dialog.ui.description.setText('For assembly')
            dialog.accept()
            return dialog.result()

        with patch.object(ManualOrderDialog, 'exec', fill_order):
            controller.ui.create_order_cmd.click()

        order, = self.store.orders()
        data = json.loads(order['part_data'])
        self.assertEqual(order['order_number'], 'MANUAL-470K')
        self.assertEqual(order['description'], 'For assembly')
        self.assertEqual(data['type_id'], section.recId)
        self.assertEqual(data['value'], 470)
        self.assertEqual(data['reduced_val'], 470000)
        self.assertEqual(controller.selectedOrder['id'], order['id'])

    def test_order_detail_auto_si_edit_uses_saved_section_and_persists_marker(self):
        """Switch the order section and save a unit from the newly selected dimension."""
        from ElCommonUI import SiUnitComboBox

        resistors = self.factory.appendType('Resistors', None, 3)
        capacitors = self.factory.appendType('Capacitors', None, 2)
        for section in (resistors, capacitors):
            units = section.getHeaders()['units']
            units['hidden'] = False
            units['auto_si'] = True
            units.save()
        order_id = self.store.create(self.market_id, 'AUTO-SI',
                                     part_data={'type_id': resistors.recId, 'value': 4.7, 'units': 'кОм'})
        controller = self.controller()
        controller.refreshOrders(order_id)
        fields = self.partFields(controller)
        view = controller.ui.ordered_detail_tbl
        delegate = controller.partDelegate
        editor = delegate.createEditor(view, QStyleOptionViewItem(), fields['units'])
        self.addCleanup(editor.deleteLater)
        self.assertIsInstance(editor, SiUnitComboBox)
        delegate.setEditorData(editor, fields['units'])
        kiloohm = editor.translations['кОм'][0]
        self.assertEqual(editor.currentData(), kiloohm)
        self.assertEqual(editor.findData('F'), -1)

        self.assertTrue(controller.orderedPartModel.setData(fields['type_id'], capacitors.recId))
        index = self.partFields(controller)['units']
        editor = delegate.createEditor(view, QStyleOptionViewItem(), index)
        self.addCleanup(editor.deleteLater)
        delegate.setEditorData(editor, index)
        self.assertEqual(editor.findData(kiloohm), -1)
        self.assertEqual(editor.currentData(), 'F')
        self.assertEqual(self.partFields(controller)['units'].data(), 'F')
        editor.selectValue('нФ')
        delegate.setModelData(editor, controller.orderedPartModel, index)
        data = json.loads(self.store.orders()[0]['part_data'])
        self.assertEqual(data['type_id'], capacitors.recId)
        self.assertEqual(data['units'], 'nF')
        self.assertEqual(data['reduced_val'], 4.7e-9)

    def test_switching_manual_order_section_replaces_key_rows_and_editor_types(self):
        """Switch between one text key and two keys with a first-row SI selector."""
        from ElCommonUI import SiUnitComboBox

        root = self.factory.appendType('Components', None)
        root_header = root.getHeaders()['part_num']
        root_header['display'] = 'Part identifier'
        root_header.save()
        section = self.factory.appendType('Resistors', None, 3)
        headers = section.getHeaders()
        for field, position, caption in (('units', 0, 'Unit'), ('value', 1, 'Resistance')):
            header = headers[field]
            header['is_key'] = True
            header['position'] = position
            header['display'] = caption
            header.save()

        dialog = ManualOrderDialog(self.factory)
        self.addCleanup(dialog.close)
        ui = dialog.ui
        ui.p1.setText('ABC')
        ui.order_id.setText('123')
        ui.part_type.setCurrentIndex(ui.part_type.findData(section.recId))
        self.assertEqual(list(dialog.editors), ['units', 'value'])
        self.assertEqual(ui.l1.text(), 'Unit')
        self.assertIsInstance(ui.keyLayout.itemAtPosition(0, 1).widget(), SiUnitComboBox)
        self.assertEqual(dialog.labels['value'].text(), 'Resistance')
        self.assertEqual(dialog.keyValues(), {'units': 'R', 'value': ''})

        ui.part_type.setCurrentIndex(ui.part_type.findData(root.recId))
        self.assertEqual(list(dialog.editors), ['part_num'])
        self.assertEqual(ui.l1.text(), 'Part identifier')
        self.assertIs(ui.keyLayout.itemAtPosition(0, 1).widget(), ui.p1)
        self.assertIsNone(ui.keyLayout.itemAtPosition(1, 1))
        self.assertEqual(ui.p1.text(), '')
        self.assertEqual(ui.order_id.text(), '123')

    def test_order_controller_does_not_require_the_former_detail_table(self):
        """Allow the unused table to be renamed before either controller initializes.

        @return [None] Refreshing orders and translations never requires its old widget name.
        """
        window = QMainWindow()
        ui = Ui_MainWindow()
        ui.setupUi(window)
        for name, widget in vars(ui).items():
            if name != 'order_detail_tbl':
                setattr(window, name, widget)
        self.addCleanup(window.close)
        controller = OrderProcessing(self.factory, window)
        order_id = self.store.create(self.market_id, 'NO-DETAIL-TABLE')
        controller.refreshOrders(order_id)
        controller.retranslate()
        self.assertEqual(controller.ordersModel.columnCount(), 6)
        self.assertEqual(controller.ordersModel.item(0, 1).text(), 'NO-DETAIL-TABLE')
        self.assertTrue(window.view_order_cmd.isEnabled())
        unused = getattr(ui, 'order_detail_tbl', None)
        if unused is not None:
            self.assertIsNone(unused.model())

    def partFields(self, controller):
        """Index the selected order's properties by stable internal field name.

        @param controller [OrderProcessing] Active order controller.
        @return [dict[str, QModelIndex]] Value cells, including the icon cell.
        """
        model = controller.orderedPartModel
        return {model.item(row, 0).data(Qt.ItemDataRole.UserRole)[1]: model.index(row, 1)
                for row in range(model.rowCount())}

    def test_order_project_snapshots_survive_reopening_and_clear_for_legacy_orders(self):
        """Preserve purchased source rows independently of live project reservations.

        @return [None] Switch same-named projects by hidden identity and clear stale order details.
        """
        from ElData.ElDBDataParts import orderPartSnapshot
        section = self.factory.appendType('Resistors', None, 3)
        part = self.factory.createPart(section, {'part_num': 'Stock resistor'})
        sources = [dict(project_id=project_id, project_name='Same project', component_id=project_id,
                        model='R', value_raw='10k', footprint='0603', quantity=quantity, reference=reference,
                        description='Imported resistor description')
                   for project_id, quantity, reference in ((11, 2, 'R1, R2'), (22, 1, 'R3'))]
        part_id, snapshot = orderPartSnapshot(self.factory, {'part_id': part.id, 'sources': sources},
                                             section.recId, {})
        order_id = self.store.create(self.market_id, 'PROJECTS', part_id, snapshot)
        sources[0]['reference'] = 'CHANGED'
        controller = self.controller()
        controller.refreshOrders(order_id)
        selector = controller.ui.proj_selector
        self.assertEqual(selector.count(), 2)
        model = controller.ui.parts_by_project.model()
        self.assertEqual(model.columnCount(), 2)
        self.assertEqual(model.rowCount(), 6)
        self.assertEqual(model.index(3, 1).data(), 2)
        self.assertEqual(model.index(4, 1).data(), 'R1, R2')
        self.assertEqual(model.index(5, 1).data(), 'Imported resistor description')
        self.assertIn('R1, R2', model.index(4, 1).data(Qt.ItemDataRole.ToolTipRole))
        self.assertIn('Imported resistor description', model.index(5, 1).data(Qt.ItemDataRole.ToolTipRole))
        document = QTextDocument()
        document.setHtml(model.index(2, 1).data(Qt.ItemDataRole.ToolTipRole))
        self.assertEqual(document.toPlainText().strip(), '0603')
        table, = document.rootFrame().childFrames()
        self.assertEqual(table.format().cellPadding(), 8)
        self.assertEqual(table.cellAt(0, 0).format().background().color().name(), '#fffeeb')
        text = table.cellAt(0, 0).firstCursorPosition().block().begin().fragment()
        self.assertEqual(text.charFormat().fontPointSize(), 15)
        selector.setCurrentIndex(selector.findData(22))
        self.assertEqual(model.rowCount(), 6)
        self.assertEqual(model.index(3, 1).data(), 1)
        self.assertEqual(model.index(4, 1).data(), 'R3')
        controller.refreshOrders(order_id)
        self.assertEqual(selector.currentData(), 22)
        controller.retranslate()
        self.assertEqual(model.index(4, 1).data(), 'R3')
        legacy_id = self.store.create(self.market_id, 'LEGACY')
        controller.refreshOrders(legacy_id)
        self.assertEqual(selector.count(), 0)
        self.assertFalse(selector.isEnabled())
        self.assertEqual(model.rowCount(), 0)

    def test_selected_purchase_is_linked_on_actual_order_creation(self):
        """Capture a linked purchase at Start and restore all part fields after reopening.

        @return [None] Keep internal IDs hidden and include an icon even when its header is hidden.
        """
        section = self.factory.appendType('Resistors', None, 3)
        part = self.factory.createPart(section, {'part_num': 'R-ORDER', 'value': 10, 'units': 'kR'})
        controller = self.controller()
        snapshot = {'type_id': section.recId, 'part_num': 'R-ORDER', 'value': 10, 'units': 'kR'}
        def accept_order():
            """Accept the real creation dialog. @return [None] Persist its captured purchase."""
            dialog = app.activeModalWidget()
            dialog.ui.order_id.setText('LINKED')
            dialog.accept()
        with patch('ElOrderProcessing.ElDBDataParts.projectOrderSnapshot', return_value=(part.id, snapshot)):
            QTimer.singleShot(0, accept_order)
            controller.ui.order_part_cmd.click()
        order = self.store.orders()[0]
        self.assertEqual(order['part_id'], part.id)
        self.assertEqual(json.loads(order['part_data'])['part_num'], 'R-ORDER')
        fields = self.partFields(controller)
        self.assertEqual(fields['part_num'].data(), 'R-ORDER')
        self.assertIn('icon', fields)
        self.assertNotIn('id', fields)
        self.assertTrue(controller.partDelegate.acceptsDrop(fields['icon']))
        self.assertFalse(controller.partDelegate.acceptsDrop(fields['part_num']))
        with closing(sqlite3.connect(self.factory.scheme.db.dbPath)) as connection:
            restored = OrdersDataStore(connection).orders()[0]
        self.assertEqual(restored['part_id'], part.id)
        self.assertEqual(json.loads(restored['part_data'])['value'], part['value'])

    def test_sparse_legacy_order_icon_paints_without_package(self):
        """Render the production crash case: a diode order containing only its section ID.

        @return [None] Paint the default icon without requiring a package or changing the snapshot.
        """
        section = self.factory.appendType('Диод', None, 5)
        order_id = self.store.create(self.market_id, 'SPARSE-LEGACY', part_data={'type_id': section.recId})
        controller = self.controller()
        controller.refreshOrders(order_id)
        icon = self.partFields(controller)['icon']
        picture = QImage(200, 90, QImage.Format.Format_ARGB32)
        picture.fill(QColor('white'))
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, 200, 90)
        option.widget = controller.ui.ordered_detail_tbl
        painter = QPainter(picture)
        try:
            controller.partDelegate.paint(painter, option, icon)
        finally:
            painter.end()
        self.assertEqual(json.loads(self.store.orders()[0]['part_data']), {'type_id': section.recId})

    def test_unmatched_part_snapshot_and_native_image_drop_survive_selection_changes(self):
        """Drop an external image onto a snapshot icon and preserve it after refreshing orders.

        @return [None] Legacy orders clear properties and delayed drops cannot change another order.
        """
        section = self.factory.appendType('Resistors', None, 3)
        data = {'type_id': section.recId, 'part_num': 'UNMATCHED', 'value': 100,
                'units': 'kR', 'package': '0603', 'icon': ''}
        order_id = self.store.create(self.market_id, 'SNAPSHOT', part_data=data)
        controller = self.controller()
        controller.refreshOrders(order_id)
        window = controller.ui
        window.resize(1100, 800)
        window.show()
        window.view.setCurrentWidget(window.orders_tab)
        window.toolBox_3.setCurrentWidget(window.cur_order_tab)
        app.processEvents()
        fields = self.partFields(controller)
        index = fields['icon']
        view = window.ordered_detail_tbl
        view.scrollTo(index)
        app.processEvents()
        mime = QMimeData()
        picture = QImage(24, 20, QImage.Format.Format_ARGB32)
        picture.fill(QColor('red'))
        mime.setImageData(picture)
        pos = view.visualRect(index).center()
        enter = QDragEnterEvent(pos, Qt.DropAction.CopyAction, mime,
                               Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(view.viewport(), enter)
        self.assertTrue(enter.isAccepted())
        drop = QDropEvent(QPointF(pos), Qt.DropAction.CopyAction, mime,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(view.viewport(), drop)
        self.assertTrue(drop.isAccepted())
        for _ in range(5):
            app.processEvents()
        order = next(order for order in self.store.orders() if order['id'] == order_id)
        path = Path(self.factory.getIconsDir(), json.loads(order['part_data'])['icon'])
        self.assertTrue(path.is_file())
        self.assertFalse(QImage(str(path)).isNull())
        self.assertEqual(self.partFields(controller)['part_num'].data(), 'UNMATCHED')
        legacy = self.store.create(self.market_id, 'NO-PART')
        pending = QPersistentModelIndex(self.partFields(controller)['icon'])
        controller.refreshOrders(legacy)
        controller.partDelegate._applyDroppedMime(pending, mime)
        unchanged = next(item for item in self.store.orders() if item['id'] == order_id)
        self.assertEqual(json.loads(unchanged['part_data'])['icon'], path.name)
        self.assertEqual(set(self.partFields(controller)),
                         {'type_id', 'order_quantity', 'tracking_plugin_id', 'tracking_number', 'delivery_id', 'order_description'})
        controller.refreshOrders(order_id)
        self.assertEqual(self.partFields(controller)['icon'].data(), path.name)

    def test_order_icon_row_accepts_file_and_browser_drops_through_shared_delegate(self):
        """Drop file and browser images onto either cell of the order icon row using native Qt events.

        @return [None] Persist PNGs through the shared handler, leaving the catalog and history protected.
        """
        section = self.factory.appendType('Drop order section', None, 3)
        part = self.factory.createPart(section, {'part_num': 'ORDER-DROP'})
        order_id = self.store.create(self.market_id, 'NATIVE-DROP', part_id=part.id)
        controller = self.controller()
        controller.refreshOrders(order_id)
        window = controller.ui
        window.resize(1100, 800)
        window.show()
        window.view.setCurrentWidget(window.orders_tab)
        window.toolBox_3.setCurrentWidget(window.cur_order_tab)
        view = window.ordered_detail_tbl
        self.assertEqual(view.dragDropMode(), QAbstractItemView.DragDropMode.DropOnly)
        self.assertEqual(view.defaultDropAction(), Qt.DropAction.CopyAction)
        self.assertTrue(view.acceptDrops())
        self.assertTrue(view.viewport().acceptDrops())
        icon = self.partFields(controller)['icon']
        editor = controller.partDelegate.createEditor(view.viewport(), QStyleOptionViewItem(), icon)
        self.assertFalse(editor.acceptDrops())
        editor.deleteLater()
        picture = QImage(30, 22, QImage.Format.Format_ARGB32)
        picture.fill(QColor('blue'))
        image_file = self.root / 'order source image.png'
        self.assertTrue(picture.save(str(image_file)))
        file_mime = QMimeData()
        file_mime.setUrls([QUrl.fromLocalFile(str(image_file))])
        browser_mime = QMimeData()
        encoded = base64.b64encode(image_file.read_bytes()).decode('ascii')
        browser_mime.setHtml('<img src="data:image/png;base64,' + encoded + '">')
        for column, mime in ((0, file_mime), (1, browser_mime)):
            icon = self.partFields(controller)['icon']
            target = icon.siblingAtColumn(column)
            self.assertEqual(controller.partDelegate.dropIndex(target), icon)
            self.assertFalse(controller.partDelegate.dropIndex(self.partFields(controller)['part_num']).isValid())
            view.scrollTo(target)
            app.processEvents()
            point = view.visualRect(target).center()
            enter = QDragEnterEvent(point, Qt.DropAction.CopyAction, mime,
                                   Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(view.viewport(), enter)
            self.assertTrue(enter.isAccepted())
            move = QDragMoveEvent(point, Qt.DropAction.CopyAction, mime,
                                 Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(view.viewport(), move)
            self.assertTrue(move.isAccepted())
            drop = QDropEvent(QPointF(point), Qt.DropAction.CopyAction, mime,
                             Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
            QApplication.sendEvent(view.viewport(), drop)
            self.assertTrue(drop.isAccepted())
            mime.clear()
            for _ in range(5):
                app.processEvents()
            data = json.loads(self.store.orders()[0]['part_data'])
            saved = QImage(str(Path(self.factory.getIconsDir(), data['icon'])))
            self.assertFalse(saved.isNull())
            self.assertEqual(saved.pixelColor(0, 0), QColor('blue'))
            self.assertEqual(self.factory.loadElementById(part.id)['icon'], part['icon'])
        original_icon = self.store.orders()[0]['part_data']
        self.store.complete(order_id, False)
        controller.refreshOrders(order_id)
        icon = self.partFields(controller)['icon']
        self.assertFalse(controller.partDelegate.dropIndex(icon).isValid())
        self.assertFalse(controller.partDelegate.dropIndex(icon.siblingAtColumn(0)).isValid())
        self.assertEqual(self.store.orders()[0]['part_data'], original_icon)

    def test_unmatched_purchase_is_captured_from_the_creation_dialog(self):
        """Persist an unmatched purchase draft without forcing a catalog-card creation.

        @return [None] Preserve its original nominal scale and normalized fields after reopening.
        """
        section = self.factory.appendType('Resistors', None, 3)
        controller = self.controller()
        snapshot = {'type_id': section.recId, 'part_num': 'DRAFT', 'value': 100,
                    'units': 'kR', 'max_voltage': '50V'}
        def accept_order():
            """Save the live order dialog. @return [None] Capture its pending part snapshot."""
            dialog = app.activeModalWidget()
            dialog.ui.order_id.setText('DRAFT-ORDER')
            dialog.accept()
        with patch('ElOrderProcessing.ElDBDataParts.projectOrderSnapshot', return_value=(None, snapshot)):
            QTimer.singleShot(0, accept_order)
            controller.ui.order_part_cmd.click()
        order = self.store.orders()[0]
        self.assertIsNone(order['part_id'])
        data = json.loads(order['part_data'])
        self.assertEqual(data['part_num'], 'DRAFT')
        self.assertEqual(data['value'], 100)
        self.assertEqual(data['units'], 'kR')
        self.assertEqual(data['type_id'], section.recId)
        self.assertEqual(data['max_voltage'], '50V')
        self.assertEqual(self.partFields(controller)['part_num'].data(), 'DRAFT')
        self.assertIn('icon', self.partFields(controller))

    def test_linked_icon_updates_only_order_snapshot(self):
        """Persist the order icon while preserving every catalog field.

        @return [None] Keep the existing nominal and reject drops into text property cells.
        """
        section = self.factory.appendType('Resistors', None, 3)
        part = self.factory.createPart(section, {'part_num': 'R-ICON', 'value': 10, 'units': 'kR'})
        data = {field: part[field] for field in ('type_id', 'part_num', 'value', 'units', 'package', 'icon')}
        order_id = self.store.create(self.market_id, 'ICON', part_id=part.id, part_data=data)
        controller = self.controller()
        controller.refreshOrders(order_id)
        fields = self.partFields(controller)
        picture = QImage(16, 16, QImage.Format.Format_ARGB32)
        picture.fill(QColor('blue'))
        self.assertFalse(controller.setDroppedPartIcon(fields['part_num'], picture))
        self.assertTrue(controller.setDroppedPartIcon(fields['icon'], picture))
        restored = self.factory.loadElementById(part.id)
        self.assertEqual(restored['icon'], part['icon'])
        self.assertEqual(restored['value'], part['value'])
        self.assertEqual(restored['units'], part['units'])
        order = self.store.orders()[0]
        self.assertTrue(Path(self.factory.getIconsDir(), json.loads(order['part_data'])['icon']).is_file())

    def test_order_part_migration_preserves_legacy_orders_and_rolls_back(self):
        """Upgrade the actual version 18 order shape atomically and allow retry.

        @return [None] Keep legacy order values and add empty optional part metadata.
        """
        scheme = self.factory.scheme
        scheme.db.execute('DROP TABLE orders')
        scheme.db.execute("CREATE TABLE orders(id INTEGER PRIMARY KEY, market_id INTEGER, market_name TEXT, "
                          "order_number TEXT, status TEXT, created_at TEXT)")
        scheme.db.execute("INSERT INTO orders VALUES(1,NULL,'Legacy','001','in_progress','2026-12-01')")
        scheme.setEnvironment('db_version', 18)
        scheme.db.commit()
        execute = scheme.db.execute
        def fail_version(sql, *args):
            """Inject a failure after DDL. @param sql [str]; args [tuple] SQL arguments."""
            if "value='19'" in sql:
                raise RuntimeError('Injected migration failure')
            return execute(sql, *args)
        with patch.object(scheme.db, 'execute', side_effect=fail_version):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(RuntimeError):
                _migrate_to_19(scheme)
        self.assertEqual(scheme.getDBVersion(), 18)
        self.assertNotIn('part_id', {row[1] for row in scheme.db.table_info('orders')})
        scheme.migrate()
        self.assertEqual(scheme.getDBVersion(), DB_VERSION)
        order = self.store.orders()[0]
        self.assertEqual(order['order_number'], '001')
        self.assertIsNone(order['part_id'])
        self.assertEqual(json.loads(order['part_data']), {})
        _migrate_to_19(scheme)
        self.assertEqual(len(self.store.orders()), 1)

    def test_quantity_dialog_and_independent_editable_part_snapshot(self):
        """Create a quantity-bearing order and edit its snapshot without modifying catalog data.

        @return [None] Verify persistence, hidden fields, bold keys, section changes and quantity updates.
        """
        section = self.factory.appendType('Order section', None, 3)
        headers = section.refreshHeaders()
        for field, hidden, key in (('part_num', False, True), ('value', False, False),
                                   ('description', True, False), ('icon', True, False)):
            headers[field]['hidden'] = hidden
            headers[field]['is_key'] = key
            headers[field].save()
        headers['part_num']['display'] = 'Custom order model'
        headers['part_num'].save()
        part = self.factory.createPart(section, {'part_num': 'Original', 'value': 10, 'quantity': 99,
                                                'description': 'Hidden'})
        dialog = OrderDialog(self.factory.scheme, part_id=part.id)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.ui.quantity.value(), 1)
        dialog.ui.quantity.setValue(7)
        dialog.ui.order_id.setText('QUANTITY')
        dialog.accept()
        order_id = dialog.orderId
        self.assertEqual(self.store.orders()[0]['quantity'], 7)
        part['part_num'] = 'Changed catalog'
        part.save()
        controller = self.controller()
        controller.refreshOrders(order_id)
        self.assertEqual(controller.ordersModel.index(0, 2).data(), 7)
        fields = self.partFields(controller)
        editor = controller.partDelegate.createEditor(controller.ui.ordered_detail_tbl, None, fields['type_id'])
        controller.partDelegate.setEditorData(editor, fields['type_id'])
        self.assertEqual(editor.currentData(), section.recId)
        editor.deleteLater()
        self.assertNotIn('description', fields)
        self.assertNotIn('icon', fields)
        self.assertEqual(fields['part_num'].data(), 'Original')
        self.assertEqual(fields['part_num'].siblingAtColumn(0).data(), 'Custom order model')
        self.assertTrue(controller.orderedPartModel.item(fields['part_num'].row(), 0).font().bold())
        self.assertFalse(controller.orderedPartModel.item(fields['value'].row(), 0).font().bold())
        self.assertTrue(all(controller.orderedPartModel.flags(index) & Qt.ItemFlag.ItemIsEditable
                            for index in fields.values()))
        self.assertTrue(controller.orderedPartModel.setData(fields['part_num'], 'Edited order'))
        fields = self.partFields(controller)
        self.assertTrue(controller.orderedPartModel.setData(fields['order_quantity'], 12))
        self.assertEqual(controller.ordersModel.index(0, 2).data(), 12)
        self.assertEqual(self.factory.loadElementById(part.id)['quantity'], 99)
        self.assertEqual(self.factory.loadElementById(part.id)['part_num'], 'Changed catalog')
        fields = self.partFields(controller)
        self.assertFalse(controller.orderedPartModel.setData(fields['order_quantity'], 0))
        other = self.factory.appendType('Other order section', None, 3)
        self.assertTrue(controller.orderedPartModel.setData(fields['type_id'], other.recId))
        reopened = OrdersDataStore(self.factory.scheme).orders()[0]
        data = json.loads(reopened['part_data'])
        self.assertEqual(data['type_id'], other.recId)
        self.assertEqual(data['part_num'], 'Edited order')
        self.assertEqual(reopened['quantity'], 12)
        with self.assertRaises(ValueError):
            self.store.create(self.market_id, 'INVALID', quantity=1.5)

    def test_quantity_migration_is_atomic_and_preserves_snapshots(self):
        """Upgrade version 19 with a default quantity and preserve saved order properties.

        @return [None] Verify rollback, successful retry and safe repetition of migration 20.
        """
        order_id = self.store.create(self.market_id, 'LEGACY-QTY', part_data={'part_num': 'Snapshot'})
        scheme = self.factory.scheme
        scheme.db.execute('ALTER TABLE orders DROP COLUMN quantity')
        scheme.setEnvironment('db_version', 19)
        scheme.db.commit()
        execute = scheme.db.execute

        def fail_version(sql, *args):
            """Fail the version write. @param sql [str]; args [tuple] Bound SQL parameters."""
            if "value='20'" in sql:
                raise RuntimeError('Injected quantity migration failure')
            return execute(sql, *args)

        with patch.object(scheme.db, 'execute', side_effect=fail_version):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(RuntimeError):
                _migrate_to_20(scheme)
        self.assertEqual(scheme.getDBVersion(), 19)
        self.assertNotIn('quantity', {row[1] for row in scheme.db.table_info('orders')})
        _migrate_to_20(scheme)
        _migrate_to_20(scheme)
        order = self.store.orders()[0]
        self.assertEqual(order['id'], order_id)
        self.assertEqual(order['quantity'], 1)
        self.assertEqual(json.loads(order['part_data']), {'part_num': 'Snapshot'})

    def test_order_description_migration_and_detail_edit(self):
        """Add a blank description to existing orders and edit it through the property model."""
        order_id = self.store.create(self.market_id, 'DESCRIPTION', part_data={'description': 'Catalog text'})
        scheme = self.factory.scheme
        scheme.db.execute('ALTER TABLE orders DROP COLUMN description')
        scheme.setEnvironment('db_version', 22)
        scheme.db.commit()
        scheme.migrate()
        self.assertEqual(scheme.getDBVersion(), DB_VERSION)
        controller = self.controller()
        controller.refreshOrders(order_id)
        index = self.partFields(controller)['order_description']
        self.assertEqual(index.data(), '')
        self.assertIsNone(index.data(Qt.ItemDataRole.ToolTipRole))
        description = 'Shipment <note>\nSecond line'
        self.assertTrue(controller.orderedPartModel.setData(index, description))
        order, = self.store.orders()
        self.assertEqual(order['description'], description)
        self.assertEqual(json.loads(order['part_data'])['description'], 'Catalog text')
        self.assertEqual(controller.ordersModel.index(0, 5).data(), description)
        index = self.partFields(controller)['order_description']
        self.assertEqual(index.data(), description)
        self.assertIn('Shipment &lt;note&gt;<br>Second line', index.data(Qt.ItemDataRole.ToolTipRole))
        label = index.siblingAtColumn(0)
        self.assertIn(label.data(), label.data(Qt.ItemDataRole.ToolTipRole))

    def test_tracking_number_migration_and_order_property_edit(self):
        """Upgrade a version 21 order, then edit and clear its tracking text through the table."""
        order_id = self.store.create(self.market_id, 'TRACKED-ORDER', part_data={'part_num': 'Snapshot'})
        scheme = self.factory.scheme
        scheme.db.execute('ALTER TABLE orders DROP COLUMN tracking_number')
        scheme.setEnvironment('db_version', 21)
        scheme.db.commit()
        scheme.migrate()
        self.assertEqual(scheme.getDBVersion(), DB_VERSION)
        controller = self.controller()
        controller.refreshOrders(order_id)
        index = self.partFields(controller)['tracking_number']
        self.assertEqual(index.data(), '')
        editor = controller.partDelegate.createEditor(controller.ui.ordered_detail_tbl, QStyleOptionViewItem(), index)
        editor.setText('  0012ABC345  ')
        controller.partDelegate.setModelData(editor, controller.orderedPartModel, index)
        editor.deleteLater()

        order, = self.store.orders()
        self.assertEqual(order['order_number'], 'TRACKED-ORDER')
        self.assertEqual(order['tracking_number'], '0012ABC345')
        self.assertEqual(json.loads(order['part_data']), {'part_num': 'Snapshot'})
        index = self.partFields(controller)['tracking_number']
        self.assertEqual(index.data(), '0012ABC345')
        self.assertTrue(controller.orderedPartModel.setData(index, ''))
        self.assertEqual(self.store.orders()[0]['tracking_number'], '')

    def test_legacy_order_backfill_fills_missing_fields_and_preserves_order_values(self):
        """Run migration 21 on already-upgraded orders with empty or incomplete property snapshots.

        @return [None] Preserve edited values, quantities, statuses and project sources; fill section and missing fields.
        """
        section = self.factory.appendType('Backfill section', None, 3)
        part = self.factory.createPart(section, dict(part_num='Catalog MPN', value=10, units='kR',
            description='Catalog description', package='0603', present=True, quantity=101, price=2.5))
        sources = [dict(project_id=17, component_id=19, reference='R1')]
        snapshots = [{}, dict(part_num='Order MPN', value=0, price=0, present=False,
                              description='', package=None, type_id=0, _purchase_sources=sources),
                     {'part_num': 'Closed order MPN'}]
        order_ids = []
        for position, snapshot in enumerate(snapshots):
            order_id = self.store.create(self.market_id, 'BACKFILL-' + str(position), part_id=part.id, quantity=7)
            order_ids.append(order_id)
            self.factory.scheme.db.execute('UPDATE orders SET part_data=? WHERE id=?',
                                            (json.dumps(snapshot), order_id))
            self.factory.scheme.db.commit()
        self.factory.scheme.db.execute('UPDATE orders SET status=? WHERE id=?', ('Cancel', order_ids[2]))
        self.factory.scheme.db.commit()
        unlinked_id = self.store.create(self.market_id, 'UNLINKED', part_data={'part_num': 'No link'}, quantity=9)
        scheme = self.factory.scheme
        scheme.setEnvironment('db_version', 20)
        scheme.db.commit()
        scheme.migrate()
        self.assertEqual(scheme.getDBVersion(), DB_VERSION)
        orders = {row['id']: row for row in self.store.orders()}
        empty = json.loads(orders[order_ids[0]]['part_data'])
        self.assertEqual(empty['part_num'], 'Catalog MPN')
        self.assertEqual(empty['type_id'], section.recId)
        partial = json.loads(orders[order_ids[1]]['part_data'])
        self.assertEqual(partial['part_num'], 'Order MPN')
        self.assertEqual(partial['value'], 0)
        self.assertEqual(partial['price'], 0)
        self.assertIs(partial['present'], False)
        self.assertEqual(partial['description'], 'Catalog description')
        self.assertEqual(partial['package'], '0603')
        self.assertEqual(partial['type_id'], section.recId)
        self.assertEqual(partial['_purchase_sources'], sources)
        self.assertEqual(orders[order_ids[1]]['quantity'], 7)
        self.assertEqual(orders[order_ids[2]]['status'], 'Cancel')
        self.assertEqual(json.loads(orders[order_ids[2]]['part_data'])['part_num'], 'Closed order MPN')
        self.assertEqual(json.loads(orders[unlinked_id]['part_data']), {'part_num': 'No link'})
        self.assertEqual(orders[unlinked_id]['quantity'], 9)
        _migrate_to_21(scheme)
        self.assertEqual({row['id']: row for row in self.store.orders()}, orders)
        self.assertEqual(self.factory.loadElementById(part.id)['quantity'], 101)

    def test_legacy_order_backfill_rolls_back_all_snapshots_on_version_failure(self):
        """Roll back copied properties and the version marker together when migration 21 fails.

        @return [None] Leave version 20 and the original empty snapshot available for retry.
        """
        section = self.factory.appendType('Atomic backfill', None, 3)
        part = self.factory.createPart(section, {'part_num': 'Backfill atomic'})
        order_id = self.store.create(self.market_id, 'BACKFILL-ROLLBACK', part_id=part.id)
        scheme = self.factory.scheme
        scheme.db.execute('UPDATE orders SET part_data=? WHERE id=?', ('{}', order_id))
        scheme.setEnvironment('db_version', 20)
        scheme.db.commit()
        execute = scheme.db.execute

        def fail_version(sql, *args):
            """Fail the version write. @param sql [str]; args [tuple] Bound parameters."""
            if "value='21'" in sql:
                raise RuntimeError('Injected legacy snapshot backfill failure')
            return execute(sql, *args)

        with patch.object(scheme.db, 'execute', side_effect=fail_version):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(RuntimeError):
                _migrate_to_21(scheme)
        self.assertEqual(scheme.getDBVersion(), 20)
        self.assertEqual(self.store.orders()[0]['part_data'], '{}')
        _migrate_to_21(scheme)
        self.assertEqual(json.loads(self.store.orders()[0]['part_data'])['part_num'], 'Backfill atomic')

    def finishThroughDialog(self, controller, role):
        """Choose an actual completion prompt button by role.

        @param controller [OrderProcessing]; role [QMessageBox.ButtonRole] Requested outcome.
        @return [None] Ensure persistence did not produce an error dialog.
        """
        def choose_outcome():
            """Click the requested modal choice. @return [None] Close the completion prompt."""
            prompt = app.activeModalWidget()
            button = next(button for button in prompt.buttons() if prompt.buttonRole(button) == role)
            button.click()
        QTimer.singleShot(0, choose_outcome)
        with patch('ElOrderProcessing.QMessageBox.critical') as error:
            controller.ui.order_complete_cmd.click()
        error.assert_not_called()

    def test_cancelled_order_moves_to_history_and_detail_edits_are_discarded(self):
        """Cancel through the prompt, preserve stock, and allow history copy editors without mutation.

        @return [None] Verify status color, history selection and protection in both model and database.
        """
        section = self.factory.appendType('Cancel section', None, 3)
        part = self.factory.createPart(section, {'part_num': 'Cancelled part', 'quantity': 5})
        order_id = self.store.create(self.market_id, 'CANCELLED', part_id=part.id, quantity=3)
        self.store.updatePartField(order_id, 'part_num', 'Cancelled snapshot edit')
        controller = self.controller()
        matching_signal = QSignalSpy(controller.partReceived)
        catalog_signal = QSignalSpy(controller.catalogSelectionRequested)
        controller.refreshOrders(order_id)
        self.finishThroughDialog(controller, QMessageBox.ButtonRole.DestructiveRole)
        self.assertEqual(len(matching_signal), 0)
        self.assertEqual(len(catalog_signal), 0)
        order = self.store.orders()[0]
        self.assertEqual(order['status'], 'Cancel')
        self.assertEqual(self.factory.loadElementById(part.id)['quantity'], 5)
        self.assertEqual(self.factory.loadElementById(part.id)['part_num'], 'Cancelled part')
        self.assertEqual(controller.ordersModel.rowCount(), 0)
        self.assertEqual(controller.historyModel.rowCount(), 1)
        self.assertEqual(controller.historyModel.item(0, 3).foreground().color(), QColor('red'))
        self.assertTrue(controller.historySelected)
        self.assertIs(controller.ui.toolBox_3.currentWidget(), controller.ui.cur_order_tab)
        self.assertEqual(controller.ui.hist_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)['id'],
                         order_id)
        self.assertFalse(controller.ui.order_complete_cmd.isEnabled())
        fields = self.partFields(controller)
        index = fields['part_num']
        original = index.data()
        self.assertTrue(controller.orderedPartModel.flags(index) & Qt.ItemFlag.ItemIsEditable)
        self.assertTrue(controller.orderedPartModel.flags(index.siblingAtColumn(0)) & Qt.ItemFlag.ItemIsEditable)
        self.assertFalse(controller.orderedPartModel.setData(index, 'Discarded'))
        self.assertFalse(controller.orderedPartModel.setData(index.siblingAtColumn(0), 'Discarded label'))
        editor = controller.partDelegate.createEditor(controller.ui.ordered_detail_tbl, None, index)
        controller.partDelegate.setEditorData(editor, index)
        self.assertEqual(editor.text(), original)
        editor.setText('Discarded paste')
        controller.partDelegate.setModelData(editor, controller.orderedPartModel, index)
        editor.deleteLater()
        self.assertEqual(index.data(), original)
        self.assertEqual(self.store.orders()[0]['part_data'], order['part_data'])
        if 'icon' in fields:
            self.assertFalse(controller.partDelegate.acceptsDrop(fields['icon']))
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(ValueError):
            self.store.updatePartField(order_id, 'part_num', 'Blocked')
        with self.assertRaises(ValueError):
            self.store.setPartIcon(order_id, 'blocked.png')
        self.assertEqual(self.store.orders()[0]['part_data'], order['part_data'])

    def test_delivered_order_updates_catalog_once_and_moves_to_green_history(self):
        """Increment existing stock and retain catalog fields through the real completion prompt.

        @return [None] Verify atomic receipt, catalog parameters, history color and duplicate protection.
        """
        section = self.factory.appendType('Delivery section', None, 3)
        part = self.factory.createPart(section, {'part_num': 'Original', 'quantity': 5, 'value': 10, 'units': 'kR'})
        order_id = self.store.create(self.market_id, 'DELIVERED', part_id=part.id, quantity=3)
        self.store.updatePartField(order_id, 'part_num', 'Received snapshot')
        controller = self.controller()
        matching_signal = QSignalSpy(controller.partReceived)
        catalog_signal = QSignalSpy(controller.catalogSelectionRequested)
        controller.refreshOrders(order_id)
        self.finishThroughDialog(controller, QMessageBox.ButtonRole.RejectRole)
        self.assertEqual(len(matching_signal), 0)
        self.assertEqual(len(catalog_signal), 0)
        self.assertEqual(self.store.orders()[0]['status'], ORDER_STATUS_IN_PROGRESS)
        self.assertEqual(controller.historyModel.rowCount(), 0)
        self.finishThroughDialog(controller, QMessageBox.ButtonRole.AcceptRole)
        self.assertEqual(list(matching_signal), [[part.id]])
        self.assertEqual(list(catalog_signal), [[part.id]])
        stored = self.factory.loadElementById(part.id)
        self.assertEqual(stored['quantity'], 8)
        self.assertEqual(stored['part_num'], 'Original')
        self.assertTrue(stored['present'])
        self.assertEqual(self.store.orders()[0]['status'], 'completed')
        self.assertEqual(controller.ordersModel.rowCount(), 0)
        self.assertEqual(controller.historyModel.item(0, 3).foreground().color(), QColor('green'))
        self.assertIs(controller.ui.toolBox_3.currentWidget(), controller.ui.cur_order_tab)
        self.assertEqual(controller.ui.hist_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)['id'],
                         order_id)
        self.assertEqual(self.partFields(controller)['order_quantity'].data(), 3)
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(ValueError):
            self.store.complete(order_id, True)
        self.assertEqual(self.factory.loadElementById(part.id)['quantity'], 8)

    def test_delivery_creates_unmatched_card_and_preserves_snapshot(self):
        """Receive an unmatched order as a new stock card using its saved section and properties.

        @return [None] Verify quantity, normalized nominal and durable catalog link.
        """
        section = self.factory.appendType('New delivery section', None, 3)
        data = dict(type_id=section.recId, part_num='New delivered part', value=10, units='kR', package='0603')
        order_id = self.store.create(self.market_id, 'NEW', part_data=data, quantity=4)
        part_id = self.store.complete(order_id, True)
        part = self.factory.loadElementById(part_id)
        self.assertEqual(part['quantity'], 4)
        self.assertTrue(part['present'])
        self.assertEqual(part['type_id'], section.recId)
        self.assertEqual(part['package'], '0603')
        self.assertEqual(part['reduced_val'], 10000)
        order = self.store.orders()[0]
        self.assertEqual(order['part_id'], part_id)
        self.assertEqual(json.loads(order['part_data']), data)

    def test_delivery_rolls_back_catalog_insert_when_status_write_fails(self):
        """Fail after the catalog insert and roll back both receipt and status together.

        @return [None] Keep the order active and catalog empty after an injected SQLite failure.
        """
        section = self.factory.appendType('Rollback delivery section', None, 3)
        order_id = self.store.create(self.market_id, 'ROLLBACK', quantity=4,
                                     part_data=dict(type_id=section.recId, part_num='Not inserted', value=1, units='kR'))
        scheme = self.factory.scheme
        scheme.db.execute("CREATE TRIGGER reject_completion BEFORE UPDATE OF status ON orders "
                          "BEGIN SELECT RAISE(ABORT,'Injected completion failure'); END")
        scheme.db.commit()
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(sqlite3.IntegrityError):
            self.store.complete(order_id, True)
        self.assertEqual(scheme.db.execute('SELECT COUNT(*) FROM PARTS').fetchone()[0], 0)
        self.assertEqual(self.store.orders()[0]['status'], ORDER_STATUS_IN_PROGRESS)
        self.assertIsNone(self.store.orders()[0]['part_id'])

    def test_history_sorts_by_raw_date_and_active_selection_remains_editable(self):
        """Sort history by creation time and switch between protected and editable detail contexts.

        @return [None] Keep terminal orders out of current rows and preserve history after refresh.
        """
        old_id = self.store.create(self.market_id, 'OLD')
        new_id = self.store.create(self.market_id, 'NEW')
        active_id = self.store.create(self.market_id, 'ACTIVE')
        self.store.complete(old_id, False)
        self.store.complete(new_id, False)
        self.factory.scheme.db.execute('UPDATE orders SET created_at=? WHERE id=?', ('2026-01-01T00:00:00Z', old_id))
        self.factory.scheme.db.execute('UPDATE orders SET created_at=? WHERE id=?', ('2026-12-01T00:00:00Z', new_id))
        self.factory.scheme.db.commit()
        controller = self.controller()
        controller.refreshOrders(old_id)
        self.assertEqual(controller.historyModel.item(0, 1).text(), 'NEW')
        self.assertEqual(controller.historyModel.item(1, 1).text(), 'OLD')
        self.assertEqual(controller.ordersModel.rowCount(), 1)
        self.assertTrue(controller.historySelected)
        controller.refreshOrders()
        self.assertEqual(controller.selectedOrder['id'], old_id)
        controller.ui.cur_order_tbl.setCurrentIndex(controller.ordersModel.index(0, 0))
        self.assertFalse(controller.historySelected)
        self.assertEqual(controller.selectedOrder['id'], active_id)
        self.assertTrue(controller.orderedPartModel.setData(self.partFields(controller)['order_quantity'], 2))
        controller.ui.hist_order_tbl.setCurrentIndex(controller.historyModel.index(0, 0))
        self.assertTrue(controller.historySelected)
        controller.retranslate()
        self.assertEqual(controller.selectedOrder['id'], new_id)

    def test_creation_defaults_and_reopen(self):
        """Persist external numbers as text with status and UTC creation dates.

        @return [None] Verify committed data through an independent connection.
        """
        order_id = self.store.create(self.market_id, ' 00123-А ')
        with closing(sqlite3.connect(self.factory.scheme.db.dbPath)) as connection:
            row = OrdersDataStore(connection).orders()[0]
        self.assertEqual(row['id'], order_id)
        self.assertEqual(row['market_name'], 'Components shop')
        self.assertEqual(row['order_number'], '00123-А')
        self.assertEqual(row['status'], ORDER_STATUS_IN_PROGRESS)
        self.assertIsNotNone(datetime.fromisoformat(row['created_at']).tzinfo)

    def test_invalid_number_or_shop_writes_nothing(self):
        """Reject empty order numbers and stale shop selections.

        @return [None] Keep the order table empty after validation failures.
        """
        with self.assertRaises(ValueError):
            self.store.create(self.market_id, '  ')
        with self.assertRaises(ValueError):
            self.store.create(None, '123')
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(ValueError):
            self.store.create(self.market_id + 1, '123')
        self.assertEqual(self.store.orders(), [])

    def test_market_name_snapshot_survives_rename_and_delete(self):
        """Keep the shop name recorded when an order was placed.

        @return [None] Clear only the hidden shop reference after deletion.
        """
        self.store.create(self.market_id, '123')
        self.markets.save(self.market_id, 'New shop name', '', '')
        self.assertEqual(self.store.orders()[0]['market_name'], 'Components shop')
        self.markets.delete(self.market_id)
        row = self.store.orders()[0]
        self.assertIsNone(row['market_id'])
        self.assertEqual(row['market_name'], 'Components shop')

    def test_dialog_accept_cancel_validation_and_empty_shops(self):
        """Save only on valid OK; cancellation and an empty shop list create nothing.

        @return [None] Preserve pending input after validation failure.
        """
        dialog = OrderDialog(self.factory.scheme)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.ui.shop_name.currentData(), self.market_id)
        with patch.object(QMessageBox, 'critical') as error, self.assertLogs('ElOrderDialog', level='ERROR'):
            dialog.accept()
        error.assert_called_once()
        self.assertIsNone(dialog.orderId)
        dialog.ui.order_id.setText('0001')
        dialog.reject()
        self.assertEqual(self.store.orders(), [])
        dialog = OrderDialog(self.factory.scheme)
        self.addCleanup(dialog.close)
        dialog.ui.order_id.setText('0002')
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.accept()
        self.assertEqual(len(self.store.orders()), 1)
        self.markets.delete(self.market_id)
        empty = OrderDialog(self.factory.scheme)
        self.addCleanup(empty.close)
        self.assertFalse(empty.ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.assertTrue(empty.ui.shop_name.toolTip())

    def test_start_button_creates_order_and_populates_details(self):
        """Use the actual modal creation path and select a row by its number cell.

        @return [None] Display all public order fields with IDs kept internal.
        """
        controller = self.controller()
        def complete_dialog():
            """Fill and accept the live modal dialog.

            @return [None] Trigger the same persistence path as pressing OK.
            """
            dialog = app.activeModalWidget()
            self.assertIsInstance(dialog, OrderDialog)
            dialog.ui.order_id.setText('00123')
            dialog.accept()
        QTimer.singleShot(0, complete_dialog)
        controller.ui.order_part_cmd.click()
        self.assertIs(controller.ui.view.currentWidget(), controller.ui.orders_tab)
        self.assertIs(controller.ui.toolBox_3.currentWidget(), controller.ui.cur_order_tab)
        self.assertEqual(controller.ordersModel.rowCount(), 1)
        self.assertEqual(controller.ordersModel.columnCount(), 6)
        self.assertEqual(controller.ordersModel.item(0, 0).text(), 'Components shop')
        self.assertEqual(controller.ordersModel.item(0, 1).text(), '00123')
        controller.ui.cur_order_tbl.setCurrentIndex(controller.ordersModel.index(0, 1))
        model = controller.ordersModel
        self.assertEqual(model.item(0, 3).text(), translate('Orders', 'In progress'))
        self.assertTrue(model.item(0, 4).text())
        headers = [model.headerData(column, Qt.Orientation.Horizontal).lower() for column in range(5)]
        self.assertFalse(any('id' in label for label in headers))
        for column in range(5):
            self.assertFalse(model.item(0, column).isEditable())
        self.assertNotIn('order_detail_tbl', controller.layouts)
        selected_id = controller.ui.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)['id']
        controller.refreshOrders()
        self.assertEqual(controller.ui.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)['id'], selected_id)
        other = DBFactory(str(self.root / 'other.sqlite'))
        self.addCleanup(other.disconnect)
        controller.setFactory(other)
        self.assertEqual(controller.ordersModel.rowCount(), 0)

    def test_separate_order_tab_refreshes_and_preserves_selection(self):
        """Refresh orders on tab activation while project widgets stay in their own page.

        @return [None] Retain order selection and details after revisiting the new tab.
        """
        controller = self.controller()
        window = controller.ui
        window.view.setCurrentWidget(window.project_tab)
        self.assertTrue(window.orders_tab.isAncestorOf(window.cur_order_tbl))
        order_id = self.store.create(self.market_id, 'FIRST')
        window.view.setCurrentWidget(window.orders_tab)
        self.assertEqual(controller.ordersModel.rowCount(), 1)
        window.cur_order_tbl.setCurrentIndex(controller.ordersModel.index(0, 1))
        window.view.setCurrentWidget(window.project_tab)
        self.store.create(self.market_id, 'SECOND')
        window.view.setCurrentWidget(window.orders_tab)
        self.assertEqual(controller.ordersModel.rowCount(), 2)
        selected = window.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        self.assertEqual(selected['id'], order_id)
        self.assertEqual(selected['order_number'], 'FIRST')

    def test_database_switch_clears_order_selection_with_reused_ids(self):
        """Switch the standalone order controller when both databases reuse an order ID.

        @return [None] Verify new persistence/layout owners and discard the old order details.
        """
        order_id = self.store.create(self.market_id, 'OLD')
        controller = self.controller()
        controller.refreshOrders(order_id)
        self.assertEqual(controller.ordersModel.item(0, 1).text(), 'OLD')
        other = DBFactory(str(self.root / 'other-selected.sqlite'))
        self.addCleanup(other.disconnect)
        market_id = MarketsDataStore(other.scheme).save(None, 'Other shop', '', '')
        other_id = OrdersDataStore(other.scheme).create(market_id, 'NEW')
        self.assertEqual(order_id, other_id)
        controller.setFactory(other)
        self.assertIs(controller.factory, other)
        self.assertEqual(controller.ordersModel.item(0, 1).text(), 'NEW')
        self.assertFalse(controller.ui.cur_order_tbl.currentIndex().isValid())
        self.assertFalse(controller.ui.view_order_cmd.isEnabled())
        controller.ui.cur_order_tbl.setCurrentIndex(controller.ordersModel.index(0, 0))
        self.assertEqual(controller.ordersModel.item(0, 0).text(), 'Other shop')
        self.assertEqual(controller.ordersModel.item(0, 1).text(), 'NEW')

    def test_migration_preserves_shops_and_existing_orders(self):
        """Upgrade version 16, then safely retry without dropping saved orders.

        @return [None] Verify current schema and preserved shop data.
        """
        scheme = self.factory.scheme
        scheme.db.execute('DROP TABLE orders')
        scheme.setEnvironment('db_version', 16)
        scheme.db.commit()
        scheme.migrate()
        self.assertEqual(scheme.getDBVersion(), DB_VERSION)
        self.assertEqual(self.markets.markets()[0][0], self.market_id)
        order_id = self.store.create(self.market_id, 'ABC')
        _migrate_to_17(scheme)
        self.assertEqual(self.store.orders()[0]['id'], order_id)

    def test_migration_failure_rolls_back_table_and_version(self):
        """Fail the version update to verify atomic DDL rollback.

        @return [None] Leave the previous schema version and no orders table.
        """
        scheme = self.factory.scheme
        scheme.db.execute('DROP TABLE orders')
        scheme.setEnvironment('db_version', 16)
        scheme.db.commit()
        execute = scheme.db.execute
        def fail_version(sql, *args):
            """Inject failure only when writing schema version 17.

            @param sql [str] Statement to execute.
            @param args [tuple] Optional bound parameters.
            @return [sqlite3.Cursor] Cursor for unaffected statements.
            """
            if "value='17'" in sql:
                raise RuntimeError('Injected migration failure')
            return execute(sql, *args)
        with patch.object(scheme.db, 'execute', side_effect=fail_version):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(RuntimeError):
                _migrate_to_17(scheme)
        self.assertIsNone(scheme.db.table_definition('orders'))
        self.assertEqual(scheme.getDBVersion(), 16)

    def test_order_page_launch_uses_current_shop_template_and_browser_preferences(self):
        """Launch a selected order with substituted URL and safely tokenized arguments.

        @return [None] Preserve literal quotes and shell characters inside one URL argument.
        """
        config = ElConfig()
        config.filename = str(self.root / 'browser.conf')
        config.set_value('browser_path', '/tmp/Browser executable')
        config.set_value('browser_params', '--new-window "{url}" --label "two words"')
        self.markets.save(self.market_id, 'Components shop', '', '', order_url='https://example.com/order/{order_id:s/ //}')
        order_id = self.store.create(self.market_id, '00 12 "A"; $test')
        controller = self.controller()
        controller.ui.config = config
        controller.refreshOrders(order_id)
        expected_url = 'https://example.com/order/0012"A";$test'
        with patch('ElOrderProcessing.QProcess.startDetached', return_value=(True, 123)) as launch:
            controller.ui.view_order_cmd.click()
        launch.assert_called_once_with('/tmp/Browser executable', ['--new-window', expected_url, '--label', 'two words'])
        # Read the current shop template on each click instead of stale list data.
        self.markets.save(self.market_id, 'Components shop', '', '', order_url='https://new.example/{order_id:s/ //}')
        config.set_value('browser_params', '--new-window')
        with patch('ElOrderProcessing.QProcess.startDetached', return_value=(True, 124)) as launch:
            controller.openOrder()
        launch.assert_called_once_with('/tmp/Browser executable', ['--new-window', expected_url.replace('https://example.com/order/', 'https://new.example/')])
        bundle = self.root / 'Browser.app'
        contents = bundle / 'Contents'
        (contents / 'MacOS').mkdir(parents=True)
        executable = contents / 'MacOS' / 'Browser executable'
        executable.touch()
        with (contents / 'Info.plist').open('wb') as source:
            plistlib.dump({'CFBundleExecutable': executable.name}, source)
        config.set_value('browser_path', str(bundle))
        with patch('ElOrderProcessing.sys.platform', 'darwin'), \
                patch('ElOrderProcessing.QProcess.startDetached', return_value=(True, 125)) as launch:
            controller.openOrder()
        self.assertEqual(launch.call_args.args[0], str(executable))
        self.assertEqual(launch.call_args.args[1], ['--new-window', expected_url.replace('https://example.com/order/', 'https://new.example/')])

    def test_browser_bundle_default_url_and_missing_executable(self):
        """Pass the URL to the real browser binary rather than open --args.

        @return [None] Handle default params and reject malformed app bundles without launching them.
        """
        bundle = self.root / 'Running Browser.app'
        contents = bundle / 'Contents'
        (contents / 'MacOS').mkdir(parents=True)
        executable = contents / 'MacOS' / 'Browser'
        executable.touch()
        with (contents / 'Info.plist').open('wb') as source:
            plistlib.dump({'CFBundleExecutable': 'Browser'}, source)
        config = ElConfig()
        config.set_value('browser_path', str(bundle))
        self.markets.save(self.market_id, 'Shop', '', '', order_url='https://example.com/{order_id}')
        order_id = self.store.create(self.market_id, '00123')
        controller = self.controller()
        controller.ui.config = config
        controller.refreshOrders(order_id)
        with patch('ElOrderProcessing.sys.platform', 'darwin'), \
                patch('ElOrderProcessing.QProcess.startDetached', return_value=(True, 123)) as launch, \
                self.assertLogs('ElOrderProcessing', level='INFO') as logs:
            controller.openOrder()
        launch.assert_called_once_with(str(executable), ['https://example.com/00123'])
        self.assertIn(str(executable), logs.output[0])
        self.assertIn('https://example.com/00123', logs.output[0])
        executable.unlink()
        with patch('ElOrderProcessing.sys.platform', 'darwin'), \
                patch('ElOrderProcessing.QProcess.startDetached') as launch, \
                patch.object(QMessageBox, 'critical') as error, \
                self.assertLogs('ElOrderProcessing', level='ERROR'):
            controller.openOrder()
        launch.assert_not_called()
        error.assert_called_once()

    def test_order_page_errors_do_not_launch_browser(self):
        """Reject missing config, absent templates, invalid regex and deleted shops.

        @return [None] Show a diagnostic without starting a process or changing the order.
        """
        config = ElConfig()
        order_id = self.store.create(self.market_id, '123')
        controller = self.controller()
        controller.ui.config = config
        controller.refreshOrders(order_id)
        scenarios = [('missing browser', ''), ('missing URL', ''), ('invalid regex', 'https://example.com/{order_id:s/[/x/}')]
        for name, template in scenarios:
            with self.subTest(case=name):
                if name != 'missing browser':
                    config.set_value('browser_path', '/tmp/Browser')
                self.markets.save(self.market_id, 'Shop', '', '', order_url=template)
                with patch('ElOrderProcessing.QProcess.startDetached') as launch, \
                        patch.object(QMessageBox, 'critical') as error, \
                        self.assertLogs('ElOrderProcessing', level='ERROR'):
                    controller.openOrder()
                launch.assert_not_called()
                error.assert_called_once()
        self.markets.delete(self.market_id)
        with patch('ElOrderProcessing.QProcess.startDetached') as launch, \
                patch.object(QMessageBox, 'critical') as error, \
                self.assertLogs('ElOrderProcessing', level='ERROR'):
            controller.openOrder()
        launch.assert_not_called()
        error.assert_called_once()
        self.assertEqual(self.store.orders()[0]['order_number'], '123')

    def test_order_browser_launch_on_linux_and_windows(self):
        """Dispatch complete browser argv through QProcess for both non-macOS platforms.

        @return [None] Keep macOS options out of Linux/Windows commands and include platform in INFO logs.
        """
        config = ElConfig()
        self.markets.save(self.market_id, 'Shop', '', '', order_url='https://example.com/{order_id:s/ //}')
        order_id = self.store.create(self.market_id, '00 123')
        controller = self.controller()
        controller.ui.config = config
        controller.refreshOrders(order_id)
        cases = [
            ('linux', '/usr/bin/chromium', '--new-window "{url}"',
             ['--new-window', 'https://example.com/00123']),
            ('win32', r'C:\Program Files\Google\Chrome\Application\chrome.exe',
             r'--user-data-dir="C:\Users\User\Browser Data" "{url}"',
             [r'--user-data-dir=C:\Users\User\Browser Data', 'https://example.com/00123']),
        ]
        for platform, path, params, arguments in cases:
            with self.subTest(platform=platform):
                config.set_value('browser_path', path)
                config.set_value('browser_params', params)
                with patch('ElOrderProcessing.sys.platform', platform), \
                        patch('ElOrderProcessing.QProcess.startDetached', return_value=(True, 123)) as launch, \
                        self.assertLogs('ElOrderProcessing', level='INFO') as logs:
                    controller.openOrder()
                launch.assert_called_once_with(path, arguments)
                self.assertIn('platform=' + platform, logs.output[0])
