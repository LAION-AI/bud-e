"""Run the actual Python/PyScript teaching game, including a file:// double-click equivalent.
No LLM calls; loads the pinned public Python runtime from its official CDN.
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

target = sys.argv[1] if len(sys.argv)>1 else Path('static/vibe-coding/sternenfaenger.html').resolve().as_uri()
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width':1000,'height':900})
    page = context.new_page(); errors=[]
    page.on('pageerror',lambda error: errors.append(str(error)))
    page.goto(target,wait_until='domcontentloaded')
    star = page.get_by_role('button',name='Stern fangen',exact=True)
    expect(star).to_be_enabled(timeout=120000)
    for score in range(1,11):
        star.click()
        expect(page.locator('#punktestand')).to_have_text('Punkte: '+str(score))
    expect(star).to_be_disabled()
    expect(page.locator('#status')).to_contain_text('gewonnen')
    page.get_by_role('button',name='Neu starten',exact=True).click()
    expect(page.locator('#punktestand')).to_have_text('Punkte: 0')
    expect(star).to_be_enabled()
    star.focus(); page.keyboard.press('Space')
    expect(page.locator('#punktestand')).to_have_text('Punkte: 1')
    page.set_viewport_size({'width':390,'height':844})
    page.get_by_role('button',name='Neu starten',exact=True).click()
    for _ in range(3): star.click()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    position = star.bounding_box(); board=page.locator('#spielfeld').bounding_box()
    assert position['x']>=board['x'] and position['x']+position['width']<=board['x']+board['width']
    assert not errors,errors
    print('PASS actual Python game, ten hits/win/reset, keyboard, mobile boundaries and file opening:',target,flush=True)
    page.screenshot(path='/tmp/vibe-game-mobile.png',full_page=True)
    context.close();browser.close()
