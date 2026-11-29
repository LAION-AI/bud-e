"""Compare actual decoded MP3 samples to independently reconstructed speech.

Recognition of a lossy encode can change even when its waveform does not.
This check is additional physical evidence, never a substitute for checking
the source recording against the complete lesson script.
"""
import math


def compare(reference, encoded, rate=16000):
    import numpy as np
    a = np.asarray(reference, dtype=np.float64)
    b = np.asarray(encoded, dtype=np.float64)
    if (a.ndim != 1 or a.shape != b.shape or len(a) < rate or
            not np.isfinite(a).all() or not np.isfinite(b).all()):
        raise ValueError('Codec changed sample count or produced invalid samples')
    energy = float(np.dot(a, a))
    if energy <= 1e-10: raise ValueError('No reference speech signal')
    gain = float(np.dot(a, b) / energy)
    if not .9 <= gain <= 1.1: raise ValueError('Codec changed the reference level excessively')
    residual = b - gain * a
    relative = float(np.dot(residual, residual) / (gain * gain * energy))
    if relative > .0002: raise ValueError('Codec waveform differs from verified source speech')
    worst = 0.
    width = max(1, rate // 4)
    for start in range(0, len(a), width):
        ref = gain * a[start:start + width]; out = b[start:start + width]
        power = float(np.dot(ref, ref) / len(ref))
        if power > 10 ** (-45 / 10):
            error = float(np.dot(out-ref, out-ref) / len(ref) / power)
            worst = max(worst, error)
            if error > .01: raise ValueError('Codec changed a local speech window')
        elif float(np.dot(out, out) / len(out)) > 10 ** (-42 / 10):
            raise ValueError('Codec introduced sound in a quiet reference window')
    return {'algorithm': 'decoded-pcm-codec-fidelity-v1', 'samples': len(a), 'sampleRate': rate,
            'gain': gain, 'relativeResidualEnergy': relative, 'worstSpeechWindowResidual': worst,
            'gainAdjustedSnrDb': -10 * math.log10(max(relative, 1e-30)), 'passed': True}
