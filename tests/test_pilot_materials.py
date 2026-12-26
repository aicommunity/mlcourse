"""Check the two handouts against arithmetic and live panels, without pilot observations."""

import ast
from fractions import Fraction
from pathlib import Path
import re

import numpy as np
import pytest

from mlcourse import courseware, forecast, problems
from tools.pilot import TASKS


PILOT = Path(__file__).resolve().parents[1] / 'docs' / 'pilot'
SHEETS = [(PILOT / name).read_text(encoding='utf8') for name in ('TASKS.md', 'FOLLOWUP.md')]
KEY = (PILOT / 'SESSION.md').read_text(encoding='utf8')
HINTS = (PILOT / 'HINTS.md').read_text(encoding='utf8')


def section(sheet, task):
    return sheet.split(f'## {task} · ', 1)[1].split('\n## ', 1)[0]


def panel(key, t=0, **params):
    m = courseware.model(key)
    return m.evaluate(m.apply(m.create(params, seed=0), {'t': t}))


def test_handouts_match_sheet_codes_and_keep_answers_separate():
    for text in SHEETS:
        codes = re.findall(r'^## (\w+) · ', text, re.M)
        assert len(codes) == len(set(codes)) == 8
        assert set(codes) == TASKS.keys()
        assert 'SESSION.md' not in text and 'HINTS.md' not in text
        assert not any(answer in text for answer in ('0,2381', '−0,3043', '5/21', '−7/23'))
    for code in TASKS:
        assert section(SHEETS[0], code) != section(SHEETS[1], code)
        assert f'### {code}\n' in KEY


@pytest.mark.parametrize('which,centre,lengths', [
    (0, [2, 3, 3], [5, 5]),
    (1, [1, 2], [3, 4, 5]),
])
def test_new_matrices(which, centre, lengths):
    text = section(SHEETS[which], 'MATRIX')
    x = np.array(ast.literal_eval(re.search(r'X = (\[\[.*?\]\])', text, re.S)[1]))
    assert x.shape == (len(lengths), len(centre))
    assert x.mean(axis=0).tolist() == centre
    offsets = x - centre
    assert np.linalg.norm(offsets, axis=1).tolist() == lengths
    assert np.linalg.norm(offsets.mean(axis=0)) == 0
    assert f'| {np.mean(lengths):g} и 0 |' in KEY
    assert str(offsets.tolist()).replace('-', '−') in KEY


@pytest.mark.parametrize('which,n,a,b,draft,rounded', [
    (0, 21, 10, 5, '0,238', '0,2381'),
    (1, 23, 4, 11, '−0,304', '−0,3043'),
])
def test_signed_error_difference(which, n, a, b, draft, rounded):
    question = section(SHEETS[which], 'NUMBER')
    assert all(str(v) in question for v in (n, a, b, draft, '0,000051'))
    expected = Fraction(a, n) - Fraction(b, n)
    assert str(expected).replace('-', '−') in KEY and rounded in KEY
    for answer, accept in [(draft, False), (rounded, True)]:
        value = Fraction(answer.replace('−', '-').replace(',', '.'))
        assert (abs(value - expected) <= Fraction(51, 10**6)) == accept
        assert problems.matches(answer, float(expected)) == accept


@pytest.mark.parametrize('which,query,k,blocks,label,training', [
    (0, 5, 1, 5, 2, 120),
    (1, 8, 2, 7, 0, 128),
])
def test_lab_and_vote_ties(which, query, k, blocks, label, training):
    question = section(SHEETS[which], 'LAB')
    x, y = [ast.literal_eval(group) for group in re.findall(r'\([0-9, ]+\)', question)]
    nearest = sorted(range(len(x)), key=lambda j: abs(x[j]-query))[:k]
    votes = [y[j] for j in nearest]
    assert min(set(votes), key=lambda v: (-votes.count(v), v)) == label
    sizes = [len(part) for part in np.array_split(np.arange(150), blocks)]
    assert 150-max(sizes) == training
    assert str(training) in KEY
    assert '02.02' in courseware.UNITS['P.02']['requires']


def test_forecast_and_distinct_manual_transfer():
    pair = forecast.pair('04.07')
    assert [pair[s]['state']['t'] for s in ('before', 'after')] == [0, 4]
    for t, a in [(0, 0), (4, 1), (6, 1.5)]:
        m = panel('04.07', t)['metrics']
        assert m['Первый вес'] == a and m['Второй вес'] == 2-a
        assert m['L2²'] == 2 + 2*(a-1)**2
    assert 'с 4 до 2' in KEY and 'с 2 до 2,5' in KEY


def test_window_expectation_and_realised_counts_are_separate():
    for sheet in SHEETS:
        series = re.findall(r'^\| ([ABCD]) \| (\d+) \| ([\d,]+) \|', sheet, re.M)
        assert len(series) == 2
        for code, sample, radius in series:
            n, h = int(sample), float(radius.replace(',', '.'))
            model = panel('X.02', 5, n=n, h=h, kind=0)
            count = sum(abs(row[0]) < h for row in model['rows'])
            assert model['metrics']['Ненулевых весов'] == count
            expected = f'{n * 2*h/6:g}'.replace('.', ',')
            assert f'| {code} | {n} | {radius} | {expected} | {count} |' in KEY
    a, b = [panel('X.02', 5, n=60, h=.8, k=k)['metrics'] for k in (1, 12)]
    assert a['kNN'] != b['kNN']
    assert a['Ненулевых весов'] == b['Ненулевых весов'] == 14
    assert a['Надарая — Ватсон'] == b['Надарая — Ватсон'] and a['МНК'] == b['МНК']


def test_weighted_distances_and_change_of_units():
    for w in [1, 1.4, 2]:
        rows = panel('X.01', w=w, p=2)['rows'][:2]
        distances = [row[3]**2 for row in rows]
        assert distances == pytest.approx([.25*w+1.69, w+.64])
        if w == 1.4:
            assert distances[0] == pytest.approx(distances[1])
        else:
            assert distances.index(min(distances)) == (1 if w == 1 else 0)
    points = np.array([ast.literal_eval(s) for s in
                       re.findall(r'\([0-9, ]+\)', section(SHEETS[1], 'XPAIR'))])
    assert (points**2 @ [.5, 1]).tolist() == [4.5, 3]
    assert (points**2 @ [3, 1]).tolist() == [7, 13]
    assert np.array_equal(points**2 @ [4, 1], ((points*[2, 1])**2).sum(axis=1))


def test_fourteen_hint_pairs_are_current_and_distinct():
    rows = re.findall(r'^\| (\d{2}\.\d{2}) \| ([123]) \| (.+?) \|$', HINTS, re.M)
    assert len(rows) == len({(key, number) for key, number, _ in rows}) == 14
    for key, number, prompt in rows:
        a, b = [problems.problem(key, seed, int(number)-1) for seed in (0, 21)]
        assert (a[0]['story'], a[0]['question']) != (b[0]['story'], b[0]['question'])
        assert a[1] != b[1]
        assert a[2][1] == b[2][1] and a[2][1].startswith('Какая из величин в условии')
        assert prompt != a[2][1]
