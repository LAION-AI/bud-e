import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('mixed_publisher_test',Path(__file__).resolve().parents[1]/'scripts/publish-new-lesson-mixed-assets.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.root.chmod(0o700)
        self.public=self.root/'public';self.public.mkdir();self.candidate=self.root/'candidate';self.candidate.mkdir(mode=0o700)
        audio,transcript=b'audio',b'transcript'
        manifest=json.dumps({'audioSha256':module.sha(audio),'transcriptSha256':module.sha(transcript)},sort_keys=True,separators=(',',':')).encode()
        self.bundle='bundle-'+module.sha(manifest)
        patch_data=('/learning-audio/'+self.bundle+'/audio.mp3\n/learning-audio/'+self.bundle+'/transcript.txt\n').encode()
        self.files={'audio.mp3':audio,'transcript.txt':transcript,'manifest.json':manifest,'metadata.patch':patch_data}
        for name,data in self.files.items():(self.candidate/name).write_bytes(data)
        self.record={'artifacts':{name:module.sha(data) for name,data in self.files.items()},'bundleName':self.bundle,
                     'mp3Sha256':module.sha(audio),'metadata':{'src':'/learning-audio/'+self.bundle+'/audio.mp3','transcript':'/learning-audio/'+self.bundle+'/transcript.txt'}}
        self.path=self.candidate/'candidate.json';self.path.write_text(json.dumps(self.record));self.sha=module.sha(self.path.read_bytes())
        self.verified={'candidateSha256':self.sha,'reconstructed':True}
    def tearDown(self):self.tmp.cleanup()
    def publish(self, name='patch', check=lambda:None):
        return module.publish(self.path,self.sha,self.verified,self.public,self.root/name,check)
    def test_atomic_bundle_and_private_patch(self):
        result=self.publish();self.assertTrue(result['publicAssetsInstalled']);self.assertFalse(result['metadataApplied'])
        self.assertEqual((self.public/self.bundle/'audio.mp3').read_bytes(),b'audio')
        self.assertEqual((self.public/self.bundle/'transcript.txt').read_bytes(),b'transcript')
        self.assertEqual((self.public/self.bundle/'manifest.json').read_bytes(),self.files['manifest.json'])
        self.assertEqual((self.public/self.bundle/'ready.json').read_bytes(),
                         json.dumps({'manifestSha256':module.sha(self.files['manifest.json'])},sort_keys=True,separators=(',',':')).encode())
        self.assertEqual((self.root/'patch').read_bytes(),self.files['metadata.patch'])
        self.assertEqual((self.root/'patch').stat().st_mode & 0o777,0o600)
        with self.assertRaises(ValueError): self.publish('patch2')
    def test_conflict_does_not_replace_or_copy_other_asset(self):
        target=self.public/self.bundle; target.mkdir(); (target/'foreign').write_bytes(b'foreign')
        with self.assertRaises(ValueError):self.publish()
        self.assertEqual((target/'foreign').read_bytes(),b'foreign')
        self.assertFalse((target/'audio.mp3').exists())
    def test_stale_candidate_and_missing_fresh_reconstruction_fail(self):
        (self.candidate/'transcript.txt').write_bytes(b'changed')
        with self.assertRaises(ValueError):self.publish()
        (self.candidate/'transcript.txt').write_bytes(self.files['transcript.txt'])
        self.verified['reconstructed']=False
        with self.assertRaises(ValueError):self.publish()
    def test_race_and_symlink_blocked(self):
        (self.public/self.bundle).symlink_to(self.root/'outside')
        with self.assertRaises(ValueError):self.publish()
        (self.public/self.bundle).unlink()
        def fail():raise ValueError('changed source')
        with self.assertRaises(ValueError):self.publish('p2',fail)
        self.assertFalse((self.public/self.bundle).exists())

    def test_artifact_payload_cannot_come_from_second_path_read(self):
        original = Path.read_bytes
        calls = []
        target = self.candidate/'audio.mp3'
        def unstable(path):
            if path == target:
                calls.append(path)
                return b'audio' if len(calls) == 1 else b'attacker payload'
            return original(path)
        with patch.object(Path, 'read_bytes', unstable):
            self.publish()
        self.assertEqual((self.public/self.bundle/'audio.mp3').read_bytes(), b'audio')
        self.assertEqual(calls, [])

    def test_pinned_reader_rejects_symlink_and_wrong_content(self):
        target = self.candidate/'transcript.txt'
        with self.assertRaises(ValueError): module.read_pinned(target, module.sha(b'wrong'))
        link = self.candidate/'link.txt'; link.symlink_to(target)
        with self.assertRaises(ValueError): module.read_pinned(link, module.sha(b'transcript'))

    def test_failed_commit_leaves_no_public_bundle_and_private_stage(self):
        with patch.object(module,'rename_noreplace',side_effect=OSError('simulated crash')):
            with self.assertRaises(OSError): self.publish()
        self.assertFalse((self.public/self.bundle).exists())
        self.assertFalse((self.root/'patch').exists())
        stages=list(self.root.glob('.lesson-bundle-*'))
        self.assertEqual(len(stages),1); self.assertEqual(stages[0].stat().st_mode & 0o777,0o700)

    def test_conflict_at_commit_does_not_touch_foreign_bundle(self):
        real=module.rename_noreplace
        def race(source_fd,source,dest_fd,dest):
            target=self.public/dest; target.mkdir(); (target/'foreign').write_text('preserve')
            return real(source_fd,source,dest_fd,dest)
        with patch.object(module,'rename_noreplace',side_effect=race):
            with self.assertRaises(FileExistsError): self.publish()
        self.assertFalse((self.root/'patch').exists())
        self.assertEqual((self.public/self.bundle/'foreign').read_text(),'preserve')
        self.assertFalse((self.public/self.bundle/'audio.mp3').exists())

    def test_mutated_stage_is_never_made_public_readable(self):
        real=module.rename_noreplace
        def mutate(source_fd,source,dest_fd,dest):
            (self.root/source/'audio.mp3').write_bytes(b'forged')
            return real(source_fd,source,dest_fd,dest)
        with patch.object(module,'rename_noreplace',side_effect=mutate):
            with self.assertRaises(ValueError): self.publish()
        self.assertEqual((self.public/self.bundle).stat().st_mode & 0o777,0o700)
        self.assertFalse((self.root/'patch').exists())
        self.assertFalse((self.public/self.bundle/'ready.json').exists())

    def test_missing_patch_recovery_rejects_mutation_and_patch_race(self):
        with patch.object(module.os, 'link', side_effect=FileExistsError('crash')):
            with self.assertRaises(FileExistsError): self.publish()
        bundle = self.public/self.bundle
        audio = bundle/'audio.mp3'
        audio.write_bytes(b'foreign')
        with self.assertRaises(ValueError): self.publish()
        self.assertFalse((self.root/'patch').exists())
        audio.write_bytes(self.files['audio.mp3'])
        real = module.os.link
        def race(source, dest, *args, **kwargs):
            if dest == 'patch': (self.root/'patch').write_bytes(b'foreign')
            return real(source, dest, *args, **kwargs)
        with patch.object(module.os, 'link', side_effect=race):
            with self.assertRaises(FileExistsError): self.publish()
        self.assertEqual((self.root/'patch').read_bytes(), b'foreign')
        self.assertFalse((bundle/'ready.json').exists())

    def test_patch_finalization_failure_leaves_closed_bundle(self):
        with patch.object(module.os,'link',side_effect=FileExistsError('race')):
            with self.assertRaises(FileExistsError): self.publish()
        self.assertTrue((self.public/self.bundle).is_dir())
        self.assertEqual((self.public/self.bundle).stat().st_mode & 0o777,0o700)
        self.assertFalse((self.root/'patch').exists())
        self.assertFalse((self.public/self.bundle/'ready.json').exists())
        self.assertTrue(self.publish()['recovered'])
        self.assertEqual((self.root/'patch').read_bytes(), self.files['metadata.patch'])
        self.assertTrue((self.public/self.bundle/'ready.json').is_file())

    def test_postcommit_provenance_error_does_not_finalize_patch(self):
        count=0
        def fail_after_commit():
            nonlocal count
            count+=1
            if (self.public/self.bundle).exists(): raise ValueError('simulated postcheck failure')
        with self.assertRaises(ValueError): self.publish(check=fail_after_commit)
        self.assertTrue((self.public/self.bundle).exists())
        self.assertEqual((self.public/self.bundle).stat().st_mode & 0o777,0o700)
        self.assertFalse((self.root/'patch').exists())
        self.assertFalse((self.public/self.bundle/'ready.json').exists())

    def test_ready_link_failure_does_not_mark_bundle_ready(self):
        real=module.os.link
        def fail_ready(source,dest,*args,**kwargs):
            if dest=='ready.json': raise OSError('simulated marker crash')
            return real(source,dest,*args,**kwargs)
        with patch.object(module.os,'link',side_effect=fail_ready):
            with self.assertRaises(OSError): self.publish()
        self.assertTrue((self.root/'patch').is_file())
        self.assertFalse((self.public/self.bundle/'ready.json').exists())
        result=self.publish()
        self.assertTrue(result['recovered'])
        self.assertTrue((self.public/self.bundle/'ready.json').is_file())

    def test_ready_is_visibility_commit_and_late_fsync_is_reported(self):
        real_link, real_sync = module.os.link, module.os.fsync
        linked = False
        def link(src, dst, *args, **kwargs):
            nonlocal linked
            result = real_link(src, dst, *args, **kwargs)
            if dst == 'ready.json': linked = True
            return result
        def sync(fd):
            if linked: raise OSError('synthetic post-commit fsync failure')
            return real_sync(fd)
        with patch.object(module.os, 'link', side_effect=link), patch.object(module.os, 'fsync', side_effect=sync):
            result = self.publish()
        self.assertTrue(result['visibilityCommitted'])
        self.assertTrue(result['durabilityUncertain'])
        self.assertTrue(result['reconcileRequired'])
        self.assertTrue((self.public/self.bundle/'ready.json').is_file())

    def test_bundle_chmod_failure_is_before_visibility_commit(self):
        real = module.os.fchmod
        def fail_directory(fd, mode):
            if mode == 0o755: raise OSError('synthetic chmod failure')
            return real(fd, mode)
        with patch.object(module.os, 'fchmod', side_effect=fail_directory):
            with self.assertRaises(OSError): self.publish()
        self.assertFalse((self.public/self.bundle/'ready.json').exists())

    def test_recovery_reports_late_close_failure_after_visibility(self):
        self.held_bundle()
        real_link, real_close = module.os.link, module.os.close
        linked = False
        def link(src, dst, *args, **kwargs):
            nonlocal linked
            result = real_link(src, dst, *args, **kwargs)
            if dst == 'ready.json': linked = True
            return result
        def close(fd):
            real_close(fd)
            if linked: raise OSError('synthetic post-commit close failure')
        with patch.object(module.os, 'link', side_effect=link), patch.object(module.os, 'close', side_effect=close):
            result = self.publish()
        self.assertTrue(result['recovered'] and result['visibilityCommitted'])
        self.assertTrue(result['durabilityUncertain'] and result['reconcileRequired'])
        self.assertIn('close', result['durabilityErrors'])

    def held_bundle(self):
        real=module.os.link
        def fail_ready(source,dest,*args,**kwargs):
            if dest=='ready.json': raise OSError('marker unavailable')
            return real(source,dest,*args,**kwargs)
        with patch.object(module.os,'link',side_effect=fail_ready):
            with self.assertRaises(OSError): self.publish()
        return self.public/self.bundle

    def test_recovery_rejects_foreign_patch_and_changed_payload(self):
        bundle=self.held_bundle()
        (self.root/'patch').write_bytes(b'foreign')
        with self.assertRaises(ValueError): self.publish()
        self.assertEqual((self.root/'patch').read_bytes(),b'foreign')
        (self.root/'patch').write_bytes(self.files['metadata.patch'])
        (bundle/'audio.mp3').write_bytes(b'changed')
        with self.assertRaises(ValueError): self.publish()
        self.assertFalse((bundle/'ready.json').exists())

    def test_recovery_rejects_extra_files_symlinks_and_race(self):
        bundle=self.held_bundle()
        extra=bundle/'foreign'; extra.write_text('preserve')
        with self.assertRaises(ValueError): self.publish()
        self.assertEqual(extra.read_text(),'preserve'); extra.unlink()
        audio=bundle/'audio.mp3'; audio.rename(bundle/'saved.mp3'); audio.symlink_to(bundle/'saved.mp3')
        with self.assertRaises(ValueError): self.publish()
        audio.unlink(); (bundle/'saved.mp3').rename(audio)
        count=0
        def mutate():
            nonlocal count
            count+=1
            if count==2: audio.write_bytes(b'changed during recheck')
        with self.assertRaises(ValueError): self.publish(check=mutate)
        self.assertFalse((bundle/'ready.json').exists())

    def test_patch_noreplace_and_metadata_mismatch(self):
        (self.root/'patch').write_text('preserve')
        with self.assertRaises(ValueError): self.publish()
        self.assertEqual((self.root/'patch').read_text(),'preserve')
        self.assertFalse((self.public/self.bundle).exists())
        self.record['metadata']['transcript']='/learning-audio/other/transcript.txt'
        self.path.write_text(json.dumps(self.record)); self.sha=module.sha(self.path.read_bytes()); self.verified['candidateSha256']=self.sha
        with self.assertRaises(ValueError): self.publish('other-patch')
        self.assertFalse((self.public/self.bundle).exists())

    def test_noncanonical_manifest_fails_even_if_artifact_rehashed(self):
        bad=self.files['manifest.json']+b'\n'
        (self.candidate/'manifest.json').write_bytes(bad)
        self.record['artifacts']['manifest.json']=module.sha(bad)
        self.path.write_text(json.dumps(self.record)); self.sha=module.sha(self.path.read_bytes()); self.verified['candidateSha256']=self.sha
        with self.assertRaises(ValueError): self.publish()
        self.assertFalse((self.public/self.bundle).exists())


if __name__=='__main__':unittest.main()
