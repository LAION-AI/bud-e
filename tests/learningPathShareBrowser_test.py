"""Real public/classroom sharing, clipboard fallback and first-time consent.

Usage: python tests/learningPathShareBrowser_test.py https://school.bud-e.ai /schuhmann
Does not send chat messages, use provider credits, or change room settings.
"""
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

origin = sys.argv[1].rstrip('/')
room = sys.argv[2] if len(sys.argv) > 2 else '/schuhmann'
query = '?lernpfad=informatik/m2-rechnernetze/woher-kommen-webseiten'
copy_name = 'Link zu diesem Lernpfad kopieren'

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={'width': 1360, 'height': 1000})
    context.grant_permissions(['clipboard-read', 'clipboard-write'])
    context.add_init_script("if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}")
    errors, posts = [], []

    def observe(page):
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('request', lambda req: posts.append(req.url) if req.method == 'POST' else None)

    page = context.new_page()
    observe(page)
    for pathname in dict.fromkeys(['/', room]):
        page.goto(origin + pathname + query + '&temporary=do-not-share#old', wait_until='domcontentloaded')
        share = page.get_by_role('button', name=copy_name, exact=True)
        expect(share).to_be_visible(timeout=25000)
        page.get_by_role('button', name='Weiter', exact=True).click()
        share.click()
        expect(page.get_by_role('status')).to_contain_text('Link kopiert')
        copied = page.evaluate('navigator.clipboard.readText()')
        assert copied == origin + pathname + query, copied
        print('PASS clipboard retains context and strips unrelated query/hash:', pathname, flush=True)

    # Select a different path without changing the browser address: the link
    # must refer to the displayed lesson, not the older incoming query.
    page.get_by_title('Alle Lernpfade', exact=True).click()
    page.get_by_role('searchbox', name='Lernpfade suchen').fill('Was steckt in einem Stück Holz')
    page.locator('[data-learning-search-result="atommodell"]').click()
    page.get_by_role('button', name=copy_name, exact=True).click()
    expect(page.get_by_role('status')).to_contain_text('Link kopiert')
    room_link = page.evaluate('navigator.clipboard.readText()')
    assert room_link == origin + room + '?lernpfad=physik/elektrizitaetslehre/atommodell', room_link
    print('PASS copied link follows the selected lesson, not the old URL target', flush=True)

    # A new pupil browser must accept the terms but keep the room and target.
    pupil = browser.new_context(viewport={'width': 390, 'height': 844})
    fresh = pupil.new_page()
    observe(fresh)
    fresh.goto(room_link, wait_until='domcontentloaded')
    consent = fresh.locator('form[action="/api/agreement"]')
    expect(consent).to_be_visible(timeout=15000)
    expect(consent.locator('input[name="returnTo"]')).to_have_value(urlsplit(room_link).path + '?' + urlsplit(room_link).query)
    consent.locator('input[name="agree"]').check()
    consent.locator('button[type="submit"]').click()
    expect(fresh.get_by_role('button', name=copy_name, exact=True)).to_be_visible(timeout=25000)
    expect(fresh.get_by_role('heading', name='Immer weiter teilen?', exact=True)).to_be_visible()
    expect(fresh.get_by_text('Seite 1 von 5', exact=True)).to_have_count(1)
    expect(fresh.get_by_role('button', name='Zurück', exact=True)).to_be_disabled()
    assert urlsplit(fresh.url).path == room, fresh.url
    assert fresh.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    print('PASS fresh mobile pupil keeps the original page/room after consent', flush=True)

    # Clipboard permissions may be absent in school browsers. Manual copy must
    # offer precisely the same room-aware link instead of falling back to root.
    fresh.evaluate("Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:()=>Promise.reject(new Error('blocked for test'))}})")
    fresh.get_by_role('button', name=copy_name, exact=True).click()
    manual = fresh.get_by_role('textbox', name=copy_name, exact=True)
    expect(manual).to_have_value(room_link)
    print('PASS manual-copy fallback keeps the same context-aware URL', flush=True)

    # The native fallback is important on devices where hydration is delayed.
    if urlsplit(origin).scheme == 'https':
        no_js = browser.new_context(java_script_enabled=False)
        native = no_js.new_page()
        native.goto(room_link, wait_until='domcontentloaded')
        form = native.locator('form[action="/api/agreement"]')
        form.locator('input[name="agree"]').check()
        form.locator('button[type="submit"]').click()
        native.wait_for_url(room_link)
        assert any(c['name'] == '__Host-bude-agreement' for c in no_js.cookies())
        print('PASS no-JavaScript consent fallback returns to the exact page/room and lesson', flush=True)
        no_js.close()

    assert not errors, errors
    assert all(url.endswith('/api/agreement') for url in posts), posts
    pupil.close()
    context.close()
    browser.close()
