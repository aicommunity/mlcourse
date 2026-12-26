"""Shared numeric and semantic expectations for the model and browser checks.

The TSV contains reviewed, fixed examples at seed 0. Keep it independent of the
production POE dictionary. The trend describes the *metric*, not the slider.
An explanation is identified by its meaning-bearing phrase, never its position.
"""

import csv
import json
import math
from pathlib import Path


DIRECTIONS = {'-': 'Уменьшится', '=': 'Сохранится', '+': 'Увеличится'}
SECOND = {'05.05': ('Ошибок на обучении', 50, 6, '-')}


def references():
    path = Path(__file__).resolve().parents[1] / 'tests' / 'forecast_reference.tsv'
    with path.open(encoding='utf8', newline='') as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    by_key = {row['lesson']: row for row in rows}
    assert len(by_key) == len(rows) == 98
    return by_key


def expected_state(ref, after):
    params = json.loads(ref['fixed'])
    if ref['knob']:
        params[ref['knob']] = float(ref['to' if after else 'from'])
    return dict(seed=0, t=int(ref['t1' if after else 't0']), params=params, edits={})


def explanation_index(ref, options):
    indices = [i for i, option in enumerate(options) if ref['reason'] in option]
    assert len(indices) == 1, (ref['lesson'], ref['reason'], options)
    return indices[0]


def check_example(ref, card, result):
    key = ref['lesson']
    assert ref['question'] in card['question'], (key, card['question'])
    assert ref['feedback'] in card['why'], (key, card['why'])
    assert explanation_index(ref, card['explain']) == card['correctExplain'], key
    assert (ref['knob'] or None) == card['targetParam'], key
    if ref['knob']:
        assert float(ref['to']) == card['targetValue'], key
    for after, field in enumerate(('before', 'after')):
        state = expected_state(ref, after)
        assert result[field]['state'] == state, (key, field, result[field]['state'], state)
        # An unreachable explicit step can silently get clamped to the right value.
        requested = card.get('targetT' if after else 'baseT')
        assert requested is None or requested == state['t'], (key, field, requested)
    assert card['metric'] == ref['metric'], key
    metrics = [(ref['metric'], float(ref['before']), float(ref['after']), ref['trend'])]
    if key in SECOND:
        metrics.append(SECOND[key])
        assert card['secondMetric'] == SECOND[key][0], key
    else:
        assert not card.get('secondMetric'), key
    for name, first, last, trend in metrics:
        a, b = (result[field]['metrics'][name] for field in ('before', 'after'))
        assert math.isclose(a, first, rel_tol=1e-6, abs_tol=1e-8), (key, name, a, first)
        assert math.isclose(b, last, rel_tol=1e-6, abs_tol=1e-8), (key, name, b, last)
        assert {'-': a > b, '=': a == b, '+': a < b}[trend], (key, name, a, b, trend)
