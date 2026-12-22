"""Order models, lifecycle controls, browser launch and table layout management."""
import sys
from pathlib import Path

from PyQt6.QtGui import QStandardItem, QStandardItemModel, QColor
from PyQt6.QtWidgets import QAbstractItemView, QMessageBox, QDialog, QHeaderView, QComboBox, QSpinBox, QLineEdit
from PyQt6.QtCore import QObject, Qt, QProcess, QSignalBlocker, pyqtSignal, QModelIndex

import ElCommon
from ElData.ElDBDataOrders import OrdersDataStore
from ElData.ElDBDataPlagins import PluginDataStore
from ElData.ElDBDataUnits import UnitsDataStore
from ElData import ElDBDataParts, ElDBDataProj
from ElCommonUI import PropertyValueDelegate, SiUnitComboBox, partTextTooltip
from ElDefaultIcons import DefaultPartIcons
from ElImportTask import run_import_task
from ElPluginMgr.runner import PluginRunner
from ElPartsPluginApi import PLUGIN_TYPE_SHIPMENT_TRACKING
from ElPartsPluginApi.importers import ImportCancelled, PluginError
from ElOrderDialog import LinkOrderDialog, ManualOrderDialog, OrderDialog
from ElConstants import (ORDER_TABLE_COLUMNS, ORDER_PROJECT_PART_FIELDS, CONFIG_BROWSER_PATH,
                         CONFIG_BROWSER_PARAMS, DEFAULT_BROWSER_PARAMS, ORDER_QUANTITY_MAX,
                         ORDER_STATUS_IN_PROGRESS, ORDER_STATUS_COLORS, ORDER_SORT_ROLE,
                         MAGNIT_TRACKING_PLUGIN_ID, MAGNIT_TRACKING_RUNNER_TIMEOUT)
from ElBrowserLaunch import browserCommand, browserCommandText
from ElTranslations import translate, defaultHeaderText
from ElTableLayout import SimpleTableLayout
from ElWindowTexts import (orderHeaders,
                           orderStatusText, projectImportDateText, orderOpenErrorText, orderWindowTexts,
                           orderPropertyHeaders, orderSectionText, iconDropErrorText,
                           orderedProjectPartHeaders, orderQuantityText, orderErrorText, orderCompletionTexts,
                           orderStockWarningTexts, orderTrackingNumberText, orderDescriptionText, linkOrderText,
                           orderDeliveryServiceText, orderDeliveryIdText, orderTrackingTexts, trackingBrowserPathWarningText)

logger = ElCommon.setLogger(__name__)


class OrderDetailsModel(QStandardItemModel):
    """Expose the full displayed text of order detail cells as a hover tooltip."""

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        """Return full cell text for hover and preserve the delegate's icon previews.

        @param index [QModelIndex] Cell under the pointer or requested by the view.
        @param role [Qt.ItemDataRole] Requested item data role.
        @return [object, None] Escaped tooltip text or standard item data.
        """
        if role != Qt.ItemDataRole.ToolTipRole or not index.isValid():
            return super().data(index, role)
        if index.column() == 1 and super().data(index, Qt.ItemDataRole.UserRole) is not None:
            return None
        value = super().data(index, Qt.ItemDataRole.DisplayRole)
        if value is None or value == '':
            return None
        return partTextTooltip(value)


class OrderPartModel(OrderDetailsModel):
    """Persist edits to order-specific property values while keeping field captions protected.

    @attr controller [OrderProcessing] Owner validating and saving edits to the selected order.
    """

    def __init__(self, controller):
        """Bind persistence. @param controller [OrderProcessing] Owning order panel."""
        super().__init__(0, 2, controller)
        self.controller = controller

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        """Save edited values; delegate display and metadata changes to Qt.

        @param index [QModelIndex] Target cell; value [object] Editor value; role [int] Qt role.
        @return [bool] False for captions or rejected edits; True after a committed edit.
        """
        if role in (Qt.ItemDataRole.EditRole, Qt.ItemDataRole.CheckStateRole):
            if self.controller.historySelected:
                return False
            if role == Qt.ItemDataRole.CheckStateRole:
                value = value in (Qt.CheckState.Checked, Qt.CheckState.Checked.value)
            return index.isValid() and index.column() == 1 and self.controller.savePartField(index, value)
        return super().setData(index, value, role)


