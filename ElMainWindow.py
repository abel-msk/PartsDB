from ElTranslations import translate
from PyQt6.QtCore import QT_TRANSLATE_NOOP
from ElTranslations import TranslatedAction as QAction
from ElTranslations import LanguageManager
from ElWindowTexts import (mainWindowTexts, tabMenuTexts, selectCatalogSectionText,
                           selectCatalogPartText, aboutWindowTexts)
from ElConstants import (PROJECT_RIGHT_DEFAULT_WIDTH, CONFIG_ORDER_RIGHT_WIDTH,
                         CONFIG_BROWSER_PATH, CONFIG_BROWSER_PARAMS, DEFAULT_BROWSER_PARAMS,
                         APP_VERSION, APP_BUILD_FILE, SOURCE_BUILD_NUMBER)
from pathlib import Path
from ElBrowserLaunch import browserCommand
from PyQt6.QtGui import QActionGroup
import logging
import os
import sys

from PyQt6 import QtWidgets, QtGui, QtCore
from PyQt6.QtCore import Qt, QItemSelectionModel, QPoint, QPointF, QModelIndex
from PyQt6.QtGui import QIcon, QDragEnterEvent, QDropEvent, QDragMoveEvent
from PyQt6.QtWidgets import QApplication, QWidget, QMainWindow, QInputDialog, QMessageBox, QFileDialog, QDialog

import urllib.parse
import ElConfig
from ElData import ElDBScheme, ElDBDataParts
import ElCommon
import ElTypesTree
import constants
from ElAppList import AppList
from ElAppPathDialog import AppPathConfig
from ElData.ElDBScheme import DBFactory, Type, Part, Document
from ElFileDialog import FileListW
from ElHdrEditDialog import HeaderEditDialog
from ElProjWindow import ProjWindow
from ElOrderProcessing import OrderProcessing
from ElDocumentImport import DocumentImportController
from ElCommonUI import ImageCellClipboard
from ElUnitsDialog import UnitsDialog
from ElMarketsDialog import MarketsDialog
from ElTemplates import templateArguments
from ElPluginsDialog import PluginsDialog
from ElPluginMgr.ElProjectImports import ProjectImports
from ElParts import Ui_MainWindow
from ElPartsTable import PartsTableModel, TableView
from ElProcess import ProcessFactory, Process
from ElTypesTree import TypesTree

logger = ElCommon.setLogger(__name__)
# logger = logging.getLogger(__name__)
# logger.setLevel(level=logging.DEBUG)
# handler = logging.StreamHandler(stream=sys.stderr)
# handler.setFormatter(logging.Formatter(fmt='%(asctime)s [%(levelname)s] %(module)s/%(funcName)s: %(message)s'))
# logger.addHandler(handler)

#
# icon = QtGui.QIcon()
# icon.addPixmap(QtGui.QPixmap(":/icons/search.png"), QtGui.QIcon.Mode.Normal, QtGui.QIcon.State.Off)
# self.toolButton_2.setIcon(icon)
#


###
###   PyQT dialogs https://zetcode.com/pyqt6/dialogs/
###


def showWarn(parent, text):
    """
    Macro for
    :param parent:
    :param text:
    :return:
    """
    button = QMessageBox.warning(
        parent,
        translate("PartsDB", 'Warning'),
        text,
        buttons=QMessageBox.StandardButton.Ok,
        defaultButton=QMessageBox.StandardButton.Ok,
    )


