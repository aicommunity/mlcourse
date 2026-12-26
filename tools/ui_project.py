"""Rehearse the optional AI4I project on a disposable profile, without learner data."""
import argparse
import json
from pathlib import Path
from tools.student import visit


def project(page, origin, output=None):
    page.set_default_timeout(60000)
    page.goto(origin+'#cases/ai4i')
    page.click('#failureStudy summary')
    assert not page.is_visible('.caseQuiz')
    assert page.is_disabled('#studySave')
    assert '0 из 5' in page.inner_text('#studyCount')
    for width in (320,390,1366):
        page.set_viewport_size(dict(width=width,height=820))
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'),width

    def compare(kind, cutoff, price, count, changed=False):
        page.select_option('#estimator',kind)
        page.fill('#cutoff',str(cutoff))
        page.fill('#penalty',str(price))
        assert not page.is_visible('#caseResult .matrix')
        with page.expect_response('**/api/case',timeout=120000) as event:
            if changed:
                # Alter the price in the same tick, before the response is handled.
                page.evaluate("""() => {
                    document.querySelector('#estimate').click()
                    const el=document.querySelector('#penalty')
                    el.value=2
                    el.dispatchEvent(new Event('input',{bubbles:true}))
                }""")
            else:
                page.click('#estimate')
        result=event.value.json()
        page.wait_for_function("() => !document.querySelector('#estimate').disabled",timeout=120000)
        assert f'{count} из 5' in page.inner_text('#studyCount')
        if changed:
            assert not page.is_visible('#caseResult .matrix')
            assert 'прежними' in page.inner_text('#caseJob')
        else:
            assert page.is_visible('#caseResult .matrix')
        return result

    # Ignore unrelated trials. Repeating the same condition must not add progress.
    compare('const',.4,8,0)
    compare('const',.5,8,1,changed=True)
    records=[compare('const',.5,8,1)]
    page.select_option('#dataset','meter')
    assert not page.is_visible('#failureStudy') and page.is_visible('.caseQuiz')
    page.select_option('#dataset','ai4i')
    records.append(compare('forest',.5,8,2))
    records.append(compare('forest',.2,8,3))
    records.append(compare('forest',.2,1,4))
    assert page.is_disabled('#studySave')
    records.append(compare('forest',.5,1,5))

    with page.expect_download() as downloaded:
        page.click('#studySave')
    artifact=downloaded.value
    assert artifact.suggested_filename=='MLCourse-AI4I.md'
    report=artifact.path().read_text('utf8')
    assert 'Тестовый профиль' not in report and '@' not in report and 'runId' not in report
    data=[s.split('|')[1:-1] for s in report.splitlines() if s.startswith('| ')][2:]
    assert len(data)==5
    for i,(r,cols) in enumerate(zip(records,data)):
        (tn,fp),(fn,tp)=r['matrix']
        assert tn+fp+fn+tp==10000 and fn+tp==339
        assert (fp,fn)==[(0,339),(20,156),(205,62),(205,62),(20,156)][i]
        c=8 if i<3 else 1
        assert [int(v) for v in cols[2:6]]==[c,fp,fn,fp+c*fn]
        assert float(cols[1].replace(',','.'))==[.5,.5,.2,.2,.5][i]
        for got,want in zip(cols[6:],[(tp+tn)/10000,tp/339]):
            assert abs(float(got.replace(',','.'))-want)<1e-6
    if output:
        output.write_text(report,encoding='utf8')
    page.click('#failureStudy summary')
    assert page.is_visible('.caseQuiz')
    page.reload()
    page.click('#failureStudy summary')
    assert page.is_disabled('#studySave')
    assert '0 из 5' in page.inner_text('#studyCount')
    assert not page.is_disabled('#caseSave')
    # Hold a committed response while the learner leaves and reopens the data page.
    page.click('#failureStudy summary')
    page.fill('[data-case-q="q1"]','17')
    page.click('#failureStudy summary')
    assert not page.is_visible('.caseQuestion')
    assert page.is_visible('#studyDraft')
    page.click('#failureStudy summary')
    assert page.input_value('[data-case-q="q1"]')=='17'
    page.click('#caseDiscard')
    page.select_option('#estimator','const')
    page.evaluate("""() => {
        const fetch=window.fetch
        window.fetch=async (...args)=>{
            const response=await fetch.apply(window,args)
            if(args[0]==='/api/case'){
                window.fetch=fetch
                await new Promise(resolve=>{window.resumeComparison=resolve})
            }
            return response
        }
    }""")
    page.click('#estimate')
    page.wait_for_function('() => !!window.resumeComparison')
    page.goto(origin+'#home')
    page.wait_for_selector('.hero')
    page.goto(origin+'#cases/ai4i')
    page.select_option('#caseScope','session')
    assert page.is_disabled('#caseSave')
    page.evaluate('window.resumeComparison()')
    page.wait_for_selector('#caseSave:enabled',timeout=10000)
    assert not page.is_visible('#caseResult .matrix')
    with page.expect_download() as downloaded:
        page.click('#caseSave')
    runs=json.loads(downloaded.value.path().read_text('utf8'))['runs']
    assert len(runs)==1 and runs[0]['result']['runId']==runs[0]['id']
    print('AI4I OK: draft, away and back during comparison, session JSON', flush=True)
    print('AI4I OK: 5 conditions, stale result, repeat, switch, report, reload', flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser',choices=['chromium','firefox'],default='chromium')
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    with visit(args.browser) as (page,origin,store,errors):
        project(page,origin,args.output)
        assert not errors,errors
        assert not store.progress()
