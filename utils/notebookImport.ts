import {
  type CellOutput,
  newCell,
  newNotebook,
  type Notebook,
} from "./notebookStore.ts";

export const MAX_NOTEBOOK_IMPORT_BYTES = 10_000_000;

function record(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("invalid notebook");
  }
  return value as Record<string, unknown>;
}
function lines(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value) && value.every((line) => typeof line === "string")) {
    return value.join("");
  }
  throw new Error("invalid notebook text");
}

/** Import only inert text and PNG outputs; never trust executable HTML/JS from a notebook. */
export function fromIpynb(
  text: string,
  filename = "Notebook.ipynb",
): { notebook: Notebook; omittedOutputs: boolean } {
  if (new TextEncoder().encode(text).length > MAX_NOTEBOOK_IMPORT_BYTES) {
    throw new Error("notebook too large");
  }
  const data = record(JSON.parse(text));
  if (
    data.nbformat !== 4 || !Array.isArray(data.cells) ||
    data.cells.length > 2000
  ) throw new Error("invalid notebook format");
  const metadata = data.metadata === undefined ? {} : record(data.metadata);
  const kernel = metadata.kernelspec === undefined
    ? {}
    : record(metadata.kernelspec);
  const info = metadata.language_info === undefined
    ? {}
    : record(metadata.language_info);
  const language = String(kernel.language ?? info.name ?? "python");
  if (!/^python(?:\d+(?:\.\d+)*)?$/i.test(language)) {
    throw new Error("not a Python notebook");
  }
  const notebook = newNotebook(filename.replace(/\.ipynb$/i, "") || "Notebook");
  let omittedOutputs = false;
  notebook.cells = data.cells.map((raw) => {
    const cell = record(raw);
    if (cell.cell_type !== "code" && cell.cell_type !== "markdown") {
      throw new Error("unsupported notebook cell");
    }
    const result = newCell(cell.cell_type, lines(cell.source));
    if (cell.cell_type === "markdown") return result;
    result.count = typeof cell.execution_count === "number" &&
        Number.isSafeInteger(cell.execution_count) && cell.execution_count >= 0
      ? cell.execution_count
      : null;
    if (cell.outputs !== undefined && !Array.isArray(cell.outputs)) {
      throw new Error("invalid notebook outputs");
    }
    const outputs: CellOutput[] = [];
    for (const rawOutput of (cell.outputs ?? []) as unknown[]) {
      const output = record(rawOutput);
      if (output.output_type === "stream") {
        outputs.push({
          type: output.name === "stderr" ? "stderr" : "stdout",
          text: lines(output.text),
        });
      } else if (output.output_type === "error") {
        outputs.push({
          type: "error",
          text: output.traceback === undefined
            ? `${output.ename ?? "Error"}: ${output.evalue ?? ""}`
            : lines(output.traceback),
        });
      } else if (
        output.output_type === "display_data" ||
        output.output_type === "execute_result"
      ) {
        const mime = record(output.data);
        if (mime["image/png"] !== undefined) {
          const png = lines(mime["image/png"]).replace(/\s/g, "");
          if (
            !/^[A-Za-z0-9+/]*={0,2}$/.test(png) ||
            !png.startsWith("iVBORw0KGgo")
          ) throw new Error("invalid notebook image");
          outputs.push({ type: "image", data: png });
        } else if (mime["text/plain"] !== undefined) {
          outputs.push({ type: "result", text: lines(mime["text/plain"]) });
        }
        if (
          Object.keys(mime).some((key) =>
            !["image/png", "text/plain"].includes(key)
          )
        ) omittedOutputs = true;
      } else omittedOutputs = true;
    }
    result.outputs = outputs;
    return result;
  });
  return { notebook, omittedOutputs };
}
