"""Verify shop migrations, persistence and dialog commands using disposable databases."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PyQt6.QtWidgets import QMessageBox
from ElData.ElDBScheme import DBFactory, DB_VERSION, _migrate_to_16, _migrate_to_18
from ElConfig import ElConfig
from ElConstants import MARKET_TYPE_SHOP, MARKET_TYPE_DELIVERY
from ElData.ElDBDataMarkets import MarketsDataStore
from ElMarketsDialog import MarketsDialog
from ElPartsPluginApi import PLUGIN_TYPE_PARTS_ORDER, PLUGIN_TYPE_SHIPMENT_TRACKING
from tests.qt_support import application

app = application()


class MarketsTests(unittest.TestCase):
    """Exercise real shop persistence and the generated dialog.

    @attr factory [DBFactory] Disposable connected database.
    @attr store [MarketsDataStore] Shop persistence facade.
    """

    def setUp(self):
        """Create an isolated database and register cleanup.

        @return [None] Prepare an empty shop directory.
        """
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.factory = DBFactory(str(Path(folder.name) / 'markets.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.store = MarketsDataStore(self.factory.scheme)

    def dialog(self):
        """Open an editor for the isolated database.

        @return [MarketsDialog] Editor closed automatically after the test.
        """
        dialog = MarketsDialog(self.factory.scheme)
        self.addCleanup(dialog.close)
        return dialog

    def test_plugin_selector_filters_by_service_type_and_persists_assignment(self):
        """Show the matching plugin type and default to no plugin."""
        dialog = MarketsDialog(self.factory.scheme)
        self.addCleanup(dialog.deleteLater)
        dialog.plugin_manager = Mock()
        dialog.plugin_manager.list_plugins.return_value = [
            SimpleNamespace(enabled=True, manifest=SimpleNamespace(
                id='test.shop', name='Shop plugin', plugin_type=PLUGIN_TYPE_PARTS_ORDER)),
            SimpleNamespace(enabled=True, manifest=SimpleNamespace(
                id='test.carrier', name='Delivery plugin', plugin_type=PLUGIN_TYPE_SHIPMENT_TRACKING)),
        ]
        dialog.reloadPlugins()
        selector = dialog.ui.plugin_select
        self.assertIsNone(selector.currentData())
        self.assertEqual([selector.itemData(i) for i in range(selector.count())], [None, 'test.shop'])
        selector.setCurrentIndex(1)
        dialog.ui.m_type.setCurrentIndex(dialog.ui.m_type.findData(MARKET_TYPE_DELIVERY))
        self.assertIsNone(selector.currentData())
        self.assertEqual([selector.itemData(i) for i in range(selector.count())], [None, 'test.carrier'])

        dialog.ui.m_name.setText('Carrier')
        selector.setCurrentIndex(1)
        dialog.saveMarket()
        self.assertEqual(self.store.markets(include_plugins=True)[0][6], 'test.carrier')
        self.assertEqual(selector.currentData(), 'test.carrier')

    def test_crud_persists_after_reopen(self):
        """Save all fields, reopen the database and delete the record.

        @return [None] Check persistent data and stable IDs.
        """
        market_id = self.store.save(None, ' Магазин ', ' https://example.com ', 'Описание\nвторая строка')
        self.store.save(market_id, 'Updated', 'https://example.org', 'Changed', 'shop', '')
        self.factory.scheme.disconnect()
        connection = sqlite3.connect(self.factory.scheme.db.dbPath)
        self.addCleanup(connection.close)
        self.store = MarketsDataStore(connection)
        self.assertEqual(self.store.markets(), [(market_id, 'Updated', 'https://example.org', 'Changed', 'shop', '')])
        self.store.delete(market_id)
        self.assertEqual(self.store.markets(), [])

    def test_invalid_name_and_missing_targets_preserve_saved_rows(self):
        """Reject empty names and stale edit/delete targets.

        @return [None] Keep committed rows intact after failures.
        """
        market_id = self.store.save(None, 'Shop', '', '')
        with self.assertRaises(ValueError):
            self.store.save(market_id, '  ', '', '')
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(ValueError):
            self.store.save(market_id + 1, 'Missing', '', '')
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(ValueError):
            self.store.delete(market_id + 1)
        self.assertEqual(self.store.markets(), [(market_id, 'Shop', '', '', 'shop', '')])

    def test_version_15_migration_preserves_catalog_and_is_repeatable(self):
        """Upgrade a previous schema and run the migration again safely.

        @return [None] Verify version 16, the new table and preserved reference data.
        """
        scheme = self.factory.scheme
        before = scheme.db.execute('SELECT * FROM BASIC_TYPES').fetchall()
        scheme.db.execute('DROP TABLE markets')
        scheme.setEnvironment('db_version', 15)
        scheme.db.commit()
        scheme.migrate()
        self.assertEqual(scheme.getDBVersion(), DB_VERSION)
        self.assertEqual(self.store.markets(), [])
        market_id = self.store.save(None, 'Keep', '', '')
        _migrate_to_16(scheme)
        self.assertEqual(self.store.markets()[0][0], market_id)
        self.assertEqual(scheme.db.execute('SELECT * FROM BASIC_TYPES').fetchall(), before)

    def test_failed_migration_rolls_back_table_and_version(self):
        """Inject a version write failure after table creation.

        @return [None] Verify that no partial migration is committed.
        """
        scheme = self.factory.scheme
        scheme.db.execute('DROP TABLE markets')
        scheme.setEnvironment('db_version', 15)
        scheme.db.commit()
        execute = scheme.db.execute
        def fail_version(sql, *args):
            """Fail only the migration version update.

            @param sql [str] Requested statement.
            @param args [tuple] Statement parameters.
            @return [sqlite3.Cursor] Normal execution for other statements.
            """
            if "value='16'" in sql:
                raise RuntimeError('injected failure')
            return execute(sql, *args)
        with patch.object(scheme.db, 'execute', side_effect=fail_version):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(RuntimeError):
                _migrate_to_16(scheme)
        self.assertIsNone(scheme.db.table_definition('markets'))
        self.assertEqual(scheme.getDBVersion(), 15)

    def test_dialog_add_select_and_save(self):
        """Exercise command buttons and field population without displaying IDs.

        @return [None] Verify separate insertion and update semantics.
        """
        dialog = self.dialog()
        self.assertTrue(dialog.ui.save_cmd.isEnabled())
        dialog.ui.add_cmd.click()
        dialog.ui.m_name.setText('First')
        dialog.ui.m_url.setText('https://first.example')
        dialog.ui.m_descr.setPlainText('First description')
        dialog.ui.save_cmd.click()
        first_id = self.store.markets()[0][0]
        dialog.ui.add_cmd.click()
        self.assertEqual(len(self.store.markets()), 1)
        self.assertFalse(dialog.ui.m_list.currentIndex().isValid())
        self.assertFalse(dialog.ui.m_list.selectionModel().hasSelection())
        self.assertEqual(dialog.ui.m_name.text(), '')
        self.assertEqual(dialog.ui.m_url.text(), '')
        self.assertEqual(dialog.ui.m_descr.toPlainText(), '')
        dialog.ui.m_name.setText('Second')
        dialog.ui.save_cmd.click()
        self.assertEqual(len(self.store.markets()), 2)
        dialog.ui.m_list.setCurrentIndex(dialog.model.index(0, 0))
        self.assertEqual(dialog.ui.m_name.text(), 'First')
        self.assertEqual(dialog.ui.m_url.text(), 'https://first.example')
        self.assertEqual(dialog.ui.m_descr.toPlainText(), 'First description')
        self.assertEqual(dialog.model.item(0).text(), 'First')
        dialog.ui.m_name.setText('Renamed')
        dialog.ui.m_url.setText('https://renamed.example')
        dialog.ui.m_descr.setPlainText('New description')
        dialog.ui.save_cmd.click()
        self.assertEqual(self.store.markets()[0], (first_id, 'Renamed', 'https://renamed.example', 'New description', 'shop', ''))
        self.assertEqual(dialog.ui.m_name.text(), 'Renamed')
        dialog.ui.buttonBox.rejected.emit()
        self.assertEqual(len(self.store.markets()), 2)

    def test_add_discards_unsaved_fields_without_creating_records(self):
        """Reset a selected shop and repeated new-entry input with Add.

        @return [None] Preserve saved data until Save is pressed.
        """
        market_id = self.store.save(None, 'Existing', 'https://example.com', 'Saved description')
        dialog = self.dialog()
        dialog.ui.m_name.setText('Unsaved changes')
        dialog.ui.add_cmd.click()
        dialog.ui.m_name.setText('Unsaved new shop')
        dialog.ui.m_url.setText('https://new.example')
        dialog.ui.m_descr.setPlainText('Pending description')
        dialog.ui.add_cmd.click()
        self.assertFalse(dialog.ui.m_list.currentIndex().isValid())
        self.assertFalse(dialog.ui.m_list.selectionModel().hasSelection())
        self.assertEqual(dialog.ui.m_name.text(), '')
        self.assertEqual(dialog.ui.m_url.text(), '')
        self.assertEqual(dialog.ui.m_descr.toPlainText(), '')
        self.assertTrue(dialog.ui.save_cmd.isEnabled())
        self.assertFalse(dialog.ui.remove_cmd.isEnabled())
        self.assertEqual(self.store.markets(), [(market_id, 'Existing', 'https://example.com', 'Saved description', 'shop', '')])

    def test_delete_requires_confirmation_and_clears_last_selection(self):
        """Cancel deletion, then confirm it and check empty editor state.

        @return [None] Verify confirmation defaults to No and fields are cleared.
        """
        self.store.save(None, 'Shop', 'https://example.com', 'Description')
        dialog = self.dialog()
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.No) as question:
            dialog.ui.remove_cmd.click()
            self.assertEqual(question.call_args.args[-1], QMessageBox.StandardButton.No)
        self.assertEqual(len(self.store.markets()), 1)
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.StandardButton.Yes):
            dialog.ui.remove_cmd.click()
        self.assertEqual(self.store.markets(), [])
        self.assertEqual(dialog.ui.m_name.text(), '')
        self.assertEqual(dialog.ui.m_url.text(), '')
        self.assertEqual(dialog.ui.m_descr.toPlainText(), '')
        self.assertFalse(dialog.ui.remove_cmd.isEnabled())
        self.assertTrue(dialog.ui.save_cmd.isEnabled())

    def test_validation_keeps_pending_input(self):
        """Leave an invalid new record editable after displaying an error.

        @return [None] Verify no blank records are created.
        """
        dialog = self.dialog()
        dialog.ui.m_url.setText('https://example.com')
        with patch.object(QMessageBox, 'critical') as error, self.assertLogs('ElMarketsDialog', level='ERROR'):
            dialog.ui.save_cmd.click()
            error.assert_called_once()
        self.assertEqual(self.store.markets(), [])
        self.assertEqual(dialog.ui.m_url.text(), 'https://example.com')

    def test_browser_preferences_persist_independently_and_survive_new_entry(self):
        """Save the executable and argument template in YAML rather than the shop table.

        @return [None] Restore preferences in a new dialog and preserve them on Add.
        """
        config = ElConfig()
        config.filename = str(Path(self.factory.scheme.db.dbPath).parent / 'browser.conf')
        dialog = MarketsDialog(self.factory.scheme, config=config)
        self.addCleanup(dialog.close)
        dialog.ui.browser_params.setText('--new-window "{url}"')
        with patch('ElMarketsDialog.QFileDialog.getOpenFileName', return_value=('/tmp/Browser app', '')):
            dialog.ui.browser_path_cmd.click()
        dialog.ui.add_cmd.click()
        self.assertEqual(dialog.ui.browser_path.text(), '/tmp/Browser app')
        self.assertEqual(dialog.ui.browser_params.text(), '--new-window "{url}"')
        dialog.reject()
        loaded = ElConfig()
        loaded.load(config.filename)
        self.assertEqual(loaded.get_value('browser_path'), '/tmp/Browser app')
        self.assertEqual(loaded.get_value('browser_params'), '--new-window "{url}"')
        reopened = MarketsDialog(self.factory.scheme, config=loaded)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.ui.browser_path.text(), '/tmp/Browser app')
        self.assertEqual(reopened.ui.browser_params.text(), '--new-window "{url}"')
        self.assertEqual(self.store.markets(), [])

    def test_type_and_order_url_save_restore_and_default(self):
        """Persist delivery categories and URL templates; new entries default to shop.

        @return [None] Preserve selected category on translation and clear it on Add.
        """
        dialog = self.dialog()
        self.assertEqual(dialog.ui.m_type.currentData(), MARKET_TYPE_SHOP)
        dialog.ui.m_name.setText('Delivery service')
        dialog.ui.m_type.setCurrentIndex(dialog.ui.m_type.findData(MARKET_TYPE_DELIVERY))
        template = 'https://example.com/order/{order_id:s/ //}'
        dialog.ui.m_order_url.setText(template)
        dialog.ui.save_cmd.click()
        record = self.store.markets()[0]
        self.assertEqual(record[4:], (MARKET_TYPE_DELIVERY, template))
        dialog.retranslate()
        self.assertEqual(dialog.ui.m_type.currentData(), MARKET_TYPE_DELIVERY)
        self.assertEqual(dialog.ui.m_order_url.text(), template)
        dialog.ui.add_cmd.click()
        self.assertEqual(dialog.ui.m_type.currentData(), MARKET_TYPE_SHOP)
        self.assertEqual(dialog.ui.m_order_url.text(), '')
        dialog.ui.m_list.setCurrentIndex(dialog.model.index(0, 0))
        self.assertEqual(dialog.ui.m_type.currentData(), MARKET_TYPE_DELIVERY)
        self.assertEqual(dialog.ui.m_order_url.text(), template)
        self.factory.scheme.db.execute("UPDATE markets SET type='' WHERE id=?", (record[0],))
        self.factory.scheme.db.commit()
        dialog.reloadMarkets(record[0])
        self.assertEqual(dialog.ui.m_type.currentData(), MARKET_TYPE_SHOP)
        dialog.ui.save_cmd.click()
        self.assertEqual(self.store.markets()[0][4], MARKET_TYPE_SHOP)

    def test_v18_migration_preserves_shops_and_is_atomic(self):
        """Upgrade old shops with default categories and roll back partial column additions.

        @return [None] Preserve names and record version 18 with both columns.
        """
        self.store.save(None, 'Existing', 'https://example.com', 'Description')
        scheme = self.factory.scheme
        scheme.db.execute('ALTER TABLE markets DROP COLUMN type')
        scheme.db.execute('ALTER TABLE markets DROP COLUMN order_url')
        scheme.setEnvironment('db_version', 17)
        scheme.db.commit()
        execute = scheme.db.execute
        def fail_version(sql, *args):
            """Fail the version write after both DDL additions.

            @param sql [str] Statement; args [tuple] Bound parameters.
            @return [sqlite3.Cursor] Cursor for unaffected statements.
            """
            if "value='18'" in sql:
                raise RuntimeError('Injected failure')
            return execute(sql, *args)
        with patch.object(scheme.db, 'execute', side_effect=fail_version):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(RuntimeError):
                _migrate_to_18(scheme)
        self.assertEqual(scheme.getDBVersion(), 17)
        self.assertNotIn('type', {row[1] for row in scheme.db.table_info('markets')})
        scheme.migrate()
        self.assertEqual(scheme.getDBVersion(), DB_VERSION)
        record = self.store.markets()[0]
        self.assertEqual(record[1:], ('Existing', 'https://example.com', 'Description', MARKET_TYPE_SHOP, ''))
        self.store.save(record[0], *record[1:4], MARKET_TYPE_DELIVERY, 'https://example.com/{order_id}')
        _migrate_to_18(scheme)
        self.assertEqual(self.store.markets()[0][4], MARKET_TYPE_DELIVERY)
