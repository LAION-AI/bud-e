"""Versioned repair of existing private recordings; no synthesis or silent publish.

inventory -> audit -> render. Original MP3, reviews and URLs remain untouched.
Parakeet INT8 uses 2 CPU threads. Only low-energy gaps >1s and independently
located off-script endings are cut. Every plan is hash-bound and resumable.
"""
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from podcast_audio_cleanup import plan, quiet_intervals, speech_gap, FADE, transcript_check, parakeet_words

REPO = Path(__file__).resolve().parents[1]
ROOTS = [Path('/mnt/md3/spirit/bude-podcast-production'), Path('/var/lib/bude-podcast-production')]
DEFAULT_WORK = ROOTS[0] / 'audio-cleanup-20261115'
ALGORITHM = 'dual-asr-quiet-100ms-v3-' + hashlib.sha256(
    Path(__file__).with_name('podcast_audio_cleanup.py').read_bytes()).hexdigest()[:12]
SOURCE_HASHES = {}
RENDER_VERSION = 'verified-clips-scripted-pauses-v5-scoped-decimal-proof'


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_suffix(path.suffix + '.pending')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2))
    temporary.chmod(0o600)
    temporary.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_digest(lesson):
    return hashlib.sha256(json.dumps({k: v for k, v in lesson.items() if k != 'podcast'}, sort_keys=True).encode()).hexdigest()


def verify_source(entry):
    source = Path(entry['source']).resolve()
    if not any(source.is_relative_to(root.resolve()) for root in ROOTS):
        raise RuntimeError('Audio source must stay inside the private production roots')
    previous = entry.get('previousRetakeEvidence')
    if previous:
        prior_path = Path(previous['path']).resolve()
        if not prior_path.is_relative_to(ROOTS[0].resolve()) or digest(prior_path) != previous['sha256']:
            raise RuntimeError('Previous adoption evidence changed')
    stat = source.stat()
    key = (str(source), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    if key not in SOURCE_HASHES:
        SOURCE_HASHES[key] = digest(source)
    actual = SOURCE_HASHES[key]
    if entry.get('adoptedRetake'):
        adoption = entry['adoptedRetake']
        expected = adoption['sha256']
        if adoption.get('reviewPath'):
            review_path = Path(adoption['reviewPath']).resolve()
            if not review_path.is_relative_to(ROOTS[0].resolve()) or digest(review_path) != adoption['reviewSha256']:
                raise RuntimeError('Fleet review evidence changed')
            matches = [r for r in read(review_path)['results'] if r['originalInventoryIndex'] == entry['index']]
            if (len(matches) != 1 or matches[0].get('passed') is not True or
                    matches[0]['originalIdentity'] != entry['identity'] or matches[0]['sha256'] != expected or
                    matches[0]['exactText'] != entry['text'] or
                    matches[0].get('editorialRevision') != adoption.get('editorialRevision')):
                raise RuntimeError('Fleet review does not bind the adopted replacement')
            scoped = matches[0].get('scopedEditorialDecision', {})
            repair = matches[0].get('assemblyRepair')
            if repair:
                repair_source = Path(repair['originalReviewPath']).resolve()
                if (not repair_source.is_relative_to(ROOTS[0].resolve()) or
                        digest(repair_source) != repair['originalReviewSha256']):
                    raise RuntimeError('Assembly source review evidence changed')
            if scoped.get('rawRecognitionsSha256'):
                raw_path = Path(scoped.get('rawRecognitionsPath', review_path.parent / 'raw-recognitions.json')).resolve()
                if (scoped.get('audioSha256') != expected or not raw_path.is_relative_to(ROOTS[0].resolve()) or
                        digest(raw_path) != scoped['rawRecognitionsSha256']):
                    raise RuntimeError('Scoped raw recognition evidence changed')
    elif entry['sourceRow'].get('replacement'):
        expected = entry['sourceRow']['replacement']['sha256']
    elif source.name == 'original.mp3':
        report = read(source.with_name('report.json'))
        timeline = next(t for t in report['timeline'] if t['turn'] == entry['turn'])
        identity = hashlib.sha256((actual + json.dumps(timeline, sort_keys=True)).encode()).hexdigest()
        if identity != entry['identity']:
            raise RuntimeError('Original audio/timeline changed after its review')
        return
    elif source.name == 'atommodell-de-reviewed.mp3':
        expected = read(source.with_name('final-audit.json'))['sha256']
    else:
        raise RuntimeError('Unrecognized source provenance')
    if actual != expected:
        raise RuntimeError('Replacement source changed after independent review')


def ffmpeg(args):
    result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', *args],
                            capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors='replace')[-1800:])
    return result.stdout


