"""Browser QA for the compiled Buddy/School group rooms on isolated backends."""
import json
import re
import sys
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, expect

LONG = " ".join(
    f"Abschnitt {i} enthält viele leicht verständliche Wörter und wird genau einmal vorgelesen."
    for i in range(1, 25)
) + " {Hinweis bleibt sichtbar.}"

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, args=["--no-sandbox", "--autoplay-policy=no-user-gesture-required"])
    for backend, buddy in [(sys.argv[1], True), (sys.argv[2], False)]:
        origin = "https://voice-buddy.test" if buddy else "https://voice-school.test"
        payloads = []
        context = browser.new_context()
        def proxy(route):
            path = urlsplit(route.request.url)
            if path.path == "/api/classroom" and route.request.method == "POST":
                pending = route.request.post_data_json
                if pending["action"] == "chat":
                    if buddy:
                        assert pending["speechNotes"] is True
                    else:
                        assert "speechNotes" not in pending
                    route.fulfill(json={"reply": LONG})
                    return
            if path.path == "/api/chat":
                route.fulfill(
                    body="data: " + json.dumps("Erster Teil. Das muss auch nach schnellem Neuladen vollständig verfügbar sein.") +
                    "\n\ndata: " + json.dumps("[DONE]") + "\n\n",
                    content_type="text/event-stream",
                )
                return
            response = route.fetch(url=backend + path.path + ("?" + path.query if path.query else ""),
                                   headers={**route.request.headers, "host": urlsplit(origin).hostname})
            route.fulfill(response=response)
        page = context.new_page()
        context.route(origin + "/**", proxy)
        page.goto(origin + "/ttsgruppentest", wait_until="domcontentloaded")
        check = page.get_by_role("checkbox", name=re.compile("Nutzungsbedingungen"))
        if check.count():
            check.check()
            page.get_by_role("button", name="Akzeptieren", exact=True).click()
        notes = page.get_by_role("button", name="Klammertext überspringen")
        if buddy:
            notes.click()
        else:
            expect(notes).to_have_count(0)
        page.get_by_role("textbox", name="Deine Frage").fill("Lange Antwort bitte.")
        page.get_by_role("button", name="Senden", exact=True).click()
        expect(page.get_by_text("Hinweis bleibt sichtbar.", exact=False)).to_be_visible()
        page.evaluate(r"""() => {
            const real=window.fetch;
            window.requestedSpeech=[];
            window.fetch=async (url,init)=>{
                if (!String(url).endsWith('/api/classroom-media')) return real(url,init);
                const data=JSON.parse(init.body);
                window.requestedSpeech.push(data);
                return new Response(new Int16Array(72),{headers:{'content-type':'audio/pcm;rate=24000;channels=1'}});
            };
        }""")
        page.get_by_role("button", name=re.compile("Vorlesen")).click()
        expect(page.locator('[data-speech-playback="done"]')).to_be_visible()
        payloads = page.evaluate("window.requestedSpeech")
        text = " ".join(p["text"] for p in payloads)
        assert all(p["progressive"] and p["kind"] == "tts" and len(p["text"]) <= 700 for p in payloads)
        assert text.startswith("Abschnitt 1 ") and "Abschnitt 24 " in text and len(text) > 1500
        assert ("Hinweis bleibt sichtbar." in text) is not buddy
        print(f'PASS {"Buddy" if buddy else "School"} group: {len(payloads)} bounded requests, full text without truncation, correct brace policy', flush=True)
        page.evaluate("localStorage.setItem('bud-e-universal-api-key','sk-or-v1-synthetic-key')")
        page.goto(origin + "/", wait_until="domcontentloaded")
        if check.count():
            check.check()
            page.get_by_role("button", name="Akzeptieren", exact=True).click()
        draft = page.locator("textarea:visible").last
        draft.fill("Ein Test zum Neuladen")
        draft.press("Enter")
        tail = page.get_by_text("nach schnellem Neuladen vollständig verfügbar sein.", exact=False)
        expect(tail).to_be_visible()
        page.reload(wait_until="domcontentloaded")
        expect(tail).to_be_visible()
        print(f'PASS {"Buddy" if buddy else "School"} main chat retains the last complete SSE turn after reload', flush=True)
        context.unroute_all(behavior="ignoreErrors")
        context.close()
    browser.close()
