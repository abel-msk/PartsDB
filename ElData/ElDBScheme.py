from PyQt6.QtCore import QT_TRANSLATE_NOOP
from ElPartsPluginApi.constants import PLUGIN_TYPES
from .ElDBConnect import DBError, DBSyntax, SQLiteConnector

import logging
import json
from contextlib import contextmanager
from datetime import datetime, timezone
import re
import sys
import os
import bisect
import urllib.parse
from pathlib import Path

import ElCommon

# from numpy import *

DB_FACTORY = None


class PartInProjectsError(RuntimeError):
    """Deleting a part referenced by a project is not allowed."""


logger = ElCommon.setLogger(__name__)
# logger = logging.getLogger(__name__)
# logger.setLevel(level=logging.DEBUG)
# handler = logging.StreamHandler(stream=sys.stderr)
# # handler.setFormatter(Formatter(fmt='[%(levelname)s] %(name)s: %(message)s'))
# handler.setFormatter(logging.Formatter(fmt='[%(levelname)s] %(module)s/%(funcName)s: %(message)s'))
# logger.addHandler(handler)

F_ALIGN_LEFT = "LEFT"
F_ALIGN_RIGHT = "RIGHT"
F_ALIGN_CENTER = "CENTER"

PART_TBL_COLUMN_TYPES = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "type_id": "INTEGER NOT NULL",
    "part_num": "TEXT",
    "device_code": "TEXT", # Обозначение на чипе
    "value": "REAL",  # Номинал
    "units": "TEXT",  # Eдиницы измерения
    "reduced_val": "REAL",  # Приведенное к единой размерности значнеие
    "reduced_val_units": "TEXT",  # Единицы измерения для приведенного к единой размерности значнеия
    "max_current": "TEXT",  # Максимально допустимый ток
    "max_voltage": "TEXT",  # Максимально допустимое напряжение
    "max_desumption": "TEXT",  # Рассеиваемая мощьность
    "description": "TEXT",  # Описание
    "package": "TEXT",      # Корпус
    "present": "BOOLEAN",   # В наличии
    "quantity": "INTEGER",  # Количество
    "price": "REAL",        # Цена за единицу
    "currency": "TEXT",      # Валюта
    "shop": "TEXT",  # URL Магазина
    "local_location": "TEXT",  # Где лежит у меня
    "icon": "TEXT",  # Иконка
    "created_at": "TEXT",
    "modified_at": "TEXT"
}

ELEMENT_FIELDS_DISPLAY = {
    "id": QT_TRANSLATE_NOOP("PartsDB", 'id'),
    "type_id": QT_TRANSLATE_NOOP("PartsDB", 'type_id'),
    "part_num": QT_TRANSLATE_NOOP("PartsDB", 'PartNum'),
    "device_code": QT_TRANSLATE_NOOP("PartsDB", 'Code'),
    "value": QT_TRANSLATE_NOOP("PartsDB", 'Nominal'),
    "units": QT_TRANSLATE_NOOP("PartsDB", 'Unit'),
    "reduced_val": QT_TRANSLATE_NOOP("PartsDB", 'Reduced Value'),
    "reduced_val_units": QT_TRANSLATE_NOOP("PartsDB", 'Reduced Unit'),
    "chip_code": QT_TRANSLATE_NOOP("PartsDB", 'Chip code'),
    "max_current": QT_TRANSLATE_NOOP("PartsDB", 'Current'),
    "max_voltage": QT_TRANSLATE_NOOP("PartsDB", 'Voltage'),
    "max_desumption": QT_TRANSLATE_NOOP("PartsDB", 'Dissipation'),
    "description": QT_TRANSLATE_NOOP("PartsDB", 'Description'),
    "package": QT_TRANSLATE_NOOP("PartsDB", 'Package'),
    "present": QT_TRANSLATE_NOOP("PartsDB", 'Is Present'),
    "quantity": QT_TRANSLATE_NOOP("PartsDB", 'Quantity'),
    "price": QT_TRANSLATE_NOOP("PartsDB", 'Price'),
    "currency": QT_TRANSLATE_NOOP("PartsDB", 'Currency'),
    "shop": QT_TRANSLATE_NOOP("PartsDB", 'Shop link'),
    "local_location": QT_TRANSLATE_NOOP("PartsDB", 'Location'),
    "icon": QT_TRANSLATE_NOOP("PartsDB", 'Icon Link'),
    "created_at": QT_TRANSLATE_NOOP("PartsDB", "Created at"),
    "modified_at": QT_TRANSLATE_NOOP("PartsDB", "Modified at")
}


ELEMENT_FLD_NAMES = list(PART_TBL_COLUMN_TYPES.keys())

ICON_COLUMN_POSITION = 0  # Visual position of the "icon" column in the parts table (0 = leftmost)


def defaultColumnOrder() -> list:
    """Parts table fields (without id, type_id) in their default visual order."""
    fields = [f for f in ELEMENT_FLD_NAMES[2:] if f != "icon"]
    fields.insert(ICON_COLUMN_POSITION, "icon")
    return fields


def defaultHeaderPosition(field_name: str) -> int:
    order = defaultColumnOrder()
    return order.index(field_name) if field_name in order else len(order)

#  DataSheet
#  Image
#  Project

TYPES_TABLE_NAME = "TYPES"
HEADER_TABLE_NAME = "HEADERS"
PARTS_TABLE_NAME = "PARTS"
DATASHEETS_TABLE_NAME = "DATASHEETS"
PROJECTS_TABLE = "PROJECTS"
PROJECT_COMPONENTS_TABLE = "PROJECT_COMPONENTS"
PROJECT_COMPONENT_MATCHES_TABLE = "PROJECT_COMPONENT_MATCHES"
EL_BY_PROJECT_TABLE = "EL_BY_PROJECT"
ENVIRONMENT_TABLE = "ENVIRONMENT"

# Reference designators: https://klc.kicad.org/symbol/s6/s6.1/
# IDs remain stable across new databases and migrations; icon is reserved for later use.
BASIC_TYPE_ROWS = (
    (1, 'Miscellaneous', ''), (2, 'Capacitor', 'C'), (3, 'Resistor', 'R'),
    (4, 'Transistor', 'Q'), (5, 'Diode', 'D'), (6, 'Integrated circuit', 'U'),
    (7, 'Inductor', 'L'), (8, 'Transformer', 'T'), (9, 'Relay', 'K'),
    (10, 'Switch', 'SW'), (11, 'Jack', 'J'), (12, 'Plug', 'P'),
    (13, 'Battery', 'BT'), (14, 'Fuse', 'F'), (15, 'Ferrite bead', 'FB'),
    (16, 'Filter', 'FL'), (17, 'Display', 'DS'), (18, 'Loudspeaker or buzzer', 'LS'),
    (19, 'Motor', 'M'), (20, 'Microphone', 'MK'), (21, 'Antenna', 'AE'),
    (22, 'Jumper', 'JP'), (23, 'Resistor network', 'RN'), (24, 'Thermistor', 'RT'),
    (25, 'Varistor', 'RV'), (26, 'Thermocouple', 'TC'), (27, 'Test point', 'TP'),
    (28, 'Crystal or oscillator', 'Y'), (29, 'Zener diode', 'Z'),
    (30, 'Sub-assembly or module', 'A'), (31, 'Hardware', 'H'),
    (32, 'Fiducial', 'FD'), (33, 'Thermal jumper', 'TJ'),
)
BASIC_TYPES_TABLE_SQL = (
    "CREATE TABLE IF NOT EXISTS BASIC_TYPES (id INTEGER PRIMARY KEY, "
    "name TEXT NOT NULL UNIQUE, designator TEXT NOT NULL, icon TEXT);")
SI_UNITS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS SI_UNITS (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    name_ru TEXT NOT NULL,
    marker TEXT NOT NULL,
    marker_ru TEXT NOT NULL,
    multiply REAL NOT NULL CHECK(multiply > 0)
);
"""


def _createPluginApplications(conn):
    """Add missing plugin application fields without committing.

    @param conn [SQLiteConnector] Connected new or migrating database; caller owns the transaction.
    @return [None] No value is returned."""
    columns = {row[1] for row in conn.table_info('PLUGINS')}
    for field in ('app_path', 'app_params'):
        if field not in columns:
            conn.execute('ALTER TABLE PLUGINS ADD COLUMN ' + field + " TEXT NOT NULL DEFAULT ''")


def _createSiUnits(conn):
    """Create and seed the SI reference table only when it does not exist.

    Existing reference data is retained unchanged, including user edits and deleted units.

    @param conn [SQLiteConnector] Connected database; caller owns the transaction.
    @return [None] No value is returned."""
    from ElConstants import SI_PREFIXES, SI_BASE_UNITS
    if conn.table_definition('SI_UNITS') is not None:
        return
    conn.execute(SI_UNITS_TABLE_SQL)
    rows = []
    for name, name_ru, marker, marker_ru in SI_BASE_UNITS:
        for prefix, prefix_ru, symbol, symbol_ru, factor in SI_PREFIXES:
            english_marker = symbol if name == 'ohm' and factor >= 1e3 else symbol + marker
            russian_marker = symbol_ru if name == 'ohm' and factor >= 1e3 else symbol_ru + marker_ru
            rows.append(((prefix + name).capitalize(), (prefix_ru + name_ru).capitalize(),
                         english_marker, russian_marker, factor))
    conn.executemany('INSERT OR IGNORE INTO SI_UNITS(name,name_ru,marker,marker_ru,multiply) VALUES(?,?,?,?,?)', rows)


def _createUnitLinks(conn):
    """Add nullable references and initialize known unit families without overwriting edits.

    @param conn [SQLiteConnector] Connected database; caller owns the transaction.
    @return [None] Add deferred foreign keys and seed links only when their column is new.
    """
    from ElConstants import SI_BASE_UNITS, SI_PREFIXES, BASIC_TYPE_SI_UNITS
    for table in ('SI_UNITS', 'BASIC_TYPES'):
        if 'base_unit_id' in {row[1] for row in conn.table_info(table)}:
            continue
        conn.execute('ALTER TABLE ' + table + ' ADD COLUMN base_unit_id INTEGER '
                     'REFERENCES SI_UNITS(id) DEFERRABLE INITIALLY DEFERRED')
        bases = dict(conn.execute('SELECT name,id FROM SI_UNITS WHERE multiply=1'))
        if table == 'SI_UNITS':
            for name, *_ in SI_BASE_UNITS:
                base_id = bases.get(name.capitalize())
                if base_id is not None:
                    for prefix, _, _, _, factor in SI_PREFIXES:
                        if factor != 1:
                            conn.execute('UPDATE SI_UNITS SET base_unit_id=? WHERE name=? AND multiply=?',
                                         (base_id, (prefix + name).capitalize(), factor))
        else:
            for type_id, name in BASIC_TYPE_SI_UNITS.items():
                if name in bases:
                    conn.execute('UPDATE BASIC_TYPES SET base_unit_id=? WHERE id=?', (bases[name], type_id))


def _createBasicTypeAliases(conn):
    """Add an optional deferred reference to the canonical basic type.

    @param conn [SQLiteConnector] Connected database; caller owns the transaction.
    @return [None] Preserve existing rows and alias assignments.
    """
    if 'alias_of_id' not in {row[1] for row in conn.table_info('BASIC_TYPES')}:
        conn.execute('ALTER TABLE BASIC_TYPES ADD COLUMN alias_of_id INTEGER '
                     'REFERENCES BASIC_TYPES(id) DEFERRABLE INITIALLY DEFERRED '
                     'CHECK(alias_of_id IS NULL OR alias_of_id != id)')


SI_UNIT_ALIASES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS SI_UNIT_ALIASES (
    unit_id INTEGER NOT NULL REFERENCES SI_UNITS(id) ON DELETE CASCADE,
    marker TEXT NOT NULL CHECK(length(trim(marker)) > 0),
    PRIMARY KEY(unit_id, marker)
);
"""


def _createSiUnitAliases(conn):
    """Create editable unit spellings once without restoring user-deleted aliases later.

    @param conn [SQLiteConnector] Connected new or migrating database; caller owns the transaction.
    @return [None] Create the alias relation and seed full resistance spellings for existing units.
    """
    from ElConstants import SI_OHM_UNIT_NAMES, SI_OHM_ALIAS_SUFFIXES
    if conn.table_definition('SI_UNIT_ALIASES') is not None:
        return
    conn.execute(SI_UNIT_ALIASES_TABLE_SQL)
    units = conn.select_all('SELECT id,name,marker,marker_ru,base_unit_id FROM SI_UNITS ORDER BY id;')
    by_id = {row[0]: row for row in units}
    aliases = set()
    for unit_id, name, marker, marker_ru, base_id in units:
        base = by_id.get(base_id or unit_id)
        if base is None or base[1].casefold() not in SI_OHM_UNIT_NAMES:
            continue
        if base_id is None:
            aliases.update((unit_id, suffix) for suffix in SI_OHM_ALIAS_SUFFIXES
                           if suffix not in (marker, marker_ru))
            continue
        for spelling in (marker, marker_ru):
            prefix = spelling
            for base_marker in (base[2], base[3]):
                if base_marker and prefix.endswith(base_marker):
                    prefix = prefix[:-len(base_marker)]
                    break
            aliases.update((unit_id, prefix + suffix) for suffix in SI_OHM_ALIAS_SUFFIXES
                           if prefix + suffix not in (marker, marker_ru))
    conn.executemany('INSERT INTO SI_UNIT_ALIASES(unit_id,marker) VALUES (?,?)', sorted(aliases))


PROJECT_COLUMN_WIDTHS_SQL = (
    "CREATE TABLE IF NOT EXISTS PROJECT_COLUMN_WIDTHS ("
    "table_name TEXT NOT NULL, field_name TEXT NOT NULL, width INTEGER NOT NULL CHECK(width > 0), "
    "PRIMARY KEY(table_name, field_name));")
BASIC_TYPE_ALIASES = {
    'конденсатор': 2, 'конденсаторы': 2, 'резистор': 3, 'резисторы': 3,
    'транзистор': 4, 'транзистр': 4, 'транзисторы': 4, 'диод': 5, 'диоды': 5,
    'микросхемы': 6, 'чипы': 6, 'дроссель': 7, 'индуктивности': 7,
    'трансформатор': 8, 'трансформаторы': 8, 'реле': 9,
    'разъем': 11, 'разъём': 11, 'коннекторы': 11, 'разъемы': 11,
    'предохранители': 14, 'варистор': 25, 'варисторы': 25,
    'стабилитрон': 29, 'стабилитроны': 29,
}


TYPES_TABLE_SQL = "CREATE TABLE IF NOT EXISTS " + TYPES_TABLE_NAME + " (" \
                                                                     "id INTEGER PRIMARY KEY AUTOINCREMENT," \
                                                                     "name TEXT NOT NULL," \
                                                                     "path TEXT," \
                                                                     "parent_id INTEGER DEFAULT 0," \
                                                                     "icon TEXT," \
                                                                     "basic_type_id INTEGER NOT NULL DEFAULT 1 REFERENCES BASIC_TYPES(id)" \
                                                                     ");"

HEADER_FIELDS = {
    "id": "INTEGER PRIMARY KEY AUTOINCREMENT",
    "type_id": "INTEGER NOT NULL",
    "field_name": "TEXT NOT NULL",
    "label": "TEXT",
    "align": "TEXT",
    "hidden": "BOOLEAN",
    "sort": "BOOLEAN",
    "display": "TEXT",
    "width": "INTEGER",
    "position": "INTEGER",  # Visual column position in the parts table
    "is_key": "BOOLEAN",  # NULL resolves the basic-type default; 0/1 is an explicit setting
    "auto_si": "BOOLEAN"
}

HEADER_FLD_NAMES = list(HEADER_FIELDS.keys())

HEADER_TABLE_SQL = "CREATE TABLE IF NOT EXISTS " + HEADER_TABLE_NAME + " ("  + \
    ", ".join(list(map(lambda n: n + " " + HEADER_FIELDS[n], HEADER_FIELDS.keys()))) + \
    ", CONSTRAINT fk_header_types FOREIGN KEY(type_id) REFERENCES " + TYPES_TABLE_NAME + "(id) ON DELETE CASCADE"\
    " );"


# "id INTEGER PRIMARY KEY AUTOINCREMENT," \
# "type_id INTEGER NOT NULL," \
# "field_name TEXT NOT NULL," \
# "label TEXT," \
# "align TEXT," \
# "hidden BOOLEAN," \
# "sort BOOLEAN," \
# "display TEXT" \


def GET_PARTS_TABLE_SQL():
    PARTS_TABLE_SQL = "CREATE TABLE IF NOT EXISTS " + PARTS_TABLE_NAME + " ( "
    for fname in PART_TBL_COLUMN_TYPES:
        PARTS_TABLE_SQL += fname + " " + PART_TBL_COLUMN_TYPES[fname] + ","
    # PARTS_TABLE_SQL = PARTS_TABLE_SQL[:-1]

    PARTS_TABLE_SQL += " CONSTRAINT fk_types FOREIGN KEY(type_id) REFERENCES "
    PARTS_TABLE_SQL +=  TYPES_TABLE_NAME + "(id) ON DELETE CASCADE"
    PARTS_TABLE_SQL += ");"
    return PARTS_TABLE_SQL


def get_parts_fld_str() -> str:
    fields_str = ""
    for key in PART_TBL_COLUMN_TYPES.keys():
        fields_str += key + ","
    return fields_str[:-1]


DATASHEETS_TABLE_SQL = "CREATE TABLE IF NOT EXISTS " + DATASHEETS_TABLE_NAME + " (" \
                  "id INTEGER PRIMARY KEY AUTOINCREMENT, " \
                  "part_id INTEGER NOT NULL, " \
                  "type INTEGER default 1, " \
                  "uri TEXT, " \
                  "CONSTRAINT fk_part_ds FOREIGN KEY(part_id) REFERENCES " \
                   + PARTS_TABLE_NAME + "(id) ON DELETE CASCADE" \
                   ");"


DOC_TYPE_URL = 1
DOC_TYPE_PDF = 2
DOC_TYPE_JPG = 3
DOC_TYPE_PNG = 4
DOC_TYPE_TEXT = 5
DOC_TYPE_DEFAULT = 6

# Plugin metadata is local to this database; environment paths remain in plugins.json.
_PLUGIN_TYPE_SQL = ', '.join(repr(value) for value in sorted(PLUGIN_TYPES))
PLUGINS_TABLE_SQL = f"""
CREATE TABLE IF NOT EXISTS PLUGINS (
    id TEXT PRIMARY KEY NOT NULL,
    plugin_type TEXT NOT NULL CHECK (plugin_type IN ({_PLUGIN_TYPE_SQL})),
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    api_version INTEGER NOT NULL,
    system_id TEXT NOT NULL,
    system_name TEXT NOT NULL,
    description TEXT NOT NULL,
    author TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    manifest_json TEXT NOT NULL
);
"""


PROJECTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS PROJECTS (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT,
    descr TEXT,
    plugin_id TEXT,
    external_id TEXT,
    source_uri TEXT,
    last_imported_at TEXT,
    needs_reload INTEGER NOT NULL DEFAULT 1 CHECK (needs_reload IN (0, 1)),
    properties_json TEXT NOT NULL DEFAULT '{}'
);
"""

PROJECT_COMPONENTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS PROJECT_COMPONENTS (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES PROJECTS(id) ON DELETE CASCADE,
    external_id TEXT NOT NULL,
    reference TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'unknown',
    value_raw TEXT NOT NULL DEFAULT '',
    nominal_value TEXT,
    nominal_unit TEXT,
    model TEXT,
    symbol_id TEXT,
    footprint TEXT,
    description TEXT,
    quantity INTEGER NOT NULL DEFAULT 1 CHECK (quantity > 0),
    on_board INTEGER NOT NULL DEFAULT 1 CHECK (on_board IN (0, 1)),
    dnp INTEGER NOT NULL DEFAULT 0 CHECK (dnp IN (0, 1)),
    ignored INTEGER NOT NULL DEFAULT 0 CHECK (ignored IN (0, 1)),
    properties_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (project_id, external_id)
);
"""

