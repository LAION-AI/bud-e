import { CODE_DOWNLOAD_INSTRUCTIONS } from "./codeDownload.ts";
import { googleSpeechStream } from "./googleSpeechStream.ts";
import { IMAGE_PROMPT_SYSTEM, type ImagePromptMessage, prepareImagePrompt } from "./imagePrompt.ts";
/** Personal inference goes directly to the provider. No Buddy proxy or API key storage. */
import {
  buildSpeechPrompt,
  type CatalogModel,
  getCatalog,
  parsePcmContentType,
  pcmToWav,
  preferredAudioFormat,
  styleChannelFor,
  voiceFor,
} from "./openrouter.ts";
import { getRequestyCatalog } from "./requesty.ts";
import {
  getGoogleModels,
  getGoogleVoices,
  googleGenerateContent,
  googleText,
} from "./googleAi.ts";
import type { PersonalRole, PersonalSettings } from "./personalClient.ts";
import { fromBase64, toBase64 } from "./personalCrypto.ts";
import { spokenText } from "./speechNotes.ts";
import {
  speechBlocks,
  SpeechHttpError,
  type SpeechJob,
  speechRetryAfter,
} from "./speechQueue.ts";
import { validPdfBase64 } from "./uploadLimits.ts";
import { timelineResponseFormat } from "./personalMemory.ts";
import { type GradingFormat, GradingFailure, GradingTruncated, gradingResponseFormat } from "./gradingProtocol.ts";
import {
  canUseSpeechScenes,
  GEMINI_FLASH_TTS,
  GEMINI_LITE_TTS,
  geminiSpeechInstructions,
  geminiStoryVoices,
  readSpeechScene,
  type SpeechScene,
  speechSceneBatches,
  type SpeechTurn,
} from "./personalSpeechScene.ts";
import {
  isThinkingParameterError,
  noThinkingOutput,
  personalThinkingCapability,
  personalThinkingChoice,
  routerThinking,
  type ThinkingMetadata,
  thinkingRequest,
  unsupportedThinking,
} from "./personalThinking.ts";

