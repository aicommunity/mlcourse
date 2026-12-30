"""Numerical and rendering contracts behind the reviewed interactive plots."""
from pathlib import Path
import re

import numpy as np
import pytest
from sklearn.svm import SVR

from mlcourse.courseware import model
from mlcourse.storage import Store


def test_offline_formula_fonts():
    root = Path(__file__).resolve().parents[1] / 'mlcourse/ui/katex'
    sheet = (root / 'katex.min.css').read_text(encoding='utf8')
    fonts = re.findall(r'url\(([^)]+)\)', sheet)
    assert fonts and all((root / name).is_file() for name in fonts)
    assert {root / name for name in fonts} == set((root / 'fonts').glob('*.woff2'))


@pytest.mark.parametrize("key,previous", [
    ('01.03', 'adc92d9129d7dbae'),
    ('01.04', '90e834cae9340276'),
    ('01.05', '956bc721c69dbd25'),
    ('01.05', '0849da87014ddc7b'),
    ('01.05', '0918d07c66a78026'),
    ('02.04', 'b437b0378600abc5'),
    ('02.04', '9bfd59067d4cb6dc'),
    ('03.01', 'a07a43cd8a0613bd'),
    ('04.01', 'b941ad330b3e3134'),
    ('04.08', 'c56be1f97cec8f56'),
    ('07.02', '007e7c64b8d7acbf'),
    ('07.08', '6e81630b7c4a2b8f'),
    ('07.09', '2c6dd5471284f062'),
])
def test_compatible_snapshots_from_003_and_004(tmp_path, key, previous, monkeypatch):
    db = Store(tmp_path)
    scene = evaluate(key)
    if key == '04.01':
        del scene['metrics']['Геометрический запас']  # absent in both earlier builds
    if key == '01.05':
        del scene['metrics']['Обучающих точек']  # added in 0.0.5
    db.pin(key, 'Прежний опыт', scene)
    with db.db() as conn:
        conn.execute('UPDATE snapshots SET engine=?', (previous,))
    pin, = db.pins(key)
    assert not pin['archived']
    assert pin['metrics'] == scene['metrics'] and pin['state'] == scene['state']
    assert pin['engine'] == previous
    restored = model(key).evaluate(pin['state'])
    assert restored['state'] == pin['state']
    assert pin['metrics'].items() <= restored['metrics'].items()
    with monkeypatch.context() as patch:
        patch.setattr('mlcourse.storage.model_version', lambda _: 'future')
        assert db.pins(key)[0]['archived']
    with db.db() as conn:
        conn.execute("UPDATE snapshots SET engine='unknown'")
    assert db.pins(key)[0]['archived']
    with db.db() as conn:
        conn.execute("UPDATE snapshots SET engine=?,topic='unrelated'", (previous,))
    assert db.pins(key)[0]['archived']


def evaluate(key, **params):
    engine = model(key)
    return engine.evaluate(engine.create(params, seed=28))


@pytest.mark.parametrize("edits,first", [
    ({'0': None}, 9),
    ({str(i): [.5, i / 10, 0] for i in range(10)}, 1),
])
def test_edited_polynomial_discloses_rank_deficiency(edits, first):
    engine = model('01.05')
    state = engine.create({'M': 9}, seed=28)
    assert 'однозначно' not in engine.evaluate(state)['summary']
    s = engine.evaluate(dict(state, edits=edits))
    assert f'M ≥ {first}' in s['summary']
    assert s['state']['params']['M'] == 9
    assert np.isfinite(np.array(s['rows'], dtype=float)).all()


@pytest.mark.parametrize('x', [.5, .2, 1e-8, -.09])
@pytest.mark.parametrize('delta', [0., 1e-11])
def test_collapsed_polynomial_uses_stable_mean(x, delta):
    m = model('01.05')
    edits = {str(i): [x + i*delta, .2 + i/100, 0] for i in range(10)}
    with np.errstate(over='raise', invalid='raise', divide='raise'):
        s = m.evaluate(dict(m.create({'M': 9, 'final': 1}), edits=edits))
    assert 'однозначно' in s['summary'] and 'среднему' in s['summary']
    assert ('почти' in s['summary']) == bool(delta)
    assert s['state']['params']['M'] == 9
    assert np.isfinite(list(s['metrics'].values())).all()
    np.testing.assert_allclose(np.asarray(s['lines'][0]['xy'])[:, 1], .245, atol=1e-8)
    scores = np.asarray(s['rows'])[:, 1:]
    np.testing.assert_allclose(scores, np.tile(scores[0], (10, 1)))


