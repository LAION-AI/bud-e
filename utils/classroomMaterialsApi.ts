import {
  type ClassroomMaterial,
  type ClassroomMaterialKind,
  materialKind,
  materialMime,
  MAX_MATERIAL_BYTES,
  MAX_ROOM_MATERIAL_BYTES,
  MAX_ROOM_MATERIALS,
} from "./classroomMaterials.ts";
import {
  findClassroom,
  roomDatabase,
  sessionSlug,
  validSlug,
} from "./classroomStore.ts";
import { readGradingZip } from "./gradingUploads.ts";

const NO_CACHE = { "Cache-Control": "private, no-store" };
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
const accessMessage =
  "Der Gruppenraum ist geschlossen. Sobald er wieder freigegeben ist, findest du hier das Material.";
let uploads = 0;

function message(error: string, status: number) {
  return Response.json({ error }, { status, headers: NO_CACHE });
}

function nameFrom(req: Request): string | null {
  try {
    const name = decodeURIComponent(req.headers.get("X-Material-Name") ?? "")
      .trim().normalize("NFC");
    return name.length <= 120 && name.length > 5 && materialKind(name) &&
        !/[\\/\p{Cc}\p{Cf}]/u.test(name)
      ? name
      : null;
  } catch {
    return null;
  }
}

async function readBytes(req: Request): Promise<Uint8Array | null> {
  const reader = req.body?.getReader();
  if (!reader) return null;
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    if (Number(req.headers.get("Content-Length")) > MAX_MATERIAL_BYTES) {
      return null;
    }
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > MAX_MATERIAL_BYTES) return null;
      chunks.push(value);
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes;
}

async function validOfficeFile(
  bytes: Uint8Array,
  kind: ClassroomMaterialKind,
  signal: AbortSignal,
): Promise<boolean> {
  // Verify actual decompressed sizes using the bounded archive reader. Never
  // accept an extension alone, an encrypted package, or an Office macro.
  const files = await readGradingZip(bytes, signal, true);
  const part = kind === "docx" ? "word/document.xml" : "ppt/presentation.xml";
  const content = files.find((file) => file.name === "[Content_Types].xml");
  if (!content || content.data.length > 1_000_000) return false;
  const types = new TextDecoder().decode(content.data);
  return (types.includes(`PartName="/${part}"`) ||
    types.includes(`PartName='/${part}'`)) &&
    !/macroEnabled|vbaProject/i.test(types) &&
    !files.some(({ name }) => /(?:^|\/)vbaProject\.bin$/i.test(name)) &&
    files.some(({ name, data }) => name === part && data.length > 0);
}

