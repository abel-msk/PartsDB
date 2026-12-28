"""Data access for project table layouts, grouped imports, matches and reservations."""
import ElCommon
from ElConstants import (ORDER_STATUS_COMPLETED,
                         PROJECT_TABLE_DEFAULT_WIDTH, PROJECT_TABLE_PROPORTION_TOTAL)


logger = ElCommon.setLogger(__name__)


def componentTableStates(factory, project_id):
    """Read confirmed links, stock shortages, orders and reservations for a project-table model.

    @param factory [DBFactory] Active catalog; project_id [int, None] Imported project identity.
    @return [dict] Raw state maps; an empty selection supplies empty maps without querying SQLite.
    """
    if project_id is None:
        return dict(matches={}, shortages={}, reserved=set(), ordered={}, received=set(), closed=False)
    closed = factory.scheme.projectClosed(project_id)
    shortages = factory.scheme.projectOrderQuantities(project_id)
    received = factory.scheme.orderedProjectComponents(
        project_id, (ORDER_STATUS_COMPLETED,), dict.fromkeys(shortages, 1))
    return dict(matches=factory.scheme.loadProjectMatches(project_id),
                shortages=shortages,
                reserved=factory.scheme.reservedProjectComponents(project_id),
                ordered=factory.scheme.activeProjectOrderParts(
                    project_id,
                    {component_id: shortage for component_id, shortage in shortages.items()
                     if shortage or component_id in received}),
                received=received, closed=closed)


def componentTableData(factory, project_id):
    """Load raw imported rows and current state for the component-table model.

    @param factory [DBFactory] Active catalog; project_id [int, None] Selected project identity.
    @return [dict] Component dictionaries plus link, shortage, order and reservation maps.
    """
    result = componentTableStates(factory, project_id)
    result['components'] = list(factory.scheme.loadProjectComponents(project_id).values()) if project_id is not None else []
    logger.debug('Project table data loaded: project=%s rows=%s', project_id, len(result['components']))
    return result


def componentMatchingRows(factory, project_id):
    """Read the current unreserved component set for an explicit matching pass.

    @param factory [DBFactory] Active catalog; project_id [int] Captured project identity.
    @return [list[dict]] Active matching inputs excluding ignored and reserved positions.
    """
    reserved = factory.scheme.reservedProjectComponents(project_id)
    return [row for row in factory.scheme.loadProjectComponents(project_id).values()
            if not row['ignored'] and row['id'] not in reserved]


def setComponentMatch(factory, component_id, part_id, *, reset_orders=False):
    """Save a table position's confirmed catalog link.

    @param factory [DBFactory]; component_id [int]; part_id [int, None] None clears the link.
    @param reset_orders [bool] Detach saved orders while clearing the catalog link.
    @return [int] Number of orders detached.
    """
    return factory.scheme.setProjectMatch(component_id, part_id, reset_orders=reset_orders)


def columnWidths(factory, table_name):
    """Read saved column shares or fixed widths. @param factory [DBFactory]; table_name [str] table identifier."""
    return factory.scheme.loadProjectColumnWidths(table_name)


def saveColumnWidths(factory, table_name, widths):
    """Save user widths. @param factory [DBFactory]; table_name [str]; widths [dict[str,int]] positive shares or fixed pixels."""
    factory.scheme.saveProjectColumnWidths(table_name, widths)


def columnProportions(widths, previous, fields):
    """Normalize visible column ratios while retaining hidden columns' shares.

    @param widths [dict[str,int]] Positive visible pixel sizes.
    @param previous [dict[str,int]] Existing relative weights, including legacy pixel widths.
    @param fields [tuple[str]] All current model fields, including hidden fields.
    @return [dict[str,int]] Positive unitless shares summing to PROJECT_TABLE_PROPORTION_TOTAL.
    """
    default = sum(previous.values()) / len(previous) if previous else PROJECT_TABLE_DEFAULT_WIDTH
    weights = dict(previous)
    for field in fields:
        weights.setdefault(field, default)
    budget = sum(weights[field] for field in widths)
    total = sum(widths.values())
    for field, width in widths.items():
        weights[field] = budget * width / total
    total = sum(weights.values())
    result = {}
    accumulated = used = 0
    for index, field in enumerate(sorted(weights)):
        accumulated += weights[field]
        boundary = round(PROJECT_TABLE_PROPORTION_TOTAL * accumulated / total)
        # Keep positive shares even for columns smaller than the normalization precision.
        boundary = max(used + 1, min(boundary, PROJECT_TABLE_PROPORTION_TOTAL - (len(weights) - index - 1)))
        result[field] = boundary - used
        used = boundary
    return result


