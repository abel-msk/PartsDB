import sys

from ElData.ElDBDataOrders import OrdersDataStore
from PyQt6.QtGui import QStandardItem, QStandardItemModel, QRegularExpressionValidator
from PyQt6.QtWidgets import QAbstractItemView, QMessageBox, QStyledItemDelegate, QComboBox, QLineEdit, QDialog, QBoxLayout, QSizePolicy
from PyQt6.QtCore import QObject, Qt, pyqtSignal, QRegularExpression, QProcess, QEvent

from ElWindowTexts import (purchaseWindowTexts, purchaseHeaders, purchaseProjectHeaders,
                           purchasePropertyHeaders, purchaseSectionText, purchaseSaveErrorText,
                           orderHeaders, orderDetailLabels, orderStatusText, projectImportDateText, orderOpenErrorText)
import ElCommon
from ElOrderDialog import OrderDialog
from ElConstants import (CATALOG_READONLY_FIELDS, MATCHING_NUMBER_PATTERN,
                         PURCHASE_TABLE_COLUMNS, ORDER_DETAIL_FIELDS)
from ElConstants import CONFIG_BROWSER_PATH, CONFIG_BROWSER_PARAMS, DEFAULT_BROWSER_PARAMS, ORDER_TABLE_COLUMNS
from ElBrowserLaunch import browserCommand, browserCommandText
from ElTranslations import translate, defaultHeaderText
from ElTableLayout import SimpleTableLayout

logger = ElCommon.setLogger(__name__)


