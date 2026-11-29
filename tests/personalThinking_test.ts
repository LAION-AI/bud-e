/// <reference lib="dom" />
import { assert, assertEquals, assertRejects } from "$std/assert/mod.ts";
import {
  personalDefaults,
  type PersonalProvider,
} from "../utils/personalClient.ts";
import {
  personalComplete,
  type PersonalModel,
} from "../utils/personalProviders.ts";
import {
  noThinkingOutput,
  personalThinkingCapability,
  personalThinkingChoice,
  routerThinking,
  thinkingKey,
  thinkingRequest,
  unsupportedThinking,
} from "../utils/personalThinking.ts";

function settings(
  model: string,
  provider: PersonalProvider = "openrouter",
  baseUrl = "",
) {
  const options = personalDefaults();
  options.provider = provider;
  options.baseUrl = baseUrl;
  options.key = "unit-test";
  options.models.chat = model;
  return options;
}

Deno.test("model capability data drives the selector; high default and choices independent per model", () => {
  const gemini = settings("google/gemini-3.8-flash");
  const fromCatalog = routerThinking({
    reasoning: {
      mandatory: true,
      supported_efforts: ["medium", "low", "none", "high", "unknown"],
    },
  });
  const capability = personalThinkingCapability(gemini, fromCatalog);
  assertEquals(capability?.efforts, ["low", "medium", "high"]);
  assertEquals(personalThinkingChoice(gemini, capability), "high");
  gemini.thinking = { [thinkingKey(gemini)]: "low" };
  assertEquals(personalThinkingChoice(gemini, capability), "low");
  const luna = {
    ...gemini,
    models: { ...gemini.models, chat: "openai/gpt-6-luna" },
  };
  assertEquals(
    personalThinkingChoice(luna, personalThinkingCapability(luna)),
    "high",
  );
  assertEquals(
    personalThinkingCapability(
      luna,
      routerThinking({ supported_parameters: [] }),
    ),
    undefined,
  );
  assertEquals(
    personalThinkingCapability(settings("openai/gpt-4.1")),
    undefined,
  );
  assertEquals(
    personalThinkingCapability(
      settings("openrouter/auto"),
      routerThinking({ supported_parameters: ["reasoning_effort"] }),
    ),
    undefined,
  );
});

Deno.test("native Google, Grok, Z.ai and DeepSeek use the right request shape", () => {
  const variants = [
    [settings("gemini-3.8-flash", "google"), {
      google: { thinkingLevel: "HIGH", includeThoughts: false },
    }],
    [settings("gemini-2.5-flash", "google"), {
      google: { thinkingBudget: 5734, includeThoughts: false },
    }],
    [settings("grok-4.7", "compatible", "https://api.x.ai/v1"), {
      api: { reasoning_effort: "high" },
    }],
    [settings("glm-5.3", "compatible", "https://api.z.ai/api/paas/v4"), {
      api: { reasoning_effort: "high", thinking: { type: "enabled" } },
    }],
    [settings("deepseek-v4-pro", "compatible", "https://api.deepseek.com"), {
      api: { reasoning_effort: "high" },
    }],
  ] as const;
  for (const [options, expected] of variants) {
    const cap = personalThinkingCapability(options);
    assertEquals(
      thinkingRequest(cap, personalThinkingChoice(options, cap), 8192),
      expected,
    );
  }
  const budget = personalThinkingCapability(settings("google/gemini-2.5-pro"));
  assertEquals(budget?.efforts, ["low", "medium", "high"]);
  assertEquals(thinkingRequest(budget, "high", 2048), {
    api: { reasoning: { max_tokens: 1433, exclude: true } },
  });
  assertEquals(
    personalThinkingCapability(settings("gemini-3.8-flash-tts", "google")),
    undefined,
  );
  assertEquals(
    personalThinkingCapability(
      settings("gpt-6-luna", "compatible", "https://provider.example/v1"),
    ),
    undefined,
  );
  assertEquals(
    personalThinkingCapability(
      settings("gpt-6.2-sol", "compatible", "https://api.openai.com/v1"),
    )?.efforts.includes("none"),
    false,
  );
});

Deno.test("only chat inference receives the effort; provider errors and thought-only responses are actionable", async () => {
  const captured: Record<string, unknown>[] = [];
  let mode = "normal";
  const originalFetch = globalThis.fetch;
  globalThis.fetch = ((_url, options) => {
    assert(typeof options?.body === "string");
    const request = JSON.parse(options.body);
    captured.push(request);
    if (mode === "400") {
      return Promise.resolve(
        Response.json({ error: { message: "unsupported reasoning_effort" } }, {
          status: 400,
        }),
      );
    }
    if ("contents" in request) {
      return Promise.resolve(Response.json({
        candidates: [{
          content: {
            parts: [
              { thought: true, text: "invisible" },
              { text: "OK" },
            ],
          },
        }],
      }));
    }
    const chunk = mode === "truncated"
      ? {
        choices: [{
          delta: { reasoning_content: "invisible" },
          finish_reason: "length",
        }],
      }
      : {
        choices: [{ delta: { content: "OK", reasoning_content: "invisible" } }],
      };
    return Promise.resolve(
      new Response("data: " + JSON.stringify(chunk) + "\n\ndata: [DONE]\n\n"),
    );
  }) as typeof globalThis.fetch;
  try {
    const messages = [{ role: "user", text: "Sag OK." }];
    const luna = settings("openai/gpt-6-luna");
    assertEquals(await personalComplete(luna, messages), "OK");
    assertEquals(captured.at(-1)?.reasoning, { effort: "high", exclude: true });
    luna.thinking = { [thinkingKey(luna)]: "none" };
    await personalComplete(luna, messages);
    assertEquals(captured.at(-1)?.reasoning, { effort: "none", exclude: true });
    await personalComplete(
      luna,
      messages,
      undefined,
      undefined,
      undefined,
      32,
      true,
      "Intern: korrigiere",
    );
    assert(!("reasoning" in captured.at(-1)!));
    luna.thinking = { [thinkingKey(luna)]: "auto" };
    await personalComplete(luna, messages);
    assert(!("reasoning" in captured.at(-1)!));
    const rq = settings("vertex/gemini-3.8-flash", "requesty");
    const model: PersonalModel = {
      id: rq.models.chat,
      roles: ["chat"],
      free: false,
      vision: true,
      name: "Gemini",
      price: "",
      thinking: routerThinking({
        supports_reasoning: true,
        reasoning: { supported_efforts: ["low", "medium", "high", "max"] },
      }),
    };
    await personalComplete(rq, messages, model);
    assertEquals(captured.at(-1)?.reasoning_effort, "high");
    const google = settings("gemini-3.8-flash", "google");
    assertEquals(await personalComplete(google, messages), "OK");
    assertEquals(
      (captured.at(-1)?.generationConfig as Record<string, unknown>)
        .thinkingConfig,
      { thinkingLevel: "HIGH", includeThoughts: false },
    );
    const direct = settings(
      "gpt-6-luna",
      "compatible",
      "https://api.openai.com/v1",
    );
    await personalComplete(direct, messages);
    assertEquals(captured.at(-1)?.max_completion_tokens, 8192);
    assert(!("max_tokens" in captured.at(-1)!));
    mode = "truncated";
    await assertRejects(
      () => personalComplete(direct, messages),
      Error,
      noThinkingOutput,
    );
    mode = "400";
    const count = captured.length;
    await assertRejects(
      () => personalComplete(direct, messages),
      Error,
      unsupportedThinking,
    );
    assertEquals(
      captured.length,
      count + 1,
      "must not silently retry a rejected request",
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});
