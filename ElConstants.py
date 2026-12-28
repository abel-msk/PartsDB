"""Shared presentation and interaction defaults for catalog and projects."""
import re
from PyQt6.QtCore import Qt

APP_VERSION = "3.4"
APP_PROJECT_URL = "https://github.com/abel-msk/PartsDB"
APP_BUILD_FILE = "partsdb-build.txt"
SOURCE_BUILD_NUMBER = "0"

SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 1
TWO_LINE_MARGIN = 6
TWO_LINE_GAP = 2
PART_TOOLTIP_FONT_SIZE_PT = 15
PART_TOOLTIP_PADDING = 8
PART_TOOLTIP_BACKGROUND = '#fffeeb'
LIST_FONT_SECTION = 'list_fonts'
LIST_FONT_DEFAULTS = {
    'title_size': 16, 'subtitle_size': 10,
    'title_color': 'palette', 'subtitle_color': 'gray',
}
PROJECT_TABLE_FIELDS = ('stock_part', 'reference', 'kind', 'value_raw', 'footprint', 'quantity',
                        'on_board', 'dnp', 'description')
PROJECT_ON_BOARD_COLUMN = PROJECT_TABLE_FIELDS.index('on_board')
PROJECT_DNP_COLUMN = PROJECT_TABLE_FIELDS.index('dnp')
PROJECT_TABLE_DEFAULT_WIDTH = 100
PROJECT_TABLE_ALL = 'project_components'
PROJECT_TABLE_ABSOLUTE_LAYOUT = 'project_components_absolute'

# Reference editor columns and initial SI units; multiply converts to the base unit.
UNIT_FIELDS = ('id', 'name', 'name_ru', 'marker', 'marker_ru', 'multiply', 'base_unit_id')
BASIC_TYPE_FIELDS = ('id', 'name', 'designator', 'icon', 'base_unit_id', 'alias_of_id')
BASIC_TYPE_SI_UNITS = {2: 'Farad', 3: 'Ohm', 7: 'Henry'}
UNIT_REFERENCE_ROLE = Qt.ItemDataRole.UserRole + 2
SI_PREFIXES = (
    ('pico', 'пико', 'p', 'п', 1e-12),
    ('nano', 'нано', 'n', 'н', 1e-9),
    ('micro', 'микро', 'u', 'мк', 1e-6),
    ('milli', 'милли', 'm', 'м', 1e-3),
    ('', '', '', '', 1.0),
    ('kilo', 'кило', 'k', 'к', 1e3),
    ('mega', 'мега', 'M', 'М', 1e6),
)
SI_BASE_UNITS = (('farad', 'фарад', 'F', 'Ф'), ('henry', 'генри', 'H', 'Г'),
                 ('ohm', 'ом', 'R', 'Ом'), ('volt', 'вольт', 'V', 'В'),
                 ('ampere', 'ампер', 'A', 'А'))


# Candidate matching uses database basic types and SI references rather than section names.
MATCHING_CANDIDATES_ROLE = Qt.ItemDataRole.UserRole + 3
MATCHING_KIND_NAMES = {
    'ic': ('Integrated circuit',), 'connector': ('Jack', 'Plug'),
    'led': ('LED', 'Diode'), 'module': ('Sub-assembly or module',),
    'crystal': ('Crystal or oscillator',), 'mounting_hole': ('Hardware',),
    'other': ('Miscellaneous',),
}
MATCHING_NUMBER_PATTERN = r'[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?'
MATCHING_QUANTITY_PATTERN = r'\s*(' + MATCHING_NUMBER_PATTERN + r')\s*(\S(?:.*\S)?)\s*'
MATCHING_MOUNTING_PATTERN = r'(SMD|THT|TNT)'
MATCHING_PACKAGE_TOKEN_PATTERN = r'[_\s]+'
SI_OHM_UNIT_NAMES = ('ohm', 'ом')
SI_OHM_ALIAS_SUFFIXES = ('R', 'Ω', 'Ohm', 'Ом')
UNIT_ALIAS_COLUMN = len(UNIT_FIELDS)
MATCHING_KEY_METADATA = ('units', 'package')
MATCHING_MOUNTING_TRANSLATION = {'Т': 'T', 'Н': 'H', 'С': 'S', 'М': 'M', 'Д': 'D'}
MATCHING_SYMBOL_TRANSLATION = {'µ': 'u', 'μ': 'u', 'Ω': 'Ω'}


