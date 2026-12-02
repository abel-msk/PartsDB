"""Purchases tab controller, draft editors, project breakdowns and order table layouts."""
from PyQt6.QtCore import QObject, Qt, pyqtSignal, QRegularExpression, QProcess
from PyQt6.QtGui import QStandardItem, QStandardItemModel, QRegularExpressionValidator
from PyQt6.QtWidgets import QAbstractItemView, QMessageBox, QStyledItemDelegate, QComboBox, QLineEdit, QDialog

import ElCommon
import sys
from ElCommonUI import SiUnitComboBox
from ElConstants import CATALOG_READONLY_FIELDS, MATCHING_NUMBER_PATTERN, PURCHASE_TABLE_COLUMNS, ORDER_DETAIL_FIELDS
from ElData import ElDBDataProj, ElDBDataParts
from ElData.ElDBDataOrders import OrdersDataStore
from ElOrderDialog import OrderDialog
from ElBrowserLaunch import browserCommand, browserCommandText
from ElConstants import CONFIG_BROWSER_PATH, CONFIG_BROWSER_PARAMS, DEFAULT_BROWSER_PARAMS
from ElPartsMatching import PartsMatching
from ElTableLayout import SimpleTableLayout
from ElTranslations import translate, defaultHeaderText
from ElWindowTexts import (purchaseWindowTexts, purchaseHeaders, purchaseProjectHeaders,
                           purchasePropertyHeaders, purchaseSectionText, purchaseSaveErrorText,
                           orderHeaders, orderDetailLabels, orderStatusText, projectImportDateText, orderOpenErrorText)
from ElOrderProcessing import OrderProcessing

logger = ElCommon.setLogger(__name__)


class PurchasePropertiesModel(QStandardItemModel):
    """Hold editable purchase draft fields without writing until Save; retain section/header metadata."""
    sectionRequested = pyqtSignal(int)

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        """Validate field edits like the catalog and route section changes to a draft rebuild.

        @param index [QModelIndex] Value cell; value [object] Pending value; role [int] Qt edit/check role.
        @return [bool] False for invalid numeric input, names or protected timestamps.
        """
        if role not in (Qt.ItemDataRole.EditRole, Qt.ItemDataRole.CheckStateRole):
            return super().setData(index, value, role)
        if not index.isValid() or index.column() != 1:
            return False
        metadata = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if not metadata:
            return False
        header, field, old = metadata
        if field == 'type_id':
            if role == Qt.ItemDataRole.EditRole and isinstance(value, int):
                self.sectionRequested.emit(value)
                return True
            return False
        if field in CATALOG_READONLY_FIELDS:
            return False
        try:
            if role == Qt.ItemDataRole.CheckStateRole:
                value = value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
                result = super().setData(index, Qt.CheckState.Checked if value else Qt.CheckState.Unchecked, role)
            else:
                value = ElDBDataParts.catalogFieldValue(field, value)
                result = super().setData(index, value, role)
            if result:
                self.item(index.row(), 0).setData((header, field, '' if value is None else str(value)),
                                                 Qt.ItemDataRole.UserRole)
            return result
        except (ValueError, TypeError, OverflowError):
            logger.debug('Rejected purchase field edit: field=%s value=%r', field, value, exc_info=True)
            return False


