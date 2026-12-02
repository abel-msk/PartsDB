# Project part reservations

[Русская версия](project-reservations.md)

Updated: November 30, 2026. Application schema **15**.

## Reserve and release

**Reserve parts** (`reserve_cmd`) writes demand only when clicked.
`PROJECTS.reserved` persists the state across restarts. The button then becomes
**Release reservations**. `d_reserv_status` displays **Reserved** or **Not reserved**
in the interface language and updates when the language changes. No selected
project displays `--`; loading a project reads its persisted reservation state.
Reserving an already reserved project creates no duplicates.

Each active position creates a `PROJECT_RESERVATIONS` row containing
the project, project component, optional catalog card and full required `quantity`.
Unmatched positions have `part_id=NULL`. The same row stores `purchase_quantity`
and the imported attributes; no separate purchase table is used.
The catalog's **Reserved** column sums this demand per card. Stock quantities
do not decrease. Ignored positions (`ignored=1`), DNP positions and positions
with `on_board=0` create neither reservations nor purchases.

State, reservations and purchases commit in one transaction. Failure rolls back
the entire operation. Release deletes only the selected project's reservations
and purchases and clears its state.

## Shortages and purchases

Available quantity is the card's stock minus previously reserved demand.
Each position creates a purchase only for its own shortage, capped at its full
demand. Positions sharing a card consume availability in internal component ID
order. If `present IN (1, 'True')` and quantity is blank or NULL, the count is
unknown: matched positions are fully reserved without creating purchases, including
when several projects share the card. A blank quantity without the presence flag
creates purchase demand for the full requirement. An explicit numeric zero means
no available stock; numeric quantities retain the shortage calculation. Negative
availability counts as zero.

Example: stock is 5, and two project positions require 3 and 4 units.

| Position | Demand | Available before position | Buy |
|---|---|---|---|
| First | 3 | 5 | 0 |
| Second | 4 | 2 | 2 |
| Position in the next project | 2 | 0 | 2 |

The first project's reservation is 7 and the second's is 2. Reservations represent
full demand, including quantities not yet covered by stock.

`PROJECT_RESERVATIONS` stores the project, project component, optional catalog card,
`purchase_quantity`, original value, footprint, additional `properties_json`, model,
description and normalized nominal value/unit. Unmatched positions create purchase
rows with purchase_quantity equal to full demand without a catalog reference. The Purchases tab displays these snapshots in `purchase_tbl` across all reserved
projects. Shortages sharing a catalog card are summed. Unmatched positions are
combined by kind, original value, footprint, model and additional requirements;
source references and symbol IDs do not affect grouping. Different additional
parameters stay separate. Matched and unmatched requirements remain separate.

Columns show part/model, value, footprint, quantity to buy and additional parameters.
There is no Projects column: requirements from different projects share one purchase
row. Selecting it fills `in_proj_tbl` with Project, Quantity to buy and Reference
(`reference`) columns for each project.
References from every contributing group in that project are joined with commas
without duplicates, for example `R1, R6`.
Multiple source positions within a project are summed; projects
with identical names remain separate. The breakdown clears when selection is lost. Internal IDs and all source rows remain in the model.
The list refreshes on opening the tab, reservation/release, Ignore, project
reload/deletion and database switching; it is restored from the database after restart.
Unreserved projects do not contribute. `purch_part_tbl` starts with an editable Section row containing the complete
section/subsection path, separated by `/`. Its combo box lists catalog sections.
The remaining rows show visible fields in separate Field and Value columns, in
configured header order; choosing another section rebuilds its headers and retains
pending common fields. Matched purchases show
current stock-card values. For unmatched purchases the section is resolved from
kind using the same basic type/alias rules as the project selector; visible keys
are filled from purchase attributes (model/value, nominal/unit, footprint) or
additional properties named by the field or its configured title. Other fields
remain blank. Internal IDs and hidden fields are excluded. The property fields clear when
selection is lost. A purchase without a matching kind can still select a section from the first row. Built-in labels follow the interface language.

Order creation is not implemented.

Column widths are saved independently for all purchase-tab tables: purchases,
card properties, source projects, current orders, order history and order details.
Drag a column boundary to save changed proportions in the active database's PROJECT_COLUMN_WIDTHS.
Unitless shares sum to 1,000,000; automatic resizing and unchanged ratios cause no writes.
For order history (and purchases when proportional mode is enabled), saved widths define proportions: columns scale
on both growth and shrinkage, and their total fills the viewport down to
500 logical pixels (points on macOS). Below this threshold columns stop shrinking
and horizontal scrolling appears.
Automatic resizing does not overwrite saved proportions. These proportions survive
refresh, selection/language changes and restart. Switching
databases restores that database's settings. Order history restores widths when its
model is populated; its columns are identified by position until its schema is defined.


`SimpleTableLayout` receives an explicit `scale_columns=True` or
`scale_columns=False` at each call site. `purchase_tbl` uses `False`: manually
adjusted widths are saved in logical pixels and restored after refresh/restart;
horizontal scrolling appears if the columns do not fit. Other current layouts
use `True`, enabling proportional sizing or a table-specific stretch column.

The layout derives the stretch field and persistence key from `table_name`;
callers no longer provide these settings. Absolute purchase widths use
`purchase_tbl_absolute` in `PROJECT_COLUMN_WIDTHS.table_name`; proportional
purchase widths use `purchase_tbl`, keeping both modes independent. Order tables
use `cur_order_tbl_fixed` / `order_detail_tbl_fixed` automatically; other tables
retain their own names as settings keys. Known stretch columns come from the
purchase/order table definitions in `ElConstants.py`.

