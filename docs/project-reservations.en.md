# Project part reservations

[Русская версия](project-reservations.md)

Updated: November 27, 2026. Application schema **14**.

## Reserve and release

**Reserve parts** (`reserve_cmd`) writes demand only when clicked.
`PROJECTS.reserved` persists the state across restarts. The button then becomes
**Release reservations**. `d_reserv_status` displays **Reserved** or **Not reserved**
in the interface language and updates when the language changes. No selected
project displays `--`; loading a project reads its persisted reservation state.
Reserving an already reserved project creates no duplicates.

Each matched active position creates a `PROJECT_RESERVATIONS` row containing
the project, project component, catalog card and full required `quantity`.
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

`PROJECT_PURCHASES` stores the project, project component, optional catalog card,
purchase quantity, original value, footprint, additional `properties_json`, model,
description and normalized nominal value/unit. Unmatched positions create purchase
rows for their entire demand without a catalog reference. There is no purchase UI yet.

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

Migration 12 → 13 adds the state and reservation/purchase tables; existing projects
start unreserved. Migration 13 → 14 adds local ignored flags; existing positions
start active.

- [Table fields](database-schema.en.md#project_reservations).
- [Migrations](database-migrations.en.md#12--13-project-reservations-and-purchases).
- [Ignored positions](parts-matching.en.md#ignoring-project-positions).
- Checks: `tests/test_project_reservations.py`, `tests/test_project_ignored.py`,
  `tests/test_project_selector.py`. Full run: `./build.sh -t`.
