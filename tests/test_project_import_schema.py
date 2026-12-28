"""Project importer schema and migration checks using temporary SQLite databases."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ElData import ElDBScheme as db


class TestProjectImportSchema(unittest.TestCase):
    """Verify isolated current and legacy import schemas; stores a temporary schema and connection."""
    def setUp(self):
        """Create an isolated schema and enable foreign key checks. @return [None]."""
        temp = tempfile.TemporaryDirectory(prefix='partsdb-import-')
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'test.sqlite'
        self.scheme = db.DBScheme(str(self.path))
        self.scheme.connect()
        self.addCleanup(self.scheme.disconnect)
        self.scheme.createTables()
        self.conn = self.scheme.db.conn
        self.conn.execute('PRAGMA foreign_keys=ON')

    def columns(self, table):
        """Read ordered column names. @param table [str] Fixture table. @return [list[str]]."""
        return [r[1] for r in self.conn.execute('PRAGMA table_info(' + table + ')')]

    def tables(self):
        """Read fixture table names. @return [set[str]] Current schema tables."""
        return {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def seed(self):
        """Insert a stock card, project, component and confirmed link. @return [None]."""
        with self.conn:
            self.conn.execute("INSERT INTO TYPES(id, name) VALUES (1, 'R')")
            self.conn.execute("INSERT INTO PARTS(id, type_id) VALUES (1, 1)")
            self.conn.execute("INSERT INTO PROJECTS(id, name, plugin_id, source_uri) "
                              "VALUES (1, 'Power', 'org.partsdb.kicad', 'https://example.org/project')")
            self.conn.execute("INSERT INTO PROJECT_COMPONENTS(id, project_id, external_id, reference) "
                              "VALUES (1, 1, 'uuid-1', 'R1')")
            self.conn.execute('INSERT INTO PROJECT_COMPONENT_MATCHES(component_id, part_id) VALUES (1, 1)')

    def make_v4(self):
        """Replace project tables with the version 4 fixture. @return [None] Leave catalog cards intact."""
        with self.conn:
            self.conn.execute('DROP TABLE IF EXISTS PROJECT_PURCHASES')
            self.conn.execute('DROP TABLE PROJECT_RESERVATIONS')
            self.conn.execute('DROP TABLE PROJECT_COMPONENT_MATCHES')
            self.conn.execute('DROP TABLE PROJECT_COMPONENTS')
            self.conn.execute('DROP TABLE PROJECTS')
            self.conn.execute('CREATE TABLE PROJECTS(id INTEGER PRIMARY KEY AUTOINCREMENT, '
                              'name TEXT, descr TEXT, schematic_path TEXT)')
            self.conn.execute("UPDATE ENVIRONMENT SET value='4' WHERE name='db_version'")

    def test_new_schema_and_idempotent_creation(self):
        """Check all current project columns and repeatable schema creation. @return [None]."""
        self.scheme.createTables()
        self.assertEqual(self.columns('PROJECTS'), ['id', 'name', 'descr', 'plugin_id', 'external_id',
                         'source_uri', 'last_imported_at', 'needs_reload', 'properties_json', 'reserved', 'closed'])
        self.assertTrue({'PROJECT_COMPONENTS', 'PROJECT_COMPONENT_MATCHES', 'PROJECT_RESERVATIONS'} <= self.tables())
        self.assertTrue({'PROJECT_SOURCES', 'PROJECT_IMPORTS', 'PROJECT_PURCHASES'}.isdisjoint(self.tables()))
        self.assertNotIn('sheet_path', self.columns('PROJECT_COMPONENTS'))
        self.assertEqual(self.scheme.getDBVersion(), db.DB_VERSION)

    def test_migrate_v26_keeps_existing_project_open_and_reserved(self):
        """Add the closed flag during migration without changing an existing reservation."""
        self.seed()
        self.scheme.setProjectReserved(1, True)
        with self.conn:
            self.conn.execute('ALTER TABLE PROJECTS DROP COLUMN closed')
        self.scheme.setEnvironment(db.ENV_DB_VERSION, 26)

        self.scheme.migrate()

        self.assertEqual(self.scheme.getDBVersion(), db.DB_VERSION)
        self.assertFalse(self.scheme.projectClosed(1))
        self.assertTrue(self.scheme.projectReserved(1))
        self.assertEqual(self.scheme.reservedQuantities(), {1: 1})

    def test_defaults_unknown_fields_and_exact_nominal(self):
        """Check default flags, timestamp format and lossless nominal text. @return [None]."""
        self.seed()
        self.assertEqual(self.conn.execute('SELECT last_imported_at, needs_reload, properties_json '
                                          'FROM PROJECTS').fetchone(), (None, 1, '{}'))
        self.conn.execute("UPDATE PROJECT_COMPONENTS SET nominal_value='0.002', nominal_unit='ohm'")
        self.assertEqual(self.conn.execute('SELECT kind, nominal_value, quantity, on_board, dnp '
                                          'FROM PROJECT_COMPONENTS').fetchone(), ('unknown', '0.002', 1, 1, 0))
        self.assertTrue(self.conn.execute('SELECT matched_at FROM PROJECT_COMPONENT_MATCHES').fetchone()[0].endswith('Z'))

    def test_component_unique_within_project(self):
        """Reject duplicate external IDs within one project only. @return [None]."""
        self.seed()
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute("INSERT INTO PROJECT_COMPONENTS(project_id, external_id, reference) VALUES (1, 'uuid-1', 'R2')")
        self.conn.execute("INSERT INTO PROJECTS(id, name) VALUES (2, 'Second')")
        self.conn.execute("INSERT INTO PROJECT_COMPONENTS(project_id, external_id, reference) VALUES (2, 'uuid-1', 'R1')")

    def test_constraints(self):
        """Reject invalid boolean flags and foreign references. @return [None]."""
        self.seed()
        for table, field in [('PROJECTS', 'needs_reload'), ('PROJECTS', 'reserved'), ('PROJECTS', 'closed'),
                             ('PROJECT_COMPONENTS', 'on_board'), ('PROJECT_COMPONENTS', 'dnp'),
                             ('PROJECT_COMPONENT_MATCHES', 'needs_review')]:
            with self.subTest(table=table, field=field), self.assertRaises(sqlite3.IntegrityError):
                self.conn.execute('UPDATE ' + table + ' SET ' + field + '=2')
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute('UPDATE PROJECT_COMPONENTS SET project_id=999')
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute('UPDATE PROJECT_COMPONENT_MATCHES SET part_id=999')

    def test_delete_project_cascades_and_preserves_stock(self):
        """Delete project requirements and links while retaining catalog stock. @return [None]."""
        self.seed()
        self.conn.execute('DELETE FROM PROJECTS WHERE id=1')
        self.assertEqual(self.conn.execute('SELECT count(*) FROM PROJECT_COMPONENTS').fetchone()[0], 0)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM PROJECT_COMPONENT_MATCHES').fetchone()[0], 0)
        self.assertEqual(self.conn.execute('SELECT count(*) FROM PARTS').fetchone()[0], 1)

    def test_delete_stock_unlinks_but_keeps_component(self):
        """Delete unreserved stock and its match without deleting requirements. @return [None]."""
        self.seed()
        self.conn.execute('PRAGMA foreign_keys=OFF')
        self.scheme.delPart(1)
        self.assertEqual(self.scheme.countProjectComponentMatches(1), 0)
        self.assertEqual(self.conn.execute('SELECT reference FROM PROJECT_COMPONENTS').fetchall(), [('R1',)])

    def test_failed_stock_delete_rolls_back_matches(self):
        """Retain links when a stock deletion trigger aborts. @return [None]."""
        self.seed()
        self.conn.execute("CREATE TRIGGER stop_delete BEFORE DELETE ON PARTS "
                          "BEGIN SELECT RAISE(ABORT, 'blocked'); END;")
        with self.assertRaises(sqlite3.IntegrityError):
            self.scheme.delPart(1)
        self.assertEqual(self.scheme.countProjectComponentMatches(1), 1)

    def test_migrate_v4_preserves_cards_links_uris_and_sequences(self):
        """Upgrade legacy project paths without changing cards, links or sequences. @return [None]."""
        self.make_v4()
        with self.conn:
            self.conn.execute("INSERT INTO TYPES(id, name) VALUES (1, 'R')")
            self.conn.execute('INSERT INTO PARTS(id, type_id) VALUES (1, 1)')
            self.conn.execute("INSERT INTO PROJECTS VALUES (7, 'Имя', 'Описание', 'folder/my board.kicad_pro')")
            self.conn.execute("INSERT INTO PROJECTS VALUES (8, 'Web', NULL, 'https://example.org/a%20b?q=1')")
            self.conn.execute("INSERT INTO PROJECTS VALUES (9, 'Empty', NULL, NULL)")
            self.conn.execute("INSERT INTO PROJECTS VALUES (100, 'Deleted', NULL, NULL)")
            self.conn.execute('DELETE FROM PROJECTS WHERE id=100')
            self.conn.execute('INSERT INTO EL_BY_PROJECT(project_id, part_id, quantity) VALUES (7, 1, 2)')
            self.conn.execute('CREATE INDEX custom_project_name ON PROJECTS(name)')
        self.scheme.migrate()
        self.assertEqual(self.conn.execute('SELECT id, name, descr, source_uri FROM PROJECTS WHERE id=7').fetchone(),
                         (7, 'Имя', 'Описание', (self.path.parent / 'folder/my board.kicad_pro').as_uri()))
        self.assertEqual(self.conn.execute('SELECT source_uri FROM PROJECTS WHERE id=8').fetchone()[0],
                         'https://example.org/a%20b?q=1')
        self.assertIsNone(self.conn.execute('SELECT source_uri FROM PROJECTS WHERE id=9').fetchone()[0])
        self.assertEqual(self.conn.execute('SELECT project_id, part_id, quantity FROM EL_BY_PROJECT').fetchall(), [(7, 1, 2)])
        self.assertEqual(self.conn.execute('PRAGMA foreign_keys').fetchone()[0], 1)
        before = list(self.conn.iterdump())
        db._migrate_to_5(self.scheme)
        self.scheme.migrate()
        self.assertEqual(list(self.conn.iterdump()), before)
        self.assertGreater(self.conn.execute("INSERT INTO PROJECTS(name) VALUES ('New')").lastrowid, 100)
        self.assertNotIn('schematic_path', self.columns('PROJECTS'))

    def test_failed_migration_is_atomic_and_retryable(self):
        """Inject migration SQL failure, verify rollback and retry successfully. @return [None]."""
        self.make_v4()
        with self.conn:
            self.conn.execute("INSERT INTO PROJECTS VALUES (1, 'Old', NULL, '/tmp/board.sch')")
        before = list(self.conn.iterdump())
        with mock.patch.object(db, 'PROJECT_IMPORT_SCHEMA_SQL', db.PROJECT_IMPORT_SCHEMA_SQL + ('INVALID SQL;',)):
            with self.assertRaises(sqlite3.OperationalError):
                self.scheme.migrate()
        self.assertEqual(self.scheme.getDBVersion(), 4)
        self.assertEqual(list(self.conn.iterdump()), before)
        self.assertEqual(self.conn.execute('PRAGMA foreign_keys').fetchone()[0], 1)
        self.scheme.migrate()
        self.assertEqual(self.scheme.getDBVersion(), db.DB_VERSION)


if __name__ == '__main__':
    unittest.main()
