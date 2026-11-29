"""One-off, hash-pinned 1094 splice; no adoption, publishing, network or GPU.

Must run under a cgroup capped at 4 GiB and 150% CPU, with local ASR models.
Writes only a new private review folder. Any ASR uncertainty rejects the splice.
"""
import fcntl
import importlib.util
import json
import os
import argparse
from pathlib import Path
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('splice1094_review', HERE / 'review-fleet-podcasts.py')
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
ROOT = Path('/mnt/md3/spirit/bude-podcast-production')
FLEET = ROOT / 'fleet-de-20261115'
B1 = FLEET / 'batches/retake-sort-secret-final-03'
B2 = FLEET / 'batches/retake-sort-gpt-revisions-01'
R1 = B1 / 'private-reviews/review-eaj9jxbh'
R2 = B2 / 'private-reviews/review-uy302thk'
INV = ROOT / 'audio-cleanup-20261115/inventory-before-fleet-adoption.json'
MODEL = ROOT / 'audio-cleanup-20261115/parakeet-int8'
M1 = FLEET / 'tasks/retake-sort-secret-final-03/materialized.json'
M2 = FLEET / 'tasks/retake-sort-gpt-revisions-01/materialized.json'
PINS = {
    INV: '03f7ddc52f9ef7bd7762e22d9dde78474f6bca23737f3e205114aa8c5f23a7c7',
    M1: 'ece12cfe240ab68debb822d08e23890e92fb75f8ec3047c18503efe06ca372d8',
    M2: 'bf229079fc9e84479851e853891f2d42b1c39fa9d435d513b1c6a2c94e116cdb',
    B1/'episode.json': '48071598211579e59aa3b0a44827d956bb622be80b07e60a5da8744eb17578c0',
    B1/'mapping.json': '2eff6e3171f14cf95f51fd395f63f9b3619cad87808ab774370debd2a90517eb',
    B1/'original.mp3': 'dc3eed18cf67027c270a5eea824fc05b3ee4b03de7db9bc788e4133a006660f7',
    B1/'report.json': 'a1bf7f346603384cd6b6eec314aec29805d710936d1dd26ba0245b0d302dc5ea',
    R1/'results.json': '7c62b445ae87f269e1e963a82a6b51d40325e617714bc13d703c56a67da49bc2',
    R1/'01094/result.json': 'd9436eb17775b21d0cf2bc33dee22b0030c2a2d70bade384134a204145fdacdf',
    R1/'01094/turn-0000-audit.json': 'c538291604d93040ed4672ad1b427355f244305bbbba1075dd4f7ea054866747',
    R1/'01094/turn-0001-audit.json': 'd0b7a8cf26ef982664e9eadb480e306438c8fa3929d99b24e9ac40d2f1ca4e23',
    R1/'01094/turn-0002-audit.json': 'b7e2a722391d87768677d7520fb34930966206d45a57c0ebe7c4a691ceb79c43',
    R1/'01094/raw-0000.wav': '326b22bf97435c77e52f848b9b6376100e7914266ad6d732ec0f594933a7fd18',
    R1/'01094/raw-0001.wav': 'd58eb618c214cc9d9b3a7bce3bffecb24d217812b76646def7d462171ed5128f',
    R1/'01094/raw-0002.wav': '59ac3bd9a6bda1baee6c1b553f811af43726ef49877f1633e6f30a95ee4f5dbd',
    B2/'episode.json': '09f8ea79f751cbd830fc50f5e34a02ae39251d4bda44941170902dda8d923c02',
    B2/'mapping.json': '1d92e8cabf06fc2d8a9f01977f6babfe08c651d9a30f93242e167403fd5769c0',
    B2/'original.mp3': '6645057a2c5e16b6360c192e9c844f101ac8fb4fdb48626452949bdef2b41896',
    B2/'report.json': 'def1bebcf0327ddb22bb21a720e7b089629cf4a4641d5f2041c549fbeb3b2954',
    R2/'results.json': '2b3c243ba0d9b945282773bb97cfbf109fd56a7a5154386431711c90de585a1d',
    R2/'01094/result.json': '8e734a43d2f25bfdd906528e6d1a3727457b20da17e5bbfb62d82eb5eaa62cd8',
    R2/'01094/turn-0002-audit.json': 'eeae2f70eb084dfe93e7c3151de83090a1222d4281f4e3dc444fd0e426bcec4e',
    R2/'01094/raw-0002.wav': 'c6c3b932c6f3fbf1764ee6569142247aa7a89c75cd4b82e9a64d379483c773d5',
}
IDENTITY = '18d220f3f029db39ef3cbef8248716afc3d1ac8f2cf7b1653657d1db9286bbb9'


