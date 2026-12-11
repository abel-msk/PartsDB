# Key columns, basic types and list presentation

[Русская версия](catalog-keys-and-layout.md)

Baseline: November 21, 2026, database schema **11**. This describes application
behavior; development does not change the personal stock database.

## Basic types in the UI

The reference fields and relationships are documented under
[BASIC_TYPES](database-schema.en.md#basic_types). Reference editing is covered by
[the dialog guide](units-and-project-applications.md).

Creating a section requests a name and basic type. The initial type comes from
the parent section; a root defaults to Miscellaneous. Add section creates a
sibling, while Add child creates a descendant. With no selection, a root is
created. Renaming also allows changing the basic type. Changing a parent's type
does not overwrite existing descendants' own assignments.

## Key columns

The key-value setting is documented under [HEADERS](database-schema.en.md#headers).

Several columns may be keys for a section. Configure them in the header editor;
at least one key must remain enabled. Header settings inherit from ancestors,
including explicit `is_key` values. Resizing a column alone does not turn a
default key into an explicit override. Propagating headers copies the selected
keys to descendants along with other settings.

Catalog key headers are bold; other headers use normal weight. Adding a part
opens **Enter part value**, with one field per key column. Labels use the display
names and configured order. Every field is required. `part_num` may stay empty
if it is not a key. After insertion, the table sorts by its active column and
direction, selects only the new row and scrolls to it if necessary—even when
another card has identical keys. Cancel creates no card. Units and other fields
remain editable in the table unless separately selected as keys.

`ElPartsMatching.py` uses visible keys to find candidates by Value, Kind, SI units
and package. The project table shows green `Found`, blue `Not enough`, amber `Candidates: N` or red `Not Found` status
text. The first matching key appears in its tooltip; internal IDs remain hidden.
Confirmed links are persisted separately. See [matching rules](parts-matching.en.md).

After explicit reservation, sufficiently stocked confirmed links show dark-green
`Reserved` (`#006400`). Matched shortages stay blue `Not enough`; unmatched positions
do not enter stock reservations. [Reservation rules](project-reservations.en.md).

DNP and unmounted positions show grey `Not Used`. Use the row menu's **Clear DNP**
command to clear the local flag, then reserve the position explicitly.
**Release project reservations** also clears individually created reservations.


## Shared catalog and project list presentation

`ElCommonUI.TwoLineDelegate` renders the catalog tree and project list. The top
line is the name; the lower line shows the section's basic type or project
plugin type/name according to the existing rules. Row sizing, spacing and colors
are shared.

Application settings use the `list_fonts` section:

```yaml
list_fonts:
  title_size: 16
  subtitle_size: 10
  title_color: palette
  subtitle_color: gray
```

Sizes are in pixels. `palette` uses the current theme's text color; other colors
use QColor notation, such as `gray` or `'#808080'`. Both selected lines use the
theme's highlighted-text color. A settings-menu editor is planned separately.

## Project table widths

Storage is described under [PROJECT_COLUMN_WIDTHS](database-schema.en.md#project_column_widths).
Preferences are shared by projects in the active DB and apply to the sole
component table. Stable field names identify columns, rather than translated
captions.

Column widths in `prj_parts_all` are fixed logical pixels. Resizing the window
does not stretch or shrink them to fill the table. The user can resize each column
manually; changed widths are saved under `project_components_absolute` in
`PROJECT_COLUMN_WIDTHS`. Old proportional settings are kept separately.
Wide columns cause horizontal scrolling; spare space remains empty.
Switching projects retains widths; switching databases loads that database's preferences.

## Component table model and translations

`ProjectPartsModel` in [ElProjectPartsModel.py](../ElProjectPartsModel.py) owns `prj_parts_all`
data loading, row edits, status metadata, colors and translations. `ProjWindow` coordinates
window actions and selection. Database access goes through `ElData/ElDBDataProj.py`,
which delegates SQLite operations to the schema and connection layers.

The model keeps raw flags separate from DisplayRole in `PROJECT_FIELD_VALUE_ROLE`.
DNP displays **Yes/No** in English and **Да/Нет** in Russian. DNP editors accept
both languages, bool values and 0/1; a committed edit updates the database and row
without resetting the table. Invalid input or a failed save leaves the original flag.
Other imported columns remain editable-looking for copying without persisting edits.

Changing language translates cached rows and headers without database reads/writes
or a model reset; identities, flags, candidates, selection and widths are preserved.
Captions live in `ElWindowTexts.py`, with catalogs in `translations/`.

| English | Русский | Color |
|---|---|---|
| Found | Найдено | `#008000` |
| Not Found | Не найдено | `#d32f2f` |
| Not enough | Недостаточно | `#0000ff` |
| Reserved | Зарезервировано | `#006400` |
| Ordered | Заказано | `#2a562c` |
| Not Used | Не используется | `#808080` |
| Ignored | Игнорируется | `#808080` |
| Candidates: N | Кандидатов: N | `#a66a00` |

## Application layers

New catalog operations use `ElData/ElDBDataParts.py`; project widths use
`ElData/ElDBDataProj.py`. Presentation constants live in `ElConstants.py`.
[Migration history and mechanics](database-migrations.md) are documented separately
from the UI.