class OrderProcessing(QObject):
    """Manage order models, selection, browser actions and table layouts for the purchase page.

    @attr factory [DBFactory] Active catalog connection.
    @attr ui [MainWindow] Owner supplying order widgets.
    @attr ordersStore [OrdersDataStore] Order persistence facade.
    @attr ordersModel [QStandardItemModel] Current order rows with hidden identities.
    @attr orderDetailsModel [QStandardItemModel] Selected order's visible properties.
    @attr layouts [dict[str, SimpleTableLayout]] Table sizing and saved width settings.
    """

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
        self.ordersModel = QStandardItemModel(0, 2, self)
        self.orderDetailsModel = QStandardItemModel(0, 2, self)
        for view, model in ((window.cur_order_tbl, self.ordersModel),
                            (window.order_detail_tbl, self.orderDetailsModel)):
            view.setModel(model)
            view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            view.verticalHeader().hide()
        window.cur_order_tbl.setSortingEnabled(True)
        window.cur_order_tbl.selectionModel().currentChanged.connect(self.selectOrder)

        self.layouts = {
            name: SimpleTableLayout(getattr(window, name), factory, name, fields, scale_columns=True)
            for name, fields in ORDER_TABLE_COLUMNS.items()
        }
        window.horizontalLayout_7.itemAt(0).spacerItem().changeSize(
            0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        window.frame_6.installEventFilter(self)
        self.updateOrderButtonsLayout()
        logger.debug('Order table layouts initialized: tables=%s', list(self.layouts))

    def updateOrderButtonsLayout(self):
        """Stack order commands when a horizontal row would prevent panel shrinking.

        @return [None] Keep buttons accessible and restore the row when enough width is available.
        """
        layout = self.ui.horizontalLayout_7
        margins = layout.contentsMargins()
        outer = self.ui.verticalLayout_4.contentsMargins()
        buttons = [layout.itemAt(index).widget() for index in range(layout.count())
                   if layout.itemAt(index).widget() is not None]
        required = (sum(button.minimumSizeHint().width() for button in buttons)
                    + max(0, layout.spacing()) * (layout.count() - 1)
                    + margins.left() + margins.right() + outer.left() + outer.right()
                    + self.ui.frame_6.frameWidth() * 2)
        narrow = self.ui.frame_6.width() < required
        direction = QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight
        if layout.direction() != direction:
            layout.setDirection(direction)
            logger.debug('Order commands rearranged: panel_width=%s row_width=%s stacked=%s',
                         self.ui.frame_6.width(), required, narrow)

    def eventFilter(self, watched, event):
        """Reflow order buttons after panel geometry or translated label sizes change.

        @param watched [QObject] Event source; only the order panel is handled.
        @param event [QEvent] Resize, Show or LayoutRequest triggers geometry adjustment.
        @return [bool] Preserve Qt's normal event handling.
        """
        window = getattr(self, 'ui', None)
        if (window is not None and watched is getattr(window, 'frame_6', None)
                and event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest)):
            self.updateOrderButtonsLayout()
        return super().eventFilter(watched, event)

    def retranslate(self):
        """Translate headers and selected order details without changing persisted data.

        @return [None] Refresh the current-language table labels.
        """
        self.ordersModel.setHorizontalHeaderLabels(orderHeaders())
        self.orderDetailsModel.setHorizontalHeaderLabels(purchasePropertyHeaders())
        self.selectOrder(self.ui.cur_order_tbl.currentIndex())

    def refreshOrders(self, selected_id=None):
        """Populate current orders while restoring the selected internal identity.

        @param selected_id [int, None] Newly created order; None preserves the current selection.
        @return [None] Update visible shop names and order numbers only.
        """
        view = self.ui.cur_order_tbl
        selected = view.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if selected_id is None and selected:
            selected_id = selected['id']
        rows = self.ordersStore.orders()
        view.setSortingEnabled(False)
        self.ordersModel.clear()
        self.ordersModel.setHorizontalHeaderLabels(orderHeaders())
        for order in rows:
            items = [QStandardItem(order[field]) for field in ('market_name', 'order_number')]
            for item in items:
                item.setEditable(False)
            items[0].setData(order, Qt.ItemDataRole.UserRole)
            self.ordersModel.appendRow(items)
        view.setSortingEnabled(True)
        for row in range(self.ordersModel.rowCount()):
            index = self.ordersModel.index(row, 0)
            if index.data(Qt.ItemDataRole.UserRole)['id'] == selected_id:
                view.setCurrentIndex(index)
                break
        self.selectOrder(view.currentIndex())
        self.purchaseLayouts['cur_order_tbl'].schedule()
        logger.debug('Current orders refreshed: count=%s selected=%s', len(rows), selected_id)

    def startOrder(self):
        """Open order creation and select the new persisted order after acceptance.

        @return [None] Leave current orders unchanged when creation is cancelled.
        """
        logger.debug('Starting order creation')
        dialog = OrderDialog(self.factory.scheme, self.ui)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.refreshOrders(dialog.orderId)
                self.ui.toolBox_2.setCurrentWidget(self.ui.cur_order_tab_2)
            else:
                logger.debug('Order creation cancelled from purchases')
        finally:
            dialog.deleteLater()

    def openOrder(self):
        """Open the selected order page in the globally configured browser.

        @return [None] Report missing configuration or launch errors without changing orders.
        """
        selected = self.ui.cur_order_tbl.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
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

    def refreshOrders(self, selected_id=None):
        """Populate current orders while restoring the selected internal identity.

        @param selected_id [int, None] Newly created order; None preserves the current selection.
        @return [None] Update visible shop names and order numbers only.
        """
        view = self.ui.cur_order_tbl
        selected = view.currentIndex().siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if selected_id is None and selected:
            selected_id = selected['id']
        rows = self.ordersStore.orders()
        view.setSortingEnabled(False)
        self.ordersModel.clear()
        self.ordersModel.setHorizontalHeaderLabels(orderHeaders())
        for order in rows:
            items = [QStandardItem(order[field]) for field in ('market_name', 'order_number')]
            for item in items:
                item.setEditable(False)
            items[0].setData(order, Qt.ItemDataRole.UserRole)
            self.ordersModel.appendRow(items)
        view.setSortingEnabled(True)
        for row in range(self.ordersModel.rowCount()):
            index = self.ordersModel.index(row, 0)
            if index.data(Qt.ItemDataRole.UserRole)['id'] == selected_id:
                view.setCurrentIndex(index)
                break
        self.selectOrder(view.currentIndex())
        self.layouts['cur_order_tbl'].schedule()
        logger.debug('Current orders refreshed: count=%s selected=%s', len(rows), selected_id)

    def selectOrder(self, current, previous=None):
        """Display selected order fields with shop names replacing internal references.

        @param current [QModelIndex] Any cell in the selected order row, or invalid.
        @param previous [QModelIndex, None] Previous Qt selection; unused.
        @return [None] Clear stale details and expose no internal IDs.
        """
        self.orderDetailsModel.removeRows(0, self.orderDetailsModel.rowCount())
        self.orderDetailsModel.setHorizontalHeaderLabels(purchasePropertyHeaders())
        order = current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        labels = orderDetailLabels()
        for field in ORDER_DETAIL_FIELDS if order else ():
            value = order[field]
            if field == 'status':
                value = orderStatusText(value)
            elif field == 'created_at':
                manager = getattr(self.ui, 'languageManager', None)
                value = projectImportDateText(value, manager.locale() if manager else None)
            items = [QStandardItem(labels[field]), QStandardItem(str(value))]
            for item in items:
                item.setEditable(False)
            self.orderDetailsModel.appendRow(items)
        if hasattr(self, 'purchaseLayouts'):
            self.purchaseLayouts['order_detail_tbl'].schedule()
        self.ui.order_open_cmd.setEnabled(order is not None)
        logger.debug('Order details selected: id=%s', order['id'] if order else None)
