"""Offline adapter: original verify_code retained; task gate separately reported."""
import ast,json,os,sys,hashlib
from pathlib import Path

def safe_subset(code):
    """Small declarative SKiDL input language; not a general Python sandbox."""
    tree=ast.parse(code)
    allowed=(ast.Module,ast.ImportFrom,ast.alias,ast.Assign,ast.AugAssign,ast.Expr,
             ast.Name,ast.Load,ast.Store,ast.Constant,ast.Call,ast.keyword,ast.Subscript,
             ast.Tuple,ast.List,ast.Add,ast.BinOp)
    for n in ast.walk(tree):
        if not isinstance(n,allowed):raise ValueError('Unsupported SKiDL construct: '+type(n).__name__)
        if isinstance(n,ast.ImportFrom) and (n.module!='skidl' or n.level):raise ValueError('Only skidl imports allowed')
        if isinstance(n,ast.alias) and (n.name not in {'*','Part','Net','NC'} or n.asname):raise ValueError('Unsupported import name/alias')
        if isinstance(n,ast.Call) and (not isinstance(n.func,ast.Name) or n.func.id not in {'Part','Net'}):raise ValueError('Only Part/Net calls allowed')
        if isinstance(n,ast.Name) and (n.id.startswith('_') or n.id in {'open','exec','eval','print'}):raise ValueError('Reserved identifier')
        if isinstance(n,ast.Assign):
            for t in n.targets:
                if not isinstance(t,ast.Name) or t.id in {'Part','Net','NC'}:raise ValueError('Invalid assignment')
    return True

def main():
    task=int(sys.argv[1]);path=Path(sys.argv[2]);code=path.read_text()
    result={'task_id':task,'candidate_sha256':hashlib.sha256(code.encode()).hexdigest(),'api_calls':0}
    try:safe_subset(code)
    except (ValueError,SyntaxError) as e:
        result.update(official={'status':'not_run_unsafe_or_unsupported','passed':False,'reward':None},task_gate={'passed':False,'errors':[str(e)]},accepted=False,assessment='fail',execution_integrity={'passed':False,'reason':'unsupported syntax'})
        print('ACCEPTANCE_RESULT='+json.dumps(result));return
    os.environ['OPENAI_API_KEY']='unused-offline'
    sys.path.insert(0,'/opt/workspace/task')
    sys.argv=['run_rex.py','--task_id',str(task),'--verification','v2','--no-artifacts']
    import run_rex
    saved=run_rex._extract_topology_snapshot
    captured={}
    def extract(*args,**kwargs):
        value=saved(*args,**kwargs);captured['snapshot']=value[0];return value
    run_rex._extract_topology_snapshot=extract
    # Parse once and serialize statements on separate lines. This prevents the
    # upstream import-to-comment substitution from swallowing semicolon siblings.
    tree=ast.parse(code)
    normalized=ast.unparse(tree)+'\n'
    declared=[n.args[1].value for n in ast.walk(tree) if isinstance(n,ast.Call)
              and isinstance(n.func,ast.Name) and n.func.id=='Part'
              and len(n.args)>=2 and isinstance(n.args[1],ast.Constant)]
    part_calls=sum(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=='Part' for n in ast.walk(tree))
    passed,reward,errors,error_type,info=run_rex.verify_code(normalized,task,0)
    from task_gate_v2 import check
    from collections import Counter
    snapshot=captured.get('snapshot')
    extracted=[c.get('part_id') for c in (snapshot or {}).get('components',[])]
    integrity=bool(snapshot and extracted and part_calls==len(declared) and Counter(declared)==Counter(extracted))
    gate=check(task,snapshot or {})
    status='fail' if not integrity or not passed or gate['status']=='fail' else gate['status']
    result.update(official={'status':'completed','passed':passed,'reward':reward,'error_type':error_type,'errors':[str(e) for e in errors],'info':info},
                  task_gate=gate,accepted=status=='pass',assessment=status,snapshot=snapshot,
                  execution_integrity={'passed':integrity,'declared_parts':dict(Counter(declared)),'extracted_parts':dict(Counter(extracted))},
                  normalized_sha256=hashlib.sha256(normalized.encode()).hexdigest(),
                  normalization='AST statement serialization only; original candidate retained')
    print('ACCEPTANCE_RESULT='+json.dumps(result))

if __name__=='__main__':main()
