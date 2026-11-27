# Changelog

[Русская версия](CHANGELOG.ru.md)

## Unreleased

- Repeat imports now retain stock links and Ignore while reconciling reserved
  demand, removed groups, new positions and quantity changes atomically. Project
  details display the successful-import timestamp and importer name.

- Grouped imported BOM quantities by kind, original value, footprint, model and
  assembly flags, ignoring `symbol_id`. Retained source member IDs and references;
  excluded non-BOM positions and kept DNP groups separate.
- Made **Status** the first project column with plain colored text. Added
  kind-based section selection, sorting by **Sorted**, full sidebar Reset and
  independent tab search state: Catalog results stay in the catalog table and
  Projects results populate only its sidebar Parts list. Catalog-wide results do
  not inherit hidden columns from the previously selected section.
- Prefer full-key and SI-equivalent candidates over prefix-only part-number
  matches; retain compatible-package preference and blank-package fallback.
- Added persistent **Ignore / Do not ignore** and disabled rows labeled **Ignored** in Status.
  No separate Ignore column is shown. Toggling updates the row in place, retaining cursor and scroll offsets.
  Ignored positions are excluded from matching, reservations and purchases;
  retained positions keep their local flag after reimport.
- Added project reservations, aggregate catalog demand and purchase snapshots for
  shortages and unmatched positions. Release deletes the project's snapshots;
  toggling Ignore rebuilds an already reserved project's demand atomically.
- Added schema migrations 12–14 and bilingual guides for current workflows,
  tables and migrations. These changes have not been published as a new release.

## 2.1 — 2026-11-24

- Added a Projects sidebar for manual matching: section selection, catalog cards
  labeled with their visible keys, and properties displayed as `Heading: value`.
  Selecting a project component shows its confirmed card or first candidate.
- Added Link with missing-selection warnings and confirmation before replacing
  existing matches. The right panel width persists between launches.
- Replaced the matching log's closing controls with Cancel and Save. Save atomically
  persists only unique matches without an existing confirmed link; ambiguous results
  remain available for manual selection. Cancel closes without saving.
- Preserved confirmed links and review flags during automatic saving. Failed saves
  roll back the batch; results from changed project data or another database are rejected.
- Extracted the shared section combo controller into `SectionSelector` in `ElCommonUI.py`
  for the header editor and project sidebar.
- Added English matching documentation, bilingual README workflows for plugin setup,
  schematic imports and stock matching, and a project rule to maintain both languages.
- Added regression coverage for manual selection, sidebar synchronization, width
  persistence, automatic saving, cancellation, ambiguous candidates and transaction rollback.

## 2.0 — 2026-11-21

- Added the KiCad importer and API 1: recursive project/schematic reading, one row per physical
  position, R/C/L normalization and BOM/DNP flags. Imports run in isolated environments and
  processes with progress, cancellation and timeouts.
- Added plugin wheel installation, updates, same-system replacement, enable/disable, removal
  and logs. Saved plugin cards declare `project_import`, `parts_order` or `shipment_tracking`;
  only importers are offered for project import.
- Connected the Projects tab to preview, atomic persistence, repeat imports and stock matches.
  Importing preserves inventory quantities; changed requirements mark existing matches for review.
- Added basic component types, inherited matching keys, shared two-line list presentation and
  saved widths for project tables. Main window tab and panel settings persist across launches.
- Added the SI unit and basic type editor under Setup. The initial 125 units cover farads,
  henries, ohms, volts and amperes with SI prefixes. Prefixed units and component types link
  to base units through `base_unit_id`; types without a unit retain NULL.
- Reference editing supports confirmed deletion, validation, atomic Save and Cancel. Base units
  still referenced by remaining rows cannot be deleted. Reference cells use named selectors;
  fixed text overlap while editing them.
- Added per-plugin application paths and argument templates, saved on closing the manager.
  Projects can launch the configured executable or macOS .app independently of PartsDB;
  `{file}` substitution preserves paths containing spaces.
- Database schema 9 includes project/import tables, plugin metadata, catalog references and SI
  unit links. Migrations 8 and 9 are atomic and preserve existing inventory and project data.
- Centralized application SQL in `ElData/ElDBScheme.py` and SQLite infrastructure in
  `ElData/ElDBConnect.py`; added data modules and documented classes and methods with YARD tags.
- Added `./build.sh -p` for the KiCad wheel, local importer fixtures and regression coverage.
  Full test success cleans scratch databases and test backups; failure retains diagnostic data.
- Updated English/Russian interface catalogs, README and workflow/schema documentation.

## 1.3 — 2026-11-15

- Column settings inherit from the nearest ancestor that defines them, falling back to built-in defaults. Editing an inherited setting creates an override for the current section.
- Added an option to propagate column settings to descendant sections.

## 1.2 — 2026-11-14

- Added English and Russian interface translations with language switching without restarting the application.
- Drag a picture from the desktop or a web browser onto a part's icon cell to replace its icon and activate the row. Images are saved as PNG in the icons folder, with unique names and a maximum side of 512 pixels.
- Fixed a macOS crash when saving dragged browser images carrying an ICC color profile, and fixed drag activation when entering the table through another column.
- Added a section selector and a default icon selector to the header editor.
- Fixed hidden-column settings being overwritten when column widths are saved; headers reload after editing.
- Improved icon presentation with rounded frames, shadows and 60-pixel rows.
- Added drag-and-drop regression tests and build script options: `-t` for all tests, `-b` for building, and `-tb` for testing before building. PyInstaller runs through the project's virtual environment.
- Native crashes now write a Python stack trace to the application log. Technical notes: [Image drop workaround](docs/img_drop_hack.md).
- Added the MIT License.
