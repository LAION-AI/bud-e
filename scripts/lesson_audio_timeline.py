"""Processing-aware clip timing, without changing a producer report.

The new producer explicitly states its ASR/timeline are pre-conversion. Its
post-conversion assembly is reconstructed from declared converted clip durations
plus full scripted gaps and thinking pauses. Use only this observed structural
shape, and require it to equal the actual decoded PCM duration exactly.
This is structural timing evidence, never speech/content approval.
"""
import hashlib
import json
import math

RATE = 48000
ALGORITHM = 'voice-conversion-contiguous-script-gaps-v1'
CONVERTER = 'laion/Humaneness-Voice-Converter'
CONVERTER_REVISION = '952ef56c945763be50432738e31a32c30b359619'


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def frames(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('Invalid processing duration')
    frame = round(value * RATE)
    if abs(frame / RATE - value) > 1e-8:
        raise ValueError('Processing duration is not an exact PCM frame')
    return frame


def resolve(episode, report, decoded_samples, sample_rate=16000):
    """Return exact reconstructed intervals or the untouched raw report table."""
    raw = report['timeline']; actual = decoded_samples / sample_rate
    conversion = report.get('voice_conversion')
    if not conversion or episode.get('options', {}).get('voice_conversion') is False:
        return raw, None
    if (not isinstance(conversion, dict) or conversion.get('converter') != CONVERTER or
            conversion.get('revision') != CONVERTER_REVISION or conversion.get('experimental') is not False or
            report.get('script', {}).get('options', {}).get('voice_conversion') is not True or
            report.get('provenance', {}).get('voice_conversion') is not True):
        raise ValueError('Unsupported or mismatched conversion timing provenance')
    converted = conversion.get('turns'); speech = [i for i, turn in enumerate(episode['turns']) if turn['type'] == 'speech']
    if (not isinstance(converted, list) or [row.get('turn') for row in converted] != speech or
            [row.get('turn') for row in raw] != speech or episode['turns'][-1].get('type') != 'speech'):
        raise ValueError('Incomplete converted speech coverage')
    if frames(actual) != round(decoded_samples * RATE / sample_rate):
        raise ValueError('Invalid decoded sample count')
    by_turn = dict(zip(speech, zip(raw, converted))); clock = 0; resolved = []
    for index, turn in enumerate(episode['turns']):
        if turn['type'] == 'pause':
            if type(turn.get('duration_ms')) is not int or turn['duration_ms'] < 0:
                raise ValueError('Invalid declared pause')
            clock += turn['duration_ms'] * (RATE // 1000); continue
        source, vc = by_turn[index]
        if (vc.get('speaker') != turn.get('speaker') or source.get('speaker') != turn.get('speaker') or
                source.get('text') != turn.get('text') or vc.get('reference') != ('reference_s1' if turn.get('speaker') == 'host' else 'reference_s2') or
                vc.get('target_sha256') != report.get('provenance', {}).get('references', {}).get(turn.get('speaker'), {}).get('sha256') or
                not isinstance(vc.get('target_sha256'), str) or len(vc['target_sha256']) != 64 or
                frames(vc.get('seconds')) != frames(source['end_s'] - source['start_s']) or frames(vc.get('seconds')) <= 0):
            raise ValueError('Converted clip does not match its exact original turn')
        start = clock; clock += frames(vc['seconds'])
        resolved.append({'turn': index, 'speaker': turn['speaker'], 'text': turn['text'],
                         'start_s': start / RATE, 'end_s': clock / RATE,
                         'timing_basis': ALGORITHM, 'original_report_start_s': source['start_s'],
                         'original_report_end_s': source['end_s']})
        if index + 1 < len(episode['turns']):
            gap = turn.get('pause_after_ms', 0)
            if type(gap) is not int or gap < 0:
                raise ValueError('Invalid scripted speech gap')
            clock += gap * (RATE // 1000)
    # Codec decoding at 16 kHz may differ by at most one output PCM sample.
    if abs(clock / RATE - actual) > 1 / sample_rate:
        raise ValueError('Converted assembly does not equal actual decoded PCM duration')
    enhancement = report.get('sidon_enhancement')
    if enhancement:
        if (not isinstance(enhancement, dict) or frames(enhancement.get('input_seconds')) != clock or
                frames(enhancement.get('output_seconds')) != clock):
            raise ValueError('Enhancement changed duration or assembly metadata differs')
    evidence = {'algorithm': ALGORITHM, 'sampleRate': RATE, 'totalFrames': clock,
                'decodedSamples': decoded_samples, 'decodedSampleRate': sample_rate,
                'originalTimelineSha256': sha(raw), 'resolvedTimelineSha256': sha(resolved),
                'voiceConversionSha256': sha(conversion), 'converterRevision': CONVERTER_REVISION,
                'contentVerified': False, 'reportModified': False}
    return resolved, evidence


def from_result(episode, report, result, samples):
    """Old immutable proofs retain their explicitly raw-timeline semantics."""
    declared = result.get('timelineResolution')
    if declared is None:
        return report['timeline']
    resolved, evidence = resolve(episode, report, len(samples))
    if declared != evidence:
        raise ValueError('Processing-aware timing proof does not reconstruct')
    return resolved