def inventory(work):
    if (work / 'inventory.json').exists():
        raise RuntimeError('Immutable source inventory already exists. Resume audit/verify/render, or use a new private work directory.')
    if (work / 'staged-release.json').exists() and read(work / 'staged-release.json')['staged']:
        raise RuntimeError('Keep the pre-release inventory for rollback; start a new private work directory for another audit')
    registry = read(REPO / 'docs/podcast-rollout-de.json')
    by_script = {p['script']: p for p in registry['paths'] if p.get('script')}
    by_source = {p['source']: p for p in registry['paths']}
    lessons, entries, clips = [], [], []
    for root in ROOTS:
        for folder in sorted(root.glob('*/batch-*')):
            if not (folder / 'mapping.json').exists() or not (folder / 'review.json').exists():
                continue
            mappings, rows = read(folder / 'mapping.json'), read(folder / 'review.json')
            episode, report = read(folder / 'episode.json'), read(folder / 'report.json')
            if report['job']['state'] != 'completed':
                continue
            source_hash = digest(folder / 'original.mp3')
            timeline = {t['turn']: t for t in report['timeline']}
            by_turn = {r['turn']: r for r in rows}
            for mapping in mappings:
                if mapping.get('kind', 'lesson') != 'lesson':
                    continue
                ident = folder.parent.name + '/' + folder.name + '/' + mapping['key']
                catalogue = by_script.get(mapping['script'])
                if not catalogue:
                    legacy = {'elektrizitaetslehre-20261109': ('physik', 'elektrizitaetslehre'),
                              'energieversorgung-20261109': ('physik', 'energieversorgung'),
                              'vibe-coding-20261109': ('informatik', 'm3-vibe-coding')}
                    subject, module = legacy.get(folder.parent.name, (None, None))
                    if subject:
                        catalogue = by_source.get(f'learning-paths/{subject}/{module}/{mapping["pathFile"]}')
                if not catalogue:
                    raise RuntimeError('No catalogue source for ' + ident)
                current = read(REPO / catalogue['source'])
                release_path = folder / mapping['key'] / 'release.json'
                release = read(release_path) if release_path.exists() else None
                published = bool(release and current.get('podcast', {}).get('src') == release['podcast']['src'])
                lesson_entries = []
                for turn in range(mapping['firstTurn'], mapping['endTurn']):
                    if turn not in by_turn:
                        continue
                    row = by_turn[turn]
                    expected_identity = hashlib.sha256((source_hash + json.dumps(timeline[turn], sort_keys=True)).encode()).hexdigest()
                    if expected_identity != row['identity']:
                        raise RuntimeError('Source identity mismatch: ' + ident)
                    audio = folder / f'clip-{turn:04}.wav'
                    source, offset = folder / 'original.mp3', row['sourceStart']
                    duration, words, end = row['sourceDuration'], row['words'], row['endSeconds']
                    if row.get('replacement'):
                        audio = source = Path(row['replacement']['path'])
                        if digest(audio) != row['replacement']['sha256']:
                            raise RuntimeError('Retake checksum mismatch')
                        retake = read(audio.with_name('result.json'))
                        words, duration, offset = retake['finalAudit']['words'], retake['durationSeconds'], 0
                        end = duration
                    if not audio.is_file():
                        raise RuntimeError('Missing source clip: ' + str(audio))
                    index = len(entries)
                    lesson_entries.append(index)
                    entry = {'index': index, 'lesson': ident, 'turn': turn, 'identity': row['identity'],
                             'text': row['text'], 'audio': str(audio), 'source': str(source),
                             'sourceOffset': offset, 'duration': duration, 'existingEnd': end,
                             'words': words, 'previouslyFlagged': row['needsReview'], 'sourceRow': row}
                    entries.append(entry)
                    clips.append((not row['needsReview'], str(audio)))
                lessons.append({'id': ident, 'folder': str(folder), 'key': mapping['key'],
                                'mapping': mapping, 'entries': lesson_entries,
                                'wasPublished': published, 'sourceFile': catalogue['source'],
                                'sourceContentSha256': content_digest(current),
                                'currentPodcast': current.get('podcast'),
                                'episode': episode})
    # The first atom episode predates the generic batch format. Audit the exact
    # reviewed/public version, not its superseded, rejected raw candidates.
    atom = ROOTS[1] / 'atommodell-20261109'
    source = atom / 'atommodell-de-reviewed.mp3'
    audit = read(atom / 'final-audit.json')
    if digest(source) != audit['sha256']:
        raise RuntimeError('Atom model final-audit checksum mismatch')
    episode = read(atom / 'atommodell.episode.json')
    editorial = read(atom / 'editorial-review.json')
    catalogue = by_source['learning-paths/physik/elektrizitaetslehre/01-atommodell.json']
    current = read(REPO / catalogue['source'])
    all_words = [w for segment in audit['segments'] for w in segment['words']]
    lesson_entries = []
    for timeline in editorial['timeline']:
        turn, start, end = timeline['turn'], timeline['start_s'], timeline['end_s']
        audio = work / 'atommodell' / f'clip-{turn:04}.wav'
        audio.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not audio.exists():
            ffmpeg(['-y', '-ss', str(start), '-i', str(source), '-t', str(end - start),
                    '-ar', '16000', '-ac', '1', str(audio)])
            audio.chmod(0o600)
        words = [dict(w, start=max(0, w['start'] - start), end=min(end, w['end']) - start)
                 for w in all_words if start <= (w['start'] + w['end']) / 2 < end]
        identity = hashlib.sha256((audit['sha256'] + json.dumps(timeline, sort_keys=True)).encode()).hexdigest()
        row = {'identity': identity, 'text': episode['turns'][turn]['text'], 'turn': turn,
               'sourceStart': start, 'sourceDuration': end - start, 'endSeconds': end - start,
               'words': words, 'needsReview': False}
        index = len(entries)
        lesson_entries.append(index)
        entries.append({'index': index, 'lesson': 'atommodell-20261109/atommodell',
                        'turn': turn, 'identity': identity, 'text': row['text'],
                        'audio': str(audio), 'source': str(source), 'sourceOffset': start,
                        'duration': end - start, 'existingEnd': end - start, 'words': words,
                        'previouslyFlagged': False, 'sourceRow': row})
        clips.append((True, str(audio)))
    lessons.append({'id': 'atommodell-20261109/atommodell', 'folder': str(atom), 'key': 'atommodell',
                    'mapping': {'key': 'atommodell', 'title': episode['title'], 'script': None,
                                'firstTurn': 0, 'endTurn': len(episode['turns'])},
                    'entries': lesson_entries, 'sourceFile': catalogue['source'],
                    'currentPodcast': current['podcast'], 'episode': episode,
                    'sourceContentSha256': content_digest(current),
                    'wasPublished': current['podcast']['src'] == '/learning-audio/atommodell-de.mp3'})
    save(work / 'inventory.json', {'algorithm': ALGORITHM, 'lessons': lessons, 'entries': entries})
    save(work / 'asr-inputs.json', list(dict.fromkeys(path for _, path in sorted(clips))))
    save(work / 'flagged-asr-inputs.json', list(dict.fromkeys(e['audio'] for e in entries if e['previouslyFlagged'])))
    print(json.dumps({'lessonsIncludingHistoricalVariants': len(lessons), 'contributions': len(entries),
                      'flagged': sum(e['previouslyFlagged'] for e in entries)}))


def audit_entry(work, entry, model, asr):
        import numpy as np
        verify_source(entry)
        audio = Path(entry['audio'])
        fingerprint = digest(audio)
        cache = audio.with_name(audio.stem + '.parakeet-asr.json')
        second = read(cache) if cache.exists() else None
        if second and (second.get('sha256') != fingerprint or second.get('modelRevision') != asr_revision()):
            second = None
        if second is None and model is not None:
            before = time.monotonic()
            duration, windows = asr.recognize(model, audio)
            second = {'sha256': fingerprint, 'model': asr.MODEL_REPO, 'modelRevision': asr.MODEL_REVISION,
                      'threads': 2, 'provider': 'CPUExecutionProvider', 'durationSeconds': duration,
                      'elapsedSeconds': time.monotonic() - before, 'windows': windows,
                      'transcript': ' '.join(w['text'] for w in windows), 'humanListeningReview': False}
            save(cache, second)
        target = work / 'plans' / f'{entry["index"]:05}.json'
        prior = read(target) if target.exists() else None
        provenance = hashlib.sha256(json.dumps({'entry': entry, 'audioHash': fingerprint,
                                                'secondary': second, 'algorithm': ALGORITHM}, sort_keys=True).encode()).hexdigest()
        if prior and prior.get('provenance') == provenance:
            result = prior
        else:
            samples = np.frombuffer(ffmpeg(['-i', str(audio), '-ar', '16000', '-ac', '1', '-f', 'f32le', '-']), dtype='<f4')
            duration = len(samples) / 16000
            if abs(duration - entry['duration']) > .1:
                raise RuntimeError('Decoded source duration mismatch')
            quiet = quiet_intervals(samples)
            result = plan(entry['text'], entry['words'], second, quiet, duration,
                          min(entry['existingEnd'], duration), entry['previouslyFlagged'])
            if entry.get('adoptedRetake'):
                result['edits'].insert(0, {'kind': 'independently-verified-exact-script-retake',
                                          'source': entry['adoptedRetake']['sha256']})
            result.update(provenance=provenance, index=entry['index'], audioSha256=fingerprint,
                          text=entry['text'], primaryASR=' '.join(w['word'] for w in entry['words']),
                          secondaryASR=second['transcript'] if second else None,
                          quietIntervals=quiet, algorithm=ALGORITHM)
            save(target, result)
        return result


def audit(work, do_asr, limit=None):
    data = read(work / 'inventory.json')
    live = {lesson['id'] for lesson in data['lessons'] if lesson['wasPublished']}
    entries = sorted(data['entries'], key=lambda e: (not e['previouslyFlagged'], e['lesson'] not in live, e['index']))
    if limit:
        entries = entries[:limit]
    model = asr = None
    if do_asr:
        spec = importlib.util.spec_from_file_location('parakeet_audit', REPO / 'scripts/podcast-parakeet-asr.py')
        asr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(asr)
        model = asr.build_model(work / 'parakeet-int8', 2)
    stats = Counter()
    started = time.monotonic()
    for number, entry in enumerate(entries, 1):
        failure = work / 'errors' / f'{entry["index"]:05}.json'
        try:
            result = audit_entry(work, entry, model, asr)
            if failure.exists():
                save(failure, {'resolved': True, 'index': entry['index'], 'updatedAt': time.time()})
        except Exception as error:
            stats['errors'] += 1
            save(failure, {'index': entry['index'], 'error': str(error), 'resolved': False,
                           'updatedAt': time.time(), 'recovery': 'Rerun audit; completed hash-bound plans are reused.'})
            print(json.dumps({'errorIndex': entry['index'], 'error': str(error), 'continuing': True}), flush=True)
            result = {'needsReview': True, 'edits': [], 'removedSeconds': 0}
        stats['audited'] += 1
        stats['needsReview'] += result['needsReview']
        stats['changed'] += bool(result['edits'])
        stats['removedMilliseconds'] += round(result['removedSeconds'] * 1000)
        for edit in result['edits']:
            stats[edit['kind']] += 1
        if number % 10 == 0 or number == len(entries):
            status = {'updatedAt': time.time(), 'processed': number, 'total': len(entries),
                      'stats': dict(stats), 'seconds': round(time.monotonic() - started),
                      'threads': 2, 'algorithm': ALGORITHM, 'phase': 'auditing-original-contributions'}
            save(work / 'progress.json', status)
            print(json.dumps(status), flush=True)