In `in_proj_tbl`, Quantity to buy and Reference column widths are saved; the left
Project column fills the remaining space. Resizing any of the three columns with
the mouse is saved on release. Dragging a boundary redistributes space between
adjacent columns: expanding Quantity to buy shrinks Reference without changing
Project. Refreshing the list and reopening the database
restore saved widths. Narrow windows temporarily compress columns without
overwriting stored preferences.
In `purch_part_tbl`, only the left
Field column width is saved; the right Value column fills the remaining space.
These tables fill their available width when the window is resized.
`cur_order_tbl` and `order_detail_tbl` use the same behavior: the left column
(Shop or Field) has a saved fixed width, while the right column (Order number
or Value) fills the remaining space. The 500-pixel threshold does not apply.
Fixed preferences use separate keys, `cur_order_tbl_fixed` and
`order_detail_tbl_fixed`, so earlier proportions are never interpreted as pixels.

`PurchaseWindow` in `ElPurchaseWindow.py` owns purchase models, editors, card saving,
translations and purchase table preferences. `OrderProcessing` in
`ElOrderProcessing.py` owns order models, commands and table preferences. Switching
databases updates both controllers and clears their previous selections.
`ProjWindow` signals reservation changes through
`reservationsChanged`; `partSaved` refreshes project matches after card creation.
Shared table sizing lives in `ElTableLayout.py` (`SimpleTableLayout`).

The right order panel in `purchase_spliter` can shrink independently of the
combined button labels. When its width is insufficient for one row, order
commands stack vertically; expanding the panel restores the horizontal row.


## Create a card from a purchase

The Value and Unit fields in `purch_part_tbl` retain the original project scale:
`100nF` becomes value `100` and unit `nF`, rather than `0.0000001 F`. The draft
uses the original `value_raw` spelling; normalized importer metadata is a fallback
when that spelling cannot be parsed. For an already grouped purchase with
multiple project sources in different scales (for example `100nF` and `0.1uF`),
the first source wins, ordered by project/component ID. This also applies when
the linked stock card uses a different scale. Pending manual edits take precedence.
Saving retains that value/unit pair in PARTS and separately calculates
`reduced_val` / `reduced_val_units` in base SI units. Hiding the Unit column does
not discard the source unit on Save. Original project snapshots remain unchanged.

Edit the Value column as in the catalog: integers and decimal comma are validated,
BOOLEAN fields use checkboxes, and Auto SI fields use the selected section's unit
reference. Creation/modification timestamps remain read-only. Edits stay in the
draft until **Save part to catalog** (`save_part_cmd`) is clicked.

Save creates one new PARTS row in the selected section, forces `present=false`,
and links **all source component groups** of the selected purchase to that card,
across every contributing project. A new draft starts with present unchecked and quantity zero to avoid copying stock
from an existing card; explicitly edited quantities are retained.
Visible key fields are required. Reduced SI fields are calculated separately and creation time is set
through the regular catalog insertion path. Source values and project import dates
are retained; confirmed matches are updated to the new card.

Creation, links and recalculation of affected projects' reservations/shortages form
one transaction. Projects remain reserved. An error leaves no orphan card or partial
links. If source demand, links or Ignore changed after the draft was loaded, saving
is rejected; refresh the list. For a previously matched purchase, saving rebinds the
whole contributing project positions, releasing their former stock-card demand.

The purchase list, per-project breakdown, selected card fields and loaded catalog
refresh after saving. Order creation is still not implemented.

## Project changes and Ignore

**Link** saves manual matches in the same table as automatic matches.
An already reserved project does not need to be released: the link, reservations
and purchases are reconciled in one transaction, and catalog and purchase views
refresh immediately. Sufficient available stock removes the position from purchases;
otherwise only the shortage remains. Replacing a link releases the previous card,
and clearing it restores the full unmatched purchase demand. Failure rolls back
the whole operation. For an unreserved project, Link saves only the match;
**Reserve parts** creates the reservation, just as for saved automatic matches.

Reimport is allowed
for reserved projects: saved links and Ignore survive, removed positions release
demand, and quantities follow the new source. Reservations and purchases are
reconciled in the same transaction as the import.
Deleting a project removes its reservations and purchases while retaining stock
cards. Reserved catalog cards cannot be deleted.

Toggling **Ignore / Do not ignore** on a reserved project's position automatically
rebuilds its reservations and purchases in one transaction. Ignoring releases that
position's demand and removes its purchase; restoring includes it again. The
project remains reserved and confirmed stock links are retained.

Other projects are not recalculated automatically. Their purchases remain
snapshots from reservation time. Release and reserve the relevant project again
to recalculate its snapshot.

## Schema and checks

The revised migration 12 → 13 adds the state and unified reservation table; existing projects
start unreserved. Migration 13 → 14 adds local ignored flags; existing positions
start active.

- [Table fields](database-schema.en.md#project_reservations).
- [Migrations](database-migrations.en.md#12--13-project-reservations-and-purchases).
- [Ignored positions](parts-matching.en.md#ignoring-project-positions).
- Checks: `tests/test_project_reservations.py`, `tests/test_project_ignored.py`,
  `tests/test_project_selector.py`. Full run: `./build.sh -t`.

The horizontal Purchases splitter restores the right order panel width from
`window.purchase_right_width` in the application configuration. Closing the
window updates the value after Purchases has been shown. Closing on another
tab without visiting Purchases preserves the existing preference. Window
resizing gives extra space to the left pane while retaining the order panel
width, as on the Projects tab.

Catalog, Projects and Purchases splitter sizes are collected into configuration
only in `MainWindow.closeEvent()`. Dragging splitters and switching tabs do not
update these preferences. `main.py` writes the file after the application event
loop exits.
