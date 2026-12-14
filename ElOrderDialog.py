"""Create a shop order with an external order number."""
from types import SimpleNamespace

from PyQt6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QSpinBox

import ElCommon
from ElCommonUI import SiUnitComboBox
from ElData import ElDBDataParts
from ElData.ElDBDataOrders import OrdersDataStore
from ElData.ElDBDataUnits import UnitsDataStore
from ElOrderWnd import Ui_Dialog as Ui_OrderWnd
from ElTranslations import TranslatedDialogMixin, translate
from ElWindowTexts import linkOrderDialogTexts, manualOrderDialogTexts, orderDialogTexts, orderErrorText
from ElConstants import ORDER_QUANTITY_MAX

logger = ElCommon.setLogger(__name__)


class OrderDialog(TranslatedDialogMixin, QDialog):
    """Collect a shop and order number, persisting only on successful acceptance.

    @attr store [OrdersDataStore] Borrowed order persistence facade.
    @attr ui [SimpleNamespace] Handwritten form widgets.
    @attr orderId [int, None] Created order ID after acceptance.
    @attr partId [int, None] Captured catalog identity.
    @attr partData [dict] Selected purchase properties captured before opening the modal dialog.
    """

    def __init__(self, database, parent=None, *, part_id=None, part_data=None, quantity=1):
        """Load available shops and build the shop, number and quantity form.

        @param database [DBScheme, sqlite3.Connection] Connected active database.
        @param parent [QWidget, None] Optional dialog owner.
        @param part_id [int, None] Catalog link; part_data [dict, None] Captured selected purchase.
        @param quantity [int] Initial calculated quantity, 0..ORDER_QUANTITY_MAX; 0 requires editing before save.
        @return [None] Disable creation when the shop directory is empty.
        """
        super().__init__(parent)
        self.store = OrdersDataStore(database)
        self.orderId = None
        self.partId = part_id
        self.partData = dict(part_data or {})
        self.ui = SimpleNamespace(market=QComboBox(self), number=QLineEdit(self), quantity=QSpinBox(self),
                                  quantityLabel=QLabel(self), description=QLineEdit(self),
                                  descriptionLabel=QLabel(self),
                                  marketLabel=QLabel(self), numberLabel=QLabel(self),
                                  hint=QLabel(self), buttons=QDialogButtonBox(
                                      QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self))
        layout = QFormLayout(self)
        layout.addRow(self.ui.marketLabel, self.ui.market)
        layout.addRow(self.ui.numberLabel, self.ui.number)
        self.ui.quantity.setRange(0, ORDER_QUANTITY_MAX)
        self.ui.quantity.setValue(quantity)
        layout.addRow(self.ui.quantityLabel, self.ui.quantity)
        layout.addRow(self.ui.descriptionLabel, self.ui.description)
        self.ui.hint.setWordWrap(True)
        layout.addRow(self.ui.hint)
        layout.addRow(self.ui.buttons)
        markets = self.store.markets()
        for market in markets:
            self.ui.market.addItem(market[1], market[0])
        self.ui.hint.setVisible(not markets)
        self.ui.quantity.valueChanged.connect(self.updateAcceptState)
        self.updateAcceptState()
        self.ui.buttons.accepted.connect(self.accept)
        self.ui.buttons.rejected.connect(self.reject)
        self.retranslate()
        self.ui.number.setFocus()
        logger.debug('Order dialog opened: shops=%s part=%s quantity=%s',
                     len(markets), part_id, self.ui.quantity.value())

    def updateAcceptState(self):
        """Enable saving only with an available shop and positive order quantity.

        @return [None] Keep a calculated zero visible until the user chooses a positive quantity.
        """
        self.ui.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            self.ui.market.count() > 0 and self.ui.quantity.value() > 0)

    def retranslate(self):
        """Apply active language labels without changing the selected shop or number.

        @return [None] Refresh form captions.
        """
        orderDialogTexts(self)

    def accept(self):
        """Create an order before closing; preserve input when saving fails.

        @return [None] Accept only after the database transaction commits.
        """
        if self.orderId is not None:
            logger.debug('Duplicate order acceptance skipped: id=%s', self.orderId)
            return
        try:
            self.orderId = self.store.create(self.ui.market.currentData(), self.ui.number.text(),
                                             self.partId, self.partData, self.ui.quantity.value(),
                                             description=self.ui.description.text())
        except Exception as exc:
            logger.exception('Cannot create order from dialog')
            QMessageBox.critical(self, translate('Orders', 'Cannot create order'), orderErrorText(str(exc)))
            return
        logger.debug('Order dialog saved: id=%s', self.orderId)
        super().accept()

    def reject(self):
        """Close without creating an order.

        @return [None] Discard the pending shop selection and order number.
        """
        logger.debug('Order dialog cancelled')
        super().reject()


