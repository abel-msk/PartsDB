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

Order creation and completion are described below.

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
use `cur_order_tbl_fixed` automatically; other tables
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
`cur_order_tbl` shows every public order field: shop, order number, quantity, status and
creation date. Internal IDs remain in model metadata. Status and date update
when the language changes. Shop, quantity, status and date widths are saved under
`cur_order_tbl_fixed`; the order number fills the remaining space. The 500-pixel
threshold does not apply.

Order creation accepts a positive whole part quantity, defaulting to 1.
Saving an order immediately removes its source positions from purchases. The
list excludes positions covered by active or delivered orders, including after
refresh or restart. Revoking an order restores its positions. Dismissing the
creation dialog changes nothing. New positions in other projects and changed
source requirements remain available for purchase.
Creating an order marks its source positions in `prj_parts_all` with green
**Ordered** status. Refreshing or restarting restores the status from durable
`_purchase_sources` links in the order without changing confirmed catalog matches.
Active and delivered orders retain the status; cancelling restores the usual
matching status. Changed requirements do not inherit Ordered from an earlier
order. Ignored rows keep their grey status. The Ordered label is the same in both
interface languages.

`ordered_detail_tbl` displays the section, total order quantity and part properties
saved with the order. Stock parts copy their properties; unmatched parts use the
purchase/draft section and available properties. All values are editable and
saved immediately, including section and quantity. Captions and ordering follow
the selected catalog section: hidden fields and internal IDs are omitted, and
key field captions are bold. Total order quantity replaces the stock quantity
field and also appears in `cur_order_tbl`. Catalog changes do not alter the
snapshot; editing the order leaves the catalog unchanged. Orders without a part
still allow editing their section and quantity.

`order_complete_cmd` offers Delivered, Revoked / deleted and Back. Revocation
sets status `Cancel` without changing the catalog. Delivery applies the saved
properties to the linked catalog card and adds the order quantity to current
stock; an empty stock quantity is replaced with the received quantity. If the
card is missing, a new card is created in the saved section. The part is marked
present and the order becomes `completed`. Catalog changes and status commit
atomically; repeated completion is rejected. Errors roll everything back;
dismissing the prompt or choosing Back changes nothing.

`cur_order_tbl` contains only active orders. `hist_order_tbl` contains only
Cancel and completed orders, newest creation date first. Cancel status is red;
Completed is green. Closing an order with either outcome selects its history row
while keeping Current orders open. Selecting history displays its snapshot in
`ordered_detail_tbl`: cell editors allow text selection and copying, while edits
are discarded without changing the model or database. Icon changes and repeated
completion are disabled. Selecting an active order enables property saving again.

`proj_selector` lists the projects served by the selected order. Selecting a
project populates `parts_by_project` with two columns, Field | Value, containing
each original position's model, value, footprint, quantity to buy and project
references. The `ord_proj_open_cmd` button opens the selected project using its
plugin's application and arguments without changing the Projects tab selection.
The button is disabled for deleted projects or projects without a source path. This data is
saved in the order snapshot and remains available after reservations are released
or a project is reimported or deleted. Projects with identical names retain
distinct internal identities. Legacy orders without source snapshots have an
empty project list.

When the section's icon field is visible, drop an image from a file or browser
onto either its field caption or the icon in the Value column. The table uses the
shared `IconCellDelegate` in `DropOnly` mode, reusing image decoding, safe image
copying and PNG saving. The PNG is saved in the icon directory and its path only in the order
snapshot. Changing orders cancels pending drops. Value fills the remaining width
while Field retains its independently saved width.

`PurchaseWindow` in `ElPurchaseWindow.py` owns purchase models, editors, card saving,
translations and purchase table preferences. `OrderProcessing` in
`ElOrderProcessing.py` owns order models, commands and table preferences. Switching
databases updates both controllers and clears their previous selections.
`ProjWindow` signals reservation changes through
`reservationsChanged`; `partSaved` refreshes project matches after card creation.
After a successful delivery, `OrderProcessing.partReceived(part_id)` recomputes
the current project's candidates, preserves the selected component and selects
the received card in the matching section and part selectors.
`catalogSelectionRequested(part_id)` selects the same section and card in the
main catalog, clearing search. Both signals fire after the database commit;
revocation, prompt dismissal and failures emit neither signal.
Shared table sizing lives in `ElTableLayout.py` (`SimpleTableLayout`).

Purchase and order tables have separate tabs. Purchases displays requirements,
projects and the new card draft; its toolbar contains the card Save button.
Orders displays current orders with all their public fields and history. Creating
an order opens Orders and selects the new row. Revisiting the tab refreshes the
list while retaining selection.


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
refresh after saving. Order creation and completion are described above.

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

The Purchases splitter, `purchase_spliter`, restores the right project/draft
panel width from `window.purchase_right_width`. The Orders splitter,
`order_splitter`, independently restores its detail panel from
`window.order_right_width`. Closing the window updates a value only if its tab
has been visited. Unvisited tabs retain their existing preferences. Window
resizing gives extra space to the left pane.

Catalog, Projects, Purchases and Orders splitter sizes are collected into configuration
only in `MainWindow.closeEvent()`. Dragging splitters and switching tabs do not
update these preferences. `main.py` writes the file after the application event
loop exits.
