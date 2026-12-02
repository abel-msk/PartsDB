"""Shared proportional and fixed-column sizing for project and purchase tables."""
from PyQt6 import sip
from PyQt6.QtCore import QObject, QTimer, QEvent
from PyQt6.QtWidgets import QHeaderView, QAbstractItemView

import ElCommon
from ElData import ElDBDataProj
from ElConstants import (PROJECT_TABLE_FIELDS, PROJECT_TABLE_DEFAULT_WIDTH, PROJECT_TABLE_MIN_CONTENT_WIDTH,
                         PURCHASE_TABLE_STRETCH_FIELDS, ORDER_TABLE_STRETCH_FIELDS,
                         PURCHASE_TABLE_ABSOLUTE_LAYOUT, PURCHASE_TABLE_FIXED_LAYOUTS)

logger = ElCommon.setLogger(__name__)


class SimpleTableLayout(QObject):
    """Persist table widths and derive stretch/persistence policies from the table name.

    @attr view [QTableView] Managed table.
    @attr factory [DBFactory] Active database factory.
    @attr table_name [str] Stable table identity used to select layout policies.
    @attr fields [tuple[str], None] Semantic column keys, or None for positional keys.
    @attr scaleColumns [bool] Explicitly selected proportional/stretch or absolute mode.
    @attr stretchField [str, None] Stretch column inferred from table definitions.
    @attr settingsKey [str] Inferred persistence namespace preserving pixel/share separation.
    @attr minimums [dict[str, int]] Saved widths or proportional shares.
    """

    def __init__(self, view, factory, table_name, fields=PROJECT_TABLE_FIELDS, *, scale_columns):
        """Bind persistent widths to stable field names or model column positions.

        @param view [QTableView]; factory [DBFactory]; table_name [str] Stable table identifier.
        @param fields [tuple[str], None] Column keys; None uses column positions for future order models.
        @param scale_columns [bool] Explicit True enables proportional/stretch sizing; False restores absolute widths.
        @return [None] Derive the stretch column and persistence namespace from table_name and sizing mode.
        """
        super().__init__(view)
        self.view, self.factory, self.table_name = view, factory, table_name
        self.fields = fields
        self.scaleColumns = scale_columns
        self.stretchField = ORDER_TABLE_STRETCH_FIELDS.get(table_name, PURCHASE_TABLE_STRETCH_FIELDS.get(table_name))
        self.settingsKey = (PURCHASE_TABLE_ABSOLUTE_LAYOUT if table_name == 'purchase_tbl' and not scale_columns
                            else PURCHASE_TABLE_FIXED_LAYOUTS.get(table_name, table_name))
        self.minimums = {}
        self.appliedWidths = {}
        self.applying = False
        self.dragging = False
        self.dirty = False
        self.pending = False
        # Pixel scrolling also reaches the end of a single oversized visible column.
        view.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header = view.horizontalHeader()
        self.minimumSectionSize = header.minimumSectionSize()
        self.headerViewport = header.viewport()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.sectionResized.connect(self.sectionResized)
        header.sectionCountChanged.connect(self.columnsChanged)
        view.viewport().installEventFilter(self)
        header.viewport().installEventFilter(self)
        self.setFactory(factory)

    def setFactory(self, factory):
        """Read widths for the selected database and schedule their application.

        @param factory [DBFactory] Active database owning the inferred settings key.
        @return [None] Reset pending gestures without changing the table's layout policy.
        """
        self.factory = factory
        self.minimums = {field: width for field, width in ElDBDataProj.columnWidths(factory, self.settingsKey).items()
                         if field != self.stretchField}
        logger.debug('Loaded column layout: table=%s settings=%s scale=%s columns=%s stretch=%s',
                     self.table_name, self.settingsKey, self.scaleColumns, len(self.minimums), self.stretchField)
        self.appliedWidths = {}
        self.dragging = self.dirty = False
        self.schedule()

    def fieldNames(self):
        """Resolve stable columns for the current model. @return [tuple[str]] Semantic or positional keys."""
        return (self.fields if self.fields is not None else
                tuple('column_' + str(index) for index in range(self.view.horizontalHeader().count())))

    def columnsChanged(self, old_count, new_count):
        """Restore widths after a model reset or a previously empty table is populated.

        @param old_count, new_count [int] Previous and current header section counts.
        @return [None] Defer geometry work until Qt has rebuilt the columns.
        """
        self.schedule()

    def schedule(self):
        """Apply after Qt has updated viewport geometry; takes no parameters."""
        if not self.pending:
            self.pending = True
            QTimer.singleShot(0, self.apply)

    def apply(self):
        """Restore saved widths using the configured expansion policy.

        @return [None] Fit visible fixed columns and leave room for the expanding column.
        """
        self.pending = False
        if sip.isdeleted(self.view) or self.dragging:
            return
        header = self.view.horizontalHeader()
        columns = [(index, field) for index, field in enumerate(self.fieldNames())
                   if index < header.count() and not header.isSectionHidden(index)]
        if not columns:
            return
        if not self.scaleColumns:
            self.applying = True
            try:
                header.setMinimumSectionSize(self.minimumSectionSize)
                for index, field in columns:
                    header.resizeSection(index, max(self.minimumSectionSize,
                                         self.minimums.get(field, PROJECT_TABLE_DEFAULT_WIDTH)))
            finally:
                self.applying = False
            return

        #   Если в таблице есть растягиваемая колонка
        if self.stretchField is not None:
            self.applying = True
            try:
                minimum = header.minimumSectionSize()
                available = max(len(columns) * minimum, self.view.viewport().width())
                used = 0

                # Restore fixed widths while reserving minimum space for every remaining column.
                fixed = [(index, field) for index, field in columns if field != self.stretchField]
                for position, (index, field) in enumerate(fixed):
                    remaining = len(fixed) - position
                    width = max(minimum, min(self.minimums.get(field, PROJECT_TABLE_DEFAULT_WIDTH),
                                             available - used - minimum * remaining))
                    header.resizeSection(index, width)
                    used += width

                #  Для растягиваемой колонки устанавливаем вычисленной остаток ширины
                for index, field in columns:
                    if field == self.stretchField:
                        header.resizeSection(index, available - used)
            finally:
                self.applying = False
            return

        #   Для остальных типов таблиц
        available = max(PROJECT_TABLE_MIN_CONTENT_WIDTH, self.view.viewport().width())
        minimum = min(self.minimumSectionSize, available // len(columns))
        default = sum(self.minimums.values()) / len(self.minimums) if self.minimums else PROJECT_TABLE_DEFAULT_WIDTH
        bases = [max(1, self.minimums.get(field, default)) for _, field in columns]
        # Reserve minimum widths first, then distribute the rest in the saved proportions.
        remaining = set(range(len(columns)))
        widths = [0] * len(columns)
        space = available
        while remaining:
            total = sum(bases[index] for index in remaining)
            constrained = [index for index in remaining if space * bases[index] < minimum * total]
            if constrained:
                for index in constrained:
                    widths[index] = minimum
                    space -= minimum
                    remaining.remove(index)
                continue
            used = accumulated = 0
            for index in sorted(remaining):
                accumulated += bases[index]
                boundary = round(space * accumulated / total)
                widths[index] = boundary - used
                used = boundary
            break
        self.applying = True
        try:
            header.setMinimumSectionSize(minimum)
            for (index, _), width in zip(columns, widths):
                header.resizeSection(index, width)
            self.appliedWidths = {field: header.sectionSize(index) for index, field in columns}
        finally:
            self.applying = False

    def sectionResized(self, index, old_size, new_size):
        """Track user resizing and redistribute width between adjacent visible columns.

        @param index [int] Logical resized section; old_size, new_size [int] Pixel widths.
        @return [None] Mark changed widths for persistence on mouse release.
        """
        if self.dragging and not self.applying:
            if self.stretchField is not None:
                header = self.view.horizontalHeader()
                columns = [column for column in range(min(header.count(), len(self.fieldNames())))
                           if not header.isSectionHidden(column)]
                stretch = next((column for column in columns
                                if self.fieldNames()[column] == self.stretchField), None)
                if index not in columns or stretch is None or len(columns) < 2:
                    return
                # Move the selected boundary between adjacent visible columns, retaining other widths.
                position = columns.index(index)
                other = columns[position + 1] if position + 1 < len(columns) else columns[position - 1]
                minimum = header.minimumSectionSize()
                available = max(len(columns) * minimum, self.view.viewport().width())
                used = sum(header.sectionSize(column) for column in columns if column not in (index, other))
                self.applying = True
                try:
                    width = max(minimum, min(new_size, available - used - minimum))
                    header.resizeSection(index, width)
                    header.resizeSection(other, max(minimum, available - used - width))
                finally:
                    self.applying = False
            self.dirty = True

    def saveUserWidths(self):
        """Persist changed proportions or fixed widths, retaining hidden column shares.

        @return [bool] True after saving; False for empty layouts or a logged persistence error.
        """
        header = self.view.horizontalHeader()
        widths = {field: header.sectionSize(index)
                  for index, field in enumerate(self.fieldNames())
                  if index < header.count() and not header.isSectionHidden(index)
                  and field != self.stretchField and header.sectionSize(index) > 0}
        if not widths:
            self.dirty = False
            logger.debug('Skipping project widths: table=%s has no visible positive widths', self.table_name)
            return False
        if self.scaleColumns and self.stretchField is None:
            baseline = self.appliedWidths
            if (widths.keys() == baseline.keys() and sum(baseline.values()) > 0
                    and all(widths[field] * sum(baseline.values()) == baseline[field] * sum(widths.values())
                            for field in widths)):
                self.dirty = False
                self.schedule()
                logger.debug('Skipping unchanged column proportions: table=%s', self.table_name)
                return True
            fields = tuple(field for index, field in enumerate(self.fieldNames()) if index < header.count())
            widths = ElDBDataProj.columnProportions(widths, self.minimums, fields)
            if widths == self.minimums:
                self.dirty = False
                self.schedule()
                logger.debug('Skipping unchanged stored column proportions: table=%s', self.table_name)
                return True
        elif all(self.minimums.get(field) == width for field, width in widths.items()):
            self.dirty = False
            self.schedule()
            return True
        logger.debug('Saving column layout: table=%s proportions=%s values=%s',
                     self.table_name, self.scaleColumns and self.stretchField is None, widths)
        try:
            ElDBDataProj.saveColumnWidths(self.factory, self.settingsKey, widths)
        except Exception:
            self.dirty = True
            logger.exception('Could not save project column widths: table=%s', self.table_name)
            return False
        self.minimums.update(widths)
        self.dirty = False
        self.schedule()
        logger.debug('Project column widths saved: table=%s', self.table_name)
        return True

    def eventFilter(self, watched, event):
        """Handle viewport geometry and user resize gestures while the view is available.

        @param watched [QObject] Event source; event [QEvent] Viewport or header event.
        @return [bool] False during construction/destruction, otherwise Qt filter result.
        """
        # Qt can still call the filter while Python clears a collected object's attributes.
        view = getattr(self, 'view', None)
        if view is None or sip.isdeleted(view):
            return False
        if watched is self.headerViewport:
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                self.dragging = True
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self.dragging = False
                if self.dirty:
                    self.saveUserWidths()
        elif event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.schedule()
        return super().eventFilter(watched, event)
