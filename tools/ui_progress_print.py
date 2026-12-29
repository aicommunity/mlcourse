"""Paginate the live report on A4 in Chromium and Firefox (requires pypdf)."""
import argparse
import base64
import io
import json
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright
from pypdf import PdfReader

from mlcourse.courseware import UNITS
from mlcourse.server import create_server


@contextmanager
def firefox_print(executable, profile):
    """Firefox lacks Playwright page.pdf. Use its WebDriver Print to PDF only."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    profile.mkdir()
    (profile / "user.js").write_text(
        f'user_pref("marionette.port", {port});\n'
        'user_pref("browser.shell.checkDefaultBrowser", false);\n'
        'user_pref("browser.startup.homepage_override.mstone", "ignore");\n'
    )
    args = [executable, "-headless", "-no-remote", "-profile", str(profile), "-marionette", "about:blank"]
    with subprocess.Popen(args) as proc:
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    sock = socket.create_connection(("127.0.0.1", port), timeout=30)
                    break
                except ConnectionRefusedError:
                    if proc.poll() is not None or time.monotonic() >= deadline:
                        raise
                    time.sleep(.1)
            with sock, sock.makefile("rb") as stream:
                def receive():
                    size = b""
                    while (c := stream.read(1)) != b":":
                        if not c.isdigit():
                            raise EOFError("Invalid Marionette frame")
                        size += c
                    return json.loads(stream.read(int(size)))

                def call(method, **params):
                    frame = json.dumps([0, 1, method, params]).encode()
                    sock.sendall(str(len(frame)).encode() + b":" + frame)
                    kind, seq, error, response = receive()
                    assert (kind, seq, error) == (1, 1, None), (method, error)
                    return response

                assert receive()["marionetteProtocol"] == 3
                version = call("WebDriver:NewSession")["capabilities"]["browserVersion"]
                print("Firefox", version, flush=True)

                def render(url, with_name):
                    call("WebDriver:Navigate", url=url)
                    script = """
                        const name=document.getElementById('profileOpt');
                        if (name && name.checked !== arguments[0]) name.click();
                        return !!document.querySelector('#print:enabled') &&
                               !!document.querySelector('#preview tbody tr') &&
                               document.fonts.status==='loaded';
                    """
                    until = time.monotonic() + 20
                    while not call("WebDriver:ExecuteScript", script=script, args=[with_name])["value"]:
                        if time.monotonic() > until:
                            raise TimeoutError("Report did not render")
                        time.sleep(.1)
                    response = call("WebDriver:Print", page={"width": 21, "height": 29.7})
                    return base64.b64decode(response["value"])

                try:
                    yield render
                finally:
                    call("Marionette:Quit", flags=["eForceQuit"])
                    proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.terminate()


@contextmanager
def chromium_print(browser_type):
    with browser_type.launch() as browser:
        print("Chromium", browser.version, flush=True)
        page = browser.new_page()

        def render(url, with_name):
            page.goto(url)
            page.set_checked("#profileOpt", with_name)
            page.wait_for_selector("#print:enabled")
            page.wait_for_selector("#preview tbody tr")
            page.evaluate("document.fonts.ready")
            return page.pdf(format="A4", margin={s: "1cm" for s in ("top", "bottom", "left", "right")})

        yield render


def verify(pdf, statuses, with_name):
    pages = PdfReader(io.BytesIO(pdf)).pages
    texts = []
    for page in pages:
        assert abs(float(page.mediabox.width)-595) < 2 and abs(float(page.mediabox.height)-842) < 2
        texts.append("".join(page.extract_text().split()))
    assert ("ReportMarker" in texts[0]) == with_name
    expected = [k for k, unit in UNITS.items() if k in statuses or unit["route"] == "core"]
    header = "ЗанятиеТемаРезультат"
    labels = {-1: "Нужнаповторнаяпроверка", 0: "Изучается", 1: "Первыйрасчёт",
              2: "Практикавыполнена", 3: "Освоено"}
    rows = []
    for text in texts:
        # PDF draw order may put a positioned table after later content.
        progress, sep, rest = text.partition("Попытки·")
        if header in rest:
            progress = rest[rest.index(header):]
        if header in progress:
            # PDF text order may place the sticky table heading last.
            rows_on_page = progress.split("Прогресс")[-1].replace(header, "")
            assert rows_on_page.endswith((*labels.values(), "Неначато")), "Row split before the result column"
            rows.append(rows_on_page)
        if sep:
            break
    print(len(pages), "pages,", len(rows), "progress pages,", "first row on page 1:",
          header in texts[0] and expected[0] in texts[0], flush=True)
    assert header in texts[0] and expected[0] in texts[0], "Progress missing from page one"
    assert len(rows) >= 2
    expected_rows = [key + "".join(UNITS[key]["title"].split()) + labels.get(statuses.get(key), "Неначато")
                     for key in expected]
    assert "".join(rows) == "".join(expected_rows), "Missing, duplicated or incorrect progress rows"


def check(browser, output):
    failures = []
    if output:
        output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        server = create_server(Path(home))
        db = server.service.store
        db.profile(name="ReportMarker")
        server.service.journal.configure("off")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for profile in ("empty", "all", "mixed"):
                if profile == "all":
                    for unit in UNITS:
                        db.attempt(unit)
                elif profile == "mixed":
                    for i, unit in enumerate(UNITS):
                        attempt = db.attempt(unit)
                        if i % 5 == 4:
                            with db.db() as conn:
                                conn.execute("UPDATE attempts SET revision=? WHERE id=?", ("earlier", attempt["id"]))
                        else:
                            db.update(attempt, phase=i % 5)
                progress = db.progress()
                for engine in ("chromium", "firefox"):
                    if browser not in ("both", engine):
                        continue
                    driver = (chromium_print(pw.chromium) if engine == "chromium" else
                              firefox_print(pw.firefox.executable_path, Path(home) / f"ff-{profile}"))
                    with driver as render:
                        for with_name in (False, True):
                            label = f"{engine}-{profile}-{'named' if with_name else 'anonymous'}"
                            print(label, flush=True)
                            pdf = render(f"http://127.0.0.1:{server.server_port}/#history", with_name)
                            if output:
                                (output / (label + ".pdf")).write_bytes(pdf)
                            try:
                                verify(pdf, progress, with_name)
                            except AssertionError as error:
                                failures.append((label, str(error)))
        finally:
            server.shutdown()
            server.server_close()
            server.service.jobs.close()
    assert not failures, failures


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=("chromium", "firefox", "both"), default="both")
    parser.add_argument("--output", type=Path, help="Keep PDFs for inspection")
    args = parser.parse_args()
    check(args.browser, args.output)