PROJECT_COMPONENT_MATCHES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS PROJECT_COMPONENT_MATCHES (
    component_id INTEGER PRIMARY KEY REFERENCES PROJECT_COMPONENTS(id) ON DELETE CASCADE,
    part_id INTEGER NOT NULL REFERENCES PARTS(id) ON DELETE CASCADE,
    needs_review INTEGER NOT NULL DEFAULT 0 CHECK (needs_review IN (0, 1)),
    matched_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
"""

PROJECT_IMPORT_SCHEMA_SQL = (
    PROJECT_COMPONENTS_TABLE_SQL,
    PROJECT_COMPONENT_MATCHES_TABLE_SQL,
    "CREATE INDEX IF NOT EXISTS idx_project_component_matches_part ON PROJECT_COMPONENT_MATCHES(part_id);",
)


def _createProjectImportTables(conn):
    """Initialize imported requirements and their catalog links.

    @param conn [SQLiteConnector] Active connection; caller controls commits.
    @return [None] Create missing tables and indexes without replacing existing rows.
    """
    for sql in PROJECT_IMPORT_SCHEMA_SQL:
        conn.execute(sql)

PROJECT_RESERVATIONS_TABLE_SQL = """CREATE TABLE IF NOT EXISTS PROJECT_RESERVATIONS (
    project_id INTEGER NOT NULL REFERENCES PROJECTS(id) ON DELETE CASCADE,
    component_id INTEGER PRIMARY KEY REFERENCES PROJECT_COMPONENTS(id) ON DELETE CASCADE,
    part_id INTEGER REFERENCES PARTS(id) ON DELETE RESTRICT,
    quantity INTEGER NOT NULL CHECK(quantity>0),
    purchase_quantity INTEGER NOT NULL DEFAULT 0 CHECK(purchase_quantity>=0 AND purchase_quantity<=quantity),
    value_raw TEXT NOT NULL, footprint TEXT, properties_json TEXT NOT NULL,
    model TEXT, description TEXT, nominal_value TEXT, nominal_unit TEXT)"""


def _createReservationTables(conn):
    """Create unified demand storage or merge the former purchase table without recalculation.

    @param conn [SQLiteConnector] Connected schema; caller owns the transaction.
    @return [None] Retain full demand, shortage snapshots and imported component metadata.
    """
    if 'reserved' not in {row[1] for row in conn.table_info('PROJECTS')}:
        conn.execute('ALTER TABLE PROJECTS ADD COLUMN reserved INTEGER NOT NULL DEFAULT 0 CHECK(reserved IN (0,1))')
    legacy = conn.table_definition('PROJECT_PURCHASES') is not None
    if legacy:
        logger.debug('Merging legacy project purchases into reservations')
        conn.execute(PROJECT_RESERVATIONS_TABLE_SQL.replace('PROJECT_RESERVATIONS (', 'PROJECT_RESERVATIONS_NEW ('))
        conn.execute("""INSERT INTO PROJECT_RESERVATIONS_NEW
            (project_id,component_id,part_id,quantity,purchase_quantity,value_raw,footprint,
             properties_json,model,description,nominal_value,nominal_unit)
            SELECT r.project_id,r.component_id,r.part_id,r.quantity,COALESCE(u.quantity,0),
                COALESCE(u.value_raw,c.value_raw),COALESCE(u.footprint,c.footprint),
                COALESCE(u.properties_json,c.properties_json),COALESCE(u.model,c.model),
                COALESCE(u.description,c.description),COALESCE(u.nominal_value,c.nominal_value),
                COALESCE(u.nominal_unit,c.nominal_unit)
            FROM PROJECT_RESERVATIONS r JOIN PROJECT_COMPONENTS c ON c.id=r.component_id
            LEFT JOIN PROJECT_PURCHASES u ON u.component_id=r.component_id
            UNION ALL
            SELECT u.project_id,u.component_id,u.part_id,u.quantity,u.quantity,u.value_raw,u.footprint,
                u.properties_json,u.model,u.description,u.nominal_value,u.nominal_unit
            FROM PROJECT_PURCHASES u
            WHERE NOT EXISTS(SELECT 1 FROM PROJECT_RESERVATIONS r WHERE r.component_id=u.component_id)""")
        expected = conn.execute('SELECT COUNT(*) FROM (SELECT component_id FROM PROJECT_RESERVATIONS '
                                'UNION SELECT component_id FROM PROJECT_PURCHASES)').fetchone()[0]
        copied = conn.execute('SELECT COUNT(*) FROM PROJECT_RESERVATIONS_NEW').fetchone()[0]
        if copied != expected:
            raise RuntimeError('Cannot consolidate reservations with missing project components')
        logger.debug('Copied unified reservation snapshots: rows=%s', copied)
        conn.execute('DROP TABLE PROJECT_PURCHASES')
        conn.execute('DROP TABLE PROJECT_RESERVATIONS')
        conn.execute('ALTER TABLE PROJECT_RESERVATIONS_NEW RENAME TO PROJECT_RESERVATIONS')
        logger.debug('Legacy purchase table removed; unified reservation snapshots retained')
    else:
        conn.execute(PROJECT_RESERVATIONS_TABLE_SQL)
    conn.execute('CREATE INDEX IF NOT EXISTS idx_reservations_part ON PROJECT_RESERVATIONS(part_id)')


def _ensureProjectClosedColumn(conn):
    """Add the lifecycle flag if absent. @param conn [SQLiteConnector] Caller owns the transaction."""
    if 'closed' not in {row[1] for row in conn.table_info('PROJECTS')}:
        conn.execute('ALTER TABLE PROJECTS ADD COLUMN closed INTEGER NOT NULL DEFAULT 0 CHECK(closed IN (0,1))')


EL_BY_PROJECT_TABLE_SQL = "CREATE TABLE IF NOT EXISTS " + EL_BY_PROJECT_TABLE + " (" \
                "id INTEGER PRIMARY KEY AUTOINCREMENT," \
                "project_id INTEGER, " \
                "part_id INTEGER, " \
                "quantity INTEGER" \
                ");"

ENVIRONMENT_TABLE_SQL = "CREATE TABLE IF NOT EXISTS " + ENVIRONMENT_TABLE + " (" \
                "id INTEGER PRIMARY KEY AUTOINCREMENT," \
                "name TEXT, " \
                "value TEXT" \
                ");"

MARKETS_TABLE_SQL = """CREATE TABLE IF NOT EXISTS markets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
    url TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    type TEXT NOT NULL DEFAULT 'shop',
    order_url TEXT NOT NULL DEFAULT '',
    plugin_id TEXT
);"""

ORDERS_TABLE_SQL = """CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    market_id INTEGER REFERENCES markets(id) ON DELETE SET NULL,
    market_name TEXT NOT NULL,
    order_number TEXT NOT NULL CHECK(length(trim(order_number)) > 0),
    status TEXT NOT NULL DEFAULT 'in_progress',
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    part_id INTEGER REFERENCES PARTS(id) ON DELETE SET NULL,
    part_data TEXT NOT NULL DEFAULT '{}',
    quantity INTEGER NOT NULL DEFAULT 1 CHECK(typeof(quantity)='integer' AND quantity>0),
    tracking_number TEXT NOT NULL DEFAULT '',
    delivery_market_id INTEGER REFERENCES markets(id) ON DELETE SET NULL,
    tracking_plugin_id TEXT,
    delivery_id TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT ''
);"""

# Current DB structure version, stored in ENVIRONMENT under ENV_DB_VERSION.
# On every scheme change: bump DB_VERSION and add a step for the new number to MIGRATIONS
# (see the end of this class section). Steps run one by one from the DB's version up to DB_VERSION.
DB_VERSION = 27
BASE_DB_VERSION = 1  # Version of a DB that has no ENV_DB_VERSION row (made before versioning)

ENV_DB_VERSION = "db_version"
ENV_ICONS_PATH = "icons_path"  # Folder with part icons, relative to the data folder (or absolute)
DEFAULT_ICONS_DIR = "icons"

# Rows every DB must have in ENVIRONMENT, with their default values
ENVIRONMENT_DEFAULTS = {
    ENV_DB_VERSION: str(DB_VERSION),
    ENV_ICONS_PATH: DEFAULT_ICONS_DIR,
}


COMPONENT_FIELDS = ('external_id', 'reference', 'kind', 'value_raw', 'nominal_value',
                    'nominal_unit', 'model', 'symbol_id', 'footprint', 'description',
                    'quantity', 'on_board', 'dnp', 'properties_json')
REQUIREMENTS = ('kind', 'value_raw', 'nominal_value', 'nominal_unit', 'model',
                'footprint', 'description')
PLUGIN_COLUMNS = ('id', 'plugin_type', 'name', 'version', 'api_version', 'system_id',
                  'system_name', 'description', 'author', 'enabled', 'manifest_json')


class DBScheme:
    """Own domain SQL and migrations through the active SQLite connector.

    @attr db [SQLiteConnector] Connected database driver; all domain queries are executed here.
    @attr Types [Types, None] Optional cached section tree."""
    def __init__(self, db_file: str):
        """Prepare a disconnected domain schema and empty section cache.

        @param db_file [str] SQLite database path.
        @return [None] Initialize connector ownership."""
        self.db: SQLiteConnector = SQLiteConnector(db_file)
        self.Types = None

    # def createDB(self):
    #     self.db.connect()

    def connect(self):
        """Open the schema connector if necessary.

        @return [None] Establish the database connection."""
        self.db.connect()

    def createTables(self):
        """Create and seed the current schema on the active connection.

        @return [None] Commit the initialized tables and reference data.
        """
        if self.db.isConnect():
            # Create reference data before sections.
            self.db.exec(BASIC_TYPES_TABLE_SQL)
            self.db.executemany("INSERT OR IGNORE INTO BASIC_TYPES(id,name,designator) VALUES(?,?,?)", BASIC_TYPE_ROWS)
            self.db.exec(PROJECT_COLUMN_WIDTHS_SQL)
            self.db.exec(TYPES_TABLE_SQL)
            self.db.exec(HEADER_TABLE_SQL)
            self.db.exec(GET_PARTS_TABLE_SQL())
            self.db.exec(DATASHEETS_TABLE_SQL)
            self.db.exec(MARKETS_TABLE_SQL)
            self.db.exec(ORDERS_TABLE_SQL)
            self.db.exec(PLUGINS_TABLE_SQL)
            _createPluginApplications(self.db)
            if self.db.table_definition('SI_UNITS') is None:
                _createSiUnits(self.db)
            _createUnitLinks(self.db)
            _createBasicTypeAliases(self.db)
            _createSiUnitAliases(self.db)
            self.db.exec(PROJECTS_TABLE_SQL)
            _createProjectImportTables(self.db)
            _createReservationTables(self.db)
            _ensureProjectClosedColumn(self.db)
            self.db.exec(EL_BY_PROJECT_TABLE_SQL)
            self.db.exec(ENVIRONMENT_TABLE_SQL)
            self.db.commit()
            self.ensureEnvironment()

    def getEnvironment(self, name: str):
        """Value of an ENVIRONMENT row, or None if the row is missing."""
        curr = self.db.select_params("SELECT value FROM " + ENVIRONMENT_TABLE + " WHERE name = ?;", (name,))
        row = curr.fetchone()
        curr.close()
        return None if row is None else row[0]

    def setEnvironment(self, name: str, value):
        """Create or update an ENVIRONMENT row."""
        if self.getEnvironment(name) is None:
            self.db.exec_insert("INSERT INTO " + ENVIRONMENT_TABLE + " (name, value) VALUES (?, ?);",
                                (name, str(value)))
        else:
            self.db.exec_insert("UPDATE " + ENVIRONMENT_TABLE + " SET value = ? WHERE name = ?;",
                                (str(value), name))

    def ensureEnvironment(self):
        """Add missing ENVIRONMENT rows with their default values. Existing rows are kept."""
        for name, value in ENVIRONMENT_DEFAULTS.items():
            if self.getEnvironment(name) is None:
                logger.info("Add ENVIRONMENT.%s = '%s'", name, value)
                self.db.exec_insert("INSERT INTO " + ENVIRONMENT_TABLE + " (name, value) VALUES (?, ?);",
                                    (name, value))

    def getDBVersion(self) -> int:
        """Scheme version stored in the DB; BASE_DB_VERSION if it was never recorded."""
        value = self.getEnvironment(ENV_DB_VERSION)
        try:
            return int(value)
        except (TypeError, ValueError):
            if value not in (None, ""):
                logger.warning("Bad ENVIRONMENT.%s = '%s', treat as %s", ENV_DB_VERSION, value, BASE_DB_VERSION)
            return BASE_DB_VERSION

    def migrate(self):
        """Upgrade an existing DB to DB_VERSION, one MIGRATIONS step per version, in order.

        The version is saved after every step, so if a step fails the DB stays at the last
        completed version and the next open continues from there.
        """
        if not self.db.isConnect():
            return
        self.db.exec(ENVIRONMENT_TABLE_SQL)
        version = self.getDBVersion()

        if version > DB_VERSION:
            logger.warning("DB version %s is newer than this program supports (%s). No upgrade.",
                           version, DB_VERSION)
            return

        for target in range(version + 1, DB_VERSION + 1):
            step = MIGRATIONS.get(target)
            if step is None:
                raise RuntimeError("No migration step to DB version {}".format(target))
            logger.info("Migrate DB: version %s -> %s", target - 1, target)
            step(self)
            self.db.commit()
            self.setEnvironment(ENV_DB_VERSION, target)

        # Compatibility with databases that already ran the earlier 12 -> 13 definition.
        if self.db.table_definition('PROJECT_PURCHASES') is not None:
            try:
                with self.db.transaction(require_idle=True, immediate=True):
                    _createReservationTables(self.db)
            except Exception:
                logger.exception('Could not consolidate legacy reservation storage')
                raise
        self.ensureEnvironment()

    def loadTypes(self, parent_id: int = 0):
        if self.db.isConnect():
            curr = self.db.select(
                "SELECT id,name,path,parent_id,basic_type_id FROM " + TYPES_TABLE_NAME + " WHERE parent_id = '" + str(parent_id) + "' ORDER BY name;")
            res = curr.fetchall()
            curr.close()
            return res

    # def getType(self, type_id):
    #     """
    #     Return tyepe record
    #     :param type_id:
    #     :return: list of fields (id,name,path,parent_id)
    #     """
    #     if self.db.isConnect():
    #         curr = self.db.select(
    #             "SELECT id,name,path,parent_id FROM " + TYPES_TABLE_NAME + " WHERE id = '" + str(type_id) + "';")
    #         row = curr.fetchone()
    #         curr.close()
    #         if row is None:
    #             er_str = "Type with ID={} not found".format(type_id)
    #             logger.error(er_str)
    #             raise ValueError(er_str)
    #         return row[0], row[1], row[2], row[3]

    def loadHeaders(self, type_id: int):
        """Read explicitly configured section headers.

        @param type_id [int] Catalog section ID.
        @return [list[tuple], None] Rows in HEADER_FLD_NAMES order, or None when disconnected.
        """
        if self.db.isConnect():
            sql = "SELECT " + ", ".join(HEADER_FIELDS.keys()) + "  FROM " + HEADER_TABLE_NAME
            sql += " WHERE type_id = '" + str(type_id) + "' ORDER BY field_name;"
            curr = self.db.select(sql)
            return curr.fetchall()
        return None

    def loadDocuments(self, partId):
        sql = "SELECT  id, part_id, type, uri "
        sql += " FROM " + DATASHEETS_TABLE_NAME + " WHERE part_id = '" + str(partId) + "'"
        sql += ";"
        curr = self.db.select(sql)
        return curr.fetchall()

    def addType(self, type):
        values = [type.name, type.path, type.parent_id, type.basic_type_id]

        sql = "INSERT INTO " + TYPES_TABLE_NAME + \
              " ( name,path,parent_id,basic_type_id ) " \
              "VALUES (?, ?, ?, ?);"
        # logger.debug("SQL > "+sql)
        type.recId = self.db.exec_insert(sql, values)
        self.db.commit()
        return type

    def updateType(self, type_id, name, path=""):
        values = []
        if type_id is None or name == "":
            raise ValueError("Cannot rename, new name cannot be empty.")

        sql = "UPDATE " + TYPES_TABLE_NAME + " SET "
        sql += " name=?"
        values.append(name)
        if path != "":
            sql += ", path=?"
            values.append(path)
        sql += " WHERE id=" + str(type_id) + ";"
        recId = self.db.exec_insert(sql, values)
        self.db.commit()
        return recId

    def loadBasicTypes(self):
        """Read basic type names and designators in stable ID order.

        @return [list[tuple]] Rows: id, name, designator, icon."""
        return self.db.select_all("SELECT id,name,designator,icon FROM BASIC_TYPES ORDER BY id;")

    def loadUnitBasicTypes(self):
        """Read basic types with optional SI references for the reference editor.

        @return [list[tuple]] Rows: id, name, designator, icon, base_unit_id, alias_of_id.
        """
        return self.db.select_all('SELECT id,name,designator,icon,base_unit_id,alias_of_id FROM BASIC_TYPES ORDER BY id;')

    def getBasicTypeId(self, type_id):
        """Read the basic type associated with a section.

        @param type_id [int] Catalog section ID.
        @return [int] Basic type ID, or Miscellaneous for a missing section."""
        row = self.db.select_params("SELECT basic_type_id FROM TYPES WHERE id=?;", (type_id,)).fetchone()
        return row[0] if row else 1

    def setBasicTypeId(self, type_id, basic_type_id):
        """Assign an existing basic type to one section and persist it.

        @param type_id [int] Catalog section ID.
        @param basic_type_id [int] Existing basic type reference ID.
        @return [None] Commit the section update."""
        self.db.exec_insert("UPDATE TYPES SET basic_type_id=? WHERE id=?;", (basic_type_id, type_id))
        self.db.commit()

    def defaultKeyField(self, type_id):
        """Choose the default matching key for the section basic type.

        @param type_id [int] Catalog section ID.
        @return [str] value for capacitors/resistors, otherwise part_num."""
        return 'value' if self.getBasicTypeId(type_id) in (2, 3) else 'part_num'

    def loadMatchingCatalog(self, basic_type_ids):
        """Read candidate cards from matching basic types and every descendant section.

        @param basic_type_ids [list[int], tuple[int]] Basic type IDs, including configured aliases.
        @return [list[dict]] Cards with raw values, visible key fields and matching metadata; no writes.
        """
        # --- C. По базовым типам выбрать соответствующие разделы и всех потомков. ---
        identifiers = tuple(dict.fromkeys(int(value) for value in basic_type_ids))
        if not identifiers:
            return []
        placeholders = ','.join('?' for _ in identifiers)
        rows = self.db.select_params(
            'WITH RECURSIVE sections(id) AS ('
            'SELECT id FROM TYPES WHERE basic_type_id IN (' + placeholders + ') '
            'UNION SELECT child.id FROM TYPES child JOIN sections parent ON child.parent_id=parent.id) '
            'SELECT ' + ','.join('p.' + field for field in ELEMENT_FLD_NAMES) +
            ' FROM PARTS p JOIN sections s ON p.type_id=s.id ORDER BY p.id;', identifiers).fetchall()

        # --- D. Для выбранных карточек получить эффективные видимые ключевые колонки. ---
        return self._matchingCardRows(rows)

    def loadMatchingPart(self, part_id):
        """Read one stock card with its visible key configuration.

        @param part_id [int] Existing catalog ID; absent IDs produce None.
        @return [dict, None] Raw stock values, ordered key fields and visible matching metadata.
        """
        row = self.db.select_params('SELECT ' + get_parts_fld_str() + ' FROM PARTS WHERE id=?;',
                                    (int(part_id),)).fetchone()
        return self._matchingCardRows([row])[0] if row is not None else None

    def _matchingCardRows(self, rows):
        """Attach inherited key settings without modifying catalog records.

        @param rows [list[tuple]] PARTS rows in ELEMENT_FLD_NAMES order.
        @return [list[dict]] Cards; hidden columns are excluded from keys and unit/package metadata.
        """
        # --- D. Исключить скрытые поля, выбрать ключи и сохранить их порядок. ---
        from ElConstants import MATCHING_KEY_METADATA
        configurations = {}
        cards = []
        for row in rows:
            values = dict(zip(ELEMENT_FLD_NAMES, row))
            section_id = values['type_id']
            if section_id not in configurations:
                headers = Headers(self, section_id)
                visible = [field for field in ELEMENT_FLD_NAMES[2:] if not headers[field]['hidden']]
                keys = tuple(sorted((field for field in visible if headers[field]['is_key']),
                                    key=lambda field: (headers[field]['position'], ELEMENT_FLD_NAMES.index(field))))
                configurations[section_id] = (keys, {field for field in MATCHING_KEY_METADATA if field in visible})
            keys, metadata = configurations[section_id]
            cards.append({'id': values['id'], 'type_id': section_id, 'values': values, 'keys': keys,
                          'units': values['units'] if 'units' in metadata else None,
                          'package': values['package'] if 'package' in metadata else None})
        return cards

    def loadProjectColumnWidths(self, table_name):
        """Read column proportions or fixed widths. @param table_name [str] stable project table identifier."""
        return dict(self.db.select_params(
            "SELECT field_name,width FROM PROJECT_COLUMN_WIDTHS WHERE table_name=?;", (table_name,)).fetchall())

    def saveProjectColumnWidths(self, table_name, widths):
        """Store column layout atomically. @param table_name [str]; widths [dict[str,int]] positive shares or pixels."""
        with self.db.transaction():
            self.db.executemany(
                "INSERT INTO PROJECT_COLUMN_WIDTHS(table_name,field_name,width) VALUES(?,?,?) "
                "ON CONFLICT(table_name,field_name) DO UPDATE SET width=excluded.width",
                [(table_name, field, int(width)) for field, width in widths.items()])

    def getTypeIcon(self, type_id) -> str:
        """TYPES.icon: default icon of the section (Qt resource path), '' if not set."""
        row = self.db.select_params("SELECT icon FROM " + TYPES_TABLE_NAME + " WHERE id = ?;",
                                    (int(type_id),)).fetchone()
        return row[0] if row is not None and row[0] else ""

    def setTypeIcon(self, type_id, icon: str):
        """Set TYPES.icon; empty icon clears it (the section uses the built-in rule)."""
        self.db.exec_insert("UPDATE " + TYPES_TABLE_NAME + " SET icon = ? WHERE id = ?;",
                            (icon if icon else None, int(type_id)))
        self.db.commit()

    def delType(self, recId):
        sql = "DELETE FROM " + TYPES_TABLE_NAME + " WHERE id='" + str(recId) + "';"
        self.db.exec(sql)
        # sql = "DELETE FROM " + TYPES_TABLE_NAME + " WHERE parent_id='" + str(recId) + "';"
        # self.db.exec(sql)
        self.db.commit()

    def loadPart(self, recId: int) -> dict:
        if self.db.isConnect():
            sql = "SELECT " + get_parts_fld_str()
            sql += " FROM " + PARTS_TABLE_NAME + " WHERE id = " + str(recId)
            sql += ";"
            curr = self.db.select(sql)
            return curr.fetchone()
        return None

    def loadPartsByType(self, typeId):
        sql = "SELECT " + get_parts_fld_str()
        sql += " FROM " + PARTS_TABLE_NAME + " WHERE type_id = '" + str(typeId) + "'"
        sql += " ORDER BY part_num;"
        curr = self.db.select(sql)
        return curr.fetchall()

    def addPart(self, type_id: int, els: dict, commit=True) -> int:
        """Insert a catalog card with a UTC creation timestamp.

        @param type_id [int] Destination section ID.
        @param els [dict] Initial catalog field values.
        @param commit [bool] Commit immediately; False joins the caller transaction.
        @return [int] Created card ID.
        """
        els = dict(els)
        els['created_at'] = datetime.now(timezone.utc).isoformat(timespec='microseconds')
        els['modified_at'] = None
        logger.debug('Creating catalog card: type_id=%s', type_id)
        allow_fields = PART_TBL_COLUMN_TYPES.keys()
        f_names = ""
        params = ""
        values = []
        els["type_id"] = type_id

        if "part_num" not in els:
            headers = Headers(self, type_id)
            keys = [field for field in ELEMENT_FLD_NAMES[2:] if headers[field]['is_key']]
            if not keys or any(field not in els or str(els[field]).strip() == '' for field in keys):
                raise RuntimeError("Key field values are required.")
            els['part_num'] = ''

        for key in els.keys():
            try:
                if key in allow_fields:
                    f_names += key + ","
                    params += "?,"
                    values.append(els[key])
            except AttributeError:
                logger.warning("Try to assign undefined parts field %", key)

        #   Remove trail comas
        f_names = f_names[:-1]
        params = params[:-1]

        sql = "INSERT INTO " + PARTS_TABLE_NAME + " ( " + f_names + " )"
        sql += " VALUES (" + params + ");"
        recId = (self.db.exec_insert(sql, values) if commit
                 else self.db.execute(sql, values).lastrowid)
        logger.debug('Catalog card created: part_id=%s type_id=%s', recId, type_id)
        # self.db.commit()
        return recId

    def updatePart(self, els):
        allow_fields = PART_TBL_COLUMN_TYPES.keys()
        assignments = []
        values = []
        for key in els.keys():
            if key not in allow_fields:
                logger.warning("Try to assign undefined parts field %s", key)
            elif key != "id":
                assignments.append(key + " = ?")
                values.append(els[key])

        values.append(els['id'])
        sql = "UPDATE " + PARTS_TABLE_NAME + " SET " + ", ".join(assignments) + " WHERE id = ?;"
        recId = self.db.exec_insert(sql, values)
        self.db.commit()
        return recId

    def ensurePartNotInProjects(self, partId):
        """Reject deletion of legacy project stock or active reservations.

        @param partId [int] Catalog card identity.
        @raise [PartInProjectsError] The stock card is still required by a project.
        """
        row = self.db.execute(
            "SELECT 1 FROM EL_BY_PROJECT WHERE part_id = ? "
            "UNION ALL SELECT 1 FROM PROJECT_RESERVATIONS WHERE part_id = ? LIMIT 1;", (partId, partId)).fetchone()
        if row is not None:
            raise PartInProjectsError(QT_TRANSLATE_NOOP("PartsDB", 'This part is used in projects and cannot be deleted.'))

    def countProjectComponentMatches(self, partId):
        return self.db.execute(
            "SELECT count(*) FROM PROJECT_COMPONENT_MATCHES WHERE part_id = ?;", (partId,)).fetchone()[0]

    def delPart(self, partId):
        # Foreign-key enforcement may be disabled on older databases. Explicitly remove
        # dependent records in one transaction; linked files are never deleted.
        with self.db.transaction():
            if not self.db.in_transaction:
                self.db.begin(immediate=True)
            self.ensurePartNotInProjects(partId)
            self.db.execute("DELETE FROM PROJECT_COMPONENT_MATCHES WHERE part_id = ?;", (partId,))
            self.db.execute("DELETE FROM DATASHEETS WHERE part_id = ?;", (partId,))
            self.db.execute("DELETE FROM PARTS WHERE id = ?;", (partId,))

    def addDocument(self, parentId, type, link ):
        values = []
        values.append(parentId)
        values.append(type)
        values.append(link)

        sql = "INSERT INTO " + DATASHEETS_TABLE_NAME + " ( part_id, type, uri )"
        sql += " VALUES (?, ?, ?);"
        recId = self.db.exec_insert(sql, values)
        self.db.commit()
        return recId

    def addHeader(self, hdr_dict) -> int:
        fname = ""
        vholder = ""
        values = []
        for key in hdr_dict.keys():
            if key != "id":
                fname += key + ","
                vholder += "?,"
                values.append(hdr_dict[key])

        fname = fname[:-1]
        vholder = vholder[:-1]

        sql = "INSERT INTO " + HEADER_TABLE_NAME + "("+fname+") "
        sql += "VALUES ("+vholder+");"

        logger.debug("SQL: %s", sql)
        recId = self.db.exec_insert(sql, values)
        self.db.commit()
        return recId

    def updateHeader(self, hdr_dict:dict):
        sql = ""
        values = []
        for key in hdr_dict.keys():
            try:
                if key != "id":
                    sql += key + " = ?,"
                    values.append(hdr_dict[key])
            except AttributeError:
                logger.warning("Try to assign undefined parts field %", key)

        #   Remove trail comas
        sql = sql[:-1]
        sql = "UPDATE " + HEADER_TABLE_NAME + "  SET " + sql + " WHERE id=" + str(hdr_dict['id']) + ";"
        recId = self.db.exec_insert(sql, values)
        self.db.commit()
        return recId

    def delDocument(self, docId):
        sql = "DELETE FROM " + DATASHEETS_TABLE_NAME + " WHERE id='" + str(docId) + "';"
        self.db.exec(sql)
        self.db.commit()

    def chPartsType(self, partId, newParentId):
        sql = "UPDATE " + PARTS_TABLE_NAME + "  SET type_id  = ? WHERE id=" + str(partId) + ";"
        recId = self.db.exec_insert(sql, [newParentId])
        self.db.commit()
        return partId

    def sectionPaths(self):
        """Build complete section paths using the actual parent hierarchy.

        @return [dict[int, str]] Section IDs mapped to slash-separated names.
        """
        rows = self.db.select('SELECT id, name, parent_id FROM TYPES;').fetchall()
        sections = {row[0]: (row[1], row[2]) for row in rows}
        paths = {}
        for section_id in sections:
            names, seen, current = [], set(), section_id
            while current in sections and current not in seen:
                seen.add(current)
                name, parent = sections[current]
                names.append(name)
                current = parent
            paths[section_id] = '/'.join(reversed(names))
        logger.debug('Loaded catalog section paths: sections=%s', len(paths))
        return paths

    def partSearch(self, searchStr):
        """Search catalog text using one shared, parameterized mechanism.

        @param searchStr [str] Literal substring; blank returns all catalog cards.
        @return [list[tuple]] Stock rows in catalog ID order.
        """
        fields = ('part_num', 'device_code', 'value', 'units', 'description', 'package')
        pattern = '%' + str(searchStr).strip().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
        sql = 'SELECT ' + get_parts_fld_str() + ' FROM PARTS WHERE ' + ' OR '.join(
            "CAST(" + field + " AS TEXT) LIKE ? ESCAPE '!'" for field in fields) + ' ORDER BY id;'
        rows = self.db.select_params(sql, [pattern] * len(fields)).fetchall()
        logger.debug('Catalog search: pattern=%r results=%s', searchStr, len(rows))
        return rows

    def disconnect(self):
        self.db.disconnect()


    @classmethod
    def using(cls, database) -> 'DBScheme':
        """Use an existing scheme or borrow a live connection without reopening the database.

        @param database [DBScheme, sqlite3.Connection] Existing domain schema or connected SQLite handle.
        @return [DBScheme] Existing scheme or a non-owning wrapper; no migration or write is performed.
        """
        if isinstance(database, cls):
            return database
        scheme = cls('')
        scheme.db = SQLiteConnector.from_connection(database)
        return scheme

    def isConnected(self) -> bool:
        """Return whether this scheme has a connection, without running SQL."""
        return self.db.isConnect()

    @contextmanager
    def transaction(self, foreign_keys: bool = False):
        """Yield this scheme; reject pending transactions, commit success or roll back errors.

        foreign_keys (bool): enable FK checks before starting when True.
        """
        with self.db.transaction(require_idle=True, foreign_keys=True if foreign_keys else None):
            yield self

    def projectReserved(self, project_id):
        """Read persisted reservation state. @param project_id [int] Existing project ID.

        @return [bool] True after reservation, including projects without stock links.
        """
        row = self.db.execute('SELECT reserved FROM PROJECTS WHERE id=?', (project_id,)).fetchone()
        return bool(row and row[0])

    def projectClosed(self, project_id):
        """Read whether a project is closed. @param project_id [int] Existing project ID."""
        row = self.db.execute('SELECT closed FROM PROJECTS WHERE id=?', (project_id,)).fetchone()
        return bool(row and row[0])

    def setProjectClosed(self, project_id, closed):
        """Close or reopen a project and release its demand in one transaction.

        @param project_id [int] Existing project; closed [bool] Requested lifecycle state.
        @return [None] Reopening leaves the project unreserved.
        """
        logger.debug('Changing project closure: project=%s closed=%s', project_id, closed)
        try:
            with self.db.transaction(require_idle=True, immediate=True, foreign_keys=True):
                row = self.db.execute('SELECT closed FROM PROJECTS WHERE id=?', (project_id,)).fetchone()
                if row is None:
                    raise ValueError('Project no longer exists')
                if bool(row[0]) != closed:
                    if closed:
                        parts = {row[0] for row in self.db.execute(
                            'SELECT part_id FROM PROJECT_RESERVATIONS WHERE project_id=? AND part_id IS NOT NULL',
                            (project_id,))}
                        self._storeProjectReservation(project_id, False)
                        self._refreshPurchaseShortages(parts)
                    self.db.execute('UPDATE PROJECTS SET closed=? WHERE id=?', (int(closed), project_id))
        except Exception:
            logger.exception('Project closure change failed: project=%s closed=%s', project_id, closed)
            raise
        logger.debug('Project closure change committed: project=%s closed=%s', project_id, closed)

    def projectOrderQuantity(self, project_id, component_id):
        """Read the selected matched position's shortage from current project stock calculations.

        @param project_id [int] Selected project; component_id [int] Its imported position.
        @return [int, None] Nonnegative shortage, or None for a missing/unmatched position.
        """
        return self.projectOrderQuantities(project_id).get(component_id)

    def projectOrderQuantities(self, project_id):
        """Calculate matched positions' shortages together without changing reservations or links.

        @param project_id [int] Imported project identity.
        @return [dict[int, int]] Component identities mapped to nonnegative current shortages.
        """
        rows = self.db.execute("""SELECT c.id,c.quantity,m.part_id,p.quantity,p.present,
            COALESCE(r.quantity,0),COALESCE(t.quantity,0)
            FROM PROJECT_COMPONENTS c
            JOIN PROJECTS project ON project.id=c.project_id AND project.closed=0
            JOIN PROJECT_COMPONENT_MATCHES m ON m.component_id=c.id
            JOIN PARTS p ON p.id=m.part_id
            LEFT JOIN PROJECT_RESERVATIONS r ON r.component_id=c.id AND r.part_id=m.part_id
            LEFT JOIN (SELECT part_id,SUM(quantity) AS quantity FROM PROJECT_RESERVATIONS
                       GROUP BY part_id) t ON t.part_id=m.part_id
            WHERE c.project_id=?""", (project_id,)).fetchall()
        result = {}
        for component_id, demand, part_id, stock, present, own, reserved in rows:
            other_reserved = max(0, reserved - own)
            unknown_stock = stock is None or str(stock).strip() == ''
            if unknown_stock and present in (1, 'True'):
                shortage = 0
            else:
                available = max(0, float(0 if unknown_stock else stock) - other_reserved)
                shortage = max(0, demand - int(available))
            result[component_id] = shortage
            logger.debug('Project stock compared: project=%s component=%s part=%s demand=%s '
                         'stock=%r other_reserved=%s own_reserved=%s shortage=%s',
                         project_id, component_id, part_id, demand, stock, other_reserved, own, shortage)
        logger.debug('Project stock comparison completed: project=%s matched=%s', project_id, len(result))
        return result

    def loadPurchaseRows(self):
        """Read purchase snapshots with source and optional catalog details.

        @return [list[dict]] Reserved purchase rows not covered by orders; IDs stay internal.
        """
        fields = ('project_id', 'component_id', 'part_id', 'quantity', 'value_raw', 'footprint',
                  'properties_json', 'model', 'description', 'nominal_value', 'nominal_unit',
                  'kind', 'reference', 'project_name', 'part_num', 'device_code', 'catalog_value',
                  'catalog_units', 'catalog_package')
        rows = self.db.execute("""SELECT u.project_id,u.component_id,u.part_id,u.purchase_quantity,
            u.value_raw,u.footprint,u.properties_json,u.model,u.description,u.nominal_value,u.nominal_unit,
            c.kind,c.reference,COALESCE(p.name,p.source_uri,''),
            a.part_num,a.device_code,a.value,a.units,a.package
            FROM PROJECT_RESERVATIONS u
            JOIN PROJECTS p ON p.id=u.project_id
            JOIN PROJECT_COMPONENTS c ON c.id=u.component_id
            LEFT JOIN PARTS a ON a.id=u.part_id
            WHERE u.purchase_quantity>0 AND p.reserved=1 AND c.ignored=0 AND c.dnp=0 AND c.on_board=1
            ORDER BY u.project_id,u.component_id""").fetchall()
        from ElConstants import ORDER_STATUS_IN_PROGRESS
        coverage = self.orderedPurchaseCoverage((ORDER_STATUS_IN_PROGRESS,))
        sources = [dict(zip(fields, row)) for row in rows]
        result = []
        for source in sources:
            ordered, _ = coverage.get(self.purchaseSourceKey(source), (0, 0))
            if source['quantity'] > ordered:
                result.append(dict(source, required_quantity=source['quantity'], quantity=source['quantity'] - ordered)
                              if ordered else source)
        logger.debug('Loaded purchase snapshots: rows=%s ordered=%s available=%s',
                     len(rows), len(sources) - len(result), len(result))
        return result

    def purchaseSourceKey(self, source):
        """Identify one purchase requirement independently of stock availability and reference labels.

        @param source [dict] Reservation row or durable order source snapshot.
        @return [tuple] Project/component identity and electrical properties; changed requirements differ.
        """
        from ElConstants import ORDER_PURCHASE_SOURCE_FIELDS
        properties = self._requirementProperties(source.get('properties_json') or '{}')
        return tuple(source.get(field) for field in ORDER_PURCHASE_SOURCE_FIELDS) + (
            json.dumps(properties, ensure_ascii=False, sort_keys=True),)

    def orderedPurchaseCoverage(self, statuses=None):
        """Allocate selected orders' quantities among their saved sources in insertion order.

        @param statuses [tuple[str], None] Included statuses; None includes active and completed orders.
        @return [dict] Source keys mapped to allocated and expected quantities.
        """
        return self._orderPurchaseAllocations(statuses)[0]

    def _orderPurchaseAllocations(self, statuses):
        """Allocate saved order quantities and retain the contributing part snapshots.

        @param statuses [tuple[str], None] Included statuses; None includes active and completed orders.
        @return [tuple[dict, dict, dict]] Coverage, first contributing snapshot and first directly placed order by source.
        """
        from ElConstants import ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_COMPLETED, ORDER_DIRECT_SOURCE_FIELD
        statuses = statuses or (ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_COMPLETED)
        placeholders = ','.join('?' for status in statuses)
        coverage = {}
        snapshots = {}
        direct = {}
        for snapshot, remaining in self.db.execute(
                f'SELECT part_data,quantity FROM orders WHERE status IN ({placeholders}) ORDER BY id',
                statuses).fetchall():
            part = json.loads(snapshot)
            for source in part.get('_purchase_sources', []):
                key = self.purchaseSourceKey(source)
                requested = source.get('quantity', 1)
                expected = source.get('required_quantity', requested)
                allocated, required = coverage.get(key, (0, 0))
                assigned = min(remaining, requested, max(0, max(required, expected) - allocated))
                coverage[key] = (allocated + assigned, max(required, expected))
                if assigned > 0:
                    snapshots.setdefault(key, part)
                if source.get(ORDER_DIRECT_SOURCE_FIELD):
                    direct.setdefault(key, part)
                remaining -= assigned
        logger.debug('Read ordered purchase coverage: sources=%s', len(coverage))
        return coverage, snapshots, direct

    def activeProjectOrderParts(self, project_id, required_quantities):
        """Resolve the order snapshot displayed for each Ordered project position.

        @param project_id [int] Existing imported project.
        @param required_quantities [dict[int, int]] Current shortage for confirmed positions.
        @return [dict[int, dict]] Direct orders and fully covered links with their saved part fields.
        """
        from ElConstants import ORDER_STATUS_IN_PROGRESS
        coverage, snapshots, direct = self._orderPurchaseAllocations((ORDER_STATUS_IN_PROGRESS,))
        parts = {}
        for component in self.loadProjectComponents(project_id).values():
            if component['ignored'] or component['dnp'] or not component['on_board']:
                continue
            component_id = component['id']
            key = self.purchaseSourceKey(dict(component, project_id=project_id, component_id=component_id))
            if key in direct:
                parts[component_id] = direct[key]
                continue
            allocated, expected = coverage.get(key, (0, 0))
            required = required_quantities.get(component_id, component['quantity'])
            if required > 0 and allocated > 0 and allocated >= min(expected, required):
                parts[component_id] = snapshots[key]
        logger.debug('Resolved active project order properties: project=%s count=%s', project_id, len(parts))
        return parts

    def orderedProjectComponents(self, project_id, statuses=None, required_quantities=None):
        """Resolve current project positions covered by orders with the requested statuses.

        @param project_id [int] Existing imported project identity.
        @param statuses [tuple[str], None] Order statuses included in coverage.
        @param required_quantities [dict[int, int], None] Current shortage per confirmed position.
        @return [set[int]] Component IDs whose current requirements match a saved order source.
        """
        coverage = self.orderedPurchaseCoverage(statuses)
        result = set()
        for component in self.loadProjectComponents(project_id).values():
            source = dict(component, project_id=project_id, component_id=component['id'])
            allocated, expected = coverage.get(self.purchaseSourceKey(source), (0, 0))
            required = (required_quantities or {}).get(component['id'], component['quantity'])
            if required > 0 and allocated >= min(expected, required) and allocated > 0:
                result.add(component['id'])
        logger.debug('Resolved project order coverage: project=%s statuses=%s count=%s', project_id, statuses, len(result))
        return result


    def reservedQuantities(self):
        """Read aggregate catalog demand. @return [dict[int,int]] Stock IDs and reserved totals."""
        return dict(self.db.execute('SELECT part_id,SUM(quantity) FROM PROJECT_RESERVATIONS WHERE part_id IS NOT NULL GROUP BY part_id'))

    def reservedProjectComponents(self, project_id):
        """Read confirmed stock links reserved by the project's explicit reservation action.

        @param project_id [int] Imported project identity.
        @return [set[int]] Active matched component identities; unmatched purchase snapshots are excluded.
        """
        rows = self.db.execute('''SELECT r.component_id FROM PROJECT_RESERVATIONS r
            JOIN PROJECTS p ON p.id=r.project_id
            JOIN PROJECT_COMPONENTS c ON c.id=r.component_id
            JOIN PROJECT_COMPONENT_MATCHES m ON m.component_id=r.component_id AND m.part_id=r.part_id
            WHERE r.project_id=? AND p.reserved=1 AND r.part_id IS NOT NULL
                  AND c.ignored=0 AND c.dnp=0 AND c.on_board=1''', (project_id,)).fetchall()
        result = {row[0] for row in rows}
        logger.debug('Reserved matched project positions read: project=%s count=%s', project_id, len(result))
        return result

    def projectFullyReserved(self, project_id):
        """Check whether every eligible confirmed link is included in the project's reservation.

        @param project_id [int] Imported project identity.
        @return [bool] False for unreserved/partially reserved projects; True permits bulk release.
        """
        if not self.projectReserved(project_id):
            return False
        matches = self.loadProjectMatches(project_id)
        required = {row['id'] for row in self.loadProjectComponents(project_id).values()
                    if row['id'] in matches and not row['ignored'] and not row['dnp'] and row['on_board']}
        return required.issubset(self.reservedProjectComponents(project_id))

    def setProjectComponentReserved(self, component_id, reserved):
        """Reserve or release one confirmed position while preserving every other row's membership.

        @param component_id [int] Imported position; reserved [bool] True reserves, False releases.
        @return [None] Commit row membership and recalculated stock totals atomically.
        @raise [ValueError] Position is missing, unmatched, ignored or not assembled.
        """
        logger.debug('Changing component reservation: component=%s reserved=%s', component_id, reserved)
        try:
            with self.db.transaction(require_idle=True, foreign_keys=True, immediate=True):
                row = self.db.execute('SELECT project_id,ignored,dnp,on_board FROM PROJECT_COMPONENTS WHERE id=?',
                                      (component_id,)).fetchone()
                if row is None:
                    raise ValueError('Project component no longer exists')
                project_id, ignored, dnp, on_board = row
                if reserved and self.projectClosed(project_id):
                    raise ValueError('Closed projects cannot be reserved')
                if reserved and (ignored or dnp or not on_board or
                                 component_id not in self.loadProjectMatches(project_id)):
                    raise ValueError('Only matched active components can be reserved')
                selected = self.reservedProjectComponents(project_id)
                if reserved:
                    selected.add(component_id)
                else:
                    selected.discard(component_id)
                self._storeProjectReservation(project_id, bool(selected), component_ids=selected)
        except Exception:
            logger.exception('Component reservation failed: component=%s reserved=%s', component_id, reserved)
            raise
        logger.debug('Component reservation committed: project=%s component=%s reserved=%s',
                     project_id, component_id, reserved)

    def _refreshProjectReservation(self, project_id):
        """Reconcile current demand without adding newly matched positions to an existing reservation.

        @param project_id [int] Already reserved project in the caller's transaction.
        @return [None] Preserve matched reservation membership; retain unmatched purchase snapshots.
        """
        selected = {row[0] for row in self.db.execute(
            'SELECT component_id FROM PROJECT_RESERVATIONS WHERE project_id=? AND part_id IS NOT NULL',
            (project_id,)).fetchall()}
        self._storeProjectReservation(project_id, True, component_ids=selected)

    def setProjectReserved(self, project_id, reserved):
        """Reserve current assembly requirements or release all project snapshots atomically.

        @param project_id [int] Existing project identity.
        @param reserved [bool] True creates an idempotent snapshot; False removes it.
        @return [None] Persist state, reservations and shortages in one transaction.
        """
        logger.debug('Changing project reservation: project=%s reserved=%s', project_id, reserved)
        try:
            with self.db.transaction(require_idle=True, foreign_keys=True, immediate=True):
                row = self.db.execute('SELECT closed FROM PROJECTS WHERE id=?', (project_id,)).fetchone()
                if row is None:
                    raise ValueError('Project no longer exists')
                if reserved and row[0]:
                    raise ValueError('Closed projects cannot be reserved')
                self._storeProjectReservation(project_id, reserved)
        except Exception:
            logger.exception('Project reservation failed: project=%s', project_id)
            raise
        logger.debug('Project reservation committed: project=%s reserved=%s', project_id, reserved)

    def _storeProjectReservation(self, project_id, reserved, component_ids=None):
        """Rebuild matched stock reservations and purchase-demand snapshots in the caller's transaction.

        @param project_id [int] Existing project; reserved [bool] True rebuilds, False releases.
        @param component_ids [set[int], None] Explicit matched positions; None reserves all eligible links.
        @return [None] Update state together with active component demand.
        """
        self.db.execute('DELETE FROM PROJECT_RESERVATIONS WHERE project_id=?', (project_id,))
        if reserved:
            totals = self.reservedQuantities()
            matches = self.loadProjectMatches(project_id)
            for component in self.loadProjectComponents(project_id).values():
                if component['ignored'] or component['dnp'] or not component['on_board']:
                    logger.debug('Skipping ignored/non-assembly component: component=%s', component['id'])
                    continue
                match = matches.get(component['id'])
                part_id = match['part_id'] if match else None
                if part_id is not None and component_ids is not None and component['id'] not in component_ids:
                    logger.debug('Skipping unreserved matched position: component=%s', component['id'])
                    continue
                quantity = component['quantity']
                shortage = quantity
                if part_id is not None:
                    stock, present = self.db.execute('SELECT quantity,present FROM PARTS WHERE id=?',
                                                     (part_id,)).fetchone()
                    unknown_stock = stock is None or str(stock).strip() == ''
                    if unknown_stock and present in (1, 'True'):
                        shortage = 0
                        logger.debug('Stock quantity unknown but marked present: component=%s part=%s demand=%s',
                                     component['id'], part_id, quantity)
                    else:
                        available = max(0, float(0 if unknown_stock else stock) - totals.get(part_id, 0))
                        shortage = max(0, quantity - int(available))
                    totals[part_id] = totals.get(part_id, 0) + quantity
                self.db.execute('INSERT INTO PROJECT_RESERVATIONS '
                    '(project_id,component_id,part_id,quantity,purchase_quantity,value_raw,footprint,properties_json,'
                    'model,description,nominal_value,nominal_unit) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    (project_id, component['id'], part_id, quantity, shortage, component['value_raw'],
                     component['footprint'], component['properties_json'], component['model'],
                     component['description'], component['nominal_value'], component['nominal_unit']))
                if part_id is not None:
                    logger.debug('Reserved matched component: component=%s part=%s demand=%s purchase=%s',
                                 component['id'], part_id, quantity, shortage)
                else:
                    logger.debug('Recorded unmatched purchase demand without stock reservation: component=%s quantity=%s',
                                 component['id'], quantity)
        self.db.execute('UPDATE PROJECTS SET reserved=? WHERE id=?', (int(reserved), project_id))

    def _refreshPurchaseShortages(self, part_ids):
        """Allocate current stock across reservations for the changed catalog cards.

        @param part_ids [set[int]] Catalog identities affected by a receipt or released demand.
        @return [None] Update purchase quantities in the caller's transaction.
        """
        logger.debug('Refreshing reserved purchase shortages: parts=%s', sorted(part_ids))
        sql = """WITH demand AS (
            SELECT component_id,r.quantity,p.quantity AS stock,p.present,
                COALESCE(SUM(r.quantity) OVER (ORDER BY r.component_id ROWS BETWEEN
                    UNBOUNDED PRECEDING AND 1 PRECEDING),0) AS previous
            FROM PROJECT_RESERVATIONS r JOIN PARTS p ON p.id=r.part_id WHERE r.part_id=?
        )
        UPDATE PROJECT_RESERVATIONS AS r SET purchase_quantity=(
            SELECT CASE WHEN TRIM(COALESCE(stock,''))='' AND present IN (1,'True') THEN 0
                        ELSE MAX(0,quantity-MAX(0,CAST(COALESCE(stock,0) AS INTEGER)-previous)) END
            FROM demand WHERE component_id=r.component_id)
        WHERE r.component_id IN (SELECT component_id FROM demand)"""
        for part_id in part_ids:
            self.db.execute(sql, (part_id,))

    def setProjectComponentDnp(self, component_id, dnp):
        """Change a position's local DNP field without creating a reservation for a newly used position.

        @param component_id [int] Existing imported position; dnp [bool] Do-not-populate flag.
        @return [None] Persist the flag and reconcile existing reservations atomically.
        @raise [ValueError] The position no longer exists.
        """
        logger.debug('Changing component DNP: component=%s dnp=%s', component_id, dnp)
        try:
            with self.db.transaction(require_idle=True, foreign_keys=True, immediate=True):
                row = self.db.execute('SELECT project_id,dnp FROM PROJECT_COMPONENTS WHERE id=?',
                                      (component_id,)).fetchone()
                if row is None:
                    raise ValueError('Project component no longer exists')
                if bool(row[1]) == bool(dnp):
                    logger.debug('Component DNP unchanged: component=%s', component_id)
                    return
                self.db.execute('UPDATE PROJECT_COMPONENTS SET dnp=? WHERE id=?', (int(dnp), component_id))
                if self.projectReserved(row[0]):
                    self._refreshProjectReservation(row[0])
        except Exception:
            logger.exception('Component DNP update failed: component=%s dnp=%s', component_id, dnp)
            raise
        logger.debug('Component DNP committed: component=%s dnp=%s', component_id, dnp)

    def setProjectComponentIgnored(self, component_id, ignored):
        """Persist local ignore state and refresh an already reserved project's demand atomically.

        @param component_id [int] Existing project position; ignored [bool] Exclude when True.
        @return [None] Retain confirmed links for restoration when ignoring is cancelled.
        """
        logger.debug('Changing component ignore state: component=%s ignored=%s', component_id, ignored)
        try:
            with self.db.transaction(require_idle=True, foreign_keys=True, immediate=True):
                row = self.db.execute('SELECT project_id,ignored FROM PROJECT_COMPONENTS WHERE id=?',
                                      (component_id,)).fetchone()
                if row is None:
                    raise ValueError('Project component no longer exists')
                if bool(row[1]) == bool(ignored):
                    logger.debug('Component ignore state unchanged: component=%s', component_id)
                    return
                self.db.execute('UPDATE PROJECT_COMPONENTS SET ignored=? WHERE id=?', (int(ignored), component_id))
                if self.projectReserved(row[0]):
                    self._refreshProjectReservation(row[0])
        except Exception:
            logger.exception('Could not change component ignore state: component=%s', component_id)
            raise
        logger.debug('Component ignore state saved: component=%s ignored=%s', component_id, ignored)


    def loadProjectRows(self) -> list:
        """Return project tuples ordered by name/id; no parameters or writes."""
        return self.db.execute(
            'SELECT id, name, descr, plugin_id, external_id, source_uri, '
            'last_imported_at, needs_reload, properties_json FROM PROJECTS '
            'ORDER BY name COLLATE NOCASE, id').fetchall()

    def loadIconTypeRows(self) -> list:
        """Return (id, name, parent_id, icon) tuples; old schemas return NULL icons."""
        columns = [row[1] for row in self.db.table_info('TYPES')]
        icon_column = 'icon' if 'icon' in columns else 'NULL'
        return self.db.execute('SELECT id,name,parent_id,' + icon_column + ' FROM TYPES').fetchall()

    def loadProjectComponents(self, project_id) -> dict:
        """Return component row dictionaries keyed by external_id; ID is int or None."""
        if project_id is None:
            return {}
        rows = self.db.execute('SELECT id, ' + ', '.join(COMPONENT_FIELDS) +
                                    ', ignored FROM PROJECT_COMPONENTS WHERE project_id=? ORDER BY id', (project_id,)).fetchall()
        keys = ('id', *COMPONENT_FIELDS, 'ignored')
        return {row[1]: dict(zip(keys, row)) for row in rows}

    @staticmethod
    def _requirementProperties(properties_json: str) -> dict:
        """Decode requirement properties, excluding duplicated fields and diagnostic member identities.

        @param properties_json [str] JSON object stored with a project requirement.
        @return [dict] Electrical properties used for grouping and ordered-source comparison.
        """
        return {key: value for key, value in json.loads(properties_json).items()
                if key not in ('Reference', 'Value', 'Footprint', 'Description', 'Datasheet', 'kicad_symbol_uuids',
                               'source_external_ids', 'source_references')}

    def _sameStockRequirements(self, first: dict, second: dict) -> bool:
        """Compare requirements that determine whether a confirmed stock card is still applicable.

        @param first [dict]; second [dict] Imported component groups.
        @return [bool] Requirements and technical properties match.
        """
        first_properties = self._requirementProperties(first['properties_json'])
        second_properties = self._requirementProperties(second['properties_json'])
        return (all(first[key] == second[key] for key in REQUIREMENTS) and
                {key: value for key, value in first_properties.items() if value not in (None, '')} ==
                {key: value for key, value in second_properties.items() if value not in (None, '')})

    def saveImportedProject(self, project: dict, rows: list, plugin_id: str,
                            source_uri: str, project_id=None) -> int:
        """Atomically refresh source requirements while retaining local links, Ignore and reservation state.

        @param project [dict] Source name, descr, external_id and properties_json.
        @param rows [list[dict]] Validated raw source components, including in_bom.
        @param plugin_id [str] Importer identity; source_uri [str] Original source URI.
        @param project_id [int, None] Existing project, or None to create a new one.
        @return [int] Saved identity; reserved projects reconcile demand in the same transaction.
        """
        now = datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        conn = self.db
        logger.debug('Saving project import: project=%s plugin=%s source=%r rows=%s imported_at=%s',
                     project_id, plugin_id, source_uri, len(rows), now)
        try:
            with self.db.transaction(require_idle=True, foreign_keys=True, immediate=True):
                reserved = self.projectReserved(project_id) if project_id is not None else False
                from ElData.ElDBDataProj import groupedComponents, takePreviousComponent
                from ElConstants import COMPONENT_PREVIOUS_ID
                previous = self.loadProjectComponents(project_id)
                original = {row['id']: row for row in previous.values()}
                matches = self.loadProjectMatches(project_id) if project_id is not None else {}
                rows = groupedComponents(rows, previous=previous, matches=matches)
                # Give unchanged members of a split group the existing identity and its reservation.
                rows.sort(key=lambda row: not (
                    (owner := original.get(row.get(COMPONENT_PREVIOUS_ID))) is not None and
                    self._sameStockRequirements(row, owner)))
                values = (project['name'], project['descr'], plugin_id, project['external_id'],
                          source_uri, now, project['properties_json'])
                if project_id is None:
                    cursor = conn.execute(
                        'INSERT INTO PROJECTS(name,descr,plugin_id,external_id,source_uri,'
                        'last_imported_at,needs_reload,properties_json) VALUES (?,?,?,?,?,?,0,?)', values)
                    project_id = cursor.lastrowid
                else:
                    old = conn.execute('SELECT plugin_id FROM PROJECTS WHERE id=?', (project_id,)).fetchone()
                    if not old:
                        raise DBError('Project no longer exists')
                    if old[0] not in (None, plugin_id):
                        raise DBError('Switch the project plugin before importing with another plugin')
                    conn.execute('UPDATE PROJECTS SET name=?,descr=?,plugin_id=?,external_id=?,source_uri=?,'
                                 'last_imported_at=?,needs_reload=0,properties_json=? WHERE id=?', values + (project_id,))
                for row in rows:
                    old = takePreviousComponent(previous, row)
                    if old:
                        logger.debug('Refreshing imported group: project=%s component=%s reference=%r quantity=%s->%s ignored=%s',
                                     project_id, old['id'], row['reference'], old['quantity'], row['quantity'], old['ignored'])
                        match = matches.get(old['id'])
                        if match and (match['needs_review'] or not self._sameStockRequirements(row, old)):
                            conn.execute('DELETE FROM PROJECT_COMPONENT_MATCHES WHERE component_id=?', (old['id'],))
                            logger.debug('Removed stale imported stock link: component=%s part=%s',
                                         old['id'], match['part_id'])
                        conn.execute('UPDATE PROJECT_COMPONENTS SET ' +
                                     ', '.join(key + '=?' for key in COMPONENT_FIELDS) + ' WHERE id=?',
                                     tuple(row[key] for key in COMPONENT_FIELDS) + (old['id'],))
                    else:
                        logger.debug('Adding imported group: project=%s reference=%r quantity=%s',
                                     project_id, row['reference'], row['quantity'])
                        owner = original.get(row.get(COMPONENT_PREVIOUS_ID))
                        cursor = conn.execute('INSERT INTO PROJECT_COMPONENTS(project_id, ' +
                                     ', '.join(COMPONENT_FIELDS) + ',ignored) VALUES (' +
                                     ', '.join('?' for _ in range(len(COMPONENT_FIELDS) + 2)) + ')',
                                     (project_id,) + tuple(row[key] for key in COMPONENT_FIELDS) +
                                     (int(owner['ignored']) if owner else 0,))
                        if owner and self._sameStockRequirements(row, owner):
                            conn.execute('INSERT INTO PROJECT_COMPONENT_MATCHES(component_id,part_id,needs_review,matched_at) '
                                         'SELECT ?,part_id,0,matched_at FROM PROJECT_COMPONENT_MATCHES '
                                         'WHERE component_id=? AND needs_review=0',
                                         (cursor.lastrowid, owner['id']))
                for removed in previous.values():
                    logger.debug('Removing imported group and dependent demand: project=%s component=%s reference=%r',
                                 project_id, removed['id'], removed['reference'])
                    conn.execute('DELETE FROM PROJECT_COMPONENTS WHERE id=?', (removed['id'],))
                if reserved:
                    self._refreshProjectReservation(project_id)
        except Exception:
            logger.exception('Project import failed and rolled back: project=%s plugin=%s', project_id, plugin_id)
            raise
        logger.debug('Project import saved: project=%s rows=%s reserved=%s imported_at=%s',
                     project_id, len(rows), reserved, now)
        return project_id

    def deleteImportedProject(self, project_id: int):
        """Delete one project's positions, matches and legacy links; preserve stock cards."""
        with self.transaction(foreign_keys=True):
            self.db.execute('DELETE FROM EL_BY_PROJECT WHERE project_id=?', (project_id,))
            self.db.execute('DELETE FROM PROJECTS WHERE id=?', (project_id,))

    def loadProjectMatches(self, project_id: int) -> dict:
        """Return confirmed stock matches keyed by component ID for an int project ID."""
        rows = self.db.execute(
            'SELECT m.component_id,m.part_id,m.needs_review,p.part_num '
            'FROM PROJECT_COMPONENT_MATCHES m JOIN PROJECT_COMPONENTS c ON c.id=m.component_id '
            'JOIN PARTS p ON p.id=m.part_id WHERE c.project_id=?', (project_id,)).fetchall()
        return {row[0]: {'part_id': row[1], 'needs_review': row[2], 'part_num': row[3]} for row in rows}

    def setProjectMatch(self, component_id: int, part_id=None, *, reset_orders=False):
        """Confirm or remove a stock link and reconcile an active reservation atomically.

        @param component_id [int] Existing imported component identity.
        @param part_id [int, None] Catalog identity; None removes the confirmed link.
        @param reset_orders [bool] Remove order links when clearing the catalog link.
        @return [int] Number of orders detached; recalculate the project's reservations.
        """
        logger.debug('Saving manual stock match: component=%s part=%s', component_id, part_id)
        detached = 0
        try:
            with self.transaction(foreign_keys=True):
                project = self.db.execute('SELECT project_id,ignored FROM PROJECT_COMPONENTS WHERE id=?',
                                          (component_id,)).fetchone()
                if project is None:
                    raise ValueError('Project component no longer exists')
                if project[1] and part_id is not None:
                    raise ValueError('Ignored components cannot be matched')
                reserved = self.projectReserved(project[0])
                if part_id is None:
                    removed = self.db.execute(
                        'DELETE FROM PROJECT_COMPONENT_MATCHES WHERE component_id=?', (component_id,)).rowcount
                    if reset_orders:
                        detached = self._detachProjectOrders(project[0], component_id)
                        if not removed and not detached:
                            logger.debug('Project reset skipped: component=%s has no saved links', component_id)
                            return 0
                else:
                    self._storeProjectMatch(component_id, part_id)
                if reserved:
                    self._refreshProjectReservation(project[0])
                else:
                    logger.debug('Reservation refresh skipped for unreserved project: project=%s', project[0])
        except Exception:
            logger.exception('Manual stock match failed: component=%s part=%s', component_id, part_id)
            raise
        logger.debug('Manual stock match committed: project=%s component=%s part=%s reserved=%s detached=%s',
                     project[0], component_id, part_id, reserved, detached)
        return detached

    def _detachProjectOrders(self, project_id, component_id):
        """Remove one position from saved order sources in the caller's transaction.

        @param project_id [int] Owning project; component_id [int] Position to detach.
        @return [int] Orders updated, including historical orders linked to the position.
        """
        detached = 0
        for order_id, snapshot in self.db.execute('SELECT id,part_data FROM orders').fetchall():
            data = json.loads(snapshot)
            sources = data.get('_purchase_sources', [])
            retained = [source for source in sources
                        if (source.get('project_id'), source.get('component_id')) != (project_id, component_id)]
            if len(retained) != len(sources):
                data['_purchase_sources'] = retained
                self.db.execute('UPDATE orders SET part_data=? WHERE id=?',
                                (json.dumps(data, ensure_ascii=False), order_id))
                detached += 1
        return detached

    def _storeProjectMatch(self, component_id, part_id):
        """Upsert a confirmed link in the caller's transaction.

        @param component_id [int] Imported position; part_id [int] Catalog identity.
        @return [None] Clear review state and record the time the link was confirmed.
        """
        self.db.execute(
            'INSERT INTO PROJECT_COMPONENT_MATCHES(component_id,part_id,needs_review) VALUES (?,?,0) '
            'ON CONFLICT(component_id) DO UPDATE SET part_id=excluded.part_id,needs_review=0,'
            "matched_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')", (component_id, part_id))

    def saveAutomaticMatches(self, project_id, results):
        """Atomically confirm unique candidates for unchanged component rows, preserving existing links.

        @param project_id [int] Project whose complete unreserved-position pass is being saved.
        @param results [list[tuple[dict, tuple[int]]]] Original component rows and candidate IDs.
        @return [int] Number of newly confirmed links; ambiguous and unmatched rows are skipped.
        @raise [ValueError] Project requirements changed after the pass started.
        """
        saved = 0
        logger.debug('Saving automatic matches: project=%s groups=%s', project_id, len(results))
        with self.transaction(foreign_keys=True):
            reserved = self.reservedProjectComponents(project_id)
            current = {row['id']: row for row in self.loadProjectComponents(project_id).values()
                       if not row['ignored'] and row['id'] not in reserved}
            expected = {row['id']: row for row, _ in results}
            if current != expected:
                raise ValueError('Project components changed since matching started')
            existing = self.loadProjectMatches(project_id)
            for row, candidates in results:
                if row['id'] in existing or len(candidates) != 1:
                    logger.debug('Skipping automatic match: component=%s confirmed=%s candidates=%s',
                                 row['id'], row['id'] in existing, len(candidates))
                    continue
                cursor = self.db.execute(
                    'INSERT INTO PROJECT_COMPONENT_MATCHES(component_id,part_id,needs_review) VALUES (?,?,0) '
                    'ON CONFLICT(component_id) DO NOTHING', (row['id'], candidates[0]))
                saved += cursor.rowcount
        logger.debug('Automatic matches committed: project=%s saved=%s', project_id, saved)
        return saved

    @staticmethod
    def _pluginValues(metadata: dict) -> tuple:
        """Order a plugin metadata dict according to PLUGIN_COLUMNS; no DB operations."""
        return tuple(metadata[key] for key in PLUGIN_COLUMNS)

    def loadPluginMetadata(self) -> list:
        """Read saved plugin metadata including application launch settings.

        @return [list[dict]] Plugin records ordered by case-insensitive name and ID."""
        rows = self.db.execute('SELECT ' + ','.join(PLUGIN_COLUMNS) + ',app_path,app_params' +
                               ' FROM PLUGINS ORDER BY name COLLATE NOCASE, id')
        return [dict(zip((*PLUGIN_COLUMNS, 'app_path', 'app_params'), row)) for row in rows]

    def storePluginMetadata(self, metadata: dict):
        """Upsert one validated PLUGINS record inside the caller's transaction; no commit."""
        self.db.execute('INSERT INTO PLUGINS (' + ','.join(PLUGIN_COLUMNS) + ') VALUES (' +
                             ','.join('?' for _ in PLUGIN_COLUMNS) + ') ON CONFLICT(id) DO UPDATE SET ' +
                             ','.join(key + '=excluded.' + key for key in PLUGIN_COLUMNS if key != 'id'),
                             self._pluginValues(metadata))

    def savePluginApplications(self, settings):
        """Commit plugin launch settings atomically.

        Reject missing plugin IDs and roll back the whole batch on failure.

        @param settings [dict[str, tuple[str, str]]] Existing plugin IDs mapped to application paths and parameter templates.
        @return [None] No value is returned."""
        with self.transaction():
            for plugin_id, (path, params) in settings.items():
                if self.db.execute('UPDATE PLUGINS SET app_path=?,app_params=? WHERE id=?',
                                   (path, params, plugin_id)).rowcount != 1:
                    raise ValueError('Plugin no longer exists: ' + plugin_id)

    def loadOrders(self):
        """Read saved orders with hidden shop references and their name snapshots.

        @return [list[dict]] Orders in reverse creation order, including internal IDs.
        """
        rows = self.db.select_all('SELECT id,market_id,market_name,order_number,status,created_at,part_id,part_data,'
                                  'quantity,tracking_number,description,tracking_plugin_id,delivery_id '
                                  'FROM orders ORDER BY created_at DESC,id DESC;')
        fields = ('id', 'market_id', 'market_name', 'order_number', 'status', 'created_at', 'part_id',
                  'part_data', 'quantity', 'tracking_number', 'description', 'tracking_plugin_id', 'delivery_id')
        logger.debug('Loaded orders: count=%s', len(rows))
        return [dict(zip(fields, row)) for row in rows]

    def createOrder(self, market_id, order_number, status, part_id=None, part_data=None, quantity=1, description=''):
        """Create an order with a shop name snapshot and database creation timestamp.

        @param market_id [int] Existing shop ID; stale choices are rejected.
        @param order_number [str] Nonempty shop order number, preserved as text.
        @param status [str] Initial lifecycle status from ElConstants.
        @param part_id [int, None] Linked stock card; part_data [dict, None] Persistent purchase snapshot.
        @param quantity [int] Positive number of parts ordered; defaults to 1.
        @param description [str] Optional order description.
        @return [int] Created order ID after a successful commit.
        """
        logger.debug('Creating order: market=%s number=%s status=%s', market_id, order_number, status)
        try:
            with self.db.transaction(require_idle=True, immediate=True, foreign_keys=True):
                market = self.db.execute('SELECT name FROM markets WHERE id=?', (market_id,)).fetchone()
                if market is None:
                    raise ValueError('Select an existing shop')
                data = dict(part_data or {})
                if part_id is not None and not data:
                    row = self.db.execute('SELECT ' + ','.join(ELEMENT_FLD_NAMES) + ' FROM PARTS WHERE id=?',
                                          (part_id,)).fetchone()
                    if row is None:
                        raise ValueError('Part no longer exists')
                    data = dict(zip(ELEMENT_FLD_NAMES, row))
                    data.pop('id', None)
                cursor = self.db.execute('INSERT INTO orders(market_id,market_name,order_number,status,part_id,part_data,'
                                         'quantity,description) VALUES(?,?,?,?,?,?,?,?)',
                                         (market_id, market[0], order_number, status, part_id,
                                          json.dumps(data, ensure_ascii=False), quantity, description))
                order_id = cursor.lastrowid
        except Exception:
            logger.exception('Order creation failed: market=%s', market_id)
            raise
        logger.debug('Order created: id=%s market=%s', order_id, market_id)
        return order_id

    def linkProjectPartToOrder(self, order_id, project_id, component_id):
        """Append a current project requirement to an active order in one transaction.

        @param order_id [int] Target order.
        @param project_id [int] Project owning the selected position.
        @param component_id [int] Current eligible position.
        @return [bool] Whether the position is fully covered after linking.
        """
        from ElConstants import ORDER_STATUS_IN_PROGRESS
        logger.debug('Linking project position to order: order=%s project=%s component=%s',
                     order_id, project_id, component_id)
        try:
            with self.db.transaction(require_idle=True, immediate=True, foreign_keys=True):
                order = self.db.execute('SELECT status,part_id,part_data FROM orders WHERE id=?', (order_id,)).fetchone()
                if order is None:
                    raise ValueError('Order no longer exists')
                if order[0] != ORDER_STATUS_IN_PROGRESS:
                    raise ValueError('Order is already closed')
                component = next((row for row in self.loadProjectComponents(project_id).values()
                                  if row['id'] == component_id), None)
                if not component or component['ignored'] or component['dnp'] or not component['on_board']:
                    raise ValueError('Select an eligible project part.')
                match = self.db.execute('SELECT part_id FROM PROJECT_COMPONENT_MATCHES WHERE component_id=?',
                                        (component_id,)).fetchone()
                if match and order[1] is not None and match[0] != order[1]:
                    raise ValueError('The order is linked to a different catalog part.')
                name, = self.db.execute("SELECT COALESCE(name,source_uri,'') FROM PROJECTS WHERE id=?",
                                        (project_id,)).fetchone()
                quantity = self.projectOrderQuantity(project_id, component_id)
                source = dict(component, project_id=project_id, component_id=component_id, project_name=name,
                              quantity=component['quantity'] if quantity is None else quantity)
                data = json.loads(order[2])
                sources = data.setdefault('_purchase_sources', [])
                key = self.purchaseSourceKey(source)
                if not any(self.purchaseSourceKey(existing) == key for existing in sources):
                    sources.append(source)
                    self.db.execute('UPDATE orders SET part_data=? WHERE id=?',
                                    (json.dumps(data, ensure_ascii=False), order_id))
                covered = component_id in self.orderedProjectComponents(project_id)
        except Exception:
            logger.exception('Could not link project position to order: order=%s component=%s', order_id, component_id)
            raise
        logger.debug('Project position linked to order: order=%s component=%s covered=%s',
                     order_id, component_id, covered)
        return covered

    def setOrderPartIcon(self, order_id, icon):
        """Update the order snapshot's icon independently of the catalog card.

        @param order_id [int] Existing order with a part snapshot; icon [str] Saved relative PNG path.
        @return [None] Reject deleted orders and leave unrelated stock fields untouched.
        """
        logger.debug('Updating ordered part icon: order=%s icon=%s', order_id, icon)
        with self.db.transaction(require_idle=True, immediate=True, foreign_keys=True):
            row = self.db.execute('SELECT part_id,part_data,status FROM orders WHERE id=?', (order_id,)).fetchone()
            if row is None or not json.loads(row[1]):
                raise ValueError('Order has no associated part')
            from ElConstants import ORDER_STATUS_IN_PROGRESS
            if row[2] != ORDER_STATUS_IN_PROGRESS:
                raise ValueError('Order is already closed')
            data = json.loads(row[1])
            data['icon'] = icon
            self.db.execute('UPDATE orders SET part_data=? WHERE id=?',
                            (json.dumps(data, ensure_ascii=False), order_id))
        logger.debug('Ordered part icon updated: order=%s part=%s', order_id, row[0])

    def updateOrderPart(self, order_id, field, value):
        """Persist one order-specific property without changing the catalog or project provenance.

        @param order_id [int] Existing order.
        @param field [str] Catalog field or one of order_quantity, tracking_number, order_description and tracking_plugin_id.
        @param value [object] Validated catalog value, order metadata or optional plugin manifest ID.
        @return [None] Commit the edited field atomically, rejecting removed orders.
        """
        if field not in ELEMENT_FLD_NAMES[1:] and field not in ('order_quantity', 'tracking_number', 'order_description', 'tracking_plugin_id', 'delivery_id'):
            raise ValueError('Unknown order part field')
        logger.debug('Updating order part: order=%s field=%s', order_id, field)
        try:
            with self.db.transaction(require_idle=True, immediate=True, foreign_keys=True):
                row = self.db.execute('SELECT part_data,status FROM orders WHERE id=?', (order_id,)).fetchone()
                if row is None:
                    raise ValueError('Order no longer exists')
                from ElConstants import ORDER_STATUS_IN_PROGRESS
                if row[1] != ORDER_STATUS_IN_PROGRESS:
                    raise ValueError('Order is already closed')
                if field == 'order_quantity':
                    self.db.execute('UPDATE orders SET quantity=? WHERE id=?', (value, order_id))
                elif field == 'tracking_number':
                    self.db.execute("UPDATE orders SET delivery_id=CASE WHEN tracking_number IS ? "
                                    "THEN delivery_id ELSE '' END,tracking_number=? WHERE id=?", (value, value, order_id))
                elif field == 'tracking_plugin_id':
                    self.db.execute("UPDATE orders SET delivery_id=CASE WHEN tracking_plugin_id IS ? "
                                    "THEN delivery_id ELSE '' END,tracking_plugin_id=? WHERE id=?", (value, value, order_id))
                elif field == 'delivery_id':
                    self.db.execute('UPDATE orders SET delivery_id=? WHERE id=?', (value, order_id))
                elif field == 'order_description':
                    self.db.execute('UPDATE orders SET description=? WHERE id=?', (value, order_id))
                else:
                    if field == 'type_id' and not self.db.execute('SELECT 1 FROM TYPES WHERE id=?', (value,)).fetchone():
                        raise ValueError('Select a catalog section')
                    data = json.loads(row[0])
                    previous_type_id = data.get('type_id')
                    data[field] = value
                    if (field == 'type_id' and value != previous_type_id or
                            field in ('value', 'units') and previous_type_id is not None):
                        from .ElDBDataUnits import UnitsDataStore
                        store = UnitsDataStore(self)
                        if field == 'type_id':
                            data = store.changeOrderSection(data, previous_type_id)
                        else:
                            data = store.normalizePart(data)
                    self.db.execute('UPDATE orders SET part_data=? WHERE id=?',
                                    (json.dumps(data, ensure_ascii=False), order_id))
        except Exception:
            logger.exception('Could not update order part: order=%s field=%s', order_id, field)
            raise
        logger.debug('Order part updated: order=%s field=%s', order_id, field)

    def rememberOrderDelivery(self, order, delivery_id):
        """Store a lookup result while the order still matches the scanned snapshot.

        @param order [dict] Order snapshot captured before launching the tracker.
        @param delivery_id [str] Validated delivery card URL.
        @return [bool] Whether the cached ID was saved.
        """
        with self.db.transaction(require_idle=True, immediate=True):
            cursor = self.db.execute(
                'UPDATE orders SET delivery_id=? WHERE id=? AND tracking_plugin_id IS ? '
                'AND tracking_number=? AND delivery_id=?',
                (delivery_id, order['id'], order['tracking_plugin_id'], order['tracking_number'], order['delivery_id']),
            )
            saved = cursor.rowcount == 1
        logger.debug('Remembered delivery lookup: order=%s saved=%s', order['id'], saved)
        return saved

    def _findReceivedPart(self, type_id, values):
        """Find a stock card by the section's visible keys and visible unit/package metadata.

        @param type_id [int] Destination section; values [dict] Normalized order fields.
        @return [int, None] Oldest matching card, or None if identity is missing or differs.
        """
        headers = Headers(self, type_id)
        keys = [field for field in ELEMENT_FLD_NAMES[2:]
                if headers[field]['is_key'] and not headers[field]['hidden']]
        if not keys or any(values.get(field) in (None, '') for field in keys):
            return None
        from ElConstants import MATCHING_KEY_METADATA
        metadata = [field for field in MATCHING_KEY_METADATA
                    if field not in keys and not headers[field]['hidden']]
        fields = keys + metadata
        normalized_value = 'value' in keys and 'units' in fields and values.get('reduced_val') is not None
        if normalized_value:
            fields = [field for field in fields if field not in ('value', 'units')]
        expressions = {field: f"TRIM(COALESCE({field},''))" if field in metadata else field
                       for field in fields}
        conditions = [expression + (' = ?' if field == 'units' else ' COLLATE NOCASE = ?')
                      for field, expression in expressions.items()]
        parameters = [str(values.get(field) or '').strip() if field in metadata else values[field]
                      for field in fields]
        if normalized_value:
            conditions.append("""((reduced_val=? AND reduced_val_units=?) OR
                (reduced_val IS NULL AND value=? AND TRIM(units)=?))""")
            parameters.extend((values['reduced_val'], values['reduced_val_units'],
                               values['value'], str(values['units']).strip()))
        match = self.db.execute('SELECT id FROM PARTS WHERE type_id=? AND ' +
                                ' AND '.join(conditions) + ' ORDER BY id LIMIT 1',
                                (type_id, *parameters)).fetchone()
        return match[0] if match else None

    def _linkReceivedPart(self, part_id, sources):
        """Confirm receipt links for current requirements and extend existing project reservations.

        @param part_id [int] Credited catalog card; sources [list[dict]] Saved order requirements.
        @return [None] Refresh purchases for the credited stock and any links it replaces.
        """
        affected_parts = {part_id}
        linked = {}
        for project_id in dict.fromkeys(source['project_id'] for source in sources):
            current = {row['id']: row for row in self.loadProjectComponents(project_id).values()}
            for source in sources:
                if source['project_id'] != project_id:
                    continue
                component_id = source['component_id']
                component = current.get(component_id)
                if component is None or self.purchaseSourceKey(source) != self.purchaseSourceKey(
                        dict(component, project_id=project_id, component_id=component_id)):
                    logger.debug('Skipping stale receipt requirement: project=%s component=%s', project_id, component_id)
                    continue
                linked.setdefault(project_id, set()).add(component_id)
        for project_id, component_ids in linked.items():
            reserved = self.projectReserved(project_id)
            if reserved:
                previous = dict(self.db.execute('SELECT component_id,part_id FROM PROJECT_RESERVATIONS '
                                                'WHERE project_id=? AND part_id IS NOT NULL', (project_id,)))
                affected_parts.update(previous.values())
            for component_id in component_ids:
                self._storeProjectMatch(component_id, part_id)
            if reserved:
                self._storeProjectReservation(project_id, True, component_ids=previous.keys() | component_ids)
            logger.debug('Linked receipt: part=%s project=%s components=%s reserved=%s',
                         part_id, project_id, sorted(component_ids), reserved)
        self._refreshPurchaseShortages(affected_parts)

    def finishOrder(self, expected, delivered, values):
        """Atomically close an active order and optionally credit its part to catalog stock once.

        @param expected [dict] Validated persisted order snapshot; delivered [bool] Receipt or cancellation.
        @param values [dict] Normalized catalog properties, excluding stock quantity and timestamps.
        @return [int, None] Received catalog identity, or None for cancellation.
        """
        from ElConstants import ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_CANCEL, ORDER_STATUS_COMPLETED
        order_id = expected['id']
        logger.debug('Finishing order: id=%s delivered=%s', order_id, delivered)
        part_id = None
        try:
            with self.db.transaction(require_idle=True, immediate=True, foreign_keys=True):
                row = self.db.execute('SELECT status,part_id,part_data,quantity FROM orders WHERE id=?',
                                      (order_id,)).fetchone()
                if row is None:
                    raise ValueError('Order no longer exists')
                if row[0] != ORDER_STATUS_IN_PROGRESS:
                    raise ValueError('Order is already closed')
                if delivered:
                    if (row[1], row[2], row[3]) != (expected['part_id'], expected['part_data'], expected['quantity']):
                        raise ValueError('Order changed; refresh the list')
                    type_id = values.get('type_id')
                    if not self.db.execute('SELECT 1 FROM TYPES WHERE id=?', (type_id,)).fetchone():
                        raise ValueError('Select a catalog section')
                    part_id = row[1] if row[1] is not None else self._findReceivedPart(type_id, values)
                    stock = self.db.execute('SELECT quantity FROM PARTS WHERE id=?', (part_id,)).fetchone()
                    quantity = (int(stock[0]) if stock and stock[0] not in (None, '') else 0) + row[3]
                    if stock is not None:
                        self.db.execute('UPDATE PARTS SET quantity=?,present=1,modified_at=? WHERE id=?',
                                        (quantity, datetime.now(timezone.utc).isoformat(timespec='microseconds'), part_id))
                    else:
                        part_id = self.addPart(type_id, dict(values, quantity=quantity, present=True), commit=False)
                    self.db.execute('UPDATE orders SET status=?,part_id=? WHERE id=?',
                                    (ORDER_STATUS_COMPLETED, part_id, order_id))
                    self._linkReceivedPart(part_id, json.loads(row[2]).get('_purchase_sources', []))
                else:
                    self.db.execute('UPDATE orders SET status=? WHERE id=?', (ORDER_STATUS_CANCEL, order_id))
        except Exception:
            logger.exception('Could not finish order: id=%s delivered=%s', order_id, delivered)
            raise
        logger.debug('Order finished: id=%s delivered=%s part=%s', order_id, delivered, part_id)
        return part_id

    def orderPage(self, order_id):
        """Read a selected order's current shop URL template and external number.

        @param order_id [int] Existing order identity.
        @return [tuple, None] Order number and shop URL template, or None if the order/shop is missing.
        """
        return self.db.execute('SELECT o.order_number,m.order_url FROM orders o '
                               'JOIN markets m ON m.id=o.market_id WHERE o.id=?', (order_id,)).fetchone()

    def loadMarkets(self, include_plugins=False):
        """Read all shops for the editor.

        @param include_plugins [bool] Append the optional plugin ID.
        @return [list[tuple]] Shop records ordered by name and ID.
        """
        plugin_column = ",plugin_id" if include_plugins else ""
        rows = self.db.select_all("SELECT id,name,url,description,COALESCE(NULLIF(type,''),'shop'),order_url"
                                  + plugin_column + " FROM markets ORDER BY name COLLATE NOCASE,id;")
        logger.debug('Loaded markets: count=%s', len(rows))
        return rows

    def saveMarket(self, market_id, name, url, description, market_type, order_url, plugin_id=None):
        """Insert or update one shop atomically.

        @param market_id [int, None] Existing ID; None inserts a new shop.
        @param name [str] Nonempty shop name.
        @param url [str] Website URL or empty text.
        @param description [str] Plain text description.
        @param market_type [str] Shop or delivery category key.
        @param order_url [str] Order page URL template.
        @param plugin_id [str, None] Optional installed plugin manifest ID.
        @return [int] Persisted ID; missing update targets raise ValueError.
        """
        logger.debug('Saving market: id=%s name=%s', market_id, name)
        try:
            with self.db.transaction(require_idle=True, immediate=True):
                if market_id is None:
                    cursor = self.db.execute('INSERT INTO markets(name,url,description,type,order_url,plugin_id) VALUES(?,?,?,?,?,?)',
                                             (name, url, description, market_type, order_url, plugin_id))
                    market_id = cursor.lastrowid
                else:
                    cursor = self.db.execute('UPDATE markets SET name=?,url=?,description=?,type=?,order_url=?,plugin_id=? WHERE id=?',
                                             (name, url, description, market_type, order_url, plugin_id, market_id))
                    if cursor.rowcount != 1:
                        raise ValueError('Market no longer exists')
        except Exception:
            logger.exception('Market save failed: id=%s', market_id)
            raise
        logger.debug('Market saved: id=%s', market_id)
        return market_id

    def deleteMarket(self, market_id):
        """Delete one shop atomically without changing catalog links.

        @param market_id [int] Persisted shop ID.
        @return [None] Missing targets raise ValueError.
        """
        logger.debug('Deleting market: id=%s', market_id)
        try:
            with self.db.transaction(require_idle=True, immediate=True, foreign_keys=True):
                cursor = self.db.execute('DELETE FROM markets WHERE id=?', (market_id,))
                if cursor.rowcount != 1:
                    raise ValueError('Market no longer exists')
        except Exception:
            logger.exception('Market deletion failed: id=%s', market_id)
            raise
        logger.debug('Market deleted: id=%s', market_id)

    def loadSiUnits(self):
        """Read unit reference rows in persistent ID order.

        @return [list[tuple]] Rows: id, name, name_ru, marker, marker_ru, multiply, base_unit_id."""
        return self.db.select_all('SELECT id,name,name_ru,marker,marker_ru,multiply,base_unit_id FROM SI_UNITS ORDER BY id;')

    def loadSiUnitAliases(self):
        """Read editable alternate spellings grouped by their owning unit.

        @return [dict[int, tuple[str]]] Unit IDs mapped to aliases in deterministic text order.
        """
        result = {}
        for unit_id, marker in self.db.select_all('SELECT unit_id,marker FROM SI_UNIT_ALIASES ORDER BY unit_id,marker;'):
            result.setdefault(unit_id, []).append(marker)
        return {unit_id: tuple(markers) for unit_id, markers in result.items()}

    def assignBasicTypeIcons(self, assignments):
        """Persist an explicitly requested batch of basic type resource icons.

        @param assignments [list[tuple[str, int]]] Resource path and existing basic type ID.
        @return [None] Commit the batch atomically without changing unrelated reference fields.
        """
        with self.transaction():
            self.db.executemany('UPDATE BASIC_TYPES SET icon=? WHERE id=?', assignments)

    def saveUnitReferences(self, units, basic_types, aliases=None):
        """Commit reference rows and resolve temporary IDs in one transaction.

        @param units [list[tuple]] Validated seven-field SI rows; negative IDs identify pending rows.
        @param aliases [dict[int, tuple[str]], None] Alternate spellings per unit, including temporary IDs; None preserves saved aliases.
        @param basic_types [list[tuple]] Validated six-field type rows; negative IDs identify pending types.
        @return [None] Persist references or roll back all changes on failure.
        """
        import uuid
        with self.transaction(foreign_keys=True):
            unit_ids = {}
            type_ids = {}
            alias_links = []
            removed = {}
            for table, fields, rows in (
                    ('SI_UNITS', ('name', 'name_ru', 'marker', 'marker_ru', 'multiply'), units),
                    ('BASIC_TYPES', ('name', 'designator', 'icon'), basic_types)):
                existing = {row[0] for row in self.db.execute('SELECT id FROM ' + table)}
                retained = {row[0] for row in rows if row[0] is not None and row[0] > 0}
                if not retained <= existing:
                    raise ValueError('Reference data changed; reopen the dialog')
                removed[table] = existing - retained
                for record_id in retained:
                    self.db.execute('UPDATE ' + table + ' SET name=? WHERE id=?', (str(uuid.uuid4()), record_id))
                pending_links = []
                for record in rows:
                    if table == 'BASIC_TYPES':
                        record_id, *values, base_unit_id, alias_of_id = record
                    else:
                        record_id, *values, base_unit_id = record
                    if record_id is None or record_id < 0:
                        saved_id = self.db.execute('INSERT INTO ' + table + '(' + ','.join(fields) + ') VALUES (' +
                                                   ','.join('?' for _ in fields) + ')', values).lastrowid
                    else:
                        saved_id = record_id
                        self.db.execute('UPDATE ' + table + ' SET ' + ','.join(field + '=?' for field in fields) +
                                        ' WHERE id=?', (*values, record_id))
                    if table == 'SI_UNITS':
                        pending_links.append((saved_id, base_unit_id))
                        if record_id is not None:
                            unit_ids[record_id] = saved_id
                    if table == 'BASIC_TYPES':
                        if record_id is not None:
                            type_ids[record_id] = saved_id
                        alias_links.append((saved_id, alias_of_id))
                        self.db.execute('UPDATE BASIC_TYPES SET base_unit_id=? WHERE id=?',
                                        (unit_ids.get(base_unit_id, base_unit_id), saved_id))
                if table == 'SI_UNITS':
                    for saved_id, base_unit_id in pending_links:
                        self.db.execute('UPDATE SI_UNITS SET base_unit_id=? WHERE id=?',
                                        (unit_ids.get(base_unit_id, base_unit_id), saved_id))
            for saved_id, alias_of_id in alias_links:
                self.db.execute('UPDATE BASIC_TYPES SET alias_of_id=? WHERE id=?',
                                (type_ids.get(alias_of_id, alias_of_id), saved_id))
            for record_id in removed['BASIC_TYPES']:
                if record_id == 1 or self.db.execute(
                        'SELECT 1 FROM TYPES WHERE basic_type_id=? LIMIT 1', (record_id,)).fetchone():
                    raise ValueError('Cannot delete a basic type used by the catalog or its default type')
                self.db.execute('DELETE FROM BASIC_TYPES WHERE id=?', (record_id,))
            for record_id in removed['SI_UNITS']:
                self.db.execute('DELETE FROM SI_UNITS WHERE id=?', (record_id,))
            if aliases is not None:
                self.db.execute('DELETE FROM SI_UNIT_ALIASES')
                self.db.executemany('INSERT INTO SI_UNIT_ALIASES(unit_id,marker) VALUES (?,?)',
                                    [(unit_ids.get(unit_id, unit_id), marker)
                                     for unit_id, markers in aliases.items() for marker in markers])

    def deletePluginMetadata(self, plugin_id: str):
        """Delete a PLUGINS metadata row by string ID; keep projects and do not commit."""
        self.db.execute('DELETE FROM PLUGINS WHERE id=?', (plugin_id,))

    def switchPluginReferences(self, old_id: str, new_id: str):
        """Reassign project and directory links within the caller's transaction.

        @param old_id [str] Replaced manifest ID.
        @param new_id [str] Replacement manifest ID.
        """
        self.db.execute('UPDATE PROJECTS SET plugin_id=?,needs_reload=1 WHERE plugin_id=?', (new_id, old_id))
        if 'plugin_id' in {row[1] for row in self.db.table_info('markets')}:
            self.db.execute('UPDATE markets SET plugin_id=? WHERE plugin_id=?', (new_id, old_id))
        if 'tracking_plugin_id' in {row[1] for row in self.db.table_info('orders')}:
            self.db.execute('UPDATE orders SET tracking_plugin_id=? WHERE tracking_plugin_id=?', (new_id, old_id))


    def syncPluginMetadata(self, records: list):
        """Sync validated metadata dicts in the caller's transaction and flag changed installs."""
        stored = {row[0]: row for row in self.db.execute('SELECT ' + ','.join(PLUGIN_COLUMNS) + ' FROM PLUGINS')}
        for record in records:
            old = stored.pop(record['id'], None)
            values = self._pluginValues(record)
            if old != values:
                self.storePluginMetadata(record)
                if old is None or any(old[index] != values[index] for index in (1, 3, 4, 5)):
                    self.db.execute('UPDATE PROJECTS SET needs_reload=1 WHERE plugin_id=?', (record['id'],))
        for plugin_id in stored:
            self.deletePluginMetadata(plugin_id)


