"""Create a shop order with an external order number."""
from types import SimpleNamespace

from PyQt6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QSpinBox

import ElCommon
from ElData.ElDBDataOrders import OrdersDataStore
from ElTranslations import TranslatedDialogMixin, translate
from ElWindowTexts import orderDialogTexts, orderErrorText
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

    def __init__(self, database, parent=None, *, part_id=None, part_data=None):
        """Load available shops and build the shop, number and quantity form.

        @param database [DBScheme, sqlite3.Connection] Connected active database.
        @param parent [QWidget, None] Optional dialog owner.
        @param part_id [int, None] Catalog link; part_data [dict, None] Captured selected purchase.
        @return [None] Disable creation when the shop directory is empty.
        """
        super().__init__(parent)
        self.store = OrdersDataStore(database)
        self.orderId = None
        self.partId = part_id
        self.partData = dict(part_data or {})
        self.ui = SimpleNamespace(market=QComboBox(self), number=QLineEdit(self), quantity=QSpinBox(self),
                                  quantityLabel=QLabel(self),
                                  marketLabel=QLabel(self), numberLabel=QLabel(self),
                                  hint=QLabel(self), buttons=QDialogButtonBox(
                                      QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self))
        layout = QFormLayout(self)
        layout.addRow(self.ui.marketLabel, self.ui.market)
        layout.addRow(self.ui.numberLabel, self.ui.number)
        self.ui.quantity.setRange(1, ORDER_QUANTITY_MAX)
        self.ui.quantity.setValue(1)
        layout.addRow(self.ui.quantityLabel, self.ui.quantity)
        self.ui.hint.setWordWrap(True)
        layout.addRow(self.ui.hint)
        layout.addRow(self.ui.buttons)
        markets = self.store.markets()
        for market in markets:
            self.ui.market.addItem(market[1], market[0])
        self.ui.hint.setVisible(not markets)
        self.ui.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(markets))
        self.ui.buttons.accepted.connect(self.accept)
        self.ui.buttons.rejected.connect(self.reject)
        self.retranslate()
        self.ui.number.setFocus()
        logger.debug('Order dialog opened: shops=%s', len(markets))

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
                                             self.partId, self.partData, self.ui.quantity.value())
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
