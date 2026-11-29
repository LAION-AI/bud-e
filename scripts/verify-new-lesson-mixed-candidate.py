"""Reconstruct a private mixed candidate with fresh dual ASR; never publish.

The production CLI uses fixed local models, explicit original inputs, pinned
proofs and a private lock. Stored diagnostic or approval flags are not evidence.
"""
import argparse
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('mixed_candidate_mp3_check', HERE / 'verify-new-lesson-mixed-mp3.py')
mp3 = importlib.util.module_from_spec(spec); spec.loader.exec_module(mp3)
pcm, live, fleet = mp3.pcm, mp3.live, mp3.fleet
spec = importlib.util.spec_from_file_location('mixed_asset_installer', HERE / 'publish-new-lesson-mixed-assets.py')
installer = importlib.util.module_from_spec(spec); spec.loader.exec_module(installer)
spec = importlib.util.spec_from_file_location('flat_asset_installer', HERE / 'publish-new-lesson-flat-assets.py')
flat_installer = importlib.util.module_from_spec(spec); spec.loader.exec_module(flat_installer)


def snapshot_candidate(candidate_path, candidate_sha, post_proof, post_sha):
    """Interpret exactly the bytes read and hashed from each open descriptor."""
    candidate_path, post_proof = Path(candidate_path), Path(post_proof)
    if (candidate_path.name != 'candidate.json' or
            not re.fullmatch(r'[0-9a-f]{64}', str(candidate_sha)) or
            not re.fullmatch(r'[0-9a-f]{64}', str(post_sha))):
        raise ValueError('Invalid candidate or proof pin')
    candidate_bytes = installer.read_pinned(candidate_path, candidate_sha)
    post_bytes = installer.read_pinned(post_proof, post_sha)
    record = json.loads(candidate_bytes)
    if not isinstance(record, dict) or record.get('schema') != 'new-lesson-mixed-private-candidate-v1' or record.get('postEncodeProofSha256') != post_sha:
        raise ValueError('Candidate schema or proof binding differs')
    artifacts = record.get('artifacts')
    if not isinstance(artifacts, dict) or set(artifacts) != {'audio.mp3','transcript.txt','manifest.json','metadata.patch'}:
        raise ValueError('Incomplete candidate')
    if {p.name for p in candidate_path.parent.iterdir()} != set(artifacts) | {'candidate.json'}:
        raise ValueError('Unexpected candidate artifacts')
    payloads = {}
    for name, sha in artifacts.items():
        if not re.fullmatch(r'[0-9a-f]{64}', str(sha)):
            raise ValueError('Invalid artifact pin')
        payloads[name] = installer.read_pinned(candidate_path.parent/name, sha)
    expected_manifest = json.dumps({'audioSha256':artifacts['audio.mp3'], 'transcriptSha256':artifacts['transcript.txt']},
                                   sort_keys=True,separators=(',',':')).encode('utf-8')
    bundle = 'bundle-' + installer.sha(expected_manifest)
    metadata = record.get('metadata')
    if (payloads['manifest.json'] != expected_manifest or record.get('bundleName') != bundle or
            record.get('mp3Sha256') != artifacts['audio.mp3'] or not isinstance(metadata,dict) or
            metadata.get('src') != '/learning-audio/'+bundle+'/audio.mp3' or
            metadata.get('transcript') != '/learning-audio/'+bundle+'/transcript.txt'):
        raise ValueError('Candidate bundle binding differs')
    return candidate_bytes, post_bytes, record, payloads


