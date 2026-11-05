"""Import a completed local checkpoint on the actual site; no paid calls allowed.
Verifies real-data warnings, original preview, and safe close without changing any room.
"""
import argparse
import json
import time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
p=argparse.ArgumentParser()
p.add_argument('--url',default='https://school.bud-e.ai/schuhmann')
p.add_argument('--checkpoint',required=True,type=Path)
p.add_argument('--output',required=True,type=Path)
p.add_argument('--download',action='store_true',help='Re-export completed results with model requests explicitly blocked')
p.add_argument('--wait-prepared',action='store_true',help='Wait for background preparation and assert downloads/preview do not render originals again')
p.add_argument('--backend',help='Proxy an HTTPS test origin to this local preview; fake only the fixture room availability')
p.add_argument('--fail-first',action='store_true',help='Block local PDF renderer until a failed download has been shown, then retry')
p.add_argument('--warm-during-review',action='store_true',help='First restore an unfinished checkpoint; prove originals are prepared before any final report exists')
args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True)
with sync_playwright() as pw:
    browser=pw.chromium.launch(headless=True)
    ctx=browser.new_context(viewport={'width':1360,'height':1100})
    ctx.add_init_script("try {localStorage.setItem('school-bud-e-agreement','true');localStorage.setItem('bud-e-agreement','true')} catch {}")
    ctx.add_init_script("window.__gradingOriginalRenders=0; const original=HTMLCanvasElement.prototype.toDataURL; HTMLCanvasElement.prototype.toDataURL=function(...args){if(args[0]==='image/jpeg')window.__gradingOriginalRenders++;return original.apply(this,args)}")
    forbidden=[]
    def block_paid(route):
        if route.request.method=='POST' and route.request.post_data_json.get('grading'):
            forbidden.append(route.request.url);route.abort()
        else:route.continue_()
    ctx.route('**/api/classroom*',block_paid)
    if args.backend:
        from urllib.parse import urlsplit
        parsed=urlsplit(args.url);origin=f'{parsed.scheme}://{parsed.netloc}'
        def proxy(route):
            req=route.request
            if '/api/classroom' in req.url:
                if req.method=='POST' and req.post_data_json.get('grading'):
                    forbidden.append(req.url);route.abort();return
                if 'action=public' in req.url:
                    route.fulfill(json={'exists':True,'active':True,'expiresAt':9999999999999,'enabled':{'chat':True}});return
                if 'action=grading-status' in req.url:
                    route.fulfill(status=403,json={'code':'auth_required','error':'teacher login required'});return
            route.fulfill(response=route.fetch(url=req.url.replace(origin,args.backend,1),timeout=60000))
        ctx.route(origin+'/**',proxy)
    asset='**/pdfjs/5.4.624/build/pdf.min.mjs*'
    if args.fail_first:ctx.route(asset,lambda route:route.abort())
    page=ctx.new_page();page.goto(args.url,wait_until='domcontentloaded')
    page.get_by_role('button',name='Korrekturvorschläge',exact=False).click()
    dialog=page.get_by_role('dialog',name='Agentische Korrekturvorschläge')
    expect(dialog.get_by_role('checkbox',name='Prüfpause einlegen',exact=False)).not_to_be_checked()
    if args.warm_during_review:
        unfinished=json.loads(args.checkpoint.read_text())
        unfinished['report']='';unfinished['work'].pop('cache',None)
        unfinished['lastAction']='mark';unfinished['automatic']=True
        unfinished['status']={'stage':'review','completed':len(unfinished['work']['pages']),'total':len(unfinished['work']['pages'])}
        dialog.get_by_label('Zwischenstand laden',exact=True).set_input_files({'name':'stand-vor-bewertung.json','mimeType':'application/json','buffer':json.dumps(unfinished).encode()})
        expected_images=sum(s['kind']!='text' for s in unfinished['work']['sources'])
        page.wait_for_function('(n)=>window.__gradingOriginalRenders===n',arg=expected_images,timeout=120000)
        expect(dialog.get_by_label('Prüfmappe herunterladen',exact=True)).not_to_be_visible()
        assert not forbidden
        page.once('dialog',lambda d:d.accept())
    started=time.monotonic()
    dialog.get_by_label('Zwischenstand laden',exact=True).set_input_files(args.checkpoint)
    warnings=dialog.get_by_label('Widersprüche zwischen Abschrift und Rückmeldung',exact=True)
    expect(dialog.get_by_label('Prüfmappe herunterladen',exact=True)).to_be_visible(timeout=30000)
    if args.fail_first:
        dialog.get_by_role('button',name='Feedback mit Originalen als PDF herunterladen',exact=True).click()
        expect(dialog.get_by_role('alert').filter(has_text='Deine Ergebnisse bleiben erhalten')).to_be_visible(timeout=30000)
        ctx.unroute(asset)
    if args.wait_prepared:
        expect(dialog.get_by_label('Download-Vorbereitung',exact=True)).to_have_text('PDF und Word sind zum Download vorbereitet.',timeout=240000)
    timing={'preparation_seconds':round(time.monotonic()-started,2)}
    renders_before=page.evaluate('window.__gradingOriginalRenders')
    if warnings.count():
        expect(warnings).to_be_visible()
        warnings.screenshot(path=args.output/'ui-pruefhinweise.png')
    mapping=dialog.get_by_label('Übersicht der Seitenzuordnung',exact=True)
    mapping.locator('summary').click()
    expect(mapping).to_contain_text('keine bestätigte Klassenliste')
    mapping.screenshot(path=args.output/'ui-seitenzuordnung.png')
    mapping.locator('summary').click()
    if args.download:
        for kind,ext in [('PDF','pdf'),('Word','docx')]:
            started=time.monotonic()
            with page.expect_download(timeout=240000) as download:
                dialog.get_by_role('button',name=f'Feedback mit Originalen als {kind} herunterladen',exact=True).click()
            download.value.save_as(args.output/f'Korrekturvorschlaege-mit-Originalen.{ext}')
            timing[f'{ext}_download_seconds']=round(time.monotonic()-started,2)
        dialog.locator('summary').filter(has_text='Weitere Downloads: nur Feedback').click()
        for kind,ext in [('PDF','pdf'),('Word','docx')]:
            with page.expect_download(timeout=240000) as download:
                dialog.get_by_role('button',name=f'Nur Feedback als {kind} herunterladen',exact=True).click()
            download.value.save_as(args.output/f'Nur-Feedback-ohne-Originale.{ext}')
        dialog.locator('summary').filter(has_text='Weitere Downloads: nur Feedback').click()
    dialog.locator('summary').filter(has_text='Abschrift prüfen').click()
    dialog.get_by_role('button',name='Originalseite 1 ansehen',exact=True).click()
    original=dialog.get_by_role('img',name='Originalseite 1 ·',exact=False)
    expect(original).to_be_visible(timeout=30000)
    if args.wait_prepared:
        assert page.evaluate('window.__gradingOriginalRenders')==renders_before,'PDF, Word or preview rendered an already prepared original again'
    timing['original_renders']=page.evaluate('window.__gradingOriginalRenders')
    (args.output/'download-timing.json').write_text(json.dumps(timing,indent=2))
    print(json.dumps(timing))
    original.screenshot(path=args.output/'ui-originalvorschau.png')
    messages=[]
    def stay(d):messages.append(d.message);d.dismiss()
    page.once('dialog',stay)
    dialog.get_by_role('button',name='Korrektur schließen',exact=True).click()
    expect(dialog).to_be_visible()
    assert messages and 'schließen' in messages[0].lower()
    page.once('dialog',lambda d:d.accept())
    dialog.get_by_role('button',name='Korrektur schließen',exact=True).click()
    expect(dialog).not_to_be_visible()
    assert not forbidden,'Completed import attempted a model request'
    print('PASS live default automatic, completed checkpoint, mapping and warning display, local original preview, close cancellation'+(', PDF/Word re-export' if args.download else '')+'; zero model calls')
    browser.close()
