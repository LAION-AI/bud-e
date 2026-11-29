"""UI regressions with synthetic provider replies: no paid calls or saved pupil data.
Usage: python tests/notebookAndLongChatBrowser_test.py http://127.0.0.1:8182
"""
import json, re, sys
from playwright.sync_api import sync_playwright, expect

backend = sys.argv[1].rstrip('/')
room = sys.argv[2] if len(sys.argv)>2 else 'schuhmann'
origin = 'https://notebook-chat.test'
long_text = 'Eine lange Geschichte mit Umlauten äöü und Zeilenumbrüchen.\n' * 1500
story = 'Lina und ein blauer Roboter retten eine Schildkröte am Strand.'
prepared = 'Lina und ein blauer Roboter retten eine Schildkröte am Strand, Aquarell.'
notebook = {'nbformat': 4, 'nbformat_minor': 5, 'metadata': {'kernelspec': {'language': 'python'}}, 'cells': [
    {'cell_type': 'markdown', 'source': ['# Mein Import\n', 'Grüße 👋']},
    {'cell_type': 'code', 'source': ['print("NICHT_AUTOMATISCH_STARTEN")\n'], 'execution_count': None, 'outputs': []}
]}
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for path in (['/'] if room == '-' else ['/', '/' + room]):
        context = browser.new_context(accept_downloads=True, viewport={'width':1360,'height':1000})
        context.grant_permissions(['clipboard-read','clipboard-write'],origin=origin)
        context.add_init_script("try{localStorage.setItem('school-bud-e-agreement','true');localStorage.setItem('bud-e-agreement','true')}catch(e){}")
        errors = []; calls = []; fail_next = [False]; missing_context = [False]
        def proxy(route):
            request = route.request
            if '/api/classroom?' in request.url and 'action=public' in request.url:
                route.fulfill(json={'exists':True,'active':True,'expiresAt':9999999999999,'enabled':{'chat':True,'image':True}}); return
            if request.url.endswith('/api/classroom') and request.method == 'POST':
                body = request.post_data_json; calls.append(body)
                if fail_next[0]:
                    fail_next[0] = False; route.fulfill(status=502,json={'error':'Test: Modell gerade nicht erreichbar'}); return
                if body.get('imagePrompt'):
                    assert any(story in m['content'] for m in body['messages'])
                    route.fulfill(json={'reply':'FEHLENDER_KONTEXT' if missing_context[0] else prepared}); return
                route.fulfill(json={'reply': story}); return
            if request.url.endswith('/api/classroom-media'):
                calls.append(request.post_data_json)
                # A canvas-made PNG below is a genuine decodable image.
                route.fulfill(json={'images':[png]}); return
            route.fulfill(response=route.fetch(url=request.url.replace(origin,backend,1),timeout=60000))
        context.route(origin+'/**', proxy)
        page = context.new_page(); page.on('pageerror',lambda e:errors.append(str(e)))
        page.goto(origin+path,wait_until='domcontentloaded')
        png = page.evaluate("()=>{const c=document.createElement('canvas');c.width=20;c.height=20;return c.toDataURL('image/png')}")
        page.get_by_role('button',name=re.compile('Python')).first.click()
        overlay = page.locator('div.fixed.inset-0:visible').last
        button = overlay.get_by_role('button',name='.ipynb importieren',exact=False)
        expect(button).to_be_visible(timeout=20000)
        button.click()
        upload = overlay.get_by_label('.ipynb importieren',exact=True)
        upload.set_input_files({'name':'Mein-Spiel.ipynb','mimeType':'application/x-ipynb+json','buffer':json.dumps(notebook).encode()})
        expect(overlay.get_by_role('status')).to_contain_text('Notebook importiert')
        assert page.evaluate("Object.keys(localStorage).filter(k=>k.startsWith('bude-notebook-')).map(k=>{try{return JSON.parse(localStorage[k])}catch{return null}}).some(n=>n?.name==='Mein-Spiel'&&n.cells.length===2&&n.cells[1].count===null&&n.cells[1].outputs.length===0)")
        with page.expect_download() as download: overlay.get_by_role('button',name='.ipynb speichern',exact=False).click()
        exported = json.loads(download.value.path().read_bytes())
        assert ''.join(exported['cells'][1]['source']) == ''.join(notebook['cells'][1]['source'])
        assert exported['cells'][1]['execution_count'] is None
        upload.set_input_files({'name':'kaputt.ipynb','mimeType':'application/json','buffer':b'{bad json'})
        expect(overlay.get_by_role('alert')).to_contain_text('bisheriges Notebook bleibt erhalten')
        assert page.evaluate("Object.keys(localStorage).some(k=>k.startsWith('bude-notebook-')&&localStorage[k].includes('NICHT_AUTOMATISCH_STARTEN'))")
        overlay.get_by_role('button',name='Schließen',exact=True).click()
        print('PASS',path,'notebook import, save roundtrip, no automatic execution, invalid-file recovery',flush=True)
        if path != '/':
            draft = page.locator('#classroom-question')
            assert draft.get_attribute('maxlength') is None
            page.evaluate('(text)=>navigator.clipboard.writeText(text)',long_text)
            draft.click(); draft.press('Control+V')
            expect(draft).to_have_value(long_text)
            page.get_by_role('button',name='Senden',exact=True).click()
            expect(page.get_by_text(story,exact=True)).to_be_visible()
            assert calls[-1]['messages'][-1]['content'] == long_text.strip()
            with page.expect_download() as download: page.get_by_role('button',name=re.compile('JSON exportieren')).click()
            archive = json.loads(download.value.path().read_bytes())
            assert archive['messages'][0]['content'] == long_text.strip()
            assert archive['messages'][0]['display'] == long_text.strip()
            fail_next[0] = True; draft.fill(long_text)
            page.get_by_role('button',name='Senden',exact=True).click()
            expect(page.get_by_text('Test: Modell gerade nicht erreichbar',exact=True)).to_be_visible()
            expect(draft).to_have_value(long_text)
            print('PASS long paste/send/archive and complete draft restoration after provider failure',flush=True)
            media = page.get_by_placeholder('Beschreibe ein Bild oder Lied',exact=False)
            media.fill('Generiere ein Bild zu der Geschichte')
            before = len(calls); page.get_by_role('button',name='Bild erzeugen',exact=True).click()
            expect(page.get_by_text(re.compile('Bildauftrag aus unserem Gespräch:'))).to_be_visible()
            assert len(calls) == before+2 and calls[-2]['imagePrompt'] is True
            assert calls[-1]['kind'] == 'image' and calls[-1]['text'] == prepared
            media.fill('Ein roter Fuchs im Schnee, Aquarell')
            before = len(calls); page.get_by_role('button',name='Bild erzeugen',exact=True).click()
            expect(page.get_by_role('button',name='Bild erzeugen',exact=True)).to_be_enabled()
            assert len(calls) == before+1 and calls[-1]['text'] == 'Ein roter Fuchs im Schnee, Aquarell'
            missing_context[0] = True; media.fill('Ein Bild dazu')
            before = len(calls); page.get_by_role('button',name='Bild erzeugen',exact=True).click()
            expect(page.get_by_text(re.compile('Die passende Geschichte oder Szene fehlt'))).to_be_visible()
            assert len(calls) == before+1 and calls[-1]['imagePrompt'] is True
            print('PASS contextual image uses two calls, direct prompt uses one, missing context stops image request',flush=True)
        assert not errors,errors
        page.set_viewport_size({'width':390,'height':844})
        page.get_by_role('button',name=re.compile('Python')).first.click()
        expect(page.get_by_role('button',name='.ipynb importieren',exact=False)).to_be_visible()
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
        print('PASS mobile import button and no page overflow',flush=True)
        context.unroute_all(behavior='ignoreErrors')
        context.close()
    browser.close()
