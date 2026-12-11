"""PCBBench original-task adapter. Planning/checking never calls a model."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
BASIC = ROOT.parents[1]

def read(p):
    return json.loads(p.read_text(encoding='utf-8'))

def save(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def tasks(upstream):
    with (upstream/'benchmarks/pcbbench/benchmark.tsv').open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f, delimiter='\t'))
    if len(rows) != 62 or len({x['Id'] for x in rows}) != 62:
        raise ValueError('Expected 62 unique original PCBBench tasks')
    return rows

def checked(run):
    gate = read(run/'online-launch-gate.json')
    for name, digest in gate['formal_hashes'].items():
        if sha(run/name) != digest:
            raise ValueError('Frozen file changed: '+name)
    return read(run/'protocol.json')

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    for name in ['tasks','plan']:
        s = sub.add_parser(name)
        s.add_argument('--upstream', type=Path, default=BASIC.parent/'benchmark/pcbbench/upstream')
        if name == 'plan':
            s.add_argument('--output', type=Path, required=True)
            s.add_argument('--task-id', type=int, action='append')
            s.add_argument('--repeats', type=int, default=5)
            s.add_argument('--repeat-start', type=int, default=0)
            s.add_argument('--workers', type=int, default=24)
            s.add_argument('--credential-env', default='DEEPSEEK_API_KEY')
            s.add_argument('--endpoint', default='https://api.deepseek.com/chat/completions')
            s.add_argument('--model', default='deepseek-flash')
            s.add_argument('--image', default='ai4eda-pcbbench:0.2.1-rescore')
    for name in ['check','collect','verify']:
        s = sub.add_parser(name)
        s.add_argument('--run', type=Path, required=True)
        if name == 'collect': s.add_argument('--execute', action='store_true')
        if name == 'verify':
            s.add_argument('--task-id', type=int, required=True)
            s.add_argument('--candidate', type=Path, required=True)
            s.add_argument('--output', type=Path, required=True)
    a = p.parse_args(argv)
    if a.command == 'tasks':
        print(json.dumps(tasks(a.upstream), ensure_ascii=False, indent=2)); return 0
    if a.command == 'plan':
        rows = tasks(a.upstream)
        ids = a.task_id or [int(t['Id']) for t in rows]
        if len(ids)!=len(set(ids)) or not set(ids)<={int(t['Id']) for t in rows}:
            raise ValueError('Unknown/duplicate task IDs')
        if not 1<=a.workers<=24 or a.repeats<1 or a.repeat_start<0:
            raise ValueError('workers 1..24; positive repeats; nonnegative repeat-start')
        address=urlsplit(a.endpoint)
        if address.scheme!='https' or not address.hostname or address.username or address.password or address.query or address.fragment:
            raise ValueError('Use a credential-free HTTPS endpoint')
        if not re.fullmatch('[A-Za-z_][A-Za-z0-9_]*',a.credential_env) or not a.model.strip():
            raise ValueError('Invalid model or credential environment name')
        image = subprocess.check_output(['docker','image','inspect','--format','{{.Id}}',a.image],text=True).strip()
        if not re.fullmatch('sha256:[0-9a-f]{64}',image): raise ValueError('Cannot resolve immutable image')
        run=a.output.resolve();run.mkdir(parents=True,exist_ok=False)
        config=read(ROOT/'collection_defaults.json')
        config['num_workers']=a.workers;config['verifier_image']=image
        config['teacher'].update(model=a.model,endpoint=a.endpoint,credential_env=a.credential_env)
        jobs=[dict(job_id=f'pcb-p{i:03d}-r{r}',task_id=i,repeat=r) for i in ids for r in range(a.repeat_start,a.repeat_start+a.repeats)]
        config['episodes']=len(jobs)
        for name,data in [('tasks.json',rows),('jobs.json',jobs),('selected-jobs.json',jobs),('protocol.json',config)]:save(run/name,data)
        shutil.copy2(a.upstream/'component.json',run/'component.json')
        shutil.copy2(ROOT/'collector_template.py',run/'collect.py')
        shutil.copy2(ROOT/'teacher_http.py',run/'teacher_http.py')
        shutil.copytree(BASIC/'src',run/'_basic/src',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        hashes={p.relative_to(run).as_posix():sha(p) for p in run.rglob('*') if p.is_file()}
        save(run/'online-launch-gate.json',dict(passed=True,meaning='Frozen plan only; not a new online smoke certificate',formal_hashes=hashes))
        print(json.dumps(dict(state='planned',episodes=len(jobs),workers=a.workers,api_calls=0)));return 0
    run=a.run.resolve();config=checked(run)
    if a.command == 'check':
        print(json.dumps(dict(state='checked',episodes=config['episodes'],api_calls=0)));return 0
    if a.command == 'verify':
        if a.task_id not in {int(t['Id']) for t in read(run/'tasks.json')}:raise ValueError('Unknown task')
        import importlib.util
        sys.path.insert(0,str(run))
        spec=importlib.util.spec_from_file_location('pcb_frozen_collector',run/'collect.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        a.output.mkdir(parents=True,exist_ok=False)
        result=module.verify(a.task_id,a.candidate.read_text(encoding='utf-8'),a.output.resolve())
        print(json.dumps(result,ensure_ascii=False));return 0 if result['official'].get('passed') and result.get('task_gate',{}).get('passed') is not False else 2
    if not a.execute:
        print(json.dumps(dict(state='dry_run',episodes=config['episodes'],api_calls=0)));return 0
    if os.name!='posix':raise ValueError('Collect under Linux/WSL for advisory lock and Docker mounts')
    if not os.environ.get(config['teacher']['credential_env']):raise ValueError('Credential environment variable is unset')
    subprocess.run(['docker','image','inspect',config['verifier_image']],check=True,stdout=subprocess.DEVNULL)
    return subprocess.call([sys.executable,str(run/'collect.py'),'--mode','collect','--output',str(run/'runs/collection-001')])

if __name__=='__main__':
    raise SystemExit(main())