export type PersonalModel = {
  id: string;
  name: string;
  roles: PersonalRole[];
  vision: boolean;
  free: boolean;
  price: string;
  maxOutput?: number;
  privacy?: CatalogModel;
  thinking?: ThinkingMetadata;
};
const OR = "https://openrouter.ai/api/v1", RQ = "https://router.requesty.ai/v1";
export function providerBase(settings: PersonalSettings): string {
  if (settings.provider === "openrouter") return OR;
  if (settings.provider === "requesty") return RQ;
  if (settings.provider === "google") {
    return "https://generativelanguage.googleapis.com/v1beta";
  }
  let url: URL;
  try {
    url = new URL(settings.baseUrl);
  } catch {
    throw new Error("Bitte eine vollständige HTTPS-API-Adresse angeben.");
  }
  if (
    url.protocol !== "https:" || url.username || url.password || url.search ||
    url.hash || /(?:^|\.)bud-e\.ai$/i.test(url.hostname)
  ) {
    throw new Error(
      "Bitte eine direkte HTTPS-Adresse deines KI-Anbieters verwenden, keinen Buddy-Proxy.",
    );
  }
  return url.href.replace(/\/$/, "");
}
export function personalProviderError(status: number): string {
  if (status === 401 || status === 403) {
    return "Der Anbieter hat den API-Key oder den Zugriff auf dieses Modell abgelehnt.";
  }
  if (status === 402) {
    return "Beim Anbieter fehlt Guthaben oder der Key hat sein Ausgabenlimit erreicht.";
  }
  if (status === 404) {
    return "Dieses Modell oder diese Funktion ist beim Anbieter nicht verfügbar.";
  }
  if (status === 429) {
    return "Das Anfragelimit des Anbieters ist erreicht. Bitte später erneut versuchen.";
  }
  return status >= 500
    ? "Der KI-Anbieter ist gerade nicht erreichbar."
    : `Der Anbieter hat die Anfrage abgelehnt (${status}). Bitte Modell und Einstellungen prüfen.`;
}
class PersonalProviderRequestError extends GradingFailure {
  constructor(readonly status: number, readonly retryAfterMs?: number) {
    super(personalProviderError(status), ![400, 401, 402, 403, 404, 413].includes(status), "request");
  }
}
async function direct(
  settings: PersonalSettings,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
) {
  try {
    const response = await fetch(providerBase(settings) + path, {
      method: body === undefined ? "GET" : "POST",
      credentials: "omit",
      referrerPolicy: "no-referrer",
      headers: {
        Authorization: "Bearer " + settings.key,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      signal: signal ?? AbortSignal.timeout(120000),
    });
    if (!response.ok) {
      if ([400, 422].includes(response.status) && path === "/chat/completions" &&
        body && typeof body === "object" &&
        ("reasoning" in body || "reasoning_effort" in body || "thinking" in body)) {
        const data = await response.clone().json().catch(() => ({}));
        if (isThinkingParameterError(data?.error?.message ?? data?.message)) {
          await response.body?.cancel();
          throw new Error(unsupportedThinking);
        }
      }
      if ([400, 404, 422].includes(response.status) && body && typeof body === "object" && "response_format" in body) {
        const data = await response.clone().json().catch(() => ({}));
        if (/response.format|json.schema|structured|schema/i.test(String(data?.error?.message ?? ""))) {
          await response.body?.cancel();
          throw new GradingFailure("Dieses Modell unterstützt das JSON-Schema nicht.", true, "format_unsupported");
        }
      }
      await response.body?.cancel();
      throw new PersonalProviderRequestError(
        response.status,
        speechRetryAfter(response.headers.get("Retry-After")),
      );
    }
    return response;
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error(
        "Der direkte Browserzugriff ist nicht möglich (Netzwerk oder CORS-Freigabe des Anbieters). Aus Datenschutzgründen wird kein Buddy-Proxy verwendet.",
      );
    }
    throw error;
  }
}
async function personalOpenRouterAudioModels(
  settings: PersonalSettings,
  type: "speech" | "transcription",
): Promise<PersonalModel[]> {
  try {
    const page = await (await direct(settings, "/models?output_modalities=" + type)).json();
    const rows: { id?: unknown; name?: unknown; architecture?: { output_modalities?: string[] } }[] =
      Array.isArray(page.data) ? page.data : [];
    return rows.flatMap((row) =>
      row && typeof row.id === "string" &&
        row.architecture?.output_modalities?.includes(type)
        ? [{
          id: row.id,
          name: typeof row.name === "string" ? row.name : row.id,
          roles: [type === "speech" ? "tts" : "asr"],
          vision: false,
          free: false,
          price: "Audiopreise beim Anbieter prüfen",
        }]
        : []
    );
  } catch {
    return [];
  }
}
export async function personalModels(
  settings: PersonalSettings,
  force = false,
): Promise<PersonalModel[]> {
  if (!settings.key.trim()) {
    throw new Error("Bitte zuerst einen API-Key eintragen.");
  }
  if (settings.provider === "google") {
    return (await getGoogleModels(settings.key, force)).filter((m) =>
      m.roles.some((r) => r !== "music")
    ).map((m) => ({
      id: m.id,
      name: m.name,
      roles: m.roles.filter((role): role is PersonalRole => role !== "music"),
      vision: m.vision,
      free: false,
      price: "Preis/Freikontingent im Google-Projekt prüfen",
      maxOutput: m.outputTokenLimit,
    }));
  }
  if (settings.provider === "openrouter") {
    const [catalog, speech, transcription] = await Promise.all([
      getCatalog(force),
      personalOpenRouterAudioModels(settings, "speech"),
      personalOpenRouterAudioModels(settings, "transcription"),
    ]);
    const models: PersonalModel[] = catalog.models.filter((
      m,
    ) => m.roles.some((r) => r !== "music")).map((m) => ({
      id: m.id,
      name: m.name,
      roles: [
        ...(m.roles.includes("llm") ? ["chat" as const] : []),
        ...m.roles.filter((role): role is "tts" | "asr" | "image" =>
          ["tts", "asr", "image"].includes(role)
        ),
      ],
      vision: m.roles.includes("vlm"),
      free: m.free === true &&
        !m.roles.some((role) =>
          ["tts", "image", "music", "asr"].includes(role)
        ),
      price: m.roles.some((role) => ["tts", "image"].includes(role))
        ? "Medienpreise beim Anbieter prüfen"
        : m.free
        ? "kostenlos"
        : `$${m.promptPrice.toFixed(3)} / $${
          m.completionPrice.toFixed(3)
        } je Mio. Tokens (Medien ggf. separat)`,
      maxOutput: m.maxOutputTokens,
      privacy: m,
      thinking: m.thinking,
    })).filter((m) => m.roles.length);
    // The unfiltered endpoint excludes the speech catalog.
    for (const [role, native] of [["tts", speech], ["asr", transcription]] as const) {
      if (!native.length) continue;
      for (const model of models) model.roles = model.roles.filter((r) => r !== role);
      for (const item of native) {
        const known = models.find((model) => model.id === item.id);
        if (known) known.roles.push(role);
        else models.push(item);
      }
    }
    for (const [id, name] of [
      [GEMINI_FLASH_TTS, "Gemini 3.8 Flash TTS"],
      [GEMINI_LITE_TTS, "Gemini 3.8 Flash Lite TTS"],
    ]) {
      if (!models.some((model) => model.id === id && model.roles.includes("tts"))) {
        models.push({ id, name, roles: ["tts"], free: false, vision: false, price: "Audiopreise beim Anbieter prüfen" });
      }
    }
    return models.filter((model) => model.roles.length);
  }
  if (settings.provider === "requesty") {
    return (await getRequestyCatalog(force)).models.map((m) => ({
      id: m.id,
      name: m.name,
      roles: ["chat"],
      vision: m.roles.includes("vlm"),
      free: m.promptPrice === 0 && m.completionPrice === 0,
      thinking: m.thinking,
      maxOutput: m.maxOutputTokens,
      price: `$${m.promptPrice.toFixed(3)} / $${
        m.completionPrice.toFixed(3)
      } je Mio. Tokens`,
    }));
  }
  const data = await (await direct(settings, "/models")).json();
  return (Array.isArray(data.data) ? data.data : []).flatMap((
    m: Record<string, unknown>,
  ) =>
    typeof m.id === "string"
      ? [{
        id: m.id,
        name: String(m.name ?? m.id),
        roles: ["chat" as const],
        vision: false,
        free: false,
        price: "Preis beim Anbieter prüfen",
        thinking: routerThinking(m),
      }]
      : []
  );
}
export type PersonalInput = {
  role: string;
  text: string;
  images?: string[];
  pdf?: { name: string; data: string };
};
function googleParts(
  messages: PersonalInput[],
) {
  return messages.map((m) => ({
    role: m.role === "assistant" ? "model" : "user",
    parts: [
      { text: m.text || "Beschreibe dieses Bild." },
      ...(m.images ?? []).map((url) => {
        const match = url.match(
          /^data:(image\/(?:jpeg|png|webp));base64,(.+)$/,
        );
        if (!match) throw new Error("Ungültiges Bild.");
        return { inlineData: { mimeType: match[1], data: match[2] } };
      }),
      ...(m.pdf
        ? [{ inlineData: { mimeType: "application/pdf", data: m.pdf.data } }]
        : []),
    ],
  }));
}
export async function personalComplete(
  settings: PersonalSettings,
  messages: PersonalInput[],
  model?: PersonalModel,
  onText?: (text: string) => void,
  signal?: AbortSignal,
  maxOutput = 64000,
  requireComplete = false,
  systemOverride?: string,
  format?: GradingFormat | "timeline",
  systemAddition?: string,
  hideThoughts = false,
): Promise<string> {
  if (!settings.models.chat) {
    throw new Error("Bitte zuerst ein Chatmodell wählen.");
  }
  for (const message of messages) {
    if (
      message.pdf &&
      (!validPdfBase64(message.pdf.data) ||
        message.pdf.name.length > 120)
    ) throw new Error("Bitte PDF-Dateien bis 20 MB wählen.");
  }
  const system = (systemOverride ??
    "Du bist Bud-E, ein freundlicher und sorgfältiger persönlicher Assistent. Antworte auf Deutsch, wenn nicht anders gewünscht. Formatiere Code als vollständige Markdown-Codeblöcke. Behaupte keine Aktionen oder Editorzugriffe, für die kein Werkzeug verfügbar ist.") + (hideThoughts ? "" : "\n\n" + CODE_DOWNLOAD_INSTRUCTIONS) +
    (systemAddition ? "\n\n" + systemAddition : "");
  const limit = Math.max(1, Math.min(maxOutput, model?.maxOutput ?? 8192));
  // Structured grading and internal image-prompt requests retain their own
  // existing output budgets; reasoning controls apply to conversation turns.
  const capability = systemOverride === undefined && !format
    ? personalThinkingCapability(settings, model?.id === settings.models.chat ? model.thinking : undefined)
    : undefined;
  const effort = personalThinkingChoice(settings, capability);
  const thinking = thinkingRequest(capability, effort, limit);
  const formatSpec = format === "timeline" ? timelineResponseFormat() :
    format ? gradingResponseFormat(format) : undefined;
  const canThink = hideThoughts && personalThinkingCapability(settings,
    model?.id === settings.models.chat ? model.thinking : undefined);
  const nativeOpenAi = settings.provider === "compatible" &&
    new URL(providerBase(settings)).hostname === "api.openai.com";
  if (settings.provider === "google") {
    const data = await googleGenerateContent(
      settings.key,
      settings.models.chat,
      {
        systemInstruction: { parts: [{ text: system }] },
        contents: googleParts(messages),
        generationConfig: {
          maxOutputTokens: limit,
          ...(thinking.google ? { thinkingConfig: thinking.google } :
            canThink ? { thinkingConfig: { includeThoughts: false } } : {}),
          ...(formatSpec ? { responseMimeType: "application/json", responseJsonSchema: formatSpec.json_schema.schema } : {}),
        },
      },
      hideThoughts || thinking.google && effort !== "none" ? 240_000 : 70_000,
      signal,
    );
    const text = googleText(data);
    if (
      requireComplete &&
      (data.candidates as { finishReason?: string }[] | undefined)?.[0]
          ?.finishReason === "MAX_TOKENS"
    ) {
      throw new GradingTruncated(text);
    }
    if (!text) {
      const reason = (data.candidates as { finishReason?: string }[] | undefined)?.[0]?.finishReason;
      throw new Error(capability && reason === "MAX_TOKENS" ? noThinkingOutput : "Das Modell hat keinen Antworttext geliefert.");
    }
    onText?.(text);
    return text;
  }
  const provider = model?.privacy
    ? {
      ...(model.privacy.zdr ? { zdr: true, data_collection: "deny" } : {}),
      ...(model.privacy.euTag
        ? { only: [model.privacy.euTag], allow_fallbacks: false }
        : {}),
    }
    : undefined;
  const response = await direct(settings, "/chat/completions", {
    model: settings.models.chat,
    ...(nativeOpenAi ? { max_completion_tokens: limit } : { max_tokens: limit }),
    ...thinking.api,
    ...(canThink && settings.provider === "openrouter" ? { reasoning: { exclude: true } } : {}),
    stream: true,
    ...(formatSpec ? { response_format: formatSpec } : {}),
    messages: [
      { role: "system", content: system },
      ...messages.map((m) => ({
        role: m.role,
        content: m.images?.length || m.pdf
          ? [
            { type: "text", text: m.text || "Beschreibe das Bild." },
            ...(m.images ?? []).map((url) => ({
              type: "image_url",
              image_url: { url },
            })),
            ...(m.pdf
              ? [
                settings.provider === "requesty"
                  ? {
                    type: "input_file",
                    filename: m.pdf.name,
                    file_data: "data:application/pdf;base64," + m.pdf.data,
                  }
                  : {
                    type: "file",
                    file: {
                      filename: m.pdf.name,
                      file_data: "data:application/pdf;base64," + m.pdf.data,
                    },
                  },
              ]
              : []),
          ]
          : m.text,
      })),
    ],
    ...(provider ? { provider } : {}),
  }, hideThoughts || capability && effort !== "auto" && effort !== "none"
    ? AbortSignal.any([...(signal ? [signal] : []), AbortSignal.timeout(240_000)])
    : signal);
  if (!response.body) throw new Error("Leere Modellantwort.");
  const reader = response.body.getReader(), decoder = new TextDecoder();
  let pending = "", text = "", truncated = false;
  function line(raw: string) {
    if (!raw.startsWith("data:")) return;
    const payload = raw.slice(5).trim();
    if (!payload || payload === "[DONE]") return;
    const data = JSON.parse(payload);
    if (["length", "max_tokens"].includes(data.choices?.[0]?.finish_reason)) truncated = true;
    if (data.error) {
      throw new Error(
        "Das Modell hat die Antwort abgebrochen. Bitte Modell oder Guthaben prüfen.",
      );
    }
    const delta = data.choices?.[0]?.delta?.content;
    if (typeof delta === "string") {
      text += delta;
      onText?.(text);
    }
  }
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      pending += decoder.decode(chunk.value, { stream: true });
      let at: number;
      while ((at = pending.indexOf("\n")) >= 0) {
        line(pending.slice(0, at).replace(/\r$/, ""));
        pending = pending.slice(at + 1);
      }
    }
    pending += decoder.decode();
    if (pending.trim()) line(pending);
  } catch (error) {
    await reader.cancel().catch(() => {});
    throw error;
  }
  if (requireComplete && truncated) {
    throw new GradingTruncated(text);
  }
  if (!text.trim()) {
    throw new Error(
      capability && truncated ? noThinkingOutput :
        "Das Modell hat nur interne Überlegungen oder keinen Antworttext geliefert. Bitte erneut versuchen oder ein anderes Modell wählen.",
    );
  }
  return text;
}
export async function personalGenerateImage(
  settings: PersonalSettings,
  prompt: string,
  references: string[] = [],
  history: ImagePromptMessage[] = [],
  chatModel?: PersonalModel,
  signal?: AbortSignal,
  prepared = false,
): Promise<string[]> {
  if (!settings.enabled.image || !settings.models.image) {
    throw new Error(
      "Bitte die Bilderzeugung in deinen Einstellungen aktivieren und ein Modell wählen.",
    );
  }
  if (!prepared) {
    const task = await prepareImagePrompt(prompt, history, (messages) => personalComplete(
      settings, messages.map(({ role, content }) => ({ role, text: content })),
      chatModel, undefined, signal, 2048, true, IMAGE_PROMPT_SYSTEM,
    ));
    prompt = task.prompt;
  }
  signal?.throwIfAborted();
  if (settings.provider === "google") {
    const data = await googleGenerateContent(
      settings.key,
      settings.models.image,
      {
        contents: googleParts([{
          role: "user",
          text: prompt,
          images: references,
        }]),
        generationConfig: { responseModalities: ["TEXT", "IMAGE"] },
      },
      undefined,
      signal,
    ).catch((cause) => {
      if (cause && typeof cause === "object" && "status" in cause &&
        cause.status === 400 && !("code" in cause)) {
        throw new Error("Google hat den Bildauftrag abgelehnt. Versuche einen kurzen, eindeutigen Bildprompt oder teste zunächst ohne Referenzbilder.");
      }
      throw cause;
    });
    const candidates = data.candidates as {
      finishReason?: string;
      content?: {
        parts?: { inlineData?: { mimeType: string; data: string } }[];
      };
    }[] | undefined;
    const images = (candidates?.[0]?.content?.parts ?? []).flatMap((p) =>
      p.inlineData?.mimeType.startsWith("image/")
        ? [`data:${p.inlineData.mimeType};base64,${p.inlineData.data}`]
        : []
    );
    if (!images.length) {
      const feedback = data.promptFeedback as { blockReason?: string } | undefined;
      const reason = [feedback?.blockReason, ...(candidates ?? []).map(({ finishReason }) => finishReason)]
        .find((value) => value && /safety|prohibited|blocklist|blocked|recitation/i.test(value));
      if (reason) throw new Error("Google hat den Bildauftrag wegen seiner Inhaltsregeln blockiert. Es wurde kein Bild erzeugt.");
      throw new Error("Das Bildmodell hat kein Bild geliefert.");
    }
    return images.slice(0, 2);
  }
  if (settings.provider === "compatible") {
    if (references.length) {
      throw new Error("Der eingestellte kompatible Bild-Endpunkt unterstützt hier keine Referenzbilder. Wähle ein Bildmodell bei OpenRouter oder Google oder erzeuge das Bild ohne Referenzen.");
    }
    const data = await (await direct(settings, "/images/generations", {
      model: settings.models.image,
      prompt,
      n: 1,
      response_format: "b64_json",
    }, signal)).json();
    const images = (data.data ?? []).flatMap((
      p: { b64_json?: string; url?: string },
    ) =>
      p.b64_json
        ? ["data:image/png;base64," + p.b64_json]
        : p.url
        ? [p.url]
        : []
    );
    if (!images.length) throw new Error("Das Modell hat kein Bild geliefert.");
    return images.slice(0, 2);
  }
  const data = await (await direct(settings, "/chat/completions", {
    model: settings.models.image,
    stream: false,
    modalities: ["image", "text"],
    messages: [{
      role: "user",
      content: [
        { type: "text", text: prompt },
        ...references.map((url) => ({ type: "image_url", image_url: { url } })),
      ],
    }],
  }, signal)).json();
  const images = (data.choices?.[0]?.message?.images ?? []).flatMap((
    p: { image_url?: { url?: string }; url?: string },
  ) => p.image_url?.url ? [p.image_url.url] : p.url ? [p.url] : []);
  if (!images.length) throw new Error("Das Modell hat kein Bild geliefert.");
  return images.slice(0, 2);
}
export async function personalTranscribe(
  settings: PersonalSettings,
  file: File,
): Promise<string> {
  if (!settings.enabled.asr || !settings.models.asr) {
    throw new Error("Bitte Spracherkennung aktivieren und ein Modell wählen.");
  }
  if (!file.size || file.size > 2_000_000) {
    throw new Error("Bitte eine Audioaufnahme bis 2 MB wählen.");
  }
  if (settings.provider === "google") {
    const data = await googleGenerateContent(
      settings.key,
      settings.models.asr,
      {
        contents: [{
          role: "user",
          parts: [{
            text:
              "Transkribiere ausschließlich den gesprochenen Text, ohne Einleitung und ohne Ergänzungen.",
          }, {
            inlineData: {
              mimeType: file.type.split(";")[0] || "audio/webm",
              data: toBase64(new Uint8Array(await file.arrayBuffer())),
            },
          }],
        }],
      },
    );
    return googleText(data);
  }
  const form = new FormData();
  form.append("file", file);
  form.append("model", settings.models.asr);
  form.append("response_format", "json");
  let response: Response;
  try {
    response = await fetch(providerBase(settings) + "/audio/transcriptions", {
      method: "POST",
      credentials: "omit",
      headers: { Authorization: "Bearer " + settings.key },
      body: form,
      signal: AbortSignal.timeout(90000),
    });
  } catch {
    throw new Error(
      "Audio konnte nicht direkt an den Anbieter übertragen werden (Netzwerk/CORS).",
    );
  }
  if (!response.ok) throw new Error(personalProviderError(response.status));
  const data = await response.json();
  if (typeof data.text !== "string" || !data.text.trim()) {
    throw new Error("Kein Transkript erhalten.");
  }
  return data.text;
}
export async function personalSpeech(
  settings: PersonalSettings,
  text: string,
  scene?: SpeechScene,
  skipCurlyBraces = false,
  signal?: AbortSignal,
): Promise<Blob> {
  if (!settings.enabled.tts || !settings.models.tts) {
    throw new Error("Bitte Vorlesen aktivieren und ein Modell wählen.");
  }
  if (canUseSpeechScenes(settings)) {
    const valid = readSpeechScene(scene);
    const filtered = valid && {
      ...valid,
      lines: valid.lines.map((line) => ({
        ...line,
        text: spokenText(line.text, skipCurlyBraces),
      })).filter((line) => line.text),
    };
    if (filtered && !filtered.lines.length) {
      throw new Error("In dieser Antwort ist kein Text zum Vorlesen.");
    }
    return await openRouterGeminiSpeech(settings, spokenText(text, skipCurlyBraces), filtered, signal);
  }
  text = spokenText(text, skipCurlyBraces);
  if (!text) throw new Error("In dieser Antwort ist kein Text zum Vorlesen.");
  if (settings.provider === "google") {
    const audio = await googleSpeechFile(settings, text, signal);
    if (!/^audio\/(?:pcm|l16)\b/i.test(audio.type)) return audio;
    const { rate, channels } = parsePcmContentType(audio.type);
    const bytes = new Uint8Array(await audio.arrayBuffer());
    return new Blob([pcmToWav(bytes, rate, channels)], { type: "audio/wav" });
  }
  const response = await personalSpeechResponse(settings, text, signal);
  const bytes = new Uint8Array(await response.arrayBuffer()),
    mime = response.headers.get("content-type") ?? "audio/mpeg";
  if (/^audio\/(?:pcm|l16)\b/i.test(mime)) {
    const { rate, channels } = parsePcmContentType(mime);
    return new Blob([pcmToWav(bytes, rate, channels)], { type: "audio/wav" });
  }
  return new Blob([bytes], { type: mime });
}

