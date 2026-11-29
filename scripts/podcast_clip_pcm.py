"""Deterministic quiet-only finishing; never delete or rewrite spoken words.

Both the renderer and the independent PCM verifier reconstruct these edits
from the immutable source samples. Explicit thinking pauses are added later.
"""
import numpy as np

ALGORITHM = 'quiet-only-100ms-fade-pcm-v2'
THRESHOLD = 10 ** (-42 / 20)


def finish(samples, raw, cleanup, rate=48000):
    duration = len(samples) / 16000
    if duration <= .2 or not raw or len(raw) % 2 or abs(len(raw) / 2 / rate - duration) > .02:
        raise ValueError('Invalid source PCM duration')
    quiet = cleanup.quiet_intervals(samples, minimum=.01)
    # Cap the quiet edges as well: two individually short edges otherwise
    # add up to >1s at a join, or inflate an intentional 2s thinking pause.
    start = next((max(0, b - .2) for a, b in quiet if a <= .001), 0)
    end = next((min(duration, a + .2) for a, b in quiet if b >= duration - .011), duration)
    if end <= start:
        raise ValueError('Empty clip or long silence without programme speech')
    ranges, edits, empty = cleanup.keep_ranges(duration, quiet, start=start, end=end)
    if empty:
        raise ValueError('Empty clip or long silence without programme speech')
    fades, problems = cleanup.fade_windows(ranges, quiet, duration)
    if problems:
        raise ValueError('Quiet-only fade cannot be established')
    source = np.frombuffer(raw, dtype='<i2')
    parts = []
    operations = []
    for (start, end), fade in zip(ranges, fades):
        a, b = round(start * rate), min(round(end * rate), len(source))
        part = source[a:b].copy()
        for side in ('in', 'out'):
            count = round(fade[side] * rate)
            if count:
                gain = np.linspace(0, 1, count) if side == 'in' else np.linspace(1, 0, count)
                target = slice(0, count) if side == 'in' else slice(-count, None)
                part[target] = np.rint(part[target].astype('float64') * gain).astype('<i2')
        parts.append(part)
        if start > 0 or end < duration:
            operations.append({'kind': 'keep-quiet-cut-range', 'startFrame': a, 'endFrame': b,
                               'fadeInFrames': round(fade['in'] * rate), 'fadeOutFrames': round(fade['out'] * rate)})
    result = np.concatenate(parts)
    # An isolated low-level encoder transient can prevent a frame-by-frame
    # leading-quiet match, although the first 100 ms are quiet overall. Add
    # zeros, never cut that potentially meaningful first sound.
    normalized = result.astype('float32') / 32768
    q = cleanup.quiet_intervals(normalized, rate=rate, minimum=.01)
    total = len(result) / rate
    for side in ('in', 'out'):
        safe = (any(a <= .001 and b >= .1 for a, b in q) if side == 'in' else
                any(a <= total - .1 and b >= total - .011 for a, b in q))
        if safe:
            continue
        edge = normalized[:round(.1 * rate)] if side == 'in' else normalized[-round(.1 * rate):]
        terminal = normalized[:round(.02 * rate)] if side == 'in' else normalized[-round(.02 * rate):]
        # Some complete words have only a short natural quiet edge. A very
        # quiet final/initial 20ms also permits adding zeros; no speech sample
        # is cut or faded. Loud/abrupt boundaries remain rejected.
        short_quiet = len(terminal) and np.sqrt(np.mean(terminal.astype('float64') ** 2)) < 10 ** (-48 / 20)
        if not len(edge) or (np.sqrt(np.mean(edge.astype('float64') ** 2)) >= THRESHOLD and not short_quiet):
            raise ValueError('Clip boundaries are not safely quiet')
        pad = np.zeros(round(.12 * rate), dtype='<i2')
        result = np.concatenate((pad, result) if side == 'in' else (result, pad))
        operations.append({'kind': 'pad-quiet-boundary', 'side': side, 'frames': len(pad)})
    q = cleanup.quiet_intervals(result.astype('float32') / 32768, rate=rate, minimum=.01)
    if any(b - a > 1 for a, b in q):
        raise ValueError('Finishing left an unintended long silence')
    return result.astype('<i2').tobytes(), ({'algorithm': ALGORITHM, 'operations': operations,
                                           'quietEdits': edits} if operations or edits else None)
