"""Controller for the Projects tab; import actions are exposed to its backend."""
import ElCommon
from PyQt6.QtCore import QObject, Qt, QProcess, QUrl, pyqtSignal, QTimer, QSignalBlocker
from pathlib import Path
import sys
from PyQt6.QtGui import QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QAbstractItemView, QMenu, QMessageBox, QHeaderView

from ElData import ElDBDataProj, ElDBDataParts
from ElCommonUI import SectionSelector, PropertyValueDelegate
from ElDefaultIcons import DefaultPartIcons
from ElData.ElDBDataPlagins import PluginDataStore
from ElProjList import ProjList
from ElTableLayout import SimpleTableLayout
from ElProjectPartsModel import ProjectPartsModel
from ElConstants import PROJECT_TABLE_ALL, PROJECT_ON_BOARD_COLUMN, CATALOG_SORT_ROLE
from ElPartsMatching import PartsMatching
from ElMatchingLog import MatchingLogDialog
from ElWindowTexts import (projWindowTexts, projectMatchTexts, linkOrderText,
                           projectSelectorTexts, projectIgnoreTexts, projectIgnoreErrorTexts, projectImportDateText,
                           projectReservationStatusText, projectClosureActionText,
                           projectComponentReservationText, projectReservationErrorTexts,
                           projectClearDnpText, projectDnpErrorTexts, projectReleaseAllReservationsText)
from ElTemplates import templateArguments
from ElTranslations import translate, defaultHeaderText
from ElPluginMgr.repository import ProjectRepository

logger = ElCommon.setLogger(__name__)


