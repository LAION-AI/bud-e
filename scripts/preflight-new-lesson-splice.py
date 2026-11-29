"""Fail-closed source-bound splice preflight; never renders or approves.

Every original/retake contribution is individually revalidated. This remains
only evidence preflight: no audio, whole-lesson ASR or release approval.
"""
import argparse
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
from podcast_decode_cache import cache_preflight

HERE = Path(__file__).resolve().parent
def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module

original = load('splice_original_decision', 'verify-new-lesson-original-decision.py')
binding_builder = load('splice_binding', 'create-new-lesson-binding.py')
limits = load('splice_resource_limits', 'review-new-lesson-retakes.py')
retake_evidence = load('splice_retake_evidence', 'verify-new-lesson-retake-evidence.py')
review = original.review
PRIVATE = review.fleet.PRIVATE


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path): return json.loads(Path(path).read_bytes())


SCHALL_CONTEXT_REVISION = 'Sie bewegt sich schnell hin und her. Diese wiederholte Bewegung heißt Schwingung. Auch andere Gegenstände können schwingen und Schall erzeugen.'
SCHALL_PREVIOUS = 'Stell dir vor, jemand zupft eine Gitarrensaite und kurz darauf hörst du einen Ton. Was verbindet die Bewegung der Saite mit deinem Ohr?'
SCHALL_BEFORE = 'Die Saite bewegt sich schnell hin und her. Eine solche wiederholte Bewegung nennt man Schwingung. Auch andere Gegenstände können schwingen und Schall erzeugen.'


def check_revision_context(episode,checked,binding_sha):
    """One pinned anaphoric Schall revision requires its exact original context."""
    clips=checked.get('clips');turns=episode.get('turns')
    if not isinstance(clips,list) or not isinstance(turns,list):raise ValueError('Invalid context inputs')
    matches=[(i,x) for i,x in enumerate(clips) if x.get('text')==SCHALL_CONTEXT_REVISION]
    for i,item in matches:
        if (binding_sha!='0bbc5d113e977497d3acfadf32d24105e6b7be9bf089f0a70f8f41c680408c3c' or
                item.get('turn')!=1 or item.get('origin')!='retake' or not item.get('revision') or i==0 or
                len(turns)<2 or turns[0].get('type')!='speech' or turns[0].get('text')!=SCHALL_PREVIOUS or
                turns[1].get('type')!='speech' or turns[1].get('text')!=SCHALL_BEFORE or
                item.get('speaker')!=turns[1].get('speaker')):
            raise ValueError('Schall pronoun revision has no exact preceding source turn')
        prev=clips[i-1];decision=prev.get('decision')
        if (prev.get('turn')!=0 or prev.get('origin')!='original' or prev.get('text')!=SCHALL_PREVIOUS or prev.get('speaker')!=turns[0].get('speaker') or
                prev.get('clipSha256')!='d62ce7b788a1c86066c8eb8ea748f44cf382321e461d373214ec7ebbaf01cda8' or
                not isinstance(decision,dict) or
                decision.get('decisionSha256')!='568f56a3f6ea83a30f729139a9d8056066e347c5bf0b15e2a1c9b8d32c567e5b' or
                decision.get('decisionProofSha256')!='c198425536b3503eef6cb8c61d32eee5f0ff1cd6f741926a295660d2f5af9572'):
            raise ValueError('Schall pronoun revision lacks pinned original clip and decision proof')


