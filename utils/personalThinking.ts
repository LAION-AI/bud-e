import type { PersonalSettings } from "./personalClient.ts";

export const thinkingOrder = [
  "none",
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
] as const;
export type ThinkingEffort = typeof thinkingOrder[number];
export type ThinkingChoice = "auto" | ThinkingEffort;
export const thinkingLabels: Record<ThinkingChoice, string> = {
  auto: "Modellstandard",
  none: "Aus",
  minimal: "Minimal",
  low: "Niedrig",
  medium: "Mittel",
  high: "Hoch",
  xhigh: "Sehr hoch",
  max: "Maximum",
};
export type ThinkingCapability = {
  kind:
    | "openrouter"
    | "compatible"
    | "google-level"
    | "google-budget"
    | "openrouter-budget"
    | "openrouter-toggle"
    | "zai"
    | "zai-toggle";
  efforts: ThinkingEffort[];
};
export type ThinkingMetadata = {
  efforts?: ThinkingEffort[];
  mandatory?: boolean;
  budgets?: boolean;
  advertised?: boolean;
};

/** Read router metadata non-destructively; explicit false is not the same as missing. */
export function routerThinking(
  raw: Record<string, unknown>,
): ThinkingMetadata | undefined {
  const row = raw.reasoning && typeof raw.reasoning === "object"
    ? raw.reasoning as Record<string, unknown>
    : undefined;
  if (row) {
    const efforts = row.supported_efforts;
    return {
      mandatory: row.mandatory === true,
      budgets: row.supports_max_tokens === true,
      advertised: true,
      ...(efforts === null
        ? { efforts: [...thinkingOrder] }
        : Array.isArray(efforts)
        ? {
          efforts: thinkingOrder.filter((effort) => efforts.includes(effort)),
        }
        : {}),
    };
  }
  if (typeof raw.supports_reasoning === "boolean") {
    return { advertised: raw.supports_reasoning };
  }
  if (Array.isArray(raw.supported_parameters)) {
    return {
      advertised: raw.supported_parameters.includes("reasoning_effort"),
    };
  }
}

const common: ThinkingEffort[] = ["low", "medium", "high"];
const highTiers: ThinkingEffort[] = [...common, "xhigh", "max"];
const allowOff = (efforts: ThinkingEffort[]) => ["none" as const, ...efforts];
const cap = (kind: ThinkingCapability["kind"], efforts: ThinkingEffort[]) => ({
  kind,
  efforts,
});
const budgetEfforts = (off: boolean) => off ? allowOff(common) : common;

function googleCapability(id: string): ThinkingCapability | undefined {
  if (/image|tts|audio|live|robotics/.test(id)) return;
  if (/^gemini-4-(hydrogen|neon)(-|$)/.test(id)) {
    return cap("google-level", [...common, "xhigh"]);
  }
  if (
    /^gemini-4-(argon|carbon)(-|$)/.test(id) ||
    /^gemini-3\.1-pro(-|$)|^gemini-3\.8-flash(-|$)/.test(id)
  ) {
    return cap("google-level", common);
  }
  if (/^gemini-3-pro(-|$)/.test(id)) {
    return cap("google-level", ["low", "high"]);
  }
  if (/^gemini-3(?:\.[1567])?-flash(-|$)/.test(id)) {
    return cap("google-level", ["minimal", ...common]);
  }
  if (/^gemini-2\.5-(flash|pro)(-|$)/.test(id)) {
    return cap(
      "google-budget",
      budgetEfforts(!id.startsWith("gemini-2.5-pro")),
    );
  }
}

