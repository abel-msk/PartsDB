"""Local project exclusions persist and prevent matching, reservations and purchases."""
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PyQt6.QtCore import Qt
from ElConfig import ElConfig
from ElConstants import PROJECT_MATCH_STATUS_COLUMN, PROJECT_IGNORED_ROLE, PROJECT_TABLE_FIELDS
from ElData.ElDBScheme import DBFactory, DB_VERSION, _migrate_to_14
from ElData import ElDBDataProj
from ElMainWindow import MainWindow
from ElPartsMatching import PartsMatching
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject
from ElPluginMgr.repository import ProjectRepository
from tests.qt_support import application

app = application()


class IgnoredProjectPartsTests(unittest.TestCase):
    """Exercise local exclusions using a disposable project, linked stock and actual widgets.

    @attr factory [DBFactory] Isolated stock and project storage.
    @attr repo [ProjectRepository] Import and matching data boundary.
    """

    def setUp(self):
        """Create two requirements sharing insufficient stock. @return [None] Register cleanup."""
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = str(self.root / 'catalog.sqlite')
        self.factory = DBFactory(self.path)
        self.addCleanup(self.factory.disconnect)
        self.scheme = self.factory.scheme
        self.repo = ProjectRepository(self.scheme)
        section = self.factory.appendType('Resistors', None, 3)
        self.stock = self.factory.createPart(section, {'part_num': 'R', 'value': 1, 'units': 'kR', 'quantity': 1})
        self.project = ImportedProject('Ignored parts', components=[
            ImportedComponent('a', 'R1', kind='resistor', value_raw='1K'),
            ImportedComponent('b', 'R2', kind='resistor', value_raw='100K')])
        self.project_id = self.repo.save(self.project, 'test', 'file:///tmp/ignore')
        self.rows = self.repo.components(self.project_id)
        self.first, self.second = [row['id'] for row in self.rows]

    def window(self):
        """Open the actual project widgets. @return [MainWindow] Initialized temporary application."""
        config = ElConfig()
        config.filename = str(self.root / 'test.conf')
        config.set_value('language', 'en')
        window = MainWindow(self.factory, config)
        self.addCleanup(window.languageManager.close)
        self.addCleanup(window.close)
        return window

    def purchaseRows(self):
        """Read purchase quantities. @return [list[tuple[int,int]]] Position and shortage."""
        return self.scheme.db.execute('SELECT component_id,purchase_quantity FROM PROJECT_RESERVATIONS WHERE purchase_quantity>0 AND '
                                      'project_id=? ORDER BY component_id', (self.project_id,)).fetchall()

    def test_ignore_survives_reimport_and_restart_and_skips_matching(self):
        """Preserve exclusions and capture the expected rejection log. @return [None]."""
        ElDBDataProj.setComponentIgnored(self.factory, self.first, True)
        row = self.repo.components(self.project_id)[0]
        self.assertTrue(row['ignored'])
        with mock.patch.object(PartsMatching, '_kindTypes', side_effect=AssertionError('must not search')):
            self.assertEqual(PartsMatching(self.factory).findCandidates(row), [])
        with self.assertLogs('ElData.ElDBScheme', level='ERROR') as rejected:
            with self.assertRaisesRegex(ValueError, 'Ignored components'):
                self.repo.set_match(self.first, self.stock.id)
        self.assertIn('Manual stock match failed', rejected.output[0])
        self.assertIsNotNone(rejected.records[0].exc_info)
        active = self.repo.components(self.project_id)[1]
        self.assertEqual(self.scheme.saveAutomaticMatches(self.project_id, [(active, (self.stock.id,))]), 1)
        self.assertNotIn(self.first, self.repo.matches(self.project_id))
        self.repo.save(self.project, 'test', 'file:///tmp/ignore', self.project_id)
        self.assertTrue(self.repo.components(self.project_id)[0]['ignored'])
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        self.assertTrue(ProjectRepository(reopened.scheme).components(self.project_id)[0]['ignored'])
        self.assertEqual(self.repo.changes(self.project, self.project_id).unchanged, ('R1', 'R2'))
        self.scheme.setProjectComponentIgnored(self.first, False)
        self.repo.set_match(self.first, self.stock.id)
        self.assertEqual(self.repo.matches(self.project_id)[self.first]['part_id'], self.stock.id)

    def test_existing_reserves_and_purchases_rebuild_and_unignore_restores_them(self):
        """Remove ignored demand immediately without deleting saved links or releasing the project."""
        self.repo.set_match(self.first, self.stock.id)
        self.repo.set_match(self.second, self.stock.id)
        self.scheme.setProjectReserved(self.project_id, True)
        self.assertEqual(self.scheme.reservedQuantities(), {self.stock.id: 2})
        self.assertEqual(self.purchaseRows(), [(self.second, 1)])
        self.scheme.setProjectComponentIgnored(self.first, True)
        self.assertTrue(self.scheme.projectReserved(self.project_id))
        self.assertEqual(self.scheme.reservedQuantities(), {self.stock.id: 1})
        self.assertEqual(self.purchaseRows(), [])
        self.assertIn(self.first, self.repo.matches(self.project_id))
        self.scheme.setProjectComponentIgnored(self.second, True)
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.purchaseRows(), [])
        self.scheme.setProjectComponentIgnored(self.first, False)
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.scheme.setProjectComponentIgnored(self.second, False)
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.scheme.setProjectReserved(self.project_id, True)
        self.assertEqual(self.scheme.reservedQuantities(), {self.stock.id: 2})
        self.assertEqual(self.purchaseRows(), [(self.second, 1)])

    def test_ignored_unmatched_parts_do_not_create_purchases(self):
        """Exclude unmatched ignored positions from initial purchase and reservation creation."""
        self.scheme.setProjectComponentIgnored(self.first, True)
        self.scheme.setProjectReserved(self.project_id, True)
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.purchaseRows(), [(self.second, 1)])

    def test_ignore_update_rolls_back_when_reserved_rebuild_fails(self):
        """Keep the flag, reservation state and purchase snapshots unchanged after a rebuild error. @return [None] Verify expected failure handling."""
        self.scheme.setProjectReserved(self.project_id, True)
        before = list(self.scheme.db.conn.iterdump())
        with mock.patch.object(self.scheme, '_storeProjectReservation', side_effect=RuntimeError('rebuild failed')):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                    self.assertRaisesRegex(RuntimeError, 'rebuild failed'):
                self.scheme.setProjectComponentIgnored(self.first, True)
        self.assertEqual(list(self.scheme.db.conn.iterdump()), before)

    def test_context_menu_on_disabled_rows_restores_processing_and_translates(self):
        """Use Ignore and Do not ignore on the clicked row, including an actually disabled row."""
        window = self.window()
        window.view.setCurrentWidget(window.project_tab)
        window.show()
        app.processEvents()
        controller = window.projWindow

        def choose(action_text):
            """Choose an observed context action. @param action_text [str]. @return [callable] Menu selector."""
            def execute(menu, position):
                """Pick by caption. @param menu [QMenu]; position [QPoint]. @return [QAction]."""
                return next(action for action in menu.actions() if action.text() == action_text)
            return execute

        index = controller.componentsModel.index(0, 1)
        point = window.prj_parts_all.visualRect(index).center()
        with mock.patch('ElProjWindow.QMenu.exec', new=choose('Ignore')):
            controller.matchMenu(point)
        index = controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(index.data(), 'Ignored')
        self.assertTrue(index.data(PROJECT_IGNORED_ROLE))
        self.assertFalse(controller.componentsModel.flags(index) & Qt.ItemFlag.ItemIsEnabled)
        self.assertEqual(controller.componentsModel.index(0, 0).data(), 'Ignored')
        self.assertEqual(controller.catalogModel.rowCount(), 0)
        window.languageManager.setLanguage('ru')
        app.processEvents()
        self.assertEqual(index.data(), 'Игнорируется')
        self.assertEqual(controller.componentsModel.headerData(PROJECT_MATCH_STATUS_COLUMN, Qt.Orientation.Horizontal), 'Статус')
        self.assertNotIn('ignored', PROJECT_TABLE_FIELDS)
        point = window.prj_parts_all.visualRect(controller.componentsModel.index(0, 1)).center()
        with mock.patch('ElProjWindow.QMenu.exec', new=choose('Не игнорировать')):
            controller.matchMenu(point)
        index = controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN)
        self.assertEqual(index.data(), 'Не найдено')
        self.assertTrue(controller.componentsModel.flags(index) & Qt.ItemFlag.ItemIsEnabled)

    def test_explicit_matching_never_visits_ignored_rows_and_saves_active_results(self):
        """Filter the matching pass and retain complete-snapshot validation for active rows."""
        self.scheme.setProjectComponentIgnored(self.first, True)
        window = self.window()
        controller = window.projWindow
        matcher = PartsMatching.findCandidates
        seen = []

        def record(matching, row):
            """Record visited IDs. @param matching [PartsMatching]; row [dict]. @return [list] Candidates."""
            seen.append(row['id'])
            return matcher(matching, row)

        with mock.patch.object(PartsMatching, 'findCandidates', new=record):
            controller.runMatching()
            for _ in range(20):
                app.processEvents()
        self.addCleanup(controller.matchingLog.close)
        self.assertEqual(seen, [self.second])
        self.assertFalse(controller.matchingLog.running)
        controller.matchingLog.accept()
        self.assertNotIn(self.first, self.repo.matches(self.project_id))

    def test_migration_v13_defaults_active_and_is_idempotent(self):
        """Add the local flag without changing imported positions or confirmed links."""
        self.repo.set_match(self.first, self.stock.id)
        self.factory.disconnect()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('ALTER TABLE PROJECT_COMPONENTS DROP COLUMN ignored')
            conn.execute("UPDATE ENVIRONMENT SET value='13' WHERE name='db_version'")
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        repo = ProjectRepository(reopened.scheme)
        self.assertEqual(reopened.scheme.getDBVersion(), DB_VERSION)
        self.assertTrue(all(row['ignored'] == 0 for row in repo.components(self.project_id)))
        self.assertEqual(repo.matches(self.project_id)[self.first]['part_id'], self.stock.id)
        _migrate_to_14(reopened.scheme)
        with self.assertRaises(sqlite3.IntegrityError):
            reopened.scheme.db.execute('UPDATE PROJECT_COMPONENTS SET ignored=2')

    def test_ignore_preserves_cursor_and_both_scroll_offsets(self):
        """Toggle a scrolled row without replacing the model, current index or viewport position."""
        from PyQt6.QtCore import QPersistentModelIndex
        from PyQt6.QtTest import QSignalSpy
        from PyQt6.QtWidgets import QAbstractItemView
        self.project.components.extend(ImportedComponent('extra-' + str(i), 'R' + str(i + 10),
                                       kind='resistor', value_raw='extra-' + str(i)) for i in range(90))
        self.repo.save(self.project, 'test', 'file:///tmp/ignore', self.project_id)
        window = self.window()
        window.resize(1400, 700)
        window.view.setCurrentWidget(window.project_tab)
        window.show()
        view = window.prj_parts_all
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        app.processEvents()
        controller = window.projWindow
        model = controller.componentsModel
        controller.tableLayouts[0].minimums = dict.fromkeys(PROJECT_TABLE_FIELDS, 240)
        controller.tableLayouts[0].apply()
        app.processEvents()
        index = model.index(45, 3)
        view.setCurrentIndex(index)
        view.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        view.horizontalScrollBar().setValue(200)
        app.processEvents()
        persistent = QPersistentModelIndex(index)
        position = (view.verticalScrollBar().value(), view.horizontalScrollBar().value())
        self.assertGreater(position[0], 0)
        self.assertGreater(position[1], 0)  # Fixed-width columns retain horizontal scrolling.
        component_id = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        resets = QSignalSpy(model.modelReset)
        for ignored in (True, False):
            controller.setComponentIgnored(component_id, ignored)
            app.processEvents()
            self.assertIs(view.model(), model)
            self.assertEqual(len(resets), 0)
            self.assertTrue(persistent.isValid())
            self.assertEqual(view.currentIndex(), index)
            self.assertEqual((view.verticalScrollBar().value(), view.horizontalScrollBar().value()), position)
            self.assertEqual(index.data(PROJECT_IGNORED_ROLE), ignored)
        self.assertEqual(model.columnCount(), len(PROJECT_TABLE_FIELDS))
        self.assertNotIn('ignored', PROJECT_TABLE_FIELDS)

    def test_ignored_status_reloads_without_an_ignore_column(self):
        """Restore status and disabled styling from SQLite in a fresh window and connection."""
        window = self.window()
        window.projWindow.setComponentIgnored(self.first, True)
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        config = ElConfig()
        config.filename = str(self.root / 'restart.conf')
        config.set_value('language', 'en')
        fresh = MainWindow(reopened, config)
        self.addCleanup(fresh.languageManager.close)
        self.addCleanup(fresh.close)
        model = fresh.projWindow.componentsModel
        self.assertEqual(model.index(0, PROJECT_MATCH_STATUS_COLUMN).data(), 'Ignored')
        self.assertTrue(model.index(0, 1).data(PROJECT_IGNORED_ROLE))
        self.assertFalse(model.flags(model.index(0, 1)) & Qt.ItemFlag.ItemIsEnabled)
        self.assertEqual(model.columnCount(), len(PROJECT_TABLE_FIELDS))
        self.assertNotIn('Ignore', [model.headerData(i, Qt.Orientation.Horizontal) for i in range(model.columnCount())])

    def test_ignore_during_matching_does_not_trigger_queued_table_reset(self):
        """Cancel a pending pass after an Ignore edit without a later model replacement."""
        from PyQt6.QtTest import QSignalSpy
        window = self.window()
        controller = window.projWindow
        resets = QSignalSpy(controller.componentsModel.modelReset)
        controller.runMatching()
        dialog = controller.matchingLog
        self.addCleanup(dialog.close)
        controller.setComponentIgnored(self.first, True)
        for _ in range(20):
            app.processEvents()
        self.assertFalse(dialog.running)
        self.assertEqual(len(resets), 0)
        self.assertEqual(controller.componentsModel.index(0, PROJECT_MATCH_STATUS_COLUMN).data(), 'Ignored')
