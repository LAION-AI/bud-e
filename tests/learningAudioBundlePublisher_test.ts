import { assertEquals } from "$std/assert/mod.ts";
import { handler } from "../routes/learning-audio/[bundle]/[file].ts";

// Synthetic cross-language contract only: never uses a production directory.
const program = String.raw`
import sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, 'tests')
import podcastLessonMixedPublish_test as t
c=t.PublishTest(); c.setUp()
real=t.module.os.link
def inject(*a, **kw):
    if len(a)>1 and a[1]=='ready.json': raise OSError('injected ready failure')
    return real(*a, **kw)
if sys.argv[1]=='fail':
    with patch.object(t.module.os, 'link', side_effect=inject):
        try: c.publish()
        except OSError: pass
else: c.publish()
# Prevent fixture cleanup until the Deno test is finished.
c.tmp._finalizer.detach()
print(str(c.root))
print(c.bundle)
`;

Deno.test("synthetic publisher bundles are served only after complete commit, including range", async () => {
  const previous = Deno.env.get("LEARNING_AUDIO_DIR");
  for (const mode of ["success", "fail"]) {
    const result = await new Deno.Command("python3", { args: ["-c", program, mode], stdout: "piped", stderr: "piped" }).output();
    assertEquals(result.code, 0, new TextDecoder().decode(result.stderr));
    const [root, bundle] = new TextDecoder().decode(result.stdout).trim().split("\n");
    Deno.env.set("LEARNING_AUDIO_DIR", `${root}/public`);
    const get = (init?: RequestInit) => handler.GET!(new Request(`https://example.test/learning-audio/${bundle}/audio.mp3`, init), { params: { bundle, file: "audio.mp3" } } as never);
    try {
      const response = await get({ headers: { Range: "bytes=1-3" } });
      assertEquals(response.status, mode === "success" ? 206 : 404);
      if (mode === "success") assertEquals(await response.text(), "udi");
      const head = await get({ method: "HEAD" }); assertEquals(head.status, mode === "success" ? 200 : 404);
    } finally { await Deno.remove(root, { recursive: true }); }
  }
  if (previous === undefined) Deno.env.delete("LEARNING_AUDIO_DIR"); else Deno.env.set("LEARNING_AUDIO_DIR", previous);
});
