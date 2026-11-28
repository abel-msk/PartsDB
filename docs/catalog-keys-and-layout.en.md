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
and package. The project table shows colored `YES`, `Candidates: N` or `NO` status
text. The first matching key appears in its tooltip; internal IDs remain hidden.
Confirmed links are persisted separately. See [matching rules](parts-matching.en.md).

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

Mouse resizing saves unitless column proportions only when their ratio changes.
Shares are normalized to a total of 1,000,000 in `PROJECT_COLUMN_WIDTHS.width`;
legacy pixel values are read as relative weights until the next changed layout is saved. Automatic expansion and loading another project
do not overwrite them. Before the first user resize, visible columns receive equal shares.

On both window growth and shrinkage, visible columns scale proportionally:
`width = saved × available / sum(saved visible)`. Rounding is distributed so the
total matches the viewport down to 500 logical pixels (points on macOS).
Below that width, column sizes remain based on 500 points and horizontal scrolling appears. Minimum column widths are respected during allocation. Hidden columns do not participate in allocation. Switching projects keeps the
settings; switching databases loads the selected database's preferences.

## Application layers

New catalog operations use `ElData/ElDBDataParts.py`; project widths use
`ElData/ElDBDataProj.py`. Presentation constants live in `ElConstants.py`.
[Migration history and mechanics](database-migrations.md) are documented separately
from the UI.
