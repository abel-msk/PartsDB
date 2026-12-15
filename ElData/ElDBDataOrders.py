"""Validation and data access for shop orders."""
import json

import ElCommon
from ElConstants import ORDER_STATUS_IN_PROGRESS, ORDER_QUANTITY_MAX
from .ElDBScheme import DBScheme
from ElTemplates import expandTemplate

logger = ElCommon.setLogger(__name__)


class OrdersDataStore:
    """Validate order creation, property edits and catalog receipt through the schema layer.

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

    def create(self, market_id, order_number, part_id=None, part_data=None, quantity=1, description=''):
        """Validate the form and create an order with initial status In progress.

        @param market_id [int, None] Selected existing shop ID; None is rejected.
        @param order_number [str] External order number; whitespace-only input is rejected.
        @param part_id [int, None] Linked catalog ID; part_data [dict, None] Selected purchase snapshot.
        @param quantity [int] Number of parts, from 1 through ORDER_QUANTITY_MAX.
        @param description [str] Optional order description.
        @return [int] Created order ID after the schema transaction commits.
        """
        if market_id is None:
            logger.debug('Order creation skipped: no shop selected')
            raise ValueError('Select an existing shop')
        order_number = order_number.strip()
        if not order_number:
            logger.debug('Order creation skipped: empty order number, market=%s', market_id)
            raise ValueError('Order number must not be empty')
        quantity = self.validateQuantity(quantity)
        logger.debug('Creating validated order: market=%s number=%s quantity=%s', market_id, order_number, quantity)
        return self.scheme.createOrder(market_id, order_number, ORDER_STATUS_IN_PROGRESS, part_id, part_data,
                                       quantity, description.strip())

    @staticmethod
    def validateQuantity(value):
        """Validate a positive whole order quantity.

        @param value [int, str] Whole quantity between 1 and ORDER_QUANTITY_MAX.
        @return [int] Validated quantity; reject decimals, booleans, blanks and nonpositive values.
        """
        if isinstance(value, bool) or not str(value).strip().isascii() or not str(value).strip().isdigit():
            raise ValueError('Order quantity must be a positive integer')
        quantity = int(value)
        if not 1 <= quantity <= ORDER_QUANTITY_MAX:
            raise ValueError('Order quantity must be a positive integer')
        return quantity

    def linkProjectPart(self, order_id, project_id, component_id):
        """Link an eligible project position and check its order coverage.

        @param order_id [int] Active order. @param project_id [int] Owning project.
        @param component_id [int] Selected position.
        @return [bool] True if the linked quantity covers the position.
        """
        return self.scheme.linkProjectPartToOrder(order_id, project_id, component_id)

    def partData(self, factory, order):
        """Read order-specific properties independently of the linked stock card.

        @param factory [DBFactory] Active catalog; order [dict] Persisted order with hidden part metadata.
        @return [dict] Catalog properties without a displayed internal identity, or an empty snapshot.
        """
        return json.loads(order['part_data'])

    def updatePartField(self, order_id, field, value):
        """Validate and save one editable order detail.

        @param order_id [int] Existing order.
        @param field [str] Catalog property or one of order_quantity, tracking_number, order_description and tracking_plugin_id.
        @param value [object] New editor value.
        @return [None] Persist only in the order snapshot, preserving catalog stock data.
        """
        from .ElDBDataParts import catalogFieldValue
        if field == 'order_quantity':
            value = self.validateQuantity(value)
        elif field in ('tracking_number', 'order_description', 'delivery_id'):
            value = '' if value is None else str(value).strip()
        elif field == 'tracking_plugin_id':
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise ValueError('Select a delivery service')
        elif field == 'type_id':
            if isinstance(value, bool) or not str(value).strip().isdigit():
                raise ValueError('Select a catalog section')
            value = int(value)
        else:
            value = catalogFieldValue(field, value)
        self.scheme.updateOrderPart(order_id, field, value)

    def rememberDelivery(self, order, delivery_id):
        """Save the card URL returned by the tracker for an unchanged order.

        @param order [dict] Snapshot used for the lookup.
        @param delivery_id [str] Validated URL returned by the plugin.
        @return [bool] Whether the order still matched and the URL was saved.
        """
        return self.scheme.rememberOrderDelivery(order, delivery_id)

    def setPartIcon(self, order_id, icon):
        """Persist a dropped icon for a selected order's associated part.

        @param order_id [int] Existing order; icon [str] Saved PNG path relative to catalog icons.
        @return [None] Update the order snapshot without changing the catalog card.
        """
        self.scheme.setOrderPartIcon(order_id, icon)

    def complete(self, order_id, delivered):
        """Cancel an active order or receive its saved part and quantity into the catalog.

        @param order_id [int] Active order identity; delivered [bool] True receives, False cancels.
        @return [int, None] Received catalog identity, or None when cancelled.
        """
        from .ElDBDataParts import catalogFieldValue
        from .ElDBDataUnits import UnitsDataStore
        from ElConstants import CATALOG_READONLY_FIELDS
        order = next((row for row in self.orders() if row['id'] == order_id), None)
        if order is None:
            raise ValueError('Order no longer exists')
        values = {}
        if delivered:
            data = json.loads(order['part_data'])
            type_id = data.get('type_id')
            if type_id is None or type_id not in self.scheme.sectionPaths():
                raise ValueError('Select a catalog section')
            from .ElDBScheme import ELEMENT_FLD_NAMES, Headers
            values = {field: catalogFieldValue(field, data[field]) for field in ELEMENT_FLD_NAMES
                      if field in data and field not in CATALOG_READONLY_FIELDS and field != 'quantity'}
            values['type_id'] = type_id
            values = UnitsDataStore(self.scheme).normalizePart(values)
            if order['part_id'] is None:
                headers = Headers(self.scheme, type_id)
                if any(headers[field]['is_key'] and not headers[field]['hidden'] and values.get(field) in ('', None)
                       for field in ELEMENT_FLD_NAMES[2:]):
                    raise ValueError('Key field values are required.')
        return self.scheme.finishOrder(order, delivered, values)

    def projectSources(self, order):
        """Read the immutable project requirements captured when an order was created.

        @param order [dict, None] Selected order; None clears project details.
        @return [list[dict]] Source positions, quantities and references; legacy orders return no rows.
        """
        sources = json.loads(order['part_data']).get('_purchase_sources', []) if order else []
        logger.debug('Loaded ordered project sources: order=%s rows=%s',
                     order['id'] if order else None, len(sources))
        return sources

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
