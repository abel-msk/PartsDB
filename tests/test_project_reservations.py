"""Reservation transactions and purchase demand use isolated catalogs only."""
import json
import sqlite3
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
        return self.scheme.db.execute('SELECT part_id,quantity,value_raw,footprint,properties_json '
                                      'FROM PROJECT_PURCHASES WHERE project_id=? ORDER BY component_id',
                                      (project_id,)).fetchall()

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

    def test_failure_rolls_back_and_reserved_links_require_release(self):
        """Rollback partial writes; protect snapshots from relinking until released."""
        project = self.project([3, 4])
        execute = self.scheme.db.execute

        def fail_purchase(sql, params=()):
            """Inject purchase failure. @param sql [str]; params [tuple]. @raise [RuntimeError]."""
            if sql.startswith('INSERT INTO PROJECT_PURCHASES'):
                raise RuntimeError('purchase failure')
            return execute(sql, params)

        with mock.patch.object(self.scheme.db, 'execute', side_effect=fail_purchase):
            with self.assertRaisesRegex(RuntimeError, 'purchase failure'):
                self.scheme.setProjectReserved(project, True)
        self.assertFalse(self.scheme.projectReserved(project))
        self.assertEqual(self.scheme.reservedQuantities(), {})
        self.assertEqual(self.purchases(project), [])
        self.scheme.setProjectReserved(project, True)
        component = self.repo.components(project)[0]['id']
        with self.assertRaisesRegex(ValueError, 'Release project'):
            self.repo.set_match(component, None)
        self.scheme.setProjectReserved(project, False)
        self.repo.set_match(component, None)
        self.assertNotIn(component, self.repo.matches(project))

    def test_migration_preserves_inventory_and_is_idempotent(self):
        """Upgrade a v12 schema without touching stock or project metadata."""
        self.factory.disconnect()
        with sqlite3.connect(self.path) as conn:
            conn.execute('DROP TABLE PROJECT_PURCHASES')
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
