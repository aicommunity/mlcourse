"""Verify quiz history, report recovery and the installer barrier on disposable profiles."""

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

from playwright.sync_api import expect, sync_playwright

from mlcourse.cases import CASE_QUESTIONS
from mlcourse.server import create_server


@contextmanager
def course(browser, home, *, tray=False):
    server = create_server(home)
    service = server.service
    service.tray = tray
    service.store.profile(name="ProfileMarker")
    service.journal.configure("full")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ctx = browser.new_context(accept_downloads=True)
    ctx.set_default_timeout(30000)
    errors = []
    ctx.on("page", lambda page: page.on("pageerror", lambda e: errors.append(str(e))))
    ctx.on("requestfailed", lambda req: errors.append((req.url,req.failure))
           if req.failure and "CONNECTION_REFUSED" in req.failure else None)
    try:
        yield ctx, f"http://127.0.0.1:{server.server_port}/#", service
        assert not errors, errors[:2]
    finally:
        ctx.close()
        server.shutdown()
        server.server_close()
        service.jobs.close()


def download(p, button):
    with p.expect_download() as waiting:
        p.click(button)
    return waiting.value.path().read_text(encoding="utf-8-sig")


def verify_exports(p, *, cases, private):
    expect(p.locator("#json")).to_be_enabled()
    data = json.loads(download(p, "#json"))
    html = download(p, "#html")
    p.evaluate("window.printed=false; window.print=()=>window.printed=true")
    p.click("#print")
    assert p.evaluate("window.printed")
    p.emulate_media(media="print")
    printed = p.inner_text("#preview")
    p.emulate_media(media="screen")
    preview = p.inner_text("#preview")
    assert printed and "Прогресс" in printed
    assert bool(data.get("caseRuns")) == cases
    for text in (preview, html, printed):
        assert ("Инженерные задачи ·" in text) == cases
        assert ("5177" in text) == (private and cases)
    for text in (preview, html, printed, json.dumps(data, ensure_ascii=False)):
        assert "PrivateParam" not in text
        for marker in ("ProfileMarker", "CodeMarker", "AnswerMarker"):
            assert (marker in text) == private, marker
    for row in data.get("caseRuns", []):
        assert ("answers" in row) == private
        if not private:
            assert "questions" not in row["params"]
    return data


def answer(p, number, choice):
    p.fill('[data-case-q="q1"]', number)
    p.check(f'input[name=case_q_q2][value="{choice}"]')
    with p.expect_response("**/api/case_check") as response:
        p.click("#caseCheckBtn")
    expect(p.locator("#caseCheckBtn")).to_be_enabled()
    return response.value.json()


def check_history(ctx, url, service, *, initial=()):
    p = ctx.new_page()
    p.goto(url + "history")
    expect(p.locator("#json")).to_be_enabled()
    assert len(json.loads(download(p, "#json"))["caseRuns"]) == len(initial)
    store = service.store
    attempt = store.attempt("01.02")
    store.update(attempt, answers={"0": "AnswerMarker"})
    ref = dict(unit="01.02", aid=attempt["id"])
    src = service.api("source", ref)
    service.api("save", dict(ref, hash=src["hash"], text=src["text"] + "\n# CodeMarker"))
    p.goto(url + "cases/robot2")
    p.click("#estimate")
    p.wait_for_selector("#caseResult .matrix", timeout=90000)
    p.goto(url + "history")
    rows = json.loads(download(p, "#json"))["caseRuns"]
    assert len(rows) == len(initial) + 1 and rows[0]["type"] == "compare"

    p.goto(url + "cases/robot2")
    positions = []
    for name, questions in CASE_QUESTIONS.items():
        p.select_option("#dataset", name)
        for q in questions:
            if q["type"] == "choice":
                values = p.locator(f'input[name=case_q_{q["id"]}]').evaluate_all("els=>els.map(e=>Number(e.value))")
                assert sorted(values) == list(range(len(q["options"])))
                positions.append(values.index(q["expected"]))
            else:
                field = p.locator(f'[data-case-q="{q["id"]}"]')
                expect(field).to_have_accessible_name(q["answerSpec"]["label"])
    assert len(set(positions)) >= 3, positions
    p.select_option("#dataset", "robot2")
    for number, choice, expected in [
        ("5177", 0, [True, True]), ("5177", 1, [True, False]), ("0", 1, [False, False])
    ]:
        result = answer(p, number, choice)
        assert result["verdict"] == expected
        assert store.case_runs()[0]["verdict"]["verdict"] == expected
        p.goto(url + "home")
        p.wait_for_selector(".hero")
        p.goto(url + "cases/robot2")
        expect(p.locator("[data-case-q=q1]")).to_have_value(number)
        expect(p.locator("input[name=case_q_q2]:checked")).to_have_value(str(choice))
        expect(p.locator("input[name=case_q_q2]:checked + span")).to_have_text(
            CASE_QUESTIONS["robot2"][1]["options"][choice]
        )
        expect(p.locator("[id^=caseWhy_]")).to_have_text(
            ["✓ Верно" if ok else "Ответ не совпал" for ok in expected]
        )
    p.goto(url + "history")
    p.check("#codeOpt")
    p.check("#answersOpt")
    data = verify_exports(p, cases=True, private=True)
    assert [r["verdict"]["passed"] for r in data["caseRuns"][:3]] == [False, False, True]
    snapshot = data["caseRuns"][0]["params"]["questions"]
    assert snapshot == [
        {k:q[k] for k in ("id", "type", "prompt", "options") if k in q}
        for q in CASE_QUESTIONS["robot2"]
    ]
    assert CASE_QUESTIONS["robot2"][1]["options"][0] in p.inner_text("#preview")
    assert p.inner_text("#preview").count("Все верны") == (4 if initial else 1)
    assert p.inner_text("#preview").count("Есть ошибки") == (3 if initial else 2)
    p.uncheck("#casesOpt")
    verify_exports(p, cases=False, private=True)
    p.check("#casesOpt")
    for field in ("answers", "profile", "code"):
        p.uncheck("#" + field + "Opt")
    verify_exports(p, cases=True, private=False)
    print("Migrated" if initial else "New", "profile, option positions", positions,
          "quiz history and projections OK", flush=True)


