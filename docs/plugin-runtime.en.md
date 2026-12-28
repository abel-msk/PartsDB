# Installing and running importers

[Русская версия](plugin-runtime.md)

Baseline recorded on November 21, 2026: PartsDB 2.0, API 1, protocol 1,
database schema 9. The component-table instructions below reflect the current UI.

## Application workflow

1. Build the plugin from `ElPartsPluginSrc/kicad`: `./build.sh -p`.
2. Open **Setup → Plugins… → Install from file…** and select
   `dist/plugins/partsdb_kicad-0.1.0-py3-none-any.whl`.
3. Review the displayed package name, description, author, system and version.
   Installing the same version or another wheel with the same ID updates the plugin.
   For another ID using the same external system, choose replacement or installation
   alongside the existing importer. After installation, the plugin appears in the
   list and is selected automatically. Its card displays the name, description,
   author, type, system, version and enabled state stored in `PLUGINS`. These
   details also remain available after reopening the dialog.
4. On **Projects**, click **Add Project**, select an importer if several are available,
   then choose its source file or URI. KiCad supports local `.kicad_pro` and
   `.kicad_sch` files; other URI support depends on the plugin.
5. Review the component preview and warnings, then click **Save**. Until this point,
   the result exists only in memory; cancellation does not save a project.
6. **Reload Data** imports again, with a preview of added, changed and removed positions.

The project list shows the installed plugin's external system. Disabled plugins
cannot be selected for a new import or run during reload. Removing a plugin keeps
projects, components and matches in the database. Reinstalling the same ID allows
imports to continue.

Plugin settings are unavailable unless the API declares a settings schema.
The KiCad importer currently has no user settings; its disabled button explains
why. **Logs** displays records from the current plugin environment.

