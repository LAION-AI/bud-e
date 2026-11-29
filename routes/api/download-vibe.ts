import type { Handlers } from "$fresh/server.ts";

/** A fixed teaching example, not an arbitrary filesystem download. */
export const handler: Handlers = {
  async GET() {
    const bytes = await Deno.readFile(
      new URL("../../static/vibe-coding/sternenfaenger.html", import.meta.url),
    );
    return new Response(bytes, {
      headers: {
        "Content-Type": "text/html; charset=utf-8",
        "Content-Disposition": 'attachment; filename="sternenfaenger.html"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
      },
    });
  },
};
