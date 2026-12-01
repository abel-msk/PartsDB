"""Validation and data access for shop orders."""
import ElCommon
from ElConstants import ORDER_STATUS_IN_PROGRESS
from .ElDBScheme import DBScheme
from ElTemplates import expandTemplate

logger = ElCommon.setLogger(__name__)


class OrdersDataStore:
    """Read shops and persist new orders through the schema layer.

    @attr scheme [DBScheme] Borrowed active connection; the store owns no database.
    """

    def __init__(self, database):
        """Borrow an existing schema or SQLite handle.

        @param database [DBScheme, sqlite3.Connection] Connected active database.
        @return [None] Initialize without opening or migrating a database.
        """
        self.scheme = DBScheme.using(database)

    def markets(self):
        """Read available shops for the order form.

        @return [list[tuple]] ID, name, URL, description, category and order URL ordered by name.
        """
        return self.scheme.loadMarkets()

    def orders(self):
        """Read persisted orders with their shop snapshots.

        @return [list[dict]] Orders containing IDs, shop name, number, status and date.
        """
        return self.scheme.loadOrders()

    def create(self, market_id, order_number):
        """Validate the form and create an order with initial status In progress.

        @param market_id [int, None] Selected existing shop ID; None is rejected.
        @param order_number [str] External order number; whitespace-only input is rejected.
        @return [int] Created order ID after the schema transaction commits.
        """
        if market_id is None:
            logger.debug('Order creation skipped: no shop selected')
            raise ValueError('Select an existing shop')
        order_number = order_number.strip()
        if not order_number:
            logger.debug('Order creation skipped: empty order number, market=%s', market_id)
            raise ValueError('Order number must not be empty')
        logger.debug('Creating validated order: market=%s number=%s', market_id, order_number)
        return self.scheme.createOrder(market_id, order_number, ORDER_STATUS_IN_PROGRESS)

    def orderUrl(self, order_id):
        """Build an order page URL using the current shop template.

        @param order_id [int] Existing order ID selected by the user.
        @return [str] Expanded URL; missing shop/template or bad modifiers raise ValueError/re.error.
        """
        page = self.scheme.orderPage(order_id)
        if page is None:
            raise ValueError('The order shop no longer exists')
        order_number, template = page
        if not template or not template.strip():
            raise ValueError('Configure the order URL in Setup → Shops')
        url = expandTemplate(template, {'order_id': order_number})
        logger.debug('Built order page URL: order=%s', order_id)
        return url
