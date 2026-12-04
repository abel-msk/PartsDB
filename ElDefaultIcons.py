"""Default part icons from Qt resources (:/parts/icons/...), for parts without their own picture.

The icon is chosen by the part's section (TYPES tree) and mounting type from its package:
    section  -> icon family  (longest matching section path wins; None = no default icon)
    package  -> "smd" / "tht" (unknown package -> the family's default mounting)
If the family has no icon for that mounting, its other variant is used.
Sections without a family icon get FALLBACK_ICON.

An icon chosen for a section (TYPES.icon, set in the header edit dialog) overrides this rule
for the section and its subsections, for every part without its own picture.
"""
import re

from PyQt6.QtCore import QFile, QDirIterator

import ElCommon as ElCommon
import resources  # noqa: F401  registers :/ resources. Do not delete

logger = ElCommon.setLogger(__name__)

RESOURCES_DIR = ":/parts/icons"
RESOURCE_TEMPLATE = RESOURCES_DIR + "/{family}_{mount}.png"
# Icon for every section that has no icon of its own in SECTION_ICONS
FALLBACK_ICON = ":/parts/icons/ic_soic8_ep_smd.png"
SMD = "smd"
THT = "tht"

# Section path (names from the root) -> (icon family, default mounting),
# or None = no family icon for this branch (FALLBACK_ICON is used)
SECTION_ICONS = {
    ("Резистор",): ("resistor", SMD),
    ("Резистор", "переменный"): None,
    ("Конденсатор", "Керамический"): ("capacitor_ceramic", SMD),
    ("Конденсатор", "Танталовый"): ("capacitor_tantalum", SMD),
    ("Конденсатор", "Электролитический"): ("capacitor_electrolytic", THT),
    ("Конденсатор", "Твердотельный"): ("capacitor_solid", THT),
    ("Диод",): ("diode", SMD),
}

# Package -> mounting. Checked in order, case-insensitive.
_THT_PACKAGE = re.compile(r"(THT|ТНТ|DIP|DO-?41|DO-?15|DO-?35|TO-?92|ТО-?92|TO-?220|TO-?247|AXIAL|RADIAL)",
                          re.IGNORECASE)
_SMD_PACKAGE = re.compile(r"(SMD|SMT|SND|SVD|SO[DTP]?[-_]|SOIC|SSOP|TSSOP|QFN|QFP|DFN|SMA|SMB|SMC|DO-?214|SLP|"
                          r"TYPE ?[A-E]|\b0[2468]0[1-5]\b|\b1[02]06\b|\b1210\b|\b2512\b|\b3216\b|TO-?252|TO-?263)",
                          re.IGNORECASE)


def availableIcons() -> list:
    """Resource paths of all built-in part icons, sorted by name."""
    icons = []
    it = QDirIterator(RESOURCES_DIR)
    while it.hasNext():
        path = it.next()
        if path.lower().endswith(".png"):
            icons.append(path)
    return sorted(icons)


def mountingOf(package) -> str:
    """'smd', 'tht' or '' (unknown) for a PARTS.package value."""
    if not package:
        return ""
    package = str(package)
    if _THT_PACKAGE.search(package):
        return THT
    if _SMD_PACKAGE.search(package):
        return SMD
    return ""


class DefaultPartIcons:
    """Resolve fallback images for catalog cards and sparse order snapshots.

    @attr factory [DBFactory] Active catalog used to read section names and chosen icons.
    @attr _types [dict, None] Cached section names and parent identities.
    @attr _typeIcons [dict] Explicit section icon paths.
    @attr _sectionCache [dict] Resolved section ancestry paths.
    """

    def __init__(self, factory):
        """Initialize empty caches. @param factory [DBFactory] Active catalog factory."""
        self.factory = factory
        self._types = None  # type_id -> (name, parent_id)
        self._typeIcons = {}  # type_id -> icon chosen for the section (TYPES.icon)
        self._sectionCache = {}  # type_id -> section path tuple

    def _loadTypes(self):
        """Refresh cached section/icon rows through DBScheme; no explicit parameters."""
        rows = self.factory.scheme.loadIconTypeRows()
        self._types = {row[0]: (row[1], row[2]) for row in rows}
        self._typeIcons = {row[0]: row[3] for row in rows if row[3]}
        self._sectionCache = {}

    def reload(self):
        """Forget cached sections and icons (after a section or its icon was changed)."""
        self._types = None
        self._typeIcons = {}
        self._sectionCache = {}

    def sectionIcon(self, typeId) -> str:
        """Resolve the nearest explicit section icon.

        @param typeId [int, str, None] Section identity, or empty when unavailable.
        @return [str] Chosen section/ancestor icon path, or empty text.
        """
        if typeId in (None, ""):
            return ""
        typeId = int(typeId)
        if self._types is None or typeId not in self._types:
            self._loadTypes()
        current, seen = typeId, set()
        while current in self._types and current not in seen:
            seen.add(current)
            if current in self._typeIcons:
                return self._typeIcons[current]
            current = self._types[current][1]
        return ""

    def sectionPath(self, typeId) -> tuple:
        """Resolve section names from the root down to the selected section.

        @param typeId [int, str, None] Section identity, or empty when unavailable.
        @return [tuple[str]] Section ancestry, or an empty tuple for missing identities.
        """
        if typeId in (None, ""):
            return ()
        typeId = int(typeId)
        if typeId in self._sectionCache:
            return self._sectionCache[typeId]
        if self._types is None or typeId not in self._types:
            self._loadTypes()  # a type may have been added since the last load
        names = []
        current, seen = typeId, set()
        while current in self._types and current not in seen:
            seen.add(current)
            name, parent = self._types[current]
            names.insert(0, name)
            current = parent
        path = tuple(names)
        self._sectionCache[typeId] = path
        return path

    @staticmethod
    def familyFor(section: tuple):
        """Choose the icon family for the longest matching section prefix.

        @param section [tuple[str]] Section ancestry names.
        @return [tuple[str, str], None] Family and default mounting, or no configured family.
        """
        for length in range(len(section), 0, -1):
            prefix = section[:length]
            if prefix in SECTION_ICONS:
                return SECTION_ICONS[prefix]
        return None

    def iconPath(self, part) -> str:
        """Resolve the section's icon, accepting order snapshots without package information.

        @param part [Part, dict, None] Catalog card or partial order properties; missing fields use defaults.
        @return [str] Existing section/family resource, fallback resource, or empty text for no part.
        """
        if part is None:
            return ""
        type_id = part.get('type_id') if isinstance(part, dict) else part['type_id']
        chosen = self.sectionIcon(type_id)
        if chosen:
            # The icon chosen for the section is used as is, whatever the part's package
            if QFile.exists(chosen):
                return chosen
            logger.warning("Section icon %s not found, use the built-in rule", chosen)
        family = self.familyFor(self.sectionPath(type_id))
        if family is not None:
            name, defaultMount = family
            package = part.get('package') if isinstance(part, dict) else part['package']
            mount = mountingOf(package) or defaultMount
            for candidate in (mount, THT if mount == SMD else SMD):
                path = RESOURCE_TEMPLATE.format(family=name, mount=candidate)
                if QFile.exists(path):
                    return path
            logger.warning("No default icon resource for %s", name)
        return FALLBACK_ICON if QFile.exists(FALLBACK_ICON) else ""
