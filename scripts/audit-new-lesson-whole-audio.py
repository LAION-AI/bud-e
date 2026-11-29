"""Offline whole-recording diagnostic for new lesson reviews; never stages.

Requires the existing segment review. Strict timestamp containment and fully
quiet gaps deliberately reject ambiguous material. Outputs are evidence, not
authenticated approval; independent listening and content review remain needed.
"""
import argparse
import fcntl
import importlib.util
import json
import math
import numbers
import os
from pathlib import Path
import tempfile
from difflib import SequenceMatcher
import podcast_source_variants as source_variants

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('lesson_review', HERE / 'review-new-lesson-fleet.py')
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)
fleet = review.fleet


def valid_word_order(word, previous=None):
    """Emission-time estimates are not forced-aligned word-end intervals."""
    if not isinstance(word, dict): return False
    start, end = word.get('start'), word.get('end')
    if (any(isinstance(x, bool) or not isinstance(x, numbers.Real) or not math.isfinite(x) for x in (start, end)) or
            start < 0 or end <= start): return False
    if previous is None: return True
    def same_boundary(a, b):
        frame = round(a * 48000)
        if frame != round(b * 48000): return False
        boundary = frame / 48000
        tolerance = 4 * max(math.ulp(float(a)), math.ulp(float(b)), math.ulp(boundary))
        return abs(a - boundary) <= tolerance and abs(b - boundary) <= tolerance
    if start < previous['start'] and not same_boundary(start, previous['start']): return False
    # Parakeet's +80ms estimated ends may overlap the following emission.
    # Keep every token and its original times; lexical coverage/tails remain
    # checked independently. Real Whisper intervals still must not overlap.
    if word.get('endIsEstimated') is True and previous.get('endIsEstimated') is True: return True
    return start >= previous['end'] or same_boundary(start, previous['end'])


def source_layout(checked, timeline):
    """Verify the exact immutable, individually reviewed clip layout."""
    if not isinstance(checked, dict) or not checked.get('sourceBindingSha256'):
        raise ValueError('Missing independently checked source binding')
    parts = []
    for contribution in checked.get('clips', []):
        selected = [contribution] if contribution.get('origin') == 'original' else contribution.get('chunks', [])
        for part in selected:
            path = Path(part['clipPath'])
            if not path.is_file() or path.is_symlink() or fleet.digest(path) != part.get('clipSha256'):
                raise ValueError('Individually reviewed source clip changed')
            parts.append((contribution['turn'], part['text'], part['clipSha256']))
    if parts != [(t['sourceTurn'], t['text'], t['clipSha256']) for t in timeline]:
        raise ValueError('Whole audio differs from reviewed source order/text/bytes')


def aligned_groups(timeline, words):
    """Partition all raw words by monotonic lexical alignment, never deletion.

    ASR timestamps can smear a word across a quiet splice. They are a sanity
    check, not a forced alignment. Every word remains in exactly one group.
    """
    reference, groups_for_token = [], []
    for i, item in enumerate(timeline):
        tokens = fleet.review.tokens(fleet.cleanup.comparable(item['text']))
        reference.extend(tokens); groups_for_token.extend([i] * len(tokens))
    observed, owners = fleet.review.recognition_tokens(
        [dict(w, word=fleet.cleanup.comparable(w['word'])) for w in words])
    if not observed or not reference: raise ValueError('Missing alignable whole ASR')
    positions = {}
    for tag, a, b, c, d in SequenceMatcher(None, reference, observed, autojunk=False).get_opcodes():
        for j in range(c, d):
            index = a + j - c if tag == 'equal' else min(a + j - c, max(a, b - 1))
            positions[j] = min(index, len(reference) - 1)
    assigned = {}
    for j, owner in enumerate(owners):
        group = groups_for_token[positions[j]]
        if owner in assigned and assigned[owner] != group:
            raise ValueError('ASR merged words across independent source clips')
        assigned[owner] = group
    groups = [[] for _ in timeline]
    previous = 0
    for i, word in enumerate(words):
        group = assigned.get(i, assigned.get(i + 1, previous))
        if group < previous: raise ValueError('Whole ASR source order reversed')
        item = timeline[group]
        if word['start'] < item['start_s'] - .6 or word['end'] > item['end_s'] + .6:
            raise ValueError('ASR word is physically outside its source clip')
        groups[group].append(word); previous = group
    return groups


