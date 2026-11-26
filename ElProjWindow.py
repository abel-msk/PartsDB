"""Controller for the Projects tab; import actions are exposed to its backend."""
import ElCommon
from PyQt6 import sip
from PyQt6.QtCore import QObject, Qt, QProcess, QUrl, pyqtSignal, QTimer, QEvent, QAbstractItemModel, QSignalBlocker
from pathlib import Path
import shlex
import sys
from PyQt6.QtGui import QStandardItem, QStandardItemModel, QColor, QPalette
from PyQt6.QtWidgets import QAbstractItemView, QMenu, QMessageBox, QHeaderView

from ElData import ElDBDataProj, ElDBDataParts
from ElCommonUI import SectionSelector, PropertyValueDelegate
from ElDefaultIcons import DefaultPartIcons
from ElData.ElDBDataPlagins import PluginDataStore
from ElProjList import ProjList
from ElConstants import (PROJECT_TABLE_ALL, PROJECT_TABLE_UNMATCHED, MATCHING_CANDIDATES_ROLE,
                         PROJECT_MATCH_STATUS_COLUMN, MATCHING_STATUS_ROLE, MATCHING_LABEL_ROLE, MATCHING_CONFIRMED_ROLE,
                         PROJECT_MATCHED_COLOR, PROJECT_UNMATCHED_COLOR, PROJECT_CANDIDATE_COLOR,
                         PROJECT_TABLE_FIELDS, PROJECT_TABLE_DEFAULT_WIDTH, PROJECT_ON_BOARD_COLUMN, CATALOG_SORT_ROLE, PROJECT_IGNORED_ROLE)
from ElPartsMatching import PartsMatching
from ElMatchingLog import MatchingLogDialog
from ElWindowTexts import (projWindowTexts, projectMatchTexts, projectComponentHeaders,
                           projectSelectorTexts, projectIgnoreTexts, projectIgnoreErrorTexts)
from ElTranslations import translate, defaultHeaderText
from ElPluginMgr.repository import ProjectRepository

logger = ElCommon.setLogger(__name__)


class ProjectTableLayout(QObject):
    """Keep user widths separate from automatic expansion; holds view, factory and stable table ID."""

    def __init__(self, view, factory, table_name):
        """Bind layout. @param view [QTableView]; factory [DBFactory]; table_name [str] stable identifier."""
        super().__init__(view)
        self.view, self.factory, self.table_name = view, factory, table_name
        self.minimums = {}
        self.applying = False
        self.dragging = False
        self.dirty = False
        self.pending = False
        header = view.horizontalHeader()
        self.headerViewport = header.viewport()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.sectionResized.connect(self.sectionResized)
        view.viewport().installEventFilter(self)
        header.viewport().installEventFilter(self)
        self.setFactory(factory)

    def setFactory(self, factory):
        """Read widths for the selected database. @param factory [DBFactory]."""
        self.factory = factory
        self.minimums = ElDBDataProj.columnWidths(factory, self.table_name)
        self.dragging = self.dirty = False
        self.schedule()

    def schedule(self):
        """Apply after Qt has updated viewport geometry; takes no parameters."""
        if not self.pending:
            self.pending = True
            QTimer.singleShot(0, self.apply)

    def apply(self):
        """Expand in saved proportions; shrink only to saved widths; takes no parameters."""
        self.pending = False
        if sip.isdeleted(self.view) or self.dragging:
            return
        header = self.view.horizontalHeader()
        columns = [(index, field) for index, field in enumerate(PROJECT_TABLE_FIELDS)
                   if index < header.count() and not header.isSectionHidden(index)]
        if not columns:
            return
        bases = [max(header.minimumSectionSize(), self.minimums.get(field, PROJECT_TABLE_DEFAULT_WIDTH))
                 for _, field in columns]
        available = max(sum(bases), self.view.viewport().width())
        # Cumulative rounding gives the viewport's exact width, without one-pixel overflow.
        total, used, accumulated = sum(bases), 0, 0
        self.applying = True
        try:
            for (index, _), base in zip(columns, bases):
                accumulated += base
                boundary = round(available * accumulated / total)
                header.resizeSection(index, max(base, boundary - used))
                used = boundary
        finally:
            self.applying = False

    def sectionResized(self, index, old_size, new_size):
        """Track user gestures only. @param index, old_size, new_size [int] header resize values."""
        if self.dragging and not self.applying:
            self.dirty = True

    def saveUserWidths(self):
        """Persist positive visible widths while retaining hidden columns' stored settings.

        @return [bool] True after saving; False for empty layouts or a logged persistence error.
        """
        header = self.view.horizontalHeader()
        widths = {field: header.sectionSize(index)
                  for index, field in enumerate(PROJECT_TABLE_FIELDS)
                  if index < header.count() and not header.isSectionHidden(index)
                  and header.sectionSize(index) > 0}
        if not widths:
            self.dirty = False
            logger.debug('Skipping project widths: table=%s has no visible positive widths', self.table_name)
            return False
        logger.debug('Saving project column widths: table=%s widths=%s', self.table_name, widths)
        try:
            ElDBDataProj.saveColumnWidths(self.factory, self.table_name, widths)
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
            if event.type() == QEvent.Type.MouseButtonPress:
                self.dragging = True
            elif event.type() == QEvent.Type.MouseButtonRelease:
                self.dragging = False
                if self.dirty:
                    self.saveUserWidths()
        elif event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.schedule()
        return super().eventFilter(watched, event)



