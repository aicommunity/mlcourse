"""Inventory and exercise course graphs in an isolated profile.

python -m tools.ui_graph_coverage --browser chromium --output artifacts/graphs.json

Count occurrences, not widget definitions. Compare the scene response with its rendered
panels, use real mouse input, and keep each missing action in the report. Detailed
boundary/scale checks and exhaustive frame playback live in the dedicated UI suites.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import tempfile
import threading
import traceback

from playwright.sync_api import sync_playwright

from mlcourse import __version__
from mlcourse.courseware import READING, UNITS, WIDGETS, model
from mlcourse.server import create_server


# Additional branches that replace a renderer, a data source, or its interaction.
# This is not a Cartesian product of continuous sliders and random seeds.
ALTERNATIVES = {
    '01.01': 'sample', '01.03': 'kind', '01.04': 'view', '01.05': 'task',
    '01.06': 'mode', '01.07': 'source', '02.02': 'data', '02.04': 'adapt',
    '02.06': 'mode', '02.08': 'adapt', '02.09': 'mode', '03.03': 'mode',
    '03.04': 'mode', '03.08': 'mode', '03.09': 'mode', '03.13': 'view',
    '03.14': 'view', '04.04': 'kind', '04.07': 'view', '05.01': 'kind',
    '07.08': 'compare', '11.07': 'source', '11.08': 'mode', '11.10': 'mode',
    '11.11': 'part', 'P.02': 'data', 'X.07': 'kind',
}


# Use coordinates of visible SVG elements, not the application's event converters.
# Hit-test after scrolling because handles, overlays and points can overlap.
TARGET = """([slot, action, skip])=>{
 const wrap=document.querySelector('#graphic [data-slot="'+slot+'"]')
 const svg=wrap.querySelector('svg.plot'), bounds=JSON.parse(svg.dataset.bounds)
 svg.scrollIntoView({block:'center',inline:'center',behavior:'instant'})
 const [,,,,left,width,bottom,height]=bounds
 const at=(x,y)=>new DOMPoint(left+width*x,bottom-height*y).matrixTransform(svg.getScreenCTM())
 const topLeft=at(0,1),bottomRight=at(1,0)
 const sel={line:'.line-handle',radius:'.radius-handle',cursor:'.cursor-grip,.cursor-hit',
            focus:'.focus-handle',select:'.dot.clickable',edit:'.dot.draggable',
            flip:'.dot.clickable',parameter:'.dot.clickable'}[action]
 const visible=(x,y)=>document.elementFromPoint(x,y)
 const candidates=sel?[...svg.querySelectorAll(sel)]:[null]
 for(const el of candidates){
   if(el&&skip.includes(Number(el.dataset.point)))continue
   const box=el?.getBoundingClientRect()
   for(const [u,v] of [[.5,.5],[.25,.25],[.75,.75],[.5,.7],[.32,.56],[.83,.61]]){
     const point=el?{x:box.x+box.width*u,y:box.y+box.height*v}:at(u,v)
     const x=Math.round(point.x),y=Math.round(point.y)
     const hit=visible(x,y)
     if(!hit||!svg.contains(hit)||el&&!el.contains(hit))continue
     if(sel==='.dot.draggable'&&![[1,0],[-1,0],[0,1],[0,-1]].every(
           ([a,b])=>el.contains(visible(x+a,y+b))))continue
     if(!el&&hit.closest('.dot,.line-handle,.radius-handle,.focus-handle,.cursor-hit,.cursor-grip'))continue
     const mid=at(.5,.5)
     const dest=at(x<mid.x ? .74 : .26,y<mid.y ? .24 : .76)
     // A history of length one starts with the sole iteration at the origin.
     if(action==='cursor'&&Math.abs(x-mid.x)<3)dest.x=at(.94,.5).x
     if(action==='edit'){
       dest.x=x+(x<mid.x?1:-1)*Math.min(22,(bottomRight.x-topLeft.x)*.14)
       dest.y=y+(y<mid.y?1:-1)*Math.min(13,(bottomRight.y-topLeft.y)*.14)
     }
     return {x,y,dx:dest.x,dy:dest.y,index:el?.dataset.point??null}
   }
 }
 throw Error('No visible target for '+slot+'/'+action)
}"""

# Ignore the rendering counter and transient crosshair. Compare the actual marks.
APPEARANCE = r"""el=>{
 const copy=el.cloneNode(true)
 copy.querySelectorAll('.layer-crosshair,.plot-tooltip').forEach(t=>t.remove())
 for(const n of [copy,...copy.querySelectorAll('[data-render-seq],[data-h]')]){
   n.removeAttribute('data-render-seq')
   n.removeAttribute('data-h')
 }
 const text=copy.outerHTML.replace(/clip-[a-z0-9]+/g,'clip')
 if(/\b(?:NaN|undefined|Infinity)\b/.test(text))throw Error('Non-finite or missing value')
 let sum=0
 for(let i=0;i<text.length;i++)sum=(Math.imul(sum,31)+text.charCodeAt(i))|0
 return sum
}"""


def expected_slots(scene):
    """The API may return a table, a plot, or several linked visualizations."""
    def drawable(part):
        return (part.get('heat') or part.get('focus') or part.get('points') or
                part.get('centers') or any(line['xy'] for line in part.get('lines', ())))

    slots = {}
    if drawable(scene):
        slots['main'] = scene
    if scene.get('inset'):
        slots['inset'] = {}
    if scene.get('comparison') and drawable(scene['comparison']):
        slots['comparison'] = scene['comparison']
    return slots


def gestures(part, editable):
    if not part.get('diagram'):
        yield 'hover'
    for field, action in [('lineHandles', 'line'), ('radiusParam', 'radius'),
                          ('cursorParam', 'cursor'), ('focusParam', 'focus'),
                          ('clickStart', 'start'), ('pointDragParams', 'parameter'),
                          ('dotParam', 'select'), ('dotAction', 'flip')]:
        if part.get(field):
            yield action
    if (editable and part.get('points') and part.get('editableCount', 1) and
            not part.get('pointDragParams') and not part.get('dotAction')):
        yield 'edit'


def extra_actions(scene):
    if scene.get('surface'):
        yield 'landscape', 'rotate', '#angle'
    if scene.get('ribbonSteps'):
        yield 'ribbon', 'fold', '.ribbon button[data-step]'
    if scene.get('network', {}).get('playground'):
        yield 'network-pg', 'neuron', '.net-node[data-flat-id]'
        yield 'network-pg', 'feature', '.net-features button[data-toggle-key]'
    if scene.get('outputBox'):
        yield 'matrices', 'window', '.output-cell'
    if scene.get('pixelEditor'):
        yield 'matrix', 'brush', '.pixel-brush'


class Coverage:
    def __init__(self, page, origin):
        self.p = page
        self.origin = origin
        self.errors = []
        self.visits = {}
        self.key = 'startup'
        self.latest = None
        page.on('response', self.response)
        page.on('pageerror', lambda e: self.fail('browser', e))

    def fail(self, stage, error):
        detail = str(error).strip()
        if not detail and isinstance(error, Exception):
            frame = traceback.extract_tb(error.__traceback__)[-1]
            detail = f'{type(error).__name__} at line {frame.lineno}: {frame.line}'
        problem = dict(visit=self.key, action=stage, error=detail[:350])
        self.errors.append(problem)
        print('FAIL', self.key, stage, detail.partition('\n')[0][:130], flush=True)

    def response(self, response):
        if response.url.endswith('/api/scene'):
            self.latest = response

    def wait_scene(self, previous):
        self.p.wait_for_function(
            "old=>document.querySelector('#graphic').dataset.renderSeq!==old",
            arg=previous, timeout=20000)
        return self.latest.json()

    def action(self, panel, name, test):
        evidence = {'action': name}
        panel['checks'].append(evidence)
        try:
            evidence.update(test())
            evidence['ok'] = True
        except Exception as exc:
            self.fail(f"{self.variant}/{panel['id']}/{name}", exc)
            evidence['ok'] = False

    def widget(self, node, svg):
        container = node.locator('.picture,.trace')
        control = node.locator('input[type=range]').first
        assert node.is_visible() and container.locator('svg').count() == int(svg)
        before, value = container.evaluate(APPEARANCE), float(control.input_value())
        if svg:
            x, y, dx, dy = container.locator('svg').evaluate("""s=>{
              s.scrollIntoView({block:'center',inline:'center',behavior:'instant'})
              const r=s.getBoundingClientRect()
              const point=(u,v)=>[r.x+u*r.width,r.y+v*r.height]
              return [...point(.23,.44),...point(.86,.64)]
            }""")
            self.drag(x, y, dx, dy)
            if value == float(control.input_value()):
                self.drag(dx, dy, x, y)
            assert not self.p.evaluate('getSelection().toString()'), 'text selection during drag'
        else:
            control.press('End' if value != float(control.get_attribute('max')) else 'Home')
        after = float(control.input_value())
        assert value != after and before != container.evaluate(APPEARANCE), 'widget did not respond'
        return {'value': [value, after]}

    def reading(self, key, visit):
        figs = READING[key].get('figures', [])
        derivation = WIDGETS['derivations'].get(key)
        count = len(derivation) if isinstance(derivation, list) else int(bool(derivation))
        names = self.p.locator('.mini').evaluate_all('els=>els.map(e=>e.dataset.figure)')
        if names != figs or self.p.locator('.mathExplore').count() != count:
            self.fail('reading inventory', f'{names} vs {figs}, expected {count} math plots')
        for selector, items in [('.mini', figs), ('.mathExplore', range(count))]:
            for i, ident in enumerate(items):
                spec = WIDGETS['reading'][ident] if selector == '.mini' else {'plot': True}
                svg = bool(spec.get('geom') or spec.get('plot'))
                panel = dict(id=f'{selector}/{ident}', checks=[], svg=svg)
                visit['widgets'].append(panel)
                self.action(panel, 'drag' if svg else 'slider',
                            lambda: self.widget(self.p.locator(selector).nth(i), svg))

    def drag(self, x, y, dx, dy):
        mouse = self.p.mouse
        mouse.move(x, y)
        mouse.down()
        try:
            mouse.move(dx, dy, steps=3)
        finally:
            mouse.up()

    def gesture(self, slot, name):
        p = self.p
        wrap = p.locator(f'#graphic [data-slot="{slot}"]')
        scene = self.latest.json()
        part = scene if slot == 'main' else scene.get(slot) or {}
        step = scene['state']['t']
        skip = []
        if name == 'select':
            mapping = part['dotParam']
            target = mapping.get('map') if isinstance(mapping, dict) else part.get('dotMap')
            if target is None:
                target = list(range(len(part['points'])))
            skip = [i for i, n in enumerate(target) if n is None or n == step]
        pos = p.evaluate(TARGET, [slot, name, skip])
        if name == 'hover':
            p.mouse.move(pos['x'], pos['y'])
            tip = wrap.locator('.plot-tooltip .tip-coord')
            assert tip.is_visible(), 'no coordinate tooltip'
            assert wrap.locator('.cross-v:not([hidden])').count() == 1
            return {'coordinates': tip.text_content()}
        old = p.locator('#graphic').get_attribute('data-render-seq')
        before = wrap.evaluate(APPEARANCE)
        if name in ('select', 'flip'):
            p.mouse.click(pos['x'], pos['y'])
        else:
            self.drag(pos['x'], pos['y'], pos['dx'], pos['dy'])
        current = self.wait_scene(old)
        state = current['state']
        if name == 'select':
            expected = target[int(pos['index'])]
            assert state['t'] == expected, f"step {state['t']} instead of {expected}"
        assert scene['state'] != state, 'model unchanged'
        assert wrap.evaluate(APPEARANCE) != before, 'graph unchanged'
        changed = {k: v for k, v in state['params'].items() if scene['state']['params'][k] != v}
        edits = {k: v for k, v in state['edits'].items() if scene['state']['edits'].get(k) != v}
        if name in ('edit', 'flip'):
            index = int(pos['index'])
            identity = part['ids'][index] if 'ids' in part else index
            assert list(edits) == [str(identity)], 'a different object was edited'
            if name == 'edit':
                assert part['points'][index][:2] != current['points'][index][:2]
            else:
                assert part['points'][index][2] != current['points'][index][2]
        return dict(step=[step, state['t']], params=changed, edits=edits, target=pos['index'])

    def accessory(self, block, name, selector):
        p = self.p
        el = p.locator(selector)
        panel = p.locator(f'#graphic [data-block="{block}"]')
        before = panel.evaluate(APPEARANCE)
        scene = self.latest.json()
        old = p.locator('#graphic').get_attribute('data-render-seq')
        if name == 'rotate':
            value = el.input_value()
            el.press('End')
            assert el.input_value() != value and before != panel.evaluate(APPEARANCE)
            return dict(angle=[value, el.input_value()])
        if name == 'fold':
            el = p.locator(selector + f':not([data-step="{scene["state"]["t"]}"])')
        if name == 'window':
            el = el.last if not scene['state']['t'] else el.first
        el.first.click()
        current = self.wait_scene(old)
        assert current['state'] != scene['state'], 'model unchanged'
        assert panel.evaluate(APPEARANCE) != before, 'panel unchanged'
        return dict(step=current['state']['t'], edits=current['state']['edits'])

    def editing(self, action):
        p = self.p
        scene = self.latest.json()
        mode = p.locator('#editMode')
        mode.select_option(action)
        try:
            target = 'edit' if action in ('swap', 'drop') else 'blank'
            pos = p.evaluate(TARGET, ['main', target, []])
            graphic = p.locator('#graphic')
            old = graphic.get_attribute('data-render-seq')
            p.mouse.click(pos['x'], pos['y'])
            result = self.wait_scene(old)
            n = len(scene['points'])
            points = result['points']
            if action in ('A', 'B'):
                assert len(points) == n + 1, 'addition ignored'
            elif action == 'drop':
                assert len(points) == n - 1, 'removal ignored'
            elif action == 'swap':
                i = int(pos['index'])
                attr = 'originalLabels' if scene.get('clusterMode') else 'points'
                assert scene[attr][i] != result[attr][i], 'label unchanged'
            else:
                assert scene['centers'] != result['centers'], 'centers unchanged'
            old = graphic.get_attribute('data-render-seq')
            p.locator('#undo').click()
            restored = self.wait_scene(old)
            assert restored['state'] == scene['state'] and restored['points'] == scene['points']
            return dict(counts=[n, len(points)], restored=True)
        finally:
            mode.select_option('move')

    def inspect(self, visit, scene, variation='initial'):
        self.variant = variation
        p = self.p
        graph = p.locator('#graphic')
        blocks = graph.locator('[data-block]').evaluate_all('els=>els.map(e=>e.dataset.block)')
        record = dict(variant=variation, blocks=blocks, panels=[], seed=scene['state']['seed'],
                      step=scene['state']['t'], params=scene['state']['params'])
        visit['scenes'].append(record)
        assert blocks and graph.is_visible()
        graph.evaluate(APPEARANCE)
        actual = graph.locator('.plot-wrap').evaluate_all('els=>els.map(e=>e.dataset.slot)')
        slots = expected_slots(scene)
        if sorted(actual) != sorted(slots):
            self.fail(variation + '/slots', f'{actual} instead of {list(slots)}')
        for slot, part in slots.items():
            actions = list(gestures(part, slot == 'main' and visit['editable']))
            panel = dict(id=slot, checks=[], mode='view' if not actions else
                         'inspect' if actions == ['hover'] else 'interactive')
            record['panels'].append(panel)
            if slot not in actual:
                continue
            for name in actions:
                self.action(panel, name, lambda: self.gesture(slot, name))
        for block, name, selector in extra_actions(scene):
            panel = dict(id=block, mode='interactive', checks=[])
            record['panels'].append(panel)
            self.action(panel, name, lambda: self.accessory(block, name, selector))
        if visit['editable']:
            enabled = bool(scene.get('points') and scene.get('editableCount', 1)
                           and not scene.get('pointDragParams'))
            if enabled != p.locator('#editMode').is_visible():
                self.fail(variation + '/editor', f'expected visibility {enabled}')
            if enabled:
                modes = p.locator('#editMode option').evaluate_all('els=>els.map(e=>e.value)')
                record['editor'] = modes
                if ('B' in modes) == bool(scene.get('regression')):
                    self.fail(variation + '/editor', 'class options do not match model')
                # Exercise the different editing policies. Edits are undone in
                # the same scene so subsequent tests start from the same data.
                if visit['unit'] in ('01.04', '01.05', '02.02', '07.02', '08.03'):
                    panel = dict(id='editor', mode='interactive', checks=[])
                    record['panels'].append(panel)
                    for mode in modes:
                        if mode != 'move':
                            self.action(panel, mode, lambda: self.editing(mode))
        # A visible matrix, tree or bar chart without a direct handler is driven by
        # the scene's controls. Don't count merely seeing it as a tested gesture.
        for block in blocks:
            if not any(panel['id'] == block for panel in record['panels']):
                record['panels'].append(dict(id=block, mode='view', checks=[]))

    def timeline(self, visit):
        p = self.p
        slider = p.locator('#step')
        last = int(slider.get_attribute('max'))
        if not last:
            visit['timeline'] = 'static'
            return
        prior = int(slider.input_value())
        goal = 0 if prior == last else last
        graph = p.locator('#graphic')
        before = graph.evaluate(APPEARANCE)
        previous = graph.get_attribute('data-render-seq')
        slider.press('Home' if goal == 0 else 'End')
        current = self.wait_scene(previous)
        step = current['state']['t']
        assert step != prior and step == int(slider.input_value()), 'step did not change'
        assert graph.evaluate(APPEARANCE) != before, 'identical graph at different steps'
        visit['timeline'] = [prior, step]

    def compare_pin(self):
        """Check the pinned data in the shared viewport and restore the original."""
        p = self.p
        scene = self.latest.json()
        p.locator('#pin').click()
        p.locator('#dlgInput').fill('До изменения наклона')
        p.locator('#dlgOk').click()
        panels = p.locator('#pinCharts .pinCard svg')
        panels.nth(1).wait_for()
        assert panels.count() == 2
        left, right = (panels.nth(i).evaluate(APPEARANCE) for i in range(2))
        previous = p.locator('#graphic').get_attribute('data-render-seq')
        knob = p.locator('[data-key=slope]')
        knob.press('End' if knob.input_value() != knob.get_attribute('max') else 'Home')
        changed = self.wait_scene(previous)
        assert changed['state']['params']['slope'] != scene['state']['params']['slope']
        assert panels.last.evaluate(APPEARANCE) != right
        # Both views may rescale together. The original lines must coincide
        # exactly with the dashed overlay in the new shared coordinate system.
        original, overlay = panels.evaluate_all("""svgs=>svgs.map((svg,i)=>({
          bounds:svg.dataset.bounds,
          paths:[...svg.querySelectorAll('.layer-curves path'+(i?'[stroke-dasharray]':''))]
                 .map(path=>path.getAttribute('d'))
        }))""")
        assert original['paths'] and original == overlay, 'incompatible overlay geometry'
        previous = p.locator('#graphic').get_attribute('data-render-seq')
        p.locator('#recover').click()
        restored = self.wait_scene(previous)
        assert restored['state'] == scene['state'] and restored['metrics'] == scene['metrics']
        assert panels.first.evaluate(APPEARANCE) == left and panels.last.evaluate(APPEARANCE) == right
        return dict(panels=2, overlay=True, restored=True)

    def variants(self, key, visit, initial):
        field = ALTERNATIVES.get(key)
        if not field:
            return
        p = self.p
        control = p.locator(f'select[data-key="{field}"]')
        assert control.count() == 1, f'missing selector for {field}'
        for value in range(control.locator('option').count()):
            if value == initial['state']['params'][field]:
                continue
            previous = p.locator('#graphic').get_attribute('data-render-seq')
            p.locator('#reset').click()
            self.wait_scene(previous)
            if not control.is_visible():
                p.locator('#moreKnobs summary').click()
            previous = p.locator('#graphic').get_attribute('data-render-seq')
            control.select_option(str(value))
            scene = self.wait_scene(previous)
            assert scene['state']['params'][field] == value, 'mode did not change'
            self.inspect(visit, scene, f'{field}={value}')

    def visit(self, key, route):
        self.key = f'{route}/{key}'
        self.variant = 'reading'
        unit = UNITS[key]
        active = unit.get('interactive', True)
        visit = self.visits[self.key] = dict(route=route, unit=key, category=unit['route'],
                                             interactive=active, editable=model(key).editable,
                                             widgets=[], scenes=[])
        p = self.p
        self.latest = None
        p.goto(self.origin + '#' + self.key)
        p.wait_for_function("""([key,demo])=>
            document.querySelector('.intro h1')?.textContent.startsWith(key)
            && document.querySelector('#root').classList.contains('demo')===demo""",
                            arg=[key, route == 'demo'], timeout=60000)
        if not active:
            assert not p.locator('#graphic').count() and p.locator('#explanation table').count()
            return
        if route == 'demo':
            p.locator('#reveal').click()
        self.reading(key, visit)
        initial = self.latest.json()
        self.inspect(visit, initial)
        if key == '01.04':
            panel = dict(id='pins', mode='compare', checks=[])
            visit['scenes'][0]['panels'].append(panel)
            self.action(panel, 'compare', self.compare_pin)
        try:
            self.timeline(visit)
        except Exception as exc:
            self.fail('timeline', exc)
        self.variants(key, visit, initial)

    def alias(self, route):
        # A legacy bookmark should point at the same model, not add another
        # address to the count of independent lessons.
        self.key = f'{route}/X.09'
        self.p.goto(self.origin + '#' + self.key)
        self.p.wait_for_function("""route=>location.hash==='#'+route+'/05.07'
          && document.querySelector('.intro h1')?.textContent.startsWith('05.07')
          && document.querySelector('#graphic [data-slot="comparison"]')""",
                                 arg=route, timeout=60000)
        self.visits[f'{route}/05.07']['legacy'] = self.key

    def report(self, browser, version):
        widgets, actions, blocks, modes = Counter(), Counter(), Counter(), Counter()
        for v in self.visits.values():
            for node in v['widgets']:
                widgets[node['id'].split('/')[0]] += 1
                actions.update(a['action'] for a in node['checks'] if a['ok'])
            for scene in v['scenes']:
                blocks.update(scene['blocks'])
                for panel in scene['panels']:
                    modes[panel['mode']] += 1
                    actions.update(a['action'] for a in panel['checks'] if a['ok'])
        return dict(course=__version__, browser=browser, version=version,
                    totals=dict(visits=len(self.visits), scenes=sum(len(v['scenes']) for v in self.visits.values()),
                                timeline=sum(isinstance(v.get('timeline'), list) for v in self.visits.values()),
                                widgets=widgets, modes=modes,
                                blocks=blocks, actions=actions, errors=len(self.errors)),
                    errors=self.errors, visits=self.visits)


def check(browser, output, keys):
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        server = create_server(Path(home))
        server.service.store.profile(name='Проверка графиков')
        server.service.journal.configure('full')
        # Make lesson inputs deterministic and distinct from demonstration seed 0.
        store = server.service.store
        attempts = [store.attempt(key)['id'] for key in keys]
        # Set the generated seed itself so Reset and a later reload agree.
        with store.db() as db:
            db.executemany('UPDATE attempts SET seed=28 WHERE id=?', [(aid,) for aid in attempts])
        threading.Thread(target=server.serve_forever, daemon=True).start()
        engine = getattr(pw, browser).launch()
        try:
            page = engine.new_page(viewport=dict(width=1440, height=920), reduced_motion='reduce')
            page.set_default_timeout(15000)
            suite = Coverage(page, f'http://127.0.0.1:{server.server_port}/')
            for route in ('lesson', 'demo'):
                for i, key in enumerate(keys):
                    try:
                        suite.visit(key, route)
                    except Exception as exc:
                        suite.fail('visit', exc)
                    if i == len(keys)-1 and '05.07' in keys:
                        try:
                            suite.alias(route)
                        except Exception as exc:
                            suite.fail('redirect', exc)
                    if (i+1) % 10 == 0 or i == len(keys)-1:
                        print(browser, route, i+1, key, len(suite.errors), flush=True)
                        result = suite.report(browser, engine.version)
                        output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf8')
            print(result['totals'], flush=True)
            return not suite.errors
        finally:
            engine.close()
            server.shutdown()
            server.server_close()
            server.service.jobs.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', choices=['chromium', 'firefox'], default='chromium')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--units', nargs='+', choices=UNITS, help='Run a subset when diagnosing a gap')
    options = parser.parse_args()
    raise SystemExit(0 if check(options.browser, options.output, options.units or list(UNITS)) else 1)
