"""Plan complete source-bound montage choices from existing QA artifacts.

This is a candidate selector, not an approval. It never submits, changes text,
edits source clips, or publishes. The real splice preflight must reconstruct
every selected group before any rendering. Missing or failed chunks stay held.
"""
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

import podcast_lesson_cache as cache

HERE = Path(__file__).resolve().parent


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module


qa = load('montage_plan_qa', 'watch-new-lesson-qa.py')
preflight = load('montage_plan_preflight', 'preflight-new-lesson-splice.py')


def read(path): return json.loads(Path(path).read_bytes())


def args_for_summary(work, task, summary_path, workspace):
    """Recover exact old/new immutable pins; never rewrite a historical proof."""
    batch = Path(task['batchFolder']); provenance = read(batch / 'provenance.json'); summary = read(summary_path)
    order = read(work / 'order.json')
    source = next(t for t in order['tasks'] if t['id'] == provenance['sourceTaskId'])
    original_batch = Path(source['batchFolder']); group = original_batch.parent.name.removeprefix('lesson-batches-')
    roots = [qa.PRIVATE / ('lesson-proposal-' + group) / 'reviews', batch.parent,
             qa.PRIVATE / 'lesson-orchestrator-work-010-041' / source['id'], workspace / source['id'], workspace / task['id'],
             original_batch / 'private-lesson-reviews']
    roots = list(dict.fromkeys(root for root in roots if root.is_dir()))
    binding_path = qa.hash_lookup(provenance['sourceBindingSha256'], [p for root in roots for p in root.rglob('binding.json')])
    pins = [p for root in roots for p in root.rglob('*pins*.json')]
    source_pins = qa.hash_lookup(provenance['pinsSha256'], pins)
    retake_pins = qa.hash_lookup(summary['retakePinsSha256'], pins)
    selection = qa.hash_lookup(provenance['selectionSha256'], [p for root in roots for p in root.rglob('*selection*.json')])
    segment = qa.hash_lookup(provenance['segmentReviewSha256'], (original_batch / 'private-lesson-reviews').glob('*/results.json'))
    baseline = work / 'local-model-fingerprint-v1.json'
    if cache.digest(baseline) != summary['modelBaselineSha256']:
        raise ValueError('Model baseline is not the reviewed snapshot')
    source_selection = work / ('production-selection-' + group + '.json')
    if cache.digest(source_selection) != provenance['sourceSelectionSha256']:
        raise ValueError('Source selection changed')
    return {'original_batch': str(original_batch), 'original_binding': str(binding_path), 'original_segment': str(segment),
            'retake_selection': str(selection), 'source_fleet_work': str(work), 'source_pins': str(source_pins),
            'source_selection': str(source_selection), 'retake_batch': str(batch), 'retake_fleet_work': str(work),
            'retake_manifest': str(work / 'tasks' / task['id'] / 'materialized.json'), 'retake_pins': str(retake_pins),
            'model_baseline': str(baseline), 'source_task_id': source['id'], 'retake_task_id': task['id'],
            'retake_pins_sha256': cache.digest(retake_pins), 'model_baseline_sha256': cache.digest(baseline)}


def candidate_group(summary_path, source_turn, mapping):
    """Cheap strict eligibility only; the real verifier repeats actual checks."""
    summary = read(summary_path); sha = cache.digest(summary_path)
    selected = [row for row in mapping if row['sourceTurn'] == source_turn]
    if len(selected) != 1:
        return False
    selected = selected[0]; refs = {row['turn']: row for row in summary['turnProofs']}
    texts = []
    for turn in range(selected['firstTurn'], selected['endTurn']):
        ref = refs.get(turn)
        if not ref or ref.get('sourceTurn') != source_turn:
            return False
        proof_path = summary_path.parent / ('turn-%04d-proof.json' % turn)
        clip = summary_path.parent / ('turn-%04d.wav' % turn)
        if cache.digest(proof_path) != ref['proofSha256'] or cache.digest(clip) != ref['clipSha256']:
            return False
        proof = read(proof_path); words = proof
        case = preflight.retake_evidence.variant_case(sha, source_turn, turn)
        if case:
            words = preflight.retake_evidence.scoped_words(sha, source_turn, turn, ref, proof,
                        summary_path.parent / ('variant-proposal-turn-%04d.json' % turn))
        elif ref.get('diagnosticPassed') is not True or proof.get('diagnosticPassed') is not True:
            return False
        if (proof.get('sourceTurn') != source_turn or proof.get('clipSha256') != ref['clipSha256'] or
                not qa.retake.exact(proof['text'], words['whisperWords'], proof['duration']) or
                not qa.retake.exact(proof['text'], words['parakeetWords'], proof['duration']) or
                not qa.retake.scoped_clip_quiet(proof['quietIntervals'], proof['duration'])):
            return False
        texts.append(proof['text'])
    return ' '.join(texts) == selected['replacementText']


