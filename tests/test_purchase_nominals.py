"""Preserve project-scale purchase nominal fields while storing separate reduced SI values."""
import tempfile
import unittest
from pathlib import Path

from ElData.ElDBScheme import DBFactory
from ElData.ElDBDataUnits import UnitsDataStore
from tests.qt_support import application

app = application()


class PurchaseNominalTests(unittest.TestCase):
    """Exercise original-scale nominal parsing and SI normalization on temporary databases.

    @attr factory [DBFactory] Disposable catalog.
    @attr store [UnitsDataStore] SI references and reduced-value calculation.
    @attr capacitor [Type] Destination section with farad-based SI references.
    @attr resistor [Type] Destination section with ohm-based SI references.
    """

    def setUp(self):
        """Create sections and project data access without reading the personal stock database.

        @return [None] Register temporary file and database cleanup.
        """
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.factory = DBFactory(str(Path(folder.name) / 'purchases.sqlite'))
        self.addCleanup(self.factory.disconnect)
        self.store = UnitsDataStore(self.factory.scheme)
        self.capacitor = self.factory.appendType('Capacitors', None, 2)
        self.resistor = self.factory.appendType('Resistors', None, 3)
        for section in (self.capacitor, self.resistor):
            headers = section.refreshHeaders()
            for field in ('value', 'units'):
                headers[field]['hidden'] = False
                headers[field]['is_key'] = True
                headers[field]['auto_si'] = field == 'units'
                headers[field].save()



    def test_parse_original_prefixes_and_calculate_reduced_values_separately(self):
        """Check capacitance prefixes, comma decimals, micro glyphs and resistor notation.

        @return [None] Keep displayed/saved magnitudes in the original unit scale.
        """
        cases = [
            (self.capacitor, '100nF', '0.0000001', 'F', ('100', 'nF'), 1e-7),
            (self.capacitor, '0.1uF', '0.0000001', 'F', ('0.1', 'uF'), 1e-7),
            (self.capacitor, '100n', '0.0000001', 'F', ('100', 'nF'), 1e-7),
            (self.capacitor, '4,7µF', '0.0000047', 'F', ('4,7', 'µF'), 4.7e-6),
            (self.capacitor, '1мкФ', '0.000001', 'F', ('1', 'мкФ'), 1e-6),
            (self.resistor, '4k7', '4700', 'ohm', ('4.7', 'k'), 4700),
            (self.resistor, '10k', '10', 'kR', ('10', 'kR'), 10000),
            (self.resistor, '10mR', '0.01', 'ohm', ('10', 'mR'), 0.01),
            (self.resistor, '10M', '10000000', 'ohm', ('10', 'M'), 1e7),
        ]
        for section, raw, value, unit, expected, reduced in cases:
            with self.subTest(raw=raw):
                pair = self.store.projectNominal(dict(value_raw=raw, nominal_value=value, nominal_unit=unit), section.recId)
                self.assertEqual(pair, expected)
                normalized = self.store.normalizePart(dict(type_id=section.recId, value=pair[0], units=pair[1]))
                self.assertEqual((normalized['value'], normalized['units']), expected)
                self.assertAlmostEqual(normalized['reduced_val'], reduced)