def source_review_bridge(args, binding, segment, row, source_turn):
    """A QA rerun may reuse a retake only for the identical immutable clip.

    Each binding is independently rebuilt by its real verifier. Only ledger
    snapshot bookkeeping may differ; speech/script/source/report/receipt and
    the exact extracted source clip remain identical. No old proof is edited.
    """
    old_binding = read(args.original_binding); old_segment = read(args.original_segment)
    bookkeeping = {'orderSha256', 'receiptSnapshotSha256'}
    if ({k: v for k, v in old_binding.items() if k not in bookkeeping} !=
            {k: v for k, v in binding.items() if k not in bookkeeping} or
            old_segment.get('schema') != 'new-lesson-segment-review-v1' or
            old_segment.get('binding') != old_binding or old_segment.get('bindingSha256') != digest(args.original_binding) or
            old_segment.get('inputs') != segment.get('inputs')):
        raise ValueError('Retake source review is not the same immutable recording and lesson')
    rows = [x for x in old_segment.get('turns', []) if x.get('turn') == source_turn]
    if (len(rows) != 1 or rows[0].get('text') != row['text'] or rows[0].get('clipSha256') != row['clipSha256'] or
            digest(Path(args.original_segment).parent / ('turn-%04d.wav' % source_turn)) != row['clipSha256']):
        raise ValueError('Retake source review uses a different actual source clip')
    return {'basis': 'same-immutable-recording-and-exact-source-clip',
            'originalBindingSha256': digest(args.original_binding), 'originalSegmentSha256': digest(args.original_segment),
            'sourceClipSha256': row['clipSha256']}


