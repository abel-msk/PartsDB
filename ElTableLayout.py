"""Shared proportional and fixed-column sizing for project and purchase tables."""
from PyQt6 import sip
from PyQt6.QtCore import QObject, QTimer, QEvent
from PyQt6.QtWidgets import QHeaderView

import ElCommon
from ElData import ElDBDataProj
from ElConstants import PROJECT_TABLE_FIELDS, PROJECT_TABLE_DEFAULT_WIDTH, PROJECT_TABLE_MIN_CONTENT_WIDTH

logger = ElCommon.setLogger(__name__)


class ProjectTableLayout(QObject):
    """Persist semantic or positional column widths; retain view, factory, table key and expansion policy."""

    def __init__(self, view, factory, table_name, fields=PROJECT_TABLE_FIELDS, stretch_field=None,
                 scale_columns=True, settings_key=None):
        """Bind persistent widths to stable field names or model column positions.

        @param view [QTableView]; factory [DBFactory]; table_name [str] Stable table identifier.
        @param fields [tuple[str], None] Column keys; None uses column positions for future order models.
        @param stretch_field [str, None] Fill remaining width with this column; persist only other columns.
        @param scale_columns [bool] False restores absolute widths without viewport scaling.
        @param settings_key [str, None] Separate persistence namespace; None uses table_name.
        """
        super().__init__(view)
        self.view, self.factory, self.table_name = view, factory, table_name
        self.fields = fields
        self.scaleColumns = scale_columns
        self.settingsKey = settings_key or table_name
        self.stretchField = stretch_field
        self.minimums = {}
        self.appliedWidths = {}
        self.applying = False
        self.dragging = False
        self.dirty = False
        self.pending = False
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
        """Read widths for the selected database. @param factory [DBFactory]."""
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
        """Restore saved widths and fill the viewport using the configured expansion policy; takes no parameters."""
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

                #  Проходимся по всем колонкам кроме растягиваемой.
                #  Выставляем ширину  минимальную ширину и вычисляем остаток.
                for index, field in columns:
                    if field != self.stretchField:
                        width = max(minimum, min(self.minimums.get(field, PROJECT_TABLE_DEFAULT_WIDTH),
                                                 available - minimum))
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
        """Track user gestures only. @param index, old_size, new_size [int] header resize values."""
        if self.dragging and not self.applying:
            if self.stretchField is not None:
                header = self.view.horizontalHeader()
                other = 1 - index
                if index not in (0, 1) or header.count() != 2:
                    return
                minimum = header.minimumSectionSize()
                available = max(2 * minimum, self.view.viewport().width())
                self.applying = True
                try:
                    width = max(minimum, min(new_size, available - minimum))
                    header.resizeSection(index, width)
                    header.resizeSection(other, available - width)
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
        """Handle viewport geometry and user resize gestures. @param watched [QObject]; event [QEvent]."""
        if sip.isdeleted(self.view):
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
