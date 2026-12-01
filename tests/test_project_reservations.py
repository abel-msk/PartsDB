"""Reservation transactions and purchase demand use isolated catalogs only."""
import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ElData.ElDBScheme import DBFactory, DB_VERSION, _migrate_to_13, PartInProjectsError
from ElData import ElDBDataProj
from ElPartsPluginApi.importers import ImportedComponent, ImportedProject
from ElPluginMgr.repository import ProjectRepository
from ElPartsTable import PartsTableModel, SearchTableModel, PARTS_COLUMN_COUNT
from PyQt6.QtCore import Qt
from tests.qt_support import application

app = application()


class ProjectReservationTests(unittest.TestCase):
    """Verify persistent demand, incremental shortages, rollback and cascade cleanup.

    @attr factory [DBFactory] Temporary catalog, never the user's inventory.
    """

    def setUp(self):
        """Create a disposable stock card. @return [None] Register cleanup."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name) / 'catalog.sqlite')
        self.factory = DBFactory(self.path)
        self.addCleanup(self.factory.disconnect)
        self.scheme = self.factory.scheme
        self.repo = ProjectRepository(self.scheme)
        self.section = self.factory.appendType('Resistors', None, 3)
        self.part = self.factory.createPart(self.section, {'value': 1, 'quantity': 5})

    def project(self, quantities, unmatched=False):
        """Import and link demands. @param quantities [list[int]]; unmatched [bool]. @return [int] Project ID."""
        project_id = self.repo.save(ImportedProject('Test', components=[
            ImportedComponent(str(i) + '-' + str(n), 'R' + str(i) + '-' + str(n),
                              kind='resistor', value_raw=str(i), footprint='0603', properties={'Tolerance': '1%'})
            for i, qty in enumerate(quantities) for n in range(qty)]), 'test', 'file:///tmp/project')
        if not unmatched:
            for component in self.repo.components(project_id):
                self.repo.set_match(component['id'], self.part.id)
        return project_id

    def purchases(self, project_id):
        """Read purchase snapshots. @param project_id [int]. @return [list[tuple]] Ordered rows."""
        return self.scheme.db.execute('SELECT part_id,purchase_quantity,value_raw,footprint,properties_json '
                                      'FROM PROJECT_RESERVATIONS WHERE purchase_quantity>0 AND project_id=? ORDER BY component_id',
                                      (project_id,)).fetchall()

    def test_create_purchase_card_links_every_project_and_normalizes_values(self):
        """Create one absent card for all source positions while preserving reserved demand. @return [None] Verify expected failure handling."""
        projects = [self.project([2], unmatched=True), self.project([3], unmatched=True)]
        for project in projects:
            self.scheme.setProjectReserved(project, True)
        purchase = ElDBDataProj.groupedPurchases(self.factory)[0]
        part_id = ElDBDataProj.createPurchasePart(self.factory, purchase, self.section.recId,
            dict(part_num='Purchased', value='1,5', units='kR', quantity='', present=True))
        part = self.factory.loadElementById(part_id)
        self.assertEqual(part['value'], 1.5)
        self.assertEqual(part['present'], 0)
        self.assertEqual(part['quantity'], 0)
        self.assertTrue(part['created_at'])
        self.assertAlmostEqual(part['reduced_val'], 1500)
        for project in projects:
            self.assertTrue(self.scheme.projectReserved(project))
            self.assertEqual({match['part_id'] for match in self.repo.matches(project).values()}, {part_id})
        self.assertEqual(self.scheme.reservedQuantities(), {part_id: 5})
        after = ElDBDataProj.groupedPurchases(self.factory)
        self.assertEqual([(row['part_id'], row['quantity']) for row in after], [(part_id, 5)])
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                self.assertRaisesRegex(ValueError, 'requirements changed'):
            ElDBDataProj.createPurchasePart(self.factory, purchase, self.section.recId, {'part_num': 'duplicate', 'value': 1, 'units': 'kR'})
        self.assertEqual(self.scheme.db.execute('SELECT COUNT(*) FROM PARTS').fetchone()[0], 2)

    def test_purchase_card_creation_rolls_back_with_links_on_rebuild_failure(self):
        """Keep no orphan card or partial links if recalculating a source project fails. @return [None] Verify expected failure handling."""
        project = self.project([2], unmatched=True)
        self.scheme.setProjectReserved(project, True)
        purchase = ElDBDataProj.groupedPurchases(self.factory)[0]
        before = list(self.scheme.db.conn.iterdump())
        with mock.patch.object(self.scheme, '_storeProjectReservation', side_effect=RuntimeError('purchase rebuild failed')):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                    self.assertRaisesRegex(RuntimeError, 'purchase rebuild failed'):
                ElDBDataProj.createPurchasePart(self.factory, purchase, self.section.recId, {'part_num': 'new', 'value': 1, 'units': 'kR'})
        self.assertEqual(list(self.scheme.db.conn.iterdump()), before)
        self.assertFalse(self.repo.matches(project))

    def test_purchase_creation_rejects_changed_or_ignored_sources_and_bad_values(self):
        """Reject stale drafts and numeric errors before creating any stock card. @return [None] Verify expected failure handling."""
        project = self.project([2], unmatched=True)
        self.scheme.setProjectReserved(project, True)
        purchase = ElDBDataProj.groupedPurchases(self.factory)[0]
        with self.assertRaises(ValueError):
            ElDBDataProj.createPurchasePart(self.factory, purchase, self.section.recId,
                                            {'part_num': 'bad', 'value': 'not a number'})
        unit_header = self.section.refreshHeaders()['units']
        unit_header['is_key'] = True
        unit_header['hidden'] = False
        unit_header.save()
        with self.assertRaisesRegex(ValueError, 'Key field'):
            ElDBDataProj.createPurchasePart(self.factory, purchase, self.section.recId,
                                            {'part_num': 'blank units', 'value': 1, 'units': '   '})
        self.scheme.setProjectComponentIgnored(self.repo.components(project)[0]['id'], True)
        with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                self.assertRaisesRegex(ValueError, 'requirements changed'):
            ElDBDataProj.createPurchasePart(self.factory, purchase, self.section.recId, {'part_num': 'stale', 'value': 1, 'units': 'kR'})
        self.assertEqual(self.scheme.db.execute('SELECT COUNT(*) FROM PARTS').fetchone()[0], 1)

    def test_unified_rows_include_covered_and_unmatched_demand(self):
        """Keep full demand and buy quantities independently, with NULL links for unmatched rows."""
        matched, unmatched = self.project([3]), self.project([2], unmatched=True)
        self.scheme.setProjectReserved(matched, True)
        self.scheme.setProjectReserved(unmatched, True)
        rows = self.scheme.db.execute('SELECT part_id,quantity,purchase_quantity FROM PROJECT_RESERVATIONS '
                                      'ORDER BY project_id').fetchall()
        self.assertEqual(rows, [(self.part.id, 3, 0), (None, 2, 2)])
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 3})
        self.assertIsNone(self.scheme.db.table_definition('PROJECT_PURCHASES'))
        with self.assertRaises(sqlite3.IntegrityError):
            with self.scheme.db.transaction(immediate=True):
                self.scheme.db.execute('UPDATE PROJECT_RESERVATIONS SET purchase_quantity=quantity+1')
        self.assertEqual(self.purchases(unmatched)[0][1], 2)

    def legacy_storage(self):
        """Downgrade only reservation storage to the former v13 layout using saved snapshots."""
        self.scheme.db.set_foreign_keys(False)
        with self.scheme.db.transaction(immediate=True):
            self.scheme.db.execute('ALTER TABLE PROJECT_RESERVATIONS RENAME TO unified_snapshot')
            self.scheme.db.execute('DROP INDEX idx_reservations_part')
            self.scheme.db.execute("""CREATE TABLE PROJECT_RESERVATIONS (
                project_id INTEGER NOT NULL REFERENCES PROJECTS(id) ON DELETE CASCADE,
                component_id INTEGER PRIMARY KEY REFERENCES PROJECT_COMPONENTS(id) ON DELETE CASCADE,
                part_id INTEGER NOT NULL REFERENCES PARTS(id) ON DELETE RESTRICT,
                quantity INTEGER NOT NULL CHECK(quantity>0))""")
            self.scheme.db.execute("""CREATE TABLE PROJECT_PURCHASES (
                project_id INTEGER NOT NULL REFERENCES PROJECTS(id) ON DELETE CASCADE,
                component_id INTEGER PRIMARY KEY REFERENCES PROJECT_COMPONENTS(id) ON DELETE CASCADE,
                part_id INTEGER REFERENCES PARTS(id) ON DELETE SET NULL,
                quantity INTEGER NOT NULL CHECK(quantity>0),value_raw TEXT NOT NULL,footprint TEXT,
                properties_json TEXT NOT NULL,model TEXT,description TEXT,nominal_value TEXT,nominal_unit TEXT)""")
            self.scheme.db.execute('INSERT INTO PROJECT_RESERVATIONS '
                'SELECT project_id,component_id,part_id,quantity FROM unified_snapshot WHERE part_id IS NOT NULL')
            self.scheme.db.execute('INSERT INTO PROJECT_PURCHASES '
                'SELECT project_id,component_id,part_id,purchase_quantity,value_raw,footprint,properties_json,'
                'model,description,nominal_value,nominal_unit FROM unified_snapshot WHERE purchase_quantity>0')
            self.scheme.db.execute('DROP TABLE unified_snapshot')
        self.scheme.db.set_foreign_keys(True)

    def test_legacy_storage_consolidation_preserves_snapshots_at_current_version(self):
        """Upgrade an already migrated catalog, retaining matched/unmatched snapshots and restart state."""
        matched = self.project([3, 4])
        unmatched = self.project([2], unmatched=True)
        for project in (matched, unmatched):
            self.scheme.setProjectReserved(project, True)
        before = self.scheme.db.execute('SELECT * FROM PROJECT_RESERVATIONS ORDER BY component_id').fetchall()
        self.legacy_storage()
        self.scheme.db.execute("UPDATE PROJECT_PURCHASES SET value_raw='snapshot' WHERE project_id=?", (unmatched,))
        self.scheme.db.commit()
        self.scheme.migrate()
        self.assertIsNone(self.scheme.db.table_definition('PROJECT_PURCHASES'))
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 7})
        after = self.scheme.db.execute('SELECT * FROM PROJECT_RESERVATIONS ORDER BY component_id').fetchall()
        expected = [tuple('snapshot' if index == 5 and row[0] == unmatched else value
                          for index, value in enumerate(row)) for row in before]
        self.assertEqual(after, expected)
        self.assertEqual(self.scheme.getDBVersion(), DB_VERSION)
        self.assertEqual(self.scheme.db.foreign_key_violations(), set())
        _migrate_to_13(self.scheme)
        self.assertEqual(self.scheme.db.execute('SELECT * FROM PROJECT_RESERVATIONS ORDER BY component_id').fetchall(), after)
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        self.assertEqual(sorted(row['quantity'] for row in ElDBDataProj.groupedPurchases(reopened)), [2, 2])
        self.assertTrue(reopened.scheme.projectReserved(unmatched))
        self.scheme.setProjectReserved(unmatched, False)
        self.assertEqual(len(ElDBDataProj.groupedPurchases(self.factory)), 1)

    def test_legacy_consolidation_failure_restores_both_tables(self):
        """Roll back copied data and schema together when dropping the legacy purchase table fails. @return [None] Verify expected failure handling."""
        project = self.project([7])
        self.scheme.setProjectReserved(project, True)
        self.legacy_storage()
        before = list(self.scheme.db.conn.iterdump())
        execute = self.scheme.db.execute

        def fail_drop(sql, params=()):
            """Inject a DDL failure. @param sql [str]; params [tuple]. @raise [RuntimeError]."""
            if sql == 'DROP TABLE PROJECT_RESERVATIONS':
                raise RuntimeError('merge failed')
            return execute(sql, params)

        with mock.patch.object(self.scheme.db, 'execute', side_effect=fail_drop):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                    self.assertRaisesRegex(RuntimeError, 'merge failed'):
                self.scheme.migrate()
        self.assertEqual(list(self.scheme.db.conn.iterdump()), before)
        self.assertEqual(self.scheme.getDBVersion(), DB_VERSION)
        self.scheme.migrate()
        self.assertEqual(self.purchases(project)[0][1], 2)

    def test_grouped_purchase_totals_and_release(self):
        """Combine stock shortages across projects without merging unmatched requirements."""
        first, second = self.project([7]), self.project([4])
        self.scheme.setProjectReserved(first, True)
        self.scheme.setProjectReserved(second, True)
        rows = ElDBDataProj.groupedPurchases(self.factory)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['quantity'], 6)
        self.assertEqual({r['project_id'] for r in rows[0]['sources']}, {first, second})
        self.scheme.setProjectReserved(second, False)
        self.assertEqual(ElDBDataProj.groupedPurchases(self.factory)[0]['quantity'], 2)
        self.repo.delete(first)
        self.assertEqual(ElDBDataProj.groupedPurchases(self.factory), [])

    def test_unmatched_purchase_grouping_respects_extra_requirements(self):
        """Ignore source references/symbol IDs while retaining footprint and parameter differences."""
        projects = []
        for i, (footprint, tolerance) in enumerate([('0603', '1%'), ('0603', '1%'),
                                                   ('0805', '1%'), ('0603', '5%')]):
            project = self.repo.save(ImportedProject('Project ' + str(i), components=[
                ImportedComponent('source-' + str(i), 'R' + str(i), kind='resistor',
                                  value_raw='10k', footprint=footprint, symbol_id='symbol-' + str(i),
                                  properties={'Tolerance': tolerance, 'Reference': 'R' + str(i)})]),
                'test', '/tmp/group-' + str(i))
            projects.append(project)
            self.scheme.setProjectReserved(project, True)
        rows = ElDBDataProj.groupedPurchases(self.factory)
        self.assertEqual(sorted(row['quantity'] for row in rows), [1, 1, 2])
        combined = next(row for row in rows if row['quantity'] == 2)
        self.assertEqual(len(combined['sources']), 2)
        self.scheme.setProjectComponentIgnored(self.repo.components(projects[0])[0]['id'], True)
        self.assertEqual(sum(row['quantity'] for row in ElDBDataProj.groupedPurchases(self.factory)), 3)
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        self.assertEqual(sorted(row['quantity'] for row in ElDBDataProj.groupedPurchases(reopened)), [1, 1, 1])

    def test_incremental_shortage_for_multiple_components_and_projects(self):
        """Count shared stock once, reserve full demand, persist state and release only one project."""
        first = self.project([3, 4])
        second = self.project([2])
        ElDBDataProj.setProjectReserved(self.factory, first, True)
        self.assertEqual([row[1] for row in self.purchases(first)], [2])
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 7})
        self.scheme.setProjectReserved(second, True)
        self.assertEqual([row[1] for row in self.purchases(second)], [2])
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 9})
        self.scheme.setProjectReserved(first, True)
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 9})
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        self.assertTrue(reopened.scheme.projectReserved(first))
        self.assertEqual(reopened.scheme.reservedQuantities(), {self.part.id: 9})
        for model in (PartsTableModel(self.factory, self.section),
                      SearchTableModel(self.factory, self.factory.search(''))):
            self.assertEqual(model.index(0, PARTS_COLUMN_COUNT).data(), 9)
            self.assertEqual(model.headerData(PARTS_COLUMN_COUNT, Qt.Orientation.Horizontal,
                                              Qt.ItemDataRole.DisplayRole), 'Reserved')
            self.assertFalse(model.flags(model.index(0, PARTS_COLUMN_COUNT)) & Qt.ItemFlag.ItemIsEditable)
        self.scheme.setProjectReserved(first, False)
        self.assertFalse(self.scheme.projectReserved(first))
        self.assertEqual(self.purchases(first), [])
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 2})
        self.repo.delete(second)
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.purchases(second), [])

    def test_unmatched_metadata_unknown_stock_and_non_assembly_rows(self):
        """Buy all unmatched/unknown quantities and omit DNP and unmounted requirements."""
        project = self.project([3], unmatched=True)
        self.scheme.setProjectReserved(project, True)
        row = self.purchases(project)[0]
        self.assertEqual(row[:4], (None, 3, '0', '0603'))
        self.assertEqual(json.loads(row[4])['Tolerance'], '1%')
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.scheme.setProjectReserved(project, False)
        self.part['quantity'] = None
        self.part.save()
        other = self.repo.save(ImportedProject('Assembly', components=[
            ImportedComponent('a1', 'R1', kind='resistor'),
            ImportedComponent('a2', 'R2', kind='resistor'),
            ImportedComponent('b', 'R3', kind='resistor', dnp=True),
            ImportedComponent('c', 'R4', kind='resistor', on_board=False)]), 'test', '/tmp/assembly')
        for component in self.repo.components(other):
            self.repo.set_match(component['id'], self.part.id)
        self.scheme.setProjectReserved(other, True)
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 2})
        self.assertEqual([row[1] for row in self.purchases(other)], [2])

    def test_present_with_unknown_count_does_not_create_purchase_shortages(self):
        """Treat unknown stocked quantities as available across projects, retaining full demand. @return [None]."""
        first = self.project([3])
        second = self.project([4])
        for present in (1, 'True'):
            for stock in (None, '', ' '):
                with self.subTest(present=present, stock=stock):
                    self.scheme.setProjectReserved(first, False)
                    self.scheme.setProjectReserved(second, False)
                    self.scheme.db.execute('UPDATE PARTS SET present=?,quantity=? WHERE id=?',
                                           (present, stock, self.part.id))
                    self.scheme.db.commit()
                    self.scheme.setProjectReserved(first, True)
                    self.scheme.setProjectReserved(second, True)
                    self.assertEqual(self.purchases(first), [])
                    self.assertEqual(self.purchases(second), [])
                    self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 7})

    def test_unknown_absent_and_explicit_numeric_stock_still_create_shortages(self):
        """Keep unknown availability distinct from explicit zero and numeric stock. @return [None]."""
        project = self.project([3])
        for present, stock, expected in ((None, None, 3), (0, '', 3), ('False', ' ', 3),
                                         (1, 0, 3), (1, 2, 1), (1, 5, 0)):
            with self.subTest(present=present, stock=stock):
                self.scheme.setProjectReserved(project, False)
                self.scheme.db.execute('UPDATE PARTS SET present=?,quantity=? WHERE id=?',
                                       (present, stock, self.part.id))
                self.scheme.db.commit()
                self.scheme.setProjectReserved(project, True)
                self.assertEqual(sum(row[1] for row in self.purchases(project)), expected)

    def test_failure_rolls_back_and_clearing_reserved_link_rebuilds_demand(self):
        """Rollback partial writes and restore unmatched purchase demand when clearing a link. @return [None] Verify expected failure handling."""
        project = self.project([3, 4])
        execute = self.scheme.db.execute

        def fail_purchase(sql, params=()):
            """Inject purchase failure. @param sql [str]; params [tuple]. @raise [RuntimeError]."""
            if sql.startswith('INSERT INTO PROJECT_RESERVATIONS'):
                raise RuntimeError('purchase failure')
            return execute(sql, params)

        with mock.patch.object(self.scheme.db, 'execute', side_effect=fail_purchase):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), \
                    self.assertRaisesRegex(RuntimeError, 'purchase failure'):
                self.scheme.setProjectReserved(project, True)
        self.assertFalse(self.scheme.projectReserved(project))
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.purchases(project), [])
        self.scheme.setProjectReserved(project, True)
        component = self.repo.components(project)[0]['id']
        self.repo.set_match(component, None)
        self.assertNotIn(component, self.repo.matches(project))
        self.assertTrue(self.scheme.projectReserved(project))
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 4})
        self.assertIn((None, 3), [row[:2] for row in self.purchases(project)])

    def test_manual_link_rebuilds_reserved_purchases_and_survives_reopening(self):
        """Reserve manual links like automatic links, retaining only shortages. @return [None]."""
        project = self.project([3], unmatched=True)
        component = self.repo.components(project)[0]['id']
        self.scheme.setProjectReserved(project, True)
        self.repo.set_match(component, self.part.id)
        self.assertTrue(self.scheme.projectReserved(project))
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 3})
        self.assertEqual(self.purchases(project), [])
        other = self.factory.createPart(self.section, {'value': 2, 'quantity': 1})
        self.repo.set_match(component, other.id)
        self.assertEqual(self.scheme.reservedQuantities(), {other.id: 3})
        self.assertEqual([row[:2] for row in self.purchases(project)], [(other.id, 2)])
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        self.assertEqual(reopened.scheme.loadProjectMatches(project)[component]['part_id'], other.id)
        self.assertEqual(reopened.scheme.reservedQuantities(), {other.id: 3})
        self.assertEqual(self.factory.loadElementById(self.part.id)['quantity'], 5)

    def test_manual_link_reservation_failure_rolls_back_match_and_demand(self):
        """Keep the original purchase snapshot if reconciliation fails. @return [None]."""
        project = self.project([3], unmatched=True)
        component = self.repo.components(project)[0]['id']
        self.scheme.setProjectReserved(project, True)
        before = self.purchases(project)
        store = self.scheme._storeProjectReservation

        def fail_after_store(project_id, reserved):
            """Fail after rebuilding demand. @param project_id [int]; reserved [bool]. @raise [RuntimeError]."""
            store(project_id, reserved)
            raise RuntimeError('snapshot failure')

        with mock.patch.object(self.scheme, '_storeProjectReservation', side_effect=fail_after_store):
            with self.assertLogs('ElData.ElDBScheme', level='ERROR'), self.assertRaises(RuntimeError):
                self.repo.set_match(component, self.part.id)
        self.assertEqual(self.repo.matches(project), {})
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.purchases(project), before)
        self.assertTrue(self.scheme.projectReserved(project))

    def test_migration_preserves_inventory_and_is_idempotent(self):
        """Upgrade a v12 schema without touching stock or project metadata."""
        self.factory.disconnect()
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.execute('DROP TABLE IF EXISTS PROJECT_PURCHASES')
            conn.execute('DROP TABLE PROJECT_RESERVATIONS')
            conn.execute('ALTER TABLE PROJECTS DROP COLUMN reserved')
            conn.execute("UPDATE ENVIRONMENT SET value='12' WHERE name='db_version'")
        reopened = DBFactory(self.path)
        self.addCleanup(reopened.disconnect)
        self.assertEqual(reopened.scheme.getDBVersion(), DB_VERSION)
        self.assertEqual(reopened.loadElementById(self.part.id)['quantity'], 5)
        _migrate_to_13(reopened.scheme)
        self.assertEqual(reopened.scheme.reservedQuantities(), {})

    def test_search_is_literal_and_covers_values_and_footprints(self):
        """Use escaped parameters for common catalog search and include electrical fields."""
        card = self.factory.createPart(self.section, {'value': 12, 'part_num': '10%_x', 'package': '0603'})
        self.assertEqual([part.id for part in self.factory.search('%_')], [card.id])
        self.assertEqual([part.id for part in self.factory.search('0603')], [card.id])
        self.assertEqual([part.id for part in self.factory.search('12')], [card.id])
        self.assertEqual(list(self.factory.search("' OR 1=1 --")), [])

    def test_reserved_part_cannot_be_deleted_with_foreign_keys_disabled(self):
        """Protect reservation links even for legacy connections without foreign key checks."""
        project = self.project([7])
        self.scheme.setProjectReserved(project, True)
        self.scheme.db.set_foreign_keys(False)
        with self.assertRaises(PartInProjectsError):
            self.factory.deletePart(self.part)
        self.assertEqual(self.scheme.reservedQuantities(), {self.part.id: 7})
        self.assertEqual([row[1] for row in self.purchases(project)], [2])
