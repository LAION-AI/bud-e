"""Read-only, one-case bridge for the pinned Computer retake evidence.

Snapshot contents are not authenticated historical timestamps. No approval.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat

TASK='lesson-retake-computer-001'
PINS_SHA='a48e12ff7abc1c80417d7afb3477883ec6013ce6a66467330119fe4bb57637bf'
ORDER_SHA='d306ed54da50f96e37730e9eb0cf7fa42eae9770118b04c3cba0250ae081cb8c'
RECEIPTS_SHA='641d738e92e7f7b332428d2a66dd89ddcc33e57ce0d0d740afbfd000097c1b8e'
PREFIX_ORDER_SHA='7b2777a99e7a5292daa4d58aa951709d297521ed748521cef59606b34e3e2e2e'
PREFIX_RECEIPTS_SHA='70a0699b82f3e93f46034f2457af9aadbc261426ed8efb9ae9910a4f69060181'
RESULT_SHA='1fb498da6b180343dc02551d9382fc0818a4376c9410752eb301f30de350cf7b'
TARGET_RECEIPT='f101f142a83ef8042f8eddc79f168e4031c5db2ec0983682c5f07f32416728d7'
ROOT=Path('/mnt/md3/spirit/bude-podcast-production')
FLEET=ROOT/'fleet-de-20261115'
REVIEW=ROOT/'lesson-proposal-001/reviews/retake-computer-001/private-lesson-retake-reviews/review-4linrqvi'
PREFIX=ROOT/'lesson-orchestrator-work-010-041/lesson-b7fd6bd3cd79040de945f9840fc9a34b45feb379a2f4e9eeb7fe9b965648dba1/attempt-69f17a4a619a48a4b1487a816ff3b2e9'

def read_stable(path):
    p=Path(path)
    if p.is_symlink() or not p.is_file(): raise ValueError('Unsafe reconciliation input')
    before=p.stat(follow_symlinks=False)
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    try:
        opened=os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode): raise ValueError('Unsafe reconciliation input')
        with os.fdopen(fd,'rb',closefd=False) as stream: data=stream.read()
        after=os.fstat(fd); current=p.stat(follow_symlinks=False)
        stamp=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns)
        if not stat.S_ISREG(current.st_mode) or stamp(before)!=stamp(opened) or stamp(opened)!=stamp(after) or stamp(after)!=stamp(current):
            raise ValueError('Reconciliation input changed')
        return data
    finally: os.close(fd)

def digest(path): return hashlib.sha256(read_stable(path)).hexdigest()

def pinned_json(path,expected):
    data=read_stable(path)
    if hashlib.sha256(data).hexdigest()!=expected: raise ValueError('Reconciliation pin mismatch')
    return json.loads(data)

def verify(work,pins,task_id,validate_snapshot):
    if Path(work)!=FLEET or task_id!=TASK: raise ValueError('Foreign reconciliation case')
    pin_path=ROOT/'lesson-proposal-001/reviews/computer-retake-pins-001.json'
    if pinned_json(pin_path,PINS_SHA)!=pins: raise ValueError('Retake pins differ')
    oldpath=Path(pins['retakeOrderSnapshotPath']); receiptpath=Path(pins['retakeReceiptSnapshotPath'])
    if pins.get('retakeOrderSha256')!=ORDER_SHA or pins.get('retakeReceiptSnapshotSha256')!=RECEIPTS_SHA:
        raise ValueError('Original snapshot pins differ')
    old=pinned_json(oldpath,ORDER_SHA); receipts=pinned_json(receiptpath,RECEIPTS_SHA)
    pre=pinned_json(PREFIX/'order.json',PREFIX_ORDER_SHA); pr=pinned_json(PREFIX/'receipts.json',PREFIX_RECEIPTS_SHA)
    if (receipts.get('schema')!='fleet-receipt-snapshot-v1' or receipts.get('orderSha256')!=ORDER_SHA or
            pr.get('schema')!='fleet-receipt-snapshot-v1' or pr.get('orderSha256')!=PREFIX_ORDER_SHA):
        raise ValueError('Receipt snapshot schema differs')
    current=json.loads(read_stable(FLEET/'order.json')); old_tasks=old['tasks']; pre_tasks=pre['tasks']; live=current['tasks']
    ids=[x['id'] for x in old_tasks]; preids=[x['id'] for x in pre_tasks]
    if (len(ids)!=len(set(ids)) or len(preids)!=len(set(preids)) or TASK not in ids or
            len(pre_tasks)>len(old_tasks) or pre_tasks!=old_tasks[:len(pre_tasks)] or
            old_tasks!=live[:len(old_tasks)] or
            {k:v for k,v in old.items() if k!='tasks'}!={k:v for k,v in current.items() if k!='tasks'} or
            {k:v for k,v in pre.items() if k!='tasks'}!={k:v for k,v in old.items() if k!='tasks'}):
        raise ValueError('Order prefix differs')
    index=ids.index(TASK)
    original=receipts['receipts']; prefix=pr['receipts']
    if (index>=len(pre_tasks) or set(original)!=set(ids) or set(prefix)!=set(preids) or
            any(prefix[i] is None or prefix[i]!=original[i] for i in preids) or
            original[TASK]!=TARGET_RECEIPT or prefix[TASK]!=TARGET_RECEIPT):
        raise ValueError('Target or historical receipt prefix differs')
    validate_snapshot(FLEET,{'orderSha256':PREFIX_ORDER_SHA,'orderSnapshotPath':str(PREFIX/'order.json'),
        'receiptSnapshotPath':str(PREFIX/'receipts.json'),'receiptSnapshotSha256':PREFIX_RECEIPTS_SHA})
    changed=[]
    for position,ident in enumerate(ids):
        expected=original[ident]; path=FLEET/'tasks'/ident/'receipt.local.json'
        if (FLEET/'tasks').is_symlink() or path.parent.is_symlink(): raise ValueError('Unsafe receipt path')
        if expected is None:
            if position<=index: raise ValueError('Absent receipt before target')
            if path.exists() or path.is_symlink():
                value=digest(path)
                if not re.fullmatch(r'[0-9a-f]{64}',value): raise ValueError('Invalid later receipt')
                changed.append({'taskId':ident,'sha256':value})
        elif not isinstance(expected,str) or digest(path)!=expected:
            raise ValueError('Previously pinned receipt changed')
    summary=pinned_json(REVIEW/'results.json',RESULT_SHA)
    if (summary.get('retakePinsSha256')!=PINS_SHA or summary.get('retakeInputSha256',{}).get('retakeOrderSha256')!=ORDER_SHA or
            summary['retakeInputSha256'].get('retakeReceiptSnapshotSha256')!=RECEIPTS_SHA):
        raise ValueError('Original result does not bind original snapshots')
    batch=REVIEW.parent.parent
    for name,key in (('episode.json','episodeSha256'),('mapping.json','mappingSha256'),('provenance.json','provenanceSha256'),
                     ('original.mp3','audioSha256'),('report.json','reportSha256')):
        if digest(batch/name)!=pins.get(key) or summary['retakeInputSha256'].get(key)!=pins.get(key):
            raise ValueError('Retake input differs')
    refs=summary.get('turnProofs')
    if not isinstance(refs,list) or [r.get('turn') for r in refs]!=list(range(len(refs))): raise ValueError('Invalid proof order')
    for ref in refs:
        n=ref['turn']
        if digest(REVIEW/f'turn-{n:04d}.wav')!=ref.get('clipSha256') or digest(REVIEW/f'turn-{n:04d}-proof.json')!=ref.get('proofSha256'):
            raise ValueError('Original proof or clip differs')
    return {'schema':'computer-retake-snapshot-reconciliation-v1','targetTask':TASK,
            'oldOrderSha256':ORDER_SHA,'oldReceiptsSha256':RECEIPTS_SHA,'prefixOrderSha256':PREFIX_ORDER_SHA,
            'prefixReceiptsSha256':PREFIX_RECEIPTS_SHA,'resultSha256':RESULT_SHA,'retakePinsSha256':PINS_SHA,
            'newlyPresentReceipts':changed,'historicalTimeAuthenticated':False,'releaseApproved':False}
