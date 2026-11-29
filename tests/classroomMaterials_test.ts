import { handler } from "../routes/api/classroom.ts";
import {
  createClassroom,
  defaultConfig,
  issueSession,
  sessionCookie,
  updateClassroom,
} from "../utils/classroomStore.ts";
import {
  type ClassroomMaterial,
  materialMime,
  materialUrl,
  MAX_MATERIAL_BYTES,
} from "../utils/classroomMaterials.ts";
import { docxToHtml, htmlToDocx } from "../utils/docxRich.ts";
import { deckToPptx, pptxToDeck } from "../utils/pptx.ts";

const origin = "https://school.bud-e.ai";
const slug = "testmaterial";

function assert(value: unknown, text: string): asserts value {
  if (!value) throw new Error(text);
}

Deno.test("teacher provides real Word and PowerPoint material; classroom access and quotas are enforced", async () => {
  const directory = await Deno.makeTempDir({ prefix: "school-material-test-" });
  Deno.env.set("CLASSROOM_DATA_DIR", directory);
  try {
    await createClassroom(
      slug,
      "MaterialTest!2026",
      "openrouter",
      "test-not-a-real-key",
    );
    await createClassroom(
      "andererraum",
      "MaterialTest!2026",
      "openrouter",
      "test-not-a-real-key",
    );
    const owner = sessionCookie(await issueSession(slug)).split(";")[0];
    const stranger =
      sessionCookie(await issueSession("andererraum")).split(";")[0];

    const docs = await htmlToDocx(
      "<h1>Datenspuren für die Klasse</h1><p>Aufgabe eins</p>",
    );
    const deck = await deckToPptx({
      slides: [{
        id: "slide",
        elements: [{
          id: "title",
          kind: "text",
          x: 40,
          y: 40,
          w: 420,
          h: 80,
          paragraphs: [{ runs: [{ text: "Fallakte im Folieneditor" }] }],
        }],
      }],
    });

    const get = (
      action: "materials" | "material",
      extra: Record<string, string> = {},
      cookie = "",
      room = slug,
    ) => {
      const request = new Request(origin + materialUrl(action, room, extra), {
        headers: { cookie },
      });
      return (handler as { GET: (req: Request) => Promise<Response> }).GET(
        request,
      );
    };
    const post = (
      action: "material-upload" | "material-delete",
      extra: Record<string, string>,
      headers: HeadersInit,
      file?: Uint8Array,
    ) => {
      const request = new Request(origin + materialUrl(action, slug, extra), {
        method: "POST",
        headers,
        body: file && new Blob([file as BlobPart]),
      });
      return (handler as { POST: (req: Request) => Promise<Response> }).POST(
        request,
      );
    };
    const upload = (
      name: string,
      bytes: Uint8Array,
      cookie = owner,
      requestOrigin = origin,
    ) =>
      post("material-upload", {}, {
        cookie,
        origin: requestOrigin,
        "X-Material-Name": encodeURIComponent(name),
      }, bytes);
    const remove = (id: string, cookie = owner) =>
      post("material-delete", { id }, { cookie, origin });

    assert(
      (await upload("Arbeitsblatt.docx", docs, "")).status === 401,
      "anonymous upload accepted",
    );
    assert(
      (await upload("Arbeitsblatt.docx", docs, stranger)).status === 403,
      "foreign owner accepted",
    );
    assert(
      (await upload("Arbeitsblatt.docx", docs, owner, "https://other.example"))
        .status === 403,
      "cross-origin upload accepted",
    );
    assert(
      (await upload("Falsche-Datei.pptx", docs)).status === 415,
      "wrong office type accepted",
    );
    assert(
      (await upload("../Arbeitsblatt.docx", docs)).status === 400,
      "invalid filename accepted",
    );
    const oversized = await post("material-upload", {}, {
      cookie: owner,
      origin,
      "X-Material-Name": "gross.docx",
      "Content-Length": String(MAX_MATERIAL_BYTES + 1),
    }, docs);
    assert(oversized.status === 413, "upload size not bounded");

    const word = await upload("Arbeitsblatt für alle.docx", docs);
    const slides = await upload("Vorlage.pptx", deck);
    assert(
      word.status === 201 && slides.status === 201,
      "real document upload failed",
    );
    const docItem = (await word.json()).material as ClassroomMaterial;
    const deckItem = (await slides.json()).material as ClassroomMaterial;
    assert(
      (await get("materials", { owner: "1" }, owner)).ok,
      "teacher cannot prepare material with room closed",
    );
    assert(
      (await get("materials", { owner: "1" }, stranger)).status === 403,
      "foreign manager list accessible",
    );
    assert(
      (await get("materials")).status === 403,
      "closed room leaks material list",
    );
    assert(
      (await get("material", { id: docItem.id })).status === 403,
      "closed room leaks direct file",
    );

    const cfg = defaultConfig();
    cfg.models.chat = "test/model";
    // Materials work without credits or actual provider requests.
    await updateClassroom(slug, cfg, 0, Date.now() + 60_000, false);
    await updateClassroom("andererraum", cfg, 0, Date.now() + 60_000, false);
    const matching = await get("materials", { kind: "docx" });
    const docItems: ClassroomMaterial[] = (await matching.json()).materials;
    assert(
      docItems.length === 1 && docItems[0].id === docItem.id,
      "wrong document list",
    );
    assert(
      (await get("material", { id: docItem.id }, "", "andererraum")).status ===
        404,
      "material crosses classroom boundaries",
    );

    const openedDoc = await get("material", { id: docItem.id });
    assert(
      openedDoc.headers.get("content-type") === materialMime.docx,
      "wrong MIME",
    );
    assert(
      openedDoc.headers.get("cache-control")?.includes("no-store"),
      "room assets may be cached",
    );
    assert(
      openedDoc.headers.get("content-disposition")?.includes("f%C3%BCr"),
      "unicode filename lost",
    );
    const openedHtml = await docxToHtml(
      new Uint8Array(await openedDoc.arrayBuffer()),
    );
    assert(
      openedHtml.includes("Datenspuren für die Klasse"),
      "document importer did not read uploaded content",
    );
    const openedSlides = await get("material", { id: deckItem.id });
    const openedDeck = await pptxToDeck(
      new Uint8Array(await openedSlides.arrayBuffer()),
    );
    assert(
      JSON.stringify(openedDeck).includes("Fallakte im Folieneditor"),
      "slide importer did not read uploaded content",
    );

    assert(
      (await remove(docItem.id, "")).status === 401,
      "anonymous delete accepted",
    );
    assert(
      (await remove(docItem.id, stranger)).status === 403,
      "foreign delete accepted",
    );
    assert(
      (await remove(docItem.id)).status === 204,
      "teacher cannot remove material",
    );
    assert(
      (await get("material", { id: docItem.id })).status === 404,
      "deleted material still accessible",
    );
    for (let i = 1; i < 20; i++) {
      assert(
        (await upload(`Datei-${i}.docx`, docs)).status === 201,
        "quota denied within limit",
      );
    }
    assert(
      (await upload("Eine zu viel.docx", docs)).status === 409,
      "file count quota exceeded",
    );
    await updateClassroom(slug, cfg, 0, Date.now() - 1, false);
    assert(
      (await get("material", { id: deckItem.id })).status === 403,
      "expired room leaks direct file",
    );
  } finally {
    Deno.env.delete("CLASSROOM_DATA_DIR");
    await Deno.remove(directory, { recursive: true });
  }
});
