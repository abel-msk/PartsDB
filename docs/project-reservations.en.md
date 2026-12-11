# Project part reservations

[Русская версия](project-reservations.md)

Updated: November 30, 2026. Application schema **15**.

## Reserve and release

The component table uses `ProjectPartsModel` in `ElProjectPartsModel.py` for loading,
editing DNP, status colors and translations. DNP displays Yes/No or Да/Нет while
keeping a raw boolean. [Model and translations](catalog-keys-and-layout.en.md#component-table-model-and-translations).


**Reserve parts** (`reserve_cmd`) writes demand only when clicked.
`PROJECTS.reserved` persists the state across restarts. The button then becomes
**Release reservations**. `d_reserv_status` displays **Reserved** or **Not reserved**
in the interface language and updates when the language changes. No selected
project displays `--`; loading a project reads its persisted reservation state.
Reserving an already reserved project creates no duplicates.

Only confirmed catalog links enter the stock reservation. After **Reserve parts**,
a linked position with sufficient available stock shows **Reserved** in dark green
(`#006400`), localized as «Зарезервировано» in Russian. A matched shortage stays **Not enough**
in blue. Unmatched positions retain **Not Found** (or unsaved candidate status) and
are not reserved. Their NULL-linked rows remain purchase-demand snapshots, excluded
from stock reservation totals. Release restores Found / Not enough; reopening the
project restores Reserved from persisted reservations. Ordered and Ignored keep priority.

Whole-project reservation creates a `PROJECT_RESERVATIONS` row for each active position, containing
the project, project component, optional catalog card and full required `quantity`.
Unmatched positions have `part_id=NULL`. The same row stores `purchase_quantity`
and the imported attributes; no separate purchase table is used.
The catalog's **Reserved** column sums this demand per card. Stock quantities
do not decrease. Ignored positions (`ignored=1`), DNP positions and positions
with `on_board=0` create neither reservations nor purchases.

State, reservations and purchases commit in one transaction. Failure rolls back
the entire operation. Release deletes only the selected project's reservations
and purchases and clears its state.

## Unused positions and manual DNP removal

Positions with `dnp=1` or `on_board=0` display grey **Not Used** (`#808080`), even
when a matching stock card is available. Ignore retains its separate status and priority.
Right-click a DNP row and choose **Clear DNP** to clear its flag in the local database.
The status updates immediately; the confirmed stock link remains and the position is
not reserved automatically. The change survives application restart. Reimport reads
the DNP value from the source project again; this command does not edit the source.

**Release project reservations** in the context menu clears every reservation of the
selected project, including manually reserved positions and partial reservations.
The bulk button uses the same release operation. Other projects retain their reservations.

## Per-position reservation and continued matching

Right-click a matched active row and choose **Reserve part**. Only that position is
reserved; **Release reservation** releases it without affecting other positions.
The project button reserves all eligible matched rows, including those still unreserved
after partial reservation. Once all are reserved, the button releases the whole project.
Partial membership persists across project/database reloads.

**Auto Link Part** remains enabled after reservation. Search and Save process only
unreserved, non-ignored positions; reserved rows and their confirmed links stay untouched.
New matches are saved without automatically adding them to the stock reservation.
Reserve them explicitly from the row menu or with the whole-project button.
Membership changes during a pass invalidate its Save snapshot. Reimport and manual edits
reconcile existing members without expanding the reserved set to newly matched positions.
Removing Ignore does not reserve a restored position until an explicit reservation action.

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
rows with purchase_quantity equal to full demand without a catalog reference. Shortages remain available to project reservation and order processing.

## Orders

The **Order part** button (`order_part_cmd`) on Projects opens the order creation dialog.
The same command is available from a row's right-click menu. It selects the clicked
row and uses the same quantity calculation and stock warning. Ordering is disabled
for ignored rows.
It captures only the selected project position, its confirmed catalog link or imported properties,
and its original source requirement. The selected catalog section supplies property headers.
The selected row in `prj_parts_all` supplies the order; without a selected row the dialog stays closed.
For a confirmed catalog match, the quantity is the row demand minus available stock.
Available stock excludes other positions' reservations; the selected row's own reservation
is not subtracted again. The calculation uses current quantities even before project reservation.
A present card with an unknown count follows reservation rules and produces no calculated shortage.
Zero shortage is displayed as 0 and disables OK until a positive quantity is entered.
Unmatched rows skip stock calculation and start at 1 for manual input.
The dialog accepts a shop, order number and editable positive whole quantity.
Before opening order creation for a part already in stock, a warning asks whether to continue.
This includes partial stock and presence with an unknown count. No cancels before the order dialog.
Cancelling changes nothing. Saving opens Orders and selects the new record.

Order table widths are saved independently in the active database. History columns
scale proportionally down to 500 logical pixels; narrower views scroll horizontally.
Automatic resizing does not overwrite saved preferences.

`cur_order_tbl` shows every public order field: shop, order number, quantity, status and
creation date. Internal IDs remain in model metadata. Status and date update
when the language changes. Shop, quantity, status and date widths are saved under
`cur_order_tbl_fixed`; the order number fills the remaining space. The 500-pixel
threshold does not apply.

The proposed quantity can be edited; only a positive whole quantity can be saved.
Saving an order immediately covers its source requirements. Shortage calculations
exclude positions covered by active or delivered orders, including after
refresh or restart. Revoking an order restores its positions. Dismissing the
creation dialog changes nothing. New positions in other projects and changed
source requirements remain available for purchase.
Creating an order marks its source positions in `prj_parts_all` with green
**Ordered** status. Refreshing or restarting restores the status from durable
`_purchase_sources` links in the order without changing confirmed catalog matches.
Active and delivered orders retain the status; cancelling restores the usual
matching status. Changed requirements do not inherit Ordered from an earlier
order. Ignored rows keep their fixed grey status (`#808080`) in every theme. Ordered is shown as «Заказано» in Russian and Ordered in English.

`ordered_detail_tbl` displays the section, total order quantity and part properties
saved with the order. Stock parts copy their properties; unmatched parts use the
selected project section and available properties. All values are editable and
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

`OrderProcessing` in `ElOrderProcessing.py` independently owns order models, commands
and table preferences. Switching databases clears its previous selection.
`ProjWindow.reservationsChanged` and order changes refresh catalog reservation totals.
After a successful delivery, `OrderProcessing.partReceived(part_id)` recomputes
the current project's candidates, preserves the selected component and selects
the received card in the matching section and part selectors.
`catalogSelectionRequested(part_id)` selects the same section and card in the
main catalog, clearing search. Both signals fire after the database commit;
revocation, prompt dismissal and failures emit neither signal.
Shared table sizing lives in `ElTableLayout.py` (`SimpleTableLayout`).

## Project changes and Ignore

**Link** saves manual matches in the same table as automatic matches.
An already reserved position does not need to be released: its link, reservations
and purchases are reconciled in one transaction, and catalog reservation totals
refresh immediately. Sufficient available stock removes the position from purchases;
otherwise only the shortage remains. Replacing a link releases the previous card,
and clearing it restores the full unmatched purchase demand. Failure rolls back
the whole operation. For an unreserved position, Link saves only the match, including in a partially reserved project;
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

The Orders splitter, `order_splitter`, restores its detail panel from
`window.order_right_width`. Closing the window saves initialized splitters only.
Unvisited tabs retain existing preferences. Extra width goes to the left pane.
Catalog, Projects and Orders splitter sizes are collected in `MainWindow.closeEvent()`.
`main.py` writes configuration after the event loop exits.
