"""Reopen hints and map entries, and cancel changes without losing prior state."""
import argparse
import json

from mlcourse.courseware import UNITS
from mlcourse.runs import TIME_LIMIT
from tools.student import goto, opened, visit
from tools.ui_regressions import hold, release


def hint_state(page):
    return page.locator("[data-hint]").evaluate_all("""buttons => buttons.map(button => ({
        label: button.textContent, disabled: button.disabled,
        notes: Array.from(document.querySelectorAll('#hint'+button.dataset.hint+' .note'), n=>n.textContent)
    }))""")


def hints(page, origin, db):
    key = "01.09"
    db.journal.configure("full")

    def tasks():
        opened(page, key)
        page.click("[data-tab=tasks]")
        page.wait_for_selector("#hint0", state="attached")

    def events():
        rows = [json.loads(line) for line in db.journal.export().splitlines()]
        return [r for r in rows if r.get("kind") == "help" or r.get("action") == "hint"]

    goto(page, origin, key)
    tasks()
    empty = hint_state(page)
    assert len(empty) == 3 and all(not row["notes"] for row in empty)
    for level in range(5):
        if level:
            page.click('[data-hint="0"]')
            page.wait_for_selector(f"#hint0 .note:nth-child({level})")
        if level == 2:
            page.click('[data-hint="1"]')
            page.wait_for_selector("#hint1 .note")
        before = hint_state(page)
        counts = [level, int(level >= 2), 0]
        assert [len(row["notes"]) for row in before] == counts
        assert before[0]["disabled"] == (level == 4)
        old_events = events()
        assert len([r for r in old_events if r.get("kind") == "help"]) == sum(counts)
        page.click('header nav a[href="#home"]')
        page.wait_for_selector(".hero")
        page.go_back()
        tasks()
        after = hint_state(page)
        print("01.09, levels after Back:", [len(row["notes"]) for row in after], flush=True)
        assert after == before, f"Back lost hints at level {level}"
        page.reload()
        tasks()
        assert hint_state(page) == before, f"Reload lost hints at level {level}"
        assert events() == old_events, "Restoring hints logged additional help"
    old_attempt = db.attempt(key)
    page.click("#another")
    page.click("#dlgOk")
    page.wait_for_selector("#hint0 .note", state="detached")
    tasks()
    assert hint_state(page) == empty
    assert db.attempt(key)["id"] != old_attempt["id"]
    assert events() == old_events


def course_map(page, origin, db):
    def selected(chapter):
        page.wait_for_selector("#dagBoard .dagNode")
        active = page.locator("#dagFilters .primary").get_attribute("data-filter")
        assert active == chapter, (chapter, active)
        selected_nodes = page.locator("#dagOverviewSvg .is-selected")
        if chapter == "all":
            assert selected_nodes.count() == 0
        else:
            assert selected_nodes.get_attribute("data-chap") == chapter
        units = page.locator(".dagNode").evaluate_all("els=>els.map(el=>el.dataset.unit)")
        expected = [k for k in UNITS if chapter == "all" or k.startswith(chapter+".")]
        assert sorted(units) == sorted(expected)

    page.goto(origin+"#map")
    selected("all")
    for chapter, selector in (("02", "data-filter"), ("03", "data-chap"), ("P", "data-open-chap")):
        page.click(f'[{selector}="{chapter}"]')
        selected(chapter)
        key = chapter+".01"
        page.click(f'.dagNode[data-unit="{key}"]')
        opened(page, key)
        page.go_back()
        selected(chapter)
        page.go_forward()
        opened(page, key)
        page.go_back()
        selected(chapter)
        page.reload()
        selected(chapter)
        page.click('[data-filter="all"]')
        selected("all")
    page.click('[data-filter="01"]')
    page.click('header nav a[href="#home"]')
    page.click('a[href="#map"]')
    selected("all")
    page.go_back()
    page.wait_for_selector(".hero")
    page.go_back()
    selected("01")
    print("Map: filters, overview, lane, history and independent visit OK", flush=True)