def groupedComponents(rows, previous=None, matches=None):
    """Aggregate accepted import rows independently of their graphical symbol IDs.

    @param rows [list[dict]] Raw component rows; missing in_bom means already accepted.
    @param previous [dict, None] Existing groups keyed by external ID for preserving local states.
    @param matches [dict, None] Confirmed links keyed by existing component ID.
    @return [list[dict]] Grouped requirements, source members and optional previous-group identity.
    """
    import json
    from ElConstants import (COMPONENT_GROUP_FIELDS, COMPONENT_MEMBER_IDS, COMPONENT_MEMBER_REFERENCES,
                             COMPONENT_PREVIOUS_ID)
    previous = previous or {}
    matches = matches or {}
    members_to_previous, previous_by_key = {}, {}
    for existing in previous.values():
        for member in json.loads(existing['properties_json']).get(COMPONENT_MEMBER_IDS, [existing['external_id']]):
            members_to_previous[member] = existing
        key = tuple(existing.get(field) or '' for field in COMPONENT_GROUP_FIELDS)
        previous_by_key.setdefault(key, []).append(existing)
    groups = {}
    logger.debug('Grouping imported components: rows=%s fields=%s; symbol_id ignored',
                 len(rows), COMPONENT_GROUP_FIELDS)
    for source in sorted(rows, key=lambda row: row['external_id']):
        if not source.get('in_bom', True):
            logger.debug('Skipping component outside BOM: reference=%s', source['reference'])
            continue
        key = tuple(source.get(field) or '' for field in COMPONENT_GROUP_FIELDS)
        owner = members_to_previous.get(source['external_id'])
        if owner is None and key in previous_by_key:
            existing = previous_by_key[key]
            states = {(matches.get(item['id'], {}).get('part_id'), bool(item['ignored'])) for item in existing}
            if len(states) == 1:
                owner = existing[0]
        if previous:
            local_state = (matches.get(owner['id'], {}).get('part_id'), bool(owner['ignored'])) if owner else (None, False)
            key += local_state
        properties = json.loads(source['properties_json'])
        identifiers = properties.get(COMPONENT_MEMBER_IDS, [source['external_id']])
        references = properties.get(COMPONENT_MEMBER_REFERENCES, [source['reference']])
        if key not in groups:
            row = dict(source)
            if owner is not None:
                row[COMPONENT_PREVIOUS_ID] = owner['id']
            row.pop('in_bom', None)
            row['quantity'] = 0
            groups[key] = row, properties, [], []
        row, merged, ids, refs = groups[key]
        row['quantity'] += source.get('quantity', 1)
        ids.extend(identifiers)
        refs.extend(references)
    result = []
    for row, properties, ids, refs in groups.values():
        properties[COMPONENT_MEMBER_IDS] = sorted(set(ids))
        properties[COMPONENT_MEMBER_REFERENCES] = sorted(set(refs))
        row['reference'] = ', '.join(properties[COMPONENT_MEMBER_REFERENCES])
        row['properties_json'] = json.dumps(properties, ensure_ascii=False, sort_keys=True)
        result.append(row)
        logger.debug('Import group: reference=%s quantity=%s dnp=%s',
                     row['reference'], row['quantity'], row['dnp'])
    logger.debug('Import grouping completed: input_rows=%s groups=%s quantity=%s',
                 len(rows), len(result), sum(row['quantity'] for row in result))
    return result


def takePreviousComponent(previous, row):
    """Claim an existing group by anchor, surviving member or retained local-state owner.

    @param previous [dict[str, dict]] Mutable rows keyed by representative external ID.
    @param row [dict] Incoming grouped row containing source member metadata.
    @return [dict, None] Existing row, removed exactly once from the supplied mapping.
    """
    import json
    from ElConstants import COMPONENT_MEMBER_IDS, COMPONENT_PREVIOUS_ID
    old = previous.pop(row['external_id'], None)
    if old is not None:
        return old
    members = set(json.loads(row['properties_json']).get(COMPONENT_MEMBER_IDS, []))
    key = next((key for key, existing in previous.items()
                if members.intersection(json.loads(existing['properties_json']).get(
                    COMPONENT_MEMBER_IDS, [existing['external_id']]))), None)
    if key is None and row.get(COMPONENT_PREVIOUS_ID) is not None:
        key = next((key for key, existing in previous.items() if existing['id'] == row[COMPONENT_PREVIOUS_ID]), None)
    return previous.pop(key, None)


def saveAutomaticMatches(factory, project_id, results):
    """Save one complete unreserved-position matching snapshot through the schema layer.

    @param factory [DBFactory] Catalog used for this pass.
    @param project_id [int] Imported project identity.
    @param results [list[tuple[dict, tuple[int]]]] Original rows and their candidate identities.
    @return [int] Newly confirmed unique matches; existing links are retained.
    """
    return factory.scheme.saveAutomaticMatches(project_id, results)


