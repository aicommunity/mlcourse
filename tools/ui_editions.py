"""Exercise retakes, recovery, old links and a prerequisite on a synthetic learner."""
import argparse
from pathlib import Path
import tempfile
import threading
from playwright.sync_api import sync_playwright
from mlcourse.server import create_server


def exercise(page, base, scale):
    def go(key):
        page.goto(base+'#lesson/'+key)
        opened(key)

    def opened(key):
        page.locator('.intro h1').filter(has_text=key).wait_for()
        page.locator('#contents').wait_for()
        page.evaluate('document.fonts.ready')

    page.goto(base+'#home')
    page.click('#changedLessons summary')
    page.click('#changedLessons a[href="#lesson/P.12"]')
    opened('P.12')
    page.click('#oldWork')
    page.wait_for_selector('#oldFiles pre')
    text = page.inner_text('#oldFiles')
    assert all(t in text for t in ['test-old','file-before','edit-before','form-before'])
    assert page.locator('#oldFiles img').count() == 0
    page.click('#closeDialog')
    page.click('[data-tab=tasks]')
    assert 'edit-before' not in page.input_value('#source')
    go('01.02')
    page.click('[data-tab=tasks]')
    page.click('#axisCheck summary')
    # Both viewports use the same student, so the second visit restores the draft.
    if scale == 1.5:
        assert page.is_checked('input[name=matrixAxis][value="01"]')
        assert page.is_checked('input[name=matrixReason][value="cancel"]')
    for axis, reason, response in [
            (None, None, 'Выберите ответ' if scale == 1.25 else 'Верно.'),
            ('10','equal','Проверьте оси'),
            ('01','equal','Оси верны'), ('01','cancel','Верно.')]:
        if axis:
            page.check(f'input[name=matrixAxis][value="{axis}"]')
            page.check(f'input[name=matrixReason][value="{reason}"]')
            assert not page.inner_text('#axisFeedback')
        page.click('#checkAxes')
        actual = page.inner_text('#axisFeedback')
        assert actual.startswith(response), (axis,reason,scale,actual)
    assert '1,5' in page.inner_text('#axisFeedback')
    assert 'нулю' in page.inner_text('#axisFeedback')
    page.click('#axisCheck summary')
    page.fill('#answer0','111')
    page.click('#matrixPrep')
    opened('00.03')
    page.click('#lessonReturn')
    opened('01.02')
    page.locator('#answer0').wait_for()
    assert page.input_value('#answer0')=='111'
    page.wait_for_function("""() => {
        const bounds=document.querySelector('#matrixPrep').getBoundingClientRect()
        return bounds.bottom>0 && bounds.top<innerHeight
    }""")
    page.click('#contents')
    for term in ('CART','X.09','усечение'):
        page.fill('#findLesson',term)
        links = page.locator('#found a[href="#lesson/05.07"]:visible')
        assert links.count() >= 1, term
    links.first.click()
    opened('05.07')
    page.click('#lessonReturn')
    opened('01.02')
    assert page.input_value('#answer0') == '111'
    page.goto(base+'#lesson/X.09')
    opened('05.07')
    assert page.url.endswith('#lesson/05.07') and 'перенесена' in page.inner_text('.note')
    page.go_back()
    opened('01.02')
    go('X.25')
    assert '1 из 19' in page.inner_text('.routeContext')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    assert page.evaluate('devicePixelRatio') == scale


def verify(engine):
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        server = create_server(Path(tmp))
        db = server.service.store
        db.profile(name='Test')
        server.service.journal.configure('full')
        a = db.attempt('P.12')
        db.update(a,phase=3)
        db.workfile(a).write_text('file-before',encoding='utf8')
        db.draft(a,dict(db.draft(a),draft={'editor':{'text':'edit-before<img>'},'note':'form-before'}))
        with db.db() as tx:
            tx.execute("UPDATE attempts SET revision='test-old' WHERE id=?",(a['id'],))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            br = getattr(pw,engine).launch()
            for scale in (1.25,1.5):
                page = br.new_page(viewport={'width':960,'height':720}, device_scale_factor=scale)
                errors=[]
                page.on('pageerror', lambda e: errors.append(str(e)))
                exercise(page,f'http://127.0.0.1:{server.server_port}/',scale)
                assert not errors,errors
                page.close()
                print(engine,br.version,'DPR',scale,'OK',flush=True)
            br.close()
            assert not any(row['unit']=='X.09' for row in db.report()['attempts'])
            assert sum(row['unit']=='05.07' for row in db.report()['attempts'])==1
        finally:
            server.shutdown()
            server.server_close()
            server.service.jobs.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser',default='chromium',choices=['chromium','firefox'])
    verify(parser.parse_args().browser)