class Type:
    """Represent a catalog section, parent relationship and effective column settings.

    @attr recId [int] Internal section ID, retained for data operations.
    @attr basic_type_id [int] Selected basic component type.
    @attr scheme [DBScheme] Domain data access.
    @attr headers [Headers, None] Cached effective column settings."""
    def __init__(self, scheme: DBScheme, recId: int, name: str, path: str, parent, basic_type_id=None):
        """Create a section representation without modifying the database.

        @param scheme [DBScheme] Domain data access layer.
        @param recId [int] Internal section ID.
        @param name [str] Display name.
        @param path [str] Full stored section path.
        @param parent [Type, None] Parent section, or None for a root.
        @param basic_type_id [int, None] Explicit basic type, or inherit from parent/default.
        @return [None] Initialize section state."""
        self.recId = recId
        self.name = name
        self.path = path
        self.parent = parent
        self.parent_id = 0 if parent is None else parent.recId
        self.basic_type_id = (parent.basic_type_id if parent else 1) if basic_type_id is None else basic_type_id
        self.children = None
        self.scheme = scheme
        self.headers: Headers = None

    def __eq__(self, other):
        """Compare section identities.

        @param other [Type] Section to compare.
        @return [bool] Whether internal section IDs match."""
        return self.recId == other.recId
        # if type(other).__name__ == type(self).__name__:
        #     return self.recId == other.recID
        # return self.name == other

    def __repr__(self):
        """Represent a section by its user-facing name.

        @return [str] Section display name."""
        return self.name

    def __gt__(self, other):
        """Compare section names for sorting.

        @param other [Type] Section to compare.
        @return [bool] Whether this name sorts after the other name."""
        return self.name > other.name

    def __ge__(self, other):
        return self.name >= other.name

    def __le__(self, other):
        return self.name <= other.name

    def __lt__(self, other):
        return self.name < other.name

    def getChildren(self):
        if self.children is None:
            self.children = Types(self.scheme, self)
        return self.children

    def isChildren(self):
        if self.children is None:
            self.getChildren()
        return len(self.children) != 0

    def addChild(self, name, path):
        type = Type(self.scheme, 0, name, path, self)
        type = self.scheme.addType(type)
        if self.children is None:
            self.children.reload()
        else:
            self.children = Types(self.scheme, self)
        return type

    def appendExistChild(self, partId: int):
        self.scheme.chPartsType(partId, self.recId)

    def getHeaders(self):
        if self.headers is None:
            self.headers = Headers(self.scheme, self.recId)
        return self.headers

    def refreshHeaders(self):
        self.headers = Headers(self.scheme, self.recId)
        return self.headers

    def propagateHeaders(self):
        """Replace every descendant's column settings with this type's settings."""
        headers = self.refreshHeaders()
        fields = [name for name in HEADER_FLD_NAMES if name not in ("id", "type_id")]
        # Include lazy defaults, so missing source rows also overwrite child overrides.
        settings = [tuple(headers[name][field] for field in fields)
                    for name in ELEMENT_FLD_NAMES[2:]]
        descendants = []
        pending = list(self.getChildren())
        while pending:
            child = pending.pop()
            descendants.append(child)
            pending.extend(child.getChildren())

        conn = self.scheme.db
        with conn.transaction():
            for child in descendants:
                conn.execute("DELETE FROM HEADERS WHERE type_id = ?", (child.recId,))
                conn.executemany(
                    "INSERT INTO HEADERS (type_id, {}) VALUES ({})".format(
                        ", ".join(fields), ", ".join("?" for _ in range(len(fields) + 1))),
                    [(child.recId,) + values for values in settings])
        for child in descendants:
            child.refreshHeaders()
        return len(descendants)

    def rename(self, new_name):
        self.scheme.updateType(self.recId, new_name, self.path)
        self.name = new_name


