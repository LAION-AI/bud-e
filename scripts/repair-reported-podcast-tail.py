"""Repair one reported ending in the EXACT published episode; keep its rest.

No global review waiver. Require two located endings, an acoustic 100ms fade
window, matching published-source hash, and exact post-edit transition ASR.
Stage a versioned MP3 and an apply_patch proposal, never edit lesson sources.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil

for variable in ['OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS']:
    os.environ[variable] = '2'
import numpy as np
from podcast_audio_cleanup import compact, quiet_intervals, safe_final_cut, parakeet_words

HERE = Path(__file__).resolve().parent


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def sentence_span(core, words, sentence):
    tokens, owners = core._review.recognition_tokens(words)
    needle = core._review.tokens(sentence)
    for i in range(len(tokens) - len(needle) + 1):
        if tokens[i:i + len(needle)] == needle:
            return words[owners[i]]['start'], words[owners[i + len(needle) - 1]]['end']
    raise RuntimeError('No exact sentence timing for the transition proof')


def repair(work, index, reported_start, reported_end):
    cli = module('targeted_cleanup_cli', 'cleanup-learning-podcasts.py')
    if not any(work.is_relative_to(root.resolve()) and work != root.resolve() for root in cli.ROOTS):
        raise RuntimeError('Use an explicit private audit work directory')
    if index < 0 or reported_start < 0 or reported_end <= reported_start:
        raise RuntimeError('Select a valid contribution and playback interval')
    core = module('targeted_cleanup_core', 'podcast_audio_cleanup.py')
    asr = module('targeted_cleanup_asr', 'podcast-parakeet-asr.py')
    data = cli.read(work / 'inventory.json')
    entry = data['entries'][index]
    lesson = next(l for l in data['lessons'] if l['id'] == entry['lesson'])
    cli.verify_source(entry)
    if not lesson['wasPublished'] or entry['sourceRow'].get('replacement'):
        raise RuntimeError('This helper requires an already published original contribution')
    previous = cli.read(Path(lesson['folder']) / lesson['key'] / 'result.json')
    old = lesson['currentPodcast']
    public = Path('/var/lib/bude-learning-audio')
    source = public / Path(old['src']).name
    if cli.digest(source) != previous['sha256']:
        raise RuntimeError('Published recording differs from its exact audited source')
    position = next(i for i, t in enumerate(previous['timeline']) if t['turn'] == entry['turn'])
    timeline = previous['timeline'][position]
    following = previous['timeline'][position + 1]
    next_entry = next(e for e in data['entries'] if e['lesson'] == lesson['id'] and e['turn'] == following['turn'])
    if abs(timeline['end'] - timeline['start'] - entry['sourceRow']['endSeconds']) > .01:
        raise RuntimeError('Raw and published turn times are not linearly related')
    edit = cli.read(work / 'plans' / f'{index:05}.json')
    second = cli.read(Path(entry['audio']).with_suffix('.parakeet-asr.json'))
    if second['sha256'] != cli.digest(Path(entry['audio'])):
        raise RuntimeError('Secondary recognition cache is stale')
    relative = safe_final_cut(entry['text'], entry['words'], parakeet_words(second),
                              edit['quietIntervals'], entry['existingEnd'])
    if relative is None:
        raise RuntimeError('No independently located quiet ending; retain original')
    cut = timeline['start'] + relative
    resume = timeline['end']
    if not (reported_start - .5 <= cut <= reported_end and reported_start <= resume <= reported_end + 1):
        raise RuntimeError('Detected tail does not match the reported playback interval')
    samples = np.frombuffer(cli.ffmpeg(['-i', str(source), '-ar', '16000', '-ac', '1', '-f', 'f32le', '-']), dtype='<f4')
    measured = quiet_intervals(samples)
    if not any(a <= cut - .1 and b >= cut for a, b in measured):
        raise RuntimeError('Published recording has no full quiet 100ms fade window')
    if not any(a <= resume and b >= resume + .03 for a, b in measured):
        raise RuntimeError('No quiet join to the unchanged following passage')
    output = work / 'targeted' / f'{index:05}'
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    audio = output / 'repaired.mp3'
    cli.ffmpeg(['-y', '-i', str(source), '-filter_complex_threads', '1', '-filter_complex',
                f'[0:a]atrim=end={cut:.6f},asetpts=PTS-STARTPTS,afade=t=out:st={cut-.1:.6f}:d=0.1[left];'
                f'[0:a]atrim=start={resume:.6f},asetpts=PTS-STARTPTS,afade=t=in:d=0.03[right];'
                '[left][right]concat=n=2:v=0:a=1[out]', '-map', '[out]',
                '-ar', '48000', '-ac', '1', '-c:a', 'libmp3lame', '-b:a', '128k', str(audio)])
    audio.chmod(0o600)
    # Exact last sentence + exact first next sentence, before and after the join.
    import re
    last_sentence = re.split(r'(?<=[.!?])\s+', entry['text'])[-1]
    first_sentence = re.split(r'(?<=[.!?])\s+', next_entry['text'])[0]
    last_from, _ = sentence_span(core, entry['words'], last_sentence)
    _, next_to = sentence_span(core, next_entry['words'], first_sentence)
    removed = resume - cut
    context_from = max(0, timeline['start'] + last_from - .18)
    context_end = following['start'] - removed + next_to + .2
    context = output / 'transition.wav'
    cli.ffmpeg(['-y', '-ss', str(context_from), '-i', str(audio), '-t', str(context_end - context_from),
                '-ar', '16000', '-ac', '1', str(context)])
    context.chmod(0o600)
    model = asr.build_model(work / 'parakeet-int8', 2)
    _, windows = asr.recognize(model, context)
    recognized = ' '.join(w['text'] for w in windows)
    expected = last_sentence + ' ' + first_sentence
    if compact(recognized) != compact(expected):
        cli.save(output / 'transition-review.json', {'expected': expected, 'recognized': recognized, 'published': False})
        raise RuntimeError('Transition differs from exact script; inspect transition-review.json before staging')
    cli.ffmpeg(['-i', str(audio), '-f', 'null', '-'])
    import subprocess
    duration = float(json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_format', '-of', 'json', str(audio)], timeout=30))['format']['duration'])
    if abs(duration - (len(samples) / 16000 - removed)) > .1:
        raise RuntimeError('Final duration does not match the single requested cut')
    digest = cli.digest(audio)
    stem = Path(old['src']).stem[:84].rstrip('-') + '-q' + digest[:10]
    metadata = {**old, 'src': '/learning-audio/' + stem + '.mp3',
                'transcript': '/learning-audio/' + stem + '.txt', 'durationSeconds': duration}
    patches = ['*** Begin Patch']
    for repo in [Path('/mnt/md3/spirit/bud-e-frontend'), Path('/mnt/md3/spirit/school-bud-e-frontend+')]:
        path = repo / lesson['sourceFile']
        current = cli.read(path)
        if current.get('podcast') != old or cli.content_digest(current) != lesson['sourceContentSha256']:
            raise RuntimeError('Lesson changed: do not overwrite a newer version')
        cli.save(output / 'backups' / repo.name / Path(lesson['sourceFile']).name, current)
        before, after = cli.metadata_blocks(old, metadata, path.read_text())
        patches.extend(['*** Update File: ' + str(path), '@@',
                        *['-' + line for line in before.splitlines()], *['+' + line for line in after.splitlines()]])
    patches.append('*** End Patch')
    for original, destination in [(audio, public / (stem + '.mp3')),
                                  (public / Path(old['transcript']).name, public / (stem + '.txt'))]:
        if destination.exists() and cli.digest(destination) != cli.digest(original):
            raise RuntimeError('Never replace a different versioned public artifact')
        temporary = destination.with_suffix(destination.suffix + '.pending')
        shutil.copyfile(original, temporary)
        temporary.chmod(0o644)
        temporary.replace(destination)
    patch = output / 'metadata.patch'
    patch.write_text('\n'.join(patches) + '\n')
    patch.chmod(0o600)
    result = {'scope': 'only-user-reported-off-script-ending-rest-of-published-episode-unchanged',
              'source': lesson['sourceFile'], 'index': index, 'before': old, 'after': metadata,
              'originalSha256': previous['sha256'], 'sha256': digest,
              'removedOriginalPlaybackInterval': [cut, resume], 'removedSeconds': removed,
              'fadeOutSeconds': .1, 'fadeInsideMeasuredQuiet': True,
              'postEditTransitionAsr': recognized, 'postEditTransitionScript': expected,
              'otherGlobalReviewFlagsNotWaived': True, 'humanListeningReview': False,
              'patch': str(patch), 'metadataApplied': False}
    cli.save(output / 'release.json', result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('index', type=int)
    parser.add_argument('--work', type=Path, default=Path('/mnt/md3/spirit/bude-podcast-production/audio-cleanup-20261115'))
    parser.add_argument('--reported-start', type=float, required=True)
    parser.add_argument('--reported-end', type=float, required=True)
    args = parser.parse_args()
    repair(args.work.resolve(), args.index, args.reported_start, args.reported_end)
