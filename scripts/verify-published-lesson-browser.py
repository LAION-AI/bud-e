"""Real both-site playback/download verification of one published DE lesson.

No fake catalogue, audio fixture, provider calls, account session or listening
claim. Uses a fresh public browser context and local agreement flags only.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import urllib.parse


def digest(data): return hashlib.sha256(data).hexdigest()


def verify(sites, lesson_id, metadata, audio_sha, transcript_sha):
    from playwright.sync_api import sync_playwright, expect
    observations = []
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True, args=['--autoplay-policy=no-user-gesture-required', '--mute-audio'])
        try:
            for origin in sites:
                for width, height in ((1360, 1000), (390, 844)):
                    context = browser.new_context(viewport={'width': width, 'height': height}, accept_downloads=True)
                    context.add_init_script("if(window===window.top){localStorage.setItem('bud-e-agreement','true');localStorage.setItem('school-bud-e-agreement','true')}")
                    catalogue = context.request.get(origin + '/api/learning-paths?reload=1').json()
                    subject, module, key = lesson_id.split('/')
                    path = next(path for item in catalogue['subjects'] if item['key'] == subject
                                for group in item['modules'] if group['key'] == module for path in group['paths'] if path['key'] == key)
                    if catalogue['errors'] or catalogue['warnings'] or path.get('podcast') != metadata:
                        raise ValueError('Actual browser catalogue does not contain the expected metadata')
                    page = context.new_page(); errors = []; audio_requests = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.on('request', lambda request: audio_requests.append(request.url)
                            if '/learning-audio/' in request.url and request.url.endswith('.mp3') else None)
                    page.goto(origin + '/?lernpfad=' + urllib.parse.quote(lesson_id, safe='/'), wait_until='domcontentloaded')
                    player = page.get_by_role('region', name='Podcast zum Lernpfad', exact=True)
                    expect(player).to_be_visible(timeout=30000)
                    audio = player.locator('audio')
                    if audio.get_attribute('src') != metadata['src'] or audio.get_attribute('preload') != 'none' or audio_requests:
                        raise ValueError('Wrong podcast or automatic MP3 preload')
                    audio.evaluate('(a)=>{window.__verifiedPodcast=a;a.muted=true;return a.play()}')
                    page.wait_for_function('window.__verifiedPodcast.currentTime>0.3', timeout=30000)
                    duration = audio.evaluate('(a)=>a.duration')
                    if abs(duration - metadata['durationSeconds']) >= .2:
                        raise ValueError('Browser decoded duration differs')
                    page.get_by_role('button', name='Weiter', exact=True).click()
                    if not audio.evaluate('(a)=>a===window.__verifiedPodcast&&!a.paused'):
                        raise ValueError('Lesson navigation interrupted playback')
                    target = min(8., duration / 2)
                    audio.evaluate('(a,t)=>a.currentTime=t', target)
                    page.wait_for_function('(t)=>window.__verifiedPodcast.currentTime>t+.2', arg=target, timeout=30000)
                    response = context.request.get(origin + metadata['src'], headers={'Range': 'bytes=0-1023'})
                    if (response.status != 206 or len(response.body()) != 1024 or response.headers.get('content-type') != 'audio/mpeg' or
                            not response.headers.get('content-range', '').startswith('bytes 0-1023/')):
                        raise ValueError('Real audio Range request failed')
                    transcript = context.request.get(origin + metadata['transcript'])
                    if transcript.status != 200 or digest(transcript.body()) != transcript_sha:
                        raise ValueError('Real transcript download differs')
                    link = page.locator('a[download]')
                    matching = [link.nth(i) for i in range(link.count()) if link.nth(i).get_attribute('href') == metadata['src']]
                    if not matching:
                        raise ValueError('No source-bound MP3 download link')
                    with page.expect_download() as event:
                        matching[0].click()
                    download = event.value
                    if download.suggested_filename != metadata['filename'] or digest(Path(download.path()).read_bytes()) != audio_sha:
                        raise ValueError('Real browser MP3 download filename or bytes differ')
                    if not page.evaluate('document.documentElement.scrollWidth<=innerWidth+1'):
                        raise ValueError('Podcast overflows viewport')
                    page.get_by_role('button', name='Schließen', exact=True).click()
                    if not page.evaluate('window.__verifiedPodcast.paused'):
                        raise ValueError('Closing the lesson did not stop playback')
                    page.goto(origin + '/?lang=en&lernpfad=' + urllib.parse.quote(lesson_id, safe='/'), wait_until='domcontentloaded')
                    expect(page.get_by_role('heading', name=path['screens'][0]['title']['en'], exact=True)).to_be_visible(timeout=30000)
                    expect(page.get_by_role('region', name='Learning path podcast', exact=True)).to_have_count(0, timeout=30000)
                    if errors:
                        raise ValueError('Browser runtime error: ' + '; '.join(errors))
                    observations.append({'site': origin, 'viewportWidth': width, 'decodedDuration': duration,
                                         'actualPlayback': True, 'seekAndRange': True, 'downloadSha256': audio_sha,
                                         'transcriptSha256': transcript_sha, 'stoppedOnClose': True, 'absentInEnglish': True})
                    context.close()
        finally:
            browser.close()
    return observations


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lesson-id', required=True); parser.add_argument('--metadata', type=Path, required=True)
    parser.add_argument('--audio-sha256', required=True); parser.add_argument('--transcript-sha256', required=True)
    parser.add_argument('--site', action='append', choices=('https://bud-e.ai', 'https://school.bud-e.ai'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); os.umask(0o077)
    private = Path('/mnt/md3/spirit/bude-podcast-production')
    if (not args.metadata.resolve().is_relative_to(private) or not args.output.resolve().is_relative_to(private) or
            args.output.exists() or not args.output.parent.is_dir()):
        parser.error('Private metadata input and new private output required')
    metadata = json.loads(args.metadata.read_bytes())
    observations = verify(args.site or ['https://bud-e.ai', 'https://school.bud-e.ai'], args.lesson_id,
                          metadata, args.audio_sha256, args.transcript_sha256)
    result = {'schema': 'published-lesson-browser-proof-v1', 'lessonId': args.lesson_id,
              'observations': observations, 'humanListeningReview': False}
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream: json.dump(result, stream, ensure_ascii=False, indent=2)
    print(json.dumps({'browserVerified': True, 'lessonId': args.lesson_id, 'profiles': len(observations), 'output': str(args.output)}))


if __name__ == '__main__': main()
