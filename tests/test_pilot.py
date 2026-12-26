"""Synthetic records only. No access to course profiles, participants or their logs."""

import csv

import pytest

from tools import pilot


def observation(person="P01", task="MATRIX", wave="first", **values):
    return dict({"person": person, "task": task, "wave": wave, "status": "observed"}, **values)


def sheet(tmp_path, rows):
    path = tmp_path / "input.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, pilot.FIELDS, delimiter=";")
        writer.writeheader()
        writer.writerows(rows)
    return path


def run_report(source, output, size=5):
    return pilot.main(["report", str(source), "--participants", str(size), "--out", str(output)])


@pytest.mark.parametrize("size", [5, 6, 7, 8])
def test_template_covers_both_waves_and_empty_report(tmp_path, size):
    path = tmp_path / "sheet.csv"
    cmd = ["template", "--participants", str(size), "--out", str(path)]
    assert pilot.main(cmd) == 0
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbfperson;task;wave;days;status;")
    rows, prefix = pilot.read_sheet(path, size)
    assert prefix == "P" and len(rows) == size * 8 * 2
    assert {task for _, task, _ in rows} == {
        "START", "MATRIX", "NUMBER", "LAB", "FORECAST", "EXPORT", "X02", "XPAIR"}
    assert all(r == pilot.Observation("") for r in rows.values())
    report = pilot.report(path, size)
    assert f"| MATRIX | 0/{size} | 0 | 0 | {size} | — | — | — | — |" in report
    assert "0/0" not in report and "порог не достигнут" in report
    assert pilot.main(cmd) == 2 and path.read_bytes() == data


@pytest.mark.parametrize("size", [0, 4, 9])
def test_group_size_is_bounded(tmp_path, size):
    with pytest.raises(SystemExit) as exc:
        pilot.main(["template", "--participants", str(size), "--out", str(tmp_path / "bad.csv")])
    assert exc.value.code == 2 and not list(tmp_path.iterdir())


def test_distinct_denominators_for_results_corrections_times_and_refusals(tmp_path):
    path = sheet(tmp_path, [
        observation(first=1, solved=1, hint="none", explanation=2, minutes="2,5", wait_s=0,
                    difficulty="none"),
        observation("P02", first=0, solved=1, self_corrected=1, hint="none", explanation=1,
                    minutes="4.5", difficulty="python"),
        observation("P03", first=0, solved=1, self_corrected=0, hint="python", explanation=0,
                    wait_s=12, difficulty="python|math"),
        observation("P04", first=0, solved=0),
        observation("P05", minutes=7),
        observation("P06", status="refused"),
        observation("P07", status="missed"),
        # P08 has no rows. The planned denominator and absent count must still include it.
    ])
    target = tmp_path / "report.md"
    assert run_report(path, target, 8) == 0
    text = target.read_text(encoding="utf-8")
    assert "| MATRIX | 5/8 | 1 | 1 | 1 | 1/4 | 3/4 | 2/3 | 1/2 |" in text
    assert "| MATRIX | 3 | 2 | 0 | 0 | 1 | 0 | 3 | 1 | 1 | 1 |" in text
    assert "| MATRIX | 4,5 [3,5–5,75] · 3 | 6 [3–9] · 2 | 3 |" in text
    assert "| MATRIX | Python | 2/3 |" in text
    assert "| MATRIX | Математика |" not in text
    assert "P01" not in text and "P06" not in text
    assert run_report(path, target, 8) == 2 and target.read_text(encoding="utf-8") == text


def test_transfers_match_person_and_task_with_inclusive_dates(tmp_path):
    rows = []
    for i, (start, end, days) in enumerate(
        [(1, 1, 7), (0, 1, 14), (1, 0, 10), (0, 0, 8), (1, 1, 6), (0, 1, 15),
         (1, 1, ""), (1, "", 12)], 1
    ):
        person = f"P{i:02}"
        rows.append(observation(person, solved=start, hint="none"))
        rows.insert(0, observation(person, wave="followup", days=days, solved=end,
                                   hint="concept" if i == 1 else "none"))
    rows.append(observation("P03", "LAB", "followup", days=10, solved=1))
    rows.append(observation("P07", "LAB", solved=1))
    text = pilot.report(sheet(tmp_path, rows), 8)
    pairs = text.split("## Новый вариант")[1]
    assert "| MATRIX | 4/8 | 1 | 1 | 1 | 1 | 2/4 | 1/2 | 0/2 |" in pairs
    assert "| MATRIX | 0 | 0 | 1 | 2 | 1 |" in pairs
    assert "| LAB | 0/8 | 0 | 0 | 0 | 0 | — | — | — |" in pairs
    assert "| LAB | 7 | 1 | 0 | 0 | 0 |" in pairs


def test_one_followup_per_person_without_imputing_missing_interval(tmp_path):
    rows = [observation(task="X02", wave="followup", days=7, solved=1),
            observation(task="XPAIR", wave="followup", days=15, solved=1)]
    with pytest.raises(pilot.SheetError, match="разные интервалы"):
        pilot.report(sheet(tmp_path, rows), 5)
    rows[1]["days"] = ""
    records, _ = pilot.read_sheet(sheet(tmp_path, rows), 5)
    assert records["P01", "XPAIR", "followup"].days is None


def test_interrupted_attempt_is_not_a_failed_self_correction(tmp_path):
    rows = [observation(first=0, hint="none"), observation("P02", first=0, self_corrected=0, hint="python")]
    records, _ = pilot.read_sheet(sheet(tmp_path, rows), 5)
    assert records["P01", "MATRIX", "first"].self_corrected is None
    assert records["P02", "MATRIX", "first"].self_corrected == 0