def check(batch, binding_path, segment_path, choices_path, fleet_work, task_id, pins_path, source_selection, repos=review.REPOS):
    """Reconstruct every original or independently reviewed retake contribution."""
    batch, binding_path, segment_path, choices_path, fleet_work, pins_path, source_selection = map(
        Path, (batch, binding_path, segment_path, choices_path, fleet_work, pins_path, source_selection))
    files = [binding_path, segment_path, choices_path, pins_path, source_selection]
    before = [digest(x) for x in files]
    binding = read(binding_path); pins = read(pins_path)
    if binding_builder.build(fleet_work, task_id, batch.parent / 'preparation.json', source_selection, pins, repos) != binding:
        raise ValueError('Original Fleet provenance does not reconstruct')
    episode, timeline = review.validate(batch, binding, repos)
    segment = read(segment_path)
    timeline = review.timeline_for_result(batch, episode, segment, timeline)
    inputs = {n: digest(p) for n, p in review.input_paths(batch, binding).items()}
    if (segment.get('schema') != 'new-lesson-segment-review-v1' or segment.get('passed') is not False or
            segment.get('binding') != binding or segment.get('bindingSha256') != before[0] or segment.get('inputs') != inputs):
        raise ValueError('Original segment review is not source bound')
    rows = segment.get('turns')
    choices = read(choices_path).get('contributions')
    if (not isinstance(rows, list) or not isinstance(choices, list) or len(rows) != len(timeline) or len(choices) != len(timeline) or
            [(x.get('turn'), x.get('text')) for x in rows] != [(x['turn'], x['text']) for x in timeline] or
            [x.get('sourceTurn') for x in choices] != [x['turn'] for x in timeline]):
        raise ValueError('Missing, duplicate or reordered source contribution')
    checked = []; retakes = []
    with tempfile.TemporaryDirectory(prefix='lesson-splice-preflight-') as temp:
        for row, choice, item in zip(rows, choices, timeline):
            if choice.get('origin') not in ('original', 'retake'):
                raise ValueError('Unknown source contribution')
            turn = item['turn']; clip = segment_path.parent / f'turn-{turn:04d}.wav'
            if (choice.get('speaker') != episode['turns'][turn]['speaker'] or choice.get('text') != item['text'] or
                    choice.get('clipSha256') != row.get('clipSha256') or clip.is_symlink() or not clip.is_file() or
                    digest(clip) != row.get('clipSha256')):
                raise ValueError('Original clip identity, speaker or text differs')
            extracted = Path(temp) / 'source.wav'
            review.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(item['start_s']),
                '-t', str(item['end_s'] - item['start_s']), '-i', str(batch / 'original.mp3'), '-ar', '16000',
                '-ac', '1', '-c:a', 'pcm_s16le', '-y', str(extracted)])
            if digest(extracted) != row['clipSha256']: raise ValueError('Clip differs from original audio slice')
            if choice['origin'] == 'retake':
                if row.get('passed') is not False:
                    raise ValueError('Retakes may replace only failed original turns')
                config_path, summary_path = Path(choice.get('retakeArgsPath', '')), Path(choice.get('retakeReviewPath', ''))
                if (not config_path.is_absolute() or not summary_path.is_absolute() or config_path.is_symlink() or summary_path.is_symlink() or
                        any(not p.is_file() or not p.resolve().is_relative_to(PRIVATE.resolve()) or p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077 for p in (config_path, summary_path)) or
                        not re.fullmatch(r'[0-9a-f]{64}', str(choice.get('retakeArgsSha256', ''))) or
                        digest(config_path) != choice['retakeArgsSha256']):
                    raise ValueError('Unsafe or changed retake arguments')
                config = read(config_path)
                path_keys = ('original_batch', 'original_binding', 'original_segment', 'retake_selection', 'source_fleet_work', 'source_pins',
                             'source_selection', 'retake_batch', 'retake_fleet_work', 'retake_manifest', 'retake_pins', 'model_baseline')
                value_keys = ('source_task_id', 'retake_task_id', 'retake_pins_sha256', 'model_baseline_sha256')
                if not isinstance(config, dict) or set(config) != set(path_keys + value_keys):
                    raise ValueError('Invalid retake argument schema')
                args = SimpleNamespace(**{k: Path(config[k]) for k in path_keys}, **{k: config[k] for k in value_keys})
                if (args.original_batch.resolve() != batch.resolve() or args.source_fleet_work.resolve() != fleet_work.resolve() or
                        args.source_task_id != task_id):
                    raise ValueError('Retake refers to a different original lesson')
                verified = retake_evidence.verify(args, summary_path, choice.get('retakeReviewSha256'), turn)
                bridge = None
                if verified['sourceBindingSha256'] != before[0] or verified['sourceSegmentReviewSha256'] != before[1]:
                    bridge = source_review_bridge(args, binding, segment, row, turn)
                    if (verified['sourceBindingSha256'] != bridge['originalBindingSha256'] or
                            verified['sourceSegmentReviewSha256'] != bridge['originalSegmentSha256']):
                        raise ValueError('Retake review bridge does not match its actual verified source')
                if (verified['sourceLessonId'] != binding['lessonId'] or verified['beforeText'] != item['text'] or
                        any(chunk['speaker'] != choice['speaker'] for chunk in verified['chunks'])):
                    raise ValueError('Retake source, speaker or original text mismatch')
                checked.append({'turn': turn, 'text': verified['replacementText'], 'speaker': choice['speaker'],
                                'clipPath': str(clip), 'clipSha256': row['clipSha256'], 'origin': 'retake',
                                'chunks': verified['chunks'], 'revision': verified['editorialRevision'],
                                **({'sourceReviewBridge': bridge} if bridge else {})})
                retakes.append((args, summary_path, choice['retakeReviewSha256'], turn, verified, config_path, choice['retakeArgsSha256']))
                continue
            decision_ref = None
            if row.get('passed') is True:
                if any(choice.get(k) is not None for k in ('decisionPath', 'decisionSha256', 'decisionProofPath', 'decisionProofSha256')):
                    raise ValueError('Unexpected decision on an exact original')
                if not review.exact(item['text'], row.get('whisperWords', [])) or not review.exact(item['text'], row.get('parakeetWords', [])):
                    raise ValueError('Original clip is not exact in both ASRs')
            elif row.get('passed') is False:
                dpath, ppath = Path(choice.get('decisionPath', '')), Path(choice.get('decisionProofPath', ''))
                if (not dpath.is_absolute() or not ppath.is_absolute() or dpath.is_symlink() or ppath.is_symlink() or
                        not dpath.is_file() or not ppath.is_file() or
                        any(not p.resolve().is_relative_to(PRIVATE.resolve()) for p in (dpath, ppath)) or
                        any(p.stat().st_mode & 0o077 or p.parent.stat().st_mode & 0o077 for p in (dpath, ppath)) or
                        not re.fullmatch(r'[0-9a-f]{64}', str(choice.get('decisionSha256', ''))) or
                        not re.fullmatch(r'[0-9a-f]{64}', str(choice.get('decisionProofSha256', ''))) or
                        digest(dpath) != choice['decisionSha256'] or digest(ppath) != choice['decisionProofSha256']):
                    raise ValueError('Missing, unsafe or changed individual decision')
                decision = read(dpath)
                if decision.get('turn') != turn: raise ValueError('Decision belongs to a different turn')
                reconstructed = original.verify(decision, batch, binding_path, segment_path, repos)
                if read(ppath) != {**reconstructed, 'decisionSha256': choice['decisionSha256']}:
                    raise ValueError('Original decision proof does not reconstruct')
                decision_ref = {'decisionPath': str(dpath), 'decisionSha256': choice['decisionSha256'],
                                'decisionProofPath': str(ppath), 'decisionProofSha256': choice['decisionProofSha256']}
            else:
                raise ValueError('Original row has no explicit pass/fail')
            checked.append({'turn': turn, 'text': item['text'], 'speaker': choice['speaker'], 'origin': 'original',
                            'clipPath': str(clip), 'clipSha256': row['clipSha256'], 'decision': decision_ref})
    if (before != [digest(x) for x in files] or
            inputs != {n: digest(p) for n, p in review.input_paths(batch, binding).items()} or
            binding_builder.build(fleet_work, task_id, batch.parent / 'preparation.json', source_selection, read(pins_path), repos) != binding or
            any(digest(x['clipPath']) != x['clipSha256'] for x in checked) or
            any(x.get('decision') and (digest(x['decision']['decisionPath']) != x['decision']['decisionSha256'] or
                                   digest(x['decision']['decisionProofPath']) != x['decision']['decisionProofSha256']) for x in checked)):
        raise ValueError('Original evidence changed during preflight')
    for args, summary, summary_sha, turn, expected, config_path, config_sha in retakes:
        if digest(config_path) != config_sha or retake_evidence.verify(args, summary, summary_sha, turn) != expected:
            raise ValueError('Retake evidence changed during preflight')
    check_revision_context(episode,{'clips':checked},before[0])
    return {'schema': 'new-lesson-splice-original-preflight-v1', 'lessonId': binding['lessonId'], 'clips': checked,
            'sourceBindingSha256': before[0], 'sourceSegmentReviewSha256': before[1],
            'rendered': False, 'releaseApproved': False, 'adoptionAllowed': False,
            'limitations': 'Rendering, quiet-boundary handling and full lesson audit are not integrated; no human listening.'}


check = cache_preflight(check, [review.fleet, retake_evidence.retake.fleet])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ('batch', 'binding', 'segment-review', 'choices', 'fleet-work', 'pins', 'source-selection'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--task-id', required=True)
    args = p.parse_args(); limits.check_limits()
    paths = (args.batch, args.binding, args.segment_review, args.choices, args.fleet_work, args.pins, args.source_selection)
    if any(not x.is_absolute() or x.is_symlink() or not x.exists() or not x.resolve().is_relative_to(PRIVATE.resolve()) for x in paths):
        raise ValueError('Private production inputs required')
    for x in (args.binding, args.segment_review, args.choices, args.pins, args.source_selection):
        if not x.is_file() or x.stat().st_mode & 0o077 or x.parent.stat().st_mode & 0o077:
            raise ValueError('Evidence and parent directories must be private')
    os.environ.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')
    with open(PRIVATE / '.fleet-retake-review.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = check(args.batch, args.binding, args.segment_review, args.choices, args.fleet_work,
                       args.task_id, args.pins, args.source_selection)
    print(json.dumps({'lessonId': result['lessonId'], 'checkedClips': len(result['clips']), 'rendered': False,
                      'releaseApproved': False, 'adoptionAllowed': False}))


if __name__ == '__main__': main()
