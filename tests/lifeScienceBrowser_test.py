"""Read-only acceptance for the complete biology/chemistry expansion.

Usage: python tests/lifeScienceBrowser_test.py http://127.0.0.1:8131 [limit]
No conversations, credentials, rooms or provider APIs are changed.
"""
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import sync_playwright, expect

origin = sys.argv[1].rstrip('/')
selection = sys.argv[2] if len(sys.argv) > 2 else None
limit = int(selection) if selection and selection.isdigit() else None
root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / 'docs/biologie-chemie-implementation.json').read_text())
targets = manifest['paths'][:limit]
if selection and not selection.isdigit():
    selected_ids = set(selection.split(','))
    targets = [target for target in targets if target['id'] in selected_ids]
    assert len(targets) == len(selected_ids), 'Unknown selected lesson ID'
output = Path('/tmp/life-science-browser') / re.sub(r'[^A-Za-z0-9.-]', '_', origin)
output.mkdir(parents=True, exist_ok=True)
agreement = "if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}"

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=['--no-sandbox'])
    context = browser.new_context(viewport={'width': 1440, 'height': 1000})
    context.add_init_script(agreement)
    context.add_init_script('window.print=()=>{}')
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    response = context.request.get(origin + '/api/learning-paths?reload=1', timeout=60000)
    assert response.ok, response.status
    report = response.json()
    assert not report['errors'] and not report['warnings'], report.get('errors')
    catalogue = {(s['key'], m['key'], path['key']): path
                 for s in report['subjects'] for m in s['modules'] for path in m['paths']}
    for subject, expected in [('biologie', 77), ('chemie', 63)]:
        assert sum(key[0] == subject for key in catalogue) == expected
    page.goto(origin, wait_until='domcontentloaded')
    page.get_by_role('button', name=re.compile('Lernpfade')).first.click()
    for label in ['Sekundarstufe 1', 'Sekundarstufe 2']:
        page.get_by_role('tab', name=label, exact=True).click()
        expect(page.get_by_role('button', name=re.compile('Biologie')).first).to_be_visible()
        expect(page.get_by_role('button', name=re.compile('Chemie')).first).to_be_visible()
    print('PASS both subjects visible in both secondary stages', flush=True)

    for count, target in enumerate(targets, 1):
        key = (target['subject'], target['module'], target['key'])
        path = catalogue[key]
        local_path = json.loads((root / target['file']).read_text())
        for field in ['title', 'summary', 'screens', 'exercises']:
            assert path[field] == local_path[field], (target['id'], 'stale catalogue', field)
        total = len(path['screens']) + 1
        assert 5 <= total <= 8, (target['id'], total)
        url = origin + '/?' + urlencode({'lernpfad': '/'.join(key)})
        page.goto(url, wait_until='domcontentloaded')
        for i, screen in enumerate(path['screens']):
            expect(page.get_by_text(f'Seite {i + 1} von {total}', exact=True)).to_be_visible(timeout=20000)
            expect(page.get_by_role('heading', name=screen['title']['de'], exact=True)).to_be_visible()
            for block in screen['blocks']:
                if block['kind'] in ['lead', 'callout']:
                    expect(page.get_by_text(block['text']['de'], exact=True).first).to_be_visible()
                if block['kind'] == 'table':
                    figure = page.locator('figure').filter(has=page.get_by_text(block['caption']['de'], exact=True)).last
                    expect(figure.locator('tbody tr')).to_have_count(len(block['rows']))
                if block['kind'] == 'diagram':
                    expect(page.locator('[data-learning-diagram="' + block['id'] + '"] img')).to_be_visible()
            page.get_by_role('button', name='Weiter', exact=True).click(force=True)
        expect(page.get_by_text(f'Seite {total} von {total}', exact=True)).to_be_visible()
        expect(page.get_by_role('heading', name='Überprüfe dich selbst', exact=True)).to_be_visible()
        expect(page.get_by_role('heading', name=path['exercises'][2]['title']['de'], exact=True)).to_be_visible()
        for activity in path['exercises'][1:]:
            expect(page.get_by_text(activity['text']['de'], exact=True)).to_be_visible()
        assert page.locator('input[type="text"]').count() >= 8, target['id']
        page.get_by_role('button', name='Zurück', exact=True).click(force=True)
        expect(page.get_by_text(f'Seite {total - 1} von {total}', exact=True)).to_be_visible()
        if count % 10 == 0 or count == len(targets):
            print(f'PASS {count}/{len(targets)} paths: deep link, all pages, memory table and exercises', flush=True)

    mobile = browser.new_context(viewport={'width': 390, 'height': 844})
    mobile.add_init_script(agreement)
    small = mobile.new_page()
    small.on('pageerror', lambda error: errors.append(str(error)))
    for ident in ['B1-Z03', 'C2-O01', 'C2-S03', 'NT-K01']:
        target = next(t for t in manifest['paths'] if t['id'] == ident)
        path = catalogue[(target['subject'], target['module'], target['key'])]
        link = '/'.join((target['subject'], target['module'], target['key']))
        small.goto(origin + '/?' + urlencode({'lernpfad': link}), wait_until='domcontentloaded')
        for i, screen in enumerate(path['screens']):
            expect(small.get_by_role('heading', name=screen['title']['de'], exact=True)).to_be_visible(timeout=20000)
            assert small.evaluate('document.documentElement.scrollWidth <= innerWidth'), (ident, i)
            if any(b['kind'] == 'table' for b in screen['blocks']):
                small.screenshot(path=str(output / f'{ident}-{i}-mobile.png'))
            small.get_by_role('button', name='Weiter', exact=True).click(force=True)
        # The compact mobile header deliberately hides the desktop counter.
        expect(small.get_by_text('Seite 6 von 6', exact=True)).to_have_count(1)
        expect(small.get_by_role('heading', name='Überprüfe dich selbst', exact=True)).to_be_visible()
    assert not errors, errors
    print('PASS mobile cells, organic classes, titration and NWT; no page overflow or JavaScript errors', flush=True)
    browser.close()
