"""Compare first-use and warm computation for all five models in lesson 08.10."""
import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def measure():
    from mlcourse.courseware import model
    m=model('08.10')
    rows=[]
    for frame in range(5):
        for kind in ('first','repeat'):
            state=m.apply(m.create(seed=0),{'t':frame})
            begin=time.perf_counter()
            value=m.evaluate(state)
            rows.append(dict(frame=frame,call=kind,ms=round(1000*(time.perf_counter()-begin),3),
                             metrics=value['metrics'],table=value['rows']))
    return rows


def benchmark(baseline, count):
    env=dict(os.environ,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1')
    data={'baseline':[], 'working':[]}
    trees=[('baseline',baseline),('working',ROOT)]
    reference=None
    for _ in range(count):
        for name,path in trees:
            run=json.loads(subprocess.check_output([sys.executable,'-I','-B','-X','utf8',__file__,
                                                    '--worker',str(path.resolve())],env=env))
            results=[(r['metrics'],r['table']) for r in run]
            if reference is None:
                reference=results
            assert reference==results and results[::2]==results[1::2]
            data[name].append(run)
        trees.reverse()
    medians={k:[statistics.median(r[i]['ms'] for r in runs) for i in range(10)] for k,runs in data.items()}
    return dict(python=platform.python_version(),median_ms=medians,runs=data)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker',type=Path,help=argparse.SUPPRESS)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--repeat',type=int,default=3)
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    if args.worker:
        sys.path.insert(0,str(args.worker))
        print(json.dumps(measure()))
    elif args.baseline and args.repeat>0 and args.out:
        results=benchmark(args.baseline,args.repeat)
        args.out.write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding='utf8')
        print(results['median_ms'])
    else:
        parser.error('Supply --baseline, --out and a positive --repeat')
