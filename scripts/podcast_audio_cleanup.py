"""Conservative, source-relative edit plans. No audio uploads or publication.

ASR token times are not acoustic word ends. Remove off-script tails only when
both recognizers locate the final phrase AND a quiet fade window is available.
Missing ASR alone never permits deletion of voiced programme content.
"""
import importlib.util
from difflib import SequenceMatcher
from pathlib import Path
import re

_spec = importlib.util.spec_from_file_location('podcast_original_review', Path(__file__).with_name('review-learning-podcasts.py'))
_review = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_review)
FADE = 0.1
GUARD = 0.06


def quiet_intervals(samples, rate=16000, threshold_db=-42, minimum=.12):
    import numpy as np
    block = round(rate * .01)
    count = len(samples) // block
    if not count:
        return []
    frames = samples[:count * block].reshape(count, block)
    rms = np.sqrt(np.mean(frames.astype('float64') ** 2, axis=1))
    mask = rms < 10 ** (threshold_db / 20)
    intervals, first = [], None
    for index, value in enumerate([*mask, False]):
        if value and first is None:
            first = index
        if not value and first is not None:
            if (index - first) * .01 >= minimum - 1e-8:
                intervals.append([first * .01, index * .01])
            first = None
    return intervals


def comparable(text):
    # Same quantities, different spellings. Never conflate 1975 with 19575.
    centuries = {'elf': 'tausendhundert', 'zwölf': 'tausendzweihundert',
                 'dreizehn': 'tausenddreihundert', 'vierzehn': 'tausendvierhundert',
                 'fünfzehn': 'tausendfünfhundert', 'sechzehn': 'tausendsechshundert',
                 'siebzehn': 'tausendsiebenhundert', 'achtzehn': 'tausendachthundert',
                 'neunzehn': 'tausendneunhundert'}
    text = text.lower()
    for prefix, replacement in centuries.items():
        text = re.sub(r'\b' + prefix + 'hundert', replacement, text)
    text = re.sub(r'\bphotosynthese\b', 'fotosynthese', text)
    text = re.sub(r'\bnicht\s*negativ', 'nicht negativ', text)
    text = re.sub(r'\b(\d{2})er\b', lambda m: _review.number_words(m[1]) + 'er', text)
    # Acronyms are heard identically whether the ASR inserts spaces or not.
    text = re.sub(r'\b(?:[a-z] ){2,}[a-z]\b', lambda m: m[0].replace(' ', ''), text)
    return text


def compact(text):
    return ''.join(_review.tokens(comparable(text)))


def parakeet_words(record):
    """Group subword starts; estimated ends are explicitly not alignment evidence."""
    words = []
    for window in record.get('windows', []):
        offset = window.get('offsetSeconds', 0)
        pending_boundary = True
        for token, stamp in zip(window['tokens'], window['timestamps']):
            if not token:
                continue
            start = offset + float(stamp)
            boundary = token.startswith('▁') or token[:1].isspace() or pending_boundary
            token = token.lstrip('▁').strip()
            if not token:
                pending_boundary = True
                continue
            # Punctuation is often emitted late, deep into the following pause.
            # It is not evidence that the acoustic word lasted that long.
            if words and not any(c.isalnum() for c in token):
                words[-1]['word'] += token
                continue
            if boundary or not words:
                words.append({'word': token, 'start': start,
                              'lastTokenStart': start, 'end': start + .08,
                              'endIsEstimated': True})
            else:
                words[-1]['word'] += token
                words[-1]['lastTokenStart'] = start
                words[-1]['end'] = start + .08
            pending_boundary = False
    return words


