"""Reviewed forecast examples and independent numerical witnesses for lessons."""

import math
from pathlib import Path

import numpy as np
import pytest
from scipy.optimize import brentq
from scipy.special import expit

from mlcourse import courseware, forecast
from mlcourse.experiments import POE
from tools.forecast_reference import check_example, references


CASES = references()
COURSE = Path(courseware.__file__).parent / 'course'


def scene(key, t=0, **params):
    m = courseware.model(key)
    state = m.apply(m.create(params, seed=0), {'t': t})
    return m.evaluate(state)


def test_reference_covers_all_forecasts():
    assert CASES.keys() == POE.keys()


@pytest.mark.parametrize('key', CASES)
def test_forecast_contract_and_negative_controls(key):
    ref = CASES[key]
    card = POE[key]
    result = forecast.pair(key)
    check_example(ref, card, result)
    # A wrong key, reversed comparison or unrelated explanation must fail
    # independently, including the two forecasts that preserve the metric.
    with pytest.raises(AssertionError):
        check_example(ref, dict(card, correctExplain=(card['correctExplain'] + 1) % 3), result)
    with pytest.raises(AssertionError):
        check_example(dict(ref, trend='-' if ref['trend'] == '+' else '+'), card, result)
    with pytest.raises(AssertionError):
        check_example(ref, dict(card, why='Объяснение другой задачи'), result)


@pytest.mark.parametrize('key,change', [
    ('02.07', {'baseParams': {'kind': 4}}),
    ('03.14', {'baseT': 8, 'targetT': 8}),  # Same numbers after early stopping.
    ('04.07', {'targetT': 1}),
    ('05.08', {'baseParams': {'n': 10}}),
    ('11.04', {'baseParams': {'scale': 1}}),
    ('11.06', {'targetValue': 3}),
])
def test_changed_input_or_frame_is_detected(monkeypatch, key, change):
    monkeypatch.setitem(POE, key, dict(POE[key], **change))
    result = forecast.pair(key)
    with pytest.raises(AssertionError):
        check_example(CASES[key], POE[key], result)


def test_window_radius_and_neighbour_count():
    for width, count in ((.8, 9), (.1, 2)):
        view = scene('02.07', h=width, kind=0)
        x, _, weights, *_ = np.asarray(view['rows']).T
        inside = abs(x + 3) <= width
        assert np.count_nonzero(inside) == count == view['metrics']['Ненулевых весов']
        assert np.array_equal(weights, .5 * inside)
        # Work in log space. A floating-point zero is not a hard window cutoff.
        log_weight = -2 * ((x + 3) / width)**2
        assert np.isfinite(log_weight).sum() == 60
        assert scene('02.07', h=width, kind=4)['metrics']['Ненулевых весов'] >= count
    a, b = [scene('X.02', h=.8, kind=0, k=k)['metrics'] for k in (1, 12)]
    assert a['kNN'] != b['kNN']
    assert a['Ненулевых весов'] == b['Ненулевых весов'] == 9
    assert a['Надарая — Ватсон'] == b['Надарая — Ватсон']
    ordered = sorted(scene('02.04', adapt=1)['rows'], key=lambda row: row[2])
    assert ordered[3][2:] == [1, 0]
    assert sum(row[3] > 0 for row in ordered) == 3


def test_centered_design_requires_a_slope_adjustment():
    x, y = np.asarray(scene('03.13')['rows']).T[:2]
    slope, intercept = np.polyfit(x, y, 1)
    assert (slope, intercept) == pytest.approx((1.28351, .52320), abs=1e-5)
    assert x @ (y - x - intercept) == pytest.approx(3.88815, abs=1e-5)
    assert abs(x @ (y - slope*x - intercept)) < 1e-7


