from ElTranslations import translate
from PyQt6.QtCore import QT_TRANSLATE_NOOP
from ElTranslations import TranslatedAction as QAction
from ElTranslations import LanguageManager
from ElWindowTexts import mainWindowTexts
from ElConstants import (PROJECT_RIGHT_DEFAULT_WIDTH, CONFIG_PURCHASE_RIGHT_WIDTH, CONFIG_ORDER_RIGHT_WIDTH,
                         CONFIG_BROWSER_PATH, CONFIG_BROWSER_PARAMS, DEFAULT_BROWSER_PARAMS)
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
from ElPurchaseWindow import PurchaseWindow
from ElDocumentImport import DocumentImportController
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
    @attr purchaseWindow [PurchaseWindow] Purchases tab controller.
    @attr documentImporter [DocumentImportController] Document zone drops, clipboard and managed file storage.
    @attr languageManager [LanguageManager] Application language and translation state."""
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
        self._purchase_width_restored = False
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
        self.purchaseWindow = PurchaseWindow(self.factory, self)
        self.projWindow.reservationsChanged.connect(self.purchaseWindow.refreshReservationTotals)
        self.purchaseWindow.partSaved.connect(self.projWindow.refreshMatching)
        self.purchaseWindow.ordersUi.partReceived.connect(self.projWindow.rematchReceivedPart)
        self.purchaseWindow.ordersUi.ordersChanged.connect(self.projWindow.refreshOrderStatuses)
        self.purchaseWindow.ordersUi.catalogSelectionRequested.connect(self.selectReceivedCatalogPart)
        self.projectImports = ProjectImports(self)

        self._defineMenu_()
        self.languageManager.languageChanged.connect(self.retranslate)
        self.retranslate()
        self.savedTreeSelection = self.typesTree.getSelectedIndex()
        active_tab = self.config.get_value("active_tab", "window") if self.config is not None else None
        if type(active_tab) is int and 0 <= active_tab < self.view.count():
            self.view.setCurrentIndex(active_tab)
        self.view.currentChanged.connect(self.restoreProjectWidth)
        self.view.currentChanged.connect(lambda _index: QtCore.QTimer.singleShot(0, self.restorePurchaseWidth))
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
        self.purchaseWindow.retranslate()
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
        """
        Define popup menus items
        :return:
        """
        bar = self.menuBar()
        bar.setNativeMenuBar(True)

        file = self.fileMenu = bar.addMenu("")
        setup = self.setupMenu = bar.addMenu("")

        open_act = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Open DB'), self)
        open_act.setStatusTip(QT_TRANSLATE_NOOP("PartsDB", 'Open an existing DB'))
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self.onOpenDB)
        file.addAction(open_act)

        save_act = QAction(QT_TRANSLATE_NOOP("PartsDB", 'Create new DB'), self)
        save_act.setShortcut("Ctrl+N")
        save_act.triggered.connect(self.newDB)
        file.addAction(save_act)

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
        @return [None] Clear search and focus the section's part table.
        """
        self.savedTreeSelection = self.typesTree.getSelectedIndex()
        self.typesTree.getSelectedIndex()
        self.partsTable.loadData(theType)

        # Clear search string
        self.searchStr.setText("")
        # self.types_tree_view.setEnabled(True)
        if thePart is not None:
            self.partsTable.selectByID(thePart.id)

        self.partsTable.setFocus()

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
            if self._purchase_width_restored:
                right = self.purchase_spliter.sizes()[1]
                self.config.set_value(CONFIG_PURCHASE_RIGHT_WIDTH, right, "window")
                logger.debug('Purchase splitter width saved: right=%s', right)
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
        self.purchaseWindow.setFactory(factory)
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

    def resize_contents(self):
        """Restore catalog and visible tab splitters after window geometry is applied.

        @return [None] Retain saved purchase/project widths until their tab becomes visible.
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
        self.restorePurchaseWidth()

    def showEvent(self, event):
        """Restore matching sidebar geometry after the initial visible layout is ready.

        @param event [QShowEvent] Qt window visibility notification.
        """
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self.restoreProjectWidth)
        QtCore.QTimer.singleShot(0, self.restorePurchaseWidth)
        QtCore.QTimer.singleShot(0, self.restoreOrderWidth)

    def restorePurchaseWidth(self, index=None):
        """Restore the saved purchase-detail width when Purchases first becomes visible.

        @param index [int, None] Optional tab index supplied by Qt; visibility decides whether to restore.
        @return [None] Preserve hidden-tab preferences and let the left pane absorb later window resizing.
        """
        if self._purchase_width_restored or not self.purchases_tab.isVisible():
            return
        # A newly selected tab may still have the old page geometry, including its margins.
        self.purchases_tab.layout().activate()
        available = max(0, self.purchase_spliter.width() - self.purchase_spliter.handleWidth())
        if available == 0:
            return
        right = self.config.get_value(CONFIG_PURCHASE_RIGHT_WIDTH, "window") if self.config is not None else None
        if type(right) is not int or right < 0:
            right = self.purchase_spliter.sizes()[1]
        right = min(right, available)
        self.purchase_spliter.setStretchFactor(0, 1)
        self.purchase_spliter.setStretchFactor(1, 0)
        self.purchase_spliter.setSizes([available - right, right])
        self.frame_6.layout().activate()
        if self.purchase_spliter.sizes()[1] != right:
            self.purchase_spliter.setSizes([available - right, right])
        self._purchase_width_restored = True
        logger.debug('Purchase splitter width restored: sizes=%s', self.purchase_spliter.sizes())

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