class OrderPartDelegate(PropertyValueDelegate):
    """Render order icons and edit section IDs and total quantities with constrained widgets.

    @attr controller [OrderProcessing] Owner providing current sections and order details.
    """

    def createEditor(self, parent, option, index):
        """Create section, quantity and dimension-specific SI editors for eligible properties.

        @param parent [QWidget]; option [QStyleOptionViewItem]; index [QModelIndex] Value cell.
        @return [QWidget] Editor appropriate for the selected field.
        """
        header, field = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if self.controller.historySelected:
            return QLineEdit(parent)
        if field == 'tracking_plugin_id':
            editor = QComboBox(parent)
            editor.setAutoFillBackground(True)
            editor.addItem(orderTrackingTexts()[1], None)
            for plugin in self.controller.trackingPlugins():
                editor.addItem(plugin.manifest.name, plugin.manifest.id)
            order = self.controller.selectedOrder
            plugin_id = order.get('tracking_plugin_id')
            if plugin_id and editor.findData(plugin_id) < 0:
                editor.addItem(self.controller.trackingServiceText(order), plugin_id)
            return editor
        if field == 'type_id':
            editor = QComboBox(parent)
            for type_id, path in ElDBDataParts.sectionPaths(self.controller.factory).items():
                editor.addItem(path, type_id)
            return editor
        if field == 'order_quantity':
            editor = QSpinBox(parent)
            editor.setRange(1, ORDER_QUANTITY_MAX)
            return editor
        if header is not None and header['auto_si']:
            type_id = self.controller.selectedPartData.get('type_id')
            store = UnitsDataStore(self.controller.factory.scheme)
            base, units = store.sectionUnits(type_id)
            if units:
                editor = SiUnitComboBox(parent, [base] if field == 'reduced_val_units' else units, store.aliases())
                editor.setAutoFillBackground(True)
                logger.debug('Created order SI editor: section=%s field=%s', type_id, field)
                return editor
        editor = super().createEditor(parent, option, index)
        if field == 'icon' and editor is not None:
            editor.setAcceptDrops(False)
        return editor

    def setEditorData(self, editor, index):
        """Restore internal section IDs or public values. @param editor [QWidget]; index [QModelIndex]."""
        if isinstance(editor, SiUnitComboBox):
            value = index.data(Qt.ItemDataRole.EditRole) or ''
            marker = UnitsDataStore.displayMarker(value, editor.translations, 'en')
            editor.setCurrentIndex(editor.findData(marker))
        elif isinstance(editor, QComboBox):
            _, field = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
            value = (self.controller.selectedOrder.get('tracking_plugin_id') if field == 'tracking_plugin_id'
                     else self.controller.selectedPartData.get('type_id'))
            editor.setCurrentIndex(max(0, editor.findData(value)))
        else:
            super().setEditorData(editor, index)

    def setModelData(self, editor, model, index):
        """Commit typed values. @param editor [QWidget]; model [OrderPartModel]; index [QModelIndex]."""
        if isinstance(editor, SiUnitComboBox) and editor.currentIndex() < 0:
            return
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentData())
        else:
            super().setModelData(editor, model, index)

    def acceptsDrop(self, index):
        """Reject history icon changes. @param index [QModelIndex]. @return [bool] Active-order icon target."""
        return not self.controller.historySelected and super().acceptsDrop(index)

    def _iconIndex(self, index):
        """Resolve either cell of the icon property row. @param index [QModelIndex] Caption or value."""
        value = index.siblingAtColumn(1)
        return value if super().acceptsDrop(value) else QModelIndex()

    def dropIndex(self, index):
        """Find the writable icon value. @param index [QModelIndex] Caption or value of the property."""
        return QModelIndex() if self.controller.historySelected else self._iconIndex(index)

    def copyImagePath(self, index):
        """Resolve the displayed order icon, including history. @param index [QModelIndex] Selected cell."""
        source = self._iconIndex(index)
        return self.displayedImagePath(source) if source.isValid() else ''