@pytest.mark.parametrize('ridge', [.1, 1.5])
def test_irls_stops_at_the_penalised_optimum(ridge):
    view = scene('03.14', 8, view=1, ridge=ridge)
    x, y = np.asarray(sorted(view['points'])).T[:2]
    assert np.count_nonzero(np.diff(y)) == 11

    def score(w):
        return x @ (y - expit(w*x)) - ridge*w

    assert view['state']['t'] == view['stepLimit'] == 4
    assert view['metrics']['w'] == pytest.approx(brentq(score, -2, 2), abs=1e-7)
    for t, w, *_ in view['rows']:
        prob = expit(w*x)
        step = score(w) / ((x*x) @ (prob*(1-prob)) + ridge)
        assert bool(abs(step) < 1e-7) == (t == 4)


def test_sgd_schedule_and_regularisation_floor(monkeypatch):
    from sklearn.linear_model import SGDClassifier

    settings = []
    fit = SGDClassifier.fit

    def record(self, *args, **kwargs):
        settings.append((self.loss, self.learning_rate, self.alpha, self.eta0))
        return fit(self, *args, **kwargs)

    monkeypatch.setattr(SGDClassifier, 'fit', record)
    view = scene('03.15', 3, tau=0)
    assert [row[1] for row in settings] == ['optimal'] * 3 + ['constant']
    assert all(row[2] == 1e-6 for row in settings)
    assert settings[-1] == ('squared_error', 'constant', 1e-6, .01)
    assert 'постоянный' in view['caption'][1]


def test_equal_weights_minimise_the_squared_norm():
    for step, first, second, norm in [(0, 0, 2, 4), (1, .25, 1.75, 3.125), (4, 1, 1, 2)]:
        m = scene('04.07', step)['metrics']
        assert (m['Первый вес'], m['Второй вес']) == (first, second)
        assert m['L2²'] == first**2 + second**2 == norm


def test_forest_validation_counts():
    from sklearn.datasets import make_moons
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import train_test_split

    x, y = make_moons(220, noise=.31, random_state=8)
    train, holdout = train_test_split(np.arange(len(y)), random_state=2, stratify=y)
    valid = holdout[:30]
    forest = RandomForestClassifier(n_estimators=30, max_depth=5, max_features=1,
                                    random_state=42).fit(x[train], y[train])
    votes = np.array([tree.predict_proba(x[valid]) for tree in forest.estimators_])
    for n, expected in [(1, 25), (10, 24), (30, 25)]:
        correct = (votes[:n].sum(axis=0).argmax(axis=1) == y[valid]).sum()
        assert correct == expected
        assert scene('05.08', n=n)['metrics']['Валидация леса'] == pytest.approx(correct/30)


@pytest.mark.parametrize('fraction,expected_sd', [(0, .79), (.3, 2.41), (.4, 3.13)])
def test_contamination_reports_the_observed_tail(fraction, expected_sd):
    view = scene('06.10', 2, frac=fraction)
    x = np.asarray(view['points'])[:, 0]
    # Sorting by normal density in one dimension is sorting by |z|.
    z = abs((x-x.mean()) / x.std())
    order = np.argsort(z)
    density = np.exp(-z[order]**2 / 2)
    cut = max(range(26, 50), key=lambda t: density[t-1] - density[t])
    retained = x[order[:cut]]
    assert view['metrics']['Удалено'] == 50-cut
    assert view['rows'][1][2] == pytest.approx(retained.std(), abs=1e-7)
    assert round(retained.std(), 2) == expected_sd
    assert r'26\le t\le 49' in view['formula']
    assert f'{expected_sd:.2f}'.replace('.', ',') in view['caption'][1]
    assert 'близко к' not in view['caption'][1]


def test_adaptive_gaussian_votes_are_never_empty():
    for window, errors in [(0, 17), (1, 8)]:
        view = scene('06.05', window=window)
        assert view['metrics']['Без голосов (LOO)'] == 0
        assert view['metrics']['LOO'] == pytest.approx(errors/82)
        assert min(view['rows'], key=lambda row: row[1]) == pytest.approx([.811, 7/82])


