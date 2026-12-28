"""Safety checks for the Linux source-to-worker memory handoff."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from handoff.runtime.memory import conversion_overlap_risk
from handoff.runtime import deferred, sequential


class ConversionMemory(unittest.TestCase):
    def setUp(self):
        # The reserves shrink to fit a small host. Pin the full-size values so
        # these cases give the same answer on any machine.
        pinned=patch.multiple(sequential,RAM_RESERVE_MIB=10240,CONVERSION_RESERVE_MIB=4096,
                              CONVERSION_ADMISSION_MIB=8192,SWAP_RESERVE_MIB=18432)
        pinned.start(); self.addCleanup(pinned.stop)

    def test_admission_uses_current_available_memory_not_historical_peak(self):
        mib=1024
        self.assertFalse(conversion_overlap_risk(dict(system_available_kib=12580*mib, high_water_kib=18900*mib)))
        self.assertTrue(conversion_overlap_risk(dict(system_available_kib=6000*mib, high_water_kib=200*mib)))
        self.assertFalse(conversion_overlap_risk({}))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process and memory telemetry')
    def test_worker_cannot_start_while_owner_is_alive(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            deferred.defer_conversion(job / 'jobs.json', 'unit test', {})
            with self.assertRaisesRegex(RuntimeError, 'Close the source Blender'):
                sequential.publish(job, 'unused', {}, 10)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process and memory telemetry')
    def test_supervisor_reaps_child_when_reserve_crossed(self):
        good = dict(MemAvailable=12000, SwapFree=20000)
        low = dict(MemAvailable=12000, SwapFree=18000)
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                sequential, 'headroom', side_effect=[good, good, low]):
            directory = Path(tmp)
            with self.assertRaisesRegex(RuntimeError, 'reserve'):
                sequential.supervise([sys.executable, '-c', 'import time; time.sleep(30)'],
                                     'conversion', directory, os.environ.copy(), 10)
            events = [json.loads(row) for row in (directory / 'supervision.jsonl').read_text().splitlines()]
            self.assertEqual([row['event'] for row in events], ['preflight', 'started', 'failed'])
            self.assertLess(events[-1]['return_code'], 0)
            with self.assertRaises(ProcessLookupError):
                os.kill(events[1]['pid'], 0)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process supervision')
    def test_conversion_reserve_does_not_stop_at_previous_9800_mib(self):
        good=dict(MemAvailable=9800,SwapFree=0)
        with tempfile.TemporaryDirectory() as tmp, patch.object(sequential,'headroom',return_value=good):
            sequential.supervise([sys.executable,'-c','print("complete")'],'conversion',Path(tmp),os.environ.copy(),10,publication=True)
            self.assertIn('complete',(Path(tmp)/'conversion.log').read_text())

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process supervision')
    def test_conversion_hard_reserve_stops_and_reaps_worker(self):
        good=dict(MemAvailable=9800,SwapFree=33000)
        low=dict(MemAvailable=3000,SwapFree=33000)
        with tempfile.TemporaryDirectory() as tmp, patch.object(sequential,'headroom',side_effect=[good,good,low]):
            directory=Path(tmp)
            with self.assertRaisesRegex(RuntimeError,'4096 MiB'):
                sequential.supervise([sys.executable,'-c','import time;time.sleep(30)'],'conversion',directory,os.environ.copy(),10,publication=True)
            records=[json.loads(x) for x in (directory/'supervision.jsonl').read_text().splitlines()]
            with self.assertRaises(ProcessLookupError):os.kill(records[1]['pid'],0)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process supervision')
    def test_durable_success_receipt_bounds_blender_shutdown_stall(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)
            receipt=directory/'result.json'
            destination=directory/'complete.blend'
            destination.write_bytes(b'validated project')
            code=('import json,pathlib,sys,time; '
                  'pathlib.Path(sys.argv[1]).write_text(json.dumps({"succeeded":1,"failed":0,'
                  '"details":[{"success":True,"partial":False,"dest":sys.argv[2]}]})); '
                  'time.sleep(30)')
            with patch.object(sequential, 'headroom', return_value=dict(MemAvailable=12000, SwapFree=30000)):
                sequential.supervise([sys.executable,'-c',code,str(receipt),str(destination)],
                    'publication',directory,os.environ.copy(),10,publication=True,
                    completion_receipt=receipt,successful_shutdown_grace=.2)
            records=[json.loads(line) for line in (directory/'supervision.jsonl').read_text().splitlines()]
            self.assertIn('shutdown_stalled_after_durable_success',[row['event'] for row in records])
            self.assertIn('terminated_after_durable_success',[row['event'] for row in records])
            with self.assertRaises(ProcessLookupError):
                os.kill(next(row['pid'] for row in records if row['event']=='started'),0)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process supervision')
    def test_isolated_destinations_and_interrupted_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);manifest=root/'jobs.json'
            manifest.write_text(json.dumps({'jobs':[dict(format='PSD',dest='a'),dict(format='OCA',dest='b')]}))
            original=manifest.read_bytes()
            completed=[]
            def supervisor(command,stage,directory,env,timeout,*,publication,completion_receipt=None):
                self.assertTrue(publication)
                index=int(command[command.index('--destination-index')+1])
                self.assertEqual(index,len(completed))
                self.assertEqual(Path(command[command.index('--')+1]),manifest)
                if index==1 and not (root/'allow').exists():raise RuntimeError('simulated pressure')
                receipt=Path(command[command.index('--result-path')+1])
                self.assertEqual(Path(completion_receipt),receipt)
                receipt.write_text(json.dumps(dict(succeeded=1,failed=0,details=[dict(dest=str(index),success=True)],raster_conversions={})))
                completed.append(index)
            with patch.object(sequential,'supervise',side_effect=supervisor):
                with self.assertRaisesRegex(RuntimeError,'simulated pressure'):
                    sequential.publish_manifest(manifest,'blender',{},10)
                self.assertFalse((root/'result.json').exists())
                self.assertEqual(len(list(root.glob('publication-attempt-*/000-result.json'))),1)
                (root/'allow').touch();completed.clear()
                sequential.publish_manifest(manifest,'blender',{},10)
            self.assertEqual(json.loads((root/'result.json').read_text())['succeeded'],2)
            self.assertEqual(manifest.read_bytes(),original)
            self.assertEqual(len(list(root.glob('publication-attempt-*'))),2)

    @unittest.skipUnless(sys.platform.startswith('linux'), 'Linux process supervision')
    def test_preparation_shutdown_cleanup_requires_explicit_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            receipt = directory / 'prepared.json'
            code = ('import pathlib,sys,time; '
                    'pathlib.Path(sys.argv[1]).write_text(sys.argv[2]); '
                    'time.sleep(5)')
            options = dict(publication=True, completion_receipt=receipt,
                           preparation_receipt=True, successful_shutdown_grace=.1)
            with patch.object(sequential, 'headroom', return_value=dict(MemAvailable=12000, SwapFree=30000)):
                with self.assertRaises(TimeoutError):
                    sequential.supervise([sys.executable, '-c', code, str(receipt), '{"prepared": false}'],
                                         'failed_preparation', directory, None, .7, **options)
                sequential.supervise([sys.executable, '-c', code, str(receipt), '{"prepared": true}'],
                                     'complete_preparation', directory, None, 3, **options)
            events = [json.loads(line) for line in (directory/'supervision.jsonl').read_text().splitlines()]
            cleaned = [event['stage'] for event in events if event['event']=='terminated_after_durable_success']
            self.assertEqual(cleaned, ['complete_preparation'])


    def test_memory_deferred_job_admits_open_source_when_headroom_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            job = Path(tmp)
            deferred.defer_conversion(job/'jobs.json', 'Current available host RAM below 8 GiB', {})
            with patch.object(sequential, 'headroom', side_effect=[
                    dict(MemAvailable=8191, SwapFree=30000),
                    dict(MemAvailable=8192, SwapFree=30000)]), \
                 patch.object(sequential.time, 'sleep'), \
                 patch.object(sequential, 'publish_manifest', return_value=False) as publish:
                self.assertFalse(sequential.publish(job, 'blender', {}, 10, admission_wait=1))
                publish.assert_called_once_with(job/'jobs.json', 'blender', {}, 10)