class Types:
    def __init__(self, scheme: DBScheme, parent: Type = None):
        self.scheme = scheme
        self.cursor = None
        self.typesAr = []
        self.IterAr = []
        # self.parentObj = parent_obj
        self.parent: Type = parent
        self.index = 0
        self.reload()

    def reload(self):
        self.typesAr = []
        self.IterAr = []

        parentId = 0
        if self.parent is not None:
            parentId = str(self.parent.recId)

        for row in self.scheme.loadTypes(parentId):

            theType = Type(self.scheme, row[0], row[1], row[2], self.parent, row[4])
            self.typesAr.append(theType)

    def __len__(self):
        return len(self.typesAr)

    def __iter__(self):
        self.index = 0
        self.IterAr = []
        for item in sorted(self.typesAr):
            self.IterAr.append(item)
        return self

    def __next__(self) -> Type:
        if self.index < len(self.IterAr):
            res = self.IterAr[self.index]
            self.index += 1
            return res
        else:
            self.IterAr = []
            raise StopIteration

    def __getitem__(self, index):
        if type(index) == int:
            return self.typesAr[index]
        else:
            for theType in self.typesAr:
                if theType.name == index:
                    return theType
            raise IndexError

    def getNodeById(self, db_id):
        for theType in self.typesAr:
            if theType.recId == db_id:
                return theType
        raise IndexError

    # def getByName(self, name) -> Type:
    #     for theType in self.typesAr:
    #         if theType.name == name:
    #             return theType
    #     return None

    def addNode(self, name, basic_type_id=None) -> Type:
        thePath = self.parent.path + " " + name if self.parent is not None else name
        theType = Type(self.scheme, 0, name, thePath, self.parent, basic_type_id)
        theType = self.scheme.addType(theType)
        bisect.insort(self.typesAr, theType)
        # self.typesAr.append(theType)
        # self.typesAr.insort = sorted(self.typesAr)
        return theType

    def addNodeByPath(self, name) -> Type:
        path = self.parent.path + " " + name if self.parent is not None else name
        # parentId = 0 if self.parent is None else self.parent.recId
        theType = Type(self.scheme, 0, name, path, self.parent)
        theType = self.scheme.addType(theType)
        # self.typesAr.append(theType)
        bisect.insort(self.typesAr, theType)
        return theType

    def deleteNode(self, theType: Type):
        if theType in self.typesAr:
            # self.scheme.
            pass


