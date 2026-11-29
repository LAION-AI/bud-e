"""Exercise the live private room with real provider requests and in-memory saves.

The user's test prompt and references, if replayed, go only to the provider
already configured in the room. Private prompt/attachment data is not printed.
"""
import argparse
import base64
import re
from getpass import getpass
from urllib.parse import urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeout, expect, sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("--room", required=True)
parser.add_argument("--replay-latest", action="store_true")
args = parser.parse_args()
if not re.fullmatch(r"[a-z][a-z0-9]{2,23}", args.room):
    parser.error("Invalid private room name")
password = getpass("Private room password (hidden): ")
origin = "https://bud-e.ai"
neutral = "Prompt: Erzeuge eine einfache Grafik: ein blauer Kreis mittig auf weißem Hintergrund."


def cause(message):
    value = message.lower()
    if re.search(r"api.key.not.valid|api_key_invalid|invalid.*api key", value):
        return "invalid_key"
    if re.search(r"monthly.*spend|project_spend_cap", value):
        return "project_spend_cap"
    if re.search(r"safety|blocked|prohibited|responsible ai|policy|sexual|restrict", value):
        return "provider_safety"
    if re.search(r"decod|corrupt|unable to process input image|unsupported mime|invalid image|file format|resolution", value):
        return "reference_image"
    if re.search(r"model.*not found|model.*not supported|not supported.*model", value):
        return "model"
    if re.search(r"response.modalit|generation.config|unknown name", value):
        return "request_format"
    if re.search(r"too long|exceed.*token|number of tokens|too many.*image", value):
        return "input_limit"
    if re.search(r"empty|at least one.*part|no valid input", value):
        return "empty_input"
    return "unspecified"


with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(18_000)
    page.goto(origin + "/" + args.room, wait_until="domcontentloaded")
    page.get_by_label("Passwort", exact=True).fill(password)
    page.get_by_role("button", name="Mit Passwort entsperren").click()
    ready = page.get_by_role("button", name="Neue Unterhaltung", exact=False)
    expect(ready).to_be_enabled(timeout=30_000)
    latest = ""
    refs = []
    if args.replay_latest:
        message = page.locator(".chat-history article.ml-5:visible").last
        if message.count():
            refs = message.locator('img[alt="Bild aus deinem verschlüsselten Verlauf"]').evaluate_all(
                "(images) => images.slice(0,3).map(image => image.getAttribute('src') ?? '')"
            )
            message.get_by_role("button", name="Bearbeiten", exact=False).click()
            edit = message.get_by_role("textbox", name="Nachricht bearbeiten")
            latest = edit.input_value().strip()
            edit.press("Escape")
    manifest = page.evaluate(
        "(slug) => fetch('/api/personal?slug=' + slug).then(response => response.json())",
        args.room,
    )
    records = {row["id"]: row for row in manifest["records"]}
    def shadow(route):
        request = route.request
        if request.method not in ("PUT", "DELETE"):
            route.continue_()
            return
        if request.method == "DELETE":
            route.abort()
            return
        body = request.post_data_json
        for entry in body["writes"]:
            rid = entry["id"]
            records[rid] = {"id": rid, "revision": entry["revision"] + 1, "bytes": 1, "updatedAt": 0}
        route.fulfill(json={**manifest, "records": list(records.values())})

    page.route(origin + "/api/personal*", shadow)
    calls = []

    def provider_response(response):
        path = urlsplit(response.url)
        if path.hostname != "generativelanguage.googleapis.com" or ":generateContent" not in path.path:
            return
        request = response.request.post_data_json or {}
        is_image = "IMAGE" in request.get("generationConfig", {}).get("responseModalities", [])
        result = {"image_call": is_image, "http": response.status}
        if not response.ok:
            data = response.json().get("error", {})
            result["google_status"] = data.get("status")
            result["reason"] = cause(str(data.get("message", "")))
        elif is_image:
            data = response.json()
            result["prompt_block_reason"] = data.get("promptFeedback", {}).get("blockReason")
            result["finish_reasons"] = [item.get("finishReason") for item in data.get("candidates", [])]
            result["image_returned"] = any(
                part.get("inlineData", {}).get("mimeType", "").startswith("image/")
                for item in data.get("candidates", [])
                for part in item.get("content", {}).get("parts", [])
            )
        calls.append(result)

    page.on("response", provider_response)

    def run(label, prompt, attachments=()):
        start = len(calls)
        ready.click()
        expect(ready).to_be_enabled()
        page.get_by_role("button", name="Bild erzeugen", exact=False).first.click()
        files = []
        for i, source in enumerate(attachments):
            match = re.match(r"^data:(image/(?:jpeg|png|webp));base64,(.+)$", source)
            if match:
                mime, data = match.groups()
                files.append({"name": f"Referenz-{i}.jpg", "mimeType": mime, "buffer": base64.b64decode(data)})
        if files:
            page.locator('input[type=file][accept*="image"]').first.set_input_files(files)
        page.get_by_label("Deine Nachricht").fill(prompt)
        page.locator("[data-personal-send]").click()
        try:
            expect(ready).to_be_enabled(timeout=60_000)
        except PlaywrightTimeout:
            print(label, "timeout", flush=True)
        created = page.locator('.chat-history img[alt="Bild aus deinem verschlüsselten Verlauf"]').count()
        print(label, {"reference_count": len(files), "image_displayed": created > len(files), "calls": calls[start:]}, flush=True)

    run("Neutral image in the live room", neutral)
    if args.replay_latest and re.match(r"^(?:prompt|bildprompt|image prompt)\s*:", latest, re.IGNORECASE):
        run("Most recent explicitly submitted image prompt", latest, refs)
    elif args.replay_latest:
        print("No direct image prompt in the active conversation; did not replay another request.", flush=True)
    context.unroute_all(behavior="ignoreErrors")
    browser.close()