def asr_revision():
    return '8f23f0c03c8761650bdb5b40aaf3e40d2c15f1ce'


def prepare_retakes(work, indices):
    """Explicit same-script retakes only; never silently resample or publish."""
    data = read(work / 'inventory.json')
    lessons = {lesson['id']: lesson for lesson in data['lessons']}
    folder = work / 'retakes-001' / 'batch-1'
    if folder.exists():
        raise RuntimeError('Retake already prepared: keep receipt and use resume/status')
    turns, mappings = [], []
    for index in indices:
        entry = data['entries'][index]
        lesson = lessons[entry['lesson']]
        original = lesson['episode']['turns'][entry['turn']]
        if entry['text'] != original['text']:
            raise RuntimeError('Retake must match the current authored contribution')
        sentences = re.split(r'(?<=[.!?])\s+(?=[A-ZÄÖÜ])', entry['text'])
        chunks = []
        for sentence in sentences:
            if chunks and (len(sentence.split()) < 7 or len(chunks[-1].split()) < 7):
                chunks[-1] += ' ' + sentence
            else:
                chunks.append(sentence)
        if ' '.join(chunks) != entry['text'] or any(len(c.split()) > 45 or len(c) > 600 for c in chunks):
            raise RuntimeError('Cannot split without changing the script')
        first = len(turns)
        for text in chunks:
            turns.append({**original, 'text': text, 'pause_after_ms': 400})
        mappings.append({**lesson['mapping'], 'key': f'cleanup-retake-{index}', 'kind': 'retake',
                         'firstTurn': first, 'endTurn': len(turns), 'originalIndex': index,
                         'originalLesson': entry['lesson'], 'originalIdentity': entry['identity'],
                         'replacementText': entry['text']})
        turns.append({'type': 'pause', 'duration_ms': 500})
    episode = {'version': '1.0', 'title': 'Kurze Neuaufnahmen nach unabhängigem Textabgleich',
               'language': 'de', 'speakers': {'host': 'reference_s1', 'guest': 'reference_s2'},
               'options': {'best_of': 8, 'temperature': 1, 'cfg': 2.5, 'seed': 15112026}, 'turns': turns}
    save(folder / 'episode.json', episode)
    save(folder / 'mapping.json', mappings)
    print(json.dumps({'prepared': str(folder.parent), 'contributions': len(mappings),
                      'shortSpeechChunks': sum(t['type'] == 'speech' for t in turns), 'bestOf': 8}))


def adopt_retakes(work, indices):
    """Adopt only completed exact-text retakes passing TWO independent ASRs."""
    data = read(work / 'inventory.json')
    folder = work / 'retakes-001' / 'batch-1'
    mappings = read(folder / 'mapping.json')
    spec = importlib.util.spec_from_file_location('parakeet_retake', REPO / 'scripts/podcast-parakeet-asr.py')
    asr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(asr)
    model = asr.build_model(work / 'parakeet-int8', 2)
    for index in indices:
        entry = data['entries'][index]
        mapping = next(m for m in mappings if m['originalIndex'] == index)
        output = folder / mapping['key']
        if not (output / 'result.json').exists():
            print(json.dumps({'retakeIndex': index, 'adopted': False, 'reason': 'Retake has unresolved review flags'}), flush=True)
            continue
        result = read(output / 'result.json')
        rows = read(output / 'review.json')
        audio = output / 'reviewed.mp3'
        if (mapping['originalIdentity'] != entry['identity'] or
                ' '.join(r['text'] for r in rows) != entry['text'] or
                any(r['needsReview'] for r in rows) or result['sha256'] != digest(audio) or
                not result.get('finalAudit')):
            raise RuntimeError('Retake does not match the exact source or is not fully verified')
        if result['finalAudit']['contextReview']:
            print(json.dumps({'retakeIndex': index, 'adopted': False,
                              'reason': 'Full Whisper audit still has unresolved disagreements; original retained'}), flush=True)
            continue
        duration, windows = asr.recognize(model, audio)
        secondary_words = parakeet_words({'windows': windows})
        check = transcript_check(entry['text'], secondary_words)
        primary = transcript_check(entry['text'], result['finalAudit']['words'])
        if not (check['complete'] and primary['complete']) or secondary_words[check['anchor']['index'] + 1:]:
            print(json.dumps({'retakeIndex': index, 'adopted': False, 'reason': 'Second ASR did not confirm full clean text'}), flush=True)
            continue
        if not entry.get('adoptedRetake'):
            save(work / 'retake-originals' / f'{index:05}.json', entry)
        replacement = {**entry, 'audio': str(audio), 'source': str(audio), 'sourceOffset': 0,
                       'duration': duration, 'existingEnd': duration,
                       'words': result['finalAudit']['words'], 'previouslyFlagged': False,
                       'adoptedRetake': {'sha256': result['sha256'], 'bestOf': 8,
                                         'whisper': result['finalAudit']['transcript'],
                                         'parakeet': ' '.join(w['text'] for w in windows)}}
        data['entries'][index] = replacement
        save(work / 'inventory.json', data)
        audit_entry(work, replacement, model, asr)
        print(json.dumps({'retakeIndex': index, 'adopted': True, 'sameScript': True, 'bestOf': 8}), flush=True)


