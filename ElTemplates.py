"""Expand named variables and re.sub modifiers in text and application arguments."""
import re
import shlex
import sys

import ElCommon
from ElConstants import TEMPLATE_VARIABLE_PATTERN

logger = ElCommon.setLogger(__name__)


def _substitutionField(source, position, delimiter):
    """Read a pattern or replacement up to its unescaped delimiter.

    @param source [str] Complete template.
    @param position [int] First character of the field.
    @param delimiter [str] Single substitution separator, including backslash.
    @return [tuple[str, int]] Decoded field and position after its separator.
    """
    result = []
    while position < len(source):
        char = source[position]
        if char == '\\':
            following = source[position + 1:position + 2]
            if following == delimiter:
                result.append(delimiter)
                position += 2
                continue
            if delimiter == '\\':
                return ''.join(result), position + 1
            if following:
                result.extend((char, following))
                position += 2
                continue
        if char == delimiter:
            return ''.join(result), position + 1
        result.append(char)
        position += 1
    raise ValueError('Unterminated substitution modifier')


def _variables(source):
    """Parse placeholder spans without interpreting regex braces as template syntax.

    @param source [str] Template with placeholders like {file} or {order_id:s/ //}.
    @return [list[tuple]] Start/end offsets, variable name and ordered (pattern, replacement) pairs.
    """
    spans = []
    position = 0
    while position < len(source):
        if source[position] != '{':
            position += 1
            continue
        start = position
        match = re.match(TEMPLATE_VARIABLE_PATTERN, source[position + 1:])
        if not match:
            position += 1
            continue
        key = match.group()
        position += 1 + len(key)
        if source[position:position + 1] not in (':', '}'):
            continue
        modifiers = []
        while source[position:position + 1] == ':':
            if source[position + 1:position + 2] != 's':
                raise ValueError('Unknown template modifier')
            delimiter = source[position + 2:position + 3]
            if not delimiter or delimiter.isalnum() or delimiter.isspace() or delimiter in '{}':
                raise ValueError('Invalid substitution delimiter')
            pattern, position = _substitutionField(source, position + 3, delimiter)
            replacement, position = _substitutionField(source, position, delimiter)
            modifiers.append((pattern, replacement))
        if source[position:position + 1] != '}':
            raise ValueError('Unterminated template variable')
        position += 1
        spans.append((start, position, key, modifiers))
    return spans


def _value(source, span, values):
    """Expand one parsed placeholder; preserve unknown variables for compatibility.

    @param source [str] Original template.
    @param span [tuple] Parsed start, end, variable name and substitution pairs.
    @param values [Mapping[str, object]] Named variable values, converted to text.
    @return [str] Expanded value with sequential re.sub transformations.
    """
    start, end, key, modifiers = span
    if key not in values:
        return source[start:end]
    value = str(values[key])
    for pattern, replacement in modifiers:
        value = re.sub(pattern, replacement, value)
    return value


def expandTemplate(source, values):
    """Replace named variables and apply each variable's optional substitutions.

    @param source [str] Template containing {key} and {key:s/pattern/replacement/}.
    @param values [Mapping[str, object]] All available key/value pairs.
    @return [str] Expanded text; unknown keys stay unchanged, invalid syntax or regex raises ValueError/re.error.
    """
    result = []
    previous = 0
    for span in _variables(source):
        start, end, key, modifiers = span
        result.extend((source[previous:start], _value(source, span, values)))
        previous = end
    result.append(source[previous:])
    logger.debug('Expanded template: available_keys=%s', sorted(values))
    return ''.join(result)


def _windowsArguments(source):
    """Split argument text using Microsoft C runtime quote and backslash rules.

    @param source [str] Argument template with placeholders already protected.
    @return [list[str]] Arguments preserving Windows paths, literal quotes and empty arguments.
    """
    arguments = []
    position = 0
    while position < len(source):
        while position < len(source) and source[position] in ' \t':
            position += 1
        if position == len(source):
            break
        value = []
        quoted = False
        while position < len(source):
            if source[position] in ' \t' and not quoted:
                break
            backslashes = 0
            while position < len(source) and source[position] == '\\':
                backslashes += 1
                position += 1
            if position < len(source) and source[position] == '"':
                value.append('\\' * (backslashes // 2))
                if backslashes % 2:
                    value.append('"')
                elif quoted and source[position + 1:position + 2] == '"':
                    value.append('"')
                    position += 1
                else:
                    quoted = not quoted
                position += 1
            else:
                value.append('\\' * backslashes)
                if position == len(source) or (source[position] in ' \t' and not quoted):
                    break
                value.append(source[position])
                position += 1
        arguments.append(''.join(value))
    return arguments


def templateArguments(source, values, platform=None):
    """Parse quoted arguments while keeping placeholders and expanded values indivisible.

    @param source [str] Argument template with platform-specific quotes; no shell is executed.
    @param values [Mapping[str, object]] Available substitutions.
    @param platform [str, None] sys.platform value; win32 uses Windows quoting, others use POSIX quoting.
    @return [list[str]] Arguments preserving spaces, quotes and regex backslashes inside variables.
    """
    if '\0' in source:
        raise ValueError('NUL is not allowed in argument templates')
    protected = []
    replacements = {}
    previous = 0
    for number, span in enumerate(_variables(source)):
        start, end, key, modifiers = span
        marker = '\0' + str(number) + '\0'
        protected.extend((source[previous:start], marker))
        replacements[marker] = _value(source, span, values)
        previous = end
    protected.append(source[previous:])
    platform = sys.platform if platform is None else platform
    protected = ''.join(protected)
    arguments = _windowsArguments(protected) if platform == 'win32' else shlex.split(protected)
    for index, argument in enumerate(arguments):
        # Replace markers in one pass, so substituted values are never expanded again.
        arguments[index] = re.sub(r'\x00\d+\x00', lambda match: replacements[match.group()], argument)
    logger.debug('Built template arguments: count=%s available_keys=%s', len(arguments), sorted(values))
    return arguments


def templateVariables(source):
    """Return referenced names, including names with substitution modifiers.

    @param source [str] Input template.
    @return [set[str]] Referenced placeholder names; malformed templates raise ValueError.
    """
    return {span[2] for span in _variables(source)}