def test_group_target_between_grid_nodes():
    view = scene('07.11')
    x = np.asarray(view['points'])[:, 0]
    grid = np.asarray(view['rows'])[:, 0]
    prob = expit(x[None, :] - grid[:, None]).mean(1)
    assert prob == pytest.approx(np.asarray(view['rows'])[:, 4], abs=1e-7)
    assert not np.isclose(prob, .3).any()
    assert grid[np.argmin(abs(prob-.3))] == pytest.approx(.8)
    assert brentq(lambda b: expit(x-b).mean()-.3, .6, .8) == pytest.approx(.713054)
    assert 'два соседних порога' in (COURSE/'07.md').read_text(encoding='utf8')


@pytest.mark.parametrize('margin', [-1, -2, -3])
def test_loss_growth_is_not_linear_for_the_square(margin):
    exponential = math.exp(-margin)
    for step, expected in enumerate([exponential, math.log2(1+exponential), (1-margin)**2]):
        observed = scene('08.02', step, noise=margin)['metrics']['Штраф шумового объекта']
        assert observed == pytest.approx(expected)


def test_boosting_prompt_has_data_beyond_the_validation_minimum():
    rows = scene('08.04')['rows']
    assert min(rows, key=lambda row: row[2])[:3] == [50, .055, .108]
    assert all(row[1] > 0 for row in rows[:-1])
    assert rows[-1][:3] == [500, 0, .1255]
    assert 'минимум ошибки на контроле среди показанных кадров' in (COURSE/'08.md').read_text(encoding='utf8')
    assert scene('08.06', 5, noise=1, lo=0, hi=1, kind=1)['state']['t'] == 2


@pytest.mark.parametrize('scale,bn,activation_ratio,gradient_ratio', [
    (1, 0, 25.094249, 26.725608), (1, 1, 1.101653, 7.545353),
    (1.4, 0, 1.520691, 1.637983), (1.4, 1, 1.101652, 7.545447),
])
def test_batch_norm_profiles(scale, bn, activation_ratio, gradient_ratio):
    rows = np.asarray(scene('11.04', scale=scale, bn=bn)['rows'])
    assert rows[:, 0].tolist() == list(range(11))
    activations, gradients = rows[1:, 2], rows[:, 4]
    assert max(activations)/min(activations) == pytest.approx(activation_ratio)
    assert max(gradients)/min(gradients) == pytest.approx(gradient_ratio)


def test_pruning_needs_first_order_term_away_from_optimum():
    m = scene('11.05', 5, edge=0)['metrics']
    actual, linear, curvature = m['ΔL при удалении'], m['С линейным членом'], m['½Hⱼⱼwⱼ²']
    assert (actual, linear, curvature) == pytest.approx((.01228, .01252, .00224), abs=5e-6)
    assert abs(linear-actual) < abs(curvature-actual)


@pytest.mark.parametrize('inverted,ordinary', [(1, 2), (0, 3)])
def test_dropout_changes_scaling_within_each_phase(inverted, ordinary):
    a, b = [scene('11.06', 5, train=mode)['metrics'] for mode in (inverted, ordinary)]
    assert a['Доля нулей'] == b['Доля нулей']
    assert a['Разброс'] == pytest.approx(2**5 * b['Разброс'])


@pytest.mark.parametrize('forget', [.85, .25])
def test_recurrent_gradient_includes_candidate_path(forget):
    # Differentiate the recurrence analytically. The panel uses finite differences.
    c, h, dc, dh = 0, 0, 0, 0
    for t in range(8):
        write = .9 if t == 0 else .1
        candidate = math.tanh(int(t == 0) + .85*h)
        dc = forget*dc + write*(1-candidate**2)*(int(t == 0) + .85*dh)
        c = forget*c + write*candidate
        h = .8*math.tanh(c)
        dh = .8*(1-math.tanh(c)**2)*dc
    assert scene('11.10', 7, f=forget)['metrics']['∂h/∂x₀'] == pytest.approx(dh, abs=1e-8)


def test_geometry_and_projection_prerequisites():
    assert '03.05' in courseware.UNITS['X.03']['requires']
    assert '07.12' in courseware.UNITS['X.24']['requires']
