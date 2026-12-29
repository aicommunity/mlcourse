"""Repeatable local acceptance tiers. Only the links tier contacts publishers."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Use individual processes to isolate server profiles and prevent stale imports.
SHORT = [
    "pytest -q tests/test_learning.py::test_catalog tests/test_grading.py tests/test_choice_review.py tests/test_content_lint.py tests/test_sources.py "
    "tests/test_lesson_math.py::test_margin_scale tests/test_lesson_math.py::test_bandwidth_curves",
    "tools.ui_regressions",
    "tools.ui_sources",
    "tools.ui_votes",
]
BROWSER = [
    "ui_smoke --all",
    "ui_route --source",
    "ui_student_route",
    "ui_catalog",
    "ui_itineraries",
    "ui_controls",
    "ui_controls --browser firefox",
    "ui_feedback",
    "ui_feedback --browser firefox",
    "ui_flow",
    "ui_frames",
    "ui_forecasts",
    "ui_journal",
    "ui_navigation",
    "ui_prep",
    "ui_reader",
    "ui_revision",
    "ui_targets",
    "ui_exports",
    "ui_keyboard",
    "ui_content",
    "ui_content --browser firefox",
    "ui_case_history",
    "ui_case_history --browser firefox",
    "ui_editions",
    "ui_editions --browser firefox",
    "ui_plot_scale",
    "ui_plot_scale --browser firefox",
    "ui_project",
    "ui_project --browser firefox",
    "ui_review_state",
    "ui_concurrent --browser both",
    "ui_point_selection --browser chromium",
    "ui_point_selection --browser firefox",
    "ui_progress_print",
    "ui_gestures",
    "ui_gestures --browser firefox",
    "ui_viewport",
    "ui_viewport --browser firefox",
    "ui_graph_coverage --browser chromium",
    "ui_graph_coverage --browser firefox",
]
FULL = [
    "coverage run --branch --source mlcourse -m pytest -q --tb=short",
    "coverage json",
    "tools.edge_cases",
    "tools.sweep",
    "tools.check_examples",
    *SHORT[1:],
    *["tools." + task for task in BROWSER],
]
TIERS = {"quick": SHORT, "full": FULL, "links": ["tools.check_sources"]}


def environment(root, browser_tests):
    def git(*args):
        try:
            return subprocess.check_output(['git', *args],cwd=root,stderr=subprocess.DEVNULL,
                                           encoding='utf8').strip()
        except (OSError,subprocess.CalledProcessError):
            return None
    hashes = {}
    for folder in ('mlcourse', 'tools', 'tests', 'installer'):
        for path in sorted((root/folder).rglob('*')):
            if not path.is_file() or '__pycache__' in path.parts:
                continue
            hashes[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    browsers = {}
    if browser_tests:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            for name in ('chromium','firefox'):
                browser = getattr(pw,name).launch()
                browsers[name] = browser.version
                browser.close()
    return dict(revision=git('rev-parse','HEAD'),status=git('status','--porcelain','-uno'),
                platform=platform.platform(),python=platform.python_version(),browsers=browsers,
                packages={d.metadata['Name']:d.version for d in importlib.metadata.distributions()},
                files=hashes)


def check(tier, jobs=1, old=None):
    env = dict(os.environ, PYTHONUTF8="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
    out = ROOT / "artifacts" / "regression" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    out.mkdir(parents=True)
    env['TEMP'] = env['TMP'] = str(out/'tmp')
    (out/'tmp').mkdir()
    env["COVERAGE_FILE"] = str(out / ".coverage")
    records = []
    print("Logs", out, flush=True)
    metadata = environment(ROOT, tier!='links')
    (out/'environment.json').write_text(json.dumps(metadata,indent=2,ensure_ascii=False),encoding='utf8')
    commands = TIERS[tier].copy()
    if old:
        commands.append('tools.check_upgrade')
    lock = threading.Lock()
    # Keep both browsers of one check serial without blocking a second worker.
    # Order within a group also makes coverage.json wait for pytest.
    groups = {}
    for i,command in enumerate(commands):
        groups.setdefault(command.split()[0], []).append(i)

    def run(i):
        command = commands[i]
        argv = [sys.executable, "-u", "-m", *command.split()]
        if old and command.split()[0] in ('tools.check_upgrade','tools.ui_case_history'):
            argv += ['--old', str(old.resolve())]
        if command == "coverage json":
            argv += ["-o", str(out / "coverage.json")]
        if argv[3] == 'tools.ui_graph_coverage':
            argv += ['--output', str(out / f'graphs-{argv[-1]}.json')]
        if argv[3] == 'tools.ui_progress_print':
            argv += ['--output', str(out / 'print')]
        log = out / f"{i + 1:02d}-{argv[3]}.log"
        with log.open("wb") as stream:
            start = time.monotonic()
            print(command, flush=True)
            result = subprocess.run(argv, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT)
            elapsed = round(time.monotonic() - start, 2)
        with lock:
            records.append(dict(index=i+1,command=command, args=argv[3:],status=result.returncode,
                                seconds=elapsed,log=log.name))
            records.sort(key=lambda r:r['index'])
            (out / "results.json").write_text(json.dumps(records, indent=2), encoding="utf8")
        print("FAIL" if result.returncode else "OK", elapsed, "seconds", log.name, flush=True)

    def task(indices):
        for i in indices:
            run(i)

    queue = list(groups)
    if jobs>1 and tier=='full':
        # Both complete scene traversals can outlast the other browser checks.
        queue.remove('tools.ui_graph_coverage')
        queue.insert(1, 'tools.ui_graph_coverage')
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(task, (groups[name] for name in queue)))
    return int(any(r["status"] for r in records))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=TIERS)
    parser.add_argument('--jobs',type=int,default=1,choices=range(1,9))
    parser.add_argument('--old',type=Path,help='Previous checkout for the upgrade and history tests')
    args=parser.parse_args()
    raise SystemExit(check(args.tier,args.jobs,args.old))
