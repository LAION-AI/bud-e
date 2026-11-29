"""Actual published learning podcasts. No fake catalogue/audio or provider calls.
Usage: python tests/electricityPodcastBrowser_test.py https://school.bud-e.ai [comma,separated,keys] [/room]
PODCAST_SERIES=vibe-coding or energieversorgung selects the next approved series.
"""
import os
import sys
import json
from pathlib import Path
from playwright.sync_api import sync_playwright,expect

origin=(sys.argv[1] if len(sys.argv)>1 else 'https://school.bud-e.ai').rstrip('/')
entry=sys.argv[3] if len(sys.argv)>3 else '/'
series={
    'elektrizitaetslehre':('physik','elektrizitaetslehre',13),
    'vibe-coding':('informatik','m3-vibe-coding',5),
    'energieversorgung':('physik','energieversorgung',5),
    'grundbildung':('informatik','grundbildung',6),
}
scope=os.environ.get('PODCAST_SERIES','elektrizitaetslehre')
if scope in series:
    subject,module_key,count=series[scope]
else:
    registry=json.loads((Path(__file__).resolve().parents[1]/'docs/podcast-rollout-de.json').read_text())
    selected_series=next(s for s in registry['series'] if s['scope']==scope)
    subject,module_key=selected_series['subject'],selected_series['module']
    count=sum(p['scope']==scope for p in registry['paths'])
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,args=['--autoplay-policy=no-user-gesture-required','--mute-audio'])
    context=browser.new_context(viewport={'width':1360,'height':1000},accept_downloads=True)
    context.add_init_script("if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}")
    catalogue=context.request.get(origin+'/api/learning-paths?reload=1').json()
    assert not catalogue['errors'] and not catalogue['warnings']
    module=next(m for s in catalogue['subjects'] if s['key']==subject for m in s['modules'] if m['key']==module_key)
    assert len(module['paths'])==count
    selected=set(sys.argv[2].split(',')) if len(sys.argv)>2 else None
    paths=[path for path in module['paths'] if not selected or path['key'] in selected]
    assert not selected or len(paths)==len(selected)
    assert all(path.get('podcast') for path in paths), 'Some selected podcasts are not published'
    for i,path in enumerate(paths):
        page=context.new_page();errors=[];requests=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('request',lambda req:requests.append(req.url) if '/learning-audio/' in req.url and req.url.endswith('.mp3') else None)
        page.set_viewport_size({'width':390,'height':844} if i%2 or os.environ.get('PODCAST_MOBILE') == '1' else {'width':1360,'height':1000})
        page.goto(origin+entry+'?lernpfad='+subject+'/'+module_key+'/'+path['key'],wait_until='domcontentloaded')
        player=page.get_by_role('region',name='Podcast zum Lernpfad',exact=True)
        expect(player).to_be_visible(timeout=25000)
        assert not requests, 'Podcast preloaded before play'
        audio=player.locator('audio');assert audio.get_attribute('preload')=='none'
        audio.evaluate('(a)=>{window.__verifiedAudio=a;a.muted=true;return a.play()}')
        page.wait_for_function('window.__verifiedAudio.currentTime>0.2')
        duration=audio.evaluate('(a)=>a.duration')
        assert abs(duration-path['podcast']['durationSeconds'])<.2
        page.get_by_role('button',name='Weiter',exact=True).click()
        assert audio.evaluate('(a)=>a===window.__verifiedAudio&&!a.paused')
        response=context.request.get(origin+path['podcast']['src'],headers={'Range':'bytes=0-1023'})
        assert response.status==206 and len(response.body())==1024
        assert response.headers['content-type']=='audio/mpeg'
        script=context.request.get(origin+path['podcast']['transcript']).text()
        assert path['title']['de'] in script and 'Stimme 1:' in script and 'Stimme 2:' in script
        with page.expect_download() as event:page.get_by_role('link',name='Podcast als MP3 herunterladen',exact=True).click()
        download=event.value
        assert download.suggested_filename==path['podcast']['filename']
        assert download.path().stat().st_size>100000
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        page.get_by_role('button',name='Schließen',exact=True).click()
        assert page.evaluate('window.__verifiedAudio.paused')
        assert not errors,errors
        print('PASS actual audio',path['key'],round(duration,1),flush=True)
        page.close()
    context.close();browser.close()
