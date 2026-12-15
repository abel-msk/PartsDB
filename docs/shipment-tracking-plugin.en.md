# Creating a shipment-tracking plugin for PartsDB

[Русская версия](shipment-tracking-plugin.md)

PartsDB installs the wheel through the plugin manager and invokes `track_shipment()` in a separate worker process when tracking an order.

## Call contract

Inherit from the common `ElPartsPluginApi.Plugin` class and return `PLUGIN_TYPE_SHIPMENT_TRACKING` from `get_plugin_type()`. The entry method for tracking is `track_shipment(tracking_number: str)`.

| Argument | Type | Meaning |
|---|---|---|
| `tracking_number` | `str` | A nonempty number from the existing `orders.tracking_number` field. PartsDB trims surrounding whitespace when saving the field and passes the stored text in any format. |

This is the operation's only argument. Order data, database access, and project-import arguments are outside the tracking contract. The plugin manages its connection to the carrier and its session if sign-in is required.

Return a JSON-serializable dictionary:

| Field | Type | Meaning |
|---|---|---|
| `found` | `bool` | The carrier returned a match for the number. `False` means the lookup completed without a match. |
| `message` | `str` | A short message to display in PartsDB. Include the shipment status if the carrier supplies it. |
| `tracking_url` | `str \| None` | A public HTTPS tracking URL, or `None` if unavailable. |

Raise an exception with a clear message when the session has expired, the carrier is unavailable, or the number format is unsupported. Return `found=False` when the carrier reports that the shipment could not be found.

## Package layout

```text
partsdb-example-tracking/
├── partsdb-plugin.json
├── pyproject.toml
└── partsdb_example_tracking/
    ├── __init__.py
    └── plugin.py
```

Use your own plugin ID, external system ID, and Python entry class in `partsdb-plugin.json`:

```json
{
  "id": "org.partsdb.example-tracking",
  "name": "Example Delivery",
  "version": "0.1.0",
  "api_version": 1,
  "description": "Track shipments with Example Delivery",
  "author": "Example",
  "system_id": "example-delivery",
  "system_name": "Example Delivery",
  "capabilities": ["shipment_tracking"],
  "entry_point": "partsdb_example_tracking.plugin:ExampleTracker",
  "plugin_type": "shipment_tracking"
}
```

`api_version` identifies the manifest format. The minimal class below returns a fixed result to demonstrate the response shape. A working plugin looks up the number through the carrier or its website.

```python
from ElPartsPluginApi import Plugin, PLUGIN_TYPE_SHIPMENT_TRACKING


class ExampleTracker(Plugin):
    """Provide shipment lookups for Example Delivery."""

    def get_plugin_type(self) -> str:
        """Return the manifest's shipment-tracking type."""
        return PLUGIN_TYPE_SHIPMENT_TRACKING

    def track_shipment(self, tracking_number: str) -> dict:
        """Look up one shipment by its carrier tracking number."""
        if not tracking_number.strip():
            raise ValueError("Enter a tracking number.")
        return {"found": False, "message": "Shipment not found.", "tracking_url": None}
```

Minimal `pyproject.toml`:

```toml
[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[project]
name = "partsdb-example-tracking"
version = "0.1.0"
requires-python = ">=3.9"

[tool.setuptools.packages.find]
include = ["partsdb_example_tracking*"]

[tool.setuptools.data-files]
"share/partsdb/plugins/org.partsdb.example-tracking" = ["partsdb-plugin.json"]
```

## Build and connect the plugin

Run `python -m pip install build` in your build environment, then run `python -m build --wheel` from the plugin package root. Declare third-party libraries in `project.dependencies` and place compatible wheels for all dependencies next to the plugin wheel. The PartsDB manager creates a separate virtual environment, installs packages locally with `--no-index`, and copies the PartsDB SDK into the plugin runtime.

1. Install the wheel and enable the plugin in **Settings → Plugins**.
2. In the order details, open **Delivery service** and select an installed, enabled shipment-tracking plugin. The default is **None**.
3. Enter the tracking number. **Track delivery** (`track_order_cmd`) is enabled once the plugin and number are set. PartsDB sends the number to the selected plugin. If a previously selected plugin has been disabled or removed, PartsDB displays a message.

When **Delivery ID** is empty, the Magnit plugin opens the order list and
checks `.tracking-external-id__text` in each card until it finds an exact
match. PartsDB saves the matching card's URL as **Delivery ID**. The next
lookup opens that URL directly. Clear **Delivery ID** to search the list
again. Changing the tracking number or plugin clears the field.

### Magnit

Run `./build.sh -p` to build `partsdb_magnit-0.1.4-py3-none-any.whl` offline
in `dist/plugins/magnit/`. For installation through the plugin manager, keep the
Playwright wheel and its dependency wheels next to the plugin wheel. If they
are missing, download them with the same Python version the manager uses:

```bash
venv/bin/python -m pip download --only-binary=:all: --dest dist/plugins/magnit \
  'playwright>=1.51,<2'
```

Set **Application path** under **Settings → Plugins → Magnit Delivery**.
On macOS, you can enter `/Applications/Google Chrome.app`. A path to the
executable of a Chromium-compatible browser also works.

**Track delivery** starts the configured browser with a dedicated profile or
reuses a running instance with that profile. The browser stays open. Sign in
to Magnit in that window on first use, then run tracking again if needed. The plugin waits up to three minutes for the order list while you complete the CAPTCHA manually. The standard
Google Chrome installation on macOS uses the existing profile at
`~/Library/Application Support/PartsDB/Magnit Chrome`. If the older CLI script
has this profile open, close its window first.

A plugin can provide the optional `configure_tracking(*, browser_path: str)`
method to receive the setting separately from the tracking number. The worker
calls it before `track_shipment(tracking_number)` when the method is present.

A plugin that supports cached cards receives the address through the optional
`configure_delivery(*, delivery_id: str)` method before
`track_shipment(tracking_number)`. It can return an additional `delivery_id`
field containing the matching card's HTTPS URL. PartsDB saves it if the order
has not changed during the lookup.