export async function classroomMaterialsApi(
  req: Request,
  action: string,
): Promise<Response> {
  const url = new URL(req.url);
  const slug = url.searchParams.get("slug") ?? "";
  const mutating = req.method === "POST";
  const ownerMode = mutating || url.searchParams.get("owner") === "1";
  if (!validSlug(slug)) return message("Gruppenraum nicht gefunden.", 404);
  if (ownerMode) {
    const owner = await sessionSlug(req);
    if (!owner) return message("Bitte erneut bei „My“ anmelden.", 401);
    if (owner !== slug) {
      return message(
        "Du kannst nur Material für deinen eigenen Raum verwalten.",
        403,
      );
    }
  }
  const room = await findClassroom(slug);
  if (!room) return message("Gruppenraum nicht gefunden.", 404);
  // A classroom's material availability follows its time and manual release,
  // not the budget or model availability of the AI chat.
  if (!ownerMode && (room.disabled || room.active_until <= Date.now())) {
    return message(accessMessage, 403);
  }
  const db = await roomDatabase();
  const id = url.searchParams.get("id") ?? "";

  if (req.method === "GET" && action === "materials") {
    const kind = url.searchParams.get("kind");
    if (kind !== null && kind !== "docx" && kind !== "pptx") {
      return message("Unbekannter Dateityp.", 400);
    }
    const fields =
      "SELECT id, name, kind, size FROM classroom_materials WHERE slug=?";
    const materials = kind
      ? db.prepare(`${fields} AND kind=? ORDER BY created_at DESC, id`).all(
        slug,
        kind,
      )
      : db.prepare(`${fields} ORDER BY created_at DESC, id`).all(slug);
    return Response.json({ materials }, { headers: NO_CACHE });
  }
  if (req.method === "GET" && action === "material") {
    if (!uuid.test(id)) return message("Datei nicht gefunden.", 404);
    const item = db.prepare(
      "SELECT name, kind, data FROM classroom_materials WHERE slug=? AND id=?",
    ).get(slug, id) as {
      name: string;
      kind: ClassroomMaterialKind;
      data: Uint8Array<ArrayBuffer>;
    } | undefined;
    if (!item) return message("Diese Datei ist nicht mehr verfügbar.", 404);
    const safeName = encodeURIComponent(item.name).replace(
      /['()*]/g,
      (char) => `%${char.charCodeAt(0).toString(16)}`,
    );
    return new Response(item.data, {
      headers: {
        ...NO_CACHE,
        "Content-Type": materialMime[item.kind],
        "Content-Disposition":
          `attachment; filename="Gruppenmaterial.${item.kind}"; filename*=UTF-8''${safeName}`,
        "X-Content-Type-Options": "nosniff",
      },
    });
  }
  if (mutating && action === "material-delete") {
    if (!uuid.test(id)) return message("Datei nicht gefunden.", 404);
    const result = db.prepare(
      "DELETE FROM classroom_materials WHERE slug=? AND id=?",
    ).run(slug, id);
    return result.changes
      ? new Response(null, { status: 204, headers: NO_CACHE })
      : message("Diese Datei ist nicht mehr verfügbar.", 404);
  }
  if (mutating && action === "material-upload") {
    const name = nameFrom(req);
    const kind = name && materialKind(name);
    if (!name || !kind) {
      return message(
        "Wähle eine .docx- oder .pptx-Datei mit einem gültigen Dateinamen.",
        400,
      );
    }
    if (uploads >= 2) {
      return message(
        "Es laufen gerade mehrere Uploads. Bitte versuche es gleich erneut.",
        429,
      );
    }
    uploads++;
    try {
      const bytes = await readBytes(req);
      if (!bytes) {
        return message("Dateien dürfen höchstens 20 MB groß sein.", 413);
      }
      if (!await validOfficeFile(bytes, kind, req.signal).catch(() => false)) {
        return message(
          "Die Datei konnte nicht als passendes Word- oder PowerPoint-Dokument gelesen werden. Speichere sie ohne Passwortschutz im Format .docx oder .pptx und versuche es erneut.",
          415,
        );
      }
      const item: ClassroomMaterial = {
        id: crypto.randomUUID(),
        kind,
        name,
        size: bytes.length,
      };
      // A single write statement makes the limits hold across simultaneous uploads.
      const result = db.prepare(`INSERT INTO classroom_materials
        (id, slug, name, kind, size, created_at, data)
        SELECT ?, ?, ?, ?, ?, ?, ?
        WHERE (SELECT COUNT(*) FROM classroom_materials WHERE slug=?) < ?
          AND (SELECT COALESCE(SUM(size),0) FROM classroom_materials WHERE slug=?) + ? <= ?`)
        .run(
          item.id,
          slug,
          name,
          kind,
          bytes.length,
          Date.now(),
          bytes,
          slug,
          MAX_ROOM_MATERIALS,
          slug,
          bytes.length,
          MAX_ROOM_MATERIAL_BYTES,
        );
      if (!result.changes) {
        return message(
          "Dieser Raum hat sein Limit erreicht: 20 Dateien oder 100 MB. Entferne erst nicht mehr benötigtes Material.",
          409,
        );
      }
      return Response.json({ material: item }, {
        status: 201,
        headers: NO_CACHE,
      });
    } finally {
      uploads--;
    }
  }
  return message("Unbekannte Anfrage.", 404);
}
