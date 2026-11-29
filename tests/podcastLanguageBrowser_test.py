"""Actual German podcast remains usable; English pages never offer German audio."""
import sys
from playwright.sync_api import sync_playwright, expect

origin=sys.argv[1].rstrip('/')
target='lernpfad=physik/elektrizitaetslehre/atommodell'
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    for width,height in [(1360,1000),(390,844)]:
        ctx=browser.new_context(viewport={'width':width,'height':height})
        ctx.add_init_script("if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}")
        page=ctx.new_page();errors=[];audio_requests=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('request',lambda req:audio_requests.append(req.url) if '/learning-audio/' in req.url else None)
        page.goto(origin+'/?lang=de&'+target,wait_until='domcontentloaded')
        expect(page.get_by_role('region',name='Podcast zum Lernpfad',exact=True)).to_be_visible(timeout=25000)
        expect(page.get_by_role('link',name='Podcast als MP3 herunterladen',exact=True)).to_be_visible()
        assert not audio_requests
        page.goto(origin+'/?lang=en&'+target,wait_until='domcontentloaded')
        expect(page.get_by_role('button',name='Copy link to this learning path',exact=True)).to_be_visible(timeout=25000)
        expect(page.get_by_role('region',name='Learning path podcast',exact=True)).to_have_count(0)
        expect(page.get_by_role('link',name='Download podcast as MP3',exact=True)).to_have_count(0)
        assert not audio_requests and not errors,(audio_requests,errors)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
        print('PASS German audio and downloads only on German pages',width,flush=True)
        ctx.close()
    browser.close()
