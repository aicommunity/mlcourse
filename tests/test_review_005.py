"""Regression contracts for ML Course 0.0.5 (December 29–30 reviews and systemic analogs)."""
from pathlib import Path
import json
import xml.etree.ElementTree as ET

import pytest

from mlcourse import labs, problems
from mlcourse.courseware import UNITS, model
from mlcourse.server import Service


@pytest.mark.parametrize("key,params", [
    ("01.03", {"kind": 3, "k": 2}),
    ("01.03", {"kind": 3, "k": 3}),
    ("01.03", {"kind": 3, "k": 4}),
    ("03.01", {"eta": 0.095}),
    ("03.01", {"eta": 0.1, "w0": -0.1, "b0": 1.7}),
    ("03.03", {"mode": 0, "eta": 0.5}),
    ("03.04", {"mode": 0, "eta": 0.5}),
    ("03.14", {"view": 0, "method": 0, "initial": 1.0}),
    ("03.14", {"view": 1, "ridge": 0.1}),
    ("07.02", {"k": 2, "shape": 0, "compare": 0}),
    ("07.08", {"k": 2, "shape": 0, "compare": 0}),
    ("07.09", {"mode": 0, "thr": 0.3}),
    ("08.03", {"noise": 0}),
    ("08.06", {"kind": 0}),
    ("08.06", {"kind": 1, "lo": -1, "hi": 0}),
    ("X.16", {"noise": 0}),
])
def test_steplimit_is_independent_of_t(key, params):
    m = model(key)
    base = m.create(params, seed=28)
    s0 = m.evaluate(dict(base, t=0))
    limit = s0.get("stepLimit", m.steps)
    for t in {0, min(1, limit), limit // 2, limit, m.steps}:
        s = m.evaluate(dict(base, t=t))
        assert s.get("stepLimit", m.steps) == limit, (key, params, t)
        assert s["state"]["t"] == min(t, limit)


def test_03_01_divergence_clamps_slider_to_31():
    m = model("03.01")
    base = m.create({"eta": 0.095}, seed=28)
    s0 = m.evaluate(dict(base, t=0))
    s_end = m.evaluate(dict(base, t=40))
    assert s0["stepLimit"] == 31
    assert s_end["stepLimit"] == 31
    assert s_end["state"]["t"] == 31
    assert len(s_end["rows"]) == 32


def test_01_05_tracks_actual_training_point_count():
    m = model("01.05")
    base = m.create({"n": 10}, seed=28)
    s0 = m.evaluate(base)
    assert m.controls["n"][0] == "Базовых примеров"
    assert s0["metrics"]["Обучающих точек"] == 10
    s_edit = m.evaluate(dict(base, edits={"100": [0.25, 0.4, 0], "101": [0.75, -0.4, 0], "0": None}))
    assert s_edit["metrics"]["Обучающих точек"] == 11
    assert s_edit["state"]["params"]["n"] == 10
    assert "Сейчас обучающих точек: 11" in s_edit["summary"]


@pytest.mark.parametrize("key", sorted(set(problems.CODE) | set(labs.LABS)))
def test_source_starter_contains_solve_for_code_and_lab_units(tmp_path, key):
    service = Service(tmp_path)
    try:
        opened = service.api("open", {"unit": key})
        src = opened["source"]
        assert "starter" in src
        assert "def solve(" in src["starter"]
        assert src["text"] == src["starter"]
    finally:
        service.jobs.close()


def test_unpin_and_forecast_deduplication(tmp_path):
    service = Service(tmp_path)
    try:
        opened = service.api("open", {"unit": "01.03"})
        aid = opened["attempt"]["id"]
        owner = opened["owner"]
        s1 = model("01.03").create({"kind": 0, "theta": -3})
        s2 = model("01.03").create({"kind": 0, "theta": 0})
        args = {"unit": "01.03", "aid": aid, "profileId": owner}

        r1 = service.api("pin", {**args, "label": "До прогноза", "state": s1})
        assert len(r1["pins"]) == 1
        # Repeating the exact same forecast baseline must not duplicate the snapshot.
        r2 = service.api("pin", {**args, "label": "До прогноза", "state": s1})
        assert len(r2["pins"]) == 1
        # A different baseline state or custom label is kept separately.
        r3 = service.api("pin", {**args, "label": "До прогноза", "state": s2})
        assert len(r3["pins"]) == 2
        r4 = service.api("pin", {**args, "label": "Мой снимок", "state": s1})
        assert len(r4["pins"]) == 3

        target_id = r4["pins"][0]["id"]
        r5 = service.api("unpin", {**args, "id": target_id})
        assert len(r5["pins"]) == 2
        assert all(p["id"] != target_id for p in r5["pins"])
        assert len(service.store.report()["pins"]) == 2

        with pytest.raises(ValueError):
            service.api("unpin", {**args, "id": target_id})
        with pytest.raises(ValueError):
            service.api("unpin", {**args, "id": "bad"})
        other = service.api("open", {"unit": "01.04"})
        with pytest.raises(ValueError):
            service.api("unpin", {"unit": "01.04", "aid": other["attempt"]["id"], "profileId": owner, "id": r5["pins"][0]["id"]})
    finally:
        service.jobs.close()


def test_bonus_draft_persists_without_changing_progress(tmp_path):
    service = Service(tmp_path)
    try:
        opened = service.api("open", {"unit": "01.07"})
        aid = opened["attempt"]["id"]
        owner = opened["owner"]
        bonus = {"values": ["2", "1", "0", "3"], "passed": True, "why": "Верно"}
        saved = service.api("draft", {
            "unit": "01.07", "aid": aid, "profileId": owner,
            "owner": owner, "version": opened["version"],
            "draft": {"answers": {}, "picks": [], "note": "", "labSummary": None, "bonus": bonus},
        })
        assert not saved.get("conflict")
        reopened = service.api("open", {"unit": "01.07"})
        assert reopened["draft"]["bonus"] == bonus
        assert service.store.progress().get("01.07", 0) == 0
    finally:
        service.jobs.close()


def test_reviewed_widgets_match_course_math():
    widgets_path = Path(__file__).resolve().parents[1] / "mlcourse/course/widgets.json"
    data = json.loads(widgets_path.read_text(encoding="utf8"))

    pn = data["reading"]["pn_informativity"]
    assert pn.get("signed") is True
    assert pn["lines"][1]["expr"] == "3 - sqrt(x)"

    oob = data["reading"]["oob_prob"]
    assert "признак" in oob["title"].lower()
    assert "строк" not in oob["title"].lower()

    pen = data["reading"]["penalties_four"]
    exprs = [l["expr"] for l in pen["lines"]]
    assert "ln(1 + x^2)" in exprs
    assert any("x <= 1" in e for e in exprs)
    assert "exp(-x)" not in " ".join(exprs)

    d0407 = data["derivations"]["04.07"]
    assert d0407["params"]["exprB"] == "ln(1 + x^2)"
    assert "x <= 1" in d0407["params"]["exprC"]

    assert "½" in data["reading"]["rvm_occams"]["lines"][0]["name"]
    assert "4" in data["reading"]["comboost_band"]["lines"][1]["name"]
    assert "0,3" in data["reading"]["kernel_gram"]["lines"][1]["name"]


def test_all_static_svgs_text_stays_inside_viewbox():
    fig_dir = Path(__file__).resolve().parents[1] / "mlcourse/ui/fig"
    svgs = sorted(fig_dir.glob("*.svg"))
    assert len(svgs) >= 47
    clipped = []
    for path in svgs:
        root = ET.fromstring(path.read_text(encoding="utf8"))
        vb = [float(v) for v in root.attrib["viewBox"].split()]
        vx0, vy0, vw, vh = vb
        for el in root.iter():
            if not el.tag.endswith("text"):
                continue
            txt = "".join(el.itertext()).strip()
            if not txt:
                continue
            x = float(el.attrib.get("x", 0))
            y = float(el.attrib.get("y", 0))
            fs = float(el.attrib.get("font-size", 12))
            anchor = el.attrib.get("text-anchor", "start")
            w = len(txt) * fs * 0.56
            x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
            x1 = x + w / 2 if anchor == "middle" else (x if anchor == "end" else x + w)
            if x0 < vx0 - 2 or x1 > vx0 + vw + 2 or y - fs < vy0 - 2 or y > vy0 + vh + 2:
                clipped.append((path.name, txt, round(x0, 1), round(x1, 1), round(y, 1), vw, vh))
    assert not clipped, clipped
