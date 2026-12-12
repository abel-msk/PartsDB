"""Catalog data access for basic component types and matching keys."""
from dataclasses import dataclass

import ElCommon

logger = ElCommon.setLogger(__name__)

from .ElDBScheme import ELEMENT_FLD_NAMES


def basicTypes(factory):
    """Read available catalog basic types.

    @param factory [DBFactory] Active catalog factory.
    @return [list[tuple]] Rows of basic type ID, name, designator and icon.
    """
    return factory.scheme.loadBasicTypes()


def basicTypeName(factory, section):
    """Read the selected basic type name for a section subtitle.

    @param factory [DBFactory] Active catalog factory.
    @param section [Type] Catalog section with a basic type reference.
    @return [str] Reference name, or empty text for a missing reference.
    """
    return next((row[1] for row in basicTypes(factory) if row[0] == section.basic_type_id), '')


def setBasicType(section, basic_type_id):
    """Persist a basic type choice and refresh the section defaults.

    @param section [Type] Section to update.
    @param basic_type_id [int] Existing basic type reference ID.
    @return [None] Refresh cached headers after saving.
    """
    section.scheme.setBasicTypeId(section.recId, basic_type_id)
    section.basic_type_id = basic_type_id
    section.refreshHeaders()


def keyHeaders(section):
    """Read configured catalog key headers in their visual order.

    @param section [Type] Catalog section with inherited header settings.
    @return [list[Header]] Selected key headers sorted by stored position.
    """
    headers = section.refreshHeaders()
    return sorted((headers[field] for field in ELEMENT_FLD_NAMES[2:] if headers[field]['is_key']),
                  key=lambda header: header['position'])


def createPart(factory, section, values):
    """Create a stock card through the existing catalog factory.

    @param factory [DBFactory] Active catalog factory.
    @param section [Type] Destination section.
    @param values [dict[str, object]] Catalog field names and entered values.
    @return [Part] Newly persisted catalog card.
    """
    return factory.createPart(section, values)


@dataclass(frozen=True)
class CatalogMatch:
    """Describe an automatically found catalog candidate without confirming a stock link.

    @attr part_id [int] Internal catalog card ID; retained in models, never rendered.
    @attr type_id [int] Internal section ID containing the card.
    @attr key_text [str] Text of the first matching visible key column in configured order.
    @attr matched_fields [tuple[str]] Matching key field names in configured order.
    """
    part_id: int
    type_id: int
    key_text: str
    matched_fields: tuple[str, ...]


def matchingCatalog(factory, basic_type_ids):
    """Read matching cards through the application schema layer.

    @param factory [DBFactory] Connected catalog factory.
    @param basic_type_ids [list[int], tuple[int]] Basic type IDs and aliases; descendants are included.
    @return [list[dict]] Catalog cards and visible key metadata, ordered by catalog ID.
    """
    return factory.scheme.loadMatchingCatalog(basic_type_ids)


def matchingPart(factory, part_id):
    """Read key text and metadata for an already confirmed catalog link.

    @param factory [DBFactory] Connected catalog factory.
    @param part_id [int] Internal catalog ID.
    @return [dict, None] Card with ordered keys; None when the card no longer exists.
    """
    return factory.scheme.loadMatchingPart(part_id)


def sectionParts(factory, type_id):
    """Read catalog cards in a section and its descendants through the factory.

    @param factory [DBFactory] Active catalog.
    @param type_id [int] Existing catalog section ID.
    @return [list[Part]] Cards carrying their actual section IDs.
    """
    return list(factory.loadPartsByType(factory.getTypeByID(type_id)))


def visibleHeaders(factory, type_id):
    """Read effective visible fields in configured order, excluding internal identities.

    @param factory [DBFactory] Active catalog.
    @param type_id [int] Section whose headers apply to the displayed card.
    @return [list[Header]] Visible user fields, including inherited defaults.
    """
    headers = factory.getHeadersByType(type_id)
    return sorted((headers[field] for field in ELEMENT_FLD_NAMES[2:] if not headers[field]['hidden']),
                  key=lambda header: header['position'])


def searchParts(factory, pattern):
    """Run shared catalog search. @param factory [DBFactory]; pattern [str] literal text.

    @return [list[Part]] Matching stock cards from all sections.
    """
    return list(factory.search(pattern))


def reservedQuantities(factory):
    """Read catalog demand. @param factory [DBFactory]. @return [dict[int,int]] Reserved totals."""
    return factory.scheme.reservedQuantities()


