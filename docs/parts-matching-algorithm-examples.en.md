# Matching project components to the catalog: steps and examples

[Русская версия](parts-matching-algorithm-examples.md)

Updated: November 26, 2026. This document describes the current implementation in
[ElPartsMatching.py](../ElPartsMatching.py), class `PartsMatching`.
All catalog cards and labels A–H below are fictional. The personal stock database
was not used to prepare these examples.

## 1. Input

Matching one project component requires three fields:

| Project field | Purpose | Example |
|---|---|---|
| `Value`, represented as `value_raw` | Original nominal value or model | `100nF`, `AMS1117-3.3` |
| `kind` | Basic type and search scope | `capacitor`, `ic` |
| `Footprint`, represented as `footprint` | Package compatibility | `Capacitor_SMD:C_0805` |

Input dictionaries support `value`; if absent, `value_raw` is used. Separate
`model` and `nominal` fields do not replace Value. A blank Value immediately
returns an empty candidate list.

The catalog supplies sections, basic types and aliases, key columns, SI units,
card field values and `package`. Matching uses current database references,
not folder names or a predefined parts list.

## 2. Overall sequence

```mermaid
flowchart TD
    A["Value + kind + Footprint"] --> B["Find the basic type and its aliases"]
    B --> C["Select corresponding sections and all descendants"]
    C --> D["Read visible key columns"]
    D --> E{"Is Value a number with a recognized SI unit?"}
    E -->|Yes| F["Compare dimensions and numbers using multipliers"]
    E -->|No| G["Compare keys; truncate part_num to the shorter length"]
    F --> H{"Does the value match?"}
    G --> H
    H -->|Yes| I["Find full package in Footprint, otherwise find all its tokens"]
    H -->|No| J["Skip the card"]
    I --> K{"Is the package compatible or the check skipped?"}
    K -->|Yes| L["Keep the candidate ID and first matching key text"]
    K -->|No| J
```

Every card in the selected scope goes through these checks. Finding the first
match does not stop the search: all candidates are returned.

## 3. Selecting sections by Kind

First, `kind` is compared with `BASIC_TYPES` names. Case, underscores and
separating punctuation are normalized. Configured `alias_of_id` references
are also considered.

If there is no direct name, standard mappings are used, for example:

| `kind` | Catalog basic type |
|---|---|
| `capacitor` | Capacitor |
| `resistor` | Resistor |
| `ic` | Integrated circuit |
| `connector` | Jack and Plug |
| `module` | Sub-assembly or module |
| `crystal` | Crystal or oscillator |
| `mounting_hole` | Hardware |

A recursive CTE selects the corresponding sections and all their descendants.
A child section is included even if it has a different basic type; its keys
come from its own effective header settings.

**Example tree:**

```text
Passive components             basic type Capacitor
└── Ceramic                    basic type Capacitor
    └── Small packages         basic type Miscellaneous

Demonstration capacitors       basic type Miscellaneous, separate root
```

For `kind=capacitor`, the first three sections are searched. The separate root
“Demonstration capacitors” is not included merely because of its name.
Without a corresponding basic type or alias, the result is empty; the search
does not automatically expand to the entire catalog.

## 4. Key columns

Fields whose effective `HEADERS.is_key` setting is enabled are searched.
Settings inherit from ancestors; `position` determines ordering.
Hidden columns are excluded even when marked as keys.

For numeric comparison, a visible `units` column can supply a unit even if it
is not itself a key. Visible `package` is used by the final package check.
Hidden `units` and `package` do not supply auxiliary data.

**Example:** a section has keys `device_code`, then `part_num`. A card contains:

```text
device_code = AMS1117-3.3
part_num    = Another model
description = AMS1117-3.3 regulator
```

Value `AMS1117-3.3` matches `device_code`. The displayed key text is
`AMS1117-3.3`, rather than `Another model`. A match in `description` alone is
irrelevant unless that column is a key.

## 5. SI-unit branch

### 5.1. Recognizing Value

This branch applies when the entire Value parses as a number followed by a
known unit or prefixed unit. Examples: `100nF`, `4,7uF`, `1kR`, `1K`, `1M`, `320uH`.