def evaluate(episode, timeline, duration, quiet, first, second, equivalences=None, verified_sources=None):
    """Reject any ambiguous word assignment, unverified gap or pause."""
    if isinstance(duration, bool) or not isinstance(duration, numbers.Real) or not math.isfinite(duration) or duration <= 0 or not timeline:
        raise ValueError('Invalid duration or empty timeline')
    last = 0.0
    for a, b in quiet:
        if not (math.isfinite(a) and math.isfinite(b) and 0 <= a < b <= duration + .011 and a >= last):
            raise ValueError('Invalid quiet intervals')
        last = b
    if timeline[-1]['end_s'] > duration + .01:
        raise ValueError('Timeline exceeds audio')
    # 10 ms frame granularity; no gaps larger than one frame may be accepted.
    def is_quiet(a, b):
        return b - a <= .01 or any(x <= a + .011 and y >= b - .011 for x, y in quiet)
    boundaries = [(0.0, timeline[0]['start_s'])]
    boundaries += [(a['end_s'], b['start_s']) for a, b in zip(timeline, timeline[1:])]
    boundaries.append((timeline[-1]['end_s'], duration))
    for i, (a, b) in enumerate(boundaries):
        if b < a or not is_quiet(a, b):
            raise ValueError('Gap or recording boundary not wholly quiet')
        if i == 0 or i == len(boundaries) - 1:
            if b - a > 1:
                raise ValueError('Excess leading or trailing silence')
            continue
        previous, following = timeline[i - 1]['turn'], timeline[i]['turn']
        intervening = episode['turns'][previous + 1:following]
        if intervening:
            if len(intervening) != 1 or intervening[0] != {'type': 'pause', 'duration_ms': 2000} or not 1.8 <= b - a <= 2.5:
                raise ValueError('Declared thinking pause not established')
        elif b - a > 1:
            raise ValueError('Undeclared long pause')
    assignments = []
    used_equivalences = []
    exact_models = []
    whole_screen = []
    if verified_sources is not None:
        source_layout(verified_sources, timeline)
    for model, words in (('whisper', first), ('parakeet', second)):
        if not isinstance(words, list) or not words:
            raise ValueError('Missing full-recording ASR')
        groups = [[] for _ in timeline]
        previous_word = None
        for word in words:
            start, end = word.get('start'), word.get('end')
            if not valid_word_order(word, previous_word) or end > duration + .01:
                raise ValueError('Invalid ASR word timestamp')
            if verified_sources is None:
                matches = [i for i, t in enumerate(timeline) if start >= t['start_s'] and end <= t['end_s']]
                if len(matches) != 1:
                    raise ValueError('ASR word cannot be uniquely assigned')
                groups[matches[0]].append(word)
            # As in the mixed WAV renderer, no two recognized word intervals
            # may overlap. Equality is allowed; no epsilon or frame rounding
            # can hide even a single-sample overlap.
            previous_word = word
        if verified_sources is not None:
            groups = aligned_groups(timeline, words)
        model_exact = True
        normalized_stream = []
        for t, group in zip(timeline, groups):
            if review.exact(t['text'], group):
                normalized_stream.extend(group)
                continue
            scoped = (equivalences or {}).get(t['turn'])
            if (not isinstance(scoped, dict) or scoped.get('text') != t['text'] or
                    scoped.get('sourceTurn') != t.get('sourceTurn') or scoped.get('clipSha256') != t.get('clipSha256') or
                    not scoped.get('evidenceSha256') or not scoped.get('models', {}).get(model)):
                if verified_sources is None:
                    raise ValueError('Whole-audio ASR mismatch, repetition, or tail')
                model_exact = False; normalized_stream.extend(group); continue
            try:
                normalized = source_variants.normalize_fresh(t['text'], group, scoped['models'][model], fleet.review)
            except ValueError:
                if verified_sources is None: raise
                model_exact = False; normalized_stream.extend(group); continue
            if not review.exact(t['text'], normalized):
                raise ValueError('Scoped whole-audio ASR remains incomplete')
            normalized_stream.extend(normalized)
            used_equivalences.append({'turn': t['turn'], 'model': model,
                                      'evidenceSha256': scoped['evidenceSha256'], 'operations': scoped['models'][model]})
        assignments.append([len(group) for group in groups])
        if verified_sources is not None:
            expected = ' '.join(t['text'] for t in timeline)
            screen = fleet.cleanup.transcript_check(expected, normalized_stream)
            match = screen['match']; anchor = screen['anchor']
            if (not anchor or anchor['index'] != len(normalized_stream) - 1 or
                    match.get('protectedDifference') or
                    any(change.get('kind') == 'insert' or
                        len(change.get('asr', '').split()) > len(change.get('script', '').split())
                        for change in match.get('differences', [])) or
                    match.get('relativeDistance', 1) > .03 or match.get('tail')):
                raise ValueError('Whole ASR has a number/negation, extra-tail or substantive discrepancy')
            exact_models.append(model_exact)
            whole_screen.append({'model': model, 'exactAfterScopedDecisions': model_exact,
                                 'relativeDistance': match.get('relativeDistance'), 'distance': match.get('distance')})
    if verified_sources is not None and not any(exact_models):
        raise ValueError('Neither whole recognizer confirms all individually reviewed source text')
    result = {'gaps': [{'start': a, 'end': b} for a, b in boundaries], 'wordCounts': assignments}
    if verified_sources is not None:
        result.update(verificationMode='source-exact-pcm-plus-whole-asr-screen', wholeRecognizers=whole_screen)
    if used_equivalences:
        result['sourceBoundAsrEquivalences'] = used_equivalences
    return result