def sectionPaths(factory):
    """Read complete section paths for catalog search results.

    @param factory [DBFactory] Active catalog factory.
    @return [dict[int, str]] Slash-separated section names by ID.
    """
    return factory.scheme.sectionPaths()


def sectionNames(factory, type_id):
    """Read individual section names for a document storage hierarchy.

    @param factory [DBFactory] Active catalog; type_id [int] Card's actual section identity.
    @return [list[str]] Names from root to leaf, preserving names containing separators.
    """
    sections = {row[0]: (row[1], row[2]) for row in factory.scheme.loadIconTypeRows()}
    names, visited = [], set()
    current = type_id
    while current not in (None, 0):
        if current not in sections or current in visited:
            raise ValueError('Catalog section no longer exists')
        visited.add(current)
        name, current = sections[current]
        names.insert(0, name)
    return names


def attachDocument(part, uri, document_type):
    """Attach an imported document through the existing card data object.

    @param part [Part] Original target card; uri [str] Stored file path or page URL.
    @param document_type [int] Existing document type code.
    @return [Document] Persisted attachment; source card collection is kept synchronized.
    """
    part.getDocuments()
    return part.addDocument(uri, document_type)


def reloadDocuments(part):
    """Refresh a card's document cache after importing an attachment.

    @param part [Part] Currently displayed catalog card.
    @return [Documents] Fresh persistent attachment collection.
    """
    part.documents = None
    return part.getDocuments()


def purchaseKeyValues(purchase, headers):
    """Project purchase attributes onto configured visible catalog keys without creating a card.

    @param purchase [dict] Grouped purchase snapshot with additional properties.
    @param headers [list[Header]] Effective visible catalog columns.
    @return [dict[str, object]] Key values; non-key and unavailable values stay blank.
    """
    from ElConstants import PURCHASE_KEY_SOURCE_FIELDS
    properties = purchase.get('properties', {})
    values = {}
    for header in headers:
        field = header['field_name']
        value = ''
        if header['is_key']:
            candidates = [properties.get(field), properties.get(header['display'])]
            candidates.extend(purchase.get(source) for source in PURCHASE_KEY_SOURCE_FIELDS.get(field, ()))
            value = next((value for value in candidates if value is not None and str(value).strip()), '')
        values[field] = value
    return values


def purchaseNominal(factory, purchase, type_id):
    """Read the original nominal from the first source of an aggregated purchase.

    @param factory [DBFactory] Active catalog used for SI reference lookup.
    @param purchase [dict] Grouped purchase; source order is stable by project/component identity.
    @param type_id [int, None] Destination section, or None until the user selects one.
    @return [dict[str, str]] Original-scale value and units, or an empty mapping if unavailable.
    """
    from .ElDBDataUnits import UnitsDataStore
    if type_id is None:
        return {}
    sources = purchase.get('sources') or [purchase]
    pair = UnitsDataStore(factory.scheme).projectNominal(sources[0], type_id)
    return dict(zip(('value', 'units'), pair)) if pair is not None else {}


def catalogFieldValue(field, value):
    """Convert a pending value with the catalog's integer, decimal and checkbox rules.

    @param field [str] Catalog schema field name.
    @param value [object] Editor value; decimal comma is accepted, blank REAL becomes None.
    @return [object] Valid SQLite value. @raise [ValueError] Invalid or non-finite numeric input.
    """
    import math
    from .ElDBScheme import PART_TBL_COLUMN_TYPES
    column_type = PART_TBL_COLUMN_TYPES[field].strip()
    if column_type == 'BOOLEAN':
        return value in (True, 1, 'True', 'true', '1')
    if column_type == 'INTEGER':
        return int(value) if value not in ('', None) else 0
    if column_type == 'REAL':
        result = float(str(value).replace(',', '.')) if value not in ('', None) else None
        if result is not None and not math.isfinite(result):
            raise ValueError('A finite number is required')
        return result
    return '' if value is None else str(value)