class ProjSelectableModel(QStandardItemModel):
    """Allow copying editable-looking project cells while keeping imported model values unchanged."""
    def __init__(self, parent):
        """Create the model. @param parent [QObject] Owning project controller."""
        super(ProjSelectableModel, self).__init__(parent)

    def flags(self, index):
        """Enable cell editors for copying. @param index [QModelIndex] Project cell."""
        if index.data(PROJECT_IGNORED_ROLE):
            return super().flags(index) & ~(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsEditable)
        return ( super().flags(index)
                | Qt.ItemFlag.ItemIsEditable
        )
    def setData(self, index, value, role):
        """Ignore user edits and store metadata. @param index [QModelIndex]; value [object]; role [int]."""
        if role == Qt.ItemDataRole.EditRole:
            # self._data[index.row()][index.column()] = value
            return True
        return super().setData(index, value, role)

class ProjWindow(QObject):
    """Manage the Projects tab, project actions and component tables.

    @attr ui [MainWindow] Main window containing the project widgets.
    @attr project [Project, None] Currently selected database project.
    @attr projList [ProjList] Loader and navigation controller.
    @attr componentsModel [QStandardItemModel] All imported component rows.
    @attr unmatchedModel [QStandardItemModel] Rows with neither catalog candidates nor a confirmed link.
    @attr matchingRequested [pyqtBoundSignal] Selects a component in the matching sidebar.
    @attr reserved [bool] Cached reservation state for translated project controls.
    @attr ignoreRevision [int] Exclusion edits invalidating a pending matching refresh.
    @attr matchingCandidates [dict[int, list[CatalogMatch]]] Automatic candidates keyed by hidden component ID.
    @attr tableLayouts [list[ProjectTableLayout]] Saved sizing preferences for both tables.
    @attr sectionSelector [SectionSelector] Shared catalog section combo controller.
    @attr catalogModel [QStandardItemModel] Key labels and hidden stock cards.
    @attr propertyModel [QStandardItemModel] Two-column table of visible field names and values.
    @attr propertyDelegate [PropertyValueDelegate] Catalog icon renderer for property values.
    @attr selectedComponentId [int, None] Latest selected imported component identity."""
    addProjectRequested = pyqtSignal()
    removeProjectRequested = pyqtSignal(object)
    reloadProjectRequested = pyqtSignal(object)
    matchingRequested = pyqtSignal(int)

    def __init__(self, factory, window):
        """Connect project widgets, models and action signals, then load projects.

        @param factory [DBFactory] Factory connected to the active database.
        @param window [MainWindow] Owner containing the generated project widgets.
        @return [None] No value is returned."""
        super().__init__(window)
        self.ui = window
        self.project = None
        self.reserved = False
        self.matchingCandidates = {}
        self.matchingResults = {}
        self.matchingLog = None
        # self.componentsModel = QStandardItemModel(self)
        self.componentsModel = ProjSelectableModel(self)
        window.prj_parts_all.setModel(self.componentsModel)
        # window.prj_parts_all.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        window.prj_parts_all.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        window.prj_parts_all.customContextMenuRequested.connect(self.matchMenu)
        # self.unmatchedModel = QStandardItemModel(self)
        self.unmatchedModel = ProjSelectableModel(self)
        window.no_matched_tbl.setModel(self.unmatchedModel)
        # window.no_matched_tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tableLayouts = [ProjectTableLayout(window.prj_parts_all, factory, PROJECT_TABLE_ALL),
                             ProjectTableLayout(window.no_matched_tbl, factory, PROJECT_TABLE_UNMATCHED)]
        window.d_proj_link_cmd.clicked.connect(self.runMatching)
        self.selectedComponentId = None
        self.ignoredComponentIds = set()
        self.ignoreRevision = 0
        self.sectionSelector = SectionSelector(factory, window.section_list)
        self.catalogModel = QStandardItemModel(self)
        self.catalogModel.setSortRole(CATALOG_SORT_ROLE)
        self.propertyModel = QStandardItemModel(0, 2, self)
        window.parts_list.setModel(self.catalogModel)
        window.prop_list.setModel(self.propertyModel)
        self.propertyDelegate = PropertyValueDelegate(window.prop_list, iconsDir=factory.getIconsDir(),
                                                      defaultIcons=DefaultPartIcons(factory))
        window.prop_list.setItemDelegateForColumn(1, self.propertyDelegate)
        window.prop_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        window.prop_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        window.prop_list.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        window.parts_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        window.prop_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.sectionSelector.selected.connect(self.loadSectionParts)
        window.parts_list.selectionModel().currentChanged.connect(self.showPartProperties)
        window.p_link_cmd.clicked.connect(self.linkSelectedPart)
        window.reset_cmd.clicked.connect(self.resetSelectors)
        window.search_cmd.clicked.connect(self.searchCatalog)
        window.search_pattern.returnPressed.connect(self.searchCatalog)
        window.reserve_cmd.clicked.connect(self.toggleReservation)
        window.candidats_list.currentIndexChanged.connect(self.selectCandidate)
        self.populateCandidates([])
        for table in (window.prj_parts_all, window.no_matched_tbl):
            table.selectionModel().currentChanged.connect(self.selectComponent)
            table.clicked.connect(self.selectComponent)
        self.matchingRequested.connect(self.selectComponentById)
        self.projList = ProjList(factory, window.proj_list)
        self.projList.projectSelected.connect(self.onProjectSelected)
        window.proj_add_cmd.clicked.connect(self.onAddProject)
        window.proj_remove_cmd.clicked.connect(self.onRemoveProject)
        window.d_prj_reload_cmd.clicked.connect(self.onReloadProject)
        window.d_prj_open_cmd.clicked.connect(self.onOpenProject)
        for label in (window.d_proj_name, window.d_proj_descr, window.d_proj_imp_date):
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.retranslate()
        self.projList.load()

    def setFactory(self, factory):
        """Switch project data and table preferences to another database.

        @param factory [DBFactory] Factory connected to the active database.
        @return [None] No value is returned."""
        self.matchingResults.clear()
        self.sectionSelector.select(None, notify=False)
        self.sectionSelector.reload(factory)
        self.propertyDelegate.iconsDir = factory.getIconsDir()
        self.propertyDelegate.defaultIcons = DefaultPartIcons(factory)
        self.propertyDelegate.clearCache()
        self.loadSectionParts(None)
        for layout in self.tableLayouts:
            layout.setFactory(factory)
        self.projList.setFactory(factory)

    def refresh(self):
        """Reload cards and update details after backend changes.

        @return [None] No value is returned."""
        self.sectionSelector.reload()
        self.projList.load()

    def retranslate(self):
        """Update captions and table headers without reloading component data.

        @return [None] No value is returned."""
        projWindowTexts(self.ui)
        if hasattr(self, "propertyModel"):
            for row in range(self.propertyModel.rowCount()):
                item = self.propertyModel.item(row)
                header, field = item.data(Qt.ItemDataRole.UserRole)
                item.setText(defaultHeaderText(header, field))
        self.onProjectSelected(self.project, load_components=False)
        headers = projectComponentHeaders()
        self.componentsModel.setHorizontalHeaderLabels(headers)
        self.unmatchedModel.setHorizontalHeaderLabels(headers)
        self.updateMatchingStatuses()

    def onProjectSelected(self, project, load_components=True):
        """Display a selected project and update action availability.

        @param project [Project, None] Selected database card; None clears the details.
        @param load_components [bool] True reloads component rows; False updates only the details.
        @return [None] No value is returned."""
        self.project = project
        self.ui.d_proj_name.setText((project.name or project.source_uri or '') if project else '')
        self.ui.d_proj_descr.setText((project.descr or '') if project else '')
        self.ui.d_proj_imp_date.setText((project.last_imported_at or '--') if project else '--')
        if load_components:
            self.loadComponents(project)
        self.ui.det_frm.setEnabled(project is not None)
        self.ui.d_proj_link_cmd.setEnabled(project is not None)
        self.ui.proj_remove_cmd.setEnabled(project is not None)
        self.ui.d_prj_reload_cmd.setEnabled(project is not None and bool(project.source_uri))
        self.ui.d_prj_open_cmd.setEnabled(project is not None and bool(project.source_uri))
        if load_components:
            self.reserved = bool(project and ElDBDataProj.projectReserved(self.projList.factory, project.id))
        reserved = self.reserved
        self.ui.reserve_cmd.setEnabled(project is not None)
        self.ui.reserve_cmd.setText(translate('ProjectSelector', 'Release reservations') if reserved
                                   else translate('ProjectSelector', 'Reserve parts'))
        self.ui.d_proj_link_cmd.setEnabled(project is not None and not reserved)
        self.ui.p_link_cmd.setEnabled(project is not None and not reserved
                                      and self.selectedComponentId not in self.ignoredComponentIds)
        self.ui.d_prj_reload_cmd.setEnabled(project is not None and bool(project.source_uri) and not reserved)

    def onAddProject(self):
        """Request a new project from the import backend.

        @return [None] No value is returned."""
        self.addProjectRequested.emit()

    def onRemoveProject(self):
        """Request removal of the selected project, if one is selected.

        @return [None] No value is returned."""
        if self.project is not None:
            self.removeProjectRequested.emit(self.project)

    def onReloadProject(self):
        """Request import of the selected project when it has a source URI.

        @return [None] No value is returned."""
        if self.project is not None and self.project.source_uri:
            self.reloadProjectRequested.emit(self.project)

    def onOpenProject(self):
        """Launch the selected project application independently of PartsDB.

        Read launch settings from the project plugin. Decode file URIs and replace {file}
        in parsed arguments; report configuration or launch failures in a message box.

        @return [None] No value is returned."""
        if self.project is None or not self.project.source_uri:
            return
        try:
            plugin = PluginDataStore(self.projList.factory.scheme).application(self.project.plugin_id)
            if plugin is None or not plugin.app_path.strip():
                QMessageBox.information(self.ui, translate('PluginsDialog', 'Select application'),
                                        translate('PluginsDialog', 'Configure the application path in Settings → Plugins.'))
                return
            source = QUrl(self.project.source_uri)
            filename = source.toLocalFile() if source.isLocalFile() else self.project.source_uri
            if not source.scheme():
                filename = str((Path(self.projList.factory.db_file).parent / filename).resolve())
            # Tokenize first: filenames containing spaces or quotes remain a single argument.
            arguments = [arg.replace('{file}', filename) for arg in shlex.split(plugin.app_params)]
            program = str(Path(plugin.app_path).expanduser())
            if sys.platform == 'darwin' and program.lower().endswith('.app'):
                if not Path(program).is_dir():
                    raise ValueError(translate('PluginsDialog', 'Application bundle does not exist'))
                arguments = ['-a', program, '--args', *arguments]
                program = '/usr/bin/open'
            started, pid = QProcess.startDetached(program, arguments)
            if not started:
                raise RuntimeError(translate('PluginsDialog', 'Could not start the application'))
        except Exception as exc:
            QMessageBox.critical(self.ui, translate('PluginsDialog', 'Application launch error'), str(exc))

    def loadComponents(self, project):
        """Populate all-component and not-found tables with plain matching statuses.

        @param project [Project, None] Selected database card; None clears the details.
        @return [None] No value is returned."""
        self.selectedComponentId = None
        self.populateCandidates([])
        self.sectionSelector.select(None, notify=False)
        self.loadSectionParts(None)
        self.componentsModel.clear()
        self.unmatchedModel.clear()
        self.matchingCandidates.clear()
        self.ignoredComponentIds.clear()
        headers = projectComponentHeaders()
        self.componentsModel.setHorizontalHeaderLabels(headers)
        self.unmatchedModel.setHorizontalHeaderLabels(headers)
        for view in (self.ui.prj_parts_all, self.ui.no_matched_tbl):
            view.setColumnHidden(PROJECT_ON_BOARD_COLUMN, True)
        if project:
            repository = ProjectRepository(self.projList.factory.scheme)
            matches = repository.matches(project.id)
            matcher = PartsMatching(self.projList.factory)
            for row in repository.components(project.id):
                ignored = bool(row['ignored'])
                if ignored:
                    self.ignoredComponentIds.add(row['id'])
                match = matches.get(row['id'])
                saved = self.matchingResults.get((project.id, row['id']))
                candidates = saved[1] if not ignored and saved and saved[0] == row else []
                self.matchingCandidates[row['id']] = candidates
                confirmed = next((candidate for candidate in candidates
                                  if match and candidate.part_id == match['part_id']), None)
                stock_text = ((confirmed.key_text if confirmed else matcher.keyText(match['part_id']))
                              if match else candidates[0].key_text if candidates else '')
                found = bool(match or candidates)
                values = ['', row['reference'], row['kind'], row['value_raw'], row['footprint'] or '',
                          str(row['quantity']), str(row['on_board']), str(row['dnp'])]
                items = [QStandardItem(value) for value in values]
                for item in items:
                    item.setData(ignored, PROJECT_IGNORED_ROLE)
                    if ignored:
                        item.setForeground(self.ui.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
                items[0].setData(row['id'], Qt.ItemDataRole.UserRole)
                items[0].setData(tuple(candidate.part_id for candidate in candidates), MATCHING_CANDIDATES_ROLE)
                status = items[PROJECT_MATCH_STATUS_COLUMN]
                status.setData(found, MATCHING_STATUS_ROLE)
                status.setData(bool(match), MATCHING_CONFIRMED_ROLE)
                status.setData(stock_text, MATCHING_LABEL_ROLE)
                self.componentsModel.appendRow(items)
                self.updateMatchingStatus(self.componentsModel, self.componentsModel.index(
                    self.componentsModel.rowCount() - 1, PROJECT_MATCH_STATUS_COLUMN))
                if not found and not ignored:
                    unmatched = [QStandardItem(value) for value in values]
                    unmatched[0].setData(row['id'], Qt.ItemDataRole.UserRole)
                    unmatched[0].setData(tuple(candidate.part_id for candidate in candidates), MATCHING_CANDIDATES_ROLE)
                    unmatched[PROJECT_MATCH_STATUS_COLUMN].setData(False, MATCHING_STATUS_ROLE)
                    unmatched[PROJECT_MATCH_STATUS_COLUMN].setData(False, MATCHING_CONFIRMED_ROLE)
                    unmatched[PROJECT_MATCH_STATUS_COLUMN].setData('', MATCHING_LABEL_ROLE)
                    self.unmatchedModel.appendRow(unmatched)
                    self.updateMatchingStatus(self.unmatchedModel, self.unmatchedModel.index(
                        self.unmatchedModel.rowCount() - 1, PROJECT_MATCH_STATUS_COLUMN))

        for layout in self.tableLayouts:
            layout.schedule()

    def loadSectionParts(self, type_id):
        """Fill and sort catalog choices by visible key values joined by spaces.

        @param type_id [int, None] Section to browse; None clears both lists.
        """
        self.catalogModel.clear()
        self.propertyModel.removeRows(0, self.propertyModel.rowCount())
        if type_id is None:
            return
        self.populateParts(ElDBDataParts.sectionParts(self.sectionSelector.factory, type_id))

    def populateParts(self, parts):
        """Fill stock choices sorted by the effective Headers Sorted column.

        @param parts [list[Part]] Catalog or shared-search results, including descendants.
        @return [None] Replace cards and properties without changing project links.
        """
        self.catalogModel.clear()
        self.propertyModel.removeRows(0, self.propertyModel.rowCount())
        factory = self.sectionSelector.factory
        headers = {}
        for part in parts:
            if part['type_id'] not in headers:
                headers[part['type_id']] = ElDBDataParts.visibleHeaders(factory, part['type_id'])
            keys = [header for header in headers[part['type_id']] if header['is_key']]
            label = ' '.join(str(part[h['field_name']]).strip() for h in keys
                             if part[h['field_name']] is not None and str(part[h['field_name']]).strip())
            item = QStandardItem(label)
            item.setData(part, Qt.ItemDataRole.UserRole)
            all_headers = factory.getHeadersByType(part['type_id'])
            sorted_header = next((all_headers[field] for field in ElDBDataParts.ELEMENT_FLD_NAMES[2:]
                                  if all_headers[field]['sort']), None)
            value = part[sorted_header['field_name']] if sorted_header else label
            item.setData(value if value is not None else '', CATALOG_SORT_ROLE)
            self.catalogModel.appendRow(item)
        self.catalogModel.sort(0, Qt.SortOrder.AscendingOrder)
        logger.debug('Catalog selector populated: cards=%s', self.catalogModel.rowCount())

    def searchCatalog(self):
        """Search the Projects sidebar without changing the Catalog query or table. @return [None]."""
        pattern = self.ui.search_pattern.text().strip()
        self.sectionSelector.select(None, notify=False)
        self.populateParts(ElDBDataParts.searchParts(self.sectionSelector.factory, pattern))
        logger.debug('Project catalog search completed: pattern=%r', pattern)

    def resetSelectors(self):
        """Reload the entire right frame for the selected component. @return [None]."""
        component_id = self.selectedComponentId
        self.ui.search_pattern.clear()
        self.sectionSelector.reload()
        self.selectComponentById(component_id)
        logger.debug('Project selectors reset: component=%s', component_id)

    def toggleReservation(self):
        """Reserve or release the selected project and refresh visible catalog totals. @return [None]."""
        if self.project is None:
            return
        factory = self.projList.factory
        try:
            reserved = ElDBDataProj.projectReserved(factory, self.project.id)
            ElDBDataProj.setProjectReserved(factory, self.project.id, not reserved)
            self.reserved = not reserved
            self.onProjectSelected(self.project, load_components=False)
            self.refreshReservationTotals()
            self.resetSelectors()
        except Exception as exc:
            logger.exception('Could not change project reservation: project=%s', self.project.id)
            QMessageBox.critical(self.ui, translate('ProjectSelector', 'Reservation error'), str(exc))

    def showPartProperties(self, current, previous=None):
        """Render each visible field with its name on the left and value on the right.

        @param current [QModelIndex] Selected catalog card, or invalid index to clear properties.
        @param previous [QModelIndex, None] Previous selection supplied by Qt.
        """
        self.propertyModel.removeRows(0, self.propertyModel.rowCount())
        part = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        with QSignalBlocker(self.ui.candidats_list):
            self.ui.candidats_list.setCurrentIndex(self.ui.candidats_list.findData(part.id) if part else -1)
        if part is None:
            return
        self.propertyDelegate.defaultIcons.reload()
        for header in ElDBDataParts.visibleHeaders(self.sectionSelector.factory, part['type_id']):
            field = header['field_name']
            value = '' if part[field] is None else str(part[field])
            item = QStandardItem(defaultHeaderText(header, field))
            item.setData((header, field), Qt.ItemDataRole.UserRole)
            value_item = QStandardItem(value)
            if field == 'icon':
                value_item.setData(part, Qt.ItemDataRole.UserRole)
                logger.debug('Property icon prepared: part=%s path=%r fallback=%s', part.id, value, not bool(value.strip()))
            self.propertyModel.appendRow([item, value_item])
        logger.debug('Catalog properties shown: part=%s fields=%s', part.id, self.propertyModel.rowCount())

    def selectComponent(self, current, previous=None):
        """Synchronize catalog selectors with the latest selected row in either project table.

        @param current [QModelIndex] Component cell; invalid indices clear the active component.
        @param previous [QModelIndex, None] Previous cell supplied by Qt.
        """
        self.selectComponentById(current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
                                 if current.isValid() else None)

    def selectComponentById(self, component_id):
        """Show linked stock or candidates; select the matching kind for an unmatched row.

        @param component_id [int, None] Stable imported component ID, never displayed.
        """
        self.selectedComponentId = component_id
        self.populateCandidates([])
        self.sectionSelector.select(None, notify=False)
        self.loadSectionParts(None)
        self.ui.p_link_cmd.setEnabled(self.project is not None and not self.reserved
                                      and component_id not in self.ignoredComponentIds)
        if component_id is None or self.project is None or component_id in self.ignoredComponentIds:
            return
        match = ProjectRepository(self.projList.factory.scheme).matches(self.project.id).get(component_id)
        candidates = self.matchingCandidates.get(component_id, [])
        part_id = match['part_id'] if match else candidates[0].part_id if candidates else None
        self.populateCandidates(candidates, part_id)
        if part_id is None:
            component = next((row for row in ProjectRepository(self.projList.factory.scheme).components(self.project.id)
                              if row['id'] == component_id), None)
            if component:
                kinds = PartsMatching(self.projList.factory)._kindTypes(component['kind'])
                for index in range(self.ui.section_list.count()):
                    type_id = self.ui.section_list.itemData(index)
                    if self.projList.factory.scheme.getBasicTypeId(type_id) in kinds:
                        self.sectionSelector.select(type_id, notify=False)
                        self.loadSectionParts(type_id)
                        break
            logger.debug('Selected unmatched component by kind: component=%s section=%s',
                         component_id, self.sectionSelector.currentTypeId)
            return
        self.showCatalogPart(part_id)
        logger.debug('Component selectors synchronized: component=%s part=%s', component_id, part_id)

    def populateCandidates(self, candidates, selected_part_id=None):
        """Fill the selected component's candidate menu, hiding both controls when empty.

        @param candidates [list[CatalogMatch]] Current component's candidates; empty clears the menu.
        @param selected_part_id [int, None] Confirmed card or preferred candidate identity.
        """
        combo = self.ui.candidats_list
        with QSignalBlocker(combo):
            combo.clear()
            for candidate in candidates:
                card = ElDBDataParts.matchingPart(self.sectionSelector.factory, candidate.part_id)
                if card is None:
                    logger.debug('Skipping deleted candidate: part=%s', candidate.part_id)
                    continue
                label = ' '.join(str(card['values'][field]).strip() for field in card['keys']
                                 if card['values'][field] is not None and str(card['values'][field]).strip())
                combo.addItem(label or candidate.key_text, candidate.part_id)
            combo.setCurrentIndex(combo.findData(selected_part_id))
        visible = combo.count() > 0
        combo.setVisible(visible)
        self.ui.candidat_lbl.setVisible(visible)
        logger.debug('Candidate menu updated: count=%s selected=%s visible=%s',
                     combo.count(), selected_part_id, visible)

    def selectCandidate(self, index):
        """Preview a chosen candidate without creating or replacing a database link.

        @param index [int] Candidate combo index; -1 does nothing.
        """
        part_id = self.ui.candidats_list.itemData(index)
        if part_id is not None:
            logger.debug('Candidate preview selected: component=%s part=%s', self.selectedComponentId, part_id)
            self.showCatalogPart(part_id)

    def showCatalogPart(self, part_id):
        """Select a catalog card's section, sorted card row and visible properties.

        @param part_id [int] Catalog card identity; a deleted card is ignored.
        """
        card = ElDBDataParts.matchingPart(self.sectionSelector.factory, part_id)
        if card is None:
            return
        self.sectionSelector.select(card['type_id'], notify=False)
        self.loadSectionParts(card['type_id'])
        for row in range(self.catalogModel.rowCount()):
            index = self.catalogModel.index(row, 0)
            if index.data(Qt.ItemDataRole.UserRole).id == part_id:
                self.ui.parts_list.setCurrentIndex(index)
                self.ui.parts_list.scrollTo(index)
                break
        logger.debug('Catalog card previewed: part=%s', part_id)

    def linkSelectedPart(self):
        """Confirm a selected stock link, asking before replacing a match or candidates.

        @return [None] Save through the project repository and refresh both tables.
        """
        part = self.ui.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole)
        component_id = self.selectedComponentId
        title, missing, replace = projectSelectorTexts()
        component_selected = any(
            index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) == component_id
            for table in (self.ui.prj_parts_all, self.ui.no_matched_tbl)
            for index in table.selectionModel().selectedIndexes())
        stock_selected = bool(self.ui.parts_list.selectionModel().selectedIndexes())
        if (self.project is None or component_id is None or part is None
                or not component_selected or not stock_selected):
            logger.debug('Skipping stock link: project=%s component=%s part=%s',
                         self.project.id if self.project else None, component_id, part.id if part else None)
            QMessageBox.warning(self.ui, title, missing)
            return
        repository = ProjectRepository(self.projList.factory.scheme)
        matches = repository.matches(self.project.id)
        if component_id in matches or self.matchingCandidates.get(component_id):
            if QMessageBox.question(self.ui, title, replace,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                logger.debug('Stock link replacement cancelled: component=%s', component_id)
                return
        try:
            logger.debug('Saving stock link: component=%s part=%s', component_id, part.id)
            repository.set_match(component_id, part.id)
            self.loadComponents(self.project)
            for row in range(self.componentsModel.rowCount()):
                index = self.componentsModel.index(row, 0)
                if index.data(Qt.ItemDataRole.UserRole) == component_id:
                    self.ui.prj_parts_all.setCurrentIndex(index)
                    break
            self.selectComponentById(component_id)
            logger.debug('Stock link saved: component=%s part=%s', component_id, part.id)
        except Exception as exc:
            logger.exception('Stock link failed: component=%s part=%s', component_id, part.id)
            QMessageBox.critical(self.ui, title, str(exc))

    def runMatching(self):
        """Start an explicit matching pass, yielding to Qt between component rows.

        @return [None] Show progress and one result per component; confirmed links are preserved.
        """
        if self.project is None or (self.matchingLog is not None and self.matchingLog.running):
            return
        project = self.project
        factory = self.projList.factory
        rows = [row for row in ProjectRepository(factory.scheme).components(project.id) if not row['ignored']]
        logger.debug('Starting explicit matching: project=%s groups=%s', project.id, len(rows))
        results = []

        def save():
            """Persist this pass only while its source database is still active.

            @return [int] Newly confirmed unique links; existing links are preserved.
            @raise [ValueError] The active database changed before Save.
            """
            if self.projList.factory is not factory:
                raise ValueError('The active database changed since matching started')
            saved = ElDBDataProj.saveAutomaticMatches(factory, project.id, results)
            if self.project and self.project.id == project.id:
                self.loadComponents(self.project)
            return saved

        dialog = MatchingLogDialog(len(rows), self.ui, save_callback=save)
        self.matchingLog = dialog
        matcher = PartsMatching(factory)
        position = 0
        ignore_revision = self.ignoreRevision

        def advance():
            """Process one saved component and schedule the next without blocking the event loop.

            @return [None] Stop on completion, cancellation, database replacement or failure.
            """
            nonlocal position
            if not dialog.running:
                if (self.project and self.projList.factory is factory and self.project.id == project.id
                        and self.ignoreRevision == ignore_revision):
                    self.loadComponents(self.project)
                return
            if self.projList.factory is not factory:
                dialog.finish(cancelled=True)
                return
            if position == len(rows):
                dialog.finish()
                if self.project and self.project.id == project.id:
                    self.loadComponents(self.project)
                return
            row = rows[position]
            try:
                candidates = matcher.findCandidates(row)
                self.matchingResults[(project.id, row['id'])] = (dict(row), candidates)
                results.append((dict(row), tuple(candidate.part_id for candidate in candidates)))
                position += 1
                dialog.record(position, row, candidates)
                QTimer.singleShot(0, advance)
            except Exception as exc:
                logger.exception('Component matching failed: project=%s reference=%s', project.id, row['reference'])
                dialog.fail(str(exc))
        dialog.open()
        QTimer.singleShot(0, advance)

    def updateMatchingStatus(self, model, index):
        """Render translated status as plain colored text.

        @param model [QStandardItemModel]; index [QModelIndex] Status cell.
        @return [None] Preserve all hidden component metadata.
        """
        found = bool(index.data(MATCHING_STATUS_ROLE))
        confirmed = bool(index.data(MATCHING_CONFIRMED_ROLE))
        candidates = len(index.siblingAtColumn(0).data(MATCHING_CANDIDATES_ROLE) or ())
        ignored = bool(index.data(PROJECT_IGNORED_ROLE))
        text = (translate('PluginWorkflow', 'YES') if confirmed else
                translate('PluginWorkflow', 'Candidates: {}').format(candidates) if found else
                translate('PluginWorkflow', 'NO'))
        color = PROJECT_MATCHED_COLOR if confirmed else PROJECT_CANDIDATE_COLOR if found else PROJECT_UNMATCHED_COLOR
        if ignored:
            text = projectIgnoreTexts(True)[1]
            color = self.ui.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text).name()
        model.setData(index, text, Qt.ItemDataRole.DisplayRole)
        model.setData(index, QColor(color), Qt.ItemDataRole.ForegroundRole)
        model.setData(index, index.data(MATCHING_LABEL_ROLE) or '', Qt.ItemDataRole.ToolTipRole)

    def updateMatchingStatuses(self):
        """Retranslate plain status cells. @return [None] Preserve identities and selections."""
        for model in (self.componentsModel, self.unmatchedModel):
            for row in range(model.rowCount()):
                index = model.index(row, PROJECT_MATCH_STATUS_COLUMN)
                self.updateMatchingStatus(model, index)

    def setComponentIgnored(self, component_id, ignored):
        """Save the context-menu exclusion and refresh tables and reservation totals.

        @param component_id [int] Clicked position, including a disabled ignored row.
        @param ignored [bool] True excludes; False restores processing.
        @return [None] Log errors with traceback and leave failed changes rolled back.
        """
        try:
            ElDBDataProj.setComponentIgnored(self.projList.factory, component_id, ignored)
            if self.matchingLog is not None and self.matchingLog.running:
                self.matchingLog.finish(cancelled=True)
            self.matchingResults.pop((self.project.id, component_id), None)
            self.ignoreRevision += 1
            self.updateIgnoredRow(component_id, ignored)
            self.refreshReservationTotals()
            logger.debug('Ignore UI refreshed: component=%s ignored=%s', component_id, ignored)
        except Exception as exc:
            logger.exception('Component ignore update failed: component=%s', component_id)
            QMessageBox.critical(self.ui, *projectIgnoreErrorTexts(str(exc)))

    def updateIgnoredRow(self, component_id, ignored):
        """Update only the affected position, preserving table rows, cursor and scroll offsets.

        @param component_id [int] Existing position ID; ignored [bool] Persisted exclusion state.
        @return [None] Synchronize status, disabled styling and the unmatched queue in place.
        """
        if ignored:
            self.ignoredComponentIds.add(component_id)
        else:
            self.ignoredComponentIds.discard(component_id)
        self.matchingCandidates[component_id] = []
        for row in range(self.componentsModel.rowCount()):
            first = self.componentsModel.item(row, 0)
            if first.data(Qt.ItemDataRole.UserRole) != component_id:
                continue
            for column in range(self.componentsModel.columnCount()):
                item = self.componentsModel.item(row, column)
                item.setData(ignored, PROJECT_IGNORED_ROLE)
                item.setData(self.ui.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)
                             if ignored else None, Qt.ItemDataRole.ForegroundRole)
            first.setData((), MATCHING_CANDIDATES_ROLE)
            status = self.componentsModel.index(row, PROJECT_MATCH_STATUS_COLUMN)
            confirmed = bool(status.data(MATCHING_CONFIRMED_ROLE))
            self.componentsModel.setData(status, confirmed, MATCHING_STATUS_ROLE)
            if not confirmed:
                self.componentsModel.setData(status, '', MATCHING_LABEL_ROLE)
            self.updateMatchingStatus(self.componentsModel, status)
            unmatched_row = next((position for position in range(self.unmatchedModel.rowCount())
                                  if self.unmatchedModel.item(position, 0).data(Qt.ItemDataRole.UserRole)
                                  == component_id), None)
            if ignored or confirmed:
                if unmatched_row is not None:
                    self.unmatchedModel.removeRow(unmatched_row)
            elif unmatched_row is None:
                preceding = {self.componentsModel.item(position, 0).data(Qt.ItemDataRole.UserRole)
                             for position in range(row)}
                insertion = sum(self.unmatchedModel.item(position, 0).data(Qt.ItemDataRole.UserRole) in preceding
                                for position in range(self.unmatchedModel.rowCount()))
                self.unmatchedModel.insertRow(insertion, [self.componentsModel.item(row, column).clone()
                                                        for column in range(self.componentsModel.columnCount())])
            if self.selectedComponentId == component_id:
                self.selectComponentById(component_id)
            logger.debug('Ignore row updated in place: component=%s row=%s ignored=%s', component_id, row, ignored)
            return
        logger.debug('Ignore row absent from current model: component=%s', component_id)

    def refreshReservationTotals(self):
        """Refresh the loaded catalog's aggregate reservation snapshot. @return [None]."""
        model = self.ui.partsTable.tableModel if hasattr(self.ui, 'partsTable') else None
        if model is not None:
            model.reservations = ElDBDataParts.reservedQuantities(self.projList.factory)
            model.layoutChanged.emit()

    def matchMenu(self, position):
        """Offer stock matching actions for the component under the pointer.

        @param position [QPoint] Context-menu position in the component table viewport.
        @return [None] No value is returned."""
        index = self.ui.prj_parts_all.indexAt(position)
        if not index.isValid() or not self.project:
            return
        component_id = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self.ui)
        link = menu.addAction('')
        clear = menu.addAction('')
        projectMatchTexts(link, clear)
        ignored = bool(index.data(PROJECT_IGNORED_ROLE))
        ignore = menu.addAction(projectIgnoreTexts(ignored)[0])
        stock = (self.ui.partsTable.getSelected()
                 if hasattr(self.ui, 'partsTable') and self.ui.partsTable.tableModel is not None else None)
        link.setEnabled(stock is not None and not ignored and not self.reserved)
        clear.setEnabled(not ignored and not self.reserved)
        action = menu.exec(self.ui.prj_parts_all.viewport().mapToGlobal(position))
        if action is ignore:
            self.setComponentIgnored(component_id, not ignored)
            return
        if action not in (link, clear):
            return
        part_id = stock.id if action == link else None
        if part_id is not None and QMessageBox.question(
                self.ui, translate('PluginWorkflow', 'Stock match'),
                translate('PluginWorkflow', 'Link {} to the selected stock part?').format(index.siblingAtColumn(1).data()),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        try:
            ProjectRepository(self.projList.factory.scheme).set_match(component_id, part_id)
            self.loadComponents(self.project)
        except Exception as exc:
            QMessageBox.critical(self.ui, translate('PluginWorkflow', 'Import error'), str(exc))
