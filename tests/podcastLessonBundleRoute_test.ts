import { assertEquals } from "$std/assert/mod.ts";
import { handler } from "../routes/learning-audio/[bundle]/[file].ts";

Deno.test("publisher bundle is consumed by route only as a complete pinned pair", async () => {
  const root = await Deno.makeTempDir();
  const publicDir = `${root}/public`, privateDir = `${root}/private`;
  await Deno.mkdir(publicDir); await Deno.mkdir(privateDir, { mode: 0o700 });
  const script = `import importlib.util,json,pathlib,sys
root=pathlib.Path(sys.argv[1]); public=pathlib.Path(sys.argv[2]); private=pathlib.Path(sys.argv[3])
s=importlib.util.spec_from_file_location('installer',root/'scripts/publish-new-lesson-mixed-assets.py'); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
c=private/'candidate'; c.mkdir(mode=0o700)
audio=b'synthetic mp3'; transcript=b'synthetic transcript'
manifest=json.dumps({'audioSha256':m.sha(audio),'transcriptSha256':m.sha(transcript)},sort_keys=True,separators=(',',':')).encode()
bundle='bundle-'+m.sha(manifest)
metadata={'src':'/learning-audio/'+bundle+'/audio.mp3','transcript':'/learning-audio/'+bundle+'/transcript.txt'}
data={'audio.mp3':audio,'transcript.txt':transcript,'manifest.json':manifest,'metadata.patch':(metadata['src']+'\\n'+metadata['transcript']+'\\n').encode()}
for n,v in data.items(): (c/n).write_bytes(v)
record={'artifacts':{n:m.sha(v) for n,v in data.items()},'bundleName':bundle,'mp3Sha256':m.sha(audio),'metadata':metadata}
f=c/'candidate.json'; f.write_text(json.dumps(record)); pin=m.sha(f.read_bytes())
m.publish(f,pin,{'candidateSha256':pin,'reconstructed':True},public,private/'patch',lambda:None)
print(bundle)`;
  const command = new Deno.Command("python3", { args: ["-c", script, Deno.cwd(), publicDir, privateDir], stdout: "piped", stderr: "piped" });
  const result = await command.output();
  assertEquals(result.code, 0, new TextDecoder().decode(result.stderr));
  const bundle = new TextDecoder().decode(result.stdout).trim();
  const old = Deno.env.get("LEARNING_AUDIO_DIR"); Deno.env.set("LEARNING_AUDIO_DIR", publicDir);
  const get = (file: string) => handler.GET!(new Request(`https://example.test/learning-audio/${bundle}/${file}`), { params: { bundle, file } } as never);
  try {
    assertEquals(await (await get("audio.mp3")).text(), "synthetic mp3");
    assertEquals(await (await get("transcript.txt")).text(), "synthetic transcript");
    await Deno.writeTextFile(`${publicDir}/${bundle}/transcript.txt`, "tampered");
    assertEquals((await get("audio.mp3")).status, 404);
    assertEquals((await get("transcript.txt")).status, 404);
  } finally {
    if (old === undefined) Deno.env.delete("LEARNING_AUDIO_DIR"); else Deno.env.set("LEARNING_AUDIO_DIR", old);
    await Deno.remove(root, { recursive: true });
  }
});

Deno.test("unready committed bundle stays 404 and verified retry opens it", async () => {
  const root = await Deno.makeTempDir(), publicDir = `${root}/public`, privateDir = `${root}/private`;
  await Deno.mkdir(publicDir); await Deno.mkdir(privateDir, { mode: 0o700 });
  const py = `import importlib.util,json,pathlib,sys
root=pathlib.Path(sys.argv[1]); public=pathlib.Path(sys.argv[2]); private=pathlib.Path(sys.argv[3]); mode=sys.argv[4]
s=importlib.util.spec_from_file_location('installer',root/'scripts/publish-new-lesson-mixed-assets.py'); m=importlib.util.module_from_spec(s); s.loader.exec_module(m)
c=private/'candidate'; f=c/'candidate.json'
if mode=='initial':
 c.mkdir(mode=0o700); audio=b'new-audio'; text=b'new-text'
 manifest=json.dumps({'audioSha256':m.sha(audio),'transcriptSha256':m.sha(text)},sort_keys=True,separators=(',',':')).encode(); bundle='bundle-'+m.sha(manifest)
 metadata={'src':'/learning-audio/'+bundle+'/audio.mp3','transcript':'/learning-audio/'+bundle+'/transcript.txt'}
 data={'audio.mp3':audio,'transcript.txt':text,'manifest.json':manifest,'metadata.patch':(metadata['src']+metadata['transcript']).encode()}
 for n,v in data.items(): (c/n).write_bytes(v)
 f.write_text(json.dumps({'artifacts':{n:m.sha(v) for n,v in data.items()},'bundleName':bundle,'mp3Sha256':m.sha(audio),'metadata':metadata}))
real=m.os.link
def link(src,dst,*a,**kw):
 if mode=='initial' and dst=='ready.json': raise OSError('marker fault')
 return real(src,dst,*a,**kw)
m.os.link=link; pin=m.sha(f.read_bytes()); bundle=json.loads(f.read_text())['bundleName']
try: m.publish(f,pin,{'candidateSha256':pin,'reconstructed':True},public,private/'patch',lambda:None)
except OSError:
 if mode!='initial': raise
print(bundle)`;
  const run = async (mode: string) => {
    const out = await new Deno.Command("python3", { args: ["-c", py, Deno.cwd(), publicDir, privateDir, mode], stdout: "piped", stderr: "piped" }).output();
    assertEquals(out.code, 0, new TextDecoder().decode(out.stderr));
    return new TextDecoder().decode(out.stdout).trim();
  };
  const old = Deno.env.get("LEARNING_AUDIO_DIR");
  try {
    const bundle = await run("initial"); Deno.env.set("LEARNING_AUDIO_DIR", publicDir);
    const get = () => handler.GET!(new Request(`https://example.test/learning-audio/${bundle}/audio.mp3`), { params: { bundle, file: "audio.mp3" } } as never);
    assertEquals((await get()).status, 404);
    assertEquals(await run("recover"), bundle);
    assertEquals(await (await get()).text(), "new-audio");
  } finally {
    if (old === undefined) Deno.env.delete("LEARNING_AUDIO_DIR"); else Deno.env.set("LEARNING_AUDIO_DIR", old);
    await Deno.remove(root, { recursive: true });
  }
});