def normalized(words):
    """Only these named algorithm spellings and exact grouped numerals."""
    result = []
    for word in words:
        w = dict(word)
        token = w['word']
        if token.lower() in ('bubblesort', 'quicksort', 'quiksort'):
            w['word'] = 'BubbleSort' if token.lower() == 'bubblesort' else 'QuickSort'
        if token == '.000' and result and result[-1]['word'] in ('500', '10'):
            result[-1]['word'] += '.000'
            result[-1]['end'] = w['end']
        else:
            result.append(w)
    return result


def exact(text, words):
    checked = normalized(words)
    c = r.cleanup.transcript_check(text, checked)
    return bool(r.strict_match(text, checked) and c['anchor'] and c['anchor']['index'] == len(checked)-1)


def check_limits():
    line = next(x for x in Path('/proc/self/cgroup').read_text().splitlines() if x.startswith('0::'))
    folder = Path('/sys/fs/cgroup') / line[3:].lstrip('/')
    limit = (folder/'memory.max').read_text().strip()
    quota, period = (folder/'cpu.max').read_text().split()
    if limit == 'max' or int(limit) > 4 * 1024**3 or quota == 'max' or int(quota) / int(period) > 1.5:
        raise ValueError('A 4 GiB / 150% CPU cgroup is required')