Launching an external project application is configured separately from plugin
API settings: [application path and arguments](units-and-project-applications.md#внешнее-приложение-проекта).

## Catalog matching

The sole **Used Parts** table (`prj_parts_all`) shows every imported position.
Its **Status** column contains plain colored text: green `Found` for a saved link with sufficient stock, blue `Not enough` for a shortage,
amber `Candidates: N` for unsaved candidates, and red `Not Found` for missing results.
Ignored rows stay in the table but are disabled. Selecting a row updates the
right-panel selectors without writing to the database.

The component table uses `ProjectPartsModel` in `ElProjectPartsModel.py` for loading,
editing DNP, status colors and translations. DNP displays Yes/No or Да/Нет while
keeping a raw boolean. [Model and translations](catalog-keys-and-layout.en.md#component-table-model-and-translations).


After explicit reservation, sufficiently stocked confirmed links show dark-green
`Reserved` (`#006400`). Matched shortages stay blue `Not enough`; unmatched positions
do not enter stock reservations. [Reservation rules](project-reservations.en.md).

DNP and unmounted positions show grey `Not Used`. Use the row menu's **Clear DNP**
command to clear the local flag, then reserve the position explicitly.
**Release project reservations** also clears individually created reservations.


Matching remains available after full or partial reservation and processes only
unreserved positions. Right-click a matched row to reserve/release just that position;
the project button reserves all remaining matched positions. New matches are not
reserved automatically. [Details](project-reservations.en.md#per-position-reservation-and-continued-matching).


For manual matching, select a project component, choose a catalog section and
card on the right, then click **Link**. Missing selections produce a warning;
an existing link or candidates require replacement confirmation. Confirmation
saves the reference to `PARTS.id` and clears its review flag. See the
[manual matching walkthrough](parts-matching.en.md#manual-matching-in-the-right-panel).

The component table's context menu also supports linking the stock card selected
on the Catalog tab and **Clear stock match**. Clearing removes only that link.
Automatic Value, Kind, SI and package matching is implemented in `ElPartsMatching.py`:
[matching rules](parts-matching.en.md). **Save** in the log confirms only unique
matches without an existing link. **Cancel** closes the log without writing.
Engineering substitution and stock sufficiency are not evaluated. Importing does
not create stock cards or change stock quantities.

## Plugin type and validation

The functional type is declared in manifest `plugin_type` and `get_plugin_type()`.
Global values are `project_import`, `parts_order` and `shipment_tracking` for
imports, parts ordering and shipment tracking. Constants are defined in
`ElPartsPluginApi/constants.py`.

Installation rejects unknown types or a method/manifest mismatch without registering
the plugin. Project imports use only enabled `project_import` plugins and check
the type again before execution. Updates and replacements require the same type
and external system. The manager displays type and system in both its list and
selected card. Ordering and tracking currently define shared contracts without
implemented operations.

## Storage and environments

By default, the plugin directory is next to the PartsDB configuration file.
For `~/.elworks/elworks.conf`, the layout is:

```text
~/.elworks/plugins/
├── plugins.json
└── .installs/
    └── org.partsdb.kicad-<random suffix>/
        ├── venv/
        ├── runtime/
        │   ├── worker.py
        │   ├── ElPartsPluginApi/
        │   └── ElPluginMgr/
        └── plugin.log
```

Installation metadata and project-launch settings are stored in the active DB;
environment paths are stored in the filesystem registry. See
[PLUGINS](database-schema.en.md#plugins) and [migration history](database-migrations.md).

Opening the manager or switching DBs synchronizes metadata with the registry.
If an installation changed while a database was closed, its projects are marked
for reload. Removing an installation preserves project data.

Old wheels without `plugin_type` must be rebuilt with the new API method.
Older import-only registry records are recognized as `project_import`, but the
worker must still verify the type before execution.

The `plugins` configuration section supports `directory` and `python`, for example:

```yaml
plugins:
  directory: ~/.elworks/plugins
  python: /absolute/path/to/python3
```

Replace the interpreter path with an existing executable. Without these settings,
defaults apply. Source runs use the application's Python by default. Standalone
PyInstaller builds create environments using an installed `python3` from PATH or
an explicitly configured interpreter. Python 3.9 or newer is required. SDK and
worker sources are bundled as application resources and copied into the separate
environment.

The installer reads the manifest before executing plugin code, validates API, ID
and entry point, creates a fresh environment, and installs the wheel with pip
without network access. Extra dependencies must be available as adjacent wheels.
The initial KiCad importer has no external dependencies. PartsDB supplies the API
by copying the SDK into runtime; plugins must not require a separate SDK pip
distribution under this installation mechanism.

A separate process then verifies plugin construction, manifest/type consistency
and supported importer formats. Only a successful candidate enters the registry;
on failure, the previous plugin stays available. Related projects are switched
and marked `needs_reload=1` in the active DB, then the previous environment is
removed. Other databases are not visited. An unused environment can remain if
cleanup fails; only the generation named by the registry is active.

## Process and protocol

`PluginRunner` starts the environment's Python with `-I -X utf8` and the copied
`worker.py`. Plugin code is not imported into Qt's process. Standard input receives
one JSON request: `protocol_version`, `action`, `manifest`, `source_uri`,
`expected_type`. `import` expects `project_import`; `inspect` expects the manifest type.

Responses are JSON lines with `protocol_version=1` and these types:

- `progress`: `completed`, `total`, `message`.
- `log`: `level`, `message`.
- `result`: `plugin_type` and `result`, a project or supported formats for `inspect`.
  Inspecting either other plugin type returns an empty list without calling imports.
- `error`: `error_type`, `message`.

Every plugin implements `get_plugin_type()`. The worker checks it before executing
an operation and includes it in the result; the runner checks it again. Plugins
receive `self.context` with `log`, `progress` and `check_cancelled`. The import
method still takes only `source_uri`. Ordinary plugin `print()` output is redirected
to stderr to preserve the protocol. Logs retain messages and diagnostics with
size limits and rotation.

The default execution timeout is 120 seconds. Cancellation or timeout terminates
the process without saving a result. Stdout and stderr are read concurrently;
a single message is limited to 16 MiB. The separate process isolates failures
from Qt but is not a security sandbox for untrusted Python code.

Work runs through `QThread`; SQLite writes happen in the GUI thread after the
background task finishes. Validation checks fields, flags, JSON, finite nominal
values and unique IDs/designators.

## Saving and repeat imports

After preview, PartsDB validates and saves the confirmed result. Repeat imports
preserve stock matches and flag changed requirements for review. Stock quantities
do not change. Field mappings and transaction details are documented in the
[database reference](database-schema.en.md).

## Tests and database cleanup

Run commands from the repository root with the virtual environment's Python:

```sh
./build.sh -t        # all tests, then cleanup or backup rotation
./build.sh -tp       # tests, cleanup, then the plugin wheel
./build.sh -tpb      # tests, cleanup, application and plugin wheel
```

`-p` builds only the plugin, and `-b` only the application; tests and cleanup
require `-t`. `-a` regenerates UI, runs tests with cleanup and builds the application;
add `-p` for the wheel.

Run plugin tests separately with:

```sh
python -m unittest discover -s tests/kikad_plugin -v
```

Without `kicad-cli`, only comparison against a fresh KiCad export is skipped.
Set `KICAD_CLI` to enable that check; stored references and other tests do not
require KiCad. Building wheels inside tests requires pip and setuptools with
`bdist_wheel` support.

After a successful full run, `build.sh` calls
`tools/cleanup_test_databases.py --success`. It removes root `test_db.sqlite`, its
`-wal`, `-shm`, `-journal`, and test backups directly in `tests/`. Root cleanup
also removes backups of `test_db.sqlite` only. Supported backup names are
`<database>.sqlite.bak`, `.sqlite3.bak`, `.db.bak`, with suffixes separated by `-`
or `.`. SQLite backup sidecars are deleted with their backup.

Failure invokes `--failed`: preserve the scratch DB and retain the three most
recent backups of each test database by modification time. The failing test exit
code is retained and builds do not start. Source `tests/imported.sqlite`,
`tests/test_db.sqlite`, inputs under `tests/input/`, archived fixtures and working
databases outside the cleanup scope are preserved.

After invoking the complete unittest suite directly, run cleanup explicitly:

```sh
python tools/cleanup_test_databases.py --success  # only after every test passed
python tools/cleanup_test_databases.py --failed   # after failure
```

`--keep-backups N` sets failure retention. This project rule is documented alongside the test cleanup workflow;
cleanup is covered by `tests/test_cleanup_test_databases.py`.

Tests use temporary databases and environments. They cover real-wheel installation,
49 physical imported components, update/replacement, registry-write failure,
disabling/removal, protocol, crashes, timeouts, cancellation, preview, saving and
repeat imports, match preservation/review, SQLite rollback and the bilingual UI.

See also the [imported data and table mappings](kicad-importer.md).

The historical full check on November 19, 2026 passed **340 tests**, including
comparison with installed KiCad, three plugin types, type-mismatch rejection,
migrations and plugin metadata persistence. Automatic cleanup completed; the
application and wheel were built. Schema checks used temporary databases, and
the personal inventory database was not migrated as part of that work.

`tests/test_database_access_boundary.py` enforces separation between application
queries in `ElData/ElDBScheme.py` and the driver in `ElData/ElDBConnect.py`, including
preservation of pending transactions. Driver tests are in `tests/test_db_connect.py`;
see [the SQLite driver](sqlite-driver.md). Tests may access SQLite directly.

### Grouping and explicit matching (schema 12)

Importing filters `in_bom=False`, groups exactly identical components and stores
`quantity`; DNP and populated components remain separate groups. Preview uses the
same groups. **Auto Link Part** starts matching with `ElLogWnd`; loading the table
does not. See [matching rules and logs](parts-matching.en.md#running-a-pass-and-using-the-log).
