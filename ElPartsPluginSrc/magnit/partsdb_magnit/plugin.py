"""Track shipments through the signed-in Magnit C2C website."""
import re
from urllib.parse import urlsplit

from ElPartsPluginApi import Plugin, PLUGIN_TYPE_SHIPMENT_TRACKING
from ElPartsPluginApi.importers import PluginError


class MagnitTracker(Plugin):
    """Find a shipment card in Magnit or reopen it by its saved URL."""

    browser_path = ""
    delivery_id = ""

    def configure_tracking(self, *, browser_path: str):
        """Set the path from the PartsDB plugin card. @param browser_path [str] Browser executable or bundle."""
        self.browser_path = browser_path

    def configure_delivery(self, *, delivery_id: str):
        """Receive the saved card address. @param delivery_id [str] Magnit card URL or empty text."""
        self.delivery_id = delivery_id.strip()

    def get_plugin_type(self) -> str:
        """Return the shipment tracking capability advertised in the manifest."""
        return PLUGIN_TYPE_SHIPMENT_TRACKING

    @staticmethod
    def is_card_url(url: str) -> bool:
        """Identify a Magnit HTTPS card URL. @param url [str] Browser address or saved ID."""
        try:
            parts = urlsplit(url)
        except ValueError:
            return False
        return bool(parts.scheme == "https" and parts.netloc == "c2c.magnit.ru"
                    and re.fullmatch(r"/tracking/[A-Za-z0-9_-]+/?", parts.path))

    @staticmethod
    def open_page(page, url, *, timeout=30_000):
        """Navigate a Chrome tab and reject HTTP failures.

        @param page [Page] Tab to navigate.
        @param url [str] Magnit destination.
        @param timeout [int] Navigation limit in milliseconds.
        """
        response = page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        if response is not None and not response.ok:
            raise PluginError(f"Magnit returned HTTP {response.status}.")

    def find_card(self, context, listing, tracking_number):
        """Scan distinct card links in list order and leave the matching card open.

        @param context [BrowserContext] Magnit Chrome profile.
        @param listing [Page] Open Magnit order list.
        @param tracking_number [str] Exact tracking identifier supplied by PartsDB.
        @return [str, None] Matching card URL, or None after a complete scan.
        """
        from playwright.sync_api import Error, TimeoutError

        links = listing.locator('.tracking-list-item a[href]')
        links.first.wait_for(state="attached", timeout=180_000)
        urls = [
            url for url in dict.fromkeys(links.evaluate_all("links => links.map(link => link.href)"))
            if self.is_card_url(url)
        ]
        if not urls:
            raise PluginError("The Magnit list did not contain usable order links.")

        card = context.new_page()
        matched = False
        failures = 0
        try:
            for url in urls:
                try:
                    self.open_page(card, url, timeout=15_000)
                    card.locator(".tracking-details").first.wait_for(state="attached", timeout=10_000)
                    if not self.is_card_url(card.url):
                        failures += 1
                        continue
                    number_fields = card.locator(".tracking-external-id__text")
                    try:
                        number_fields.filter(has_text=re.compile(r"\S")).first.wait_for(
                            state="attached", timeout=5_000,
                        )
                    except TimeoutError:
                        continue
                    numbers = number_fields.all_inner_texts()
                    if any(tracking_number == number.strip() for number in numbers):
                        card.bring_to_front()
                        matched = True
                        return card.url
                except (Error, PluginError):
                    failures += 1
            if failures:
                raise PluginError(f"Could not read {failures} of {len(urls)} Magnit cards. Try tracking again.")
            return None
        finally:
            if not matched and not card.is_closed():
                card.close()

    def track_shipment(self, tracking_number: str) -> dict:
        """Find or reopen a Magnit card.

        @param tracking_number [str] Nonempty tracking identifier from the order.
        @return [dict] Match flag, display message and optional reusable card URL.
        """
        if not tracking_number.strip():
            raise PluginError("Enter a tracking number.")
        if self.delivery_id and not self.is_card_url(self.delivery_id):
            raise PluginError("Delivery ID must be the URL of a Magnit order card.")

        from playwright.sync_api import Error, TimeoutError, sync_playwright
        from .browser import browser_profile, browser_program, connect_browser

        listing_url = "https://c2c.magnit.ru/tracking?tab=post"
        destination = self.delivery_id or listing_url
        try:
            program = browser_program(self.browser_path)
            with sync_playwright() as playwright:
                browser = connect_browser(playwright.chromium, program, browser_profile(program))
                context = browser.contexts[0]
                page = next((tab for tab in context.pages if tab.url == destination), None)
                if page is None:
                    page = next((tab for tab in context.pages if tab.url == "about:blank"), None)
                if page is None:
                    page = context.new_page()
                self.open_page(page, destination)
                if self.delivery_id:
                    page.locator(".tracking-details").first.wait_for(state="attached", timeout=180_000)
                    if not self.is_card_url(page.url):
                        raise PluginError("Magnit did not open the saved order card.")
                    page.bring_to_front()
                    card_url = page.url
                else:
                    card_url = self.find_card(context, page, tracking_number)
        except TimeoutError as exc:
            raise PluginError(
                "Magnit did not load the orders. If the browser shows a sign-in page, "
                "sign in there and run tracking again."
            ) from exc
        except (Error, OSError) as exc:
            raise PluginError(f"Could not read the Magnit orders in the configured browser: {exc}") from exc

        return {
            "found": card_url is not None,
            "message": f"{tracking_number}: " + (
                "Magnit order card opened." if card_url else "not found in the Magnit order list."
            ),
            "tracking_url": card_url or listing_url,
            "delivery_id": card_url,
        }