def check_recovery(ctx, url, service):
    p = ctx.new_page()
    p.goto(url + "cases/robot2")
    expect(p.locator("[id^=caseWhy_]")).to_have_text(["Ответ не совпал", "Ответ не совпал"])
    expect(p.locator("input[name=case_q_q2]:checked")).to_have_value("1")
    # Keep the application service unchanged. Supply an unreadable optional
    # section on the first two requests to test both recovery paths.
    broken = dict(service.store.report(), caseRuns=[None])
    p.route("**/api/report", lambda route: route.fulfill(json=broken), times=2)
    p.goto(url + "history")
    expect(p.locator("#reportError")).to_contain_text("Инженерные задачи")
    assert not p.inner_text("#preview")
    assert all(p.is_disabled(button) for button in ("#json", "#html", "#print"))
    p.click("#reportExclude")
    expect(p.locator("#json")).to_be_enabled()
    p.uncheck("#profileOpt")
    verify_exports(p, cases=False, private=False)
    p.route("**/api/report", lambda route: route.fulfill(json=broken), times=1)
    p.check("#casesOpt")
    expect(p.locator("#reportError")).to_be_visible()
    p.click("#reportRetry")
    verify_exports(p, cases=True, private=False)

    # A corrupt hints field fails while rendering attempts, after selection.
    corrupt = service.store.report()
    corrupt["attempts"][0]["hints"] = "["
    p.route("**/api/report", lambda route: route.fulfill(json=corrupt), times=2)
    p.check("#codeOpt")
    expect(p.locator("#reportError")).to_contain_text("Попытки")
    p.click("#reportExclude")
    assert not verify_exports(p, cases=True, private=False)["attempts"]
    p.uncheck("#codeOpt")
    p.check("#attemptsOpt")
    expect(p.locator("#json")).to_be_enabled()

    # Hold a full, identifiable response until a newer filtered request completes.
    p.evaluate("""() => {
      const request=window.fetch
      window.fetch=async (url,options)=>{
        const result=await request(url,options)
        if(url==='/api/report' && JSON.parse(options.body).code){
          await new Promise(resolve=>window.releaseReport=resolve)
          window.oldReleased=true
        }
        return result
      }
    }""")
    p.check("#profileOpt")
    p.check("#answersOpt")
    p.check("#codeOpt")
    p.wait_for_function("()=>!!window.releaseReport")
    p.uncheck("#codeOpt")
    p.uncheck("#profileOpt")
    p.uncheck("#answersOpt")
    p.uncheck("#casesOpt")
    expect(p.locator("#json")).to_be_enabled()
    p.evaluate("window.releaseReport()")
    p.wait_for_function("()=>window.oldReleased")
    verify_exports(p, cases=False, private=False)
    print("Preview failure, exclusion, retry, late response OK", flush=True)


