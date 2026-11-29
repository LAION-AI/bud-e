"""Revalidate private new-lesson retake evidence; never render or approve.

Calls the retake Fleet provenance reconstructor, then independently rechecks
the selected turn proofs, raw dual-ASR, clip extraction, PCM quiet and hashes.
Stored ASR evidence is not an authenticated model execution or a listening
review. Complete post-assembly dual-ASR and timeline QA remain mandatory.
"""
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import re
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('retake_evidence_review', HERE / 'review-new-lesson-retakes.py')
retake = importlib.util.module_from_spec(spec); spec.loader.exec_module(retake)


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def read(path): return json.loads(Path(path).read_bytes())


# One-off, immutable pins; these are not generic linguistic equivalences.
SCHALL_VARIANTS = {
    (12, 5): ('df4f7c921869625b8994d7f6305745091eb868e6d792f4f708e28c383ffd0020',
              '105e735ec09eb7148245e1c67060bde74f095bd9afed22a08747708c809a1b42',
              '098db609187314bc3f1207a7b96e8b61f5e02e78a6e33bc0e94527b97ebbdec5', 'parakeetWords', 2, 'ein', 'einen'),
    (20, 7): ('8a6555b04cdd2e90d4266253c1db685afdf92a6a977eb96ec32a240107c910c7',
              'eb8e422c1ff054f29595db9861839c2cb75f86bbac2a1c6e33c1d178f78fc6a8',
              'b415529829983514b9a447527c4ff2d6e4b147f7a4bb2a7f8cf1ee7efc8df869', 'whisperWords', 7, 'dein', 'deinen'),
}
SCHALL_RESULT = '4449698ead0be06b306914b9998bccad743bc52380db3c4f5f2812387b40fe0d'
COMPUTER_RESULT = '1fb498da6b180343dc02551d9382fc0818a4376c9410752eb301f30de350cf7b'
COMPUTER_VARIANTS = {
    (0,1): ('b3b20449d6811eea0b8a11eefdf73b5c28cac91f680ffbf16909ab5725872408',
            'da9dd3cd60763b257ed3f9a678872db8f34940d0b3e2024ff3a0cee61a4428ac',
            '942f8061e0d9cb2976bb71904e8a406072cead3302cc7ca8dec281299580111d', [('whisperWords',1,'Dein','deinen')]),
    (17,14): ('96736981c00d998866ff6ee851cde845d7a956a1e9938359210eb429523ef8db',
              'da1c285a3e34a0cfc8703b9299bf421ac228ae895295cc016b20330091d46136',
              '2d7530eb61fb7f12ac26bd54f679ef25ae2a949689f8062ca98c54281006eaac', [('whisperWords',7,'Bewart','bewahrt')]),
    (19,16): ('e3f5ba97981be8545c8c51d700eebc570ba92fd627ed5735bffc0172bb0ee2fa',
              '57394efc7d49d6a8a2b30b71518751c92ea8546a6252cc89c02775240f523542',
              '02536ef812d49b5b02337f5ef0b7a130abfb6552cf66e339a540ba20ae73afe5',
              [('whisperWords',0,'Erklär','Erkläre'),('parakeetWords',0,'Erklär','Erkläre')]),
}

SCOPED_REVIEW_INDEX = retake.PRIVATE / 'fleet-de-20261115' / 'editorial-audio-variants-v1.json'


def indexed_variant(summary_sha, source_turn, turn):
    """Explicit editorial decisions, pinned to one immutable clip and proof.

    This is not an automatic spelling/fuzzy rule. An operator reviews the
    context and records the exact observed substitution before adding a case.
    Raw ASR, numbers, polarity, word counts and source audio stay unchanged.
    """
    path = SCOPED_REVIEW_INDEX
    if not path.exists():
        return None
    if (path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077 or
            path.parent.stat().st_mode & 0o077):
        raise ValueError('Editorial audio index must remain private')
    data = read(path)
    if data.get('schema') != 'editorial-audio-variants-v1' or not isinstance(data.get('cases'), list):
        raise ValueError('Invalid editorial audio index')
    rows = [row for row in data['cases'] if row.get('resultSha256') == summary_sha and
            row.get('sourceTurn') == source_turn and row.get('retakeTurn') == turn]
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError('Ambiguous editorial audio decision')
    row = rows[0]
    if (row.get('approved') is not True or not isinstance(row.get('reason'), str) or not row['reason'].strip() or
            any(not re.fullmatch(r'[0-9a-f]{64}', str(row.get(key, ''))) for key in
                ('proofSha256', 'clipSha256', 'proposalSha256')) or
            not isinstance(row.get('operations'), list) or not row['operations']):
        raise ValueError('Incomplete source-bound editorial decision')
    operations = row['operations']
    if any(not isinstance(op, list) or len(op) != 4 or op[0] not in ('whisperWords', 'parakeetWords') or
           type(op[1]) is not int or op[1] < 0 or not isinstance(op[2], str) or not isinstance(op[3], str)
           for op in operations):
        raise ValueError('Invalid scoped editorial operations')
    return (row['proofSha256'], row['clipSha256'], row['proposalSha256'], operations)