def final_anchor(expected, words):
    """First occurrence of the complete final phrase, never a later repetition."""
    if not words:
        return None
    reference = _review.tokens(comparable(expected))
    # Longer suffixes are preferred. Word-boundary differences are harmless,
    # but numbers and negations remain literal; no semantic fuzzy replacement.
    candidates = []
    # A sentence-ending full stop is not part of a decimal fragment such as
    # ',1.'. Preserve owners so boundaries still point at the original words.
    normalized_words = [dict(w, word=comparable(w['word'].rstrip('.!?;:'))) for w in words]
    hypothesis, owners = _review.recognition_tokens(normalized_words)
    for length in range(min(5, len(reference)), 1, -1):
        suffix = ''.join(reference[-length:])
        if len(suffix) < 9:
            continue
        joined = ''
        for index, token in enumerate(hypothesis):
            joined += token
            if joined.endswith(suffix) and len(joined) >= len(''.join(reference)) * .6:
                candidates.append({'index': owners[index], 'word': words[owners[index]],
                                   'suffix': suffix, 'suffixTokens': length})
                break
        if candidates:
            return candidates[0]
    # Boundary-only fallback for ASR spelling, not semantic approval: the final
    # word must be exact; >=3 surrounding words nearly identical. A second ASR
    # and measured silence are STILL required before any cut can be made.
    if len(reference) >= 3 and len(reference[-1]) >= 5:
        target = reference[-min(5, len(reference)):]
        for index, token in enumerate(hypothesis):
            if token != reference[-1] or index + 1 < len(target):
                continue
            observed = hypothesis[index + 1 - len(target):index + 1]
            if len(''.join(hypothesis[:index + 1])) < len(''.join(reference)) * .6:
                continue
            if _review.protected_sequence(target) != _review.protected_sequence(observed):
                continue
            if [t for t in target if _review.numerical(t)] != [t for t in observed if _review.numerical(t)]:
                continue
            ratio = SequenceMatcher(None, ''.join(target), ''.join(observed), autojunk=False).ratio()
            if ratio >= .9:
                return {'index': owners[index], 'word': words[owners[index]],
                        'suffix': ''.join(target), 'suffixTokens': len(target),
                        'boundaryOnlySpellingTolerance': ratio}
    return None


def transcript_check(expected, words):
    match = _review.prefix_match(comparable(expected), [dict(w, word=comparable(w['word'])) for w in words])
    anchor = final_anchor(expected, words)
    text = ' '.join(w['word'] for w in words[:anchor['index'] + 1]) if anchor else ''
    joined_equal = bool(anchor and compact(text) == compact(expected))
    return {'match': match, 'anchor': anchor, 'joinedEqual': joined_equal,
            'complete': bool(anchor and (joined_equal or not match.get('needsReview')))}


def safe_final_cut(expected, first_words, second_words, quiet, duration):
    first, second = final_anchor(expected, first_words), final_anchor(expected, second_words)
    if not first or not second:
        return None
    a, b = first['word'], second['word']
    if abs(a['start'] - b['start']) > .9:
        return None
    # A zero-width hallucinated word at the far end is not a final word.
    if a['end'] <= a['start'] or a['start'] >= duration:
        return None
    earliest = max(a['end'], b.get('lastTokenStart', b['start']) + .08)
    for start, end in quiet:
        if end - start < FADE + 2 * GUARD:
            continue
        # The low-energy window must meet, or follow, the final acoustic word.
        # This permits a modest ASR overhang, not arbitrary truncation of speech.
        if start < a['end'] - .25:
            continue
        if start > a['end'] + .65:
            break
        # A token may be emitted after silence has already begun. Place the
        # complete fade INSIDE that interval instead of rejecting the interval.
        cut = max(start + GUARD, earliest) + FADE
        if cut - FADE >= start + GUARD - 1e-8 and cut <= end - GUARD + 1e-8:
            return min(cut, duration)
    return None


def fade_windows(ranges, quiet, duration):
    """No fade may attenuate voiced material, even at a pre-existing old cut."""
    fades, problems = [], []
    for a, b in ranges:
        incoming = outgoing = 0
        if a > .01:
            interval = next(((s, e) for s, e in quiet if s <= a + .001 and e >= a + .03), None)
            if interval:
                incoming = .03
        if b < duration - .01:
            interval = next(((s, e) for s, e in quiet if s <= b - FADE and e >= b - .001), None)
            if interval:
                outgoing = FADE
            else:
                problems.append('Existing cut has no measured 100 ms quiet fade window: inspect or retake')
        fades.append({'in': incoming, 'out': outgoing})
    return fades, problems


