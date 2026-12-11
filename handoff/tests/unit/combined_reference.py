import unittest
from pathlib import Path
from handoff.core.layers import prepared_entries


class CombinedReference(unittest.TestCase):
    """Artist report 2026-12-09: Combined was hidden in the animated PSD, visible in the still PSD."""

    def entries(self, **kwargs):
        inputs = [({'name': 'Combined', 'collection_path': ''}, Path('c.png')),
                  ({'name': 'Combined', 'collection_path': 'FX'}, Path('fx.png')),
                  ({'name': 'Shine', 'collection_path': 'FX'}, Path('s.png'))]
        return prepared_entries(inputs, True, **kwargs)

    def test_top_level_combined_is_a_hidden_reference_everywhere(self):
        flags = [item['flags'] for item in self.entries()]
        self.assertIn('ref', flags[0])
        self.assertNotIn('ref', flags[1])
        self.assertNotIn('ref', flags[2])

    def test_policy_can_be_turned_off(self):
        self.assertNotIn('ref', self.entries(combined_reference=False)[0]['flags'])


if __name__ == '__main__':
    unittest.main()
