import { googleFetch, googleResponseError } from "./googleAi.ts";

export function canStreamGoogleSpeech(model: string) {
  return /^gemini-3\.8-flash(?:-lite)?-tts$/.test(model);
}

/** Interactions SSE -> raw PCM; no complete-file buffer and no stored interaction. */
export async function googleSpeechStream(
  key: string,
  model: string,
  text: string,
  voice: string,
  style: string,
  signal?: AbortSignal,
): Promise<Response | null> {
  if (!canStreamGoogleSpeech(model)) return null;
  const response = await googleFetch(
    key,
    "/interactions",
    {
      model,
      input: [{
        type: "user_input",
        content: [{
          type: "text",
          text,
          ...(style
            ? { annotations: [{ type: "speech_metadata", style }] }
            : {}),
        }],
      }],
      response_format: {
        type: "audio",
        mime_type: "audio/l16",
        sample_rate: 24000,
      },
      generation_config: { speech_config: [{ voice: voice || "Kore" }] },
      stream: true,
      store: false,
    },
    90_000,
    signal,
  );
  if (!response.ok) {
    if ([400, 404, 405, 415, 422, 501].includes(response.status)) {
      const failure = await googleResponseError(response);
      if (!response.bodyUsed) await response.body?.cancel();
      if (
        "code" in failure &&
        (failure.code === "google_voice" || failure.code === "google_api_key")
      ) throw failure;
      return null; // This deployment/project may not offer the streaming endpoint.
    }
    throw await googleResponseError(response);
  }
  if (
    !response.body ||
    !/^text\/event-stream\b/i.test(response.headers.get("content-type") ?? "")
  ) {
    await response.body?.cancel();
    throw new Error("Google hat keinen Audiostream geliefert.");
  }
  return new Response(googlePcmEvents(response.body), {
    headers: { "Content-Type": "audio/pcm;rate=24000;channels=1" },
  });
}

export function googlePcmEvents(body: ReadableStream<Uint8Array>) {
  const decoder = new TextDecoder();
  let carry = "", finished = false, total = 0;
  function consume(
    text: string,
    controller: TransformStreamDefaultController<Uint8Array>,
  ) {
    carry += text;
    for (;;) {
      const boundary = /\r?\n\r?\n/.exec(carry);
      if (!boundary) break;
      const event = carry.slice(0, boundary.index);
      carry = carry.slice(boundary.index + boundary[0].length);
      if (event.length > 4_000_000) {
        throw new Error("Google-Audioereignis ist zu groß.");
      }
      const data = event.split(/\r?\n/).filter((line) =>
        line.startsWith("data:")
      )
        .map((line) => line.slice(5).trimStart()).join("\n");
      if (!data || data === "[DONE]") continue;
      const item = JSON.parse(data);
      if (
        item.event_type === "error" || item.error ||
        (item.event_type === "interaction.completed" &&
          item.interaction?.status !== "completed")
      ) {
        const code = String(
          item.error?.code ?? item.interaction?.error?.code ?? "",
        ).toLowerCase();
        if (
          /safety|blocklist|prohibited_content|recitation|content_filter/.test(
            code,
          )
        ) {
          throw Object.assign(
            new Error("Google hat diesen Vorleseabschnitt nicht ausgegeben."),
            { status: 422 },
          );
        }
        throw Object.assign(
          new Error("Google hat den Audiostream unterbrochen."),
          { status: /rate_limit|resource_exhausted/.test(code) ? 429 : 503 },
        );
      }
      if (item.event_type === "interaction.completed") finished = true;
      if (
        item.event_type === "step.delta" && item.delta?.type === "audio" &&
        typeof item.delta.data === "string" && item.delta.data
      ) {
        if (
          item.delta.mime_type &&
          !/^audio\/(?:l16|pcm)\b/i.test(item.delta.mime_type)
        ) {
          throw Object.assign(
            new Error("Google hat ein unerwartetes Audioformat geliefert."),
            { status: 502 },
          );
        }
        const pcm = Uint8Array.from(
          atob(item.delta.data),
          (char) => char.charCodeAt(0),
        );
        total += pcm.byteLength;
        if (total > 10_000_000) throw new Error("Google-Audio ist zu groß.");
        controller.enqueue(pcm);
      }
    }
    if (carry.length > 4_000_000) {
      throw new Error("Google-Audiostream ist zu groß.");
    }
  }
  return body.pipeThrough(
    new TransformStream<Uint8Array, Uint8Array>({
      transform(bytes, controller) {
        consume(decoder.decode(bytes, { stream: true }), controller);
      },
      flush(controller) {
        consume(decoder.decode() + "\n\n", controller);
        if (!finished) throw new Error("Google-Audiostream endete vorzeitig.");
        if (!total) throw new Error("Google hat kein Audio geliefert.");
      },
    }),
  );
}
