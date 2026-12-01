"""Verify quantity timestamps, searchable paths and configurable SI editors."""
import tempfile
import unittest
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QComboBox, QLineEdit, QTableView, QListWidget, QStyleOptionViewItem
from ElData.ElDBScheme import DBFactory, DB_VERSION, ELEMENT_FLD_NAMES
from ElCommonUI import PartValuesDialog
from ElPartsTable import PartsTableModel, SearchTableModel, PartUnitDelegate, TableView, PARTS_COLUMN_COUNT
from ElHdrEditDialog import HeaderTableModel
from tests.qt_support import application

app = application()


class CatalogDatesAutoSiTests(unittest.TestCase):
    """Exercise real catalog persistence and Qt editors with a disposable database.

    @attr factory [DBFactory] Isolated catalog.
    """

    def setUp(self):
        """Create a catalog. @return [None] Register temporary resource cleanup."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.factory = DBFactory(str(Path(folder.name) / 'catalog.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.root = self.factory.appendType('Components', None, 3)
        self.section = self.factory.appendType('Resistors', self.root, 3)
        self.part = self.factory.createPart(self.section, {'part_num': 'R1', 'quantity': 10})

    def test_only_actual_catalog_quantity_changes_update_modified_timestamp(self):
        """Check creation, no-op edits, ordinary edits and non-UI saves. @return [None]."""
        model = PartsTableModel(self.factory, self.section)
        created = self.part['created_at']
        self.assertTrue(created)
        self.assertIsNone(self.part['modified_at'])
        def edit(field, value):
            """Edit one cell. @param field [str]; value [object]. @return [bool]."""
            return model.setData(model.index(0, ELEMENT_FLD_NAMES.index(field)-2), value, Qt.ItemDataRole.EditRole)
        edit('quantity', '10')
        self.assertIsNone(model.parts[0]['modified_at'])
        edit('quantity', '11')
        modified = model.parts[0]['modified_at']
        self.assertTrue(modified)
        for field, value in [('description', 'test'), ('part_num', 'New R'), ('units', 'kR'), ('value', '2')]:
            edit(field, value)
            self.assertEqual(model.parts[0]['modified_at'], modified)
        edit('quantity', '11')
        self.assertEqual(model.parts[0]['modified_at'], modified)
        self.assertFalse(edit('created_at', 'overwrite'))
        self.assertFalse(edit('modified_at', 'overwrite'))
        card = self.factory.loadElementById(self.part.id)
        card['quantity'] = 12
        card.save()
        card = self.factory.loadElementById(self.part.id)
        self.assertEqual(card['modified_at'], modified)
        self.assertEqual(card['created_at'], created)

    def test_search_displays_complete_path_in_leftmost_column(self):
        """Verify visual order, path hierarchy and retained card metadata. @return [None]."""
        view, documents = QTableView(), QListWidget()
        self.addCleanup(view.close)
        self.addCleanup(documents.close)
        controller = TableView(self.factory, view, documents)
        controller.loadSearchData(self.factory.search('R1'))
        column = PARTS_COLUMN_COUNT + 1
        index = controller.tableModel.index(0, column)
        self.assertEqual(index.data(), 'Components/Resistors')
        self.assertEqual(index.data(Qt.ItemDataRole.UserRole).id, self.part.id)
        self.assertEqual(view.horizontalHeader().visualIndex(column), 0)
        self.assertEqual(controller.tableModel.columnCount(), PARTS_COLUMN_COUNT+2)
        controller.tableModel.sort(column, Qt.SortOrder.AscendingOrder)
        self.assertEqual(index.data(), 'Components/Resistors')

    def test_auto_si_controls_both_dialog_and_table_for_arbitrary_headers(self):
        """Persist the flag and check dimension-aware combo and text fallback. @return [None]."""
        headers = self.section.getHeaders()
        self.assertTrue(headers['units']['auto_si'])
        self.assertTrue(headers['reduced_val_units']['auto_si'])
        for field in ('description', 'units'):
            headers[field]['auto_si'] = field == 'description'
            headers[field].save()
        self.section.refreshHeaders()
        model = PartsTableModel(self.factory, self.section)
        view = QTableView()
        self.addCleanup(view.close)
        delegate = PartUnitDelegate(view)
        for field, kind in [('description', QComboBox), ('units', QLineEdit), ('reduced_val_units', QComboBox)]:
            index = model.index(0, ELEMENT_FLD_NAMES.index(field)-2)
            self.assertIsInstance(delegate.createEditor(view, QStyleOptionViewItem(), index), kind)
        dialog = PartValuesDialog(None, [self.section.getHeaders()['description'], self.section.getHeaders()['units']])
        self.addCleanup(dialog.close)
        self.assertIsInstance(dialog.editors['description'], QComboBox)
        self.assertIsInstance(dialog.editors['units'], QLineEdit)
        dialog.editors['description'].selectValue('kR')
        dialog.editors['units'].setText('text')
        self.assertEqual(dialog.values(), {'description': dialog.editors['description'].currentData(), 'units': 'text'})
        generic = self.factory.appendType('Misc', None, 1)
        header = generic.getHeaders()['units']
        dialog = PartValuesDialog(None, [header])
        self.addCleanup(dialog.close)
        self.assertIsInstance(dialog.editors['units'], QLineEdit)
        settings = HeaderTableModel(self.factory)
        settings.load(self.section.recId)
        self.assertIn('auto_si', settings.columnsList)

    def test_v15_migration_adds_structure_without_marking_user_headers(self):
        """Upgrade version 14 while retaining user captions, flags and quantities. @return [None]."""
        header = self.section.getHeaders()['units']
        header['display'] = 'User units'
        header['hidden'] = True
        header['auto_si'] = False
        header.save()
        db = self.factory.scheme.db.conn
        db.execute('ALTER TABLE HEADERS DROP COLUMN auto_si')
        db.execute('ALTER TABLE PARTS DROP COLUMN created_at')
        db.execute('ALTER TABLE PARTS DROP COLUMN modified_at')
        db.execute("UPDATE ENVIRONMENT SET value='14' WHERE name='db_version'")
        db.commit()
        before = db.execute('SELECT id,type_id,field_name,display,hidden,is_key FROM HEADERS').fetchall()
        self.factory.scheme.migrate()
        self.assertEqual(self.factory.scheme.getDBVersion(), DB_VERSION)
        self.assertEqual(db.execute('SELECT id,type_id,field_name,display,hidden,is_key FROM HEADERS').fetchall(), before)
        self.assertEqual(db.execute('SELECT auto_si FROM HEADERS').fetchall(), [(None,)])
        self.assertEqual(db.execute('SELECT quantity,created_at,modified_at FROM PARTS').fetchall(), [(10,None,None)])
        header = self.section.refreshHeaders()['units']
        self.assertFalse(header['auto_si'])
        self.assertEqual(header['display'], 'User units')
        model = PartsTableModel(self.factory, self.section)
        index = model.index(0, ELEMENT_FLD_NAMES.index('quantity')-2)
        model.setData(index, '11', Qt.ItemDataRole.EditRole)
        self.assertTrue(model.parts[0]['modified_at'])
        self.assertIsNone(model.parts[0]['created_at'])

    def test_v15_migration_preserves_prepared_dates_and_auto_si_flags(self):
        """Retain manually prepared test fields and explicit settings on retry. @return [None]."""
        header = self.section.getHeaders()['units']
        header['auto_si'] = True
        header.save()
        self.factory.scheme.setEnvironment('db_version', 14)
        created = self.part['created_at']
        self.factory.scheme.migrate()
        self.factory.scheme.migrate()
        self.assertEqual(self.factory.loadElementById(self.part.id)['created_at'], created)
        self.assertTrue(self.section.refreshHeaders()['units']['auto_si'])

    def test_v15_migration_rolls_back_added_columns_and_version_on_failure(self):
        """Keep version 14 and its columns intact after a failed schema transaction. @return [None]."""
        from unittest import mock
        driver = self.factory.scheme.db
        db = driver.conn
        db.execute('ALTER TABLE HEADERS DROP COLUMN auto_si')
        db.execute('ALTER TABLE PARTS DROP COLUMN created_at')
        db.execute('ALTER TABLE PARTS DROP COLUMN modified_at')
        db.execute("UPDATE ENVIRONMENT SET value='14' WHERE name='db_version'")
        db.commit()
        original = driver.execute
        def execute(sql, values=()):
            """Fail version recording. @param sql [str]; values [tuple]. @return [Cursor]."""
            if "SET value='15'" in sql:
                raise RuntimeError('test migration failure')
            return original(sql, values)
        with mock.patch.object(driver, 'execute', side_effect=execute):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                    self.assertRaisesRegex(RuntimeError, 'test migration failure'):
                self.factory.scheme.migrate()
        self.assertEqual(self.factory.scheme.getDBVersion(), 14)
        self.assertNotIn('auto_si', {row[1] for row in db.execute('PRAGMA table_info(HEADERS)')})
        self.assertNotIn('created_at', {row[1] for row in db.execute('PRAGMA table_info(PARTS)')})
        self.assertNotIn('modified_at', {row[1] for row in db.execute('PRAGMA table_info(PARTS)')})