# ---------------------------------------------------------------------------------------------
#   DB upgrade steps. MIGRATIONS[n] upgrades a DB from version n-1 to n.
#   Write steps so that re-running them is harmless (check before ALTER etc.).
# ---------------------------------------------------------------------------------------------

def _migrate_to_2(scheme: DBScheme):
    """v2: HEADERS.position (visual column order, icon column first) and ENVIRONMENT defaults."""
    columns = [row[1] for row in scheme.db.table_info(HEADER_TABLE_NAME)]
    if columns and "position" not in columns:
        scheme.db.exec("ALTER TABLE " + HEADER_TABLE_NAME + " ADD COLUMN position INTEGER;")
        for position, field_name in enumerate(defaultColumnOrder()):
            scheme.db.exec_insert("UPDATE " + HEADER_TABLE_NAME + " SET position = ? WHERE field_name = ?;",
                                  (position, field_name))
    if scheme.getEnvironment(ENV_ICONS_PATH) is None:
        scheme.setEnvironment(ENV_ICONS_PATH, ENVIRONMENT_DEFAULTS[ENV_ICONS_PATH])


def _migrate_to_3(scheme: DBScheme):
    """v3: TYPES.icon, the default part icon chosen for a section."""
    columns = [row[1] for row in scheme.db.table_info(TYPES_TABLE_NAME)]
    if columns and "icon" not in columns:
        scheme.db.exec("ALTER TABLE " + TYPES_TABLE_NAME + " ADD COLUMN icon TEXT;")


