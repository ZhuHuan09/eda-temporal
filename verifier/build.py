"""Build using separately managed benchmark source; no source mutation."""
import argparse,shutil,subprocess,tempfile
from pathlib import Path

def main():
    root=Path(__file__).resolve().parent
    ap=argparse.ArgumentParser();ap.add_argument('--upstream',type=Path,default=root.parents[2]/'benchmark/pcbbench/upstream');ap.add_argument('--tag',default='ai4eda-pcbbench:0.2.1-rescore');a=ap.parse_args()
    if not (a.upstream/'framework/run_rex.py').is_file():raise FileNotFoundError(a.upstream)
    with tempfile.TemporaryDirectory(prefix='pcbbench-build-') as d:
        dst=Path(d)
        shutil.copytree(a.upstream,dst/'upstream',ignore=shutil.ignore_patterns('.git','__pycache__'))
        for n in ['Dockerfile','runner.py','gate.py','task_gate_v2.py','tasks.json','component.json']:shutil.copyfile(root/n,dst/n)
        lock=root/'requirements.lock.txt'
        if lock.exists():
            shutil.copyfile(lock,dst/lock.name)
            dockerfile=(dst/'Dockerfile').read_text()
            lines=dockerfile.splitlines()
            install=[i for i,line in enumerate(lines) if line.startswith('RUN pip install ')]
            if len(install)!=1:raise ValueError('Unexpected Dockerfile dependency stage')
            lines[install[0]:install[0]+1]=['COPY requirements.lock.txt /tmp/requirements.lock.txt','RUN pip install --no-cache-dir -r /tmp/requirements.lock.txt']
            (dst/'Dockerfile').write_text('\n'.join(lines)+'\n')
        subprocess.run(['docker','build','-t',a.tag,str(dst)],check=True)

if __name__=='__main__':main()
