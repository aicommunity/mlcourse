"""Numerical hints are an attempt-local read model of the existing levels."""
import json

import pytest

from mlcourse import problems
from mlcourse.server import Service, _number_hints


@pytest.mark.parametrize("key", list(problems.BANK))
def test_revealed_prefix_matches_original_hint_order(key):
    seed = 193
    for stage in range(3):
        clues = problems.problem(key, seed, stage)[2]
        ex = problems.problem(key, seed, stage, example=True)[0]
        example = ex["story"]+" "+ex["question"]+"\n"+ex["code"]+" → "+ex["answer"]
        expected = [clues[1], clues[0], clues[2], example]
        for level in range(5):
            assert _number_hints(key, seed, stage, level) == expected[:level]


def test_legacy_attempt_help_is_read_only(tmp_path):
    key = "01.09"
    service = Service(tmp_path)
    service.journal.configure("full")
    try:
        # A previous installation stored just level numbers, not hint strings.
        original = service.store.attempt(key)
        seed = original["seed"]
        levels = {"0": 4, "1": 1}
        service.store.update(original, hints=levels, phase=3, note="check", answers={"2":"5"})
        expected = {k: _number_hints(key, seed, int(k), level) for k, level in levels.items()}
        before = service.store.attempt(key)
        args = dict(unit=key, aid=original["id"])
        for _ in range(2):
            reopened = service.api("open", dict(unit=key))
            assert reopened["revealedHints"] == expected
            assert reopened["attempt"]["hints"] == levels
            assert reopened["progress"][key] == 3
        # Another tab may ask for the last hint again.
        exhausted = service.api("hint", dict(args, stage=0))
        assert exhausted == dict(level=4, hint=expected["0"][-1], revealed=expected["0"])
        assert before == service.store.attempt(key)
        advanced = service.api("hint", dict(args, stage=1))
        assert advanced["level"] == 2
        assert advanced["revealed"] == _number_hints(key, seed, 1, 2)
        assert service.api("open", dict(unit=key))["revealedHints"] == {
            "0": expected["0"], "1": advanced["revealed"]
        }
        fresh = service.api("new", dict(unit=key))
        assert fresh["progress"][key] == 3
        assert fresh["revealedHints"] == fresh["attempt"]["hints"] == {}
        assert not service.api("demo", dict(unit=key)).get("revealedHints")
        with pytest.raises(ValueError):
            service.api("hint", dict(args, stage=1))
        records = [json.loads(line) for line in service.journal.export().splitlines()]
        assert [r["level"] for r in records if r.get("kind") == "help"] == [2]
        assert len([r for r in records if r.get("action") == "hint"]) == 1
    finally:
        service.jobs.close()
