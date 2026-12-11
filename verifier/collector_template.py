"""PCB collection using Basic HTTPModel and isolated original verifier. No training."""
import argparse,concurrent.futures,hashlib,json,os,re,subprocess,sys,threading,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parent
BASIC=ROOT/'_basic'
sys.path.insert(0,str(BASIC/'src'))
from teacher_http import HTTPModel
P=json.loads((ROOT/'protocol.json').read_text(encoding='utf-8'))
SEM=threading.BoundedSemaphore(P['verifier_concurrency'])
TASKS={int(t['Id']):t for t in json.loads((ROOT/'tasks.json').read_text(encoding='utf-8'))}
CATALOG=json.loads((ROOT/'component.json').read_text(encoding='utf-8'))
SYSTEM='''NC is a reserved SKiDL no-connect object: never assign NC = Net(...); use pin += NC. Generate a complete PCB schematic as straight-line SKiDL Python. Return JSON {"code":"complete Python source"}. Use from skidl import *; Part("test", component_id, ref="...", value="..."); Net("..."); and numeric pin connections p["1"] += net. No loops, functions, attribute access, printing, imports other than skidl, files, or external programs. Unroll repeated components. Use declared input/output net names. For six pilot tasks use GND; P3 supply VDD, P37 supply VCC. Full code on each revision, not patches. Do not output private reasoning. Use actual device pin numbers from catalog. The official structural checker is incomplete: satisfy the original task even if it passes. No reference solutions are provided.'''

def write(p,x):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix(p.suffix+'.tmp');tmp.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(p)

def prompt(t):return SYSTEM,json.dumps({'original_task':t,'component_catalog':CATALOG},ensure_ascii=False)

def verify(task,code,out):
    candidate=out/'candidate.py';candidate.write_text(code,encoding='utf-8')
    name='pcb-collect-'+uuid.uuid4().hex[:12]
    cmd=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','96','--cpus','2','--memory','1g','--tmpfs','/tmp:rw,size=256m','--tmpfs','/opt/workspace/.xdg:rw,size=128m','--tmpfs','/root:rw,size=32m','-v',str(candidate.resolve())+':/candidate.py:ro',P['verifier_image'],str(task),'/candidate.py']
    with SEM:
        try:
            r=subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=90)
            (out/'verifier.log').write_text(r.stdout,encoding='utf-8')
            lines=[x.split('=',1)[1] for x in r.stdout.splitlines() if x.startswith('ACCEPTANCE_RESULT=')]
            if len(lines)!=1:return {'official':{'status':'infrastructure_error'},'error':'missing or duplicate result'}
            v=json.loads(lines[0])
        except subprocess.TimeoutExpired:
            subprocess.run(['docker','kill',name],capture_output=True)
            return {'official':{'status':'timeout'}}
    v['sft_eligible']=False
    write(out/'score.json',v);return v

def key():
    if not os.environ.get(P['teacher']['credential_env']):
        raise ValueError('Set the configured credential environment variable before collection')


def episode(job,root):
    d=root/job['job_id']
    if d.exists():raise ValueError('Refuse overwrite or uncertain episode replay')
    d.mkdir();write(d/'status.json',{'state':'running','job':job})
    system,user=prompt(TASKS[job['task_id']]);messages=[{'role':'system','content':system},{'role':'user','content':user}]
    model=HTTPModel(P['teacher']['endpoint'],P['teacher']['model'],P['teacher']['credential_env'],timeout=P['generation']['http_timeout_seconds'],temperature=P['teacher']['temperature'])
    tokens=0;records=[];state='budget_exhausted'
    budget=P['generation']['hard_task_budget'] if TASKS[job['task_id']]['Level']=='Hard' else P['generation']
    try:
        for turn in range(P['generation']['max_candidates_per_episode']):
            remaining=budget['max_output_tokens_per_episode']-tokens
            if remaining<=0:break
            limit=min(budget['max_completion_tokens_per_call'],remaining)
            td=d/f'turn-{turn}';td.mkdir();write(td/'request.json',{'messages':messages,'max_tokens':limit,'reasoning_effort':'low'})
            reply=model(messages,limit);tokens+=reply.output_tokens
            write(td/'response.json',{'content':reply.content,'usage':reply.provider_usage,'served_model':reply.served_model,'finish_reason':reply.finish_reason,'exchange':reply.model_io})
            messages.append({'role':'assistant','content':reply.content})
            try:
                obj=json.loads(reply.content);code=obj['code']
                if not isinstance(code,str):raise ValueError('code must be text')
                score=verify(job['task_id'],code,td)
            except (ValueError,KeyError,TypeError):score={'official':{'status':'format_error'},'feedback':'Return one JSON object with a code string containing complete SKiDL.'}
            records.append({'turn':turn,'score':score,'usage':reply.provider_usage})
            status=score['official']['status']
            if status in {'infrastructure_error','timeout'}:state='verifier_error';break
            if score.get('assessment')=='unverified':state='needs_spec_review';break
            done=bool(score.get('accepted'))
            if done:state='official_pass_pending_curation';break
            feedback={k:v for k,v in score.items() if k not in {'snapshot'}}
            messages.append({'role':'user','content':'Verifier feedback: '+json.dumps(feedback)+'\nRevise the full code to satisfy the ORIGINAL task.'})
    except Exception as e:
        state='model_or_runtime_error'
        exchange=getattr(e,'model_io',None)
        write(d/'error.json',{'type':type(e).__name__,'exchange':exchange})
    result={'state':state,'job':job,'turns':records,'output_tokens':tokens,'sft_eligible':False,'spec_review_required':job['task_id'] in P['data']['spec_review_flags']}
    write(d/'trace.json',{'messages':messages,'result':result});write(d/'status.json',result)
    return result

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--mode',choices=['offline','collect'],required=True);ap.add_argument('--output',required=True);a=ap.parse_args()
    out=Path(a.output).resolve();out.mkdir(parents=True,exist_ok=False)
    if a.mode=='offline':
        assert len(TASKS)==62
        assert len(json.loads((ROOT/'jobs.json').read_text(encoding='utf-8')))==P['episodes']
        for t in TASKS.values():
            s,u=prompt(t);assert t['Task'] in json.loads(u)['original_task']['Task']
        write(out/'summary.json',{'tasks':62,'jobs':P['episodes'],'prompt_inventory':'passed','api_calls':0});return
    if a.mode=='collect':
        evidence=json.loads((ROOT/'online-launch-gate.json').read_text(encoding='utf-8'));assert evidence['passed'] is True
        for name,expected in evidence['formal_hashes'].items():
            if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=expected:
                raise ValueError('Frozen formal file changed: '+name)
        import fcntl
        lock=open(str(ROOT/'collection.lock'),'a')
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    key()
    jobs=json.loads((ROOT/'selected-jobs.json').read_text(encoding='utf-8'))
    write(out/'launch.json',{'pid':os.getpid(),'mode':a.mode,'num_workers':P['num_workers'] if a.mode=='collect' else 1,'jobs':len(jobs),'protocol_sha256':hashlib.sha256((ROOT/'protocol.json').read_bytes()).hexdigest()})
    results=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=P['num_workers'] if a.mode=='collect' else 1) as pool:
        futures=[pool.submit(episode,j,out) for j in jobs]
        for f in concurrent.futures.as_completed(futures):
            results.append(f.result());write(out/'progress.json',{'completed':len(results),'total':len(jobs)})
    write(out/'summary.json',{'episodes':len(results),'states':{s:sum(r['state']==s for r in results) for s in set(r['state'] for r in results)},'results':results})

if __name__=='__main__':main()