def update_barrier(ctx, url, service):
    p, other = ctx.new_page(), ctx.new_page()
    for page in [p, other]:
        page.goto(url + "cases/robot2")
        page.wait_for_selector("#caseCheckBtn")
    barrier = service.updates
    p.on("dialog", lambda dialog: dialog.accept())

    def warns_on_exit():
        return p.evaluate("""() => {
            const event = new Event('beforeunload', {cancelable: true})
            window.dispatchEvent(event)
            return event.defaultPrevented
        }""")

    def prepare(expected):
        assert len(barrier.pages) == 2
        deadline = time.monotonic() + 20
        while True:
            status = barrier.prepare("prepare", "ui-check", service.jobs)
            if status in ("ready", "conflict"):
                break
            assert time.monotonic() < deadline, status
            p.wait_for_timeout(100)
        assert status == expected, (status, expected)
        if expected == "ready":
            assert list(barrier.pages.values()) == ["ui-check", "ui-check"]
        assert barrier.prepare("cancel", "ui-check", service.jobs) == "cancelled"
        for page in (p, other):
            page.wait_for_function("()=>!document.querySelector('#root').inert && document.querySelector('.updateBanner').hidden")

    prepare("ready")
    assert not warns_on_exit()
    p.check("input[name=case_q_q2][value='1']")
    p.select_option("#estimator", "tree")
    expect(p.locator("#caseDraft")).to_be_visible()
    assert warns_on_exit()
    prepare("conflict")
    p.reload()
    expect(p.locator("input[name=case_q_q2]:checked")).to_have_value("1")
    p.select_option("#dataset", "meter")
    prepare("conflict")
    p.select_option("#dataset", "robot2")
    p.click("#caseDiscard")
    p.fill("[data-case-q=q1]", "5177")
    assert warns_on_exit()
    prepare("conflict")
    p.reload()
    expect(p.locator("[data-case-q=q1]")).to_have_value("5177")
    assert answer(p, "5177", 0)["passed"]
    assert not warns_on_exit()
    prepare("ready")
    p.fill("[data-case-q=q1]", "")
    prepare("conflict")
    p.fill("[data-case-q=q1]", "5177")
    prepare("ready")
    other.select_option("#dataset", "meter")
    other.locator(".caseQuiz input[type=radio]").first.check()
    prepare("conflict")
    other.click("#caseDiscard")
    prepare("ready")
    print("Update barrier, two tabs, numeric and radio drafts, reload, discard, saved values OK", flush=True)


