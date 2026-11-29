import { assert, assertEquals, assertThrows } from "$std/assert/mod.ts";
import { fromIpynb } from "../utils/notebookImport.ts";
import { newCell, newNotebook, toIpynb } from "../utils/notebookStore.ts";

Deno.test("notebooks round-trip code, markdown, Unicode and inert outputs without reusing identities", () => {
  const original = newNotebook("Mein Spiel");
  original.cells = [
    newCell("markdown", "# Grüße 👋"),
    newCell("code", "punkte = 7\nprint(punkte)\n"),
  ];
  original.cells[1].outputs = [
    { type: "stdout", text: "7\n" },
    { type: "stderr", text: "Hinweis" },
    { type: "result", text: "7" },
    { type: "error", text: "NameError: x" },
  ];
  original.cells[1].count = 2;
  const { notebook, omittedOutputs } = fromIpynb(
    toIpynb(original),
    "Mein Spiel.ipynb",
  );
  assertEquals(notebook.name, original.name);
  assert(notebook.id !== original.id);
  assert(notebook.cells[1].id !== original.cells[1].id);
  assertEquals(
    notebook.cells.map((c) => c.source),
    original.cells.map((c) => c.source),
  );
  assertEquals(notebook.cells[1].outputs, original.cells[1].outputs);
  assertEquals(notebook.cells[1].count, 2);
  assertEquals(omittedOutputs, false);
});

Deno.test("notebook import never executes or retains active HTML and JavaScript outputs", () => {
  const value = {
    nbformat: 4,
    cells: [{
      cell_type: "code",
      source: "print(1)",
      outputs: [{
        output_type: "display_data",
        data: {
          "text/html": "<script>evil()</script>",
          "application/javascript": "evil()",
          "text/plain": ["safe\n", "output"],
        },
      }],
    }],
  };
  const parsed = fromIpynb(JSON.stringify(value));
  assertEquals(parsed.notebook.cells[0].outputs, [{
    type: "result",
    text: "safe\noutput",
  }]);
  assertEquals(parsed.omittedOutputs, true);
});

Deno.test("invalid, unsupported and non-Python notebooks fail rather than silently dropping cells", () => {
  for (
    const value of [
      null,
      {},
      { nbformat: 3, cells: [] },
      {
        nbformat: 4,
        metadata: { kernelspec: { language: "julia" } },
        cells: [],
      },
      { nbformat: 4, cells: [{ cell_type: "raw", source: "raw" }] },
      { nbformat: 4, cells: [{ cell_type: "code", source: [123] }] },
    ]
  ) assertThrows(() => fromIpynb(JSON.stringify(value)));
  const nb = fromIpynb(
    JSON.stringify({
      nbformat: 4,
      cells: [{ cell_type: "code", source: "print('hi')" }],
    }),
  ).notebook;
  assertEquals(nb.cells[0].count, null);
  assertEquals(nb.cells[0].outputs, []);
});