function openAiEfforts(id: string): ThinkingEffort[] | undefined {
  if (/audio|realtime|image|instruct|search|chat-latest/.test(id)) return;
  if (
    /^gpt-6\.2-(astra|sol)(-|$)|^gpt-6\.1-sol(-|$)|^gpt-6-astra(-|$)/.test(id)
  ) {
    return highTiers;
  }
  if (/^gpt-6(?:\.1)?-(luna|sol|terra)(-|$)|^gpt-5\.[56](-|$)/.test(id)) {
    // The more specific mandatory families above take precedence.
    return allowOff(highTiers);
  }
  if (/^gpt-5\.[24](-|$)/.test(id)) return allowOff([...common, "xhigh"]);
  if (/^gpt-5\.1(-|$)/.test(id)) return allowOff(common);
  if (/^gpt-5(?:-(mini|nano))?$/.test(id)) return ["minimal", ...common];
  if (
    /^o[134](?:-mini)?(?:-\d{4}-\d\d-\d\d)?$/.test(id) ||
    /^gpt-oss-(20b|120b)$/.test(id)
  ) return common;
}

function grokEfforts(id: string): ThinkingEffort[] | undefined {
  if (/voice|image|video/.test(id)) return;
  if (/^grok-4\.[67](-|$)/.test(id)) return [...common, "xhigh"];
  if (/^grok-4\.5(-|$)/.test(id)) return common;
  if (/^grok-4\.3(-|$)/.test(id)) return allowOff(common);
}

export function thinkingKey(settings: PersonalSettings): string {
  return settings.provider + ":" + settings.models.chat.trim();
}