PROJECT_MATCH_STATUS_COLUMN = PROJECT_TABLE_FIELDS.index('stock_part')
MATCHING_STATUS_ROLE = Qt.ItemDataRole.UserRole + 4
MATCHING_LABEL_ROLE = Qt.ItemDataRole.UserRole + 5
MATCHING_CONFIRMED_ROLE = Qt.ItemDataRole.UserRole + 6
CATALOG_SORT_ROLE = Qt.ItemDataRole.UserRole + 7
PROJECT_IGNORED_ROLE = Qt.ItemDataRole.UserRole + 8
PROJECT_ORDERED_ROLE = Qt.ItemDataRole.UserRole + 9
PROJECT_SHORTAGE_ROLE = Qt.ItemDataRole.UserRole + 10
PROJECT_RESERVED_ROLE = Qt.ItemDataRole.UserRole + 11
PROJECT_FIELD_VALUE_ROLE = Qt.ItemDataRole.UserRole + 12
PROJECT_BOOLEAN_TRUE_VALUES = ('1', 'true', 'yes', 'да')
PROJECT_BOOLEAN_FALSE_VALUES = ('0', 'false', 'no', 'нет')
PROJECT_RESERVED_COLOR = '#006400'
PROJECT_ORDERED_COLOR = '#2A562C'
PROJECT_MATCHED_COLOR = '#008000'
PROJECT_SHORTAGE_COLOR = '#0000ff'
PROJECT_CANDIDATE_COLOR = '#a66a00'
PROJECT_UNMATCHED_COLOR = '#d32f2f'
PROJECT_IGNORED_COLOR = '#808080'
PROJECT_NOT_USED_COLOR = '#808080'

# Import aggregation preserves exact electrical identity and assembly flags.
COMPONENT_GROUP_FIELDS = ('kind', 'value_raw', 'footprint', 'model', 'on_board', 'dnp')
COMPONENT_MEMBER_IDS = 'source_external_ids'
COMPONENT_MEMBER_REFERENCES = 'source_references'
COMPONENT_PREVIOUS_ID = '_previous_component_id'
BASIC_TYPE_ICONS_DIR = 'el_icons'
BASIC_TYPE_ICON_COLUMN = BASIC_TYPE_FIELDS.index('icon')
BASIC_TYPE_ICON_NAMES = {
    'Capacitor': 'capasitor.png', 'Resistor': 'resistor.png', 'Transistor': 'transistor.png',
    'Diode': 'diode.png', 'Integrated circuit': 'integrated circuit.png', 'Inductor': 'Inductor.png',
    'Transformer': 'transformer.png', 'Relay': 'relay.png', 'Switch': 'switch.png',
    'Jack': 'jack.png', 'Plug': 'jack.png', 'Fuse': 'fuse.png', 'Ferrite bead': 'FerriteBead.png',
    'Jumper': 'jumper.png', 'Resistor network': 'resistor.png', 'Thermistor': 'resistor.png',
    'Varistor': 'varistor.png', 'Zener diode': 'diode zenner.png', 'LED': 'LED.png',
    'MOSFET': 'transistor FET.png', 'Potentiometer': 'Potentiometer2.png'}

# Historical stock spelling: Russian мОм means megaohm in this inventory.
CATALOG_UNIT_SPELLINGS = {'мОм': 'МОм', 'kOm': 'kOhm'}


# Image-drop conversion and transport limits.
MAX_ICON_SIDE = 512
DOWNLOAD_TIMEOUT = 15
DOWNLOAD_LIMIT = 20 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (Macintosh) ElPartsCatalog"
IMG_SRC_RE = re.compile(r"""<img\b[^>]*?\bsrc\s*=\s*(["'])(.*?)\1""", re.IGNORECASE | re.DOTALL)
UNSAFE_NAME_RE = re.compile(r'[^\w.\-+]+', re.UNICODE)
NOT_ICON_FORMATS = {"pdf"}


# Shared icon-cell drawing and pixmap cache settings.
ICON_CELL_PADDING = 2
ICON_CELL_PREVIEW_SIZE = 256
ICON_CELL_CACHE_LIMIT = 500
ICON_CELL_DEFAULT_ICON_OPACITY = 0.6
ICON_CELL_FRAME_RADIUS = 5.0
ICON_CELL_FRAME_WIDTH = 1.0
ICON_CELL_FRAME_PADDING = 5
ICON_CELL_FRAME_BACKGROUND = (255, 255, 255)
ICON_CELL_SHADOW_OFFSET = 2
ICON_CELL_SHADOW_BLUR = 3
ICON_CELL_SHADOW_ALPHA = 60
ICON_CELL_USE_SHADOW = False
# Default project matching sidebar width in logical pixels.
PROJECT_RIGHT_DEFAULT_WIDTH = 100

