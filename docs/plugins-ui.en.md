# Plugin and Projects interface

[Русская версия](plugins-ui.md)

Updated: November 27, 2026. Plugin management, import execution, previews,
saving and manual matching are connected to the interface.

Workflow: [installing and running importers](plugin-runtime.en.md).
API: [plugin architecture (Russian)](plugin-architecture-and-api.md).
Schema: [project imports (Russian)](database-migrations.md).

## Plugin manager

Open **Setup → Plugins...**. The source form is `qt/ElPluginsWnd.ui`, behavior
is implemented in `ElPluginsDialog.py`, and Russian/English captions are supplied
by `pluginsDialogTexts()` in `ElWindowTexts.py`.

| Control | Action |
|---|---|
| Install from file | Select a wheel, inspect metadata, and install or update it |
| Plugin list | Name and functional type; the card on the right shows description, author, type, system and version |
| Enabled | Allow or prevent new importer runs |
| Remove | Remove the installation after confirmation; project data is preserved |
| Logs | Show the current environment's log |
| Settings | Disabled: API 1 has no declarative settings schema |
| Application path / Arguments | Configure the external application for opening projects; `{file}` is replaced with the project path |
| Close | Save launch settings and close; Escape and the system close button work too |

Installing a new ID with the same type and system lets you replace an existing
importer or keep both. Installing the same ID updates the existing plugin.
Installation and removal are completed operations; closing the manager does not undo them.

After installation, the plugin is selected automatically and its card is populated.
The list and card are read from the current database's `PLUGINS` table through
`PluginDataStore` and `PluginData` in `ElData/ElDBDataPlagins.py`. Before reading,
the manager synchronizes the table with the installed-environment registry.
SQL lives in `ElData/ElDBScheme.py`; the form does not execute queries directly.

Disabled plugins remain listed. Reopening the manager restores their saved state.
Refreshing the list or changing language preserves the selected plugin; row tooltips
include ID, version and description. An empty list clears the card and disables
selection-dependent actions. Installation errors preserve the previous card and
appear in the status area and a separate message.

## Projects tab

`ProjList` reads cards from `PROJECTS`. Selecting a project fills its name,
description, last successful import date and component tables. Buttons connect
to `ProjectImports` in `ElPluginMgr/ElProjectImports.py`:

| Button | Action |
|---|---|
| Add Project | Choose an enabled importer and file/URI, read the source and preview it |
| Reload Data | Reimport the existing source and preview changes |
| Remove project | Delete the project and its links after confirmation, preserving stock |

Reading runs in the background without blocking Qt event processing. Importing
can be cancelled. Cancellation is unavailable while preparing the installation
environment. Database writes begin only after **Save** in the preview.

## Preview

`ImportPreview` shows the component count and counts of added, changed and removed
items. The table includes change status, reference, kind, original value, footprint,
and BOM/DNP flags. Missing items appear as removed. Plugin warnings are displayed
in a separate text block.

**Save** passes data to `ProjectRepository`; **Cancel** retains the previous project.
Read errors, cancellation and failed transactions do not replace saved data.

## Component tables and stock

**Auto Link Part** starts candidate searching according to the
[matching rules](parts-matching.en.md). When it finishes, click **Save** in the log
to persist unique matches and close the window. Confirmed links remain unchanged;
ambiguous results need manual selection. **Cancel** closes without writing and
stops the search if it is still running. Save is disabled during the search.

The leftmost **Status** column uses plain colored text: green `Found` for saved
links, amber `Candidates: N` for unsaved candidates, red `Not Found` for missing results,
and a disabled grey **Ignored** status for excluded positions. The hidden
`on_board` values remain in the model and participate in grouping. Tooltips show
matching key text; internal identities stay in model roles.

