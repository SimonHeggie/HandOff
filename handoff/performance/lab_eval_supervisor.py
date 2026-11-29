"""Stand-alone (no bpy) safety supervisor for isolated LAB evaluation.

Stdlib-only. Bounded subprocess, never touches production .blend or main addon.
"""
from __future__ import annotations

import datetime, hashlib, json, os, shutil, signal, subprocess, sys, time, traceback, zipfile
from pathlib import Path


def meminfo():
    values={}
    for line in Path('/proc/meminfo').read_text().splitlines():
        if ':' in line:
            k,v=line.split(':',1)
            if k in {'MemAvailable','SwapFree'}:
                values[k]=int(v.strip().split()[0]) * 1024
    return values


def proc_rss(pid):
    try:
        for line in Path(f'/proc/{pid}/status').read_text().splitlines():
            if line.startswith('VmRSS:'):
                return int(line.split()[1])*1024
    except (OSError,ValueError,IndexError): pass
    return 0


def descendants(root):
    found={root}
    try:
        for p in Path('/proc').iterdir():
            if p.name.isdigit():
                try:
                    line=(p/'status').read_text()
                    parent=int(next(s.split(':',1)[1] for s in line.splitlines() if s.startswith('PPid:')).strip())
                    if parent==root: found.add(int(p.name))
                except Exception: pass
    except OSError: pass
    return found


def supervise(config_path):
    c=json.loads(Path(config_path).read_text());out=Path(c['outdir']);out.mkdir(parents=True,exist_ok=True)
    scene=Path(c['scene'])
    if not scene.is_file(): raise RuntimeError('Scene missing')
    if not (1<=len(c['frames'])<=3): raise RuntimeError('Frame count exceeds LAB limit')
    scene_hash_before=hashlib.sha256(scene.read_bytes()).hexdigest()
    blender=Path(c['blender']);worker=Path(c['worker'])
    command=[str(blender),'-b','--factory-startup','--disable-autoexec',str(scene),'--python-exit-code','1','--python',str(worker)]
    env=os.environ.copy();env['HANDOFF_LAB_EVAL_CONFIG']=str(config_path)
    report={'status':'STARTING','scene':str(scene),'frames':c['frames'],
            'blender':str(blender),'scene_hash_before':scene_hash_before,
            'command':command,'time_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'samples':[],'max_rss_mib':0,'limit_rss_mib':int(c.get('max_rss_mib',5120))}
    (out/'supervisor-result.json').write_text(json.dumps(report,indent=2))
    log=open(out/'blender.log','w',buffering=1)
    p=None
    try:
        if meminfo().get('MemAvailable',0)<int(c.get('min_host_available_mib',10240))*1048576:
            raise RuntimeError('Insufficient free host RAM before starting')
        p=subprocess.Popen(command,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        t0=time.monotonic();why='';status=''
        while p.poll() is None:
            rss=sum(proc_rss(pid) for pid in descendants(p.pid))
            info=meminfo()
            elapsed=time.monotonic()-t0
            report['max_rss_mib']=round(max(report['max_rss_mib'],rss/1048576),1)
            sample={'second':round(elapsed,1),'rss_mib':round(rss/1048576,1),
                    'ram_available_mib':round(info.get('MemAvailable',0)/1048576,1)}
            report['samples'].append(sample)
            if rss>=report['limit_rss_mib']*1048576: why='Process RSS limit reached'
            elif info.get('MemAvailable',0)<int(c.get('min_host_available_mib',10240))*1048576:
                why='Available system RAM safety reserve reached'
            elif elapsed>int(c.get('timeout_seconds',150)):
                why='Time limit reached'
            if why:
                status='SAFETY_STOP'
                try: os.killpg(p.pid,signal.SIGTERM)
                except ProcessLookupError: pass
                try:p.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    try:os.killpg(p.pid,signal.SIGKILL)
                    except ProcessLookupError:pass
                    p.wait()
                break
            time.sleep(0.3)
        if not status:
            status='PASS' if p.returncode==0 and (out/'evaluated-observations.json').is_file() else 'FAILED'
            why='' if status=='PASS' else f'Blender returned {p.returncode}; inspect blender.log'
        report.update({'status':status,'reason':why,'blender_exit_code':p.returncode,'elapsed_seconds':round(time.monotonic()-t0,2)})
    except Exception as ex:
        report.update({'status':'FAILED','reason':str(ex)})
        traceback.print_exc(file=log)
    finally:
        if p and p.poll() is None:
            try:os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        log.close()
        report['scene_hash_after']=hashlib.sha256(scene.read_bytes()).hexdigest()
        if report['scene_hash_after']!=scene_hash_before:
            report['status']='SCENE_CHANGED';report['reason']='Original scene checksum changed unexpectedly'
        tmp=out/'supervisor-result.json.tmp';tmp.write_text(json.dumps(report,indent=2)+'\n');tmp.replace(out/'supervisor-result.json')
        archive=out/'HandOff-v6-Evaluation-Report.zip'
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for name in ('config.json','supervisor-result.json','blender.log',
                         'supervisor.log','progress.json','evaluated-observations.json'):
                item=out/name
                if item.is_file(): z.write(item,arcname=name)
        print(f"HandOff v6 evaluated analysis: {report['status']}\nOutput: {out}\nReport ZIP: {archive}\n{report.get('reason','')}")
    return 0 if report['status']=='PASS' else 1


if __name__=='__main__':
    sys.exit(supervise(sys.argv[1]))