def plan(work, workspace, task_id, output):
    order = read(work / 'order.json'); qa.binding.fleet.validate_order(order)
    originals = [t for t in order['tasks'] if t['id'] == task_id and t['kind'] == 'lesson']
    if len(originals) != 1:
        raise ValueError('One existing original lesson required')
    original = originals[0]; batch = Path(original['batchFolder'])
    retakes = []
    for task in order['tasks']:
        if task.get('reviewKind') != 'lesson-turn-retake':
            continue
        provenance = read(Path(task['batchFolder']) / 'provenance.json')
        if provenance['sourceTaskId'] == task_id:
            retakes.append((task, provenance))
    processing_aware = bool(read(batch / 'report.json').get('voice_conversion'))
    if processing_aware:
        # Do not let an earlier slice review, produced before the converter's
        # different assembly timing was known, outrank current actual-PCM QA.
        state = read(workspace / task_id / 'state.json')
        segment_path = Path(state['reviewPath']); current = read(segment_path)
        if current.get('timelineResolution') is None or cache.digest(segment_path) != state['reviewSha256']:
            raise ValueError('Post-conversion montage requires fresh processing-aware source QA')
        binding_path = Path(state['evidence']['binding']); pins = Path(state['evidence']['pins'])
        source_selection = Path(state['evidence']['selection'])
        pair = (cache.digest(binding_path), cache.digest(segment_path))
        compatible = retakes
    elif retakes:
        pair = Counter((p['sourceBindingSha256'], p['segmentReviewSha256']) for _, p in retakes).most_common(1)[0][0]
        first = next(p for _, p in retakes if (p['sourceBindingSha256'], p['segmentReviewSha256']) == pair)
        compatible = retakes
        segment_path = qa.hash_lookup(first['segmentReviewSha256'], (batch / 'private-lesson-reviews').glob('*/results.json'))
        group = batch.parent.name.removeprefix('lesson-batches-')
        roots = [qa.PRIVATE / ('lesson-proposal-' + group) / 'reviews', qa.PRIVATE / 'lesson-orchestrator-work-010-041' / task_id,
                 workspace / task_id]
        binding_path = qa.hash_lookup(first['sourceBindingSha256'], [p for root in roots if root.is_dir() for p in root.rglob('binding.json')])
        pins = qa.hash_lookup(first['pinsSha256'], [p for root in roots if root.is_dir() for p in root.rglob('*pins*.json')])
        source_selection = work / ('production-selection-' + group + '.json')
    else:
        state = read(workspace / task_id / 'state.json')
        segment_path = Path(state['reviewPath']); binding_path = Path(state['evidence']['binding'])
        pins = Path(state['evidence']['pins']); source_selection = Path(state['evidence']['selection']); compatible = []
    binding = read(binding_path)
    if qa.binding.build(work, task_id, batch.parent / 'preparation.json', source_selection, read(pins)) != binding:
        raise ValueError('Original source does not reconstruct')
    episode, timeline = qa.retake.review.validate(batch, binding)
    segment = read(segment_path)
    timeline = qa.retake.review.timeline_for_result(batch, episode, segment, timeline)
    if segment.get('binding') != binding or segment.get('bindingSha256') != cache.digest(binding_path):
        raise ValueError('Original review binding differs')
    if [(r.get('turn'), r.get('text')) for r in segment['turns']] != [(t['turn'], t['text']) for t in timeline]:
        raise ValueError('Original speech coverage differs')
    output.mkdir(mode=0o700, exist_ok=True)
    contributions = []; unresolved = []; reasons = []
    for row in segment['turns']:
        turn = row['turn']; choice = {'sourceTurn': turn, 'speaker': episode['turns'][turn]['speaker'],
                                     'text': row['text'], 'clipSha256': row['clipSha256']}
        if row.get('passed') is True and all(qa.retake.review.exact(row['text'], row[field]) for field in ('whisperWords', 'parakeetWords')):
            contributions.append({**choice, 'origin': 'original'}); continue
        decision_selected = False
        for proof_path in segment_path.parent.rglob('proof-*.json'):
            proof = read(proof_path)
            if proof.get('schema') != 'new-lesson-original-asr-decision-proof-v1' or proof.get('turn') != turn:
                continue
            decision_path = proof_path.with_name('decision-%d.json' % turn)
            if not decision_path.is_file():
                continue
            decision = read(decision_path)
            reconstructed = preflight.original.verify(decision, batch, binding_path, segment_path)
            if proof != {**reconstructed, 'decisionSha256': cache.digest(decision_path)}:
                raise ValueError('Original individual decision changed')
            contributions.append({**choice, 'origin': 'original', 'decisionPath': str(decision_path),
                                  'decisionSha256': cache.digest(decision_path), 'decisionProofPath': str(proof_path),
                                  'decisionProofSha256': cache.digest(proof_path)})
            decision_selected = True; break
        if decision_selected:
            continue
        candidates = []
        for task, provenance in compatible:
            retake_batch = Path(task['batchFolder']); mapping = read(retake_batch / 'mapping.json')
            if not any(m.get('sourceTurn') == turn and m.get('sourceClipSha256') == row['clipSha256'] and
                       m.get('beforeText') == row['text'] for m in mapping):
                continue
            for summary_path in (retake_batch / 'private-lesson-retake-reviews').glob('*/results.json'):
                try:
                    if candidate_group(summary_path, turn, mapping):
                        candidates.append((summary_path.stat().st_mtime_ns, summary_path, task))
                except (OSError, ValueError, KeyError, TypeError) as error:
                    reasons.append({'sourceTurn': turn, 'retakeTask': task['id'], 'errorClass': type(error).__name__, 'error': str(error)})
        selected = False
        for _, summary_path, task in sorted(candidates, key=lambda x: x[0], reverse=True):
            try:
                args = args_for_summary(work, task, summary_path, workspace)
                sha = cache.digest(summary_path)
                args_path = output / ('args-' + task['id'] + '-' + sha + '.json'); cache.immutable(args_path, args)
                contributions.append({**choice, 'origin': 'retake', 'retakeArgsPath': str(args_path),
                                      'retakeArgsSha256': cache.digest(args_path), 'retakeReviewPath': str(summary_path),
                                      'retakeReviewSha256': sha})
                selected = True; break
            except (OSError, ValueError, KeyError, TypeError) as error:
                reasons.append({'sourceTurn': turn, 'retakeTask': task['id'], 'errorClass': type(error).__name__, 'error': str(error)})
        if not selected:
            unresolved.append(turn)
    result = {'schema': 'new-lesson-montage-plan-v1', 'taskId': task_id, 'lessonId': binding['lessonId'],
              'sourceBindingPath': str(binding_path), 'sourceSegmentReviewPath': str(segment_path),
              'pins': str(pins), 'sourceSelection': str(source_selection), 'batch': str(batch),
              'candidateContributions': contributions, 'unresolvedSourceTurns': unresolved,
              'candidateCoverage': len(contributions), 'requiredSpeechTurns': len(timeline), 'diagnosticErrors': reasons,
              'preflightPassed': False, 'releaseApproved': False, 'humanListeningReview': False}
    if not unresolved:
        choices = {'contributions': contributions}
        sha = hashlib.sha256(json.dumps(choices, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        choices_path = output / ('choices-' + sha + '.json'); cache.immutable(choices_path, choices)
        result.update(choicesPath=str(choices_path), choicesSha256=cache.digest(choices_path))
    qa.atomic(output / 'plan.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('work', 'qa-workspace', 'output'): parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--task-id', required=True)
    args = parser.parse_args(); os.umask(0o077)
    work = qa.private(args.work, True); workspace = qa.private(args.qa_workspace, True)
    if (not args.output.is_absolute() or not args.output.resolve().is_relative_to(qa.PRIVATE) or args.output.is_symlink() or
            args.output.resolve().is_relative_to(work.resolve())):
        parser.error('Private separate output required')
    result = plan(work, workspace, args.task_id, args.output)
    print(json.dumps({key: result[key] for key in ('taskId', 'candidateCoverage', 'requiredSpeechTurns',
                       'unresolvedSourceTurns', 'preflightPassed', 'releaseApproved')}))


if __name__ == '__main__': main()