def map_position(page, origin, db):
    """A narrow display scrolls the overview, the lesson board and the page separately."""
    original_viewport = page.viewport_size
    try:
        page.set_viewport_size({"width": 360, "height": 520})
        page.goto(origin+"#home")
        page.click('a[href="#map"]')
        page.click('[data-filter="02"]')
        node = page.locator(".dagCol:last-child .dagNode").first
        key = node.get_attribute("data-unit")
        page.locator(".dagOverviewWrap").evaluate("el=>el.scrollLeft=150")
        node.evaluate("el=>el.scrollIntoView({block:'center', inline:'center'})")

        # Firefox may still be resizing the viewport after the change to mobile.
        # Record the actual click position, independently of the app's history.
        offsets = """[window.scrollY, document.querySelector('.dagOverviewWrap').scrollLeft,
                      document.getElementById('dagBoardWrap').scrollLeft]"""
        node.evaluate("el=>el.addEventListener('click',()=>window.clickOffsets="+offsets+",{once:true})")
        node.click()
        opened(page, key)
        expected = page.evaluate("window.clickOffsets")
        assert min(expected) > 50, expected
        page.go_back()
        page.wait_for_selector('[data-filter="02"].primary')
        for action in ("Back", "reload"):
            if action == "reload":
                page.reload()
                page.wait_for_selector('[data-filter="02"].primary')
            actual = page.evaluate(offsets)
            print("Map scroll after", action, actual, "expected", expected, flush=True)
            assert all(abs(a-b) <= 1 for a, b in zip(actual, expected)), (action, actual, expected)
        page.click('header nav a[href="#home"]')
        page.click('a[href="#map"]')
        page.wait_for_selector('[data-filter="all"].primary')
        assert page.evaluate(offsets) == [0, 0, 0]
    finally:
        page.set_viewport_size(original_viewport)


def map_keyboard(page, origin, db):
    page.goto(origin+"#map")
    page.wait_for_selector("#dagBoard")
    for selector, attr in ((".dagChapNode", "data-chap"), (".dagFilterBtn", "data-filter")):
        controls = page.locator(selector)
        controls.first.focus()
        for i in range(controls.count()):
            item = controls.nth(i)
            assert item.evaluate("e=>document.activeElement===e"), (selector, i)
            chapter = item.get_attribute(attr)
            page.keyboard.press("Enter" if i % 2 else "Space")
            assert item.evaluate("e=>document.activeElement===e"), (selector, i)
            assert item.get_attribute("aria-pressed") == "true", chapter
            assert page.evaluate("history.state.mapChapter") == chapter
            page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.closest('#dagBoard')!==null")
    print("Map: uninterrupted keyboard traversal of all chapter controls OK", flush=True)


def cancel_map_return(page, origin, db, key="P.01"):
    if page.url != origin+"#home":
        page.goto(origin+"#home")
    page.wait_for_selector(".hero")
    page.click('a[href="#map"]')
    page.click('[data-filter="P"]')
    page.click(f'.dagNode[data-unit="{key}"]')
    opened(page, key)
    # Keep a later entry so a pushState workaround would discard it.
    page.click('header nav a[href="#home"]')
    page.wait_for_selector(".hero")
    page.go_back()
    opened(page, key)
    page.click('[data-tab="tasks"]')
    edited = page.input_value("#source") + "\n# unfinished changes\n"
    page.fill("#source", edited)
    if key == "P.03":
        assert page.evaluate("window.navigation === undefined")
    entries = page.evaluate("history.length")
    page.click('header nav a[href="#home"]')
    page.click("#dlgCancel")
    assert page.url.endswith("#lesson/"+key)
    assert page.input_value("#source") == edited
    assert page.evaluate("history.length") == entries, "Cancelled click added an entry"
    page.go_back()
    page.click("#dlgCancel")
    page.wait_for_function("key=>location.hash==='#lesson/'+key && !document.querySelector('#dialog').open", arg=key)
    assert page.input_value("#source") == edited
    assert page.evaluate("history.length") == entries, "Cancel discarded forward history"
    page.go_back()
    page.click("#dlgOk")
    page.wait_for_selector('#dagFilters [data-filter="P"].primary')
    page.go_forward()
    opened(page, key)
    page.click('[data-tab="tasks"]')
    assert page.input_value("#source") == edited
    page.go_forward()
    page.click("#dlgOk")
    page.wait_for_selector(".hero")
    print("Map: cancelled Back preserved the editor, chapter and history", flush=True)


def no_navigation_api(page, origin, db):
    # Older browsers have the History API but no Navigation API.
    page.evaluate("Object.defineProperty(window,'navigation',{configurable:true,value:undefined})")
    try:
        cancel_map_return(page, origin, db, "P.03")
    finally:
        page.evaluate("delete window.navigation")


def import_order(page, origin, db):
    goto(page, origin, "02.01")
    field = page.locator('[data-key="w"]')
    field.wait_for(state="attached")

    def export():
        with page.expect_download() as downloaded:
            page.click("#exportData")
        return json.loads(downloaded.value.path().read_text(encoding="utf-8-sig"))

    record = export()
    record["state"]["params"]["w"] = .1

    def load():
        page.set_input_files("#importFile", dict(name="earlier.json", mimeType="application/json",
                                                 buffer=json.dumps(record).encode()))

    def slider():
        field.evaluate("e=>{e.value=3.6;e.dispatchEvent(new Event('input',{bubbles:true}))}")

    for first, last, expected in [(slider, load, .1), (load, slider, 3.6)]:
        hold(page, "scene")
        first()
        page.wait_for_function("()=>!!window.release")
        seq = page.get_attribute("#graphic", "data-render-seq")
        last()
        page.wait_for_function("old=>document.querySelector('#graphic').dataset.renderSeq!==old", arg=seq)
        release(page)
        assert export()["state"]["params"]["w"] == expected
        assert float(field.input_value()) == expected
    print("Imports and slider updates: the last action wins in both orders", flush=True)


