"""One pinned 793 re-review: Whisper Bertha -> Berta, nothing else.

Offline, CPU-only; shared review lock and 4 GiB / 150% cgroup required.
Never adopt or publish. The older Bias/Bayes quarantine remains untouched.
"""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('review793_bertha', HERE/'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
BATCH = ROOT/'fleet-de-20261115/batches/retake-four-short-03'
REVIEW = BATCH/'private-reviews/review-5gdbnk05'
INV = ROOT/'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MANIFEST = ROOT/'fleet-de-20261115/tasks/retake-four-short-03/materialized.json'
MODEL = ROOT/'audio-cleanup-20261115/parakeet-int8'
PINS = {
    INV:'03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
    MANIFEST:'d04a050fdb18b31f2441d178a0d6e6dc33e9127009b51bd7de9e6dbca25ba1d8',
    BATCH/'episode.json':'8349dcfa104ca60fa2e50160a0d481b52cf1c4fb4724bbb7fcc2d9761194dc88',
    BATCH/'mapping.json':'c16c0f5a6f6eb220261eceb6999a5f59b521d12661e059feb5966efea3fd88d9',
    BATCH/'original.mp3':'ba4028bd353b51706523459f960d6e8720fe32453e46e2bb62acfcda7ea04067',
    BATCH/'report.json':'8aca3efa3ec1a662f51c8ea5f04e3d3dd1f8af3cbe1f4506922a7e044944be80',
    REVIEW/'results.json':'8330f2df46bdf2698e3dcbc25e330c93e870cb9fc8b3e527c5b060fccbde3a17',
    REVIEW/'00793/result.json':'2e4626135a8161cad8528e60e7f5369f6277e2f65cb859c8a8258829368f083b',
    REVIEW/'00793/turn-0008-audit.json':'d091f4125cf5c96d0018c24fae5d09068324da9d921276a7113393ccf3b13146',
    REVIEW/'00793/turn-0009-audit.json':'ef30aa44dd205a1b1f2aefb17cb87e7c7e9412616b6916f93fd4c87ce00de5cc',
    REVIEW/'00793/turn-0010-audit.json':'e5ad09a16e5134b86a5e709caf2f367f13a8c4dc777c3751f7cfad8bc79acc36',
    REVIEW/'00793/turn-0011-audit.json':'87630d6f9102d17ec9fea96116e2619a0994ae85a182d0d3c160efce4ba91093',
    REVIEW/'00793/raw-0008.wav':'31652fb7bd10c141b0882bb4d934cdd722920b56b546bb9e2af8feb37e36f7cf',
    REVIEW/'00793/raw-0009.wav':'d4f3c44089d1d6296bbb905ba9593652cbf8696779241cc1137b541ec4a8d455',
    REVIEW/'00793/raw-0010.wav':'7dbd0f5a8f5443424a98a9ab467df3d2b1e426503921f9fd9a953a446d80381a',
    REVIEW/'00793/raw-0011.wav':'30e4a3fe0f1c1b0e6847a6e0a4a2f98cb1af4d41fffd970e517144a64ab09da5',
}
IDENTITY='d800a1a4f2e8f7f35120bb1b097653df538b2cf7177c229b33e09f91517da10b'


def normalize_whisper(words):
    result = [dict(w) for w in words]
    names = [w['word'].strip('.,!?').casefold() for w in result]
    hits = [i for i, word in enumerate(names) if word == 'bertha']
    if len(hits) > 1: raise ValueError('Repeated Bertha is not authorized')
    if hits:
        i = hits[0]
        if names[max(0,i-1):i+5] != ['wörter','bertha','ida','anton','und','sonne']:
            raise ValueError('Bertha outside the pinned spelling context')
        result[i]['word'] = result[i]['word'].replace('Bertha', 'Berta')
    return result


def exact(text, words):
    check = r.cleanup.transcript_check(text, words)
    return bool(r.strict_match(text, words) and check['anchor'] and check['anchor']['index'] == len(words)-1)


def verify_inputs():
    for path, expected in PINS.items():
        if r.digest(path) != expected: raise ValueError('Pinned input changed')
    inventory = r.read(INV)
    episode, mapping, report = (r.read(BATCH/n) for n in ('episode.json','mapping.json','report.json'))
    r.validate_batch(episode, mapping, report, inventory)
    r.check_source_hashes(BATCH/'original.mp3', BATCH/'report.json', r.read(MANIFEST))
    selected = [m for m in mapping if m['originalInventoryIndex'] == 793]
    rows = [x for x in r.read(REVIEW/'results.json')['results'] if x['originalInventoryIndex'] == 793]
    local = r.read(REVIEW/'00793/result.json')
    if (len(selected) != 1 or len(rows) != 1 or rows[0] != local or local['originalIdentity'] != IDENTITY or
            local.get('passed') is not False or local.get('reasons') != ['turn 8: independent ASR mismatch'] or
            local['editorialRevision'] != selected[0].get('editorialRevision') or
            list(range(selected[0]['firstTurn'],selected[0]['endTurn'])) != [8,9,10,11]):
        raise ValueError('Unexpected mapping or review')
    timeline = {t['turn']:t for t in report['timeline']}
    for turn in (8,9,10,11):
        path = REVIEW/f'00793/turn-{turn:04d}-audit.json'; a = r.read(path)
        t = timeline[turn]; raw = REVIEW/f'00793/raw-{turn:04d}.wav'
        if (a['text'] != t['text'] or a['sourceStart'] != t['start_s'] or a['sourceEnd'] != t['end_s'] or
                a['sourceSha256'] != PINS[BATCH/'original.mp3'] or a['reportSha256'] != PINS[BATCH/'report.json'] or
                a['rawSha256'] != PINS[raw] or not exact(a['text'], normalize_whisper(a['whisperWords'])) or
                not exact(a['text'], a['parakeetWords'])):
            raise ValueError('Original dual-ASR or provenance mismatch')
    first = r.read(REVIEW/'00793/turn-0008-audit.json')
    if sum(w['word'].strip('.,!?') == 'Bertha' for w in first['whisperWords']) != 1:
        raise ValueError('Expected exact original Bertha spelling')
    return inventory, episode, mapping, report, selected


def limits():
    line = next(x for x in Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'))
    directory = Path('/sys/fs/cgroup')/line[3:].lstrip('/')
    memory = (directory/'memory.max').read_text().strip()
    quota, period = (directory/'cpu.max').read_text().split()
    if memory == 'max' or int(memory) > 4*1024**3 or quota == 'max' or int(quota)/int(period) > 1.5:
        raise ValueError('4 GiB / 150% cgroup required')


def main():
    limits(); os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    if not (MODEL/'encoder-model.int8.onnx').is_file() or not (r.WHISPER_SMALL/'model.bin').is_file():
        raise ValueError('Local models required')
    with open(ROOT/'.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        inventory, episode, mapping, report, selected = verify_inputs()
        original_read, original_validate, original_recognize = r.read, r.validate_batch, r.recognize
        raw_recognitions = []
        def read(path): return selected if Path(path) == BATCH/'mapping.json' else original_read(path)
        def validate(ep, mp, rp, inv):
            if mp != selected: raise ValueError('Unexpected mapping')
            original_validate(ep, mapping, rp, inv)
        def recognize(whisper, para, path):
            a, b, duration, windows = original_recognize(whisper, para, path)
            raw_recognitions.append({'path':str(path), 'sha256':r.digest(path), 'whisperWords':a, 'parakeetWords':b, 'parakeetWindows':windows})
            name = Path(path).name
            if name.startswith('raw-'):
                turn = int(name[4:8]); text = episode['turns'][turn]['text']
            elif name == 'retake.wav': text = selected[0]['replacementText']
            else: raise ValueError('Unexpected recognition target')
            normalized = normalize_whisper(a)
            if not exact(text, normalized) or not exact(text, b):
                raise ValueError('Fresh dual-ASR mismatch or unverified tail')
            return normalized, b, duration, windows
        out = Path(tempfile.mkdtemp(prefix='scoped-793-bertha-', dir=BATCH/'private-reviews'))
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        r.read, r.validate_batch, r.recognize = read, validate, recognize
        try:
            results = r.process(BATCH, inventory, r.read(MANIFEST), whisper, para, out)
        except ValueError:
            r.save(out/'raw-recognitions.json', {'records':raw_recognitions, 'passed':False})
            print(json.dumps({'output':str(out), 'passed':False, 'reason':'fresh dual-ASR or tail mismatch'}), flush=True)
            return
        raw = out/'raw-recognitions.json'
        r.save(raw, {'records':raw_recognitions, 'passed':len(results)==1 and results[0]['passed']})
        verify_inputs()
        if len(results) != 1 or not results[0]['passed']:
            print(json.dumps({'output':str(out), 'passed':False}), flush=True); return
        row = results[0]
        row['scopedEditorialDecision'] = {'originalReviewSha256':PINS[REVIEW/'results.json'], 'audioSha256':row['sha256'],
            'rawRecognitionsSha256':r.digest(raw), 'basis':'Only Whisper Bertha to Berta, in the exact Wörter–Berta–Ida–Anton–und–Sonne context; all other words, numbers, negations, tails and silence remain strict.', 'humanListeningReview':False}
        r.save(out/'scoped-results.json', {'sourceSha256':PINS[BATCH/'original.mp3'], 'results':[row]})
        print(json.dumps({'output':str(out/'scoped-results.json'), 'passed':True, 'humanListeningReview':False}), flush=True)


if __name__ == '__main__': main()