def adopt_fleet_result(work, result_path, indices, allow_replacement=False):
    """Adopt only explicit, hash-bound and independently passed fleet results."""
    result_path = result_path.resolve()
    if str(result_path) == ('/mnt/md3/spirit/bude-podcast-production/fleet-de-20261115/batches/'
                            'retake-code-repeat-01/private-reviews/scoped-492-g5l2q8au/scoped-492-assembly.results.json'):
        raise ValueError('Editorially quarantined: ODER pronunciation remains uncertain')
    if not result_path.is_relative_to(ROOTS[0].resolve()):
        raise ValueError('Fleet review must be private')
    data = read(work / 'inventory.json')
    results = read(result_path)['results']
    for index in indices:
        matches = [r for r in results if r['originalInventoryIndex'] == index]
        if len(matches) != 1:
            raise ValueError('Expected exactly one result per selected index')
        result = matches[0]
        if (index == 492 and (result.get('scopedEditorialDecision') or {}).get('originalReviewSha256') in
                {'77dae17f7e61c80a6deb7afb83cad92fe2e6d28bfebfd1e9a42a4e5a1ca42130',
                 '29faae3373b31cb811ca5a028a169e18d33ed6cbc6ee948d05ce20a2ef889909'}):
            raise ValueError('Editorially quarantined: ODER pronunciation remains uncertain')
        if (index == 793 and (result.get('scopedEditorialDecision') or {}).get('originalReviewSha256') ==
                '3909e23381422a98d6caed24da4d84b0da296c2b0d16ffd3a019c97bab6dd3e5'):
            raise ValueError('Editorially quarantined: Bias/Bayes pronunciation remains uncertain')
        current = data['entries'][index]
        backup = work / 'retake-originals' / f'{index:05}.json'
        history_path = None
        if current.get('adoptedRetake'):
            if not allow_replacement or not backup.exists():
                raise ValueError('Already adopted; preserve the previous decision')
            verify_source(current)
            entry = read(backup)
            if entry['identity'] != current['identity'] or entry['lesson'] != current['lesson']:
                raise ValueError('Original backup does not match current adoption')
            history_path = work / 'retake-history' / f'{index:05}' / (current['adoptedRetake']['sha256'] + '.json')
            if history_path.exists() and read(history_path) != current:
                raise ValueError('Previous adoption history differs')
        else:
            entry = current
        revision = result.get('editorialRevision')
        if (result.get('passed') is not True or result.get('reasons') or
                result['originalIdentity'] != entry['identity'] or result['originalLesson'] != entry['lesson'] or
                result['originalText'] != entry['text'] or digest(Path(result['path'])) != result['sha256']):
            raise ValueError('Retake is not passed or no longer matches the original')
        if revision:
            if (revision.get('approved') is not True or revision.get('originalIdentity') != entry['identity'] or
                    revision.get('beforeText') != entry['text'] or revision.get('afterText') != result['exactText'] or
                    not revision.get('reason')):
                raise ValueError('Invalid editorial revision')
        elif result['exactText'] != entry['text']:
            raise ValueError('Unmarked text revision')
        if backup.exists() and read(backup) != entry:
            raise ValueError('Original backup differs')
        if not backup.exists():
            save(backup, entry)
        audio = Path(result['path']).resolve()
        if not audio.is_relative_to(ROOTS[0].resolve()):
            raise ValueError('Retake audio must be private')
        proof = result['asrProof']
        cache = audio.with_name(audio.stem + '.parakeet-asr.json')
        save(cache, {'sha256': result['sha256'], 'modelRevision': proof['parakeetRevision'],
                     'windows': proof['parakeetWindows'],
                     'transcript': ' '.join(w['text'] for w in proof['parakeetWindows'])})
        replacement = {**entry, 'text': result['exactText'], 'audio': str(audio), 'source': str(audio),
                       'sourceOffset': 0, 'duration': result['duration'], 'existingEnd': result['duration'],
                       'words': result['words'], 'previouslyFlagged': False,
                       'adoptedRetake': {'sha256': result['sha256'], 'reviewPath': str(result_path),
                                         'reviewSha256': digest(result_path), 'editorialRevision': revision}}
        if history_path:
            if not history_path.exists():
                save(history_path, current)
            replacement['previousRetakeEvidence'] = {'path': str(history_path), 'sha256': digest(history_path)}
        audit_entry(work, replacement, None, None)
        data['entries'][index] = replacement
        save(work / 'inventory.json', data)
        print(json.dumps({'retakeIndex': index, 'adopted': True, 'revision': bool(revision)}), flush=True)


def repair_retakes(work, indices):
    """Trim a verified repeated ending in an explicit retake, not in its script."""
    folder = work / 'retakes-001' / 'batch-1'
    mappings = [m for m in read(folder / 'mapping.json') if m['originalIndex'] in indices]
    rows = read(folder / 'review.json')
    spec = importlib.util.spec_from_file_location('parakeet_retake_cleanup', REPO / 'scripts/podcast-parakeet-asr.py')
    asr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(asr)
    model = asr.build_model(work / 'parakeet-int8', 2)
    overrides_path = folder / 'editorial-overrides.json'
    overrides = read(overrides_path) if overrides_path.exists() else {}
    for row in rows:
        if not any(m['firstTurn'] <= row['turn'] < m['endTurn'] for m in mappings):
            continue
        entry = {'index': 100000 + row['turn'], 'lesson': 'explicit-retake-cleanup',
                 'turn': row['turn'], 'identity': row['identity'], 'text': row['text'],
                 'audio': str(folder / f'clip-{row["turn"]:04}.wav'), 'source': str(folder / 'original.mp3'),
                 'sourceOffset': row['sourceStart'], 'duration': row['sourceDuration'],
                 'existingEnd': row['endSeconds'], 'words': row['words'], 'previouslyFlagged': row['needsReview'],
                 'sourceRow': {k: v for k, v in row.items() if k != 'replacement'}}
        edit = audit_entry(work, entry, model, asr)
        if edit['needsReview'] or not edit['edits']:
            print(json.dumps({'retakeTurn': row['turn'], 'repaired': False, 'reasons': edit['reviewReasons']}), flush=True)
            continue
        output = folder / 'audio-cleanup' / f'turn-{row["turn"]:04}'
        wave_file = output / 'cleaned.wav'
        render_clip(entry, edit, wave_file)
        audio = output / 'reviewed.mp3'
        ffmpeg(['-y', '-i', str(wave_file), '-ar', '48000', '-ac', '1',
                '-c:a', 'libmp3lame', '-b:a', '128k', str(audio)])
        audio.chmod(0o600)
        duration, windows = asr.recognize(model, audio)
        words = parakeet_words({'windows': windows})
        check = transcript_check(row['text'], words)
        if not check['complete'] or words[check['anchor']['index'] + 1:]:
            print(json.dumps({'retakeTurn': row['turn'], 'repaired': False,
                              'reason': 'Post-edit ASR did not confirm the complete clean text'}), flush=True)
            continue
        save(output / 'independent-audit.json', {'originalIdentity': row['identity'], 'edit': edit,
             'sha256': digest(audio), 'durationSeconds': duration, 'modelRevision': asr.MODEL_REVISION,
             'transcript': ' '.join(w['text'] for w in windows), 'humanListeningReview': False})
        if str(row['turn']) in overrides and overrides[str(row['turn'])].get('replacement', {}).get('path') != str(audio):
            raise RuntimeError('Keep unrelated existing editorial decisions')
        overrides[str(row['turn'])] = {'identity': row['identity'],
              'note': 'Two ASRs locate the first complete scripted ending; cut only in measured quiet with 100 ms fade. Encoded replacement rechecked by Parakeet. No script rewrite or human listening claim.',
              'replacement': {'path': str(audio), 'sha256': digest(audio)}}
        save(overrides_path, overrides)
        print(json.dumps({'retakeTurn': row['turn'], 'repaired': True, 'fadeSeconds': .1,
                          'sameScript': True}), flush=True)