def orderedComponents(factory, project_id):
    """Read persistent order coverage for current project requirements.

    @param factory [DBFactory] Active catalog; project_id [int] Project identity.
    @return [set[int]] Component IDs covered by non-cancelled orders.
    """
    return factory.scheme.orderedProjectComponents(project_id)


def projectReserved(factory, project_id):
    """Read reservation state. @param factory [DBFactory]; project_id [int] project identity."""
    return factory.scheme.projectReserved(project_id)


def projectClosed(factory, project_id):
    """Read lifecycle state. @param factory [DBFactory]; project_id [int] Project identity."""
    return factory.scheme.projectClosed(project_id)


def setProjectClosed(factory, project_id, closed):
    """Change lifecycle state. @param factory [DBFactory]; project_id [int]; closed [bool]."""
    factory.scheme.setProjectClosed(project_id, closed)


def projectById(factory, project_id):
    """Resolve a current project card for application launching.

    @param factory [DBFactory] Active catalog; project_id [int, None] Selected internal identity.
    @return [Project, None] Existing card, or None for an empty/deleted selection.
    """
    from ElProjList import Project
    if project_id is None:
        return None
    return next((Project(*row) for row in factory.scheme.loadProjectRows() if row[0] == project_id), None)


def setProjectReserved(factory, project_id, reserved):
    """Change reservation state. @param factory [DBFactory]; project_id [int]; reserved [bool]."""
    factory.scheme.setProjectReserved(project_id, reserved)


def reservedComponents(factory, project_id):
    """Read the matched positions actually included in a project's stock reservation.

    @param factory [DBFactory] Active catalog; project_id [int] Imported project identity.
    @return [set[int]] Reserved confirmed component identities, excluding unmatched demand snapshots.
    """
    return factory.scheme.reservedProjectComponents(project_id)


def projectFullyReserved(factory, project_id):
    """Read whether all eligible confirmed positions are reserved.

    @param factory [DBFactory] Active catalog; project_id [int] Imported project.
    @return [bool] True enables release-all; False enables reserve-all.
    """
    return factory.scheme.projectFullyReserved(project_id)


def setComponentReserved(factory, component_id, reserved):
    """Change one matched component's stock reservation.

    @param factory [DBFactory] Active catalog; component_id [int] Imported position.
    @param reserved [bool] True reserves this position, False releases it.
    @return [None] Persist the change atomically through the schema layer.
    """
    factory.scheme.setProjectComponentReserved(component_id, reserved)


def setComponentIgnored(factory, component_id, ignored):
    """Set a project's local ignore flag. @param factory [DBFactory]; component_id [int]; ignored [bool]."""
    factory.scheme.setProjectComponentIgnored(component_id, ignored)


def setComponentDnp(factory, component_id, dnp):
    """Persist a manual local DNP edit through the schema layer.

    @param factory [DBFactory] Active catalog; component_id [int] Imported position; dnp [bool] DNP flag.
    @return [None] Reconcile existing reservation membership without automatically adding the edited row.
    """
    factory.scheme.setProjectComponentDnp(component_id, dnp)


def groupedPurchases(factory):
    """Combine purchase snapshots by stock card or unmatched component requirements.

    @param factory [DBFactory] Active catalog.
    @return [list[dict]] Totals with source rows retained for project/component provenance.
    """
    import json
    groups = {}
    for source in factory.scheme.loadPurchaseRows():
        properties = factory.scheme._requirementProperties(source['properties_json'])
        key = ('part', source['part_id']) if source['part_id'] is not None else (
            'unmatched', source['kind'] or '', source['value_raw'] or '', source['footprint'] or '',
            source['model'] or '', json.dumps(properties, ensure_ascii=False, sort_keys=True))
        if key not in groups:
            row = dict(source)
            row.update(quantity=0, sources=[], properties=properties, group_key=key)
            if source['part_id'] is not None:
                row['value_raw'] = ' '.join(str(source[name]) for name in ('catalog_value', 'catalog_units')
                                          if source[name] is not None and str(source[name]).strip())
                row['footprint'] = source['catalog_package'] or ''
                row['model'] = source['part_num'] or source['device_code'] or source['model'] or ''
            groups[key] = row
        row = groups[key]
        row['quantity'] += source['quantity']
        row['sources'].append(source)
    result = list(groups.values())
    logger.debug('Grouped purchases: groups=%s quantity=%s', len(result),
                 sum(row['quantity'] for row in result))
    return result
