"""Group component requirements independently of their graphical symbols."""
import json
import unittest

from ElData.ElDBDataProj import groupedComponents


class ProjectGroupingTests(unittest.TestCase):
    """Check quantity and member preservation with otherwise identical capacitor rows."""

    def component(self, reference, symbol_id, **changes):
        """Build an imported requirement. @param reference, symbol_id [str]; changes [dict] Overrides.

        @return [dict] Independent source row with one instance.
        """
        return dict(external_id=reference, reference=reference, kind='capacitor',
                    value_raw='220nF', footprint='C_0805', model=None, symbol_id=symbol_id,
                    on_board=1, dnp=0, in_bom=1, properties_json='{}', **changes)

    def test_different_symbols_merge_and_preserve_member_identities(self):
        """Combine C10 and C12 while keeping source IDs, references and quantities."""
        rows = [self.component('C10', 'Device:C'), self.component('C12', 'Device:C_Small')]
        grouped = groupedComponents(rows)
        self.assertEqual(len(grouped), 1)
        self.assertEqual(grouped[0]['reference'], 'C10, C12')
        self.assertEqual(grouped[0]['quantity'], 2)
        properties = json.loads(grouped[0]['properties_json'])
        self.assertEqual(properties['source_external_ids'], ['C10', 'C12'])
        self.assertEqual(properties['source_references'], ['C10', 'C12'])
        self.assertEqual(groupedComponents(grouped), grouped)
        self.assertNotIn('quantity', rows[0])

    def test_electrical_identity_and_assembly_flags_still_separate_groups(self):
        """Keep different requirements apart even when symbols differ."""
        for field, value in [('kind', 'other'), ('value_raw', '100nF'),
                             ('footprint', 'C_0603'), ('model', 'Different'),
                             ('on_board', 0), ('dnp', 1)]:
            with self.subTest(field=field):
                first = self.component('C10', 'Device:C')
                second = self.component('C12', 'Device:C_Small')
                second[field] = value
                self.assertEqual(len(groupedComponents([first, second])), 2)
