/** Isolated HTTPS fixture for classroomMaterialsBrowser_test.py. */
import { createHandler } from "$fresh/server.ts";
import { fromFileUrl } from "$std/path/mod.ts";
import manifest from "../fresh.gen.ts";
import config from "../fresh.config.ts";
import {
  createClassroom,
  defaultConfig,
  issueSession,
  sessionCookie,
  updateClassroom,
} from "../utils/classroomStore.ts";
import { htmlToDocx } from "../utils/docxRich.ts";
import { deckToPptx } from "../utils/pptx.ts";

const directory = Deno.args[0];
if (!directory?.startsWith("/tmp/school-material-browser-")) {
  throw new Error("Use the test's isolated temporary directory");
}
Deno.env.set("CLASSROOM_DATA_DIR", `${directory}/rooms`);
const slug = "materialtest";
await createClassroom(
  slug,
  "MaterialTest!2026",
  "openrouter",
  "test-not-a-real-key",
);
const cfg = defaultConfig();
cfg.models.chat = "test/inert";
await updateClassroom(slug, cfg, 0.01, Date.now() + 3600_000, false);
const cookie = sessionCookie(await issueSession(slug)).split(";")[0];
await Deno.writeFile(
  `${directory}/Fallakte.docx`,
  await htmlToDocx(
    "<h1>Gemeinsame Fallakte</h1><p>Prüfe die sichtbare Datenspur.</p>",
  ),
);
await Deno.writeFile(
  `${directory}/Gruppenvorlage.pptx`,
  await deckToPptx({
    slides: [{
      id: "page",
      elements: [{
        id: "t",
        kind: "text",
        x: 40,
        y: 40,
        w: 520,
        h: 80,
        paragraphs: [{ runs: [{ text: "Der Eintrag und seine Folge" }] }],
      }],
    }],
  }),
);

const handler = await createHandler(manifest, {
  ...config,
  build: {
    ...config.build,
    outDir: Deno.args[1] === "compiled"
      ? fromFileUrl(new URL("../_fresh/", import.meta.url))
      : `${directory}/isolated-build`,
  },
});
const server = Deno.serve({
  hostname: "127.0.0.1",
  port: 0,
  cert: await Deno.readTextFile(`${directory}/cert.pem`),
  key: await Deno.readTextFile(`${directory}/key.pem`),
  onListen: () => {},
}, (req, info) => {
  const url = new URL(req.url);
  if (
    url.pathname === "/api/classroom" &&
    url.searchParams.get("action") === "models"
  ) {
    return Response.json({ models: [] });
  }
  return handler(req, info);
});
await Deno.writeTextFile(
  `${directory}/ready.json`,
  JSON.stringify({
    origin: `https://127.0.0.1:${server.addr.port}`,
    slug,
    cookie,
  }),
  { mode: 0o600 },
);
await server.finished;