def historical(browser, home, old):
    # Optional real previous version. The default fixture repeats its persisted wire format.
    snapshots = False
    if old:
        prepared = subprocess.run([sys.executable, "-B", "-c", """
import pathlib,sys
from mlcourse import __version__, __file__
from mlcourse.server import Service
assert pathlib.Path(__file__).resolve().is_relative_to(pathlib.Path.cwd())
assert __version__ in ('0.0.1','0.0.2','0.0.3','0.0.4')
print(__version__)
s=Service(pathlib.Path(sys.argv[1]))
try:
    result=s.api('case_check',dict(name='robot2',answers={'q1':'5177','q2':'0'}))
    assert result['passed']
    answers={'q1':'0.85','q2':'0'} if __version__ in ('0.0.1','0.0.2') else {'q1':'0.86','q2':'0','q3':'0.72'}
    assert s.api('case_check',dict(name='robot24',answers=answers))['passed']
    assert s.api('case_check',dict(name='meter',answers={'q1':'0','q2':'0'}))['passed']
finally:
    s.jobs.close()
""", str(home)], cwd=old, check=True, stdout=subprocess.PIPE, text=True)
        version = prepared.stdout.strip()
        snapshots = version not in ("0.0.1", "0.0.2")
        print("Prepared previous release", version, flush=True)
    with course(browser, home) as (ctx, url, service):
        db = service.store
        if not old:
            db.record_case("check", "robot2", answers={"q1":"5177", "q2":"0"},
                           verdict={"verdict":[True, True], "passed": True})
            db.record_case("check", "robot24", answers={"q1":"0.85", "q2":"0"},
                           verdict={"verdict":[True, True], "passed": True})
            db.record_case("check", "meter", answers={"q1":"0", "q2":"0"},
                           verdict={"verdict":[True, True], "passed": True})
        snapshot = [
            dict(id="q1", type="number", prompt="HistoricalQuestion", expected="PrivateParam"),
            dict(id="q2", type="choice", prompt="HistoricalChoice",
                 options=["OldChoice","HistoricalOption"], why="PrivateParam"),
        ]
        db.record_case("check", "robot4", answers={"q1":"5406", "q2":"1"}, verdict=[True, False],
                       params=dict(questions=snapshot, secret="PrivateParam"))
        db.record_case("check", "ai4i", answers={}, verdict={"verdict":[], "passed":True})
        db.record_case("check", "iot", answers={})
        before = db.case_runs()
        p = ctx.new_page()
        p.goto(url + "cases/robot2")
        previous = "Проверено в прежней редакции · "
        first = "вариант №1 (исходный порядок)"
        if snapshots:
            # Identical question snapshots retain the actual selected options.
            for name, answers in (("robot2", ["5177", "0"]), ("meter", ["0", "0"]),
                                  ("robot24", ["0.86", "0", "0.72"])):
                p.select_option("#dataset", name)
                expect(p.locator("[id^=caseWhy_]")).to_have_text(["✓ Верно"] * len(answers))
                for question, value in zip(CASE_QUESTIONS[name], answers, strict=True):
                    key = question["id"]
                    field = (f"input[name=case_q_{key}]:checked" if question["type"] == "choice"
                             else f"[data-case-q={key}]")
                    expect(p.locator(field)).to_have_value(value)
        else:
            expect(p.locator("[id^=caseWhy_]")).to_have_text(
                [previous + "5177 · ✓ Верно", previous + first + " · ✓ Верно"])
            expect(p.locator("input[name=case_q_q2]:checked")).to_have_count(0)
            p.select_option("#dataset", "meter")
            expect(p.locator("#caseWhy_q1")).to_have_text(previous + first + " · ✓ Верно")
            expect(p.locator(".caseQuiz input:checked")).to_have_count(0)
            p.select_option("#dataset", "robot24")
            # A question added since the check must not become a historical failure.
            expect(p.locator("[id^=caseWhy_]")).to_have_text(
                [previous + "0.85 · ✓ Верно", previous + first + " · ✓ Верно", "Нет результата"])
            expect(p.locator("[data-case-q=q1]")).to_have_value("")
        p.select_option("#dataset", "robot4")
        expect(p.locator("[id^=caseWhy_]")).to_have_text(
            [previous + "5406 · ✓ Верно", previous + "HistoricalOption · Ответ не совпал"])
        p.goto(url + "history")
        p.check("#answersOpt")
        data = json.loads(download(p, "#json"))
        for text in (p.inner_text("#preview"), download(p, "#html")):
            assert "Прежняя редакция" in text
            if snapshots:
                assert first not in text and "0.86" in text and "0.72" in text
            else:
                assert first in text and "0.85" in text
            assert "HistoricalChoice" in text and "HistoricalOption" in text
            assert (CASE_QUESTIONS["robot2"][1]["options"][0] in text) == snapshots
            assert (CASE_QUESTIONS["meter"][0]["options"][0] in text) == snapshots
        if snapshots:
            for row in data["caseRuns"][-3:]:
                assert not row["previousEdition"]
                assert row["params"]["questions"] == [
                    {k:q[k] for k in ("id", "type", "prompt", "options") if k in q}
                    for q in CASE_QUESTIONS[row["name"]]
                ]
        assert "PrivateParam" not in json.dumps(data)
        assert p.inner_text("#preview").count("Нет результата") == 2
        assert p.inner_text("#preview").count("Все верны") == 3
        assert len(data["caseRuns"]) == len(before)
        assert all(isinstance(row["verdict"], dict) for row in data["caseRuns"])
        assert db.case_runs() == before
        print("Previous database" if old else "0.0.1 fixture",
              "legacy list, empty check and missing result OK", flush=True)
        check_history(ctx, url, service, initial=before)
        assert db.case_runs()[-len(before):] == before
    with course(browser, home) as args:
        check_recovery(*args)


def check(engine, old=None):
    expect.set_options(timeout=15000)
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as pw:
        browser = getattr(pw, engine).launch()
        print(engine, browser.version, flush=True)
        try:
            home = Path(temp)
            with course(browser, home / "results") as args:
                check_history(*args)
            with course(browser, home / "results") as args:
                check_recovery(*args)
            with course(browser, home / "update", tray=True) as args:
                update_barrier(*args)
            historical(browser, home / "old", old)
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=["chromium", "firefox"], default="chromium")
    parser.add_argument("--old", type=Path, help="Optional source tree of release 0.0.1, 0.0.2 or 0.0.3")
    args = parser.parse_args()
    check(args.browser, args.old)
