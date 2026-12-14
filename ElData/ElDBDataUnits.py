"""Reference data for the units and basic component type editor."""
import ElCommon
import math

from .ElDBScheme import DBScheme


logger = ElCommon.setLogger(__name__)


class UnitsDataStore:
    """Read and validate reference data for the units and basic type editor.

    @attr scheme [DBScheme] Borrowed active scheme; this store does not own its connection."""

    def __init__(self, database):
        """Borrow the active database schema without opening another connection.

        @param database [DBScheme, sqlite3.Connection] Connected database scheme or borrowed SQLite handle.
        @return [None] No value is returned."""
        self.scheme = DBScheme.using(database)

    def units(self):
        """Read persisted units ordered by ID.

        @return [list[tuple]] Rows: id, name, name_ru, marker, marker_ru, multiply, base_unit_id."""
        return self.scheme.loadSiUnits()

    def basicTypes(self):
        """Read persisted basic component types ordered by ID.

        @return [list[tuple]] Rows: id, name, designator, icon, base_unit_id, alias_of_id."""
        return self.scheme.loadUnitBasicTypes()

    def aliases(self):
        """Read alternate SI spellings without duplicating dimension or multiplier data.

        @return [dict[int, tuple[str]]] Unit IDs mapped to editable aliases.
        """
        return self.scheme.loadSiUnitAliases()

    def save(self, units, basic_types, aliases=None):
        """Validate and commit both edited reference lists atomically.

        English unit names and markers must be ASCII. Decimal multipliers may use a dot
        or comma. Invalid values raise ValueError; database failures leave both tables unchanged.

        @param units [list[tuple]] Rows of id, nonempty English/Russian names and markers, positive finite multiplier and optional base unit ID.
        @param aliases [dict[int, list[str]], None] Alternate unit spellings; None preserves the saved list.
        @param basic_types [list[tuple]] Rows of id, nonempty name, designator, optional icon, base unit ID and alias target ID; new IDs are None or negative. Five-field legacy rows imply no alias.
        @return [None] No value is returned."""
        cleaned_units = []
        for record_id, name, name_ru, marker, marker_ru, multiply, base_unit_id in units:
            values = tuple(str(value).strip() for value in (name, name_ru, marker, marker_ru))
            if not all(values):
                raise ValueError('Unit names and markers must not be empty')
            if not values[0].isascii() or not values[2].isascii():
                raise ValueError('English unit names and markers must use ASCII characters')
            try:
                factor = float(str(multiply).replace(',', '.'))
            except ValueError as exc:
                raise ValueError('The multiplier must be a finite number greater than zero') from exc
            if not math.isfinite(factor) or factor <= 0:
                raise ValueError('The multiplier must be a finite number greater than zero')
            cleaned_units.append((record_id, *values, factor, base_unit_id))
        cleaned_types = []
        for record in basic_types:
            record_id, name, designator, icon, base_unit_id, alias_of_id = (*record, None) if len(record) == 5 else record
            if not name.strip():
                raise ValueError('Basic type names must not be empty')
            cleaned_types.append((record_id, name.strip(), designator.strip(), icon or None, base_unit_id, alias_of_id))
        bases = {row[0] for row in cleaned_units if row[0] is not None and row[5] == 1 and row[6] is None}
        for record_id, *_, factor, base_unit_id in cleaned_units:
            if factor == 1:
                if base_unit_id is not None:
                    raise ValueError('A base unit must not reference another unit')
            elif base_unit_id not in bases:
                raise ValueError('Select an existing base unit with multiplier 1 for each prefixed unit')
        canonical_ids = {row[0] for row in cleaned_types if row[0] is not None and row[5] is None}
        for record_id, _, _, _, base_unit_id, alias_of_id in cleaned_types:
            if alias_of_id is not None and (alias_of_id == record_id or alias_of_id not in canonical_ids):
                raise ValueError('An alias must reference another existing non-alias type')
            if base_unit_id is not None and base_unit_id not in bases:
                raise ValueError('A basic type may reference only a base unit with multiplier 1')
        cleaned_aliases = None
        if aliases is not None:
            identifiers = {row[0] for row in cleaned_units if row[0] is not None}
            if not set(aliases) <= identifiers:
                raise ValueError('An SI alias must reference an existing or pending unit')
            cleaned_aliases = {}
            for unit_id, markers in aliases.items():
                if not isinstance(markers, (list, tuple)) or any(not isinstance(marker, str) for marker in markers):
                    raise ValueError('SI aliases must be a list of nonempty spellings')
                stripped = tuple(marker.strip() for marker in markers)
                if any(not marker for marker in stripped):
                    raise ValueError('SI aliases must be a list of nonempty spellings')
                cleaned_aliases[unit_id] = tuple(dict.fromkeys(stripped))
        self.scheme.saveUnitReferences(cleaned_units, cleaned_types, cleaned_aliases)

    def sectionUnits(self, type_id):
        """Resolve a section's canonical basic type to its SI dimension and scaled units.

        @param type_id [int] Catalog section ID.
        @return [tuple[tuple, list[tuple]]] Base SI row and related rows, or (None, []).
        """
        types = {row[0]: row for row in self.basicTypes()}
        basic_id = self.scheme.getBasicTypeId(type_id)
        seen = set()
        while basic_id in types and basic_id not in seen:
            seen.add(basic_id)
            basic = types[basic_id]
            if basic[5] is None:
                break
            basic_id = basic[5]
        else:
            return None, []
        units = self.units()
        base = next((row for row in units if row[0] == basic[4]), None)
        return (base, [row for row in units if row[0] == base[0] or row[6] == base[0]]) if base else (None, [])

    @staticmethod
    def markerTranslations(units, aliases):
        """Index known spellings by their localized SI symbols without database writes.

        @param units [list[tuple]] SI rows in units() order.
        @param aliases [dict[int, tuple[str]]] Alternate symbols by unit ID.
        @return [dict[str, tuple[str, str]]] Known spelling mapped to English/Russian symbols.
        """
        result = {}
        for unit in units:
            markers = (unit[3], unit[4] or unit[3])
            for spelling in (*unit[1:5], *aliases.get(unit[0], ())):
                if spelling:
                    result[spelling] = markers
        from ElConstants import CATALOG_UNIT_SPELLINGS
        for spelling, canonical in CATALOG_UNIT_SPELLINGS.items():
            if canonical in result:
                result[spelling] = result[canonical]
        return result

    @staticmethod
    def displayMarker(value, translations, language):
        """Localize a known symbol, falling back to English or retaining unknown text.

        @param value [str, None] Saved spelling.
        @param translations [dict[str, tuple[str, str]]] Cached symbol translations.
        @param language [str] Language code, optionally including a region.
        @return [str, None] Localized symbol; unsupported languages use English.
        """
        markers = translations.get(str(value).strip())
        if markers is None:
            return value
        return markers[1] if str(language).replace('_', '-').split('-')[0].lower() == 'ru' else markers[0]

    def projectNominal(self, source, type_id):
        """Recover a project's original numeric value and SI prefix for a purchase draft.

        @param source [dict] First purchase source with value_raw and optional normalized nominal fields.
        @param type_id [int] Destination section supplying the SI dimension and recognized spellings.
        @return [tuple[str, str], None] Original-scale value/unit pair; None when no SI pair is available.
        """
        import re
        from decimal import Decimal, InvalidOperation
        from ElConstants import (PURCHASE_NOMINAL_PATTERN, PURCHASE_EMBEDDED_NOMINAL_PATTERN,
                                 MATCHING_SYMBOL_TRANSLATION, SI_PREFIXES)
        base, units = self.sectionUnits(type_id)
        if base is None:
            return None
        raw = str(source.get('value_raw') or '').strip()
        nominal_value = source.get('nominal_value')
        nominal_unit = str(source.get('nominal_unit') or '').strip()
        fallback = ((str(nominal_value), nominal_unit) if nominal_value not in (None, '') else None)
        aliases = self.aliases()
        translation = str.maketrans(MATCHING_SYMBOL_TRANSLATION)
        # The project's declared dimension takes precedence over a manually changed destination section.
        all_units = self.units()
        nominal_marker = nominal_unit.translate(translation)
        declared = [unit for unit in all_units if nominal_marker and nominal_marker.casefold() in
                    {str(name).translate(translation).casefold()
                     for name in (*unit[1:5], *aliases.get(unit[0], ())) if name}]
        dimensions = {unit[6] or unit[0] for unit in declared}
        if len(dimensions) == 1:
            dimension = next(iter(dimensions))
            units = [unit for unit in all_units if (unit[6] or unit[0]) == dimension]
        embedded = re.fullmatch(PURCHASE_EMBEDDED_NOMINAL_PATTERN, raw)
        if embedded:
            number = (embedded[1] or '0') + '.' + embedded[3]
            suffix = embedded[2]
        else:
            match = re.fullmatch(PURCHASE_NOMINAL_PATTERN, raw)
            if match is None:
                return fallback
            number, suffix = match[1], match[2]
        if not suffix:
            return number, nominal_unit
        marker = suffix.translate(translation)
        spellings = {}
        for unit in units:
            names = {str(name).translate(translation) for name in (*unit[1:5], *aliases.get(unit[0], ())) if name}
            prefixes = {prefix for _, _, english, russian, factor in SI_PREFIXES
                        if factor == unit[5] and factor != 1 for prefix in (english, russian)}
            spellings[unit[0]] = names | prefixes
        choices = [unit for unit in units if marker in spellings[unit[0]]]
        if not choices:
            choices = [unit for unit in units if marker.casefold() in
                       {name.casefold() for name in spellings[unit[0]]}]
        if len({unit[5] for unit in choices}) != 1:
            logger.debug('Original purchase unit unresolved: raw=%r section=%s', raw, type_id)
            return fallback
        unit = choices[0]
        full_names = {str(name).translate(translation) for name in (*unit[1:5], *aliases.get(unit[0], ())) if name}
        result_unit = suffix if marker in full_names else unit[3]
        # Retain a supplied original spelling (for example kR) when it represents the same scale.
        nominal_marker = nominal_unit.translate(translation)
        if nominal_marker in full_names and nominal_value not in (None, ''):
            try:
                if Decimal(str(nominal_value).replace(',', '.')) == Decimal(number.replace(',', '.')):
                    result_unit = nominal_unit
            except InvalidOperation:
                pass
        logger.debug('Original purchase nominal: raw=%r value=%s unit=%s section=%s',
                     raw, number, result_unit, type_id)
        return number, result_unit

    def changeOrderSection(self, values, previous_type_id):
        """Switch an order snapshot to the new section's Auto SI dimension.

        @param values [dict] Order snapshot after assigning the destination section.
        @param previous_type_id [int, None] Former catalog section.
        @return [dict] Compatible unit and recalculated base-unit nominal, or free-text values for a non-SI section.
        """
        from .ElDBScheme import Headers
        type_id = values['type_id']
        if not Headers(self.scheme, type_id)['units']['auto_si']:
            return values
        result = dict(values)
        base, units = self.sectionUnits(type_id)
        if base:
            spellings = self.markerTranslations(units, self.aliases())
            marker = str(values.get('units') or '').strip()
            if marker not in spellings:
                result['units'] = base[3]
            result = self.normalizePart(result)
        elif previous_type_id is not None and self.sectionUnits(previous_type_id)[0]:
            result.update(units='', reduced_val=None, reduced_val_units='')
        logger.debug('Order SI section changed: previous=%s section=%s units=%r',
                     previous_type_id, type_id, result.get('units'))
        return result

    def normalizePart(self, values):
        """Calculate reduced nominal fields from a complete stock card's value and unit.

        @param values [dict] Card fields including type_id, value and units.
        @return [dict] Copy with base-unit reduced_val/reduced_val_units for configured SI types.
        """
        from decimal import Decimal, InvalidOperation
        result = dict(values)
        base, units = self.sectionUnits(values['type_id'])
        if base is None:
            return result
        result['reduced_val_units'] = base[3]
        result['reduced_val'] = None
        from ElConstants import CATALOG_UNIT_SPELLINGS, MATCHING_SYMBOL_TRANSLATION
        translation = str.maketrans(MATCHING_SYMBOL_TRANSLATION)
        marker = str(values.get('units') or '').strip()
        marker = CATALOG_UNIT_SPELLINGS.get(marker, marker).translate(translation)
        aliases = self.aliases()
        choices = [unit for unit in units if marker and marker in
                   tuple(str(text).translate(translation) for text in (*unit[1:5], *aliases.get(unit[0], ())))]
        if not choices:
            choices = [unit for unit in units if marker and marker.upper() in
                       [str(text).translate(translation).upper() for text in (*unit[1:5], *aliases.get(unit[0], ()))]]
        if len({unit[5] for unit in choices}) != 1 or values.get('value') in (None, ''):
            logger.debug('Reduced nominal cleared: part=%s value=%r units=%r interpretations=%s',
                         values.get('id'), values.get('value'), values.get('units'), len(choices))
            return result
        try:
            number = Decimal(str(values['value']).replace(',', '.'))
            reduced = number * Decimal(str(choices[0][5]))
            if reduced.is_finite():
                result['reduced_val'] = float(reduced)
        except (InvalidOperation, ValueError, OverflowError):
            logger.debug('Cannot normalize nominal: part=%s value=%r units=%r',
                         values.get('id'), values.get('value'), values.get('units'), exc_info=True)
        logger.debug('Normalized nominal: part=%s value=%r units=%r reduced_val=%r reduced_unit=%s',
                     values.get('id'), values.get('value'), values.get('units'),
                     result['reduced_val'], result['reduced_val_units'])
        return result

    def assignDefaultIcons(self, icon_paths):
        """Explicitly assign installed PNG paths to known existing basic type names.

        @param icon_paths [dict[str, str]] Source icon filenames mapped to installed absolute PNG paths.
        @return [int] Updated type count; missing images and unknown types remain unchanged.
        """
        from ElConstants import BASIC_TYPE_ICON_NAMES
        assignments = [(icon_paths[BASIC_TYPE_ICON_NAMES[row[1]]], row[0])
                       for row in self.scheme.loadBasicTypes() if row[1] in BASIC_TYPE_ICON_NAMES
                       and BASIC_TYPE_ICON_NAMES[row[1]] in icon_paths]
        self.scheme.assignBasicTypeIcons(assignments)
        logger.debug('Assigned basic type PNG paths: types=%s', len(assignments))
        return len(assignments)