def verify(candidate_path, candidate_sha, post_proof, post_sha, episode, checked, source_audio,
           source_proof, batch, binding, repos, checked_path, recognize, recheck, context, temp_parent):
    """Rerender, re-recognize and compare every candidate byte under caller lock."""
    candidate_path, post_proof = Path(candidate_path), Path(post_proof)
    candidate_bytes, post_bytes, record, payloads = snapshot_candidate(candidate_path, candidate_sha, post_proof, post_sha)
    artifacts = record['artifacts']; names = set(artifacts)
    with tempfile.TemporaryDirectory(prefix='.mixed-verify-', dir=temp_parent) as temp:
        root = Path(temp)
        fresh = mp3.run(episode, checked, source_audio, source_proof, root/'diagnostic', recognize, recheck, context)
        if fresh['mp3Sha256'] != record.get('mp3Sha256'):
            raise ValueError('Freshly encoded MP3 differs from candidate')
        reproduced = mp3.candidate.create(root/'candidate', batch, binding, episode, checked, root/'diagnostic/audio.mp3',
                         fresh['mp3Sha256'], {'duration':fresh['freshAnalysis']['duration'], 'proofSha256':post_sha},
                         repos, checked_path, recheck)
        if reproduced != record or installer.read_pinned(root/'candidate/candidate.json', candidate_sha) != candidate_bytes:
            raise ValueError('Candidate metadata or provenance does not reconstruct')
        for name in names:
            if installer.read_pinned(root/'candidate'/name, artifacts[name]) != payloads[name]:
                raise ValueError('Candidate audio, transcript or patch differs')
        if (recheck() != checked or snapshot_candidate(candidate_path, candidate_sha, post_proof, post_sha) !=
                (candidate_bytes, post_bytes, record, payloads)):
            raise ValueError('Evidence changed during verification')
    return {'candidateSha256':candidate_sha, 'mp3Sha256':fresh['mp3Sha256'], 'reconstructed':True,
            'releaseApproved':False, 'adoptionAllowed':False, 'humanListeningReview':False,
            'limitations':'Fresh ASR is imperfect; audio/model origins and reviewer identities are unauthenticated; no listening.'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('batch','binding','segment-review','choices','fleet-work','pins','source-selection','audio','proof',
                 'model-baseline','candidate','post-proof'):
        p.add_argument('--'+name, type=Path, required=True)
    for name in ('task-id','choices-sha256','proof-sha256','model-baseline-sha256','candidate-sha256','post-proof-sha256'):
        p.add_argument('--'+name, required=True)
    p.add_argument('--publish-assets', action='store_true')
    p.add_argument('--publish-flat-assets', action='store_true')
    p.add_argument('--patch-output', type=Path)
    a = p.parse_args(); pcm.preflight.limits.check_limits()
    if a.publish_assets:
        raise ValueError('Public asset installation is disabled until post-commit visibility is fail-closed')
    # The current public route and validator accept flat names only. Two flat
    # links cannot be committed atomically; do not expose a partial pair.
    if a.publish_flat_assets != (a.patch_output is not None): raise ValueError('Flat publication requires an explicit private patch output')
    paths = (a.batch,a.binding,a.segment_review,a.choices,a.fleet_work,a.pins,a.source_selection,a.audio,a.proof,a.model_baseline,a.candidate,a.post_proof)
    if any(not x.is_absolute() or x.is_symlink() or not x.exists() or not x.resolve().is_relative_to(pcm.preflight.PRIVATE.resolve()) for x in paths):
        raise ValueError('Explicit private original inputs required')
    for x in (a.binding,a.segment_review,a.choices,a.pins,a.source_selection,a.audio,a.proof,a.model_baseline,a.candidate,a.post_proof):
        if not x.is_file() or x.stat().st_mode & 0o077 or x.parent.stat().st_mode & 0o077:
            raise ValueError('Evidence and parent must be private')
    pins = (a.choices_sha256,a.proof_sha256,a.model_baseline_sha256,a.candidate_sha256,a.post_proof_sha256)
    if any(not re.fullmatch(r'[0-9a-f]{64}', x) for x in pins): raise ValueError('Invalid SHA pin')
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', MKL_NUM_THREADS='2')
    with open(pcm.preflight.PRIVATE / '.fleet-retake-review.lock','a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        live.verify_model_baseline(a.model_baseline,a.model_baseline_sha256)
        model_hash = live.fingerprint([], (live.WHISPER, live.PARAKEET))
        def check():
            if pcm.digest(a.choices) != a.choices_sha256 or pcm.digest(a.proof) != a.proof_sha256:
                raise ValueError('Original input changed')
            live.verify_model_baseline(a.model_baseline,a.model_baseline_sha256)
            if live.fingerprint([], (live.WHISPER, live.PARAKEET)) != model_hash: raise ValueError('Models changed')
            return pcm.preflight.check(a.batch,a.binding,a.segment_review,a.choices,a.fleet_work,a.task_id,a.pins,a.source_selection)
        checked = check(); binding = pcm.preflight.read(a.binding)
        episode, _ = pcm.preflight.review.validate(a.batch,binding)
        from faster_whisper import WhisperModel
        whisper = WhisperModel(str(live.WHISPER),device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
        para = fleet.asr.build_model(live.PARAKEET,2)
        def compute(path):
            x,y,_,_ = fleet.recognize(whisper,para,path); return x,y
        recognize = mp3.recognition_cache(a.fleet_work, a.model_baseline_sha256, compute)
        context = {'proofSha256':a.proof_sha256,'choicesSha256':a.choices_sha256,'modelBaselineSha256':a.model_baseline_sha256}
        result = verify(a.candidate,a.candidate_sha256,a.post_proof,a.post_proof_sha256,episode,checked,a.audio,
                        pcm.preflight.read(a.proof),a.batch,binding,pcm.preflight.review.REPOS,
                        live.stage.editorial.prepare.checked_path,recognize,check,context,a.candidate.parent.parent)
        if a.publish_flat_assets:
            if (not a.patch_output.is_absolute() or not a.patch_output.resolve().is_relative_to(pcm.preflight.PRIVATE.resolve()) or
                    any(a.patch_output.resolve().is_relative_to(p.resolve()) for p in (a.fleet_work,a.batch,a.candidate.parent))):
                raise ValueError('Patch output must be private and outside input directories')
            snap = snapshot_candidate(a.candidate,a.candidate_sha256,a.post_proof,a.post_proof_sha256)
            expected_pcm = pcm.verify_pcm(episode,checked,a.audio,pcm.preflight.read(a.proof))
            def flat_check():
                if (snapshot_candidate(a.candidate,a.candidate_sha256,a.post_proof,a.post_proof_sha256) != snap or
                        pcm.verify_pcm(episode,checked,a.audio,pcm.preflight.read(a.proof)) != expected_pcm or check() != checked):
                    raise ValueError('Evidence changed before flat publication')
            result['publication'] = flat_installer.publish(snap[2],snap[3],result,
                                          Path('/var/lib/bude-learning-audio'),a.patch_output,flat_check)
        if a.publish_assets:
            if (not a.patch_output.is_absolute() or not a.patch_output.resolve().is_relative_to(pcm.preflight.PRIVATE.resolve()) or
                    a.patch_output.resolve().is_relative_to(a.fleet_work.resolve()) or
                    a.patch_output.resolve().is_relative_to(a.batch.resolve()) or
                    a.patch_output.resolve().is_relative_to(a.candidate.parent.resolve())):
                raise ValueError('Patch output must be private and outside input directories')
            expected_pcm = pcm.verify_pcm(episode,checked,a.audio,pcm.preflight.read(a.proof))
            def publication_check():
                installer.read_pinned(a.post_proof,a.post_proof_sha256)
                snapshot_candidate(a.candidate,a.candidate_sha256,a.post_proof,a.post_proof_sha256)
                if (pcm.verify_pcm(episode,checked,a.audio,pcm.preflight.read(a.proof)) != expected_pcm or check() != checked):
                    raise ValueError('Evidence changed before asset installation')
            result['publication'] = installer.publish(a.candidate,a.candidate_sha256,result,
                                      Path('/var/lib/bude-learning-audio'),a.patch_output,publication_check)
    print(json.dumps(result))


if __name__ == '__main__': main()
