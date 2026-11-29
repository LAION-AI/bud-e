import type { Handlers } from "$fresh/server.ts";

// Bundle files are immutable, named by their content hash. Read and hash the
// same open file before serving: a pathname swap cannot substitute bytes.
const limit = 128 * 1024 * 1024;
const missing = () => new Response("Not found", { status: 404 });
const identity = (s: Deno.FileInfo) => `${s.dev}:${s.ino}:${s.size}:${s.mtime?.getTime()}:${s.isFile}:${s.isDirectory}:${s.isSymlink}`;

export const handler: Handlers = {
  async GET(req, ctx) {
    const { bundle, file } = ctx.params;
    if (!/^bundle-[a-f0-9]{64}$/.test(bundle) || !/^(audio\.mp3|transcript\.txt)$/.test(file)) return missing();
    const root = Deno.env.get("LEARNING_AUDIO_DIR") || "/var/lib/bude-learning-audio";
    if (!root.startsWith("/")) throw new Error("LEARNING_AUDIO_DIR must be absolute");
    const dir = `${root}/${bundle}`;
    const opened: Deno.FsFile[] = [];
    try {
      const beforeDir = await Deno.lstat(dir);
      if (!beforeDir.isDirectory || beforeDir.isSymlink) return missing();
      // Directory permissions are not a readiness barrier for a server with
      // the same UID or root; only the final, exact marker opens the route.
      const readyPath = `${dir}/ready.json`, readyInfo = await Deno.lstat(readyPath);
      if (!readyInfo.isFile || readyInfo.isSymlink || readyInfo.size > 128) return missing();
      const readyBytes = await Deno.readFile(readyPath), readyAfter = await Deno.lstat(readyPath);
      if (identity(readyInfo) !== identity(readyAfter) || readyAfter.isSymlink ||
          new TextDecoder().decode(readyBytes) !== `{"manifestSha256":"${bundle.slice(7)}"}`) return missing();
      const manifestPath = `${dir}/manifest.json`;
      const manifestInfo = await Deno.lstat(manifestPath);
      if (!manifestInfo.isFile || manifestInfo.isSymlink || manifestInfo.size > 512) return missing();
      const manifestBytes = await Deno.readFile(manifestPath);
      const manifestAfter = await Deno.lstat(manifestPath);
      if (identity(manifestInfo) !== identity(manifestAfter) || manifestAfter.isSymlink) return missing();
      const manifestText = new TextDecoder().decode(manifestBytes);
      const manifestMatch = /^\{"audioSha256":"([a-f0-9]{64})","transcriptSha256":"([a-f0-9]{64})"\}$/.exec(manifestText);
      if (!manifestMatch) return missing();
      const manifestHash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", manifestBytes))].map((x) => x.toString(16).padStart(2, "0")).join("");
      if (bundle !== `bundle-${manifestHash}`) return missing();
      const payloads: Record<string, Uint8Array> = {};
      const snapshots: { path: string; before: Deno.FileInfo; handle: Deno.FsFile }[] = [];
      for (const [name, expected] of [["audio.mp3", manifestMatch[1]], ["transcript.txt", manifestMatch[2]]]) {
        const path = `${dir}/${name}`, before = await Deno.lstat(path);
        if (!before.isFile || before.isSymlink || before.size > limit) return missing();
        const handle = await Deno.open(path, { read: true }); opened.push(handle);
        const fdBefore = await handle.stat();
        if (identity(fdBefore) !== identity(before) || !fdBefore.isFile) return missing();
        const bytes = new Uint8Array(fdBefore.size);
        let position = 0;
        while (position < bytes.length) {
          const n = await handle.read(bytes.subarray(position));
          if (n === null || n === 0) return missing();
          position += n;
        }
        const hash = [...new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))].map((x) => x.toString(16).padStart(2, "0")).join("");
        if (hash !== expected) return missing();
        payloads[name] = bytes; snapshots.push({ path, before, handle });
      }
      for (const { path, before, handle } of snapshots) {
        const fdAfter = await handle.stat(), after = await Deno.lstat(path);
        if (identity(fdAfter) !== identity(before) || identity(after) !== identity(before) || after.isSymlink) return missing();
      }
      const afterDir = await Deno.lstat(dir), finalManifest = await Deno.lstat(manifestPath), finalReady = await Deno.lstat(readyPath);
      if (identity(afterDir) !== identity(beforeDir) || afterDir.isSymlink || identity(finalManifest) !== identity(manifestInfo) || finalManifest.isSymlink || identity(finalReady) !== identity(readyInfo) || finalReady.isSymlink) return missing();
      const bytes = payloads[file];
      const headers = new Headers({ "Content-Type": file.endsWith(".mp3") ? "audio/mpeg" : "text/plain; charset=utf-8", "Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes" });
      let start = 0, end = bytes.length - 1, status = 200;
      const range = req.headers.get("range");
      if (range) {
        const m = /^bytes=(\d*)-(\d*)$/.exec(range);
        if (!m || (!m[1] && !m[2]) || bytes.length === 0) {
          headers.set("Content-Range", `bytes */${bytes.length}`); return new Response(null, { status: 416, headers });
        }
        if (!m[1]) { const suffix = Number(m[2]); start = Math.max(0, bytes.length - suffix); }
        else { start = Number(m[1]); if (m[2]) end = Math.min(end, Number(m[2])); }
        if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start > end || start >= bytes.length) {
          headers.set("Content-Range", `bytes */${bytes.length}`); return new Response(null, { status: 416, headers });
        }
        status = 206; headers.set("Content-Range", `bytes ${start}-${end}/${bytes.length}`);
      }
      headers.set("Content-Length", String(Math.max(0, end - start + 1)));
      return new Response(req.method === "HEAD" ? null : bytes.slice(start, end + 1), { status, headers });
    } catch (error) {
      if (error instanceof Deno.errors.NotFound || error instanceof Deno.errors.NotADirectory ||
          error instanceof Deno.errors.IsADirectory || error instanceof Deno.errors.FilesystemLoop ||
          error instanceof Deno.errors.PermissionDenied || error instanceof Deno.errors.NotCapable ||
          error instanceof Deno.errors.UnexpectedEof || error instanceof Deno.errors.Interrupted ||
          error instanceof Deno.errors.WouldBlock || error instanceof Deno.errors.Busy) return missing();
      throw error;
    } finally { for (const handle of opened) handle.close(); }
  },
};
