"""Check real student subprocesses with either setting of Python's safe path."""

import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from mlcourse import labs, prep, problems, runs
from mlcourse.server import Service


SOLUTIONS = {
    '00.01': 'def solve(raw):\n    return float(raw.strip()[:-2])\n',
    '01.02': '''import numpy as np

def solve(X):
    centered = X - X.mean(axis=0)
    return np.linalg.norm(centered, axis=1).mean()
''',
    'P.02': '''import numpy as np

def solve(X, y, Q, k):
    answers = []
    for query in Q:
        nearest = np.argsort(np.linalg.norm(X - query, axis=1), kind="stable")[:k]
        answers.append(np.bincount(y[nearest]).argmax())
    return answers
''',
}


@pytest.fixture
def service(tmp_path):
    instance = Service(tmp_path / 'Проверка кода')
    try:
        yield instance
    finally:
        instance.jobs.close()


def check_program(service, unit, source):
    opened = service.api('open', {'unit': unit})
    request = dict(unit=unit, aid=opened['attempt']['id'])
    if unit == '00.01':
        opened = service.api('prep', dict(request, action='select', item='py_read'))
        request['slot'] = opened['prep']['slot']
    saved = service.api('save', dict(request, hash=opened['source']['hash'], text=source))
    job = service.api('run', dict(request, hash=saved['hash'], checking=True))
    deadline = time.monotonic() + 75
    while job['status'] == 'running':
        assert time.monotonic() < deadline, unit
        time.sleep(.04)
        job = service.api('job', dict(request, job=job['id']))
    return job


@pytest.mark.parametrize('safe_path', [False, True], ids=['default', 'safe-path'])
@pytest.mark.parametrize('unit', SOLUTIONS)
def test_checked_solution_in_child_python(service, monkeypatch, unit, safe_path):
    if safe_path:
        monkeypatch.setenv('PYTHONSAFEPATH', '1')
    else:
        monkeypatch.delenv('PYTHONSAFEPATH', raising=False)
    job = check_program(service, unit, SOLUTIONS[unit])
    assert job['status'] == 'ok', job['output']
    if unit == '00.01':
        assert job['category'] == 'ok' and job['phase'] == 1
    elif unit == '01.02':
        assert service.api('open', {'unit': unit})['codePassed']
    else:
        assert job['passed'] and job['phase'] == 2


def test_wrong_answer_is_rejected_by_checker_with_safe_path(service, monkeypatch):
    monkeypatch.setenv('PYTHONSAFEPATH', '1')
    job = check_program(service, '01.02', 'def solve(X):\n    return -1\n')
    assert job['status'] == 'error'
    assert 'ValueError: Проверьте формулу' in job['output'], job['output']
    assert not service.api('open', {'unit': '01.02'})['codePassed']


@pytest.mark.parametrize('source,category', [
    ('def solve(:\n', 'syntax'),
    ('raise RuntimeError("error while loading")\n', 'runtime'),
])
def test_prep_import_errors_keep_feedback(service, monkeypatch, source, category):
    monkeypatch.setenv('PYTHONSAFEPATH', '1')
    job = check_program(service, '00.01', source)
    assert job['status'] == 'error'
    assert job['category'] == category
    assert 'solution.py' in job['output']


@pytest.mark.parametrize('legacy', [False, True], ids=['current', 'saved-0.0.3'])
def test_check_uses_its_own_solution_from_another_cwd(tmp_path, legacy):
    folder = tmp_path / 'Копия запуска'
    folder.mkdir()
    (tmp_path / 'solution.py').write_text('raise RuntimeError("wrong solution")', encoding='utf8')
    (folder / 'solution.py').write_text('''
import os
import sys
from pathlib import Path
import solution

assert __name__ == "solution"
assert sys.modules[__name__] is solution
assert os.environ["PYTHONSAFEPATH"] == "1"
if sys.version_info >= (3, 11):
    assert sys.flags.safe_path
    assert Path(__file__).parent not in map(Path, sys.path)

def solve(raw):
    return float(raw.strip()[:-2])
''', encoding='utf8')
    script = folder / 'check.py'
    code = ("from mlcourse.prep_check import run\nrun('py_read', 7, 1)\n"
            if legacy else prep.harness('py_read', 7, 1))
    script.write_text(code, encoding='utf8')
    imports = os.pathsep.join([str(tmp_path), str(Path(prep.__file__).resolve().parents[1])])
    result = subprocess.run(
        [sys.executable, str(script)], cwd=tmp_path, capture_output=True,
        env=dict(os.environ, PYTHONSAFEPATH='1', PYTHONPATH=imports, PYTHONUTF8='1'),
        encoding='utf8', timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert 'PREP:ok' in result.stdout


@pytest.mark.parametrize('safe_path', [False, True], ids=['default', 'safe-path'])
@pytest.mark.parametrize('key', [*sorted(problems.CODE), *labs.LABS, *prep.TASKS])
def test_all_reference_solutions_complete_their_checks(tmp_path, monkeypatch, key, safe_path):
    """Run each real checker in its own child. Test imports and grading, not the maths."""
    from test_learning import BODIES
    from test_prep import solution

    seed = 47
    if key in problems.CODE:
        expr = problems.BANK[key][1][2][1]
        source = problems.starter(key, seed).replace('result = None', 'result = ' + expr)
        check = problems.harness(key, seed)
        message = 'Проверены четыре набора'
    elif key in labs.LABS:
        body = BODIES[int(key[2:]) - 1]
        source = labs.LABS[key]['starter'].replace('return None', body)
        check = labs.harness(key, seed)
        message = 'Проверены новые примеры и форма результата.'
    else:
        source = solution(key, 1)
        check = prep.harness(key, seed, 1)
        message = 'PREP:ok'
    if safe_path:
        monkeypatch.setenv('PYTHONSAFEPATH', '1')
    else:
        monkeypatch.delenv('PYTHONSAFEPATH', raising=False)
    if sys.version_info >= (3, 11):
        check = f'import sys\nassert sys.flags.safe_path == {safe_path}\n' + check
    jobs = runs.Jobs(tmp_path / 'Проверка кода')
    try:
        job = jobs.start(key, 1, source, check)
        item = jobs.items[job['id']]
        item['worker'].join(timeout=runs.TIME_LIMIT + 15)
        assert item['status'] == 'ok', item['output']
        assert message in item['output']
        assert not list(item['folder'].glob('*.done'))
    finally:
        jobs.close()