def _migrate_to_4(scheme: DBScheme):
    """v4: currency has TEXT affinity; preserve NULL and cast existing values."""
    conn = scheme.db
    columns = conn.table_info('PARTS')
    currency = next(row for row in columns if row[1] == 'currency')
    if currency[2].upper() == 'TEXT':
        return
    sql = conn.table_definition('PARTS')
    sql, count = re.subn(r'\bcurrency\s+TXT\b', 'currency TEXT', sql, flags=re.IGNORECASE)
    if count != 1:
        raise RuntimeError('Unexpected PARTS.currency declaration')
    create_sql = re.sub(r'^(CREATE\s+TABLE\s+)(?:"PARTS"|PARTS)\b',
                        r'\1PARTS_currency_v4', sql, count=1, flags=re.IGNORECASE)
    objects = conn.schema_objects('PARTS')
    sequence = conn.sequence_value('PARTS')
    names = ', '.join('"' + row[1].replace('"', '""') + '"' for row in columns)
    values = ', '.join('CAST(currency AS TEXT)' if row[1] == 'currency' else
                       '"' + row[1].replace('"', '""') + '"' for row in columns)
    foreign_keys = conn.get_foreign_keys()
    conn.commit()
    conn.set_foreign_keys(False)
    try:
        conn.begin(immediate=True)
        existing_violations = conn.foreign_key_violations()
        conn.execute(create_sql)
        conn.execute('INSERT INTO PARTS_currency_v4 (' + names + ') SELECT ' + values + ' FROM PARTS')
        conn.execute('DROP TABLE PARTS')
        conn.execute('ALTER TABLE PARTS_currency_v4 RENAME TO PARTS')
        for object_sql in objects:
            conn.execute(object_sql)
        if sequence is not None:
            conn.preserve_sequence('PARTS', sequence)
        if conn.foreign_key_violations() - existing_violations:
            raise RuntimeError('Foreign key violations after currency migration')
        conn.execute("UPDATE ENVIRONMENT SET value='4' WHERE name=?", (ENV_DB_VERSION,))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.set_foreign_keys(foreign_keys)


def _legacyProjectUri(value, db_file):
    """Retain existing URIs; resolve old relative paths against the database folder."""
    if not value or urllib.parse.urlsplit(value).scheme:
        return value
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path(db_file).absolute().parent / path
    return path.absolute().as_uri()


def _migrate_to_5(scheme: DBScheme):
    """v5: URI-based projects, imported positions, and removable stock matches."""
    conn = scheme.db
    conn.commit()
    foreign_keys = conn.get_foreign_keys()
    conn.set_foreign_keys(False)
    try:
        with conn.transaction():
            conn.begin(immediate=True)
            violations = conn.foreign_key_violations()
            columns = {row[1] for row in conn.table_info('PROJECTS')}
            if "schematic_path" in columns:
                objects = conn.schema_objects('PROJECTS')
                sequence = conn.sequence_value('PROJECTS')
                conn.execute(PROJECTS_TABLE_SQL.replace("PROJECTS (", "PROJECTS_v5 (", 1))
                for project_id, name, description, path in conn.execute(
                        "SELECT id, name, descr, schematic_path FROM PROJECTS;").fetchall():
                    conn.execute("INSERT INTO PROJECTS_v5(id, name, descr, source_uri) VALUES (?, ?, ?, ?);",
                                 (project_id, name, description, _legacyProjectUri(path, scheme.db.dbPath)))
                conn.execute("DROP TABLE PROJECTS;")
                conn.execute("ALTER TABLE PROJECTS_v5 RENAME TO PROJECTS;")
                if sequence is not None:
                    conn.preserve_sequence('PROJECTS', sequence)
                for sql in objects:
                    conn.execute(sql)
            else:
                conn.execute(PROJECTS_TABLE_SQL)
            _createProjectImportTables(conn)
            if conn.foreign_key_violations() - violations:
                raise RuntimeError("Foreign key violations after project import migration")
            # The schema and version must commit together, without connector helpers.
            conn.execute("UPDATE ENVIRONMENT SET value='5' WHERE name=?;", (ENV_DB_VERSION,))
    finally:
        conn.set_foreign_keys(foreign_keys)


def _migrate_to_6(scheme: DBScheme):
    """v6: installed plugin metadata and its declared functional type."""
    conn = scheme.db
    conn.commit()
    with conn.transaction():
        conn.begin(immediate=True)
        conn.execute(PLUGINS_TABLE_SQL)
        conn.execute("UPDATE ENVIRONMENT SET value='6' WHERE name=?", (ENV_DB_VERSION,))


def _migrate_to_7(scheme: DBScheme):
    """v7: basic component types, key columns and persisted project table widths."""
    conn = scheme.db
    conn.commit()
    foreign_keys = conn.get_foreign_keys()
    try:
        with conn.transaction(foreign_keys=False, immediate=True):
            conn.execute(BASIC_TYPES_TABLE_SQL)
            conn.executemany("INSERT OR IGNORE INTO BASIC_TYPES(id,name,designator) VALUES(?,?,?)", BASIC_TYPE_ROWS)
            violations = conn.foreign_key_violations()
            added_basic_type = 'basic_type_id' not in {row[1] for row in conn.table_info('TYPES')}
            if added_basic_type:
                conn.execute("ALTER TABLE TYPES ADD COLUMN basic_type_id INTEGER NOT NULL DEFAULT 1 REFERENCES BASIC_TYPES(id)")
            header_columns = {row[1] for row in conn.table_info('HEADERS')}
            if header_columns and 'is_key' not in header_columns:
                conn.execute("ALTER TABLE HEADERS ADD COLUMN is_key BOOLEAN")
            conn.execute(PROJECT_COLUMN_WIDTHS_SQL)
            rows = conn.select_all("SELECT id,name,parent_id FROM TYPES;")
            by_id = {row[0]: row for row in rows}
            english = {name.casefold(): key for key, name, _ in BASIC_TYPE_ROWS}
            def resolve(section_id, visited):
                if section_id not in by_id or section_id in visited:
                    return 1
                _, name, parent_id = by_id[section_id]
                known = BASIC_TYPE_ALIASES.get(name.strip().casefold(), english.get(name.strip().casefold()))
                return known if known else resolve(parent_id, visited | {section_id})
            if added_basic_type:
                conn.executemany("UPDATE TYPES SET basic_type_id=? WHERE id=?;",
                                 [(resolve(row[0], set()), row[0]) for row in rows])
            if conn.foreign_key_violations() - violations:
                raise RuntimeError("Foreign key violations after catalog migration")
            conn.execute("UPDATE ENVIRONMENT SET value='7' WHERE name=?", (ENV_DB_VERSION,))
    finally:
        conn.set_foreign_keys(foreign_keys)


def _migrate_to_8(scheme: DBScheme):
    """Migrate version 7 to version 8 with SI references and plugin launch fields.

    Start an immediate transaction before DDL; commit schema and version together or roll both back.

    @param scheme [DBScheme] Connected version 7 database with no pending transaction.
    @return [None] No value is returned."""
    with scheme.db.transaction(require_idle=True, immediate=True):
        _createSiUnits(scheme.db)
        _createPluginApplications(scheme.db)
        scheme.db.execute("UPDATE ENVIRONMENT SET value='8' WHERE name=?", (ENV_DB_VERSION,))


def _migrate_to_9(scheme: DBScheme):
    """Link prefixed SI units and basic types to their base units atomically.

    @param scheme [DBScheme] Connected version 8 database with no pending transaction.
    @return [None] Commit both reference columns, initial links and schema version together.
    """
    with scheme.db.transaction(require_idle=True, immediate=True):
        _createUnitLinks(scheme.db)
        scheme.db.execute("UPDATE ENVIRONMENT SET value='9' WHERE name=?", (ENV_DB_VERSION,))


