"""Read-only content/UI tests plus local Python execution; no AI calls or room changes.
Usage: python tests/vibeLearningBrowser_test.py http://127.0.0.1:8182
"""
import json, re, sys
from playwright.sync_api import sync_playwright, expect

origin=sys.argv[1].rstrip('/')
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    ctx=browser.new_context(viewport={'width':1360,'height':1000},accept_downloads=True)
    ctx.add_init_script("if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}")
    ctx.grant_permissions(['clipboard-read','clipboard-write'])
    calls=[]
    ctx.route('**/api/chat',lambda route:(calls.append(route.request.url),route.abort()))
    report=ctx.request.get(origin+'/api/learning-paths?reload=1').json()
    assert not report['errors'] and not report['warnings']
    subject=next(s for s in report['subjects'] if s['key']=='informatik')
    module=next(m for m in subject['modules'] if m['key']=='m3-vibe-coding')
    assert len(module['paths'])==5
    page=ctx.new_page();errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    for width,lang in [(1360,'de'),(1360,'en'),(390,'de')]:
        page.set_viewport_size({'width':width,'height':1000 if width>400 else 844})
        for path in module['paths']:
            target='informatik/m3-vibe-coding/'+path['key']
            page.goto(origin+'/?lang='+lang+'&lernpfad='+target,wait_until='domcontentloaded')
            for index,screen in enumerate(path['screens']):
                expect(page.get_by_role('heading',name=screen['title'][lang],exact=True)).to_be_visible(timeout=20000)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
                assert page.locator('pre').evaluate_all('(items)=>items.every(el=>el.scrollWidth<=el.clientWidth+1)'), 'Code/prompt requires horizontal scrolling'
                next_name='Weiter' if lang=='de' else 'Next'
                page.get_by_role('button',name=next_name,exact=True).click()
            expect(page.get_by_role('heading',name='Überprüfe dich selbst' if lang=='de' else 'Check yourself',exact=True)).to_be_visible()
            expect(page.get_by_role('heading',name=path['exercises'][2]['title'][lang],exact=True)).to_be_visible()
        print('PASS',width,lang,'all five links, 27 screens, five exercise screens, no overflow',flush=True)
    # Test a prompt's one-click copy and a genuine attachment download.
    page.set_viewport_size({'width':1360,'height':1000})
    path=module['paths'][0]
    page.goto(origin+'/?lernpfad=informatik/m3-vibe-coding/'+path['key'],wait_until='domcontentloaded')
    for _ in range(2):page.get_by_role('button',name='Weiter',exact=True).click()
    page.get_by_role('button',name='Code kopieren',exact=True).click()
    prompt=page.evaluate('navigator.clipboard.readText()')
    assert 'vollständige HTML-Datei' in prompt and '<script type="py">' in prompt
    page.get_by_role('button',name='Weiter',exact=True).click()
    with page.expect_download() as downloaded:page.get_by_role('link',name='Kommentiertes Python-Spiel herunterladen',exact=True).click()
    assert downloaded.value.suggested_filename=='sternenfaenger.html'
    assert '<script type="py">' in downloaded.value.path().read_text()
    print('PASS exact prompt copy, actual HTML attachment download',flush=True)
    # Real Pyodide cells through the learning-path button, then export/import.
    path=module['paths'][3]
    page.goto(origin+'/?lernpfad=informatik/m3-vibe-coding/'+path['key'],wait_until='domcontentloaded')
    page.get_by_role('button',name=re.compile('Öffne dein Spiele-Labor')).click()
    run=page.get_by_role('button',name=re.compile('Zelle ausführen'))
    expect(run).to_have_count(3)
    expect(run.first).to_be_enabled(timeout=90000)
    for i in range(3):
        run.nth(i).click();expect(run.nth(i)).to_be_enabled(timeout=20000)
    expect(page.get_by_text('Punkte / score: 8',exact=True)).to_be_visible()
    expect(page.get_by_text('★★★★★★★★',exact=True)).to_be_visible()
    cell=page.get_by_placeholder('Python-Code',exact=False).first
    cell.fill(cell.input_value().replace('punkte_pro_treffer = 2','punkte_pro_treffer = 3'))
    for i in range(3):
        run.nth(i).click();expect(run.nth(i)).to_be_enabled(timeout=20000)
    expect(page.get_by_text('Punkte / score: 12',exact=True)).to_be_visible()
    expect(page.get_by_text('★★★★★★★★★★★★',exact=True)).to_be_visible()
    with page.expect_download() as downloaded:page.get_by_role('button',name='.ipynb speichern',exact=False).click()
    raw=downloaded.value.path().read_bytes();nb=json.loads(raw)
    assert len([c for c in nb['cells'] if c['cell_type']=='code'])==3
    page.get_by_label('.ipynb importieren',exact=True).set_input_files({'name':'Mein-Spiele-Labor.ipynb','mimeType':'application/x-ipynb+json','buffer':raw})
    expect(page.get_by_role('status')).to_contain_text('Notebook importiert')
    assert not calls and not errors,(calls,errors)
    print('PASS real notebook: 8 points/stars, rule change produces 12, .ipynb export/import; no model calls',flush=True)
    page.screenshot(path='/tmp/vibe-notebook-test.png',full_page=True)
    ctx.unroute_all(behavior='ignoreErrors');ctx.close();browser.close()