Units, multipliers and dimensions come from `SI_UNITS`; additional spellings
come from `SI_UNIT_ALIASES`. Aliases are edited for their owning unit in the
reference dialog; for example, `кОм` belongs to Kiloohm. Changing a unit's
multiplier also affects its aliases, without duplicating the multiplier.
English and Russian spellings, decimal dots and commas, `u`, `µ`, `μ`, and
resistance forms such as `R`, `Ω`, `k`, `K`, `M` are supported.

Both sides of unit comparison—the Value suffix and reference spellings—are
converted to uppercase. Thus `кОм`, `КОМ` and `ком` are recognized equally.
Resistance supports short prefixes and full spellings ending in `Ом`.

This comparison also ignores the difference between `m` and `M`. When uppercase
normalization merges spellings with different multipliers, such as `mR` and
`MR`, every interpretation is retained and all corresponding cards are returned
as candidates. The algorithm does not automatically choose milli or mega;
confirmation is required. An unknown unit takes the literal-value branch.

### 5.2. Obtaining the card's unit

Each card key supports these alternatives:

1. Number and unit together: `0.1uF`.
2. A numeric key and a standalone unit in another key:
   `value=100`, `device_code=nF`, both marked as keys.
3. A numeric key and a unit in the visible `units` column:
   `value=100`, `units=нФ`.
4. If no separate unit is populated or found in the keys, the basic type's
   assigned base unit is used.

The final alternative does not guess a prefix. Capacitor's base unit is F:
`0.0000001` without a separate unit can match `100nF`, whereas `100` without a
unit means 100 F, not 100 nF. If `units` contains unknown text and no suitable
unit occurs in the keys, the numeric card does not receive a default dimension.

### 5.3. Comparing numbers and dimensions separately

A match requires:

```text
Project base unit = card base unit

Project number × project multiplier = card number × card multiplier
```

Comparison uses `Decimal`, without an approximate-equality tolerance.

Example:

```text
100 nF = 100 × 0.000000001 F = 0.0000001 F
0.1 uF = 0.1 × 0.000001 F   = 0.0000001 F
```

These expressions match. The same unscaled number with another prefix or
dimension may not match.

| Project Value | Card key | Card unit | Value result |
|---|---|---|---|
| `100nF` | `100` | `нФ` | Match |
| `100nF` | `0.1uF` | Within the key | Match |
| `100nF` | `0.0000001` | Base F, separate unit blank | Match |
| `100nF` | `100` | `мкФ` | Reject: 100 uF rather than 100 nF |
| `100nF` | `100` | `V` | Reject: different dimension |
| `100nF` | `100` | Base F, separate unit blank | Reject: 100 F |
| `1K` | `1000` | `Ом` | Match: 1000 Ω |
| `1K` | `1` | `кОм` | Match: 1000 Ω |
| `4.7K` | `4.7` | `КОМ` | Match: 4700 Ω |
| `1mΩ` | `1` | `mR` | Match; uppercase normalization can cause milli/mega ambiguity |
| `1M` | `1` | `M` | Match: 1000000 Ω |
| `1mΩ` | `1` | `M` | Mega-interpretation candidate after uppercase normalization; confirmation required |

This table assumes a suitable Kind and does not yet apply the package check.

## 6. Branch without a recognized SI unit

Value is compared with every visible key. For `part_num`, comparison uses the
shorter nonempty string's length and ignores the longer suffix. For example,
`AMS1117` ↔ `AMS1117-3.3` and `AMS1117-3.3-extra` ↔ `AMS1117-3.3` match.
Other keys are compared in full:

- Leading and trailing whitespace is removed.
- Text comparison ignores case.
- Substring search is not used.
- Entirely numeric values are compared as numbers, with a dot or comma.

| Project Value | Key value | Value result |
|---|---|---|
| `AMS1117-3.3` | `AMS1117-3.3` | Match |
| ` ams1117-3.3 ` | `AMS1117-3.3` | Match |
| `AMS1117-3.3` | `AMS1117-3.3-extra` | Match only for part_num |
| `BP2525F` | `BP2525F` | Match: a model, not a number followed by F |
| `0,3` | Number `0.3` | Match |
| `4k7` | `4k7` | Match as a literal string |
| `4k7` | `4700` | Reject: matching does not parse RKM notation |

