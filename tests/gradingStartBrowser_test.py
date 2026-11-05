"""Regression: no pause-toggle workaround, visible clarification, resumable review.
Mocked provider only. Run with a preview URL or a live base URL and room slug.
"""
import json, re, sys
from playwright.sync_api import sync_playwright, expect

backend = sys.argv[1]
slug = sys.argv[2] if len(sys.argv) > 2 else 'testklasse'
origin = 'https://grading-start.test'
scenarios = ['auto_printed', 'manual_printed', 'auto_missing', 'manual_missing',
             'manual_excluded', 'switch_to_auto', 'restore_review', 'all_excluded']
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    for scenario in scenarios:
        manual = scenario.startswith('manual') or scenario in ['switch_to_auto', 'restore_review']
        missing = scenario.endswith('missing')
        excluded = scenario.endswith('excluded')
        ctx = browser.new_context(accept_downloads=True, viewport={'width':1100,'height':850})
        ctx.add_init_script("try{localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}catch{}")
        calls=[]; transcripts=[]; errors=[]
        def proxy(route):
            req=route.request
            if '/api/classroom' in req.url:
                if 'action=public' in req.url:
                    route.fulfill(json={'exists':True,'active':True,'expiresAt':9999999999999,'enabled':{'chat':True}});return
                if 'action=grading-status' in req.url:
                    route.fulfill(status=403,json={'code':'auth_required','error':'teacher login required'});return
                if req.method=='POST':
                    body=req.post_data_json; prompt=body['messages'][-1]['content'];calls.append(prompt)
                    if body.get('gradingFormat')=='transcript':
                        n=int(re.search(r'^--- Seite (\d+)',prompt,re.M)[1]);transcripts.append(n)
                        reply=json.dumps({'pages':[{'page':n,'student':f'Probe {n}','transcript':'Version A\nAufgabe 1: 1 Punkt. Antwort: 4.','tasks':['1'],'figures':[]}]})
                    elif prompt.startswith('GRUPPIERUNG'):
                        reply=json.dumps({'papers':[{'student':f'Probe {n}','pages':[n],'ignored':excluded and (n==4 or scenario=='all_excluded'),'note':'Testfremde Beilage' if excluded and (n==4 or scenario=='all_excluded') else 'Eigenständige Arbeit'} for n in range(1,5)]})
                    elif prompt.startswith('GEMEINSAMER'):
                        reply='Aufgabe 1: 4 ist richtig, 1 Punkt.\n<!-- BUDE_MASSSTAB_FERTIG -->'
                    else:
                        reply='### Aufgabe 1\nDu hast richtig geantwortet. 1 von 1 Punkt.\n<!-- BUDE_BEWERTUNG_FERTIG -->'
                    route.fulfill(json={'reply':reply,'vision':True});return
            route.fulfill(response=route.fetch(url=req.url.replace(origin,backend,1),timeout=60000))
        ctx.route(origin+'/**',proxy)
        page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
        def open_dialog():
            page.goto(origin+'/'+slug,wait_until='domcontentloaded')
            page.get_by_role('button',name='Korrekturvorschläge',exact=False).click()
            return page.get_by_role('dialog',name='Agentische Korrekturvorschläge')
        dialog=open_dialog()
        dialog.get_by_label('Arbeiten hochladen',exact=True).set_input_files([{'name':f'probe{n}.txt','mimeType':'text/plain','buffer':b'Aufgabe 1: 1 Punkt. Antwort 4.'} for n in range(1,5)])
        criteria=dialog.get_by_label('Erwartungshorizont / Korrekturkriterien',exact=True)
        if not missing:criteria.fill('Bitte freundlich korrigieren. Nutze die aufgedruckten Punktzahlen auf dem Test. Keine Note.')
        pause=dialog.get_by_role('checkbox',name='Prüfpause einlegen',exact=False)
        expect(pause).not_to_be_checked()
        if manual:pause.check()
        start=dialog.get_by_role('button',name='Abschrift und Zuordnung starten' if manual else 'Alle drei Stufen starten',exact=True)
        expect(start).to_be_enabled();start.click()
        form=dialog.get_by_role('region',name='Rückfrage beantworten',exact=True)
        mark=dialog.get_by_role('button',name='Korrekturvorschläge erstellen',exact=True)
        review=dialog.get_by_role('checkbox',name='Ich habe Abschrift und Seitenzuordnung geprüft.',exact=True)
        if manual:
            expect(review).to_be_visible(timeout=30000);expect(review).to_be_enabled()
            expect(mark).to_be_disabled()
            expect(dialog.get_by_label('Hinweis zum Start der Bewertung',exact=True)).to_contain_text('Bestätigungshäkchen')
            if scenario=='restore_review':
                before=len(calls)
                with page.expect_download() as download:dialog.get_by_role('button',name='Zwischenstand herunterladen',exact=True).click()
                saved=download.value.path().read_bytes()
                dialog.get_by_role('button',name='Korrektur schließen',exact=True).click();dialog=open_dialog()
                dialog.get_by_label('Zwischenstand laden',exact=True).set_input_files({'name':'stand.json','mimeType':'application/json','buffer':saved})
                expect(dialog.get_by_text('Zwischenstand geladen:',exact=False)).to_be_visible()
                assert len(calls)==before
            if scenario=='switch_to_auto':
                pause.uncheck();expect(review).not_to_be_visible();expect(mark).to_be_enabled();mark.click()
            else:
                review.check()
                if excluded:
                    expect(mark).to_be_disabled()
                    expect(dialog.get_by_label('Hinweis zum Start der Bewertung',exact=True)).to_contain_text('Beilagen')
                    dialog.get_by_role('button',name='Auswahl bestätigen: diese Seiten nicht bewerten',exact=True).click()
                expect(mark).to_be_enabled();mark.click()
        if missing:
            expect(form).to_be_visible(timeout=30000)
            expect(form.get_by_role('textbox',name='Deine Antwort auf die Rückfrage',exact=True)).to_be_focused()
            if not manual:assert not calls,'Missing rubric must not start paid calls before explicit answer'
            before_transcripts=len(transcripts)
            # Initial (pre-OCR) question can also be backed up and restored.
            if not manual:
                with page.expect_download() as download:form.get_by_role('button',name='Frage und Zwischenstand sichern',exact=True).click()
                saved=download.value.path().read_bytes()
                dialog.get_by_role('button',name='Korrektur schließen',exact=True).click();dialog=open_dialog()
                dialog.get_by_label('Zwischenstand laden',exact=True).set_input_files({'name':'frage.json','mimeType':'application/json','buffer':saved})
                expect(form).to_be_visible();assert not calls
            form.get_by_role('button',name='Antwort einsetzen: Punkte vom Aufgabenblatt',exact=True).click()
            expect(form.get_by_role('button',name='Antwort übernehmen und fortsetzen',exact=True)).to_be_enabled()
            form.get_by_role('button',name='Antwort übernehmen und fortsetzen',exact=True).click()
            if manual:assert before_transcripts==4
        if scenario=='all_excluded':
            expect(mark).to_be_visible(timeout=30000);expect(mark).to_be_disabled()
            expect(dialog.get_by_label('Hinweis zum Start der Bewertung',exact=True)).to_contain_text('Alle Seiten')
            assert not any(c.startswith(('BEWERTUNG','QUALITAETSPRUEFUNG')) for c in calls)
        else:
            expect(dialog.get_by_role('heading',name=re.compile('Korrekturvorschläge fertig'))).to_be_visible(timeout=60000)
            with page.expect_download() as download:dialog.get_by_role('button',name='Zwischenstand herunterladen',exact=True).click()
            result=json.loads(download.value.path().read_bytes())
            assert len(result['work']['cache']['checked'])==(3 if excluded else 4)
        assert sorted(transcripts)==[1,2,3,4], 'Resume must not repeat completed OCR'
        assert not errors,errors
        print('PASS',backend,scenario,flush=True)
        ctx.unroute_all(behavior='ignoreErrors');ctx.close()
    browser.close()
