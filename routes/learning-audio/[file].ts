import type { Handlers } from "$fresh/server.ts";
import { serveFile } from "$std/http/file_server.ts";

/** Dedicated public recording folder, not the private synthesis job store. */
export const handler: Handlers = {
  async GET(req, ctx) {
    const file = ctx.params.file;
    if (!/^[a-z0-9][a-z0-9-]{0,99}\.(mp3|txt)$/.test(file)) {
      return new Response("Not found", { status: 404 });
    }
    const dir = Deno.env.get("LEARNING_AUDIO_DIR") ||
      "/var/lib/bude-learning-audio";
    if (!dir.startsWith("/")) {
      throw new Error("LEARNING_AUDIO_DIR must be absolute");
    }
    const response = await serveFile(req, `${dir}/${file}`);
    if (response.ok || response.status === 206 || response.status === 304) {
      response.headers.set("Cache-Control", "public, max-age=3600");
      response.headers.set("X-Content-Type-Options", "nosniff");
      response.headers.set(
        "Content-Type",
        file.endsWith(".mp3") ? "audio/mpeg" : "text/plain; charset=utf-8",
      );
    }
    if (req.method === "HEAD") {
      await response.body?.cancel();
      return new Response(null, { status: response.status, headers: response.headers });
    }
    return response;
  },
};