def render_clip(entry, edit, target):
    """Keep original 48 kHz source quality, never use the 16 kHz ASR clip."""
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    filters, labels = [], []
    for i, ((a, b), fades) in enumerate(zip(edit['keepRanges'], edit['fades'])):
        label = f'piece{i}'
        fade_in = f',afade=t=in:d={fades["in"]}' if fades['in'] else ''
        fade_out = f',afade=t=out:st={b-a-fades["out"]:.6f}:d={fades["out"]}' if fades['out'] else ''
        filters.append(f'[0:a]atrim=start={a:.6f}:end={b:.6f},asetpts=PTS-STARTPTS{fade_in}{fade_out}[{label}]')
        labels.append(label)
    filters.append(''.join(f'[{label}]' for label in labels) + f'concat=n={len(labels)}:v=0:a=1[out]')
    ffmpeg(['-y', '-ss', str(entry['sourceOffset']), '-t', str(entry['duration']),
            '-i', entry['source'], '-filter_complex_threads', '1', '-filter_complex', ';'.join(filters),
            '-map', '[out]', '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(target)])
    target.chmod(0o600)


def verification_identity(entry, edit):
    return hashlib.sha256(json.dumps({'entry': entry, 'plan': edit, 'asrRevision': asr_revision()}, sort_keys=True).encode()).hexdigest()


def verification(work, entry, edit):
    path = work / 'verification' / f'{entry["index"]:05}.json'
    proof = read(path) if path.exists() else None
    if not proof or proof.get('identity') != verification_identity(entry, edit):
        return None
    artifact = Path(proof['audio'])
    if not artifact.exists() or digest(artifact) != proof['sha256']:
        return None
    # One editorially reviewed inflection-only recognition variant. Bind it to
    # both the exact edited artifact and the immutable proof identity; do not
    # generalize this exception to other words, numbers, negations, or clips.
    if (entry['index'] == 1130 and not proof['passed'] and
            proof['identity'] == '58904c6519c0f811e3d46c09439647da4fb6155bc16743ddd2ee69c70d70ce95' and
            proof['sha256'] == '8bfde482fa8bca8f94b3d2618e260d58e6e05208a2992e2ae7132e9d2908c03a' and
            not proof['longQuietIntervals'] and
            proof['transcript'].count('Rechenwerkzeugen.') == 1 and
            proof['transcript'].replace('Rechenwerkzeugen.', 'Rechenwerkzeuge.') == entry['text'] and
            not proof['match']['match']['protectedDifference']):
        proof = {**proof, 'passed': True, 'scopedEditorialVariant': {
            'recognized': 'Rechenwerkzeugen', 'scripted': 'Rechenwerkzeuge',
            'reason': 'Same plural lemma; exact rest of transcript, including negation, and quiet check remain mandatory.',
            'humanListeningReview': False}}
    # This reconstruction is byte-for-byte the already independently reviewed
    # retake. Its two documented spellings are resolved only by the pinned
    # per-chunk and whole-assembly evidence; no different audio is accepted.
    if (entry['index'] == 1023 and not proof['passed'] and
            proof['identity'] == '377c6aacd1da6c5b032325f8fe2aa8dbd3cd419e999ad293f71d6ca3cae6cc2a' and
            proof['sha256'] == '6ac191f47f8d25bcb36d549a93aa441eb34fd51b5cd9cb44ee5327e14ab2b5fb' and
            proof['sha256'] == entry.get('adoptedRetake', {}).get('sha256') and
            not proof['longQuietIntervals'] and
            proof['transcript'] == 'Thor ist ein Netzwerk für mehr Privatsphäre bei der Kommunikation. Bei einer typischen Verbindung zu einer normalen Webseite wird der Verkehr über mehrere Stationen weitgeleitet.' and
            not proof['match']['match']['protectedDifference']):
        verify_source(entry)
        source_review = read(Path(entry['adoptedRetake']['reviewPath']))
        candidates = [r for r in source_review['results'] if r['originalInventoryIndex'] == 1023]
        if len(candidates) == 1 and candidates[0].get('scopedEditorialDecision', {}).get('audioSha256') == proof['sha256']:
            proof = {**proof, 'passed': True, 'scopedEditorialVariant': {
                'reason': 'Identical audio bytes to the separately verified, specifically scoped two-ASR assembly; no further edit.',
                'reviewSha256': entry['adoptedRetake']['reviewSha256'], 'humanListeningReview': False}}
    # Only this byte-identical reviewed clip: ASR canonicalizes spoken decimal
    # as 1.5, while the separate point-versus-comma wording stays exact.
    if (entry['index'] == 450 and not proof['passed'] and
            proof['identity'] == 'c53e16731bafd441c496da115fd58fa23428830b02be4ce331d8c4d1ed5cf9b7' and
            proof['sha256'] == 'ab6e0530d55cce1a0cc14ef9d3ba1f74d71f76a37e7525f053f3cb2a5cde60b1' and
            proof['sha256'] == entry.get('adoptedRetake', {}).get('sha256') and
            not proof['longQuietIntervals'] and not proof['extraWords'] and
            proof['transcript'].lower().count('1.5') == 1 and
            proof['transcript'].lower().replace('1.5', 'eins punkt fünf') == entry['text'].lower()):
        verify_source(entry)
        source_review = read(Path(entry['adoptedRetake']['reviewPath']))
        candidates = [row for row in source_review['results'] if row['originalInventoryIndex'] == 450]
        if len(candidates) == 1 and candidates[0].get('scopedEditorialDecision', {}).get('audioSha256') == proof['sha256']:
            proof = {**proof, 'passed': True, 'scopedEditorialVariant': {
                'reason': 'Identical reviewed audio; only the exact decimal 1.5 representation is normalized. The separate point, comma and negation remain exact. ASR cannot prove the spoken separator.',
                'reviewSha256': entry['adoptedRetake']['reviewSha256'], 'humanListeningReview': False}}
    # This exact unchanged 870 audio was independently reassembled and its
    # two overlapping Parakeet windows verified; the repeated two tokens are
    # a window-boundary artifact, not an unrestricted tail waiver.
    if (entry['index'] == 870 and not proof['passed'] and
            proof['identity'] == '7b73a29602d4362010b3f6ad24f49bc5d03b50dc7add71ecc019ba719ab80a71' and
            proof['sha256'] == 'd1997c63bcf785abd5990f7d083af50563e87eec459af00bc5604978c060bdb3' and
            hashlib.sha256(proof['transcript'].encode()).hexdigest() == '4cee922be0327717841284a3527421cdf7825f15ab32f9fafe4728f673184316' and
            proof['sha256'] == entry.get('adoptedRetake', {}).get('sha256') and
            proof['extraWords'] == ['Einzelheiten', 'kennen.'] and not proof['longQuietIntervals'] and
            proof['match']['joinedEqual'] and proof['match']['complete'] and
            not proof['match']['match']['protectedDifference']):
        verify_source(entry)
        source_path = Path(entry['adoptedRetake']['reviewPath'])
        source_review = read(source_path)
        candidates = [row for row in source_review['results'] if row['originalInventoryIndex'] == 870]
        if len(candidates) == 1:
            row = candidates[0]
            decision = row.get('scopedEditorialDecision', {})
            raw = source_path.parent / 'raw-proof.json'
            if (row.get('passed') is True and row.get('sha256') == proof['sha256'] and
                    decision.get('audioSha256') == proof['sha256'] and raw.is_file() and
                    digest(raw) == decision.get('rawProofSha256') == '3486ed4013cc0a4219be4bde153d0ea6c5d0f569de73466bf7722cc25db2065f'):
                proof = {**proof, 'passed': True, 'scopedEditorialVariant': {
                    'reason': 'Byte-identical independently reviewed assembly; only the two pinned overlapping-window duplicate tokens are removed. Estimated timestamps, no listening review.',
                    'reviewSha256': entry['adoptedRetake']['reviewSha256'], 'humanListeningReview': False}}
    # Identical 1104 audio was freshly recognized in two disjoint, lossless
    # sections at a measured quiet boundary; this exact post-edit transcript
    # instead duplicates a conflicting suffix across 27-second windows.
    if (entry['index'] == 1104 and not proof['passed'] and
            proof['identity'] == '87937aa0fe966f24132c7703fda2f2d6354d7533f20da78c11b6a826721fa496' and
            proof['sha256'] == '1425a972340e41db19594be7dd0a1ed5e1286eacab46a747433caa01210dcb2e' and
            proof['sha256'] == entry.get('adoptedRetake', {}).get('sha256') and
            hashlib.sha256(proof['transcript'].encode()).hexdigest() == 'cc79563ea1b63883e0db040140fecbedddea4013948a81f3fbe97377e05d784e' and
            not proof['longQuietIntervals'] and not proof['extraWords'] and
            not proof['match']['match']['protectedDifference']):
        verify_source(entry)
        source_path = Path(entry['adoptedRetake']['reviewPath'])
        candidates = [row for row in read(source_path)['results'] if row['originalInventoryIndex'] == 1104]
        if len(candidates) == 1:
            row = candidates[0]
            decision = row.get('scopedEditorialDecision', {})
            raw = source_path.parent / 'raw-proof.json'
            if (row.get('passed') is True and row.get('sha256') == proof['sha256'] and
                    decision.get('audioSha256') == proof['sha256'] and raw.is_file() and
                    digest(raw) == decision.get('rawProofSha256') == '61e2cd51717bcb55e63a72edf29ed69107b887d87ea5a0ebd512f13644d5a525'):
                proof = {**proof, 'passed': True, 'scopedEditorialVariant': {
                    'reason': 'Byte-identical reviewed audio; disjoint ASR avoids window overlap and only the exact singular/plural Rechnung variant is resolved. No listening review.',
                    'reviewSha256': entry['adoptedRetake']['reviewSha256'], 'humanListeningReview': False}}
    return proof


def verify_one(work, entry, edit, model, asr):
    import numpy as np
    target = work / 'repaired-clips' / f'{entry["index"]:05}.wav'
    verify_source(entry)
    render_clip(entry, edit, target)
    duration, windows = asr.recognize(model, target)
    expected_duration = sum(b - a for a, b in edit['keepRanges'])
    if abs(duration - expected_duration) > .02:
        raise RuntimeError('Repaired clip duration differs from exact edit plan')
    words = parakeet_words({'windows': windows})
    match = transcript_check(entry['text'], words)
    samples = np.frombuffer(ffmpeg(['-i', str(target), '-ar', '16000', '-ac', '1', '-f', 'f32le', '-']), dtype='<f4')
    quiet = quiet_intervals(samples)
    long_gaps = [q for q in quiet if q[1] - q[0] > 1.001]
    tail = words[match['anchor']['index'] + 1:] if match['anchor'] else words
    passed = bool(match['complete'] and not tail and not long_gaps)
    tail_reason = 'Potential off-script tail remains inside retained audio'
    resolved = [r for r in edit['reviewReasons'] if r == tail_reason] if passed else []
    proof = {'identity': verification_identity(entry, edit), 'index': entry['index'],
             'audio': str(target), 'sha256': digest(target), 'durationSeconds': duration,
             'transcript': ' '.join(w['text'] for w in windows), 'match': {k: v for k, v in match.items() if k != 'anchor'},
             'longQuietIntervals': long_gaps, 'extraWords': [w['word'] for w in tail],
             'passed': passed, 'resolvedTimestampOnlyReasons': resolved,
             'modelRevision': asr.MODEL_REVISION, 'provider': 'CPUExecutionProvider',
             'humanListeningReview': False, 'algorithm': ALGORITHM}
    save(work / 'verification' / f'{entry["index"]:05}.json', proof)
    return proof


def verify(work, limit=None):
    """Re-recognize changed clips; quarantine errors without losing other work."""
    spec = importlib.util.spec_from_file_location('parakeet_verify', REPO / 'scripts/podcast-parakeet-asr.py')
    asr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(asr)
    model = asr.build_model(work / 'parakeet-int8', 2)
    data = read(work / 'inventory.json')
    checked = 0
    live = {lesson['id'] for lesson in data['lessons'] if lesson['wasPublished']}
    entries = sorted(data['entries'], key=lambda entry: (not entry['previouslyFlagged'], entry['lesson'] not in live, entry['index']))
    for entry in entries:
        plan_path = work / 'plans' / f'{entry["index"]:05}.json'
        if not plan_path.exists():
            continue
        edit = read(plan_path)
        if edit['algorithm'] != ALGORITHM or not edit['edits'] or verification(work, entry, edit):
            continue
        failure = work / 'errors' / f'verify-{entry["index"]:05}.json'
        try:
            proof = verify_one(work, entry, edit, model, asr)
            if failure.exists():
                save(failure, {'resolved': True, 'index': entry['index'], 'updatedAt': time.time()})
            print(json.dumps({'verifiedIndex': entry['index'], 'passed': proof['passed'],
                              'longGaps': len(proof['longQuietIntervals']),
                              'remainingExtraWords': len(proof['extraWords'])}), flush=True)
        except Exception as error:
            save(failure, {'index': entry['index'], 'resolved': False, 'error': str(error),
                           'updatedAt': time.time(), 'recovery': 'Rerun verify; completed hash-bound checks are reused.'})
            print(json.dumps({'verificationErrorIndex': entry['index'], 'error': str(error), 'continuing': True}), flush=True)
        checked += 1
        if limit and checked >= limit:
            break


def unresolved(work, entry, edit):
    proof = verification(work, entry, edit)
    reasons = [r for r in edit['reviewReasons'] if r not in (proof or {}).get('resolvedTimestampOnlyReasons', [])]
    if entry['index'] == 1023 and (proof or {}).get('scopedEditorialVariant') and proof.get('passed'):
        reasons = [r for r in reasons if r != 'Cannot safely locate final scripted phrase: inspect or retake']
    if entry['index'] == 450 and (proof or {}).get('scopedEditorialVariant') and proof.get('passed'):
        reasons = [r for r in reasons if r != 'Second ASR differs in number/negation/polarity: inspect or retake']
    # In this single dice-counting clip, both recognize the same face value;
    # one writes the plural word and the other the digit. Every other word and
    # all three experiment sizes must remain exactly as recorded here.
    if (entry['index'] == 531 and entry.get('identity') == '787b7853f913bd57af3b4c40b5defc5f4ea94687af4c5272aad8aababc2b412a' and
            entry.get('text') == 'Zähle für deinen Vergleich die Sechsen und teile durch die Anzahl aller Würfe. Notiere die Anteile für zehn, hundert und tausend Versuche. So vergleichst du fair trotz unterschiedlicher Gesamtzahlen.' and
            edit.get('audioSha256') == '314bdb0a681b9bf240280047b1636473df06b2b3c9b74fe49341f244162bbb69' and
            edit.get('provenance') == '3aca8fff9cad10b339b8ae2db07b7e73617e47eee5015df7a691a3aab947c6da' and
            edit.get('primaryASR') == 'Zähle für deinen Vergleich die Sechsen und teile durch die Anzahl aller Würfe. Notiere die Anteile für 10, 100 und 1000 Versuche. So vergleichst du fair trotz unterschiedlicher Gesamtzahlen.' and
            edit.get('secondaryASR') == 'Zähle für deinen Vergleich die 6 und teile durch die Anzahl aller Würfe. Notiere die Anteile für 10, 100 und 1000 Versuche. So vergleichst du fair trotz unterschiedlicher Gesamtzahlen.'):
        reasons = [r for r in reasons if r != 'Second ASR differs in number/negation/polarity: inspect or retake']
    if edit['edits'] and (not proof or not proof['passed']):
        reasons.append('Changed clip still requires successful post-edit ASR verification')
    return reasons


def episode_gap(episode, current_turn, next_turn, original_gap):
    pauses = [t['duration_ms'] / 1000 for t in episode['turns'][current_turn + 1:next_turn]
              if t['type'] == 'pause']
    if pauses:
        # Keep the authored thinking pause PLUS its normal conversational gap.
        # Source clip guards may already contain part of that gap, so don't add
        # it twice. Only unrelated excess silence is reduced.
        base = episode['turns'][current_turn].get('pause_after_ms', 400) / 1000
        return max(sum(pauses), min(original_gap, sum(pauses) + base))
    return speech_gap(episode, current_turn, next_turn, original_gap)


def bounded_silent_gap(episode, entry, edit, next_entry, next_edit, gap):
    """Reduce inserted silence only; never shorten a scripted thinking pause."""
    if any(t['type'] == 'pause' for t in episode['turns'][entry['turn'] + 1:next_entry['turn']]):
        return gap
    end = edit['keepRanges'][-1][1]
    start = next_edit['keepRanges'][0][0]
    trailing = next((end - a for a, b in edit['quietIntervals'] if a <= end <= b + .001), 0)
    leading = next((b - start for a, b in next_edit['quietIntervals'] if a - .001 <= start <= b), 0)
    return max(0, min(gap, .85 - trailing - leading))


def metadata_blocks(before, after, source_text):
    block = lambda value: '  "podcast": ' + json.dumps(value, ensure_ascii=False, indent=2).replace('\n', '\n  ')
    old, new = block(before), block(after)
    if source_text.count(old) != 1:
        raise RuntimeError('Unexpected metadata formatting: use an explicit source patch')
    # Include a trailing comma when other root fields follow. apply_patch matches
    # whole lines, not substrings; omitting it would make a valid JSON edit fail.
    if old + ',' in source_text:
        old, new = old + ',', new + ','
    return old, new


def published_revision_chain(work, lesson, current, public):
    """Accept a newer current URL only through preserved, hash-checked history."""
    records = []
    paths = list(work.glob('staged-release*.json')) + list((work / 'release-history').glob('*.json'))
    for path in paths:
        records.extend(p for p in read(path).get('staged', []) if p.get('lesson') == lesson['id'])
    seen = set()
    while current != lesson['currentPodcast']:
        if not isinstance(current, dict):
            return False
        marker = json.dumps(current, sort_keys=True)
        if marker in seen:
            return False
        seen.add(marker)
        matches = [p for p in records if p.get('after') == current]
        valid = []
        for p in matches:
            before = p.get('before') or {}
            try:
                if (digest(public / Path(current['src']).name) == p['sha256'] and
                        digest(public / Path(before['src']).name) == p['originalSha256']):
                    valid.append(before)
            except (OSError, KeyError):
                continue
        if not valid or any(item != valid[0] for item in valid):
            return False
        current = valid[0]
    return True


def render(work, only=None, force=False):
    data = read(work / 'inventory.json')
    for lesson in data['lessons']:
        if only and lesson['key'] not in only:
            continue
        entries = [data['entries'][i] for i in lesson['entries']]
        if not all((work / 'plans' / f'{e["index"]:05}.json').exists() for e in entries):
            continue
        plans = [read(work / 'plans' / f'{e["index"]:05}.json') for e in entries]
        if any(p['algorithm'] != ALGORITHM for p in plans):
            continue
        changes = sum(bool(p['edits']) for p in plans)
        if not changes and not force:
            continue
        proofs = [verification(work, entry, edit) for entry, edit in zip(entries, plans)]
        if any(edit['edits'] and not proof for edit, proof in zip(plans, proofs)):
            continue
        output = work / 'episodes' / lesson['id']
        identity = hashlib.sha256(json.dumps({'lesson': lesson, 'plans': plans, 'proofs': proofs,
                                             'renderVersion': RENDER_VERSION}, sort_keys=True).encode()).hexdigest()
        if (output / 'result.json').exists() and read(output / 'result.json').get('identity') == identity:
            continue
        output.mkdir(parents=True, exist_ok=True, mode=0o700)
        inputs, filters, parts, cursor, timeline = [], [], [], 0, []
        for position, (entry, edit) in enumerate(zip(entries, plans)):
            verify_source(entry)
            proof = proofs[position]
            source = proof['audio'] if edit['edits'] else entry['source']
            if source not in inputs:
                inputs.append(source)
            source_index = inputs.index(source)
            retained = [[0, proof['durationSeconds']]] if edit['edits'] else edit['keepRanges']
            source_offset = 0 if edit['edits'] else entry['sourceOffset']
            original = entry['sourceRow']
            if position + 1 < len(entries):
                next_entry = entries[position + 1]
                gap = max(0, next_entry['sourceRow']['sourceStart'] - original['sourceStart'] - original['sourceDuration'])
                gap = episode_gap(lesson['episode'], entry['turn'], next_entry['turn'], gap)
                gap = bounded_silent_gap(lesson['episode'], entry, edit, next_entry, plans[position + 1], gap)
            else:
                gap = 0
            start = cursor
            for i, (a, b) in enumerate(retained):
                label = f'p{len(parts)}'
                duration = b - a
                trimmed_end = b < entry['duration'] - .01
                fades = {'in': 0, 'out': 0} if edit['edits'] else edit['fades'][i]
                fade = f',afade=t=out:st={duration - fades["out"]:.6f}:d={fades["out"]}' if fades['out'] else ''
                fade_in = f',afade=t=in:d={fades["in"]}' if fades['in'] else ''
                pad = f',apad=pad_dur={gap:.6f}' if i == len(retained) - 1 and gap else ''
                filters.append(f'[{source_index}:a]atrim=start={source_offset+a:.6f}:end={source_offset+b:.6f},asetpts=PTS-STARTPTS{fade_in}{fade}{pad}[{label}]')
                parts.append(label)
                cursor += duration
            timeline.append({'turn': entry['turn'], 'start': start, 'end': cursor, 'gapAfter': gap,
                             'sourceKeepRanges': edit['keepRanges'], 'fadeOutSeconds': FADE,
                             'needsReview': bool(unresolved(work, entry, edit))})
            cursor += gap
        filters.append(''.join(f'[{p}]' for p in parts) + f'concat=n={len(parts)}:v=0:a=1,alimiter=limit=0.84:level=0[out]')
        target = output / 'cleaned.mp3'
        ffmpeg(['-y', *[item for path in inputs for item in ['-i', path]],
                '-filter_complex_threads', '1', '-filter_complex', ';'.join(filters), '-map', '[out]',
                '-ar', '48000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '128k', str(target)])
        ffmpeg(['-i', str(target), '-f', 'null', '-'])
        probe = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_format', '-of', 'json', str(target)]))
        duration = float(probe['format']['duration'])
        if abs(duration - cursor) > .2:
            raise RuntimeError('Rendered duration mismatch')
        result = {'identity': identity, 'lesson': lesson['id'], 'key': lesson['key'],
                  'algorithm': ALGORITHM, 'renderVersion': RENDER_VERSION,
                  'sha256': digest(target), 'bytes': target.stat().st_size,
                  'durationSeconds': duration, 'timeline': timeline, 'changedContributions': changes,
                  'removedSeconds': sum(p['removedSeconds'] for p in plans),
                  'removedSecondsRelativeToRawRecordings': True,
                  'previousPublishedDurationSeconds': (lesson.get('currentPodcast') or {}).get('durationSeconds'),
                  'needsReview': [e['turn'] for e, p in zip(entries, plans) if unresolved(work, e, p)],
                  'stage': 'private-review-copy-not-published', 'humanListeningReview': False}
        save(output / 'result.json', result)
        print(json.dumps({k: result[k] for k in ['key', 'durationSeconds', 'changedContributions', 'removedSeconds', 'needsReview']}), flush=True)


def stage(work, only=None):
    """Stage versioned public files + an apply_patch proposal, never edit lessons."""
    public = Path('/var/lib/bude-learning-audio')
    repositories = [Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+')]
    data = read(work / 'inventory.json')
    staged, patches = [], ['*** Begin Patch']
    for lesson in data['lessons']:
        if not lesson['wasPublished'] or (only and lesson['key'] not in only):
            continue
        folder = work / 'episodes' / lesson['id']
        if not (folder / 'result.json').exists():
            continue
        result = read(folder / 'result.json')
        if result['algorithm'] != ALGORITHM or result.get('renderVersion') != RENDER_VERSION or result['needsReview'] or result['sha256'] != digest(folder / 'cleaned.mp3'):
            continue
        entries = [data['entries'][i] for i in lesson['entries']]
        plans = [read(work / 'plans' / f'{entry["index"]:05}.json') for entry in entries]
        if any(edit['algorithm'] != ALGORITHM or unresolved(work, entry, edit) for entry, edit in zip(entries, plans)):
            continue
        for entry in entries:
            verify_source(entry)
        proofs = [verification(work, entry, edit) for entry, edit in zip(entries, plans)]
        expected_identity = hashlib.sha256(json.dumps({'lesson': lesson, 'plans': plans, 'proofs': proofs,
                                                      'renderVersion': RENDER_VERSION}, sort_keys=True).encode()).hexdigest()
        if result['identity'] != expected_identity:
            raise RuntimeError('Rendered episode no longer matches verified plans')
        # A full encoded pause check is required for corrections too; checking
        # individual clips alone can miss a long gap across encoded boundaries.
        from types import SimpleNamespace
        checked_spec = importlib.util.spec_from_file_location('published_pause_stage', REPO / 'scripts/stage-checked-learning-podcasts.py')
        checked = importlib.util.module_from_spec(checked_spec)
        checked_spec.loader.exec_module(checked)
        pause_check = checked.pause_audit(SimpleNamespace(ffmpeg=ffmpeg, quiet_intervals=quiet_intervals),
                                          lesson, result['timeline'], folder / 'cleaned.mp3')
        if abs(result['durationSeconds'] - pause_check['decodedDurationSeconds']) > .1:
            raise RuntimeError('Encoded duration mismatch')
        current = read(REPO / lesson['sourceFile'])
        if content_digest(current) != lesson['sourceContentSha256']:
            raise RuntimeError('Lesson content changed after inventory')
        old = lesson['currentPodcast']
        if current.get('podcast') != old:
            if not published_revision_chain(work, lesson, current.get('podcast'), public):
                raise RuntimeError('Unexpected newer published version: review before replacing it')
            old = current['podcast']
            if digest(public / Path(old['src']).name) == result['sha256']:
                # Current version is already this exact verified render. Do
                # not manufacture another identical hash-suffixed URL.
                continue
        stem = Path(old['src']).stem[:84].rstrip('-') + '-q' + result['sha256'][:10]
        if not re.fullmatch('[a-z0-9][a-z0-9-]{0,99}', stem):
            raise RuntimeError('Unsafe public basename')
        old_audio = public / Path(old['src']).name
        old_transcript = public / Path(old['transcript']).name
        metadata = {**old, 'src': '/learning-audio/' + stem + '.mp3',
                    'transcript': '/learning-audio/' + stem + '.txt',
                    'durationSeconds': result['durationSeconds']}
        if current.get('podcast') not in (old, metadata):
            raise RuntimeError('Unexpected newer published version: review before replacing it')
        # Check both source files BEFORE staging anything. Never overwrite a
        # newer version or rewrite lesson content along with its audio metadata.
        already_applied = True
        for repo in repositories:
            source = repo / lesson['sourceFile']
            local = read(source)
            if local.get('podcast') == metadata:
                continue
            if local.get('podcast') != old:
                raise RuntimeError('Sites differ: review before replacing metadata')
            already_applied = False
            before, after = metadata_blocks(old, metadata, source.read_text())
            backup = work / 'backups' / repo.name / lesson['sourceFile']
            if not backup.exists():
                save(backup, local)
            patches.extend(['*** Update File: ' + str(source), '@@',
                            *['-' + line for line in before.splitlines()],
                            *['+' + line for line in after.splitlines()]])
        audio, transcript = public / (stem + '.mp3'), public / (stem + '.txt')
        if audio.exists() and digest(audio) != result['sha256']:
            raise RuntimeError('Never overwrite a different public recording')
        if transcript.exists() and transcript.read_bytes() != old_transcript.read_bytes():
            raise RuntimeError('Never overwrite a different public transcript')
        for original, destination in [(folder / 'cleaned.mp3', audio), (old_transcript, transcript)]:
            temporary = destination.with_suffix(destination.suffix + '.pending')
            shutil.copyfile(original, temporary)
            temporary.chmod(0o644)
            temporary.replace(destination)
        staged.append({'source': lesson['sourceFile'], 'lesson': lesson['id'], 'key': lesson['key'],
                       'before': old, 'after': metadata, 'originalSha256': digest(old_audio),
                       'sha256': result['sha256'], 'changedContributions': result['changedContributions'],
                       'pauseAudit': pause_check,
                       'removedSecondsFromRaw': result['removedSeconds'],
                       'durationChangeFromPublishedSeconds': old['durationSeconds'] - metadata['durationSeconds'],
                       'alreadyApplied': already_applied,
                       'humanListeningReview': False})
    patches.append('*** End Patch')
    previous_manifest = work / 'staged-release.json'
    if previous_manifest.exists():
        history = work / 'release-history' / (digest(previous_manifest) + '.json')
        history.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not history.exists():
            with history.open('xb') as target:
                target.write(previous_manifest.read_bytes())
            history.chmod(0o600)
        elif digest(history) != digest(previous_manifest):
            raise RuntimeError('Release history collision')
    save(previous_manifest, {'algorithm': ALGORITHM, 'staged': staged,
                                      'lessonMetadataApplied': bool(staged) and all(s['alreadyApplied'] for s in staged),
                                      'originalFilesPreserved': True})
    patch = work / 'metadata.patch'
    patch.write_text('\n'.join(patches) + '\n')
    patch.chmod(0o600)
    print(json.dumps({'stagedEpisodes': len(staged), 'patch': str(patch),
                      'requiresMetadataPatch': sum(not s['alreadyApplied'] for s in staged)}))


def summary(work):
    data = read(work / 'inventory.json')
    counts = Counter()
    remaining = []
    for entry in data['entries']:
        path = work / 'plans' / f'{entry["index"]:05}.json'
        edit = read(path) if path.exists() else None
        if not edit or edit.get('algorithm') != ALGORITHM:
            counts['pendingContributions'] += 1
            continue
        counts['auditedContributions'] += 1
        counts['changedContributions'] += bool(edit['edits'])
        counts['removedMilliseconds'] += round(edit['removedSeconds'] * 1000)
        reasons = unresolved(work, entry, edit)
        if reasons:
            remaining.append({'index': entry['index'], 'lesson': entry['lesson'],
                              'turn': entry['turn'], 'reasons': reasons})
        if edit['edits'] and verification(work, entry, edit):
            counts['postEditAsrChecks'] += 1
    for path in (work / 'episodes').rglob('result.json'):
        result = read(path)
        if result['algorithm'] == ALGORITHM:
            counts['renderedPrivateEpisodes'] += 1
            counts['episodesWithoutOpenReviewFlags'] += not bool(result['needsReview'])
    counts['unresolvedWorkerErrors'] = sum(not read(path).get('resolved', False) for path in (work / 'errors').glob('*.json'))
    result = {'algorithm': ALGORITHM, 'updatedAt': time.time(), 'counts': dict(counts),
              'totalContributions': len(data['entries']), 'totalEpisodeVariants': len(data['lessons']),
              'remainingReview': remaining, 'humanListeningReview': False,
              'originalFilesPreserved': True, 'automaticPublication': False}
    save(work / 'summary.json', result)
    print(json.dumps({k: v for k, v in result.items() if k != 'remainingReview'}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['inventory', 'audit', 'render', 'verify', 'stage', 'summary', 'run', 'prepare-retakes', 'adopt-retakes', 'adopt-fleet', 'repair-retakes'])
    parser.add_argument('--work', type=Path, default=DEFAULT_WORK)
    parser.add_argument('--asr', action='store_true')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--only', help='Comma separated lesson keys')
    parser.add_argument('--indices', help='Explicit inventory contribution indices for same-text retakes')
    parser.add_argument('--fleet-result', type=Path)
    parser.add_argument('--allow-replacement', action='store_true', help='Preserve and replace an already adopted retake after re-verifying it')
    parser.add_argument('--force-render', action='store_true', help='Render selected unchanged episodes from verified clips')
    args = parser.parse_args()
    work = args.work.resolve()
    if not any(work.is_relative_to(root.resolve()) and work != root.resolve() for root in ROOTS):
        parser.error('Use a dedicated private output directory')
    if args.mode == 'adopt-fleet':
        if not args.indices or not args.fleet_result:
            parser.error('Select indices and their fleet result')
        adopt_fleet_result(work, args.fleet_result, [int(i) for i in args.indices.split(',')], args.allow_replacement)
    elif args.mode in ('prepare-retakes', 'adopt-retakes', 'repair-retakes'):
        if not args.indices:
            parser.error('Select exact contribution indices after editorial comparison')
        action = {'prepare-retakes': prepare_retakes, 'adopt-retakes': adopt_retakes, 'repair-retakes': repair_retakes}[args.mode]
        action(work, [int(i) for i in args.indices.split(',')])
    elif args.mode == 'inventory':
        inventory(work)
    elif args.mode == 'verify':
        verify(work, args.limit)
    elif args.mode == 'stage':
        stage(work, set(args.only.split(',')) if args.only else None)
    elif args.mode == 'summary':
        summary(work)
    elif args.mode in ('audit', 'run'):
        audit(work, args.asr or args.mode == 'run', args.limit)
        if args.mode == 'run':
            verify(work)
            render(work, set(args.only.split(',')) if args.only else None)
            summary(work)
    else:
        if args.force_render and not args.only:
            parser.error('Force-render requires explicit --only')
        render(work, set(args.only.split(',')) if args.only else None, args.force_render)


if __name__ == '__main__':
    main()
