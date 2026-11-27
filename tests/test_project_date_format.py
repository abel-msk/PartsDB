"""Project timestamps use interface-language formatting without changing stored ISO values."""
import unittest
from unittest import mock
from PyQt6.QtCore import QDateTime, QLocale, Qt
from ElTranslations import LanguageManager
from ElWindowTexts import projectImportDateText
from tests.qt_support import application

app = application()


class ProjectDateFormatTests(unittest.TestCase):
    """Check Qt locale formats, region selection and legacy timestamp handling."""

    def test_russian_and_english_formats(self):
        """Render a timezone-free local timestamp in the selected language's standard short format."""
        source = '2026-11-27T14:05:00'
        self.assertEqual(projectImportDateText(source, QLocale('ru_RU')), '27.11.2026 14:05')
        english = projectImportDateText(source, QLocale('en_US')).replace('\u202f', ' ').replace('\xa0', ' ')
        self.assertEqual(english, '11/27/26 2:05 PM')
        self.assertEqual(projectImportDateText(source, QLocale('en_GB')), '27/11/2026 14:05')

    def test_stored_utc_and_offsets_are_converted_to_local_time(self):
        """Format equivalent timestamps identically regardless of their source timezone and millisecond spelling."""
        locale = QLocale('ru_RU')
        source = '2026-11-27T11:05:00.000Z'
        expected = locale.toString(QDateTime.fromString(source, Qt.DateFormat.ISODateWithMs).toLocalTime(),
                                   QLocale.FormatType.ShortFormat)
        self.assertEqual(projectImportDateText(source, locale), expected)
        self.assertEqual(projectImportDateText('2026-11-27T14:05:00+03:00', locale), expected)
        self.assertEqual(projectImportDateText('2026-11-27T11:05:00Z', locale), expected)

    def test_absent_and_legacy_values(self):
        """Keep empty-date markers and avoid losing unparseable legacy values."""
        for value in (None, '', '--'):
            self.assertEqual(projectImportDateText(value, QLocale('ru_RU')), '--')
        self.assertEqual(projectImportDateText('legacy date', QLocale('en_US')), 'legacy date')

    def test_explicit_language_overrides_system_locale(self):
        """Use the selected Russian language even on an English system."""
        manager = LanguageManager(app, None)
        manager.language, manager.preference = 'ru', 'ru'
        with mock.patch('ElTranslations.QLocale.system', return_value=QLocale('en_GB')):
            self.assertEqual(manager.locale().name(), 'ru_RU')
        manager.deleteLater()

    def test_system_preference_retains_region_and_unsupported_language_falls_back(self):
        """Preserve a supported system region, while following the effective English fallback elsewhere."""
        manager = LanguageManager(app, None)
        manager.language, manager.preference = 'en', 'system'
        with mock.patch('ElTranslations.QLocale.system', return_value=QLocale('en_GB')):
            self.assertEqual(manager.locale().name(), 'en_GB')
        with mock.patch('ElTranslations.QLocale.system', return_value=QLocale('de_DE')):
            self.assertEqual(manager.locale().name(), 'en_US')
        manager.deleteLater()
