"""Structural-only timeline planner for future lesson splices; always held.

This module does not validate the bytes or authenticity of proof references,
render audio, recognize speech, approve decisions, adopt or publish. It is a
testable planning core only. A separately implemented verifier and fresh
whole-audio dual-ASR/quiet/pause audit are mandatory before any use.
"""
import re

RATE=48000


def sha(value):
    return isinstance(value,str) and bool(re.fullmatch(r'[0-9a-f]{64}',value))


def structural_timeline(episode, source_rows, contributions, binding_sha, segment_sha):
    """Build a sample-exact abstract timeline; output is never a QA pass.

    Each speech contribution names exactly one original turn and either one
    original clip or ordered retake chunks. SHA fields are unverified references,
    not evidence: caller MUST independently verify every referenced artifact.
    An original failed turn must reference its individual decision; a text
    revision must reference its individual independently reviewed revision.
    """
    if not sha(binding_sha) or not sha(segment_sha):raise ValueError('Missing original binding/review SHA')
    if not isinstance(episode,dict) or episode.get('language')!='de' or episode.get('options',{}).get('best_of')!=8:
        raise ValueError('Only German Best-of-8 lessons')
    turns=episode.get('turns')
    if not isinstance(turns,list) or not 1<=len(turns)<=200:raise ValueError('Invalid episode')
    speech=[i for i,t in enumerate(turns) if isinstance(t,dict) and t.get('type')=='speech']
    if (not speech or any(not isinstance(t,dict) or t.get('type') not in ('speech','pause') for t in turns) or
        any(t.get('speaker') not in ('host','guest') or not isinstance(t.get('text'),str) or not t['text'].strip()
            for t in turns if t['type']=='speech') or
        any(t!={'type':'pause','duration_ms':2000} for t in turns if t['type']=='pause')):
        raise ValueError('Invalid speech, speaker or declared thinking pause')
    if not isinstance(source_rows,list) or any(not isinstance(x,dict) for x in source_rows) or [x.get('turn') for x in source_rows]!=speech:
        raise ValueError('Missing, duplicate or reordered original segment rows')
    if not isinstance(contributions,list) or any(not isinstance(x,dict) for x in contributions) or [x.get('sourceTurn') for x in contributions]!=speech:
        raise ValueError('Missing, duplicate or reordered contribution')
    if any(type(row.get('passed')) is not bool or not sha(row.get('clipSha256')) or row.get('text')!=turns[row['turn']]['text']
           for row in source_rows):raise ValueError('Invalid original review row')
    rows=dict(zip(speech,source_rows));choices=dict(zip(speech,contributions))
    result=[];frame=0;used=set()
    for i,turn in enumerate(turns):
        if turn['type']=='pause':
            end=frame+2*RATE
            result.append({'type':'pause','sourceTurn':i,'startFrame':frame,'endFrame':end,'durationMs':2000})
            frame=end;continue
        row,choice=rows[i],choices[i]
        if (choice.get('speaker')!=turn['speaker'] or choice.get('sourceBindingSha256')!=binding_sha or
                choice.get('sourceSegmentReviewSha256')!=segment_sha or choice.get('sourceClipSha256')!=row['clipSha256']):
            raise ValueError('Wrong speaker or source binding')
        origin=choice.get('origin');clips=choice.get('clips')
        if origin not in ('original','retake') or not isinstance(clips,list) or not clips or len(clips)>100 or any(not isinstance(c,dict) for c in clips):
            raise ValueError('Invalid contribution or missing clips')
        if origin=='original' and (len(clips)!=1 or clips[0].get('clipSha256')!=row['clipSha256']):
            raise ValueError('Original clip differs')
        if origin=='original' and row['passed'] is False and not sha(choice.get('decisionSha256')):
            raise ValueError('Failed original lacks an individual decision reference')
        if origin=='retake' and not sha(choice.get('retakeReviewSha256')):
            raise ValueError('Retake lacks individual review reference')
        chosen_text=' '.join(c.get('text','') for c in clips if isinstance(c,dict))
        if not chosen_text or any(not isinstance(c,dict) or not isinstance(c.get('text'),str) or not c['text'].strip() for c in clips):
            raise ValueError('Invalid clip text')
        if chosen_text!=turn['text']:
            if origin!='retake' or not sha(choice.get('revisionSha256')):
                raise ValueError('Changed text requires an explicit revision reference')
        elif choice.get('revisionSha256') is not None:
            raise ValueError('Unexpected text revision')
        for chunk,c in enumerate(clips):
            n=c.get('frames');clip_sha=c.get('clipSha256')
            if type(n) is not int or not 0<n<=RATE*600 or not sha(clip_sha) or not sha(c.get('proofSha256')):
                raise ValueError('Invalid clip length or proof reference')
            if clip_sha in used:raise ValueError('Reused clip can create an unverified repetition')
            used.add(clip_sha);end=frame+n
            result.append({'type':'speech','sourceTurn':i,'chunk':chunk,'speaker':turn['speaker'],'text':c['text'],
                           'origin':origin,'clipSha256':clip_sha,'proofSha256':c['proofSha256'],
                           'startFrame':frame,'endFrame':end})
            frame=end
    return {'schema':'new-lesson-splice-structural-plan-v1','sampleRate':RATE,'totalFrames':frame,'timeline':result,
            'sourceBindingSha256':binding_sha,'sourceSegmentReviewSha256':segment_sha,
            'structuralOnly':True,'diagnosticPassed':False,'releaseApproved':False,'adoptionAllowed':False,
            'limitations':['References and editorial decisions are not verified','No audio rendered or checked',
                           'No source-, clip- or quiet-proof verification, independent ASR, or human listening']}


if __name__=='__main__':
    raise SystemExit('Disabled: structural planner only; provenance verifier and complete audio audit are not implemented.')
