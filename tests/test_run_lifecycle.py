"""Job lifecycle, file revision and completion of the student's checker."""
from types import SimpleNamespace

import pytest

from mlcourse import runs, submission
from mlcourse.server import Service
from tools.lab_examples import valid_summary


@pytest.fixture
def service(tmp_path):
    srv = Service(tmp_path)
    try:
        yield srv
    finally:
        srv.jobs.close()


def opened(service, unit):
    data = service.api('open', dict(unit=unit))
    args = dict(unit=unit, aid=data['attempt']['id'], profileId=data['owner'])
    if data['prep']:
        args['slot'] = data['prep']['slot']
    return args, data['source']


def finish(service, job, timeout=75):
    item = service.jobs.items[job['id']]
    item['worker'].join(timeout)
    assert not item['worker'].is_alive()
    result = service.jobs.public(job['id'])
    assert result['status'] != 'running'
    assert result == service.store.result(job['id'], item['attempt'])
    return result


@pytest.mark.parametrize('spec', [None, SimpleNamespace(loader=None)])
def test_loader_missing_spec(tmp_path, monkeypatch, spec):
    monkeypatch.setattr(submission, 'spec_from_file_location', lambda *args: spec)
    with pytest.raises(ImportError, match='solution.py'):
        submission.load_solve(tmp_path / 'check.py')


@pytest.mark.parametrize('unit', ['00.01', '01.02', 'P.02'])
@pytest.mark.parametrize('safe', [False, True])
@pytest.mark.parametrize('source', [
    'raise SystemExit(0)\n',
    'def solve(*args, **kwargs):\n    raise SystemExit(0)\n',
])
def test_interrupted_check_does_not_grant_credit(service, monkeypatch, unit, safe, source):
    if safe:
        monkeypatch.setenv('PYTHONSAFEPATH', '1')
    else:
        monkeypatch.delenv('PYTHONSAFEPATH', raising=False)
    args, src = opened(service, unit)
    saved = service.api('save', dict(args, hash=src['hash'], text=source))
    result = finish(service, service.api('run', dict(args, hash=saved['hash'], checking=True)))
    assert result['status'] == 'error' and 'Проверка не завершена' in result['output']
    assert not result.get('passed')
    reopened = service.api('open', dict(unit=unit))
    assert not reopened['codePassed'] and not reopened['attempt']['code_pass']
    assert reopened['attempt']['phase'] == 0
    if unit == 'P.02':
        with pytest.raises(ValueError, match='Сначала проверьте функцию'):
            service.api('reflection', dict(args, summary=valid_summary(unit), note='Тест отчёта. ' * 6))


def test_unchecked_program_can_exit_normally(service):
    args, src = opened(service, 'P.02')
    saved = service.api('save', dict(args, hash=src['hash'], text='raise SystemExit(0)'))
    result = finish(service, service.api('run', dict(args, hash=saved['hash'], checking=False)))
    assert result['status'] == 'ok' and not result.get('passed')
    assert not service.store.attempt('P.02')['code_pass']


def test_student_files_and_output_do_not_signal_checker_completion(service):
    args, src = opened(service, 'P.02')
    source = (
        "from pathlib import Path\n"
        "Path('check.done').write_text('student data')\n"
        "print('Проверены новые примеры и форма результата.')\n"
        "raise SystemExit(0)\n"
    )
    saved = service.api('save', dict(args, hash=src['hash'], text=source))
    result = finish(service, service.api('run', dict(args, hash=saved['hash'], checking=True)))
    assert result['status'] == 'error' and not result.get('passed')
    run_dir = service.jobs.items[result['id']]['folder']
    assert (run_dir / 'check.done').read_text() == 'student data'


@pytest.mark.parametrize('unit', ['00.01', '01.02', 'P.02'])
def test_run_rejects_replaced_source(service, unit):
    args, src = opened(service, unit)
    first = service.api('save', dict(args, hash=src['hash'], text="print('first')"))
    service.api('save', dict(args, hash=first['hash'], text="print('second')"))
    for fields in ({'hash': first['hash']}, {}):
        with pytest.raises(ValueError, match='Программа изменилась'):
            service.api('run', dict(args, checking=True, **fields))
    assert not service.jobs.items


@pytest.mark.parametrize('reason', ['cancelled', 'timeout'])
def test_inherited_pipe_can_be_interrupted(service, monkeypatch, reason):
    if reason == 'timeout':
        monkeypatch.setattr(runs, 'TIME_LIMIT', 3)
    args, src = opened(service, 'P.01')
    source = (
        "import sys, subprocess\n"
        "subprocess.Popen([sys.executable,'-c','import time; time.sleep(12)'],"
        " stdout=sys.stdout,stderr=sys.stderr)\n"
    )
    saved = service.api('save', dict(args, hash=src['hash'], text=source))
    job = service.api('run', dict(args, hash=saved['hash']))
    item = service.jobs.items[job['id']]
    assert item['process'].wait(timeout=10) == 0
    if reason == 'cancelled':
        service.api('stop', dict(args, job=job['id']))
    assert finish(service, job, timeout=8)['status'] == reason
    assert service.jobs.stop(job['id'])['status'] == reason
    assert service.store.attempt('P.01')['phase'] == 0
    # A descendant retaining stdout must not block the next job.
    saved = service.api('save', dict(args, hash=saved['hash'], text='print(7)'))
    assert finish(service, service.api('run', dict(args, hash=saved['hash'])))['status'] == 'ok'