class ManualOrderDialog(TranslatedDialogMixin, QDialog):
    """Create an order from catalog keys entered directly in the Designer form.

    @attr factory [DBFactory] Active catalog used to resolve sections and headers.
    @attr store [OrdersDataStore] Order persistence facade.
    @attr units [UnitsDataStore] Section-specific unit reference data.
    @attr ui [Ui_OrderWnd] Generated manual order form.
    @attr headers [list[Header]] Current section's key fields and optional SI fields.
    @attr requiredFields [set[str]] Key fields required to save the order.
    @attr labels [dict[str, QLabel]] Captions by field name.
    @attr editors [dict[str, QLineEdit, SiUnitComboBox]] Pending values by field name.
    @attr orderId [int, None] Order created upon acceptance.
    """

    def __init__(self, factory, parent=None):
        """Load catalog section paths and shops, then initialize the selected section.

        @param factory [DBFactory] Connected catalog factory.
        @param parent [QWidget, None] Dialog owner.
        @return [None] Connect the form without creating an order.
        """
        super().__init__(parent)
        self.factory = factory
        self.store = OrdersDataStore(factory.scheme)
        self.units = UnitsDataStore(factory.scheme)
        self.headers = []
        self.requiredFields = set()
        self.labels = {}
        self.editors = {}
        self.orderId = None
        self.ui = Ui_OrderWnd()
        self.ui.setupUi(self)
        for type_id, path in sorted(ElDBDataParts.sectionPaths(factory).items(),
                                    key=lambda item: item[1].casefold()):
            self.ui.part_type.addItem(path, type_id)
        for market in self.store.markets():
            self.ui.shop_name.addItem(market[1], market[0])
        self.ui.part_type.currentIndexChanged.connect(self.loadSection)
        self.ui.shop_name.currentIndexChanged.connect(self.updateAcceptState)
        self.ui.order_id.textChanged.connect(self.updateAcceptState)
        self.ui.p1.textChanged.connect(self.updateAcceptState)
        self.loadSection()
        logger.debug('Manual order opened: sections=%s shops=%s',
                     self.ui.part_type.count(), self.ui.shop_name.count())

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
        """Enable OK when the selected section, key fields, shop and order number are ready.

        @return [None] Refresh the accept button as inputs change.
        """
        ui = self.ui
        values = self.keyValues()
        valid = (bool(self.requiredFields) and all(values.get(field) for field in self.requiredFields) and
                 ui.shop_name.currentData() is not None and bool(ui.order_id.text().strip()))
        ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok).setEnabled(valid)

    def retranslate(self):
        """Refresh labels without replacing input widgets.

        @return [None] Apply the active language to the form.
        """
        manualOrderDialogTexts(self)

    def accept(self):
        """Validate catalog key values and save a manual order with its part snapshot.

        @return [None] Close after successful persistence, or preserve inputs on error.
        """
        ui = self.ui
        if self.orderId is not None or not ui.buttonBox.button(QDialogButtonBox.StandardButton.Ok).isEnabled():
            logger.debug('Manual order acceptance skipped: incomplete form or already saved')
            return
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
        try:
            self.orderId = self.store.create(ui.shop_name.currentData(), ui.order_id.text(),
                                             part_data=self.units.normalizePart(values),
                                             description=ui.description.text())
        except Exception as exc:
            logger.exception('Cannot create manual order: type_id=%s', type_id)
            QMessageBox.critical(self, translate('Orders', 'Cannot create order'), orderErrorText(str(exc)))
            return
        logger.debug('Manual order saved: id=%s type_id=%s', self.orderId, type_id)
        super().accept()

    def reject(self):
        """Discard the pending manual order.

        @return [None] Close the form without saving.
        """
        logger.debug('Manual order cancelled')
        super().reject()


class LinkOrderDialog(TranslatedDialogMixin, QDialog):
    """Choose one existing active order using its public details.

    @attr ui [SimpleNamespace] Order selector, label and dialog buttons.
    """

    def __init__(self, parent, orders):
        """Create a selector with hidden order IDs.

        @param parent [QWidget] Dialog owner.
        @param orders [list[dict]] Active orders available for linkage.
        @return [None] Prepare choices without saving.
        """
        super().__init__(parent)
        self.ui = SimpleNamespace(orders=QComboBox(self), label=QLabel(self),
                                  buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                                                           QDialogButtonBox.StandardButton.Cancel, self))
        layout = QFormLayout(self)
        layout.addRow(self.ui.label, self.ui.orders)
        layout.addRow(self.ui.buttons)
        for order in orders:
            parts = (order['order_number'], order['market_name'], order['description'], str(order['quantity']))
            self.ui.orders.addItem(' · '.join(filter(None, parts)), order['id'])
        self.ui.buttons.accepted.connect(self.accept)
        self.ui.buttons.rejected.connect(self.reject)
        self.retranslate()

    def retranslate(self):
        """Apply localized captions while preserving the choice.

        @return [None] Update labels and buttons.
        """
        linkOrderDialogTexts(self)
