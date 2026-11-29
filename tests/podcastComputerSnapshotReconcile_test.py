import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('computer_bridge',Path(__file__).resolve().parents[1]/'scripts/reconcile-computer-retake-snapshot.py')
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class BridgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.fleet=self.root/'fleet'; self.fleet.mkdir()
        self.review=self.root/'batch/private/review'; self.review.mkdir(parents=True); self.prefix=self.root/'prefix'; self.prefix.mkdir()
        self.task='lesson-retake-computer-001'; self.ids=['prior',self.task,'later']; self.tasks=[{'id':i} for i in self.ids]
        self.old={'server':'test','tasks':self.tasks}; self.pre={'server':'test','tasks':self.tasks[:2]}
        self.oldp=self.root/'old.json'; self.receipts=self.root/'receipts.json'; self.pinfile=self.root/'lesson-proposal-001/reviews/computer-retake-pins-001.json'; self.pinfile.parent.mkdir(parents=True)
        for ident in self.ids[:2]:
            path=self.fleet/'tasks'/ident/'receipt.local.json'; path.parent.mkdir(parents=True); path.write_text(ident)
        self.dig=lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
        self.hashes={i:self.dig(self.fleet/'tasks'/i/'receipt.local.json') for i in self.ids[:2]}
        self.write(self.oldp,self.old); self.write(self.fleet/'order.json',self.old); self.write(self.prefix/'order.json',self.pre)
        self.write(self.receipts,{'schema':'fleet-receipt-snapshot-v1','orderSha256':self.dig(self.oldp),'receipts':{**self.hashes,'later':None}})
        self.write(self.prefix/'receipts.json',{'schema':'fleet-receipt-snapshot-v1','orderSha256':self.dig(self.prefix/'order.json'),'receipts':self.hashes})
        self.pins={'retakeOrderSnapshotPath':str(self.oldp),'retakeReceiptSnapshotPath':str(self.receipts),'retakeOrderSha256':self.dig(self.oldp),'retakeReceiptSnapshotSha256':self.dig(self.receipts)}
        for n,k in [('episode.json','episodeSha256'),('mapping.json','mappingSha256'),('provenance.json','provenanceSha256'),('original.mp3','audioSha256'),('report.json','reportSha256')]:
            (self.review.parent.parent/n).write_bytes(n.encode()); self.pins[k]=self.dig(self.review.parent.parent/n)
        for suffix in ('wav','proof.json'): (self.review/f'turn-0000-{suffix}').write_text(suffix)
        (self.review/'turn-0000.wav').write_bytes(b'clip'); (self.review/'turn-0000-proof.json').write_text('proof')
        self.write(self.pinfile,self.pins)
        self.summary={'retakePinsSha256':self.dig(self.pinfile),'retakeInputSha256':{**{k:self.pins[k] for k in ('episodeSha256','mappingSha256','provenanceSha256','audioSha256','reportSha256')},'retakeOrderSha256':self.dig(self.oldp),'retakeReceiptSnapshotSha256':self.dig(self.receipts)},'turnProofs':[{'turn':0,'clipSha256':self.dig(self.review/'turn-0000.wav'),'proofSha256':self.dig(self.review/'turn-0000-proof.json')}]}
        self.write(self.review/'results.json',self.summary)
        self.patches=patch.multiple(m,ROOT=self.root,FLEET=self.fleet,REVIEW=self.review,PREFIX=self.prefix,PINS_SHA=self.dig(self.pinfile),ORDER_SHA=self.dig(self.oldp),RECEIPTS_SHA=self.dig(self.receipts),PREFIX_ORDER_SHA=self.dig(self.prefix/'order.json'),PREFIX_RECEIPTS_SHA=self.dig(self.prefix/'receipts.json'),RESULT_SHA=self.dig(self.review/'results.json'),TARGET_RECEIPT=self.hashes[self.task]); self.patches.start()
    def tearDown(self): self.patches.stop(); self.tmp.cleanup()
    def write(self,p,obj): p.write_text(json.dumps(obj))
    def verify(self): return m.verify(self.fleet,self.pins,self.task,lambda *args:None)
    def test_later_receipt_allowed_and_bound(self):
        path=self.fleet/'tasks/later/receipt.local.json'; path.parent.mkdir(); path.write_text('new')
        result=self.verify(); self.assertEqual(result['newlyPresentReceipts'],[{'taskId':'later','sha256':self.dig(path)}]); self.assertFalse(result['historicalTimeAuthenticated'])
    def test_changed_order_receipt_proof_and_foreign_rejected(self):
        self.assertFalse(self.verify()['releaseApproved'])
        with self.assertRaises(ValueError): m.verify(self.fleet,self.pins,'foreign',lambda *a:None)
        for path,content in [(self.oldp,'{}'),(self.fleet/'tasks/prior/receipt.local.json','changed'),(self.review/'turn-0000-proof.json','changed'),(self.fleet/'order.json',json.dumps({'server':'test','tasks':list(reversed(self.tasks))}))]:
            old=path.read_bytes(); path.write_text(content)
            with self.subTest(path=path),self.assertRaises(ValueError): self.verify()
            path.write_bytes(old)
    def test_before_target_absence_is_rejected(self):
        r=json.loads(self.receipts.read_bytes()); r['receipts']['prior']=None; self.write(self.receipts,r)
        with patch.object(m,'RECEIPTS_SHA',self.dig(self.receipts)):
            self.pins['retakeReceiptSnapshotSha256']=self.dig(self.receipts); self.write(self.pinfile,self.pins)
            with patch.object(m,'PINS_SHA',self.dig(self.pinfile)):
                with self.assertRaises(ValueError): self.verify()

if __name__=='__main__': unittest.main()
