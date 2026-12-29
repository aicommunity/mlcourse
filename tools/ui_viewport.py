"""Check the model coordinates, working ranges and optional overview in a real browser."""
import argparse
import json
from pathlib import Path
import tempfile
import threading
from xml.etree import ElementTree

from playwright.sync_api import expect, sync_playwright

from mlcourse.server import create_server
from tools.ui_controls import Session


def check(session, probe=False):
    p = session.p
    fit = p.locator('#plotFit')

    def visit(unit, route='lesson'):
        session.go(route + '/' + unit, unit)
        p.wait_for_selector('#graphic [data-slot="main"] svg[data-bounds]')

    def geometry(slot='main'):
        return p.locator(f'#graphic [data-slot="{slot}"] svg').evaluate(
            'el=>JSON.parse(el.dataset.bounds)')

    def change(selector, value):
        old = p.locator('#graphic').get_attribute('data-render-seq')
        p.locator(selector).evaluate("""(el,value)=>{
            el.value=value
            el.dispatchEvent(new Event('input',{bubbles:true}))
        }""", str(value))
        p.wait_for_function("old=>document.querySelector('#graphic').dataset.renderSeq!==old", arg=old)

    def knob(name, value):
        change(f'[data-key="{name}"]', value)

    def load_edit(key, edit):
        old = p.locator('#graphic').get_attribute('data-render-seq')
        payload = {'unit': key, 'version': '0.0.3', 'state': {'edits': edit}}
        p.set_input_files('#importFile', dict(name='earlier.json', mimeType='application/json',
                                              buffer=json.dumps(payload).encode()))
        p.wait_for_function("old=>document.querySelector('#graphic').dataset.renderSeq!==old", arg=old)

    def export():
        with p.expect_download() as downloaded:
            p.click('#exportData')
        return json.loads(downloaded.value.path().read_text(encoding='utf-8-sig'))

    def svg_bounds():
        with p.expect_download() as downloaded:
            p.click('#exportPic')
        svg = ElementTree.parse(downloaded.value.path()).getroot()
        assert svg.tag == '{http://www.w3.org/2000/svg}svg'
        return json.loads(svg.attrib['data-bounds'])

    def pin_and_recover():
        p.click('#pin')
        p.fill('#dlgInput', 'Широкий контур')
        p.click('#dlgOk')
        cards = p.locator('#pinCharts .pinCard svg[data-bounds]')
        expect(cards).to_have_count(2)
        knob('w', 1)
        expect(p.locator('#pinCharts .pinCard').last.locator(
            '.layer-curves [stroke-dasharray="6 4"]').first).to_be_visible()
        first, second = cards.evaluate_all('els=>els.map(el=>JSON.parse(el.dataset.bounds))')
        assert first == second and first[0] <= -100 and first[1] >= 100
        p.click('#recover')
        expect(p.locator('[data-key="w"]')).to_have_value('0.1')

    def toggle(label, key='Enter'):
        expect(fit).to_be_visible()
        expect(fit).to_have_text(label)
        fit.press(key)
        expect(fit).to_be_focused()

    def equal_units(bounds):
        x0, x1, y0, y1, _, width, _, height = bounds
        assert abs(width/(x1-x0)-height/(y1-y0)) < 1e-6, bounds
        cells = p.locator('#graphic [data-slot="main"] .layer-grid').evaluate("""grid=>{
            const paths=[...grid.querySelectorAll('path')].map(e=>e.getBBox())
            const xs=paths.filter(b=>!b.width), ys=paths.filter(b=>!b.height)
            return [xs[1].x-xs[0].x,ys[0].y-ys[1].y]
        }""")
        assert cells[0] > 0 and abs(cells[0]-cells[1]) < .001, cells

    for key in ('02.01', 'X.01'):
        visit(key)
        work = geometry()
        knob('p', 1.25)
        knob('w', .1)
        print(key, 'default', work[:4], 'wide contour', geometry()[:4], flush=True)
        if probe:
            continue
        assert geometry() == work
        equal_units(work)
        knob('p', 2)
        assert geometry() == work
        toggle('Показать всё')
        assert geometry()[0] < -(10**.5) and geometry()[1] > 10**.5
        equal_units(geometry())
        toggle('Вернуть масштаб')
        knob('p', .5)
        assert geometry() == work
        saved = export()
        expect(p.locator('#plotNotice')).to_contain_text('слева')
        expect(p.locator('#plotNotice')).to_contain_text('справа')
        toggle('Показать всё')
        x0, x1, *_ = geometry()
        assert x0 <= -100 and x1 >= 100
        equal_units(geometry())
        assert svg_bounds() == geometry()
        assert export() == saved
        toggle('Вернуть масштаб', 'Space')
        assert geometry() == work
        assert svg_bounds() == work
        pin_and_recover()
        assert geometry() == work
        assert export() == saved
        p.click('#reset')
        expect(p.locator('[data-key="w"]')).to_have_value('1')
        expect(fit).to_be_hidden()

    visit('03.01')
    upper, lower = geometry(), geometry('comparison')
    knob('eta', .1)
    knob('w0', -.1)
    knob('b0', 1.7)
    change('#step', 8)
    print('03.01', lower[:4], 'overview available', fit.is_visible(), flush=True)
    if not probe:
        assert geometry() == upper and geometry('comparison') == lower
        saved = export()
        assert saved['state']['t'] == 8
        expect(p.locator('#plotNotice')).to_contain_text('снизу')
        toggle('Показать всё')
        assert geometry('comparison')[2] < -25.23
        x0, x1, y0, y1, left, width, bottom, height = geometry()
        assert x0 < -4.25
        image = p.locator('#graphic .layer-heat image').first.evaluate(
            "el=>['x','y','width','height'].map(k=>Number(el.getAttribute(k)))")
        a, b, d, e = upper[:4]
        expected = [left+(a-x0)*width/(x1-x0), bottom-(e-y0)*height/(y1-y0),
                    width*(b-a)/(x1-x0), height*(e-d)/(y1-y0)]
        assert all(abs(q-r)<1e-5 for q,r in zip(image,expected)), (image,expected)
        assert export() == saved
        toggle('Вернуть масштаб')
        assert geometry() == upper and geometry('comparison') == lower
        knob('eta', .085)
        if p.input_value('#step') != '8':
            change('#step', 8)
        control = export()
        assert control['state']['t'] == 8
        assert control['rows'][-1][-1] < control['rows'][0][-1]
        assert geometry() == upper and geometry('comparison') == lower
        change('#step', 0)
        knob('w0', -1)
        knob('b0', -3)
        toggle('Показать всё')
        assert geometry()[2] <= -3 and geometry('comparison')[2] <= -9
        change('#step', 1)
        assert geometry() == upper and geometry('comparison') == lower

    visit('04.08')
    work = geometry()
    load_edit('04.08', {'0': [-12, 5, 0]})
    print('04.08', work[:4], 'after old edit', geometry()[:4], flush=True)
    if not probe:
        assert geometry() == work
        saved = export()
        toggle('Показать всё')
        assert geometry()[0] < -12 and geometry()[3] > 5
        assert len(saved['lines']) == 4
        for line in saved['lines']:
            assert line['xy'][0][0] <= -12 and line['xy'][-1][0] >= 3
        toggle('Вернуть масштаб')
        assert export() == saved
        p.click('#undo')
        expect(fit).to_be_hidden()
        assert geometry() == work

    visit('07.08', 'demo')
    print('07.08', geometry(), geometry('comparison'), flush=True)
    if not probe:
        equal_units(geometry())
        assert geometry() == geometry('comparison')

    if probe:
        return
    visit('02.04')
    work = geometry()
    knob('h', 5)
    knob('u', 3)
    assert geometry() == work
    expect(p.locator('#plotNotice')).to_contain_text('Ширина')
    toggle('Показать всё')
    x0, x1, y0, y1 = geometry()[:4]
    assert x0 < -2 and x1 > 8 and y0 < -5 and y1 > 5
    toggle('Вернуть масштаб')
    assert geometry() == work
    print('02.04 complete window OK', flush=True)

    for key in ('03.03', '03.04'):
        visit(key)
        change('#step', 3)
        p.click('#pin')
        p.fill('#dlgInput', 'Первая траектория')
        p.click('#dlgOk')
        cards = p.locator('#pinCharts .pinCard')
        expect(cards).to_have_count(2)
        knob('u', 1)
        previous = cards.last.locator('.layer-curves [stroke-dasharray="6 4"]')
        expect(previous).to_be_visible()
        path = previous.get_attribute('d')
        assert path == cards.first.locator('.layer-curves path').first.get_attribute('d')
        assert path != cards.last.locator('.layer-curves path').first.get_attribute('d')
        print(key, 'dashed path OK', flush=True)


def run(engine, probe=False):
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        server = create_server(Path(home))
        server.service.store.profile(name='Проверка графиков')
        server.service.journal.configure('full')
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = getattr(pw, engine).launch()
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            print(engine, browser.version, flush=True)
            check(Session(page, f'http://127.0.0.1:{server.server_port}/'), probe)
            assert not errors, errors
            browser.close()
        finally:
            server.shutdown()
            server.server_close()
            server.service.jobs.close()
    print(engine, 'probe complete' if probe else 'OK', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', choices=['chromium', 'firefox'], default='chromium')
    parser.add_argument('--probe', action='store_true', help='Record the original behavior without assertions')
    args = parser.parse_args()
    run(args.browser, args.probe)
