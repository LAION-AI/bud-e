export const TEST_MESSAGE_LIMIT = 16_000;
export const TEST_HISTORY_LIMIT = 24_000;
export const TEST_TURN_LIMIT = 24;

export type TestMessage = {
  role: "user" | "assistant";
  content: string;
};

export type TestStreamEvent =
  | { delta: string }
  | { done: true; truncated?: boolean }
  | { error: string };

/** Keep the newest whole exchanges without cutting words in the user's prompt. */
export function testHistory(messages: TestMessage[]): TestMessage[] {
  if (!messages.length) return [];
  const newest = messages.at(-1)!;
  const output = [newest];
  let total = newest.content.length;
  for (
    let i = messages.length - 3;
    i >= 0 && output.length < TEST_TURN_LIMIT - 1;
    i -= 2
  ) {
    if (messages[i].role !== "user" || messages[i + 1].role !== "assistant") {
      break;
    }
    total += messages[i].content.length + messages[i + 1].content.length;
    if (total > TEST_HISTORY_LIMIT) break;
    output.unshift(messages[i], messages[i + 1]);
  }
  return output;
}

/** Read ordinary SSE, including UTF-8 or blank line boundaries split by the network. */
export async function readTestSse(
  stream: ReadableStream<Uint8Array>,
  onEvent: (data: string) => boolean | void,
) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let event = "";
  const line = (value: string) => {
    if (value.endsWith("\r")) value = value.slice(0, -1);
    if (value.startsWith("data:")) {
      const data = value.slice(5).replace(/^ /, "");
      event += (event ? "\n" : "") + data;
      if (event.length > 100_000) throw new Error("Oversized SSE event");
    } else if (value === "" && event) {
      const data = event;
      event = "";
      return onEvent(data);
    }
  };
  try {
    while (true) {
      const next = await reader.read();
      buffer += next.done
        ? decoder.decode()
        : decoder.decode(next.value, { stream: true });
      let newline: number;
      while ((newline = buffer.indexOf("\n")) !== -1) {
        const value = buffer.slice(0, newline);
        buffer = buffer.slice(newline + 1);
        if (line(value) === false) return;
      }
      if (buffer.length > 100_000) throw new Error("Oversized SSE line");
      if (next.done) {
        if (buffer && line(buffer) === false) return;
        line("");
        return;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
