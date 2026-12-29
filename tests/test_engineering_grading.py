"""Reproduce the numeric targets and distinguish the three robot validation schemes."""
import numpy as np
import pytest

from mlcourse import cases


@pytest.mark.parametrize("name,correct", [("robot2",5177), ("robot4",5406), ("ai4i",27)])
def test_counts_are_exact(name,correct):
    def verdict(value):
        return cases.check_questions(name,{"q1":value})["verdict"][0]

    if name.startswith("robot"):
        assert len(cases.xy(name)[0].drop_duplicates()) == correct
    for answer in (correct,str(correct),f"{correct},0"):
        assert verdict(answer)
    for answer in (correct+.5,correct-.5,f"{correct},0000000000000001",True,"NaN","inf",""):
        assert not verdict(answer)


def test_robot24_distinct_questions_and_rounding():
    public = cases.public_questions()["robot24"]
    random, choice, time = public
    assert [q["id"] for q in public] == ["q1","q2","q3"]
    assert "случайном стратифицированном" in random["prompt"]
    assert "по времени" in time["prompt"]
    assert "0,86" not in str(public) and "0,72" not in str(public)
    assert choice["type"]=="choice" and all("expected" not in q for q in public)
    for value,correct in [
        ("0,86",True),(.86033,True),("0.855",True),("0.864999999999999999",True),
        ("0.854999999999999999",False),("0.865",False),(".85",False),(".87",False),
        ("0.72",False),("-0,86",False),("1e9999",False),("NaN",False),("0_86",False),
    ]:
        assert cases.check_questions("robot24",{"q1":value})["verdict"][0] is correct
    assert cases.check_questions("robot24",{"q1":"0,86","q2":0,"q3":".72"})["passed"]
    assert not cases.check_questions("robot24",{"q1":"0,86","q2":0})["passed"]
    assert not cases.check_questions("robot24",{"q3":"0,86"})["verdict"][2]


@pytest.mark.parametrize("name,model,split,expected",[
    ("robot2","knn","random",.98662),
    ("robot2","knn","time",.95908), ("robot2","tree","random",1),
    ("robot2","tree","group",1), ("robot4","knn","random",.96426),
    ("robot24","knn","random",.86033),
    ("robot24","knn","time",.71991),
])
def test_robot_scores_match_explanations(name,model,split,expected):
    data=cases.compare(name,model,split,depth=5)
    assert np.mean([r[4] for r in data["rows"]])==pytest.approx(expected,abs=.000005)
    if name=="robot24":
        i=0 if split=="random" else 2
        answer=data["metrics"]["Контроль"]
        assert cases.check_questions(name,{f"q{i+1}":answer})["verdict"][i]


@pytest.mark.parametrize("name,sizes,errors",[
    ("robot2",[1086,1096,1079,1094,1101],[15,15,17,8,24]),
    ("robot4",[1093,1091,1091,1095,1086],[37,38,30,37,44]),
])
def test_robot_groups_and_knn_explanation(name,sizes,errors):
    X=cases.xy(name)[0].to_numpy(dtype=float)
    folds=list(cases._robot_group_splits(X))
    assert [len(va) for _,va in folds]==sizes
    np.testing.assert_array_equal(np.sort(np.concatenate([va for _,va in folds])),np.arange(len(X)))
    for tr,va in folds:
        assert set(map(tuple,X[tr])).isdisjoint(map(tuple,X[va]))

    blocks=cases.estimate(name,"knn","group",5)[0]
    assert [np.count_nonzero(y!=pred) for _,(y,pred) in blocks]==errors
    expected=np.mean([1-e/n for e,n in zip(errors,sizes)])
    data=cases.compare(name,"knn","group")
    assert data["metrics"]["Контроль"]==pytest.approx(expected,abs=5e-9)
    assert f"{expected:.5f}".replace(".",",") in cases.check_questions(name,{"q2":0})["why"][1]


def test_meter_centered_ranks():
    X,y=cases.xy("meter")
    assert X.shape==(180,43)
    groups=[X.to_numpy()[y==label] for label in np.unique(y)]
    sizes=[len(g) for g in groups]
    ranks=[np.linalg.matrix_rank(g-g.mean(axis=0)) for g in groups]
    assert sizes==[51,23,55,51] and ranks==[30,22,30,34]
    assert max(sizes)>X.shape[1]>max(ranks)
    explanation=cases.check_questions("meter",{"q1":0})["why"][0]
    assert "51, 23, 55 и 51" in explanation and "30, 22, 30 и 34" in explanation
