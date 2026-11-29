"""Real catalogue/UI search; no room writes, model calls or search mocks."""
import re
import sys
from playwright.sync_api import sync_playwright, expect

origin = sys.argv[1].rstrip('/')
entry = sys.argv[2] if len(sys.argv) > 2 else '/'
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1360, 'height': 1000})
    context.add_init_script("if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}")
    catalogue = context.request.get(origin + '/api/learning-paths?reload=1').json()
    levels = {path['key']: module.get('level', 'sek1') for subject in catalogue['subjects'] for module in subject['modules'] for path in module['paths']}
    page = context.new_page()
    errors, inference, dialogs = [], [], []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('dialog', lambda dialog: (dialogs.append(dialog.message), dialog.dismiss()))
    page.on('request', lambda req: inference.append(req.url) if req.method == 'POST' and re.search(r'/api/(chat|classroom-media|classroom)(?:\?|$)', req.url) else None)
    page.goto(origin + entry, wait_until='domcontentloaded')
    page.get_by_role('button', name=re.compile('Lernpfade')).first.click()
    search = page.get_by_role('searchbox', name='Lernpfade suchen')
    expect(search).to_be_visible(timeout=20000)
    tabs = page.get_by_role('tablist', name='Klassenstufe wählen')
    assert search.bounding_box()['y'] < tabs.bounding_box()['y']
    all_stages = page.get_by_role('checkbox', name='Alle Stufen durchsuchen')
    expect(all_stages).not_to_be_checked()
    results = page.locator('[data-learning-search-result]')

    search.fill('PUNKTE_PRO_TREFFER')
    target = page.locator('[data-learning-search-result="dein-ki-spiel-verstehen-und-gezielt-aendern"]')
    expect(target).to_be_visible(timeout=20000)
    target.focus()
    page.keyboard.press('Enter')
    expect(page.get_by_text('Seite 1 von 7', exact=True)).to_be_visible()
    page.get_by_title('Alle Lernpfade', exact=True).click()
    expect(search).to_have_value('PUNKTE_PRO_TREFFER')
    expect(target).to_be_visible()
    print('PASS full-text result, keyboard open at page 1 and return to preserved query', flush=True)

    search.fill('Zeitdilatation')
    page.wait_for_timeout(100)
    assert all(levels[value] == 'sek1' for value in results.evaluate_all('(els)=>els.map(e=>e.dataset.learningSearchResult)'))
    all_stages.check()
    expect(results.first).to_be_visible()
    assert any(levels[value] == 'sek2' for value in results.evaluate_all('(els)=>els.map(e=>e.dataset.learningSearchResult)'))
    tabs.get_by_role('tab', name='Sekundarstufe 2', exact=True).click()
    expect(all_stages).not_to_be_checked()
    assert all(levels[value] == 'sek2' for value in results.evaluate_all('(els)=>els.map(e=>e.dataset.learningSearchResult)'))
    print('PASS selected-stage filter, all-stage search and switching tabs', flush=True)

    search.fill('xyzkeinpassenderlernpfadxyz')
    expect(page.get_by_text(re.compile('Hier gibt es noch keinen Treffer'))).to_be_visible()
    expect(results).to_have_count(0)
    search.fill('<img src=x onerror=alert(123456)>')
    assert not dialogs
    search.press('Escape')
    expect(search).to_have_value('')
    expect(page.get_by_role('heading', name='Welches Fach möchtest du erkunden?')).to_be_visible()
    print('PASS empty results, inert special characters and Escape clears without closing', flush=True)

    page.set_viewport_size({'width': 390, 'height': 844})
    tabs.get_by_role('tab', name='Sekundarstufe 1', exact=True).click()
    search.fill('waerme')
    expect(results.first).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
    assert page.locator('main').last.evaluate('(el)=>el.scrollWidth<=el.clientWidth+1')
    page.screenshot(path='/tmp/learning-search-mobile.png', full_page=True)
    assert not errors, errors
    assert not inference, inference
    assert not dialogs, dialogs
    print('PASS umlaut-equivalent keyword, mobile layout and no model/search API calls', flush=True)
    page.get_by_role('button', name='Schließen', exact=True).click()
    language = page.get_by_role('combobox', name='Sprache wählen')
    # The public main page has a language switch; hosted rooms may not expose it.
    if language.count():
        language.select_option('/?lang=en')
        page.get_by_role('button', name=re.compile('Learning paths')).first.click()
        english = page.get_by_role('searchbox', name='Search learning paths')
        english.fill('notebook')
        expect(page.locator('[data-learning-search-result="jupyter-dein-python-experimentierheft"]')).to_be_visible()
        assert not errors and not inference and not dialogs
        print('PASS English search labels and English lesson contents', flush=True)
    context.close()
    browser.close()
