# PartsDB tables and reference data

[Русская версия](database-schema.md)

Updated: December 18, 2026. Application version **3.2**, database
schema **27**. This reference covers every application table, field, default,
constraint, seeded reference and storage convention. It was checked against
`ElData/ElDBScheme.py`, `ElConstants.py` and a new disposable database; the personal
stock database was not opened or changed for this update.

- [All migrations](database-migrations.en.md).
- [Projects interface and import workflow](plugins-ui.en.md).
- [Automatic/manual matching](parts-matching.en.md).
- [Reservations and purchases](project-reservations.en.md).
- Public importer models: `ElPartsPluginApi/`; detailed source contract:
  [architecture](plugin-architecture-and-api.md) and [KiCad importer](kicad-importer.md) (Russian).

## Table purposes

| Table | Purpose |
|---|---|
| [BASIC_TYPES](#basic_types) | Basic component types and reference designator prefixes. |
| [SI_UNITS](#si_units) | SI base units and decimal prefixes. |
| [SI_UNIT_ALIASES](#si_unit_aliases) | Editable alternate symbols for existing SI units. |
| [TYPES](#types) | Catalog section tree. |
| [HEADERS](#headers) | Catalog column settings and matching keys. |
| [PARTS](#parts) | Stock catalog cards. |
| [orders](#orders) | Shop orders, statuses and creation dates. |
| [markets](#markets) | Editable shop names, website URLs and descriptions. |
| [DATASHEETS](#datasheets) | Links to documents stored outside SQLite. |
| [PLUGINS](#plugins) | Installed plugin metadata and external project application settings. |
| [PROJECTS](#projects) | Imported project metadata, source, import state and reservation state. |
| [PROJECT_COMPONENTS](#project_components) | Groups of identical imported requirements, introduced in schema 12. |
| [PROJECT_COMPONENT_MATCHES](#project_component_matches) | Confirmed links from project groups to stock cards. |
| [PROJECT_RESERVATIONS](#project_reservations) | Full reserved project demand; stock quantities are not consumed. |
| [EL_BY_PROJECT](#el_by_project) | Legacy project-to-part quantities. |
| [PROJECT_COLUMN_WIDTHS](#project_column_widths) | Saved minimum widths for the project component table. |
| [ENVIRONMENT](#environment) | Database settings, including the schema version. |

INTEGER PRIMARY KEY fields are SQLite rowid keys. AUTOINCREMENT is noted below.
NULL is allowed unless restricted by NOT NULL or primary-key behavior.
`sqlite_sequence` is an internal SQLite counter table, not an application reference.

## Relationships

```mermaid
erDiagram
    SI_UNITS ||--o{ SI_UNIT_ALIASES : unit_id
    SI_UNITS o|--o{ SI_UNITS : base_unit_id
    SI_UNITS o|--o{ BASIC_TYPES : base_unit_id
    BASIC_TYPES o|--o{ BASIC_TYPES : alias_of_id
    BASIC_TYPES ||--o{ TYPES : basic_type_id
    TYPES ||--o{ HEADERS : type_id
    TYPES ||--o{ PARTS : type_id
    PARTS ||--o{ DATASHEETS : part_id
    PROJECTS ||--o{ PROJECT_COMPONENTS : project_id
    PROJECT_COMPONENTS ||--o| PROJECT_COMPONENT_MATCHES : component_id
    PARTS ||--o{ PROJECT_COMPONENT_MATCHES : part_id
    PROJECTS ||--o{ PROJECT_RESERVATIONS : project_id
    PROJECT_COMPONENTS ||--o| PROJECT_RESERVATIONS : component_id
    PARTS o|--o{ PROJECT_RESERVATIONS : part_id
```

These are declared SQL references. TYPES.parent_id, PROJECTS.plugin_id and both
EL_BY_PROJECT identities are logical links without foreign keys. Cascades require
foreign_keys=ON; the connector does not enable this globally at open, but project
and reference transactions enable it explicitly. UI and service code do not run SQL.

## BASIC_TYPES

Basic component types and reference designator prefixes.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Stable type identity; 1 is Miscellaneous. |
| `name` | TEXT NOT NULL | Unique English type name; not translated by language switching. |
| `designator` | TEXT NOT NULL | Reference prefix such as R, C or U; may be blank. |
| `icon` | TEXT | Optional icon path. |
| `base_unit_id` | INTEGER | Optional base SI unit for the type. |
| `alias_of_id` | INTEGER | Optional canonical basic type; NULL for a normal type. |

`name` is unique. Both references are `DEFERRABLE INITIALLY DEFERRED`.
The application allows only base units with multiplier 1 and aliases targeting
an existing non-alias type. Self-references, alias chains and deletion of types
with remaining aliases are rejected. An alias retains its own name, designator,
icon and unit. Initial links are Capacitor → Farad, Resistor → Ohm and
Inductor → Henry; other types may have no unit.

Initial designators follow [KiCad Library Conventions S6.1](https://klc.kicad.org/symbol/s6/s6.1/)
as the application's chosen convention, rather than a universal mandatory standard.
IDs 1–33 follow the row order below.

| Name | Designator |
|---|---|
| Miscellaneous | — |
| Capacitor | C |
| Resistor | R |
| Transistor | Q |
| Diode | D |
| Integrated circuit | U |
| Inductor | L |
| Transformer | T |
| Relay | K |
| Switch | SW |
| Jack | J |
| Plug | P |
| Battery | BT |
| Fuse | F |
| Ferrite bead | FB |
| Filter | FL |
| Display | DS |
| Loudspeaker or buzzer | LS |
| Motor | M |
| Microphone | MK |
| Antenna | AE |
| Jumper | JP |
| Resistor network | RN |
| Thermistor | RT |
| Varistor | RV |
| Thermocouple | TC |
| Test point | TP |
| Crystal or oscillator | Y |
| Zener diode | Z |
| Sub-assembly or module | A |
| Hardware | H |
| Fiducial | FD |
| Thermal jumper | TJ |

BASIC_TYPES.icon paths refer to PNG files in `<main.data_path>/el_icons`; blank
paths are valid. The editor uses `ElCommonUI.IconCellDelegate`, with drop handling
and PNG conversion in ElCommon.py. Initial filesystem icon assignment is a
separate operation with a backup, not a schema migration or migration seed.

## SI_UNITS

SI base units and decimal prefixes.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated unit identity. |
| `name` | TEXT NOT NULL | Unique English name, e.g. Kiloohm. |
| `name_ru` | TEXT NOT NULL | Russian unit name. |
| `marker` | TEXT NOT NULL | English schematic symbol, e.g. R, k, M, uH or nF. |
| `marker_ru` | TEXT NOT NULL | Russian schematic symbol. |
| `multiply` | REAL NOT NULL | Multiplier for conversion to the base unit. |
| `base_unit_id` | INTEGER | Base unit with multiplier 1; NULL for base units. |

`id` uses AUTOINCREMENT, `name` is unique and SQL checks `multiply > 0`.
`base_unit_id` is a deferred foreign key to this table. Base rows have multiplier
1 and NULL references; prefixed rows point directly to a base row. The data layer
checks nonempty names and symbols, ASCII English fields, finite positive factors,
valid base references and absence of chains. The foreign key alone does not check
the target multiplier. A referenced base row cannot be deleted until remaining
references are removed.

Initial bases are Farad / Фарад (F / Ф), Henry / Генри (H / Г), Ohm / Ом (R / Ом),
Volt / Вольт (V / В) and Ampere / Ампер (A / А). Current initialization creates
35 rows: five families with six prefixes plus the base unit. Older databases may
contain 125 initialized rows; opening an existing table does not reseed it.
Kiloohm symbols are k / к, Megaohm M / М and Microhenry uH / мкГ (factor 1e-6).

| Prefix | Russian prefix | Symbol | Multiplier |
|---|---|---|---|
| pico | пико | p | 1e-12 |
| nano | нано | n | 1e-9 |
| micro | микро | u | 1e-6 |
| milli | милли | m | 0.001 |
| none | none | — | 1 |
| kilo | кило | k | 1000 |
| mega | мега | M | 1e6 |

## SI_UNIT_ALIASES

Editable alternate symbols for existing SI units.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `unit_id` | INTEGER part of PRIMARY KEY NOT NULL | Owning SI_UNITS row; deletion cascades. |
| `marker` | TEXT part of PRIMARY KEY NOT NULL | Nonempty alternate spelling, including Unicode. |

The composite primary key is `(unit_id, marker)`. The owning unit is a foreign
key with ON DELETE CASCADE. SQL rejects empty symbols. Factors and dimensions
come from SI_UNITS rather than being duplicated here. Initial resistance aliases
include `кОм`, `kR`, `kΩ` and `kOhm` for Kiloohm, and `МОм` for Megaohm.
Existing unit IDs, multipliers and user edits are preserved; initialization only
seeds a newly created alias table, so deleted spellings are not restored.

Matching uppercases both sides of symbol comparison. When this makes different
multipliers share a symbol, every valid interpretation remains a candidate.
The table preserves entered casing; normalization does not modify stored text.

## TYPES

Catalog section tree.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated section identity. |
| `name` | TEXT NOT NULL | Catalog section name. |
| `path` | TEXT | Stored path; parent_id determines the tree. |
| `parent_id` | INTEGER DEFAULT 0 | Logical parent identity; 0 means root, with no foreign key. |
| `icon` | TEXT | Optional default part icon for the section. |
| `basic_type_id` | INTEGER NOT NULL DEFAULT 1 | Section basic type, initially Miscellaneous (1). |

`basic_type_id` references BASIC_TYPES. `parent_id` is a logical tree link:
0 is a root, with no declared foreign key or cascade. New sections default to
their parent's basic type; later parent changes do not rewrite existing children.

## HEADERS

Catalog column settings and matching keys.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated setting identity. |
| `type_id` | INTEGER NOT NULL | Section owning the setting. |
| `field_name` | TEXT NOT NULL | PARTS field configured by this row. |
| `label` | TEXT | Legacy field; display contains the visible caption. |
| `align` | TEXT | Application alignment: LEFT, RIGHT or CENTER. |
| `hidden` | BOOLEAN | Hidden columns may contain legacy values and are excluded from matching. |
| `sort` | BOOLEAN | Saved Sorted flag; used by the project sidebar part list. |
| `display` | TEXT | Section-specific column caption and interpretation. |
| `width` | INTEGER | Saved column width. |
| `position` | INTEGER | Visual column position; the icon is first by default. |
| `auto_si` | BOOLEAN | Show an SI unit combo for this column; defaults to true for units and reduced_val_units. Without units for the basic type, use a text editor. |
| `is_key` | BOOLEAN | 1: matching key; 0: ordinary field; NULL: basic-type default. |

`type_id` references TYPES with ON DELETE CASCADE. Settings inherit from the
nearest ancestor defining the column, then from built-in defaults; editing creates
an override. NULL `is_key` selects `value` for Resistor/Capacitor and `part_num`
for other types. Multiple keys are allowed; the UI requires at least one.
Saving a width does not change the key selection. `display`, not legacy `label`,
is the visible caption. The sidebar uses the effective Sorted column, falling
back to its joined key label. The derived Reserved column is read-only and does
not create a physical PARTS field or editable Headers setting.

Auto SI cells display plain text. Their combo box opens only for editing and
shows one symbol per unit in the active interface language. Switching languages
immediately refreshes catalog and search results and open SI selectors without
rewriting stored values. A missing language-specific symbol falls back to English;
unknown custom symbols remain unchanged. Alternate symbols are recognized when
opening an editor but are not repeated as separate choices.

## PARTS

Stock catalog cards.

`created_at` is filled when a card is added. `modified_at` is initially NULL and
changes only when the user actually changes quantity in the catalog table.
Editing other fields, saving the same quantity, or saving outside that UI does not
change it. Both timestamps use ISO 8601 UTC and are read-only in the table.
Schema migration 15 adds missing fields without enabling Auto SI for existing
user-defined headers. Only the test database headers were explicitly updated.
Catalog search displays a read-only leftmost Section column with the complete
parent/child path separated by `/`.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated stock identity. |
| `type_id` | INTEGER NOT NULL | Catalog section. |
| `part_num` | TEXT | Name, model or body marking; often blank for R/C/L. |
| `device_code` | TEXT | Body code, nominal value or series according to HEADERS.display. |
| `value` | REAL | Original nominal value; Zener voltage for Zener diodes; section-dependent. |
| `units` | TEXT | Original unit text; no foreign key to SI_UNITS. |
| `reduced_val` | REAL | Normalized numeric value for R/C/L comparison. |
| `reduced_val_units` | TEXT | Normalized value unit. |
| `max_current` | TEXT | Current or power according to section headers; connector pitch in mm. |
| `max_voltage` | TEXT | Voltage according to the section header. |
| `max_desumption` | TEXT | Power dissipation according to the section header. |
| `description` | TEXT | Part description. |
| `package` | TEXT | Part package. |
| `present` | BOOLEAN | 1 or text True means in stock; blank means unavailable. |
| `quantity` | INTEGER | Stock count; blank with present=1 means unknown. |
| `price` | REAL | Unit price. |
| `currency` | TEXT | Currency text. |
| `shop` | TEXT | Shop URL. |
| `local_location` | TEXT | Storage location. |
| `created_at` | TEXT | UTC creation timestamp. |
| `modified_at` | TEXT | UTC timestamp of the last quantity change in the catalog table. |
| `icon` | TEXT | Part image path. |

`id` uses AUTOINCREMENT. `type_id` references TYPES with ON DELETE CASCADE.
Interpret other fields using the actual section's HEADERS. Hidden columns can
contain obsolete data and do not supply matching keys or auxiliary metadata.
The displayed Reserved count is a sum from PROJECT_RESERVATIONS, not a PARTS column.

## DATASHEETS

Links to documents stored outside SQLite.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated document-link identity. |
| `part_id` | INTEGER NOT NULL | Stock card owning the document. |
| `type` | INTEGER DEFAULT 1 | 1 URL, 2 PDF, 3 JPEG, 4 PNG, 5 text, 6 general/other (also XLSX in the personal inventory). |
| `uri` | TEXT | Filesystem path or web URL; the file itself is external. |

`id` uses AUTOINCREMENT; `part_id` references PARTS with ON DELETE CASCADE.
Deleting a link does not delete the source document from disk.

New local attachments are copied under `main.documents_path` using the card's
root-to-leaf section folders. PDF and image URLs are downloaded into that tree;
ordinary web pages retain URL links. Clipboard images are saved as PNG without
resizing. `uri` stores the resulting absolute file path or original page URL.
No new table or schema migration is required.

## PLUGINS

Installed plugin metadata and external project application settings.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | TEXT PRIMARY KEY NOT NULL | Permanent manifest plugin identity. |
| `plugin_type` | TEXT NOT NULL | project_import, parts_order or shipment_tracking. |
| `name` | TEXT NOT NULL | Plugin name. |
| `version` | TEXT NOT NULL | Installed package version. |
| `api_version` | INTEGER NOT NULL | Plugin API version. |
| `system_id` | TEXT NOT NULL | Machine-readable external system identity. |
| `system_name` | TEXT NOT NULL | Display name of the external system. |
| `description` | TEXT NOT NULL | Plugin description. |
| `author` | TEXT NOT NULL | Plugin author. |
| `enabled` | INTEGER NOT NULL | 0/1: whether the installed plugin may run. |
| `manifest_json` | TEXT NOT NULL | Complete manifest serialized as JSON. |
| `app_path` | TEXT NOT NULL DEFAULT '' | External executable or macOS .app for opening projects. |
| `app_params` | TEXT NOT NULL DEFAULT '' | Argument template; {file} is replaced with the project path/URI. |

SQL checks the three allowed plugin types and enabled IN (0,1). Isolated runtime
paths are stored in `plugins.json`, not here. Metadata synchronization preserves
app_path and app_params. Removing a plugin removes its metadata and launch settings
but retains projects using its logical identity. Configure the executable and
arguments in Setup → Plugins; Open App launches it independently of PartsDB.

## PROJECTS

Imported project metadata, source, import state and reservation state.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated internal project identity. |
| `name` | TEXT | Name returned by the importer. |
| `descr` | TEXT | Description returned by the importer. |
| `plugin_id` | TEXT | Current importer; logical reference without a foreign key. |
| `external_id` | TEXT | Project identity in its source system. |
| `source_uri` | TEXT | Source passed to the plugin: file URI, remote URI or supported path. |
| `last_imported_at` | TEXT | UTC time of the last successfully saved import; NULL before success. |
| `needs_reload` | INTEGER NOT NULL DEFAULT 1 | 0: current import; 1: reimport required. |
| `properties_json` | TEXT NOT NULL DEFAULT '{}' | ImportedProject extra properties serialized as JSON. |
| `reserved` | INTEGER NOT NULL DEFAULT 0 | 0/1: persisted reservation state, introduced in schema 13. |
| `closed` | INTEGER NOT NULL DEFAULT 0 | 1 for a closed project, introduced in schema 27. |

`id` uses AUTOINCREMENT. The `needs_reload`, `reserved` and `closed` flags accept 0 or 1.
Closing a project releases all its reservations. Reopening leaves it unreserved.
plugin_id has no foreign key so project data survives plugin removal. PartsDB
owns the internal ID, importer selection, source URI and service flags. The plugin
supplies ImportedProject metadata. There are no page/sheet tracking fields or
separate attempt-history tables. New projects start unreserved.

## PROJECT_COMPONENTS

Groups of identical imported requirements, introduced in schema 12.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated internal group identity. |
| `project_id` | INTEGER NOT NULL | Project owning the group. |
| `external_id` | TEXT NOT NULL | Stable external identity of the representative source instance. |
| `reference` | TEXT NOT NULL | Combined references, e.g. C1, C11, C12. |
| `kind` | TEXT NOT NULL DEFAULT 'unknown' | API category such as resistor, capacitor or ic; unknown by default. |
| `value_raw` | TEXT NOT NULL DEFAULT '' | Original nominal value or model without losing its spelling. |
| `nominal_value` | TEXT | Normalized decimal string, without float conversion. |
| `nominal_unit` | TEXT | Normalized API unit such as ohm, F or H; no SI_UNITS foreign key. |
| `model` | TEXT | Recognized component model, if available. |
| `symbol_id` | TEXT | Representative library symbol; ignored when grouping. |
| `footprint` | TEXT | Complete library-qualified footprint. |
| `description` | TEXT | Representative component description. |
| `quantity` | INTEGER NOT NULL DEFAULT 1 | Number of source instances; DNP instances form their own groups. |
| `on_board` | INTEGER NOT NULL DEFAULT 1 | 0/1: whether the group is placed on the board. |
| `dnp` | INTEGER NOT NULL DEFAULT 0 | 0/1: do not populate. |
| `ignored` | INTEGER NOT NULL DEFAULT 0 | 0/1: local user exclusion retained on reimport; introduced in schema 14. |
| `properties_json` | TEXT NOT NULL DEFAULT '{}' | Representative source properties and source_external_ids/source_references. |

`id` uses AUTOINCREMENT. `project_id` references PROJECTS with ON DELETE CASCADE.
`(project_id, external_id)` is unique and supports project-row lookup. SQL checks
on_board, dnp and ignored IN (0,1), and quantity > 0. `kind` has no BASIC_TYPES FK.
The importer combines units of a physical symbol before PartsDB grouping.

Grouping compares kind, value_raw, footprint, model, on_board and dnp exactly,
ignoring symbol_id. Non-BOM instances are removed first. Each group retains its
source IDs and references in JSON. Ordinary and DNP instances stay separate.
The local ignored flag is not supplied by the importer; retained positions keep
it on reimport. Ignored rows are disabled and excluded from matching, the unmatched
queue, reservations and purchases. Existing confirmed links are retained.

## PROJECT_COMPONENT_MATCHES

Confirmed links from project groups to stock cards.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `component_id` | INTEGER PRIMARY KEY | Project group; at most one confirmed link per group. |
| `part_id` | INTEGER NOT NULL | Chosen stock card. |
| `needs_review` | INTEGER NOT NULL DEFAULT 0 | 0/1: requirements changed and the saved link needs review. |
| `matched_at` | TEXT NOT NULL DEFAULT strftime('%Y-%m-%dT%H:%M:%fZ', 'now') | UTC link time; SQLite supplies the current timestamp. |

component_id references PROJECT_COMPONENTS with ON DELETE CASCADE; part_id
references PARTS with ON DELETE CASCADE. `idx_project_component_matches_part`
indexes part_id. SQL checks needs_review IN (0,1). A missing row means no confirmed
link; in-memory candidates are not saved links. Auto Link Part searches only
active positions; Save persists unique results without replacing confirmed links.

## PROJECT_RESERVATIONS

Unified full demand and purchase shortage snapshots for reserved projects.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `project_id` | INTEGER NOT NULL FK | PROJECTS(id), ON DELETE CASCADE. |
| `component_id` | INTEGER PRIMARY KEY FK | PROJECT_COMPONENTS(id), ON DELETE CASCADE; one row per group. |
| `part_id` | INTEGER FK, nullable | PARTS(id), ON DELETE RESTRICT; NULL for unmatched positions. |
| `quantity` | INTEGER NOT NULL CHECK(quantity > 0) | Full required quantity, including shortage. |
| `purchase_quantity` | INTEGER NOT NULL DEFAULT 0 CHECK(purchase_quantity >= 0 AND purchase_quantity <= quantity) | Quantity to buy; equals quantity for unmatched positions. |
| `value_raw` | TEXT NOT NULL | Original value or model. |
| `footprint` | TEXT | Imported footprint. |
| `properties_json` | TEXT NOT NULL | Additional properties and source group membership. |
| `model` | TEXT | Component model. |
| `description` | TEXT | Component description. |
| `nominal_value` | TEXT | Normalized decimal value. |
| `nominal_unit` | TEXT | Normalized unit. |

`idx_reservations_part(part_id)` supports catalog Reserved totals, summing quantity
only for non-NULL stock links. Ignored, DNP and on_board=0 positions are excluded.
Shortage calculations use rows with purchase_quantity > 0.
PROJECT_PURCHASES is no longer created or used. Databases with the former layout
are consolidated transactionally on opening without changing their version or
recalculating saved shortages. The legacy table is then dropped.

Project state and unified snapshots commit in one transaction. Release deletes
that project's rows. Ignore and reimport reconcile reserved requirements atomically.
Other projects retain their saved snapshots until recalculated. Stock is not consumed.
See [reservation examples](project-reservations.en.md).

## EL_BY_PROJECT

Legacy project-to-part quantities.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated legacy link identity. |
| `project_id` | INTEGER | Logical project identity; no foreign key. |
| `part_id` | INTEGER | Logical stock identity; no foreign key. |
| `quantity` | INTEGER | Count in the legacy link. |

No foreign keys or automatic cascades are declared. These links block stock
deletion in the application. Project deletion explicitly removes its legacy rows.
Imported positions use PROJECT_COMPONENT_MATCHES and are not duplicated here.

## PROJECT_COLUMN_WIDTHS

Saved widths for the project component table and order tables.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `table_name` | TEXT part of PRIMARY KEY NOT NULL | project_components (legacy proportions), project_components_absolute, cur_order_tbl_fixed, hist_order_tbl, ordered_detail_tbl or parts_by_project. |
| `field_name` | TEXT part of PRIMARY KEY NOT NULL | Stable model field; order tables currently use column_0, column_1, etc. |
| `width` | INTEGER NOT NULL | Positive unitless share (complete layout total: 1,000,000); logical pixels for project_components_absolute and non-stretch order columns. |

The composite primary key is `(table_name, field_name)`; SQL requires width > 0.
Settings belong to the current database and are independent for every table.
Changed column proportions are saved; automatic resizing and unchanged ratios do not write.
Legacy pixel widths are treated as relative weights and normalized on the next changed save.
Column proportions are restored after model resets and language changes. They are
UI preferences rather than part of the importer contract; no new migration is needed.

## ENVIRONMENT

Database settings, including the schema version.

| Field | SQL type and constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | Generated setting identity. |
| `name` | TEXT | Setting key: db_version or icons_path. |
| `value` | TEXT | Setting value stored as text. |

`id` uses AUTOINCREMENT. There is no SQL UNIQUE constraint on name; the application
maintains one setting per key. Defaults are db_version='14' and icons_path='icons'.
Icon paths can be absolute or relative to the data folder. Schema history is in
[database migrations](database-migrations.en.md).

## Reading stock values

- Walk TYPES.parent_id recursively; cards link through PARTS.type_id. Read the
  section's effective HEADERS.display and hidden flags before interpreting fields.
- device_code means a body code for diodes/transistors, a nominal for varistors,
  modules and optocouplers, or a series for ICs, DC/DC converters, drivers and sensors.
  For Zener diodes, value is Vz.
- max_current means watts for resistors, amperes for inductors/transistors.
- Connectors use value for pin count, max_current for pitch in mm and units for vendor.
- The personal inventory's historical resistor spelling `мОм` means megaohm.
  Compare R/C/L by reduced_val in normalized units: F for capacitance, H for inductance.
- present IN (1,'True') means in stock; blank quantity means the count is unknown.
- SI_UNITS does not automatically rewrite existing stock unit strings. The API's
  normalized value is exact decimal TEXT; stock reduced_val is REAL.

## Transactions and deletion

A confirmed import saves project metadata, requirements, last-import time and
reload state in one transaction. Reimport matches by external ID or surviving
source members, retaining internal IDs, confirmed links and local ignored flags.
Renaming a reference with the same source identity does not clear its match.
Changed requirements set needs_review=1. Removed groups and their links are deleted.
Failures retain the last successfully saved data. Manual link changes and repeat
imports rebuild a reserved project's demand atomically without releasing it.

Deleting a project retains stock cards but removes requirements, matches,
reservations, purchases and legacy EL_BY_PROJECT rows. After confirmation,
deleting unreserved stock clears its matches while retaining project requirements
for another selection. Legacy links and active reservations block stock deletion.

The reference editor saves both references atomically, resolves temporary negative
IDs for new rows and replaces them with persistent identities. Validation is in
UnitsDataStore; SQL is in DBScheme. Application SQL belongs in ElData/ElDBScheme.py;
SQLite connections, transactions, PRAGMA and metadata in ElData/ElDBConnect.py.
Tests may run SQL directly.

## Converting API results to database rows

The local KiCad fixture has 49 physical positions, saved as 31 groups with total
quantity 49. See the [KiCad source/API example](kicad-importer.md) (Russian).
Storage is PartsDB's responsibility rather than part of the plugin implementation.

### Project record: PROJECTS

Before import, PLUGINS contains the installed manifest. The bundled importer uses
id `org.partsdb.kicad`, type `project_import`, API 1 and external system `kicad` / KiCad.
Installed package version and full manifest are saved; get_plugin_type() must agree
with the declared type before installation/execution. A first import inserts a
project; reimport updates the selected existing project.

| Database field | Source | Example or rule |
|---|---|---|
| id | SQLite | Generated once; retained on reimport |
| name | ImportedProject.name | SMHome_UniversalRound_ESP32_C3_Mini_v4 |
| descr | ImportedProject.description | Smart home relay board. |
| plugin_id | Chosen manifest | org.partsdb.kicad |
| external_id | ImportedProject.external_id | Source project UUID |
| source_uri | Import request | File URI for the fixture project; not an ImportedProject field |
| last_imported_at | PartsDB | UTC time of successful saving, NULL before success |
| needs_reload | PartsDB | 0 after saving, 1 when reimport is required |
| properties_json | JSON of ImportedProject.properties | source_files lists the three read schematics |
| reserved | PartsDB | 0 initially; changed by reservation actions |

PartsDB owns its internal identity, selected importer, URI and service state;
the plugin supplies the name, description, external identity and properties.

### Component records: PROJECT_COMPONENTS

Remove in_bom=False before grouping. Compare kind, value_raw, footprint, model,
on_board and dnp exactly; ignore symbol_id. Sum quantities separately for DNP
and ordinary groups. reference lists the group members; properties_json preserves
source_external_ids and source_references plus representative source properties.

| Database field | Source | C1 group example or rule |
|---|---|---|
| id | SQLite | Generated group identity |
| project_id | PROJECTS.id | Owning project |
| external_id | Representative component.external_id | Stable instance path / source UUID |
| reference | Group references | C1, C11, C12 |
| kind | component.kind | capacitor |
| value_raw | component.value_raw | 100nF |
| nominal_value | component.nominal.value or NULL | 0.0000001 |
| nominal_unit | component.nominal.unit or NULL | F |
| model | component.model | NULL |
| symbol_id | Representative component.symbol_id | Device:C_Small; not a grouping key |
| footprint | component.footprint | Capacitor_SMD:C_0805_2012Metric |
| description | Representative component.description | Unpolarized capacitor, small symbol |
| quantity | Group instance count | 3 |
| on_board | int(component.on_board) | 1 |
| dnp | int(component.dnp) | 0 |
| ignored | Local user choice | 0 for new groups; retained on reimport |
| properties_json | JSON source/group metadata | Original properties, symbol UUIDs and source members |

Mapping rules:

- nominal is split into nominal_value and nominal_unit; both are SQL NULL when absent.
- Normalized numbers remain decimal TEXT without float conversion; value_raw retains spelling.
- None becomes SQL NULL and flags become integers 0/1.
- JSON preserves Unicode. A property such as comments='6v' remains in properties_json;
  it does not become a separate verified voltage column.
- Keep the full footprint including its library. Matching interprets the catalog package later.
- The project and component external IDs identify different entities. Only the pair
  (project_id, external_id) is unique at the component level.

Use the same preparation boundary as the application:

```python
from ElPluginMgr.repository import component_row
from ElData.ElDBDataProj import groupedComponents
rows = groupedComponents([component_row(component) for component in project.components])
# C1, C11, C12: quantity=3; stored rows do not contain in_bom.
```

ElPluginMgr/repository.py validates and delegates saving. SQL statements belong
in ElData/ElDBScheme.py and transaction control in ElData/ElDBConnect.py.
Pass source values as bound parameters (`?` or `:name`), never interpolated SQL.

### Stock matches: PROJECT_COMPONENT_MATCHES

Initial import saves requirements independently of PARTS and creates no confirmed
links. Choosing stock for the C1 group saves its internal ID as component_id, the
chosen stock card as part_id, needs_review=0 and SQLite's UTC matched_at timestamp.
No real stock ID is assigned in this example: the personal inventory was not
analyzed. One group has at most one confirmed match; candidates are not links.

Save in the matching log records only unique candidates without an existing link;
Link in the sidebar records the chosen card. See [matching controls](parts-matching.en.md#running-a-pass-and-using-the-log).
Import creates no PARTS rows and does not consume stock. Identical R1/R20/R21
requirements form one quantity-3 group linked to one stock card, retaining all references.

### Saving and repeat imports

1. Read and validate the complete result before changing stored data: required
   fields, unique source IDs, supported flags and JSON serialization.
2. Enable foreign_keys before beginning the transaction.
3. Begin one save transaction for the project and all groups.
4. Insert or update PROJECTS, retaining the existing project identity.
5. Find previous groups by external ID or surviving source members. Add/update
   rows while retaining internal IDs and local flags. Do not use INSERT OR REPLACE:
   deleting/reinserting rows can lose confirmed links.
6. Delete removed groups; their matches cascade.
7. Keep surviving links and mark changed nominal/model/package or other requirements
   needs_review=1.
8. Save the successful UTC import time and needs_reload=0.
9. Commit everything; failures roll back and preserve the previous successful result/time.

Per-statement helper methods that call commit do not provide atomic imports;
use the connector transaction interface. Updating/replacing an importer marks
projects needs_reload=1. Same external-system identity does not guarantee that
a replacement importer generates the same component IDs, so verify identity mapping.

## Reconciling repeat imports with reservations

PROJECTS.last_imported_at changes on each successfully saved import and remains
stored in UTC. d_proj_refrash_date displays local time in the active interface
language format. d_proj_plugin_name reads the importer name from plugin
metadata. Cancellation and failure preserve the previous successful-import date.

Reimport is allowed with PROJECTS.reserved=1. Surviving links and ignored flags
remain; absent groups and dependent rows are removed. Reservation and purchase
quantities are recalculated from the updated active requirements in one
transaction. Other projects remain unchanged and stock is not consumed.

Regrouping respects local choices: different part_id or ignored states separate
groups. New identical instances inherit an unambiguous existing group choice.
Surviving members of a split group retain its link and ignored state, even when
new database rows are needed.

## markets

Shop directory introduced in schema 16; no foreign keys.

| Field | Type / constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | Internal shop ID; hidden in the interface. |
| `name` | TEXT NOT NULL, CHECK(length(trim(name)) > 0) | Nonempty shop name. |
| `url` | TEXT NOT NULL DEFAULT '' | Website URL. |
| `description` | TEXT NOT NULL DEFAULT '' | Plain text description. |
| `type` | TEXT NOT NULL DEFAULT 'shop' | shop or delivery; an unset value displays as shop. |
| `order_url` | TEXT NOT NULL DEFAULT '' | Order page URL template with `{order_id}` and modifiers. |
| `plugin_id` | TEXT, defaults to NULL | Assigned plugin manifest ID. Added in schema 24. |

Open **Setup → Shops...** to edit the directory. Selecting a name loads its saved
fields. **Add shop** clears the selection and fields for a new shop without
writing to the database. **Save** creates a record when nothing is selected or
updates the selected record. **Remove** asks for confirmation (default: No).
Save and Remove persist immediately; closing the dialog does not undo them. Unsaved field edits
are discarded when another shop is selected or the dialog closes. A name is required;
the URL and description may be empty. The list sorts by name and keeps IDs internal.
This directory does not change the existing `PARTS.shop` values.


Browser preferences live in the configuration file, independently of shop records.
See [variable templates and browser preferences](string-templates.en.md).

## orders

Shop orders introduced in schema 17.

| Field | Type / constraints | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | Internal order ID; hidden in the interface. |
| `market_id` | INTEGER, FK → markets.id, ON DELETE SET NULL | Internal shop reference; hidden. |
| `market_name` | TEXT NOT NULL | Shop name snapshot taken at order creation. |
| `order_number` | TEXT NOT NULL, CHECK(length(trim(order_number)) > 0) | External shop order number; preserves leading zeros. |
| `status` | TEXT NOT NULL DEFAULT 'in_progress' | Active: in_progress; closed: Cancel or completed. |
| `created_at` | TEXT NOT NULL, UTC ISO timestamp generated by SQLite | Creation date and time. |
| `part_id` | INTEGER, FK → PARTS.id, ON DELETE SET NULL | Original catalog card; later changes do not alter the order snapshot. |
| `part_data` | TEXT NOT NULL DEFAULT '{}' | JSON part-property snapshot, including `type_id` and purchase source rows. |
| `quantity` | INTEGER NOT NULL DEFAULT 1, CHECK(typeof(quantity)='integer' AND quantity>0) | Total number of parts in the order. |
| `tracking_number` | TEXT NOT NULL DEFAULT '' | Optional shipment tracking number. Migration 21 → 22 leaves it empty on existing orders. |
| `delivery_market_id` | INTEGER, FK → markets.id, ON DELETE SET NULL | Legacy directory entry for the delivery service. |
| `tracking_plugin_id` | TEXT, defaults to NULL | Manifest ID of the shipment tracker selected on the order. Added in schema 25. |
| `delivery_id` | TEXT NOT NULL DEFAULT '' | Delivery card URL. Added in schema 26. |
| `description` | TEXT NOT NULL DEFAULT '' | Optional order-level description, separate from the catalog part description. Added in schema 23. |

**New order** (`order_part_cmd`) accepts a shop, external number and positive
whole quantity for the selected `prj_parts_all` row. Confirmed matches prefill the current
shortage after other reservations; own reservation is excluded. Unmatched rows start at full demand.
The proposed quantity is the minimum for a new order and is at least one. **OK** saves atomically; **Cancel** writes
nothing. An empty shop directory disables OK. The external number is text.
`cur_order_tbl` displays shop, number, quantity, status, creation date and description.
Both creation forms accept the description, which can be edited in an active order.
`ordered_detail_tbl` edits the saved section, quantity, tracking number, description and part properties using
the selected catalog section's headers. Hidden fields are omitted and key
captions are bold. Total order quantity replaces the stock quantity field.
Use **Link to existing order** in the project position's context menu to assign
it to an active order. An order's quantity covers linked positions in their
saved order. **Ordered** appears when orders cover the requirement and some
quantity is still pending. Receipt confirms the catalog link for current source
positions. It shows **Found** on unreserved or closed projects. On reserved
projects, the received position enters the reservation and shows **Reserved**
when available stock covers it or **Not enough** when stock remains short.
The order's project part list displays the imported description saved in each
source snapshot.
The selected project position supplies its section and available properties. Edits,
including icons, update only the order. Internal IDs remain hidden. Renaming or
deleting a shop preserves its original order name. Creating an order does not
change stock quantities. Active orders offset purchase demand. After receipt,
that demand is recalculated from available stock and reservations. Changed
requirements remain available for purchase.

Delivery adds the order quantity to the linked or matching catalog card. If no
card matches, it creates one with the saved properties. The inventory credit,
project links, reservation adjustments and order completion commit together.
Cancellation changes only the order status.
Closed orders appear only in history, newest creation date first; Cancel is red,
Completed is green. History property editors permit copying but discard all edits.

Migration 21 fills missing legacy order properties and section from the linked
catalog card while preserving entered values, order quantity and source projects.
Orders without an existing linked card remain unchanged. See the
[migration description](database-migrations.en.md#20--21-fill-legacy-order-properties).
