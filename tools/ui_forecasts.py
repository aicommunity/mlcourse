"""Exercise all prediction cards from fresh, repeated and manually edited states."""
from pathlib import Path
import json
import math
import platform
import re
import sys
import subprocess
from datetime import datetime
from tools.reading import visit
from tools.forecast_reference import (
    DIRECTIONS, SECOND, check_example, explanation_index, references,
)
from mlcourse.experiments import POE


def answer(page, ref):
    """Choose independently reviewed answers and verify what the learner sees."""
    key = ref['lesson']
    card = page.locator('#poeCard')
    assert ref['question'] in card.inner_text(), key
    label = DIRECTIONS[ref['trend']]
    if key in SECOND:
        page.select_option('#secondPrediction', label=DIRECTIONS[SECOND[key][3]])
    card.get_by_role('button', name=label, exact=True).click()
    observed = page.locator('#judgement > p').first.inner_text()
    prefix = f"Прогноз совпал. {ref['metric']} · {label}: было "
    assert observed.startswith(prefix), (key, observed)
    numbers = re.match(r'([-+0-9,e]+), стало ([-+0-9,e]+)', observed[len(prefix):])
    assert numbers, (key, observed)
    for text, field in zip(numbers.groups(), ('before', 'after')):
        # Six significant figures in plots.js, with a decimal comma.
        value = float(text.replace(',', '.'))
        assert math.isclose(value, float(ref[field]), rel_tol=6e-6, abs_tol=1e-8), (key, observed)
    if key in SECOND:
        name, first, last, _ = SECOND[key]
        assert f'{name} · {first} → {last} ✓' in observed, (key, observed)
    options = page.locator('#judgement button[data-explain]')
    options.nth(explanation_index(ref, options.all_inner_texts())).click()
    outcome = page.inner_text('#explainOutcome')
    assert 'Верное объяснение' in outcome and ref['feedback'] in outcome, (key, outcome)


def hold_scene(page):
    """Deliver one real response after the forecast, even if its fetch was aborted."""
    page.evaluate("""() => {
        const request=window.fetch
        window.fetch=async (...args)=>{
            if(!String(args[0]).endsWith('/api/scene'))return request(...args)
            window.fetch=request
            const response=await request(...args)
            const body=await response.text()
            await new Promise(resolve=>window.releaseScene=resolve)
            return new Response(body,{status:response.status,headers:response.headers})
        }
    }""")


def verify():
    expected = references()
    assert expected.keys() == POE.keys()
    dest=Path("artifacts")/datetime.now().strftime("predictions-%Y%m%d-%H%M%S")
    dest.mkdir(parents=True)
    with visit() as (page,go):
        errors=[]
        page.on("pageerror",lambda e:errors.append(str(e)))
        # A cold run includes model fitting and may share a CPU with the package checks.
        # Wait on the completed frame and response, never on a presumed redraw delay.
        page.set_default_timeout(60000)
        # A source archive has no .git directory and may be unpacked inside
        # another repository. Never attribute its results to the parent repo.
        root = Path(__file__).resolve().parents[1]
        commit = (subprocess.check_output(["git","rev-parse","HEAD"],cwd=root,text=True).strip()
                  if (root/".git").exists() else None)
        evidence=dict(commit=commit,
                      os=platform.platform(),browser=page.context.browser.version,
                      viewport=page.viewport_size,mode="checkout" if commit else "archive",theme="default",seed=0,lessons={})
        for key,spec in POE.items():
            go(key)
            rows=evidence['lessons'][key]=[]
            for trial in range(3):
                delayed=key=='11.02' and trial==2
                if trial==2:
                    knob=page.locator('#knobs input[type=range]:visible,#knobs select:visible').first
                    if delayed:
                        assert knob.count(),key
                        hold_scene(page)
                    if knob.count():
                        previous=page.get_attribute('#graphic','data-render-seq')
                        knob.evaluate("""e=>{if(e.tagName==='SELECT'){e.selectedIndex=(e.selectedIndex+1)%e.options.length}
                        else e.value=e.value===e.max?e.min:e.max
                        e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))}""")
                        if delayed:
                            page.wait_for_function("()=>typeof window.releaseScene==='function'",timeout=60000)
                        else:
                            page.wait_for_function("prev=>document.querySelector('#graphic').dataset.renderSeq!==prev",
                                                   arg=previous,timeout=60000)
                with page.expect_response('**/api/forecast') as request:
                    page.click('#predict')
                result=request.value.json()
                a,b=(result[x] for x in ('before','after'))
                m=spec['metric']
                check_example(expected[key],spec,result)
                if delayed:
                    page.wait_for_selector('#poeCard')
                    seq=page.get_attribute('#graphic','data-render-seq')
                    page.evaluate("""()=>{window.releaseScene();delete window.releaseScene
                        return new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))) }""")
                    assert page.get_attribute('#graphic','data-render-seq')==seq,'Stale redraw replaced forecast'
                answer(page,expected[key])
                row=[a['state'],b['state'],a['metrics'][m],b['metrics'][m],page.inner_text('#poeCard')]
                if rows:assert rows[0]==row,key
                rows.append(row)
            (dest/'checks.json').write_text(json.dumps(evidence,ensure_ascii=False),encoding='utf8')
            print(key,rows[0][2:4],flush=True)
        assert not errors,errors


if __name__=='__main__':verify()
