# PartsDB database migrations

[Русская версия](database-migrations.md)

Updated: December 15, 2026. Current schema version: **27**.
This document covers every upgrade step. Fields, constraints, reference data and
storage examples are in the [table reference](database-schema.en.md).

## Upgrade mechanism

The implementation is `DBScheme.migrate()`, `_migrate_to_2` through
`_migrate_to_27` and `MIGRATIONS` in `ElData/ElDBScheme.py`. The connection,
transactions and metadata driver is `ElData/ElDBConnect.py`; see its
[detailed API](sqlite-driver.md) (Russian).

ENVIRONMENT stores `db_version`. A database without this setting is version 1.
New databases are created directly at the current version. Existing databases
run each intermediate step in order. The version is saved after each successful
step; after a failure, the next open resumes from the last completed version.
A newer database is not downgraded: the application logs a warning and skips migrations.

Steps check whether columns exist or a type already has its expected definition.
Reopening an upgraded database does not reset user edits. Steps 4–12 and 14–27 commit
their changes and version together. Steps 2 and 3 use individually committed
operations rather than a single transaction and are designed for safe retry.
Step 13 atomically creates reservation structures; the common migration runner
saves its version after success. Retrying step 13 is safe.

Back up a working database before changes. Personal-inventory writes require an
explicit user request each time and a prior backup under the applicable project
instructions. This document describes upgrade code; it does not assert that a
particular user's database has already been upgraded.

## 1 → 2: column order and environment settings

Add HEADERS.position if absent. Existing header rows receive the built-in order
with the icon first. Create icons_path='icons' when absent. If position already
exists, retain the saved order.

Implementation: `_migrate_to_2`. SQLite metadata identifies missing fields;
individual ALTER/UPDATE operations are committed through the connector.

## 2 → 3: section icon

Add nullable TYPES.icon if absent. Retain sections and part icons; retrying does
not add the column twice. Implementation: `_migrate_to_3`.

## 3 → 4: text currency

Change the historical PARTS.currency declaration from TXT to TEXT. If it is
already TEXT, do not rebuild. Copy values using CAST(currency AS TEXT), retaining
NULL. Reject an unexpected source declaration.

Rebuild under BEGIN IMMEDIATE with foreign keys temporarily disabled. Preserve
other columns, IDs, user index/trigger definitions and the AUTOINCREMENT counter.
Reject new foreign-key violations relative to the original state. Commit version
4 with the data; roll back exceptions and restore the original FK mode in finally.

Implementation: `_migrate_to_4`.

## 4 → 5: projects, positions and stock matches

Replace PROJECTS.schematic_path with source_uri and add import service fields.
Create PROJECT_COMPONENTS, PROJECT_COMPONENT_MATCHES and
idx_project_component_matches_part.

Path conversion preserves existing URIs, converts local paths to file URIs,
resolves relative paths against the database folder and keeps blank/NULL values.
It does not open source project files.

Rebuilding preserves project IDs, names, descriptions, user indexes/triggers,
AUTOINCREMENT and legacy EL_BY_PROJECT rows. If schematic_path is already absent,
ensure the required tables exist. Do not create PROJECT_SOURCES, PROJECT_IMPORTS,
page/sheet fields or a separate attempt history.

Temporarily disable foreign keys and use BEGIN IMMEDIATE. Reject new reference
violations, commit the schema with version 5, roll back failures and restore the
original FK mode. Implementation: `_migrate_to_5`, `_legacyProjectUri`.

## 5 → 6: plugin metadata

Create PLUGINS with the functional plugin type and checks for supported types.
Commit the table and version 6 together. Do not run or read installed packages:
the manager fills metadata later. Retain projects, positions and stock.

Implementation: `_migrate_to_6`.

## 6 → 7: basic types, matching keys and widths

Create BASIC_TYPES with 33 initial types and PROJECT_COLUMN_WIDTHS. Add
TYPES.basic_type_id defaulting to 1 and HEADERS.is_key.

When the type reference is first added, infer section types from known English
and Russian names case-insensitively, including Резистор, Конденсатор and Транзистр.
An unknown section inherits a recognized ancestor type or gets Miscellaneous (1).
Cycle protection uses the same fallback. Do not override existing explicit assignments.

Retain parts, headers and stock matches. Use an immediate transaction with foreign
keys temporarily disabled, reject new violations and commit version 7 with changes.
Restore the original FK mode. Implementation: `_migrate_to_7`, `BASIC_TYPE_ALIASES`.

## 7 → 8: SI units and launch settings

Create SI_UNITS. The current seed contains 35 rows: five base units, each with
six prefixes and an unprefixed form. Older databases may contain 125 seeded rows;
existing reference tables are not repopulated. Add missing PLUGINS.app_path and
app_params, both with empty-string defaults.

