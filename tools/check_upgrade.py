"""Preview assessment changes and exercise a migration on a disposable profile.

The policy belongs to this copy of the tool. A historical checkout may be selected
as either endpoint without requiring that checkout to have a copy of the policy.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
POLICY = Path(__file__).with_name('upgrade_policy.json')
TRUNCATED = 'from scipy.signal import correlate2d; return correlate2d(image,kernel[:,:2],"valid")'
CORRECT = 'from scipy.signal import correlate2d; return correlate2d(image,kernel,"valid")'
NOTE = 'Контрольный синтетический профиль. Сверяем размеры окна и значения отфильтрованных признаков.'


def editions():
    policy = json.loads(POLICY.read_text(encoding='utf8'))
    baseline = policy.pop('0.0.1')
    snapshots = {'0.0.1': baseline}
    for release, changes in policy.items():
        updated = baseline.copy()
        for key, row in changes.items():
            previous, topic = baseline[key]
            if not row['reason'].strip() or previous == row['revision']:
                raise ValueError(f'Некорректная запись {release} {key}')
            updated[key] = [row['revision'], topic]
        snapshots[release] = baseline = updated
    return snapshots


def validate(actual, label):
    expected = editions()[label]
    diff = {k: (expected.get(k), actual.get(k)) for k in sorted(actual.keys() | expected.keys())
            if expected.get(k) != actual.get(k)}
    if diff:
        raise ValueError(f'Непредусмотренные изменения для {label} (ожидалось, получено): {diff}')


def inventory():
    from mlcourse.courseware import UNITS, revision
    return {k: [revision(k), unit['topic']] for k, unit in UNITS.items()}


def files(home):
    return {p.relative_to(home).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in ('projects','results') for p in (home / folder).rglob('*')
            if p.is_file() and '__pycache__' not in p.parts}


def run_lab(service, attempt, body, valid):
    key = 'P.12'
    base = dict(unit=key, aid=attempt['attempt']['id'])
    src = service.api('source', base)
    text = attempt['source']['text'].replace('return None', body)
    service.api('save', dict(base, text=text, hash=src['hash']))
    job = service.api('run', dict(base, checking=True))
    end = time.monotonic() + 90
    while job['status'] == 'running':
        if time.monotonic() > end:
            raise TimeoutError(key)
        time.sleep(.08)
        job = service.api('job', dict(base, job=job['id']))
    if valid:
        assert job['status'] == 'ok' and job['passed'], job
    else:
        assert job['status'] == 'error', job
    try:
        from tools.lab_examples import valid_summary
        summary = valid_summary(key)
    except ModuleNotFoundError:  # 0.0.1 has no structured per-lab form.
        summary = dict(dataset='Синтетика',metric='MSE',value='0.01',baseline='0.02')
    try:
        result = service.api('reflection', dict(base, note=NOTE, summary=summary))
    except ValueError:
        if valid:
            raise
    else:
        assert valid and result['phase'] == 3, result


def seed(home, label):
    from mlcourse.server import Service
    s = Service(home)
    db = s.store
    try:
        db.profile(name='Synthetic upgrade')
        # Populate all revisions. P.12 additionally goes through the real grader.
        for key in inventory():
            a = db.attempt(key)
            if key == 'P.12':
                first = s.api('open', dict(unit=key))
                run_lab(s, first, TRUNCATED if label == '0.0.1' else CORRECT, True)
                db.workfile(a).write_text('# later file edit\n',encoding='utf8')
            else:
                db.update(a, phase=3, note=NOTE, answers={'0':'0'})
                db.workfile(a).write_text(f'print("{key}")\n',encoding='utf8')
            draft = dict(note='draft '+key, editor={'text':'# unsaved '+key}, answers={'answer0':'123'})
            db.draft(a, dict(db.draft(a),draft=draft))
        db.pin('01.01','Synthetic',{'metrics':{'score':0},'state':{'seed':0,'t':0,'params':{}}})
        db.record_case('compare','robot2','tree','random',{'depth':3},{'score':0})
        db.record_case('check','robot2',answers={'q1':'5177','q2':'0'},
                       verdict={'verdict':[True,True],'passed':True})
        db.save_diagnostic(0,1,'00.03',{'d':'synthetic'})
        before = db.report(True)
        assert before['progress'] == dict.fromkeys(inventory(),3)
        (home/'before.json').write_text(json.dumps(before),encoding='utf8')
    finally:
        s.jobs.close()


def database(path):
    con = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    try:
        assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        return {name: con.execute(f'SELECT * FROM {name} ORDER BY rowid').fetchall()
                for name in ('drafts','executions','case_runs','diagnostic','snapshots')}
    finally:
        con.close()


def verify(home, source, target):
    from mlcourse.server import Service
    snapshots = editions()
    old = snapshots[source]
    changed = {k for k in old if old[k] != snapshots[target][k]}
    previous = json.loads((home/'before.json').read_text(encoding='utf8'))
    hashes = files(home)
    path = home/'progress/learn-v6.sqlite'
    before_db = database(path)
    conn = sqlite3.connect(path)
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('UPDATE attempts SET note="interrupted"')
        conn.rollback()
    finally:
        conn.close()
    s = Service(home)
    try:
        db = s.store
        backups = list((home/'backups').glob('before-*.sqlite'))
        if source == '0.0.1':
            assert len(backups) == 1 and database(backups[0]) == before_db
        assert database(path) == before_db
        after = db.report(True)
        for key in ('profile','caseRuns','diagnostic'):
            assert previous[key] == after[key], key
        for key in ('pins','attempts'):
            assert len(previous[key]) == len(after[key])
            for a,b in zip(previous[key], after[key]):
                # The new client adds an empty practice list to legacy module 00.
                if key=='attempts' and a['unit'].startswith('00.'):
                    a.setdefault('exercises', [])
                assert {k:v for k,v in a.items() if k!='archived'} == {
                    k:v for k,v in b.items() if k!='archived'
                }, (key,a['unit'],[k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)])
        assert len(after['attempts']) == len(old)
        assert {a['unit'] for a in after['attempts'] if a['archived']} == changed
        assert db.progress() == {k:-1 if k in changed else 3 for k in old}
        for row in after['attempts']:
            if not row['archived']:
                continue
            key = row['unit']
            entry = s.api('open',dict(unit=key))
            assert entry['attempt']['id'] != row['id'] and not entry['draft']
            if target not in ('0.0.1','0.0.2'):
                archived = s.api('previous_edition',dict(unit=key,aid=entry['attempt']['id'],previous=row['id']))
                assert archived['revision'] == row['revision']
                assert archived['draft']['editor']['text'] == '# unsaved '+key
                assert archived['source'] == ('# later file edit\n' if key=='P.12' else f'print("{key}")\n')
        if 'P.12' in changed:
            a = s.api('open',dict(unit='P.12'))
            run_lab(s,a,TRUNCATED,False)
            run_lab(s,a,CORRECT,True)
            attempts = [r for r in db.report(True)['attempts'] if r['unit']=='P.12']
            assert len(attempts)==2 and not attempts[0]['archived'] and attempts[1]['archived']
            assert CORRECT in attempts[0]['code'] and TRUNCATED in attempts[1]['code']
        final = db.report(True)
    finally:
        s.jobs.close()
    s = Service(home)
    try:
        assert s.store.report(True) == final
        assert s.store.progress()['P.12'] == 3
        assert list((home/'backups').glob('before-*.sqlite')) == backups
        assert database(path)['drafts'] == before_db['drafts']
        final_hashes = files(home)
        assert all(final_hashes.get(k)==v for k,v in hashes.items())
    finally:
        s.jobs.close()
    print(f'{len(old)} attempts, {len(old)-len(changed)} current, {len(changed)} archived on upgrade. '
          f'{len(hashes)} files preserved. Drafts, diagnostic, snapshots, report, cases and reopen OK.')


def check(old, target=ROOT, preview=False):
    for tree in (old,target):
        if not (tree/'mlcourse/storage.py').is_file():
            raise ValueError(f'Нет исходников в {tree}')
    def invoke(tree, action, *args):
        return subprocess.run([sys.executable,'-I','-B','-X','utf8',str(Path(__file__).resolve()),
                               '--worker',action,str(tree.resolve()),*args],
                              capture_output=action=='inventory',check=True,encoding='utf8')
    def inspect(tree, working=False):
        result = json.loads(invoke(tree,'inventory').stdout)
        label = result['version']
        if working and editions()['working'] != editions().get(label):
            label = 'working'
        validate(result['items'],label)
        return label, result['items']
    source, before = inspect(old)
    dest, after = inspect(target, target.resolve()==ROOT)
    policy = json.loads(POLICY.read_text(encoding='utf8'))
    releases = list(policy)
    if releases.index(dest) <= releases.index(source):
        raise ValueError('Укажите более новую целевую версию.')
    print(f'{source} -> {dest}',flush=True)
    for k in sorted(before):
        if before[k] != after[k]:
            why = [policy[label][k]['reason'] for label in releases[releases.index(source)+1:releases.index(dest)+1]
                   if k in policy[label]]
            print(k,before[k][0],'->',after[k][0],*why,flush=True)
    if preview:
        return
    with tempfile.TemporaryDirectory(prefix='upgrade-') as tmp:
        original = Path(tmp)/'original'
        home = Path(tmp)/'copy'
        invoke(old,'seed',str(original),source)
        shutil.copytree(original,home)
        invoke(target,'verify',str(home),source,dest)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Запускайте проверки без -O.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old',type=Path)
    parser.add_argument('--target',type=Path,default=ROOT)
    parser.add_argument('--preview',action='store_true')
    parser.add_argument('--worker',nargs='+',help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        action, tree, *params = args.worker
        sys.path.insert(0,tree)
        if action=='inventory':
            from mlcourse import __version__
            print(json.dumps(dict(version=__version__,items=inventory())))
        elif action=='seed':
            Path(params[0]).mkdir()
            seed(Path(params[0]),params[1])
        elif action=='verify':
            verify(Path(params[0]),params[1],params[2])
    elif args.old:
        check(args.old,args.target,args.preview)
    else:
        parser.error('--old is required')
