"""One profile may be open in more than one Learn tab."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import pytest

from mlcourse.courseware import model
from mlcourse.server import Service
from mlcourse.storage import AttemptChanged


@pytest.fixture
def service(tmp_path):
    srv = Service(tmp_path)
    try:
        yield srv
    finally:
        srv.jobs.close()


def opened(service, unit="01.09"):
    data = service.api("open", dict(unit=unit))
    return dict(unit=unit, aid=data["attempt"]["id"], profileId=data["owner"],
                owner=data["owner"], stateVersion=data["stateVersion"])


@pytest.mark.parametrize("stage", [-1, 3, 0.1, True, None, "01"])
def test_bad_hint_index_is_read_only(service, stage):
    args = opened(service)
    before = service.store.attempt("01.09")
    with pytest.raises(ValueError):
        service.api("hint", dict(args, stage=stage))
    assert service.store.attempt("01.09") == before


@pytest.mark.parametrize("action,data", [
    ("hint", {"stage": 0}), ("draft", {"version": 0, "draft": {}}),
    ("remember", {"state": {}}), ("remember", {"state": {}, "stateEdited": False}), ("new", {}),
])
def test_stale_tab_does_not_recreate_attempt_after_reset(service, action, data):
    args = opened(service)
    service.api("reset", {"confirm": "СБРОС"})
    assert not service.api("report", {})["attempts"]
    with pytest.raises(AttemptChanged):
        service.api(action, dict(args, **data))
    report = service.api("report", {})
    assert not report["attempts"] and not report["progress"]


def test_new_rejects_replaced_attempt_and_old_profile(service):
    args = opened(service)
    fresh = service.api("new", args)
    with pytest.raises(AttemptChanged):
        service.api("new", args)
    assert service.store.attempt("01.09") == fresh["attempt"]
    service.api("reset", {"confirm": "СБРОС"})
    latest = opened(service)
    assert args["aid"] == latest["aid"] and args["profileId"] != latest["profileId"]
    with pytest.raises(AttemptChanged):
        service.api("new", args)
    assert len(service.api("report", {})["attempts"]) == 1


def test_repeated_hint_request_never_advances_or_records_extra_help(service):
    service.journal.configure("full")
    args = dict(opened(service), stage="0")
    for level in (1, 2, 3, 4):
        for bad in (0, level+1, 1.5, True, None):
            with pytest.raises(ValueError):
                service.api("hint", dict(args, level=bad))
        response = service.api("hint", dict(args, level=level))
        assert response["level"] == len(response["revealed"]) == level
        before = service.store.attempt("01.09")
        for retry in (level, 1):
            assert service.api("hint", dict(args, level=retry)) == response
        assert service.store.attempt("01.09") == before
    records = list(map(json.loads, service.journal.export().splitlines()))
    assert [r["level"] for r in records if r.get("kind") == "help"] == [1, 2, 3, 4]
    assert sum(r.get("action") == "hint" for r in records) == 4


def after_first_read(monkeypatch, service, callback):
    """Interleave two requests after their initial attempt validation."""
    original = service.store.attempt

    def once(*args, **kwargs):
        record = original(*args, **kwargs)
        monkeypatch.setattr(service.store, "attempt", original)
        callback()
        return record

    monkeypatch.setattr(service.store, "attempt", once)


@pytest.mark.parametrize("stages", [(0, 0), (0, 1)])
def test_two_services_share_hint_levels(service, tmp_path, monkeypatch, stages):
    service.journal.configure("full")
    args = opened(service)
    other = Service(tmp_path)
    try:
        # Both services have read the same old dictionary. The writer must
        # refresh it under the profile lock, including for a duplicate click.
        barrier = Barrier(2, timeout=10)
        for srv in (service, other):
            after_first_read(monkeypatch, srv, barrier.wait)
        with ThreadPoolExecutor(2) as pool:
            requests = [pool.submit(srv.api, "hint", dict(args, stage=stage, level=1))
                        for srv, stage in zip((service, other), stages)]
            assert [job.result(timeout=15)["level"] for job in requests] == [1, 1]
        assert service.store.attempt("01.09")["hints"] == {str(i): 1 for i in stages}
        records = list(map(json.loads, service.journal.export().splitlines()))
        assert sum(r.get("kind") == "help" for r in records) == len(set(stages))
        assert sum(r.get("action") == "hint" for r in records) == len(set(stages))
    finally:
        other.jobs.close()


@pytest.mark.parametrize("reset", [False, True])
def test_hint_rechecks_attempt_before_writing(service, tmp_path, monkeypatch, reset):
    args = opened(service)
    other = Service(tmp_path)
    try:
        def replace():
            if reset:
                other.api("reset", {"confirm": "СБРОС"})
                assert opened(other)["aid"] == args["aid"]
            else:
                other.api("new", args)

        after_first_read(monkeypatch, service, replace)
        with pytest.raises(AttemptChanged):
            service.api("hint", dict(args, stage=0, level=1))
        assert other.store.attempt("01.09", create=False)["hints"] == {}
    finally:
        other.jobs.close()


def test_unmodified_tab_and_stale_edits_preserve_latest_experiment(service):
    key = "02.04"
    args = opened(service, key)
    m = model(key)
    changed = m.create({"h": 5})
    response = service.api("remember", dict(args, state=changed, stateEdited=True))
    assert response["ok"] and response["stateVersion"] != args["stateVersion"]
    # Retry after losing the response to a committed edit.
    assert service.api("remember", dict(args, state=changed)) == response
    assert service.api("remember", dict(args, state=m.create(), stateEdited=False)) == {"ok": True}
    stale = service.api("remember", dict(args, state=m.create({"h": 2}), stateEdited=True))
    assert stale["conflict"] and stale["state"] == changed
    assert stale["stateVersion"] == response["stateVersion"]
    assert service.store.attempt(key)["state"] == changed
    updated = service.api("remember", dict(args, stateVersion=response["stateVersion"], state=m.create()))
    assert updated["ok"] and updated["stateVersion"] != response["stateVersion"]
    assert service.store.attempt(key)["state"] == m.create()