The component table uses `ProjectPartsModel` in `ElProjectPartsModel.py` for loading,
editing DNP, status colors and translations. DNP displays Yes/No or Да/Нет while
keeping a raw boolean. The **Description** column shows the text supplied by the
importer. [Model and translations](catalog-keys-and-layout.en.md#component-table-model-and-translations).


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


Stock quantity is compared during matching-result refresh. Confirmed links show
green `Found` when available stock covers the position, or blue `Not enough`
when there is a shortage. Other reservations reduce available stock; the position's own
reservation is excluded. Red `Not Found` means no link or candidates. All status captions follow the selected interface language. Unsaved candidates retain their
amber candidate count; Ordered and Ignored keep their existing precedence.


The sole **Used Parts** table shows every group, including `Not Found` rows without
candidates or a link. Selecting an active row previews its confirmed card or
first candidate. With no link or candidates, the first section matching `kind`
and its descendant cards are loaded; unknown kinds clear the selectors.
Selection does not save a link.
When candidates exist, the right panel shows a **Candidates** dropdown. Choosing
one updates the section, card and properties without saving a link. Without
candidates, the dropdown and caption are hidden; the component table remains visible.

To link manually, select a project component, choose **Sections** and a card in
**Parts** on the right, inspect **Properties**, and click **Link**. Card labels
join visible key values with spaces and sort ascending by the effective
**Sorted** header, using labels if no header is marked. Properties appear in a table with the field
name in the left column and its value in the right column. **Icon Link** shows
the image; an empty path uses the default icon according to the catalog parts
table rules. Missing selections
produce a warning. Existing links or candidates require confirmation before
replacement. The panel width is saved in the configuration.

For detailed steps and selector behavior, see
[manual matching in the right panel](parts-matching.en.md#manual-matching-in-the-right-panel).

The component context menu in the main table also supports linking to the card
selected on the catalog tab, or **Clear stock match**. Clearing removes only
the selected component's link.

Importing does not change stock quantities. Reimporting preserves internal
component IDs and links; changed requirements receive `needs_review=1`.

Drag a header boundary to resize any visible column in the component table.
Widths are saved for the active database. Hidden columns retain their stored
settings: their zero on-screen width is not written to the database. Persistence
errors are logged without closing the application.

## Search, Reset, Ignore and reservations

`search_cmd/search_pattern` searches in Projects and updates only the sidebar's
**Parts** list. `searchBtn/searchStr` searches in Catalog and updates its catalog table.
Queries, results and selections are independent; the two controls do not copy text
between tabs. Both support Enter and their button. They reuse the same underlying
substring query without sharing UI state. **Reset**
clears sidebar search and reloads sections, candidates, cards and properties for
the selected position. See [search rules](parts-matching.en.md#shared-catalog-search-and-reset).

Right-click **Used Parts → Ignore / Do not ignore**. The existing **Status** column
shows **Ignored** for excluded rows, including after restarting; there is no extra
Ignore column. Toggling updates the row without resetting the cursor or scroll
position. Ignored rows are disabled but still have a context menu; they are excluded
from matching, reservations and purchases. The local flag
survives reimport of retained positions. Confirmed links are retained.

**Reserve parts** creates reservations and purchase shortages; its caption changes
to **Release reservations**. Catalog **Reserved** totals include full reserved
demand. Manual **Link** and clearing a match are available without releasing
reservations: demand and purchases are reconciled atomically. Sufficient available
stock removes the matched position from purchases; otherwise its shortage remains. Reimport remains
available while reserved: removed positions release demand, changed quantities
update it and new positions are added. Existing matches and Ignore are retained;
purchases are reconciled atomically. Toggling Ignore
on a reserved project atomically rebuilds its demand without releasing the project.
See [reservation rules](project-reservations.en.md). Orders are created with **Order part** on Projects.

## Project list metadata

`ProjectListModel.setPlugins(plugins)` accepts the complete metadata dictionary:

```python
proj_list.model.setPlugins({
    'org.partsdb.kicad': {
        'type': 'KiCad',
        'name': 'KiCad Importer',
    },
})
```

`ProjectImports.refresh_plugins()` obtains data from `PluginManager.metadata()`
when the window opens and after closing the manager. The `type` field comes
from the manifest's `system_name`.

Project names use a 16 px font, falling back to `source_uri`, then the project ID.
The second line uses a gray 10 px font and contains the plugin type or name.
If the installed plugin is absent, the second line is empty.

## Controller interfaces

| Class | Methods / signals |
|---|---|
| `ProjectListModel` | `setProjects`, `clear`, `setPlugins`; roles `DisplayRole`, `UserRole`, `ToolTipRole`, `TypeRole` |
| `ProjectListDelegate` | `fonts`, `sizeHint`, `paint`: two-line list rendering |
| `ProjList` | `load`, `setFactory`, `getSelected`, `selectByID`, `projectSelected` |
| `ProjWindow` | `refresh`, `setFactory`, `retranslate`, `loadComponents`, `matchMenu`; add, remove and reimport signals |
| `ProjectImports` | `add`, `reload`, `remove`, `import_source`, `refresh_plugins` |

Refreshing retains the selected ID if the project still exists. Switching databases
resets selection. Changing language updates captions without rereading components
from the database or modifying project data.

The type (project import, parts ordering or shipment tracking) is declared by
the plugin and stored in `PLUGINS.plugin_type`. Other types are hidden when choosing
an importer. The manifest, `get_plugin_type()` and expected operation type are
checked before execution; an unsuitable plugin cannot save results to the database.

## Launching the project application

`d_prj_open_cmd` calls `ProjWindow.onOpenProject`: the program and arguments are
read from the plugin card in the current database. Launching is detached from
PartsDB. For settings, path substitution and macOS behavior, see the
[external application guide (Russian)](units-and-project-applications.md#внешнее-приложение-проекта).

## Quantities and native file dialogs

The preview and project tables show groups with a **Quantity** column instead
of `in_bom`. Items outside the BOM are not saved; DNP quantities are grouped
separately. Grouping compares `kind`, `value_raw`, `footprint`, `model`,
`on_board` and `dnp`. `symbol_id` is ignored: otherwise identical capacitors
using `Device:C` and `Device:C_Small` are combined. Different values, footprints
or assembly flags still create separate groups. For existing projects, apply
the new rule by reimporting with **Reload Data**.

Opening databases, documents, applications and import sources uses
the standard `QFileDialog`. The custom `ElOpenFileDialog` was removed. Document
links can still be added by dragging URLs.

## Basic type icons

In the reference editor, the first visible column of `b_types_tbl` uses the shared
`IconCellDelegate` from `ElCommonUI.py`. Drag an image into a cell to save a PNG in
`<data_path>/el_icons`; **Save** commits the path to `BASIC_TYPES.icon`. Empty cells
are allowed. **Cancel** discards pending changes and new PNG files.
See [paths, saving and initial setup (Russian)](units-and-project-applications.md#что-даёт-базовый-тип-секции-и-назначенная-ему-единица-си).

## Repeat imports and project details

Reload Data retains internal IDs, stock links and local Ignore for surviving
positions. Changed requirements may mark a link needs_review without replacing
the chosen card. Only absent groups are removed; new groups are added. Regrouping
keeps different saved links and Ignore states separate. When a group splits by
footprint, surviving source members inherit their previous local choices.

Every successfully saved initial or repeat import updates PROJECTS.last_imported_at
in UTC. d_proj_refrash_date and d_proj_imp_date display it in local time using
the selected language's short format: for example, 27.11.2026 14:05 in Russian
or 11/27/26 2:05 PM in English (US). System retains the OS region when its language
is supported. Switching language immediately reformats both fields without
changing the stored timestamp. d_proj_plugin_name shows the importer name from
installed plugin metadata.
Cancelling the preview or failing the save retains the previous date, requirements,
links, Ignore, reservations and purchases. No selected project clears the details.
Checks: tests/test_project_reload.py.
