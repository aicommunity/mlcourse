"""Job lifecycle, file revision and completion of the student's checker."""
import json
from types import SimpleNamespace

import pytest

from mlcourse import choices, problems, runs, submission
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


@pytest.mark.parametrize('unit', ['P.02', '01.02'])
@pytest.mark.parametrize('legacy', ['interrupted', 'complete', 'already_accepted'])
def test_legacy_exit_code_alone_is_not_new_credit(service, unit, legacy):
    """0.0.3 stored the last line in code_pass, and the full output in executions."""
    args, src = opened(service, unit)
    a = service.store.attempt(unit)
    lab = unit == 'P.02'
    number = '' if lab else str(float(problems.problem(unit, a['seed'], 2)[1]))
    if legacy == 'complete':
        if lab:
            from test_learning import BODIES
            text = src['text'].replace('return None', BODIES[1])
            output = 'Проверены новые примеры и форма результата.\n'
        else:
            expr = problems.BANK[unit][1][2][1]
            text = src['text'].replace('result = None', 'result = '+expr)
            output = 'Проверены четыре набора. Ответ для вашего варианта\n'+number+'\n'
    else:
        # A lesson may print the right number without finishing its four checks.
        text = ('' if lab else f'print({number})\n')+'raise SystemExit(0)\n'
        output = number
    saved = service.api('save', dict(args, hash=src['hash'], text=text))
    job = dict(id='legacy', source=text, checking=True)
    service.store.start_run(job, a, 'old checker')
    with service.store.db() as db:
        result = json.dumps(dict(id=job['id'], status='ok', output=output))
        db.execute("UPDATE executions SET result=?, status='ok' WHERE job=?", (result, job['id']))
    accepted = legacy == 'already_accepted'
    passed = dict(job=job['id'], status='ok', hash=saved['hash'],
                  output=(output.strip().splitlines() or [''])[-1])
    service.store.update(a, code_pass=passed, phase=3 if accepted else 2,
                         accepted_job=job['id'] if accepted else '')
    if legacy == 'interrupted':
        retry = service.api('run', dict(args, hash=saved['hash'], checking=True))
        assert finish(service, retry)['status'] == 'error'
    reopened = service.api('open', dict(unit=unit))
    confirmed = legacy != 'interrupted'
    if lab:
        assert reopened['labNeedsCheck'] == (not confirmed)
        assert reopened['attempt']['phase'] == service.store.attempt(unit)['phase'] == (3 if accepted else 2)
        body = dict(args, summary=valid_summary(unit), note='Тест отчёта. ' * 6)
        if confirmed:
            assert service.api('reflection', body)['phase'] == 3
        else:
            with pytest.raises(ValueError, match='Сначала проверьте функцию'):
                service.api('reflection', body)
    else:
        assert reopened['codePassed'] == confirmed
        answers = {str(i): str(problems.problem(unit, a['seed'], i)[1]) for i in range(3)}
        result = service.api('check', dict(args, answers=answers, choices=choices.correct(unit, a['seed'])))
        assert result['verdict'][2] == confirmed
    stored = service.store.attempt(unit)
    assert (stored['phase'] == 3) == confirmed
    assert stored['accepted_job'] == (job['id'] if confirmed else '')


@pytest.mark.parametrize('unit', ['P.02', '01.02'])
def test_new_completion_is_recorded_in_both_results(service, unit):
    args, src = opened(service, unit)
    if unit == 'P.02':
        from test_learning import BODIES
        text = src['text'].replace('return None', BODIES[1])
    else:
        text = src['text'].replace('result = None', 'result = '+problems.BANK[unit][1][2][1])
    saved = service.api('save', dict(args, hash=src['hash'], text=text))
    result = finish(service, service.api('run', dict(args, hash=saved['hash'], checking=True)))
    assert result['status'] == 'ok' and result['checkCompleted'] is True
    assert service.store.attempt(unit)['code_pass']['checkCompleted'] is True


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