export function personalThinkingCapability(
  settings: PersonalSettings,
  metadata?: ThinkingMetadata,
): ThinkingCapability | undefined {
  const model = settings.models.chat.trim().toLowerCase().replace(
    /:(?:free|nitro|floor|exacto|batch)$/,
    "",
  ).split("@")[0];
  const id = model.split("/").at(-1) ?? "";
  if (!id) return;
  if (settings.provider === "google") return googleCapability(id);

  if (settings.provider === "openrouter" || settings.provider === "requesty") {
    if (metadata?.advertised === false) return;
    const kind = settings.provider === "openrouter"
      ? "openrouter"
      : "compatible";
    if (metadata?.efforts?.length) {
      const valid = thinkingOrder.filter((v) =>
        metadata.efforts!.includes(v) &&
        !(v === "none" && metadata.mandatory)
      );
      if (valid.some((v) => v !== "none")) return cap(kind, valid);
    }
    if (
      kind === "openrouter" && (metadata?.budgets ||
        /^google\/gemini-2\.5-(flash|pro)(-|$)/.test(model) &&
          !/image|tts/.test(id))
    ) {
      return cap(
        "openrouter-budget",
        budgetEfforts(
          !metadata?.mandatory && !id.startsWith("gemini-2.5-pro"),
        ),
      );
    }
    if (
      kind === "openrouter" && metadata?.advertised &&
      metadata.efforts === undefined &&
      metadata.mandatory === false && !/^openrouter\//.test(model)
    ) {
      return cap("openrouter-toggle", ["none", "high"]);
    }
    if (metadata) return;
    // Narrow fallback when manually selecting a model before its catalogue loads.
    let efforts: ThinkingEffort[] | undefined;
    if (/^(openai|azure)\//.test(model)) efforts = openAiEfforts(id);
    if (/^(x-ai|xai)\//.test(model)) efforts = grokEfforts(id);
    if (
      /^(google|vertex|google-ai-studio)\//.test(model) &&
      googleCapability(id)?.kind === "google-level"
    ) efforts = googleCapability(id)?.efforts;
    if (/^deepseek\/deepseek-v4-(flash|pro)(-|$)/.test(model)) {
      efforts = allowOff(["low", "high", "max"]);
    }
    if (/^(z-ai|zai)\/glm-5\.3(-|$)/.test(model)) {
      efforts = ["low", "high", "max"];
    }
    if (efforts) return cap(kind, efforts);
    return;
  }
  let host: string | undefined;
  try {
    host = new URL(settings.baseUrl).hostname;
  } catch {
    return;
  }
  if (host === "api.openai.com") {
    const efforts = openAiEfforts(id);
    return efforts ? cap("compatible", efforts) : undefined;
  }
  if (host === "api.x.ai") {
    const efforts = grokEfforts(id);
    return efforts ? cap("compatible", efforts) : undefined;
  }
  if (
    host === "api.deepseek.com" &&
    /^deepseek-(v4-(flash|pro)|flash)(-|$)/.test(id)
  ) {
    return cap("compatible", allowOff(["low", "high", "max"]));
  }
  if (
    (host === "api.z.ai" || host === "open.bigmodel.cn") &&
    /^glm-(4\.[67]|5(?:\.[123])?)(-|$)/.test(id)
  ) {
    if (/^glm-5\.3(-|$)/.test(id)) return cap("zai", ["low", "high", "max"]);
    if (/^glm-5\.2(-|$)/.test(id)) return cap("zai", ["none", "high", "max"]);
    return cap("zai-toggle", ["none", "high"]);
  }
  if (metadata?.efforts?.length) {
    const efforts = metadata.efforts.filter((v) =>
      !(v === "none" && metadata.mandatory)
    );
    if (efforts.some((v) => v !== "none")) return cap("compatible", efforts);
  }
}

export function personalThinkingChoice(
  settings: PersonalSettings,
  capability?: ThinkingCapability,
): ThinkingChoice {
  if (!capability) return "auto";
  const stored = settings.thinking?.[thinkingKey(settings)];
  if (stored === "auto" || (stored && capability.efforts.includes(stored))) {
    return stored;
  }
  return capability.efforts.includes("high")
    ? "high"
    : capability.efforts.at(-1) ?? "auto";
}

export const noThinkingOutput =
  "Das Modell hat das Ausgabelimit beim Nachdenken erreicht. Wähle unter Einstellungen → Denkaufwand eine niedrigere Stufe oder bitte um eine kürzere Antwort.";
export const unsupportedThinking =
  "Der Anbieter akzeptiert diese Denkstufe für das Modell nicht. Lade die Modellliste neu oder wähle beim Denkaufwand „Modellstandard“.";

export function isThinkingParameterError(message: unknown): boolean {
  return /reasoning[_ .-]*(?:effort|enabled|budget|max[_ .-]*tokens)|thinking[_ .-]*(?:config|level|budget|\.type)|(?:unsupported|not supported|invalid).{0,50}(?:reasoning|thinking)/i
    .test(String(message ?? ""));
}

export function thinkingRequest(
  capability: ThinkingCapability | undefined,
  effort: ThinkingChoice,
  limit: number,
): {
  api?: Record<string, unknown>;
  google?: Record<string, unknown>;
} {
  if (!capability || effort === "auto") return {};
  const { kind } = capability;
  if (kind === "google-level") {
    return {
      google: { thinkingLevel: effort.toUpperCase(), includeThoughts: false },
    };
  }
  if (kind === "openrouter-budget" || kind === "google-budget") {
    const target = effort === "low" ? 1024 : effort === "medium" ? 3072 : 8192;
    const budget = Math.min(target, Math.floor(limit * 0.7));
    if (kind === "google-budget") {
      if (effort !== "none" && budget < 512) return {};
      return {
        google: {
          thinkingBudget: effort === "none" ? 0 : budget,
          includeThoughts: false,
        },
      };
    }
    return effort === "none"
      ? { api: { reasoning: { enabled: false } } }
      : budget < 1024
      ? {}
      : { api: { reasoning: { max_tokens: budget, exclude: true } } };
  }
  if (kind === "openrouter") {
    return { api: { reasoning: { effort, exclude: true } } };
  }
  if (kind === "openrouter-toggle") {
    return {
      api: { reasoning: { enabled: effort !== "none", exclude: true } },
    };
  }
  if (kind === "zai-toggle" || kind === "zai") {
    return {
      api: {
        thinking: { type: effort === "none" ? "disabled" : "enabled" },
        ...(kind === "zai" && effort !== "none"
          ? { reasoning_effort: effort }
          : {}),
      },
    };
  }
  return { api: { reasoning_effort: effort } };
}