class MainWindow(QMainWindow, Ui_MainWindow):

    """Own the catalog and Projects tabs, application menus and active database UI.

    @attr factory [DBFactory] Factory for the active database.
    @attr config [ElConfig] Application and window preferences.
    @attr typesTree [TypesTree] Catalog section navigation.
    @attr partsTable [TableView] Catalog part and document views.
    @attr projWindow [ProjWindow] Project tab controller.
    @attr ordersUi [OrderProcessing] Independent Orders tab controller.
    @attr documentImporter [DocumentImportController] Document zone drops, clipboard and managed file storage.
    @attr languageManager [LanguageManager] Application language and translation state.
    @attr tabMenuBindings [tuple] Menus and the tab buttons backing their actions."""
    def __init__(self, dbFactory: DBFactory, config: ElConfig, *args, **kwargs):
        """Create the main form, attach tab controllers and connect application actions.

        @param dbFactory [DBFactory] Connected database factory.
        @param config [ElConfig] Application configuration.
        @param args [tuple] Positional arguments forwarded to QMainWindow.
        @param kwargs [dict] Keyword arguments forwarded to QMainWindow.
        @return [None] No value is returned."""
        super(MainWindow, self).__init__(*args, **kwargs)
        self.languageManager = LanguageManager.forApplication(config)
        self.setupUi(self)
        self.documentRoot = None
        self.setObjectName("Electronic parts workbench")
        self.config: ElConfig = config
        self._project_width_restored = False
        self._order_width_restored = False
        self.factory: DBFactory = dbFactory

        self.procFactory: ProcessFactory = ProcessFactory()
        self.appList: AppList = AppList(self.config)

        self.typesTree: TypesTree = TypesTree(dbFactory, self.types_tree_view)
        # self.typesTree.addEventListener(ElTypesTree.CLICK_EVENT_NAME, self.onTreeSelect)
        self.typesTree.comm.typeSelect.connect(self.onTreeSelect)

        self.partsTable = TableView(self.factory, self.parts_tbl_view, self.docListWidget)
        self.docList = self.partsTable.iconsListWidget
        self.documentImporter = DocumentImportController(self)

        #
        #   Define events
        #
        self.partsTable.comm.documentSelect.connect(self.onDocumentSelect)
        self.partsTable.comm.partSelect.connect(self.onPartSelect)
        self.partsTable.comm.partsTypeRequest.connect(self.onLoadPartsType)
        self.partsTable.comm.hdrEditRequest.connect(self.onEditHeader)

        # self.typesTree.addEventListener(ElTypesTree.CLICK_EDIT_HEADER, self.onTreeSelect)

        #  >>>> self.docListView.setObjectName("docListView")
        self.addTypeBtn.clicked.connect(self.onTypeAddBtn)
        self.delTypeBtn.clicked.connect(self.onTypeDelBtn)
        self.addPartBtn.clicked.connect(self.onAddPart)
        self.addDocBtn.clicked.connect(self.onAddDoc)
        self.delDocBtn.clicked.connect(self.onDelDoc)
        self.searchBtn.clicked.connect(self.onSearch)
        self.searchStr.returnPressed.connect(self.onSearch)
        self.EditHdrBtn.clicked.connect(self.onEditHeader)
        self.CloneHdrBtn.clicked.connect(self.onPropagateHeaders)
        self.DelPartBtn.clicked.connect(self.partsTable.deleteRow)

        self.projWindow = ProjWindow(self.factory, self)
        self.ordersUi = OrderProcessing(self.factory, self)
        self.projWindow.reservationsChanged.connect(self.refreshReservationTotals)
        self.ordersUi.partReceived.connect(self.projWindow.rematchReceivedPart)
        self.ordersUi.ordersChanged.connect(self.projWindow.refreshOrderStatuses)
        self.ordersUi.ordersChanged.connect(self.refreshReservationTotals)
        self.ordersUi.catalogSelectionRequested.connect(self.selectReceivedCatalogPart)
        self.refreshReservationTotals()
        self.projectImports = ProjectImports(self)
        self.ordersUi.updateTrackingButton()

        self._defineMenu_()
        self.languageManager.languageChanged.connect(self.retranslate)
        self.retranslate()
        self.savedTreeSelection = self.typesTree.getSelectedIndex()
        active_tab = self.config.get_value("active_tab", "window") if self.config is not None else None
        if type(active_tab) is int and 0 <= active_tab < self.view.count():
            self.view.setCurrentIndex(active_tab)
        self.view.currentChanged.connect(self.restoreProjectWidth)
        self.view.currentChanged.connect(lambda _index: QtCore.QTimer.singleShot(0, self.restoreOrderWidth))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QtCore.QEvent.Type.LanguageChange and hasattr(self, "languageMenu"):
            self.retranslate()

    def retranslate(self):
        """Refresh main window, project tab and menu captions for the current language.

        @return [None] No value is returned."""
        mainWindowTexts(self)
        self.projWindow.retranslate()
        self.ordersUi.retranslate()
        tabMenuTexts(self)
        for language, action in self.languageActions.items():
            action.setChecked(language == self.languageManager.preference)
        for action in self.findChildren(QAction):
            action.retranslate()
        if self.partsTable.tableModel is not None:
            model = self.partsTable.tableModel
            model.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, model.columnCount() - 1)
            # Language affects presentation only; dataChanged would reset pending cell editors.
            self.partsTable.tableView.viewport().update()
            logger.debug('Catalog display language refreshed: rows=%s', model.rowCount())
        self.statusbar.clearMessage()

    def dragEnterEvent(self, event: QDragEnterEvent):
        """
        Process event and accepts. Start Drag action.
        :param event:
        :return:
        """
        event.ignore()

        if event.source() == self.partsTable.tableView:
            # self.dragged_index = self.partsTable.tableView.selectionModel().selectedIndexes()[0]
            # self.dragged_item = self.tableView.model.itemFromIndex(self.dragged_index)
            # self.types_tree_view.setEnabled(True)
            # self.docListWidget.setEnabled(False)
            # self.parts_tbl_view.setEnabled(True)
            self.statusbar.showMessage(translate("PartsDB", 'Drag Records to types tree area.'), 2000)
            event.accept()

        elif event.source() is None:
            event.setDropAction(Qt.DropAction.LinkAction)
            # self.types_tree_view.setEnabled(False)
            # self.parts_tbl_view.setEnabled(False)
            # self.docListWidget.setEnabled(True)
            self.statusbar.showMessage(translate("PartsDB", 'Drag file to Document view area.'), 2000)
            event.accept()

    def dragLeaveEvent(self, event):
        """
        Process event when drop action canceled
        :param event:
        :return:
        """
        # Restore selection
        self.types_tree_view.selectionModel().select(self.savedTreeSelection,
                                                     QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect)
        # self.types_tree_view.setEnabled(True)
        # self.parts_tbl_view.setEnabled(True)
        # self.docListWidget.setEnabled(True)
        event.accept()
        super().dragLeaveEvent(event)
        self.statusbar.showMessage(translate("PartsDB", 'Drag cancel.'), 1000)

    def dropEvent(self, event: QDropEvent):
        """Move dragged catalog cards or queue an external attachment in the document zone.

        @param event [QDropEvent] Internal card movement or external file/browser transfer.
        @return [None] Accept recognized transfers and leave drops outside their target ignored.
        """
        super().dropEvent(event)
        success = False
        #
        #  Drop parts to new selected Type
        #
        if event.source() == self.partsTable.tableView:
            logger.debug("Got Drop event for parts")
            pos = self.types_tree_view.viewport().mapFromGlobal(QtGui.QCursor().pos())
            if pos.y() > 0 and pos.x() > 0:
                index = self.types_tree_view.indexAt(pos)
                if index is not None and index.isValid():
                    theType = index.data(Qt.ItemDataRole.UserRole)   #itemFromIndex
                    # self.partsTable.tableView.model().beginRemoveRows()
                    for partIndex in self.partsTable.tableView.selectionModel().selectedRows(column=1):
                        thePart: Part = partIndex.data(Qt.ItemDataRole.UserRole)
                        theType.appendExistChild(thePart.id)
                    self.onTreeSelect(theType)
                    self.statusbar.showMessage(translate("PartsDB", 'Drop records to the `{}` type.').format(theType.name), 2000)
                    success = True
        #
        #  Drop file to the Part document list
        #
        else:
            pos: QPoint = self.docListWidget.mapFrom(self, event.position().toPoint())
            if self.docListWidget.rect().contains(pos):
                success = self.documentImporter.queueMime(event.mimeData())
                if success:
                    event.setDropAction(Qt.DropAction.CopyAction)

            else:
                logger.debug("Drop action out of area. x=%s, y=%s", pos.x(), pos.y())
            # self.types_tree_view.setEnabled(True)
            # self.parts_tbl_view.setEnabled(True)
            # self.docListWidget.setEnabled(True)
            if success:
                event.accept()
            else:
                event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent):
        """
        Process event when mouse in D&D mode moved.
        :param event:
        :return:
        """

        ###
        #   Process moving D&D from PartsTale to TypesList. Select a corresponding type while hover
        #
        if event.source() == self.partsTable.tableView:
            pos = self.types_tree_view.viewport().mapFromGlobal(QtGui.QCursor().pos())
            if pos.y() > 0 and pos.x() > 0:
                index = self.types_tree_view.indexAt(pos)
                if index.data(Qt.ItemDataRole.UserRole) is not None:
                    self.types_tree_view.selectionModel().select(index,
                        QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.statusbar.showMessage(translate("PartsDB", 'Drag Records to types tree area.'), 2000)
        else:
            self.statusbar.showMessage(translate("PartsDB", 'Drag file to Document view area.'), 2000)
        super().dragMoveEvent(event)

    def _defineMenu_(self):
        """Create the main menus and connect their commands.

        @return [None] Populate the menu bar.
        """
        bar = self.menuBar()
        bar.setNativeMenuBar(True)

        file = self.fileMenu = QtWidgets.QMenu(self)
        bar.insertMenu(self.catalogMenu.menuAction(), file)
        self.editMenu = QtWidgets.QMenu(self)
        bar.insertMenu(self.catalogMenu.menuAction(), self.editMenu)
        self.copyAction, self.pasteAction = ImageCellClipboard.addMenuActions(
            self.editMenu, self._activeImageClipboard)
        setup = self.setupMenu = bar.addMenu("")
        self.helpMenu = None
        about_menu = file
        if sys.platform != "darwin" or not bar.isNativeMenuBar():
            about_menu = self.helpMenu = bar.addMenu("")
        self.aboutAction = QtGui.QAction(self)
        self.aboutAction.setMenuRole(QtGui.QAction.MenuRole.AboutRole)
        self.aboutAction.triggered.connect(self.showAbout)
        self.tabMenuBindings = (
            self._bindTabMenu(self.catalogMenu, self.catalog_tab, (
                self.EditHdrBtn, self.CloneHdrBtn, self.addPartBtn,
                self.DelPartBtn, self.addTypeBtn, self.delTypeBtn, self.addDocBtn, self.delDocBtn,
            )),
            self._bindTabMenu(self.projectsMenu, self.project_tab, (
                self.proj_add_cmd, self.proj_remove_cmd, self.reserve_cmd,
                getattr(self, "project_closure_cmd", None), self.d_proj_link_cmd, self.order_part_cmd,
                self.d_prj_reload_cmd, self.d_prj_open_cmd,
                self.reset_cmd, self.p_link_cmd,
            )),
            self._bindTabMenu(self.ordersMenu, self.orders_tab, (
                self.create_order_cmd, self.track_order_cmd,
                self.view_order_cmd, self.order_complete_cmd, self.ord_proj_open_cmd,
            )),
        )

        open_act = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Open DB'), self)
        open_act.setStatusTip(QT_TRANSLATE_NOOP("PartsDB", 'Open an existing DB'))
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self.onOpenDB)
        file.addAction(open_act)

        save_act = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Create new DB'), self)
        save_act.setShortcut("Ctrl+N")
        save_act.triggered.connect(self.newDB)
        file.addAction(save_act)
        about_menu.addAction(self.aboutAction)

        open_act = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Docs open exe'), self)
        open_act.setStatusTip(QT_TRANSLATE_NOOP("PartsDB", 'Configure applications for opening documents'))
        open_act.triggered.connect(self.ConfigureAppsExe)
        setup.addAction(open_act)

        header_act = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Edit headers'), self)
        header_act.setStatusTip(QT_TRANSLATE_NOOP("PartsDB", 'Edit parts tbl header property for each type'))
        header_act.triggered.connect(self.onEditHeader)
        setup.addAction(header_act)

        self.pluginsAction = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Plugins...'), self)
        self.pluginsAction.setStatusTip(QT_TRANSLATE_NOOP("PartsDB", 'Manage plugins'))
        self.pluginsAction.triggered.connect(self.onPlugins)
        setup.addAction(self.pluginsAction)

        self.unitsAction = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Units and basic types...'), self)
        self.unitsAction.triggered.connect(self.onUnits)
        setup.addAction(self.unitsAction)

        self.marketsAction = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Shops...'), self)
        self.marketsAction.triggered.connect(self.onMarkets)
        setup.addAction(self.marketsAction)

        self.languageMenu = setup.addMenu("")
        self.languageActions = {}
        group = QActionGroup(self)
        group.setExclusive(True)
        for language, label in (("system", QT_TRANSLATE_NOOP("PartsDB", "System")),
                                ("en", QT_TRANSLATE_NOOP("PartsDB", "English")),
                                ("ru", QT_TRANSLATE_NOOP("PartsDB", "Русский"))):
            action = QAction(label, self)
            action.setCheckable(True)
            action.setData(language)
            action.triggered.connect(lambda checked=False, choice=language: self.languageManager.setLanguage(choice))
            group.addAction(action)
            self.languageMenu.addAction(action)
            self.languageActions[language] = action

    def _activeImageClipboard(self):
        """Resolve the icon clipboard controller for the active tab.

        @return [ImageCellClipboard, None] Catalog or order image clipboard controller.
        """
        tab = self.view.currentWidget()
        if tab is self.catalog_tab:
            return self.partsTable.imageClipboard
        if tab is self.orders_tab:
            return self.ordersUi.partDelegate.imageClipboard
        return None

    def showAbout(self):
        """Show the application version, build number and purpose.

        @return [None] Display the About dialog for the running application.
        """
        build = SOURCE_BUILD_NUMBER
        if getattr(sys, "frozen", False):
            try:
                build = Path(__file__).with_name(APP_BUILD_FILE).read_text(encoding="ascii").strip()
            except (OSError, UnicodeError):
                logger.debug("Could not read the packaged build number", exc_info=True)
            if not build.isdecimal():
                logger.debug("Packaged build number is invalid: %r", build)
                build = SOURCE_BUILD_NUMBER
        logger.debug("Showing About dialog: version=%s build=%s", APP_VERSION, build)
        title, text = aboutWindowTexts(APP_VERSION, build)
        QMessageBox.about(self, title, text)

    def _bindTabMenu(self, menu, tab, buttons):
        """Expose the tab's buttons as commands in the main menu.

        @param menu [QMenu] Menu for the tab.
        @param tab [QWidget] Tab page containing the buttons.
        @param buttons [tuple[QAbstractButton, None]] Buttons in menu order, including optional form controls.
        @return [tuple] Menu, tab and pairs of actions and buttons.
        """
        bindings = []
        for button in buttons:
            if button is None:
                continue
            action = QtGui.QAction(button.icon(), "", menu)
            action.setEnabled(self._tabButtonAvailable(button))
            action.triggered.connect(
                lambda _checked, target=button: self._triggerTabButton(tab, target)
            )
            menu.addAction(action)
            bindings.append((action, button))

        def refresh():
            tabMenuTexts(self)
            for action, button in bindings:
                action.setEnabled(self._tabButtonAvailable(button))

        menu.aboutToShow.connect(refresh)
        logger.debug("Bound tab menu: tab=%s commands=%s", tab.objectName(), len(bindings))
        return menu, tab, bindings

    def _tabButtonAvailable(self, button):
        """Check command availability before showing or invoking a tab menu item.

        @param button [QAbstractButton] Button that owns the command.
        @return [bool] Whether the menu may dispatch the command.
        """
        if not button.isEnabled():
            return False
        if button in (self.track_order_cmd, self.view_order_cmd, self.order_complete_cmd):
            return self._hasFocusedOrder()
        if button is self.p_link_cmd:
            return self._hasFocusedProjectCatalogPart()
        if button not in (self.order_part_cmd, self.reset_cmd):
            return True
        table = self.prj_parts_all
        if self.view.currentWidget() is not self.project_tab or self.focusWidget() is not table:
            return False
        selection = table.selectionModel()
        return selection is not None and selection.isSelected(selection.currentIndex())

    def _hasFocusedOrder(self):
        """Check that the current order is selected in the focused order list.

        @return [bool] Whether the focused list selects the order used by its commands.
        """
        if self.view.currentWidget() is not self.orders_tab:
            return False
        table = self.hist_order_tbl if self.ordersUi.historySelected else self.cur_order_tbl
        if self.focusWidget() is not table:
            return False
        selection = table.selectionModel()
        if selection is None or not selection.isSelected(selection.currentIndex()):
            return False
        order = selection.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        active_order = self.ordersUi.selectedOrder
        return order is not None and active_order is not None and order["id"] == active_order["id"]

    def _hasFocusedProjectCatalogPart(self):
        """Check that the project position and the focused catalog part are selected.

        @return [bool] Whether the two selections identify a link.
        """
        catalog = self.parts_list
        if self.view.currentWidget() is not self.project_tab or self.focusWidget() is not catalog:
            return False
        stock = catalog.selectionModel()
        if stock is None or not stock.isSelected(stock.currentIndex()):
            return False
        if stock.currentIndex().data(Qt.ItemDataRole.UserRole) is None:
            return False
        position = self.prj_parts_all.selectionModel()
        component_id = self.projWindow.selectedComponentId
        return (position is not None and component_id is not None
                and position.isSelected(position.currentIndex())
                and self.projWindow.componentsModel.componentId(position.currentIndex()) == component_id)

    def _hasFocusedCatalogSection(self):
        """Check the focus and selection required for catalog section commands.

        @return [bool] Whether the Catalog tree has focus and a selected section.
        """
        # Use the window's focused child so opening the menu doesn't hide the tree's focus.
        if self.view.currentWidget() is not self.catalog_tab or self.focusWidget() is not self.types_tree_view:
            return False
        index = self.typesTree.getSelectedIndex()
        return index is not None and index.isValid()

    def _triggerTabButton(self, tab, button):
        """Activate the tab and dispatch its existing button action.

        @param tab [QWidget] Tab page containing the command.
        @param button [QAbstractButton] Button that owns the command.
        @return [None] Skip disabled commands and prompt for missing selections.
        """
        if not self._tabButtonAvailable(button):
            logger.debug("Skipped unavailable tab menu command: button=%s", button.objectName())
            return
        if button in (self.addTypeBtn, self.delTypeBtn, self.addPartBtn) and not self._hasFocusedCatalogSection():
            logger.debug("Catalog menu command requires a focused section: button=%s", button.objectName())
            self.view.setCurrentWidget(tab)
            if button is self.addPartBtn:
                showWarn(self, selectCatalogSectionText())
            else:
                QMessageBox.information(self, self.catalogMenu.title(), selectCatalogSectionText())
            return
        if button in (self.DelPartBtn, self.addDocBtn, self.delDocBtn) and not self._hasFocusedCatalogPart():
            logger.debug("Catalog menu command requires a focused part: button=%s", button.objectName())
            self.view.setCurrentWidget(tab)
            showWarn(self, selectCatalogPartText())
            return
        if button is self.delDocBtn and self.docList.getSelectedItem() is None:
            logger.debug("Catalog detach menu command requires a selected document")
            showWarn(self, translate("PartsDB", "Select Document"))
            return
        self.view.setCurrentWidget(tab)
        logger.debug("Dispatching tab menu command: tab=%s button=%s", tab.objectName(), button.objectName())
        button.click()

    def _hasFocusedCatalogPart(self):
        """Check that the Catalog table has focus and its current part is selected.

        @return [bool] Whether a catalog command can use the current part.
        """
        table = self.parts_tbl_view
        if self.view.currentWidget() is not self.catalog_tab or self.focusWidget() is not table:
            return False
        selection = table.selectionModel()
        return (selection is not None and selection.isSelected(selection.currentIndex())
                and self.partsTable.getSelected() is not None)

    def onMarkets(self):
        """Open the shop directory for the active database.

        @return [None] Release the dialog after closing it.
        """
        logger.debug('Opening shop directory from setup menu')
        dialog = MarketsDialog(self.factory.scheme, self)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
        self.ordersUi.refreshOrders()
        logger.debug('Shop directory closed')

    def onUnits(self):
        """Edit active reference data and refresh catalog subtitles and project candidates on Save.

        @return [None] No value is returned."""
        dialog = UnitsDialog(self.factory.scheme, self, data_path=self.factory.dataPath)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.typesTree.load()
                self.projWindow.matchingResults.clear()
                self.projWindow.refresh()
        finally:
            dialog.deleteLater()

    def onPlugins(self):
        dialog = PluginsDialog(self, manager=self.projectImports.manager, conn=self.factory.scheme)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()
            self.projectImports.refresh_plugins()
            self.ordersUi.refreshOrders()
            self.projWindow.refresh()

    def selectReceivedCatalogPart(self, part_id):
        """Select the received card's section and row after the delivery transaction commits.

        @param part_id [int] Existing received catalog identity.
        @return [None] Reload the selected section, clear search and select the exact card.
        """
        card = ElDBDataParts.matchingPart(self.factory, part_id)
        if card is None:
            logger.debug('Received catalog selection skipped: missing part=%s', part_id)
            return
        if self.typesTree.rootNode is None:
            self.typesTree.load()
        item = self.typesTree.getItemByID(card['type_id'])
        if item is None:
            self.typesTree.load()
            item = self.typesTree.getItemByID(card['type_id'])
        if item is None:
            logger.debug('Received catalog selection skipped: missing section=%s part=%s', card['type_id'], part_id)
            return
        part = self.factory.loadElementById(part_id)
        index = self.types_tree_view.model().indexFromItem(item)
        with QtCore.QSignalBlocker(self.types_tree_view.selectionModel()):
            self.types_tree_view.setCurrentIndex(index)
        self.typesTree.selectItem(item, part)
        logger.debug('Received catalog section and card selected: section=%s part=%s', card['type_id'], part_id)

    def onTreeSelect(self, theType: Type, thePart:Part=None):
        """Load a selected catalog section and optionally select its received/requested card.

        @param theType [Type] Selected catalog section.
        @param thePart [Part, None] Optional card to select after loading the section.
        @return [None] Clear search and load the section while keeping tree focus.
        """
        self.savedTreeSelection = self.typesTree.getSelectedIndex()
        self.typesTree.getSelectedIndex()
        self.partsTable.loadData(theType)

        # Clear search string
        self.searchStr.setText("")
        # self.types_tree_view.setEnabled(True)
        if thePart is not None:
            self.partsTable.selectByID(thePart.id)

    def onPartSelect(self, thePart: Part):
        """Show selection feedback in the status bar.

        @param thePart [Part] Selected stock card.
        @return [None] Display the localized selection message.
        """
        # logger.debug("Got Event onClick. Type %s", thePart["part_num"])
        self.statusbar.showMessage(translate("PartsDB", 'Part selected.'), 2000)

    def onLoadPartsType(self, thePart:Part):
        """Navigate from a requested stock card to its catalog section and row.

        @param thePart [Part] Card whose current section should be selected.
        @return [None] Select the section and card when its tree item exists.
        """
        self.statusbar.showMessage(translate("PartsDB", 'Part selected.'), 2000)
        theType:Type = self.factory.getTypeByID(thePart["type_id"])
        logger.debug("Matched Types path = %s, name= %s", theType.path, theType.name)

        item = self.typesTree.getItemByID(theType.recId)
        if item is not None:
            self.typesTree.selectItem(item, thePart)
            # self.partsTable.selectByID(thePart.id)
            # self.treeWidget.setFocus()


        # rootIndex: QModelIndex = self.typesTree.treeModel.indexFromItem(self.typesTree.rootNode)
        #
        # self.typesTree.selectItem(theType)

        # treeModel = self.types_tree_view.model()
        # firstIndex = treeModel.sibling(0,0,self.types_tree_view.rootIndex())
        #
        # selectItem
        #
        # index = treeModel.match(firstIndex,
        #                 Qt.ItemDataRole.UserRole,
        #                 theType,
        #                 hits=1,
        #                 flags=Qt.MatchFlag.MatchWrap
        # )
        #
        # # flags = Qt.MatchFlags(Qt.MatchStartsWith | Qt.MatchWrap)]])
        #
        # self.types_tree_view.selectionModel().select(index[0],
        #                                              QtCore.QItemSelectionModel.SelectionFlag.ClearAndSelect)

        # self.onTreeSelect(theType)
        # self.partsTable.loadData(theType)


    def onDocumentSelect(self, doc: Document):
        """Open a document with the configured application and shared argument templates.

        @param doc [Document] Selected document containing its link and file extension.
        @return [None] Report malformed templates without starting an application.
        """
        logger.debug("Select Document %s", doc.link)
        if doc.type == ElDBScheme.DOC_TYPE_URL:
            try:
                path = self.config.get_value(CONFIG_BROWSER_PATH)
                if path:
                    params = self.config.get_value(CONFIG_BROWSER_PARAMS)
                    program, arguments = browserCommand(path, params if params is not None else DEFAULT_BROWSER_PARAMS,
                                                        {'url': doc.link, 'file': doc.link})
                    started, pid = QtCore.QProcess.startDetached(program, arguments)
                else:
                    started = QtGui.QDesktopServices.openUrl(QtCore.QUrl(doc.link))
                    pid = None
                logger.debug('Document page opening: url=%s started=%s pid=%s', doc.link, started, pid)
            except Exception as exc:
                logger.exception('Document page opening failed: url=%s', doc.link)
                QMessageBox.critical(self, translate('PluginsDialog', 'Application launch error'), str(exc))
            return
        app = self.appList.getAppByExt(doc.getLinkExt())
        if app is not None:
            try:
                argsAr = templateArguments(str(app.args), {'file': doc.link})
            except Exception as exc:
                logger.exception('Document argument expansion failed: link=%s', doc.link)
                QMessageBox.critical(self, translate('PluginsDialog', 'Application launch error'), str(exc))
                return

            # process = self.procFactory.createProcess(app.name+" : "+doc.link)
            process = self.procFactory.createProcess(app.name)
            # process = Process(app.name)
            process.setAppExe(app.exe)
            process.run(argsAr)
            #TODO: Clenup finished jobs

            self.statusbar.showMessage(translate("PartsDB", 'Open Document.'), 4000)
        else:
            self.statusbar.showMessage(translate("PartsDB", 'No application configured to open this document'), 4000)

    def onTypeAddBtn(self):
        """
        Got event when Add type btn pressed
        :return:
        """
        self.statusbar.showMessage(translate("PartsDB", 'Add type'), 2000)
        self.typesTree.add()

    def onTypeRenBtn(self):
        """
        Got event when rename
        """
        self.statusbar.showMessage(translate("PartsDB", 'Rename type'), 2000)
        self.typesTree.rename()

    def onTypeDelBtn(self):
        """
        Got event when delete btn pressed
        """
        self.statusbar.showMessage(translate("PartsDB", 'Delete type'), 2000)
        self.typesTree.delete()

    def onAddPart(self):
        """
        Got event when add part pressed
        """
        self.statusbar.showMessage(translate("PartsDB", 'Add part'), 2000)
        self.partsTable.addRow()

    def onAddDoc(self):
        """
        Got event when add Document pressed
        :return:
        """
        self.statusbar.showMessage(translate("PartsDB", 'Select Document'), 2000)
        sel = self.partsTable.getSelected()
        if sel is not None:
            filename, _ = QFileDialog.getOpenFileName(self, translate('PartsDB', 'Select Document'), self.documentRoot)
            if filename:
                self.onAddDocSelected(filename, ElDBScheme.getTypeByExt(filename))
        else:
            showWarn(self, translate("PartsDB", 'Please select part first.'))

    def onPropagateHeaders(self):
        index = self.typesTree.getSelectedIndex()
        theType = index.data(Qt.ItemDataRole.UserRole) if index is not None else None
        if theType is not None:
            theType.propagateHeaders()

    def onEditHeader(self):
        dlg = HeaderEditDialog(self.documentRoot, self.factory)
        # dlg.comm.uriSelected.connect(self.onAddDocSelected)
        index = self.typesTree.getSelectedIndex()
        theType: Type = index.data(Qt.ItemDataRole.UserRole) if index is not None else None
        dlg.loadData(theType.recId if theType is not None else None)

        #  Set listener for header changed
        dlg.comm.tblUpdateRequest.connect(self.updateTableColHeader)
        dlg.comm.typeIconChanged.connect(self.partsTable.onTypeIconChanged)
        dlg.exec()

    def updateTableColHeader(self, hdrObj: ElDBScheme.Header = None):
        # logger.debug("Got event  update table")
        # self.partsTable.tableView.update()
        # self.partsTable.tableView.horizontalHeader().update()
        # self.partsTable.tableView.verticalHeader().update()
        self.partsTable.updateHeader(hdrObj)

    def onAddDocSelected(self, uri, type, docRoot=None):
        """Import a selected document through the managed attachment pipeline.

        @param uri [str] Local file or browser URL; type [int] Legacy type hint, inferred from stored content.
        @param docRoot [str, None] Optional file-dialog browsing directory.
        @return [None] Queue copying/downloading and attach to the original selected card.
        """
        if docRoot is not None:
            self.documentRoot = docRoot
        logger.debug('Document selected for import: source=%s', uri)
        self.documentImporter.queueSource(uri)

    def onDelDoc(self):
        """
        Delete document currently selected
        :return:
        """
        self.partsTable.deleteSelectedDocument()
        self.statusbar.showMessage(translate("PartsDB", 'Delete Document link'), 2000)

    def onSearch(self):
        """Search the Catalog tab without changing the Projects query or results.

        @return [None] Replace the catalog table with this tab's search results.
        """
        pattern = self.searchStr.text().strip()
        logger.debug('Catalog tab search started: pattern=%r', pattern)
        parts = self.factory.search(pattern)
        self.partsTable.loadSearchData(parts)
        logger.debug('Catalog tab search completed: pattern=%r results=%s', pattern, len(parts))
        self.statusbar.showMessage(translate("PartsDB", "Looking for parts with '{}'").format(pattern))

    def closeEvent(self, event):
        """Collect window geometry and initialized splitter widths once at window exit.

        @param event [QCloseEvent] Qt close notification.
        @return [None] Update configuration in memory; main() writes the file after the event loop exits.
        """
        # self.DB.disconnect()
        if self.config is not None:
            self.config.set_value("width", super(MainWindow, self).width(), "window")
            self.config.set_value("height", super(MainWindow, self).height(), "window")
            self.config.set_value("tree_width", self.selector_split.sizes()[0], "window")
            if self._project_width_restored:
                self.config.set_value("project_list_width", self.project_split.sizes()[0], "window")
                self.config.set_value("project_right_width", self.project_split.sizes()[2], "window")
            if self._order_width_restored:
                right = self.order_splitter.sizes()[1]
                self.config.set_value(CONFIG_ORDER_RIGHT_WIDTH, right, "window")
                logger.debug('Order splitter width saved: right=%s', right)
            self.config.set_value("active_tab", self.view.currentIndex(), "window")

            # (x, y) = self.location_on_the_screen()
            self.config.set_value("x", self.pos().x(), "window")
            self.config.set_value("y", self.pos().y(), "window")
        else:
            logger.warning("Not defined config. Skip.")
        logger.debug("Got Close Event")

    def onOpenDB(self):
        """
        Open file selection dialog
        :return:
        """
        filename, _ = QFileDialog.getOpenFileName(self, translate('PartsDB', 'Open database'),
                                                os.path.expanduser('~'))
        if filename:
            self.loadDB(filename, ElDBScheme.getTypeByExt(filename))

    def loadDB(self, uri, type, docRoot=None):
        """Validate and open a local database, then replace the active tab data sources.

        @param uri [str] Local database filename; home-directory expansion is supported.
        @param type [int] Document type; DOC_TYPE_URL is rejected.
        @param docRoot [str, None] Legacy dialog argument; not used.
        @return [bool] True after switching databases; False if validation or opening fails."""
        if type == ElDBScheme.DOC_TYPE_URL:
            logger.warning("Selected file '%s' not local.", uri)
            return False

        factory = None
        try:
            factory = DBFactory(os.path.abspath(os.path.expanduser(uri)))
            # Validate and prepare paths before replacing the current UI.
            factory.getRootTypes()
            iconsDir = factory.getIconsDir()
        except Exception as err:
            if factory is not None:
                factory.disconnect()
            logger.exception("Can't open database %s", uri)
            QMessageBox.critical(self, translate("PartsDB", 'Open database'), translate("PartsDB", "Can't open database:\n{}\n\n{}").format(uri, err))
            return False

        previous = self.factory
        self.partsTable.setFactory(factory, iconsDir)
        self.factory = factory
        self.ordersUi.setFactory(factory)
        self.projWindow.setFactory(factory)
        self.projectImports.refresh_plugins()
        ElDBScheme.DB_FACTORY = factory
        self.documentRoot = None
        self.searchStr.clear()
        self.savedTreeSelection = None
        self.typesTree.lastClickedItem = None
        self.typesTree.dbFactory = factory
        self.typesTree.load()
        self.savedTreeSelection = self.typesTree.getSelectedIndex()
        self.config.set_value(constants.CONFIG_DB_FILE, factory.db_file)
        self.config.set_value(constants.CONFIG_DATA_PATH, factory.dataPath)
        previous.disconnect()
        self.statusbar.showMessage(translate("PartsDB", 'Database opened: {}').format(factory.db_file), 5000)
        return True

    def newDB(self):
        path, _ = QFileDialog.getSaveFileName(
            self, translate("PartsDB", 'Create new database'), os.path.join(self.factory.dataPath, "new.sqlite"),
            translate("PartsDB", 'SQLite databases (*.sqlite *.sqlite3 *.db);;All files (*)'),
            options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.splitext(path)[1]:
            path += ".sqlite"

        scheme = None
        created = False
        try:
            # Reserve the name exclusively, including against concurrent file creation.
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            created = True
            os.close(fd)
            scheme = ElDBScheme.DBScheme(path)
            scheme.connect()
            scheme.createTables()
        except FileExistsError:
            QMessageBox.warning(self, translate("PartsDB", 'Create new database'), translate("PartsDB", 'The file already exists. Choose a new file name.'))
            return
        except Exception as err:
            logger.exception("Can't create database %s", path)
            if scheme is not None and scheme.isConnected():
                scheme.disconnect()
                scheme = None
            if created:
                os.unlink(path)
            QMessageBox.critical(self, translate("PartsDB", 'Create new database'), translate("PartsDB", "Can't create database:\n{}\n\n{}").format(path, err))
            return
        finally:
            if scheme is not None and scheme.isConnected():
                scheme.disconnect()

        self.loadDB(path, ElDBScheme.DOC_TYPE_DEFAULT)

    def ConfigureAppsExe(self):
        """
        Open selecting application dialog per file types
        :return:
        """
        dlg = AppPathConfig(self, self.appList)
        dlg.exec()
        self.statusbar.showMessage(translate("PartsDB", 'Configure applications for opening documents'))

    def refreshReservationTotals(self):
        """Refresh catalog reservation totals after project or order changes.

        @return [None] Notify the loaded catalog model without changing its selection.
        """
        model = self.partsTable.tableModel
        if model is not None:
            model.reservations = ElDBDataParts.reservedQuantities(self.factory)
            model.layoutChanged.emit()
        logger.debug('Catalog reservation totals refreshed: loaded=%s', model is not None)

    def resize_contents(self):
        """Restore catalog and visible tab splitters after window geometry is applied.

        @return [None] Retain saved project widths until their tab becomes visible.
        """
        available_width = self.selector_split.width() - self.selector_split.handleWidth()
        tree_width = self.config.get_value("tree_width", "window") if self.config is not None else None
        if type(tree_width) is not int or tree_width < 0:
            tree_width = int(available_width * 0.2)
        tree_width = min(tree_width, available_width)
        self.selector_split.setStretchFactor(0, 0)
        self.selector_split.setStretchFactor(1, 1)
        self.selector_split.setSizes([tree_width, available_width - tree_width])
        self.restoreProjectWidth()

    def showEvent(self, event):
        """Restore matching sidebar geometry after the initial visible layout is ready.

        @param event [QShowEvent] Qt window visibility notification.
        """
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self.restoreProjectWidth)
        QtCore.QTimer.singleShot(0, self.restoreOrderWidth)


    def restoreOrderWidth(self, index=None):
        """Restore the independent order-detail width after the Orders tab becomes visible.

        @param index [int, None] Optional Qt tab index; visibility controls initialization.
        @return [None] Preserve preferences for unvisited tabs and save only on exit.
        """
        if self._order_width_restored or not self.orders_tab.isVisible():
            return
        self.orders_tab.layout().activate()
        available = max(0, self.order_splitter.width() - self.order_splitter.handleWidth())
        if available == 0:
            return
        right = self.config.get_value(CONFIG_ORDER_RIGHT_WIDTH, "window") if self.config is not None else None
        if type(right) is not int or right < 0:
            right = self.order_splitter.sizes()[1]
        right = min(right, available)
        self.order_splitter.setStretchFactor(0, 1)
        self.order_splitter.setStretchFactor(1, 0)
        self.order_splitter.setSizes([available - right, right])
        self._order_width_restored = True
        logger.debug('Order splitter width restored: sizes=%s', self.order_splitter.sizes())

    def restoreProjectWidth(self, index=None):
        """Restore project navigation and matching panel widths after the tab becomes visible.

        @param index [int, None] Activated tab index from Qt; unused for geometry calculation.
        """
        # Hidden tabs have not received their final geometry yet.
        if self._project_width_restored or not self.project_tab.isVisible():
            return
        available_width = max(0, self.project_split.width() - self.project_split.handleWidth() * (self.project_split.count() - 1))
        width = self.config.get_value("project_list_width", "window") if self.config is not None else None
        if type(width) is not int or width < 0:
            width = int(available_width * 0.25)
        right = self.config.get_value("project_right_width", "window") if self.config is not None else None
        if type(right) is not int or right < 0:
            right = max(self.part_sel_frame.minimumSizeHint().width(), PROJECT_RIGHT_DEFAULT_WIDTH)
        right = min(right, available_width)
        width = min(width, max(0, available_width - right))
        self.project_split.setStretchFactor(0, 0)
        self.project_split.setStretchFactor(1, 1)
        self.project_split.setStretchFactor(2, 0)
        self.project_split.setSizes([width, max(0, available_width - width - right), right])
        logger.debug('Project splitter widths restored: sizes=%s', self.project_split.sizes())
        self._project_width_restored = True

    def setStartupMode(self, startupMode):
        ###  Load Tree
        self.typesTree.load()
        # pass