def _migrate_to_10(scheme: DBScheme):
    """Add self-referencing basic type aliases atomically.

    @param scheme [DBScheme] Connected version 9 database with no pending transaction.
    @return [None] Commit the alias column and schema version together.
    """
    with scheme.db.transaction(require_idle=True, immediate=True):
        _createBasicTypeAliases(scheme.db)
        scheme.db.execute("UPDATE ENVIRONMENT SET value='10' WHERE name=?", (ENV_DB_VERSION,))


def _migrate_to_11(scheme: DBScheme):
    """Add editable SI aliases and initial full resistance spellings atomically.

    @param scheme [DBScheme] Connected version 10 database with no pending transaction.
    @return [None] Commit alias table, seed rows and version together; failures roll back the whole step.
    """
    with scheme.db.transaction(require_idle=True, immediate=True):
        _createSiUnitAliases(scheme.db)
        scheme.db.execute("UPDATE ENVIRONMENT SET value='11' WHERE name=?", (ENV_DB_VERSION,))


def _migrate_to_12(scheme: DBScheme):
    """Replace BOM flags with grouped quantities while preserving links and internal IDs.

    @param scheme [DBScheme] Connected database, normally at version 11.
    @return [None] Atomically rebuild components and links; excluded BOM rows are removed.
    """
    from ElData.ElDBDataProj import groupedComponents
    conn = scheme.db
    if 'in_bom' not in {row[1] for row in conn.table_info('PROJECT_COMPONENTS')}:
        return
    previous_fk = conn.get_foreign_keys()
    try:
        with conn.transaction(require_idle=True, foreign_keys=False, immediate=True):
            violations = conn.foreign_key_violations()
            sequence = conn.sequence_value('PROJECT_COMPONENTS') or 0
            names = [row[1] for row in conn.table_info('PROJECT_COMPONENTS')]
            old_rows = [dict(zip(names, row)) for row in conn.execute('SELECT * FROM PROJECT_COMPONENTS').fetchall()]
            matches = {row[0]: row for row in conn.execute('SELECT * FROM PROJECT_COMPONENT_MATCHES').fetchall()}
            conn.execute('DROP TABLE PROJECT_COMPONENT_MATCHES')
            conn.execute('ALTER TABLE PROJECT_COMPONENTS RENAME TO PROJECT_COMPONENTS_V11')
            _createProjectImportTables(conn)
            for project_id in sorted({row['project_id'] for row in old_rows}):
                originals = [row for row in old_rows if row['project_id'] == project_id]
                for row in groupedComponents(originals):
                    conn.execute('INSERT INTO PROJECT_COMPONENTS(id,project_id,' + ','.join(COMPONENT_FIELDS) +
                                 ') VALUES (' + ','.join('?' for _ in range(len(COMPONENT_FIELDS)+2)) + ')',
                                 (row['id'], project_id, *(row[field] for field in COMPONENT_FIELDS)))
                    members = set(json.loads(row['properties_json'])['source_external_ids'])
                    links = [matches[item['id']] for item in originals
                             if item['external_id'] in members and item['id'] in matches]
                    if links:
                        link = links[0]
                        review = int(any(item[2] for item in links) or len({item[1] for item in links}) > 1)
                        conn.execute('INSERT INTO PROJECT_COMPONENT_MATCHES VALUES (?,?,?,?)',
                                     (row['id'], link[1], review, link[3]))
            highwater = max((row['id'] for row in old_rows), default=0)
            conn.preserve_sequence('PROJECT_COMPONENTS', max(highwater, sequence))
            conn.execute('DROP TABLE PROJECT_COMPONENTS_V11')
            if conn.foreign_key_violations() - violations:
                raise RuntimeError('Foreign key violations after quantity migration')
            conn.execute("UPDATE ENVIRONMENT SET value='12' WHERE name=?", (ENV_DB_VERSION,))
    finally:
        conn.set_foreign_keys(previous_fk)


def _migrate_to_13(scheme):
    """Add unified reservation/shortage storage, retaining earlier reservation snapshots.

    @param scheme [DBScheme] Connected version 12 schema or an earlier reservation layout.
    @return [None] Commit the schema extension; migration runner records its version.
    """
    logger.debug('Starting unified project reservation schema initialization')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            _createReservationTables(scheme.db)
    except Exception:
        logger.exception('Unified project reservation schema initialization failed')
        raise
    logger.debug('Unified project reservation schema initialization complete')


def _migrate_to_14(scheme):
    """Add persisted local component ignore state, defaulting to active.

    @param scheme [DBScheme] Connected version 13 database.
    @return [None] Atomically add the column and record the new version.
    """
    with scheme.db.transaction(require_idle=True, immediate=True):
        if 'ignored' not in {row[1] for row in scheme.db.table_info('PROJECT_COMPONENTS')}:
            scheme.db.execute('ALTER TABLE PROJECT_COMPONENTS ADD COLUMN ignored '
                              'INTEGER NOT NULL DEFAULT 0 CHECK(ignored IN (0,1))')
        scheme.db.execute("UPDATE ENVIRONMENT SET value='14' WHERE name=?", (ENV_DB_VERSION,))


