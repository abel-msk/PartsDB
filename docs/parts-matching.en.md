# Matching project components to the catalog

[Русская версия](parts-matching.md)

Updated: November 27, 2026. The algorithm is implemented in
[ElPartsMatching.py](../ElPartsMatching.py), class `PartsMatching`.

For step-by-step comparisons and tables of accepted and rejected matches, see
[algorithm examples](parts-matching-algorithm-examples.en.md).

## Using automatic matching

Automatic matching finds PartsDB catalog cards for schematic components returned
by an importer plugin. For example, a KiCad resistor `R1` with the value `10K`
can match a resistor card whose keys are `value=10` and `units=кОм`, provided
the mounting types are compatible.

### Preparation

- Install and enable an importer through **Setup → Plugins... → Install from file**.
  Select its `.whl` package; see [installation details (Russian)](plugins-ui.md#менеджер-плагинов).
- On the **Projects** tab, add a project using the installed importer, review
  the preview, and save the components imported from the schematic.
- Populate the catalog. Assign a suitable basic type to each section and choose
  its key columns in the header editor. Matching uses visible keys; for resistors,
  these can be the nominal value and unit. See
  [key columns and basic types](catalog-keys-and-layout.en.md).

### Searching and saving

1. Select an imported project on the **Projects** tab.
2. Click **Auto Link Part**. Importing or opening a project does not start matching.
   The log shows progress and candidates, or **No match**, for each component group.
3. Wait for completion and review the results. Green `Found` means a confirmed
   link saved in the database. Amber `Candidates: N` means search results that
   have not been saved. Red `Not Found` means neither a saved link nor candidates exist.
4. Click **Save** in the log. Only unique matches for components without an
   existing confirmed link are saved. If several candidates were found, none
   is selected automatically. Existing links are preserved. The log closes
   after a successful save.
5. Use [manual selection in the right panel](#manual-matching-in-the-right-panel)
   for the remaining components. **Used Parts** contains every position, including
   rows without candidates or a confirmed link. Use the Status column to identify them.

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


Stock quantity is compared during matching-result refresh. Confirmed links show
green `Found` when available stock covers the position, or blue `Not enough`
when there is a shortage. Other reservations reduce available stock; the position's own
reservation is excluded. Red `Not Found` means no link or candidates. All status captions follow the selected interface language. Unsaved candidates retain their
amber candidate count; Ordered and Ignored keep their existing precedence.


**Cancel** closes the log without saving links and stops the search if it is
still running. Candidates remain in memory; unsaved results are lost when the
application closes or the database changes. Links confirmed with **Save** or
**Link** persist in the database and remain available after a restart.

Matching includes catalog cards regardless of stock availability and does not
check whether enough parts are in stock. Importing and matching do not change
stock quantities. If no candidates are found, check the original schematic
Value, the section's basic type, visible key columns, units and package.
After correcting the catalog or reimporting an edited schematic, click **Auto Link Part** again.
See [comparison examples](parts-matching-algorithm-examples.en.md) and
[log controls](#running-a-pass-and-using-the-log).

## Input data and search scope

Matching uses the component's original `Value`: `value` in an input dictionary
or `value_raw` in an imported component. Neither `model` nor the normalized
`nominal` replaces this original value.

`kind` is resolved against basic type names in `BASIC_TYPES` and their aliases.
Standard categories have mappings such as `ic` → Integrated circuit,
`connector` → Jack/Plug, and `module` → Sub-assembly or module.
A recursive CTE builds the section list from the corresponding basic types.
Child sections are included regardless of their own basic type. A section's
name does not determine its category. An unknown `kind` without a matching
type or alias does not trigger a search across the entire catalog.

Comparison uses columns marked `is_key`, respecting inherited settings and
column order. Hidden columns are excluded. Stock availability does not limit
the search: a result identifies a matching catalog card.

## Values with SI units

Numbers with recognized units or prefixes are parsed using `SI_UNITS` and
`SI_UNIT_ALIASES`: English and Russian symbols, multipliers and base-unit
references. Decimal points and commas are supported, as are the micro symbols
`u`, `µ`, `μ` and common resistance suffixes `R`, `Ω`, `k`, `K`, `M`.

Both the source suffix and reference unit symbols are converted to uppercase
before comparison. Full Russian resistance suffixes `кОм` and `МОм` are also
supported. If this makes units with different multipliers share a symbol
(for example, `mR` and `MR`), all interpretations and corresponding candidates
are retained. No confirmed link is chosen automatically. Additional symbols
are edited in the **Aliases** column of the SI unit dialog. Saving refreshes
candidates for the open project without reimporting it. The matcher does not
generate resistance suffixes such as `кОм` or `kR` in its own code.

Each key column can contain:

- A number and unit together, such as `100nF`.
- A number, with the unit in a separate key column.
- A number, with the unit in the visible `units` column.
- A number expressed in the basic type's base unit, when no separate unit
  is populated and no unit can be obtained from the keys.

Dimensions are compared separately, and decimal arithmetic converts values
to their base units. Thus `100nF`, `0.1uF` and a catalog value of `100` + `нФ`
match, whereas `100` + `мкФ` or `100` + `V` do not. Editing the references
changes the next matching pass; there is no hardcoded list of nominal values.

## Values without a recognized unit

Within suitable sections, the original value is compared with each visible key.
For `part_num`, both strings are truncated to the length of the shorter one
and compared without regard to case. Empty strings do not match. Other keys
are compared in full. Leading and trailing whitespace is ignored.

Entirely numeric values are compared as numbers: `0,3` equals `0.3`.
`AMS1117-3.3` matches `AMS1117-3.3-extra` in `part_num`;
`AMS1117` also matches `AMS1117-3.3`. These are candidate matches, not a guarantee
of electrical interchangeability.

When at least one compatible full-key match exists, candidates matching only
by the shorter `part_num` prefix are excluded. SI-equivalent matches count as
full matches. This filtering precedes the populated-package preference.

## Mounting type and package

The final step in both numeric and text matching compares `Footprint` with the
catalog card's visible `package` field:

1. A blank `package` skips package comparison and puts the card in the fallback
   list. A blank `Footprint` continues to impose no source-side package restriction.
2. Search for the entire `package` string as a substring of `Footprint`.
   If found, the package matches.
3. Otherwise split `package` at underscores and whitespace, discarding empty tokens.
   Every token must occur in `Footprint`, in any order. Two tokens require both;
   longer lists require all tokens. An empty token list does not match.

Comparison is case-insensitive and retains normalization of Cyrillic SMD/THT
spellings. Hyphens are removed from both fields before matching. A numeric suffix must match in full.
A shared mounting marker alone is insufficient: `SMD_0603` no longer matches
`Resistor_SMD:R_0805`. Arbitrary nonempty package text is no longer assumed to be SMD.

| Footprint | package | Result |
|---|---|---|
| `Package_SOT:SOT-23` | `SOT-23` | Full string found |
| `Resistor_SMD:R_0805` | `SMD_0805` | Both SMD and 0805 found |
| `Resistor_SMD:R_0805` | `0805 SMD` | Both tokens found, irrespective of order |
| `Resistor_SMD:R_0805` | `SMD_0603` | Rejected: 0603 is missing |
| `Device_SMD:SOIC_8` | `SMD SOIC_8` | All three tokens found |
| `Package_DIP:DIP-8` | `SMD` | Rejected: SMD is missing |

DEBUG diagnostics record the `full` or `tokens` mode, tokens and missing tokens,
or the reason for skipping the check.


After checking all cards, package priority selects the result list. If one or more
candidates have a compatible populated package, only those candidates are returned.
Blank, whitespace-only or hidden-column packages form a fallback list, used only
when no such populated-package candidate exists. Catalog ID order is preserved
within the selected list. Kind, keys and nominal values must still match; an
incompatible populated package does not prevent fallback candidates from being used.

For example, C14 (`1uF`, `Capacitor_SMD:C_0805_...`) prefers a ceramic `1 мкФ`
card with `package=SMD_0805` over an electrolytic `1 мкФ` card without a package.
DEBUG `Package priority` records both list sizes and the final result count.

## Results and project tables

`findCandidates(component)` returns all matching `CatalogMatch` objects in
catalog card ID order. The data class is defined in
[ElData/ElDBDataParts.py](../ElData/ElDBDataParts.py):

- `part_id`: catalog card reference.
- `type_id`: the card's section reference.
- `key_text`: the first matching key column's text in configured order.
- `matched_fields`: names of the matching key columns.

The leftmost **Status** column in the sole `prj_parts_all` (**Used Parts**) table displays plain colored text: green `Found` for a saved link with sufficient stock, blue `Not enough` for a shortage,
amber `Candidates: N` for unsaved results and red `Not Found` when neither exists.
The `on_board` column remains hidden. `Not Found` rows stay in the same table.
Selecting any cell in a row updates the right panel without saving a link.

The first candidate's or confirmed card's `key_text` is available in the status
tooltip and `MATCHING_LABEL_ROLE`. Component IDs are stored in `Qt.UserRole`,
candidate IDs in `MATCHING_CANDIDATES_ROLE`, presence of a link or candidates in
`MATCHING_STATUS_ROLE`, and a confirmed link flag in `MATCHING_CONFIRMED_ROLE`.
Complete results are available in `ProjWindow.matchingCandidates`.

Automatic results stay in memory until **Save** is clicked in the log.
Save confirms only unique matches; see [saving rules](#running-a-pass-and-using-the-log).
Existing confirmed links are not replaced automatically. Searching does not
change cards, stock quantities or link tables. SQL is implemented only in
`ElData/ElDBScheme.py`, with search access through functions in
`ElData/ElDBDataParts.py`. Reservation tables are described in [Project reservations](project-reservations.en.md).

## Manual matching in the right panel

Manual linking is available on the **Projects** tab without switching to the
catalog. **Auto Link Part** starts automatic candidate matching; **Link** in the
right panel saves the card chosen by the user. An automatic pass is not
required before choosing a card manually.

1. Select a project, then a component row in **Used Parts** (`prj_parts_all`).
   Select any cell in an active row.
2. Choose **Sections** (`section_list`) in the right panel. Sections display
   their full paths, such as `Resistors / SMD`. **Parts** (`parts_list`) lists
   catalog cards from that section and its child sections.
3. Select a card. Its label joins the values of visible key columns with spaces,
   in configured order. The list is sorted ascending by the column marked **Sorted** in Headers,
   using the card section’s effective settings. Labels provide the fallback when no column is marked.
   For example, nominal value and unit keys can produce
   `10 кОм`. Cards are listed regardless of stock availability.
4. Check **Properties** (`prop_list`). Each visible field appears as a table
   row with its column name on the left and its value on the right. Hidden columns
   and internal IDs are excluded. Names and order follow the selected card's section settings.
   **Icon Link** displays the image instead of its path. An empty path uses the
   default icon, following the same rules as the catalog parts table.
5. Click **Link**. If the component already has a confirmed link or automatic
   candidates, confirm replacement in the dialog. **No** preserves the previous match.

If no project component or catalog card is selected, the application warns:
**First select a project component and a catalog part.** No link is saved.

Selecting another project row synchronizes all selectors in the right panel:

- If a confirmed link exists, its catalog card is displayed.
- Otherwise, the first candidate is displayed when candidates exist.
- If neither a link nor candidates exist, the first catalog section matching
  `kind` is selected and its cards, including descendants, are loaded.
  An unknown kind clears the selectors.

When the selected component has candidates, the right panel shows a **Candidates**
caption and the `candidats_list` dropdown containing cards found for that row.
Choosing a candidate updates the section, selected card and property table;
click **Link** to save the link. If no candidates exist or no component is selected,
the dropdown and caption are hidden while the component table remains visible.

Displaying a candidate does not confirm the link. Clicking **Link** writes the
link to `PROJECT_COMPONENT_MATCHES`, clears the review flag, updates the component
table and keeps the component selected. The catalog stock quantity remains unchanged. For an already reserved position,
Link atomically reconciles its reservation and purchases: sufficient available
stock removes the position from purchases, while a shortage remains as purchase
demand. Catalog and purchase views refresh immediately. For an unreserved position,
the link is included when **Reserve parts** is subsequently clicked, just like
a saved automatic match.
Manual selection can link a card that the automatic algorithm did not find;
clicking **Link** does not repeat Value, Kind or mounting checks.

Drag the splitter to resize the right panel. Its width is saved on window close
as `window.project_right_width` and restored when the Projects tab opens.
Switching databases clears the selected component and the right panel lists.

To remove a link, use **Clear stock match** in the main table row's context menu.
The earlier linking workflow is also available: select a card on the catalog tab,
then choose **Link selected stock part** in the project component's context menu.

## Shared catalog search and Reset

The tabs keep independent queries and results. `searchStr/searchBtn` belongs to
**Catalog** and displays results in its catalog table. `search_cmd/search_pattern`
belongs to **Projects** and displays results only in `parts_list`, sorted by the
effective Headers settings. Enter and the search button both run the relevant tab's search.
Typing, running a search or resetting one tab never copies its text or replaces
the other tab's results or selection.

Both use the same parameterized substring-query implementation across part number,
device code, value, units, description and package. `%` and `_` are literal characters;
blank input lists all catalog cards in the relevant result view. Catalog-wide
results show generic columns instead of inheriting hidden columns from the previous
section. Project search preserves the selected component and creates no link.

**Reset** clears the sidebar search, reloads sections and repopulates candidates,
parts and properties for the selected component. Confirmed links and candidate
previews are restored; unmatched rows use their `kind` section.

See [Project reservations](project-reservations.en.md) for reserving stock and
creating purchase requirements.

## Verification

```sh
python -m unittest tests.test_parts_matching tests.test_project_selector -v
./build.sh -t
```

Additional checks in `tests/test_project_grouping.py`, `tests/test_project_ignored.py`
and `tests/test_project_reservations.py` cover grouped quantities, local exclusions,
persistent reservation state, shortage snapshots and transaction rollback.

Tests use temporary catalogs to cover SI units and prefixes, separate keys,
hidden columns, aliases, child sections, model comparisons, SMD/THT and table
model references. `tests/test_project_selector.py` checks manual linking,
replacement confirmation, missing selections, selector synchronization,
database changes, cancellation of a section change in the header editor,
and panel width persistence.

After a successful full run, `build.sh` performs the standard cleanup of the
temporary database and test backups. Failed runs retain diagnostic data and
rotate backups.

## Resistor mismatch correction

In the configured test database, resistors use `value` and `units` as keys,
for example `1` + `кОм`. Previously, aliases included `k`, `kR` and `kΩ`, but not
the full `кОм` suffix, so these cards failed unit checks. The Russian `Ом`
suffix was added for prefixes, along with uppercase comparison.

On a temporary copy of the test database, after migration 10 → 11, all 11
resistors in `SMHome_UniversalRound_ESP32_C3_Mini_v4` received candidates.
In another previously imported project, `51k` and `0,002R` remained unmatched
because those values were absent from the test catalog. This was a missing
nominal value, rather than a package-check error.

## Running a pass and using the log

Automatic matching runs only when **Auto Link Part** is clicked. Loading, importing,
switching projects and repainting tables do not start a search.
`ElLogWnd` shows progress over `PROJECT_COMPONENTS` groups and one line per group:
references, Value, quantity, matching keys or **No match**.

After the pass finishes, the log provides **Cancel** and **Save**:

- **Save** writes only results with exactly one candidate and no existing
  confirmed link to `PROJECT_COMPONENT_MATCHES`. New links receive
  `needs_review=0`. Existing confirmed links and their review flags remain
  unchanged. Ambiguous results and components without candidates are skipped;
  use the right panel to select them manually. After a successful save,
  the component table refreshes and the log closes.
- **Cancel** closes the log without saving links. If matching is still running,
  it stops. Computed candidates remain in memory until the database changes
  or the application closes; individual cards can still be confirmed manually.

**Save** is disabled while matching is running and after a failed or interrupted
pass. Saving uses a single transaction: on failure, no new links are written,
the log stays open, and an error message appears. If project components or the
active database changed after the search, stale results cannot be saved;
run matching again.

Starting another pass searches the catalog again. Changing databases clears
in-memory results. After editing units, click **Auto Link Part** again.
Searching alone does not create confirmed links: use **Save** in the log or
**Link** for a selected card in the right panel.


### Why fewer rows may be marked after a restart

A search can find several candidates for one component. These results appear
as `Candidates: N` and remain in memory. **Save** persists only unique matches.
After a restart, saved links retain `Found` / `Not enough`, while ambiguous unsaved results
become `Not Found` until another search runs. This is not a lost saved link: choose
a card manually and click **Link** for that component.

## Ignoring project positions

Right-click a row in **Used Parts** and choose **Ignore**. **Status** displays
**Ignored** and the entire row is disabled and grey. There is no separate Ignore
column. The row updates in place: the cursor, vertical and horizontal scroll
positions stay unchanged. Its context menu remains available: choose **Do not ignore**
to restore processing. **Ignored** is restored from the database after restarting.
Ignored positions are excluded from automatic candidate
search, manual linking, reservations and purchases. Existing confirmed links
are retained so they can be used again after restoring the position.

The local `PROJECT_COMPONENTS.ignored` flag defaults to 0 and survives restarts
and reimport of a retained position. It is independent of source DNP and
on-board flags. If the project is already reserved, toggling Ignore rebuilds
its reservation and purchase snapshots atomically; the project remains reserved.
Changing Ignore during a matching pass cancels that pass. Previously completed
results cannot be saved after the active-position snapshot changes.
Schema migration 13 → 14 adds the flag with all existing positions active.

## Stock links during repeat imports

Reloading a source does not run automatic matching. Surviving positions retain
the chosen card and Ignore; new positions do not get an arbitrary stock link.
If new identical instances join an existing group with unambiguous local choices,
they increase its quantity with those choices. Groups with different links or
Ignore states do not merge. Split groups pass their local choices to surviving
source members. Changed requirements may set needs_review without replacing a card.

Reserved projects can be reimported: removal and quantity changes reconcile
reservations, purchases and the successful-import timestamp in one transaction.