def verify_inputs():
    for path, expected in PINS.items():
        if r.digest(path) != expected:
            raise ValueError('Pinned input changed: ' + str(path))
    inventory = r.read(INV)
    entry = inventory['entries'][1094]
    if entry['identity'] != IDENTITY:
        raise ValueError('Inventory identity mismatch')
    audits = []
    for batch, folder, manifest, numbers in ((B1, R1, M1, (0, 1, 2)), (B2, R2, M2, (2,))):
        episode, mapping, report = (r.read(batch/n) for n in ('episode.json', 'mapping.json', 'report.json'))
        r.validate_batch(episode, mapping, report, inventory)
        r.check_source_hashes(batch/'original.mp3', batch/'report.json', r.read(manifest))
        rows = [x for x in r.read(folder/'results.json')['results'] if x['originalInventoryIndex'] == 1094]
        local = r.read(folder/'01094/result.json')
        if len(rows) != 1 or rows[0] != local or local['originalIdentity'] != IDENTITY or local['originalText'] != entry['text']:
            raise ValueError('Review result or identity mismatch')
        chosen = [x for x in mapping if x['originalInventoryIndex'] == 1094]
        if len(chosen) != 1 or local['editorialRevision'] != chosen[0].get('editorialRevision'):
            raise ValueError('Source revision mismatch')
        timeline = {x['turn']: x for x in report['timeline']}
        for n in numbers:
            audit = r.read(folder / f'01094/turn-{n:04d}-audit.json')
            t = timeline[n]; raw = folder / f'01094/raw-{n:04d}.wav'
            if (n not in range(chosen[0]['firstTurn'], chosen[0]['endTurn']) or audit['turn'] != n or
                    audit['text'] != t['text'] or audit['sourceSha256'] != PINS[batch/'original.mp3'] or
                    audit['reportSha256'] != PINS[batch/'report.json'] or audit['rawSha256'] != PINS[raw] or
                    audit['sourceStart'] != t['start_s'] or audit['sourceEnd'] != t['end_s'] or
                    not exact(audit['text'], audit['whisperWords']) or not exact(audit['text'], audit['parakeetWords'])):
                raise ValueError('Source turn evidence is incomplete or has a tail')
            audits.append((batch, raw, audit))
    return entry, audits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gap', choices=('0.08', '0.30'), required=True,
                        help='Only the two explicitly authorized retry gaps')
    gap = float(parser.parse_args().gap)
    check_limits()
    os.umask(0o077)
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    if not (MODEL/'encoder-model.int8.onnx').is_file() or not (r.WHISPER_SMALL/'model.bin').is_file():
        raise ValueError('Local ASR models required')
    with open(ROOT/'.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        entry, audits = verify_inputs()
        out = Path(tempfile.mkdtemp(prefix='splice-1094-', dir=B1/'private-reviews'))
        parts, proof = [], []
        for i, (batch, raw, audit) in enumerate(audits):
            recreated = out/f'source-{i:02d}.wav'
            start, end = audit['sourceStart'], audit['sourceEnd']
            r.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(start), '-t', str(end-start), '-i', str(batch/'original.mp3'), '-ar', '16000', '-ac', '1', '-c:a', 'pcm_s16le', str(recreated)])
            if r.digest(recreated) != PINS[raw]:
                raise ValueError('Raw clip is not the reported source slice')
            quiet = r.cleanup.quiet_intervals(r.samples(raw))
            if quiet != audit['quietIntervals']:
                raise ValueError('Quiet measurement changed')
            duration = len(r.samples(raw))/16000
            tail = next(((a,b) for a,b in quiet if b >= duration-.011 and b-a >= .25), None)
            if not tail:
                raise ValueError('No safe measured final quiet')
            cut = min(duration, tail[0]+.2)
            if any(words[-1]['end'] > cut-.1 for words in (audit['whisperWords'], audit['parakeetWords'])):
                raise ValueError('Fade overlaps an ASR word ending')
            part = out/f'part-{i:02d}.wav'
            r.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-i', str(raw), '-t', str(cut), '-af', f'afade=t=out:st={cut-.1}:d=0.1', '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le', str(part)])
            parts.append(part)
            proof.append({'turn': audit['turn'], 'text': audit['text'], 'rawSha256': PINS[raw], 'auditSha256': r.digest(batch/('private-reviews/review-eaj9jxbh' if batch == B1 else 'private-reviews/review-uy302thk')/f'01094/turn-{audit["turn"]:04d}-audit.json'), 'sourceSha256': PINS[batch/'original.mp3'], 'reportSha256': PINS[batch/'report.json'], 'keepRanges': [[0,cut]], 'quietIntervals': quiet, 'sha256': r.digest(part), 'whisperWords': audit['whisperWords'], 'parakeetWords': audit['parakeetWords']})
        output = out/'retake.wav'
        args = ['ffmpeg','-nostdin','-v','error','-threads','1']
        for p in parts: args += ['-i',str(p)]
        filters = [f'[{i}:a]apad=pad_dur={gap if i < len(parts)-1 else 0}[p{i}]' for i in range(len(parts))]
        filters.append(''.join(f'[p{i}]' for i in range(len(parts)))+f'concat=n={len(parts)}:v=0:a=1[out]')
        r.command(args + ['-filter_complex_threads','1','-filter_complex',';'.join(filters),'-map','[out]','-ar','48000','-ac','1','-c:a','pcm_s16le',str(output)])
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(r.WHISPER_SMALL), device='cpu', compute_type='int8', cpu_threads=2, local_files_only=True)
        para = r.asr.build_model(MODEL, 2)
        a, b, duration, windows = r.recognize(whisper, para, output)
        text = ' '.join(x['text'] for _, _, x in audits)
        quiet = r.cleanup.quiet_intervals(r.samples(output))
        reasons = []
        if not exact(text, a) or not exact(text, b): reasons.append('assembled dual-ASR mismatch or tail')
        if any(y-x > 1 for x,y in quiet): reasons.append('assembled silence longer than one second')
        verify_inputs()
        raw_proof = {'sha256': r.digest(output), 'gapSeconds': gap, 'whisperWords': a, 'parakeetWords': b, 'parakeetWindows': windows, 'quietIntervals': quiet, 'parts': proof, 'pins': {str(k):v for k,v in PINS.items()}, 'humanListeningReview': False}
        r.save(out/'raw-proof.json', raw_proof)
        revision = {'inventoryIndex':1094, 'originalIdentity':IDENTITY, 'beforeText':entry['text'], 'afterText':text, 'approved':True,
                    'reason':'Independent editorial review: table-scale estimates; fixed Bubble Sort passes and balanced Quick Sort assumptions. Comparison counts depend on implementation and counting convention.'}
        result = {'originalInventoryIndex':1094, 'originalLesson':entry['lesson'], 'originalIdentity':IDENTITY, 'originalText':entry['text'], 'exactText':text, 'editorialRevision':revision,
                  'sourceSha256':PINS[B1/'original.mp3'], 'reportSha256':PINS[B1/'report.json'], 'path':str(output), 'sha256':r.digest(output), 'duration':duration, 'words':a,
                  'asrProof':{'whisperModel':'Systran/faster-whisper-small', 'whisperRevision':'536b0662742c02347bc0e980a01041f333bce120', 'parakeetRevision':r.asr.MODEL_REVISION, 'whisperWords':a, 'parakeetWords':b, 'parakeetWindows':windows, 'parts':proof},
                  'passed':not reasons, 'reasons':reasons, 'humanListeningReview':False,
                  'scopedEditorialDecision':{'originalReviewSha256':PINS[R1/'results.json'], 'audioSha256':r.digest(output), 'rawProofSha256':r.digest(out/'raw-proof.json'), 'basis':'Only exact Bubble/Quick Sort spellings and split 500.000 / 10.000 tokens normalized; no number, negation, word or tail waiver; two distinct source recordings are separately pinned.', 'humanListeningReview':False}}
        r.save(out/'results.json', {'results':[result]})
        print(json.dumps({'output':str(out/'results.json'), 'passed':not reasons, 'reasons':reasons}), flush=True)


if __name__ == '__main__': main()