def orderPartSnapshot(factory, purchase, type_id, pending):
    """Capture the selected purchase without creating or modifying its stock card.

    @param factory [DBFactory] Catalog; purchase [dict, None] Selected grouped requirement.
    @param type_id [int, None] Draft section; pending [dict] Editable draft values.
    @return [tuple[int, dict]] Optional catalog identity and a complete durable property snapshot.
    """
    if purchase is None:
        return None, {}
    part_id = purchase['part_id']
    if part_id is not None:
        part = factory.loadElementById(part_id)
        data = {field: part[field] for field in ELEMENT_FLD_NAMES if field != 'id'}
    else:
        data = dict(part_num=purchase.get('model') or purchase.get('value_raw', ''),
                    package=purchase.get('footprint', ''), type_id=type_id, icon='',
                    description=purchase.get('description', ''))
        headers = visibleHeaders(factory, type_id)
        data.update({field: value for field, value in purchaseKeyValues(purchase, headers).items()
                     if value not in ('', None)})
        properties = purchase.get('properties', {})
        for header in headers:
            field = header['field_name']
            value = properties.get(field, properties.get(header['display']))
            if value not in ('', None):
                data[field] = catalogFieldValue(field, value)
        data.update(purchaseNominal(factory, purchase, type_id))
        data.update({field: value for field, value in pending.items() if value not in ('', None) or field not in data})
        from .ElDBDataUnits import UnitsDataStore
        data = UnitsDataStore(factory.scheme).normalizePart(data)
    data['_purchase_sources'] = [dict(source) for source in purchase.get('sources', [])]
    logger.debug('Captured ordered purchase: part=%s type=%s fields=%s projects=%s',
                 part_id, type_id, len(data), len(data['_purchase_sources']))
    return part_id, data


def projectOrderQuantity(factory, project_id, component_id):
    """Read the selected matched position's shortage for the order dialog.

    @param factory [DBFactory] Active catalog; project_id [int] Selected project.
    @param component_id [int] Selected imported position.
    @return [int, None] Calculated nonnegative quantity; None leaves unmatched orders at their default.
    """
    return factory.scheme.projectOrderQuantity(project_id, component_id)


def projectOrderQuantities(factory, project_id):
    """Read current shortages for all confirmed project links in one batch.

    @param factory [DBFactory] Active catalog; project_id [int] Imported project.
    @return [dict[int, int]] Nonnegative shortage per confirmed component identity.
    """
    return factory.scheme.projectOrderQuantities(project_id)


def orderPartInStock(factory, part_id):
    """Check whether an order's linked card already has stock before opening creation.

    @param factory [DBFactory] Active catalog; part_id [int, None] Confirmed catalog identity.
    @return [bool] Positive stock, or presence marked with an unknown count.
    """
    if part_id is None:
        return False
    part = factory.loadElementById(part_id)
    stock = part['quantity']
    result = (part['present'] in (1, 'True') if stock is None or str(stock).strip() == ''
              else float(stock) > 0)
    logger.debug('Order stock presence checked: part=%s stock=%r present=%r result=%s',
                 part_id, stock, part['present'], result)
    return result


def projectOrderSnapshot(factory, project_id, component_id, type_id):
    """Capture the selected project position for order creation without changing catalog data.

    @param factory [DBFactory] Active catalog; project_id [int, None] Selected project.
    @param component_id [int, None] Selected imported position; type_id [int, None] Selected section.
    @return [tuple[int, dict]] Optional stock identity and durable properties with source requirements.
    """
    from ElPluginMgr.repository import ProjectRepository
    from . import ElDBDataProj
    if project_id is None or component_id is None:
        logger.debug('Order snapshot skipped: no project position selected')
        return None, {}
    repository = ProjectRepository(factory.scheme)
    component = next((row for row in repository.components(project_id) if row['id'] == component_id), None)
    if component is None or component.get('ignored'):
        logger.debug('Order snapshot skipped: missing or ignored component=%s', component_id)
        return None, {}
    # Use the current shortage, keeping only the explicitly selected project position.
    source = next((source for row in ElDBDataProj.groupedPurchases(factory)
                   for source in row['sources'] if source['component_id'] == component_id), None)
    if source is None:
        source = dict(component, project_id=project_id, component_id=component_id)
        shortage = projectOrderQuantity(factory, project_id, component_id)
        if shortage is not None and shortage > 0:
            source['quantity'] = shortage
        project = ElDBDataProj.projectById(factory, project_id)
        source['project_name'] = project.name if project is not None else ''
    match = repository.matches(project_id).get(component_id)
    requirement = dict(component, part_id=match['part_id'] if match else None, sources=[source])
    import json
    requirement['properties'] = json.loads(component.get('properties_json') or '{}')
    logger.debug('Capturing project order: project=%s component=%s part=%s type=%s',
                 project_id, component_id, requirement['part_id'], type_id)
    return orderPartSnapshot(factory, requirement, type_id, {})
