"""Data access for project table layouts, grouped imports, matches and reservations."""
import ElCommon


logger = ElCommon.setLogger(__name__)


def columnWidths(factory, table_name):
    """Read saved minimum widths. @param factory [DBFactory]; table_name [str] table identifier."""
    return factory.scheme.loadProjectColumnWidths(table_name)


def saveColumnWidths(factory, table_name, widths):
    """Save user widths. @param factory [DBFactory]; table_name [str]; widths [dict[str,int]] positive pixels."""
    factory.scheme.saveProjectColumnWidths(table_name, widths)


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
    """Save one complete matching snapshot through the schema layer.

    @param factory [DBFactory] Catalog used for this pass.
    @param project_id [int] Imported project identity.
    @param results [list[tuple[dict, tuple[int]]]] Original rows and their candidate identities.
    @return [int] Newly confirmed unique matches; existing links are retained.
    """
    return factory.scheme.saveAutomaticMatches(project_id, results)


def projectReserved(factory, project_id):
    """Read reservation state. @param factory [DBFactory]; project_id [int] project identity."""
    return factory.scheme.projectReserved(project_id)


def setProjectReserved(factory, project_id, reserved):
    """Change reservation state. @param factory [DBFactory]; project_id [int]; reserved [bool]."""
    factory.scheme.setProjectReserved(project_id, reserved)


def setComponentIgnored(factory, component_id, ignored):
    """Set a project's local ignore flag. @param factory [DBFactory]; component_id [int]; ignored [bool]."""
    factory.scheme.setProjectComponentIgnored(component_id, ignored)