class OrderProcessing(QObject):
    """Manage order models, selection, browser actions and table layouts for the Orders tab.

    @attr factory [DBFactory] Active catalog connection.
    @attr ui [MainWindow] Owner supplying order widgets.
    @attr ordersStore [OrdersDataStore] Order persistence facade.
    @attr ordersModel [QStandardItemModel] Current order rows with hidden identities.
    @attr historyModel [QStandardItemModel] Closed orders, initially sorted by raw creation timestamp.
    @attr selectedOrder [dict, None] Selected current or historical order.
    @attr historySelected [bool] Whether detail editors permit copying only.
    @attr orderedPartModel [QStandardItemModel] Selected order's part fields and icon metadata.
    @attr selectedPartData [dict] Saved part snapshot used by section editors.
    @attr partDelegate [PropertyValueDelegate] Icon rendering and deferred image drops.
    @attr projectSources [list[dict]] Immutable requirements of the selected order.
    @attr projectPartsModel [QStandardItemModel] Selected project's keys, quantities and references.
    @attr layouts [dict[str, SimpleTableLayout]] Table sizing and saved width settings.
    @attr partReceived [pyqtBoundSignal] Recompute matching after committed catalog receipt.
    @attr catalogSelectionRequested [pyqtBoundSignal] Select the received catalog section and card.
    @attr ordersChanged [pyqtBoundSignal] Refresh project statuses after committed order changes.
    """
    partReceived = pyqtSignal(int)
    catalogSelectionRequested = pyqtSignal(int)
    ordersChanged = pyqtSignal()

    def __init__(self, factory, window):
        """Attach order models and infer their layout policies from table names.

        @param factory [DBFactory] Active database factory.
        @param window [MainWindow] Owner containing order table widgets.
        @return [None] Connect selection and initialize proportional/stretch layouts.
        """
        super().__init__(window)
        logger.debug('Initializing order models and table layouts')
        self.factory = factory
        self.ui = window
        self.ordersStore = OrdersDataStore(factory.scheme)
        self.selectedOrder = None
        self.historySelected = False
        self.ordersModel = QStandardItemModel(0, len(ORDER_TABLE_COLUMNS['cur_order_tbl']), self)
        self.ordersModel.setSortRole(ORDER_SORT_ROLE)
        view = window.cur_order_tbl
        view.setModel(self.ordersModel)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        view.verticalHeader().hide()
        window.cur_order_tbl.setSortingEnabled(True)
        window.cur_order_tbl.selectionModel().currentChanged.connect(self.selectOrder)
        self.historyModel = QStandardItemModel(0, len(ORDER_TABLE_COLUMNS['hist_order_tbl']), self)
        self.historyModel.setSortRole(ORDER_SORT_ROLE)
        history = window.hist_order_tbl
        history.setModel(self.historyModel)
        history.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        history.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        history.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        history.verticalHeader().hide()
        history.setSortingEnabled(True)
        history.selectionModel().currentChanged.connect(self.selectHistoryOrder)
        window.order_complete_cmd.clicked.connect(self.completeOrder)
        window.order_complete_cmd.setEnabled(False)
        window.order_part_cmd.clicked.connect(self.startOrder)
        window.create_order_cmd.clicked.connect(self.startManualOrder)
        window.view_order_cmd.clicked.connect(self.openOrder)
        window.track_order_cmd.clicked.connect(self.trackOrder)
        window.track_order_cmd.setEnabled(False)
        self.selectedPartData = {}
        self.orderedPartModel = OrderPartModel(self)
        details = window.ordered_detail_tbl
        details.setModel(self.orderedPartModel)
        details.setSortingEnabled(False)
        details.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        details.verticalHeader().hide()
        details.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.partDelegate = OrderPartDelegate(details, iconsDir=factory.getIconsDir(),
            defaultIcons=DefaultPartIcons(factory), dropColumn=1, onDrop=self.setDroppedPartIcon)
        self.partDelegate.controller = self
        details.setItemDelegateForColumn(1, self.partDelegate)
        self.partDelegate.dropFailed.connect(self.partIconError)
        self.projectSources = []
        self.projectPartsModel = OrderDetailsModel(0, 2, self)
        window.parts_by_project.setModel(self.projectPartsModel)
        window.parts_by_project.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        window.parts_by_project.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        window.parts_by_project.verticalHeader().hide()
        window.proj_selector.currentIndexChanged.connect(self.selectProject)
        window.ord_proj_open_cmd.clicked.connect(self.openSelectedProject)
        window.ord_proj_open_cmd.setEnabled(False)
        self.layouts = {
            name: SimpleTableLayout(getattr(window, name), factory, name, fields, scale_columns=True)
            for name, fields in ORDER_TABLE_COLUMNS.items()
        }
        window.view.currentChanged.connect(self.onOrderTabSelected)
        self.retranslate()
        self.refreshOrders()
        logger.debug('Order table layouts initialized: tables=%s', list(self.layouts))

    def onOrderTabSelected(self, index):
        """Refresh order rows when the Orders tab opens.

        @param index [int] Current main-tab index emitted by Qt.
        @return [None] Preserve current order selection while loading persisted updates.
        """
        if self.ui.view.widget(index) is self.ui.orders_tab:
            self.refreshOrders()

    def setFactory(self, factory):
        """Switch order data and table preferences without carrying selection across databases.

        @param factory [DBFactory] New active catalog factory.
        @return [None] Load the new database's orders and discard the previous selection.
        """
        logger.debug('Switching order database')
        self.factory = factory
        self.ordersStore = OrdersDataStore(factory.scheme)
        self.selectedOrder = None
        self.historySelected = False
        self.ui.hist_order_tbl.clearSelection()
        self.ui.hist_order_tbl.setCurrentIndex(self.historyModel.index(-1, -1))
        self.historyModel.clear()
        self.historyModel.setHorizontalHeaderLabels(orderHeaders())
        self.partDelegate.iconsDir = factory.getIconsDir()
        self.partDelegate.defaultIcons = DefaultPartIcons(factory)
        self.partDelegate.clearCache()
        self.ui.cur_order_tbl.clearSelection()
        self.ui.cur_order_tbl.setCurrentIndex(self.ordersModel.index(-1, -1))
        self.ordersModel.clear()
        self.ordersModel.setHorizontalHeaderLabels(orderHeaders())
        self.showOrderProjects(None)
        for layout in self.layouts.values():
            layout.setFactory(factory)
        self.refreshOrders()
        logger.debug('Order database switched: rows=%s', self.ordersModel.rowCount())

    def retranslate(self):
        """Translate all visible order fields without changing persisted data.

        @return [None] Refresh the current-language table labels.
        """
        orderWindowTexts(self.ui)
        for name, model in (('cur_order_tbl', self.ordersModel), ('hist_order_tbl', self.historyModel)):
            view = getattr(self.ui, name)
            sorting = view.isSortingEnabled()
            view.setSortingEnabled(False)
            model.setHorizontalHeaderLabels(orderHeaders())
            for row in range(model.rowCount()):
                order = model.item(row, 0).data(Qt.ItemDataRole.UserRole)
                for column, value in enumerate(self.orderDisplayValues(order)):
                    item = model.item(row, column)
                    item.setText(value)
                    if ORDER_TABLE_COLUMNS[name][column] == 'quantity':
                        item.setData(order['quantity'], Qt.ItemDataRole.DisplayRole)
            view.setSortingEnabled(sorting)
            self.layouts[name].schedule()
        self.retranslatePartProperties()
        self.projectPartsModel.setHorizontalHeaderLabels(orderPropertyHeaders())
        labels = dict(zip(ORDER_PROJECT_PART_FIELDS, orderedProjectPartHeaders()))
        for row in range(self.projectPartsModel.rowCount()):
            item = self.projectPartsModel.item(row, 0)
            item.setText(labels[item.data(Qt.ItemDataRole.UserRole)])
        self.layouts['parts_by_project'].schedule()
        logger.debug('Order captions and values translated: rows=%s', self.ordersModel.rowCount())

    def startOrder(self):
        """Open order creation and select the new persisted order after acceptance.

        @return [None] Skip empty selections; leave orders unchanged when creation is cancelled.
        """
        logger.debug('Starting order creation')
        project = getattr(self.ui, 'projWindow', None)
        current = self.ui.prj_parts_all.currentIndex()
        if (project is None or project.project is None or not current.isValid()
                or not self.ui.prj_parts_all.selectionModel().isSelected(current)):
            logger.debug('Order creation skipped: no selected project row')
            return
        component_id = current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        part_id, data = ElDBDataParts.projectOrderSnapshot(self.factory,
            project.project.id, component_id, project.sectionSelector.currentTypeId)
        quantity = ElDBDataParts.projectOrderQuantity(self.factory, project.project.id, component_id)
        if ElDBDataParts.orderPartInStock(self.factory, part_id):
            title, message = orderStockWarningTexts()
            answer = QMessageBox.warning(self.ui, title, message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                logger.debug('Order creation cancelled at stock warning: component=%s part=%s', component_id, part_id)
                return
            logger.debug('Order creation confirmed despite existing stock: component=%s part=%s', component_id, part_id)
        logger.debug('Opening selected project order: project=%s component=%s part=%s quantity=%s',
                     project.project.id, component_id, part_id, quantity)
        dialog = OrderDialog(self.factory.scheme, self.ui, part_id=part_id, part_data=data,
                             quantity=1 if quantity is None else quantity)
        self.runOrderDialog(dialog)

    def startManualOrder(self):
        """Open order creation from catalog fields on the Orders tab.

        @return [None] Select a new order after successful acceptance.
        """
        logger.debug('Starting manual order creation')
        self.runOrderDialog(ManualOrderDialog(self.factory, self.ui))

    def runOrderDialog(self, dialog):
        """Refresh the Orders tab after either creation dialog saves.

        @param dialog [OrderDialog, ManualOrderDialog] Modal order creation form.
        @return [None] Select the saved order and release the dialog.
        """
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.refreshOrders(dialog.orderId)
                self.ordersChanged.emit()
                self.ui.view.setCurrentWidget(self.ui.orders_tab)
                self.ui.toolBox_3.setCurrentWidget(self.ui.cur_order_tab)
            else:
                logger.debug('Order creation cancelled')
        finally:
            dialog.deleteLater()

    def linkProjectPart(self, project_id, component_id):
        """Choose an active order and refresh coverage after linking a project position.

        @param project_id [int] Owning project. @param component_id [int] Selected position.
        @return [None] Preserve current order and project selections on cancellation.
        """
        logger.debug('Opening order link chooser: project=%s component=%s', project_id, component_id)
        orders = [order for order in self.ordersStore.orders() if order['status'] == ORDER_STATUS_IN_PROGRESS]
        if not orders:
            logger.debug('Order link skipped: no active orders')
            QMessageBox.information(self.ui, linkOrderText(), translate('Orders', 'There are no active orders.'))
            return
        dialog = LinkOrderDialog(self.ui, orders)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                logger.debug('Order link cancelled: project=%s component=%s', project_id, component_id)
                return
            order_id = dialog.ui.orders.currentData()
            covered = self.ordersStore.linkProjectPart(order_id, project_id, component_id)
        except Exception as exc:
            logger.exception('Could not link project position: project=%s component=%s', project_id, component_id)
            QMessageBox.critical(self.ui, linkOrderText(), orderErrorText(str(exc)))
            return
        finally:
            dialog.deleteLater()
        self.refreshOrders(order_id)
        self.ordersChanged.emit()
        logger.debug('Order link displayed: order=%s component=%s covered=%s', order_id, component_id, covered)

    def openOrder(self):
        """Open the selected order page in the globally configured browser.

        @return [None] Report missing configuration or launch errors without changing orders.
        """
        selected = self.selectedOrder
        if not selected:
            logger.debug('Order page opening skipped: no order selected')
            return
        try:
            config = getattr(self.ui, 'config', None)
            path = config.get_value(CONFIG_BROWSER_PATH) if config is not None else None
            if not path or not path.strip():
                raise ValueError('Configure the browser in Setup → Shops')
            params = config.get_value(CONFIG_BROWSER_PARAMS)
            if params is None:
                params = DEFAULT_BROWSER_PARAMS
            url = self.ordersStore.orderUrl(selected['id'])
            program, arguments = browserCommand(path, params, {'url': url, 'order_id': selected['order_number']},
                                                platform=sys.platform)
            logger.info('Opening browser: platform=%s order=%s command=%s arguments=%r url=%s',
                        sys.platform, selected['id'], browserCommandText(program, arguments, platform=sys.platform),
                        arguments, url)
            started, pid = QProcess.startDetached(program, arguments)
            if not started:
                raise RuntimeError('Could not start the browser')
            logger.debug('Order page opened: order=%s pid=%s', selected['id'], pid)
        except Exception as exc:
            logger.exception('Could not open order page: order=%s', selected['id'])
            QMessageBox.critical(self.ui, translate('Orders', 'Cannot open order page'), orderOpenErrorText(str(exc)))

    def orderDisplayValues(self, order):
        """Format public order values using the current interface language and date locale.

        @param order [dict] Persisted order fields, including internal identity metadata.
        @return [tuple[str]] Values in the current-order table's stable column order.
        """
        manager = getattr(self.ui, 'languageManager', None)
        values = dict(order)
        values['status'] = orderStatusText(order['status'])
        values['created_at'] = projectImportDateText(order['created_at'], manager.locale() if manager else None)
        return tuple(str(values[field]) for field in ORDER_TABLE_COLUMNS['cur_order_tbl'])

    def refreshOrders(self, selected_id=None):
        """Populate active/history tables and restore selection by internal identity.

        @param selected_id [int, None] Explicit order; None retains the selected order.
        @return [None] Sort history by raw creation date descending and keep identities hidden.
        """
        if selected_id is None and self.selectedOrder:
            selected_id = self.selectedOrder['id']
        rows = self.ordersStore.orders()
        pairs = ((self.ui.cur_order_tbl, self.ordersModel, False),
                 (self.ui.hist_order_tbl, self.historyModel, True))
        blockers = [QSignalBlocker(view.selectionModel()) for view, model, history in pairs]
        chosen = None
        for view, model, history in pairs:
            view.setSortingEnabled(False)
            model.clear()
            model.setHorizontalHeaderLabels(orderHeaders())
            for order in rows:
                if (order['status'] in ORDER_STATUS_COLORS) != history:
                    continue
                items = []
                for field, value in zip(ORDER_TABLE_COLUMNS['cur_order_tbl'], self.orderDisplayValues(order)):
                    item = QStandardItem(value)
                    if field == 'quantity':
                        item.setData(order['quantity'], Qt.ItemDataRole.DisplayRole)
                    item.setData(order[field], ORDER_SORT_ROLE)
                    if field == 'status' and order['status'] in ORDER_STATUS_COLORS:
                        item.setForeground(QColor(ORDER_STATUS_COLORS[order['status']]))
                    item.setEditable(False)
                    items.append(item)
                items[0].setData(order, Qt.ItemDataRole.UserRole)
                model.appendRow(items)
            view.setSortingEnabled(True)
            if history:
                view.sortByColumn(ORDER_TABLE_COLUMNS['hist_order_tbl'].index('created_at'), Qt.SortOrder.DescendingOrder)
            for row in range(model.rowCount()):
                index = model.index(row, 0)
                if index.data(Qt.ItemDataRole.UserRole)['id'] == selected_id:
                    view.setCurrentIndex(index)
                    chosen = index, history
                    break
        del blockers
        if chosen:
            self.displayOrder(*chosen)
        else:
            self.displayOrder(self.ordersModel.index(-1, -1), False)
        for name in ('cur_order_tbl', 'hist_order_tbl'):
            self.layouts[name].schedule()
        logger.debug('Orders refreshed: active=%s history=%s selected=%s',
                     self.ordersModel.rowCount(), self.historyModel.rowCount(), selected_id)

    def selectOrder(self, current, previous=None):
        """Select an active order. @param current [QModelIndex]; previous [QModelIndex, None]."""
        self.displayOrder(current, False)

    def selectHistoryOrder(self, current, previous=None):
        """Select a historical order. @param current [QModelIndex]; previous [QModelIndex, None]."""
        self.displayOrder(current, True)

    def displayOrder(self, current, history):
        """Show one order while clearing the other table's selection without triggering callbacks.

        @param current [QModelIndex] Selected row, or invalid; history [bool] History table source.
        @return [None] Historical values permit copy editors but never persist edits.
        """
        order = current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        self.selectedOrder = order
        self.historySelected = bool(order and history)
        other = self.ui.cur_order_tbl if history else self.ui.hist_order_tbl
        with QSignalBlocker(other.selectionModel()):
            other.clearSelection()
            other.setCurrentIndex(other.model().index(-1, -1))
        self.ui.view_order_cmd.setEnabled(order is not None)
        self.updateTrackingButton()
        self.ui.order_complete_cmd.setEnabled(bool(order and order['status'] == ORDER_STATUS_IN_PROGRESS))
        self.showOrderedPart(order)
        self.showOrderProjects(order)
        logger.debug('Order selected: id=%s history=%s', order['id'] if order else None, self.historySelected)

    def trackingPlugins(self, *, enabled_only=True):
        """List installed shipment trackers from the active plugin manager.

        @param enabled_only [bool] Only include trackers available for selection.
        @return [list] Installed shipment trackers in registry order.
        """
        manager = getattr(getattr(self.ui, 'projectImports', None), 'manager', None)
        try:
            plugins = manager.list_plugins() if manager is not None else []
        except (PluginError, OSError):
            logger.exception('Could not load shipment tracking plugins')
            return []
        return [plugin for plugin in plugins if plugin.manifest.plugin_type == PLUGIN_TYPE_SHIPMENT_TRACKING
                and (plugin.enabled or not enabled_only)]

    def trackingServiceText(self, order):
        """Show the selected plugin name without exposing the internal ID.

        @param order [dict] Selected order.
        @return [str] Plugin name or an unassigned or unavailable caption.
        """
        plugin_id = order.get('tracking_plugin_id')
        if not plugin_id:
            return orderTrackingTexts()[1]
        return next((plugin.manifest.name for plugin in self.trackingPlugins(enabled_only=False)
                     if plugin.manifest.id == plugin_id), orderTrackingTexts()[3])

    def updateTrackingButton(self):
        """Enable tracking when the selected order has a number and a delivery plugin."""
        order = self.selectedOrder
        self.ui.track_order_cmd.setEnabled(bool(order and order.get('tracking_plugin_id')
                                               and order['tracking_number'].strip()))

    def trackOrder(self):
        """Pass the selected order's tracking number to its selected tracking plugin."""
        order = self.selectedOrder
        if not order or not order.get('tracking_plugin_id') or not order['tracking_number'].strip():
            self.updateTrackingButton()
            logger.debug('Shipment lookup skipped: missing delivery plugin or tracking number')
            return
        plugin_id = order['tracking_plugin_id']
        title, _, unavailable, _ = orderTrackingTexts()
        manager = getattr(getattr(self.ui, 'projectImports', None), 'manager', None)
        try:
            plugin = manager.get(plugin_id, expected_type=PLUGIN_TYPE_SHIPMENT_TRACKING) if manager else None
        except (PluginError, OSError):
            logger.debug('Tracking plugin unavailable: order=%s plugin=%s', order['id'], plugin_id, exc_info=True)
            plugin = None
        if plugin is None:
            QMessageBox.information(self.ui, title, unavailable)
            return
        store = self.ordersStore
        logger.debug('Starting shipment lookup: order=%s plugin=%s cached=%s',
                     order['id'], plugin.manifest.id, bool(order['delivery_id']))
        self.ui.track_order_cmd.setEnabled(False)
        try:
            settings = PluginDataStore(self.factory.scheme).application(plugin.manifest.id)
            browser_path = settings.app_path.strip() if settings else ''
            if plugin_id == MAGNIT_TRACKING_PLUGIN_ID and not browser_path:
                logger.debug('Shipment lookup skipped: browser path empty for plugin=%s', plugin_id)
                QMessageBox.warning(self.ui, title, trackingBrowserPathWarningText())
                return
            logger.debug('Shipment browser configured: plugin=%s custom=%s', plugin.manifest.id, bool(browser_path))
            runner = (PluginRunner(timeout=MAGNIT_TRACKING_RUNNER_TIMEOUT)
                      if plugin_id == MAGNIT_TRACKING_PLUGIN_ID else PluginRunner())
            result = run_import_task(
                self.ui, lambda cancel, emit: runner.track_shipment(
                    plugin, order['tracking_number'], cancel=cancel, on_event=emit,
                    browser_path=browser_path, delivery_id=order['delivery_id'],
                ), tracking=True,
            )
            delivery_id = result.get('delivery_id')
            if delivery_id and delivery_id != order['delivery_id'] and self.ordersStore is store:
                if store.rememberDelivery(order, delivery_id):
                    self.refreshOrders()
            logger.debug('Shipment lookup completed: order=%s found=%s', order['id'], result['found'])
            if delivery_id:
                return
            message = QMessageBox(self.ui)
            message.setWindowTitle(title)
            message.setTextFormat(Qt.TextFormat.PlainText)
            message.setText(result['message'])
            message.exec()
        except ImportCancelled:
            logger.debug('Shipment lookup cancelled: order=%s', order['id'])
        except Exception as exc:
            logger.exception('Shipment lookup failed: order=%s', order['id'])
            message = QMessageBox(self.ui)
            message.setIcon(QMessageBox.Icon.Warning)
            message.setWindowTitle(title)
            message.setTextFormat(Qt.TextFormat.PlainText)
            message.setText(str(exc))
            message.exec()
        finally:
            self.updateTrackingButton()

    def completeOrder(self):
        """Ask whether the active order was delivered or revoked, then commit the chosen outcome.

        @return [None] Dismissing the prompt does nothing; delivery refreshes catalog views.
        """
        order = self.selectedOrder
        if not order or self.historySelected or order['status'] != ORDER_STATUS_IN_PROGRESS:
            logger.debug('Order completion skipped: no active order selected')
            return
        title, question, delivered_text, revoked_text, dismiss_text = orderCompletionTexts()
        prompt = QMessageBox(self.ui)
        prompt.setWindowTitle(title)
        prompt.setText(question)
        delivered = prompt.addButton(delivered_text, QMessageBox.ButtonRole.AcceptRole)
        revoked = prompt.addButton(revoked_text, QMessageBox.ButtonRole.DestructiveRole)
        dismiss = prompt.addButton(dismiss_text, QMessageBox.ButtonRole.RejectRole)
        prompt.setEscapeButton(dismiss)
        prompt.exec()
        choice = prompt.clickedButton()
        if choice not in (delivered, revoked):
            logger.debug('Order completion dismissed: id=%s', order['id'])
            return
        try:
            part_id = self.ordersStore.complete(order['id'], choice is delivered)
        except Exception as exc:
            logger.exception('Order completion failed: id=%s', order['id'])
            QMessageBox.critical(self.ui, title, orderErrorText(str(exc)))
            return
        self.refreshOrders(order['id'])
        self.ordersChanged.emit()
        self.ui.toolBox_3.setCurrentWidget(self.ui.cur_order_tab)
        if part_id is not None:
            self.partReceived.emit(part_id)
            self.catalogSelectionRequested.emit(part_id)
        logger.debug('Order completion handled: id=%s delivered=%s part=%s', order['id'], choice is delivered, part_id)

    def showOrderProjects(self, order):
        """Populate projects served by the selected order, retaining a matching project selection.

        @param order [dict, None] Selected persisted order; None clears both widgets.
        @return [None] Use saved project IDs internally and show only project names.
        """
        selector = self.ui.proj_selector
        selected_id = selector.currentData()
        self.projectSources = self.ordersStore.projectSources(order)
        projects = {source['project_id']: source['project_name'] for source in self.projectSources}
        blocked = selector.blockSignals(True)
        try:
            selector.clear()
            for project_id, name in sorted(projects.items(), key=lambda item: (item[1].casefold(), item[0])):
                selector.addItem(name, project_id)
            index = selector.findData(selected_id)
            selector.setCurrentIndex(index if index >= 0 else (0 if projects else -1))
            selector.setEnabled(bool(projects))
        finally:
            selector.blockSignals(blocked)
        self.selectProject(selector.currentIndex())
        logger.debug('Ordered projects displayed: order=%s projects=%s',
                     order['id'] if order else None, len(projects))

    def selectProject(self, index):
        """Show purchased positions for the project selected in the order panel.

        @param index [int] Combo index; -1 clears the positions.
        @return [None] Display source keys, quantity, project designators and description.
        """
        project_id = self.ui.proj_selector.itemData(index) if index >= 0 else None
        self.projectPartsModel.removeRows(0, self.projectPartsModel.rowCount())
        self.projectPartsModel.setHorizontalHeaderLabels(orderPropertyHeaders())
        for source in self.projectSources:
            if source['project_id'] != project_id:
                continue
            for field, label in zip(ORDER_PROJECT_PART_FIELDS, orderedProjectPartHeaders()):
                name, item = QStandardItem(label), QStandardItem()
                value = source.get(field)
                item.setData(value if field == 'quantity' else str(value or ''), Qt.ItemDataRole.DisplayRole)
                name.setData(field, Qt.ItemDataRole.UserRole)
                name.setEditable(False)
                item.setEditable(False)
                self.projectPartsModel.appendRow([name, item])
        project = ElDBDataProj.projectById(self.factory, project_id)
        self.ui.ord_proj_open_cmd.setEnabled(project is not None and bool(project.source_uri))
        self.layouts['parts_by_project'].schedule()
        logger.debug('Ordered project positions displayed: project=%s rows=%s',
                     project_id, self.projectPartsModel.rowCount())

    def openSelectedProject(self):
        """Launch the order panel's selected project using its plugin application settings.

        @return [None] Keep the Projects tab's selection intact; skip removed or empty projects.
        """
        project_id = self.ui.proj_selector.currentData()
        project = ElDBDataProj.projectById(self.factory, project_id)
        if project is None or not project.source_uri:
            logger.debug('Ordered project launch skipped: project=%s missing source or deleted', project_id)
            self.ui.ord_proj_open_cmd.setEnabled(False)
            return
        logger.debug('Opening ordered project through plugin: project=%s plugin=%s', project.id, project.plugin_id)
        self.ui.projWindow.openProject(project)

    def showOrderedPart(self, order):
        """Display the section, order quantity, tracking number and visible catalog properties.

        @param order [dict, None] Selected order; None clears details.
        @return [None] Use order-specific values; hide catalog fields marked hidden and emphasize keys.
        """
        self.orderedPartModel.removeRows(0, self.orderedPartModel.rowCount())
        self.orderedPartModel.setHorizontalHeaderLabels(orderPropertyHeaders())
        self.selectedPartData = self.ordersStore.partData(self.factory, order) if order else {}
        if order:
            data = self.selectedPartData
            type_id = data.get('type_id')
            section = ElDBDataParts.sectionPaths(self.factory).get(type_id, '')
            fields = [(None, 'type_id', orderSectionText(), section),
                      (None, 'order_quantity', orderQuantityText(), order['quantity']),
                      (None, 'tracking_plugin_id', orderDeliveryServiceText(),
                       self.trackingServiceText(order)),
                      (None, 'tracking_number', orderTrackingNumberText(), order['tracking_number']),
                      (None, 'delivery_id', orderDeliveryIdText(), order['delivery_id']),
                      (None, 'order_description', orderDescriptionText(detail=True), order['description'])]
            if type_id is not None:
                fields.extend((header, header['field_name'], defaultHeaderText(header, header['field_name']),
                               data.get(header['field_name']))
                              for header in ElDBDataParts.visibleHeaders(self.factory, type_id)
                              if header['field_name'] != 'quantity')
            self.partDelegate.defaultIcons.reload()
            for header, field, label, value in fields:
                name = QStandardItem(label)
                name.setData((header, field), Qt.ItemDataRole.UserRole)
                name.setEditable(self.historySelected)
                font = name.font()
                font.setBold(bool(header and header['is_key']))
                name.setFont(font)
                item = QStandardItem()
                item.setData(value if field == 'order_quantity' else ('' if value is None else str(value)),
                             Qt.ItemDataRole.DisplayRole)
                item.setEditable(True)
                if field == 'icon':
                    item.setData(dict(data, _order_id=order['id']), Qt.ItemDataRole.UserRole)
                self.orderedPartModel.appendRow([name, item])
        self.layouts['ordered_detail_tbl'].schedule()
        logger.debug('Ordered part snapshot displayed: order=%s fields=%s',
                     order['id'] if order else None, self.orderedPartModel.rowCount())

    def savePartField(self, index, value):
        """Validate and persist a value edited in the selected order's detail panel.

        @param index [QModelIndex] Editable value cell; value [object] New editor value.
        @return [bool] True after commit and refresh; False leaves the previous snapshot intact.
        """
        metadata = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        order = self.selectedOrder
        if self.historySelected or not order or not metadata:
            logger.debug('Order part edit skipped: no selected order or field')
            return False
        header, field = metadata
        try:
            self.ordersStore.updatePartField(order['id'], field, value)
        except (ValueError, TypeError, OverflowError) as exc:
            logger.debug('Rejected order part edit: order=%s field=%s value=%r', order['id'], field, value, exc_info=True)
            return False
        except Exception as exc:
            logger.exception('Could not save ordered part field: order=%s field=%s', order['id'], field)
            QMessageBox.critical(self.ui, translate('Orders', 'Cannot save part'), orderErrorText(str(exc)))
            return False
        self.refreshOrders(order['id'])
        if field == 'order_quantity':
            self.ordersChanged.emit()
        return True

    def retranslatePartProperties(self):
        """Translate cached property captions without reopening the database.

        @return [None] Preserve the selected part, icon and any pending drag identity.
        """
        self.orderedPartModel.setHorizontalHeaderLabels(orderPropertyHeaders())
        for row in range(self.orderedPartModel.rowCount()):
            item = self.orderedPartModel.item(row, 0)
            header, field = item.data(Qt.ItemDataRole.UserRole)
            item.setText(orderSectionText() if field == 'type_id' else
                         orderQuantityText() if field == 'order_quantity' else
                         orderTrackingNumberText() if field == 'tracking_number' else
                         orderDeliveryServiceText() if field == 'tracking_plugin_id' else
                         orderDeliveryIdText() if field == 'delivery_id' else
                         orderDescriptionText(detail=True) if field == 'order_description' else
                         defaultHeaderText(header, field))
            if field == 'tracking_plugin_id':
                self.orderedPartModel.item(row, 1).setData(
                    self.trackingServiceText(self.selectedOrder), Qt.ItemDataRole.DisplayRole)

    def setDroppedPartIcon(self, index, image):
        """Save an external image for the original order/part represented by the icon cell.

        @param index [QModelIndex] Persistent icon value cell; image [QImage] Owned decoded image.
        @return [bool] Ignore text cells and removed selections; roll back new files if persistence fails.
        """
        data = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        if self.historySelected or not data or index.column() != 1 or index.model() is not self.orderedPartModel:
            logger.debug('Ordered part icon drop skipped: invalid target')
            return False
        filename = ElCommon.saveIcon(image, self.factory.getIconsDir(), str(data.get('part_num') or 'order'))
        try:
            self.ordersStore.setPartIcon(data['_order_id'], filename)
        except Exception:
            Path(self.factory.getIconsDir(), filename).unlink(missing_ok=True)
            logger.exception('Could not persist ordered part icon: order=%s', data['_order_id'])
            raise
        self.refreshOrders(data['_order_id'])
        logger.debug('Ordered part icon saved: order=%s path=%s', data['_order_id'], filename)
        return True

    def partIconError(self, message):
        """Report image decoding or saving failures through the translated icon error text.

        @param message [str] Diagnostic from the shared image-drop delegate.
        @return [None] Preserve the previous persisted icon.
        """
        QMessageBox.critical(self.ui, translate('Orders', 'Cannot save part icon'), iconDropErrorText(message))
