"""Compare shared placeholder modifiers directly with Python re.sub semantics."""
import re
import unittest
from ElTemplates import expandTemplate, templateArguments


class TemplateTests(unittest.TestCase):
    """Verify variable expansion and quoted argv handling without launching applications."""

    def test_variables_and_substitution_values_are_not_expanded_recursively(self):
        """Expand every supplied key once and preserve unknown placeholders.

        @return [None] Keep braces and regex characters in supplied values literal.
        """
        self.assertEqual(expandTemplate('{file}|{url}|{order_id}|{missing}',
                                        {'file': '{url}', 'url': 'https://example.com', 'order_id': '001'}),
                         '{url}|https://example.com|001|{missing}')

    def test_space_removal_matches_re_sub_for_every_variable(self):
        """Check the exact s/ // modifier on file, URL and external order numbers.

        @return [None] Remove every ordinary space while keeping tabs like re.sub.
        """
        value = ' 00 12 A B \t '
        for key in ('file', 'url', 'order_id'):
            with self.subTest(key=key):
                self.assertEqual(expandTemplate('{' + key + ':s/ //}', {key: value}), re.sub(r' ', '', value))

    def test_regex_patterns_replacements_and_quantifier_braces_match_re_sub(self):
        """Check captures, backreferences, named groups, inline flags and empty matches.

        @return [None] Follow Python regex and replacement rules exactly.
        """
        cases = [
            (r'(\d{2})', r'ID-\1', 'AB 12 34'),
            (r'(?P<word>\w+)', r'[\g<word>]', 'first second'),
            (r'(?i)a', 'X', 'Aa aB'),
            (r'\s+', '-', 'a \t b\n c'),
            ('^|$', '_', '123'),
            ('a', r'\\', 'a a'),
        ]
        for pattern, replacement, value in cases:
            with self.subTest(pattern=pattern, replacement=replacement):
                template = '{order_id:s/' + pattern + '/' + replacement + '/}'
                self.assertEqual(expandTemplate(template, {'order_id': value}), re.sub(pattern, replacement, value))

    def test_delimiters_and_chained_modifiers(self):
        """Support the requested backslash delimiter, escaped separators and chaining.

        @return [None] Apply substitutions in their written order.
        """
        self.assertEqual(expandTemplate(r'{order_id:s\a\b\}', {'order_id': 'aaa AB'}), 'bbb AB')
        self.assertEqual(expandTemplate(r'{file:s/a\/b/x/}', {'file': 'a/b a/b'}), 'x x')
        self.assertEqual(expandTemplate(r'{url:s#https://#http://#}', {'url': 'https://example.com'}), 'http://example.com')
        self.assertEqual(expandTemplate('{order_id:s/ //:s/a/b/}', {'order_id': 'a a 1'}), 'bb1')

    def test_invalid_regex_and_replacement_match_re_sub_errors(self):
        """Expose invalid patterns and invalid group references without starting processes.

        @return [None] Raise the same error class and message as re.sub.
        """
        for pattern, replacement in [('[', 'x'), ('a', r'\2'), ('a', r'\q')]:
            with self.subTest(pattern=pattern, replacement=replacement):
                try:
                    re.sub(pattern, replacement, 'abc')
                except re.error as expected:
                    with self.assertRaises(type(expected)) as actual:
                        expandTemplate('{file:s/' + pattern + '/' + replacement + '/}', {'file': 'abc'})
                    self.assertEqual(str(actual.exception), str(expected))

    def test_invalid_modifier_syntax(self):
        """Reject incomplete substitutions and unsupported modifier names.

        @return [None] Report errors instead of leaving partially applied modifiers.
        """
        for template in ('{file:x/a/b/}', '{file:s/a/b}', '{file:s/a/b/', '{file:saab}', '{file:s a b }'):
            with self.subTest(template=template), self.assertRaises(ValueError):
                expandTemplate(template, {'file': 'abc'})

    def test_arguments_keep_regex_spaces_and_expanded_quotes_inside_one_argument(self):
        """Parse command quoting without splitting modifier patterns or interpolated values.

        @return [None] Prevent spaces, quotes and shell punctuation from becoming new arguments.
        """
        filename = '/tmp/My "quoted" project; $(example)/file.kicad_pro'
        arguments = templateArguments(r'--file "{file}" --url={url:s/ //} --order {order_id:s/(\d+)/ID-\1/}',
                                      {'file': filename, 'url': 'https://example.com/a b', 'order_id': '123'})
        self.assertEqual(arguments, ['--file', filename, '--url=https://example.com/ab', '--order', 'ID-123'])
