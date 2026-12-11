import ast
import unittest
from pathlib import Path
from handoff.animation.comparison import display_sensitivity, stored_sensitivity, perceptual_thresholds
from handoff.branding import VERSION_INFO
from handoff.runtime.paths import PACKAGE_ROOT

class CentredSensitivity(unittest.TestCase):
    def test_anchors_and_policy(self):
        self.assertEqual([display_sensitivity(x) for x in (0,25,100)], [0,50,100])
        self.assertEqual(stored_sensitivity(50),25)
        self.assertEqual(perceptual_thresholds(stored_sensitivity(50)),perceptual_thresholds(25))
        for n in range(1001):
            old=n/10
            restored=stored_sensitivity(display_sensitivity(old))
            self.assertAlmostEqual(old,restored,places=10)
            for k,v in perceptual_thresholds(old).items():
                self.assertAlmostEqual(v,perceptual_thresholds(restored)[k],places=10)
    def test_literal_version_matches_branding(self):
        tree=ast.parse((PACKAGE_ROOT/'__init__.py').read_text())
        info=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='bl_info' for t in n.targets))
        self.assertEqual(info['version'],VERSION_INFO)
        import json
        manual=PACKAGE_ROOT/'manual'
        for chapter in json.loads((manual/'contents.json').read_text()):
            self.assertIn('version '+'.'.join(map(str,VERSION_INFO)),(manual/chapter['file']).read_text(),chapter['file'])
    def test_scheduler_gate_and_controls(self):
        from types import SimpleNamespace as NS
        tree=ast.parse((PACKAGE_ROOT/'__init__.py').read_text())
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_scheduler_developer_enabled')
        ns={};exec(compile(ast.Module(body=[fn],type_ignores=[]),'gate','exec'),ns)
        gate=ns[fn.name]
        self.assertFalse(gate(NS()))
        self.assertFalse(gate(NS(preferences=NS(view=NS(show_developer_ui=False)))))
        self.assertTrue(gate(NS(preferences=NS(view=NS(show_developer_ui=True)))))

    def test_native_sensitivity_storage_and_one_time_migration(self):
        tree=ast.parse((PACKAGE_ROOT/'__init__.py').read_text())
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='SequenceSettings')
        prop=next(n.annotation for n in cls.body if isinstance(n,ast.AnnAssign) and n.target.id=='sequence_sensitivity_display')
        kw={x.arg:x.value for x in prop.keywords}
        self.assertEqual(ast.literal_eval(kw['default']),50.0)
        self.assertNotIn('get',kw); self.assertNotIn('set',kw)
        self.assertFalse(any(isinstance(n,ast.ClassDef) and n.name=='OT_reset_frame_sensitivity' for n in tree.body))
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_migrate_sequence_sensitivity')
        ns={'__package__':'handoff'}; exec(compile(ast.Module(body=[fn],type_ignores=[]),'migration','exec'),ns)
        migrate=ns[fn.name]
        class Policy(dict):
            @property
            def sequence_sensitivity_display(self): return self.get('sequence_sensitivity_display',50.0)
            @sequence_sensitivity_display.setter
            def sequence_sensitivity_display(self,value): self['sequence_sensitivity_display']=value
        for previous in (0,24.7,25,62.5,100):
            policy=Policy(sequence_tolerance=previous)
            self.assertTrue(migrate(policy))
            self.assertAlmostEqual(stored_sensitivity(policy.sequence_sensitivity_display),previous)
            self.assertNotIn('sequence_tolerance',policy)
            del policy['sequence_sensitivity_display']
            self.assertFalse(migrate(policy)); self.assertEqual(policy.sequence_sensitivity_display,50)
        self.assertFalse(migrate(Policy()))
        policy=Policy(sequence_tolerance=20,sequence_sensitivity_display=75)
        self.assertTrue(migrate(policy)); self.assertEqual(policy.sequence_sensitivity_display,75)
