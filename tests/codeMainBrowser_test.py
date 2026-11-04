"""Live main-page download from a local synthetic chat, without a key or inference."""
import json
from playwright.sync_api import sync_playwright, expect

code='<!doctype html><html lang="de"><body>Grüße 👋</body></html>'
with sync_playwright() as p:
    browser=p.chromium.launch(headless=True)
    for origin in ['https://bud-e.ai','https://school.bud-e.ai']:
        ctx=browser.new_context(accept_downloads=True)
        saved=json.dumps([{'role':'user','content':['Bitte eine HTML-Datei.']},{'role':'assistant','content':['```html\n'+code+'\n```']}])
        ctx.add_init_script("localStorage.setItem('school-bud-e-agreement','true');localStorage.setItem('bud-e-agreement','true')")
        calls=[]
        def block(route):
            calls.append(route.request.url);route.abort()
        ctx.route('**/api/chat',block)
        page=ctx.new_page();page.goto(origin,wait_until='domcontentloaded')
        page.locator('#restoreChatFromLocalFile').set_input_files({'name':'code-test.json','mimeType':'application/json','buffer':json.dumps({'bude-chat-1':json.loads(saved)}).encode()})
        button=page.get_by_role('button',name='Code als .html herunterladen',exact=True)
        expect(button).to_be_visible(timeout=30000)
        with page.expect_download() as download:button.click()
        assert download.value.path().read_text()==code
        assert not calls
        print('PASS',origin,'main chat downloads exact HTML without API key or model call',flush=True)
        ctx.close()
    browser.close()
