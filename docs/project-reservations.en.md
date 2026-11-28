# Project part reservations

[Русская версия](project-reservations.md)

Updated: November 28, 2026. Application schema **15**.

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
order. Blank or unknown stock and negative availability count as zero.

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
row. Selecting it fills `in_proj_tbl` with separate Project and Quantity to buy columns
for each project. Multiple source positions within a project are summed; projects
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
For purchase and order tables, saved widths define proportions: columns scale
on both growth and shrinkage, and their total fills the viewport down to
500 logical pixels (points on macOS). Below this threshold columns stop shrinking
and horizontal scrolling appears.
Automatic resizing does not overwrite saved proportions. These proportions survive
refresh, selection/language changes and restart. Switching
databases restores that database's settings. Order tables restore widths when their
models are populated; their columns are identified by position until their schema is defined.


`PURCHASE_TABLE_SCALE_COLUMNS` in `ElConstants.py` controls `purchase_tbl` only.
The default `False` disables automatic column scaling: manually adjusted widths
are saved in absolute logical pixels (points on macOS), restored on refresh/restart,
and horizontal scrolling appears if the columns do not fit. `True` enables the
proportional mode described above. Absolute widths use `purchase_tbl_absolute`
in `PROJECT_COLUMN_WIDTHS.table_name`; proportions keep `purchase_tbl`, so toggling
the constant cannot confuse pixels with proportions.

In `in_proj_tbl`, only the right Quantity to buy column width is saved; the left
Project column fills the remaining space. In `purch_part_tbl`, only the left
Field column width is saved; the right Value column fills the remaining space.
Both tables fill their available width when the window is resized.

`PurchaseWindow` in `ElPurchaseWindow.py` owns purchase models, editors, card saving,
translations and table preferences. `ProjWindow` signals reservation changes through
`reservationsChanged`; `partSaved` refreshes project matches after card creation.
Shared table sizing lives in `ElTableLayout.py`.

## Create a card from a purchase

Edit the Value column as in the catalog: integers and decimal comma are validated,
BOOLEAN fields use checkboxes, and Auto SI fields use the selected section's unit
reference. Creation/modification timestamps remain read-only. Edits stay in the
draft until **Save part to catalog** (`save_part_cmd`) is clicked.

Save creates one new PARTS row in the selected section, forces `present=false`,
and links **all source component groups** of the selected purchase to that card,
across every contributing project. A new draft starts with present unchecked and quantity zero to avoid copying stock
from an existing card; explicitly edited quantities are retained.
Visible key fields are required. SI values are normalized and creation time is set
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

Release reservations before manually changing stock matches. Reimport is allowed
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
