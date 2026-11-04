"""Synthetic end-to-end downloads and manual/automatic exclusion; no paid calls."""
import json, re, sys
from playwright.sync_api import sync_playwright, expect

backend = sys.argv[1]
slug = sys.argv[2] if len(sys.argv) > 2 else 'testklasse'
origin = 'https://code-selection.test'
html = '<!doctype html>\n<html><body><h1>Grüße 👋</h1><script>window.CODE_EXECUTED=true</script></body></html>'
python = 'print("Grüße 👋")'
reply = f'```html\n{html}\n```\n\n```python\n{python}\n```\n\n```java\npublic class Hello {{}}\n```\n\n```unknown\nplain text\n```\n\n```html\n<unfinished>'
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for manual in [False, True]:
        context = browser.new_context(accept_downloads=True, viewport={'width':1360,'height':1000})
        context.add_init_script("localStorage.setItem('school-bud-e-agreement','true');localStorage.setItem('bud-e-agreement','true')")
        calls=[];errors=[]
        def proxy(route):
            request=route.request
            if '/api/classroom' in request.url:
                if 'action=public' in request.url:
                    route.fulfill(json={'exists':True,'active':True,'expiresAt':9999999999999,'enabled':{'chat':True}});return
                if 'action=grading-status' in request.url:
                    route.fulfill(status=403,json={'code':'auth_required','error':'teacher login required'});return
                if request.method=='POST':
                    body=request.post_data_json
                    if not body.get('grading'):
                        route.fulfill(json={'reply':reply});return
                    prompt=body['messages'][-1]['content'];calls.append(prompt)
                    if body.get('gradingFormat')=='transcript':
                        n=int(re.search(r'^--- Seite (\d+)',prompt,re.M)[1])
                        result=json.dumps({'pages':[{'page':n,'student':'Probe' if n==1 else '', 'transcript':'Version A\nAufgabe 1: 2 + 2 = 4' if n==1 else 'Unterrichtslesetext über Variablen, keine Testaufgaben', 'tasks':['1'] if n==1 else [],'figures':[]}]})
                    elif prompt.startswith('GRUPPIERUNG ALLER SEITEN'):
                        assert 'scheinbar sinnlose Schülerantworten' in prompt
                        result=json.dumps({'papers':[{'student':'Probe','pages':[1],'ignored':False,'note':'Test'}, {'student':'Unterrichtsblatt','pages':[2],'ignored':True,'note':'Lesetext ohne Testaufgaben; eindeutig fremde Beilage.'}]})
                    elif prompt.startswith('GEMEINSAMER') or 'BUDE_MASSSTAB_FERTIG' in prompt:
                        result='Aufgabe 1: 4, maximal 1 Punkt.\n<!-- BUDE_MASSSTAB_FERTIG -->'
                    else:
                        assert 'Bewertung Unterrichtsblatt' not in prompt
                        result='Name: Probe\n\nAufgabe 1: Du hast richtig gerechnet. 1 von 1 Punkten.\nGesamt: 1 von 1 Punkten.\n<!-- BUDE_BEWERTUNG_FERTIG -->'
                    route.fulfill(json={'reply':result,'vision':True});return
            route.fulfill(response=route.fetch(url=request.url.replace(origin,backend,1),timeout=60000))
        context.route(origin+'/**',proxy)
        page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('dialog',lambda d:d.accept())
        page.goto(origin+'/'+slug,wait_until='domcontentloaded')
        # Download real bytes from shared chat renderer; HTML remains inert in chat.
        page.get_by_placeholder('Schreib deine Frage',exact=False).fill('Code bitte')
        page.get_by_role('button',name='Senden',exact=True).click()
        expect(page.get_by_role('button',name='Code als .py herunterladen',exact=True)).to_be_visible()
        assert not page.evaluate('window.CODE_EXECUTED || false')
        for ext, expected in [('html',html),('py',python),('java','public class Hello {}'),('txt','plain text')]:
            button=page.get_by_role('button',name=f'Code als .{ext} herunterladen',exact=True).first
            with page.expect_download() as download:button.click()
            assert download.value.path().read_text()==expected
            assert download.value.suggested_filename.endswith('.'+ext)
            if ext=='java':assert download.value.suggested_filename=='Hello.java'
        expect(page.get_by_role('button',name='Code als .html herunterladen',exact=True).last).to_be_disabled()
        page.get_by_role('button',name='Korrekturvorschläge',exact=False).click()
        dialog=page.get_by_role('dialog',name='Agentische Korrekturvorschläge')
        dialog.get_by_label('Arbeiten hochladen',exact=True).set_input_files([{'name':f'probe{n}.txt','mimeType':'text/plain','buffer':b'fixture'} for n in [1,2]])
        dialog.get_by_label('Erwartungshorizont / Korrekturkriterien',exact=True).fill('Aufgabe 1: 4 ist richtig, 1 Punkt, sonst 0. Keine Teilpunkte. Keine Note.')
        if manual:dialog.get_by_role('checkbox',name='Prüfpause einlegen',exact=False).check()
        dialog.get_by_role('button',name='Abschrift und Zuordnung starten' if manual else 'Alle drei Stufen starten',exact=True).click()
        if manual:
            question=dialog.get_by_role('region',name='Rückfrage zur Seitenauswahl',exact=True)
            expect(question).to_be_visible(timeout=30000)
            expect(question).to_contain_text('Gehören diese Seiten wirklich zur Arbeit?')
            assert not any(x.startswith('GEMEINSAMER') for x in calls)
            dialog.get_by_role('checkbox',name='Ich habe Abschrift und Seitenzuordnung geprüft.',exact=True).check()
            mark=dialog.get_by_role('button',name='Korrekturvorschläge erstellen',exact=True)
            expect(mark).to_be_disabled()
            question.get_by_role('button',name='Auswahl bestätigen: diese Seiten nicht bewerten',exact=True).click()
            expect(mark).to_be_enabled();mark.click()
        expect(dialog.get_by_role('heading',name=re.compile('Korrekturvorschläge fertig'))).to_be_visible(timeout=60000)
        with page.expect_download() as download:dialog.get_by_role('button',name='Zwischenstand herunterladen',exact=True).click()
        checkpoint=json.loads(download.value.path().read_bytes())
        assert len(checkpoint['work']['cache']['reports'])==1
        assert checkpoint['work']['papers'][1]['ignored']
        assert len(checkpoint['work']['sources'])==2
        page.set_viewport_size({'width':390,'height':844})
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
        assert not errors,errors
        print('PASS',backend,'manual' if manual else 'automatic','HTML/Python/Java/text downloads exact, HTML inert, partial download blocked, irrelevant page retained but ungraded, approval enforced; zero paid calls',flush=True)
        context.unroute_all(behavior='ignoreErrors');context.close()
    browser.close()