def variant_case(summary_sha, source_turn, turn):
    if summary_sha == SCHALL_RESULT: return SCHALL_VARIANTS.get((source_turn,turn))
    if summary_sha == COMPUTER_RESULT: return COMPUTER_VARIANTS.get((source_turn,turn))
    return indexed_variant(summary_sha, source_turn, turn)


def scoped_words(summary_sha, source_turn, turn, ref, proof, proposal_path):
    """Return copied word lists for explicitly pinned fixed observations only."""
    case = variant_case(summary_sha,source_turn,turn)
    if not case: raise ValueError('No scoped variant')
    proof_sha,clip_sha,proposal_sha=case[:3]
    multiple=isinstance(case[3],list)
    ops=case[3] if multiple else [case[3:]]
    if (ref.get('proofSha256')!=proof_sha or ref.get('clipSha256')!=clip_sha or
            proposal_path.is_symlink() or not proposal_path.is_file() or digest(proposal_path)!=proposal_sha):
        raise ValueError('Scoped variant evidence changed')
    proposal=read(proposal_path)
    if (proposal.get('resultSha256')!=summary_sha or proposal.get('proofSha256')!=proof_sha or
            proposal.get('clipSha256')!=clip_sha or proposal.get('sourceTurn')!=source_turn or
            proposal.get('retakeTurn')!=turn or proposal.get('expectedText')!=proof.get('text')):
        raise ValueError('Scoped proposal differs')
    declared=[{'model':model.removesuffix('Words'), 'zeroBasedTokenIndex':index,
               'from':before.lower(),'to':after.lower(),'count':1} for model,index,before,after in ops]
    if (proposal.get('proposedOperations') if multiple else [proposal.get('proposedOperation')]) != declared:
        raise ValueError('Scoped operation differs')
    result={name:[dict(word) for word in proof[name]] for name in ('whisperWords','parakeetWords')}
    for model,index,before,after in ops:
        if index>=len(result[model]) or result[model][index].get('word')!=before:
            raise ValueError('Scoped token differs')
        result[model][index]['word']=after
    for model in ('whisperWords','parakeetWords'):
        original=retake.fleet.review.recognition_tokens(proof[model])[0]
        modified=retake.fleet.review.recognition_tokens(result[model])[0]
        if (len(original)!=len(modified) or
                retake.fleet.review.protected_sequence(original)!=retake.fleet.review.protected_sequence(modified) or
                [x for x in original if retake.fleet.review.numerical(x)]!=
                [x for x in modified if retake.fleet.review.numerical(x)]):
            raise ValueError('Scoped decision changes word count, number or polarity')
    return result


