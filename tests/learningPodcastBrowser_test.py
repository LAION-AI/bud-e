"""Player regression with a real decodable local audio fixture.
Checks playback mechanics, not TTS speech quality. No provider calls or user data.
Usage: python tests/learningPodcastBrowser_test.py http://127.0.0.1:8182
"""
import sys
from playwright.sync_api import sync_playwright, expect

origin=sys.argv[1].rstrip('/')
target='/?lernpfad=physik/elektrizitaetslehre/atommodell'
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,args=['--autoplay-policy=no-user-gesture-required','--mute-audio'])
    for width,height in [(1360,1000),(390,844)]:
        ctx=browser.new_context(viewport={'width':width,'height':height},accept_downloads=True)
        ctx.add_init_script("if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}")
        page=ctx.new_page();errors=[];requests=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('request',lambda req:requests.append(req.url) if '/learning-audio/' in req.url else None)
        page.goto(origin+target,wait_until='domcontentloaded')
        player=page.get_by_role('region',name='Podcast zum Lernpfad',exact=True)
        expect(player).to_be_visible(timeout=20000)
        audio=player.locator('audio')
        assert audio.get_attribute('preload')=='none'
        assert not audio.evaluate('(a)=>a.autoplay')
        assert not requests,'Opening a lesson must not download the MP3 automatically'
        audio.evaluate('(a)=>{window.__podcast=a;a.muted=true;return a.play()}')
        page.wait_for_function('window.__podcast.currentTime>0.3')
        before=audio.evaluate('(a)=>a.currentTime')
        page.get_by_role('button',name='Weiter',exact=True).click()
        expect(page.get_by_role('heading',name='Drei Bausteine, zwei Ladungen',exact=True)).to_be_visible()
        assert audio.evaluate('(a)=>a===window.__podcast&&!a.paused')
        assert audio.evaluate('(a)=>a.currentTime')>=before
        for _ in range(3):page.get_by_role('button',name='Weiter',exact=True).click()
        expect(page.get_by_role('heading',name='Überprüfe dich selbst',exact=True)).to_be_visible()
        assert audio.evaluate('(a)=>a===window.__podcast&&!a.paused')
        audio.evaluate('(a)=>a.currentTime=8')
        page.wait_for_function('window.__podcast.currentTime>8.2')
        with page.expect_download() as downloaded:page.get_by_role('link',name='Podcast als MP3 herunterladen',exact=True).click()
        assert downloaded.value.suggested_filename=='was-steckt-in-einem-stueck-holz.mp3'
        assert downloaded.value.path().stat().st_size>10000
        response=ctx.request.get(origin+'/learning-audio/atommodell-de.mp3',headers={'Range':'bytes=0-1023'})
        assert response.status==206 and len(response.body())==1024
        assert response.headers['content-type']=='audio/mpeg'
        assert response.headers['content-range'].startswith('bytes 0-1023/')
        assert 'Atomkern' in ctx.request.get(origin+'/learning-audio/atommodell-de.txt').text()
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+1')
        page.screenshot(path='/tmp/learning-podcast-'+str(width)+'.png',full_page=True)
        page.get_by_role('button',name='Schließen',exact=True).click()
        assert page.evaluate('window.__podcast.paused'),'Closing the modal left audio playing'
        assert not errors,errors
        print('PASS',width,'no autoplay/preload, actual playback, page/task continuity, seek/range, download, transcript, stop on close',flush=True)
        # A different path must not show a recording that belongs to the atom lesson.
        page.goto(origin+'/?lernpfad=physik/elektrizitaetslehre/ohne-podcast',wait_until='domcontentloaded')
        expect(page.get_by_role('heading',name='Immer weiter teilen?',exact=True)).to_be_visible()
        expect(page.get_by_role('region',name='Podcast zum Lernpfad',exact=True)).to_have_count(0)
        # Failed media requests offer a visible retry; later playback can recover.
        page.route('**/learning-audio/*.mp3',lambda route:route.fulfill(status=503,body='temporarily unavailable'))
        page.goto(origin+target,wait_until='domcontentloaded')
        audio=page.get_by_role('region',name='Podcast zum Lernpfad',exact=True).locator('audio')
        audio.evaluate('(a)=>a.play().catch(()=>{})')
        expect(page.get_by_role('region',name='Podcast zum Lernpfad',exact=True).get_by_role('alert')).to_contain_text('Der Podcast konnte nicht geladen werden')
        page.unroute('**/learning-audio/*.mp3')
        page.get_by_role('button',name='Erneut laden',exact=True).click()
        audio.evaluate('(a)=>{a.muted=true;return a.play()}')
        page.wait_for_function('document.querySelector("audio").currentTime>0.2')
        expect(page.get_by_role('region',name='Podcast zum Lernpfad',exact=True).get_by_role('alert')).to_have_count(0)
        print('PASS',width,'unrelated lesson has no audio; failed load recovers with retry',flush=True)
        page.goto(origin+'/?lang=en&lernpfad=physik/elektrizitaetslehre/atommodell',wait_until='domcontentloaded')
        english=page.get_by_role('region',name='Learning path podcast',exact=True)
        expect(page.get_by_role('heading',name='Keep dividing?',exact=True)).to_be_visible()
        expect(english).to_have_count(0)
        expect(page.get_by_role('link',name='Download podcast as MP3',exact=True)).to_have_count(0)
        print('PASS',width,'German-only recording is absent from English lesson',flush=True)
        ctx.unroute_all(behavior='ignoreErrors');ctx.close()
    browser.close()
