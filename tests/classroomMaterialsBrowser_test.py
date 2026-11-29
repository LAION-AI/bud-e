"""E2E: /my shares Word/PPTX to a separate pupil browser, over local HTTPS."""
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parent.parent


def test():
    deno = shutil.which("deno") or str(Path.home() / ".deno/bin/deno")
    with tempfile.TemporaryDirectory(prefix="school-material-browser-", dir="/tmp") as tmp:
        folder = Path(tmp)
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
             "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
             "-keyout", str(folder / "key.pem"), "-out", str(folder / "cert.pem")],
            stdin=subprocess.DEVNULL, capture_output=True, check=True,
        )
        with (folder / "server.log").open("w+") as log, subprocess.Popen(
            [deno, "run", "--cached-only", "-A", "tests/classroomMaterialsBrowserServer.ts", tmp],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
        ) as server:
            ready = folder / "ready.json"
            try:
                for _ in range(240):
                    if ready.exists():
                        break
                    if server.poll() is not None:
                        raise RuntimeError("Test server exited")
                    time.sleep(0.25)
                fixture = json.loads(ready.read_text())
                origin = fixture["origin"]
                room = fixture["slug"]
                name, token = fixture["cookie"].split("=", 1)
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    admin = browser.new_context(ignore_https_errors=True)
                    admin.add_cookies([{
                        "name": name, "value": token, "url": origin, "secure": True,
                        "httpOnly": True, "sameSite": "Strict",
                    }])
                    teacher = admin.new_page()
                    teacher.goto(origin + "/my", wait_until="domcontentloaded")
                    expect(teacher.get_by_role("heading", name="Material für deine Gruppe")).to_be_visible(timeout=30_000)
                    teacher.locator('input[aria-label="Dateien für deine Gruppe wählen"]').set_input_files(
                        [str(folder / "Fallakte.docx"), str(folder / "Gruppenvorlage.pptx")]
                    )
                    expect(teacher.get_by_text("2 Dateien bereitgestellt.")).to_be_visible(timeout=15_000)

                    for width in [1360, 390]:
                        pupil = browser.new_context(
                            ignore_https_errors=True, viewport={"width": width, "height": 920},
                        )
                        pupil.add_init_script("localStorage.setItem('school-bud-e-agreement','true');localStorage.setItem('bud-e-agreement','true');")
                        page = pupil.new_page()
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.goto(origin + "/" + room, wait_until="domcontentloaded")
                        page.get_by_role("button", name=re.compile(r"📄 Text")).click()
                        section = page.get_by_role("region", name="Material aus dem Gruppenraum")
                        expect(section.get_by_text("Fallakte.docx")).to_be_visible()
                        expect(section.get_by_text("Gruppenvorlage.pptx")).to_have_count(0)
                        section.get_by_text("Fallakte.docx").click()
                        expect(page.locator(".docs-page")).to_contain_text("Gemeinsame Fallakte")
                        page.locator(".docs-page").fill("Meine eigene Schülerkopie")
                        expect(page.locator(".docs-page")).to_contain_text("Schülerkopie")
                        page.locator('button[title="Schließen"]:visible').first.click()

                        page.get_by_role("button", name=re.compile(r"📊 Slides")).click()
                        expect(section.get_by_text("Gruppenvorlage.pptx")).to_be_visible()
                        expect(section.get_by_text("Fallakte.docx")).to_have_count(0)
                        section.get_by_text("Gruppenvorlage.pptx").click()
                        expect(page.get_by_text("Der Eintrag und seine Folge", exact=True).first).to_be_visible()
                        assert not errors, errors

                        response = pupil.request.get(f"{origin}/api/classroom?action=materials&slug={room}&kind=docx")
                        item = response.json()["materials"][0]
                        original = pupil.request.get(f"{origin}/api/classroom?action=material&slug={room}&id={item['id']}")
                        assert original.body() == (folder / "Fallakte.docx").read_bytes(), "Student edit mutated teacher file"
                        print(f"PASS Chromium {width}px: DOCX and PPTX opened from classroom editor", flush=True)
                        pupil.close()

                    teacher.once("dialog", lambda dialog: dialog.accept())
                    teacher.get_by_role("button", name="Fallakte.docx entfernen").click()
                    expect(teacher.get_by_text("Datei entfernt.")).to_be_visible()
                    assert admin.request.get(f"{origin}/api/classroom?action=materials&slug={room}&kind=docx").json()["materials"] == []
                    print("PASS teacher removed file; room list updates", flush=True)
                    browser.close()
            except Exception:
                log.seek(0)
                print(log.read()[-5000:])
                raise
            finally:
                server.terminate()
                try:
                    server.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()


if __name__ == "__main__":
    test()
