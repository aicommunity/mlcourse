"""The observation selector follows actual IDs, not the default sample size."""
import pytest

from mlcourse.courseware import model


@pytest.mark.parametrize('unit', [
    '01.04', '02.01', '02.04', '03.05', '04.01', '04.03', '04.04',
    '04.08', '05.01', '08.01', 'X.01', 'X.03', 'X.05', 'X.07',
])
def test_last_step_reachable_after_adding_point(unit):
    m = model(unit)
    initial = m.create()
    s = m.evaluate(initial)
    n = len(s['points'])
    key = str(1 + max(s['ids']))
    state = dict(initial, edits={key: [.02, 2, 0]}, t=n)
    scene = m.evaluate(state)
    assert len(scene['points']) == n + 1
    assert scene['stepLimit'] == scene['state']['t'] == n
    target = scene['dotParam']['map'].index(n) if isinstance(scene['dotParam'], dict) else n
    assert scene['active'] == target
    assert m.restore(m.snapshot(scene['state'])) == state
    assert m.evaluate(scene['state']) == scene
    assert m.step(dict(state, t=n-1)) == state
    # Moving an existing point, deleting an unknown ID and removing an
    # existing observation all affect the final index in different ways.
    changed = dict(state, edits={**state['edits'], '0': [0, -.5, 0], '1': None, '700': None})
    assert m.restore(changed)['t'] == n-1
    after = m.evaluate(changed)
    assert len(after['points']) == n
    assert after['state']['t'] == after['stepLimit'] == n-1


def test_classification_last_point_and_switch_back():
    m = model('01.04')
    scene = m.evaluate(dict(m.create({'view': 3}), t=7))
    assert len(scene['points']) == 8
    assert scene['active'] == scene['stepLimit'] == 7
    for view, expected in ((0, 5), (1, 0), (2, 0)):
        state = m.apply(scene['state'], {'params': {'view': view}})
        assert state['t'] == m.evaluate(state)['stepLimit'] == expected


@pytest.mark.parametrize('data', [0, 1, 2])
def test_parzen_alternative_data_and_extended_table(data):
    m = model('02.04')
    initial = m.create({'data': data})
    s = m.evaluate(dict(initial, t=10**6))
    n = len(s['points'])
    assert s['state']['t'] == s['stepLimit'] == s['active'] == n-1
    if data == 2:
        assert n == 120
        edits = {str(n+i): [i / 10, 0, i % 2] for i in range(31)}
        large = m.evaluate(dict(initial, edits=edits, t=150))
        assert large['state']['t'] == large['stepLimit'] == large['active'] == 150
        assert len(large['rows']) == len(large['points']) == 151
        assert large['rows'][150][0] == 151


def test_point_edits_do_not_expand_iteration_or_degree_selectors():
    for key in ('03.08', '01.05'):
        m = model(key)
        state = {'edits': {'100': [1, 1, 0]}, 't': 10**6}
        assert m.restore(state)['t'] == m.evaluate(state)['state']['t'] == m.steps
