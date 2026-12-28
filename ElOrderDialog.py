"""Create a shop order with an external order number."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QHeaderView, QLabel, QLineEdit, QMessageBox

import ElCommon
from ElCommonUI import SiUnitComboBox
from ElData import ElDBDataParts
from ElData.ElDBDataOrders import OrdersDataStore
from ElData.ElDBDataUnits import UnitsDataStore
from ElOrderWnd import Ui_Dialog as Ui_OrderWnd
from ElTranslations import TranslatedDialogMixin, translate
from ElWindowTexts import linkOrderText, orderDialogTexts, orderErrorText, projectOrderMinimumTexts
from ElConstants import ORDER_QUANTITY_MAX, ORDER_STATUS_IN_PROGRESS

logger = ElCommon.setLogger(__name__)


class OrderDialog(TranslatedDialogMixin, QDialog):
    """Create an order or attach a project position using the shared Designer form.

    @attr store [OrdersDataStore] Order persistence facade.
    @attr ui [Ui_OrderWnd] New and existing order controls.
    @attr projectPosition [tuple[int, int], None] Owning project and position IDs.
    @attr orderId [int, None] Persisted order selected after acceptance.
    @attr partId [int, None] Catalog identity for the captured purchase.
    @attr partData [dict] Purchase snapshot for a new project order.
    @attr minimumProjectQuantity [int, None] Minimum for a new project order.
    @attr requiredFields [set[str]] Required catalog keys for manual entry.
    @attr editors [dict[str, QWidget]] Manual catalog value inputs.
    @attr existingOrdersModel [QStandardItemModel] Existing orders with hidden database IDs.
    """

    def __init__(self, database, parent=None, *, part_id=None, part_data=None, quantity=1,
                 project_position=None, existing=False, factory=None):
        """Set up the shared form and initialize the appropriate order inputs.

        @param database [DBScheme, sqlite3.Connection] Active database.
        @param parent [QWidget, None] Dialog owner.
        @param part_id [int, None] Catalog link for a captured purchase.
        @param part_data [dict, None] Captured purchase and its project sources.
        @param quantity [int] Initial quantity in 0..ORDER_QUANTITY_MAX and minimum for a project order.
        @param project_position [tuple[int, int], None] Project and component IDs for linking.
        @param existing [bool] Initially select existing order mode for a project position.
        @param factory [DBFactory, None] Catalog factory for manual order entry.
        """
        super().__init__(parent)
        self.factory = factory
        self.store = OrdersDataStore(database)
        self.units = UnitsDataStore(database) if factory is not None else None
        self.partId = part_id
        self.partData = dict(part_data or {})
        self.projectPosition = project_position
        self.minimumProjectQuantity = max(1, quantity) if project_position is not None else None
        self.headers = []
        self.requiredFields = set()
        self.labels = {}
        self.editors = {}
        self.orderId = None
        self.ui = ui = Ui_OrderWnd()
        ui.setupUi(self)
        self.existingOrdersModel = QStandardItemModel(0, 2, self)
        ui.exist_order_tbl.setModel(self.existingOrdersModel)
        ui.order_mode_frm.setVisible(project_position is not None)
        ui.quantityLabel.setVisible(factory is None)
        ui.quantity.setVisible(factory is None)
        ui.quantity.setRange(0, ORDER_QUANTITY_MAX)
        ui.quantity.setValue(quantity)
        ui.label.setVisible(factory is not None)
        ui.part_type.setVisible(factory is not None)
        ui.l1.hide()
        ui.p1.hide()
        for market in self.store.markets():
            ui.shop_name.addItem(market[1], market[0])
        ui.shop_name.currentIndexChanged.connect(self.updateAcceptState)
        ui.quantity.valueChanged.connect(self.updateAcceptState)
        if factory is not None:
            for type_id, path in sorted(ElDBDataParts.sectionPaths(factory).items(),
                                        key=lambda item: item[1].casefold()):
                ui.part_type.addItem(path, type_id)
            ui.part_type.currentIndexChanged.connect(self.loadSection)
            ui.order_id.textChanged.connect(self.updateAcceptState)
            ui.p1.textChanged.connect(self.updateAcceptState)
            self.loadSection()
        if project_position is not None:
            self.loadExistingOrders()
            (ui.exist_order_radio if existing else ui.new_order_radio).setChecked(True)
        ui.exist_order_radio.toggled.connect(self.updateMode)
        ui.exist_order_tbl.selectionModel().selectionChanged.connect(self.updateAcceptState)
        self.updateMode()
        self.retranslate()
        if not existing:
            ui.order_id.setFocus()
        logger.debug('Order dialog opened: project_position=%s existing=%s manual=%s shops=%s quantity=%s',
                     project_position, existing, factory is not None, ui.shop_name.count(), quantity)

    def loadExistingOrders(self):
        """List orders with their internal IDs and disable closed rows.

        @return [None] Clear the selection and require an explicit choice.
        """
        table = self.ui.exist_order_tbl
        orders = self.store.orders()
        self.existingOrdersModel.setRowCount(0)
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        table.verticalHeader().hide()
        for order in orders:
            number = QStandardItem(order['order_number'])
            description = QStandardItem(order['description'])
            number.setData(order['id'], Qt.ItemDataRole.UserRole)
            if order['status'] != ORDER_STATUS_IN_PROGRESS:
                number.setFlags(Qt.ItemFlag.NoItemFlags)
                description.setFlags(Qt.ItemFlag.NoItemFlags)
            self.existingOrdersModel.appendRow([number, description])
        table.clearSelection()
        logger.debug('Orders listed for project linkage: count=%s', len(orders))

    def selectedOrderId(self):
        """Read the selected active order's internal ID.

        @return [int, None] Eligible selection, if any.
        """
        rows = self.ui.exist_order_tbl.selectionModel().selectedRows()
        if not rows or not rows[0].flags() & Qt.ItemFlag.ItemIsEnabled:
            return None
        return rows[0].data(Qt.ItemDataRole.UserRole)

    def updateMode(self):
        """Show the frame for the selected mode and refresh validation.

        @return [None] Preserve current inputs and order selection.
        """
        existing = self.ui.exist_order_radio.isChecked()
        self.ui.new_order_frm.setVisible(not existing)
        self.ui.exist_order_frm.setVisible(existing)
        self.updateAcceptState()
        logger.debug('Order dialog mode set: existing=%s', existing)

    def loadSection(self):
        """Replace key fields and optional SI inputs using the newly selected section.

        @return [None] Rebuild key rows before the shop and order number.
        """
        ui = self.ui
        previous = self.keyValues()
        for widget in (*self.labels.values(), *self.editors.values()):
            if widget not in (ui.l1, ui.p1):
                ui.keyLayout.removeWidget(widget)
                widget.hide()
                widget.deleteLater()
        self.labels.clear()
        self.editors.clear()
        ui.keyLayout.removeWidget(ui.p1)
        ui.p1.clear()
        ui.p1.hide()
        type_id = ui.part_type.currentData()
        self.headers = (ElDBDataParts.keyHeaders(self.factory.getTypeByID(type_id))
                        if type_id is not None else [])
        self.requiredFields = {header['field_name'] for header in self.headers}
        base, units = self.units.sectionUnits(type_id) if type_id is not None else (None, [])
        if units:
            self.headers.extend(header for header in ElDBDataParts.visibleHeaders(self.factory, type_id)
                                if header['auto_si'] and header['field_name'] not in self.requiredFields
                                and header['field_name'] != 'reduced_val_units')
        ui.l1.setVisible(bool(self.headers))
        aliases = self.units.aliases() if units else {}
        for row, header in enumerate(self.headers):
            field = header['field_name']
            label = ui.l1 if row == 0 else QLabel(self)
            if header['auto_si'] and units:
                editor = SiUnitComboBox(self, [base] if field == 'reduced_val_units' else units, aliases)
                marker = self.units.displayMarker(previous.get(field), editor.translations, 'en')
                editor.selectValue(marker if marker and editor.findData(marker) >= 0 else base[3])
                editor.currentIndexChanged.connect(self.updateAcceptState)
            elif row == 0:
                editor = ui.p1
                editor.show()
            else:
                editor = QLineEdit(self)
                editor.textChanged.connect(self.updateAcceptState)
            if row:
                ui.keyLayout.addWidget(label, row, 0)
            ui.keyLayout.addWidget(editor, row, 1)
            label.setBuddy(editor)
            self.labels[field] = label
            self.editors[field] = editor
        self.retranslate()
        self.updateAcceptState()
        self.adjustSize()
        logger.debug('Manual order section loaded: type_id=%s keys=%s si_units=%s',
                     type_id, list(self.editors), len(units))

    def keyValues(self):
        """Read typed or selected values indexed by catalog field.

        @return [dict[str, str]] Trimmed values and canonical SI markers.
        """
        return {field: (editor.currentData() if isinstance(editor, SiUnitComboBox) else editor.text()).strip()
                for field, editor in self.editors.items()}

    def updateAcceptState(self):
        """Enable OK when the current mode has the required inputs.

        @return [None] Refresh the accept button as inputs change.
        """
        ui = self.ui
        if ui.exist_order_radio.isChecked():
            valid = self.selectedOrderId() is not None
        elif self.factory is not None:
            values = self.keyValues()
            valid = (bool(self.requiredFields) and all(values.get(field) for field in self.requiredFields) and
                     ui.shop_name.currentData() is not None and bool(ui.order_id.text().strip()))
        else:
            valid = ui.shop_name.count() > 0 and (self.minimumProjectQuantity is not None or ui.quantity.value() > 0)
        ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid)

    def retranslate(self):
        """Refresh labels without replacing input widgets.

        @return [None] Apply the active language to the form.
        """
        orderDialogTexts(self)

    def accept(self):
        """Persist the selected operation and close after the transaction succeeds.

        @return [None] Keep the form open on validation or persistence errors.
        """
        ui = self.ui
        if self.orderId is not None or not ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok).isEnabled():
            logger.debug('Order acceptance skipped: incomplete form or already saved')
            return
        existing = ui.exist_order_radio.isChecked()
        if not existing and self.minimumProjectQuantity is not None and ui.quantity.value() < self.minimumProjectQuantity:
            logger.debug('Project order blocked below minimum: position=%s quantity=%s minimum=%s',
                         self.projectPosition, ui.quantity.value(), self.minimumProjectQuantity)
            QMessageBox.warning(self, *projectOrderMinimumTexts(self.minimumProjectQuantity))
            ui.quantity.setFocus()
            return
        try:
            if existing:
                order_id = self.selectedOrderId()
                covered = self.store.linkProjectPart(order_id, *self.projectPosition)
                self.orderId = order_id
                logger.debug('Project position linked: order=%s position=%s covered=%s',
                             order_id, self.projectPosition, covered)
            elif self.factory is not None:
                self.orderId = self.createManualOrder()
            else:
                self.orderId = self.store.create(ui.shop_name.currentData(), ui.order_id.text(),
                                                 self.partId, self.partData, ui.quantity.value(),
                                                 description=ui.description.text())
        except Exception as exc:
            logger.exception('Could not save order dialog: existing=%s project=%s', existing, self.projectPosition)
            title = linkOrderText() if existing else translate('Orders', 'Cannot create order')
            QMessageBox.critical(self, title, orderErrorText(str(exc)))
            return
        if self.orderId is not None:
            logger.debug('Order dialog saved: id=%s', self.orderId)
            super().accept()

    def createManualOrder(self):
        """Validate typed catalog values and create a manual order.

        @return [int, None] New order ID, or None after an invalid field value.
        """
        ui = self.ui
        type_id = ui.part_type.currentData()
        values = {'type_id': type_id}
        for field, text in self.keyValues().items():
            if not text and field not in self.requiredFields:
                continue
            try:
                values[field] = ElDBDataParts.catalogFieldValue(field, text)
            except ValueError:
                logger.debug('Manual order invalid value: type_id=%s field=%s', type_id, field, exc_info=True)
                title = translate('Orders', 'Cannot create order')
                message = translate('PartsDB', 'Incorrect value type for column {}')
                QMessageBox.warning(self, title, message.format(self.labels[field].text()))
                self.editors[field].setFocus()
                return
        return self.store.create(ui.shop_name.currentData(), ui.order_id.text(),
                                 part_data=self.units.normalizePart(values), description=ui.description.text())

    def reject(self):
        """Discard the pending order operation.

        @return [None] Close the form without saving.
        """
        logger.debug('Order dialog cancelled: project_position=%s', self.projectPosition)
        super().reject()


class ManualOrderDialog(OrderDialog):
    """Open the shared order form with editable catalog keys for the Orders tab."""

    def __init__(self, factory, parent=None):
        """Initialize the new-order form for manual catalog entry.

        @param factory [DBFactory] Active catalog factory.
        @param parent [QWidget, None] Dialog owner.
        """
        super().__init__(factory.scheme, parent, factory=factory)
