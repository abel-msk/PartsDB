"""Catalog v7 migration, key inputs, shared rendering and project width behavior."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import Qt, QTimer, QEvent
from PyQt6.QtWidgets import QDialogButtonBox, QTableView, QTreeView, QStyleOptionViewItem, QListWidget
from PyQt6.QtGui import QStandardItemModel

from ElConfig import ElConfig
from ElConstants import PROJECT_TABLE_FIELDS, SUBTITLE_ROLE, PURCHASE_TABLE_COLUMNS
from ElData.ElDBScheme import DBFactory, ELEMENT_FLD_NAMES, DB_VERSION
from ElData import ElDBDataParts, ElDBDataProj
from ElCommonUI import PartValuesDialog, ElTreeEditDlg
from ElHdrEditDialog import HeaderEditDialog
from ElPartsTable import PartsTableModel, TableView
from ElTableLayout import SimpleTableLayout
from ElCommonUI import TwoLineDelegate
from ElTypesTree import TypesTree
from tests.qt_support import application

app = application()


def events():
    for _ in range(5):
        app.processEvents()


class CatalogKeysTests(unittest.TestCase):
    """Check catalog settings and project layouts using a disposable SQLite database.

    @attr factory [DBFactory] Active temporary catalog factory.
    @attr path [str] Temporary SQLite path.
    """

    def setUp(self):
        """Create a disposable catalog and register connection and directory cleanup."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = str(Path(self.temp.name) / 'catalog.sqlite')
        self.factory = DBFactory(self.path)
        self.addCleanup(lambda: self.factory.disconnect())

    def test_reference_inheritance_persistence_and_defaults(self):
        rows = ElDBDataParts.basicTypes(self.factory)
        self.assertIn((2, 'Capacitor', 'C', None), rows)
        root = self.factory.appendType('Any name', None, 2)
        child = self.factory.appendType('Ceramic', root)
        self.assertEqual(child.basic_type_id, 2)
        self.assertEqual([h['field_name'] for h in ElDBDataParts.keyHeaders(child)], ['value'])
        other = self.factory.appendType('Other', None)
        self.assertEqual(other.basic_type_id, 1)
        self.assertEqual([h['field_name'] for h in ElDBDataParts.keyHeaders(other)], ['part_num'])
        ElDBDataParts.setBasicType(child, 4)
        self.factory.disconnect()
        self.factory = DBFactory(self.path)
        self.assertEqual(self.factory.getTypeByID(child.recId).basic_type_id, 4)

    def test_multi_key_editor_save_and_new_part_without_part_number(self):
        section = self.factory.appendType('Resistors', None, 3)
        dialog = HeaderEditDialog(None, self.factory)
        self.addCleanup(dialog.close)
        dialog.loadData(section.recId)
        model = dialog.tableModel
        key_col = model.columnsList.index('is_key')
        package_row = model.rowsList.index('package')
        model.setData(model.index(package_row, key_col), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole)
        title_col = model.columnsList.index('display')
        model.setData(model.index(package_row, title_col), 'Корпус детали', Qt.ItemDataRole.EditRole)
        self.assertTrue(dialog.onSave())
        keys = ElDBDataParts.keyHeaders(section)
        self.assertEqual([h['field_name'] for h in keys], ['value', 'package'])
        entry = PartValuesDialog(None, keys)
        self.addCleanup(entry.close)
        ok = entry.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.assertFalse(ok.isEnabled())
        entry.editors['value'].setText('1000')
        self.assertFalse(ok.isEnabled())
        entry.editors['package'].setText('0603')
        self.assertTrue(ok.isEnabled())
        self.assertEqual(entry.labels['package'].text(), 'Корпус детали')
        part = ElDBDataParts.createPart(self.factory, section, entry.values())
        self.assertEqual(part['value'], 1000)
        self.assertEqual(part['package'], '0603')
        self.assertEqual(part['part_num'], '')
        table = PartsTableModel(self.factory, section)
        for field in ('value', 'package', 'part_num'):
            font = table.headerData(ELEMENT_FLD_NAMES.index(field) - 2, Qt.Orientation.Horizontal,
                                    Qt.ItemDataRole.FontRole).value()
            self.assertEqual(font.bold(), field != 'part_num')

    def test_add_row_collects_all_configured_keys(self):
        section = self.factory.appendType('Capacitors', None, 2)
        view, docs = QTableView(), QListWidget()
        table = TableView(self.factory, view, docs)
        table.loadData(section)
        def fill(dialog):
            dialog.editors['value'].setText('47')
            return dialog.DialogCode.Accepted
        with mock.patch.object(PartValuesDialog, 'exec', fill):
            table.addRow()
        self.assertEqual(table.tableModel.rowCount(), 1)
        self.assertEqual(table.tableModel.parts[0]['value'], 47)

    def test_added_part_keeps_sort_and_selects_visible_new_row(self):
        section = self.factory.appendType('Resistors', None, 3)
        for value in range(40):
            self.factory.createPart(section, {'value': value})
        value_column = ELEMENT_FLD_NAMES.index('value') - 2
        for order, nominal in ((Qt.SortOrder.AscendingOrder, '-1'),
                               (Qt.SortOrder.DescendingOrder, '99'),
                               (Qt.SortOrder.DescendingOrder, '20')):
            with self.subTest(order=order, nominal=nominal):
                view, docs = QTableView(), QListWidget()
                table = TableView(self.factory, view, docs)
                table.loadData(section)
                view.resize(500, 200)
                view.show()
                view.sortByColumn(value_column, order)
                events()
                previous = list(table.tableModel.parts.partsAr)
                descending = previous[0]['value'] > previous[-1]['value']
                previous_ids = {part.id for part in previous}
                # Even in multiple-selection mode the new part becomes the sole selection.
                view.setSelectionMode(view.SelectionMode.MultiSelection)
                view.selectRow(0)
                view.selectRow(1)
                def fill(dialog):
                    dialog.editors['value'].setText(nominal)
                    return dialog.DialogCode.Accepted
                with mock.patch.object(PartValuesDialog, 'exec', fill):
                    table.addRow()
                events()
                parts = table.tableModel.parts.partsAr
                self.assertEqual([part['value'] for part in parts],
                                 sorted([part['value'] for part in previous] + [float(nominal)],
                                        reverse=descending))
                selected = view.selectionModel().selectedRows()
                self.assertEqual(len(selected), 1)
                new_part = view.currentIndex().data(Qt.ItemDataRole.UserRole)
                self.assertNotIn(new_part.id, previous_ids)
                self.assertEqual(selected[0].data(Qt.ItemDataRole.UserRole).id, new_part.id)
                self.assertEqual(new_part['value'], float(nominal))
                self.assertTrue(view.viewport().rect().intersects(view.visualRect(view.currentIndex())))
                self.assertEqual(view.horizontalHeader().sortIndicatorSection(), value_column)
                self.assertEqual(view.horizontalHeader().sortIndicatorOrder(), order)
                view.close()

    def test_empty_keys_rejected_without_saving(self):
        section = self.factory.appendType('Test', None)
        dialog = HeaderEditDialog(None, self.factory)
        self.addCleanup(dialog.close)
        dialog.loadData(section.recId)
        model = dialog.tableModel
        model.setData(model.index(model.rowsList.index('part_num'), model.columnsList.index('is_key')),
                      Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole)
        with mock.patch('ElHdrEditDialog.QMessageBox.warning') as warning:
            self.assertFalse(dialog.onSave())
        warning.assert_called_once()
        self.assertTrue(section.refreshHeaders()['part_num']['is_key'])

    def test_v6_migration_preserves_existing_headers_and_parts(self):
        section = self.factory.appendType('Конденсатор', None)
        child = self.factory.appendType('Керамика', section)
        part = self.factory.createPart(child, {'part_num': 'old', 'value': 10})
        header = child.getHeaders()['value']
        header['display'] = 'Ёмкость'
        header['width'] = 145
        header.save()
        conn = self.factory.scheme.db.conn
        with conn:
            conn.execute('ALTER TABLE TYPES DROP COLUMN basic_type_id')
            conn.execute('ALTER TABLE HEADERS DROP COLUMN is_key')
            conn.execute('DROP TABLE BASIC_TYPES')
            conn.execute('DROP TABLE PROJECT_COLUMN_WIDTHS')
            conn.execute("UPDATE ENVIRONMENT SET value='6' WHERE name='db_version'")
        self.factory.scheme.db.set_foreign_keys(True)
        self.factory.scheme.migrate()
        self.assertTrue(self.factory.scheme.db.get_foreign_keys())
        self.factory.disconnect()
        self.factory = DBFactory(self.path)
        migrated = self.factory.getTypeByID(child.recId)
        self.assertEqual(migrated.basic_type_id, 2)
        self.assertEqual([h['field_name'] for h in ElDBDataParts.keyHeaders(migrated)], ['value'])
        self.assertEqual(migrated.getHeaders()['value']['display'], 'Ёмкость')
        self.assertEqual(migrated.getHeaders()['value']['width'], 145)
        self.assertEqual(self.factory.loadElementById(part.id)['part_num'], 'old')
        self.assertEqual(self.factory.scheme.getDBVersion(), DB_VERSION)

    def test_default_key_tracks_basic_type_after_saving_width(self):
        section = self.factory.appendType('Generic', None)
        header = section.getHeaders()['part_num']
        header['width'] = 180
        header.save()
        ElDBDataParts.setBasicType(section, 2)
        self.assertEqual([h['field_name'] for h in ElDBDataParts.keyHeaders(section)], ['value'])

    def test_migration_failure_rolls_back_ddl_and_preserves_version(self):
        conn = self.factory.scheme.db.conn
        with conn:
            conn.execute('ALTER TABLE TYPES DROP COLUMN basic_type_id')
            conn.execute('ALTER TABLE HEADERS DROP COLUMN is_key')
            conn.execute('DROP TABLE BASIC_TYPES')
            conn.execute('DROP TABLE PROJECT_COLUMN_WIDTHS')
            conn.execute("UPDATE ENVIRONMENT SET value='6' WHERE name='db_version'")
        self.factory.scheme.db.set_foreign_keys(True)
        with mock.patch('ElData.ElDBScheme.PROJECT_COLUMN_WIDTHS_SQL', 'INVALID SQL'):
            with self.assertRaises(Exception):
                self.factory.scheme.migrate()
        self.assertEqual(self.factory.scheme.getDBVersion(), 6)
        self.assertTrue(self.factory.scheme.db.get_foreign_keys())
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn('BASIC_TYPES', names)
        self.assertNotIn('is_key', [row[1] for row in conn.execute('PRAGMA table_info(HEADERS)')])
        self.factory.scheme.migrate()
        self.assertEqual(self.factory.scheme.getDBVersion(), DB_VERSION)

    def test_shared_delegate_tree_subtitle_and_config(self):
        section = self.factory.appendType('Custom', None, 4)
        tree = QTreeView()
        controller = TypesTree(self.factory, tree)
        controller.load()
        self.assertEqual(controller.treeModel.index(0, 0).data(SUBTITLE_ROLE), 'Transistor')
        self.assertIsInstance(tree.itemDelegate(), TwoLineDelegate)
        config = ElConfig()
        delegate = TwoLineDelegate(None, config)
        self.assertEqual(config.get_value('title_size', 'list_fonts'), 16)
        config.set_value('title_size', 21, 'list_fonts')
        self.assertEqual(delegate.fonts(QStyleOptionViewItem())[0].pixelSize(), 21)
        dialog = ElTreeEditDlg(None, ElDBDataParts.basicTypes(self.factory), section.name, section.basic_type_id)
        self.assertEqual(dialog.typeCombo.currentText(), 'Transistor')
        dialog.close()

    def test_resizing_each_project_column_preserves_hidden_widths(self):
        """Resize every visible field in the component table without saving zero widths for hidden fields."""
        for table_name in ('project_components',):
            ElDBDataProj.saveColumnWidths(self.factory, table_name, {'on_board': 144})
            view = QTableView()
            self.addCleanup(view.close)
            view.setModel(QStandardItemModel(2, len(PROJECT_TABLE_FIELDS), view))
            layout = SimpleTableLayout(view, self.factory, table_name, scale_columns=True)
            header = view.horizontalHeader()
            view.setColumnHidden(PROJECT_TABLE_FIELDS.index('on_board'), True)
            view.resize(400, 250)
            view.show()
            events()
            hidden_share = None
            for column, field in enumerate(PROJECT_TABLE_FIELDS):
                if field == 'on_board':
                    continue
                with self.subTest(table=table_name, field=field):
                    width = 130 + column * 11
                    layout.eventFilter(header.viewport(), QEvent(QEvent.Type.MouseButtonPress))
                    header.resizeSection(column, width)
                    layout.eventFilter(header.viewport(), QEvent(QEvent.Type.MouseButtonRelease))
                    saved = ElDBDataProj.columnWidths(self.factory, table_name)
                    self.assertEqual(sum(saved.values()), 1000000)
                    if hidden_share is not None:
                        self.assertEqual(saved['on_board'], hidden_share)
                    hidden_share = saved['on_board']
                    self.assertTrue(all(value > 0 for value in saved.values()))
                    self.assertTrue(view.isColumnHidden(PROJECT_TABLE_FIELDS.index('on_board')))
            view.close()

    def test_width_save_error_is_logged_and_a_later_save_can_succeed(self):
        """Keep a failed resize save inside the Qt handler and allow retry without losing the gesture."""
        view = QTableView()
        self.addCleanup(view.close)
        view.setModel(QStandardItemModel(1, len(PROJECT_TABLE_FIELDS), view))
        layout = SimpleTableLayout(view, self.factory, 'project_components', scale_columns=True)
        header = view.horizontalHeader()
        layout.eventFilter(header.viewport(), QEvent(QEvent.Type.MouseButtonPress))
        header.resizeSection(PROJECT_TABLE_FIELDS.index('quantity'), 170)
        with mock.patch('ElTableLayout.ElDBDataProj.saveColumnWidths', side_effect=RuntimeError('test write failure')):
            with self.assertLogs('ElTableLayout', level='ERROR'):
                layout.eventFilter(header.viewport(), QEvent(QEvent.Type.MouseButtonRelease))
        self.assertTrue(layout.dirty)
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, 'project_components'), {})
        self.assertTrue(layout.saveUserWidths())
        self.assertFalse(layout.dirty)
        saved = ElDBDataProj.columnWidths(self.factory, 'project_components')
        self.assertEqual(sum(saved.values()), 1000000)
        self.assertGreater(saved['quantity'], 0)

    def test_layout_event_without_view_during_collection_is_ignored(self):
        """Keep late Qt callbacks safe after Python clears layout attributes. @return [None]."""
        view = QTableView()
        self.addCleanup(view.close)
        layout = SimpleTableLayout(view, self.factory, 'project_components', scale_columns=True)
        del layout.view
        try:
            self.assertFalse(layout.eventFilter(view.viewport(), QEvent(QEvent.Type.Resize)))
        finally:
            # Restore the reference for any already scheduled geometry callback.
            layout.view = view

    def test_purchase_project_boundary_drag_shrinks_right_neighbour(self):
        """Drag the boundary before Reference and retain the smaller width after release. @return [None]."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest
        fields = PURCHASE_TABLE_COLUMNS['in_proj_tbl']
        view = QTableView()
        self.addCleanup(view.close)
        view.setModel(QStandardItemModel(2, len(fields), view))
        layout = SimpleTableLayout(view, self.factory, 'in_proj_tbl', fields, scale_columns=True)
        view.resize(700, 200)
        view.show()
        events()
        header = view.horizontalHeader()
        before = [header.sectionSize(column) for column in range(3)]
        point = QPoint(header.sectionViewportPosition(1) + before[1] - 1, 10)
        QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseMove(header.viewport(), point + QPoint(40, 0), delay=10)
        QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=point + QPoint(40, 0))
        events()
        self.assertEqual(header.sectionSize(0), before[0])
        self.assertEqual(header.sectionSize(1), before[1] + 40)
        self.assertEqual(header.sectionSize(2), before[2] - 40)
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, 'in_proj_tbl'),
                         {'quantity': before[1] + 40, 'reference': before[2] - 40})
        layout.setFactory(self.factory)
        events()
        self.assertEqual(header.sectionSize(2), before[2] - 40)

    def test_purchase_project_three_columns_save_user_resize_and_restore(self):
        """Persist all fixed widths after gestures and restore them across model/database reloads. @return [None]."""
        from PyQt6.QtCore import QPoint
        from PyQt6.QtTest import QTest
        fields = PURCHASE_TABLE_COLUMNS['in_proj_tbl']
        view = QTableView()
        self.addCleanup(view.close)
        view.setModel(QStandardItemModel(2, len(fields), view))
        layout = SimpleTableLayout(view, self.factory, 'in_proj_tbl', fields, scale_columns=True)
        view.resize(700, 200)
        view.show()
        events()
        header = view.horizontalHeader()
        for column, target in ((1, 120), (2, 190), (0, 280)):
            with self.subTest(column=column):
                point = QPoint(header.sectionViewportPosition(column) + header.sectionSize(column) - 2, 10)
                QTest.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=point)
                header.resizeSection(column, target)
                self.assertTrue(layout.dirty)
                expected = {field: header.sectionSize(index) for index, field in enumerate(fields)
                            if field != 'project'}
                QTest.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=point)
                events()
                self.assertEqual(ElDBDataProj.columnWidths(self.factory, 'in_proj_tbl'), expected)
                self.assertEqual(header.length(), view.viewport().width())
        view.setModel(QStandardItemModel(0, len(fields), view))
        events()
        self.assertEqual({field: header.sectionSize(index) for index, field in enumerate(fields)
                          if field != 'project'}, expected)
        view.resize(180, 200)
        events()
        self.assertEqual(header.length(), view.viewport().width())
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, 'in_proj_tbl'), expected)
        view.resize(700, 200)
        events()
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        layout.setFactory(reopened)
        events()
        self.assertEqual({field: header.sectionSize(index) for index, field in enumerate(fields)
                          if field != 'project'}, expected)

    def test_widths_resize_proportionally_and_remain_separate(self):
        """Fill the viewport on growth and shrinkage, retaining saved proportions per database."""
        fields = PROJECT_TABLE_FIELDS
        widths = {field: 60 + index * 10 for index, field in enumerate(fields)}
        ElDBDataProj.saveColumnWidths(self.factory, 'all', widths)
        view = QTableView()
        self.addCleanup(view.close)
        model = QStandardItemModel(2, len(fields))
        view.setModel(model)
        layout = SimpleTableLayout(view, self.factory, 'all', scale_columns=True)
        view.resize(1400, 250)
        view.show()
        events()
        header = view.horizontalHeader()
        self.assertEqual(sum(header.sectionSize(i) for i in range(len(fields))), view.viewport().width())
        ratio = header.sectionSize(0) / header.sectionSize(1)
        self.assertAlmostEqual(ratio, widths[fields[0]] / widths[fields[1]], delta=.02)
        view.resize(400, 250)
        events()
        self.assertEqual(header.length(), 500)
        self.assertGreater(view.horizontalScrollBar().maximum(), 0)
        for index, field in enumerate(fields):
            self.assertAlmostEqual(header.sectionSize(index),
                                   500 * widths[field] / sum(widths.values()), delta=1)
        layout.dragging = True
        header.resizeSection(0, 123)
        layout.dragging = False
        self.assertTrue(layout.dirty)
        layout.saveUserWidths()
        saved = ElDBDataProj.columnWidths(self.factory, 'all')
        self.assertEqual(sum(saved.values()), 1000000)
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, 'unmatched'), {})
        view.resize(1600, 250)
        events()
        self.assertEqual(ElDBDataProj.columnWidths(self.factory, 'all'), saved)
        other = DBFactory(str(Path(self.temp.name) / 'other.sqlite'))
        self.addCleanup(other.disconnect)
        layout.setFactory(other)
        self.assertEqual(layout.minimums, {})
