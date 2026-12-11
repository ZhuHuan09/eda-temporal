"""Host-side isolated replay, no credentials/network supplied to any candidate."""
import argparse,json,subprocess,time,uuid,hashlib
from pathlib import Path

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--cases',default='cases.json');ap.add_argument('--output',required=True);ap.add_argument('--only',nargs='*');ap.add_argument('--image',default='ai4eda-pcbbench:0.1');a=ap.parse_args()
    root=Path(__file__).resolve().parent;out=Path(a.output).resolve()
    out.mkdir(parents=True,exist_ok=False)
    cases=json.loads((root/a.cases).read_text());selected=[c for c in cases if not a.only or c['name'] in a.only]
    records=[]
    image_id=subprocess.check_output(['docker','image','inspect','--format','{{.Id}}',a.image],text=True).strip()
    (out/'environment.json').write_text(json.dumps({'image_id':image_id,'api_calls':0,'gpu_used':False,'command':' '.join(__import__('sys').argv),'source_hashes':{str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob('*.py')}},indent=2))
    for c in selected:
        name='pcb-audit-'+uuid.uuid4().hex[:12];start=time.monotonic()
        cmd=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','96','--cpus','2','--memory','1g','--tmpfs','/tmp:rw,size=256m','--tmpfs','/opt/workspace/.xdg:rw,size=128m','--tmpfs','/root:rw,size=32m','-v',str(root/'fixtures')+':/fixtures:ro',a.image,str(c['task_id']),'/'+c['file']]
        try:
            p=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=90)
            log=p.stdout
            lines=[l[len('ACCEPTANCE_RESULT='):] for l in log.splitlines() if l.startswith('ACCEPTANCE_RESULT=')]
            result=json.loads(lines[-1]) if len(lines)==1 else {'official':{'status':'infrastructure_error'},'accepted':False,'error':'missing/ambiguous result','returncode':p.returncode}
        except subprocess.TimeoutExpired:
            subprocess.run(['docker','kill',name],capture_output=True)
            log='host timeout 90s';result={'official':{'status':'timeout'},'accepted':False}
        rec={**c,'result':result,'elapsed_seconds':round(time.monotonic()-start,3)}
        stem=f'p{c["task_id"]}-{c["name"]}'
        (out/(stem+'.log')).write_text(log);(out/(stem+'.json')).write_text(json.dumps(rec,indent=2))
        records.append(rec)
        print(stem,'official=',result['official'].get('reward'), 'gate=',result.get('task_gate',{}).get('passed'),'accepted=',result['accepted'],flush=True)
    summary={'cases':len(records),'official_completed':sum(r['result']['official']['status']=='completed' for r in records),'gate_expectations_met':sum(r['result'].get('task_gate',{}).get('passed')==r['expected_gate'] for r in records),'positive_joint_pass':sum(r['expected_gate'] and r['result']['accepted'] for r in records),'positive_count':sum(r['expected_gate'] for r in records),'negative_joint_rejected':sum(not r['expected_gate'] and not r['result']['accepted'] for r in records),'negative_count':sum(not r['expected_gate'] for r in records),'official_false_accepts_on_negative_fixtures':sum(not r['expected_gate'] and r['result']['official'].get('passed',False) for r in records),'api_calls':0}
    (out/'summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary),flush=True)
    if (summary['official_completed']!=summary['cases'] or
        summary['gate_expectations_met']!=summary['cases'] or
        summary['positive_joint_pass']!=summary['positive_count']):
        raise SystemExit(1)

if __name__=='__main__':main()