def check_segment(batch, binding, result_path, repos=review.REPOS):
    episode, timeline = review.validate(batch, binding, repos)
    result = fleet.read(result_path)
    timeline = review.timeline_for_result(batch, episode, result, timeline)
    inputs = {n: fleet.digest(p) for n, p in review.input_paths(batch, binding).items()}
    if (result.get('schema') != 'new-lesson-segment-review-v1' or result.get('inputs') != inputs or
            result.get('binding') != binding or result.get('segmentAsrPassed') is not True):
        raise ValueError('Segment review binding or result invalid')
    rows = result.get('turns')
    if not isinstance(rows, list) or len(rows) != len(timeline):
        raise ValueError('Missing segment review')
    clip_hashes = []
    for row, t in zip(rows, timeline):
        clip = result_path.parent / ('turn-%04d.wav' % t['turn'])
        if (row.get('turn') != t['turn'] or row.get('text') != t['text'] or row.get('passed') is not True or
                fleet.digest(clip) != row.get('clipSha256') or not review.exact(t['text'], row.get('whisperWords', [])) or
                not review.exact(t['text'], row.get('parakeetWords', []))):
            raise ValueError('Invalid segment evidence')
        clip_hashes.append(row['clipSha256'])
    return episode, timeline, inputs, clip_hashes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch', type=Path)
    parser.add_argument('--binding', type=Path, required=True)
    parser.add_argument('--segment-review', type=Path, required=True)
    parser.add_argument('--whisper-model', type=Path, required=True)
    parser.add_argument('--parakeet-model', type=Path, required=True)
    args = parser.parse_args()
    for path in (args.batch, args.binding, args.segment_review, args.parakeet_model):
        if not path.exists() or not path.resolve().is_relative_to(fleet.PRIVATE):
            parser.error('Inputs must be in private production storage')
    if args.whisper_model.resolve() != fleet.WHISPER_SMALL or not (args.whisper_model / 'model.bin').is_file():
        parser.error('Pinned local Whisper model required')
    if not (args.parakeet_model / 'encoder-model.int8.onnx').is_file():
        parser.error('Local Parakeet required')
    os.umask(0o077)
    with open(fleet.PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        binding = fleet.read(args.binding)
        manifest_path = review.input_paths(args.batch, binding)['materialized.json']
        if not manifest_path.is_file() or not manifest_path.resolve().is_relative_to(fleet.PRIVATE):
            parser.error('Materialized manifest must exist in private production storage')
        episode, timeline, inputs, clip_hashes = check_segment(args.batch, binding, args.segment_review)
        review_hash, binding_hash = fleet.digest(args.segment_review), fleet.digest(args.binding)
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(args.whisper_model), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = fleet.asr.build_model(args.parakeet_model, 2)
        audio = args.batch / 'original.mp3'
        samples = fleet.samples(audio)
        duration = len(samples) / 16000
        quiet = fleet.cleanup.quiet_intervals(samples, minimum=.01)
        first, second, _, windows = fleet.recognize(whisper, para, audio)
        evidence = evaluate(episode, timeline, duration, quiet, first, second)
        _, _, again, clips_again = check_segment(args.batch, binding, args.segment_review)
        if inputs != again or clip_hashes != clips_again or review_hash != fleet.digest(args.segment_review) or binding_hash != fleet.digest(args.binding):
            raise ValueError('Input changed during audit')
        parent = args.batch / 'private-whole-audio-audits'
        parent.mkdir(mode=0o700, exist_ok=True)
        out = Path(tempfile.mkdtemp(prefix='audit-', dir=parent))
        mapping = fleet.read(args.batch / 'mapping.json')[0]
        fleet.save(out / 'audit.json', {'schema': 'new-lesson-whole-audio-v1', 'diagnosticPassed': True,
                   'releaseApproved': False, 'inputs': inputs, 'segmentReviewSha256': review_hash,
                   'bindingSha256': binding_hash, 'clipSha256': clip_hashes,
                   'sourceSha256': mapping['sourceSha256'], 'scriptSha256': mapping['scriptSha256'],
                   'duration': duration, 'quietThresholdDb': -42, 'quietIntervals': quiet,
                   'whisperRevision': '536b0662742c02347bc0e980a01041f333bce120', 'parakeetRevision': fleet.asr.MODEL_REVISION,
                   'whisperWords': first, 'parakeetWords': second, 'parakeetWindows': windows, 'analysis': evidence,
                   'limitations': ['ASR and energy thresholds are imperfect; human listening and editorial review required',
                                   'Parakeet timestamps use estimated word ends; model directory is not cryptographically verified']})
        print(json.dumps({'audit': str(out / 'audit.json'), 'diagnosticPassed': True, 'releaseApproved': False}))


if __name__ == '__main__':
    main()