async function googleSpeechFile(
  settings: PersonalSettings,
  text: string,
  signal?: AbortSignal,
): Promise<Blob> {
    const version = settings.models.tts.match(/^gemini-(\d+)\.(\d+)/);
    const modern = !!version &&
      (Number(version[1]) > 3 ||
        (Number(version[1]) === 3 && Number(version[2]) >= 8));
    const data = await googleGenerateContent(
      settings.key,
      settings.models.tts,
      {
        contents: [{
          role: "user",
          parts: [{
            ...(modern
              ? {
                text: text.slice(0, 12000),
                speech_metadata: { style: settings.style },
              }
              : {
                text: `${settings.style}\nLies folgenden Text vor: ${
                  text.slice(0, 12000)
                }`,
              }),
          }],
        }],
        generationConfig: {
          responseModalities: ["AUDIO"],
          speechConfig: {
            voiceConfig: {
              ...(modern ? { voice: settings.voice || "Kore" } : {
                prebuiltVoiceConfig: { voiceName: settings.voice || "Kore" },
              }),
            },
          },
        },
      },
      90_000, signal,
    );
    const candidates = data.candidates as {
      finishReason?: string;
      content?: {
        parts?: { inlineData?: { data?: string; mimeType?: string } }[];
      };
    }[] | undefined;
    const candidate = candidates?.[0];
    const reason = candidate?.finishReason;
    if (reason && reason !== "STOP") {
      if (["SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION"].includes(reason)) {
        throw new SpeechHttpError(422, "Google hat diesen Vorleseabschnitt nicht ausgegeben.");
      }
      throw new Error("Google hat die Audioerzeugung vorzeitig beendet.");
    }
    const audio = (candidate?.content?.parts ?? []).flatMap((part) => {
      const { mimeType, data } = part.inlineData ?? {};
      return data && mimeType && /^audio\//i.test(mimeType) ? [{ mimeType, data }] : [];
    });
    if (!audio.length) throw new Error("Keine Audiodatei erhalten.");
    const type = audio[0].mimeType;
    if (/^audio\/(?:pcm|l16)\b/i.test(type)) {
      const { rate, channels } = parsePcmContentType(type);
      if (audio.some((part) => {
        const layout = parsePcmContentType(part.mimeType);
        return !/^audio\/(?:pcm|l16)\b/i.test(part.mimeType) ||
          layout.rate !== rate || layout.channels !== channels;
      })) throw new Error("Google hat unterschiedliche Audioformate geliefert.");
      return new Blob(audio.map((part) => fromBase64(part.data)), { type });
    }
    if (audio.length !== 1) throw new Error("Google hat unerwartete Audiodateien geliefert.");
    return new Blob([fromBase64(audio[0].data)], { type });
}
function personalSpeechResponse(settings: PersonalSettings, text: string, signal?: AbortSignal) {
  const format = preferredAudioFormat(settings.models.tts), channel = styleChannelFor(settings.models.tts);
  return direct(settings, "/audio/speech", {
    model: settings.models.tts,
    voice: voiceFor(settings.models.tts, settings.voice),
    response_format: format,
    input: channel === "prompt"
      ? buildSpeechPrompt(text.slice(0, 12000), settings.style)
      : text.slice(0, 12000),
    ...(channel === "instructions" ? { instructions: settings.style } : {}),
  }, signal);
}
export function personalSpeechJobs(settings: PersonalSettings, text: string, scene?: SpeechScene, skipCurlyBraces = false): SpeechJob[] {
  if (!settings.enabled.tts || !settings.models.tts) throw new Error("Bitte Vorlesen aktivieren und ein Modell wählen.");
  const filtered = canUseSpeechScenes(settings) && readSpeechScene(scene);
  if (filtered) {
    const lines = filtered.lines.flatMap((line) =>
      speechBlocks(spokenText(line.text, skipCurlyBraces)).map((part) => ({ ...line, text: part })));
    const jobs: SpeechJob[] = [];
    // Keep the voice casting intact. A modest speech batch preserves a dialogue's rhythm,
    // while the queue can load the next batch without holding up the first.
    let batch: typeof lines = [];
    const commit = () => {
      const selected = batch;
      jobs.push((signal) => openRouterGeminiSpeech(settings, "", { lines: selected }, signal));
      batch = [];
    };
    for (const line of lines) {
      if (batch.length && (batch.reduce((n, item) => n + item.text.length, 0) + line.text.length > 700 ||
        new Set([...batch.map((item) => item.voice), line.voice]).size > 2)) commit();
      batch.push(line);
    }
    if (batch.length) commit();
    return jobs;
  }
  return speechBlocks(spokenText(text, skipCurlyBraces)).map((part) => {
    if (settings.provider === "google") return async (signal, attempt, previousError) => {
      const rateLimited = previousError && typeof previousError === "object" &&
        "status" in previousError && previousError.status === 429;
      // A repeatedly interrupted native stream can be retried as a single
      // response, using the same text, voice and style (not a different model).
      if (attempt < 2 || rateLimited) {
        const stream = await googleSpeechStream(
          settings.key, settings.models.tts, part, settings.voice, settings.style, signal,
        );
        if (stream) return stream;
      }
      return await googleSpeechFile(settings, part, signal);
    };
    if (canUseSpeechScenes(settings)) {
      return (signal) => direct(settings, "/audio/speech", {
        model: settings.models.tts, voice: voiceFor(settings.models.tts, settings.voice),
        input: part, instructions: geminiSpeechInstructions(settings.style), response_format: "pcm",
      }, signal);
    }
    return (signal) => personalSpeechResponse(settings, part, signal);
  });
}
async function openRouterGeminiSpeech(
  settings: PersonalSettings,
  text: string,
  scene?: SpeechScene,
  signal = AbortSignal.timeout(180_000),
): Promise<Blob> {
  const model = settings.models.tts;
  const voice = voiceFor(model, settings.voice);
  const instructions = geminiSpeechInstructions(settings.style);
  const requestPcm = async (input: string | SpeechTurn[], defaultVoice: string, style: string) => {
    const res = await direct(settings, "/audio/speech", {
      model, voice: defaultVoice, input, instructions: style, response_format: "pcm",
    }, signal);
    const mime = res.headers.get("content-type") ?? "";
    const layout = parsePcmContentType(mime);
    if (!/^audio\/(?:pcm|l16)(?:[;\s]|$)/i.test(mime) ||
      layout.rate !== 24000 || layout.channels !== 1) {
      await res.body?.cancel();
      throw new Error("Gemini hat kein abspielbares Audioformat geliefert.");
    }
    const bytes = new Uint8Array(await res.arrayBuffer());
    if (!bytes.length || bytes.length % 2) throw new Error("Die Audioantwort von Gemini ist leer oder unvollständig.");
    return bytes;
  };

  const blocks: Uint8Array<ArrayBuffer>[] = [];
  const pause = new Uint8Array(24000 * 2 * 0.12);
  const add = (block: Uint8Array<ArrayBuffer>) => {
    if (blocks.length) blocks.push(pause);
    blocks.push(block);
  };
  if (!scene) {
    const cleanText = text.trim();
    if (!cleanText) throw new Error("In dieser Antwort ist kein Text zum Vorlesen.");
    if (cleanText.length > 24_000) {
      throw new Error("Diese Antwort ist zum Vorlesen zu lang. Bitte Buddy um kürzere Abschnitte.");
    }
    for (const part of cleanText.match(/.{1,4000}(?:\s|$)|.{1,4000}/gsu) ?? []) {
      if (part.trim()) add(await requestPcm(part.trim(), voice, instructions));
    }
  } else {
    let multiSpeaker = true;
    for (const group of speechSceneBatches(scene, settings.style)) {
      if (multiSpeaker && new Set(group.map((turn) => turn.voice)).size === 2) {
        try {
          add(await requestPcm(group, group[0].voice, instructions));
          continue;
        } catch (error) {
          if (!(error instanceof PersonalProviderRequestError) ||
            ![400, 422].includes(error.status)) throw error;
          // No audio was generated: retry this batch with individual voices.
          multiSpeaker = false;
        }
      }
      for (const turn of group) {
        add(await requestPcm(turn.text, turn.voice, turn.instructions));
      }
    }
  }
  if (!blocks.length) throw new Error("Keine Audiodatei erhalten.");
  const pcm = new Uint8Array(blocks.reduce((sum, block) => sum + block.byteLength, 0));
  let at = 0;
  for (const block of blocks) {
    pcm.set(block, at);
    at += block.byteLength;
  }
  return new Blob([pcmToWav(pcm, 24000, 1)], { type: "audio/wav" });
}

