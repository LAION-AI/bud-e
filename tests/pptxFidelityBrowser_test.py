"""Visual check of a 3-slide 3×3 template against an isolated compiled preview."""
import json
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ready, original = (Path(arg) for arg in sys.argv[1:3])
fixture = json.loads(ready.read_text())
origin, room = fixture["origin"], fixture["slug"]
name, value = fixture["cookie"].split("=", 1)

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    teacher = browser.new_context(ignore_https_errors=True)
    teacher.add_cookies([{
        "name": name, "value": value, "url": origin, "secure": True,
        "httpOnly": True, "sameSite": "Strict",
    }])
    panel = teacher.new_page()
    panel.goto(origin + "/my", wait_until="domcontentloaded")
    expect(panel.get_by_role("heading", name="Material für deine Gruppe")).to_be_visible(timeout=30000)
    panel.locator('input[aria-label="Dateien für deine Gruppe wählen"]').set_input_files(str(original))
    expect(panel.get_by_text("Eine Datei bereitgestellt.")).to_be_visible(timeout=15000)
    for width in (1440, 390):
        pupil = browser.new_context(ignore_https_errors=True, viewport={"width": width, "height": 1040})
        pupil.add_init_script(
            "localStorage.setItem('school-bud-e-agreement','true');"
            "localStorage.setItem('bud-e-agreement','true');"
        )
        page = pupil.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(origin + "/" + room, wait_until="domcontentloaded")
        page.get_by_role("button", name=re.compile("📊 Slides")).click()
        page.get_by_role("button", name=re.compile(re.escape(original.name))).first.click()
        cells = page.locator(".cursor-move[data-slide-table-cell]")
        expect(cells).to_have_count(9)
        for number in range(1, 4):
            page.locator(f'button[title="{number}"]').click()
            expect(cells).to_have_count(9)
            layout = cells.evaluate_all("""els => els.map(el => ({
                x: el.getBoundingClientRect().x, y: el.getBoundingClientRect().y,
                w: el.getBoundingClientRect().width, fill: el.querySelector('rect').getAttribute('fill'),
            }))""")
            assert layout[0]["x"] < layout[1]["x"] < layout[2]["x"], layout
            assert layout[0]["y"] < layout[3]["y"] < layout[6]["y"], layout
            assert layout[0]["fill"] == "#214c6c" and layout[6]["fill"] == "#f1f6fa", layout
            fits_header = cells.nth(0).evaluate("""el => {
                const span = Array.from(el.querySelectorAll('span')).find(x => x.textContent.includes('Eintrag mit'));
                const r = span.getBoundingClientRect(); const b = el.getBoundingClientRect();
                return r.top >= b.top-1 && r.bottom <= b.bottom+1 && r.right <= b.right+1;
            }""")
            assert fits_header, f"Header clipped: {width}px, slide {number}"
            footer = page.locator(".cursor-move").filter(has_text="Vermutungen bleiben Möglichkeiten")
            expect(footer).to_contain_text("Begründet eure Auswahl.")
            fits = footer.evaluate("""el => {
                const span = Array.from(el.querySelectorAll('span')).find(x => x.textContent.includes('Vermutungen'));
                const r = span.getBoundingClientRect();
                const b = el.getBoundingClientRect();
                return [r.top >= b.top-1, r.bottom <= b.bottom+1, r.right <= b.right+1];
            }""")
            assert all(fits), (width, number, fits)
            print(f"PASS {width}px, Folie {number}: 3×3 Zellen, Farben und Fußzeile", flush=True)
            if width == 1440 and len(sys.argv) > 3:
                page.screenshot(path=str(Path(sys.argv[3]) / f"fixed-{number}.png"))
        if width == 1440:
            cells.nth(4).dblclick()
            edit = page.locator(".slides-edit")
            expect(edit).to_be_visible()
            expect(edit).to_contain_text("die Information nutzen?")
            edit.fill("Nachfrage zum Datensatz")
            expect(edit).to_contain_text("Nachfrage zum Datensatz")
            page.get_by_role("button", name="Speichern", exact=True).click()
            expect(cells.nth(4)).to_contain_text("Nachfrage zum Datensatz")
            expect(cells.nth(3)).not_to_contain_text("Nachfrage zum Datensatz")
            print("PASS editing a cell keeps the other cells unchanged", flush=True)
        assert not errors, errors
        pupil.close()
    browser.close()