def test_repeated_difficulty_requires_different_people(tmp_path):
    rows = [observation(difficulty="transfer|other"),
            observation(wave="followup", days=9, difficulty="transfer|other"),
            observation(task="LAB", difficulty="transfer"),
            observation("P02", "LAB", difficulty="transfer"),
            observation("P03", "LAB", difficulty="none")]
    text = pilot.report(sheet(tmp_path, rows), 5).split("## Повод для разбора")[1]
    assert "| Все задачи | Перенос | 2/3 |" in text
    assert "| LAB | Перенос | 2/3 |" in text
    assert "MATRIX" not in text and "Другое" not in text


def test_x_topics_require_both_results_from_one_meeting_and_person(tmp_path):
    rows = [
        observation("P01", "X02", solved=1), observation("P01", "XPAIR", solved=0),
        observation("P02", "X02", solved=0), observation("P02", "XPAIR", solved=1),
        observation("P03", "X02", solved=1), observation("P03", "XPAIR", "followup", solved=1),
        observation("P04", "X02", "followup", solved=1), observation("P04", "XPAIR", status="refused"),
        observation("P05", "X02", "followup", solved=1), observation("P05", "XPAIR", "followup", solved=1),
    ]
    text = pilot.report(sheet(tmp_path, rows), 5)
    assert "| Первая встреча | 2/5 | 0 | 1 | 1 | 0 |" in text
    assert "| Повторная встреча | 1/5 | 1 | 0 | 0 | 0 |" in text


def test_missing_help_and_single_time_measurement(tmp_path):
    rows = [observation(solved=1, hint="none", minutes="1,25"),
            observation(wave="followup", solved=1, days=8)]
    text = pilot.report(sheet(tmp_path, rows), 5)
    assert "| MATRIX | 1,25 · 1 | — | 0 |" in text
    assert "| MATRIX | 1/5 | 0 | 0 | 0 | 1 | 1/1 | 1/1 | — |" in text


@pytest.mark.parametrize("changes", [
    {"person": "P00"}, {"person": "P06"}, {"task": "X01"}, {"wave": "retry"},
    {"status": "unknown"}, {"status": ""}, {"status": "refused"}, {"status": "missed"},
    {"minutes": "nan"}, {"minutes": "0"}, {"wait_s": "-1"}, {"days": "9"},
    {"wave": "followup", "days": "7.5"}, {"explanation": "3"}, {"hint": "secret"},
    {"first": "2"}, {"solved": "0.5"}, {"difficulty": "none|other"},
    {"difficulty": "math|math"}, {"difficulty": "unknown"}, {"self_corrected": 1},
    {"first": 1, "self_corrected": 0}, {"first": 1, "solved": 0},
    {"first": 1, "hint": "interface"},
    {"first": 0, "solved": 1, "hint": "solution", "self_corrected": 1},
    {"first": 0, "solved": 1, "hint": "none", "self_corrected": 0},
    {"first": 0, "solved": 0, "hint": "none", "self_corrected": 1},
    {"first": 0, "self_corrected": 0, "hint": "none"},
    {"first": 0, "self_corrected": 0, "solved": 1},
])
def test_invalid_observations_are_not_silently_reported(tmp_path, changes):
    path = sheet(tmp_path, [observation(**{"minutes": 5, **changes})])
    with pytest.raises(pilot.SheetError, match="Строка 2"):
        pilot.report(path, 5)


def test_refuse_duplicates_even_when_outcomes_differ_or_one_row_is_blank(tmp_path):
    for second in (observation(solved=1), observation(solved=0), observation(status="")):
        with pytest.raises(pilot.SheetError, match="Повтор"):
            pilot.report(sheet(tmp_path, [observation(solved=1), second]), 5)
    for row in [observation(), observation(wave="followup", days=9, status="refused")]:
        with pytest.raises(pilot.SheetError):
            pilot.report(sheet(tmp_path, [row]), 5)


@pytest.mark.parametrize("field", pilot.FIELDS)
def test_no_arbitrary_text_or_input_path_in_report_or_errors(field, tmp_path, capsys):
    marker = "=PRIVATE@example.invalid"
    row = observation(solved=1)
    row[field] = marker
    path = sheet(tmp_path, [row])
    target = tmp_path / "bad.md"
    assert run_report(path, target) == 2 and not target.exists()
    err = capsys.readouterr().err
    assert "Строка 2" in err and marker not in err and str(tmp_path) not in err


@pytest.mark.parametrize("payload", [
    b"person;extra\n", b"\xff", b"", ";".join(pilot.FIELDS).encode() + b"\nP01;START\n",
    ";".join(pilot.FIELDS).encode() + b'\n"unterminated',
])
def test_bad_files_create_no_report(tmp_path, payload):
    source, target = tmp_path / "bad.csv", tmp_path / "bad.md"
    source.write_bytes(payload)
    assert run_report(source, target) == 2 and not target.exists()


def test_rehearsal_is_labelled_even_after_reanalysis_and_cannot_mix(tmp_path):
    demo = tmp_path / "demo"
    assert pilot.main(["rehearse", "--out", str(demo)]) == 0
    text = (demo / "synthetic.md").read_text(encoding="utf-8")
    assert text.startswith("# Синтетическая репетиция") and "T01" not in text
    assert text == pilot.report(demo / "synthetic.csv", 5)
    assert "| START | 3/5 | 0 | 1 | 1 | 1 | 2/3 | 1/2 | 0/1 |" in text
    assert pilot.main(["rehearse", "--out", str(demo)]) == 2
    with pytest.raises(pilot.SheetError, match="смешивать"):
        pilot.report(sheet(tmp_path, [observation(solved=1), observation("T02", solved=1)]), 5)