# Source fields for configured catalog keys when a purchase has no stock card.
PURCHASE_KEY_SOURCE_FIELDS = {
    'part_num': ('model', 'value_raw'),
    'device_code': ('model', 'value_raw'),
    'value': ('nominal_value', 'value_raw'),
    'units': ('nominal_unit',),
    'package': ('footprint',),
    'description': ('description',),
    'quantity': ('quantity',),
}

CATALOG_READONLY_FIELDS = ('id', 'type_id', 'created_at', 'modified_at')

ORDER_TABLE_COLUMNS = {
    'cur_order_tbl': ('market_name', 'order_number', 'quantity', 'status', 'created_at', 'description'),
    'hist_order_tbl': ('market_name', 'order_number', 'quantity', 'status', 'created_at', 'description'),
    'ordered_detail_tbl': ('field', 'value'),
    'parts_by_project': ('field', 'value'),
}

ORDER_PROJECT_PART_FIELDS = ('model', 'value_raw', 'footprint', 'quantity', 'reference', 'description')
ORDER_DIRECT_SOURCE_FIELD = 'direct_order'
ORDER_PURCHASE_SOURCE_FIELDS = ('project_id', 'component_id', 'kind', 'value_raw', 'footprint',
                               'model', 'nominal_value', 'nominal_unit')

ORDER_TABLE_STRETCH_FIELDS = {
    'parts_by_project': 'value',
    'ordered_detail_tbl': 'value',
    'cur_order_tbl': 'order_number',
}


# Preserve the existing namespace for fixed order-table widths.
ORDER_TABLE_FIXED_LAYOUTS = {'cur_order_tbl': 'cur_order_tbl_fixed'}

# Qt logical pixels (points on macOS); proportional columns stop shrinking here.
PROJECT_TABLE_MIN_CONTENT_WIDTH = 500
# Unitless integer shares; the complete layout sums to this value.
PROJECT_TABLE_PROPORTION_TOTAL = 1000000


# Persisted lifecycle key; user-facing captions are supplied by ElWindowTexts.
ORDER_STATUS_IN_PROGRESS = 'in_progress'
ORDER_STATUS_CANCEL = 'Cancel'
ORDER_STATUS_COMPLETED = 'completed'
ORDER_STATUS_COLORS = {ORDER_STATUS_CANCEL: 'red', ORDER_STATUS_COMPLETED: 'green'}
ORDER_SORT_ROLE = Qt.ItemDataRole.UserRole + 9
ORDER_QUANTITY_MAX = 2147483647

# Shop categories and global browser preferences; keys are independent of UI language.
MARKET_TYPE_SHOP = 'shop'
MARKET_TYPE_DELIVERY = 'delivery'
MARKET_TYPES = (MARKET_TYPE_SHOP, MARKET_TYPE_DELIVERY)
MAGNIT_TRACKING_PLUGIN_ID = 'org.partsdb.magnit'
MAGNIT_TRACKING_RUNNER_TIMEOUT = 600
CONFIG_BROWSER_PATH = 'browser_path'
CONFIG_DOCUMENTS_PATH = 'documents_path'
DOCUMENTS_DIRECTORY = 'documents'
DOCUMENT_DOWNLOAD_TIMEOUT = 20
DOCUMENT_DOWNLOAD_LIMIT = 50 * 1024 * 1024
DOCUMENT_IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp', '.tif', '.tiff', '.svg')
DOCUMENT_HREF_RE = re.compile(r'''href\s*=\s*(["'])(.*?)\1''', re.IGNORECASE)
CONFIG_BROWSER_PARAMS = 'browser_params'
DEFAULT_BROWSER_PARAMS = '{url}'
TEMPLATE_VARIABLE_PATTERN = r'[A-Za-z_][A-Za-z_0-9]*'

# Main-window preference for the Orders splitter.
CONFIG_ORDER_RIGHT_WIDTH = 'order_right_width'

# Original project value parsing for purchase drafts; preserve the selected SI prefix.
PURCHASE_NOMINAL_PATTERN = r'\s*(' + MATCHING_NUMBER_PATTERN + r')\s*(.*?)\s*'
PURCHASE_EMBEDDED_NOMINAL_PATTERN = r'([+-]?\d*)([RrKkMmunpµμ])(\d+)'
