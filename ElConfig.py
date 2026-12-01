import yaml
import logging
import sys
import os
from pathlib import Path
from logging import StreamHandler, Formatter

import ElCommon as ElCommon

logger = ElCommon.setLogger(__name__)
# logger = logging.getLogger(__name__)
# logger.setLevel(level=logging.DEBUG)
# handler = StreamHandler(stream=sys.stderr)
# handler.setFormatter(Formatter(fmt='%(asctime)s [%(levelname)s] %(module)s/%(funcName)s: %(message)s'))
# logger.addHandler(handler)

CONFIG_OBJECT = None


class ElConfig:
    """Load and save YAML application preferences grouped into sections.

    @attr filename [str] Configuration file path.
    @attr data [dict] Section names mapped to option/value dictionaries.
    @attr config [object, None] Reserved configuration handle.
    @attr is_loaded [bool] Whether preferences have been loaded from disk.
    @attr is_changed [bool] Whether values require persistence.
    """
    def __init__(self):
        """Initialize empty preferences. @return [None] Prepare unloaded state."""
        self.filename = ""
        self.data = {}
        self.config = None
        self.is_loaded = False
        self.is_changed = False

    def __bool__(self):
        """Report loaded state. @return [bool] True only after loading a file."""
        return self.is_loaded

    def get_location(self):
        """Return the preferences path. @return [str] Configured filename."""
        return self.filename

    def load(self, fn=""):
        """Read YAML preferences. @param fn [str] Optional replacement filename. @return [None] Mark loaded state."""
        if fn != "":
            self.filename = fn

        if self.filename != "":
            logger.debug("Load config file %s", self.filename)
            with open(self.filename) as f:
                self.data = yaml.load(f, Loader=yaml.FullLoader) or {}
                self.is_loaded = True

    def has_value(self, name: str, section: str = "main"):
        """Check an option. @param name [str] Option key. @param section [str] Section name. @return [bool] Whether it exists."""
        if section not in self.data.keys():
            return False
        if name not in self.data[section].keys():
            return False

        return True

    def set_value(self, name: str, value, section: str = "main"):
        """Change an option. @param name [str] Key. @param value [object] YAML-compatible value. @param section [str] Section. @return [None] Track actual changes."""
        if section not in self.data:
            self.data[section] = {}

        if name not in self.data[section] or self.data[section][name] != value:
            self.data[section][name] = value
            self.is_changed = True

    def get_value(self, name: str, section: str = "main"):
        """Read an option. @param name [str] Key. @param section [str] Section. @return [object, None] Stored value or None."""
        if self.data is not None and section in self.data:
            if name is not None and name in self.data[section]:
                return self.data[section][name]
        return None

    def print_config(self):
        """Print YAML preferences for diagnostics. @return [None] Write to standard output."""
        print(yaml.dump(self.data))

    def save(self, fn=""):
        """Write changed YAML preferences. @param fn [str] Optional replacement filename. @return [None] Clear dirty state after success."""
        if not self.is_changed:
            logger.info("Nothing to save. cancel procedure.")
            return

        if fn:
            self.filename = fn

        if self.filename:
            if not os.path.isfile(self.filename):
                self.create_config(self.filename)

            try:
                logger.info("Save config file %s",self.filename)
                # logger.debug("Save config file %s", self.filename)
                with open(self.filename, 'w') as yaml_file:
                    yaml.dump(self.data, yaml_file, default_flow_style=False)
                    # logger.debug("Save config file to %s", self.filename)
                    self.is_changed = False

            except FileNotFoundError as err:
                logger.error("Config Not saved. Error: %s", err)
        else:
            logger.warning("Config file name not defined.")

    def create_config(self, filename):
        """Prepare a configuration directory. @param filename [str] Target path. @return [None] Set the current filename."""
        self.filename = filename
        p = Path(filename)
        os.makedirs(str(p.parent), exist_ok=True)
        # os.system("attrib +h " + str(p.parent))

    def sectionsList(self) -> list:
        """List preference sections. @return [list[str]] Current section names."""
        return list(self.data.keys())

    def removeSection(self, name):
        """Delete a preference section. @param name [str] Existing section. @return [None] Mark preferences changed."""
        del self.data[name]
        self.is_changed = True
