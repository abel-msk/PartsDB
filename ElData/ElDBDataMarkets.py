"""Data access for the editable shop directory."""
import ElCommon
from .ElDBScheme import DBScheme
from ElConstants import MARKET_TYPE_SHOP, MARKET_TYPES

logger = ElCommon.setLogger(__name__)


class MarketsDataStore:
    """Validate shop edits and delegate persistence to the schema.

    @attr scheme [DBScheme] Borrowed active database; the store owns no connection.
    """

    def __init__(self, database):
        """Borrow the active database.

        @param database [DBScheme, sqlite3.Connection] Connected schema or handle.
        @return [None] Initialize data access without migration.
        """
        self.scheme = DBScheme.using(database)

    def markets(self, include_plugins=False):
        """Load saved shops.

        @param include_plugins [bool] Append the saved plugin ID.
        @return [list[tuple]] ID, name, website URL, description, type and order URL, sorted by name.
        """
        return self.scheme.loadMarkets(include_plugins=include_plugins)

    def save(self, market_id, name, url, description, market_type=MARKET_TYPE_SHOP, order_url='', plugin_id=None):
        """Validate and immediately persist an added or edited shop.

        @param market_id [int, None] Existing ID; None creates a record.
        @param name [str] Shop name; whitespace-only names are rejected.
        @param url [str] Website URL, optionally empty.
        @param description [str] Plain text description, optionally empty.
        @param market_type [str, None] shop or delivery; blank defaults to shop.
        @param order_url [str] Order page URL template.
        @param plugin_id [str, None] Selected plugin manifest ID.
        @return [int] Persisted record ID.
        """
        name, url = name.strip(), url.strip()
        if not name:
            logger.debug('Market save skipped: empty name, id=%s', market_id)
            raise ValueError('Market name must not be empty')
        market_type = market_type or MARKET_TYPE_SHOP
        if market_type not in MARKET_TYPES:
            raise ValueError('Unknown shop type')
        return self.scheme.saveMarket(market_id, name, url, description, market_type, order_url.strip(), plugin_id)

    def delete(self, market_id):
        """Immediately remove a confirmed shop.

        @param market_id [int] Existing record ID.
        @return [None] Propagate persistence errors to the caller.
        """
        self.scheme.deleteMarket(market_id)
