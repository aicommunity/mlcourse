"""Exercise point selection, persistence and physical SVM angles in a browser."""
import argparse
import json
import math
from pathlib import Path
import tempfile
import threading

from playwright.sync_api import sync_playwright

from mlcourse.server import create_server
from tools.ui_gestures import Gestures


def select_point(g, index, step):
    before = g.seq()
    g.main.locator(f'.dot[data-point="{index}"]').click()
    g.rendered(before)
    assert g.state()['t'] == step
    assert g.main.evaluate('w=>w._plotMeta.sub.active') == index
    assert int(g.p.locator('#step').input_value()) == step


def add_point(g):
    p = g.p
    n = g.main.locator('.dot').count()
    seq = g.seq()
    p.locator('#editMode').select_option('A')
    # Pick a free position near a corner. In 02.01 this also produces
    # a new maximum distance rank, which need not equal the original ID.
    x, y = g.main.evaluate("""w=>{
        const svg=w.querySelector('svg.plot')
        svg.scrollIntoView({block:'center',behavior:'instant'})
        const [,,,,l,width,b,height]=JSON.parse(svg.dataset.bounds)
        for(const [u,v] of [[.93,.92],[.075,.07],[.94,.085],[.06,.9]]){
            const q=new DOMPoint(l+u*width,b-v*height).matrixTransform(svg.getScreenCTM())
            const hit=document.elementFromPoint(q.x,q.y)
            if(hit&&svg.contains(hit)&&!hit.closest('.dot,.line-handle,.focus-handle'))return [q.x,q.y]
        }
        throw Error('No free position on the graph')
    }""")
    p.mouse.click(x, y)
    g.rendered(seq)
    p.locator('#editMode').select_option('move')
    assert g.main.locator('.dot').count() == n + 1
    return n


def switch_sample(g, key, knob, option, size):
    g.open(key)
    add_point(g)
    edit, = g.state()['edits'].keys()
    assert int(edit) >= size
    seq = g.seq()
    control = g.p.locator(f'[data-key={knob}]')
    if not control.is_visible():
        g.p.click('#moreKnobs > summary')
    control.select_option(str(option))
    g.rendered(seq)
    ids = g.main.evaluate('w=>w._plotMeta.sub.ids')
    assert ids == [*range(size), int(edit)], (key, ids)
    print(key, 'all original IDs preserved on a larger sample', flush=True)


def reduced_sample(g):
    def apply_state(unit, params, edits):
        state = dict(params=params, edits=edits, t=99)
        seq = g.seq()
        payload = json.dumps(dict(unit=unit, state=state)).encode()
        g.p.set_input_files('#importFile', dict(name='earlier.json', mimeType='application/json', buffer=payload))
        g.rendered(seq)

    g.open('01.04')
    for mode, label in [(3, 'Объект 8'), (0, 'Точка 6')]:
        apply_state('01.04', dict(view=mode), {'0': None})
        assert label in g.p.inner_text('#frameDetail')
    g.open('02.04')
    for n in (2, 3, 4):
        apply_state('02.04', dict(adapt=1), {str(i): None for i in range(n, 18)})
        label = f'До {n}-го соседа'
        assert g.p.locator('[data-key=adapt] option[value="1"]').text_content() == label
        assert label.lower() in g.p.text_content('#explain')
    print('Labels match retained point IDs and the actual neighbor rank', flush=True)


def add_and_select(g, key):
    g.open(key, demo=False)
    p = g.p
    if key == '01.04':
        seq = g.seq()
        p.locator('[data-key=view]').select_option('3')
        g.rendered(seq)
        select_point(g, 7, 7)
    n = add_point(g)
    assert int(p.locator('#step').get_attribute('max')) == n
    index = g.main.evaluate("""w=>{
        const s=w._plotMeta.sub
        return s.dotParam.map ? s.dotParam.map.indexOf(s.points.length-1) : s.points.length-1
    }""")
    assert index >= 0
    select_point(g, index, n)
    if key in ('02.01', '04.03', '04.08'):
        # Recover through both the pin API and the durable lesson state.
        state = g.state()
        p.click('#pin')
        p.fill('#dlgInput', 'Последняя точка')
        p.click('#dlgOk')
        p.locator('#recover').wait_for()
        seq = g.seq()
        p.click('#reset')
        g.rendered(seq)
        assert not g.state()['edits']
        with p.expect_response(lambda r: r.url.endswith('/api/remember') and
                               r.request.post_data_json.get('state') == state) as saved:
            seq = g.seq()
            p.click('#recover')
            g.rendered(seq)
            assert g.state() == state
        assert saved.value.ok
        g.open(key, demo=False)
        assert g.state() == state
        assert g.main.evaluate('w=>w._plotMeta.sub.active') == index
    print(key, 'selected', index, 'at step', n, flush=True)


def check_angle(g, key):
    g.open(key)
    p = g.p
    before = g.seq()
    p.locator('[data-key=line]').select_option('1')
    g.rendered(before)
    before = g.seq()
    p.locator('[data-key=angle]').evaluate("""el=>{
        el.value='45'
        el.dispatchEvent(new Event('input',{bubbles:true}))
    }""")
    g.rendered(before)
    assert g.state()['params']['angle'] == 45
    # Verify the angle on the screen, independent of the model's coordinates.
    a, b = g.main.locator('.line-handle').evaluate_all("""els=>els.map(el=>{
        const r=el.getBoundingClientRect()
        return [r.left+r.width/2,r.top+r.height/2]
    })""")
    angle = math.degrees(math.atan2(abs(b[1]-a[1]), abs(b[0]-a[0])))
    assert abs(angle-45) < .05, (key, angle)
    print(key, 'screen angle', angle, flush=True)


def check(engine):
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        server = create_server(Path(home))
        server.service.store.profile(name='Проверка выбора точек')
        server.service.journal.configure('full')
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = getattr(pw, engine).launch()
            p = browser.new_page(viewport=dict(width=1366, height=860))
            errors = []
            p.on('pageerror', lambda e: errors.append(str(e)))
            g = Gestures(p, f'http://127.0.0.1:{server.server_port}/')
            for key in ('01.04', '02.01', '02.04', '03.05', '04.01', '04.03', '04.04',
                        '04.08', '05.01', '08.01', 'X.01', 'X.03', 'X.05', 'X.07'):
                add_and_select(g, key)
            for key in ('04.01', '04.03', 'X.05'):
                check_angle(g, key)
            switch_sample(g, '01.04', 'view', 3, 8)
            switch_sample(g, '02.02', 'data', 1, 120)
            switch_sample(g, '02.04', 'data', 2, 120)
            reduced_sample(g)
            assert not errors, errors
            print(engine, browser.version, 'OK', flush=True)
            browser.close()
        finally:
            server.shutdown()
            server.server_close()
            server.service.jobs.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', choices=['chromium', 'firefox'], default='chromium')
    check(parser.parse_args().browser)
