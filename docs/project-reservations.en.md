# Project part reservations

[Русская версия](project-reservations.md)

**Reserve parts** (`reserve_cmd`) creates reservations only when clicked.
`PROJECTS.reserved` persists the state across restarts. The button then becomes
**Release reservations**.

Each matched position creates a `PROJECT_RESERVATIONS` row containing the project,
project component, catalog card and full required `quantity`. The catalog's
**Reserved** column sums this demand per card. Stock quantities do not decrease.
DNP positions, ignored positions (`ignored=1`) and positions with `on_board=0` are excluded.

Available quantity is the card's stock minus previously reserved demand.
Only each position's shortage is recorded for purchase. Positions sharing a card
consume the remaining stock in component ID order. For example, stock 5 and demands
3 and 4 produce no purchase for the first position and a purchase of 2 for the second.
A subsequent project requiring 2 needs to purchase 2. Blank or unknown stock and
negative available quantities count as zero.

`PROJECT_PURCHASES` stores the project, project component, optional catalog card,
purchase quantity, original value, footprint, additional `properties_json`, model,
description and normalized nominal value/unit. Unmatched positions create purchase
rows for their entire demand without a catalog card reference. There is no purchase
interface yet.

State, reservations and purchases are committed in one transaction; failures roll
back all changes. Reserving an already reserved project does not create duplicates.
Releasing deletes only that project's reservations and purchases and clears its state.
Other projects' purchases remain snapshots of demand when they were reserved; release
and reserve the relevant project again to recalculate its snapshot.

Release reservations before changing stock matches or reimporting requirements.
Deleting a project removes its reservations and purchases. Database references prevent
deletion of reserved catalog cards. Schema migration 12 → 13 adds the state column and
two tables; existing projects initially remain unreserved.

Checks: `tests/test_project_reservations.py`, `tests/test_project_selector.py`.

Changing Ignore for an already reserved project automatically rebuilds that
project's reservations and purchases in one transaction. Ignored positions
release their demand and create no purchases; restoring a position includes
it again. Other projects are not recalculated.