class PurchasePropertyDelegate(QStyledItemDelegate):
    """Create section and Auto SI selectors for the purchase draft; retain its owning controller."""

    def __init__(self, controller):
        """Bind the draft editor. @param controller [PurchaseWindow] Owner with active factory and draft type."""
        super().__init__(controller.ui.purch_part_tbl)
        self.controller = controller

    def createEditor(self, parent, option, index):
        """Use catalog section paths and dimension-specific units, otherwise standard Qt editors.

        @param parent [QWidget]; option [QStyleOptionViewItem]; index [QModelIndex] Value cell.
        @return [QWidget] Editable widget constrained to its field type.
        """
        header, field, value = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        factory = self.controller.factory
        if field == 'type_id':
            editor = QComboBox(parent)
            for type_id, path in ElDBDataParts.sectionPaths(factory).items():
                editor.addItem(path, type_id)
            editor.setAutoFillBackground(True)
            return editor
        if header['auto_si']:
            from ElData.ElDBDataUnits import UnitsDataStore
            store = UnitsDataStore(factory.scheme)
            base, units = store.sectionUnits(self.controller.purchaseDraftType)
            if base is not None and units:
                editor = SiUnitComboBox(parent, units, store.aliases())
                editor.setAutoFillBackground(True)
                return editor
        from ElData.ElDBScheme import PART_TBL_COLUMN_TYPES
        column_type = PART_TBL_COLUMN_TYPES[field]
        if column_type in ('INTEGER', 'REAL'):
            editor = QLineEdit(parent)
            numeric = r'[+-]?\d+' if column_type == 'INTEGER' else MATCHING_NUMBER_PATTERN
            pattern = '(?:' + numeric + ')?'
            editor.setValidator(QRegularExpressionValidator(QRegularExpression(pattern), editor))
            return editor
        return super().createEditor(parent, option, index)

    def setEditorData(self, editor, index):
        """Restore section IDs or saved unit spellings. @param editor [QWidget]; index [QModelIndex]."""
        if isinstance(editor, SiUnitComboBox):
            editor.selectValue(index.data(Qt.ItemDataRole.EditRole))
        elif isinstance(editor, QComboBox):
            editor.setCurrentIndex(editor.findData(self.controller.purchaseDraftType))
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        """Commit pending selector values without persisting a card. @param editor [QWidget]; model [PurchasePropertiesModel]; index [QModelIndex]."""
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentData(), Qt.ItemDataRole.EditRole)
        else:
            super().setModelData(editor, model, index)


