"""Visible teacher reply, checkpoint portability, one-click resume; synthetic model only."""
import json, re, sys
from playwright.sync_api import sync_playwright, expect
backend=sys.argv[1];origin='https://clarification.test';slug=sys.argv[2] if len(sys.argv)>2 else 'testklasse'
question='Bei Aufgabe 2 („Beschleunigte Erträge“) stehen gedruckt 3 Punkte, dein Auftrag gibt 2 Punkte vor. Soll Aufgabe 2 mit 2 oder 3 Punkten bewertet werden?'
answer='Aufgabe 2 bitte mit 3 Punkten bewerten, die anderen Erklärungsaufgaben weiterhin mit 2 Punkten.'
with sync_playwright() as p:
  browser=p.chromium.launch(headless=True)
  for manual in [False,True]:
    ctx=browser.new_context(accept_downloads=True,viewport={'width':1100,'height':850})
    ctx.add_init_script("try{localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}catch{}")
    calls=[];transcripts=[];errors=[]
    def proxy(route):
      req=route.request
      if '/api/classroom' in req.url:
        if 'action=public' in req.url:route.fulfill(json={'exists':True,'active':True,'expiresAt':9999999999999,'enabled':{'chat':True}});return
        if 'action=grading-status' in req.url:route.fulfill(status=403,json={'code':'auth_required','error':'teacher login required'});return
        if req.method=='POST':
          body=req.post_data_json;prompt=body['messages'][-1]['content'];calls.append(prompt)
          if body.get('gradingFormat')=='transcript':
            n=int(re.search(r'^--- Seite (\d+)',prompt,re.M)[1]);transcripts.append(n)
            reply=json.dumps({'pages':[{'page':n,'student':f'Probe {n}','transcript':f'Version A\nAufgabe 2: Beschleunigte Erträge. 3 Punkte. Antwort 4.','figures':[],'tasks':['2']}]})
          elif prompt.startswith('GRUPPIERUNG'):
            reply=json.dumps({'papers':[{'student':f'Probe {n}','pages':[n],'note':'Version A','ignored':False} for n in range(1,5)]})
          elif 'VERBINDLICHE KLÄRUNG DURCH DIE LEHRKRAFT' not in prompt:
            reply=json.dumps({'type':'grading_clarification','questions':[question]})
          elif prompt.startswith('GEMEINSAMER'):
            assert question in prompt and answer in prompt
            reply='Aufgabe 2: 4, 3 Punkte.\n<!-- BUDE_MASSSTAB_FERTIG -->'
          else:
            assert question in prompt and answer in prompt
            reply='Aufgabe 2: Du hast richtig gerechnet. 3 von 3 Punkten.\n<!-- BUDE_BEWERTUNG_FERTIG -->'
          route.fulfill(json={'reply':reply,'vision':True});return
      route.fulfill(response=route.fetch(url=req.url.replace(origin,backend,1),timeout=60000))
    ctx.route(origin+'/**',proxy)
    page=ctx.new_page();page.on('pageerror',lambda e:errors.append(str(e)));page.on('dialog',lambda d:d.accept())
    def open_dialog():
      page.goto(origin+'/'+slug,wait_until='domcontentloaded');page.get_by_role('button',name='Korrekturvorschläge',exact=False).click()
      return page.get_by_role('dialog',name='Agentische Korrekturvorschläge')
    dialog=open_dialog()
    dialog.get_by_label('Arbeiten hochladen',exact=True).set_input_files([{'name':f'probe{n}.txt','mimeType':'text/plain','buffer':b'fixture'} for n in range(1,5)])
    dialog.get_by_label('Erwartungshorizont / Korrekturkriterien',exact=True).fill('Erklärungsaufgaben 2 Punkte, richtige Antwort volle Punkte, sonst 0. Keine Teilpunkte. Keine Note.')
    if manual:dialog.get_by_role('checkbox',name='Prüfpause einlegen',exact=False).check()
    dialog.get_by_role('button',name='Abschrift und Zuordnung starten' if manual else 'Alle drei Stufen starten',exact=True).click()
    if manual:
      dialog.get_by_role('checkbox',name='Ich habe Abschrift und Seitenzuordnung geprüft.',exact=True).check(timeout=30000)
      dialog.get_by_role('button',name='Korrekturvorschläge erstellen',exact=True).click()
    form=dialog.get_by_role('region',name='Rückfrage beantworten',exact=True)
    expect(form).to_be_visible(timeout=30000);expect(form).to_contain_text(question)
    field=form.get_by_role('textbox',name='Deine Antwort auf die Rückfrage',exact=True)
    expect(field).to_be_focused()
    expect(dialog.get_by_text('Wartet auf dich',exact=True)).to_be_visible()
    submit=form.get_by_role('button',name='Antwort übernehmen und fortsetzen',exact=True)
    expect(submit).to_be_disabled();field.fill('   ');expect(submit).to_be_disabled()
    field.fill(answer)
    before=len(calls)
    with page.expect_download() as download:form.get_by_role('button',name='Frage und Zwischenstand sichern',exact=True).click()
    saved=download.value.path().read_bytes();checkpoint=json.loads(saved)
    assert checkpoint['clarification']=={'question':question,'answer':answer}
    assert len(calls)==before and len(transcripts)==4
    dialog.get_by_role('button',name='Korrektur schließen',exact=True).click()
    dialog=open_dialog()
    dialog.get_by_label('Zwischenstand laden',exact=True).set_input_files({'name':'rueckfrage.json','mimeType':'application/json','buffer':saved})
    form=dialog.get_by_role('region',name='Rückfrage beantworten',exact=True)
    field=form.get_by_role('textbox',name='Deine Antwort auf die Rückfrage',exact=True)
    expect(form).to_contain_text(question);expect(field).to_have_value(answer);expect(field).to_be_focused()
    assert len(calls)==before,'Import must not buy a call'
    page.set_viewport_size({'width':390,'height':844})
    dialog.get_by_role('button',name='Zur Rückfrage',exact=True).click();expect(field).to_be_focused()
    expect(field).to_be_in_viewport(ratio=0.5)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.screenshot(path='/tmp/grading-clarification-'+('manual' if manual else 'automatic')+'.png')
    submit=form.get_by_role('button',name='Antwort übernehmen und fortsetzen',exact=True)
    if manual:
      expect(submit).to_be_disabled()
      form.get_by_role('button',name='Zur Seitenprüfung',exact=True).click()
      dialog.get_by_role('checkbox',name='Ich habe Abschrift und Seitenzuordnung geprüft.',exact=True).check()
    expect(submit).to_be_enabled();submit.click()
    expect(dialog.get_by_role('heading',name=re.compile('Korrekturvorschläge fertig'))).to_be_visible(timeout=60000)
    assert len(transcripts)==4,'Reply must not restart OCR'
    expect(form).not_to_be_visible()
    with page.expect_download() as download:dialog.get_by_role('button',name='Zwischenstand herunterladen',exact=True).click()
    finished=json.loads(download.value.path().read_bytes())
    assert finished.get('clarification') is None
    assert question in finished['criteria'] and answer in finished['criteria']
    assert len(finished['work']['cache']['checked'])==4
    assert not errors,errors
    print('PASS',backend,'manual' if manual else 'automatic','question at 60%, answer focus, empty-answer guard, backup/import draft preserved, no paid import, scoped answer on all calls, manual review retained, resume without OCR, mobile',flush=True)
    ctx.unroute_all(behavior='ignoreErrors');ctx.close()
  browser.close()
