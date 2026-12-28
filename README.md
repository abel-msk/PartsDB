# PartsDB 3.4

[Русская версия](README.ru.md)

PartsDB (window title: *Electronic parts workbench*) is a small desktop application for cataloguing
your electronic components and their datasheets. It is written in Python with PyQt6 and keeps everything
in a single SQLite file.

Plugins can import components used in PCB design applications and match them to parts in your stock.
When a required part is unavailable, PartsDB records it for purchasing and combines demand across
active projects. Shop orders store external order numbers for opening the corresponding order pages. In the future,
plugins may automate ordering and shipment tracking when a supplier provides an API, followed by adding
received parts to the catalog.

![Catalog: Main window.](docs/images/main_win.png)

Version **3.4** adds order management, project-to-order linking, shipment tracking, and workflow improvements. The database schema is **26**. See the [3.4 changelog](CHANGELOG.md#34--2026-12-04),
[reservation guide](docs/project-reservations.en.md) and
[variable templates and browser setup](docs/string-templates.en.md).

## Features

- **Interface language.** **Setup → Language → English / Русский / System** switches the interface
  without restarting, including open dialogs. The choice is saved in the config. Custom section names,
  part data and renamed column titles are not translated.
- **Section tree.** Parts are grouped into a tree of types and subtypes of any depth,
  for example `Транзистор / MOSFET / N-Канал` or `Диод / Шоттки`.
  Sections are added, renamed and deleted with the buttons under the tree and its context menu.
- **Parts table.** Selecting a section shows its parts in a table with a set of predefined fields
  (part number, body marking, value, units, current/power, voltage, package, description, quantity, in stock, …).
  Columns are configured per section: they can be renamed, hidden, shown again and aligned from the
  column header context menu or in **Setup → Edit headers**.
  Columns without saved settings inherit them from the nearest ancestor with settings for that column,
  falling back to built-in defaults. Editing an inherited column saves an override for the current section.
- **Part pictures.** The *Icon Link* column shows a picture of the part with a larger preview in the tooltip.
  Parts without their own picture get a default icon chosen by section and package (SMD or through-hole).
- **Search.** Catalog search updates the Catalog table; Projects search updates only
  the sidebar's **Parts** list, sorted by the section's **Sorted** header. Each tab keeps
  its own query and results. Typing, searching or resetting one does not change the other.
  Both support the Search button and Enter. **Reset** repopulates the Projects sidebar.
- **Adding, deleting and moving parts.** *Add Part* and the table context menu add and delete parts.
  *Delete Part* asks for confirmation, removes the selected part and its document links,
  and deletes its icon from the icons folder. Document files remain on disk.
  Parts with legacy project links or active reservations cannot be deleted. For imported-project matches, confirmation
  removes the matches while keeping the project positions for another stock selection.
  Drag selected rows onto another section in the tree to move them there.
- **Documents.** Attach datasheets, pictures, KiCad files and web links with *Attach Document*,
  a browser/file-manager drop, or clipboard paste (Ctrl/Cmd+V with the document area focused,
  or **Paste document** in its context menu). Local files are copied into `main.documents_path`
  under the part's full section hierarchy, creating folders when needed. Originals remain intact;
  colliding filenames receive a numeric suffix. PDF and image URLs are downloaded; ordinary pages
  remain links. Clipboard images are saved as full-resolution PNG files. Double-click opens files
  with the configured extension handler (**Setup → Docs open exe**) and pages in the configured
  browser, or the system browser when none is configured.
- **Create and use multiple databases.** **File → Open DB** (`Ctrl+O`) and **File → Create new DB** (`Ctrl+N`).
  Creating a database opens a file chooser, creates an empty SQLite database and switches to it.
  Existing files are never overwritten. Add sections and parts to start filling the new inventory.

### Integration with external PCB design applications

- **Projects and KiCad import.** Install the KiCad importer wheel through **Setup → Plugins...**,
  then add a project on the **Projects** tab. Preview the component list before saving it.
  Repeat imports preserve existing stock matches and mark changed requirements for review.
  After automatic matching, click **Save** in the log to persist unique matches; **Cancel** closes it without saving.
  To link manually, select a project component, choose a section and catalog part in the right panel,
  review its properties, and click **Link**. Existing matches or candidates require confirmation before replacement.
  [Step-by-step instructions](docs/parts-matching.en.md#manual-matching-in-the-right-panel).
  Importing never changes stock quantities; remove confirmed links from the component context menu.
- **Grouped quantities and exclusions.** Identical requirements are combined independently of
  `symbol_id`; source IDs and references are retained. DNP and on-board flags remain separate.
  Right-click **Used Parts → Ignore / Do not ignore** to disable or restore a position.
  Excluded positions show **Ignored** in **Status**, including after restarting; no separate Ignore column is shown.
  Toggling the flag preserves the current table position. Ignored positions are excluded from matching and demand.
- **Reservations and purchases.** **Reserve parts** saves project demand; the button becomes
  **Release reservations**. The catalog shows each card's total **Reserved** quantity.
  Shortages and unmatched requirements create purchase records. Create orders with **Order part** on the Projects tab.
  Ignored, DNP and unmounted positions are excluded. Stock quantities do not decrease.
  [Rules and examples](docs/project-reservations.en.md).
- **Plugin management.** Install and update from wheel, replace an importer for the same external system,
  enable/disable or remove it, and view its log. Plugins run in separate Python environments and processes.
  The standalone application needs an installed Python 3.9+ to create plugin environments. It prefers
  the Python major and minor version used to build the app, so compiled wheel dependencies match.

### Basic types

- **Component types.** **Setup → Units and basic types...** lets you define basic electronic
  component types, usually reflected in schematic component names. Assign a basic type to each
  catalog section because it determines which properties are later used to match imported
  components to stock. For example, chips are matched by part number and resistors by nominal value.
- **Units.** **Setup → Units and basic types...** manages standard physical units used in
  electronic schematics, such as volts and amperes. Units support automation and conversion to
  a common scale for searching and sorting, and are associated with component types.
  [Reference editor and schema](docs/units-and-project-applications.en.md).
- **Open projects in an external application.** Set the application path and arguments for
  an importer in **Setup → Plugins...**, then use **Open App** on its project. `{file}` is
  replaced with the project source path. The application keeps running after PartsDB closes.

![Projects: window](docs/images/projects.png)
![Plugin: Management](docs/images/plugin_mgr.png)

## Plugins and matching schematic components to stock

PartsDB supports project importer plugins and matches schematic components returned
by a plugin to part cards in your stock catalog. The available KiCad importer reads
`.kicad_pro` or `.kicad_sch` files, including child sheets. The plugin extracts
references, values, component kinds and footprints; PartsDB previews the imported
components and matches them against your catalog.

1. Open **Setup → Plugins...**, click **Install from file**, select the plugin's
   `.whl` package, and make sure the installed importer is enabled. To build the
   KiCad importer from source, run `./build.sh -p`; the package appears in `dist/plugins/`.
2. On the **Projects** tab, click **Add Project**, choose the importer and a project
   or schematic file, review the preview, and save the import.
3. Select the imported project and click **Auto Link Part**. PartsDB searches for
   candidates using the component kind, original schematic value and configured
   section key columns, taking SI units and mounting into account. The log shows
   progress and results for each component group.
4. When the search finishes, click **Save** in the log. Only unique matches are
   saved: one candidate for a component that has no confirmed link yet. Existing
   links are preserved. **Cancel** closes the log without saving matches.
5. For ambiguous or missing results, select a component row, then choose a section
   and catalog card in the right panel. Review its properties and click **Link**.
   Replacing an existing match requires confirmation.

Imports and matching do not change stock quantities. The search includes catalog
cards regardless of availability, so a match does not establish that enough parts
are in stock. Manual link changes and reimports reconcile reserved demand atomically
without releasing reservations. After editing the schematic, use **Reload Data**; existing links are
retained and changed requirements are marked for review. Click **Auto Link Part** again
to run a new search.

Documentation: [automatic matching](docs/parts-matching.en.md#using-automatic-matching),
[manual part selection](docs/parts-matching.en.md#manual-matching-in-the-right-panel),
and [plugin installation and imports](docs/plugins-ui.en.md).

## Installation

You need Python 3.11 or newer (the current build uses Python 3.14).

```bash
git clone https://github.com/abel-msk/PartsDB
```

```bash
cd PartsDB
```

A virtual environment is strongly recommended
(see https://docs.python.org/3/library/venv.html):

```bash
python3 -m venv venv
```

```bash
source venv/bin/activate
```

Install the dependencies:

```bash
pip install PyQt6 PyYAML pyinstaller
```

| Package      | Purpose                                                        |
|--------------|----------------------------------------------------------------|
| PyQt6        | GUI                                                            |
| PyYAML       | configuration file                                             |
| pyinstaller  | building the standalone application                            |
| openpyxl     | only for `ELImport.py` (one-off import from an Excel list)     |
| PySide6      | optional: needed only to regenerate UI/resources (`./build.sh -u`); skip it if you do not plan to edit or regenerate the UI |

UI forms are edited in **Qt Designer**. PySide6 is a Python package and is not required to open or edit forms in Qt Designer; install it only when regenerating the Python UI/resource files.

### Building the application

```bash
./build.sh -b
```

Use `./build.sh -u` to regenerate the UI and Qt resources, `./build.sh -t` to run
all unit tests, or `./build.sh -tb` to test and then build. `./build.sh -a` runs
the full pipeline: regenerate UI, run tests, then build. The build stops if any
test fails.

Plugin sources are in `ElPartsPluginSrc/kicad` and `ElPartsPluginSrc/magnit`.
The SDK defines `project_import`, `parts_order` and `shipment_tracking` types.
Each plugin declares its type in the manifest and `get_plugin_type()`; it is
validated before use and stored in SQLite `PLUGINS`.


Use `./build.sh -p` to build both plugin wheels offline. The KiCad wheel goes
to `dist/plugins/` and the Magnit wheel to `dist/plugins/magnit/`.
Use `./build.sh -tp` to run tests before building the plugins. The `-p` option
is independent of application builds (`-b` and `-a`).
Use `./build.sh -tpb` to test, clean test databases, then build the application and both plugins.
For Magnit installation dependencies, see the [shipment-tracking guide](docs/shipment-tracking-plugin.en.md#magnit).
Building wheels requires pip and setuptools with `bdist_wheel` support (or the wheel package).
Installation and project imports: [plugin guide](docs/plugins-ui.en.md).

PyInstaller creates `dist/ElPartsDB` and, on macOS, `dist/ElPartsDB.app`.
Copy the `.app` to `/Applications`.

The application icon is `icons/ElPartsCatalog.icns`; the window icon is `icons/main1.png`.

## Running

```
ElPartsDB [-c CONFIG] [-d DBFILE] [-l LOGFILE] [-v]

  -c, --config   Path to the configuration file
  -d, --dbpath   Path to the SQLite database file
  -l, --logfile  Path to the log file. All stderr output is also copied there
  -v, --verbose  Debug-level logging. Without it only errors and critical messages are logged
```

### Configuration and data

- The installed application reads `~/.elworks/elworks.conf` (YAML). The folder is created on first start.
- `main.db_file` is the database. A relative path is resolved against `main.data_path`
  (by default the folder of the configuration file). Without `db_file` the application looks for
  `elworks.sqlite` in the data folder and in `~/.elworks`.
- Part pictures are stored in the icons folder inside the data folder. It is created if missing.
- `main.documents_path` is the managed attachment root, defaulting to `main.data_path/documents`.
  Relative paths are resolved against the configuration file directory. A part in Diode → Schottky
  stores files under `documents_path/Diode/Schottky/`. Test configuration uses `tests/documents`.
- `main.log_level` is `err` or `debug`, `main.log_file` is the log path (default `/tmp/elworks.log`).
- `main.language` is `system` (default), `en` or `ru`. Unsupported system languages fall back to English.
- Window size and position and the applications used to open documents are saved to the same file on exit.

Example:

```yaml
main:
  data_path: ~/.elworks
  db_file: elworks.sqlite
  documents_path: ~/.elworks/documents
  log_level: err
  language: system
application_PDF_View:
  ext: pdf
  exec: /System/Applications/Preview.app
  args: '{file}'
```

## Development

Run from the sources:

```bash
python main.py -c tests/elworks.test.conf -v
```

When started from the sources without `-c`, the application uses `tests/elworks.test.conf`,
so it never touches the working database in `~/.elworks`. The test databases (`tests/*.sqlite`)
are not stored in git: put a copy of your database into `tests/` and point `db_file` in
`tests/elworks.test.conf` to it.

### Project layout

| File                                        | Contents                                                  |
|---------------------------------------------|-----------------------------------------------------------|
| `main.py`                                   | entry point: options, configuration, database, logging    |
| `ElMainWindow.py`                           | main window, menus, drag and drop                         |
| `ElTypesTree.py`                            | section tree                                              |
| `ElPartsTable.py`                           | parts table, column menus, search                         |
| `ElCommonUI.py`, `ElDefaultIcons.py`    | part pictures in the table and default icons              |
| `ElDocumentImport.py` | document drops, clipboard imports and managed attachment storage |
| `ElIconListWidget.py`                       | list of part documents                                    |
| `ElData/ElDBConnect.py` | SQLite connection, transactions and system metadata |
| `ElData/ElDBScheme.py`                             | database schema and access (`DBFactory`, `Type`, `Part`, …) |
| `ElConfig.py`, `constants.py`, `ElConstants.py`               | configuration file and its keys                           |
| `ElAppList.py`, `ElAppPathDialog.py`, `ElProcess.py` | applications for opening documents               |
| `ElUnitsDialog.py`, `ElData/ElDBDataUnits.py` | SI unit and basic component type reference editor |
| `ElHdrEditDialog.py`                        | column header editor                                      |
| `ELImport.py`                               | import from an Excel list                                 |
| `ElPartsPluginSrc/kicad/`                   | KiCad importer sources, manifest and wheel configuration |
| `ElPartsPluginApi/`                        | public importer models, manifest and runtime context     |
| `ElPluginMgr/`                           | installation, registry, worker protocol and atomic project storage |
| `ElPluginsDialog.py`, `ElPluginMgr/ElProjectImports.py`, `ElImportTask.py`, `ElImportPreview.py` | plugin and import workflow |
| `ElProjList.py`, `ElProjWindow.py`          | projects, imported positions and stock matches           |
| `tests/input/`, `tests/kikad_plugin/`       | local KiCad fixture, parser, lifecycle, DB and UI tests   |
| `tools/cleanup_test_databases.py`           | successful-run cleanup and failed-run backup rotation    |
| `qt/*.ui`, `qt/resources.qrc`               | Qt Designer forms and resources                           |

### Changing the UI

Forms are edited in Qt Designer (`qt/*.ui`). The generated files `ElParts.py`, `ElAppPathWnd.py`,
`ElLogWnd.py`, `ElHdrEditWnd.py`, `ElPluginsWnd.py`, `ElUnitsWnd.py` and `resources.py` must not be edited by hand. Regenerate them:

```bash
./tools/updateui.sh
```

Generated files contain only generator output. Do not add edits, comments or docstrings,
including through postprocessing scripts; class and method documentation rules apply to handwritten code.

### Tests

```bash
./build.sh -t
```

The tests use temporary databases and the offscreen Qt platform. Drag-and-drop
tests generate their small synthetic catalog in code; they do not depend on a
local `tests/imported.sqlite` file.

`./build.sh -t` removes the root scratch database `test_db.sqlite` (including
SQLite sidecars) and test database backups directly in `tests/` after all tests
pass. Failed runs retain the scratch DB and the three newest backups per database.
The source `tests/imported.sqlite`, input data and archived fixtures are preserved.
For direct unittest runs, use `python tools/cleanup_test_databases.py --success`
after success or `--failed` after failure.

GitHub Actions runs the same full suite on pull requests to `main`, pushes to
`main`, and pushes of version tags matching `v*`. Publish a GitHub Release after
the corresponding tag's **Tests** check passes. You can also start the workflow
manually from the **Actions** tab.

### Documentation

- [Automatic and manual matching, search and ignored positions](docs/parts-matching.en.md).
- [Step-by-step matching examples](docs/parts-matching-algorithm-examples.en.md).
- [Plugin installation and Projects interface](docs/plugins-ui.en.md).
- [Creating a shipment-tracking plugin](docs/shipment-tracking-plugin.en.md).
- [Working with orders](docs/orders.en.md).
- [Reservations and purchase requirements](docs/project-reservations.en.md).
- [All database tables, reference data and import storage](docs/database-schema.en.md).
- [Database migrations 1–18](docs/database-migrations.en.md).

### Database access rules

Application SQL is implemented in `ElData/ElDBScheme.py`. SQLite connections,
transactions, PRAGMA and system metadata are handled by `ElData/ElDBConnect.py`.
Tests may use SQLite directly; the root `connector.py` has been removed.
UI and import services call the database layer. See [storage and transactions](docs/database-schema.en.md#transactions-and-deletion).
Further data-module naming, constants and class/method documentation follow the project contribution conventions. Existing data classes and general constants will be moved only on a separate request.

### Translations

Qt translation catalogs live in `translations/partsdb_en.ts` and `translations/partsdb_ru.ts`.
Source strings are English; `.qm` files are included for running from source. Translate Python strings
with `translate("PartsDB", "Source text")`; mark action captions and default column titles with
`QT_TRANSLATE_NOOP("PartsDB", "Source text")`. Window captions and labels are applied in
`ElWindowTexts.py`, with a separate function for each window called during initialization and on
language changes. Edit this module for bilingual window texts; never edit Python files generated
by `updateui.sh`. Designer layout sources remain in the `.ui` forms.

```bash
python tools/translations.py --update
# Edit the .ts files with Qt Linguist, then:
python tools/translations.py --check --compile
```

Compilation requires Qt Linguist's `lrelease` (or `pyside6-lrelease`) beside the selected Python executable, on PATH, or in Qt's binary folder. The bundled virtual environment does not need to be activated when running `build.sh`.
`build.sh -t` and `build.sh -b` automatically update the catalogs before tests or application builds (after UI generation when `-u` is used). New Russian translations still need to be filled in manually.
`build.sh -b` then checks and compiles the catalogs and bundles them together with Qt's Russian standard-dialog
translations. The extractor supports Python 3.14, where pylupdate6 6.10.0 still relies on removed AST APIs.

Catalog matching keys, basic component types, shared list rendering and persisted
project table widths: [catalog and layout reference](docs/database-schema.en.md#headers).
