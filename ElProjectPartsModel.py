"""Project component data, persistence, status colors and localized table presentation."""
from PyQt6.QtCore import Qt, QModelIndex, pyqtSignal
from PyQt6.QtGui import QStandardItem, QStandardItemModel, QColor, QPalette
from PyQt6.QtWidgets import QApplication

import ElCommon
from ElCommonUI import partTextTooltip
from ElData import ElDBDataProj
from ElPartsMatching import PartsMatching
from ElConstants import (
    PROJECT_TABLE_FIELDS, PROJECT_DNP_COLUMN, PROJECT_MATCH_STATUS_COLUMN,
    PROJECT_FIELD_VALUE_ROLE, MATCHING_CANDIDATES_ROLE, MATCHING_STATUS_ROLE,
    MATCHING_CONFIRMED_ROLE, MATCHING_LABEL_ROLE, PROJECT_IGNORED_ROLE,
    PROJECT_ORDERED_ROLE, PROJECT_RESERVED_ROLE, PROJECT_SHORTAGE_ROLE,
    PROJECT_MATCHED_COLOR, PROJECT_CANDIDATE_COLOR, PROJECT_UNMATCHED_COLOR,
    PROJECT_SHORTAGE_COLOR, PROJECT_RESERVED_COLOR, PROJECT_ORDERED_COLOR,
    PROJECT_IGNORED_COLOR, PROJECT_NOT_USED_COLOR,
    PROJECT_BOOLEAN_TRUE_VALUES, PROJECT_BOOLEAN_FALSE_VALUES,
)
from ElWindowTexts import (
    projectComponentHeaders, projectOrderedStatusText, projectReservedStatusText,
    projectStockStatusText, projectNotUsedStatusText, projectIgnoreTexts, projectBooleanText,
    projectCandidateStatusText,
)

logger = ElCommon.setLogger(__name__)


