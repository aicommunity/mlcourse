"""Verify actual SVG scale, scrolling, focus and tooltip geometry on a temporary profile."""

import argparse
from pathlib import Path
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright

from mlcourse.server import create_server
from tools.ui_controls import Session


def settled(page):
    page.evaluate("""() => new Promise(resolve =>
        requestAnimationFrame(() => requestAnimationFrame(resolve)))""")


def geometry(container):
    return container.locator('svg').first.evaluate("""svg => {
        const transform=svg.getScreenCTM()
        const fonts=[...svg.querySelectorAll('text')].filter(el=>el.textContent.trim())
           .map(el=>parseFloat(getComputedStyle(el).fontSize)*Math.abs(el.getScreenCTM().a))
        return {scale:transform.a, font:Math.min(...fonts)}
    }""")


def check_pan(page, container, is_main, use_touch):
    """Traverse the whole plot without changing its editable parameters."""
    control = page.locator('#knobs' if is_main else '.mini.large input').first
    def current():
        return control.evaluate("""node=>[...(node.matches('input')?[node]:node.querySelectorAll('input,select'))]
                                  .map(el=>el.value)""")

    parameters = current()
    target = container.element_handle()
    page.wait_for_function('e=>e.tabIndex===0 && e.scrollWidth>e.clientWidth', arg=target)
    hints = container.locator('xpath=preceding-sibling::*[1]')
    left = hints.get_by_role('button', name='Прокрутить рисунок влево')
    right = hints.get_by_role('button', name='Прокрутить рисунок вправо')
    expect(left).to_be_visible()
    expect(right).to_be_visible()
    expect(left).to_have_attribute('aria-disabled', 'true')
    assert container.evaluate('e=>e.querySelector("svg").getBoundingClientRect().left >= e.getBoundingClientRect().left-1')
    container.press('ArrowRight')
    page.wait_for_function('e=>e.scrollLeft>0', arg=target)
    expect(left).to_have_attribute('aria-disabled', 'false')
    for _ in range(5):
        if right.get_attribute('aria-disabled') == 'true':
            break
        if use_touch:
            right.tap()
        else:
            right.press('Enter')
        settled(page)
    expect(right).to_have_attribute('aria-disabled', 'true')
    assert container.evaluate('e=>e.querySelector("svg").getBoundingClientRect().right <= e.getBoundingClientRect().right+1')
    if is_main:
        # The pointer and tooltip are in different coordinate systems after a pan.
        container.evaluate('e=>e.scrollIntoView({block:"center"})')
        box = container.bounding_box()
        page.mouse.move(box['x'] + box['width'] * .48, box['y'] + box['height'] * .46)
        tip = container.locator('.plot-tooltip')
        expect(tip).to_be_visible()
        assert tip.evaluate("""el=>{
            const b=el.getBoundingClientRect(), r=el.parentElement.getBoundingClientRect()
            return b.left>=r.left-1 && b.right<=r.right+1
        }""")
    for _ in range(5):
        if left.get_attribute('aria-disabled') == 'true':
            break
        left.press('Space')
        settled(page)
    expect(left).to_have_attribute('aria-disabled', 'true')
    assert parameters == current()


def check_resize(page):
    for width in (960, 670, 390, 320, 1366, 390):
        page.set_viewport_size(dict(width=width, height=800))
        settled(page)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        assert page.evaluate("""()=>[...document.querySelectorAll('.mini.large .picture,#graphic .plot-wrap')]
            .filter(e=>e.clientWidth).every(e=> (e.scrollWidth>e.clientWidth+3) ===
                !!e.previousElementSibling?.querySelector('.plotPan'))""")
    # Check for flicker even if the browser did not log a ResizeObserver error.
    assert page.evaluate("""async()=>{
        const snapshots=[]
        for(let i=0;i<8;i++){
            await new Promise(resolve=>requestAnimationFrame(resolve))
            snapshots.push([document.documentElement.scrollHeight,document.querySelectorAll('.plotPan').length].join())
        }
        return new Set(snapshots).size===1
    }""")


def verify(session, touch):
    page = session.p
    session.go('lesson/01.04', '01.04')
    expect(page.locator('.mini .expand')).to_have_count(0)
    for key, expand_selector, plot_selector in [
        ('01.07', '.mini .expand', '.mini:has(.expand) .picture'),
        ('01.01', '#zoom', '#graphic .plot-wrap[data-slot="main"]'),
    ]:
        page.set_viewport_size(dict(width=1366, height=768))
        session.go('lesson/'+key, key)
        expand = page.locator(expand_selector).first
        container = page.locator(plot_selector).first
        container.locator('svg').first.wait_for()
        for w, h in [(1366, 768), (1920, 1080), (390, 844)]:
            page.set_viewport_size(dict(width=w, height=h))
            settled(page)
            initial = geometry(container)
            expand.press('Enter')
            expect(expand).to_have_text('Вернуться к тексту')
            settled(page)
            enlarged = geometry(container)
            print(key, w, initial, '->', enlarged, flush=True)
            assert enlarged['scale'] > initial['scale'] * 1.15
            assert enlarged['font'] > initial['font'] * 1.15
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
            if w == 390:
                check_pan(page, container, key == '01.01', touch)
                check_resize(page)
            expand.press('Escape')
            expect(expand).to_have_text('Крупнее')
            expect(expand).to_be_focused()
        if key == '01.01':
            formula = page.locator('#formula .mathbox').first
            fontsize = 'e=>parseFloat(getComputedStyle(e.querySelector(".katex")).fontSize)'
            old = formula.evaluate(fontsize)
            formula.press('Enter')
            large = page.locator('#dialog .mathbox')
            expect(large).to_be_visible()
            assert large.evaluate(fontsize) > old
            page.keyboard.press('Escape')
            expect(large).not_to_be_visible()


def run(engine):
    with tempfile.TemporaryDirectory() as home, sync_playwright() as pw:
        server = create_server(Path(home))
        server.service.store.profile(name='Проверка масштаба')
        server.service.journal.configure('full')
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            browser = getattr(pw, engine).launch()
            print(engine, browser.version, flush=True)
            touch = engine == 'chromium'
            page = browser.new_page(has_touch=touch)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.add_init_script("""window.resizeErrors=[]
                window.addEventListener('error',e=>{
                    if(e.message?.includes('ResizeObserver'))window.resizeErrors.push(e.message)
                })""")
            verify(Session(page, f'http://127.0.0.1:{server.server_port}/'), touch)
            errors.extend(page.evaluate('window.resizeErrors'))
            assert not errors, errors
            browser.close()
        finally:
            server.shutdown()
            server.server_close()
            server.service.jobs.close()
    print(engine, 'OK', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--browser', choices=['chromium', 'firefox'], default='chromium')
    run(parser.parse_args().browser)
