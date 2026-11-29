import { assertEquals } from "$std/assert/mod.ts";
import { handler } from "../routes/learning-audio/[bundle]/[file].ts";

// Synthetic PCM/ASR only: no model, fleet task, production asset, or service.
Deno.test("fresh verifier, pinned snapshot, publisher and route share one lock", async () => {
  const script = `import fcntl,json,pathlib,sys
from unittest.mock import patch
sys.path.insert(0,'tests')
import podcastLessonMixedCandidateVerify_test as t
v=t.VerifyTest('test_reconstruct_with_fresh_inference_and_bound_source_links'); v.setUp()
v.f.tmp._finalizer.detach()
root=v.f.root; public=root/'public'; public.mkdir(); mode=sys.argv[1]
bundle=json.loads(v.candidate.read_text())['bundleName']
publisher=t.verifier.installer
def recheck():
 if v.check()!=v.f.checked: raise ValueError('source changed')
 t.verifier.snapshot_candidate(v.candidate,v.candidate_sha,v.post_proof,v.post_sha)
with open(root/'test.lock','w') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 try:
  result=v.check_candidate(recognize=(lambda _: (v.f.words,v.f.words[1:])) if mode=='inference' else None)
  if mode=='mutation': (v.candidate.parent/'transcript.txt').write_bytes(b'altered')
  t.verifier.snapshot_candidate(v.candidate,v.candidate_sha,v.post_proof,v.post_sha)
  def publish(): publisher.publish(v.candidate,v.candidate_sha,result,public,root/'patch',recheck)
  if mode=='publisher':
   with patch.object(publisher,'rename_noreplace',side_effect=OSError('synthetic rename fault')): publish()
  elif mode=='ready':
   real=publisher.os.link
   def link(src,dst,*a,**kw):
    if dst=='ready.json': raise OSError('synthetic marker fault')
    return real(src,dst,*a,**kw)
   with patch.object(publisher.os,'link',side_effect=link): publish()
  elif mode=='late-fsync':
   real_link,real_sync=publisher.os.link,publisher.os.fsync
   linked=[False]
   def link(src,dst,*a,**kw):
    out=real_link(src,dst,*a,**kw)
    if dst=='ready.json': linked[0]=True
    return out
   def sync(fd):
    if linked[0]: raise OSError('synthetic late fsync')
    return real_sync(fd)
   with patch.object(publisher.os,'link',side_effect=link), patch.object(publisher.os,'fsync',side_effect=sync):
    published=publisher.publish(v.candidate,v.candidate_sha,result,public,root/'patch',recheck)
   assert published['visibilityCommitted'] and published['durabilityUncertain'] and published['reconcileRequired']
  elif mode=='chmod':
   real_chmod=publisher.os.fchmod
   def chmod(fd,permissions):
    if permissions==0o755: raise OSError('synthetic chmod fault')
    return real_chmod(fd,permissions)
   with patch.object(publisher.os,'fchmod',side_effect=chmod): publish()
  else: publish()
  if mode not in ('success','late-fsync'): raise AssertionError('fault was not detected')
 except (ValueError,OSError):
  if mode in ('success','late-fsync'): raise
 print(json.dumps({'root':str(root),'bundle':bundle}),flush=True)
 sys.stdin.readline()
`;
  const old = Deno.env.get("LEARNING_AUDIO_DIR");
  try {
    for (const mode of ["success", "inference", "mutation", "publisher", "ready", "chmod", "late-fsync"]) {
      const child = new Deno.Command("python3", { args: ["-c", script, mode], stdin: "piped", stdout: "piped", stderr: "piped" }).spawn();
      const reader = child.stdout.pipeThrough(new TextDecoderStream()).getReader();
      const first = await reader.read();
      if (first.done || !first.value) throw new Error(`fixture ${mode} failed: ${await new Response(child.stderr).text()}`);
      const { root, bundle } = JSON.parse(first.value.trim());
      Deno.env.set("LEARNING_AUDIO_DIR", `${root}/public`);
      for (const file of ["audio.mp3", "transcript.txt"]) {
        const response = await handler.GET!(new Request(`https://example.test/learning-audio/${bundle}/${file}`), { params: { bundle, file } } as never);
        assertEquals(response.status, ["success", "late-fsync"].includes(mode) ? 200 : 404, `${mode}: ${file}`);
      }
      const writer = child.stdin.getWriter(); await writer.write(new TextEncoder().encode("done\n")); await writer.close();
      const status = await child.status;
      assertEquals(status.code, 0, await new Response(child.stderr).text());
      reader.releaseLock();
      await Deno.remove(root, { recursive: true });
    }
  } finally {
    if (old === undefined) Deno.env.delete("LEARNING_AUDIO_DIR"); else Deno.env.set("LEARNING_AUDIO_DIR", old);
  }
});