No separate unit comparison runs in this branch. The importer's normalized
`nominal` does not replace Value. Kind and final package checks still apply.

If a compatible full-key or SI-equivalent match exists, prefix-only matches
are excluded before package priority is applied.

## 7. Final Footprint/package check

The same final check applies to numeric and literal-value candidates:

1. A blank `package` skips package comparison and puts the card in the fallback
   list. A blank `Footprint` continues to impose no source-side package restriction.
2. Search for the entire `package` as a substring of `Footprint`. If found,
   accept the package.
3. Otherwise split `package` at underscores and whitespace, discarding empty
   tokens. Every token must occur in `Footprint`, in any order. For two tokens,
   both are required; for longer lists, all are required. No nonempty tokens
   means no match.

Comparison ignores case and retains Cyrillic SMD/THT normalization. Hyphens are removed from
both fields before matching. A numeric suffix must match in full. A mounting marker alone is
insufficient: `SMD_0603` does not match `Resistor_SMD:R_0805`. Arbitrary populated
packages are no longer assumed to mean SMD.

| Footprint | package | Result |
|---|---|---|
| `Package_SOT:SOT-23` | `SOT-23` | Full string found |
| `Resistor_SMD:R_0805` | `SMD_0805` | Both SMD and 0805 found |
| `Resistor_SMD:R_0805` | `0805 SMD` | Both tokens found regardless of order |
| `Resistor_SMD:R_0805` | `SMD_0603` | Reject: 0603 is absent |
| `Device_SMD:SOIC_8` | `SMD SOIC_8` | All three tokens found |
| `Package_DIP:DIP-8` | `SMD` | Reject: SMD is absent |

DEBUG logs identify `full` or `tokens` mode, searched and missing tokens, or
the reason the check was skipped.


After checking all cards, package priority selects the result list. If one or more
candidates have a compatible populated package, only those candidates are returned.
Blank, whitespace-only or hidden-column packages form a fallback list, used only
when no such populated-package candidate exists. Catalog ID order is preserved
within the selected list. Kind, keys and nominal values must still match; an
incompatible populated package does not prevent fallback candidates from being used.

For example, C14 (`1uF`, `Capacitor_SMD:C_0805_...`) prefers a ceramic `1 мкФ`
card with `package=SMD_0805` over an electrolytic `1 мкФ` card without a package.
DEBUG `Package priority` records both list sizes and the final result count.

## 8. Complete example: C1 = 100nF

Project component:

```json
{
  "reference": "C1",
  "kind": "capacitor",
  "value_raw": "100nF",
  "footprint": "Capacitor_SMD:C_0805"
}
```

The catalog contains these fictional cards. `value` is a key in the selected
sections; `units` and `package` are visible.

| Card | Scope | value | units | package | Decision |
|---|---|---|---|---|---|
| A | Capacitor | `100` | `нФ` | `0805` | Found: value matches and 0805 occurs in Footprint |
| B | Capacitor child section | `0.1uF` | Blank | `SMD` | Found: equivalent nominal |
| C | Capacitor | `100` | `мкФ` | `SMD` | Rejected: different nominal |
| D | Capacitor | `100` | `V` | `SMD` | Rejected: different dimension |
| E | Capacitor | `100nF` | Blank | `THT` | Rejected: different mounting marker |
| F | Capacitor | `100` | `нФ` | Blank | Fallback only; excluded because A and B match |
| G | Separate Resistor root | `100nF` | Blank | `SMD` | Not searched: outside Kind scope |
| H | Capacitor | `47nF` | Blank | `SMD` | Rejected; 100nF in non-key description does not help |

The result is A and B, ordered by internal catalog IDs. If A has the lowest
ID, its first matching key appears in the status cell tooltip in
`prj_parts_all`; a numeric SQLite field may display as `100.0`.

Matching is not restricted to `present=1`. Quantity, price, stock availability,
DNP and BOM inclusion are not additional filters in this algorithm. Matching
identifies cards; it does not determine whether stock quantities are sufficient.

