"""Read-only browser acceptance of all revised Sek-I physics paths.

Run: python tests/physicsSek1Browser_test.py http://127.0.0.1:8182
No API key, model calls, uploads or student data. Outputs screenshots/PDF to /tmp.
"""
import re
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

origin = sys.argv[1].rstrip('/')
smoke = '--smoke' in sys.argv
output = Path('/tmp/bude-physics-sek1-browser') / re.sub(r'[^A-Za-z0-9.-]', '_', origin)
output.mkdir(parents=True, exist_ok=True)
agreement = "if (window === window.top) { localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true'); }"
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=['--no-sandbox'])
    context = browser.new_context(viewport={'width': 1400, 'height': 1000})
    context.grant_permissions(['clipboard-read', 'clipboard-write'])
    context.add_init_script(agreement)
    context.add_init_script('window.print = () => {}')
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    report = context.request.get(origin + '/api/learning-paths?reload=1').json()
    assert not report['errors'] and not report['warnings'], report
    physics = next(s for s in report['subjects'] if s['key'] == 'physik')
    modules = [m for m in physics['modules'] if m.get('level') != 'sek2']
    targets = [(m, path) for m in modules for path in m['paths']]
    assert len(targets) >= (35 if smoke else 50), len(targets)
    electricity = next(m for m in modules if m['key'] == 'elektrizitaetslehre')
    assert electricity['paths'][0]['key'] == 'atommodell'
    page.goto(origin, wait_until='domcontentloaded')
    page.get_by_role('button', name=re.compile('Lernpfade')).first.click()
    page.get_by_role('tab', name='Sekundarstufe 1', exact=True).click()
    page.get_by_role('button', name=re.compile('Physik')).click()
    for module in modules:
        expect(page.get_by_role('heading', name=module['title']['de'], exact=True)).to_be_visible()
    print('PASS all Sek-I physics modules available without API key', flush=True)
    if smoke:
        targets = [(module, path) for module, path in targets if path['key'] in [
            'atommodell', 'strom-und-spannung-messen', 'reihe-und-parallel',
            'brechung-und-himmelsbilder', 'bewegung-und-tempo', 'kraftwerke-und-strommix',
            'energieformen-im-alltag', 'energie-umwandeln-und-erhalten',
            'luftdruck-im-alltag', 'impuls-und-schutz',
            'faire-versuche', 'diagramme-und-behauptungen', 'reibung-und-bremsen',
            'schwimmen-und-schweben', 'kreisbewegung-im-alltag',
        ]]
    diagrams = set()
    screens = 0
    printed = False
    for module, path in targets:
        url = origin + '/?lernpfad=physik/' + module['key'] + '/' + path['key']
        page.goto(url, wait_until='domcontentloaded')
        pages = len(path['screens']) + 1
        expect(page.get_by_text('Seite 1 von ' + str(pages), exact=True)).to_be_visible(timeout=20000)
        for index, screen in enumerate(path['screens']):
            expect(page.get_by_role('heading', name=screen['title']['de'], exact=True)).to_be_visible()
            for block in screen['blocks']:
                if block['kind'] != 'diagram':
                    continue
                diagram = page.locator('[data-learning-diagram="' + block['id'] + '"]')
                expect(diagram).to_be_visible()
                image = diagram.locator('img')
                image.scroll_into_view_if_needed()
                expect(image).to_have_attribute('src', re.compile('^data:image/svg'))
                image.evaluate('(img) => img.decode()')
                assert image.evaluate('(img) => img.naturalWidth > 0')
                assert block['caption']['de'] in diagram.inner_text()
                diagrams.add(block['id'])
            if index == 0:
                page.get_by_role('button', name='Link zu diesem Lernpfad kopieren', exact=True).click()
                expect(page.get_by_text('Link kopiert. Er öffnet diesen Lernpfad auf Seite 1.', exact=True)).to_be_visible()
            if path['key'] == 'atommodell' and index == 1:
                page.screenshot(path=str(output / 'atom-reader.png'), full_page=True)
            page.get_by_role('button', name='Weiter', exact=True).click()
            screens += 1
        expect(page.get_by_role('heading', name='Überprüfe dich selbst', exact=True)).to_be_visible()
        assert page.locator('input').count() >= 8
        if path['key'] == 'atommodell':
            with page.expect_popup() as popup:
                page.get_by_role('button', name=re.compile('Arbeitsblatt')).last.click()
            sheet = popup.value
            sheet.wait_for_load_state()
            assert sheet.locator('figure img').count() >= 1
            for image in sheet.locator('figure img').all():
                image.evaluate('(img) => img.decode()')
                assert image.evaluate('(img) => img.naturalWidth > 0')
            sheet.pdf(path=str(output / 'atom-worksheet.pdf'), format='A4', print_background=True)
            sheet.screenshot(path=str(output / 'atom-worksheet.png'), full_page=True)
            sheet.close()
            printed = True
        print('PASS', module['key'] + '/' + path['key'], flush=True)
    expected_diagrams = {block['id'] for _, path in targets for screen in path['screens']
                         for block in screen['blocks'] if block['kind'] == 'diagram'}
    assert diagrams == expected_diagrams, (diagrams, expected_diagrams)
    if not smoke:
        assert len(diagrams) >= 12, diagrams
    assert printed
    print('PASS', len(targets), 'paths,', screens, 'screens,', len(diagrams), 'diagram types, share links and worksheet PDF', flush=True)
    context.close()
    mobile = browser.new_context(viewport={'width': 390, 'height': 844})
    mobile.add_init_script(agreement)
    small = mobile.new_page()
    small.on('pageerror', lambda error: errors.append(str(error)))
    for module, path in targets:
        if path['key'] not in ['strom-und-spannung-messen', 'brechung-und-himmelsbilder',
                               'bewegung-und-tempo', 'energieformen-im-alltag',
                               'energie-umwandeln-und-erhalten', 'diagramme-und-behauptungen']:
            continue
        small.goto(origin + '/?lernpfad=physik/' + module['key'] + '/' + path['key'], wait_until='domcontentloaded')
        for screen in path['screens']:
            expect(small.get_by_role('heading', name=screen['title']['de'], exact=True)).to_be_visible(timeout=20000)
            assert small.evaluate('document.documentElement.scrollWidth <= innerWidth')
            for image in small.locator('[data-learning-diagram] img').all():
                image.scroll_into_view_if_needed()
                image.evaluate('(img) => img.decode()')
                assert image.evaluate('(img) => img.getBoundingClientRect().right <= innerWidth')
                small.screenshot(path=str(output / (path['key'] + '-phone.png')), full_page=True)
            small.get_by_role('button', name='Weiter', exact=True).click()
    assert not errors, errors
    print('PASS mobile diagram pages, no horizontal overflow or JavaScript errors', flush=True)
    browser.close()
