import { assertEquals } from "$std/assert/mod.ts";
import { handler } from "../routes/learning-audio/[bundle]/[file].ts";

// Real verifier and publisher, deterministic injected recognizers and temporary
// paths only. The local flock encloses both operations, as in production.
const program = String.raw`
import fcntl, json, sys
sys.path.insert(0, 'tests')
import podcastLessonMixedCandidateVerify_test as t
c=t.VerifyTest(); c.setUp()
public=c.f.root/'public'; public.mkdir()
try:
    with (c.f.root/'integration.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record=c.check_candidate()
        snapshot=t.verifier.snapshot_candidate(c.candidate,c.candidate_sha,c.post_proof,c.post_sha)
        def recheck():
            if t.verifier.snapshot_candidate(c.candidate,c.candidate_sha,c.post_proof,c.post_sha)!=snapshot: raise ValueError('snapshot changed')
        result=t.verifier.installer.publish(c.candidate,c.candidate_sha,record,public,c.f.root/'patch',recheck)
    c.f.tmp._finalizer.detach()
    print(str(c.f.root)); print(result['bundleName'])
except:
    c.tearDown(); raise
`;

Deno.test("fresh synthetic verifier to atomic publisher to route under a single lock", async () => {
  const result = await new Deno.Command("python3", { args: ["-c", program], stdout: "piped", stderr: "piped" }).output();
  assertEquals(result.code, 0, new TextDecoder().decode(result.stderr));
  const [root, bundle] = new TextDecoder().decode(result.stdout).trim().split("\n");
  const prior = Deno.env.get("LEARNING_AUDIO_DIR"); Deno.env.set("LEARNING_AUDIO_DIR", `${root}/public`);
  try {
    const req = new Request(`https://example.test/learning-audio/${bundle}/audio.mp3`, { headers: { Range: "bytes=0-7" } });
    const response = await handler.GET!(req, { params: { bundle, file: "audio.mp3" } } as never);
    assertEquals(response.status, 206); assertEquals((await response.arrayBuffer()).byteLength, 8);
  } finally {
    if (prior === undefined) Deno.env.delete("LEARNING_AUDIO_DIR"); else Deno.env.set("LEARNING_AUDIO_DIR", prior);
    await Deno.remove(root, { recursive: true });
  }
});
