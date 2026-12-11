"""Explicit project matching reports progress, supports cancellation and keeps catalog data intact."""
import tempfile
import sqlite3
from contextlib import closing
import unittest
from pathlib import Path
from unittest import mock
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox
from ElConfig import ElConfig
from ElConstants import MATCHING_CONFIRMED_ROLE, PROJECT_MATCH_STATUS_COLUMN, PROJECT_ON_BOARD_COLUMN
from ElData.ElDBScheme import DBFactory
from ElMainWindow import MainWindow
from ElPartsMatching import PartsMatching
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject
from ElPluginMgr.repository import ProjectRepository
from tests.qt_support import application

app=application()


class ExplicitMatchingTests(unittest.TestCase):
    """Use a real main window and a disposable catalog to verify the Link Part workflow.

    @attr window [MainWindow] Test application window with translated project controls.
    """

    def setUp(self):
        """Create grouped import rows and a catalog candidate.

        @return [None] Register isolated database, Qt and translator cleanup.
        """
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.factory=DBFactory(str(self.root/'catalog.sqlite'))
        self.addCleanup(self.factory.disconnect)
        section=self.factory.appendType('R',None,3)
        self.section = section
        self.stock = self.factory.createPart(section,{'part_num':'R','value':1,'units':'кОм'})
        self.repo=ProjectRepository(self.factory.scheme)
        self.project_id=self.repo.save(ImportedProject('Match',components=[
            ImportedComponent('a','R1',kind='resistor',value_raw='1K'),
            ImportedComponent('b','R2',kind='resistor',value_raw='7K')]),'test','file:///tmp/match')
        config=ElConfig()
        config.filename=str(self.root/'test.conf')
        config.set_value('language','en')
        self.window=MainWindow(self.factory,config)
        self.addCleanup(self.window.close)
        self.addCleanup(self.window.languageManager.close)

    def test_link_part_runs_only_on_click_logs_each_row_and_retranslates(self):
        """Loading and refreshing rows must not invoke the matching algorithm.

        @return [None] Verify progress completion, ID-free logs and read-only candidate storage.
        """
        controller=self.window.projWindow
        with mock.patch.object(PartsMatching,'findCandidates',side_effect=AssertionError('automatic matching')):
            controller.refresh()
        before=list(self.factory.scheme.db.conn.iterdump())
        self.window.d_proj_link_cmd.click()
        dialog=controller.matchingLog
        for _ in range(20):app.processEvents()
        self.addCleanup(dialog.close)
        self.assertFalse(dialog.running)
        self.assertEqual(dialog.ui.progressBar.value(),2)
        log=dialog.ui.plainTextEdit.toPlainText()
        self.assertIn('R1 | 1K',log)
        self.assertIn('R2 | 7K',log)
        self.assertIn('No match',log)
        self.window.languageManager.setLanguage('ru')
        app.processEvents()
        self.assertEqual(dialog.windowTitle(),'Сопоставление компонентов')
        self.assertEqual(dialog.ui.plainTextEdit.toPlainText(),log)
        self.assertEqual(controller.componentsModel.headerData(5,Qt.Orientation.Horizontal),'Количество')
        self.assertEqual(list(self.factory.scheme.db.conn.iterdump()),before)

    def test_cancel_stops_scheduled_work(self):
        """Cancel before the first timer fires and close without saving.

        @return [None] No component is matched after cancellation.
        """
        self.window.d_proj_link_cmd.click()
        dialog=self.window.projWindow.matchingLog
        self.addCleanup(dialog.close)
        dialog.reject()
        for _ in range(10):app.processEvents()
        self.assertFalse(dialog.running)
        self.assertEqual(dialog.ui.progressBar.value(),0)
        self.assertEqual(dialog.ui.plainTextEdit.toPlainText().count('Cancelled'),1)
        self.assertEqual(self.window.projWindow.matchingCandidates,
                         {row['id']:[] for row in self.repo.components(self.project_id)})

    def runPass(self):
        """Run a pass to completion. @return [MatchingLogDialog] Completed, unsaved dialog."""
        self.window.d_proj_link_cmd.click()
        dialog = self.window.projWindow.matchingLog
        self.addCleanup(dialog.close)
        for _ in range(20):
            app.processEvents()
        return dialog

    def test_reserved_project_matches_only_unreserved_rows_and_does_not_expand_reserve(self):
        """Keep matching enabled and exclude reserved identities from search and Save validation.

        @return [None] Preserve reserved links, save new links without reserving them, then reserve all explicitly.
        """
        scheme = self.factory.scheme
        rows = self.repo.components(self.project_id)
        first = next(row for row in rows if row['reference'] == 'R1')['id']
        second = next(row for row in rows if row['reference'] == 'R2')['id']
        self.repo.set_match(first, self.stock.id)
        scheme.setProjectComponentReserved(first, True)
        candidate = self.factory.createPart(self.section, {'value': 7, 'units': 'кОм'})
        self.window.projWindow.refreshMatching()
        self.assertTrue(self.window.d_proj_link_cmd.isEnabled())
        original = PartsMatching.findCandidates
        with mock.patch.object(PartsMatching, 'findCandidates', autospec=True, side_effect=original) as search:
            dialog = self.runPass()
            self.assertEqual([call.args[1]['id'] for call in search.call_args_list], [second])
        dialog.accept()
        self.assertTrue(dialog.saved)
        self.assertEqual(self.repo.matches(self.project_id)[first]['part_id'], self.stock.id)
        self.assertEqual(self.repo.matches(self.project_id)[second]['part_id'], candidate.id)
        self.assertEqual(scheme.reservedProjectComponents(self.project_id), {first})
        self.assertFalse(scheme.projectFullyReserved(self.project_id))
        self.assertEqual(self.window.reserve_cmd.text(), 'Reserve parts')
        self.window.reserve_cmd.click()
        self.assertEqual(scheme.reservedProjectComponents(self.project_id), {first, second})
        with mock.patch.object(PartsMatching, 'findCandidates') as search:
            empty = self.runPass()
            search.assert_not_called()
        empty.accept()
        self.assertTrue(empty.saved)

    def test_new_reservation_rejects_a_completed_matching_pass(self):
        """Protect rows reserved after candidate search but before its Save action.

        @return [None] Preserve the new reservation and avoid committing a stale subset of links.
        """
        first = self.repo.components(self.project_id)[0]['id']
        self.repo.set_match(first, self.stock.id)
        self.factory.createPart(self.section, {'value': 7, 'units': 'кОм'})
        dialog = self.runPass()
        self.factory.scheme.setProjectComponentReserved(first, True)
        with mock.patch('ElMatchingLog.QMessageBox.critical') as error, \
                self.assertLogs('ElMatchingLog', level='ERROR') as logs:
            dialog.accept()
        self.assertEqual(len(logs.records), 1)
        self.assertIsInstance(logs.records[0].exc_info[1], ValueError)
        error.assert_called_once()
        self.assertFalse(dialog.saved)
        self.assertEqual(set(self.repo.matches(self.project_id)), {first})
        self.assertEqual(self.factory.scheme.reservedProjectComponents(self.project_id), {first})

    def test_save_persists_unique_matches_and_closes(self):
        """Save unique results only after completion and retain them when reopening the database."""
        import sqlite3
        self.window.d_proj_link_cmd.click()
        dialog = self.window.projWindow.matchingLog
        self.addCleanup(dialog.close)
        save = dialog.ui.buttonBox.button(QDialogButtonBox.StandardButton.Save)
        self.assertFalse(save.isEnabled())
        dialog.accept()
        self.assertEqual(self.repo.matches(self.project_id), {})
        for _ in range(20):
            app.processEvents()
        self.assertTrue(save.isEnabled())
        self.assertEqual(save.text(), 'Save')
        self.assertEqual(self.repo.matches(self.project_id), {})
        save.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertFalse(dialog.isVisible())
        identity = self.repo.components(self.project_id)[0]['id']
        self.assertEqual(self.repo.matches(self.project_id)[identity]['part_id'], self.stock.id)
        self.assertEqual(len(self.repo.matches(self.project_id)), 1)
        with closing(sqlite3.connect('file:' + str(self.root / 'catalog.sqlite') + '?mode=ro', uri=True)) as conn:
            self.assertEqual(conn.execute('SELECT component_id,part_id FROM PROJECT_COMPONENT_MATCHES').fetchall(),
                             [(identity, self.stock.id)])

    def test_cancel_after_completion_never_saves(self):
        """Keep the completed results unconfirmed when the user clicks Cancel."""
        dialog = self.runPass()
        dialog.ui.buttonBox.button(QDialogButtonBox.StandardButton.Cancel).click()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
        self.assertEqual(self.repo.matches(self.project_id), {})

    def test_ambiguous_candidates_and_existing_links_are_not_changed(self):
        """Skip ambiguous results and retain a confirmed card together with its review flag."""
        duplicate = self.factory.createPart(self.section, {'part_num': 'Other', 'value': 1, 'units': 'кОм'})
        identity = self.repo.components(self.project_id)[1]['id']
        self.repo.set_match(identity, duplicate.id)
        conn = self.factory.scheme.db.conn
        with conn:
            conn.execute('UPDATE PROJECT_COMPONENT_MATCHES SET needs_review=1 WHERE component_id=?', (identity,))
        before = self.repo.matches(self.project_id)
        dialog = self.runPass()
        dialog.ui.buttonBox.button(QDialogButtonBox.StandardButton.Save).click()
        self.assertTrue(dialog.saved)
        self.assertEqual(self.repo.matches(self.project_id), before)

    def test_save_failure_rolls_back_all_links_and_keeps_dialog_open(self):
        """Reject a stale deleted candidate and roll back earlier inserts in the same batch. @return [None] Verify expected failure handling."""
        second = self.factory.createPart(self.section, {'part_num': 'Second', 'value': 7, 'units': 'кОм'})
        dialog = self.runPass()
        self.factory.deletePart(second)
        with mock.patch.object(QMessageBox, 'critical') as error, \
                self.assertLogs('ElMatchingLog', level='ERROR') as logs:
            dialog.ui.buttonBox.button(QDialogButtonBox.StandardButton.Save).click()
        self.assertEqual(len(logs.records), 1)
        self.assertIsInstance(logs.records[0].exc_info[1], sqlite3.IntegrityError)
        error.assert_called_once()
        self.assertFalse(dialog.saved)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(self.repo.matches(self.project_id), {})

    def test_changed_project_rejects_stale_matching_results(self):
        """Refuse to apply a completed snapshot after source component requirements change. @return [None] Verify expected failure handling."""
        dialog = self.runPass()
        conn = self.factory.scheme.db.conn
        with conn:
            conn.execute('UPDATE PROJECT_COMPONENTS SET value_raw=? WHERE project_id=?', ('changed', self.project_id))
        with mock.patch.object(QMessageBox, 'critical') as error, \
                self.assertLogs('ElMatchingLog', level='ERROR') as logs:
            dialog.accept()
        self.assertEqual(len(logs.records), 1)
        self.assertIsInstance(logs.records[0].exc_info[1], ValueError)
        error.assert_called_once()
        self.assertFalse(dialog.saved)
        self.assertEqual(self.repo.matches(self.project_id), {})

    def test_failed_pass_cannot_be_saved(self):
        """Leave Save disabled after a matching error and allow Cancel to close the log. @return [None] Verify expected failure handling."""
        with mock.patch.object(PartsMatching, 'findCandidates', side_effect=RuntimeError('test failure')), \
                self.assertLogs('ElProjWindow', level='ERROR') as logs:
            dialog = self.runPass()
        self.assertEqual(len(logs.records), 1)
        self.assertIsInstance(logs.records[0].exc_info[1], RuntimeError)
        self.assertEqual(str(logs.records[0].exc_info[1]), 'test failure')
        self.assertFalse(dialog.completed)
        self.assertFalse(dialog.ui.buttonBox.button(QDialogButtonBox.StandardButton.Save).isEnabled())
        dialog.accept()
        self.assertEqual(self.repo.matches(self.project_id), {})
        dialog.reject()
        self.assertFalse(dialog.isVisible())

    def test_restart_retains_confirmed_links_and_does_not_label_candidates_as_saved(self):
        """Reopen the actual DB and restore every saved link while ambiguous candidates stay unconfirmed."""
        from PyQt6.QtWidgets import QMainWindow
        from ElParts import Ui_MainWindow
        from ElProjWindow import ProjWindow
        self.factory.createPart(self.section, {'part_num': 'Second', 'value': 7, 'units': 'кОм'})
        self.factory.createPart(self.section, {'part_num': 'Duplicate', 'value': 7, 'units': 'кОм'})
        dialog = self.runPass()
        model = self.window.projWindow.componentsModel
        self.assertEqual(model.index(1, PROJECT_MATCH_STATUS_COLUMN).data(), 'Candidates: 2')
        dialog.accept()
        expected = self.repo.matches(self.project_id)
        self.assertEqual(len(expected), 1)
        self.assertTrue(model.index(0, PROJECT_MATCH_STATUS_COLUMN).data(MATCHING_CONFIRMED_ROLE))
        self.assertFalse(model.index(1, PROJECT_MATCH_STATUS_COLUMN).data(MATCHING_CONFIRMED_ROLE))
        reopened = DBFactory(self.factory.db_file)
        self.addCleanup(reopened.disconnect)
        fresh = QMainWindow()
        # The controller expects generated widgets as attributes of its owner.
        form = Ui_MainWindow()
        form.setupUi(fresh)
        for name, widget in vars(form).items():
            setattr(fresh, name, widget)
        self.addCleanup(fresh.close)
        controller = ProjWindow(reopened, fresh)
        self.assertEqual(ProjectRepository(reopened.scheme).matches(self.project_id), expected)
        statuses = {controller.componentsModel.index(row, 1).data():
                    controller.componentsModel.index(row, PROJECT_MATCH_STATUS_COLUMN)
                    for row in range(controller.componentsModel.rowCount())}
        self.assertEqual(statuses['R1'].data(), 'Not enough')
        self.assertTrue(statuses['R1'].data(MATCHING_CONFIRMED_ROLE))
        self.assertEqual(statuses['R2'].data(), 'Not Found')
        self.assertFalse(statuses['R2'].data(MATCHING_CONFIRMED_ROLE))
        for view in (fresh.prj_parts_all,):
            self.assertTrue(view.isColumnHidden(PROJECT_ON_BOARD_COLUMN))
        controller.refresh()
        controller.retranslate()
        for view in (fresh.prj_parts_all,):
            self.assertTrue(view.isColumnHidden(PROJECT_ON_BOARD_COLUMN))

    def test_native_database_dialog_cancel_and_file_selection(self):
        """Use the standard file picker and preserve the current DB on cancellation.

        @return [None] Forward a selected local file through the existing database loader.
        """
        with mock.patch('ElMainWindow.QFileDialog.getOpenFileName',return_value=('', '')), \
             mock.patch.object(self.window,'loadDB') as load:
            self.window.onOpenDB()
            load.assert_not_called()
        with mock.patch('ElMainWindow.QFileDialog.getOpenFileName',return_value=('/tmp/test.sqlite','')), \
             mock.patch.object(self.window,'loadDB') as load:
            self.window.onOpenDB()
            self.assertEqual(load.call_args.args[0],'/tmp/test.sqlite')