def _migrate_to_15(scheme):
    """Add catalog timestamps and the Auto SI setting without rewriting user headers.

    @param scheme [DBScheme] Connected version 14 database.
    @return [None] Atomically add missing columns and record version 15.
    """
    logger.debug('Starting catalog timestamp and Auto SI schema migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            for table, fields in (('PARTS', ('created_at', 'modified_at')), ('HEADERS', ('auto_si',))):
                existing = {row[1] for row in scheme.db.table_info(table)}
                if not existing:
                    logger.debug('Skipping absent migration table: table=%s', table)
                    continue
                for field in fields:
                    if field not in existing:
                        definition = 'BOOLEAN' if field == 'auto_si' else 'TEXT'
                        scheme.db.execute('ALTER TABLE ' + table + ' ADD COLUMN ' + field + ' ' + definition)
                        logger.debug('Added catalog column: table=%s field=%s', table, field)
                    else:
                        logger.debug('Keeping existing catalog column: table=%s field=%s', table, field)
            scheme.db.execute("UPDATE ENVIRONMENT SET value='15' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Catalog timestamp and Auto SI schema migration failed')
        raise
    logger.debug('Catalog timestamp and Auto SI schema migration complete; user headers preserved')


def _migrate_to_16(scheme):
    """Create the shop directory and record its version in one transaction.

    @param scheme [DBScheme] Connected version 15 database.
    @return [None] Preserve existing data and commit schema version 16.
    """
    logger.debug('Starting markets schema migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            scheme.db.execute(MARKETS_TABLE_SQL)
            scheme.db.execute("UPDATE ENVIRONMENT SET value='16' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Markets schema migration failed')
        raise
    logger.debug('Markets schema migration complete')


def _migrate_to_17(scheme):
    """Add persistent shop orders with their creation dates atomically.

    @param scheme [DBScheme] Connected version 16 database.
    @return [None] Commit the orders table and version 17 together.
    """
    logger.debug('Starting orders schema migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            scheme.db.execute(ORDERS_TABLE_SQL)
            scheme.db.execute("UPDATE ENVIRONMENT SET value='17' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Orders schema migration failed')
        raise
    logger.debug('Orders schema migration complete')


def _migrate_to_18(scheme):
    """Add shop types and order page templates without changing saved shop fields.

    @param scheme [DBScheme] Connected version 17 database.
    @return [None] Commit new columns, default shop categories and schema version together.
    """
    logger.debug('Starting market type and order URL migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            columns = {row[1] for row in scheme.db.table_info('markets')}
            if 'type' not in columns:
                scheme.db.execute("ALTER TABLE markets ADD COLUMN type TEXT NOT NULL DEFAULT 'shop'")
            if 'order_url' not in columns:
                scheme.db.execute("ALTER TABLE markets ADD COLUMN order_url TEXT NOT NULL DEFAULT ''")
            scheme.db.execute("UPDATE markets SET type='shop' WHERE type IS NULL OR trim(type)=''")
            scheme.db.execute("UPDATE ENVIRONMENT SET value='18' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Market type and order URL migration failed')
        raise
    logger.debug('Market type and order URL migration complete')


def _migrate_to_19(scheme):
    """Preserve existing orders while adding optional stock links and purchase snapshots.

    @param scheme [DBScheme] Connected version 18 database.
    @return [None] Commit both columns and version together; repeated calls are safe.
    """
    logger.debug('Starting ordered part migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            columns = {row[1] for row in scheme.db.table_info('orders')}
            if 'part_id' not in columns:
                scheme.db.execute('ALTER TABLE orders ADD COLUMN part_id INTEGER REFERENCES PARTS(id) ON DELETE SET NULL')
            if 'part_data' not in columns:
                scheme.db.execute("ALTER TABLE orders ADD COLUMN part_data TEXT NOT NULL DEFAULT '{}'")
            scheme.db.execute("UPDATE ENVIRONMENT SET value='19' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Ordered part migration failed')
        raise
    logger.debug('Ordered part migration complete')


def _migrate_to_20(scheme):
    """Add positive order quantities and fill missing legacy part snapshots atomically.

    @param scheme [DBScheme] Connected version 19 database.
    @return [None] Preserve existing snapshots and orders; repeated calls are safe.
    """
    logger.debug('Starting order quantity migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            if 'quantity' not in {row[1] for row in scheme.db.table_info('orders')}:
                scheme.db.execute("ALTER TABLE orders ADD COLUMN quantity INTEGER NOT NULL DEFAULT 1 "
                                  "CHECK(typeof(quantity)='integer' AND quantity>0)")
            for order_id, part_id, snapshot in scheme.db.execute('SELECT id,part_id,part_data FROM orders').fetchall():
                if part_id is not None and not json.loads(snapshot):
                    row = scheme.db.execute('SELECT ' + ','.join(ELEMENT_FLD_NAMES[1:]) + ' FROM PARTS WHERE id=?',
                                            (part_id,)).fetchone()
                    if row is not None:
                        scheme.db.execute('UPDATE orders SET part_data=? WHERE id=?',
                                          (json.dumps(dict(zip(ELEMENT_FLD_NAMES[1:], row)), ensure_ascii=False), order_id))
            scheme.db.execute("UPDATE ENVIRONMENT SET value='20' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Order quantity migration failed')
        raise
    logger.debug('Order quantity migration complete')


def _migrate_to_21(scheme):
    """Fill missing legacy order properties from linked cards without replacing entered values.

    @param scheme [DBScheme] Connected version 20 database.
    @return [None] Commit snapshot backfill and version together; leave order quantities and sources intact.
    """
    logger.debug('Starting legacy order property backfill')
    updated = 0
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            fields = ELEMENT_FLD_NAMES[1:]
            rows = scheme.db.execute('SELECT o.id,o.part_data,' + ','.join('p.' + field for field in fields) +
                                     ' FROM orders o JOIN PARTS p ON p.id=o.part_id').fetchall()
            for order_id, snapshot, *values in rows:
                try:
                    data = json.loads(snapshot or '{}')
                except (ValueError, TypeError):
                    logger.warning('Skipping invalid legacy order snapshot: order=%s', order_id, exc_info=True)
                    continue
                if data is None:
                    data = {}
                if not isinstance(data, dict):
                    logger.warning('Skipping non-object legacy order snapshot: order=%s', order_id)
                    continue
                original = dict(data)
                for field, value in zip(fields, values):
                    if (field not in data or data[field] is None or data[field] == ''
                            or (field == 'type_id' and data[field] == 0)):
                        data[field] = value
                if data != original:
                    scheme.db.execute('UPDATE orders SET part_data=? WHERE id=?',
                                      (json.dumps(data, ensure_ascii=False), order_id))
                    updated += 1
                    logger.debug('Legacy order properties copied: order=%s section=%s', order_id, data.get('type_id'))
            scheme.db.execute("UPDATE ENVIRONMENT SET value='21' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Legacy order property backfill failed')
        raise
    logger.debug('Legacy order property backfill complete: updated=%s', updated)


def _migrate_to_22(scheme):
    """Add an optional tracking number to all orders.

    @param scheme [DBScheme] Connected version 21 database.
    @return [None] Commit the column and version together without modifying existing order data.
    """
    logger.debug('Starting order tracking number migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            if 'tracking_number' not in {row[1] for row in scheme.db.table_info('orders')}:
                scheme.db.execute("ALTER TABLE orders ADD COLUMN tracking_number TEXT NOT NULL DEFAULT ''")
            scheme.db.execute("UPDATE ENVIRONMENT SET value='22' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Order tracking number migration failed')
        raise
    logger.debug('Order tracking number migration complete')


def _migrate_to_23(scheme):
    """Add an optional description to orders.

    @param scheme [DBScheme] Connected version 22 database.
    @return [None] Commit the new column and schema version atomically.
    """
    logger.debug('Starting order description migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            if 'description' not in {row[1] for row in scheme.db.table_info('orders')}:
                scheme.db.execute("ALTER TABLE orders ADD COLUMN description TEXT NOT NULL DEFAULT ''")
            scheme.db.execute("UPDATE ENVIRONMENT SET value='23' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Order description migration failed')
        raise
    logger.debug('Order description migration complete')


def _migrate_to_24(scheme):
    """Add the optional plugin and carrier links. @param scheme [DBScheme] Version 23 database."""
    logger.debug('Starting shipment tracking migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            if 'plugin_id' not in {row[1] for row in scheme.db.table_info('markets')}:
                scheme.db.execute('ALTER TABLE markets ADD COLUMN plugin_id TEXT')
            if 'delivery_market_id' not in {row[1] for row in scheme.db.table_info('orders')}:
                scheme.db.execute('ALTER TABLE orders ADD COLUMN delivery_market_id INTEGER '
                                  'REFERENCES markets(id) ON DELETE SET NULL')
            scheme.db.execute("UPDATE ENVIRONMENT SET value='24' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Shipment tracking migration failed')
        raise
    logger.debug('Shipment tracking migration complete')


def _migrate_to_25(scheme):
    """Store the tracker directly on orders. @param scheme [DBScheme] Version 24 database."""
    from ElConstants import MARKET_TYPE_DELIVERY
    logger.debug('Starting direct shipment plugin migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            if 'tracking_plugin_id' not in {row[1] for row in scheme.db.table_info('orders')}:
                scheme.db.execute('ALTER TABLE orders ADD COLUMN tracking_plugin_id TEXT')
                scheme.db.execute("UPDATE orders SET tracking_plugin_id=(SELECT NULLIF(markets.plugin_id, '') "
                                  'FROM markets WHERE markets.id=orders.delivery_market_id AND markets.type=?) '
                                  'WHERE delivery_market_id IS NOT NULL', (MARKET_TYPE_DELIVERY,))
            scheme.db.execute("UPDATE ENVIRONMENT SET value='25' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Direct shipment plugin migration failed')
        raise
    logger.debug('Direct shipment plugin migration complete')


def _migrate_to_26(scheme):
    """Add the optional delivery card ID. @param scheme [DBScheme] Version 25 database."""
    logger.debug('Starting delivery ID migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            if 'delivery_id' not in {row[1] for row in scheme.db.table_info('orders')}:
                scheme.db.execute("ALTER TABLE orders ADD COLUMN delivery_id TEXT NOT NULL DEFAULT ''")
            scheme.db.execute("UPDATE ENVIRONMENT SET value='26' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Delivery ID migration failed')
        raise
    logger.debug('Delivery ID migration complete')


def _migrate_to_27(scheme):
    """Persist project closure. @param scheme [DBScheme] Version 26 database."""
    logger.debug('Starting project closure migration')
    try:
        with scheme.db.transaction(require_idle=True, immediate=True):
            _ensureProjectClosedColumn(scheme.db)
            scheme.db.execute("UPDATE ENVIRONMENT SET value='27' WHERE name=?", (ENV_DB_VERSION,))
    except Exception:
        logger.exception('Project closure migration failed')
        raise
    logger.debug('Project closure migration complete')


MIGRATIONS = {
    2: _migrate_to_2,
    3: _migrate_to_3,
    4: _migrate_to_4,
    5: _migrate_to_5,
    6: _migrate_to_6,
    7: _migrate_to_7,
    8: _migrate_to_8,
    9: _migrate_to_9,
    10: _migrate_to_10,
    11: _migrate_to_11,
    12: _migrate_to_12,
    13: _migrate_to_13,
    14: _migrate_to_14,
    15: _migrate_to_15,
    16: _migrate_to_16,
    17: _migrate_to_17,
    18: _migrate_to_18,
    19: _migrate_to_19,
    20: _migrate_to_20,
    21: _migrate_to_21,
    22: _migrate_to_22,
    23: _migrate_to_23,
    24: _migrate_to_24,
    25: _migrate_to_25,
    26: _migrate_to_26,
    27: _migrate_to_27,
}


class BaseHeader:
    """Store generic column settings as named values without persistence.

    @attr __dict__ [dict] Settings matching HEADER_FLD_NAMES.
    """
    def __init__(self):
        """Initialize empty settings by SQL type. @return [None]."""
        for key in HEADER_FLD_NAMES:
            if key != "id":
                if HEADER_FIELDS[key] == "BOOLEAN":
                    self.__dict__[key] = False
                elif HEADER_FIELDS[key] == "INTEGER":
                    self.__dict__[key] = 0
                else:
                    self.__dict__[key] = ""

    def setFields(self, el):
        """Leave generic settings unchanged. @param el [list,tuple] Header row. @return [None]."""
        pass

    def getFields(self):
        """List declared field names. @return [tuple[str]] Header setting names."""
        hds_dict: dict = {}
        for fldName in HEADER_FLD_NAMES:
            hds_dict[fldName] = self.__dict__[fldName]
        return tuple(hds_dict)

    def __getitem__(self, index):
        """Read a header setting by name or schema-column position.

        @param index [str, int] Known field name or position in HEADER_FLD_NAMES.
        @return [object] Stored effective setting."""
        if type(index) == int:
            return self.__dict__[HEADER_FLD_NAMES[index]]
        else:
            return self.__dict__[index]

    def __setitem__(self, index, value):
        # def setFiled(self, name, value):
        """Edit a setting and mark only that field for persistence.

        @param index [str, int] Known header field name or schema-column position.
        @param value [object] New value appropriate for the header field.
        """
        if type(index) == int:
            index = HEADER_FLD_NAMES[index]
        self.__dict__[index] = value

    def save(self):
        """Keep generic settings in memory. @return [None]."""
        pass


class Header(BaseHeader):
    """Store one catalog column setting and its pending local edits.

    @attr scheme [DBScheme] Schema used to load or save the setting.
    @attr type_id [int] Catalog section whose effective setting is represented.
    @attr field_name [str] Catalog column name.
    @attr _key_explicit [bool] True for an explicit is_key value; False preserves SQL NULL and the basic-type default.
    @attr changedFields [set[str]] Locally edited fields pending save."""
    def __init__(self, scheme: DBScheme, type_id, field_name):
        """Initialize defaults for one effective column setting.

        @param scheme [DBScheme, None] Domain query layer; None uses generic defaults.
        @param type_id [int] Catalog section ID.
        @param field_name [str] Name from the header/part schema.
        @return [None] Create an unsaved, unmodified header."""
        super(Header, self).__init__()
        self.scheme = scheme
        self.id = -1
        # for key in HEADER_FLD_NAMES:
        #     if key != "id":
        #         if HEADER_FIELDS[key] == "BOOLEAN":
        #             self.__dict__[key] = False
        #         elif HEADER_FIELDS[key] == "INTEGER":
        #             self.__dict__[key] = 0
        #         else:
        #             self.__dict__[key] = ""

        self.changed = False
        self.changedFields = set()  # fields set since the last load/save: only they are written by save()
        self.type_id = type_id
        self.field_name = field_name
        self.position = defaultHeaderPosition(field_name)
        self.auto_si = field_name in ('units', 'reduced_val_units')
        self.is_key = field_name == (scheme.defaultKeyField(type_id) if scheme else "part_num")

        # False — значение не задано (NULL в БД), ключ определяется по умолчанию из базового типа.
        self._key_explicit = False

    def setFields(self, el):
        """Load persisted settings and retain default handling for unspecified keys.

        @param el [list, tuple] Header values in HEADER_FLD_NAMES order.
        @return [None] Populate the effective settings without marking edits."""
        for fldName in HEADER_FLD_NAMES:
            value = el[int(HEADER_FLD_NAMES.index(fldName))]
            if fldName == "is_key":
                self._key_explicit = value is not None
                if value is None:
                    continue
            if HEADER_FIELDS[fldName] == "BOOLEAN":
                self.__dict__[fldName] = True if value == 1 else False
            elif fldName == "position" and value in (None, ""):
                self.position = defaultHeaderPosition(self.field_name)
            elif HEADER_FIELDS[fldName] == "INTEGER":
                self.__dict__[fldName] = int(value)
            else:
                self.__dict__[fldName] = value

    def getFields(self) -> dict:
        """Serialize header values, preserving an unspecified default key flag.

        @return [dict] Values keyed by HEADER_FLD_NAMES."""
        hds_dict: dict = {}
        for fldName in HEADER_FLD_NAMES:
            hds_dict[fldName] = (None if fldName == "is_key" and not self._key_explicit
                                 else self.__dict__[fldName])
        return hds_dict

    # def __getitem__(self, index):
    #     """Read a header setting by name or schema-column position.
    #
    #     @param index [str, int] Known field name or position in HEADER_FLD_NAMES.
    #     @return [object] Stored effective setting."""
    #     if type(index) == int:
    #         return self.__dict__[HEADER_FLD_NAMES[index]]
    #     else:
    #         return self.__dict__[index]

    def __setitem__(self, index, value):
        # def setFiled(self, name, value):
        """Edit a setting and mark only that field for persistence.

        @param index [str, int] Known header field name or schema-column position.
        @param value [object] New value appropriate for the header field.
        @return [None] Mark the setting as changed."""
        if type(index) == int:
            index = HEADER_FLD_NAMES[index]
        self.__dict__[index] = value
        if index == "is_key":
            self._key_explicit = True
        self.changed = True
        self.changedFields.add(index)

    def save(self):
        """Persist only changed settings so unrelated inherited/edited fields remain intact.

        @return [None] Insert a local override or update changed columns and clear pending edits."""
        if self.changed:
            logger.debug('Saving catalog header: type_id=%s field=%s settings=%s',
                         self.type_id, self.field_name, sorted(self.changedFields))
            if self.id < 0:
                self.id = self.scheme.addHeader(self.getFields())
            else:
                fields = {"id": self.id}
                fields.update({name: self.__dict__[name] for name in self.changedFields if name != "id"})
                if len(fields) > 1:
                    self.scheme.updateHeader(fields)
        self.changed = False
        self.changedFields = set()


class Headers:
    """Resolve effective section column settings through the ancestor chain.

    @attr scheme [DBScheme] Domain query layer.
    @attr type_id [int] Selected catalog section.
    @attr headersAr [dict[str, Header]] Explicit or inherited settings cached by field name."""
    def __init__(self, scheme: DBScheme, type_id: int):
        """Load each column from the nearest ancestor defining it.

        @param scheme [DBScheme] Domain query layer.
        @param type_id [int] Catalog section ID for effective defaults and inherited settings.
        @return [None] Populate the effective header cache without writes."""
        self.scheme = scheme
        self.type_id: int = type_id
        self.headersAr = {}
        self.index = 0
        self.IterAr = []

        # Resolve each missing column from its nearest configured ancestor.
        # Inherited headers belong to the requested type: editing one inserts a
        # local override instead of updating the ancestor's database row.
        current_id = self.type_id
        visited = set()
        while current_id is not None and current_id not in visited:
            visited.add(current_id)
            for row in self.scheme.loadHeaders(current_id):
                fldName = row[HEADER_FLD_NAMES.index("field_name")]
                if fldName in self.headersAr:
                    continue
                hdr = Header(self.scheme, type_id, fldName)
                hdr.setFields(list(row))
                if current_id != self.type_id:
                    hdr.id = -1
                    hdr.type_id = self.type_id
                self.headersAr[fldName] = hdr
            parent = self.scheme.db.select_params(
                "SELECT parent_id FROM TYPES WHERE id = ?;", (current_id,)).fetchone()
            current_id = parent[0] if parent and parent[0] else None

    def __len__(self):
        """Count explicit or inherited settings currently cached.

        @return [int] Number of cached header columns."""
        return len(self.headersAr.keys())

    def __iter__(self):
        """Prepare iteration over the cached effective headers.

        @return [Headers] This collection with its iterator reset."""
        self.index = 0
        self.IterAr = []
        for item in self.headersAr.keys():
            self.IterAr.append(self.headersAr[item])
        return self

    def __next__(self) -> Header:
        """Read the next cached header during iteration.

        @return [Header] Next effective setting.
        @raise [StopIteration] No cached settings remain."""
        if self.index < len(self.IterAr):
            res = self.IterAr[self.index]
            self.index += 1
            return res
        else:
            self.IterAr = []
            raise StopIteration

    def __getitem__(self, field_name) -> Header:
        """Read an effective header and create a default setting when absent.

        @param field_name [str] Known catalog field name.
        @return [Header] Explicit, inherited or default header."""
        try:
            hdr = self.headersAr[field_name]
            return hdr

        except KeyError as e:
            if field_name not in ELEMENT_FLD_NAMES:
                raise e

            hdr = Header(self.scheme, self.type_id, field_name)
            if hdr["display"] == "":
                hdr["display"] = ELEMENT_FIELDS_DISPLAY[field_name]

            self.headersAr[field_name] = hdr
            return hdr

    def save(self):
        """Persist pending local header settings. @return [None]."""
        for hdrName in self.headersAr.keys():
            self.headersAr[hdrName].save()


def extToDocType(ext: str):
    if ext.lower() == "pdf":
        return DOC_TYPE_PDF
    elif ext.lower() == "jpg":
        return DOC_TYPE_JPG
    elif ext.lower() == "jpeg":
        return DOC_TYPE_JPG
    elif ext.lower() == "png":
        return DOC_TYPE_PNG
    elif ext.lower() == "text":
        return DOC_TYPE_TEXT
    elif ext.lower() == "txt":
        return DOC_TYPE_TEXT
    elif ext.lower() == "html":
        return DOC_TYPE_URL
    elif ext.lower() == "htm":
        return DOC_TYPE_URL
    return DOC_TYPE_DEFAULT


def getExt(filename) -> str:
    file_name, file_extension = os.path.splitext(filename)
    return str(file_extension)[1:]


def getTypeByExt(filename):
    ext = getExt(filename).lower()
    if ext == "pdf":
        return DOC_TYPE_PDF
    elif ext == "jpg":
        return DOC_TYPE_JPG
    elif ext == "jpeg":
        return DOC_TYPE_JPG
    elif ext == "png":
        return DOC_TYPE_PNG
    elif ext == "txt":
        return DOC_TYPE_TEXT
    elif ext == "text":
        return DOC_TYPE_TEXT
    else:
        return DOC_TYPE_DEFAULT


class Document:
    def __init__(self, scheme: DBScheme, parentPart):
        self.scheme: DBScheme = scheme
        self.id = -1
        self.type = None
        self.link = None
        self.parentId = None
        self.parent = parentPart    # Part object
        if self.parent is not None:
            self.parentId = parentPart.id

    def load(self, parent):
        self.parent = parent

    def getLink(self):
        return self.link

    def setLink(self, link):
        self.link = link

    def getType(self):
        return self.type

    def setType(self, type):
        self.type = type

    def getLinkExt(self):
        filename, file_extension = os.path.splitext(self.link)
        return file_extension[1:]

    def save(self):
        # TODO add save
        pass


class Documents:

    def __init__(self, scheme: DBScheme, parent):
        self.scheme: DBScheme = scheme
        self.parent = parent
        self.parentId = parent.id
        self.documentsAr = []

    def load(self, parentPart = None):
        parentObj = self.parent if parentPart is None else parentPart

        for doc in self.scheme.loadDocuments(parentObj.id):
            docObj = Document(self.scheme, parentObj)
            docObj.id = doc[0]
            docObj.parentId = doc[1]
            docObj.type = doc[2]
            docObj.link = doc[3]
            self.documentsAr.append(docObj)

    def __getitem__(self, id):
        for theDoc in self.documentsAr:
            if theDoc.id == id:
                return theDoc
        raise IndexError("Not found document with id {} attached to part {}".format(id, self.parent["part_num"]))

    def append(self, theDoc: Document):
        id = self.scheme.addDocument(theDoc.parentId,theDoc.type,theDoc.link)
        theDoc.id = id
        self.documentsAr.append(theDoc)
        return theDoc

    def delete(self, theDoc: Document):
        for doc in self.documentsAr:
            if doc.id == theDoc.id:
                self.documentsAr.remove(theDoc)
                self.scheme.delDocument(theDoc.id)
                return
        raise IndexError("Not found document with id {} attached to part {}".format(id, self.parent["part_num"]))


class Part:
    """
    -------------------------------------------------------------------
        Class Part. Represent main catalogs element - Electronic Part
    -------------------------------------------------------------------
    """
    def __init__(self, scheme: DBScheme, recId: int = -1):
        """Initialize the controller or data model with its owning widgets and catalog.

        @param scheme [DBScheme] scheme supplied by the caller.
        @param recId [int] recId supplied by the caller.
        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        self.id = recId
        self.scheme = scheme
        for key in PART_TBL_COLUMN_TYPES.keys():
            if key != "id":
                self.__dict__[key] = ""
        self.changed = False
        self.documents = None

    def getType(self):
        """Read the stock card section reference.

        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        typeId = self.__getitem__("type_id")

    def loadDatas(self):
        """Load stock fields from the schema into this card.

        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        if self.id <= 0:
            raise RuntimeError("Unknown parts ID. Cannot load data.")

        el = self.scheme.loadPart(self.id)
        f_names = list(PART_TBL_COLUMN_TYPES)

        for pos in range(0, len(el)):
            self.__setattr__(f_names[int(pos)], el[pos])

    def copyData(self, fl: dict):
        """Copy recognized stock fields into the card without issuing SQL.

        @param fl [dict[str, object]] fl supplied by the caller.
        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        allow_field = PART_TBL_COLUMN_TYPES.keys()
        for key in fl.keys():
            if key in allow_field:
                self.__dict__[key] = fl[key]
            else:
                logger.warning("Try to assign undefined parts field %", key)

    def __getitem__(self, index):
        """Return a stock field by its schema name.

        @param index [str] index supplied by the caller.
        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        return self.__dict__[index]

    def __setitem__(self, key, value):
        """Validate and assign a stock field, marking the card as modified.

        @param key [str] key supplied by the caller.
        @param value [object] value supplied by the caller.
        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        if value is None and PART_TBL_COLUMN_TYPES[key].strip() in ('REAL', 'INTEGER'):
            self.__dict__[key] = None
        elif PART_TBL_COLUMN_TYPES[key].strip() == "BOOLEAN" and type(value) == bool:
            self.__dict__[key] = value
        elif PART_TBL_COLUMN_TYPES[key].strip() == "INTEGER" and type(value) == int:
            self.__dict__[key] = value
        elif PART_TBL_COLUMN_TYPES[key].strip() == "TEXT" and type(value) == str:
            self.__dict__[key] = value
        elif PART_TBL_COLUMN_TYPES[key].strip() == "REAL" and (type(value) == int or type(value) == float):
            self.__dict__[key] = value
        else:
            raise ValueError("Incorrect parameter type for {}. got type {}".format(key, type(value)))
        self.changed = True

    def save(self, quantity_edit=False):
        """Normalize SI nominal fields and persist the modified stock card.

        @param quantity_edit [bool] True only for a changed quantity in the catalog UI.
        @return [None] Persist pending fields.
        """
        if self.changed:
            if quantity_edit:
                self.modified_at = datetime.now(timezone.utc).isoformat(timespec='microseconds')
                logger.debug('Catalog quantity changed: part_id=%s quantity=%s', self.id, self.quantity)
            els = {}
            for key in PART_TBL_COLUMN_TYPES.keys():
                els[key] = self.__dict__[key]
            from ElData.ElDBDataUnits import UnitsDataStore
            els = UnitsDataStore(self.scheme).normalizePart(els)
            self.scheme.updatePart(els)
            self.copyData(els)
            self.changed = False
            logger.debug('Catalog card saved: part_id=%s quantity_edit=%s', self.id, quantity_edit)

    def getID(self) -> int:
        """Return the internal stock card identifier.

        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        return self.id

    def getDocuments(self) -> Documents:
        """Load and return the stock card document collection.

        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        if self.documents is None:
            self.documents = Documents(self.scheme, self)
            self.documents.load()
        return self.documents

    def addDocument(self, file, type = DOC_TYPE_DEFAULT) -> Document:
        # filename, file_extension = os.path.splitext(file)
        # extToDocType(file_extension)
        # docType: int = type if type != DOC_TYPE_DEFAULT else extToDocType(file)
        """Attach a document to the currently selected stock card.

        @param file [str] file supplied by the caller.
        @param type [int] type supplied by the caller.
        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        theDoc = Document(self.scheme, self)
        theDoc.type = type if type != DOC_TYPE_DEFAULT else extToDocType(file)
        theDoc.link = file
        theDoc = self.documents.append(theDoc)
        # DocId = self.scheme.addDocument(self.id, docType, str(file))
        # # self.documents.load()
        # # self.documents[DocId]
        # self.documents
        return theDoc

    def removeDocument(self, theDoc: Document):
        """Remove a stock card document link.

        @param theDoc [object] theDoc supplied by the caller.
        @return [object, None] Requested data or completion of the documented catalog operation.
        """
        if theDoc.parentId == self.id:
            self.scheme.delDocument(theDoc.id)
        else:
            raise RuntimeError("Document id %s not found for current part %s ".format(theDoc.id,self.id))


class Parts:
    def __init__(self, scheme: DBScheme):
        self.scheme = scheme
        self.partsAr = []
        self.IterAr = []

    def append(self, thePart: Part):
        self.partsAr.append(thePart)

    def __len__(self):
        return len(self.partsAr)

    def __iter__(self):
        self.index = 0
        self.IterAr = []
        for item in self.partsAr:
            self.IterAr.append(item)
        return self

    def __next__(self) -> Part:
        if self.index < len(self.IterAr):
            res = self.IterAr[self.index]
            self.index += 1
            return res
        else:
            self.IterAr = []
            raise StopIteration

    def __getitem__(self, index):
        if type(index) == int:
            return self.partsAr[index]
        else:
            for thePart in self.partsAr:
                if thePart.part_num == index:
                    return thePart
            raise IndexError

    # def sort(self, fieldName: str, sortOrder: bool):
    #
    #     def sort_func(Item):
    #         retval = Item[fieldName]
    #         if retval is None:
    #             retval = ""
    #         else:
    #             retval = str(retval)
    #
    #         if self.cover_el.headers.get_header(column+1).is_num():
    #             if retval == "":
    #                 retval = 0
    #             else:
    #                 retval = retval.replace(",", ".")
    #                 # print("Sort as value |{}|".format(retval))
    #                 retval = float(retval)
    #
    #         return retval
    #
    #     self.partsAr.sort(reverse=sortOrder,
    #                       key = lambda partFld: partFld[fieldName].strip() if partFld[fieldName] is not None else "" )

    def getByID(self, idx) -> Part:
        for thePart in self.partsAr:
            if thePart.getID() == idx:
                return thePart
        raise IndexError


class DBFactory:

    def __init__(self, db_file: str, data_path: str = None):
        self.rootTypes = None
        self.db_file = db_file
        # Data folder: base for relative paths stored in the DB (icons). Defaults to the DB's folder.
        self.dataPath = os.path.abspath(data_path) if data_path else os.path.dirname(os.path.abspath(db_file))
        self.scheme: DBScheme = DBScheme(self.db_file)
        self.idPos = ELEMENT_FLD_NAMES.index("id")

        try:
            if not self.isDB():
                self.scheme.connect()
                self.scheme.createTables()
                self.scheme.db.commit()
            else:
                self.scheme.connect()
                self.scheme.migrate()
        except Exception:
            if self.scheme.db.isConnect():
                self.scheme.disconnect()
            raise

    def isDB(self) -> bool:
        return True if os.path.exists(self.db_file) else False

    def getIconsDir(self, create: bool = True) -> str:
        """Absolute icons folder: ENVIRONMENT.icons_path relative to the data folder.

        An empty setting is replaced with DEFAULT_ICONS_DIR and saved; the folder is created if missing.
        """
        iconsPath = self.scheme.getEnvironment(ENV_ICONS_PATH)
        if not iconsPath:
            iconsPath = DEFAULT_ICONS_DIR
            self.scheme.setEnvironment(ENV_ICONS_PATH, iconsPath)
            logger.info("Set ENVIRONMENT.%s = '%s'", ENV_ICONS_PATH, iconsPath)
        iconsPath = os.path.expanduser(iconsPath)
        if not os.path.isabs(iconsPath):
            iconsPath = os.path.join(self.dataPath, iconsPath)
        iconsPath = os.path.normpath(iconsPath)
        if create and not os.path.isdir(iconsPath):
            logger.info("Create icons folder %s", iconsPath)
            os.makedirs(iconsPath, exist_ok=True)
        return iconsPath

    def resolveIconPath(self, icon: str) -> str:
        """Full path of a part's icon: PARTS.icon is relative to the icons folder (absolute is kept)."""
        if not icon:
            return ""
        icon = os.path.expanduser(str(icon).strip())
        return icon if os.path.isabs(icon) else os.path.join(self.getIconsDir(create=False), icon)

    def getRootTypes(self):
        if self.rootTypes is None:
            self.rootTypes = Types(self.scheme)
        return self.rootTypes

    def appendType(self, name, parent: Type, basic_type_id=None) -> Type:
        typesList: Types = parent.getChildren() if parent is not None else self.getRootTypes()
        return typesList.addNode(name, basic_type_id)

    def createTypeByPath(self, path):
        pathAr = path.split()
        typesList: Types = self.getRootTypes()
        theType: Type = None

        for level in range(0, len(pathAr)):
            token = pathAr[level]

            try:
                theType = typesList[token]
            except IndexError:
                theType = typesList.addNode(token)
            typesList = theType.getChildren()

            # theType = typesList.getByName(token) if typesList is not None else None
            # if theType is None:
            #     theType = typesList.addNode(token)
            # typesList = theType.getChilds()

        return theType

    def getTypeByID(self, typeId: int) -> Type:
        """
        Scan types tree for the type with requested ID.

        :param typeId: type id for type we are looking for
        :return: the Type object
        """
        typesList: Types = self.getRootTypes()
        return self._getTypeByID(typesList, typeId)

    def _getTypeByID(self, typesList: Types, typeId: int) -> Type:
        for theType in typesList:
            if theType.recId == typeId:
                return theType
            if theType.isChildren():
                try:
                    return self._getTypeByID(theType.getChildren(), typeId)
                except RuntimeError:
                    pass

        raise RuntimeError("Type id {} not found".format(typeId))

    def getTypeByPath(self, path) -> Type:
        pathAr = path.split()
        typesList: Types = self.getRootTypes()
        theType: Type = None

        for token in pathAr:
            theType = typesList[token]
            if theType is None:
                raise ValueError
            else:
                typesList = theType.getChildren()

        return theType

    def getHeadersByType(self, typeId):
        headers = Headers(self.scheme, typeId)
        return headers

    def loadPartsByType(self, theType: Type, withChild = False) -> Parts:
        parts = Parts(self.scheme)
        parts = self._scanChildTypes(parts, theType)
        return parts

    def _scanChildTypes(self, parts: Parts, theType: Type ) -> Parts:
        rows = self.scheme.loadPartsByType(theType.recId)
        parts = self._loadParts(parts, rows)

        for childType in theType.getChildren():
            parts = self._scanChildTypes(parts, childType)
        return parts

    def _loadParts(self, parts: Parts, rows) -> Parts:
        # rows = self.scheme.loadPartsByType(theType.recId)
        for row in rows:
            part = Part(self.scheme, row[self.idPos])
            count = 0
            for fldName in ELEMENT_FLD_NAMES:
                part.__dict__[fldName] = row[count]
                count += 1
            parts.append(part)
        return parts

    def loadElementById(self, elId):
        thePart: Part = Part(self.scheme, elId)
        thePart.loadDatas()
        return thePart

    def createPart(self, theType: Type, el: dict) -> Part:
        """Normalize SI fields, insert a card and load its persisted values.

        @param theType [Type] Destination catalog section with a configured basic type.
        @param el [dict[str, object]] Entered catalog fields.
        @return [Part] Created card including any calculated reduced nominal.
        """
        logger.debug("Create part : {}".format(', '.join(map(str, el.values()))))
        from ElData.ElDBDataUnits import UnitsDataStore
        el = UnitsDataStore(self.scheme).normalizePart(dict(el, type_id=theType.recId))
        el_id = self.scheme.addPart(theType.recId, el)
        part = Part(self.scheme, el_id)
        part.loadDatas()
        return part

    def search(self, searchStr):
        """Load stock cards matching the common catalog search.

        @param searchStr [str] Literal substring; blank lists every catalog card.
        @return [Parts] Matching cards with their actual section IDs.
        """
        partsList: Parts = Parts(self.scheme)
        rows = self.scheme.partSearch(searchStr)
        parts = self._loadParts(partsList, rows)
        return parts

    def deletePart(self, thePart: Part):
        logger.debug("Delete part : {}".format(', '.join(map(str, thePart.__dict__.values()))))
        self.scheme.ensurePartNotInProjects(thePart.id)
        icon = self._partIconToDelete(thePart)
        self.scheme.delPart(thePart.id)
        if icon is not None:
            try:
                os.remove(icon)
            except FileNotFoundError:
                pass
            except OSError:
                logger.exception("Part deleted, but couldn't remove icon %s", icon)
                return icon
        return None

    def _partIconToDelete(self, part: Part):
        """Program-created icons have unique names; remove this part's icon, never a document."""
        iconsDir = os.path.realpath(self.getIconsDir(create=False))

        def localPath(value, base):
            if not value:
                return None
            value = str(value)
            url = urllib.parse.urlsplit(value)
            if url.scheme == "file" and url.netloc in ("", "localhost"):
                value = urllib.parse.unquote(url.path)
            elif url.scheme or value.startswith(":"):
                return None
            return os.path.realpath(os.path.join(base, os.path.expanduser(value)))

        icon = localPath(part["icon"], iconsDir)
        if icon is None or os.path.commonpath([iconsDir, icon]) != iconsDir or icon == iconsDir:
            return None
        # A file used as a document must survive, even when it is also this part's icon.
        rows = self.scheme.db.execute("SELECT uri FROM DATASHEETS;")
        if any(localPath(row[0], self.dataPath) == icon for row in rows):
            return None
        return icon

    def getSearch(self, searchStr):
        self.scheme.partSearch(searchStr)

    def disconnect(self):
        self.scheme.disconnect()

