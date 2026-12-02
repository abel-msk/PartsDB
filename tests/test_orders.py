"""Verify shop order persistence, creation dialogs and purchase table selection."""
import sqlite3
import plistlib
import tempfile
import unittest
from datetime import datetime
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QMainWindow, QMessageBox

from ElConstants import ORDER_STATUS_IN_PROGRESS
from ElConfig import ElConfig
from ElData.ElDBDataMarkets import MarketsDataStore
from ElData.ElDBDataOrders import OrdersDataStore
from ElData.ElDBScheme import DBFactory, DB_VERSION, _migrate_to_17
from ElOrderDialog import OrderDialog
from ElParts import Ui_MainWindow
from ElPurchaseWindow import PurchaseWindow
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
        """Build the order controller through the generated purchase page.

        @return [OrderProcessing] Order controller with its owning purchase window registered for cleanup.
        """
        window = QMainWindow()
        ui = Ui_MainWindow()
        ui.setupUi(window)
        for name, widget in vars(ui).items():
            setattr(window, name, widget)
        self.addCleanup(window.close)
        window.purchaseWindow = PurchaseWindow(self.factory, window)
        return window.purchaseWindow.ordersUi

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
        self.assertEqual(dialog.ui.market.currentData(), self.market_id)
        with patch.object(QMessageBox, 'critical') as error, self.assertLogs('ElOrderDialog', level='ERROR'):
            dialog.accept()
        error.assert_called_once()
        self.assertIsNone(dialog.orderId)
        dialog.ui.number.setText('0001')
        dialog.reject()
        self.assertEqual(self.store.orders(), [])
        dialog = OrderDialog(self.factory.scheme)
        self.addCleanup(dialog.close)
        dialog.ui.number.setText('0002')
        dialog.accept()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.accept()
        self.assertEqual(len(self.store.orders()), 1)
        self.markets.delete(self.market_id)
        empty = OrderDialog(self.factory.scheme)
        self.addCleanup(empty.close)
        self.assertFalse(empty.ui.buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled())
        self.assertFalse(empty.ui.hint.isHidden())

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
            dialog.ui.number.setText('00123')
            dialog.accept()
        QTimer.singleShot(0, complete_dialog)
        controller.ui.start_order_cmd.click()
        self.assertEqual(controller.ordersModel.rowCount(), 1)
        self.assertEqual(controller.ordersModel.columnCount(), 2)
        self.assertEqual(controller.ordersModel.item(0, 0).text(), 'Components shop')
        self.assertEqual(controller.ordersModel.item(0, 1).text(), '00123')
        controller.ui.cur_order_tbl.setCurrentIndex(controller.ordersModel.index(0, 1))
        details = controller.orderDetailsModel
        self.assertEqual(details.rowCount(), 4)
        values = [details.item(row, 1).text() for row in range(details.rowCount())]
        self.assertEqual(values[:3], ['Components shop', '00123', translate('Orders', 'In progress')])
        self.assertTrue(values[3])
        labels = [details.item(row, 0).text().lower() for row in range(details.rowCount())]
        self.assertFalse(any('id' in label for label in labels))
        for row in range(details.rowCount()):
            self.assertFalse(details.item(row, 1).isEditable())
        selected_id = controller.ui.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)['id']
        controller.refreshOrders()
        self.assertEqual(controller.ui.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)['id'], selected_id)
        other = DBFactory(str(self.root / 'other.sqlite'))
        self.addCleanup(other.disconnect)
        controller.setFactory(other)
        self.assertEqual(controller.ordersModel.rowCount(), 0)
        self.assertEqual(controller.orderDetailsModel.rowCount(), 0)

    def test_purchase_database_switch_clears_order_selection_with_reused_ids(self):
        """Switch through the purchase owner when both databases reuse an order ID.

        @return [None] Verify new persistence/layout owners and discard the old order details.
        """
        order_id = self.store.create(self.market_id, 'OLD')
        controller = self.controller()
        controller.refreshOrders(order_id)
        self.assertEqual(controller.orderDetailsModel.item(1, 1).text(), 'OLD')
        other = DBFactory(str(self.root / 'other-selected.sqlite'))
        self.addCleanup(other.disconnect)
        market_id = MarketsDataStore(other.scheme).save(None, 'Other shop', '', '')
        other_id = OrdersDataStore(other.scheme).create(market_id, 'NEW')
        self.assertEqual(order_id, other_id)
        controller.ui.purchaseWindow.setFactory(other)
        self.assertIs(controller.factory, other)
        self.assertEqual(controller.ordersModel.item(0, 1).text(), 'NEW')
        self.assertFalse(controller.ui.cur_order_tbl.currentIndex().isValid())
        self.assertEqual(controller.orderDetailsModel.rowCount(), 0)
        self.assertFalse(controller.ui.order_open_cmd.isEnabled())
        controller.ui.cur_order_tbl.setCurrentIndex(controller.ordersModel.index(0, 0))
        self.assertEqual(controller.orderDetailsModel.item(0, 1).text(), 'Other shop')
        self.assertEqual(controller.orderDetailsModel.item(1, 1).text(), 'NEW')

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
            controller.ui.order_open_cmd.click()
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
