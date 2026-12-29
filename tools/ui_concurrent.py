"""One profile, two browser tabs. Exercise delayed saves and repeated requests."""
import argparse
import json

from playwright.sync_api import expect

from tools.student import goto, opened, visit


HOME = 'header nav a[href="#home"]'
HINT = '[data-hint="0"]'
WIDTH = 'input[data-key="h"]'


def practice(page, origin):
    goto(page, origin, "01.09")
    page.click("[data-tab=tasks]")
    page.wait_for_selector("#answer0")


def hints(a, b, origin, db):
    for p in (a, b):
        practice(p, origin)

    def lose_response(route):
        # The local service has committed the hint. Only the response is lost.
        assert route.fetch().json()["level"] == 1
        route.abort()

    a.route("**/api/hint", lose_response, times=1)
    a.click(HINT)
    expect(a.locator("#toast")).to_contain_text("Не удалось получить подсказку")
    expect(a.locator("#hint0 .note")).to_have_count(0)
    for n in range(1, 4):
        a.click(HINT)
        expect(a.locator("#hint0 .note")).to_have_count(n)
    expect(b.locator(HINT)).to_have_text("Подсказка")
    b.click(HINT)
    expect(b.locator("#hint0 .note")).to_have_count(3)
    expect(b.locator(HINT)).to_be_enabled()
    events = list(map(json.loads, db.journal.export().splitlines()))
    assert [r["level"] for r in events if r.get("kind") == "help"] == [1, 2, 3]
    b.fill("#answer0", "123.45")
    expect(b.locator("#draftStatus")).to_contain_text("сохранён в профиле")
    b.reload()
    opened(b, "01.09")
    b.click("[data-tab=tasks]")
    expect(b.locator("#answer0")).to_have_value("123.45")
    expect(b.locator("#hint0 .note")).to_have_count(3)
    print("01.09 retry, stale first hint, reload and answer OK", flush=True)


def replaced_attempt(a, b, db):
    b.click("#another")
    b.click("#dlgOk")
    expect(b.locator("#hint0 .note")).to_have_count(0)
    current = db.attempt("01.09")
    # Failure while leaving must restore the lesson URL as well as its DOM.
    a.click(HOME)
    expect(a.locator("#readDraft")).to_have_text("Открыть актуальную попытку")
    a.wait_for_function("()=>location.hash==='#lesson/01.09'")
    a.click("#closeDialog")
    a.fill("#answer0", "555.55")
    expect(a.locator("#draftStatus")).to_contain_text("Попытка изменилась")
    a.click("#draftStatus button")
    draft = json.loads(a.input_value("#mine"))["draft"]
    assert draft["answers"]["answer0"] == "555.55"
    expect(a.locator("#copyDraft")).to_be_enabled()
    with a.expect_navigation():
        a.click("#readDraft")
    opened(a, "01.09")
    a.click("[data-tab=tasks]")
    expect(a.locator("#answer0")).to_have_value("")
    expect(a.locator("#hint0 .note")).to_have_count(0)
    assert db.attempt("01.09")["id"] == current["id"]
    assert not db.draft(current)["draft"]
    # Reverse roles. This time the first stale request is the draft autosave.
    with a.expect_response(lambda r: r.url.endswith("/new")):
        a.click("#another")
        a.click("#dlgOk")
    b.fill("#answer0", "999.99")
    expect(b.locator("#draftStatus")).to_contain_text("Попытка изменилась")
    b.click("#draftStatus button")
    assert json.loads(b.input_value("#mine"))["draft"]["answers"]["answer0"] == "999.99"
    with b.expect_navigation():
        b.click("#readDraft")
    opened(b, "01.09")
    assert not db.draft(db.attempt("01.09"))["draft"]
    print("01.09 old attempt, local copy, navigation recovery and new attempt OK", flush=True)


def experiments(a, b, origin, db):
    def saved_width():
        return db.attempt("02.04")["state"]["params"]["h"]

    def move(page, key):
        with page.expect_response(lambda r: r.url.endswith("/remember") and
                                  r.request.post_data_json.get("stateEdited")) as req:
            page.locator(WIDTH).press(key)
        return req.value.json()

    for p in (a, b):
        goto(p, origin, "02.04")
        expect(p.locator(WIDTH)).to_have_value("1.8")
    assert move(a, "End")["ok"] and saved_width() == 5
    b.click(HOME)
    b.wait_for_selector(".hero")
    assert saved_width() == 5
    goto(b, origin, "02.04")
    expect(b.locator(WIDTH)).to_have_value("5")
    assert move(a, "ArrowLeft")["ok"]
    expected = saved_width()
    assert expected < 5
    assert move(b, "Home")["conflict"]
    assert saved_width() == expected
    # The stale tab can keep its own experiment and load the saved one.
    with b.expect_download() as downloaded:
        b.click("#keepExperiment")
    data = json.loads(downloaded.value.path().read_text(encoding="utf-8"))
    assert data["unit"] == "02.04"
    assert data["state"]["params"]["h"] == float(b.input_value(WIDTH)) != expected
    b.click("#readExperiment")
    expect(b.locator(WIDTH)).to_have_value(str(expected))
    expect(b.locator("#dialog")).not_to_be_visible()
    assert move(b, "End")["ok"] and saved_width() == 5
    print("02.04 idle tab, stale edit, download, restore and resave OK", flush=True)


def legacy_lab(page, origin, db):
    key = "P.02"
    attempt = db.attempt(key)
    previous = dict(status="ok", job="legacy", hash=db.source(attempt)["hash"], output="")
    db.update(attempt, phase=2, code_pass=previous)
    goto(page, origin, key)
    page.click("[data-tab=tasks]")
    expect(page.locator("#labStatus")).to_contain_text("нет подтверждённой проверки")
    page.click("#labSubmit")
    expect(page.locator("#labOutcome")).to_contain_text("Сначала пройдите проверку функции")
    assert db.attempt(key)["phase"] == 2
    db.update(attempt, phase=3, accepted_job=previous["job"])
    page.reload()
    opened(page, key)
    page.click("[data-tab=tasks]")
    expect(page.locator("#labStatus")).to_contain_text("отчёт сохранён")
    assert db.attempt(key)["phase"] == 3
    print("P.02 unconfirmed old check and accepted work displayed separately", flush=True)


def check(browser):
    with visit(browser) as (home, origin, db, errors):
        ctx = home.context.browser.new_context()
        ctx.set_default_timeout(30000)
        a, b = ctx.new_page(), ctx.new_page()
        for p in (a, b):
            p.on("pageerror", lambda e: errors.append(str(e)))
        failures = []
        ctx.on("response", lambda r: failures.append(r.url.split("/")[-1]) if r.status >= 400 else None)
        print(browser, ctx.browser.version, flush=True)
        try:
            hints(a, b, origin, db)
            assert not failures, failures
            replaced_attempt(a, b, db)
            assert failures == ["remember", "draft"], failures
            failures.clear()
            experiments(a, b, origin, db)
            legacy_lab(a, origin, db)
            assert not failures, failures
            assert not errors, errors
        finally:
            ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=("chromium", "firefox", "both"), default="both")
    selected = parser.parse_args().browser
    for engine in ("chromium", "firefox") if selected == "both" else (selected,):
        check(engine)
