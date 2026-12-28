"""Repeat imports preserve local choices and reconcile reserved project demand atomically."""
from datetime import datetime, timezone
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog
from ElConfig import ElConfig
from ElData.ElDBDataPlagins import PluginData
from ElData.ElDBScheme import DBFactory
from ElImportPreview import ImportPreview
from ElMainWindow import MainWindow
from ElWindowTexts import projectImportDateText
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject
from ElPluginMgr.repository import ProjectRepository
from tests.qt_support import application

app = application()


class ProjectReloadTests(unittest.TestCase):
    """Use temporary stock and grouped requirements to check reload, snapshots and metadata.

    @attr factory [DBFactory] Disposable database; no inventory fixture is modified.
    """

    def setUp(self):
        """Create matched, ignored, removable and unmatched requirements. @return [None]."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.factory = DBFactory(str(self.root / 'catalog.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.scheme = self.factory.scheme
        self.conn = self.scheme.db.conn
        self.repo = ProjectRepository(self.scheme)
        self.section = self.factory.appendType('Resistors', None, 3)
        self.first_stock = self.factory.createPart(self.section, {'value': 1, 'units': 'kR', 'quantity': 10})
        self.second_stock = self.factory.createPart(self.section, {'value': 10, 'units': 'kR', 'quantity': 5})
        self.source = 'file:///tmp/reload.kicad_pro'
        self.initial = ImportedProject('Reload', components=[
            self.component('a1', 'R1', '1K'), self.component('a2', 'R2', '1K'), self.component('a3', 'R3', '1K'),
            self.component('b1', 'R4', '10K'), self.component('b2', 'R5', '10K'),
            self.component('c', 'R6', '100K'), self.component('d', 'R7', '11K')])
        with mock.patch('ElData.ElDBScheme.datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 27, 10, 0, tzinfo=timezone.utc)
            self.project_id = self.repo.save(self.initial, 'test.import', self.source)
        self.old = {row['value_raw']: row for row in self.repo.components(self.project_id)}
        self.repo.set_match(self.old['1K']['id'], self.first_stock.id)
        self.repo.set_match(self.old['10K']['id'], self.second_stock.id)
        self.repo.set_match(self.old['100K']['id'], self.second_stock.id)
        self.scheme.setProjectComponentIgnored(self.old['10K']['id'], True)
        self.updated = ImportedProject('Reload updated', components=[
            self.component('a2', 'R2', '1K'), self.component('a3', 'R3', '1K'),
            self.component('b1', 'R4', '10K'), self.component('b2', 'R5', '10K'),
            self.component('new', 'R9', '9K')])

    def component(self, external_id, reference, value, footprint='0603'):
        """Build an API component. @param external_id, reference, value, footprint [str]. @return [ImportedComponent]."""
        return ImportedComponent(external_id, reference, kind='resistor', value_raw=value, footprint=footprint)

    def reload(self, project=None):
        """Save a repeat import at a fixed later time. @param project [ImportedProject,None]. @return [int]."""
        with mock.patch('ElData.ElDBScheme.datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 27, 11, 0, tzinfo=timezone.utc)
            return self.repo.save(project or self.updated, 'test.import', self.source, self.project_id)

    def test_reload_reserved_project_preserves_choices_and_reduces_demand(self):
        """Retain matches and Ignore, remove absent groups, reduce quantity and add new purchases."""
        self.scheme.setProjectReserved(self.project_id, True)
        before_links = dict(self.conn.execute('SELECT component_id,matched_at FROM PROJECT_COMPONENT_MATCHES'))
        self.assertEqual(self.scheme.reservedQuantities(), {self.first_stock.id: 3, self.second_stock.id: 1})
        self.assertEqual(self.reload(), self.project_id)
        rows = {row['value_raw']: row for row in self.repo.components(self.project_id)}
        self.assertEqual(set(rows), {'1K', '10K', '9K'})
        self.assertEqual(rows['1K']['id'], self.old['1K']['id'])
        self.assertEqual(rows['1K']['quantity'], 2)
        self.assertEqual(rows['10K']['id'], self.old['10K']['id'])
        self.assertTrue(rows['10K']['ignored'])
        self.assertFalse(rows['9K']['ignored'])
        matches = self.repo.matches(self.project_id)
        self.assertEqual(matches[rows['1K']['id']]['part_id'], self.first_stock.id)
        self.assertEqual(matches[rows['10K']['id']]['part_id'], self.second_stock.id)
        self.assertNotIn(rows['9K']['id'], matches)
        self.assertEqual(dict(self.conn.execute('SELECT component_id,matched_at FROM PROJECT_COMPONENT_MATCHES')),
                         {row_id: stamp for row_id, stamp in before_links.items() if row_id in matches})
        self.assertTrue(self.scheme.projectReserved(self.project_id))
        self.assertEqual(self.scheme.reservedQuantities(), {self.first_stock.id: 2})
        purchases = self.conn.execute('SELECT component_id,purchase_quantity FROM PROJECT_RESERVATIONS WHERE purchase_quantity>0').fetchall()
        self.assertEqual(purchases, [(rows['9K']['id'], 1)])
        self.assertEqual(self.scheme.loadProjectRows()[0][6], '2026-11-27T11:00:00.000Z')
        self.assertEqual(self.factory.loadElementById(self.first_stock.id)['quantity'], 10)
        self.assertEqual(self.factory.loadElementById(self.second_stock.id)['quantity'], 5)
        self.reload()
        self.assertEqual(self.repo.components(self.project_id), list(rows.values()))
        self.assertEqual(self.conn.execute('SELECT component_id,purchase_quantity FROM PROJECT_RESERVATIONS WHERE purchase_quantity>0').fetchall(), purchases)

    def test_unreserved_reload_does_not_create_reserves_or_clear_ignore(self):
        """Update an ordinary project without reserving it or replacing local choices."""
        self.reload()
        self.assertFalse(self.scheme.projectReserved(self.project_id))
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.conn.execute('SELECT * FROM PROJECT_RESERVATIONS WHERE purchase_quantity>0').fetchall(), [])
        self.assertTrue(next(row for row in self.repo.components(self.project_id) if row['value_raw'] == '10K')['ignored'])

    def test_failed_reserve_rebuild_rolls_back_rows_choices_and_import_time(self):
        """Rollback the whole import when recalculating reserved demand fails. @return [None] Verify expected failure handling."""
        self.scheme.setProjectReserved(self.project_id, True)
        before = list(self.conn.iterdump())
        with mock.patch.object(self.scheme, '_storeProjectReservation', side_effect=RuntimeError('rebuild failed')):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                    self.assertRaisesRegex(RuntimeError, 'rebuild failed'):
                self.reload()
        self.assertEqual(list(self.conn.iterdump()), before)
        self.assertEqual(self.scheme.loadProjectRows()[0][6], '2026-11-27T10:00:00.000Z')

    def test_empty_reload_removes_all_demand_while_preserving_project_reservation_state(self):
        """Remove requirements and dependent snapshots when the source no longer contains parts."""
        self.scheme.setProjectReserved(self.project_id, True)
        self.reload(ImportedProject('Empty'))
        self.assertEqual(self.repo.components(self.project_id), [])
        self.assertEqual(self.repo.matches(self.project_id), {})
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.conn.execute('SELECT * FROM PROJECT_RESERVATIONS WHERE purchase_quantity>0').fetchall(), [])
        self.assertTrue(self.scheme.projectReserved(self.project_id))

    def test_footprint_split_keeps_ignore_but_only_unchanged_member_keeps_link(self):
        """Keep local Ignore and retain the link for the unchanged footprint only."""
        changed = ImportedProject('Split', components=[
            self.component('b1', 'R4', '10K'), self.component('b2', 'R5', '10K', footprint='0805')])
        self.reload(changed)
        rows = self.repo.components(self.project_id)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row['ignored'] for row in rows))
        unchanged = next(row for row in rows if row['reference'] == 'R4')
        self.assertEqual(set(self.repo.matches(self.project_id)), {unchanged['id']})
        self.assertEqual(self.repo.matches(self.project_id)[unchanged['id']]['part_id'], self.second_stock.id)

    def test_reload_unlinks_legacy_review_marker_even_when_source_is_unchanged(self):
        """Repair links previously flagged by a reload in an older version of PartsDB."""
        component_id = self.old['1K']['id']
        with self.conn:
            self.conn.execute('UPDATE PROJECT_COMPONENT_MATCHES SET needs_review=1 WHERE component_id=?',
                              (component_id,))
        self.scheme.setProjectReserved(self.project_id, True)
        self.reload(self.initial)
        self.assertNotIn(component_id, self.repo.matches(self.project_id))
        self.assertNotIn(self.first_stock.id, self.scheme.reservedQuantities())

    def test_footprint_split_releases_only_changed_stock_demand(self):
        """Keep the old reservation on the unchanged members even when the anchor changes footprint."""
        self.scheme.setProjectReserved(self.project_id, True)
        updated = ImportedProject('Split', components=[
            self.component('a1', 'R1', '1K', footprint='0805'),
            self.component('a2', 'R2', '1K'),
            self.component('a3', 'R3', '1K'),
        ])
        self.reload(updated)
        rows = {row['reference']: row['id'] for row in self.repo.components(self.project_id)}
        self.assertEqual(rows['R2, R3'], self.old['1K']['id'])
        self.assertEqual(set(self.repo.matches(self.project_id)), {rows['R2, R3']})
        self.assertEqual(self.scheme.reservedQuantities(), {self.first_stock.id: 2})

    def test_local_choices_prevent_merging_groups_with_different_links_or_ignore(self):
        """Keep distinct saved choices even after source requirements become identical."""
        changed = ImportedProject('Merge', components=[
            self.component('a1', 'R1', '1K'), self.component('b1', 'R4', '1K')])
        self.reload(changed)
        rows = {row['reference']: row for row in self.repo.components(self.project_id)}
        self.assertEqual(set(rows), {'R1', 'R4'})
        self.assertFalse(rows['R1']['ignored'])
        self.assertTrue(rows['R4']['ignored'])
        matches = self.repo.matches(self.project_id)
        self.assertEqual(matches[rows['R1']['id']]['part_id'], self.first_stock.id)
        self.assertNotIn(rows['R4']['id'], matches)

    def test_reload_button_shows_import_date_plugin_name_and_refreshed_catalog_demand(self):
        """Exercise accepted and cancelled repeat imports through the actual reserved-project UI."""
        plugin_data = PluginData('test.import', 'project_import', 'Fixture Importer', '1.0', 1,
                                 'fixture', 'Fixture', '', '', True, '{}')
        with self.scheme.transaction():
            self.scheme.storePluginMetadata(plugin_data.to_record())
        self.scheme.setProjectReserved(self.project_id, True)
        config = ElConfig()
        config.filename = str(self.root / 'window.conf')
        config.set_value('language', 'en')
        with mock.patch('ElPluginMgr.ElProjectImports.ProjectImports.refresh_plugins'):
            window = MainWindow(self.factory, config)
        self.addCleanup(window.languageManager.close)
        self.addCleanup(window.close)
        self.assertEqual(window.d_proj_plugin_name.text(), 'Fixture Importer')
        self.assertEqual(window.d_proj_refrash_date.text(),
                         projectImportDateText('2026-11-27T10:00:00.000Z', window.languageManager.locale()))
        self.assertTrue(window.d_prj_reload_cmd.isEnabled())
        new_stock = self.factory.createPart(self.section, {'value': 9, 'units': 'kR', 'quantity': 1})
        window.partsTable.loadData(self.section)
        plugin = SimpleNamespace(manifest=SimpleNamespace(id='test.import'))
        controller = window.projectImports
        with mock.patch.object(controller.manager, 'get', return_value=plugin), \
                mock.patch('ElPluginMgr.ElProjectImports.PluginRunner.run', return_value=self.updated), \
                mock.patch.object(ImportPreview, 'exec', return_value=QDialog.DialogCode.Accepted), \
                mock.patch('ElData.ElDBScheme.datetime') as clock, mock.patch.object(controller, 'error') as error:
            clock.now.return_value = datetime(2026, 11, 27, 11, 0, tzinfo=timezone.utc)
            window.d_prj_reload_cmd.click()
        error.assert_not_called()
        self.assertEqual(window.d_proj_refrash_date.text(),
                         projectImportDateText('2026-11-27T11:00:00.000Z', window.languageManager.locale()))
        self.assertEqual(window.d_proj_plugin_name.text(), 'Fixture Importer')
        self.assertEqual(window.partsTable.tableModel.reservations, {self.first_stock.id: 2})
        new_id = next(row['id'] for row in self.repo.components(self.project_id) if row['reference'] == 'R9')
        self.assertEqual([item.part_id for item in window.projWindow.matchingCandidates[new_id]], [new_stock.id])
        self.assertNotIn(new_id, self.repo.matches(self.project_id))
        self.assertTrue(window.d_prj_reload_cmd.isEnabled())
        self.assertIn('Ignored', [window.projWindow.componentsModel.index(row, 0).data()
                                 for row in range(window.projWindow.componentsModel.rowCount())])
        before = list(self.conn.iterdump())
        with mock.patch.object(controller.manager, 'get', return_value=plugin), \
                mock.patch('ElPluginMgr.ElProjectImports.PluginRunner.run', return_value=self.initial), \
                mock.patch.object(ImportPreview, 'exec', return_value=QDialog.DialogCode.Rejected):
            window.d_prj_reload_cmd.click()
        self.assertEqual(list(self.conn.iterdump()), before)
        self.assertEqual(window.d_proj_refrash_date.text(),
                         projectImportDateText('2026-11-27T11:00:00.000Z', window.languageManager.locale()))
        stored_date = self.scheme.loadProjectRows()[0][6]
        english_date = window.d_proj_refrash_date.text()
        window.languageManager.setLanguage('ru')
        app.processEvents()
        self.assertEqual(window.d_proj_plugin_name.text(), 'Fixture Importer')
        self.assertEqual(window.d_proj_refrash_date.text(),
                         projectImportDateText('2026-11-27T11:00:00.000Z', window.languageManager.locale()))
        self.assertNotEqual(window.d_proj_refrash_date.text(), english_date)
        self.assertEqual(window.d_proj_imp_date.text(), window.d_proj_refrash_date.text())
        self.assertEqual(self.scheme.loadProjectRows()[0][6], stored_date)
        window.projWindow.onProjectSelected(None)
        self.assertEqual(window.d_proj_plugin_name.text(), '--')
        self.assertEqual(window.d_proj_refrash_date.text(), '--')

    def test_quantity_growth_updates_shortages_without_changing_other_projects(self):
        """Grow a matched group, retain its link and account for another project's unchanged reservation."""
        self.scheme.setProjectReserved(self.project_id, True)
        other = self.repo.save(ImportedProject('Other', components=[
            self.component('o1', 'R100', '1K'), self.component('o2', 'R101', '1K')]),
            'test.import', 'file:///tmp/other')
        other_row = self.repo.components(other)[0]
        self.repo.set_match(other_row['id'], self.first_stock.id)
        self.scheme.setProjectReserved(other, True)
        other_before = self.conn.execute('SELECT * FROM PROJECT_RESERVATIONS WHERE project_id=?', (other,)).fetchall()
        expanded = ImportedProject('Increased', components=self.initial.components + [
            self.component('growth-' + str(i), 'R' + str(i + 20), '1K') for i in range(9)])
        self.reload(expanded)
        row = next(row for row in self.repo.components(self.project_id) if row['value_raw'] == '1K')
        self.assertEqual(row['id'], self.old['1K']['id'])
        self.assertEqual(row['quantity'], 12)
        self.assertEqual(self.repo.matches(self.project_id)[row['id']]['part_id'], self.first_stock.id)
        self.assertEqual(self.scheme.reservedQuantities(), {self.first_stock.id: 14, self.second_stock.id: 1})
        self.assertEqual(self.conn.execute('SELECT purchase_quantity FROM PROJECT_RESERVATIONS WHERE component_id=?',
                                          (row['id'],)).fetchone(), (4,))
        self.assertEqual(self.conn.execute('SELECT * FROM PROJECT_RESERVATIONS WHERE project_id=?', (other,)).fetchall(),
                         other_before)

    def test_changed_requirement_clears_one_of_two_distinct_active_links(self):
        """Keep the unchanged link when two active requirements become identical."""
        changed = ImportedProject('Keep distinct links', components=[
            self.component('a1', 'R1', '1K'), self.component('c', 'R6', '1K')])
        self.reload(changed)
        rows = {row['reference']: row for row in self.repo.components(self.project_id)}
        self.assertEqual(set(rows), {'R1', 'R6'})
        self.assertTrue(all(not row['ignored'] for row in rows.values()))
        matches = self.repo.matches(self.project_id)
        self.assertEqual(matches[rows['R1']['id']]['part_id'], self.first_stock.id)
        self.assertNotIn(rows['R6']['id'], matches)
