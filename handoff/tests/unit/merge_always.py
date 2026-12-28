""".merge merges whatever Use Groups says; a Grease Pencil only .merge stays Grease Pencil."""
import unittest

import numpy as np

from handoff.core.layers import build_stack, prepared_entries
from handoff.core.merge import collapse_merged_groups


def entry(name, collection, gp=False):
    return ({'name': name, 'collection_path': collection, **({'gp_render_source': {'object': name}} if gp else {})}, name)


def names(stack):
    return [(child['kind'], child['name']) for child in stack['children']]


class MergeAlways(unittest.TestCase):
    def pixels(self, item):
        return np.ones((4, 4, 4), np.float32)

    def test_use_groups_off_still_merges(self):
        items = prepared_entries([entry('TrimA', 'Art/Trim.merge'), entry('TrimB', 'Art/Trim.merge'), entry('Body', 'Art')], False)
        stack = collapse_merged_groups(build_stack(items), self.pixels, (4, 4), logger=lambda *a: None)
        self.assertEqual(names(stack), [('layer', 'Trim'), ('layer', 'Body')])

    def test_grease_pencil_only_merge_stays_grease_pencil(self):
        items = prepared_entries([entry('InkA', 'Ink.merge', gp=True), entry('InkB', 'Ink.merge', gp=True)], True)
        stack = collapse_merged_groups(build_stack(items), self.pixels, (4, 4), logger=lambda *a: None)
        self.assertEqual(names(stack), [('group', 'Ink')])
        self.assertEqual([c['name'] for c in stack['children'][0]['children']], ['InkA', 'InkB'])

    def test_mixed_merge_is_baked_and_raster_formats_always_bake(self):
        mixed = prepared_entries([entry('Line', 'Mix.merge', gp=True), entry('Box', 'Mix.merge')], True)
        self.assertEqual(names(collapse_merged_groups(build_stack(mixed), self.pixels, (4, 4), logger=lambda *a: None)), [('layer', 'Mix')])
        ink = prepared_entries([entry('InkA', 'Ink.merge', gp=True), entry('InkB', 'Ink.merge', gp=True)], True)
        self.assertEqual(names(collapse_merged_groups(build_stack(ink), self.pixels, (4, 4), logger=lambda *a: None, keep_gp=False)), [('layer', 'Ink')])


if __name__ == '__main__':
    unittest.main()