Begin an immediate transaction before DDL. Commit creation, seeds and version 8
together; failures also roll back table creation. Retain projects and installation
settings. Implementation: `_migrate_to_8`, `_createSiUnits`, `_createPluginApplications`.

## 8 → 9: base-unit references

Add nullable deferred SI_UNITS foreign key base_unit_id to SI_UNITS and BASIC_TYPES.
Base units have NULL references. Link prefixed rows by known initial English names
and matching multipliers. Initial type links: Capacitor → Farad, Resistor → Ohm,
Inductor → Henry.

Preserve user rows and edits. Leave ambiguous references NULL for manual selection;
do not recreate missing base units. If the column already exists, preserve its
assignments. Commit both columns, links and version 9 in one immediate transaction.

Implementation: `_migrate_to_9`, `_createUnitLinks`.

## 9 → 10: basic-type aliases

Add BASIC_TYPES.alias_of_id, a nullable deferred FK to BASIC_TYPES(id) with a
CHECK rejecting self-reference. Existing rows get NULL and remain ordinary types.
Preserve an already added column and user assignments. Commit the column and
version 10 atomically in an immediate transaction, rolling back failures.

Implementation: `_migrate_to_10`, `_createBasicTypeAliases`.

## 10 → 11: SI unit aliases

Create SI_UNIT_ALIASES(unit_id, marker) with a composite primary key, nonempty-symbol
check and SI_UNITS FK with ON DELETE CASCADE. Seed resistance spellings such as
кОм, kR, kΩ, kOhm and МОм against existing units. Multipliers and dimensions remain
in SI_UNITS rather than being duplicated in aliases.

Preserve existing units, IDs, references and user edits. Commit the table, seeds
and version 11 in one transaction; failures after DDL or inserts roll back the
whole step. If the table already exists, do not reseed deleted user spellings.

Implementation: `_migrate_to_11`, `_createSiUnitAliases`.
Tests: `tests/test_si_unit_aliases.py` covers migration, editing and matching effects.

## 11 → 12: quantities and grouped imported requirements

Add PROJECT_COMPONENTS.quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity>0)
and remove in_bom. Exclude old in_bom=0 positions. Group by kind, value_raw,
footprint, model, on_board and dnp; the current implementation ignores symbol_id.
Sum quantities and preserve all source references and external IDs in JSON.
DNP and ordinary positions form separate groups.

Rebuild components and matches atomically and check foreign keys before commit.
Transfer merged-away matches to retained rows. If a group had different stock
links, retain the first link with needs_review=1. Preserve the old internal-ID
sequence upper bound. Filesystem basic-type icon assignment is not part of this
migration: a separate explicit operation copies PNGs to main.data_path/el_icons
and assigns BASIC_TYPES.icon paths.

Implementation: `_migrate_to_12`, `groupedComponents`.

## 12 → 13: project reservations and purchases

Add PROJECTS.reserved INTEGER NOT NULL DEFAULT 0 CHECK(reserved IN (0,1)).
The revised migration creates only PROJECT_RESERVATIONS and its part_id index.
Each active position has one row: full quantity, purchase_quantity, nullable part_id
and imported attributes. Unmatched positions have NULL part_id and purchase_quantity
equal to quantity. Existing projects start unreserved; stock is not consumed.

No new migration version is introduced. Databases that already contain the earlier
PROJECT_PURCHASES layout are consolidated in one immediate transaction on opening,
including databases already at version 15. Matched rows retain full reserved quantities
and saved shortages; unmatched purchase rows become reservations with NULL part_id.
Source attributes are retained, then PROJECT_PURCHASES is dropped. Failure rolls back
the schema and data together. Repeated opening preserves the unified rows.