def keep_ranges(duration, quiet, start=0, end=None):
    """Trim only acoustically quiet gaps >1s; 2s thought pauses live OUTSIDE turns."""
    end = duration if end is None else end
    if not 0 <= start < end <= duration + .001:
        raise ValueError('Invalid source interval')
    if any(a <= start + .02 and b >= end - .02 for a, b in quiet):
        return [[0, duration]], [], True
    edits, removals = [], []
    for a, b in quiet:
        a, b = max(a, start), min(b, end)
        if b - a <= 1:
            continue
        if a <= start + .02:
            new_start = b - .16
            removals.append([start, new_start])
            start = new_start
            edits.append({'kind': 'leading-silence', 'from': a, 'to': new_start})
        elif b >= end - .02:
            new_end = a + FADE + GUARD + .04
            removals.append([new_end, end])
            end = new_end
            edits.append({'kind': 'trailing-silence', 'from': new_end, 'to': b})
        else:
            left, right = a + FADE + GUARD, b - .16
            if right > left:
                removals.append([left, right])
                edits.append({'kind': 'internal-silence', 'from': left, 'to': right})
    ranges, cursor = [], start
    for a, b in sorted(removals):
        if b <= cursor or a >= end:
            continue
        if a > cursor:
            ranges.append([cursor, min(a, end)])
        cursor = max(cursor, b)
    if cursor < end:
        ranges.append([cursor, end])
    if not ranges or any(b - a < .05 for a, b in ranges):
        # An empty/near-silent scripted contribution needs a retake, not deletion.
        return [[0, duration]], [], True
    return ranges, edits, False


def plan(expected, first_words, second, quiet, duration, existing_end=None, previously_flagged=False):
    end = min(duration, existing_end if existing_end is not None else duration)
    reasons, edits = [], []
    # Old approved cuts used shorter fades. Extend ONLY measured silence, never
    # restore discarded speech, to fit the requested full 100 ms fade safely.
    if end < duration - .01:
        interval = next(((a, b) for a, b in quiet if a <= end <= b), None)
        if interval and end - interval[0] < FADE + GUARD:
            extension = min(interval[0] + FADE + GUARD, interval[1] - GUARD)
            if extension > end:
                edits.append({'kind': 'extend-old-cut-with-verified-silence', 'from': end, 'to': extension})
                end = extension
    second_words = parakeet_words(second) if second else []
    first_check = transcript_check(expected, first_words)
    second_check = transcript_check(expected, second_words) if second else None
    boundary = safe_final_cut(expected, first_words, second_words, quiet, end) if second else None
    if boundary is not None and boundary < end - .08:
        edits.append({'kind': 'off-script-tail-or-long-outro', 'from': boundary, 'to': end})
        end = boundary
    ranges, silence_edits, empty = keep_ranges(duration, quiet, end=end)
    edits.extend(silence_edits)
    fades, fade_problems = fade_windows(ranges, quiet, duration)
    reasons.extend(fade_problems)
    if empty:
        reasons.append('Empty or near-silent scripted contribution: retake required')
    if not first_words:
        reasons.append('No primary ASR: do not remove possibly voiced content')
    if previously_flagged and not (second_check and second_check['complete']):
        reasons.append('Original discrepancy not independently resolved')
    if second_check and second_check['match'].get('protectedDifference') and not second_check['joinedEqual']:
        reasons.append('Second ASR differs in number/negation/polarity: inspect or retake')
    # Off-script words should not remain after our retained ending.
    for check, words in [(first_check, first_words), (second_check, second_words)]:
        if check and check['anchor']:
            index = check['anchor']['index']
            after = []
            for word in words[index + 1:]:
                # ASR sometimes assigns a whole pause to a hallucinated word.
                # Mere timestamp overlap with the kept quiet fade is no speech.
                a, b = word['start'], min(word['end'], ranges[-1][1])
                voiced = max(0, b - a) - sum(max(0, min(b, e) - max(a, s)) for s, e in quiet)
                if a < ranges[-1][1] - .15 and voiced > .06:
                    after.append(word)
            if after:
                reasons.append('Potential off-script tail remains inside retained audio')
        elif check and check['match'].get('tail'):
            reasons.append('Cannot safely locate final scripted phrase: inspect or retake')
    return {'keepRanges': ranges, 'edits': edits, 'fades': fades, 'fadeOutSeconds': FADE,
            'needsReview': bool(reasons), 'reviewReasons': list(dict.fromkeys(reasons)),
            'primaryMatch': {k: v for k, v in first_check.items() if k != 'anchor'},
            'secondaryMatch': {k: v for k, v in second_check.items() if k != 'anchor'} if second_check else None,
            'removedSeconds': duration - sum(b - a for a, b in ranges),
            'humanListeningReview': False}


def speech_gap(episode, current_turn, next_turn, original_gap):
    """Planned pauses retain their explicit duration; accidental gaps cap at .4s."""
    pauses = [t['duration_ms'] / 1000 for t in episode['turns'][current_turn + 1:next_turn]
              if t['type'] == 'pause']
    return max(sum(pauses), min(original_gap, .4)) if pauses else min(original_gap, .4)