class PurchaseWindow(QObject):
    """Own purchase models, pending card fields and all purchase/order table layouts.

    @attr ui [MainWindow] Form containing the Purchases tab.
    @attr factory [DBFactory] Current catalog connection.
    @attr purchaseModel [QStandardItemModel] Grouped purchase requirements and hidden sources.
    @attr purchaseProjectsModel [QStandardItemModel] Selected requirement's project quantities and references.
    @attr purchasePropertiesModel [PurchasePropertiesModel] Pending catalog-card fields.
    @attr purchasePropertyDelegate [PurchasePropertyDelegate] Section and field editors.
    @attr purchaseDraftType [int, None] Destination section of the pending card.
    @attr purchaseDraftSource [dict, None] Selected grouped requirement.
    @attr purchaseLayouts [dict[str, SimpleTableLayout]] Independent table sizing preferences.
    @attr ordersStore [OrdersDataStore] Order persistence facade for the active database.
    @attr ordersModel [QStandardItemModel] Current shops and numbers, with hidden order data.
    @attr orderDetailsModel [QStandardItemModel] Read-only selected order properties.
    @attr partSaved [pyqtBoundSignal] Notify project matching after a catalog card is created.
    """
    partSaved = pyqtSignal(int)

    def __init__(self, factory, window):
        """Connect purchase widgets and populate requirements without depending on the Projects tab.

        @param factory [DBFactory] Active database.
        @param window [MainWindow] Owner containing purchase and order widgets.
        """
        super().__init__(window)
        self.ui = window
        self.factory = factory
        self.purchaseModel = QStandardItemModel(self)
        window.purchase_tbl.setModel(self.purchaseModel)
        window.purchase_tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        window.purchase_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        window.purchase_tbl.setSortingEnabled(True)
        self.purchaseDraftType = None
        self.purchaseDraftSource = None
        self.purchasePropertiesModel = PurchasePropertiesModel(0, 2, self)
        self.purchasePropertiesModel.sectionRequested.connect(self.setPurchaseSection)
        self.purchasePropertyDelegate = PurchasePropertyDelegate(self)
        window.purch_part_tbl.setItemDelegateForColumn(1, self.purchasePropertyDelegate)
        window.save_part_cmd.clicked.connect(self.savePurchasePart)
        window.purch_part_tbl.setModel(self.purchasePropertiesModel)
        window.purch_part_tbl.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed | QAbstractItemView.EditTrigger.SelectedClicked)
        window.purch_part_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        window.purch_part_tbl.verticalHeader().hide()
        self.purchaseProjectsModel = QStandardItemModel(self)
        self.purchaseProjectsModel.setHorizontalHeaderLabels(purchaseProjectHeaders())
        window.in_proj_tbl.setModel(self.purchaseProjectsModel)
        window.in_proj_tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        window.in_proj_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        window.in_proj_tbl.verticalHeader().hide()
        window.purchase_tbl.selectionModel().currentChanged.connect(self.selectPurchase)
        window.view.currentChanged.connect(self.onPurchaseTabSelected)

        self.ordersUi = OrderProcessing(factory,window)
        #==  Move to order
        # self.ordersStore = OrdersDataStore(factory.scheme)
        # self.ordersModel = QStandardItemModel(0, 2, self)
        # self.orderDetailsModel = QStandardItemModel(0, 2, self)
        # for view, model in ((window.cur_order_tbl, self.ordersModel),
        #                     (window.order_detail_tbl, self.orderDetailsModel)):
        #     view.setModel(model)
        #     view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        #     view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        #     view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        #     view.verticalHeader().hide()
        # window.cur_order_tbl.setSortingEnabled(True)
        # window.cur_order_tbl.selectionModel().currentChanged.connect(self.selectOrder)
        # END ==  Move to order

        window.start_order_cmd.clicked.connect(self.startOrder)
        window.order_open_cmd.clicked.connect(self.openOrder)
        self.purchaseLayouts = {
            name: SimpleTableLayout(getattr(window, name), factory, name, fields,
                                    scale_columns=False if name == 'purchase_tbl' else True)
            for name, fields in PURCHASE_TABLE_COLUMNS.items()
        }
        self.retranslate()
        self.refreshReservationTotals()
        # self.refreshOrders()
        self.ordersUi.refreshOrders()
        logger.debug('Purchase controls connected: tables=%s', list(self.purchaseLayouts))

    def setFactory(self, factory):
        """Switch purchase models and table preferences to another database.

        @param factory [DBFactory] New active connection.
        @return [None] Discard the previous database's selection and pending draft.
        """
        self.factory = factory
        self.ordersStore = OrdersDataStore(factory.scheme)
        self.ui.cur_order_tbl.setCurrentIndex(self.ordersModel.index(-1, -1))
        self.ui.purchase_tbl.clearSelection()
        self.ui.purchase_tbl.setCurrentIndex(self.purchaseModel.index(-1, -1))
        for layout in self.purchaseLayouts.values():
            layout.setFactory(factory)
        self.refreshReservationTotals()
        # self.refreshOrders()
        self.ordersUi.refreshOrders()
        logger.debug('Purchase database switched; rows=%s', self.purchaseModel.rowCount())

    def retranslate(self):
        """Translate purchase controls and cached labels, preserving pending edits. @return [None]."""
        purchaseWindowTexts(self.ui)
        self.purchaseModel.setHorizontalHeaderLabels(purchaseHeaders())
        self.purchaseProjectsModel.setHorizontalHeaderLabels(purchaseProjectHeaders())
        self.retranslatePurchaseProperties()
        # self.ordersModel.setHorizontalHeaderLabels(orderHeaders())
        # self.orderDetailsModel.setHorizontalHeaderLabels(purchasePropertyHeaders())
        # self.selectOrder(self.ui.cur_order_tbl.currentIndex())
        self.ordersUi.retranslate()


    def onPurchaseTabSelected(self, index):
        """Refresh purchases when their tab opens. @param index [int] Current tab index."""
        if self.ui.view.widget(index) is self.ui.purchases_tab:
            self.refreshPurchases()
            # self.refreshOrders()
            self.ordersUi.refreshOrders()

    def refreshPurchases(self):
        """Populate the cross-project purchase totals. @return [None] Retain source IDs in UserRole."""
        rows = ElDBDataProj.groupedPurchases(self.factory)
        view = self.ui.purchase_tbl
        selected = view.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        selected_key = selected['group_key'] if selected else None
        view.setSortingEnabled(False)
        self.purchaseModel.clear()
        self.purchaseModel.setHorizontalHeaderLabels(purchaseHeaders())
        for row in rows:
            properties = '; '.join(f'{key}: {value}' for key, value in sorted(row['properties'].items()))
            values = (row['model'], row['value_raw'], row['footprint'], row['quantity'], properties)
            items = [QStandardItem() for _ in values]
            for item, value in zip(items, values):
                item.setData(value if value is not None else '', Qt.ItemDataRole.DisplayRole)
                item.setEditable(False)
            items[0].setData(row, Qt.ItemDataRole.UserRole)
            self.purchaseModel.appendRow(items)
        view.setSortingEnabled(True)
        self.purchaseLayouts['purchase_tbl'].schedule()
        for index in range(self.purchaseModel.rowCount()):
            candidate = self.purchaseModel.index(index, 0)
            if candidate.data(Qt.ItemDataRole.UserRole)['group_key'] == selected_key:
                view.setCurrentIndex(candidate)
                break
        self.selectPurchase(view.currentIndex())
        logger.debug('Purchase table refreshed: rows=%s', len(rows))

    def startOrder(self):
        """Open order creation and select the new persisted order after acceptance.

        @return [None] Leave current orders unchanged when creation is cancelled.
        """
        self.ordersUi.refreshOrders()

        # logger.debug('Starting order creation')
        # dialog = OrderDialog(self.factory.scheme, self.ui)
        # try:
        #     if dialog.exec() == QDialog.DialogCode.Accepted:
        #         self.refreshOrders(dialog.orderId)
        #         self.ui.toolBox_2.setCurrentWidget(self.ui.cur_order_tab_2)
        #     else:
        #         logger.debug('Order creation cancelled from purchases')
        # finally:
        #     dialog.deleteLater()

    def openOrder(self):
        """Open the selected order page in the globally configured browser.

        @return [None] Report missing configuration or launch errors without changing orders.
        """
        self.ordersUi.openOrder()

        # selected = self.ui.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        # if not selected:
        #     logger.debug('Order page opening skipped: no order selected')
        #     return
        # try:
        #     config = getattr(self.ui, 'config', None)
        #     path = config.get_value(CONFIG_BROWSER_PATH) if config is not None else None
        #     if not path or not path.strip():
        #         raise ValueError('Configure the browser in Setup → Shops')
        #     params = config.get_value(CONFIG_BROWSER_PARAMS)
        #     if params is None:
        #         params = DEFAULT_BROWSER_PARAMS
        #     url = self.ordersStore.orderUrl(selected['id'])
        #     program, arguments = browserCommand(path, params, {'url': url, 'order_id': selected['order_number']},
        #                                         platform=sys.platform)
        #     logger.info('Opening browser: platform=%s order=%s command=%s arguments=%r url=%s',
        #                 sys.platform, selected['id'], browserCommandText(program, arguments, platform=sys.platform),
        #                 arguments, url)
        #     started, pid = QProcess.startDetached(program, arguments)
        #     if not started:
        #         raise RuntimeError('Could not start the browser')
        #     logger.debug('Order page opened: order=%s pid=%s', selected['id'], pid)
        # except Exception as exc:
        #     logger.exception('Could not open order page: order=%s', selected['id'])
        #     QMessageBox.critical(self.ui, translate('Orders', 'Cannot open order page'), orderOpenErrorText(str(exc)))

    # def refreshOrders(self, selected_id=None):
    #     """Populate current orders while restoring the selected internal identity.
    #
    #     @param selected_id [int, None] Newly created order; None preserves the current selection.
    #     @return [None] Update visible shop names and order numbers only.
    #     """
    #     view = self.ui.cur_order_tbl
    #     selected = view.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
    #     if selected_id is None and selected:
    #         selected_id = selected['id']
    #     rows = self.ordersStore.orders()
    #     view.setSortingEnabled(False)
    #     self.ordersModel.clear()
    #     self.ordersModel.setHorizontalHeaderLabels(orderHeaders())
    #     for order in rows:
    #         items = [QStandardItem(order[field]) for field in ('market_name', 'order_number')]
    #         for item in items:
    #             item.setEditable(False)
    #         items[0].setData(order, Qt.ItemDataRole.UserRole)
    #         self.ordersModel.appendRow(items)
    #     view.setSortingEnabled(True)
    #     for row in range(self.ordersModel.rowCount()):
    #         index = self.ordersModel.index(row, 0)
    #         if index.data(Qt.ItemDataRole.UserRole)['id'] == selected_id:
    #             view.setCurrentIndex(index)
    #             break
    #     self.selectOrder(view.currentIndex())
    #     self.purchaseLayouts['cur_order_tbl'].schedule()
    #     logger.debug('Current orders refreshed: count=%s selected=%s', len(rows), selected_id)

    # def selectOrder(self, current, previous=None):
    #     """Display selected order fields with shop names replacing internal references.
    #
    #     @param current [QModelIndex] Any cell in the selected order row, or invalid.
    #     @param previous [QModelIndex, None] Previous Qt selection; unused.
    #     @return [None] Clear stale details and expose no internal IDs.
    #     """
    #     self.orderDetailsModel.removeRows(0, self.orderDetailsModel.rowCount())
    #     self.orderDetailsModel.setHorizontalHeaderLabels(purchasePropertyHeaders())
    #     order = current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) if current.isValid() else None
    #     labels = orderDetailLabels()
    #     for field in ORDER_DETAIL_FIELDS if order else ():
    #         value = order[field]
    #         if field == 'status':
    #             value = orderStatusText(value)
    #         elif field == 'created_at':
    #             manager = getattr(self.ui, 'languageManager', None)
    #             value = projectImportDateText(value, manager.locale() if manager else None)
    #         items = [QStandardItem(labels[field]), QStandardItem(str(value))]
    #         for item in items:
    #             item.setEditable(False)
    #         self.orderDetailsModel.appendRow(items)
    #     if hasattr(self, 'purchaseLayouts'):
    #         self.purchaseLayouts['order_detail_tbl'].schedule()
    #     self.ui.order_open_cmd.setEnabled(order is not None)
    #     logger.debug('Order details selected: id=%s', order['id'] if order else None)

    def selectPurchase(self, current, previous=None):
        """Show the selected purchase's shortage totals per project, clearing stale details.

        @param current [QModelIndex] Selected purchase cell, or an invalid index.
        @param previous [QModelIndex, None] Prior selection supplied by Qt.
        @return [None] Group by internal project ID; expose names, quantities and references.
        """
        self.purchaseProjectsModel.clear()
        self.purchaseProjectsModel.setHorizontalHeaderLabels(purchaseProjectHeaders())
        purchase = current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        self.showPurchaseProperties(purchase)
        projects = {}
        for source in purchase['sources'] if purchase else []:
            project = projects.setdefault(source['project_id'], dict(name=source['project_name'], quantity=0,
                                                                    references=[]))
            project['quantity'] += source['quantity']
            for reference in (source.get('reference') or '').split(','):
                reference = reference.strip()
                if reference and reference not in project['references']:
                    project['references'].append(reference)
        for project_id, project in projects.items():
            name = QStandardItem(project['name'])
            quantity = QStandardItem()
            name.setData(project_id, Qt.ItemDataRole.UserRole)
            quantity.setData(project['quantity'], Qt.ItemDataRole.DisplayRole)
            name.setEditable(False)
            quantity.setEditable(False)
            reference = QStandardItem(', '.join(project['references']))
            reference.setEditable(False)
            self.purchaseProjectsModel.appendRow([name, quantity, reference])
            logger.debug('Purchase project references: project=%s references=%s quantity=%s',
                         project_id, reference.text(), project['quantity'])
        logger.debug('Purchase project breakdown refreshed: projects=%s quantity=%s',
                     len(projects), sum(project['quantity'] for project in projects.values()))

    def showPurchaseProperties(self, purchase, type_id=None, pending=None):
        """Show visible catalog fields in name/value columns; populate unmatched keys from purchase data.

        @param purchase [dict, None] Selected grouped purchase; None clears the list.
        @param type_id [int, None] Explicit destination section; None uses linked stock or kind.
        @param pending [dict, None] Existing draft values retained during section changes.
        @return [None] Retain the first project's nominal scale and pending edits while filling visible fields.
        """
        self.purchaseDraftSource = purchase
        self.purchaseDraftType = None
        self.ui.save_part_cmd.setEnabled(False)
        self.purchasePropertiesModel.clear()
        self.purchasePropertiesModel.setHorizontalHeaderLabels(purchasePropertyHeaders())
        if purchase is None:
            return
        factory = self.factory
        part_id = purchase['part_id']
        part = factory.loadElementById(part_id) if part_id is not None else None
        type_id = type_id if type_id is not None else part['type_id'] if part is not None else None
        paths = ElDBDataParts.sectionPaths(factory)
        if type_id is None:
            kinds = PartsMatching(factory)._kindTypes(purchase['kind'])
            # Match the section tree's alphabetic preorder without depending on project widgets.
            section_ids = sorted(paths, key=lambda section_id: tuple(paths[section_id].split('/')))
            type_id = next((section_id for section_id in section_ids
                            if factory.scheme.getBasicTypeId(section_id) in kinds), None)
        if type_id is None:
            logger.debug('Purchase kind has no section; awaiting manual selection: part=%s kind=%r',
                         part_id, purchase['kind'])
        self.purchaseDraftType = type_id
        path = paths.get(type_id, '')
        section_name, section_value = QStandardItem(purchaseSectionText()), QStandardItem(path)
        section_name.setData((None, 'type_id', path), Qt.ItemDataRole.UserRole)
        section_name.setEditable(False)
        self.purchasePropertiesModel.appendRow([section_name, section_value])
        headers = ElDBDataParts.visibleHeaders(factory, type_id) if type_id is not None else []
        values = ({field: part[field] for field in ElDBDataParts.ELEMENT_FLD_NAMES} if part is not None
                  else ElDBDataParts.purchaseKeyValues(purchase, headers))
        values.update(ElDBDataParts.purchaseNominal(factory, purchase, type_id))
        values.update(present=False, quantity=0)
        values.update(pending or {})
        from ElData.ElDBScheme import PART_TBL_COLUMN_TYPES
        for header in headers:
            field = header['field_name']
            value = '' if values[field] is None else str(values[field])
            item = QStandardItem()
            item.setData((header, field, value), Qt.ItemDataRole.UserRole)
            item.setEditable(False)
            value_item = QStandardItem(value)
            value_item.setEditable(field not in CATALOG_READONLY_FIELDS)
            if PART_TBL_COLUMN_TYPES[field] == 'BOOLEAN':
                value_item.setText('')
                value_item.setEditable(False)
                value_item.setCheckable(True)
                value_item.setCheckState(Qt.CheckState.Checked if values[field] in (True, 1, 'True', '1')
                                        else Qt.CheckState.Unchecked)
            self.purchasePropertiesModel.appendRow([item, value_item])
        self.ui.save_part_cmd.setEnabled(type_id is not None)
        self.retranslatePurchaseProperties()
        logger.debug('Purchase properties shown: part=%s type=%s fields=%s unmatched=%s',
                     part_id, type_id, len(headers), part is None)

    def retranslatePurchaseProperties(self):
        """Translate cached purchase field labels while retaining values and selection. @return [None]."""
        self.purchasePropertiesModel.setHorizontalHeaderLabels(purchasePropertyHeaders())
        for row in range(self.purchasePropertiesModel.rowCount()):
            item = self.purchasePropertiesModel.item(row)
            header, field, value = item.data(Qt.ItemDataRole.UserRole)
            item.setText(purchaseSectionText() if field == 'type_id' else defaultHeaderText(header, field))

    def purchaseDraftValues(self):
        """Read visible pending fields, excluding the section and protected dates. @return [dict[str,object]]."""
        values = {}
        for row in range(1, self.purchasePropertiesModel.rowCount()):
            header, field, value = self.purchasePropertiesModel.item(row, 0).data(Qt.ItemDataRole.UserRole)
            item = self.purchasePropertiesModel.item(row, 1)
            if field not in CATALOG_READONLY_FIELDS:
                values[field] = (item.checkState() == Qt.CheckState.Checked if item.isCheckable()
                                 else item.data(Qt.ItemDataRole.EditRole))
        return values

    def setPurchaseSection(self, type_id):
        """Rebuild destination headers, retaining pending common fields. @param type_id [int] Catalog section."""
        if type_id not in ElDBDataParts.sectionPaths(self.factory):
            logger.debug('Rejected unknown purchase section: type=%s', type_id)
            return
        values = self.purchaseDraftValues()
        self.showPurchaseProperties(self.purchaseDraftSource, type_id=type_id, pending=values)
        logger.debug('Purchase draft section changed: type=%s retained_fields=%s', type_id, sorted(values))

    def savePurchasePart(self):
        """Create an absent card and link all selected source positions in one transaction. @return [None]."""
        if self.purchaseDraftSource is None or self.purchaseDraftType is None:
            return
        try:
            factory = self.factory
            part_id = ElDBDataProj.createPurchasePart(factory, self.purchaseDraftSource,
                                                     self.purchaseDraftType, self.purchaseDraftValues())
            self.partSaved.emit(part_id)
            table = getattr(self.ui, 'partsTable', None)
            if table is not None and table.tableModel is not None:
                if table.searchMode:
                    table.loadSearchData(factory.search(self.ui.searchStr.text()))
                elif table.theType is not None:
                    table.loadData(table.theType)
            self.refreshReservationTotals()
            for row in range(self.purchaseModel.rowCount()):
                index = self.purchaseModel.index(row, 0)
                if index.data(Qt.ItemDataRole.UserRole)['part_id'] == part_id:
                    self.ui.purchase_tbl.setCurrentIndex(index)
                    break
            logger.debug('Purchase saved and selected: part=%s', part_id)
        except Exception as exc:
            logger.exception('Could not save purchase draft')
            QMessageBox.critical(self.ui, translate('Purchases', 'Save part'), purchaseSaveErrorText(exc))

    def refreshReservationTotals(self):
        """Refresh the loaded catalog's aggregate reservation snapshot. @return [None]."""
        self.refreshPurchases()
        model = self.ui.partsTable.tableModel if hasattr(self.ui, 'partsTable') else None
        if model is not None:
            model.reservations = ElDBDataParts.reservedQuantities(self.factory)
            model.layoutChanged.emit()