## 9. Complete example: U3 = AMS1117-3.3

The component has `kind=ic`, Value `AMS1117-3.3` and Footprint
`Package_SOT_SMD:SOT-223`. Integrated circuit sections and their descendants
are searched. This uses the literal branch: Value does not begin with a number
representing the complete value with an SI unit.

Keys are ordered `device_code`, then `part_num`.

| Card | device_code | part_num | package | Decision |
|---|---|---|---|---|
| A | `AMS1117-3.3` | `Another model` | `SOT-223` | Found by device_code; full SOT-223 occurs |
| B | Blank | `ams1117-3.3` | `SMD` | Found by part_num |
| C | Blank | `AMS1117-3.3-extra` | `SMD` | Excluded: prefix-only match while A and B match in full |
| D | Blank | `AMS1117-3.3` | `THT` | Rejected after text matching: mounting marker absent |

A displays `AMS1117-3.3` from `device_code`; B displays its own
`ams1117-3.3` from `part_num`. Original catalog text casing is preserved.

## 10. Stored results and user-visible state

Each candidate is represented by `CatalogMatch`:

| Result field | Meaning |
|---|---|
| `part_id` | Catalog card reference |
| `type_id` | Card section reference |
| `key_text` | First matching key's text |
| `matched_fields` | Names of all matching keys in their configured order |

IDs support operations but are hidden in the UI. A component's ID is stored
in `Qt.UserRole`; all candidate IDs are stored in `MATCHING_CANDIDATES_ROLE`.
Complete results are held in `ProjWindow.matchingCandidates`, keyed by the
project component ID.

In the sole `prj_parts_all` table, **Status** (the leftmost column) shows green `Found`
for a confirmed link with sufficient stock, blue `Not enough` for a shortage, amber `Candidates: N` for unsaved candidates, and red
`Not Found` when neither exists. Ignored positions are disabled and have an **Ignored**
status. Every position, including `Not Found` rows, stays in this table.
The tooltip contains the confirmed card's `key_text`, otherwise the first
candidate's key text, also stored in `MATCHING_LABEL_ROLE`.
Status is plain colored text. Selecting a row updates the right-panel selectors
for that component without saving a link.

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


Candidates remain in memory and are recalculated only by **Auto Link Part**.
`ElLogWnd` shows progress and a result for every group. Searching does not
create `PROJECT_COMPONENT_MATCHES` rows. After completion, **Save** confirms
unique matches while preserving existing links. **Cancel** closes the log
without writing. Multiple candidates require manual selection. See
[saving results](parts-matching.en.md#running-a-pass-and-using-the-log).

Clicking **Link** in the right panel separately saves a reference to `PARTS.id`.
Section selection, card selection and replacement confirmation are covered by
[manual matching](parts-matching.en.md#manual-matching-in-the-right-panel).
Searching does not modify catalog cards, stock quantities or confirmed links.

Before running this algorithm, PartsDB excludes positions with local `ignored=1`.
They create no reservations or purchases. A source `symbol_id` does not determine
whether otherwise identical requirements group together. See
[Ignore](parts-matching.en.md#ignoring-project-positions) and
[reservation rules](project-reservations.en.md).

## 11. Implementation map

| Stage | File |
|---|---|
| Value, Kind, SI and package normalization; candidate search | [ElPartsMatching.py](../ElPartsMatching.py) |
| Matching constants and hidden model roles | [ElConstants.py](../ElConstants.py) |
| Result model and catalog data access | [ElData/ElDBDataParts.py](../ElData/ElDBDataParts.py) |
| SQL for sections, descendants and cards | [ElData/ElDBScheme.py](../ElData/ElDBScheme.py) |
| Unit and basic type references | [ElData/ElDBDataUnits.py](../ElData/ElDBDataUnits.py) |
| Key rendering and references in project tables | [ElProjWindow.py](../ElProjWindow.py) |
| Disposable-catalog checks | [tests/test_parts_matching.py](../tests/test_parts_matching.py) |

Concise technical contract: [Matching project components to the catalog](parts-matching.en.md).
