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


@pytest.mark.parametrize('view,letter,last', [(0, 'r', 6), (3, 'M', 8)])
def test_error_formula_uses_point_id_after_deletion(view, letter, last):
    m = model('01.04')
    state = dict(m.create({'view': view}), edits={'0': None}, t=99)
    scene = m.evaluate(state)
    assert scene['active'] == last - 2
    assert scene['ids'][scene['active']] + 1 == last
    assert scene['formula'].startswith(f'{letter}_{{{last}}}')


@pytest.mark.parametrize('n', [2, 3, 4, 5])
def test_parzen_window_uses_available_neighbor_rank(n):
    m = model('02.04')
    edits = {str(i): [i+1, 0, i % 2] if i < n else None for i in range(18)}
    scene = m.evaluate(dict(m.create({'adapt': 1}), edits=edits))
    rank = min(4, n)
    assert scene['windowRank'] == rank
    assert scene['rows'][rank-1][2] == 1
    assert rf'\rho_{{({rank})}}={rank}' in scene['formula']
    assert f'до {rank}-го соседа' in scene['summary']
    fixed = m.evaluate(dict(m.create({'adapt': 0}), edits=edits))
    assert fixed['windowRank'] == rank and r'\rho' not in fixed['formula']


def test_parzen_window_explains_minimum_radius_when_neighbors_coincide():
    m = model('02.04')
    edits = {str(i): [0., 0., i % 2] for i in range(18)}
    scene = m.evaluate(dict(m.create({'adapt': 1}), edits=edits))
    assert r'\max(\rho_{(4)},10^{-9})=10^{-9}' in scene['formula']
    assert 'ограничиваем снизу' in scene['summary']
    assert all(row[2] == 0 for row in scene['rows'])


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


@pytest.mark.parametrize("unit,params", [
    ("01.04", {"view": 3}), ("02.02", {"data": 1}), ("02.04", {"data": 2}),
])
def test_added_point_does_not_replace_an_observation_on_larger_sample(unit, params):
    m = model(unit)
    target = m.evaluate(m.create(params))
    added = m.evaluate(m.create())["reservedIds"]
    assert added > max(target["ids"])
    larger = m.evaluate(dict(target["state"], edits={str(added): [.25, -.25, 0]}))
    assert larger["ids"] == [*target["ids"], added]
    assert larger["points"][:-1] == target["points"]


def test_all_thirty_neighbors_can_vote_on_the_large_sample():
    m = model("02.02")
    scene = m.evaluate(dict(m.create({"data": 1, "k": 30}), t=99))
    assert scene["state"]["t"] == scene["stepLimit"] == len(scene["links"]) == 30
    votes = scene["metrics"]
    assert votes["Открыто A"] + votes["Открыто B"] == 30
    assert votes["Открыто A"] - votes["Открыто B"] == votes["Перевес A"]


def test_last_added_neighbor_keeps_its_table_row():
    m = model("02.02")
    edits = {str(120+i): [2, i/15, i%2] for i in range(30)}
    edits["150"] = [0, 0, 1]
    state = m.create({"data": 1, "k": 30, "u": 0, "v": 0})
    scene = m.evaluate(dict(state, t=1, edits=edits))
    assert scene["active"] == 150
    assert scene["rows"][150][:4] == [151, "B", 0, 1]
