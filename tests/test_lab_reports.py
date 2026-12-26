import pytest
import json
from mlcourse import labs, lab_reports, problems
from mlcourse.courseware import code
from tools.lab_examples import valid_summary


@pytest.mark.parametrize("unit,bad", [
    ("P.01", {"mean": 5}), ("P.02", {"k": 121}), ("P.03", {"c2": .2}),
    ("P.04", {"fit": -1}), ("P.05", {"nodes2": 4}), ("P.06", {"changed": 43}),
    ("P.07", {"sil2": 1.1}), ("P.08", {"r2_2": 1.01}), ("P.09", {"accepted3": 3}),
    ("P.10", {"mass": .52}), ("P.11", {"xor": "0 1 1"}), ("P.12", {"height": 8})
])
def test_fields(unit, bad):
    assert set(labs.LABS) == set(lab_reports.SCHEMAS)
    form = valid_summary(unit)
    assert lab_reports.validate(unit, form) == form
    field = next(x for x in lab_reports.SCHEMAS[unit]["fields"] if x["kind"] != "text" and not x["optional"])
    for change in (bad, {"_version": 999}, *({field["key"]: x} for x in ("", "NaN", "1e309", True, None, []))):
        with pytest.raises(ValueError):
            lab_reports.validate(unit, {**form, **change})
    assert lab_reports.validate(unit, json.loads(json.dumps(form))) == form


def test_edge_reports():
    for key, changes in [('P.01',dict(mean=4)),('P.02',dict(train=140)),
                         ('P.04',dict(shapes='0×64 и 50×64')),('P.09',dict(errors2=2))]:
        with pytest.raises(ValueError):
            lab_reports.validate(key, {**valid_summary(key), **changes})
    assert lab_reports.validate("P.07", {**valid_summary("P.07"), "sil2": ""}).get("sil2") is None
    assert lab_reports.validate("P.08", {**valid_summary("P.08"), "r2_1": "−0,25"})["r2_1"] == -.25
    for rows in (0, 2):
        form = dict(rows=rows, minimum=0, maximum=0, mean=0, letters=0, _version=1)
        assert lab_reports.validate("P.01", form) == form
    with pytest.raises(ValueError):
        lab_reports.validate("P.09", {**valid_summary("P.09"), "errors3": 1})


@pytest.mark.parametrize("unit,changes", [
    ("P.01", {"rows": 0}), ("P.01", {"mean": 2.01}), ("P.01", {"letters": 7}),
    ("P.02", {"train": 1, "k": 1}), ("P.02", {"train": 140}),
    ("P.02", {"folds": 151}), ("P.02", {"folds": "5.0000000000000000001"}),
    ("P.02", {"k": "0e999999999999999999999"}),
    ("P.03", {"c1": "1,0"}), ("P.03", {"norm1": -1}),
    ("P.04", {"shapes": "80×64 и 60×63"}), ("P.04", {"gamma": 0}),
    ("P.05", {"nodes1": 5}), ("P.05", {"depth2": 3}), ("P.05", {"nodes2": 301, "depth2": 10}),
    ("P.06", {"queries": 1, "changed": 2}),
    ("P.07", {"method3": " dbscan "}), ("P.07", {"ari1": -.51}),
    ("P.08", {"method1": "Ridge"}), ("P.08", {"mse2": -1}),
    ("P.09", {"tau2": 0}), ("P.09", {"accepted2": 3}), ("P.09", {"errors2": 2}),
    ("P.09", {"tau3": 1, "accepted3": 1}),
    ("P.10", {"error": 0}), ("P.10", {"error": .5}), ("P.10", {"total": .9}),
    ("P.11", {"delta": .001}), ("P.11", {"index": "0"}), ("P.11", {"xor": "0 1 1 2"}),
    ("P.12", {"h": 9}), ("P.12", {"w": 3}), ("P.12", {"folds": 1798}),
])
def test_linked_report_constraints(unit, changes):
    with pytest.raises(ValueError, match=" — "):
        lab_reports.validate(unit, {**valid_summary(unit), **changes})


def test_iris_all_admissible_fold_counts():
    form = valid_summary("P.02")
    for folds in range(2, 151):
        # Assign row numbers round-robin. The largest held-out group leaves the smallest train.
        sizes = [len(range(i, 150, folds)) for i in range(folds)]
        train = sum(sizes)-max(sizes)
        candidate = dict(form, folds=folds, train=train, k=train)
        assert lab_reports.validate("P.02", candidate) == candidate
        for incorrect in (dict(train=train-1, k=1), dict(train=train+1), dict(k=train+1)):
            with pytest.raises(ValueError):
                lab_reports.validate("P.02", {**candidate, **incorrect})


def test_iris_drafts_and_final_report_after_restart(tmp_path):
    from mlcourse.server import Service
    from test_learning import BODIES, run

    unit = "P.02"
    s = Service(tmp_path)
    try:
        opened = s.api("open", dict(unit=unit))
        base = dict(unit=unit, aid=opened["attempt"]["id"])
        good = valid_summary(unit)
        bad = dict(good, train=1, k=1)
        note = "Для одних и тех же пяти блоков Iris сравнил равные голоса и взвешивание по расстоянию."
        reflection = dict(base, note=note, summary=good)
        for version, form in enumerate(({}, bad)):
            change = dict(base, owner=opened["owner"], version=version, draft=dict(summary=form))
            assert s.api("draft", change)["version"] == version+1
        with pytest.raises(ValueError):
            s.api("reflection", reflection)
        source = s.api("source", base)["text"].replace("return None", BODIES[1])
        assert run(s, base, source)["passed"]
        for form in (bad, dict(good, train=140)):
            with pytest.raises(ValueError, match="обучающей части"):
                s.api("reflection", dict(reflection, summary=form))
        assert s.store.progress()[unit] == 2
    finally:
        s.jobs.close()
    s = Service(tmp_path)
    try:
        assert s.api("open", dict(unit=unit))["draft"]["summary"] == bad
        assert s.store.progress()[unit] == 2
        assert s.api("reflection", reflection)["phase"] == 3
    finally:
        s.jobs.close()
    s = Service(tmp_path)
    try:
        assert s.store.progress()[unit] == 3
        assert s.api("open", dict(unit=unit))["attempt"]["answers"]["summary"] == good
    finally:
        s.jobs.close()


def test_labelled_p09_example(capsys):
    source = code("P.09", 0).replace("return None",
        "return [r.argmax() if abs(r[0]-r[1])>tau else -1 for r in P]")
    exec(source, {"__name__":"__main__"})
    assert [s.split("принято ")[1] for s in capsys.readouterr().out.splitlines()] == [
        "3 ошибок 1", "2 ошибок 0", "0 ошибок 0"]


def test_explained_precision():
    key="01.01"
    seed=next(s for s in range(5000) if problems.problem(key,s,1)[1] == 5/21)
    for value, cause in [("","empty"),("1e400","invalid"),("0,238","precision"),("−0.2381","sign"),
                         ("0,2381","correct"),("0.2381","correct")]:
        ok=problems.matches(value,5/21)
        category, explanation=problems.feedback(key,seed,1,value,ok)
        assert category==cause and bool(explanation)!=ok
    assert problems.matches("2",2) and problems.matches("0",0)
    assert problems.matches("1.000050",1) and not problems.matches("1.000052",1)