def verify(args, summary_path, summary_sha, source_turn):
    """Check one original turn's ordered retake chunks; never grant approval.

    Caller must hold the shared review lock and enforce 4 GiB / 150% limits.
    The returned artifacts may change unless rechecked immediately before use.
    """
    summary_path = Path(summary_path)
    if (type(source_turn) is not int or source_turn < 0 or not summary_path.is_absolute() or
            summary_path.is_symlink() or not summary_path.is_file() or
            not summary_path.resolve().is_relative_to(retake.PRIVATE.resolve()) or
            summary_path.stat().st_mode & 0o077 or summary_path.parent.stat().st_mode & 0o077 or
            not re.fullmatch(r'[0-9a-f]{64}', str(summary_sha)) or digest(summary_path) != summary_sha):
        raise ValueError('Unsafe or changed retake review summary')
    retake.live.verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
    reconciliation = None
    if summary_sha == COMPUTER_RESULT and args.retake_task_id == 'lesson-retake-computer-001':
        bridge=retake.load('computer_snapshot_reconciliation_evidence','reconcile-computer-retake-snapshot.py')
        reconciliation=bridge.verify(args.retake_fleet_work,read(args.retake_pins),args.retake_task_id,
                                     retake.prepare.binding_builder.validate_order_snapshot)
    episode, mapping, provenance, timeline, _, inputs = retake.verify_retake(args)
    initial = {k: digest(path) for k, path in inputs.items()}
    summary = read(summary_path)
    if summary.get('timelineResolution') is not None:
        timeline = retake.review.audio_timeline.from_result(episode, read(inputs['reportSha256']), summary,
                                                          retake.fleet.samples(inputs['audioSha256']))
    if (summary.get('schema') not in ('new-lesson-turn-retake-review-v1','new-lesson-turn-retake-selective-review-v1') or
            summary.get('reviewKind') != 'lesson-turn-retake' or summary.get('releaseApproved') is not False or
            summary.get('adoptionAllowed') is not False or summary.get('humanListeningReview') is not False or
            summary.get('sourceLessonId') != provenance['lessonId'] or
            summary.get('sourceBindingSha256') != provenance['sourceBindingSha256'] or
            summary.get('sourceSegmentReviewSha256') != provenance['segmentReviewSha256'] or
            summary.get('retakeInputSha256') != initial or summary.get('retakePinsSha256') != args.retake_pins_sha256 or
            summary.get('modelBaselineSha256') != args.model_baseline_sha256):
        raise ValueError('Retake summary does not bind source, models and Fleet inputs')
    rows = [x for x in mapping if x.get('sourceTurn') == source_turn]
    if len(rows) != 1: raise ValueError('Missing or duplicate source turn')
    selected = rows[0]
    proofs = summary.get('turnProofs')
    if (not isinstance(proofs, list) or len(proofs) != len(timeline) or
            [x.get('turn') for x in proofs] != [x['turn'] for x in timeline]):
        raise ValueError('Missing, reordered or duplicate retake proofs')
    audio = inputs['audioSha256']
    samples = retake.fleet.samples(audio)
    duration = len(samples) / 16000
    quiet = retake.fleet.cleanup.quiet_intervals(samples, minimum=.01)
    selective = summary.get('schema') == 'new-lesson-turn-retake-selective-review-v1'
    gaps = (retake.check_scoped_quiet if selective else retake.check_quiet)(quiet, duration, timeline)
    if (summary.get('wholeDuration') != duration or summary.get('wholeQuietIntervals') != [list(x) for x in quiet] or
            summary.get('timelineGaps') != [list(x) for x in gaps]):
        raise ValueError('Retake whole-audio quiet evidence differs')
    chunks = []
    with tempfile.TemporaryDirectory(prefix='retake-evidence-') as temp:
        for turn in range(selected['firstTurn'], selected['endTurn']):
            item, ref = timeline[turn], proofs[turn]
            proof_path = summary_path.parent / f'turn-{turn:04d}-proof.json'
            clip = summary_path.parent / f'turn-{turn:04d}.wav'
            case = variant_case(summary_sha,source_turn,turn)
            variant = case is not None
            if (ref.get('sourceTurn') != source_turn or ref.get('diagnosticPassed') is not (False if variant else True) or
                    proof_path.is_symlink() or clip.is_symlink() or not proof_path.is_file() or not clip.is_file() or
                    digest(proof_path) != ref.get('proofSha256') or digest(clip) != ref.get('clipSha256')):
                raise ValueError('Retake chunk proof or clip hash differs')
            p = read(proof_path)
            if (p.get('turn') != turn or p.get('sourceTurn') != source_turn or p.get('sourceLessonId') != provenance['lessonId'] or
                    p.get('text') != episode['turns'][turn]['text'] or p.get('sourceClipSha256') != selected['sourceClipSha256'] or
                    p.get('sourceBindingSha256') != provenance['sourceBindingSha256'] or
                    p.get('segmentReviewSha256') != provenance['segmentReviewSha256'] or
                    p.get('editorialRevision') != selected.get('editorialRevision') or p.get('clipSha256') != ref['clipSha256'] or
                    p.get('sourceStart') != item['start_s'] or p.get('sourceEnd') != item['end_s'] or
                    p.get('diagnosticPassed') is not (False if variant else True) or p.get('releaseApproved') is not False or
                    p.get('humanListeningReview') is not False or p.get('audioEdits') != []):
                raise ValueError('Retake proof source, script, timing or policy differs')
            extracted = Path(temp) / 'clip.wav'
            retake.fleet.command(['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-ss', str(item['start_s']),
                '-t', str(item['end_s'] - item['start_s']), '-i', str(audio), '-ar', '16000', '-ac', '1',
                '-c:a', 'pcm_s16le', '-y', str(extracted)])
            if digest(extracted) != ref['clipSha256']: raise ValueError('Retake clip is not the original report slice')
            clip_samples = retake.fleet.samples(clip); clip_duration = len(clip_samples) / 16000
            clip_quiet = retake.fleet.cleanup.quiet_intervals(clip_samples, minimum=.01)
            recorded_duration = p.get('duration')
            words = scoped_words(summary_sha, source_turn, turn, ref, p, summary_path.parent / f'variant-proposal-turn-{turn:04d}.json') if variant else p
            if (type(recorded_duration) not in (int, float) or not math.isfinite(recorded_duration) or
                    abs(clip_duration - (item['end_s'] - item['start_s'])) > .05 or
                    abs(recorded_duration - clip_duration) > .05 or
                    p.get('quietIntervals') != [list(x) for x in clip_quiet] or any(b - a > 1 for a, b in clip_quiet) or
                    (selective and not retake.scoped_clip_quiet(clip_quiet,clip_duration)) or
                    not retake.exact(p['text'], words.get('whisperWords'), recorded_duration) or
                    not retake.exact(p['text'], words.get('parakeetWords'), recorded_duration)):
                raise ValueError('Retake clip quiet, duration or dual-ASR differs')
            chunks.append({'turn': turn, 'sourceTurn': source_turn, 'text': p['text'], 'speaker': episode['turns'][turn]['speaker'],
                           'clipPath': str(clip), 'clipSha256': ref['clipSha256'], 'proofPath': str(proof_path),
                           'proofSha256': ref['proofSha256'], 'scopedVariantProposalSha256': case[2] if variant else None})
    if ' '.join(x['text'] for x in chunks) != selected['replacementText']:
        raise ValueError('Retake chunks do not reconstruct approved text')
    if (digest(summary_path) != summary_sha or {k: digest(path) for k, path in inputs.items()} != initial or
            any(digest(x['clipPath']) != x['clipSha256'] or digest(x['proofPath']) != x['proofSha256'] for x in chunks)):
        raise ValueError('Retake evidence changed during validation')
    for chunk in chunks:
        case=variant_case(summary_sha,source_turn,chunk['turn'])
        if case:
            proposal=summary_path.parent/f'variant-proposal-turn-{chunk["turn"]:04d}.json'
            if proposal.is_symlink() or digest(proposal)!=case[2]: raise ValueError('Variant proposal changed')
    retake.live.verify_model_baseline(args.model_baseline, args.model_baseline_sha256)
    _, mapping2, provenance2, timeline2, _, inputs2 = retake.verify_retake(args)
    if mapping2 != mapping or provenance2 != provenance or timeline2 != timeline or inputs2 != inputs:
        raise ValueError('Retake provenance changed during validation')
    if reconciliation is not None and bridge.verify(args.retake_fleet_work,read(args.retake_pins),args.retake_task_id,
            retake.prepare.binding_builder.validate_order_snapshot) != reconciliation:
        raise ValueError('Computer reconciliation changed during validation')
    return {'sourceTurn': source_turn, 'sourceLessonId': provenance['lessonId'], 'reviewSha256': summary_sha,
            'sourceBindingSha256': provenance['sourceBindingSha256'], 'sourceSegmentReviewSha256': provenance['segmentReviewSha256'],
            'beforeText': selected['beforeText'], 'replacementText': selected['replacementText'],
            'editorialRevision': selected.get('editorialRevision'), 'chunks': chunks, 'snapshotReconciliation': reconciliation,
            'releaseApproved': False, 'adoptionAllowed': False, 'humanListeningReview': False}