class ProjWindow(QObject):
    """Manage the Projects tab, project actions and component tables.

    @attr ui [MainWindow] Main window containing the project widgets.
    @attr project [Project, None] Currently selected database project.
    @attr projList [ProjList] Loader and navigation controller.
    @attr componentsModel [ProjectPartsModel] Component data, edits, localized values and status colors.
    @attr matchingRequested [pyqtBoundSignal] Selects a component in the matching sidebar.
    @attr reservationsChanged [pyqtBoundSignal] Notify purchase and catalog reservation views.
    @attr importerName [str] Cached name read from saved importer metadata.
    @attr reserved [bool] Cached reservation state for translated project controls.
    @attr fullyReserved [bool] Whether all eligible matched rows are reserved, selecting the bulk action.
    @attr ignoreRevision [int] Ignore/reservation edits invalidating a pending matching refresh.
    @attr matchingCandidates [dict[int, list[CatalogMatch]]] Automatic candidates keyed by hidden component ID.
    @attr tableLayouts [list[SimpleTableLayout]] Saved component table sizing preferences.
    @attr sectionSelector [SectionSelector] Shared catalog section combo controller.
    @attr catalogModel [QStandardItemModel] Key labels and hidden stock cards.
    @attr propertyModel [QStandardItemModel] Two-column table of visible field names and values.
    @attr propertyDelegate [PropertyValueDelegate] Catalog icon renderer for property values.
    @attr selectedComponentId [int, None] Latest selected imported component identity."""
    addProjectRequested = pyqtSignal()
    removeProjectRequested = pyqtSignal(object)
    reloadProjectRequested = pyqtSignal(object)
    matchingRequested = pyqtSignal(int)
    reservationsChanged = pyqtSignal()

    def __init__(self, factory, window):
        """Connect project widgets, models and action signals, then load projects.

        @param factory [DBFactory] Factory connected to the active database.
        @param window [MainWindow] Owner containing the generated project widgets.
        @return [None] No value is returned."""
        super().__init__(window)
        self.ui = window
        self.project = None
        self.importerName = ''
        self.reserved = False
        self.closed = False
        self.fullyReserved = False
        self.matchingResults = {}
        self.matchingLog = None
        self.componentsModel = ProjectPartsModel(factory, self)
        self.matchingCandidates = self.componentsModel.candidates
        self.ignoredComponentIds = self.componentsModel.ignoredIds
        self.componentsModel.componentChanged.connect(self.onComponentTableChanged)
        self.componentsModel.editFailed.connect(self.onComponentEditFailed)
        window.prj_parts_all.setModel(self.componentsModel)
        # window.prj_parts_all.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        window.prj_parts_all.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        window.prj_parts_all.customContextMenuRequested.connect(self.matchMenu)
        self.tableLayouts = [SimpleTableLayout(window.prj_parts_all, factory, PROJECT_TABLE_ALL, scale_columns=False)]
        window.d_proj_link_cmd.clicked.connect(self.runMatching)
        self.selectedComponentId = None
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
        window.reset_cmd.clicked.connect(self.resetStockLink)
        logger.debug('Project controls connected: table=%s reset=%s',
                     window.prj_parts_all.objectName(), window.reset_cmd.objectName())
        window.search_cmd.clicked.connect(self.searchCatalog)
        window.search_pattern.returnPressed.connect(self.searchCatalog)
        window.reserve_cmd.clicked.connect(self.toggleReservation)
        window.project_closure_cmd.clicked.connect(self.toggleProjectClosure)
        window.candidats_list.currentIndexChanged.connect(self.selectCandidate)
        self.populateCandidates([])
        for table in (window.prj_parts_all,):
            table.selectionModel().currentChanged.connect(self.selectComponent)
            table.clicked.connect(self.selectComponent)
            table.selectionModel().currentChanged.connect(self.refreshOrderAction)
            table.selectionModel().selectionChanged.connect(self.refreshOrderAction)
        self.matchingRequested.connect(self.selectComponentById)
        self.projList = ProjList(factory, window.proj_list)
        self.projList.projectSelected.connect(self.onProjectSelected)
        self.projList.model.dataChanged.connect(self.updateImporterName)
        window.proj_add_cmd.clicked.connect(self.onAddProject)
        window.proj_remove_cmd.clicked.connect(self.onRemoveProject)
        window.d_prj_reload_cmd.clicked.connect(self.onReloadProject)
        window.d_prj_open_cmd.clicked.connect(self.onOpenProject)
        for label in (window.d_proj_name, window.d_proj_descr, window.d_proj_imp_date,
                      window.d_proj_refrash_date, window.d_proj_plugin_name, window.d_reserv_status):
            label.setTextFormat(Qt.TextFormat.PlainText)
        self.retranslate()
        self.projList.load()

    def setFactory(self, factory):
        """Switch project data and table preferences to another database.

        @param factory [DBFactory] Factory connected to the active database.
        @return [None] No value is returned."""
        self.matchingResults.clear()
        self.componentsModel.setFactory(factory)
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
        self.reservationsChanged.emit()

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
        self.componentsModel.retranslate()

    def onProjectSelected(self, project, load_components=True):
        """Display a selected project and update action availability.

        @param project [Project, None] Selected database card; None clears the details.
        @param load_components [bool] True reloads component rows; False updates only the details.
        @return [None] No value is returned."""
        self.project = project
        self.ui.d_proj_name.setText((project.name or project.source_uri or '') if project else '')
        self.ui.d_proj_descr.setText((project.descr or '') if project else '')
        manager = getattr(self.ui, 'languageManager', None)
        imported_at = projectImportDateText(project.last_imported_at if project else None,
                                            manager.locale() if manager else None)
        self.ui.d_proj_imp_date.setText(imported_at)
        self.ui.d_proj_refrash_date.setText(imported_at)
        if load_components:
            plugin = (PluginDataStore(self.projList.factory.scheme).application(project.plugin_id)
                      if project and project.plugin_id else None)
            self.importerName = plugin.name if plugin else ''
        self.updateImporterName()
        if load_components:
            self.loadComponents(project)
        self.ui.det_frm.setEnabled(project is not None)
        self.ui.d_proj_link_cmd.setEnabled(project is not None)
        self.ui.proj_remove_cmd.setEnabled(project is not None)
        self.ui.d_prj_reload_cmd.setEnabled(project is not None and bool(project.source_uri))
        self.ui.d_prj_open_cmd.setEnabled(project is not None and bool(project.source_uri))
        self.refreshReservationControls()
        self.ui.p_link_cmd.setEnabled(project is not None
                                      and self.selectedComponentId not in self.ignoredComponentIds)
        self.ui.d_prj_reload_cmd.setEnabled(project is not None and bool(project.source_uri))

    def refreshReservationControls(self, reload=False):
        """Refresh bulk reservation actions after full or partial membership changes.

        @param reload [bool] True reads committed membership; False uses cached values during translation.
        @return [None] Keep automatic matching enabled; reserve-all remains available after partial reservation.
        """
        if reload:
            self.reserved = bool(self.project and ElDBDataProj.projectReserved(self.projList.factory, self.project.id))
            self.fullyReserved = bool(self.project and ElDBDataProj.projectFullyReserved(self.projList.factory, self.project.id))
            self.closed = bool(self.project and ElDBDataProj.projectClosed(self.projList.factory, self.project.id))
        full = self.fullyReserved
        self.ui.d_reserv_status.setText(projectReservationStatusText(self.reserved, self.closed) if self.project else '--')
        self.ui.project_closure_cmd.setEnabled(self.project is not None)
        self.ui.project_closure_cmd.setText(projectClosureActionText(self.closed))
        self.ui.reserve_cmd.setEnabled(self.project is not None and not self.closed)
        self.ui.reserve_cmd.setText(translate('ProjectSelector', 'Release reservations') if full
                                   else translate('ProjectSelector', 'Reserve parts'))
        self.ui.d_proj_link_cmd.setEnabled(self.project is not None)
        self.refreshOrderAction()

    def toggleProjectClosure(self):
        """Close or reopen the selected project and refresh reservations and position statuses."""
        if self.project is None:
            return
        try:
            ElDBDataProj.setProjectClosed(self.projList.factory, self.project.id, not self.closed)
        except Exception as exc:
            logger.exception('Could not change project closure: project=%s', self.project.id)
            QMessageBox.critical(self.ui, projectClosureActionText(self.closed), str(exc))
            return
        self.refreshOrderStatuses()
        self.reservationsChanged.emit()

    def updateImporterName(self, *args):
        """Display the importer name from cached installation or saved database metadata.

        @param args [tuple] Unused model dataChanged arguments; no SQLite reads on language changes.
        @return [None] Clear the name when no project is selected.
        """
        plugin = self.projList.model.plugins.get(self.project.plugin_id, {}) if self.project else {}
        name = (plugin.get('name') or self.importerName) if self.project else ''
        self.ui.d_proj_plugin_name.setText(name or '--')
        logger.debug('Project importer label updated: project=%s name=%r',
                     self.project.id if self.project else None, name)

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
        """Launch the project selected in the Projects tab.

        @return [None] Delegate to the shared plugin application launcher.
        """
        self.openProject(self.project)

    def openProject(self, project):
        """Launch a specified project application independently of PartsDB.

        Read launch settings from the project plugin. Decode file URIs and replace {file}
        in parsed arguments; report configuration or launch failures in a message box.

        @param project [Project, None] Current project card from any application tab.
        @return [None] No value is returned."""
        if project is None or not project.source_uri:
            logger.debug('Project launch skipped: no project source')
            return
        logger.debug('Opening project application: source=%s', project.source_uri)
        try:
            plugin = PluginDataStore(self.projList.factory.scheme).application(project.plugin_id)
            if plugin is None or not plugin.app_path.strip():
                QMessageBox.information(self.ui, translate('PluginsDialog', 'Select application'),
                                        translate('PluginsDialog', 'Configure the application path in Settings → Plugins.'))
                return
            source = QUrl(project.source_uri)
            filename = source.toLocalFile() if source.isLocalFile() else project.source_uri
            if not source.scheme():
                filename = str((Path(self.projList.factory.db_file).parent / filename).resolve())
            # Tokenize first: filenames containing spaces or quotes remain a single argument.
            arguments = templateArguments(plugin.app_params, {'file': filename})
            program = str(Path(plugin.app_path).expanduser())
            if sys.platform == 'darwin' and program.lower().endswith('.app'):
                if not Path(program).is_dir():
                    raise ValueError(translate('PluginsDialog', 'Application bundle does not exist'))
                arguments = ['-a', program, '--args', *arguments]
                program = '/usr/bin/open'
            started, pid = QProcess.startDetached(program, arguments)
            if not started:
                raise RuntimeError(translate('PluginsDialog', 'Could not start the application'))
            logger.debug('Project application started: pid=%s program=%s', pid, program)
        except Exception as exc:
            logger.exception('Project application launch failed')
            QMessageBox.critical(self.ui, translate('PluginsDialog', 'Application launch error'), str(exc))

    def loadComponents(self, project):
        """Ask the component model to load project data; reset only the associated sidebar selection.

        @param project [Project, None] Selected project. @return [None] Preserve model-owned colors and translations.
        """
        self.selectedComponentId = None
        self.populateCandidates([])
        self.sectionSelector.select(None, notify=False)
        self.loadSectionParts(None)
        self.componentsModel.loadProject(project.id if project else None, self.matchingResults)
        self.ui.prj_parts_all.setColumnHidden(PROJECT_ON_BOARD_COLUMN, True)
        self.refreshReservationControls(reload=True)
        for layout in self.tableLayouts:
            layout.schedule()
        logger.debug('Project table loaded by its model: project=%s rows=%s',
                     project.id if project else None, self.componentsModel.rowCount())

    def loadSectionParts(self, type_id):
        """Fill and sort catalog choices by visible key values joined by spaces.

        @param type_id [int, None] Section to browse; None clears both lists.
        """
        self.catalogModel.clear()
        self.propertyModel.removeRows(0, self.propertyModel.rowCount())
        if type_id is None:
            self.showPartProperties(self.ui.parts_list.currentIndex())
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
        if self.componentsModel.orderedPart(self.selectedComponentId) is not None:
            self.showPartProperties(self.ui.parts_list.currentIndex())
        logger.debug('Catalog selector populated: cards=%s', self.catalogModel.rowCount())

    def searchCatalog(self):
        """Search the Projects sidebar without changing the Catalog query or table. @return [None]."""
        pattern = self.ui.search_pattern.text().strip()
        self.sectionSelector.select(None, notify=False)
        self.populateParts(ElDBDataParts.searchParts(self.sectionSelector.factory, pattern))
        logger.debug('Project catalog search completed: pattern=%r', pattern)

    def refreshOrderAction(self, *_):
        """Enable ordering for the selected eligible project position.

        @param _ [tuple] Selection signal arguments, unused.
        @return [None] Update the project order button.
        """
        table = self.ui.prj_parts_all
        index = table.currentIndex()
        component_id = self.componentsModel.componentId(index)
        self.ui.order_part_cmd.setEnabled(
            table.selectionModel().isSelected(index) and self.componentsModel.canOrder(component_id))

    def resetStockLink(self):
        """Clear the selected position's order and stock links and reload its sidebar."""
        table = self.ui.prj_parts_all
        index = table.currentIndex()
        component_id = self.componentsModel.componentId(index)
        if component_id is not None and table.selectionModel().isSelected(index):
            try:
                self.componentsModel.setMatch(component_id, None, reset_orders=True)
            except Exception as exc:
                logger.exception('Could not reset project stock link: component=%s', component_id)
                QMessageBox.critical(self.ui, translate('PluginWorkflow', 'Stock match'), str(exc))
                return
            logger.debug('Project stock link reset: component=%s', component_id)
        self.resetSelectors()

    def resetSelectors(self):
        """Reload the entire right frame for the selected component. @return [None]."""
        component_id = self.selectedComponentId
        self.ui.search_pattern.clear()
        self.sectionSelector.reload()
        self.selectComponentById(component_id)
        logger.debug('Project selectors reset: component=%s', component_id)

    def toggleReservation(self):
        """Reserve or release the selected project and refresh visible catalog totals. @return [None]."""
        if self.project is None or self.closed:
            return
        factory = self.projList.factory
        try:
            reserved = ElDBDataProj.projectFullyReserved(factory, self.project.id)
            if reserved:
                self.releaseProjectReservations()
                return
            ElDBDataProj.setProjectReserved(factory, self.project.id, True)
            self.reserved = not reserved
            self.onProjectSelected(self.project, load_components=False)
            self.reservationsChanged.emit()
            self.resetSelectors()
            self.refreshOrderStatuses()
        except Exception as exc:
            logger.exception('Could not change project reservation: project=%s', self.project.id)
            QMessageBox.critical(self.ui, translate('ProjectSelector', 'Reservation error'), str(exc))

    def showPartProperties(self, current, previous=None):
        """Render the ordered part snapshot or the selected catalog card in Properties.

        @param current [QModelIndex] Selected catalog card, or invalid index to clear properties.
        @param previous [QModelIndex, None] Previous selection supplied by Qt.
        """
        self.propertyModel.removeRows(0, self.propertyModel.rowCount())
        part = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        with QSignalBlocker(self.ui.candidats_list):
            self.ui.candidats_list.setCurrentIndex(self.ui.candidats_list.findData(part.id) if part else -1)
        ordered = self.componentsModel.orderedPart(self.selectedComponentId)
        data = ordered if ordered is not None else part
        if data is None:
            return
        self.propertyDelegate.defaultIcons.reload()
        type_id = ordered.get('type_id') if ordered is not None else part['type_id']
        for header in ElDBDataParts.visibleHeaders(self.sectionSelector.factory, type_id):
            field = header['field_name']
            if ordered is not None and (field not in ordered or field == 'quantity'):
                continue
            raw_value = data[field]
            value = '' if raw_value is None else str(raw_value)
            item = QStandardItem(defaultHeaderText(header, field))
            item.setData((header, field), Qt.ItemDataRole.UserRole)
            value_item = QStandardItem(value)
            if field == 'icon':
                value_item.setData(data, Qt.ItemDataRole.UserRole)
            self.propertyModel.appendRow([item, value_item])
        logger.debug('Properties shown: component=%s ordered=%s fields=%s',
                     self.selectedComponentId, ordered is not None, self.propertyModel.rowCount())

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
        self.ui.p_link_cmd.setEnabled(self.project is not None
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

        @return [None] Save through the project repository and refresh the component table.
        """
        part = self.ui.parts_list.currentIndex().data(Qt.ItemDataRole.UserRole)
        component_id = self.selectedComponentId
        title, missing, replace = projectSelectorTexts()
        component_selected = any(
            index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) == component_id
            for table in (self.ui.prj_parts_all,)
            for index in table.selectionModel().selectedIndexes())
        stock_selected = bool(self.ui.parts_list.selectionModel().selectedIndexes())
        if (self.project is None or component_id is None or part is None
                or not component_selected or not stock_selected):
            logger.debug('Skipping stock link: project=%s component=%s part=%s',
                         self.project.id if self.project else None, component_id, part.id if part else None)
            QMessageBox.warning(self.ui, title, missing)
            return
        if self.componentsModel.hasMatch(component_id) or self.matchingCandidates.get(component_id):
            if QMessageBox.question(self.ui, title, replace,
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                logger.debug('Stock link replacement cancelled: component=%s', component_id)
                return
        try:
            logger.debug('Saving stock link: component=%s part=%s', component_id, part.id)
            self.componentsModel.setMatch(component_id, part.id)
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

        @return [None] Show progress and one result per unreserved component; reserved links are preserved.
        """
        if self.project is None or (self.matchingLog is not None and self.matchingLog.running):
            return
        project = self.project
        factory = self.projList.factory
        rows = self.componentsModel.matchingRows()
        logger.debug('Starting explicit matching: project=%s unreserved_groups=%s', project.id, len(rows))
        results = []

        def save():
            """Persist this pass only while its source database is still active.

            @return [int] Newly confirmed unique links; existing links are preserved.
            @raise [ValueError] The active database changed before Save.
            """
            if self.projList.factory is not factory:
                raise ValueError('The active database changed since matching started')
            saved = self.componentsModel.saveMatches(project.id, results)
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


    def refreshOrderStatuses(self):
        """Ask the model to refresh committed row states without changing table selection.

        @return [None] Update project-level controls after the model recalculates its cached presentation.
        """
        self.componentsModel.refreshState()
        self.refreshReservationControls(reload=True)
        self.showPartProperties(self.ui.parts_list.currentIndex())


    def onComponentTableChanged(self, component_id, field):
        """Coordinate matching and other views after the model commits a row edit.

        @param component_id [int] Changed position; field [str] Changed property or reset operation.
        @return [None] Invalidate stale matching passes; keep table presentation inside the model.
        """
        if self.matchingLog is not None and self.matchingLog.running:
            self.matchingLog.finish(cancelled=True)
        self.ignoreRevision += 1
        if field == 'match':
            self.rematchProjectComponents(self.project.id, component_id)
            _, candidates = self.matchingResults.get((self.project.id, component_id), (None, []))
            self.componentsModel.updateCandidates(component_id, candidates)
        if field == 'order_reset':
            self.matchingResults.pop((self.project.id, component_id), None)
            self.ui.ordersUi.refreshOrders()
        if field in ('dnp', 'ignored'):
            self.matchingResults.pop((self.project.id, component_id), None)
            if self.selectedComponentId == component_id:
                self.selectComponentById(component_id)
        self.refreshReservationControls(reload=True)
        self.reservationsChanged.emit()
        logger.debug('Committed component edit coordinated: component=%s field=%s', component_id, field)

    def onComponentEditFailed(self, message):
        """Show a model editor failure. @param message [str] Database diagnostic. @return [None]."""
        QMessageBox.critical(self.ui, *projectDnpErrorTexts(message))

    def setComponentIgnored(self, component_id, ignored):
        """Route a context-menu Ignore edit through the table model.

        @param component_id [int] Clicked component; ignored [bool] Requested exclusion state.
        @return [None] Display persistence failures and leave failed transactions rolled back.
        """
        try:
            self.componentsModel.setIgnored(component_id, ignored)
        except Exception as exc:
            logger.exception('Ignore edit failed: component=%s', component_id)
            QMessageBox.critical(self.ui, *projectIgnoreErrorTexts(str(exc)))


    def rematchProjectComponents(self, project_id, component_id=None):
        """Refresh candidate results after a reload or a manual stock-link edit.

        @param project_id [int] Saved project; component_id [int, None] One edited row or all unmatched rows.
        @return [None] Cache candidates for display and subsequent confirmation.
        """
        factory = self.projList.factory
        repository = ProjectRepository(factory.scheme)
        matches = repository.matches(project_id)
        matcher = PartsMatching(factory)
        if component_id is None:
            for key in tuple(self.matchingResults):
                if key[0] == project_id:
                    self.matchingResults.pop(key)
        for row in repository.components(project_id):
            identity = row['id']
            if row['ignored'] or (identity != component_id if component_id is not None else identity in matches):
                continue
            candidates = matcher.findCandidates(row)
            self.matchingResults[(project_id, identity)] = (dict(row), candidates)
            logger.debug('Refreshed candidates after stock link update: project=%s component=%s candidates=%s',
                         project_id, identity, len(candidates))

    def refreshMatching(self):
        """Reload project matching after an external catalog link change. @return [None]."""
        self.matchingResults.clear()
        self.onProjectSelected(self.project)
        logger.debug('Project matching refreshed after catalog link change')

    def rematchReceivedPart(self, part_id):
        """Recompute the open project's candidates after receipt and preview the received card.

        @param part_id [int] Catalog identity emitted after the delivery transaction commits.
        @return [None] Preserve component selection and confirmed links; update matching selectors.
        """
        factory = self.projList.factory
        logger.debug('Refreshing matching after receipt: project=%s part=%s component=%s',
                     self.project.id if self.project else None, part_id, self.selectedComponentId)
        component_id = self.selectedComponentId
        if self.project is not None:
            matcher = PartsMatching(factory)
            rows = ProjectRepository(factory.scheme).components(self.project.id)
            for row in rows:
                key = (self.project.id, row['id'])
                self.matchingResults.pop(key, None)
                if not row['ignored']:
                    candidates = matcher.findCandidates(row)
                    self.matchingResults[key] = (dict(row), candidates)
            self.loadComponents(self.project)
            if component_id is not None:
                for row in range(self.componentsModel.rowCount()):
                    index = self.componentsModel.index(row, 0)
                    if index.data(Qt.ItemDataRole.UserRole) == component_id:
                        self.ui.prj_parts_all.setCurrentIndex(index)
                        break
                self.selectComponentById(component_id)
        self.showCatalogPart(part_id)
        logger.debug('Matching refreshed after receipt: part=%s component=%s', part_id, self.selectedComponentId)

    def clearComponentDnp(self, component_id):
        """Route manual DNP removal through the component model.

        @param component_id [int] Clicked project position. @return [None] Let the model persist and redraw the flag.
        """
        try:
            self.componentsModel.setDnp(component_id, False)
        except Exception as exc:
            logger.exception('Manual DNP removal failed: component=%s', component_id)
            QMessageBox.critical(self.ui, *projectDnpErrorTexts(str(exc)))

    def releaseProjectReservations(self):
        """Release every reservation in the current project, including individual context-menu reservations.

        @return [None] Preserve row selection and other projects; refresh all statuses and catalog totals.
        """
        if self.project is None:
            return
        logger.debug('Releasing all project reservations: project=%s', self.project.id)
        try:
            ElDBDataProj.setProjectReserved(self.projList.factory, self.project.id, False)
            self.refreshOrderStatuses()
            self.reservationsChanged.emit()
            logger.debug('All project reservations released: project=%s', self.project.id)
        except Exception as exc:
            logger.exception('Project-wide reservation release failed: project=%s', self.project.id)
            QMessageBox.critical(self.ui, *projectReservationErrorTexts(str(exc)))

    def setComponentReservation(self, component_id, reserved):
        """Route a per-row reservation action through the component model.

        @param component_id [int] Clicked imported position; reserved [bool] Requested membership.
        @return [None] Preserve table selection and display persistence failures.
        """
        try:
            self.componentsModel.setReserved(component_id, reserved)
        except Exception as exc:
            logger.exception('Context reservation failed: component=%s', component_id)
            QMessageBox.critical(self.ui, *projectReservationErrorTexts(str(exc)))

    def matchMenu(self, position):
        """Offer matching, per-position reservation and ordering for the component under the pointer.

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
        ignored = self.componentsModel.componentValue(component_id, 'ignored')
        ignore = menu.addAction(projectIgnoreTexts(ignored)[0])
        dnp = self.componentsModel.componentValue(component_id, 'dnp')
        clear_dnp = menu.addAction(projectClearDnpText())
        clear_dnp.setEnabled(dnp)
        menu.addSeparator()
        reserved = self.componentsModel.isReserved(component_id)
        reserve = menu.addAction(projectComponentReservationText(reserved))
        reserve.setEnabled(self.componentsModel.canReserve(component_id))
        order = menu.addAction(self.ui.order_part_cmd.text())
        order.setEnabled(self.componentsModel.canOrder(component_id))
        existing_order = menu.addAction(linkOrderText())
        existing_order.setEnabled(order.isEnabled())
        menu.addSeparator()
        release_all = menu.addAction(projectReleaseAllReservationsText())
        release_all.setEnabled(self.reserved)
        stock = (self.ui.partsTable.getSelected()
                 if hasattr(self.ui, 'partsTable') and self.ui.partsTable.tableModel is not None else None)
        link.setEnabled(stock is not None and not ignored)
        clear.setEnabled(not ignored)
        action = menu.exec(self.ui.prj_parts_all.viewport().mapToGlobal(position))
        if action is clear_dnp and clear_dnp.isEnabled():
            self.clearComponentDnp(component_id)
            return
        if action is release_all and release_all.isEnabled():
            self.releaseProjectReservations()
            return
        if action is reserve and reserve.isEnabled():
            self.ui.prj_parts_all.setCurrentIndex(index)
            self.ui.prj_parts_all.selectRow(index.row())
            self.setComponentReservation(component_id, not reserved)
            return
        if action is order and order.isEnabled():
            self.ui.prj_parts_all.setCurrentIndex(index)
            self.ui.prj_parts_all.selectRow(index.row())
            logger.debug('Order requested from project context menu: project=%s component=%s',
                         self.project.id, component_id)
            self.ui.order_part_cmd.click()
            return
        if action is existing_order and existing_order.isEnabled():
            self.ui.ordersUi.linkProjectPart(self.project.id, component_id)
            return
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
            self.componentsModel.setMatch(component_id, part_id)
            self.loadComponents(self.project)
        except Exception as exc:
            logger.exception('Context stock match failed: component=%s part=%s', component_id, part_id)
            QMessageBox.critical(self.ui, translate('PluginWorkflow', 'Import error'), str(exc))