export const usesGeminiPrebuiltVoices = (settings: PersonalSettings) =>
  settings.provider === "google" &&
  /^gemini-(?:2\.|3\.[0-7]).*tts/i.test(settings.models.tts);

export async function personalVoices(
  settings: PersonalSettings,
): Promise<{ id: string; name: string }[]> {
  if (settings.provider === "google") {
    const builtIn = geminiStoryVoices.map((id) => ({ id, name: id }));
    // The account-wide Google list contains voices for other products and
    // models. generateContent / prebuiltVoiceConfig only accepts Gemini voices.
    if (usesGeminiPrebuiltVoices(settings)) return builtIn;
    const custom = (await getGoogleVoices(settings.key).catch(() => null))?.voices
      .filter((voice) => /^voice_/i.test(voice.id)) ?? [];
    return [...builtIn, ...custom.map(({ id, name }) => ({ id, name }))];
  }
  const model = settings.models.tts;
  const names = model.startsWith("google/")
    ? [...geminiStoryVoices].sort()
    : model.startsWith("x-ai/")
    ? ["Eve", "Rex", "Leo", "Gork", "Ara"]
    : [
      "alloy",
      "ash",
      "ballad",
      "coral",
      "echo",
      "fable",
      "nova",
      "onyx",
      "sage",
      "shimmer",
      "verse",
    ];
  return names.map((id) => ({ id, name: id }));
}
