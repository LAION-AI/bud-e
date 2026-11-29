"""Update or verify one explicitly authorized private Buddy room via its UI.

Secrets are read without echo and never printed or written to disk. This uses
only the settings panel, and does not add a message to the room's chat history.
"""
import argparse
from getpass import getpass
from playwright.sync_api import expect, sync_playwright

parser = argparse.ArgumentParser()
parser.add_argument("--room", required=True)
update = parser.add_mutually_exclusive_group()
update.add_argument("--update", action="store_true")
update.add_argument("--key-only", action="store_true")
parser.add_argument("--voice-test", action="store_true")
args = parser.parse_args()
password = getpass("Private room password (hidden): ")
key = getpass("Working Google key (hidden): ")
target = {
    "Chat & Bilder verstehen": "gemini-4-hydrogen",
    "Vorlesen · TTS": "gemini-3.8-flash-lite-tts",
    "Spracheingabe · ASR": "gemini-3.5-transcribe",
    "Bilder erzeugen": "gemini-3.1-flash-lite-image",
}
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(
        headless=True, args=["--no-sandbox", "--autoplay-policy=no-user-gesture-required"]
    )
    page = browser.new_page()
    page.set_default_timeout(20_000)

    def open_settings():
        page.goto("https://bud-e.ai/" + args.room, wait_until="domcontentloaded")
        page.get_by_label("Passwort", exact=True).fill(password)
        page.get_by_role("button", name="Mit Passwort entsperren").click()
        page.get_by_role("button", name="Einstellungen", exact=False).click()
        settings = page.get_by_role("dialog", name="Persönliche Einstellungen")
        expect(settings).to_be_visible()
        return settings

    def field(dialog, name):
        return dialog.get_by_role("textbox", name=name + " Modell-ID", exact=True)

    def same_key(dialog):
        return dialog.get_by_label("API-Key", exact=True).evaluate(
            "(input, expected) => input.value === expected", key
        )

    settings = open_settings()
    if args.update or args.key_only:
        provider = settings.locator("select").first
        voice = settings.locator("#personal-tts-voice")
        print(
            "Before:",
            {
                "key_matches_working_one": same_key(settings),
                "provider": provider.input_value(),
                "models": {name: field(settings, name).input_value() for name in target},
                "voice": voice.input_value(),
            },
            flush=True,
        )
        if args.key_only:
            assert provider.input_value() == "google", "Refusing to change another provider's key"
        elif provider.input_value() != "google":
            provider.select_option("google")
        settings.get_by_label("API-Key", exact=True).fill(key)
        if args.update:
            for name, value in target.items():
                control = field(settings, name)
                control.fill(value)
                if name != "Chat & Bilder verstehen":
                    control.locator("xpath=../..").get_by_role("checkbox", name="Aktiv").check()
            voice.fill("Zephyr")
            settings.locator("[aria-describedby='personal-thinking-help']").select_option("high")
            settings.get_by_label("Sprechstil", exact=True).fill("Sprich freundlich, klar und natürlich.")
        with page.expect_response(
            lambda response: response.url == "https://bud-e.ai/api/personal"
            and response.request.method == "PUT"
        ) as saved:
            settings.get_by_role("button", name="Verschlüsselt speichern").click()
        assert saved.value.ok, "The encrypted save failed"
        print("Encrypted settings saved; reopening the room.", flush=True)
        settings = open_settings()

    assert same_key(settings), "The supplied key is not the active saved key"
    if args.key_only:
        print("Replacement key verified after a fresh unlock.", flush=True)
        browser.close()
        raise SystemExit(0)
    assert all(field(settings, name).input_value() == value for name, value in target.items())
    assert settings.locator("#personal-tts-voice").input_value() == "Zephyr"
    print("Key, models and voice verified after a fresh unlock.", flush=True)
    settings.get_by_role("button", name="Chatverbindung testen").click()
    expect(settings.get_by_text("Verbindung erfolgreich:", exact=False)).to_be_visible(timeout=45_000)
    print("Chatverbindung erfolgreich.", flush=True)
    if args.voice_test:
        settings.get_by_role("button", name="Hörprobe abspielen").click()
        expect(settings.locator('[data-speech-playback="done"]')).to_be_visible(timeout=45_000)
        expect(settings.get_by_role("alert")).to_have_count(0)
        print("Hörprobe vollständig abgespielt.", flush=True)
    browser.close()