Implementation: `_migrate_to_13`, `_createReservationTables`, compatibility check in
`DBScheme.migrate`. See [operation rules](project-reservations.en.md) and
[table fields](database-schema.en.md#project_reservations).

## 13 → 14: local ignored positions

Add PROJECT_COMPONENTS.ignored INTEGER NOT NULL DEFAULT 0 CHECK(ignored IN (0,1)).
Commit the column and version 14 in one immediate transaction. Existing positions
start active; retain values when the column is already present.

The flag is outside the importer contract and survives reimport of retained
positions. Ignored rows are disabled and excluded from matching, reservations and
purchases; confirmed links remain stored. A user toggle on an already reserved
project atomically rebuilds its demand and purchases. The migration itself does
not toggle positions or recalculate stock.

Implementation: `_migrate_to_14`. See [using Ignore](parts-matching.en.md#ignoring-project-positions).

## 14 → 15: catalog dates and Auto SI

Add nullable PARTS.created_at and PARTS.modified_at TEXT fields and HEADERS.auto_si
BOOLEAN when absent. Commit DDL and version 15 together; retry retains existing
columns and values. Existing dates remain NULL because their history is unknown.
Existing user headers are not rewritten or automatically marked Auto SI. Built-in
headers default to Auto SI for units and reduced_val_units; only test database
headers were explicitly marked. Implementation: `_migrate_to_15`.

## Verification

- tests/test_ELDBScheme.py, tests/test_DBScheme.py: basic schema and versions.
- tests/test_project_import_schema.py: paths, URIs, IDs, counters, legacy links and rollback.
- tests/test_plugin_types.py: plugin metadata migration.
- tests/test_catalog_keys_layout.py: basic types, keys, retained data and rollback.
- tests/test_units_and_launch.py: steps 8/9, retry, user rows and DDL rollback.
- tests/test_project_quantities.py, tests/test_project_grouping.py: grouping and schema 12.
- tests/test_project_reservations.py: schema 13, shortages, release and transaction rollback.
- tests/test_project_ignored.py: schema 14, retained exclusions and operational filtering.
- tests/test_db_connect.py: transaction boundaries, foreign keys, metadata and counters.

Run `./build.sh -t`. Success removes the scratch database and test backups;
failure preserves diagnostics according to the project instructions.

## 15 → 16: markets

Create the `markets` directory with `id`, `name`, `url` and `description`.
The table and schema version are committed atomically. Existing catalog and
project data remain unchanged; the directory starts empty.

## 16 → 17: orders

Create `orders` with a shop reference, a shop name snapshot, external order
number, status and creation timestamp. Commit the table and version together.
Existing shops, catalog cards and projects are preserved; the new directory
starts empty. Deleting a shop clears its internal order references while
preserving the recorded name.

## 17 → 18: shop categories and order page templates

Add `markets.type` (TEXT NOT NULL DEFAULT 'shop') and `markets.order_url`
(TEXT NOT NULL DEFAULT ''). Normalize unset categories to shop, preserving all
other shop and order data. Commit DDL, defaults and version 18 together.
Browser executable and argument preferences remain in configuration, outside
the database. See [variable templates](string-templates.en.md).

## 18 → 19: ordered part

`orders` gains `part_id` (an optional `PARTS` reference with `ON DELETE SET NULL`)
and `part_data` (a JSON property snapshot, default `{}`). Order creation captures
the selected purchase; unmatched parts retain a draft without creating a stock
card. Icon changes update the snapshot and, when linked, only `PARTS.icon` in one
transaction. Existing orders remain intact without associated parts. Columns and
version commit atomically; retries are safe and a version-write failure rolls
back the DDL.

## 19 → 20: order quantity and independent part snapshots

Add `orders.quantity`, INTEGER NOT NULL DEFAULT 1, requiring a positive integer.
Existing snapshots are preserved; linked legacy orders with an empty snapshot
copy their catalog properties once. DDL, backfill and version 20 commit together;
failures roll back and repeated execution is safe. Order property and icon edits
now update only the order snapshot. The editable detail panel uses its saved
section's catalog headers, hides hidden fields and emphasizes key captions.

## 20 → 21: fill legacy order properties

For orders linked to an existing catalog card, copy missing keys, NULL values
and empty strings into `orders.part_data` from that card. Also restore a missing
section (including a legacy zero section ID). Preserve nonempty order values,
including numeric zero and False, source-project metadata, order quantity and
status. Apply this to both active and historical orders. Unlinked orders and
missing catalog cards cannot be reconstructed and remain unchanged. Invalid or
non-object JSON snapshots are preserved and logged. Snapshot updates and version
21 commit atomically; errors roll back the step and repeated execution is safe.
This step also runs for databases that already completed migration 20.

## 21 → 22 — Order tracking numbers

Adds `orders.tracking_number` as `TEXT NOT NULL DEFAULT ''`. Existing orders
receive an empty value. The column and schema version commit in one transaction.

## 22 → 23 — Order descriptions

Adds `orders.description` as `TEXT NOT NULL DEFAULT ''`. Existing orders start
with a blank description. The column and schema version commit in one transaction.


## 23 → 24 — Delivery plugins

Add the optional `markets.plugin_id` and the optional `orders.delivery_market_id`
reference to `markets`. Deleting a service clears the order reference. Both
columns start empty on existing records. Existing tracking numbers are preserved.
The schema change and version update commit in one transaction.

## 24 → 25 — Shipment tracker on the order

Add optional `orders.tracking_plugin_id`. Copy the assigned plugin from
`markets.plugin_id` for orders linked to a `delivery` record. Existing tracking
numbers are preserved. The `delivery_market_id` column retains schema 24 data.

## 25 → 26 — Delivery ID

Add `orders.delivery_id` as `TEXT NOT NULL DEFAULT ''`. It stores the delivery
card URL. Changing the tracking plugin or tracking number clears the field.

## 26 → 27 — Closed projects

Add `PROJECTS.closed` as `INTEGER NOT NULL DEFAULT 0 CHECK(closed IN (0,1))`.
Existing projects retain their reservation state and start open. The schema
change and version update commit together.
