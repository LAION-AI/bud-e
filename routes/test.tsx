import type { Handlers, PageProps } from "$fresh/server.ts";
import { Head } from "$fresh/runtime.ts";
import InklingTestChat from "../islands/InklingTestChat.tsx";
import {
  endTestSession,
  inklingConfig,
  readTestBody,
  startTestSession,
  testHeaders,
  testLoginAllowed,
  testSameOrigin,
  testSession,
  verifyTestPassword,
} from "../utils/inklingTestServer.ts";

type Data = { unlocked: boolean; error?: string };

export const handler: Handlers<Data> = {
  async GET(req, ctx) {
    if (!await inklingConfig()) {
      return new Response("Nicht gefunden.", {
        status: 404,
        headers: testHeaders,
      });
    }
    return ctx.render({ unlocked: !!testSession(req) }, {
      headers: testHeaders,
    });
  },
  async POST(req, ctx) {
    if (!testSameOrigin(req)) {
      return new Response(null, { status: 403, headers: testHeaders });
    }
    const config = await inklingConfig();
    if (!config) {
      return new Response("Nicht gefunden.", {
        status: 404,
        headers: testHeaders,
      });
    }
    let form: URLSearchParams;
    try {
      form = new URLSearchParams(await readTestBody(req, 1024));
    } catch {
      return ctx.render({ unlocked: false, error: "Ungültige Eingabe." }, {
        status: 400,
        headers: testHeaders,
      });
    }
    if (form.get("action") === "lock") {
      return new Response(null, {
        status: 303,
        headers: {
          ...testHeaders,
          Location: "/test",
          "Set-Cookie": endTestSession(),
        },
      });
    }
    if (!testLoginAllowed(req, ctx.remoteAddr?.hostname)) {
      return ctx.render({
        unlocked: false,
        error: "Zu viele Versuche. Warte drei Minuten und versuche es erneut.",
      }, { status: 429, headers: { ...testHeaders, "Retry-After": "180" } });
    }
    if (!verifyTestPassword(config, form.get("password") ?? "")) {
      return ctx.render({
        unlocked: false,
        error: "Das Passwort stimmt nicht.",
      }, { status: 401, headers: testHeaders });
    }
    return new Response(null, {
      status: 303,
      headers: {
        ...testHeaders,
        Location: "/test",
        "Set-Cookie": startTestSession(),
      },
    });
  },
};

export default function TestRoom({ data }: PageProps<Data>) {
  return (
    <main
      class="min-h-screen bg-slate-50 px-4 py-8"
      style={{ backgroundImage: "url('/lines.svg')", backgroundSize: "cover" }}
    >
      <Head>
        <title>Test · Buddy</title>
      </Head>
      <div class="mx-auto max-w-4xl">
        <a
          href="/"
          class="text-sm font-semibold text-indigo-700 hover:underline"
        >
          ← Buddy
        </a>
        {data.unlocked
          ? (
            <>
              <header class="mb-4 mt-5 flex flex-wrap items-center justify-between gap-3">
                <div>
                  <h1 class="text-3xl font-bold text-slate-900">Test</h1>
                  <p class="mt-1 text-sm text-slate-600">
                    Inkling 2 Mini · Textchat
                  </p>
                </div>
                <form action="/test" method="post">
                  <button
                    type="submit"
                    name="action"
                    value="lock"
                    class="rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700"
                  >
                    Raum sperren
                  </button>
                </form>
              </header>
              <InklingTestChat />
            </>
          )
          : (
            <section class="mx-auto mt-16 max-w-md rounded-3xl bg-white/95 p-6 shadow-lg sm:p-8">
              <h1 class="text-3xl font-bold text-slate-900">Testraum</h1>
              <p class="mt-2 text-sm text-slate-600">
                Gib das Raumpasswort ein, um den Chat zu öffnen.
              </p>
              <form action="/test" method="post" class="mt-5 space-y-4">
                <label class="block text-sm font-semibold text-slate-700">
                  Passwort
                  <input
                    type="password"
                    name="password"
                    autocomplete="current-password"
                    required
                    maxLength={128}
                    class="mt-1 w-full rounded-xl border border-slate-300 px-4 py-3 text-base focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-100"
                  />
                </label>
                {data.error && (
                  <p
                    role="alert"
                    class="rounded-lg bg-rose-50 p-3 text-sm text-rose-800"
                  >
                    {data.error}
                  </p>
                )}
                <button
                  type="submit"
                  class="w-full rounded-xl bg-indigo-600 px-4 py-3 font-semibold text-white hover:bg-indigo-700"
                >
                  Testraum öffnen
                </button>
              </form>
            </section>
          )}
      </div>
    </main>
  );
}