class ProjectPartsModel(QStandardItemModel):
    """Own prj_parts_all data and presentation, keeping raw fields independent of translations.

    @attr factory [DBFactory] Active catalog accessed through the project data facade.
    @attr projectId [int, None] Loaded imported project identity.
    @attr components [dict[int, dict]] Raw imported component fields, never localized.
    @attr candidates [dict[int, list[CatalogMatch]]] Cached candidates shared with the matching controller.
    @attr ignoredIds [set[int]] Cached disabled positions shared with selection controls.
    @attr states [dict] Confirmed links, shortages, reservations and covered order identities.
    @attr labels [dict[int, str]] Stock key text used by tooltips.
    @attr componentChanged [pyqtBoundSignal] Committed row identity and changed field name.
    @attr editFailed [pyqtBoundSignal] Diagnostic for an editor persistence failure.
    """
    componentChanged = pyqtSignal(int, str)
    editFailed = pyqtSignal(str)

    def __init__(self, factory, parent=None):
        """Create empty table caches. @param factory [DBFactory]; parent [QObject, None] Qt owner."""
        super().__init__(parent)
        self.factory = factory
        self.projectId = None
        self.components = {}
        self.candidates = {}
        self.ignoredIds = set()
        self.states = ElDBDataProj.componentTableStates(factory, None)
        self.labels = {}
        self.retranslate()

    def setFactory(self, factory):
        """Switch the data source before the controller loads its next project.

        @param factory [DBFactory] New active catalog. @return [None] Defer row replacement to loadProject.
        """
        self.factory = factory
        logger.debug('Project table factory switched')

    def loadProject(self, project_id, matching_results=None):
        """Load raw rows, metadata and stock states, then render the current interface language.

        @param project_id [int, None] Selected project; None clears the table.
        @param matching_results [dict, None] Matching snapshots keyed by (project ID, component ID).
        @return [None] Preserve stable identities in metadata and keep translations out of stored fields.
        """
        logger.debug('Loading project table: project=%s', project_id)
        try:
            snapshot = ElDBDataProj.componentTableData(self.factory, project_id)
        except Exception:
            logger.exception('Could not load project table: project=%s', project_id)
            raise
        self.clear()
        self.projectId = project_id
        self.components.clear()
        self.candidates.clear()
        self.ignoredIds.clear()
        self.labels.clear()
        self.states = {key: value for key, value in snapshot.items() if key != 'components'}
        matcher = PartsMatching(self.factory)
        for component in snapshot['components']:
            component_id = component['id']
            self.components[component_id] = dict(component)
            saved = (matching_results or {}).get((project_id, component_id))
            candidates = saved[1] if not component['ignored'] and saved and saved[0] == component else []
            self.candidates[component_id] = candidates
            match = self.states['matches'].get(component_id)
            confirmed = next((candidate for candidate in candidates
                              if match and candidate.part_id == match['part_id']), None)
            self.labels[component_id] = ((confirmed.key_text if confirmed else matcher.keyText(match['part_id']))
                                        if match else candidates[0].key_text if candidates else '')
            items = []
            for field in PROJECT_TABLE_FIELDS:
                value = self.componentValue(component_id, field)
                item = QStandardItem('' if value is None else str(value))
                item.setData(value, PROJECT_FIELD_VALUE_ROLE)
                if field in ('description', 'footprint') and value:
                    item.setToolTip(partTextTooltip(value))
                items.append(item)
            items[0].setData(component_id, Qt.ItemDataRole.UserRole)
            self.appendRow(items)
        self.retranslate()
        logger.debug('Project table loaded: project=%s rows=%s', project_id, self.rowCount())

    def componentId(self, index):
        """Resolve hidden row identity. @param index [QModelIndex] Any cell. @return [int, None] Component ID."""
        return index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) if index.isValid() else None

    def componentValue(self, component_id, field):
        """Read raw data independently of display language.

        @param component_id [int] Cached identity; field [str] Component field name.
        @return [object] Original field value; assembly and Ignore flags are bool, missing values are None.
        """
        value = self.components.get(component_id, {}).get(field)
        return bool(value) if field in ('dnp', 'on_board', 'ignored') else value

    def indexForComponent(self, component_id, column=0):
        """Locate a component after sorting. @param component_id [int]; column [int] Target column.

        @return [QModelIndex] Current cell, or invalid when the component is absent.
        """
        return next((self.index(row, column) for row in range(self.rowCount())
                     if self.item(row, 0).data(Qt.ItemDataRole.UserRole) == component_id), QModelIndex())

    def canReserve(self, component_id):
        """Check eligibility from raw flags. @param component_id [int]. @return [bool] Active confirmed stock link."""
        return (not self.states['closed'] and component_id in self.states['matches']
                and not self.componentValue(component_id, 'ignored')
                and not self.componentValue(component_id, 'dnp') and self.componentValue(component_id, 'on_board'))

    def isReserved(self, component_id):
        """Read actual membership. @param component_id [int]. @return [bool] Position has a stock reservation."""
        return component_id in self.states['reserved']

    def orderedPart(self, component_id):
        """Return saved order properties. @param component_id [int, None] Selected project position."""
        return self.states['ordered'].get(component_id)

    def canOrder(self, component_id):
        """Check order eligibility against the current position and its displayed stock state.

        @param component_id [int, None] Selected project position.
        @return [bool] Whether the shared order form can be opened.
        """
        if (component_id not in self.components or self.componentValue(component_id, 'ignored')
                or self.componentValue(component_id, 'dnp') or not self.componentValue(component_id, 'on_board')):
            return False
        if not self.hasMatch(component_id) or component_id in self.states['ordered']:
            return True
        if component_id in self.states['received'] and not self.isReserved(component_id) and not self.states['closed']:
            return False
        return bool(self.states['shortages'].get(component_id))

    def hasMatch(self, component_id):
        """Read confirmed linkage. @param component_id [int]. @return [bool] Saved catalog link exists."""
        return component_id in self.states['matches']

    def matchingRows(self):
        """Load fresh inputs for a matching pass. @return [list[dict]] Unreserved, non-ignored positions."""
        rows = ElDBDataProj.componentMatchingRows(self.factory, self.projectId)
        logger.debug('Project matching inputs loaded: project=%s rows=%s', self.projectId, len(rows))
        return rows

    def saveMatches(self, project_id, results):
        """Persist a completed pass for its captured project, even if another project is now displayed.

        @param project_id [int] Source project; results [list[tuple[dict, tuple[int]]]] Matching snapshot.
        @return [int] Newly saved links. Do not refresh rows belonging to another displayed project.
        """
        logger.debug('Saving project model matching pass: project=%s rows=%s', project_id, len(results))
        saved = ElDBDataProj.saveAutomaticMatches(self.factory, project_id, results)
        if self.projectId == project_id:
            self.refreshState()
        logger.debug('Project model matching pass saved: project=%s links=%s', project_id, saved)
        return saved

    def updateCandidates(self, component_id, candidates):
        """Update the candidate display without resetting the table or current selection.

        @param component_id [int] Imported position; candidates [list[CatalogMatch]] Fresh matching results.
        @return [None] Redraw the position using the current confirmed link.
        """
        self.candidates[component_id] = candidates
        if not self.hasMatch(component_id):
            self.labels[component_id] = candidates[0].key_text if candidates else ''
        index = self.indexForComponent(component_id)
        if index.isValid():
            self.renderRow(index.row())

    def setMatch(self, component_id, part_id, *, reset_orders=False):
        """Save a manual catalog link or reset a position's stock and order links.

        @param component_id [int] Position; part_id [int, None] Catalog link to save.
        @param reset_orders [bool] Detach orders if the catalog link is cleared.
        @return [None] Refresh the display and announce a committed change.
        """
        logger.debug('Saving project model stock link: component=%s part=%s', component_id, part_id)
        had_match = self.hasMatch(component_id)
        detached = ElDBDataProj.setComponentMatch(self.factory, component_id, part_id, reset_orders=reset_orders)
        if reset_orders and not detached and not had_match:
            return
        if detached:
            self.candidates[component_id] = []
            self.labels[component_id] = ''
        self.refreshState()
        self.componentChanged.emit(component_id, 'order_reset' if detached else 'match')
        logger.debug('Project model stock link saved: component=%s part=%s', component_id, part_id)

    def flags(self, index):
        """Allow copying fields and editing DNP; disable ignored rows.

        @param index [QModelIndex] Cell. @return [Qt.ItemFlags] Current interaction permissions.
        """
        flags = super().flags(index)
        if self.componentValue(self.componentId(index), 'ignored'):
            return flags & ~(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable)
        return flags | Qt.ItemFlag.ItemIsEditable if index.isValid() else flags

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        """Persist DNP editor input; retain imported fields as copy-only and allow internal Qt metadata.

        @param index [QModelIndex]; value [object] Editor value; role [int] Qt data role.
        DNP accepts bool, 0/1, Yes/No or Да/Нет in either letter case.
        @return [bool] False for invalid DNP input or a failed save; True for accepted input/metadata.
        """
        if role == Qt.ItemDataRole.EditRole:
            if not index.isValid():
                return False
            if index.column() != PROJECT_DNP_COLUMN:
                return True
            if self.componentValue(self.componentId(index), 'ignored'):
                return False
            text = str(value).strip().casefold()
            if text not in PROJECT_BOOLEAN_TRUE_VALUES + PROJECT_BOOLEAN_FALSE_VALUES:
                logger.debug('Rejected DNP input: component=%s value=%r', self.componentId(index), value)
                return False
            try:
                self.setDnp(self.componentId(index), text in PROJECT_BOOLEAN_TRUE_VALUES)
                return True
            except Exception as exc:
                logger.exception('Could not save edited DNP: component=%s', self.componentId(index))
                self.editFailed.emit(str(exc))
                return False
        return super().setData(index, value, role)

    def refreshState(self):
        """Reload committed orders, links, reservations and shortages without resetting rows or selection.

        @return [None] Render changed status metadata using cached raw component fields.
        """
        states = ElDBDataProj.componentTableStates(self.factory, self.projectId)
        matcher = PartsMatching(self.factory)
        for component_id, match in states['matches'].items():
            if match != self.states['matches'].get(component_id):
                self.labels[component_id] = matcher.keyText(match['part_id'])
        for component_id in self.states['matches'].keys() - states['matches'].keys():
            candidates = self.candidates.get(component_id)
            self.labels[component_id] = candidates[0].key_text if candidates else ''
        self.states = states
        self.retranslate()
        logger.debug('Project table state refreshed: project=%s rows=%s', self.projectId, self.rowCount())

    def retranslate(self):
        """Translate headers, statuses and DNP from raw caches without database access or model reset.

        @return [None] Preserve row identities, candidates, selection and persistent model indices.
        """
        self.setHorizontalHeaderLabels(projectComponentHeaders())
        for row in range(self.rowCount()):
            self.renderRow(row)

    def renderRow(self, row):
        """Render one cached component and its hidden status roles; perform no database access.

        @param row [int] Existing model row. @return [None] Update localized text and foreground colors.
        """
        component_id = self.item(row, 0).data(Qt.ItemDataRole.UserRole)
        component = self.components[component_id]
        ignored = bool(component['ignored'])
        if ignored:
            self.ignoredIds.add(component_id)
        else:
            self.ignoredIds.discard(component_id)
        disabled = QApplication.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
        for column, field in enumerate(PROJECT_TABLE_FIELDS):
            item = self.item(row, column)
            item.setData(ignored, PROJECT_IGNORED_ROLE)
            item.setData(self.componentValue(component_id, field), PROJECT_FIELD_VALUE_ROLE)
            item.setData(disabled if ignored else None, Qt.ItemDataRole.ForegroundRole)
        self.item(row, PROJECT_DNP_COLUMN).setText(projectBooleanText(bool(component['dnp'])))
        candidates = self.candidates.get(component_id, [])
        confirmed = component_id in self.states['matches']
        ordered = component_id in self.states['ordered']
        received = component_id in self.states['received']
        closed = self.states['closed']
        reserved = confirmed and component_id in self.states['reserved']
        shortage = self.states['shortages'].get(component_id)
        status = self.item(row, PROJECT_MATCH_STATUS_COLUMN)
        status.setData(tuple(candidate.part_id for candidate in candidates), MATCHING_CANDIDATES_ROLE)
        status.setData(bool(confirmed or candidates), MATCHING_STATUS_ROLE)
        status.setData(confirmed, MATCHING_CONFIRMED_ROLE)
        status.setData(ordered, PROJECT_ORDERED_ROLE)
        status.setData(reserved, PROJECT_RESERVED_ROLE)
        status.setData(shortage, PROJECT_SHORTAGE_ROLE)
        status.setData(self.labels.get(component_id, ''), MATCHING_LABEL_ROLE)
        if ordered:
            text, color = projectOrderedStatusText(), PROJECT_ORDERED_COLOR
        elif reserved and not shortage:
            text, color = projectReservedStatusText(), PROJECT_RESERVED_COLOR
        elif received and not reserved and not closed:
            text, color = projectStockStatusText(True, None), PROJECT_MATCHED_COLOR
        elif confirmed:
            text = projectStockStatusText(True, shortage)
            color = PROJECT_SHORTAGE_COLOR if shortage else PROJECT_MATCHED_COLOR
        elif candidates and not closed:
            text, color = projectCandidateStatusText(len(candidates)), PROJECT_CANDIDATE_COLOR
        else:
            text, color = projectStockStatusText(False, None), PROJECT_UNMATCHED_COLOR
        if component['dnp'] or not component['on_board'] or (ignored and closed):
            text, color = projectNotUsedStatusText(), PROJECT_NOT_USED_COLOR
        if ignored and not closed:
            text, color = projectIgnoreTexts(True)[1], PROJECT_IGNORED_COLOR
        status.setText(text)
        status.setData(QColor(color), Qt.ItemDataRole.ForegroundRole)
        status.setToolTip(self.labels.get(component_id, ''))

    def writeField(self, component_id, field, value):
        """Persist an editable flag and refresh only the model's cached rows.

        @param component_id [int] Cached identity; field [str] dnp or ignored; value [bool] New flag.
        @return [None] Emit componentChanged only after the database commits and presentation is refreshed.
        """
        if field not in ('dnp', 'ignored'):
            raise ValueError('Unsupported project component field')
        if component_id not in self.components:
            raise ValueError('Project component no longer exists')
        if self.componentValue(component_id, field) == bool(value):
            logger.debug('Skipping unchanged project table flag: component=%s field=%s', component_id, field)
            return
        logger.debug('Saving project table flag: component=%s field=%s value=%s', component_id, field, value)
        writer = ElDBDataProj.setComponentDnp if field == 'dnp' else ElDBDataProj.setComponentIgnored
        writer(self.factory, component_id, bool(value))
        self.components[component_id][field] = int(bool(value))
        if field == 'ignored':
            self.candidates[component_id] = []
            if component_id not in self.states['matches']:
                self.labels[component_id] = ''
        self.refreshState()
        self.componentChanged.emit(component_id, field)
        logger.debug('Project table flag saved: component=%s field=%s', component_id, field)

    def setDnp(self, component_id, dnp):
        """Save DNP. @param component_id [int]; dnp [bool]. @return [None] Keep explicit reservation policy."""
        self.writeField(component_id, 'dnp', dnp)

    def setIgnored(self, component_id, ignored):
        """Save Ignore. @param component_id [int]; ignored [bool]. @return [None] Retain cached row identity."""
        self.writeField(component_id, 'ignored', ignored)

    def setReserved(self, component_id, reserved):
        """Save row membership. @param component_id [int]; reserved [bool]. @return [None] Refresh cached states."""
        logger.debug('Saving project row reservation: component=%s reserved=%s', component_id, reserved)
        ElDBDataProj.setComponentReserved(self.factory, component_id, reserved)
        self.refreshState()
        self.componentChanged.emit(component_id, 'reserved')
        logger.debug('Project row reservation saved: component=%s reserved=%s', component_id, reserved)
