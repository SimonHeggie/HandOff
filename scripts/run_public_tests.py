#!/usr/bin/env python3
"""Run the public subset in the original src/handoff test layout."""
import argparse,os,shutil,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
p=argparse.ArgumentParser();p.add_argument('--wheels-from',type=Path,required=True);a=p.parse_args()
with tempfile.TemporaryDirectory(prefix='handoff-public-tests-') as t:
    stage=Path(t);pkg=stage/'src/handoff';shutil.copytree(ROOT/'handoff',pkg,ignore=shutil.ignore_patterns('__pycache__','*.pyc','*.whl'))
    shutil.copytree(ROOT/'scripts',stage/'scripts',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    w=pkg/'vendor/pillow';w.mkdir(parents=True,exist_ok=True)
    for f in a.wheels_from.glob('*.whl'):shutil.copyfile(f,w/f.name)
    code='''import importlib,runpy,sys,unittest
from pathlib import Path
root=Path(sys.argv[1]);sys.path.insert(0,str(root.parent))
runpy.run_path(str(root/'worker.py'),run_name='handoff_test_bootstrap')
from handoff.images.pillow import ensure_pillow
ensure_pillow()
private={
 'vector_sequence_static.StaticVectorSequence.test_static_clone_set_is_single_tight_svg_and_three_frame_hold',
 'vector_sequence_static.StaticVectorSequence.test_moving_use_instance_is_not_reused',
 'full_resolution_filter.FullResolutionFilter.test_real_frames_against_retained_first',
 'perceptual_calibration.PerceptualCalibration.test_real_artwork_default_and_sweep',
 'ping_pong_five_frames.PingPongFiveFrames.test_retained_hatshepsut_raster_conversion',
}
suite=unittest.TestSuite();skipped=set()
def add(item):
    if isinstance(item,unittest.TestSuite):
        for child in item:add(child)
    else:
        name='.'.join(item.id().split('.')[-3:])
        if name in private:
            skipped.add(name);print('PRIVATE FIXTURE EXCLUDED:',name,flush=True)
        else:suite.addTest(item)
for d in ('unit','documentation'):
    for f in sorted((root/'tests'/d).glob('*.py')):
        if f.stem=='__init__' or (d=='documentation' and f.stem=='wiki'):continue
        add(unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module('handoff.tests.'+d+'.'+f.stem)))
if skipped!=private:raise RuntimeError('Private test list mismatch: '+str(private-skipped))
print('Public tests:',suite.countTestCases(),flush=True)
result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(not result.wasSuccessful())
'''
    env=dict(os.environ,HANDOFF_CACHE=str(stage/'cache'),PYTHONDONTWRITEBYTECODE='1');env.pop('HANDOFF_NO_GP_RENDER',None)
    subprocess.run([sys.executable,'-c',code,str(pkg)],env=env,check=True)