def test_manual_svm_margin_distinguishes_separation_from_band_width():
    m = model('04.01')
    separated = m.evaluate(m.create({'line': 1, 'angle': 0, 'bias': 0}))
    crossing = m.evaluate(m.create({'line': 1, 'angle': 45, 'bias': 1}))
    for s in (separated, crossing):
        assert s['metrics']['Ширина'] == 2
        assert s['metrics']['Геометрический запас'] == min(row[1] for row in s['rows'])
    assert separated['metrics']['Геометрический запас'] > 0
    assert crossing['metrics']['Геометрический запас'] < 0
    optimal = m.evaluate(m.create())
    actual = min(row[1] for row in optimal['rows']) * optimal['metrics']['Ширина'] / 2
    assert optimal['metrics']['Геометрический запас'] == pytest.approx(actual, abs=1e-7)
    # A degenerate optimum has no normal, hence no defined geometric distance.
    overlap = m.evaluate(dict(edits={str(i): [0., 0., i % 2] for i in range(12)}))
    assert overlap['metrics']['Ширина'] is overlap['metrics']['Геометрический запас'] is None


@pytest.mark.parametrize('unit', ['02.01', 'X.01'])
@pytest.mark.parametrize('p,w', [(2, 1), (1.25, .1), (1.25, 3.6), (.5, .1)])
def test_metric_contour_reflects_weight_in_data_coordinates(unit, p, w):
    s = evaluate(unit, p=p, w=w)
    xy = np.array(s['lines'][0]['xy'])
    np.testing.assert_allclose(np.max(abs(xy), axis=0), [w**(-1/p), 1], atol=1e-6)
    np.testing.assert_allclose(w*abs(xy[:, 0])**p + abs(xy[:, 1])**p, 1, atol=1e-5)


def test_divergence_is_still_visible_in_the_model():
    engine = model('03.01')
    def at(eta):
        return engine.evaluate(dict(engine.create({'eta': eta, 'w0': -.1, 'b0': 1.7}), t=8))

    exploding = at(.1)
    assert exploding['rows'][-1][-1] > exploding['rows'][0][-1]
    assert exploding['comparison']['lines'][0]['xy'][-1][1] == pytest.approx(-25.236, abs=.002)
    assert exploding['heat']['bounds'] == exploding['bounds']
    control = at(.085)
    assert control['rows'][-1][-1] < control['rows'][0][-1]


def test_distant_adaptive_neighbors_still_have_a_window():
    engine = model('02.04')
    state = engine.create({'u': 3, 'v': 3, 'adapt': 1}, seed=28)
    edits = {str(i): [-3, -3 + .01*i, i%2] for i in range(18)}
    scene = engine.evaluate(dict(state, edits=edits))
    radius = np.hypot(6, 6 - .14)
    assert radius > 6
    distances = np.linalg.norm(np.array(scene['lines'][0]['xy']) - [3, 3], axis=1)
    np.testing.assert_allclose(distances, radius, atol=1e-6)


def test_svr_overview_extends_the_curves_without_stretching_them():
    engine = model('04.08')
    initial = engine.create({'h': .1}, seed=28)
    original = engine.evaluate(initial)
    np.testing.assert_allclose(np.array(original['lines'][0]['xy'])[:, 0], np.linspace(-3, 3, 121))
    s = engine.evaluate(dict(initial, edits={'0': [-12, 5, 0], '14': [8, -2, 0]}))
    grid, fit, local, high, low = [np.array(s['lines'][0]['xy'])[:, 0],
                                   *[np.array(curve['xy'])[:, 1] for curve in s['lines']]]
    assert (grid[0], grid[-1]) == (-12, 8)
    assert (np.diff(grid) > 0).all()
    np.testing.assert_allclose(grid[(grid >= -3) & (grid <= 3)], np.linspace(-3, 3, 121))
    pts = np.array(s['points'])
    p = s['state']['params']
    expected = SVR(C=p['C'], epsilon=p['epsilon'], gamma=p['gamma'], tol=1e-8).fit(pts[:, :1], pts[:, 1])
    np.testing.assert_allclose(fit, expected.predict(grid[:, None]), atol=2e-6)
    np.testing.assert_allclose(high - fit, p['epsilon'], atol=1e-7)
    np.testing.assert_allclose(fit - low, p['epsilon'], atol=1e-7)
    np.testing.assert_allclose(local[[0, -1]], [5, -2])
