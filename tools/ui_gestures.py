"""Verify actual graph gestures and interrupted edits in a disposable browser profile."""
import argparse
from pathlib import Path
import tempfile
import threading
import traceback

from playwright.sync_api import sync_playwright

from mlcourse.server import create_server
from tools.ui_regressions import hold, release


MAIN = '#graphic .plot-wrap[data-slot=main]'
POINTS = ('03.08', '04.09', '05.01', '07.08', '08.01', '04.08')


class Gestures:
    def __init__(self, page, url):
        self.p = page
        self.url = url
        self.main = page.locator(MAIN)
        self.undo = page.locator('#undo')
        # A cancelled pointer can report (0,0). Never use that event as a release.
        page.add_init_script("""document.addEventListener('pointerdown', e=>{
            window.dragId=e.pointerId
            window.dragTarget=e.target.closest('svg.plot,.matrix table,.picture,.trace')
        },true)""")

    def open(self, key, *, demo=True):
        if self.p.url.endswith('/'+key):
            self.p.goto('about:blank')
        self.p.goto(self.url + ('#demo/' if demo else '#lesson/') + key)
        self.p.locator('.intro h1').filter(has_text=key).wait_for()
        self.p.locator('#graphic[data-render-seq]').wait_for()
        self.p.evaluate('document.fonts.ready')

    def seq(self):
        return self.p.get_attribute('#graphic', 'data-render-seq')

    def rendered(self, prev):
        self.p.wait_for_function(
            "n=>document.querySelector('#graphic').dataset.renderSeq!==n", arg=prev)

    def state(self):
        return self.main.evaluate('w=>w._plotMeta.sub.state')

    def interrupt(self, event):
        self.p.evaluate("""event=>{
            if(event==='lost'){
                dragTarget.releasePointerCapture(dragId)
                return
            }
            dragTarget.dispatchEvent(new PointerEvent(event==='other'?'pointerup':'pointercancel',
                {bubbles:true,pointerId:dragId+(event==='other'?100:0)}))
        }""", event)
        if event == 'lost':
            # The browser delivers lostpointercapture before the next pointer event.
            self.p.mouse.move(42, 42)

    def drag(self, selector, fx=.67, fy=.69, slot=MAIN):
        wrap = self.p.locator(slot)
        wrap.evaluate("w=>w.querySelector('svg.plot').scrollIntoView({block:'center'})")
        self.old_axes = wrap.evaluate('w=>w._plotMeta.bounds.slice(0,4)')
        # Hit-test even densely overlapping dots. Use the same ID before and after the edit.
        result = wrap.evaluate("""(w,[sel,fx,fy])=>{
            const m=w._plotMeta,s=w.querySelector('svg.plot'),ctm=s.getScreenCTM()
            const q=new DOMPoint(m.left+fx*m.width,m.top+fy*m.height).matrixTransform(ctm)
            for(const el of w.querySelectorAll(sel)){
                const r=el.getBoundingClientRect()
                const x=Math.round(r.x+r.width/2),y=Math.round(r.y+r.height/2)
                if(!el.contains(document.elementFromPoint(x,y)))continue
                if(Math.hypot(x-q.x,y-q.y)<8)continue
                return [x,y,Math.round(q.x),Math.round(q.y),Number(el.dataset.point)]
            }
        }""", [selector, fx, fy])
        assert result, ('No gesture target', selector)
        x, y, tx, ty, index = result
        self.p.mouse.move(x, y)
        self.p.mouse.down()
        self.p.mouse.move(tx, ty, steps=6)
        return index

    def point(self, key, event='up'):
        self.open(key)
        snapshot = """w=>{const s=w._plotMeta.sub;return Object.fromEntries(
            s.points.map(([x,y],i)=>[s.ids?.[i]??i,[x,y]]))}"""
        before = self.main.evaluate(snapshot)
        state = self.state()
        seq = self.seq()
        i = self.drag('.dot.draggable')
        ident = str(self.main.evaluate('(w,i)=>w._plotMeta.sub.ids?.[i]??i', i))
        if event != 'up':
            self.interrupt(event)
        self.p.mouse.up()
        if event in ('cancel', 'lost'):
            assert self.undo.is_disabled(), ('unexpected point edit after', event)
            assert self.state() == state
            assert not self.main.evaluate('w=>!!w._dragging'), 'stuck drag'
            return
        self.rendered(seq)
        after = self.main.evaluate(snapshot)
        assert before.keys() == after.keys()
        assert [k for k in before if before[k] != after[k]] == [ident], ident
        assert list(self.state()['edits']) == [ident]
        # Check the final numerical position, not just the temporary SVG overlay.
        x0, x1, y0, y1 = self.old_axes
        xf, yf = after[ident]
        assert abs((xf-x0)/(x1-x0)-.67) < .015, (xf, x0, x1)
        assert abs((yf-y0)/(y1-y0)-.31) < .015, (yf, y0, y1)
        seq = self.seq()
        self.undo.click()
        self.rendered(seq)
        assert self.state() == state and self.main.evaluate(snapshot) == before
        assert self.undo.is_disabled(), 'extra undo record'
        selected = self.p.evaluate("getSelection().toString()")
        assert not selected, ('text selected', selected[:60])

    def handle(self, key):
        self.open(key)
        seq = self.seq()
        self.drag('.line-handle', .35, -.15)
        inside = self.main.evaluate("""w=>{
            const m=w._plotMeta
            return [...w.querySelectorAll('.line-handle')].every(h=>{
                const x=+h.getAttribute('cx'),y=+h.getAttribute('cy')
                return m.left<=x&&x<=m.right&&m.top<=y&&y<=m.bottom
            })
        }""")
        self.p.mouse.up()
        self.rendered(seq)
        assert inside, 'handle outside the graph'
        assert not self.p.evaluate("getSelection().toString()"), 'labels selected'
        if key != '01.04':
            self.p.wait_for_function("""selector=>{
                const s=document.querySelector(selector)._plotMeta.sub
                return s.state.params.line===1
            }""", arg=MAIN)
            assert self.main.evaluate("""w=>{
                const m=w._plotMeta, p=m.sub.state.params, a=p.angle*Math.PI/180
                const hs=[...w.querySelectorAll('.line-handle')]
                return hs.length===2&&hs.every(h=>{
                    const [x,y]=m.sub.lineHandles['p'+(1+Number(h.dataset.handle))]
                    return Math.abs(Math.cos(a)*x+Math.sin(a)*y+p.bias)<1e-6&&
                        Math.abs(x)<=4&&Math.abs(y)<=4
                })
            }""")

    def mapped_point(self, key, *, touch=False):
        self.open(key)
        target = self.main.evaluate("""w=>{
            const s=w._plotMeta.sub
            return s.dotParam.map.findIndex((v,i)=>v!==i&&v!==s.state.t)
        }""")
        assert target>=0
        seq = self.seq()
        dot = self.main.locator(f'.dot[data-point="{target}"]')
        if touch:
            dot.tap()
        else:
            dot.click()
        self.rendered(seq)
        active = self.main.evaluate('w=>w._plotMeta.sub.active')
        assert active == target, (target, active)
        assert self.undo.is_disabled()

    def brush(self):
        self.open('11.07')
        cells = self.p.locator('.pixel-brush')
        before = cells.all_text_contents()
        assert len(before) == 49
        cells.first.evaluate("e=>e.scrollIntoView({block:'center'})")
        for i in (0, 3):
            r = cells.nth(i).bounding_box()
            self.p.mouse.move(r['x']+r['width']/2, r['y']+r['height']/2, steps=8)
            if not i:
                self.p.mouse.down()
        assert cells.all_text_contents() != before
        self.interrupt('cancel')
        self.p.mouse.up()
        assert self.undo.is_disabled() and cells.all_text_contents() == before
        seq = self.seq()
        cells.first.click()
        self.rendered(seq)
        assert self.undo.is_visible() and cells.all_text_contents() != before
        seq = self.seq()
        self.undo.click()
        self.rendered(seq)
        assert self.undo.is_disabled() and cells.all_text_contents() == before

    def cancel_param(self, key, selector, slot='main'):
        self.open(key)
        initial = self.state()
        self.drag(selector, .82, .22, f'#graphic .plot-wrap[data-slot={slot}]')
        self.p.wait_for_function("args=>JSON.stringify(document.querySelector(args[0])._plotMeta.sub.state)!==JSON.stringify(args[1])",
                                 arg=[MAIN, initial])
        self.interrupt('cancel')
        self.p.mouse.up()
        self.p.wait_for_function("args=>JSON.stringify(document.querySelector(args[0])._plotMeta.sub.state)===JSON.stringify(args[1])",
                                 arg=[MAIN, initial])
        assert self.undo.is_disabled()

    def autosave_during_preview(self):
        self.open('05.01', demo=False)
        p = self.p
        initial = self.state()
        seq = self.seq()
        self.drag('.focus-handle', .84, .24)
        self.rendered(seq)
        assert self.state() != initial
        # Wait for the ordinary 600 ms autosave while the button is still down.
        saved = p.wait_for_event('request', predicate=lambda r: r.url.endswith('/api/remember'))
        assert saved.post_data_json['state'] == initial
        seq = self.seq()
        p.evaluate("window.dispatchEvent(new Event('blur'))")
        p.mouse.up()
        self.rendered(seq)
        assert self.state() == initial
        self.open('05.01', demo=False)
        assert self.state() == initial

    def center_undo(self):
        self.open('07.08')
        seq = self.seq()
        self.p.click('#next')
        self.rendered(seq)
        initial = self.state()
        assert initial['t'] == 1
        self.p.select_option('#editMode', 'center0')
        seq = self.seq()
        self.main.locator('svg.plot').click(position={'x': 150, 'y': 120})
        self.rendered(seq)
        assert self.state()['t'] == 0
        assert list(self.state()['edits']) == ['-1']
        seq = self.seq()
        self.undo.click()
        self.rendered(seq)
        assert self.state() == initial

    def delayed_preview(self):
        self.open('05.01')
        initial = self.state()
        seq = self.seq()
        hold(self.p, 'scene')
        self.drag('.focus-handle', .86, .26)
        self.p.wait_for_function('()=>!!window.release')
        self.interrupt('cancel')
        self.p.mouse.up()
        self.rendered(seq)
        release(self.p)
        assert self.state() == initial, 'a stale preview overrode the cancelled gesture'
        assert self.undo.is_disabled()

    def overview_cancel(self):
        self.open('03.01')
        seq = self.seq()
        self.p.locator('[data-key=b0]').evaluate("""el=>{
            el.value=-3
            el.dispatchEvent(new Event('input',{bubbles:true}))
        }""")
        self.rendered(seq)
        self.p.locator('#plotFit').click()
        panels = self.p.locator('#graphic .plot-wrap')
        ranges = 'ws=>ws.map(w=>w._plotMeta.bounds)'
        bounds = panels.evaluate_all(ranges)
        initial = self.state()
        assert initial['params']['b0'] == -3 and bounds[0][2] < -3
        seq = self.seq()
        self.drag('svg.plot', .68, .21)
        self.rendered(seq)
        assert self.state()['params']['b0'] > 0
        assert panels.evaluate_all(ranges) == bounds, 'axes shifted during preview'
        seq = self.seq()
        self.p.keyboard.press('Escape')
        self.p.mouse.up()
        self.rendered(seq)
        assert panels.evaluate_all(ranges) == bounds
        assert self.p.get_attribute('#plotFit', 'aria-pressed') == 'true'
        assert initial == self.state() and self.undo.is_disabled()

    def embedded_cancel(self, key, selector):
        self.open(key, demo=False)
        figure = self.p.locator(selector).first
        slider = figure.locator('input[type=range]').first
        svg = figure.locator('svg').first
        svg.evaluate("s=>s.scrollIntoView({block:'center'})")
        bb = svg.bounding_box()
        slider.press('Home')
        before = slider.input_value()
        self.p.mouse.move(bb['x']+.5*bb['width'], bb['y']+.45*bb['height'])
        self.p.mouse.down()
        self.p.mouse.move(bb['x']+.85*bb['width'], bb['y']+.55*bb['height'], steps=8)
        assert slider.input_value() != before, 'missing local preview'
        self.interrupt('cancel')
        self.p.mouse.up()
        assert slider.input_value() == before, 'cancelled preview became permanent'
        assert not self.p.evaluate('getSelection().toString()')
        self.p.locator('.intro h1').dblclick(position={'x': 17, 'y': 12})
        assert self.p.evaluate('getSelection().toString().trim()'), 'copy outside chart blocked'

    def touch_drag(self, cancel):
        self.open('03.08')
        self.main.evaluate("w=>w.querySelector('svg.plot').scrollIntoView({block:'center'})")
        p = self.p
        session = p.context.new_cdp_session(p)
        bb = self.main.locator('.dot.draggable').first.bounding_box()
        x, y = bb['x'] + bb['width']/2, bb['y'] + bb['height']/2
        prior = self.state()
        seq = self.seq()
        try:
            for kind, delta in [('touchStart', 0), ('touchMove', 32), ('touchMove', 52),
                                ('touchCancel' if cancel else 'touchEnd', None)]:
                touches = [] if delta is None else [dict(x=x+delta, y=y-delta, id=1)]
                session.send('Input.dispatchTouchEvent', dict(type=kind, touchPoints=touches))
                if kind == 'touchMove':
                    assert self.main.evaluate('w=>!!w._dragging')
            if cancel:
                assert self.undo.is_disabled() and self.state() == prior
            else:
                self.rendered(seq)
                assert len(self.state()['edits']) == 1
        finally:
            session.detach()

    def run(self):
        for key in POINTS:
            for event in ('up', 'cancel'):
                yield key + ' point ' + event, lambda: self.point(key, event)
        for event in ('lost', 'other'):
            yield '03.08 point ' + event, lambda: self.point('03.08', event)
        for key in ('01.04', '04.01', '04.03', 'X.05'):
            yield key + ' line', lambda: self.handle(key)
        yield '11.07 brush cancel', self.brush
        for key, target, slot in [('04.01', '.line-handle', 'main'),
                                  ('05.01', '.focus-handle', 'main'),
                                  ('07.04', '.radius-handle', 'main'),
                                  ('05.02', '.dot', 'main'),
                                  ('06.09', '.cursor-grip', 'comparison')]:
            yield key + ' cancel ' + target, lambda: self.cancel_param(key, target, slot)
        for key in ('02.01', 'X.01'):
            yield key + ' nearest', lambda: self.mapped_point(key)
        yield '05.01 delayed response', self.delayed_preview
        yield '05.01 interrupted autosave', self.autosave_during_preview
        yield '07.08 center undo', self.center_undo
        yield '03.01 cancel overview', self.overview_cancel
        yield '02.01 mini', lambda: self.embedded_cancel('02.01', '.mini')
        yield '03.07 derivation', lambda: self.embedded_cancel('03.07', '.mathExplore')
        yield '02.01 touch tap', lambda: self.mapped_point('02.01', touch=True)
        if self.p.context.browser.browser_type.name == 'chromium':
            yield '03.08 touch up', lambda: self.touch_drag(False)
            yield '03.08 touch cancel', lambda: self.touch_drag(True)


def check(engine):
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        server = create_server(Path(home))
        server.service.store.profile(name='Проверка жестов')
        server.service.journal.configure('full')
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = getattr(pw, engine).launch()
        failed = []
        try:
            p = browser.new_page(viewport=dict(width=1366, height=860), has_touch=True)
            p.set_default_timeout(15000)
            p.set_default_navigation_timeout(60000)
            errors = []
            p.on('pageerror', lambda e: errors.append(str(e)))
            suite = Gestures(p, f'http://127.0.0.1:{server.server_port}/')
            for name, test in suite.run():
                try:
                    test()
                    assert not errors, errors[:2]
                    print(engine, 'OK', name, flush=True)
                except Exception as e:
                    failed.append(name)
                    print(engine, 'FAIL', name, traceback.extract_tb(e.__traceback__)[-1].lineno, repr(e)[:300], flush=True)
                    errors.clear()
                    p.mouse.up()
                    p.goto('about:blank')
            assert not failed, failed
        finally:
            browser.close()
            server.shutdown()
            server.server_close()
            server.service.jobs.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', choices=['chromium', 'firefox'], default='chromium')
    check(parser.parse_args().browser)