def editor_contract(page, origin, db):
    for key in ["00.01", "01.02", "P.02"]:
        goto(page, origin, key)
        page.click('[data-tab="tasks"]')
        assert f"Лимит {TIME_LIMIT} с." in page.locator("#file + .compact").text_content()
        if key == "00.01":
            continue
        page.fill("#source", "print('editor contract')\n")
        with page.expect_request(origin+"api/run") as request:
            page.click("#run")
        assert request.value.post_data_json["hash"] == db.source(db.attempt(key))["hash"]
        page.wait_for_selector("#run:enabled")
    print("Editor: displayed time limit and submitted file revision OK", flush=True)


def cancel_illustrations(page, origin, db):
    for key, selector in (("02.01", ".mini"), ("03.07", ".mathExplore")):
        goto(page, origin, key)
        figure = page.locator(selector).first
        slider = figure.locator("input[type=range]").first
        svg = figure.locator("svg").first
        slider.press("Home")
        initial = slider.input_value()
        for action in ("Escape", "blur", "release"):
            svg.evaluate("s=>s.scrollIntoView({block:'center',behavior:'instant'})")
            bounds = svg.bounding_box()
            x, y = bounds["x"], bounds["y"] + bounds["height"] * .5
            page.mouse.move(x + .5 * bounds["width"], y)
            page.mouse.down()
            try:
                page.mouse.move(x + .85 * bounds["width"], y, steps=4)
                assert slider.input_value() != initial, "No live preview"
                if action == "Escape":
                    page.keyboard.press("Escape")
                if action == "blur":
                    page.evaluate("window.dispatchEvent(new Event('blur'))")
                if action != "release":
                    assert not figure.locator(".dragging").count(), (key, action)
                    assert slider.input_value() == initial, (key, action)
            finally:
                page.mouse.up()
            assert (slider.input_value() == initial) == (action != "release"), (key, action)
        print(key, "illustration: Escape, blur and subsequent drag OK", flush=True)


def lab_map(page, origin, db):
    labs = [u for u in UNITS.values() if u["route"] == "lab"]
    prerequisites = {u["lab_topics"][0] for u in labs}
    assert "00.02" in prerequisites and "00.03" not in prerequisites
    for key in prerequisites:
        db.update(db.attempt(key), phase=3)
    page.goto(origin+"#map")
    page.reload()
    page.click('[data-filter="P"]')
    for lab in labs:
        key = lab["id"]
        topic = lab["lab_topics"][0]
        card = page.locator(f'.dagCardCell:has([data-unit="{key}"])')
        prior = card.locator(".dagExtLink").get_attribute("href")
        assert prior == "#lesson/"+topic, (key, topic, prior)
        assert card.locator(".dagNode.state-ready").count() == 1, key
        card.locator(".dagNode").click()
        opened(page, key)
        links = page.locator(".labLinks a")
        assert links.first.get_attribute("href") == prior
        if key == "P.01":
            assert links.nth(1).get_attribute("href") == "#lesson/00.03"
        links.first.click()
        opened(page, topic)
        page.click("#lessonReturn")
        opened(page, key)
        page.goto(origin+"#map")
        page.click('[data-filter="P"]')
    db.update(db.attempt("P.01"), phase=3)
    page.reload()
    page.wait_for_selector('.dagNode.state-done[data-unit="P.01"]')
    print(len(labs), "labs: readiness, map, main topics, return and prior pass OK", flush=True)


def check(browser):
    failures = []
    for engine in ("chromium", "firefox") if browser == "both" else (browser,):
        with visit(engine) as (page, origin, db, errors):
            page.set_default_timeout(20000)
            print(engine, page.context.browser.version, flush=True)
            for case in (hints, course_map, map_position, lab_map, map_keyboard, cancel_illustrations,
                         import_order, editor_contract, cancel_map_return, no_navigation_api):
                try:
                    case(page, origin, db)
                except AssertionError as error:
                    print(engine, case.__name__, "FAILED", repr(error), flush=True)
                    failures.append((engine, case.__name__, str(error)))
            assert not errors, errors
    assert not failures, failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=("chromium", "firefox", "both"), default="both")
    check(parser.parse_args().browser)
