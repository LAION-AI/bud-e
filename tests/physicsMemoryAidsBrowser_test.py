"""Read-only memory tables on desktop, phone and worksheet; no model calls."""
import re
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

origin = sys.argv[1].rstrip('/')
output = Path('/tmp/physics-memory-browser') / re.sub(r'[^A-Za-z0-9.-]', '_', origin)
output.mkdir(parents=True, exist_ok=True)
keys = {'energieformen-im-alltag', 'energie-umwandeln-und-erhalten', 'spannung',
        'reibung-und-bremsen', 'verdunsten-und-kuehlen'}
agreement = "if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}"
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=['--no-sandbox'])
    request = browser.new_context()
    report = request.request.get(origin + '/api/learning-paths?reload=1').json()
    assert not report['errors'] and not report['warnings'], report
    physics = next(s for s in report['subjects'] if s['key'] == 'physik')
    targets = [(m, path) for m in physics['modules'] for path in m['paths'] if path['key'] in keys]
    assert len(targets) == 5
    errors = []
    for width, height in [(1400, 1000), (390, 844)]:
        context = browser.new_context(viewport={'width': width, 'height': height})
        context.add_init_script(agreement)
        context.add_init_script('window.print=()=>{}')
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(str(error)))
        for module, path in targets:
            page.goto(origin + '/?lernpfad=physik/' + module['key'] + '/' + path['key'], wait_until='domcontentloaded')
            index = next(i for i, s in enumerate(path['screens']) if any(b['kind'] == 'table' for b in s['blocks']))
            for i in range(index + 1):
                expect(page.get_by_role('heading', name=path['screens'][i]['title']['de'], exact=True)).to_be_visible(timeout=20000)
                if i < index:
                    page.get_by_role('button', name='Weiter', exact=True).click()
            block = next(b for b in path['screens'][index]['blocks'] if b['kind'] == 'table')
            figure = page.locator('figure').filter(has=page.get_by_text(block['caption']['de'], exact=True)).last
            expect(figure).to_be_visible()
            expect(figure.locator('tbody tr')).to_have_count(len(block['rows']))
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            for row in block['rows']:
                assert row[0]['de'] in figure.inner_text()
            if path['key'] == 'energieformen-im-alltag':
                assert index == 0 and len(block['rows']) == 11
                assert figure.locator('div').first.evaluate('(el) => el.scrollWidth <= el.clientWidth + 1')
                figure.locator('tbody tr').last.scroll_into_view_if_needed()
                expect(figure.locator('tbody tr').last).to_be_visible()
                figure.screenshot(path=str(output / ('energy-' + str(width) + '.png')))
                if width == 1400:
                    # The header print control has a descriptive title.
                    with page.expect_popup() as popup:
                        page.get_by_role('button', name=re.compile('Öffnet eine druckbare Fassung')).first.click()
                    sheet = popup.value
                    sheet.wait_for_load_state()
                    expect(sheet.locator('table').first.locator('tbody tr')).to_have_count(11)
                    sheet.pdf(path=str(output / 'energy-worksheet.pdf'), format='A4', print_background=True)
                    sheet.close()
            print('PASS', width, path['key'], len(block['rows']), 'table rows', flush=True)
        context.close()
    assert not errors, errors
    browser.close()
