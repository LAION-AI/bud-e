export type ClassroomMaterialKind = "docx" | "pptx";

export interface ClassroomMaterial {
  id: string;
  name: string;
  kind: ClassroomMaterialKind;
  size: number;
}

export const MAX_MATERIAL_BYTES = 20 * 1024 * 1024;
export const MAX_ROOM_MATERIAL_BYTES = 100 * 1024 * 1024;
export const MAX_ROOM_MATERIALS = 20;

export const materialMime: Record<ClassroomMaterialKind, string> = {
  docx:
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  pptx:
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
};

export const materialKind = (name: string): ClassroomMaterialKind | null =>
  (name.match(/\.(docx|pptx)$/i)?.[1].toLowerCase() as ClassroomMaterialKind) ??
    null;

export function materialUrl(
  action: "materials" | "material" | "material-upload" | "material-delete",
  slug: string,
  extra: Record<string, string> = {},
): string {
  return `/api/classroom?${new URLSearchParams({ action, slug, ...extra })}`;
}

export async function checkMaterialResponse(response: Response): Promise<void> {
  if (response.ok) return;
  const body = await response.json().catch(() => null);
  throw new Error(
    typeof body?.error === "string"
      ? body.error
      : "Das Klassenmaterial ist gerade nicht erreichbar. Bitte erneut versuchen.",
  );
}

export function materialSize(size: number): string {
  return size >= 1024 * 1024
    ? `${
      (size / (1024 * 1024)).toLocaleString("de-DE", {
        maximumFractionDigits: 1,
      })
    } MB`
    : `${Math.max(1, Math.round(size / 1024))} KB`;
}
